# -*- coding: utf-8 -*-
"""경기도 버스 노선 받기: 시범 역(남태령, 복정) 주변 정류소에 서는 노선의 첫차, 막차 및 배차와 경유 정류소
사용: python gg_bus_collect.py [--test]
      python gg_bus_collect.py --targets <csv> [--suffix _경계] [--known <받은 폴더>[,<폴더>…]] [--near 400] [--per 6] [--seoul-keep <csv>]
                               [--budget 600] [--max-calls 800] [--dry]
  예) 경계 거점: --targets 02_가공데이터/막차계산기/경계거점_대상.csv --suffix _경계
  --known 01_원천데이터/경기버스/20261130 --near 400 --per 6 --seoul-keep 02_가공데이터/막차계산기/경계거점_서울버스_서울밖.csv --budget 600 --max-calls 800
- --targets: 대상 목록 csv(열: 이름, 경도, 위도, 있으면 받기(N이면 건너뜀), GBIS기준(주변정류소.csv의 기준역 이름), 우선(작을수록 먼저))
  예: 02_가공데이터/막차계산기/경계거점_대상.csv
- --known: 앞서 받은 폴더. 그 폴더의 정류소는 경유 노선을 다시 묻지 않고, 노선은 노선 정보 및 경유 정류소를 다시 받지 않음
- --near 및 --per: 대상에서 이 거리(m, GBIS distance) 안의 정류소를 가까운 순으로 --per곳까지만 경유 노선을 물음(미정차 및 경유 표시 정류소는 묻지 않음)
- --seoul-keep: 서울 밖에 서는 서울 버스 노선 목록 csv(첫 열 노선 이름). 서울 노선은 노선 정보가 없어
  늘 노선 정보를 묻지 않고, 이 목록이 있으면 목록에 없는 서울 노선은 경유 정류소도 받지 않음
- 예상 호출 수: 주변 정류소(대상마다 1) + 경유 노선(정류소마다 1) + 새 노선(경기 등은 2, 서울 노선은 노선 정보가 없어 경유 정류소만 1).
  주변 정류소 및 경유 노선을 받은 뒤 예상 호출 수가 --budget을 넘으면 우선이 낮은 대상부터 뺌. 실제 호출(다시 하기 포함)은 --max-calls를 넘지 않음
- --dry: 대상과 설정만 찍고 끝(API를 부르지 않고 키도 읽지 않음). 결과 폴더는 <날짜><suffix>, 요약 메모는 gg_bus_collect_결과<suffix>.txt
- 경기도 버스정보(GBIS) 공공데이터 API 4종
  ① 주변 정류소: busstationservice/v2/getBusStationAroundListv2 (x, y, API 반경 500m 고정, --targets 모드는 그 안에서 --near(기본 500m) 안만 씀): 대상 좌표(기본은 남태령역, 복정역)
  ② 정류소 경유 노선: busstationservice/v2/getBusStationViaRouteListv2 (stationId)
  ③ 노선 정보: busrouteservice/v2/getBusRouteInfoItemv2 (routeId): 평일, 토요일, 일요일, 공휴일 기점/종점 첫차 및 막차, 최소 및 최대 배차
  ④ 노선 경유 정류소: busrouteservice/v2/getBusRouteStationListv2 (routeId): 순번, 좌표 및 회차점
- 호출 수는 기본 모드(--targets 없이 남태령역, 복정역)에서 약 100회(--test는 남태령 주변 정류소 2곳 및 노선 2개만, 약 7회). 호출 사이 0.5초. 키는 api key.txt의 공공데이터포털 키
  (N버스 로거와 같은 방식으로 읽음)이며 화면 및 파일에 남기지 않는다.
- 결과: 01_원천데이터\\경기버스\\<날짜>\\ (주변정류소.csv, 정류소경유노선.csv, 노선정보.csv, 노선경유정류소.csv, 응답원문.jsonl.gz 및 기록_로그.txt),
  요약: 04_실행파일_메모\\결과메모\\gg_bus_collect_결과.txt
"""
import csv, gzip, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYFILE = os.path.join(BASE, 'api key.txt')
OUTROOT = os.path.join(BASE, '01_원천데이터', '경기버스')
API = 'https://apis.data.go.kr/6410000'
TARGETS = [('남태령역', 126.989134, 37.463873), ('복정역', 127.126732, 37.471052)]   # 막차계산기 역 좌표(TOPIS 역사마스터)
PAUSE = 0.5
TEST = '--test' in sys.argv
DRY = '--dry' in sys.argv


def opt(name, default=None):
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


TARGET_CSV = opt('--targets')
SUFFIX = opt('--suffix', '')
KNOWN = [p for p in (opt('--known') or '').split(',') if p]
NEAR = float(opt('--near', 500))
PER = int(opt('--per', 99))
SEOUL_KEEP = opt('--seoul-keep')
BUDGET = int(opt('--budget', 600))
MAX_CALLS = int(opt('--max-calls', 800))
MEMO = os.path.join(BASE, '04_실행파일_메모', '결과메모', f'gg_bus_collect_결과{SUFFIX}.txt')
KEY = None
LOGFILE = None
TRIES = 0          # 실제로 보낸 요청 수(다시 하기 포함)


def mask(s):
    s = str(s)
    if KEY:
        s = s.replace(KEY, '***').replace(urllib.parse.quote(KEY, safe=''), '***')
    return s


def log(s=''):
    s = mask(s)
    line = f'{datetime.now():%H:%M:%S} {s}' if s else ''
    print(line, flush=True)
    for p in (LOGFILE, MEMO):
        if p:
            try:
                with open(p, 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
            except OSError:
                pass


def read_key():
    """nbus_logger.py 및 api_dayroutes.py와 같은 방식(공공데이터포털 키: 64자리 16진수, STCIS 줄은 건너뜀)"""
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


RAW = None
NCALL = {'ok': 0, 'empty': 0, 'error': 0}


def call(path, **params):
    """GBIS v2 호출 → (상태, 응답 본문 dict 또는 None). 원문은 응답원문.jsonl.gz에 (키 없이) 남김"""
    global TRIES
    q = {'serviceKey': KEY, 'format': 'json', **params}
    url = f'{API}/{path}?' + urllib.parse.urlencode(q, safe='%')
    body, err = None, None
    for _ in range(3):
        if TRIES >= MAX_CALLS:
            err = f'호출 상한 {MAX_CALLS}회에 닿아 부르지 않음'
            break
        TRIES += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'owllab/1.0'}), timeout=20) as r:
                body = r.read().decode('utf-8', 'replace')
            break
        except Exception as e:              # 네트워크 및 HTTP 오류는 10초 뒤 두 번 더
            err = f'{type(e).__name__}: {e}'
            time.sleep(10)
    time.sleep(PAUSE)
    rec = {'t': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'op': path.split('/')[-1], 'params': params, 'body': mask(body) if body is not None else None, 'err': mask(err) if body is None else None}
    RAW.write((json.dumps(rec, ensure_ascii=False) + '\n').encode('utf-8'))
    if body is None:
        NCALL['error'] += 1
        log(f'  [오류] {path.split("/")[-1]} {params}: {mask(err)}')
        return 'error', None
    try:
        j = json.loads(body)
    except ValueError:
        NCALL['error'] += 1
        log(f'  [오류] {path.split("/")[-1]} {params}: JSON이 아닌 응답: {mask(body[:120])}')
        return 'error', None
    resp = j.get('response', j) if isinstance(j, dict) else {}
    hdr = resp.get('msgHeader', {}) if isinstance(resp, dict) else {}
    code = str(hdr.get('resultCode', ''))
    if code == '4':
        NCALL['empty'] += 1
        return 'empty', None
    if code != '0':
        NCALL['error'] += 1
        log(f'  [오류] {path.split("/")[-1]} {params}: 결과코드 {code} {hdr.get("resultMessage", "")}')
        return 'error', None
    NCALL['ok'] += 1
    return 'ok', resp.get('msgBody', {}) or {}


def as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def pick(b, *keys):
    """응답 본문에서 목록 꺼내기: 이름이 문서와 다를 수 있어(예: 주변 정류소는 busStationAroundList) 주어진 이름을 차례로 보고,
    없으면 본문에 값이 하나뿐일 때 그것을 씀"""
    b = b or {}
    for k in keys:
        if k in b:
            return b[k]
    vals = [v for v in b.values() if isinstance(v, (list, dict))]
    return vals[0] if len(vals) == 1 else None


VIRTUAL = ('(경유)', '(미정차)', '(가상)')


def is_virtual(nm):
    return any(v in str(nm or '') for v in VIRTUAL)


def save_csv(out, name, rows):
    if not rows:
        return 0
    keys = []
    for r in rows:
        for k in r:
            if k not in keys:
                keys.append(k)
    with open(os.path.join(out, name), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    return len(rows)


def read_rows(d, name):
    p = os.path.join(d, name)
    return list(csv.DictReader(open(p, encoding='utf-8-sig'))) if os.path.exists(p) else []


def main_targets():
    """--targets: 대상 목록의 주변 정류소 → 경유 노선 → 새 노선(노선 정보, 경유 정류소). 앞서 받은 정류소 및 노선은 다시 받지 않음"""
    global KEY, LOGFILE, RAW
    rows = list(csv.DictReader(open(TARGET_CSV, encoding='utf-8-sig')))
    T = []
    for i, r in enumerate(rows):
        T.append({'name': (r.get('GBIS기준') or r.get('이름') or '').strip(), 'x': float(r['경도']), 'y': float(r['위도']),
                  'get': (r.get('받기') or 'Y').strip().upper() != 'N', 'prio': float(r.get('우선') or i + 1), 'row': r})
    get = sorted((t for t in T if t['get']), key=lambda t: t['prio'])
    # 앞서 받은 것: 경유 노선을 물은 정류소 및 경유 정류소를 받은 노선
    kvia, kroutes = {}, set()
    for d in KNOWN:
        for r in read_rows(d, '정류소경유노선.csv'):
            kvia.setdefault(r['stationId'], []).append(r)
        kroutes |= {r['routeId'] for r in read_rows(d, '노선경유정류소.csv')}
    keep = None
    if SEOUL_KEEP:
        keep = {r[0].strip() for r in csv.reader(open(SEOUL_KEEP, encoding='utf-8-sig')) if r and r[0].strip() and r[0].strip() != '노선'}
    def cost(m):
        """새 노선 하나를 받는 호출 수(③ + ④)"""
        if m['id'] in kroutes:
            return 0
        if (m['region'] or '').strip() == '서울':
            return 1 if keep is None or str(m['name']).strip() in keep else 0
        return 2
    os.makedirs(os.path.dirname(MEMO), exist_ok=True)
    open(MEMO, 'w', encoding='utf-8').write('')
    log(f'=== 경기도 버스 노선 받기(대상 목록): 대상 {len(T)}곳 중 받을 곳 {len(get)}곳, 앞서 받은 정류소 {len(kvia)}, 노선 {len(kroutes)}'
        f', 정류소 {NEAR:.0f}m 안 {PER}곳까지, 서울 노선 목록 {len(keep) if keep is not None else "없음"}, 예상 호출 수 상한 {BUDGET}, 호출 상한 {MAX_CALLS} ===')
    for t in get:
        log(f"   우선 {t['prio']:g} {t['name']} ({t['x']:.6f}, {t['y']:.6f})")
    log(f'   예상 호출 수(받기 전): ① {len(get)} + ② 많아야 {len(get) * PER if PER < 99 else "?"} + 새 노선마다 2(서울 노선 0~1)')
    if DRY:
        log('(--dry: 부르지 않고 끝)')
        return 0
    if not os.path.exists(KEYFILE):
        log('api key.txt 파일이 없습니다.'); return 1
    KEY = read_key()
    if not KEY:
        log('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.'); return 1
    out = os.path.join(OUTROOT, datetime.now().strftime('%Y%m%d') + SUFFIX)
    if os.path.exists(os.path.join(out, '응답원문.jsonl.gz')):
        out += datetime.now().strftime('_%H%M')
    os.makedirs(out, exist_ok=True)
    LOGFILE = os.path.join(out, '기록_로그.txt')
    log(f'키 {len(KEY)}자 확인, 결과 → {out}')
    RAW = gzip.open(os.path.join(out, '응답원문.jsonl.gz'), 'wb')
    status = {id(t): '' for t in T}
    try:
        # ① 주변 정류소(대상마다 한 번)
        around, pick_st = [], {}
        for t in get:
            if TRIES + 1 > BUDGET:
                status[id(t)] = '예산'; continue
            st, b = call('busstationservice/v2/getBusStationAroundListv2', x=f"{t['x']:.6f}", y=f"{t['y']:.6f}")
            rs = as_list(pick(b, 'busStationAroundList', 'busStationList'))
            cand = []
            for r in rs:
                sid = str(r.get('stationId'))
                row = {'기준역': t['name'], 'stationId': sid, 'stationName': r.get('stationName'), 'mobileNo': str(r.get('mobileNo') or '').strip(),
                       'regionName': r.get('regionName'), 'centerYn': r.get('centerYn'), 'distance_m': r.get('distance'), 'x': r.get('x'), 'y': r.get('y')}
                around.append(row)
                try:
                    dm = float(r.get('distance') or 0)
                except (TypeError, ValueError):
                    dm = 9e9
                if not is_virtual(row['stationName']) and dm <= NEAR:
                    cand.append((dm, sid, row))
            cand.sort(key=lambda z: z[0])
            pick_st[id(t)] = [(sid, row) for _, sid, row in cand[:PER]]
            log(f"① {t['name']} 500m 안 정류소 {len(rs)}곳 → 경유 노선을 물을 곳 {len(pick_st[id(t)])}곳 ({st})")
        # ② 경유 노선: 우선 순서로, 새 노선까지 받으면 예상 호출 수 상한을 넘는 대상부터 뺌
        via, routes, kept = [], {}, []
        asked = {}
        def need():
            return sum(cost(m) for m in routes.values())
        for t in get:
            if id(t) not in pick_st:
                continue
            new = [sid for sid, _ in pick_st[id(t)] if sid not in asked and sid not in kvia]
            if TRIES + len(new) + need() > BUDGET:
                status[id(t)] = '예산'
                log(f"   {t['name']}: 경유 노선 {len(new)}회 + 받을 노선 {need()}회면 예상 {TRIES + len(new) + need()}회 > {BUDGET}: 여기서부터 뺌")
                break
            for sid, row in pick_st[id(t)]:
                if sid in asked or sid in kvia:
                    continue
                st, b = call('busstationservice/v2/getBusStationViaRouteListv2', stationId=sid)
                asked[sid] = []
                for r in as_list(pick(b, 'busRouteList', 'busStationViaRouteList')):
                    v = {'기준역': t['name'], 'stationId': sid, 'stationName': row['stationName'], 'routeId': str(r.get('routeId')), 'routeName': r.get('routeName'),
                         'routeTypeName': r.get('routeTypeName'), 'regionName': r.get('regionName'), 'staOrder': r.get('staOrder'),
                         'routeDestId': r.get('routeDestId'), 'routeDestName': r.get('routeDestName')}
                    asked[sid].append(v); via.append(v)
            mine = {}
            for sid, _ in pick_st[id(t)]:
                for v in asked.get(sid) or kvia.get(sid) or []:
                    mine.setdefault(v['routeId'], {'id': v['routeId'], 'name': v['routeName'], 'region': v['regionName'], 'prio': t['prio']})
            add = {k: m for k, m in mine.items() if k not in routes}
            more = sum(cost(m) for m in add.values())
            if TRIES + need() + more > BUDGET:
                status[id(t)] = '예산'
                log(f"   {t['name']}: 새 노선 {len(add)}개({more}회)까지 받으면 예상 {TRIES + need() + more}회 > {BUDGET}: 여기서부터 뺌")
                break
            routes.update(add)
            kept.append(t)
            status[id(t)] = 'Y'
            log(f"② {t['name']}: 노선 {len(mine)}개(새로 받을 것 {sum(1 for m in add.values() if cost(m))}개, {more}회), 지금까지 {TRIES}회 + 남은 노선 {need()}회")
        for t in get:
            if not status[id(t)]:
                status[id(t)] = '예산'
        # ③ 노선 정보 및 ④ 경유 정류소: 우선이 높은 대상의 노선부터
        info, seq = [], []
        todo = sorted((m for m in routes.values() if cost(m)), key=lambda m: (m['prio'], str(m['name'])))
        log(f'③④ 받을 노선 {len(todo)}개, {need()}회 (지금까지 {TRIES}회)')
        for i, m in enumerate(todo):
            c = cost(m)
            if TRIES + c > MAX_CALLS:
                log(f'   호출 상한 {MAX_CALLS}회: 노선 {len(todo) - i}개를 받지 못함'); break
            rid, rnm = m['id'], m['name']
            if c == 2:
                st, b = call('busrouteservice/v2/getBusRouteInfoItemv2', routeId=rid)
                it = pick(b, 'busRouteInfoItem')
                it = it[0] if isinstance(it, list) and it else it
                if isinstance(it, dict):
                    info.append({k: it.get(k) for k in it})
            _, b2 = call('busrouteservice/v2/getBusRouteStationListv2', routeId=rid)
            for r in as_list(pick(b2, 'busRouteStationList')):
                seq.append({'routeId': rid, 'routeName': rnm, **{k: (str(r.get(k) or '').strip() if k == 'mobileNo' else r.get(k)) for k in (
                    'stationSeq', 'stationId', 'stationName', 'mobileNo', 'regionName', 'districtCd', 'centerYn', 'turnYn', 'turnSeq', 'adminName', 'x', 'y')}})
            if (i + 1) % 20 == 0:
                log(f'   노선 {i + 1}/{len(todo)} … (호출 {TRIES})')
        n1 = save_csv(out, '주변정류소.csv', around)
        n2 = save_csv(out, '정류소경유노선.csv', via)
        n3 = save_csv(out, '노선정보.csv', info)
        n4 = save_csv(out, '노선경유정류소.csv', seq)
        trows = []
        for t in T:
            r = dict(t['row'])
            r['받음'] = '앞서 받음' if not t['get'] else status[id(t)]
            r['경유조회_정류소'] = len(pick_st.get(id(t), []))
            trows.append(r)
        save_csv(out, '대상.csv', trows)
        log(f'저장: 주변정류소 {n1}, 정류소경유노선 {n2}, 노선정보 {n3}, 노선경유정류소 {n4}줄, 대상 {len(trows)}곳(받음 {len(kept)}) → {out}')
    finally:
        RAW.close()
        log(f'호출: 정상 {NCALL["ok"]}, 결과 없음 {NCALL["empty"]}, 오류 {NCALL["error"]}, 보낸 요청 {TRIES}회(다시 하기 포함)')
    return 1 if NCALL['error'] and not NCALL['ok'] else 0


def main():
    global KEY, LOGFILE, RAW
    if TARGET_CSV:
        return main_targets()
    os.makedirs(os.path.dirname(MEMO), exist_ok=True)
    open(MEMO, 'w', encoding='utf-8').write('')
    if not os.path.exists(KEYFILE):
        log('api key.txt 파일이 없습니다.'); return 1
    KEY = read_key()
    if not KEY:
        log('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.'); return 1
    out = os.path.join(OUTROOT, datetime.now().strftime('%Y%m%d') + ('_시험' if TEST else ''))
    os.makedirs(out, exist_ok=True)
    LOGFILE = os.path.join(out, '기록_로그.txt')
    log(f'=== 경기도 버스 노선 받기 {"(시험)" if TEST else ""}: 키 {len(KEY)}자 확인, 대상 {", ".join(t[0] for t in TARGETS)} ===')
    RAW = gzip.open(os.path.join(out, '응답원문.jsonl.gz'), 'wb')
    try:
        # ① 주변 정류소
        stations = {}
        for nm, x, y in (TARGETS[:1] if TEST else TARGETS):
            st, b = call('busstationservice/v2/getBusStationAroundListv2', x=f'{x:.6f}', y=f'{y:.6f}')
            rows = as_list(pick(b, 'busStationAroundList', 'busStationList'))
            log(f'① {nm} 500m 안 정류소 {len(rows)}곳 ({st})')
            for r in rows:
                sid = str(r.get('stationId'))
                if sid not in stations:
                    stations[sid] = {'기준역': nm, 'stationId': sid, 'stationName': r.get('stationName'), 'mobileNo': str(r.get('mobileNo') or '').strip(),
                                     'regionName': r.get('regionName'), 'centerYn': r.get('centerYn'), 'distance_m': r.get('distance'),
                                     'x': r.get('x'), 'y': r.get('y')}
        if TEST:
            stations = dict(list(stations.items())[:2])
        # ② 정류소 경유 노선
        via, routes = [], {}
        for sid, s in stations.items():
            st, b = call('busstationservice/v2/getBusStationViaRouteListv2', stationId=sid)
            rows = as_list(pick(b, 'busRouteList', 'busStationViaRouteList'))
            for r in rows:
                rid = str(r.get('routeId'))
                via.append({'기준역': s['기준역'], 'stationId': sid, 'stationName': s['stationName'], 'routeId': rid, 'routeName': r.get('routeName'),
                            'routeTypeName': r.get('routeTypeName'), 'regionName': r.get('regionName'), 'staOrder': r.get('staOrder'),
                            'routeDestId': r.get('routeDestId'), 'routeDestName': r.get('routeDestName')})
                routes.setdefault(rid, r.get('routeName'))
        log(f'② 정류소 {len(stations)}곳, 경유 노선 {len(routes)}개')
        if TEST:
            routes = dict(list(routes.items())[:2])
        # ③ 노선 정보 및 ④ 경유 정류소
        info, seq = [], []
        for i, (rid, rnm) in enumerate(sorted(routes.items(), key=lambda kv: str(kv[1]))):
            st, b = call('busrouteservice/v2/getBusRouteInfoItemv2', routeId=rid)
            it = pick(b, 'busRouteInfoItem')
            it = it[0] if isinstance(it, list) and it else it
            if isinstance(it, dict):
                info.append({k: it.get(k) for k in it})
            _, b2 = call('busrouteservice/v2/getBusRouteStationListv2', routeId=rid)
            for r in as_list(pick(b2, 'busRouteStationList')):
                seq.append({'routeId': rid, 'routeName': rnm, **{k: (str(r.get(k) or '').strip() if k == 'mobileNo' else r.get(k)) for k in ('stationSeq', 'stationId', 'stationName', 'mobileNo', 'regionName',
                                                                                         'districtCd', 'centerYn', 'turnYn', 'turnSeq', 'adminName', 'x', 'y')}})
            if (i + 1) % 10 == 0:
                log(f'   노선 {i + 1}/{len(routes)} …')
        # 저장
        def save(name, rows):
            if not rows:
                return 0
            keys = []
            for r in rows:
                for k in r:
                    if k not in keys:
                        keys.append(k)
            with open(os.path.join(out, name), 'w', encoding='utf-8-sig', newline='') as f:
                w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
            return len(rows)
        n1 = save('주변정류소.csv', list(stations.values()))
        n2 = save('정류소경유노선.csv', via)
        n3 = save('노선정보.csv', info)
        n4 = save('노선경유정류소.csv', seq)
        log(f'저장: 주변정류소 {n1}, 정류소경유노선 {n2}, 노선정보 {n3}, 노선경유정류소 {n4}줄 → {out}')
        # 요약: 노선별 막차(평일, 토, 일)
        for r in sorted(info, key=lambda r: str(r.get('routeName'))):
            log(f"   {r.get('routeName')}({r.get('routeTypeName')}, {r.get('regionName')}): 평일 기점 막차 {r.get('upLastTime')}, 종점 막차 {r.get('downLastTime')}"
                f", 토 {r.get('satUpLastTime')}/{r.get('satDownLastTime')}, 일 {r.get('sunUpLastTime')}/{r.get('sunDownLastTime')}"
                f", 배차 {r.get('peekAlloc')}~{r.get('nPeekAlloc')}분")
    finally:
        RAW.close()
        log(f'호출: 정상 {NCALL["ok"]}, 결과 없음 {NCALL["empty"]}, 오류 {NCALL["error"]}')
    return 1 if NCALL['error'] and not NCALL['ok'] else 0


if __name__ == '__main__':
    sys.exit(main())
