# -*- coding: utf-8 -*-
"""역 주변 정류소의 노선별 첫차 및 막차 예정 시각 받기: 서울시 정류소정보 getStationByUid

왜: 일반 버스까지 넣은 막차 뒤 공백(check_regular_bus_gap.py)은 TOPIS 운행횟수가 1시간 칸이라 범위로만 나온다.
    역 400m 안 정류소에 일반 버스가 몇 시 몇 분까지 오는지(막차 예정 시각)를 알면 범위를 좁힐 수 있다
    → 이 파일로 분 단위 공백을 낼 수 있다.
- 정류소 1곳 = 1회 호출로 그 정류소에 서는 모든 노선(일반, N, 경기 등)의 firstTm, lastTm, 배차(term) 및 방향을 받는다.
  주의(수집해 확인): 이 API의 firstTm, lastTm은 'HHMM' 꼴의 노선 기점 첫차 및 막차 출발 시각이라 정류소마다 같다
  (예: 643은 어느 정류소에서나 04:30 및 22:40). 정류소별 막차는 구간 운행시간(OA-21217)을 더해 추정해야 한다.
  도착정보(getArrInfoByRouteAll)와 한도가 따로라 N버스 로거를 돌린 다음 날에도 쓸 수 있다.
- 대상 역(02_가공데이터/막차계산기 파일로 고름):
  ① N버스만 보면 토요일 공백이 30분 이상인 역(토요일공백_자료별.csv, 자료 셋 중 하나라도)
  ② 일반 버스까지 넣어도 공백 상한이 0분보다 큰 역(토요일공백_일반버스포함.csv)
  ③ 시범 지역 역(압구정, 청담, 역삼, 논현, 잠원, 남태령, 복정)  ④ 643번 막차를 확인할 역(강남 및 신림)
  각 역 400m 안 정류소(OA-21231 정류장마스터)를 겹치지 않게 모아 ①→②→③→④ 순서로 받는다(약 450곳).
- 시각은 그날 운행표(평일, 토요일 및 휴일) 기준 '예정' 시각이다. 날 유형마다 따로 폴더에 받는다.
- 한도: 공공데이터포털 개발계정은 기능별 하루 1,000회. N버스 로거와 같은 호출수 파일에 'sta'로 더해 세고
  하루 800회까지만 쓴다(로거가 도착정보 한도에 닿으면 정류소 조회로 바꿔 쓰는 몫을 남김). 같은 날 다시 실행하면 이어받는다.
- 밤 22:00~06:00에는 실행하지 않는다(N버스 로거와 겹치지 않게). --test는 언제든 정류소 3곳만.
- 저장: 01_원천데이터/노선정류소/역주변_정류소_첫막차/<YYYYMMDD>_<평일|토요일|휴일>/
        정류소_노선별_첫막차.csv, 대상_정류소.csv, 응답원문.jsonl.gz, 기록_로그.txt (--test는 test_<날짜_시각> 폴더)
- 키는 api key.txt의 공공데이터포털 키(N버스 로거와 같은 방식으로 읽음)이며 화면 및 파일에 남기지 않는다.
옵션: --test 정류소 3곳만(동작 확인)   --cap N 오늘 정류소 조회 상한(기본 800)
"""
import csv, gzip, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, '01_원천데이터')
LINKDIR = os.path.join(BASE, '02_가공데이터', '막차계산기')
KEYFILE = os.path.join(BASE, 'api key.txt')
COUNTS = os.path.join(RAW, '실시간_N버스로그', '_호출수.json')     # N버스 로거와 같이 씀
OUT = os.path.join(RAW, '노선정류소', '역주변_정류소_첫막차')
WS = 'http://ws.bus.go.kr/api/rest/'
NEAR_M = 400
PILOT = ['압구정', '청담', '역삼', '논현', '잠원', '남태령', '복정']
SCENE = ['강남', '신림']                              # 643번 막차를 확인할 역
TEST_ST = ['남태령', '충무로', '청담']
COLS = ['stId', 'stNm', 'arsId', 'busRouteId', 'rtNm', 'busRouteAbrv', 'routeType', 'sectNm', 'adirection', 'nxtStn',
        'staOrd', 'firstTm', 'lastTm', 'term', 'nextBus']
KEY = None
LOGFILE = None


def arg(name, default):
    if name in sys.argv:
        try:
            return int(sys.argv[sys.argv.index(name) + 1])
        except (IndexError, ValueError):
            pass
    return default


CAP_STA = arg('--cap', 800)


def mask(s):
    s = str(s)
    if KEY:
        s = s.replace(KEY, '***').replace(urllib.parse.quote(KEY, safe=''), '***')
    return s


def log(s=''):
    s = mask(s)
    line = f'{datetime.now():%H:%M:%S} {s}' if s else ''
    print(line, flush=True)
    if LOGFILE:
        try:
            with open(LOGFILE, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except OSError:
            pass


def read_key():
    """nbus_logger.py와 같은 방식(공공데이터포털 키)"""
    raw = open(KEYFILE, 'rb').read()
    txt = ''
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    best = None
    for line in txt.splitlines():
        if 'stcis' in line.lower():
            continue
        toks = re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', line)
        if toks:
            if re.fullmatch(r'[0-9a-fA-F]{64}', toks[-1]):
                return toks[-1]
            best = best or toks[-1]
    return best


def counts():
    try:
        return json.load(open(COUNTS, encoding='utf-8'))
    except Exception:
        return {}


def add_count(op):
    c = counts()
    d = date.today().isoformat()
    c.setdefault(d, {})
    c[d][op] = c[d].get(op, 0) + 1
    keep = (date.today() - timedelta(days=10)).isoformat()
    try:
        os.makedirs(os.path.dirname(COUNTS), exist_ok=True)
        json.dump({k: v for k, v in c.items() if k >= keep}, open(COUNTS, 'w', encoding='utf-8'), ensure_ascii=False)
    except OSError:
        pass


def used(op):
    return counts().get(date.today().isoformat(), {}).get(op, 0)


def call(url):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:
        return None, f'{type(e).__name__}'


def parse(body):
    try:
        j = json.loads(body)
    except Exception:
        return None, 'PARSE', []
    h = j.get('msgHeader') or {}
    items = (j.get('msgBody') or {}).get('itemList') or []
    if isinstance(items, dict):
        items = [items]
    return j, str(h.get('headerCd')), items


def bad_reason(st, hc, body):
    """'key' = 키 문제, 'limit' = 한도 초과, '' = 그 밖의 오류(건너뛰고 계속)"""
    txt = mask(f'HTTP {st} / {hc} / {(body or "")[:120]}').upper()
    if 'NOT REGISTERED' in txt or 'NOT_REGISTERED' in txt or st in (401, 403):
        return 'key'
    if 'LIMITED' in txt:
        return 'limit'
    return ''


def day_type(d):
    """서울 시내버스 운행표 구분: '평일' / '토요일' / '휴일'(일요일 및 공휴일). 공휴일은 01_원천데이터/달력_특일"""
    hol = d.weekday() == 6
    folder = os.path.join(RAW, '달력_특일')
    for f in (sorted(os.listdir(folder)) if os.path.isdir(folder) and not hol else []):
        try:
            for r in csv.DictReader(open(os.path.join(folder, f), encoding='utf-8-sig')):
                if r.get('locdate') == d.strftime('%Y%m%d') and r.get('isHoliday') == 'Y':
                    hol = True
        except Exception:
            continue
    return '휴일' if hol else ('토요일' if d.weekday() == 5 else '평일')


def rd(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return list(csv.DictReader(raw.decode(enc).splitlines()))
        except UnicodeDecodeError:
            continue
    raise SystemExit(f'읽기 실패: {path}')


def dist_m(x1, y1, x2, y2):
    k = math.pi / 180
    a = math.sin((y2 - y1) * k / 2) ** 2 + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def num(s):
    try:
        return int(s)
    except (TypeError, ValueError):
        return None


def targets():
    """[(arsId, stId, 정류장명, 묶음, 가까운 역들, 거리m)]: ①→②→③, 각 역 안에서는 가까운 정류소부터"""
    g30, hi = {}, {}
    for r in rd(os.path.join(LINKDIR, '토요일공백_자료별.csv')):
        g = num(r.get('토요일_막차뒤_첫N버스까지(분)'))
        if g is not None and g >= 30:
            g30[r['역사명']] = max(g, g30.get(r['역사명'], 0))
    for r in rd(os.path.join(LINKDIR, '토요일공백_일반버스포함.csv')):
        h = num(r.get('일반버스포함_공백_상한(분)'))
        if h:
            hi[r['역사명']] = max(h, hi.get(r['역사명'], 0))
    order = [(s, '①') for s in sorted(g30, key=lambda s: -g30[s])]
    order += [(s, '②') for s in sorted(hi, key=lambda s: -hi[s]) if s not in g30]
    order += [(s, '③') for s in PILOT if s not in g30 and s not in hi]
    order += [(s, '④') for s in SCENE if s not in g30 and s not in hi and s not in PILOT]
    coord = {}
    for r in rd(os.path.join(LINKDIR, '지하철역_N버스_연계.csv')):
        if r.get('서울안') == 'Y' and r.get('경도') and r.get('위도'):
            coord.setdefault(r['역사명'], (float(r['경도']), float(r['위도'])))
    stops = [(s['정류장_번호'].strip(), s['정류장_ID'], s['정류장_명칭'], float(s['경도']), float(s['위도']))
             for s in rd(os.path.join(RAW, '마스터_TOPIS', 'OA-21231_정류장마스터.csv'))
             if s.get('경도') and s.get('위도') and s.get('정류장_번호', '').strip().strip('0')]
    out, seen, missing = {}, [], []
    for st, grp in order:
        if st not in coord:
            missing.append(st)
            continue
        x, y = coord[st]
        near = sorted((dist_m(a, b, x, y), ars, sid, nm) for ars, sid, nm, a, b in stops
                      if abs(a - x) < 0.006 and abs(b - y) < 0.005)
        for d, ars, sid, nm in near:
            if d > NEAR_M:
                break
            if ars not in out:
                out[ars] = [ars, sid, nm, grp, [st], round(d)]
                seen.append(ars)
            elif st not in out[ars][4]:
                out[ars][4].append(st)
    return [out[a][:4] + [', '.join(out[a][4]), out[a][5]] for a in seen], order, missing


def done_ids(path):
    if not os.path.exists(path):
        return set()
    return {r['조회_arsId'] for r in csv.DictReader(open(path, encoding='utf-8-sig'))}


def main():
    global KEY, LOGFILE
    test = '--test' in sys.argv
    now = datetime.now()
    if not test and (now.hour >= 22 or now.hour < 6):
        print('밤 22시~06시에는 실행하지 않습니다(N버스 로거와 겹치지 않게). 낮에 다시 실행해 주세요.')
        return
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return
    KEY = read_key()
    if not KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return
    dt_ = day_type(now.date())
    cap = 985 if test else CAP_STA                       # 동작 확인은 3회뿐이라 로거와 같은 상한(985)
    tg, order, missing = targets()
    if test:
        tg = [next(t for t in tg if s in t[4].split(', ')) for s in TEST_ST if any(s in t[4].split(', ') for t in tg)]
    folder = os.path.join(OUT, ('test_' + now.strftime('%Y%m%d_%H%M')) if test else f'{now:%Y%m%d}_{dt_}')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    log(f'=== 역 주변 정류소 첫차, 막차 받기 {"(동작 확인)" if test else ""}: {now:%Y-%m-%d}({"월화수목금토일"[now.weekday()]}, {dt_} 운행표) ===')
    log(f'대상 역 {len(order)}곳(① {sum(g == "①" for _, g in order)}, ② {sum(g == "②" for _, g in order)}, ③ {sum(g == "③" for _, g in order)}, ④ {sum(g == "④" for _, g in order)})'
        + (f', 좌표 없음 {", ".join(missing)}' if missing else '') + f' → 400m 안 정류소 {len(tg)}곳')
    with open(os.path.join(folder, '대상_정류소.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['순서', 'arsId', '정류장_ID', '정류장_명칭', '묶음', '가까운역', '가장가까운역까지(m)'])
        for i, t in enumerate(tg, 1):
            w.writerow([i] + t)
    tfile = os.path.join(folder, '정류소_노선별_첫막차.csv')
    todo = [t for t in tg if t[0] not in done_ids(tfile)]
    log(f'남은 정류소 {len(todo)}곳(오늘 정류소 조회 {used("sta")}/{cap})')
    stats = {'ok': 0, 'none': 0, 'err': 0, 'rows': 0}
    note = ''
    new_t = not os.path.exists(tfile)
    with open(tfile, 'a', encoding='utf-8-sig' if new_t else 'utf-8', newline='') as ft, \
            gzip.open(os.path.join(folder, '응답원문.jsonl.gz'), 'at', encoding='utf-8') as fr:
        w = csv.writer(ft)
        if new_t:
            w.writerow(['조회시각', '운행표', '조회_arsId'] + COLS)
        for k, (ars, sid, nm, grp, sts, d) in enumerate(todo):
            if used('sta') >= cap:
                note = f'오늘 정류소 조회가 상한({cap}회)에 닿아 멈춤: 같은 날 다시 실행하면 이어받고, 다른 날은 그날 운행표로 새 폴더에 받습니다.'
                break
            st, body = call(f'{WS}stationinfo/getStationByUid?serviceKey={KEY}&arsId={ars}&resultType=json')
            add_count('sta')
            j, hc, items = parse(body)
            stamp = f'{datetime.now():%Y-%m-%d %H:%M:%S}'
            if hc == '0' and items:
                for it in items:
                    w.writerow([stamp, dt_, ars] + [it.get(c, '') for c in COLS])
                fr.write(json.dumps({'t': stamp, 'arsId': ars, 'op': 'sta', 'resp': j}, ensure_ascii=False) + '\n')
                stats['ok'] += 1
                stats['rows'] += len(items)
            elif hc == '4' or (hc == '0' and not items):
                w.writerow([stamp, dt_, ars] + [''] * len(COLS))
                stats['none'] += 1
            else:
                stats['err'] += 1
                why = bad_reason(st, hc, body)
                if why:
                    note = ('키 문제로 멈춤: ' if why == 'key' else '정류소 조회 한도 초과 응답으로 멈춤: ') + mask(f'HTTP {st} / {hc}')
                    break
            if k % 50 == 49:
                ft.flush()
                log(f'  {k + 1}/{len(todo)} …')
            time.sleep(0.15)
    log(f"정상 {stats['ok']}곳({stats['rows']}줄), 결과없음 {stats['none']}, 오류 {stats['err']}: 오늘 정류소 조회 {used('sta')}회")
    if note:
        log(note)
    left = len([t for t in tg if t[0] not in done_ids(tfile)])
    log(('모두 받음' if not left else f'남은 정류소 {left}곳') + f' → {os.path.relpath(tfile, BASE)}')
    if test:
        log('동작 확인 끝. CSV에 노선마다 firstTm, lastTm이 들어 있는지 보세요.')


if __name__ == '__main__':
    main()
