# -*- coding: utf-8 -*-
"""올빼미랩 콘솔 '시민 요청' 시연 자료: 03_결과물/3단계_막차계산기/data/req_demo.json.gz 만들기
사용: python scripts/app/build_req_demo.py [--n 2500] [--seed <정수>]      (pandas, pyarrow 및 shapely, 1분 안팎)

막차계산기의 '미충족 수요 요청'이 4주(2026-11-20 ~ 12-17 밤) 동안 쌓였다고 가정한 가상 요청. 실제 시민 요청이 아님.
- 이동: 생활이동 OD v3 월별 2026-08~10(평일 밤 60, 휴일 전날 밤 31)의 서울 안 다른 동으로 가는, 2km 이상이고 120분 이하인 차량(택시 포함) 이동,
  시간은 00시, 01시, 02~03시, 04시. 그중 N버스로 한 번에 못 가는 동쌍(500m 기준 환승1회, 정류소없음, 그밖)만 씀.
  거르기, 분류, 30분 칸 나누기는 콘솔 '연계 레이어 → 택시 수요'(만들기/build_console_layers.py)와 같음.
- 뽑기: 동쌍 × 30분 칸 × 밤 유형마다 하룻밤 평균 이동 × 4주 밤 수(평일 20, 휴일 전날 8)를 무게로 N건 복원 추출(시드 고정).
- 자리: 그 동의 250m 칸(02_가공데이터/2단계_노선재설계/data/pop_cells_dong_v2.parquet, 생활인구 01시와 02시 평균)을 밤 유형별 인구 비로 뽑고
  칸 안에서 고르게 흩은 뒤 막차계산기 요청과 같게 1/400도(약 250m)로 반올림. 반올림한 점이 그 동 밖이거나 출발과 도착이 직선 2km 안이면 다시 뽑음.
- 시각: 30분 칸 그대로(막차계산기 요청처럼 30분 단위). 요일: 평일 밤 → 평일, 휴일 전날 밤 → 금요일 밤이면 토요일, 토요일 밤이면 휴일.
- 요청한 때(at): 그 밤의 날짜와 칸 시각에서 0 또는 30분 앞, 막차계산기와 같은 UTC 표기.
점검: 모든 점이 서울 행정동 안, 출발 동과 도착 동이 뽑은 동과 같음, 직선 2km 이상, 00:00~04:30.
출처: 생활이동 및 생활인구 = 서울특별시·KT, 서울시 통신데이터. 원자료와 인구 값은 넣지 않음.
"""
import argparse, csv, datetime as dt, gzip, json, math, os
from collections import Counter, defaultdict
import numpy as np, pandas as pd
from shapely.geometry import Point, Polygon, MultiPolygon
from shapely.prepared import prep

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
APP = os.path.join(PROJ, '03_결과물', '3단계_막차계산기')
D02 = os.path.join(PROJ, '02_가공데이터')
ODV3 = os.path.join(D02, '생활이동_OD_심야', 'v3')
GAP = os.path.join(D02, '심야수요_공백')
POP = os.path.join(D02, '2단계_노선재설계', 'data', 'pop_cells_dong_v2.parquet')
MONTHS = ['202608', '202609', '202610']
NT = {'평일': 'wd', '휴일전날': 'he'}
DEMO_N = {'wd': 20, 'he': 8}                         # 4주 밤 수
CROSS = {'11230536': ['11230515', '11230533']}       # 옛 용신동 → 신설동, 용두동(build_console_layers.py와 같음)
HARD = {'환승1회', '정류소없음', '그밖'}
SLOTS = ['00:00', '00:30', '01:00', '01:30', '02:00', '02:30', '03:00', '03:30', '04:00', '04:30']
KX, KY = 111320 * math.cos(math.radians(37.55)), 110950
START = dt.date(2026, 11, 20)                        # 첫 밤(금)
DAYS = 28

ap = argparse.ArgumentParser()
ap.add_argument('--n', type=int, default=2500)
ap.add_argument('--seed', type=int, default=20261218)
ap.add_argument('--out', default=os.path.join(APP, 'data', 'req_demo.json.gz'))
A = ap.parse_args()
rng = np.random.default_rng(A.seed)

# ---------- 행정동(콘솔과 같은 경계) ----------
C = json.load(open(os.path.join(APP, 'data', 'console.json'), encoding='utf-8'))
POLY, PP, CEN = {}, {}, {}
for d in C['dongs']:
    g = MultiPolygon([Polygon(p[0], p[1:]) for p in d['g']])
    POLY[d['c']] = g; PP[d['c']] = prep(g); CEN[d['c']] = (d['cx'], d['cy'])

# ---------- 이동(build_console_layers.py와 같은 거르기) ----------
nights = {'wd': 0, 'he': 0}
rows = []
for ym in MONTHS:
    for r in csv.DictReader(open(os.path.join(ODV3, '월별', f'meta_{ym}.csv'), encoding='utf-8')):
        nights[NT[r['night_type']]] += int(r['nights'])
    d = pd.read_csv(os.path.join(ODV3, '월별', f'od_night_{ym}.csv.gz'),
                    dtype={'night_type': 'category', 'o': str, 'd': str, 'hour': 'category', 'grp': 'category', 'tt': 'category',
                           'cnt': 'float64', 'dist_m': 'float64', 'time_min': 'float32'})
    d = d[(d['o'] != d['d']) & d['o'].str.startswith('11') & d['d'].str.startswith('11') & (d['dist_m'] >= 2000)
          & (d['tt'] != '120분초과') & d['hour'].isin(['00', '01', '02-03', '04']) & (d['grp'] == 'C')]
    rows.append(d.groupby(['night_type', 'o', 'd', 'hour'], observed=True)['cnt'].sum().reset_index())
TX = pd.concat(rows).groupby(['night_type', 'o', 'd', 'hour'], observed=True)['cnt'].sum().reset_index()
assert nights == {'wd': 60, 'he': 31}, nights

DR = {r['행정동코드']: set(r['경계500m안_노선'].split()) for r in csv.DictReader(open(os.path.join(GAP, '동별_N노선.csv'), encoding='utf-8-sig'))}
RD = defaultdict(set)
for c, rs in DR.items():
    for rt in rs:
        RD[rt].add(c)
_cls = {}
def routes_of(c):
    if c in DR:
        return DR[c]
    if c in CROSS:
        return set().union(*(DR.get(x, set()) for x in CROSS[c]))
    return None
def classify(o, d):
    k = (o, d)
    if k not in _cls:
        ro, rd = routes_of(o), routes_of(d)
        if ro is None or rd is None: v = '코드불일치'
        elif not ro or not rd: v = '정류소없음'
        elif ro & rd: v = '직결'
        elif any(RD[a] & RD[b] for a in ro for b in rd): v = '환승1회'
        else: v = '그밖'
        _cls[k] = v
    return _cls[k]
TX = TX[TX['o'].isin(POLY) & TX['d'].isin(POLY) & TX['o'].isin(DR) & TX['d'].isin(DR)].reset_index(drop=True)
TX['cls'] = [classify(o, d) for o, d in zip(TX['o'], TX['d'])]
TX = TX[TX['cls'].isin(HARD)].reset_index(drop=True)

# 02~03시 묶음은 밤별요약의 02시 및 03시 차량 이동 비로 나눔
hs = pd.read_csv(os.path.join(ODV3, '밤별요약.csv'), dtype={'night': int, 'hour': str, 'mode': int}, encoding='utf-8-sig')
hs = hs[(hs['night'] >= 20260801) & (hs['night'] <= 20261030) & (hs['mode'] == 8) & hs['hour'].isin(['02', '03'])]
r02 = {NT[k]: float(g.loc[g['hour'] == '02', 'cnt_seoul_internal'].sum() / g['cnt_seoul_internal'].sum()) for k, g in hs.groupby('night_type')}
def band_slots(nt):
    a = r02[nt]
    return {'00': [(0, .5), (1, .5)], '01': [(2, .5), (3, .5)], '02-03': [(4, a / 2), (5, a / 2), (6, (1 - a) / 2), (7, (1 - a) / 2)],
            '04': [(8, .5), (9, .5)]}

keys, wts = [], []
for nt_k, nt in NT.items():
    bs = band_slots(nt)
    t = TX[TX['night_type'] == nt_k]
    for o, d, h, c, cl in zip(t['o'], t['d'], t['hour'], t['cnt'], t['cls']):
        for s, w in bs[h]:
            keys.append((nt, o, d, s, cl)); wts.append(DEMO_N[nt] * c / nights[nt] * w)
wts = np.asarray(wts); wts /= wts.sum()
pick = rng.choice(len(keys), size=A.n, p=wts)

# ---------- 자리 ----------
cells = pd.read_parquet(POP)
CELL = {}
for dong, g in cells.groupby('dong'):
    if dong in POLY:
        CELL[dong] = {nt: (g['lon'].to_numpy(), g['lat'].to_numpy(), (lambda w: w / w.sum())(g['pop_' + nt].clip(lower=0).to_numpy(float) + 1e-9))
                      for nt in ('wd', 'he')}
HX, HY = 125 / KX, 125 / KY                          # 250m 칸의 반(도)
def place(dong, nt):
    for _ in range(40):
        if dong in CELL:
            lon, lat, p = CELL[dong][nt]
            i = rng.choice(len(p), p=p)
            x, y = lon[i] + rng.uniform(-HX, HX), lat[i] + rng.uniform(-HY, HY)
        else:
            x, y = CEN[dong][0] + rng.uniform(-3 * HX, 3 * HX), CEN[dong][1] + rng.uniform(-3 * HY, 3 * HY)
        x, y = round(x * 400) / 400, round(y * 400) / 400
        if PP[dong].contains(Point(x, y)):
            return x, y
    p = POLY[dong].representative_point()
    return round(p.x, 5), round(p.y, 5)

# ---------- 날짜 ----------
NIGHTS = {'wd': [], 'he': []}                        # (밤 날짜, 요일 이름)
for k in range(DAYS):
    n = START + dt.timedelta(days=k)
    wd = n.weekday()                                 # 0 = 월
    if wd == 4: NIGHTS['he'].append((n, '토요일'))
    elif wd == 5: NIGHTS['he'].append((n, '휴일'))
    else: NIGHTS['wd'].append((n, '평일'))
assert len(NIGHTS['wd']) == DEMO_N['wd'] and len(NIGHTS['he']) == DEMO_N['he'], {k: len(v) for k, v in NIGHTS.items()}

R = []
kept = []                                            # 점끼리 2km를 못 넘긴 뽑기는 버리고 같은 무게로 다시 뽑음(버리지 않으면 2km 안쪽 쌍이 섞임)
queue = list(pick)
while len(R) < A.n:
    j = queue.pop() if queue else int(rng.choice(len(keys), p=wts))
    nt, o, d, s, cl = keys[j]
    for _ in range(200):                             # 동쌍은 2km 넘게 떨어졌어도 점끼리 가까울 수 있음
        ox, oy = place(o, nt); dx, dy = place(d, nt)
        if math.hypot((dx - ox) * KX, (dy - oy) * KY) >= 2000:
            break
    else:
        continue
    kept.append(j)
    night, day = NIGHTS[nt][rng.integers(len(NIGHTS[nt]))]
    hh, mm = map(int, SLOTS[s].split(':'))
    when = dt.datetime.combine(night + dt.timedelta(days=1), dt.time(hh, mm)) - dt.timedelta(minutes=30 * int(rng.integers(2)))
    at = (when - dt.timedelta(hours=9)).strftime('%Y-%m-%dT%H:%M')       # 막차계산기처럼 UTC
    R.append([ox, oy, dx, dy, o, d, SLOTS[s], day, at])

# ---------- 점검 ----------
def dongAt(x, y):
    pt = Point(x, y)
    return next((c for c, p in PP.items() if p.contains(pt)), None)
bad_o = sum(dongAt(r[0], r[1]) != r[4] for r in R)
bad_d = sum(dongAt(r[2], r[3]) != r[5] for r in R)
dist = np.hypot((np.array([r[2] for r in R]) - np.array([r[0] for r in R])) * KX, (np.array([r[3] for r in R]) - np.array([r[1] for r in R])) * KY)
top300 = {(p['o'], p['d']) for p in C['pairs']}
stat = {
    'n': len(R), 'pairs': len({(r[4], r[5]) for r in R}),
    'cls': dict(Counter(keys[j][4] for j in kept)),
    'day': dict(Counter(r[7] for r in R)), 'slot': dict(sorted(Counter(r[6] for r in R).items())),
    'inTop300': round(sum((r[4], r[5]) in top300 for r in R) / len(R), 4),
    'dist_km': {'min': round(float(dist.min()) / 1000, 2), 'p50': round(float(np.median(dist)) / 1000, 2), 'max': round(float(dist.max()) / 1000, 2)},
    'outside': {'o': bad_o, 'd': bad_d}, 'r02': {k: round(v, 4) for k, v in r02.items()},
}
print(json.dumps(stat, ensure_ascii=False))
assert bad_o == 0 and bad_d == 0, stat['outside']
assert all(r[6] in SLOTS for r in R)
assert float(dist.min()) >= 2000, stat['dist_km']

out = {'v': 1, 'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'), 'demo': True,
       'note': '시연용 가상 요청(실제 시민 요청 아님): 생활이동 OD 2026-08~10, N버스로 한 번에 못 가는 동쌍의 00~04시 차량 이동 비율로 뽑음',
       'period': [START.isoformat(), (START + dt.timedelta(days=DAYS - 1)).isoformat()], 'seed': A.seed, 'stat': stat,
       'src': '출처: 서울특별시·KT, 서울시 통신데이터(생활이동, 생활인구, 가공 집계만)',
       'cols': ['olon', 'olat', 'dlon', 'dlat', 'odong', 'ddong', 't', 'day', 'at'], 'r': R}
raw = json.dumps(out, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
with gzip.open(A.out, 'wb', compresslevel=9) as fh:
    fh.write(raw)
print('저장', A.out, f'{len(raw):,}B →', f'{os.path.getsize(A.out):,}B')
