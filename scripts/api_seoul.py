# -*- coding: utf-8 -*-
"""교통 API 자료 받기: python scripts/api_seoul.py로 실행
 1) 공공데이터포털 15157604 교통안전 신호등 실시간 정보: 서울 교차로가 들어 있는지 확인하고,
    들어 있으면 서울 교차로 맵 정보 전체와 신호 잔여시간 1회분(지금 시각)을 저장
 2) 서울 열린데이터광장 OA-21208 자치구별 도보 네트워크 공간정보(TbTraficWlkNet): 자치구별로 전부 저장
 3) 서울 열린데이터광장 OA-21209 대로변 횡단보도 위치정보(tbTraficCrsng): 전부 저장
 4) 국토부 재차인원 API를 자치구 없이 부를 수 있는지 1회 확인, 지하철 역별 시간대별 승하차(CardSubwayTime) 빠진 달
 5) TOPIS 최근 30일 API (OA-21217 구간운행시간, OA-21218 구간 승객수, OA-21219 승차, OA-21220 운행횟수):
    TOPIS_START(2026-12-02)부터 한 번, 데이터셋마다 30일치 전체를 한 파일로 (밤 기록기로 측정한 2026-11-26~28 밤 포함, 약 2시간.
    API가 쪽마다 순서를 바꿔 주면 빠진 행을 채우려고 다시 훑어서 더 걸림)
이미 받은 항목은 건너뜀(자치구, 날짜 단위로 이어받기). 키 값은 화면 및 결과 파일에 출력하지 않음.
결과 요약: 04_실행파일_메모\\결과메모\\api_seoul_결과.txt
"""
import csv, gzip, hashlib, json, os, re, sys, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api_collect as ac   # 공공데이터포털 키 읽기, 호출 및 응답 해석은 api_collect와 같은 방식

MEMO = os.path.join(ac.BASE, '04_실행파일_메모', '결과메모')
OUT = os.path.join(MEMO, 'api_seoul_결과.txt')
STAMP = date.today().strftime('%Y%m%d')
SEOUL = 'http://openapi.seoul.go.kr:8088/{key}/json/{svc}/{s}/{e}/{extra}'
GU = ['강남구', '강동구', '강북구', '강서구', '관악구', '광진구', '구로구', '금천구', '노원구', '도봉구', '동대문구', '동작구', '마포구',
      '서대문구', '서초구', '성동구', '성북구', '송파구', '양천구', '영등포구', '용산구', '은평구', '종로구', '중구', '중랑구']
SKEY = None


def mask(s):
    s = ac.mask(str(s))
    if SKEY:
        s = s.replace(SKEY, '***')
    return s


def log(s=''):
    s = mask(s)
    print(s, flush=True)
    ac.LOG.append(s)


def read_seoul_key():
    raw = open(ac.KEYFILE, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            txt = ''
    for line in txt.splitlines():
        if 'seoul' in line.lower() or '열린' in line:
            toks = re.findall(r'[A-Za-z0-9]{20,}', line)
            if toks:
                return toks[-1]
    return None


# ---- 1) 신호등 실시간 (공공데이터포털 15157604)
RTI = 'https://apis.data.go.kr/B551982/rti/'


def rti(op, page=1, rows=100, stdg='1100000000', **extra):
    q = {'serviceKey': ac.KEY, 'pageNo': page, 'numOfRows': rows, 'type': 'json'}
    if stdg:
        q['stdgCd'] = stdg
    q.update(extra)
    code, body = ac.get(RTI + op + '?' + urllib.parse.urlencode(q, safe='%'))
    rc, rm, items, tc = ac.parse_dg(body or '')
    return code, rc, rm, items, tc, body


def signals():
    folder = os.path.join(ac.RAW, '신호_교차로')
    os.makedirs(folder, exist_ok=True)
    have = [x for x in os.listdir(folder) if x.startswith('data.go.kr-15157604_교차로맵정보_서울_')]
    if have:
        log(f'[신호등] 서울 교차로 맵 이미 있음 → 건너뜀 ({have[0]}). 서울은 신호 잔여시간 미제공(2026-11-28 기준)')
        return
    # 전국 첫 페이지: 어떤 지자체가 들어 있는지
    code, rc, rm, items, tc, body = rti('crsrd_map_info', rows=1000, stdg=None)
    if not ac.ok_code(rc) and not items:
        log(f'[신호등] 교차로 맵 정보 호출 실패: HTTP {code} / {rc} {rm} / {mask((body or "")[:150])}')
        log('        (활용신청 승인 전이거나 키 문제일 수 있음: 승인 후 다시 실행)')
        return
    regions = {}
    for it in items:
        k = f"{it.get('stdgCd', '?')} {it.get('lclgvNm', it.get('stdgNm', ''))}".strip()
        regions[k] = regions.get(k, 0) + 1
    log(f'[신호등] 전국 교차로 {tc:,}곳, 첫 1,000곳의 지자체 분포: {dict(sorted(regions.items(), key=lambda x: -x[1])[:12])}')
    if items:
        log(f'        교차로 맵 항목: {list(items[0].keys())}')
    # 서울
    code, rc, rm, items, tc, body = rti('crsrd_map_info', rows=1000)
    log(f'[신호등] 서울(stdgCd=1100000000) 교차로 맵: {tc:,}곳 (HTTP {code} / {rc} {rm})')
    if tc > 0:
        rows_ = list(items)
        for p in range(2, (tc + 999) // 1000 + 1):
            c2, rc2, rm2, it2, _, _ = rti('crsrd_map_info', page=p, rows=1000)
            rows_ += it2
            time.sleep(0.2)
        path = os.path.join(folder, f'data.go.kr-15157604_교차로맵정보_서울_{STAMP}.csv')
        ac.write_csv(path, rows_)
        log(f'        저장 {len(rows_):,}행 → {ac.rel(path)}')
    # 신호 잔여시간: 서울 1회분
    code, rc, rm, items, tc, body = rti('tl_drct_info', rows=1000)
    log(f'[신호등] 서울 신호 잔여시간: {tc:,}건 (HTTP {code} / {rc} {rm})')
    if items:
        log(f'        신호 항목: {list(items[0].keys())}')
    if tc > 0:
        rows_ = list(items)
        for p in range(2, min((tc + 999) // 1000, 30) + 1):
            c2, rc2, rm2, it2, _, _ = rti('tl_drct_info', page=p, rows=1000)
            rows_ += it2
            time.sleep(0.2)
        now = datetime.now().strftime('%Y%m%d_%H%M')
        path = os.path.join(folder, f'data.go.kr-15157604_신호잔여시간_서울_{now}.csv')
        ac.write_csv(path, rows_)
        log(f'        저장 {len(rows_):,}행(받은 시각 {now}) → {ac.rel(path)}')
    if tc == 0:
        # 확인용: 전국에서 잔여시간을 주는 곳이 있는지, 교차로를 지정하면 서울도 나오는지
        c2, rc2, rm2, it2, tc2, _ = rti('tl_drct_info', rows=100, stdg=None)
        regs = {}
        for it in it2:
            k = f"{it.get('stdgCd', '?')} {it.get('lclgvNm', '')}".strip()
            regs[k] = regs.get(k, 0) + 1
        log(f'        확인1 전국 신호 잔여시간: {tc2:,}건 ({rc2} {rm2}) 지자체 {regs}')
        if it2:
            log(f'        신호 항목: {list(it2[0].keys())}')
        map_path = os.path.join(folder, f'data.go.kr-15157604_교차로맵정보_서울_{STAMP}.csv')
        if os.path.exists(map_path):
            with open(map_path, encoding='utf-8-sig') as fh:
                first = next(csv.DictReader(fh), {})
            cid = first.get('crsrdId')
            if cid:
                c3, rc3, rm3, it3, tc3, _ = rti('tl_drct_info', rows=10, crsrdId=cid)
                log(f'        확인2 서울 교차로 {cid}번({first.get("crsrdNm", "")}) 지정: {tc3:,}건 ({rc3} {rm3})')
        log('        서울 잔여시간이 없으면 이 API는 교차로 위치만 쓰고, 소요시간은 TOPIS 속도로 계산')


# ---- 2), 3) 서울 열린데이터광장
def seoul_call(svc, s, e, extra=''):
    url = SEOUL.format(key=SKEY, svc=svc, s=s, e=e, extra=urllib.parse.quote(extra) if extra else '')
    code, body = ac.get(url)
    try:
        j = json.loads(body)
    except Exception:
        return code, 'PARSE', (body or '')[:150], [], 0
    blk = j.get(svc) or {}
    res = blk.get('RESULT') or j.get('RESULT') or {}
    return code, res.get('CODE'), res.get('MESSAGE'), blk.get('row') or [], int(blk.get('list_total_count') or 0)


PAR = int(os.environ.get('SEOUL_PAR', '4'))   # 데이터셋 하나에서 동시에 부르는 쪽 수(1이면 한 쪽씩)


def _row_key(r):
    return hashlib.md5('\x1f'.join(f'{k}={r.get(k)}' for k in sorted(r)).encode('utf-8', 'replace')).digest()[:12]


def fetch_all(svc, path, extra='', label='', max_pass=None, topup=0):
    """svc 전체(또는 자치구 extra)를 1,000건씩 받아 gzip CSV로 저장. 끝까지 받은 뒤에만 파일 이름을 확정.
    확인: 서울시 API가 쪽(1,000건)마다 행 순서를 다르게 줄 때가 있음. OA-21208 도보 네트워크는 49만 행 중
    약 15만 행이 두 번 이상 오고 그만큼이 빠졌음. 그래서 (1) 같은 행은 한 번만 쓰고 (2) 고유 행 수가 전체 행 수
    (list_total_count)보다 적으면 처음부터 다시 훑어 빠진 행을 채움(최대 max_pass번). 다시 훑어도 새 행이 없으면
    원본에 같은 행이 두 번 들어 있는 것으로 보고 멈춤. 결과 줄에 고유 행 수와 전체 행 수를 함께 남김.
    topup > 0: TOPIS 최근 30일은 날짜 내림차순이고, 받는 도중 새 날짜가 맨 앞에 끼면 그 뒤 쪽들이 밀려
    겹침이 생김(21219에서 약 8만 행). 빠지는 행은 맨 앞(새 날짜)과 맨 뒤뿐. 그래서 처음부터 다시 훑지 않고,
    한 번 훑은 뒤 맨 앞 및 맨 뒤 topup쪽만 다시 받아 채움(새 행이 없을 때까지 최대 3번). 원본 안 중복 줄(하루 2~4줄)은 그대로 뺌."""
    code, rc, rm, rows, tc = seoul_call(svc, 1, 1, extra)
    if tc == 0:
        log(f'   {label}: 0건 (HTTP {code} / {rc} {rm})')
        return 0
    if max_pass is None:
        max_pass = 8 if tc <= 600000 else 3
    if topup:
        max_pass = 1
    tc0 = tc
    tmp = path + '.part'
    seen, dates = set(), {}
    passes = new = 0
    with gzip.open(tmp, 'wt', encoding='utf-8-sig', newline='') as f:
        w = None
        def page(s):
            e = min(s + 999, tc)
            for attempt in range(4):
                code, rc, rm, rows, _ = seoul_call(svc, s, e, extra)
                if rows:
                    time.sleep(0.05)
                    return rows
                time.sleep(3 * (attempt + 1))
            raise RuntimeError(f'{label} {s}-{e}: HTTP {code} / {rc} {rm}')
        par = max(1, PAR)
        for passes in range(1, max_pass + 1):
            new = 0
            starts = list(range(1, tc + 1, 1000))
            # 느린 건 회선이 아니라 요청 하나의 응답 시간이라, 한 데이터셋 안에서 쪽 par개를 동시에 부름.
            # 결과는 쪽 순서대로 씀(같은 행 빼기 및 다시 훑기 규칙은 한 쪽씩 받을 때와 같음). 메모리를 묶어 두려고 par×4쪽씩 끊어 처리.
            with ThreadPoolExecutor(max_workers=par) as pool:
                for b in range(0, len(starts), par * 4):
                    batch = starts[b:b + par * 4]
                    for s, rows in zip(batch, pool.map(page, batch)):
                        e = min(s + 999, tc)
                        if w is None:
                            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction='ignore')
                            w.writeheader()
                        for r in rows:
                            k = _row_key(r)
                            if k in seen:
                                continue
                            seen.add(k)
                            w.writerow(r)
                            new += 1
                            d = r.get('WORK_DTTM')
                            if d:
                                dates[d[:10]] = dates.get(d[:10], 0) + 1
                        if (s // 1000) % 20 == 0:
                            print(f'      {label}: {passes}번째 훑기 {e:,}/{tc:,}, 고유 {len(seen):,}', flush=True)
            if len(seen) >= tc:
                break
            log(f'   {label}: {passes}번째 훑기 뒤 고유 {len(seen):,}/{tc:,}행 (이번에 새로 {new:,}행)')
            if passes > 1 and new == 0:
                break
        topped = 0
        for rnd in range(3 if topup else 0):
            _, _, _, _, tc2 = seoul_call(svc, 1, 1, extra)
            if tc2 <= 0:
                break
            tc = tc2
            starts = sorted(set(list(range(1, min(topup * 1000, tc) + 1, 1000)) +
                                list(range(max(1, tc - topup * 1000 + 1), tc + 1, 1000))))
            new = 0
            with ThreadPoolExecutor(max_workers=max(1, PAR)) as pool:
                for b in range(0, len(starts), max(1, PAR) * 4):
                    batch = starts[b:b + max(1, PAR) * 4]
                    for s, rows in zip(batch, pool.map(page, batch)):
                        for r in rows:
                            k = _row_key(r)
                            if k in seen:
                                continue
                            seen.add(k)
                            w.writerow(r)
                            new += 1
            topped += new
            log(f'   {label}: 맨 앞, 맨 뒤 {topup}쪽 다시 받기 {rnd + 1}번째: 전체 {tc0:,}→{tc:,}행, 새로 {new:,}행, 고유 {len(seen):,}')
            if new == 0:
                break
    os.replace(tmp, path)
    n = len(seen)
    note = f' (수집일자 {dict(sorted(dates.items())[-3:])})' if dates else ''
    if topup and n < tc and new == 0:
        log(f'   {label}: {n:,}행 저장 (전체 {tc:,}행 중 {tc - n:,}행은 원본 안 같은 행이라 뺌, 앞, 뒤 다시 받기로 채운 행 {topped:,}){note} → {ac.rel(path)}')
        return n
    if n >= tc:
        more = f', {passes}번 훑어 채움' if passes > 1 else ''
        log(f'   {label}: {n:,}행 저장 (전체 {tc:,}행과 같음{more}){note} → {ac.rel(path)}')
    elif passes > 1 and new == 0:
        log(f'   {label}: {n:,}행 저장 (전체 {tc:,}행 중 {tc - n:,}행은 원본에 같은 행이 한 번 더 들어 있어 뺌){note} → {ac.rel(path)}')
    else:
        log(f'   {label}: [주의] {n:,}/{tc:,}행만 받음 ({passes}번 훑음, {tc - n:,}행 빠짐: API가 쪽마다 순서를 바꿔 줌). '
            f'열린데이터광장 파일 내려받기로 보충 필요{note} → {ac.rel(path)}')
    return n


TOPIS_API = [  # (서비스, 출처ID, 폴더, 주간 파일 이름)
    ('tpssRouteSectionTime', 'OA-21217', '구간운행시간_TOPIS', 'tpss_route_section_speedh_'),
    ('tpssRouteSectionUser', 'OA-21218', '구간승객수_TOPIS', 'tpss_a18route_section_'),
    ('tpssStationRoutePassenger', 'OA-21219', '승차인원_TOPIS', 'tpss_sta_route_hpasngr_'),
    ('tpssStationRouteTurn', 'OA-21220', '운행횟수_TOPIS', 'tpss_sta_route_hturn_'),
]


def other_run_busy(folders, sec=300):
    """다른 창에서 같은 수집이 돌고 있으면(최근 5분 안에 바뀐 .part 파일) True"""
    now = time.time()
    for folder in folders:
        if os.path.isdir(folder):
            for f in os.listdir(folder):
                if f.endswith('.part') and now - os.path.getmtime(os.path.join(folder, f)) < sec:
                    return True
    return False


TOPIS_START = date(2026, 12, 2)   # 이 날부터 받음: 최근 30일 API에 밤 기록기로 측정한 밤(2026-11-26~28)이 들어 있음
FORCE = os.environ.get('TOPIS_FORCE') == '1'       # 이미 받은 파일이 있어도 다시 받기(30일 전체 다시)
TAG = os.environ.get('TOPIS_TAG') or ('_전체' if FORCE else '')   # 파일 이름 꼬리표: 이미 받은 부분 파일을 덮어쓰지 않게
TOPUP = int(os.environ.get('TOPIS_TOPUP', '0'))    # >0이면 다시 훑기 대신 맨 앞 및 뒤 쪽만 다시 받기(fetch_all 설명)


def topis_recent():
    """TOPIS 최근 30일 API는 날짜 조건(CRTR_DD)이 먹지 않아 한 번 부르면 30일치 전체(약 200만 행)가 옴.
    그래서 데이터셋마다 30일치를 한 파일로 받고(4개를 동시에), 날짜별로는 분석할 때 나눔. TOPIS_START 이후 한 번만 실행."""
    today = date.today()
    if today < TOPIS_START:
        log(f'[TOPIS 최근 API] {TOPIS_START:%m/%d} 이후에 받음: 지금은 건너뜀')
        return
    folders = [os.path.join(ac.RAW, sub) for _, _, sub, _ in TOPIS_API]
    if other_run_busy(folders):
        log('[TOPIS 최근 API] 다른 창에서 받는 중 → 이번 실행은 건너뜀')
        return
    jobs = []
    for svc, sid, sub, _ in TOPIS_API:
        folder = os.path.join(ac.RAW, sub)
        os.makedirs(folder, exist_ok=True)
        if not FORCE and [x for x in os.listdir(folder) if x.startswith(f'{sid}_API_최근30일_') and x.endswith('.csv.gz')
                and x >= f'{sid}_API_최근30일_{TOPIS_START:%Y%m%d}']:   # 끊긴 .part 파일은 받은 것으로 치지 않음
            continue
        jobs.append((svc, sid, os.path.join(folder, f'{sid}_API_최근30일_{today:%Y%m%d}{TAG}.csv.gz')))
    if not jobs:
        log('[TOPIS 최근 API] 이미 받음 → 건너뜀')
        return
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        res = list(ex.map(lambda j: fetch_all(j[0], j[2], label=f'{j[1]} 최근 30일', topup=TOPUP), jobs))
    log(f'[TOPIS 최근 API] {len(jobs)}개 데이터셋 30일치 저장, 합계 {sum(res):,}행')


def walk_network():
    folder = os.path.join(ac.RAW, '지도_도로망', 'OA-21208_도보네트워크')
    os.makedirs(folder, exist_ok=True)
    have = [x for x in os.listdir(folder) if x.startswith('OA-21208_도보네트워크_') and x.endswith('.csv.gz')]
    full = [x for x in os.listdir(folder) if x.startswith('OA-21208_도보네트워크_서울전체')]
    if len(have) >= len(GU) or full:
        # API로 받으면 쪽마다 순서가 바뀌어 약 30%가 빠지므로, 열린데이터광장 'CSV 내려받기'로 받은
        # 서울 전체 파일(491,082행, 모두 고유)을 씀
        log(f'[도보 네트워크] 이미 있음 → 건너뜀 ({(full or have)[0]} 등 {len(full) + len(have)}개)')
        return
    code, rc, rm, _, tc = seoul_call('TbTraficWlkNet', 1, 1)
    log(f'[도보 네트워크] 서울 전체 {tc:,}행 (HTTP {code} / {rc} {rm})')
    if tc == 0:
        return
    tc1 = seoul_call('TbTraficWlkNet', 1, 1, GU[0])[-1]
    if tc1 in (0, tc):   # 자치구 조건이 먹지 않으면 서울 전체를 한 파일로
        log(f'   자치구 조건 결과 {tc1:,}행 → 자치구별이 아니라 서울 전체를 한 파일로 받음')
        fetch_all('TbTraficWlkNet', os.path.join(folder, f'OA-21208_도보네트워크_서울전체_{STAMP}.csv.gz'), label='서울 전체')
        return
    total = 0
    for gu in GU:
        path = os.path.join(folder, f'OA-21208_도보네트워크_{gu}_{STAMP}.csv.gz')
        old = [x for x in os.listdir(folder) if x.startswith(f'OA-21208_도보네트워크_{gu}_') and x.endswith('.csv.gz')]
        if old:
            print(f'   {gu}: 이미 있음 → 건너뜀 ({old[0]})', flush=True)
            continue
        total += fetch_all('TbTraficWlkNet', path, extra=gu, label=gu)
    log(f'[도보 네트워크] 이번 실행 {total:,}행 저장 → {ac.rel(folder)}')


def crosswalks():
    folder = os.path.join(ac.RAW, '지도_도로망')
    old = [x for x in os.listdir(folder) if x.startswith('OA-21209_대로변횡단보도_')]
    if old:
        log(f'[대로변 횡단보도] 이미 있음 → 건너뜀 ({old[0]})')
        return
    log('[대로변 횡단보도]')
    fetch_all('tbTraficCrsng', os.path.join(folder, f'OA-21209_대로변횡단보도_{STAMP}.csv.gz'), label='서울 전체')


def subway_months():
    """OA-12252 지하철 호선별 역별 시간대별 승하차(CardSubwayTime): 2024-11~2026-10 중 없는 달 (계절 비교용으로 2024-11부터)"""
    folder = os.path.join(ac.RAW, '지하철')
    os.makedirs(folder, exist_ok=True)
    have = set(re.findall(r'_(\d{6})\.csv', ' '.join(os.listdir(folder))))
    months, d = [], date(2024, 11, 1)
    while d <= date(2026, 10, 1):
        months.append(d.strftime('%Y%m'))
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    got = []
    for ym in months:
        path = os.path.join(folder, f'OA-12252_API_CardSubwayTime_{ym}.csv.gz')
        if ym in have or os.path.exists(path):
            continue
        if fetch_all('CardSubwayTime', path, extra=ym, label=f'지하철 {ym}'):
            got.append(ym)
    log(f'[지하철 월별] 이번에 {len(got)}개월 저장 {got}')


def molit_probe():
    """국토부 재차인원 API를 자치구 없이 노선만으로 부를 수 있는지 1회 확인 (되면 하루에 받는 날짜를 크게 늘릴 수 있음)"""
    if not os.path.exists(ac.MOLIT_MAP):
        return
    if os.path.exists(OUT) and '[국토부 빠른 수집 확인]' in open(OUT, encoding='utf-8').read():
        return   # 한 번만 확인
    pairs = list(csv.DictReader(open(ac.MOLIT_MAP, encoding='utf-8-sig')))
    d = '20261031'
    saved_path = os.path.join(ac.MOLIT_DIR, f'국토부_재차인원_N노선_{d}.csv')
    if not pairs or not os.path.exists(saved_path):
        return
    rte = pairs[0]['rte_id']
    name, op = ac.MOLIT_APIS[0]
    q = urllib.parse.urlencode({'pageNo': 1, 'numOfRows': 1000, 'ctpv_cd': '11', 'rte_id': rte, 'opr_ymd': d})
    code, body = ac.get(f'{ac.MOLIT}{op}?serviceKey={ac.KEY}&dataType=JSON&{q}')
    rc, rm, items, tc = ac.parse_dg(body or '')
    saved = [r for r in csv.DictReader(open(saved_path, encoding='utf-8-sig')) if r.get('rte_id') == rte]
    log(f'[국토부 빠른 수집 확인] 노선 {rte} {d}: 자치구 빼고 호출 → HTTP {code} / {rc} {rm}, 전체 {tc:,}행'
        f'(첫 쪽 {len(items)}행, 자치구 {len({str(i.get("sgg_cd")) for i in items})}개) / 저장본 {len(saved):,}행'
        f'(자치구 {len({r.get("sgg_cd") for r in saved})}개)')


def main():
    global SKEY
    os.makedirs(MEMO, exist_ok=True)
    log(f'=== 교통 API 자료 받기  {datetime.now():%Y-%m-%d %H:%M} ===')
    if not os.path.exists(ac.KEYFILE):
        log('api key.txt 파일이 없습니다.')
        return
    ac.KEY = ac.read_key()
    SKEY = read_seoul_key()
    log(f'공공데이터포털 키 {"확인" if ac.KEY else "없음"}, 열린데이터광장 키 {"확인" if SKEY else "없음"}')
    only = os.environ.get('SEOUL_ONLY', '')            # topis 이면 TOPIS 최근 API만
    for name, fn, need in (('신호등', signals, ac.KEY), ('횡단보도', crosswalks, SKEY), ('도보 네트워크', walk_network, SKEY),
                           ('국토부 빠른 수집 확인', molit_probe, ac.KEY), ('지하철 월별', subway_months, SKEY),
                           ('TOPIS 최근 API', topis_recent, SKEY)):
        if not need:
            log(f'[{name}] 키가 없어 건너뜀')
            continue
        if only == 'topis' and fn is not topis_recent:
            continue
        try:
            fn()
        except Exception as e:
            log(f'[{name}] 중단: {type(e).__name__}: {e} (다시 실행하면 이어서 받음)')
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write('\n'.join(ac.LOG) + '\n\n')
    log(f'결과 저장 → {ac.rel(OUT)}')


if __name__ == '__main__':
    main()
