# 대중교통 자료(transit.json): 막차계산기 다운로드판
# 사용: python build_transit.py <막차계산기 자료 폴더> <walk 폴더> <osm 폴더> <N노선 경로좌표 csv> <out.json> [서울교통공사 열차운행시각표 csv] [TOPIS 역사마스터 csv] [OA-13290 환승 소요시간 csv] [일반 버스 rbus.json] [KRIC 역별열차시각표 csv] [일반 버스 노선경로 csv]
# - 역 출입구: walk_meta.json의 stationNodes(서울시 도보 네트워크의 지하철 출입구, 엘리베이터 및 리프트 노드, 역 이름 있음)를 먼저 쓰고,
#   번호는 가까운(30m) OSM 출입구 번호를 빌려 씀. 서울 밖 역처럼 그 노드가 없으면 OSM subway_entrance(350m 안). 엘리베이터 및 리프트는 elev=1.
#   한 출입구가 여러 역에 걸리면 가장 가까운 역에만 붙임. 출입구 → 승강장 시간(3분, 엘리베이터 및 리프트 4분, 출입구가 없으면 역 좌표에서 4분)은 engine.js가 더함.
# - 같은 역 갈아타기: 서울교통공사 환승역 거리 및 소요시간(OA-13290)이 있으면 소요시간+60초(최소 2분), 없으면 5분.
# - N버스: 차편은 <막차계산기 자료 폴더>/N버스_현행안_차편.json(만들기\prep_nbus_trips.py: 2단계 현행안 출발 × 2단계 계획 구간 시간,
#   노선 운행 수 = 2026.10 인가현황 총운행횟수)을 그대로 씀. 정류소 막차(lastBoard)는 정류소 시각표(N버스_정류소_시각표.csv)의 로거 보정 막차(아래 N버스 부분 설명).
# - 지하철: 서울교통공사 열차운행시각표(1~9호선, 요일 DAY, SAT 및 END → 평일, 토요일 및 휴일, 급행 따로)로 열차마다 운행을 만듦.
#   역 좌표는 TOPIS 역사마스터(OA-21232, 호선 묶음으로 맞춤) → 없으면 역 연계표(지하철역_N버스_연계.csv). 같은 이름 역(700m 안)의 다른 호선은 갈아타기(5분).
import csv, json, math, os, re, sys, collections
import numpy as np
from scipy.spatial import cKDTree

D14, WALK, OSM, SHAPES, OUT = sys.argv[1:6]
TT = sys.argv[6] if len(sys.argv) > 6 else None
MASTER = sys.argv[7] if len(sys.argv) > 7 else None
TRANSFER = sys.argv[8] if len(sys.argv) > 8 else None
KRIC = sys.argv[10] if len(sys.argv) > 10 else None     # 철도산업정보센터 역별 열차시각표(KRIC_역별열차시각표.csv)
R = 6371008.8
def hav(x1, y1, x2, y2):
    p1, p2 = math.radians(y1), math.radians(y2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(x2 - x1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))
def tsec(s):
    s = (s or '').strip()
    if ':' not in s: return None
    p = s.split(':'); h, m = int(p[0]), int(p[1]); sec = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
    v = h * 3600 + m * 60 + sec
    return v + 86400 if h < 12 else v

# 걷는 길 노드(가까운 노드 찾기)
meta = json.load(open(os.path.join(WALK, 'walk_meta.json'), encoding='utf-8'))
buf = open(os.path.join(WALK, 'walk.bin'), 'rb').read()
arr = {nm: np.frombuffer(buf, dtype=dt, count=n, offset=off) for nm, dt, off, n in meta['arrays']}
WX, WY = arr['nx'] / 1e6, arr['ny'] / 1e6
deg = np.diff(arr['aoff'])
# 정류소 및 역 좌표는 지상 노드(지하 통로(32)가 아닌 길이 하나라도 닿는 노드)에만 붙임(정류소가 지하 통로에 붙지 않게)
_own = np.repeat(np.arange(len(deg)), deg)
_ground = np.zeros(len(deg), bool)
np.logical_or.at(_ground, _own, (arr['eflag'][arr['adj']].astype(np.int64) & 32) == 0)
ok = (deg > 0) & _ground
lat0 = math.radians(37.55)
kx, ky = 111320 * math.cos(lat0), 110540
tree = cKDTree(np.c_[WX[ok] * kx, WY[ok] * ky]); okidx = np.nonzero(ok)[0]
def snap(x, y, maxd=150):
    d, i = tree.query([x * kx, y * ky])
    return (int(okidx[i]), float(d)) if d <= maxd else (-1, float(d))

stops = []          # [이름, 경도, 위도, 종류(0 지하철 승강장, 1 N버스), 부가(호선/ARS), 걷는길노드, 걷는길까지 m, 역 번호]
routes = []
# ---------- N버스 ----------
# 차편은 <막차계산기 자료 폴더>/N버스_현행안_차편.json(만들기\prep_nbus_trips.py)을 그대로 씀(환경 변수 NBUS_TRIPS로
#   다른 파일). 그 파일은 2단계 현행안(로거 11/27~30 기점 출발 중앙값, 노선 운행 수 = 2026.10 인가현황 총운행횟수)을 2단계 계획 구간 시간
#   (TOPIS 노선, 구간, 시간대 중앙값 × 로거 한 바퀴 보정)으로 정류소마다 펼친 것(평일 및 휴일전날 평균, 정류소마다 앞지르기 없음).
#   반대쪽 끝에서 돌아오는 방향은 로거 12밤으로 잰 회차 보정 중 시각을 앞당기는 쪽만 넣음(막차를 놓치지 않게: prep_nbus_trips.py 머리).
#   '첫 운행 + k × 평균 배차'로 막차까지 만들면 평균 배차가 '밤 운행 시간 ÷ 운행 수'라 운행 수 + 1편이 되는 방향이 생기므로
#   (28방향 중 11방향, 편도 299회 대 288회) 차편 파일의 운행을 그대로 씀.
#   정류소 막차(lastBoard: 정류소 시각표의 로거로 보정한 이른 쪽 막차, 그보다 2분 넘게 늦은 차편은 그 정류소에서 타지 않음) 및 첫차/막차 보정 표시는 정류소 시각표 그대로.
rows = list(csv.DictReader(open(os.path.join(D14, 'N버스_정류소_시각표.csv'), encoding='utf-8-sig')))
NBT = os.environ.get('NBUS_TRIPS') or os.path.join(D14, 'N버스_현행안_차편.json')
if not os.path.exists(NBT):
    sys.exit(f'[ERROR] N버스 차편 파일이 없음: {NBT}. 먼저 만들기\\prep_nbus_trips.py를 돌리세요')
nbt = json.load(open(NBT, encoding='utf-8'))
nb_stop = {}
def nb_stop_ix(r):
    k = r['정류소ID']
    if k not in nb_stop:
        x, y = float(r['경도']), float(r['위도'])
        n, d = snap(x, y) if '(가상)' not in r['정류소명'] else (-1, 0.0)    # 가상 정류소는 걸어서 닿지 않음(타고 내리지 못함)
        nb_stop[k] = len(stops)
        stops.append([r['정류소명'], round(x, 6), round(y, 6), 1, r['ARS'], n, round(d, 1), -1])
    return nb_stop[k]
by = collections.defaultdict(list)
for r in rows:
    by[r['노선']].append(r)
shapes = collections.defaultdict(list)
for r in csv.DictReader(open(SHAPES, encoding='utf-8-sig')):
    shapes[r['노선']].append((int(r['순번']), float(r['gpsX']), float(r['gpsY'])))
nb_trips = 0
if set(by) != set(nbt['노선']):
    sys.exit(f"[ERROR] 노선이 다름: 정류소 시각표 {sorted(by)}, 차편 파일 {sorted(nbt['노선'])}")
for rt, rs in by.items():
    rs.sort(key=lambda r: int(r['순번']))
    # 방향 구간
    segs, cur = [], [rs[0]]
    for a, b in zip(rs, rs[1:]):
        if b['방향'] != a['방향']:
            segs.append(cur); cur = [b]
        else:
            cur.append(b)
    segs.append(cur)
    J = nbt['노선'][rt]['방향']
    if len(J) != len(segs):
        sys.exit(f'[ERROR] {rt}: 방향 수가 다름(정류소 시각표 {len(segs)}, 차편 파일 {len(J)})')
    for di, seg in enumerate(segs):
        # 차편 파일의 '회차정류소_앞'(prep_nbus_trips.py): 방향 1 맨 앞에 회차 정류소(= 앞 방향 마지막 정류소)에서 타는 칸이 있음
        turn = bool(J[di].get('회차정류소_앞'))
        if turn and di == 0:
            sys.exit(f'[ERROR] {rt}-0: 회차 정류소는 방향 1에만 넣음')
        seg2 = ([segs[di - 1][-1]] if turn else []) + seg
        if J[di]['정류소ID'] != [r['정류소ID'] for r in seg2]:
            sys.exit(f'[ERROR] {rt}-{di}: 정류소 순서가 정류소 시각표와 다름: 차편 파일을 다시 만드세요')
        trips = [list(t) for t in J[di]['차편']]
        if not trips:
            continue
        # 앞지르기 없음 및 차편 안 시각 늘어남(engine.js가 정류소마다 차편을 이분 탐색함)
        assert all(t[i] <= t[i + 1] for t in trips for i in range(len(t) - 1)), (rt, di)
        assert all(trips[j][i] <= trips[j + 1][i] for j in range(len(trips) - 1) for i in range(len(seg2))), (rt, di)
        Lt = [tsec(r['막차예정']) for r in seg]
        hw = (trips[-1][0] - trips[0][0]) / max(1, len(trips) - 1)    # 화면의 '배차 약 n분': 방향 첫 정류소의 평균 간격
        sidx = [nb_stop_ix(r) for r in seg2]
        # 정류소 막차(로거로 보정한 값, 실제보다 이른 쪽)보다 2분 넘게 늦은 차편은 그 정류소에서 타지 않는 것으로(막차를 늦게 안내하지 않게)
        lastb = [l for l in Lt]
        if turn:     # 회차 정류소: 방향 1 첫 정류소 막차 − 마지막 차편의 그 구간 시간(patch_transit_nbus.py와 같음)
            lastb = [None if Lt[0] is None else Lt[0] - (trips[-1][1] - trips[-1][0])] + lastb
        routes.append({'id': f'{rt}-{di}', 'mode': 'nbus', 'line': rt, 'name': rt, 'dir': seg[0]['방향'],
                       'color': '#2f6fec', 'stops': sidx, 'trips': trips, 'hw': round(hw / 60, 1), 'lastBoard': lastb,
                       'firstApi': [False] * turn + [r['첫차_보정'] == 'Y' for r in seg], 'lastFix': [False] * turn + [r['막차_보정'] == 'Y' for r in seg]})
        nb_trips += len(trips)
print('N버스 방향', len(routes), '정류소', len(nb_stop), '운행', nb_trips, '/ 차편 파일', os.path.basename(NBT), nbt.get('만든시각'))

# ---------- 일반 버스(build_rbus.py가 만든 밤 운행 추정표) ----------
RBUS = sys.argv[9] if len(sys.argv) > 9 else None
RB_COLOR = {'간선': '#0068B7', '지선': '#53B332', '순환': '#F2B70A', '광역': '#E60012', '마을': '#6FBA2C'}
rb_trips, rb_ix, rb_shared, rb_src = 0, {}, set(), None
if RBUS and os.path.exists(RBUS):
    rb = json.load(open(RBUS, encoding='utf-8'))
    rb_src = rb.get('src')
    def rb_stop_ix(key):
        if key in nb_stop:                  # N버스와 같은 정류소(정류소 ID가 같음)는 한 정류소로
            rb_shared.add(key); return nb_stop[key]
        if key not in rb_ix:
            nm, x, y, ars = rb['stops'][key][:4]
            n, d = snap(x, y) if '(가상)' not in nm else (-1, 0.0)
            rb_ix[key] = len(stops)
            stops.append([nm, round(x, 6), round(y, 6), 2, ars, n, round(d, 1), -1])
        return rb_ix[key]
    for r in rb['routes']:
        sidx = [rb_stop_ix(k) for k in r['stops']]
        routes.append({'id': 'B' + r['id'], 'mode': 'bus', 'line': r['line'], 'name': r['name'], 'type': r['type'], 'dir': r['dir'],
                       'color': RB_COLOR.get(r['type'], '#3d7bd9'), 'stops': sidx, 'tr': r['tripsByDay'], 'lastBoardByDay': r['lastBoardByDay'], 'endFinal': r['endFinal'],   # endFinal이 없는 rbus.json이면 KeyError로 멈춤: build_rbus.py로 다시 만들 것
                       **({'few': r['fewByDay']} if r.get('fewByDay') else {})})   # 밤에 적게 세는 정류소(방향 안 순서, 요일별): 앱이 '손을 들어 알려 주세요' 안내
        rb_trips += sum(len(v) for v in r['tripsByDay'].values())
    print('일반 버스 방향', len(rb['routes']), '새 정류소', len(rb_ix), 'N버스와 같은 정류소', len(rb_shared), '운행(요일 합)', rb_trips)

# ---------- 지하철 ----------
def hms_sub(s):
    """s1_lastbus_data.hms와 같은 규칙: '24:10:30' 및 '001626' → 초, 04시 전은 다음날(+24시간)"""
    s = (s or '').strip().strip('"')
    if not s or s == ':':
        return None
    try:
        if ':' in s:
            p = [int(x) for x in s.split(':') if x != '']
            if not p:
                return None
            h, m, sec = (p + [0, 0])[:3]
        else:
            s = s[-6:] if len(s) >= 6 else s.zfill(6)
            h, m, sec = int(s[:2]), int(s[2:4]), int(s[4:6])
    except ValueError:
        return None
    if h < 4:
        h += 24
    return h * 3600 + m * 60 + sec
LINE_COLOR = {'1': '#0052A4', '2': '#00A84D', '3': '#EF7C1C', '4': '#00A5DE', '5': '#996CAC', '6': '#CD7C2F', '7': '#747F00', '8': '#E6186C', '9': '#BDB092'}
link = list(csv.DictReader(open(os.path.join(D14, '지하철역_N버스_연계.csv'), encoding='utf-8-sig')))
st_xy = {r['역사명']: (float(r['경도']), float(r['위도'])) for r in link if r.get('경도')}
def norm(nm):
    b = re.split(r'[(]', str(nm))[0].strip().replace(' ', '')
    return b[:-1] if b.endswith('역') and len(b) > 2 else b
st_xy_n = {norm(k): v for k, v in st_xy.items()}
FAMILY = {'1': ['1호선', '경부선', '경원선', '경인선', '장항선'], '2': ['2호선'], '3': ['3호선', '일산선'],
          '4': ['4호선', '과천선', '안산선', '진접선', '수인선'], '5': ['5호선', '하남선'], '6': ['6호선'],
          '7': ['7호선', '7호선(인천)'], '8': ['8호선', '별내선'], '9': ['9호선', '9호선(연장)']}
# 서울교통공사 시각표에 없는 도시 및 광역철도(KRIC 선명 → 앱 호선 키, 보이는 이름, 색, 역사마스터 호선 이름)
KLINE = {'수인분당': ('수인분당', '수인분당선', '#F5A200', ['분당선', '수인선']),
         '경의중앙': ('경의중앙', '경의중앙선', '#77C4A3', ['경의중앙선', '중앙선', '경원선']),
         '경춘': ('경춘', '경춘선', '#0C8E72', ['경춘선']),
         '공항': ('공항', '공항철도', '#0090D2', ['공항철도1호선']),
         '신분당': ('신분당', '신분당선', '#D4003B', ['신분당선', '신분당선(연장)', '신분당선(연장2)']),
         '우이신설': ('우이신설', '우이신설선', '#B7C452', ['우이신설선']),
         '신림선': ('신림', '신림선', '#6789CA', ['신림선']),
         '서해선': ('서해', '서해선', '#8FC31F', ['서해선']),
         'GTX-A': ('GTX-A', 'GTX-A', '#9A6292', ['수도권 광역급행철도']),
         '김포골드라인': ('김포골드', '김포골드라인', '#AD8605', ['김포골드라인'])}
for _k, (_lk, _nm, _c, _fam) in KLINE.items():
    FAMILY[_lk] = _fam
LINE_NAME = {str(i): f'{i}호선' for i in range(1, 10)}
LINE_NAME.update({v[0]: v[1] for v in KLINE.values()})
mxy, mxy_any = {}, {}
if MASTER and os.path.exists(MASTER):
    for enc in ('utf-8-sig', 'cp949'):
        try:
            mrows = list(csv.DictReader(open(MASTER, encoding=enc))); break
        except UnicodeDecodeError:
            mrows = []
    for r in mrows:
        try:
            v = (float(r['경도']), float(r['위도']))
        except (ValueError, KeyError):
            continue
        mxy[(norm(r['역사명']), r['호선'])] = v
        mxy_any.setdefault(norm(r['역사명']), v)
xy_src = collections.Counter()
def station_xy_src(nm, line):
    k = norm(nm)
    for fl in FAMILY.get(line, []):
        if (k, fl) in mxy:
            return mxy[(k, fl)], '역사마스터'
    if k in mxy_any:
        return mxy_any[k], '역사마스터(다른 호선 이름)'
    if k in st_xy_n:
        return st_xy_n[k], '역 연계표'
    if line in KLINE_KEYS and k in osm_st:          # 도시 및 광역철도 새 역(운정중앙, 한국항공대 등)은 OSM 역 점으로
        return osm_st[k], 'OSM 역(도시 및 광역철도)'
    return None, '좌표 없음'
def station_xy(nm, line):
    v, src = station_xy_src(nm, line)
    xy_src[src] += 1
    return v
KLINE_KEYS = {v[0] for v in KLINE.values()}
osm_st = {}
if os.path.exists(os.path.join(OSM, 'transit.ndjson')):
    for l in open(os.path.join(OSM, 'transit.ndjson'), encoding='utf-8'):
        try:
            f_ = json.loads(l)
            if f_['properties'].get('railway') == 'station' and f_['properties'].get('name'):
                osm_st.setdefault(norm(f_['properties']['name']), tuple(f_['geometry']['coordinates']))
        except (ValueError, KeyError, TypeError):
            pass
DAYMAP = {'DAY': '평일', 'SAT': '토요일', 'END': '휴일'}
stations = {}       # 역 이름 → {xy, stops: {호선: stop}}
entr = [json.loads(l) for l in open(os.path.join(OSM, 'entrances.ndjson'), encoding='utf-8')]
sub_trips = 0; sub_codes = {}
if TT and os.path.exists(TT):
    rd = csv.reader(open(TT, encoding='cp949', newline=''))
    head = [h.strip('"﻿') for h in next(rd)]
    ix = {h: i for i, h in enumerate(head)}
    tr = collections.defaultdict(list); names = {}; n_pass = 0; passed = set()
    for r in rd:
        if len(r) < len(head): continue
        g = lambda k: r[ix[k]].strip('"')
        rd_, ra_ = g('열차출발시간'), g('열차도착시간')
        # 급행 열차의 도착 칸 '00:00:00'은 '서지 않고 지나감' 표시(7,071행, 모두 급행: 구일, 오류동, 온수, 독산 및 금천구청 등).
        # 그 역은 정차역에서 뺌. 그 밖의 '00:00:00'(일반 열차 1행, 출발 칸 2행)은 시각이 없는 칸으로 봄
        if ra_ == '00:00:00' and (g('급행여부') if '급행여부' in ix else '0') == '1':
            n_pass += 1; passed.add((g('주중주말'), g('호선'), g('방향'), g('열차코드'))); continue
        dep = hms_sub(rd_) if rd_ != '00:00:00' else None
        arr_ = hms_sub(ra_) if ra_ != '00:00:00' else None
        if dep is None and arr_ is None: continue
        # 04시 전 시각은 hms_sub가 +24시간으로 바꿈(s1_lastbus_data.hms와 같은 규칙). 첫차(05시~)는 그대로
        line, code, day = g('호선').replace('호선', '').strip(), g('역사코드'), DAYMAP.get(g('주중주말'), g('주중주말'))
        exp = g('급행여부') if '급행여부' in ix else '0'
        names[code] = g('역사명')
        tr[(day, line, g('방향'), exp, g('열차코드'), g('출발역'), g('도착역'))].append(
            (arr_ if arr_ is not None else dep, dep if dep is not None else arr_, code))
    pat = collections.defaultdict(lambda: collections.defaultdict(list))
    n_split = 0
    inv = {v: k for k, v in DAYMAP.items()}
    allch = []
    for (day, line, dr, exp, train, so, de), st in tr.items():
        # '급행' 표시는 실제로 서지 않는 역이 있는 열차만(1호선은 통과 표시가 있는 열차, 9호선 급행은 서는 역만 실려 있음)
        if exp == '1' and line != '9' and (inv.get(day, day), line, dr, train) not in passed:
            exp = '0'
        st.sort()
        # 한 열차 안에서 40분 넘게 비면 다른 열차로 나눔(같은 열차코드를 하루에 두 번 쓴 경우 등 대비)
        chunks, cur = [], [st[0]]
        for a, b in zip(st, st[1:]):
            if b[0] - a[1] > 2400:
                chunks.append(cur); cur = [b]; n_split += 1
            else:
                cur.append(b)
        chunks.append(cur)
        for ch in chunks:
            allch.append((day, line, dr, exp, train, ch))
    # 정차역이 둘뿐인데 그 두 역이 다른 열차(정차역 셋 이상)에서 이웃해 서는 역이 아닌 열차는 사이 역 기록이 없는 회송(입출고)으로 보고 뺌
    # (5호선 59xx 평일 70편: 마천→둔촌동, 둔촌동→상일동, 상일동→강동, 하남검단산→미사 등으로, 둔촌동→상일동 9분처럼 강동에서
    # 방향을 바꿔서는 갈 수 없는 시각: 손님을 태우지 않는 열차를 '1개 역 이동'으로 안내하지 않게)
    adj = collections.defaultdict(set)
    for day, line, dr, exp, train, ch in allch:
        if len(ch) >= 3 and exp == '0':
            for x_, y_ in zip(ch, ch[1:]):
                adj[line].add(frozenset((x_[2], y_[2])))
    n_dead = collections.Counter()
    for day, line, dr, exp, train, ch in allch:
        seqc = tuple(c for _, _, c in ch)
        if len(seqc) < 2: continue
        if len(seqc) == 2 and frozenset(seqc) not in adj[line]:
            n_dead[(line, day)] += 1
            continue
        pat[(line, dr, exp, seqc)][day].append(([[int(a), int(max(a, d))] for a, d, _ in ch], train))
    print('지하철 열차 나눔(40분 넘게 빔)', n_split, '/ 급행 통과역 행 뺌', n_pass, '/ 정차역 둘뿐인 회송으로 보고 뺀 열차', dict(n_dead))
    for (line, dr, exp, seqc), days in pat.items():
        sidx = []
        for c in seqc:
            nm = names[c]; key = (norm(nm), line)
            if key not in stations:
                xy = station_xy(nm, line)
                stations[key] = len(stops)
                n, d = snap(*xy) if xy else (-1, 1e9)
                stops.append([nm if nm.endswith('역') else nm + '역', round(xy[0], 6) if xy else None, round(xy[1], 6) if xy else None, 0, line, n, round(d, 1), -1])
            sidx.append(stations[key])
        tripsd, codesd = {}, {}
        for day, ts in days.items():
            ts.sort(key=lambda t: t[0][0][1])
            tripsd[day] = [t for t, _ in ts]; codesd[day] = [c for _, c in ts]
            sub_trips += len(ts)
        sub_codes[len(routes)] = codesd
        routes.append({'id': f'S{line}-{dr}-{len(routes)}', 'mode': 'subway', 'line': line, 'name': f'{line}호선' + (' 급행' if exp == '1' else ''), 'dir': dr,
                       'color': LINE_COLOR.get(line, '#888'), 'stops': sidx, 'tripsByDay': tripsd})
    # 2호선 순환열차는 시각표에서 성수마다 끊김: 성수에서 끝난 열차가 이어 달리는 열차(같은 열차)를 열차번호로 짝지음.
    # 짝 후보: 성수 도착 뒤 0~3분 안에 성수에서 같은 방향으로 떠나는 열차 중 열차번호가 18~64 크거나(한 바퀴마다 새 번호) 2 큰(26xx 열차) 것.
    # 한 출발 열차에는 도착 열차 하나만: 요일 및 방향마다 후보를 간격이 짧은 순으로 보며 도착 및 출발 열차가 아직 짝이 없을 때만 짝지음.
    # 짝이 없는 열차(차량기지로 들어감 등)에서는 내려서 갈아탐(같은 역 같은 호선 2분)
    n_pair = collections.Counter()
    sname = lambda si: stops[si][0].replace('역', '') if si is not None else None
    cand = collections.defaultdict(list)          # (요일, 방향) → [(간격, 도착 노선, 도착 차편, 출발 노선, 출발 차편)]
    n_arr = collections.Counter()
    for ri, r in enumerate(routes):
        if r.get('mode') != 'subway' or r['line'] != '2' or r['dir'] not in ('IN', 'OUT') or sname(r['stops'][-1]) != '성수':
            continue
        for day, ts in r['tripsByDay'].items():
            for ti, t in enumerate(ts):
                arr = t[-1][0]; code = sub_codes[ri][day][ti]; n_arr[day] += 1
                for rj, q in enumerate(routes):
                    if q.get('mode') != 'subway' or q['line'] != '2' or q['dir'] != r['dir'] or sname(q['stops'][0]) != '성수' or day not in q['tripsByDay']:
                        continue
                    for tj, u in enumerate(q['tripsByDay'][day]):
                        dt_ = u[0][1] - arr
                        if not (0 <= dt_ <= 180):
                            continue
                        try:
                            dc = int(sub_codes[rj][day][tj]) - int(code)
                        except ValueError:
                            continue
                        if 18 <= dc <= 64 or dc == 2:
                            cand[(day, r['dir'])].append((dt_, ri, ti, rj, tj))
    thru = collections.defaultdict(list)
    for (day, dr_), cs in cand.items():
        used_a, used_d = set(), set()
        for dt_, ri, ti, rj, tj in sorted(cs):
            if (ri, ti) in used_a or (rj, tj) in used_d:
                continue
            used_a.add((ri, ti)); used_d.add((rj, tj)); thru[(ri, day)].append([ti, rj, tj]); n_pair[day] += 1
    for (ri, day), out in thru.items():
        routes[ri].setdefault('thru', {})[day] = sorted(out)
    for day, k in n_arr.items():
        n_pair[day + ' 짝 없음'] = k - n_pair[day]
    print('2호선 성수 이어 달리기 짝', dict(n_pair))
print('지하철 패턴', sum(1 for r in routes if r['mode'] == 'subway'), '역(호선별)', len(stations), '운행(요일 합)', sub_trips, '역 좌표', dict(xy_src))

# ---------- 도시 및 광역철도(KRIC 역별 열차시각표) ----------
# 철도산업정보센터 subwayTimetable(역 및 요일마다 그 역에 서는 열차의 열차번호, 도착 및 출발 시각, 한 번 받음)을
# 열차번호로 이어 열차마다 운행을 만듦(서울교통공사 시각표 1~9호선에 없는 노선만 받음). 이용 약관상 제3자 제공 금지라 공개 앱에서는 strip_kric.py로 뺌.
# - 시각은 HHMMSS, 자정 넘은 열차는 000300처럼 옴 → hms_sub(04시 전 +24시간)
# - 방향: 뿌리(노선 끝 역 하나)에서 멀어지면 '상행', 가까워지면 '하행'(kric_clean 5단계: 같은 호선 및 같은 방향 열차를 함께 보는 데만 씀, 표시는 '○○행')
# - 토요일 시각표가 따로 없는 노선(받을 때 시험 역이 모두 '데이터가 없습니다')은 토요일에 휴일 시각표를 씀
k_src, k_stat = None, collections.Counter()
# KRIC 역별 열차시각표 행 정리
#  1) 같은 행(요일, 노선, 열차, 역 및 시각) 겹침은 하나로
#  2) 40분 넘게 빈 곳에서만 열차를 나눔(같은 역 반복으로 나누지 않음)
#  3) 노선별 역 이음 그래프(이웃 정차 쌍)를 역 사이 거리로 최소 신장 나무로 만들어 '노선 순서'로 씀
#  4) 열차마다 노선 순서(나무의 한 길)를 따라 한쪽으로 가고 시각이 앞으로 가는 가장 긴 정차 묶음만 남김:
#     어긋나는 행(다른 역과 시각이 같은 행, 순서를 거스르는 행)은 그 열차가 그 역에 안 서는 것으로 뺌.
#     가장 긴 묶음이 여럿이면 모든 묶음에 드는 행만 남김(어느 쪽이 맞는지 모르면 뺌: 안전 쪽)
#     뺀 행의 역이 그 열차에 따로 없고, 같은 요일에 같은 앞 역 → 그 역 → 뒤 역을 지나는 다른 열차들의 앞뒤 역 사이 시간이
#     이 열차와 똑같으면(그 가운데 80% 넘게 같은 시간 배분) 그 배분으로 그 역 시각을 되살림(우이신설 삼양사거리: 시간표 틀이 같음)
#  5) 방향: 뿌리(노선 끝 역 하나)에서 멀어지면 '상행', 가까워지면 '하행'. 열차번호 짝홀은 쓰지 않음
CITY = (126.978, 37.5665)     # 서울시청(뿌리 고를 때 동점이면 시청에서 먼 끝 역)

def kric_clean(ktr, xy_of, gap=2400, stat=None, log=None, name_of=str):
    """ktr: {(요일, 호선 키, 열차번호): [(도착, 출발, 역 키)]}, xy_of(역 키, 호선 키) → (경도, 위도) 또는 None.
    돌려줌: [(요일, 호선 키, 열차번호, [(도착, 출발, 역 키)], 방향)], 통계 Counter, 뺀 행 목록"""
    stat = stat if stat is not None else collections.Counter()
    dropped = []
    # 1) 겹침
    chunks = []
    for key in sorted(ktr):
        st = ktr[key]
        u = sorted(set(st))
        if len(u) < len(st):
            stat['같은 행 겹침(하나로)'] += len(st) - len(u)
        # 2) 40분 넘게 빈 곳에서 나눔
        cur = [u[0]]
        for x_, y_ in zip(u, u[1:]):
            if y_[0] - x_[1] > gap:
                chunks.append((key, cur)); cur = [y_]; stat['열차 나눔(40분 넘는 빈틈)'] += 1
            else:
                cur.append(y_)
        chunks.append((key, cur))
    # 3) 노선별 이웃 정차 쌍 → 거리 → 최소 신장 나무
    by_line = collections.defaultdict(list)
    for i, (key, ch) in enumerate(chunks):
        by_line[key[1]].append(i)
    out = []
    for lk in sorted(by_line):
        idxs = by_line[lk]
        pair_t = collections.defaultdict(list)
        nodes = set()
        for i in idxs:
            ch = chunks[i][1]
            for (a0, d0, s0), (a1, d1, s1) in zip(ch, ch[1:]):
                nodes.add(s0); nodes.add(s1)
                if s0 != s1:
                    pair_t[frozenset((s0, s1))].append(a1 - d0)
            for _, _, s in ch:
                nodes.add(s)
        # 좌표 없는 역이 낀 쌍은 걸린 시간 × 노선의 보통 속도(좌표 있는 쌍의 중앙값)로 거리를 어림
        dist = {}
        speeds = []
        for e, ts in pair_t.items():
            s0, s1 = tuple(e)
            p, q = xy_of(s0, lk), xy_of(s1, lk)
            if p and q:
                dist[e] = hav(p[0], p[1], q[0], q[1])
                tm = sorted(ts)[len(ts) // 2]
                if tm > 0:
                    speeds.append(dist[e] / tm)
        v_med = sorted(speeds)[len(speeds) // 2] if speeds else 10.0
        for e, ts in pair_t.items():
            if e not in dist:
                tm = sorted(ts)[len(ts) // 2]
                dist[e] = max(tm, 30) * v_med
                stat[f'좌표 없는 역 쌍(시간으로 거리 어림) {lk}'] += 1
        parent = {n: n for n in nodes}
        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]; x = parent[x]
            return x
        adj = collections.defaultdict(set)
        for e in sorted(dist, key=lambda e: (dist[e], sorted(e))):
            s0, s1 = tuple(sorted(e))
            r0, r1 = find(s0), find(s1)
            if r0 != r1:
                parent[r0] = r1; adj[s0].add(s1); adj[s1].add(s0)
        stat[f'나무 쌍(쓴/전체) {lk}'] = f'{sum(len(v) for v in adj.values()) // 2}/{len(dist)}'
        # 나무 성분 및 끝 역(잎)
        comp = {}
        for n in sorted(nodes):
            if n in comp:
                continue
            stack = [n]; comp[n] = n
            while stack:
                x = stack.pop()
                for y in adj[x]:
                    if y not in comp:
                        comp[y] = n; stack.append(y)
        comps = collections.defaultdict(list)
        for n, c in comp.items():
            comps[c].append(n)
        def bfs(src):
            dd = {src: 0}; par = {src: None}; q = collections.deque([src])
            while q:
                x = q.popleft()
                for y in sorted(adj[x]):
                    if y not in dd:
                        dd[y] = dd[x] + 1; par[y] = x; q.append(y)
            return dd, par
        # 끝 역 쌍마다 길(역 순서): 열차는 이 가운데 한 길을 따라 한쪽으로 감
        paths = collections.defaultdict(list)      # 성분 → [역 → 자리]
        leaves_of = {}
        for c, ns in comps.items():
            lv = sorted(n for n in ns if len(adj[n]) <= 1)
            leaves_of[c] = lv
            for i_, a in enumerate(lv):
                dd, par = bfs(a)
                for b in lv[i_ + 1:]:
                    seq = []; x = b
                    while x is not None:
                        seq.append(x); x = par[x]
                    seq.reverse()
                    paths[c].append({s: k for k, s in enumerate(seq)})
            if len(lv) < 2:
                paths[c].append({ns[0]: 0})
        # 4) 열차마다 가장 긴 맞는 묶음
        def best_on(ch, pos):
            # 시각이 앞으로 가고(다음 도착 > 앞 출발) 자리가 한쪽으로 가는 가장 긴 부분열: 오르막 및 내리막 둘 다
            n = len(ch)
            best = None
            for sgn in (1, -1):
                f = [0] * n; g = [0] * n
                okn = [ch[k][2] in pos for k in range(n)]
                for j in range(n):
                    if not okn[j]:
                        continue
                    f[j] = 1
                    for i in range(j):
                        if okn[i] and f[i] + 1 > f[j] and ch[j][0] > ch[i][1] and sgn * (pos[ch[j][2]] - pos[ch[i][2]]) > 0:
                            f[j] = f[i] + 1
                for i in range(n - 1, -1, -1):
                    if not okn[i]:
                        continue
                    g[i] = 1
                    for j in range(i + 1, n):
                        if okn[j] and g[j] + 1 > g[i] and ch[j][0] > ch[i][1] and sgn * (pos[ch[j][2]] - pos[ch[i][2]]) > 0:
                            g[i] = g[j] + 1
                L = max(f) if n else 0
                if L == 0:
                    continue
                on = [k for k in range(n) if okn[k] and f[k] + g[k] - 1 == L]
                lvl = collections.Counter(f[k] for k in on)
                keep = [k for k in on if lvl[f[k]] == 1]       # 모든 가장 긴 묶음에 드는 행만
                cand = (L, len(keep), sgn, keep)
                if best is None or cand[:2] > best[:2]:
                    best = cand
            return best
        root_of = {}
        res = []
        for i in idxs:
            key, ch = chunks[i]
            c = comp[ch[0][2]]
            bestc = None
            for pos in paths[c]:
                b = best_on(ch, pos)
                if b and (bestc is None or b[:2] > bestc[0][:2]):
                    bestc = (b, pos)
            (L, nk, sgn, keep), pos = bestc
            kept = [ch[k] for k in keep]
            bad = [ch[k] for k in range(len(ch)) if k not in keep]
            if bad:
                stat['노선 순서 및 시각과 어긋난 행'] += len(bad)
            res.append((key, kept, c, bad))
        # 4-1) 되살림: 같은 요일 및 같은 앞 역 → 역 → 뒤 역(이웃 정차)의 시간 배분(앞 출발→역 도착, 역 정차, 역 출발→뒤 도착)
        tmpl = collections.defaultdict(collections.Counter)
        for key, kept, c, bad in res:
            for (a0, d0, s0), (a1, d1, s1), (a2, d2, s2) in zip(kept, kept[1:], kept[2:]):
                tmpl[(key[0], s0, s1, s2)][(a1 - d0, d1 - a1, a2 - d1)] += 1
        res2 = []
        for key, kept, c, bad in res:
            have = {s for _, _, s in kept}
            for row in bad:
                s = row[2]
                done = False
                if s not in have:
                    for (a0, d0, s0), (a2, d2, s2) in zip(kept, kept[1:]):
                        cnt = tmpl.get((key[0], s0, s, s2))
                        if not cnt:
                            continue
                        same = {o: n for o, n in cnt.items() if sum(o) == a2 - d0}
                        tot = sum(same.values())
                        if not same or tot < 10:
                            continue
                        o, n = max(same.items(), key=lambda kv: (kv[1], kv[0]))
                        if n / tot <= 0.8:
                            continue
                        new = (d0 + o[0], d0 + o[0] + o[1], s)
                        kept = sorted(kept + [new]); have.add(s); done = True
                        stat['그중 다른 열차의 시간 배분으로 되살림'] += 1
                        hms = lambda v: f'{v // 3600:02d}:{v % 3600 // 60:02d}:{v % 60:02d}'
                        dropped.append((key, row, f'되살림 {hms(new[0])} 도착, {hms(new[1])} 출발(같은 앞뒤 역 열차 {n}/{tot}편의 시간 배분)'))
                        break
                if not done:
                    stat['그중 뺌(그 열차가 그 역에 안 서는 것으로)'] += 1
                    dropped.append((key, row, '순서 및 시각이 노선과 어긋나 뺌'))
            res2.append((key, kept, c))
        res = res2
        # 5) 방향: 성분마다 뿌리(끝 역)를 고름. 한쪽으로 가는 열차가 가장 많아지는 끝 역, 같으면 시청에서 먼 쪽
        for c, lv in leaves_of.items():
            best = None
            for a in lv:
                dd, _ = bfs(a)
                mono = 0
                for key, kept, cc in res:
                    if cc != c or len(kept) < 2:
                        continue
                    ds = [dd.get(s, -1) for _, _, s in kept]
                    if all(x < y for x, y in zip(ds, ds[1:])) or all(x > y for x, y in zip(ds, ds[1:])):
                        mono += 1
                p = xy_of(a, lk)
                far = hav(CITY[0], CITY[1], p[0], p[1]) if p else -1
                cand = (mono, far, a)
                if best is None or cand > best:
                    best = cand
            root_of[c] = (best[2], bfs(best[2])[0])
            if log is not None:
                log.append(f'{lk} {len(comps[c])}역, 끝 역 {", ".join(name_of(x) for x in lv)}, 뿌리 {name_of(best[2])}, 한쪽으로 가는 열차 {best[0]}')
        for key, kept, c in res:
            if len(kept) < 2:
                stat['한 역만 있는 열차(뺌)'] += 1
                continue
            dd = root_of[c][1]
            ds = [dd[s] for _, _, s in kept]
            if not (all(x < y for x, y in zip(ds, ds[1:])) or all(x > y for x, y in zip(ds, ds[1:]))):
                stat['뿌리에서 한쪽으로 가지 않는 열차'] += 1
            dr = '상행' if ds[-1] > ds[0] else '하행'
            out.append((key[0], key[1], key[2], kept, dr))
    return out, stat, dropped

if KRIC and os.path.exists(KRIC):
    k_src = os.path.basename(KRIC)
    KDAY = {'8': '평일', '7': '토요일', '9': '휴일'}
    ktr = collections.defaultdict(list)      # (요일, 호선 키, 열차번호) → [(도착, 출발, 역 키)]
    kname, sat_lines, k_lines = {}, set(), collections.Counter()
    for r in csv.DictReader(open(KRIC, encoding='utf-8-sig')):
        ln = KLINE.get(r.get('선명', ''))
        if not ln:
            k_stat['다른 노선 행'] += 1; continue
        day = KDAY.get(r.get('요청_요일', ''))
        a, d = hms_sub(r.get('arvTm')), hms_sub(r.get('dptTm'))
        if day is None or (a is None and d is None) or not r.get('trnNo'):
            k_stat['요일, 시각 또는 열차번호 없는 행'] += 1; continue
        a = a if a is not None else d
        d = d if d is not None else a
        if d < a:
            if a - d > 12 * 3600:
                d += 86400        # 23:59:30 도착 및 00:00:00 출발(hms_sub가 00시를 +24시간으로 바꿔 보통은 없음)
            else:
                k_stat['출발이 도착보다 이른 행(도착=출발로)'] += 1; d = a
        sk = (r['요청_기관'], r['요청_역'])
        kname[sk] = r.get('역명') or r['요청_역']
        if day == '토요일':
            sat_lines.add(ln[0])
        ktr[(day, ln[0], r['trnNo'])].append((a, d, sk))
        k_lines[ln[0]] += 1
    kpat = collections.defaultdict(lambda: collections.defaultdict(list))
    # 원천 행 정리와 방향: kric_clean 설명 참고.
    # 같은 열차번호를 하루 두 번 쓰는 것(신분당)은 40분 넘게 빈 곳에서만 나누고, 같은 역이 다시 나와도 나누지 않음
    kxy_c = {}
    def kxy(sk, lk):
        k = (norm(kname[sk]), lk)
        if k not in kxy_c:
            kxy_c[k] = station_xy_src(kname[sk], lk)[0]      # 좌표 출처 셈(xy_src)은 아래 역 만들 때 한 번만
        return kxy_c[k]
    kc_log = []
    kres, _, kdrop = kric_clean(ktr, kxy, stat=k_stat, log=kc_log, name_of=lambda sk: kname[sk])
    for day, lk, trn, ch, dr in kres:
        seq = tuple(c for _, _, c in ch)
        kpat[(lk, dr, seq)][day].append([[int(a), int(max(a, d))] for a, d, _ in ch])
    for (day, lk, trn), row, why in kdrop:
        print(f'  KRIC 원천 행 정리: {day} {lk} 열차 {trn} {kname[row[2]]} {row[0] // 3600:02d}:{row[0] % 3600 // 60:02d}:{row[0] % 60:02d}, {why}')
    for l_ in kc_log:
        print('  KRIC 노선 순서:', l_)
    # 이웃 정차 속도 살핌(정리 뒤 남은 것): GTX-A 200km/h, 그 밖 160km/h 넘으면 알림
    kmax = {}
    for day, lk, trn, ch, dr in kres:
        for (a0, d0, s0), (a1, d1, s1) in zip(ch, ch[1:]):
            p_, q_ = kxy(s0, lk), kxy(s1, lk)
            if p_ and q_:
                v_ = hav(p_[0], p_[1], q_[0], q_[1]) / (a1 - d0) * 3.6
                if v_ > kmax.get(lk, (0,))[0]:
                    kmax[lk] = (round(v_, 1), day, trn, kname[s0], kname[s1])
                if v_ > (200 if lk == 'GTX-A' else 160):
                    k_stat['이웃 정차 속도가 너무 빠른 구간(알림)'] += 1
                    print(f'  KRIC 알림: {day} {lk} 열차 {trn} {kname[s0]}→{kname[s1]} {v_:.0f}km/h')
    print('  KRIC 노선별 가장 빠른 이웃 정차(km/h):', {k: v[0] for k, v in sorted(kmax.items())})
    for (lk, dr, seq), days in kpat.items():
        if lk not in sat_lines and '휴일' in days:
            days['토요일'] = [list(t) for t in days['휴일']]
    k_trips = 0
    for (lk, dr, seq), days in sorted(kpat.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        sidx = []
        for sk in seq:
            nm = kname[sk]; key = (norm(nm), lk)
            if key not in stations:
                xy = station_xy(nm, lk)
                stations[key] = len(stops)
                n, d = snap(*xy) if xy else (-1, 1e9)
                disp = re.split(r'[(]', nm)[0].strip()
                stops.append([disp if disp.endswith('역') else disp + '역', round(xy[0], 6) if xy else None, round(xy[1], 6) if xy else None, 0, lk, n, round(d, 1), -1])
            sidx.append(stations[key])
        tripsd = {}
        for day, ts in days.items():
            ts.sort(key=lambda t: t[0][1])
            tripsd[day] = ts
            k_trips += len(ts)
        nm_ = next(v[1] for v in KLINE.values() if v[0] == lk)
        col = next(v[2] for v in KLINE.values() if v[0] == lk)
        routes.append({'id': f'K{lk}-{dr}-{len(routes)}', 'mode': 'subway', 'line': lk, 'name': nm_, 'dir': dr, 'color': col, 'stops': sidx, 'tripsByDay': tripsd})
    k_stat['토요일 따로 있는 노선'] = len(sat_lines)
    print('도시 및 광역철도(KRIC) 노선별 행', dict(k_lines), '/ 패턴', len(kpat), '/ 운행(요일 합)', k_trips,
          '/ 토요일 시각표 있는 노선', sorted(sat_lines), '/ 그 밖', dict(k_stat), '/ 역 좌표(누적)', dict(xy_src))

# 역 묶음(같은 이름 다른 호선) + 출입구
# 이름이 다른 같은 역(4호선 총신대입구(이수) 및 7호선 이수)은 한 역으로, 이름이 바뀐 역(불암산←당고개, 자양←뚝섬유원지)은
# 도보 네트워크의 옛 이름 노드도 씀
GROUP_ALIAS = {'이수': '총신대입구'}
NODE_ALIAS = {'총신대입구': ['이수'], '불암산': ['당고개'], '자양': ['뚝섬유원지']}
DISPLAY = {'총신대입구': '총신대입구(이수)'}
st_group = collections.defaultdict(list)
for (nm0, line), si in stations.items():
    nm = GROUP_ALIAS.get(nm0, nm0)
    # 같은 이름이라도 700m 넘게 떨어진 역은 다른 역으로
    for grp in st_group[nm]:
        a, b = stops[grp[0]], stops[si]
        if a[1] is None or b[1] is None or hav(a[1], a[2], b[1], b[2]) <= 700:
            grp.append(si); break
    else:
        st_group[nm].append([si])
groups = []
st_nodes_by = collections.defaultdict(list)       # 역 이름(정규화) → [[노드, 경도, 위도, 종류, 이름, 유형]]
for v in meta.get('stationNodes', []):
    st_nodes_by[norm(v[4])].append(v)
ent_src = collections.Counter()
for nm, sis in [(nm, sis) for nm, lst in st_group.items() for sis in lst]:
    gi = len(groups)
    x, y = stops[sis[0]][1], stops[sis[0]][2]
    ents = []
    oa = [v for k in [nm] + NODE_ALIAS.get(nm, []) for v in st_nodes_by.get(k, []) if x is None or hav(x, y, v[1], v[2]) <= 700]
    if oa:
        # 서울시 도보 네트워크의 역 접근 노드: 번호는 가까운 OSM 출입구(30m)에서 빌림
        for nd, ex, ey, kindname, _, _ in oa:
            ref = ''
            for e in entr:
                ox, oy = e['geometry']['coordinates']
                if abs(ox - ex) < 0.0005 and abs(oy - ey) < 0.0005 and hav(ex, ey, ox, oy) <= 30:
                    ref = e['properties'].get('ref', '') or ref
            ents.append([round(ex, 6), round(ey, 6), ref, nd, 1 if kindname in ('elev', 'lift') else 0, kindname])
        ent_src['서울시 도보 네트워크'] += 1
    elif x is not None:
        for e in entr:
            ex, ey = e['geometry']['coordinates']
            if hav(x, y, ex, ey) <= 350:
                n, d = snap(ex, ey, 60)
                if n >= 0:
                    ents.append([round(ex, 6), round(ey, 6), e['properties'].get('ref', ''), n, 0, 'osm'])
        ent_src['OSM 출입구' if ents else '출입구 없음(역 좌표)'] += 1
    for si in sis:
        stops[si][7] = gi
    groups.append({'name': DISPLAY.get(nm, nm) + '역', 'x': x, 'y': y, 'stops': sis, 'ent': ents})
# 이름이 같은 다른 역(2호선 신촌과 경의중앙선 신촌, 5호선 양평과 경의중앙선 양평)은 도시 및 광역철도 쪽에 노선 이름을 붙임
n_name = collections.Counter(g['name'] for g in groups)
for g in groups:
    lines_ = {stops[si][4] for si in g['stops']}
    if n_name[g['name']] > 1 and lines_ and lines_ <= KLINE_KEYS:
        base_ = g['name'][:-1] if g['name'].endswith('역') else g['name']
        g['name'] = f"{base_}({'·'.join(LINE_NAME[l] for l in sorted(lines_))})역"
        for si in g['stops']:
            stops[si][0] = g['name']
# 같은 역에 출입구가 여러 역에 겹치면 가장 가까운 역에만 남김
own = {}
for gi, g in enumerate(groups):
    for e in g['ent']:
        d = hav(g['x'], g['y'], e[0], e[1]) if g['x'] is not None else 1e9; k = (e[0], e[1])
        if k not in own or d < own[k][0]: own[k] = (d, gi)
for gi, g in enumerate(groups):
    g['ent'] = [e for e in g['ent'] if own[(e[0], e[1])][1] == gi]
print('역 출입구 출처(역 묶음 수)', dict(ent_src), '엘리베이터나 리프트가 있는 역', sum(1 for g in groups if any(e[4] for e in g['ent'])))

# 갈아타기 걷기: 정류소 및 역 사이 350m 안(직선×1.3, 분당 72m), 같은 역 다른 호선은 5분
xy = np.array([[s[1] or 0, s[2] or 0] for s in stops])
t2 = cKDTree(np.c_[xy[:, 0] * kx, xy[:, 1] * ky])
foot = {}
for i, j in t2.query_pairs(350):
    if stops[i][1] is None or stops[j][1] is None: continue
    if '(가상)' in stops[i][0] or '(가상)' in stops[j][0]: continue       # 가상 정류소는 갈아타기 걷기에서도 뺌
    d = hav(stops[i][1], stops[i][2], stops[j][1], stops[j][2]) * 1.3
    # 일반 버스 정류소끼리, 일반 버스와 N버스 정류소 사이는 200m(직선) 안만, 지하철역과는 350m(역 좌표가 역 가운데라)
    if (stops[i][3] == 2 or stops[j][3] == 2) and stops[i][3] != 0 and stops[j][3] != 0 and d > 200 * 1.3: continue
    foot[(min(i, j), max(i, j))] = int(d / 1.2) + (180 if stops[i][3] == 0 or stops[j][3] == 0 else 0)
xfer = {}
if TRANSFER and os.path.exists(TRANSFER):
    LMAP = {'경원선': '1', '경인선': '1', '경부선': '1',     # '국철'(수서: 수인분당선)은 1호선이 아님
            '수인분당선': '수인분당', '국철': '수인분당', '경의중앙선': '경의중앙', '공항철도': '공항', '신분당선': '신분당',
            '우이신설선': '우이신설', '경춘선': '경춘', '신림선': '신림', '김포골드라인': '김포골드', '서해선': '서해'}
    for enc in ('utf-8-sig', 'cp949'):
        try:
            trows = list(csv.DictReader(open(TRANSFER, encoding=enc))); break
        except UnicodeDecodeError:
            trows = []
    for r in trows:
        try:
            mm, ss = r['환승소요시간'].split(':')[:2]; sec = int(mm) * 60 + int(ss)
        except (ValueError, KeyError):
            continue
        a = str(r['호선']).replace('호선', '').strip(); b = LMAP.get(r['환승노선'].strip(), r['환승노선'].replace('호선', '').strip())
        k = (norm(r['환승역명']), frozenset((a, b)))
        xfer[k] = max(xfer.get(k, 0), sec)
n_x = collections.Counter()
for g in groups:          # 같은 역 다른 호선: 서울교통공사 환승 소요시간 + 60초(최소 2분), 자료가 없으면 5분
    gn = norm(g['name'])
    for a in g['stops']:
        for b in g['stops']:
            if a < b:
                k = (gn, frozenset((str(stops[a][4]), str(stops[b][4]))))
                if k in xfer:
                    foot[(a, b)] = max(120, xfer[k] + 60); n_x['환승 자료'] += 1
                else:
                    foot[(a, b)] = max(foot.get((a, b), 0), 300); n_x['5분(자료 없음)'] += 1
print('같은 역 갈아타기', dict(n_x))
foot = [[i, j, sec] for (i, j), sec in sorted(foot.items())]
# ---------- 버스 경로 모양(정류장 사이를 직선이 아니라 버스가 다니는 도로를 따라 그림) ----------
# N버스는 <N노선 경로좌표 csv>(서울시 노선정보조회 getRoutePath), 일반 버스는 [일반 노선경로 csv](같은 API, 노선 736개)를 씀.
# 방향마다 정류장을 노선 경로 위에 순서대로 맞춤(가까운 경로 구간 중 경로 순서가 거꾸로 가지 않고, 경로 거리가 직선 거리보다 지나치게
# 길지 않은 쪽을 동적 계획법으로 고름). 정류장이 경로에서 60m(없으면 150m) 넘게 떨어지면 그 정류장 앞뒤는 직선으로 이음.
# 결과: 노선 방향마다 'sh'(구글 인코딩 폴리라인, 1e-5도) 및 'si'(정류장마다 그 폴리라인의 꼭짓점 번호, 못 맞추면 -1).
SH_KX, SH_KY = 88000.0, 110540.0      # 서울 근처 경도 및 위도 1도의 m(대략: 맞춤 및 줄이기에만 씀)
SH_NEAR, SH_FAR, SH_TOL = 60.0, 150.0, 2.0


def sh_enc(pts):
    """[(경도, 위도)] → 구글 인코딩 폴리라인(위도 및 경도 순, 정밀도 1e-5)"""
    out, plat, plon = [], 0, 0
    for lon, lat in pts:
        ilat, ilon = int(round(lat * 1e5)), int(round(lon * 1e5))
        for v in (ilat - plat, ilon - plon):
            v = ~(v << 1) if v < 0 else (v << 1)
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1f)) + 63)); v >>= 5
            out.append(chr(v + 63))
        plat, plon = ilat, ilon
    return ''.join(out)


def sh_simplify(P, tol, keep):
    """더글러스-포이커. P: [(x, y)] m, keep: 꼭 남길 꼭짓점 번호 → 남길 번호(오름차순)"""
    n = len(P)
    mark = [False] * n
    mark[0] = mark[-1] = True
    for k in keep:
        mark[k] = True
    anchors = [i for i in range(n) if mark[i]]
    stack = list(zip(anchors, anchors[1:]))
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        ax, ay = P[a]; bx, by = P[b]; dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
        best, bi = -1.0, -1
        for i in range(a + 1, b):
            px, py = P[i]
            t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
            d = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if d > best:
                best, bi = d, i
        if best > tol:
            mark[bi] = True
            stack.append((a, bi)); stack.append((bi, b))
    return [i for i in range(n) if mark[i]]


def sh_match(path, sxy):
    """path: [(경도, 위도)](노선 경로 순서), sxy: 정류장 [(경도, 위도)](방향 안 순서)
    → (정류장마다 (구간 번호, 비율, 거리 m, 경로 위 거리 m) 또는 None, 비용)"""
    P = np.array([(x * SH_KX, y * SH_KY) for x, y in path])
    A, B = P[:-1], P[1:]
    D = B - A
    L2 = (D ** 2).sum(1)
    seglen = np.sqrt(L2)
    cum = np.concatenate([[0.0], np.cumsum(seglen)])
    L2s = np.where(L2 == 0, 1.0, L2)
    cands = []
    for sx, sy in sxy:
        s = np.array((sx * SH_KX, sy * SH_KY))
        t = np.clip(((s - A) * D).sum(1) / L2s, 0.0, 1.0)
        t = np.where(L2 == 0, 0.0, t)
        Q = A + D * t[:, None]
        d = np.sqrt(((Q - s) ** 2).sum(1))
        idx = np.nonzero(d <= SH_FAR)[0]
        C = []
        if len(idx):
            # 경로가 그 정류장 곁을 지나는 번마다(이어진 구간 묶음) 가장 가까운 구간 하나. 60m 넘게 떨어진 것은 비용을 더 매김
            runs = np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)
            for rn in runs:
                j = int(rn[np.argmin(d[rn])]); dj = float(d[j])
                C.append((j, float(t[j]), dj, float(cum[j] + t[j] * seglen[j]), dj if dj <= SH_NEAR else dj + 2 * (dj - SH_NEAR)))
            C = sorted(C, key=lambda c: c[4])[:5]
        cands.append(C)
    # 동적 계획법: 비용 = 정류장 거리(60m 넘으면 더 큼) + 경로 거리가 직선 거리보다 지나치게 긴 만큼(한 바퀴 건너뛰기 막기) + 못 맞춘 정류장마다 150.
    # 경로 순서는 거꾸로 가지 않음(20m까지 봐줌). 앞 6정류장까지 건너뛰어 이을 수 있음(기점 및 차고지처럼 경로 끝과 처음이 함께 가까운 정류장 등)
    INF = float('inf'); SKIP = 150.0; LOOK = 6
    n = len(sxy)
    best = [[(INF, None)] * len(C) for C in cands]
    for k, C in enumerate(cands):
        for ci, c in enumerate(C):
            v0, bk = SKIP * k + c[4], None
            for kp in range(max(0, k - LOOK), k):
                if not cands[kp]:
                    continue
                straight = math.hypot((sxy[k][0] - sxy[kp][0]) * SH_KX, (sxy[k][1] - sxy[kp][1]) * SH_KY)
                for pi, pc in enumerate(cands[kp]):
                    bv = best[kp][pi][0]
                    if bv == INF or c[3] < pc[3] - 20:
                        continue
                    ex = (c[3] - pc[3]) - (1.5 * straight + 200)
                    v = bv + SKIP * (k - kp - 1) + c[4] + (0.05 * ex if ex > 0 else 0.0)
                    if v < v0:
                        v0, bk = v, (kp, pi)
            best[k][ci] = (v0, bk)
    res = [None] * n
    fin, at = SKIP * n, None
    for k in range(n):
        for ci in range(len(cands[k])):
            v = best[k][ci][0] + SKIP * (n - 1 - k)
            if v < fin:
                fin, at = v, (k, ci)
    while at is not None:
        k, ci = at
        res[k] = cands[k][ci][:4]
        at = best[k][ci][1]
    # 경로 거리가 직선의 3배 + 1km를 넘는 곳은 못 맞춘 것으로(그 앞뒤는 직선)
    prev = None
    for k in range(n):
        if res[k] is None:
            continue
        if prev is not None:
            straight = math.hypot((sxy[k][0] - sxy[prev][0]) * SH_KX, (sxy[k][1] - sxy[prev][1]) * SH_KY)
            if res[k][3] - res[prev][3] > 3 * straight + 1000:
                res[k] = None; continue
        prev = k
    return res, fin


def sh_build(path, M):
    """맞춘 결과로 방향의 경로 모양(첫 맞춘 정류장 ~ 마지막 맞춘 정류장, 정류장 자리를 꼭짓점으로 넣음) → (폴리라인 문자열, si)"""
    pts, si = [], [-1] * len(M)
    last = None              # (구간 번호, 비율)
    for k, m in enumerate(M):
        if m is None:
            continue
        j, t, _, _ = m
        q = (path[j][0] + (path[j + 1][0] - path[j][0]) * t, path[j][1] + (path[j + 1][1] - path[j][1]) * t)
        if last is not None and j > last[0]:
            for v in range(last[0] + 1, j + 1):
                pts.append(path[v])
        pts.append(q)
        si[k] = len(pts) - 1
        last = (j, t)
    if len(pts) < 2:
        return None, None
    XY = [(x * SH_KX, y * SH_KY) for x, y in pts]
    keep = sh_simplify(XY, SH_TOL, [i for i in si if i >= 0])
    newi = {o: n for n, o in enumerate(keep)}
    return sh_enc([pts[i] for i in keep]), [newi[i] if i >= 0 else -1 for i in si]


def sh_path_rows(rows_iter, key_fn, ord_fn):
    out = collections.defaultdict(list)
    for r in rows_iter:
        out[key_fn(r)].append((ord_fn(r), float(r['gpsX']), float(r['gpsY'])))
    return {k: [(x, y) for _, x, y in sorted(v)] for k, v in out.items()}


RPATH = sys.argv[11] if len(sys.argv) > 11 else None       # 일반 버스 노선경로.csv(getRoutePath, 노선 736개)
sh_st = collections.Counter()
npaths = sh_path_rows(csv.DictReader(open(SHAPES, encoding='utf-8-sig')), lambda r: r['노선'], lambda r: int(r['순번']))
bpaths = collections.defaultdict(list)                       # 노선 이름 → [경로](같은 이름 노선이 둘이면 둘 다: 맞춤 비용이 작은 쪽)
if RPATH and os.path.exists(RPATH):
    for (rid_, nm_), pth in sh_path_rows(csv.DictReader(open(RPATH, encoding='utf-8-sig')), lambda r: (r['route_id'], r['route_nm']), lambda r: int(r['no'])).items():
        bpaths[nm_].append(pth)
for r in routes:
    if r['mode'] == 'nbus':
        cand = [npaths[r['line']]] if r['line'] in npaths else []
    elif r['mode'] == 'bus':
        cand = bpaths.get(r['line'], [])
    else:
        continue
    sxy = [(stops[s][1], stops[s][2]) for s in r['stops']]
    if not cand:
        sh_st[f"{r['mode']} 경로 없음(직선)"] += 1; continue
    best = None
    for pth in cand:
        if len(pth) < 2:
            continue
        M, cost = sh_match(pth, sxy)
        nm = sum(m is not None for m in M)
        if best is None or (nm, -cost) > (best[2], -best[1]):
            best = (M, cost, nm, pth)
    if best is None or best[2] < 2:
        sh_st[f"{r['mode']} 맞춤 실패(직선)"] += 1; continue
    M, _, nm, pth = best
    enc, si = sh_build(pth, M)
    if enc is None:
        sh_st[f"{r['mode']} 맞춤 실패(직선)"] += 1; continue
    r['sh'], r['si'] = enc, si
    sh_st[f"{r['mode']} 방향"] += 1
    sh_st[f"{r['mode']} 정류장"] += len(M)
    sh_st[f"{r['mode']} 못 맞춘 정류장(앞뒤 직선)"] += len(M) - nm
    sh_st[f"{r['mode']} 폴리라인 글자"] += len(enc)
print('버스 경로 모양', dict(sh_st))

# ---------- 지하철 및 철도 선로 모양(역 사이를 직선이 아니라 실제 선로를 따라 그림) ----------
# <osm 폴더>/rail.json(만들기\osm_rail.py: OpenStreetMap의 철도 노선 관계(route=subway, train 및 light_rail)와 그 선로 길)을 씀.
# 호선마다 그 호선 노선 관계에 든 선로만으로 그래프를 만들고, 이웃한 두 역 사이를 가장 짧은 선로 길로 이음(역 좌표에서 300m 안의 선로 점 여럿(
# 복선이라 두 선로 중 가까운 쪽)에서, 역에서 선로 점까지는 3배로 쳐서 가장 가까운 점을 고름. 선로에는 25m마다 점을 넣어 둠). 길이가 직선의 2.5배 + 1km를 넘거나 길이 없으면 직선. 결과: out['railSeg'] = {'작은 정류장 번호,큰 번호': 폴리라인}
# (작은 번호 역 → 큰 번호 역 방향, 반대로 갈 때는 뒤집어 씀).
import heapq
RAIL_REL = {   # 호선 → OSM 노선 관계 이름의 앞부분
    '1': ('수도권 전철 1호선',), '2': ('서울 지하철 2호선',), '3': ('수도권 전철 3호선',), '4': ('수도권 전철 4호선',),
    '5': ('서울 지하철 5호선', '하남선'), '6': ('서울 지하철 6호선', '응암순환선'), '7': ('서울 지하철 7호선',), '8': ('서울 지하철 8호선', '별내선'),
    '9': ('서울 지하철 9호선',), '수인분당': ('수인·분당선',), '경의중앙': ('경의·중앙선',), '경춘': ('수도권 전철 경춘선',),
    '공항': ('인천국제공항철도',), '신분당': ('신분당선',), '우이신설': ('우이신설선',), '신림': ('서울 경전철 신림선', '신림선'),
    '서해': ('수도권 전철 서해선',), 'GTX-A': ('수도권 광역급행철도 A선',), '김포골드': ('김포 골드라인',)}
RAIL_SNAP, RAIL_K, RAIL_SNAPW = 300.0, 24, 3.0     # 역 좌표 → 선로 점은 300m 안, 그 거리는 3배로 쳐서 가장 가까운 선로 점을 고름
rail_st = collections.Counter()
railSeg = {}
RAILJ = os.path.join(OSM, 'rail.json')
if os.path.exists(RAILJ):
    RJ = json.load(open(RAILJ, encoding='utf-8'))
    rways = RJ['ways']
    def rail_graph(prefixes):
        wids = set()
        for R in RJ['rels']:
            nm = R['tags'].get('name') or ''
            if R['tags'].get('type') == 'route' and any(nm.startswith(p) for p in prefixes):
                wids.update(str(ref) for ty, ref, role in R['members'] if ty == 'w')
        adj = collections.defaultdict(list); xy = {}
        for wid in wids:
            w = rways.get(wid)
            if not w:
                continue
            ns, cs = w['n'], w['c']
            for k_, ((a, ca), (b, cb)) in enumerate(zip(zip(ns, cs), zip(ns[1:], cs[1:]))):
                d = hav(ca[0], ca[1], cb[0], cb[1])
                # 긴 곧은 선로(점이 양 끝에만 있는 길)도 역 가까이에 점이 있게 25m마다 점을 넣음
                m_ = max(1, int(math.ceil(d / 25.0)))
                chain = [a] + [(wid, k_, j) for j in range(1, m_)] + [b]
                for j in range(1, m_):
                    t_ = j / m_
                    xy[(wid, k_, j)] = [ca[0] + (cb[0] - ca[0]) * t_, ca[1] + (cb[1] - ca[1]) * t_]
                xy[a] = ca; xy[b] = cb
                for u, v in zip(chain, chain[1:]):
                    adj[u].append((v, d / m_)); adj[v].append((u, d / m_))
        ids = list(xy)
        tree = cKDTree(np.array([(xy[i][0] * SH_KX, xy[i][1] * SH_KY) for i in ids])) if ids else None
        return adj, xy, ids, tree
    def rail_path(G, A, B):
        adj, xy, ids, tree = G
        if tree is None:
            return None
        def near(p):
            dd, ii = tree.query((p[0] * SH_KX, p[1] * SH_KY), k=min(RAIL_K, len(ids)))
            return [(ids[i], d) for d, i in zip(np.atleast_1d(dd), np.atleast_1d(ii)) if d <= RAIL_SNAP]
        SA, SB = near(A), near(B)
        if not SA or not SB:
            return None
        tgt = {n: RAIL_SNAPW * d for n, d in SB}
        dist, prev, pq, cnt = {}, {}, [], 0
        for n, d in SA:
            d *= RAIL_SNAPW
            if d < dist.get(n, 1e18):
                dist[n] = d; prev[n] = None; cnt += 1; heapq.heappush(pq, (d, cnt, n))
        straight = hav(A[0], A[1], B[0], B[1])
        limit = 2.5 * straight + 1000 + RAIL_SNAP * 2 * RAIL_SNAPW
        best, bn = 1e18, None
        while pq:
            d, _, n = heapq.heappop(pq)
            if d > dist.get(n, 1e18) or d >= best or d > limit:
                continue
            if n in tgt and d + tgt[n] < best:
                best, bn = d + tgt[n], n
            for m, w in adj[n]:
                nd = d + w
                if nd < dist.get(m, 1e18):
                    dist[m] = nd; prev[m] = n; cnt += 1; heapq.heappush(pq, (nd, cnt, m))
        if bn is None:
            return None
        pts = []
        while bn is not None:
            pts.append(tuple(xy[bn])); bn = prev[bn]
        pts = pts[::-1]
        if sum(hav(p[0], p[1], q[0], q[1]) for p, q in zip(pts, pts[1:])) > 2.5 * straight + 1000:
            return None
        return pts
    graphs = {}
    for r in routes:
        if r['mode'] != 'subway':
            continue
        key = str(r['line'])
        if key not in RAIL_REL:
            rail_st['호선 관계 없음(직선)'] += 1; continue
        if key not in graphs:
            graphs[key] = rail_graph(RAIL_REL[key])
        for a, b in zip(r['stops'], r['stops'][1:]):
            k = f'{min(a, b)},{max(a, b)}'
            if k in railSeg or a == b:
                continue
            lo, hi = (a, b) if a < b else (b, a)
            A, B = (stops[lo][1], stops[lo][2]), (stops[hi][1], stops[hi][2])
            if A[0] is None or B[0] is None:
                railSeg[k] = None; rail_st['좌표 없음'] += 1; continue
            pts = rail_path(graphs[key], A, B)
            if not pts or len(pts) < 2:
                railSeg[k] = None; rail_st['선로 못 찾음(직선)'] += 1; continue
            XY = [(x * SH_KX, y * SH_KY) for x, y in pts]
            keep = sh_simplify(XY, 3.0, [])
            railSeg[k] = sh_enc([pts[i] for i in keep])
            rail_st['선로 따라'] += 1
    railSeg = {k: v for k, v in railSeg.items() if v}
    rail_st['폴리라인 글자'] = sum(len(v) for v in railSeg.values())
else:
    rail_st['rail.json 없음(직선)'] += 1
print('지하철 및 철도 선로 모양', dict(rail_st))

out = {'v': 1, 'stops': stops, 'routes': routes, 'stations': groups, 'foot': foot, 'lineNames': LINE_NAME, 'railSeg': railSeg,
       'src': {'nbus': nbt['설명'], 'subway': os.path.basename(TT) if TT else None, 'rail': k_src, 'bus': rb_src,
               'transfer': os.path.basename(TRANSFER) if TRANSFER else None, 'walk': meta.get('source'),
               'shape': {'nbus': os.path.basename(SHAPES), 'bus': os.path.basename(RPATH) if RPATH else None,
                         'rail': 'OpenStreetMap 철도 노선 관계' if os.path.exists(RAILJ) else None}}}
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('stops', len(stops), 'routes', len(routes), 'stations', len(groups), 'foot', len(foot), 'MB', round(os.path.getsize(OUT) / 1e6, 2))
