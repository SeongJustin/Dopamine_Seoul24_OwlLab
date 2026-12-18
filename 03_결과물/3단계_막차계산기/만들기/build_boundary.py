# 시 경계 환승 안내(boundary.json): 시 경계 거점(시범 남태령 및 복정 + 경계 가까운 N버스 정류소)에서 N버스 ↔ 경기 버스 갈아타기.
# js/boundary.js 및 boundary.html이 씀
# 사용: python build_boundary.py [경기버스 폴더[,폴더…]] [출력 json] [--incheon <인천 정적 폴더>]
#   기본: <프로젝트>/01_원천데이터/경기버스/<가장 최근 날짜 폴더>(시범 둘) + <가장 최근 날짜_경계 폴더>(경계 거점) 및 ../data/boundary.json
#   (프로젝트 폴더는 환경 변수 PROJ로 바꿈). Python(numpy, pandas, pyarrow 및 scipy), 1분 안.
# 자료
# - 경기 버스: 경기도 버스정보(GBIS) 공공데이터. scripts/gg_bus_collect.py가 받은 주변정류소, 정류소경유노선, 노선정보 및 노선경유정류소 csv
#   (거점 500m 안 정류소, 그 정류소에 서는 노선의 요일별 기점 및 종점(회차지) 첫차와 막차, 최소 및 최대 배차, 경유 정류소 순서와 좌표).
#   여러 폴더를 합침(같은 노선은 뒤 폴더). 경계 거점은 _경계 폴더의 대상.csv(pick_boundary_targets.py가 고르고 받음 = Y인 곳), 시범 둘이 맨 앞.
# - N버스: 밤 유형별 현행안 시각(prep_nbus_trips.py를 임시 폴더로 돌려 얻음: 앱 시각표는 이 두 밤 유형의 평균이므로 평균이 transit.json.gz와
#   같은지 먼저 봄). 못 돌리면 앱 시각표(평일 및 휴일 전날 평균)를 두 밤 유형에 같이 씀.
# - 서울 버스(경기로 가는 540 및 302 등: GBIS에 노선 정보가 없음): 막차계산기 일반 버스 추정(transit.json.gz, 평일, 토요일 및 휴일)의 밤 차편.
#   아침 첫차는 앱에 아직 없어 넣지 않음.
# - 걷는 시간: 막차계산기 걷는 길(walk.bin.gz)로, 분당 72m, 횡단보도마다 30초(engine.js와 같음). 같은 정류소면 0.
# 경기 버스 정류소 시각(추정)
# - 정류소 시각 = 기점(위 방향) 또는 회차지(아래 방향) 출발 시각 + 그 정류소까지 걸리는 시간.
#   걸리는 시간 = 정류소 사이 거리로 잰 시간(2km 넘는 구간은 시속 60km, 나머지는 거리 × 1.15를 시속 22km + 정류소마다 20초)
#   × 노선 배율. 배율 = GBIS '회차지 첫차 − 기점 첫차'(막차는 '회차지 막차 − 기점 막차') ÷ 같은 식으로 잰 위 방향 시간.
#   그 값이 15~240분이 아니거나 배율이 0.45~1.6을 벗어나면(양쪽 차고지 출발 및 출퇴근 노선 등) 쓸 수 있는 노선 배율의 중앙값.
#   회차지에서 바로 타는 노선(반디1 및 231 등 복정역환승센터 1번승강장)은 GBIS 시각 그대로.
# - 자정 넘은 시각: 04시 전 시각은 앞날 운행으로 봄(막차계산기와 같은 규칙). 첫차가 04시 전이거나 20시 뒤, 또는 운행이 6시간 안인
#   노선(반디1, N8842, 500-1A 등 심야 또는 짧은 운행)은 첫차부터 배차(심야 배차 → 최소 배차)마다 차편을 늘어놓고 막차를 더함.
# - 요일: GBIS 평일, 토요일, 일요일 및 공휴일(공휴일 칸이 비면 일요일). 밤 n의 막차 쪽은 n일, 첫차 쪽은 n+1일의 요일(화면이 고름).
# 인천: 인천 버스 API가 열리지 않아(오류 04) 자료가 없음. --incheon <01_원천데이터/인천_버스/정적_날짜 폴더>를 주면 같은 틀(INCHEON_COLS)로
#   읽어 노선 및 정류소를 붙임: 열 이름은 incheon_static.py가 받은 XML 항목 이름이라 실제 자료로 한 번 맞춰 봐야 함. 경계 거점(HUBS)도 더해야 함.
import contextlib, csv, gzip, io, json, math, os, re, runpy, statistics, sys, tempfile, time, collections
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))
APPD = os.path.join(HERE, '..', 'data')
args = sys.argv[1:]
INCH = None
if '--incheon' in args:
    i = args.index('--incheon'); INCH = args[i + 1]; del args[i:i + 2]
GG_ROOT = os.path.join(PROJ, '01_원천데이터', '경기버스')


def default_gg():
    ds = os.listdir(GG_ROOT)
    plain = sorted(d for d in ds if re.fullmatch(r'\d{8}', d))
    edge = sorted(d for d in ds if re.fullmatch(r'\d{8}_경계(_\d{4})?', d))
    return [os.path.join(GG_ROOT, d) for d in plain[-1:] + edge[-1:]]


GGS = args[0].split(',') if args else default_gg()
OUT = args[1] if len(args) > 1 else os.path.join(APPD, 'boundary.json')
DATA2 = os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')

# 시범 거점: 이름, 중심 좌표(막차계산기 역 좌표, gg_bus_collect.py와 같음), GBIS 기준역 이름 및 방면. 경계 거점은 아래 대상.csv에서 더함
HUBS = [
    {'id': 'namtaeryeong', 'name': '남태령', 'gbis': '남태령역', 'xy': (126.989134, 37.463873), 'side': '과천 · 안양 · 군포 · 수원 방면', 'area': '과천', 'pilot': True},
    {'id': 'bokjeong', 'name': '복정', 'gbis': '복정역', 'xy': (127.126732, 37.471052), 'side': '성남 · 광주 · 하남 방면', 'area': '성남', 'pilot': True},
]
N_RADIUS = 400            # 거점 중심에서 이만큼 안의 N버스 정류소
CITY_V, HWY_V, DETOUR, DWELL, HWY_D = 22.0, 60.0, 1.15, 20.0, 2000.0   # 시내 시속, 2km 넘는 구간 시속, 거리 배수, 정류소마다 초 및 고속 구간 문턱(m)
K_LO, K_HI, T_LO, T_HI, K_CAP = 0.45, 1.6, 15, 240, 1.0
UNC0, UNC_R = 3.0, 0.2    # 추정 폭(분) = 3 + 걸리는 시간 × 0.2: 회차지에서 바로 타면 0(GBIS 시각 그대로)
DAY0 = 240                # 04시 전 시각은 앞날 운행
SPEED = 1.2               # 걷는 속도(engine.js)
CROSS_WAIT = 30
GDAYS = ['평일', '토요일', '일요일', '공휴일']
GCOLS = {'평일': ('up', 'down', 'peekAlloc', 'nPeekAlloc'), '토요일': ('satUp', 'satDown', 'satPeekAlloc', 'satNPeekAlloc'),
         '일요일': ('sunUp', 'sunDown', 'sunPeekAlloc', 'sunNPeekAlloc'), '공휴일': ('weUp', 'weDown', 'wePeekAlloc', 'weNPeekAlloc')}
TYPE_SHORT = {'직행좌석형시내버스': '직행좌석', '일반형시내버스': '일반', '좌석형시내버스': '좌석', '광역급행형시내버스': '광역급행',
              '일반형시외버스': '시외', '직행좌석형시외버스': '시외', '리무진형 공항버스': '공항', '좌석형 공항버스': '공항', '마을버스': '마을'}
# 인천 BIS(6280000) 정적 자료 열 이름 후보: incheon_static.py가 XML 항목 이름을 그대로 열 이름으로 씀(자료가 오면 확인)
INCHEON_COLS = {'route_id': ['_ROUTEID', 'ROUTEID'], 'route_no': ['ROUTENO'], 'route_type': ['ROUTETPCD'],
                'first': ['FBUS_DEPHMS', 'FBUS_DEPTIME'], 'last': ['LBUS_DEPHMS', 'LBUS_DEPTIME'],
                'alloc_min': ['MIN_ALLOCGAP'], 'alloc_max': ['MAX_ALLOCGAP'], 'turn_stop': ['TURN_BSTOPID'], 'dest': ['DEST_BSTOPNM'],
                'seq': ['PATHSEQ'], 'stop_id': ['BSTOPID'], 'stop_name': ['BSTOPNM'], 'x': ['POSX'], 'y': ['POSY'], 'ars': ['SHORT_BSTOPID']}

R_EARTH = 6371008.8
def hav(x1, y1, x2, y2):
    p1, p2 = math.radians(y1), math.radians(y2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(x2 - x1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))
def hmin(s):
    """'05:40' → 340분, '0' 및 빈칸 → None"""
    s = (s or '').strip()
    m = re.fullmatch(r'(\d{1,2}):?(\d{2})', s)
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None
def read_csv(p):
    return list(csv.DictReader(open(p, encoding='utf-8-sig')))
def is_virtual(nm):
    return '(경유)' in nm or '(미정차)' in nm or '(가상)' in nm
def city_of(admin, region):
    """'경기도 성남시 수정구' → 성남, '서울특별시 …' → None(서울)"""
    a = (admin or '').split()
    if a and a[0].startswith('서울'):
        return None
    if a and a[0].startswith('인천'):
        return '인천'
    if len(a) >= 2:
        return re.sub(r'(시|군)$', '', a[1])
    r = (region or '').strip()
    return None if not r or r == '서울' else r

# ---------- 경기 버스(GBIS) ----------
around, via, info, seqs = [], [], {}, {}
seen_a, seen_v = set(), set()
for GG in GGS:
    src_files = {k: os.path.join(GG, f'{k}.csv') for k in ('주변정류소', '정류소경유노선', '노선정보', '노선경유정류소')}
    for k in ('주변정류소', '정류소경유노선', '노선경유정류소'):
        if not os.path.exists(src_files[k]):
            sys.exit(f'[ERROR] 경기 버스 자료가 없음: {src_files[k]}. scripts/gg_bus_collect.py로 받은 폴더를 주세요')
    for r in read_csv(src_files['주변정류소']):
        if (r['기준역'], r['stationId']) not in seen_a:
            seen_a.add((r['기준역'], r['stationId'])); around.append(r)
    for r in read_csv(src_files['정류소경유노선']):
        if (r['stationId'], r['routeId'], r['staOrder']) not in seen_v:
            seen_v.add((r['stationId'], r['routeId'], r['staOrder'])); via.append(r)
    if os.path.exists(src_files['노선정보']):            # 서울 노선만 받은 폴더는 노선 정보가 없음
        info.update({r['routeId']: r for r in read_csv(src_files['노선정보'])})
    fs = collections.defaultdict(list)
    for r in read_csv(src_files['노선경유정류소']):
        fs[r['routeId']].append(r)
    for rid, v in fs.items():
        v.sort(key=lambda r: int(r['stationSeq']))
        seqs[rid] = v
    tp = os.path.join(GG, '대상.csv')                   # 경계 거점(받음 = Y)
    if os.path.exists(tp):
        have = {h['gbis'] for h in HUBS}
        for r in read_csv(tp):
            nm = (r.get('GBIS기준') or r.get('이름') or '').strip()
            if r.get('받음') == 'Y' and nm not in have:
                HUBS.append({'id': r.get('id') or f'gb{len(HUBS) + 1:02d}', 'name': r.get('이름') or nm, 'gbis': nm,
                             'xy': (float(r['경도']), float(r['위도'])), 'side': None, 'area': (r.get('바깥시군') or '').strip(), 'pilot': False})
                have.add(nm)
print('경기 버스 자료:', ', '.join(os.path.basename(d) for d in GGS), f'(정류소 {len(around)}, 경유 {len(via)}, 노선 정보 {len(info)}, 경유 정류소 노선 {len(seqs)}'
      f', 거점 {len(HUBS)}곳)')


def seg_minutes(ss, a, b):
    """경유 정류소 목록(순번 1부터)에서 순번 a → b 걸리는 시간(분, 배율 전)과 거리(m)"""
    t = L = 0.0
    for p, q in zip(ss[a - 1:b - 1], ss[a:b]):
        d = hav(float(p['x']), float(p['y']), float(q['x']), float(q['y']))
        L += d
        t += d / (HWY_V / 3.6) if d > HWY_D else d * DETOUR / (CITY_V / 3.6)
        if not is_virtual(q['stationName']):
            t += DWELL
    return t / 60.0, L


def windows(I, day):
    """노선 정보 한 줄에서 그 요일의 (위 방향, 아래 방향) 첫차 및 막차(분)와 (최소, 최대, 심야) 배차. 운행이 없으면 None"""
    up, dn, a1, a2 = GCOLS[day]
    def w(pfx):
        f, l = hmin(I.get(pfx + 'FirstTime')), hmin(I.get(pfx + 'LastTime'))
        if f is None or l is None or (f == 0 and l == 0):
            return None
        return (f, l)
    res = (w(up), w(dn))
    al = (int(I.get(a1) or 0), int(I.get(a2) or 0))
    if day == '공휴일' and res == (None, None):      # 공휴일 칸이 비면 일요일
        return windows(I, '일요일')
    return res, al


# 노선 배율: GBIS '회차지 출발 − 기점 출발'(첫차 짝 및 막차 짝) ÷ 위 방향 거리 시간. 회차지에서 쉬는 시간이 섞여 길게 나오므로
# 두 짝 가운데 작은 쪽을 씀(쓸 수 있는 짝이 없으면 다른 노선 배율의 중앙값)
K = {}
for rid, I in info.items():
    ss = seqs.get(rid)
    if not ss:
        continue
    ts = int(ss[0]['turnSeq'])
    model, _ = seg_minutes(ss, 1, ts)
    ks = []
    for f1, f2 in (('upFirstTime', 'downFirstTime'), ('upLastTime', 'downLastTime')):
        a, b = hmin(I.get(f1)), hmin(I.get(f2))
        if a is not None and b is not None and model > 0:
            T = (b - a) % 1440
            if T_LO <= T <= T_HI and K_LO <= T / model <= K_HI:
                ks.append(T / model)
    if ks:
        K[rid] = min(min(ks), K_CAP)             # 1을 넘으면 쉬는 시간이 섞인 것으로 봄
K_MED = statistics.median(K.values())
print(f'노선 배율: {len(K)}개 노선(노선 정보 {len(info)}개) 중앙값 {K_MED:.2f}, 25~75% {sorted(K.values())[len(K) // 4]:.2f}~{sorted(K.values())[3 * len(K) // 4]:.2f}')


def runs_of(F, L, h):
    """첫차와 막차(분, 정규화), 배차 h로 차편 늘어놓기"""
    if L <= F or not h:
        return [F] if L <= F else [F, L]
    out, t = [], F
    while t < L - h / 2:
        out.append(t); t += h
    return out + [L]


def stop_days(I, ss, way, p):
    """노선 정보 I 및 경유 목록 ss에서 순번 p 정류소의 요일별 [첫, 막, 최소 배차, 최대 배차, 차편 | null](초, 운행일 0시 기준)와
    걸리는 시간(분), 출발 기준 정류소 이름 및 거리(m). way = 'up' | 'down'"""
    ts = int(ss[0]['turnSeq'])
    a = 1 if way == 'up' else ts
    model, dist = seg_minutes(ss, a, p) if p > a else (0.0, 0.0)
    k = K.get(I['routeId'], K_MED)
    run = (model * k, model * k)
    days = {}
    for day in GDAYS:
        (wu, wd), al = windows(I, day)
        win = wu if way == 'up' else wd
        if win is None:
            days[day] = None
            continue
        f, l = win
        F = f + (1440 if f < DAY0 else 0)
        L = F + (l - f) % 1440
        night = f < DAY0 or f >= 20 * 60 or (L - F) <= 360
        hmin_, hmax_ = al
        h_night = int(I.get('nightAlloc') or 0) or hmin_ or hmax_
        rec = [round((F + run[0]) * 60), round((L + run[1]) * 60), hmin_ or None, hmax_ or None, None]
        if night:
            rec[4] = [round((t + (run[0] if i == 0 else run[1])) * 60) for i, t in enumerate(runs_of(F, L, h_night))]
            rec[2] = rec[3] = h_night or None
        days[day] = rec
    base = ss[a - 1]['stationName']
    return days, round(run[0], 1), base, round(dist), round(k, 2)


# ---------- 막차계산기 자료(N버스 정류소, 앱 차편 및 일반 버스) ----------
TR = json.load(gzip.open(os.path.join(APPD, 'transit.json.gz'), 'rt', encoding='utf-8'))
ST = TR['stops']
APP_N = {r['id']: r for r in TR['routes'] if r['mode'] == 'nbus'}
APP_B = [r for r in TR['routes'] if r['mode'] == 'bus']


# ---------- N버스 밤 유형별 시각(prep_nbus_trips.py: 앱과 같은 계산) ----------
def night_sec(m):
    return int(round(86400 + 60.0 * m))
NB = None           # (노선, 방향) → {'wd': [[정류소별 초] …], 'he': …}, 정류소 ID 목록, 방면
nb_src = '앱 시각표(평일 및 휴일 전날 평균)를 두 밤 유형에 같이 씀'


def nb_from_prep(env):
    """prep_nbus_trips.py를 임시 출력으로 돌려 밤 유형별 시각을 얻고, 그 평균이 앱 시각표와 같은지 봄 → (NB, 다른 방향 목록)"""
    prep = os.path.join(HERE, 'prep_nbus_trips.py')
    tmp_out = os.path.join(tempfile.mkdtemp(prefix='owl_boundary_'), 'nbus_trips.json')
    argv0, env0 = sys.argv, {k: os.environ.get(k) for k in env}
    sys.argv = [prep, DATA2, tmp_out]
    os.environ.update(env)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            GP = runpy.run_path(prep, run_name='__main__')
    finally:
        sys.argv = argv0
        for k, v in env0.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    per, RR = GP['per'], GP['sim'].R
    dir_stops = GP.get('dir_stops')            # 방향 1 맨 앞 회차 정류소(NBUS_TURN_BOARD)까지 prep과 같은 정류소 순서
    SHIFT = GP.get('SHIFT') or {}              # 차편별 쉬는 시간(분, NBUS_REST): 두 밤 유형에 같이 더함
    nb, bad = {}, []
    for (rt, di), v in per.items():
        stops_ = RR[rt]['stops']; Kt = RR[rt]['turn']
        idx = dir_stops(rt, di) if dir_stops else (list(range(0, Kt)) if di == 0 else list(range(Kt, len(stops_))))
        ids = [stops_[k]['id'] for k in idx]
        sh = SHIFT.get((rt, di)) or [0.0] * len(v['평일'])
        shv = [x if isinstance(x, (list, tuple)) else [x] * len(v['평일'][j]) for j, x in enumerate(sh)]   # 차편마다 정류소별 값(prep) 또는 한 값
        wd = [[night_sec(x + shv[j][i]) for i, x in enumerate(t)] for j, t in enumerate(v['평일'])]
        he = [[night_sec(x + shv[j][i]) for i, x in enumerate(t)] for j, t in enumerate(v['휴일전날'])]
        app = APP_N.get(f'{rt}-{di}')
        if app is None or len(app['trips']) != len(wd) or len(app['stops']) != len(ids):
            bad.append(f'{rt}-{di}'); continue
        # 앱 차편 = 두 밤 유형을 운행 순서로 짝지어 평균하고 차편별 쉬는 시간을 더한 뒤 정류소마다 정렬(prep_nbus_trips.py): 그 계산을 다시 해 대조
        avg = [[(x + y) / 2 + shv[j][i] for i, (x, y) in enumerate(zip(ra, rb))] for j, (ra, rb) in enumerate(zip(v['평일'], v['휴일전날']))]
        cols = [sorted(c) for c in zip(*avg)]
        if any(abs(night_sec(cols[i][j]) - app['trips'][j][i]) > 1 for i in range(len(cols)) for j in range(len(avg))):
            bad.append(f'{rt}-{di}')
        a0 = 0 if di == 0 else Kt
        nb[(rt, di)] = {'wd': wd, 'he': he, 'ids': ids, 'dir': stops_[a0]['dir'], 'from': stops_[a0]['nm']}
    return nb, bad


# 앱 시각표가 어느 prep 설정으로 만든 것인지 모르므로 기본 설정부터 보고, 다르면 회차 정류소와 차편별 쉬는 시간을 뺀 설정으로 한 번 더
for env, lab in (({}, '기본 설정'), ({'NBUS_TURN_BOARD': '0', 'NBUS_REST': 'off'}, '회차 정류소 및 차편별 쉬는 시간 없이')):
    try:
        nb, bad = nb_from_prep(env)
    except Exception as e:      # 2단계 자료가 없는 환경 등
        print('[경고] 밤 유형별 N버스 시각을 못 냄:', lab, type(e).__name__, e)
        continue
    if not bad:
        NB = nb
        nb_src = f'밤 유형별 현행 시각표({lab}: 앱 시각표는 두 밤 유형 평균, 대조 같음)'
        break
    print(f'[알림] prep_nbus_trips.py {lab}: 밤 유형별 시각의 평균이 앱 시각표와 다른 방향 {len(bad)}개 {bad[:4]}…')
if NB is None:
    print('[경고] 밤 유형별 시각을 앱 시각표와 맞추지 못함: 앱 시각표를 두 밤 유형에 같이 씀')
if NB is None:
    NB = {}
    for rid, r in APP_N.items():
        rt, di = rid.split('-'); di = int(di)
        NB[(rt, di)] = {'wd': r['trips'], 'he': r['trips'], 'ids': None, 'dir': r['dir'], 'from': ST[r['stops'][0]][0], 'app': r}
print('N버스 시각:', nb_src)

# ---------- 걷는 길 ----------
wmeta = json.load(open(os.path.join(APPD, 'walk_meta.json'), encoding='utf-8'))
wbuf = gzip.open(os.path.join(APPD, 'walk.bin.gz'), 'rb').read()
W = {nm: np.frombuffer(wbuf, dtype=dt, count=n, offset=off) for nm, dt, off, n in wmeta['arrays']}
WX, WY = W['nx'] / 1e6, W['ny'] / 1e6
ETIME = W['elen'].astype(np.float64) / SPEED + np.where((W['eflag'] & 4) != 0, CROSS_WAIT, 0)
_deg = np.diff(W['aoff'])
_own = np.repeat(np.arange(len(_deg)), _deg)
GROUND = np.zeros(len(_deg), bool)
np.logical_or.at(GROUND, _own, (W['eflag'][W['adj']].astype(np.int64) & 32) == 0)


def walk_table(cx, cy, pts, radius=2500):
    """거점 둘레 걷는 길에서 pts(이름 → (경도, 위도)) 사이 걷는 시간(초): {(a, b): 초}"""
    kx, ky = 111320 * math.cos(math.radians(cy)), 110540
    near = np.nonzero((np.abs(WX - cx) * kx < radius) & (np.abs(WY - cy) * ky < radius))[0]
    loc = -np.ones(len(WX), np.int64); loc[near] = np.arange(len(near))
    eu, ev = W['eu'], W['ev']
    m = (loc[eu] >= 0) & (loc[ev] >= 0)
    i, j, w = loc[eu[m]], loc[ev[m]], ETIME[m]
    # 같은 두 점 사이 길이 여럿이면 짧은 것(csr_matrix는 겹치면 더하므로 먼저 줄임)
    key = np.minimum(i, j) * len(near) + np.maximum(i, j)
    o = np.lexsort((w, key)); key, i, j, w = key[o], i[o], j[o], w[o]
    first = np.r_[True, key[1:] != key[:-1]]
    i, j, w = i[first], j[first], w[first]
    g = csr_matrix((np.r_[w, w], (np.r_[i, j], np.r_[j, i])), shape=(len(near), len(near)))
    gnear = near[GROUND[near] & (_deg[near] > 0)]
    snap = {}
    for k, (x, y) in pts.items():
        d = np.hypot((WX[gnear] - x) * kx, (WY[gnear] - y) * ky)
        a = int(np.argmin(d))
        snap[k] = (int(loc[gnear[a]]), float(d[a])) if d[a] <= 150 else (None, float(d[a]))
    keys = list(pts)
    src = sorted({snap[k][0] for k in keys if snap[k][0] is not None})
    D = dijkstra(g, indices=src, limit=1800) if src else None
    row = {s: r for r, s in enumerate(src)}
    out = {}
    for a in keys:
        for b in keys:
            if a == b:
                out[(a, b)] = 0; continue
            na, nb = snap[a][0], snap[b][0]
            if na is None or nb is None:            # 걷는 길에서 멀면 곧은 거리 × 1.3
                out[(a, b)] = round(hav(*pts[a], *pts[b]) * 1.3 / SPEED); continue
            t = D[row[na], nb]
            out[(a, b)] = round(t + (snap[a][1] + snap[b][1]) / SPEED) if np.isfinite(t) else None
    return out, {k: round(v[1], 1) for k, v in snap.items()}


# ---------- 거점마다 ----------
def app_bus_days(name, ars, dest):
    """서울 버스(막차계산기 일반 버스 추정)의 그 정류소 밤 차편: {'평일' | '토요일' | '휴일': [첫(저녁), 막, 최소, 최대, 차편]}"""
    # 방향은 정류소 번호로 정해짐(길 건너 정류소는 번호가 다름): 방면 이름(GBIS 및 앱)이 다르게 적힌 노선이 있어 같으면 먼저 씀
    cand = []
    for r in APP_B:
        if r['name'] != name:
            continue
        pos = [i for i, s in enumerate(r['stops'][:-1]) if ST[s][4] == ars]     # 종점에서는 타지 않음
        if pos:
            cand.append((r['dir'] != dest, r, pos[0]))
    for _, r, i in sorted(cand, key=lambda z: z[0])[:1]:
        out = {}
        for day, trips in r['tr'].items():
            ts = []
            for e in trips:
                t = e[0] + sum(x * 10 for x in e[1:i + 1])
                ts.append(t)
            lb = (r.get('lastBoardByDay') or {}).get(day)
            lbi = lb[i] if lb else None
            if lbi == 17 * 3600:                    # 밤 운행 없는 정류소
                out[day] = None; continue
            ts = sorted(t for t in ts if lbi is None or t <= lbi)
            ts = [t for t in ts if t >= 21 * 3600]
            if not ts:
                out[day] = None; continue
            gaps = [b - a for a, b in zip(ts, ts[1:])][-6:]
            out[day] = [ts[0], ts[-1], round(min(gaps) / 60) if gaps else None, round(max(gaps) / 60) if gaps else None, ts]
        return out, r['id']
    return None, None


hubs_out, skipped = [], []
GX, GXI = [], {}                 # 서울 밖 정류소(이름, 경도, 위도, 시군): 노선의 go가 이 번호를 씀(거점끼리 같이 씀)
for H in HUBS:
    cx, cy = H['xy']
    # N버스 정류소(거점 둘레)
    nst = {}
    for i, s in enumerate(ST):
        if s[3] == 1 and hav(s[1], s[2], cx, cy) <= N_RADIUS:
            nst[i] = s
    nstop_ids = {}                 # 앱 정류소 번호 → 정류소ID(2단계 sim.R과 같은 ID)
    for (rt, di), v in NB.items():
        if v['ids'] is None:
            continue
        app = APP_N[f'{rt}-{di}']
        for j, si in enumerate(app['stops']):
            if si in nst:
                nstop_ids[si] = v['ids'][j]
    arrivals = {'wd': [], 'he': []}
    departs = {'wd': [], 'he': []}
    for (rt, di), v in sorted(NB.items()):
        app = APP_N[f'{rt}-{di}']
        hit = [(j, si) for j, si in enumerate(app['stops']) if si in nst]
        if not hit:
            continue
        S = app['stops']
        came = [j for j, si in hit if any(s not in nst for s in S[:j])]          # 거점 밖에서 와서 내리는 곳
        goes = [j for j, si in hit if any(s not in nst for s in S[j + 1:])]      # 타고 거점 밖으로 나가는 곳
        for nt in ('wd', 'he'):
            for t in v[nt]:
                al = [[str(ST[S[j]][4]), t[j]] for j in came]
                if al:
                    arrivals[nt].append({'r': rt, 'from': v['from'], 't': al})
                for j in goes:
                    departs[nt].append([t[j], rt, v['dir'], str(ST[S[j]][4])])
    for nt in arrivals:
        arrivals[nt].sort(key=lambda a: min(x[1] for x in a['t']))
        departs[nt].sort()
    # 경기 버스 정류소(GBIS 주변정류소: 미정차 빼고)
    gst = {r['stationId']: r for r in around if r['기준역'] == H['gbis'] and not is_virtual(r['stationName'])}
    # 노선마다(정류소 및 방향): 나가는 쪽(경기로) 및 들어오는 쪽(경기에서)
    entries = []
    seoul_rows = []
    inch_rows = {}
    for v in via:
        if v['stationId'] not in gst:
            continue
        rid = v['routeId']; ss = seqs.get(rid)
        if not ss:
            continue
        p = int(v['staOrder']); ts = int(ss[0]['turnSeq'])
        if not (1 <= p <= len(ss)) or ss[p - 1]['stationId'] != v['stationId']:
            hitp = [k + 1 for k, r in enumerate(ss) if r['stationId'] == v['stationId']]
            if not hitp:
                continue
            p = hitp[0]
        end = len(ss)
        cty = lambda r: city_of(r['adminName'], r['regionName'])
        # 나가는 쪽: 이 정류소에서 타고 가는 방향(회차지면 아래 방향)의 끝이 서울 밖. 들어오는 쪽: 타고 온 방향의 처음이 서울 밖이고,
        # 그 차가 이 정류소 뒤로 서울 밖에서 끝나지 않음(지나가기만 하는 차는 나가는 쪽으로만)
        go = ss[p - 1:ts] if p < ts else ss[p - 1:end]           # 이 정류소부터 타고 가는 방향 끝까지
        came = ss[:p] if p <= ts else ss[ts - 1:p]               # 타고 온 방향 처음부터 이 정류소까지
        out_ok = len(go) > 1 and cty(go[-1]) is not None
        in_ok = len(came) > 1 and cty(came[0]) is not None and (p == ts or not out_ok)
        cities_a = list(dict.fromkeys(c for c in map(cty, go[1:]) if c))
        cities_b = list(dict.fromkeys(c for c in map(cty, came[:-1]) if c))
        I = info.get(rid)
        typ = TYPE_SHORT.get(v['routeTypeName'], v['routeTypeName'])
        reg = v['regionName'] or ''
        hub_names = {r['stationName'] for r in gst.values()}
        for way, ok, cities, wdir in (('out', out_ok, cities_a, 'down' if p >= ts else 'up'), ('in', in_ok, cities_b[::-1], 'up' if p <= ts else 'down')):
            if not ok:
                continue
            if way == 'out':
                dest = v['routeDestName']
                if is_virtual(dest):                             # '차고지대기(미정차)' 같은 이름: 그 방향 마지막 정류소로
                    dest = next((r['stationName'] for r in go[::-1] if not is_virtual(r['stationName'])), dest)
                if dest in hub_names:                            # 경기 쪽을 돌아 거점으로 되돌아오는 차: 가장 먼 정류소를 같이 적음
                    far = max((r for r in go if not is_virtual(r['stationName'])), key=lambda r: hav(float(r['x']), float(r['y']), cx, cy))
                    dest = f"{far['stationName']} 돌아 {dest}"
            else:
                dest = next((r['stationName'] for r in came if not is_virtual(r['stationName'])), came[0]['stationName'])   # 들어오는 쪽은 출발한 곳
            e = {'no': v['routeName'], 'type': typ, 'reg': reg, 'way': way, 'stop': v['stationId'], 'seq': p, 'dest': dest, 'cities': cities}
            if way == 'out':            # 서울 밖에서 서는 정류소(도착지 가까운 노선 찾기용)
                e['go'] = [(r['stationName'], round(float(r['x']), 4), round(float(r['y']), 4), cty(r)) for r in go[1:]
                           if not is_virtual(r['stationName']) and cty(r)]
            if I is not None:
                days, run, base, dist, kk = stop_days(I, ss, wdir, p)
                if all(d is None for d in days.values()):
                    continue
                e.update({'src': 'gbis', 'days': days, 'run': run, 'k': kk, 'base': base, 'dist': dist, 'unc': round(UNC0 + UNC_R * run) if run > 0 else 0})
            else:
                # 서울 버스: 막차계산기 일반 버스 추정에서 그 정류소 밤 차편(나가는 쪽만)
                if way != 'out':
                    continue
                if reg == '인천':                                 # 인천 버스: GBIS에 노선 정보가 없고 인천 API가 닫혀 시각을 모름
                    inch_rows.setdefault(v['routeName'], cities)
                    continue
                days, app_id = app_bus_days(v['routeName'], gst[v['stationId']]['mobileNo'], v['routeDestName'])
                if not days:
                    seoul_rows.append(f"{v['routeName']}@{v['stationName']}(앱에 없음)")
                    continue
                e.update({'src': 'seoul', 'days': days, 'app': app_id})
            entries.append(e)
    # 같은 노선 및 같은 쪽이 여러 정류소에 서면 N버스 정류소에서 가장 가까운 정류소만(걷는 시간은 아래에서)
    pts = {str(s[4]): (s[1], s[2]) for s in nst.values()}
    for sid, r in gst.items():
        pts['G' + sid] = (float(r['x']), float(r['y']))
    wt, snapd = walk_table(cx, cy, pts)
    # N버스 정류소 ARS ↔ GBIS 정류소 ID(같은 정류소면 걷기 0)
    same = {}
    for si, s in nst.items():
        sid = nstop_ids.get(si)
        if sid and sid in gst:
            same[str(s[4])] = 'G' + sid
    nkeys = [str(s[4]) for s in nst.values()]
    def walk(nk, gid):
        g = 'G' + gid
        return 0 if same.get(nk) == g else wt.get((nk, g))
    best = {}
    for e in entries:
        k = (e['no'], e['way'], e['dest'])
        w = min((walk(nk, e['stop']) for nk in nkeys if walk(nk, e['stop']) is not None), default=1e9)
        if k not in best or w < best[k][0] or (w == best[k][0] and e['seq'] < best[k][1]['seq']):
            best[k] = (w, e)
    routes = [e for _, e in sorted(best.values(), key=lambda z: (z[1]['way'], z[1]['no']))]
    for e in routes:
        if 'go' in e:
            idx = []
            for s in e['go']:
                if s not in GXI:
                    GXI[s] = len(GX); GX.append(list(s))
                idx.append(GXI[s])
            e['go'] = idx
    used = sorted({e['stop'] for e in routes})
    gstops = [{'id': sid, 'ars': gst[sid]['mobileNo'] or None, 'name': gst[sid]['stationName'], 'xy': [float(gst[sid]['x']), float(gst[sid]['y'])],
               'walk': {nk: walk(nk, sid) for nk in nkeys}} for sid in used]
    nstops = [{'ars': str(s[4]), 'id': nstop_ids.get(si), 'name': s[0], 'xy': [s[1], s[2]]} for si, s in nst.items()]
    n_out = sum(1 for e in routes if e['way'] == 'out'); n_in = len(routes) - n_out
    if not n_out or not nstops:
        print(f"[{H['name']}] 빼냄: N버스 정류소 {len(nstops)}, 경기 쪽으로 가는 노선 {n_out}, 오는 노선 {n_in}")
        skipped.append(H['name'])
        continue
    side, area = H['side'], H['area']
    if not side:                     # 나가는 노선이 많이 가는 시군 셋(거점을 고를 때 '○○ 쪽'은 그 첫째)
        cc = collections.Counter(c for e in routes if e['way'] == 'out' for c in e['cities'][:2])
        top = [c for c, _ in cc.most_common(3)] or [H['area']]
        side, area = ' · '.join(top) + ' 방면', top[0]
    # 작게: N버스 출발지는 거점마다 목록 번호, 출발은 (노선, 방면, 정류소)마다 시각 목록. js/boundary.js load()가 풀어 씀
    froms = sorted({a['from'] for L in arrivals.values() for a in L})
    fi = {f: i for i, f in enumerate(froms)}
    arr_c = {nt: [{'r': a['r'], 'f': fi[a['from']], 't': a['t']} for a in L] for nt, L in arrivals.items()}
    dep_c = {}
    for nt, L in departs.items():
        g = {}
        for t, rt, d, ars in L:
            g.setdefault((rt, d, ars), []).append(t)
        dep_c[nt] = [[rt, d, ars, sorted(ts)] for (rt, d, ars), ts in sorted(g.items())]
    hubs_out.append({'id': H['id'], 'name': H['name'], 'side': side, 'area': area, 'pilot': H['pilot'], 'xy': list(H['xy']), 'nStops': nstops,
                     'gStops': gstops, 'from': froms, 'arrivals': arr_c, 'departs': dep_c, 'routes': routes,
                     **({'incheon': [[k, v] for k, v in sorted(inch_rows.items())]} if inch_rows else {})})
    print(f"[{H['name']}] N버스 정류소 {len(nstops)}, 경기쪽 정류소 {len(gstops)}, 나가는 노선 {n_out}, 들어오는 노선 {n_in}"
          f", N버스 도착 평일 밤 {len(arrivals['wd'])} / 휴일 전날 밤 {len(arrivals['he'])}회, 출발 {len(departs['wd'])}회, {side}"
          + (f", 앱에 없는 서울 버스 {seoul_rows}" if seoul_rows else '') + (f", 인천 버스(시각 없음) {sorted(inch_rows)}" if inch_rows else ''))

print(f'거점 {len(hubs_out)}곳' + (f', 빼낸 거점 {skipped}' if skipped else ''))
GXC = sorted({c for _, _, _, c in GX})            # 서울 밖 정류소의 시군 이름 목록(gx 넷째 칸은 번호)

# ---------- 인천(자료가 생기면) ----------
incheon = {'ok': False, 'note': '인천 버스 API(인천광역시 버스정보)가 아직 열리지 않아(오류 04) 인천 버스 자료가 없어요.'}
if INCH:
    def col(row, key):
        for c in INCHEON_COLS[key]:
            if c in row and str(row[c]).strip():
                return str(row[c]).strip()
        return None
    p_info, p_seq = os.path.join(INCH, '노선정보.csv'), os.path.join(INCH, '노선경유정류소.csv')
    if os.path.exists(p_info) and os.path.exists(p_seq):
        ri, rs = read_csv(p_info), read_csv(p_seq)
        n_ok = sum(1 for r in ri if col(r, 'route_id') and col(r, 'first'))
        n_xy = sum(1 for r in rs if col(r, 'x') and col(r, 'y') and col(r, 'seq'))
        incheon = {'ok': n_ok > 0 and n_xy > 0, 'folder': os.path.relpath(INCH, PROJ), 'routes': n_ok, 'stops_rows': n_xy,
                   'note': '인천 버스 자료를 읽었지만 경계 거점(HUBS)이 아직 없어요: 거점을 더하면 같은 방식으로 표가 나옴.'}
    else:
        incheon['note'] += f' ({os.path.relpath(INCH, PROJ)}에 노선정보 및 노선경유정류소 csv가 없음)'

def gg_day(d):
    """받은 폴더 이름(예: 20261130, 20261215_경계) → 날짜(2026-11-30, 2026-12-15)"""
    b = os.path.basename(d)
    return f'{b[:4]}-{b[4:6]}-{b[6:8]}' if b[:8].isdigit() else b


out = {
    'v': 2, 'made': time.strftime('%Y-%m-%d %H:%M'),
    'src': {'gbis': f'경기도 버스정보(GBIS) 공공데이터: 경기도_정류소 조회, 경기도_버스노선 조회 v2({", ".join(gg_day(d) for d in GGS)} 받음)',
            'nbus': nb_src, 'seoul_bus': '막차계산기 일반 버스 밤 운행 추정(서울시 버스노선 기본정보, TOPIS 구간 운행시간)',
            'walk': '막차계산기 걷는 길(서울시 도보 네트워크 + OpenStreetMap), 분당 72m, 횡단보도 30초'},
    'method': {'speed': [CITY_V, HWY_V, DETOUR, DWELL, HWY_D], 'k_med': round(K_MED, 3), 'k_n': len(K), 'k_cap': K_CAP, 'unc': [UNC0, UNC_R], 'day0': DAY0,
               'note': ('경기 버스 정류소 시각은 추정: 기점(또는 회차지) 첫차 및 막차 + 그 정류소까지 걸리는 시간. 걸리는 시간은 정류소 사이 거리로 '
                        f'잰 시간(2km 넘는 구간은 시속 {HWY_V:.0f}km, 나머지는 거리 × {DETOUR}를 시속 {CITY_V:.0f}km + 정류소마다 {DWELL:.0f}초)에 노선마다 '
                        f'GBIS 회차지와 기점 출발 시각 차로 맞춘 배율(작은 쪽, 1 넘으면 1)을 곱함: 못 맞춘 노선은 중앙값 {K_MED:.2f}. '
                        f'추정 폭 ±(3분 + 걸리는 시간의 20%). 04시 전 시각(심야 노선)은 그 앞날 밤 운행으로 봄.')},
    'days': GDAYS,
    'hubs': hubs_out,
    'gx': [[n, x, y, GXC.index(c)] for n, x, y, c in GX], 'gxCity': GXC,
    'incheon': incheon,
}
os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
tmp = OUT + '.tmp'
json.dump(out, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
os.replace(tmp, OUT)
print('→', OUT, round(os.path.getsize(OUT) / 1e3, 1), 'KB')
