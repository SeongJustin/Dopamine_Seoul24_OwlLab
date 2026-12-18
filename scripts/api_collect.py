# -*- coding: utf-8 -*-
"""공공데이터포털 API로 원천데이터를 받아 01_원천데이터 아래에 저장합니다. 키는 화면 및 파일에 남기지 않습니다.

  1) 기상청 ASOS 시간자료, 서울(108) 2024-09-01 ~ 어제           → 01_원천데이터/기상_ASOS/
  2) 한국천문연구원 특일(공휴일 및 대체공휴일) 2024~2027            → 01_원천데이터/달력_특일/
  3) 서울시설공단 버스 공영차고지 현황                           → 01_원천데이터/차고지/
  4) 국토교통부 최빈환승정류장, 서울 월별 (2023-01 ~ 지난달)      → 01_원천데이터/환승_최빈정류장_국토부/
  5) 서울시 정류소정보, N버스 노선×정류소별 첫차 및 막차 예정시각     → 01_원천데이터/노선정류소/
     (2,264건이라 하루 950건까지만 받고, 다음 날 다시 실행하면 이어서 받습니다)
  6) 국토교통부 교통카드 3종(재차인원, 혼잡도, 경유정류장이용량), 서울 N노선, 2026-08~10 금, 토 및 수 밤
     → 01_원천데이터/국토부_교통카드/  (운영계정: 기능별 하루 100,000회 → 기능마다 모든 날짜를 받고 다음 기능으로(MOLIT_PAR=1이면 세 기능을 동시에), 금 및 토 밤 먼저.
        혼잡도는 API가 같은 행을 두 번 이상 주므로 한 번만 저장하고, 이미 받은 파일의 같은 행도 API 호출 없이 정리
        바꾸기 전 파일은 _이전판 폴더에 남김)

이미 받은 항목은 건너뜁니다. 결과 요약: 04_실행파일_메모/결과메모/api_collect_결과.txt
"""
import csv, json, os, re, shutil, threading, time, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, '01_원천데이터')
KEYFILE = os.path.join(BASE, 'api key.txt')
OUT = os.path.join(BASE, '04_실행파일_메모', '결과메모', 'api_collect_결과.txt')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
PAIRS = os.path.join(BASE, 'scripts', 'nbus_stop_pairs.csv')
STATE = os.path.join(BASE, 'scripts', 'api_collect_호출수.json')
DAILY_CAP = 950          # 기능별 하루 한도 1,000 중 여유를 남긴 값 (개발계정: 서울시 정류소정보 등)
MOLIT_CAP = 95000        # 국토부 3종: 운영계정(기능별 하루 100,000회) 중 여유를 남긴 값
MOLIT_ERR_MAX = int(os.environ.get('MOLIT_ERR_MAX', '200' if os.environ.get('MOLIT_FAST') == '1' else '12'))  # 한 조회의 오류 재시도 상한
MOLIT_QUERY_MAX = MOLIT_ERR_MAX + 30     # 한 조회(노선×자치구×날짜)의 호출 상한(실제는 1~2회): 응답이 이상해도 하루 한도를 다 쓰지 않게
MOLIT_TRIES = 2          # 0건이 온 날짜를 다시 받아 보는 실행 횟수(그 뒤로는 받은 것으로 침)
MOLIT_STOP = {}          # 기능별로 오늘 더 부르지 않는 이유: {기능: (날짜, 이유)}
MOLIT_AUTH = {}          # 키 및 권한 오류가 연달아 온 횟수(한 번은 1분 뒤 다시 확인)
STLOCK = threading.RLock()  # 국토부 세 기능을 동시에 받을 때 호출 기록을 지킴
MOLIT_FAST = os.environ.get('MOLIT_FAST') == '1'  # 오류가 확률적이니 한도까지 빠르게 다시 부름
MOLIT_RATE = float(os.environ.get('MOLIT_RATE', '1.5'))  # 세 기능 합쳐 초당 1~2회
RATE_LOCK, RATE_NEXT = threading.Lock(), [0.0]
MOLIT_HALT = [None]      # 키 및 권한 오류나 한도 초과 응답이 오면 세 기능 모두 중단(이유)
HALT_FILE = os.path.join(BASE, 'scripts', 'molit_중단_키권한.txt')   # 키 및 권한 오류가 나면 시각과 까닭을 적어 두는 파일


# 세 기능 합계 제한 대신 기능별 제한(하루 상한 9.5만 ÷ 86,400초 ≈ 1.1회): MOLIT_RATE_FN이 있으면 기능별
MOLIT_RATE_FN = float(os.environ.get('MOLIT_RATE_FN', '0') or 0)
RATE_NEXT_FN = {}
# 하루 한도를 몰아 써서 빨리 끝내기: 기능별 속도(예: MOLIT_RATE_MAP='재차인원:3,혼잡도:2')
MOLIT_RATE_MAP = {k: float(v) for k, v in (x.split(':') for x in os.environ.get('MOLIT_RATE_MAP', '').split(',') if ':' in x)}
# 응답이 느린 기능은 동시에 여러 조회(예: MOLIT_CONC='재차인원:2')
MOLIT_CONC = {k: int(v) for k, v in (x.split(':') for x in os.environ.get('MOLIT_CONC', '').split(',') if ':' in x)}


# MOLIT_BURST_UNTIL('YYYY-MM-DD HH:MM') 전까지는 그날 남은 한도를 자정까지 나눠 씀:
# 기능별 속도 = (하루 한도 - 오늘 쓴 수) ÷ 자정까지 남은 초(최소 MOLIT_RATE_FN, 최대 MOLIT_BURST_MAX)
MOLIT_BURST_UNTIL = os.environ.get('MOLIT_BURST_UNTIL', '')
MOLIT_BURST_MAX = float(os.environ.get('MOLIT_BURST_MAX', '9'))


def burst_rate(used):
    if not MOLIT_BURST_UNTIL:
        return 0
    end = datetime.strptime(MOLIT_BURST_UNTIL, '%Y-%m-%d %H:%M')
    now = datetime.now()
    if now >= end:
        return 0
    midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
    left = max(60.0, (min(end, midnight) - now).total_seconds())
    return min(MOLIT_BURST_MAX, max(MOLIT_RATE_FN, (MOLIT_CAP - used) / left))


def rate_wait(name=None, used=None):
    with RATE_LOCK:
        now = time.time()
        r = MOLIT_RATE_MAP.get(name, MOLIT_RATE_FN) if name else 0
        if name and used is not None:
            r = burst_rate(used) or r
        if r > 0:
            t = max(now, RATE_NEXT_FN.get(name, 0.0))
            RATE_NEXT_FN[name] = t + 1.0 / r
        else:
            t = max(now, RATE_NEXT[0])
            RATE_NEXT[0] = t + 1.0 / MOLIT_RATE
    if t > now:
        time.sleep(t - now)


SAVE_FAIL = [0]          # 호출 기록 파일 저장이 연달아 실패한 횟수
MOLIT_EMPTY = [0]        # 마지막으로 받은 날짜에서 두 번 불러도 0건인 조회(노선×자치구) 수
LOG = []
KEY = None


def log(s=''):
    s = mask(str(s))
    print(s, flush=True)
    LOG.append(s)


def mask(s):
    if KEY:
        s = s.replace(KEY, '***').replace(urllib.parse.quote(KEY, safe=''), '***')
    return s


def rel(p):
    return os.path.relpath(p, BASE)


def read_key():
    raw = open(KEYFILE, 'rb').read()
    txt = None
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    best = None
    for line in (txt or '').splitlines():
        if 'stcis' in line.lower():
            continue
        toks = re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', line)
        if toks:
            k = toks[-1]
            if re.fullmatch(r'[0-9a-fA-F]{64}', k):
                return k
            best = best or k
    return best


def get(url, tries=3):
    last = ''
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', 'replace')
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                time.sleep(3 * (i + 1))
                continue
            return e.code, body
        except Exception as e:
            last = f'{type(e).__name__}: {e}'
            time.sleep(3 * (i + 1))
    return None, last


def as_list(items):
    if isinstance(items, dict):
        items = items.get('item', [])
    if isinstance(items, dict):
        items = [items]
    return items if isinstance(items, list) else []


def find_key(o, key):
    """중첩된 JSON 어디에 있든 key의 첫 값을 찾음 (기관마다 응답 껍데기가 달라서)."""
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def parse_dg(body):
    """공공데이터포털 응답 → (resultCode, resultMsg, items, totalCount). JSON, XML 및 게이트웨이 오류문 모두 처리."""
    try:
        j = json.loads(body)
        rc, rm = find_key(j, 'resultCode'), find_key(j, 'resultMsg')
        if rc is None and isinstance(j, dict) and isinstance(j.get('Error'), dict):
            rc, rm = j['Error'].get('code'), j['Error'].get('message')
        items = find_key(j, 'items')
        items = as_list(items) if items is not None else as_list({'item': find_key(j, 'item')})
        try:
            tc = int(find_key(j, 'totalCount') or 0)
        except (TypeError, ValueError):
            tc = 0
        if rc is None and items:
            rc = '00'
        return str(rc), rm, items, tc
    except Exception:
        pass
    try:
        root = ET.fromstring(body)
        rc = root.findtext('.//resultCode') or root.findtext('.//returnReasonCode')
        rm = root.findtext('.//resultMsg') or root.findtext('.//returnAuthMsg') or root.findtext('.//errMsg')
        items = [{c.tag: (c.text or '').strip() for c in it} for it in root.iter('item')]
        tc = int(root.findtext('.//totalCount') or 0)
        return str(rc), rm, items, tc
    except Exception:
        return None, body[:200].replace('\n', ' '), [], 0


def ok_code(rc):
    return str(rc) in ('00', '0', '000', '200')


def write_csv(path, rows, lead=()):
    keys = list(lead)
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


# ---- 1) ASOS
def asos():
    d0, d1 = date(2024, 9, 1), date.today() - timedelta(days=1)
    folder = os.path.join(RAW, '기상_ASOS')
    os.makedirs(folder, exist_ok=True)
    have = [f for f in os.listdir(folder) if f.startswith('ASOS_서울108_시간자료_') and f.endswith('.csv')]
    if have:
        log(f'[1 ASOS] 이미 있음 → 건너뜀 ({have[0]})')
        return
    rows, calls, bad = [], 0, []
    m = date(d0.year, d0.month, 1)
    while m <= d1:
        nm = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        s, e = max(m, d0), min(nm - timedelta(days=1), d1)
        page, got = 1, 0
        while True:
            q = urllib.parse.urlencode({'pageNo': page, 'numOfRows': 999, 'dataType': 'JSON', 'dataCd': 'ASOS',
                                        'dateCd': 'HR', 'startDt': f'{s:%Y%m%d}', 'startHh': '00',
                                        'endDt': f'{e:%Y%m%d}', 'endHh': '23', 'stnIds': '108'})
            code, body = get(f'http://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList?serviceKey={KEY}&{q}')
            calls += 1
            rc, rm, items, tc = parse_dg(body)
            if not ok_code(rc):
                bad.append(f'{m:%Y-%m} {code} {rc} {rm}')
                break
            rows += items
            got += len(items)
            if got >= tc or not items:
                break
            page += 1
            time.sleep(0.3)
        m = nm
        time.sleep(0.3)
    if not rows:
        log(f'[1 ASOS] 실패: 호출 {calls}회, 첫 오류: {bad[:1]}')
        return
    fn = os.path.join(folder, f'ASOS_서울108_시간자료_{d0:%Y%m%d}_{d1:%Y%m%d}.csv')
    write_csv(fn, rows, lead=('tm', 'stnId', 'stnNm', 'ta', 'rn', 'ws', 'hm', 'dsnw', 'dc10Tca'))
    log(f'[1 ASOS] {len(rows):,}행 저장 → {rel(fn)}  (호출 {calls}회{", 오류 " + str(len(bad)) + "개월" if bad else ""})')
    for b in bad[:5]:
        log(f'    오류: {b}')


# ---- 2) 특일
def holidays():
    folder = os.path.join(RAW, '달력_특일')
    os.makedirs(folder, exist_ok=True)
    fn = os.path.join(folder, '특일_공휴일_2024_2027.csv')
    if os.path.exists(fn):
        log(f'[2 특일] 이미 있음 → 건너뜀 ({rel(fn)})')
        return
    rows, calls, bad = [], 0, []
    for y in range(2024, 2028):
        for mth in range(1, 13):
            code, body = get('http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo'
                             f'?serviceKey={KEY}&solYear={y}&solMonth={mth:02d}&numOfRows=50&_type=json')
            calls += 1
            rc, rm, items, tc = parse_dg(body)
            if not ok_code(rc):
                bad.append(f'{y}-{mth:02d} {code} {rc} {rm}')
                if len(bad) >= 6 and not rows:
                    break
                continue
            rows += items
            time.sleep(0.2)
        if len(bad) >= 6 and not rows:
            break
    if not rows:
        log(f'[2 특일] 실패: 호출 {calls}회, 첫 오류: {bad[:1]}')
        return
    write_csv(fn, rows, lead=('locdate', 'dateName', 'isHoliday', 'dateKind', 'seq'))
    log(f'[2 특일] {len(rows)}건 저장 → {rel(fn)}  (호출 {calls}회{", 빈 달/오류 " + str(len(bad)) if bad else ""})')


# ---- 3) 공영차고지
def garages():
    folder = os.path.join(RAW, '차고지')
    os.makedirs(folder, exist_ok=True)
    fn = os.path.join(folder, f'서울시설공단_버스공영차고지_API_{date.today():%Y%m%d}.csv')
    have = [f for f in os.listdir(folder) if f.startswith('서울시설공단_버스공영차고지_API_')]
    if have:
        log(f'[3 공영차고지] 이미 있음 → 건너뜀 ({have[0]})')
        return
    code, body = get(f'http://apis.data.go.kr/B553774/Publicgarage/getPublicgarageQry?serviceKey={KEY}&pageNo=1&numOfRows=200')
    rc, rm, items, tc = parse_dg(body)
    if not ok_code(rc) or not items:
        log(f'[3 공영차고지] 실패: HTTP {code} / {rc} / {rm}')
        return
    write_csv(fn, items, lead=('num', 'name', 'location', 'tel', 'cnt', 'parking', 'building', 'cng', 'green'))
    log(f'[3 공영차고지] {len(items)}곳 저장 → {rel(fn)}')


# ---- 4) 최빈환승정류장
def frequent_transfer():
    folder = os.path.join(RAW, '환승_최빈정류장_국토부')
    os.makedirs(folder, exist_ok=True)
    have = [f for f in os.listdir(folder) if f.startswith('최빈환승정류장_월별_서울_')]
    if have:
        log(f'[4 최빈환승] 이미 있음 → 건너뜀 ({have[0]})')
        return
    today = date.today()
    last = date(today.year, today.month, 1) - timedelta(days=1)
    yms, y, m = [], 2023, 1
    while (y, m) <= (last.year, last.month):
        yms.append(f'{y}{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    cands, rows, calls, months_ok, notes, notes_saved = ['11', '1100000000', '11000'], [], 0, [], [], []
    fails = 0
    for ym in reversed(yms):           # 최근 달부터
        done = False
        for c in list(cands):
            page, got = 1, 0
            while True:
                code, body = get('https://apis.data.go.kr/1613000/MostFrequentTransferStopData/getMostFrequentTransferStopDataMonthly'
                                 f'?serviceKey={KEY}&pageNo={page}&numOfRows=1000&dataType=JSON&opr_ym={ym}&ctpv_cd={c}')
                calls += 1
                rc, rm, items, tc = parse_dg(body)
                if code is None:                 # 응답 없음(시간 초과 등): 오늘은 여기서 멈춤
                    log(f'[4 최빈환승] {ym} 응답 없음({body[:60]}) → 오늘은 중단, 다음 실행 때 다시 시도')
                    fails = 99
                    break
                if not ok_code(rc):
                    if str(rc) == 'None' and not notes_saved:
                        with open(os.path.join(folder, '_응답견본_확인용.txt'), 'w', encoding='utf-8') as fh:
                            fh.write(mask(f'HTTP {code}\n{body[:3000]}'))
                        notes_saved.append(1)
                    break
                rows += items
                got += len(items)
                if got >= tc or not items:
                    break
                page += 1
            if ok_code(rc):
                cands = [c] + [x for x in cands if x != c]      # 통한 시도코드 형식을 다음 달부터 먼저 사용
                if got:
                    months_ok.append(ym)
                done = True
                break
            if str(rc) == '50':          # 자료 없음
                done = True
                break
            if fails >= 99:
                break
        print(f'   최빈환승 {ym}: 누적 {len(rows):,}행, 호출 {calls}회', flush=True)
        if fails >= 99:
            break
        if not done:
            fails += 1
            notes.append(f'{ym} {code} {rc} {rm}')
        else:
            fails = 0
        if fails >= 12:
            break
        time.sleep(0.2)
    if fails >= 99:
        return                           # 중간에 멈춘 날은 저장하지 않음(다음 실행 때 처음부터 다시 받음)
    if not rows:
        log(f'[4 최빈환승] 받은 자료 없음: 호출 {calls}회, 메시지: {notes[:2]}')
        return
    a, b = min(months_ok), max(months_ok)
    fn = os.path.join(folder, f'최빈환승정류장_월별_서울_{a}_{b}.csv')
    write_csv(fn, rows, lead=('opr_ym', 'ctpv_nm', 'sgg_cd', 'sgg_nm', 'sttn_id', 'sttn_nm', 'prrty_rnk', 'trnf_pasg_cnt', 'tie_yn'))
    log(f'[4 최빈환승] {len(rows):,}행 ({len(months_ok)}개월 {a}~{b}) 저장 → {rel(fn)}  (호출 {calls}회)')


# ---- 5) N버스 정류소별 첫차 및 막차
def load_state():
    try:
        return json.load(open(STATE, encoding='utf-8'))
    except Exception:
        return {}


def save_state(st):
    with STLOCK:
        _save_state(st)


def _save_state(st):
    """호출 기록을 임시 파일에 다 쓴 뒤 바꿔치기: 쓰는 도중 창이 닫혀도 기록 파일이 깨지지 않게"""
    tmp = STATE + '.tmp'
    for i in range(3):
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(st, f, ensure_ascii=False)
            os.replace(tmp, STATE)
            SAVE_FAIL[0] = 0
            return
        except OSError:          # 백신이나 색인 프로그램이 잠깐 잡고 있을 때 → 조금 뒤 다시
            time.sleep(0.5 * (i + 1))
    SAVE_FAIL[0] += 1
    if SAVE_FAIL[0] in (1, 10, 100):
        log(f'[호출 기록] {rel(STATE)} 저장 실패가 {SAVE_FAIL[0]}번 이어짐: 파일을 연 프로그램이 있으면 닫아 주세요')
    if SAVE_FAIL[0] >= 200:
        raise RuntimeError('호출 기록 파일을 계속 저장하지 못해 멈춤')


def bump_state(st, name, n=1):
    with STLOCK:
        d = date.today().isoformat()
        st.setdefault(d, {})
        st[d][name] = st[d].get(name, 0) + n
        keep = (date.today() - timedelta(days=7)).isoformat()
        save_state({k: v for k, v in st.items() if k.startswith('molit_') or k >= keep})


def bustime():
    if not os.path.exists(PAIRS):
        log('[5 첫차, 막차] scripts/nbus_stop_pairs.csv 가 없어 건너뜀')
        return
    folder = os.path.join(RAW, '노선정류소')
    os.makedirs(folder, exist_ok=True)
    fn = os.path.join(folder, 'N버스_정류소별_첫막차예정_API.csv')
    pairs = list(csv.DictReader(open(PAIRS, encoding='utf-8-sig')))
    done = set()
    header = None
    if os.path.exists(fn) and os.path.getsize(fn) > 0:
        with open(fn, encoding='utf-8-sig', newline='') as f:
            rd = csv.DictReader(f)
            header = rd.fieldnames
            for r in rd:
                done.add((r['route_id'], r['ars']))
    todo = [p for p in pairs if (p['route_id'], p['ars']) not in done]
    st = load_state()
    used = st.get(date.today().isoformat(), {}).get('bustime', 0)
    room = max(0, DAILY_CAP - used)
    if not todo:
        log(f'[5 첫차, 막차] 전체 {len(pairs):,}건 완료 상태 → 건너뜀 ({rel(fn)})')
        return
    if room == 0:
        log(f'[5 첫차, 막차] 오늘 호출 한도(950회)를 이미 사용함. 내일 다시 실행하면 이어받습니다 (남은 {len(todo):,}건)')
        return
    base_cols = ['route', 'route_id', 'ars', 'stop_name', 'seq', 'n_routes', 'status', 'firstBusTm', 'lastBusTm',
                 'firstLowTm', 'lastLowTm', 'busRouteNm', 'stationNm']
    f = open(fn, 'a', encoding='utf-8' if header else 'utf-8-sig', newline='')
    w = csv.DictWriter(f, fieldnames=header or base_cols + ['extra_json'], extrasaction='ignore')
    if not header:
        w.writeheader()
    n_ok = n_none = n_err = 0
    stop_reason = ''
    try:
        for i, p in enumerate(todo[:room]):
            code, body = get('http://ws.bus.go.kr/api/rest/stationinfo/getBustimeByStation'
                             f'?serviceKey={KEY}&arsId={p["ars"]}&busRouteId={p["route_id"]}&resultType=json')
            bump_state(st, 'bustime')
            hc, hm, items = None, None, []
            try:
                j = json.loads(body)
                h = j.get('msgHeader') or {}
                hc, hm = str(h.get('headerCd')), h.get('headerMsg')
                items = (j.get('msgBody') or {}).get('itemList') or []
                if isinstance(items, dict):
                    items = [items]
            except Exception:
                hm = body[:160].replace('\n', ' ')
            if hc == '0' and items:
                it = next((x for x in items if str(x.get('busRouteId')) == p['route_id']), items[0])
                row = dict(p, status='정상', **{k: it.get(k) for k in base_cols[7:]})
                row['extra_json'] = json.dumps({k: v for k, v in it.items() if k not in base_cols}, ensure_ascii=False)
                w.writerow(row)
                n_ok += 1
            elif hc == '4' or (hc == '0' and not items):
                w.writerow(dict(p, status='결과없음'))
                n_none += 1
            else:
                n_err += 1
                txt = f'{hc} {hm}'.upper()
                if 'LIMITED' in txt or 'NOT REGISTERED' in txt or 'NOT_REGISTERED' in txt or code in (401, 403):
                    stop_reason = mask(f'HTTP {code} / {hc} / {hm}')
                    break
            if i % 100 == 99:
                f.flush()
                print(f'    … {i + 1}/{min(len(todo), room)}', flush=True)
            time.sleep(0.15)
    finally:
        f.close()
    left = len(todo) - n_ok - n_none
    log(f'[5 첫차, 막차] 이번 실행 정상 {n_ok}, 결과없음 {n_none}, 오류 {n_err} → {rel(fn)}  (남은 {left:,}건'
        + (': 내일 다시 실행하면 이어받기)' if left else ', 완료)'))
    if stop_reason:
        log(f'    중단 사유: {stop_reason}')


# ---- 6) 국토부 교통카드: N노선 재차인원, 혼잡도 및 경유정류장 이용량
MOLIT = 'https://apis.data.go.kr/1613000/'
MOLIT_APIS = [('재차인원', 'NumberofOnBoardPassengersbyRoute/getNumberofOnBoardPassengersbyRoute'),
              ('혼잡도', 'RouteCongestionLevel/getRouteCongestionLevel'),
              ('경유정류장이용량', 'RoutebyStopTripVolume/getDailyRoutebyStopTripVolume')]
SEOUL_SGG = ['11110', '11140', '11170', '11200', '11215', '11230', '11260', '11290', '11305', '11320', '11350', '11380',
             '11410', '11440', '11470', '11500', '11530', '11545', '11560', '11590', '11620', '11650', '11680', '11710', '11740']
MOLIT_MAP = os.path.join(BASE, 'scripts', 'molit_N노선_시군구.csv')
MOLIT_DIR = os.path.join(RAW, '국토부_교통카드')


def molit_dates():
    """비교 기간(2026-08~10)의 금, 토 및 수요일 밤, 최근 것부터 (금 및 토를 먼저).
    환경 변수로 기간을 넓힐 수 있음: MOLIT_FROM 및 MOLIT_TO(YYYYMMDD), MOLIT_DAYS='all'이면 모든 요일(기본은 금, 토 및 수요일)."""
    d_to = datetime.strptime(os.environ.get('MOLIT_TO', '20261031'), '%Y%m%d').date()
    d_from = datetime.strptime(os.environ.get('MOLIT_FROM', '20260801'), '%Y%m%d').date()
    wd = tuple(range(7)) if os.environ.get('MOLIT_DAYS') == 'all' else (4, 5, 2)
    out, d = [], d_to
    while d >= d_from:
        if d.weekday() in wd:
            out.append(d)
        d -= timedelta(days=1)
    out.sort(key=lambda x: (x.weekday() not in (4, 5), -x.toordinal()))   # 금 및 토 먼저(최근부터), 그다음 나머지 요일(최근부터)
    return [x.strftime('%Y%m%d') for x in out]


def molit_page(op, params, st, name):
    today = date.today().isoformat()
    if MOLIT_STOP.get(name, ('',))[0] == today or MOLIT_HALT[0]:
        return 'cap', [], 0
    used = st.get(today, {}).get(name, 0)
    if used >= MOLIT_CAP:
        MOLIT_STOP[name] = (today, f'이 스크립트의 하루 한도({MOLIT_CAP:,}회) 도달')
        return 'cap', [], 0
    q = urllib.parse.urlencode(params)
    rate_wait(name, used)
    code, body = get(f'{MOLIT}{op}?serviceKey={KEY}&dataType=JSON&{q}')
    bump_state(st, name)
    rc, rm, items, tc = parse_dg(body)
    if ok_code(rc) and items:
        MOLIT_AUTH[name] = 0
        return 'ok', items, tc
    if str(rc) in ('03', '50') or 'NO_DATA' in f'{rm}'.upper() or ok_code(rc):
        MOLIT_AUTH[name] = 0
        return 'nodata', [], 0
    txt = f'{rc} {rm} {(body or "")[:300]}'.upper()
    if code == 429 or str(rc) == '23' or 'PER_SECOND' in txt:
        return 'slow', [], 0                 # 초당 호출이 많다는 응답 → 쉬었다가 다시
    if str(rc) == '22' or 'LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS' in txt:
        MOLIT_STOP[name] = (today, mask(f'하루 호출 한도 초과: HTTP {code} / {rc} / {rm}')[:160])
        MOLIT_HALT[0] = f'{name} 한도 초과 응답'
        log(f'[6 국토부] {name} 한도 초과 응답 → 오늘은 세 기능 모두 중단')
        return 'cap', [], 0
    if (str(rc) in ('20', '30', '31', '32', '33') or code in (401, 403)
            or 'NOT REGISTERED' in txt or 'NOT_REGISTERED' in txt):
        MOLIT_AUTH[name] = MOLIT_AUTH.get(name, 0) + 1
        if MOLIT_AUTH[name] >= 2:            # 1분 뒤 다시 물어도 같으면 키 및 권한 문제 → 오늘은 이 기능 그만
            MOLIT_STOP[name] = (today, mask(f'키, 권한 오류: HTTP {code} / {rc} / {rm}')[:160])
            MOLIT_HALT[0] = f'{name} 키, 권한 오류'
            log(f'[6 국토부] {name} 키, 권한 오류 → 세 기능 모두 중단, 까닭은 {rel(HALT_FILE)}에 남김')
            with open(HALT_FILE, 'w', encoding='utf-8') as f:
                f.write(f'{datetime.now():%Y-%m-%d %H:%M} {MOLIT_STOP[name][1]}\n키와 권한을 확인한 뒤 이 파일은 지워도 됨\n')
            return 'cap', [], 0
        time.sleep(60)
        return 'error', [], 0
    return 'error', [], 0


def molit_query(op, name, st, params):
    """한 조회(노선×자치구×날짜)를 쪽마다 받음. API가 같은 행을 두 번 이상 주는 일이 있어 같은 행은 한 번만 남김.
    반환: (상태 'ok' | 'cap' | 'failed', 행 목록, 전체 건수, 받은 행 수(겹친 행 포함))"""
    uniq, seen, got, tc_max, calls, slow_n, page, errs = [], set(), 0, 0, 0, 0, 1, 0
    while True:
        if calls >= MOLIT_QUERY_MAX:
            return 'failed', uniq, tc_max, got     # 응답이 이상함 → 이 날짜는 다음 실행 때 다시
        s, items, tc = molit_page(op, dict(params, pageNo=page, numOfRows=1000), st, name)
        calls += 1
        if s == 'cap':
            return 'cap', uniq, tc_max, got
        if s == 'slow':
            slow_n += 1
            if slow_n >= 8:
                MOLIT_STOP[name] = (date.today().isoformat(), '초당 호출 제한 응답이 계속됨')
                return 'cap', uniq, tc_max, got
            time.sleep(10)
            continue
        if s == 'error':                 # 다시 시도. 서버가 같은 요청에 04를 들쭉날쭉 줘서 12번까지(대기 최대 20초)
            errs += 1
            if errs >= MOLIT_ERR_MAX:
                return 'failed', uniq, tc_max, got
            time.sleep(0 if MOLIT_FAST else min(3 * errs, 20))   # MOLIT_FAST=1이면 rate_wait가 간격을 지킴
            continue
        got += len(items)
        fresh = 0
        for it in items:
            k = json.dumps(it, sort_keys=True, ensure_ascii=False)
            if k not in seen:
                seen.add(k)
                uniq.append(it)
                fresh += 1
        if s == 'ok':
            tc_max = max(tc_max, int(tc or 0))
        if s != 'ok' or len(items) < 1000:
            break
        if page > 1 and fresh == 0:
            break                        # 같은 쪽이 되풀이됨(쪽 번호를 무시하는 응답)
        if tc_max and got >= tc_max:
            break                        # 전체 건수만큼 받음
        page += 1
    return 'ok', uniq, tc_max, got


def molit_fetch_day(op, name, st, pairs, d):
    """하루치(N노선×자치구 전부). 반환: (상태, 행 목록, 겹친 행 수, 전체 건수보다 덜 받은 행 수)"""
    rows, dup_n, short_n, empty = [], 0, 0, []
    # 받은 조각(노선×자치구)을 바로 디스크에 적어 두고, 창이 닫혀도 다음 실행 때 이어 받음
    pfn = os.path.join(MOLIT_DIR, '_조각', f'{name}_{d}.jsonl')
    pieces = {}
    if os.path.exists(pfn):
        with open(pfn, encoding='utf-8') as f:
            for line in f:
                try:
                    j = json.loads(line)
                    pieces[j['k']] = j
                except (ValueError, KeyError):
                    pass                 # 쓰다 끊긴 마지막 줄은 버림(그 조각만 다시 받음)
    os.makedirs(os.path.dirname(pfn), exist_ok=True)
    conc = max(1, MOLIT_CONC.get(name, 1))
    plock = threading.Lock()

    def one(rnd, rte_id, sgg):
        pk = f'{rte_id}_{sgg}_{rnd}'
        if pk in pieces:
            j = pieces[pk]
            return 'ok', j['rows'], j['tc'], j['got']
        r = molit_query(op, name, st, {'ctpv_cd': '11', 'sgg_cd': sgg, 'rte_id': rte_id, 'opr_ymd': d})
        if r[0] == 'ok':
            with plock, open(pfn, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'k': pk, 'rows': r[1], 'tc': r[2], 'got': r[3]}, ensure_ascii=False) + '\n')
        return r

    for rnd in (0, 1):                   # 0: 모든 조회, 1: 0건이 온 조회만 한 번 더(잠깐 비는 응답 대비)
        todo, empty = (pairs if rnd == 0 else empty), []
        if conc > 1:                     # 동시에 conc개씩 부르고, 결과는 원래 순서대로 합침
            ex = ThreadPoolExecutor(max_workers=conc)
            futs = [ex.submit(one, rnd, rte_id, sgg) for rte_id, sgg in todo]
            results = (f.result() for f in futs)
        else:
            ex, futs = None, []
            results = (one(rnd, rte_id, sgg) for rte_id, sgg in todo)
        for (rte_id, sgg), (s, uniq, tc, got) in zip(todo, results):
            if s != 'ok':
                if ex:
                    for f in futs:
                        f.cancel()       # 아직 시작 안 한 조회는 취소(돌던 것은 끝나면 조각으로 남음)
                    ex.shutdown(wait=True)
                return s, rows, dup_n, short_n
            if not uniq:
                empty.append((rte_id, sgg))
            dup_n += got - len(uniq)
            short_n += max(0, tc - got)  # 겹친 행은 빼지 않고 센 '덜 받은 행'(실제로는 0이어야 함)
            rows += uniq
            if not ex:
                time.sleep(0.05)
        if ex:
            ex.shutdown(wait=True)
        if not empty or len(empty) == len(pairs):
            break                        # 빈 조회가 없거나, 하루 전체가 0건(그건 날짜 단위로 다시 시도)
    MOLIT_EMPTY[0] = len(empty)
    seen, uniq_rows = set(), []      # 조각끼리 겹친 행도 한 번만 남김
    for r in rows:
        k = json.dumps(r, sort_keys=True, ensure_ascii=False)
        if k not in seen:
            seen.add(k)
            uniq_rows.append(r)
    dup_n += len(rows) - len(uniq_rows)
    return 'ok', uniq_rows, dup_n, short_n


def write_csv_safe(path, rows):
    """임시 파일에 다 쓴 뒤 바꿔치기: 중간에 창이 닫혀도 반쯤 쓴 파일이 남지 않게"""
    tmp = path + '.tmp'
    write_csv(tmp, rows)
    try:
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)               # 바꿔치기를 못 했으면 임시 파일을 치우고(원래 파일은 그대로) 알림
        except OSError:
            pass
        raise


def backup_once(path):
    """바꾸기 전 파일을 _이전판 폴더에 한 번만 복사(처음 것을 지킴)"""
    bak = os.path.join(MOLIT_DIR, '_이전판', os.path.basename(path))
    if not os.path.exists(bak):
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        shutil.copy2(path, bak + '.tmp')     # 복사 도중 창이 닫혀도 반쪽 백업이 '이미 있음'으로 남지 않게
        os.replace(bak + '.tmp', bak)


def molit_dedupe_old(st):
    """이미 받은 파일에 남은 같은 행(API가 두 번 이상 준 행)을 API 호출 없이 한 번만 남김"""
    did = set(st.get('molit_dedup_checked', []))
    fixed = []
    for name, _ in MOLIT_APIS:
        for d in st.get(f'molit_done_{name}', []):
            fn = os.path.join(MOLIT_DIR, f'국토부_{name}_N노선_{d}.csv')
            key = f'{name}_{d}'
            if key in did or not os.path.exists(fn):
                continue
            try:
                with open(fn, encoding='utf-8-sig', newline='') as f:
                    rows = list(csv.DictReader(f))
                seen, uniq = set(), []
                for r in rows:
                    k = tuple(r.items())
                    if k not in seen:
                        seen.add(k)
                        uniq.append(r)
                if len(uniq) < len(rows):
                    backup_once(fn)
                    write_csv_safe(fn, uniq)
                    fixed.append(f'{name} {d}: {len(rows):,}→{len(uniq):,}')
                did.add(key)
            except Exception as e:       # 잠긴 파일, 엑셀에서 다시 저장한 파일(cp949) 및 칸 수가 다른 줄 → 그 파일만 건너뜀
                log(f'[6 국토부] {rel(fn)} 정리를 건너뜀({type(e).__name__}): 엑셀 등에서 열었거나 바꾼 파일이면 닫고 다시 실행')
    st['molit_dedup_checked'] = sorted(did)
    save_state(st)
    if fixed:
        log(f'[6 국토부] 이전에 받은 파일의 같은 행 정리 {len(fixed)}개(바꾸기 전 파일은 {rel(os.path.join(MOLIT_DIR, "_이전판"))}): '
            + ', '.join(fixed[:8]) + (' …' if len(fixed) > 8 else ''))


def flush_out(extra=''):
    """결과 메모를 중간중간 써 둠(창을 중간에 닫아도 여기까지 남게)"""
    try:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write('\n'.join(LOG + ([extra] if extra else [])) + '\n')
    except OSError:
        pass


def molit():
    os.makedirs(MOLIT_DIR, exist_ok=True)
    st = load_state()
    # (1) N노선 국토부 노선ID와 지나는 자치구 찾기 (재차인원 하루치를 자치구별로 훑음, 한 번만)
    found = {}
    if os.path.exists(MOLIT_MAP):
        for r in csv.DictReader(open(MOLIT_MAP, encoding='utf-8-sig')):
            found[(r['rte_id'], r['sgg_cd'])] = r
    done_sgg = set(st.get('molit_map_sgg', []))
    if len(done_sgg) < len(SEOUL_SGG):
        name, op = MOLIT_APIS[0]
        for sgg in SEOUL_SGG:
            if sgg in done_sgg:
                continue
            page, got, complete, errs = 1, 0, False, 0
            while True:
                s, items, tc = molit_page(op, {'pageNo': page, 'numOfRows': 1000, 'ctpv_cd': '11', 'sgg_cd': sgg,
                                              'opr_ymd': '20261031'}, st, name)
                if s == 'cap':
                    break
                if s == 'slow':                  # 초당 호출 제한 → 쉬었다가 같은 쪽 다시
                    time.sleep(10)
                    continue
                if s == 'error':                 # 응답 오류 및 시간 초과 → 같은 쪽 다시, 3번 넘으면 이 자치구는 다음 실행 때
                    errs += 1
                    if errs >= 3:
                        break
                    time.sleep(5 * errs)
                    continue
                for it in items:
                    nm = str(it.get('rte_nm', ''))
                    if re.match(r'^N\d', nm) or '심야' in nm:
                        k = (str(it.get('rte_id')), sgg)
                        found.setdefault(k, {'rte_id': k[0], 'rte_nm': nm, 'sgg_cd': sgg, 'sgg_nm': it.get('sgg_nm', ''), 'rows': 0})
                        found[k]['rows'] = int(found[k]['rows']) + 1
                got += len(items)
                if s != 'ok' or got >= int(tc or 0):
                    complete = True
                    break
                page += 1
                time.sleep(0.1)
            if not complete:
                if s == 'cap':
                    log(f'[6 국토부] 노선 찾기: 오늘 {name} 호출 한도 도달, 다음 실행 때 이어서 ({len(done_sgg)}/25개 자치구 완료)')
                    break
                log(f'[6 국토부] 노선 찾기: 자치구 {sgg} 응답 오류 반복, 다음 실행 때 다시')
                continue
            print(f'   국토부 노선 찾기 {sgg}: {page}쪽, N노선 누적 {len({k[0] for k in found})}개', flush=True)
            done_sgg.add(sgg)
            st['molit_map_sgg'] = sorted(done_sgg)
            save_state(st)
            write_csv(MOLIT_MAP, list(found.values()), lead=('rte_id', 'rte_nm', 'sgg_cd', 'sgg_nm', 'rows'))
        if len(done_sgg) < len(SEOUL_SGG):
            return
        log(f'[6 국토부] N노선 노선ID×자치구 {len(found)}쌍 확인 → {rel(MOLIT_MAP)}')
    pairs = sorted(found)
    # (2) 이미 받은 파일의 같은 행 정리(API 호출 없음)
    molit_dedupe_old(st)
    # (3) 날짜별 수집 (운영계정): 기능마다 모든 날짜를 차례로(MOLIT_PAR=1이면 세 기능을 동시에, 금 및 토 밤 먼저)
    os.makedirs(MOLIT_DIR, exist_ok=True)
    cnt = {name: {'new': 0, 'rows': 0, 'dup': 0, 'short': [], 'empty': []} for name, _ in MOLIT_APIS}
    done = {name: set(st.get(f'molit_done_{name}', [])) for name, _ in MOLIT_APIS}
    tries = {name: dict(st.get(f'molit_try_{name}', {})) for name, _ in MOLIT_APIS}
    capped, t0 = set(), time.time()
    dates = molit_dates()

    def run_one(name, op):              # 기능 하나의 모든 날짜(MOLIT_PAR=1이면 기능마다 동시에): 하루 한도도 기능별
        for d in dates:
            if name in capped:
                return
            if d in done[name]:
                continue
            c = cnt[name]
            s, rows, dup_n, short_n = molit_fetch_day(op, name, st, pairs, d)
            if s == 'cap':
                capped.add(name)
                continue
            if s == 'failed':
                log(f'[6 국토부 {name}] {d} 응답 오류가 이어짐 → 이 날짜는 다음 실행 때 다시')
                continue
            fn = os.path.join(MOLIT_DIR, f'국토부_{name}_N노선_{d}.csv')
            tries[name][d] = tries[name].get(d, 0) + 1
            if not rows:
                c['empty'].append(d)
                if tries[name][d] < MOLIT_TRIES:          # 0건 → 다음 실행 때 한 번 더 받아 봄
                    with STLOCK:
                        st[f'molit_try_{name}'] = tries[name]
                        save_state(st)
                    continue
            else:
                try:
                    if os.path.exists(fn):
                        backup_once(fn)
                    write_csv_safe(fn, rows)
                except OSError as e:
                    log(f'[6 국토부 {name}] {d}: 파일을 쓰지 못해 건너뜀({type(e).__name__}): 엑셀 등에서 연 파일이면 닫고 다시 실행')
                    continue
            done[name].add(d)
            pfn = os.path.join(MOLIT_DIR, '_조각', f'{name}_{d}.jsonl')
            if os.path.exists(pfn):          # 조각이 쌓여 용량이 커지지 않게: 날짜 CSV가 제대로 저장된 걸 확인한 뒤 그 조각 파일은 지움
                try:
                    with open(fn, encoding='utf-8-sig') as f:
                        saved = sum(1 for _ in csv.reader(f)) - 1
                    if (not rows) or saved == len(rows):
                        os.remove(pfn)
                    else:
                        log(f'[6 국토부 {name}] {d}: CSV 행 수({saved:,})가 받은 행({len(rows):,})과 달라 조각 파일을 남김')
                except OSError:
                    pass
            with STLOCK:
                st[f'molit_done_{name}'] = sorted(done[name])
                st[f'molit_try_{name}'] = tries[name]
                save_state(st)
            c['new'] += 1
            c['rows'] += len(rows)
            c['dup'] += dup_n
            if short_n:
                c['short'].append(f'{d}({short_n:,})')
            print(f'   국토부 {name} {d}: {len(rows):,}행' + (f', 0건 조회 {MOLIT_EMPTY[0]}/{len(pairs)}' if MOLIT_EMPTY[0] and rows else '')
                  + (f', API가 두 번 이상 준 같은 행 {dup_n:,}개 뺌' if dup_n else '')
                  + (f', 전체 건수보다 {short_n:,}행 덜 받음' if short_n else ''), flush=True)
            flush_out(f'(진행 중 {datetime.now():%H:%M}) 국토부 ' + ', '.join(f'{n} {len(done[n])}/{len(molit_dates())}일' for n, _ in MOLIT_APIS)
                      + f': 시작 뒤 {int((time.time() - t0) // 60)}분')

    if os.environ.get('MOLIT_PAR') == '1':
        ths = [threading.Thread(target=run_one, args=(n, o), daemon=True) for n, o in MOLIT_APIS]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
    else:
        for n, o in MOLIT_APIS:
            run_one(n, o)
    for name, _ in MOLIT_APIS:
        c = cnt[name]
        left = len([x for x in molit_dates() if x not in done[name]])
        log(f'[6 국토부 {name}] 이번에 {c["new"]}일, {c["rows"]:,}행 저장 → {rel(MOLIT_DIR)}'
            + (f', API가 두 번 이상 준 같은 행 {c["dup"]:,}개는 한 번만 저장' if c['dup'] else '')
            + (f'  (남은 날짜 {left}일: 다음 실행 때 이어받기)' if left else f'  ({len(molit_dates())}일 모두 받음)'))
        if c['short']:
            log(f'    전체 건수보다 덜 받은 날짜(행): {", ".join(c["short"][:12])}' + (' …' if len(c['short']) > 12 else ''))
        if c['empty']:
            log(f'    0건이 온 날짜: {", ".join(c["empty"][:12])}' + (' …' if len(c['empty']) > 12 else '')
                + f' (같은 날짜가 {MOLIT_TRIES}번 0건이면 받은 것으로 침)')
        if MOLIT_STOP.get(name):
            log(f'    멈춘 까닭: {MOLIT_STOP[name][1]}')


def main():
    global KEY
    log(f'=== 공공데이터 API 수집  {datetime.now():%Y-%m-%d %H:%M} ===')
    if not os.path.exists(KEYFILE):
        log('api key.txt 파일이 없습니다.')
        return
    KEY = read_key()
    if not KEY:
        log('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return
    log(f'공공데이터포털 키 확인 ({len(KEY)}자)')
    steps = (asos, holidays, garages, bustime, molit, frequent_transfer)
    if os.environ.get('MOLIT_ONLY') == '1':   # 국토부 교통카드만 받기
        steps = (molit,)
    for fn in steps:   # 오래 걸릴 수 있는 최빈환승은 맨 뒤
        try:
            fn()
        except Exception as e:
            log(f'[{fn.__name__}] 예외: {type(e).__name__}: {e}')
        flush_out()                                       # 창을 중간에 닫아도 여기까지의 결과는 남김(잠겨 있으면 건너뜀)
    print(f'\n결과 저장: {OUT}')


if __name__ == '__main__':
    main()
