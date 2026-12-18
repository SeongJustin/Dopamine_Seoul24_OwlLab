# -*- coding: utf-8 -*-
"""올빼미랩 콘솔 '연계 레이어' 자료: data/console_layers.json 만들기
사용: python build_console_layers.py <프로젝트 폴더> <out.json>
화면은 js/console_layers.js. 레이어 셋:
1) 택시 수요 집계(시연용 가상 검색): 막차계산기 택시 선택 기록이 아직 없어 생활이동 OD로 가상 검색을 만듦.
   02_가공데이터/생활이동_OD_심야/v3 월별(2026-08~10, 평일 밤 60, 휴일 전날 밤 31)의 서울 안 다른 동, 2km 이상 및 120분 이하
   차량(택시 포함) 이동, 00, 01, 02~03, 04시. 그중 N버스로 한 번에 못 가는 동쌍(500m 기준 환승1회, 정류소없음, 그밖으로
   scripts/s1_gap_metrics.py와 같게 나눔, 공백_동쌍_상위.csv와 맞는지 확인)만 씀.
   동쌍 × 30분 칸마다 하룻밤 평균 × RATE × 4주 밤 수(평일 20 및 휴일 전날 8)를 평균으로 포아송 표본(씨앗 고정).
   30분 칸: 00, 01 및 04시는 반씩, 02~03시 묶음은 밤별요약.csv의 02시 및 03시 차량 이동 비로 나눈 뒤 반씩.
   타는 동 × 30분, 내리는 동 × 30분 두 표(같은 가상 검색에서). 10건 미만 가림 및 2차 가림은 화면에서 함(내보내기도 가린 값만).
2) 따릉이 대여소 후보: 01~04시 심야 이동(위와 같은 거르기, 모든 수단)의 동별 출발+도착 하룻밤 평균(91밤)을 동 안 250m 격자에
   밤 인구 비로 나눔(02_가공데이터/2단계_노선재설계/data/pop_cells_dong_v2.parquet: 생활인구 250m 01 및 02시 평균, 같은 기간).
   격자 가운데에서 가장 가까운 N버스 정류소 및 따릉이 대여소(앱 data/v7 대여소 2,744곳)까지 직선거리.
   걷기 = 직선 × 1.3 ÷ 72m/분, 자전거 = 직선 × 1.3 ÷ 250m/분(15km/h), 빌리고 돌려주기 3분.
   후보 자리 = 300m 안에 대여소가 없는 격자 가운데. 점수 = 자리 300m 안 격자 중 N정류소가 500m 넘게 멀고 300m 안에 대여소가 없는
   격자의 이동 × 줄어드는 시간(N정류소까지 걷기 − [자리까지 걷기 + N정류소에서 자리까지 자전거 + 3분], 0 아래는 0, 자전거 길 4km 넘으면 0)의 합(분/밤,
   모두 따릉이로 바꿀 때의 최대). 점수가 큰 자리부터 고르고, 고른 자리 300m 안 격자는 다시 세지 않음(N_CAND곳).
3) 안심 정류소: 04_실행파일_메모/결과메모/2단계_정책실험/안심귀갓길_정류소_우선순위.csv(scripts/policy/safe_return.py의 분석 결과,
   반경 250m CCTV 카메라, 보안등 및 비상벨, N버스 01~04시 하차 2025-11~2026-10 밤 평균, 구별 자료 부족 층은 빼고 지수를 냄) 그대로 옮김.
출처: 생활이동 및 생활인구 = 서울특별시·KT, 서울시 통신데이터. 원자료는 넣지 않고 집계 및 가상 검색 수만 넣음.
"""
import csv, datetime as dt, gzip, json, math, os, sys
from collections import defaultdict
import numpy as np, pandas as pd
from scipy.spatial import cKDTree

PROJ, OUT = sys.argv[1:3]
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D02 = os.path.join(PROJ, '02_가공데이터')
ODV3 = os.path.join(D02, '생활이동_OD_심야', 'v3')
GAP = os.path.join(D02, '심야수요_공백')
SAFE_CSV = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_정책실험', '안심귀갓길_정류소_우선순위.csv')
POP = os.path.join(D02, '2단계_노선재설계', 'data', 'pop_cells_dong_v2.parquet')
MONTHS = ['202608', '202609', '202610']
NT = {'평일': 'wd', '휴일전날': 'he'}
RATE, DEMO_N, SEED = 0.02, {'wd': 20, 'he': 8}, 20261218
SLOTS = ['00:00', '00:30', '01:00', '01:30', '02:00', '02:30', '03:00', '03:30', '04:00', '04:30']
CROSS = {'11230536': ['11230515', '11230533']}      # 옛 용신동 → 신설동 및 용두동(s1_gap_metrics.py와 같음)
KX, KY = 111320 * math.cos(math.radians(37.55)), 110950
WALK, BIKE, DETOUR, OVER = 72.0, 250.0, 1.3, 3.0     # m/분, m/분, 직선 → 길, 빌리고 돌려주기(분)
FAR_N, NEAR_B, PAIR_B, N_CAND = 500.0, 300.0, 200.0, 30
MAX_BIKE = 4000.0                                   # 자전거 길 최대(m): 막차계산기 따릉이 표와 같음(4km)
R5 = lambda v: round(float(v), 5)
xy = lambda lon, lat: np.c_[(np.asarray(lon, float) - 127.0) * KX, (np.asarray(lat, float) - 37.55) * KY]

# ---------- 생활이동 OD(v3 월별) ----------
nights = {'wd': 0, 'he': 0}
taxi_rows, ends_rows = [], []
for ym in MONTHS:
    for r in csv.DictReader(open(os.path.join(ODV3, '월별', f'meta_{ym}.csv'), encoding='utf-8')):
        nights[NT[r['night_type']]] += int(r['nights'])
    d = pd.read_csv(os.path.join(ODV3, '월별', f'od_night_{ym}.csv.gz'),
                    dtype={'night_type': 'category', 'o': str, 'd': str, 'hour': 'category', 'grp': 'category', 'tt': 'category',
                           'cnt': 'float64', 'dist_m': 'float64', 'time_min': 'float32'})
    d = d[(d['o'] != d['d']) & d['o'].str.startswith('11') & d['d'].str.startswith('11') & (d['dist_m'] >= 2000)
          & (d['tt'] != '120분초과') & d['hour'].isin(['00', '01', '02-03', '04'])]
    taxi_rows.append(d[d['grp'] == 'C'].groupby(['night_type', 'o', 'd', 'hour'], observed=True)['cnt'].sum().reset_index())
    ends_rows.append(d[d['hour'] != '00'].groupby(['o', 'd'], observed=True)['cnt'].sum().reset_index())
    print(ym, '읽음,', len(d), '행')
TX = pd.concat(taxi_rows).groupby(['night_type', 'o', 'd', 'hour'], observed=True)['cnt'].sum().reset_index()
EN = pd.concat(ends_rows).groupby(['o', 'd'])['cnt'].sum().reset_index()
print('밤 수', nights)
assert nights == {'wd': 60, 'he': 31}, nights

# 대조: od_0103.parquet(R2 입력, 같은 기간, 같은 거르기의 01 및 02~03시 하룻밤 평균)의 차량 합과 같은지
f0103 = os.path.join(D02, '2단계_노선재설계', 'data', 'od_0103.parquet')
if os.path.isfile(f0103):
    o13 = pd.read_parquet(f0103)
    for nt_k, nt_c in NT.items():
        mine = TX[(TX['night_type'] == nt_k) & TX['hour'].isin(['01', '02-03'])]['cnt'].sum() / nights[nt_c]
        print(f'대조 {nt_k} 01~03시 차량 하룻밤: 이 빌더 {mine:,.0f}, od_0103 {o13[o13.night_type == nt_k]["C"].sum():,.0f}')

# ---------- N버스로 한 번에 못 가는 동쌍(500m 기준) ----------
DR = {}
for r in csv.DictReader(open(os.path.join(GAP, '동별_N노선.csv'), encoding='utf-8-sig')):
    DR[r['행정동코드']] = set(r['경계500m안_노선'].split())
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
chk = [(r['출발동코드'], r['도착동코드'], r['분류(500m)']) for r in csv.DictReader(open(os.path.join(GAP, '공백_동쌍_상위.csv'), encoding='utf-8-sig'))]
bad = [(o, d, c, classify(o, d)) for o, d, c in chk if classify(o, d) != c]
print('분류 확인(공백_동쌍_상위.csv)', len(chk), '쌍, 다름', len(bad), bad[:3])
assert not bad
# 콘솔 행정동(경계 427곳)에 있는 동끼리만: 타는 동 표 및 내리는 동 표의 시각 합계가 같아야 함
TX = TX[TX['o'].isin(DR) & TX['d'].isin(DR)].reset_index(drop=True)
EN = EN[EN['o'].isin(DR) & EN['d'].isin(DR)].reset_index(drop=True)
TX['cls'] = [classify(o, d) for o, d in zip(TX['o'], TX['d'])]
HARD = {'환승1회', '정류소없음', '그밖'}

# ---------- 1) 택시 수요(시연용 가상 검색) ----------
hs = pd.read_csv(os.path.join(ODV3, '밤별요약.csv'), dtype={'night': int, 'hour': str, 'mode': int}, encoding='utf-8-sig')
hs = hs[(hs['night'] >= 20260801) & (hs['night'] <= 20261030) & (hs['mode'] == 8) & hs['hour'].isin(['02', '03'])]
r02 = {NT[k]: float(g.loc[g['hour'] == '02', 'cnt_seoul_internal'].sum() / g['cnt_seoul_internal'].sum()) for k, g in hs.groupby('night_type')}
print('02~03시 묶음의 02시 몫(차량, 밤별요약)', {k: round(v, 4) for k, v in r02.items()})
def band_slots(nt):
    a = r02[nt]
    return {'00': [(0, .5), (1, .5)], '01': [(2, .5), (3, .5)], '02-03': [(4, a / 2), (5, a / 2), (6, (1 - a) / 2), (7, (1 - a) / 2)],
            '04': [(8, .5), (9, .5)]}
rng = np.random.default_rng(SEED)
taxi = {'o': {}, 'd': {}}
tstat = {}
for nt_k, nt in NT.items():
    t = TX[(TX['night_type'] == nt_k) & TX['cls'].isin(HARD)]
    allc = TX[TX['night_type'] == nt_k]['cnt'].sum() / nights[nt]
    bs = band_slots(nt)
    lam = defaultdict(lambda: np.zeros(len(SLOTS)))
    for o, d, h, c in zip(t['o'], t['d'], t['hour'], t['cnt']):
        v = lam[(o, d)]
        for s, w in bs[h]:
            v[s] += RATE * DEMO_N[nt] * (c / nights[nt]) * w
    keys = list(lam)
    L = np.array([lam[k] for k in keys])
    N = rng.poisson(L)
    O, Dd = defaultdict(lambda: np.zeros(len(SLOTS), int)), defaultdict(lambda: np.zeros(len(SLOTS), int))
    for (o, d), n in zip(keys, N):
        if n.any():
            O[o] += n; Dd[d] += n
    taxi['o'][nt] = {k: [int(x) for x in v] for k, v in sorted(O.items())}
    taxi['d'][nt] = {k: [int(x) for x in v] for k, v in sorted(Dd.items())}
    tstat[nt] = {'pairs': len(keys), 'car_night': round(allc), 'hard_night': round(t['cnt'].sum() / nights[nt]), 'expect': round(float(L.sum()), 1),
                 'drawn': int(N.sum()), 'o_dongs': len(O), 'd_dongs': len(Dd)}
    cells = np.array(list(O.values()))
    print(f'택시 {nt}: 동쌍 {len(keys):,}, 차량 하룻밤 {allc:,.0f} 중 어려운 동쌍 {tstat[nt]["hard_night"]:,}, 가상 검색 기댓값 {L.sum():,.1f} → 뽑음 {N.sum():,}'
          f', 타는 동 {len(O)}, 칸(동 × 30분) 10건 이상 {(cells >= 10).sum()} / {cells.size}')

# ---------- 2) 따릉이 대여소 후보 ----------
ends = defaultdict(float)
for o, d, c in zip(EN['o'], EN['d'], EN['cnt']):
    v = c / (nights['wd'] + nights['he'])
    ends[o] += v; ends[d] += v
cells = pd.read_parquet(POP)
cells = cells[cells['dong'].isin(ends.keys()) | cells['dong'].isin(DR.keys())].copy()
psum = cells.groupby('dong')['pop'].transform('sum')
ncell = cells.groupby('dong')['pop'].transform('size')
cells['share'] = np.where(psum > 0, cells['pop'] / psum.where(psum > 0, 1), 1.0 / ncell)
cells['e'] = cells['dong'].map(ends).fillna(0.0) * cells['share']
lost = {k: round(v, 1) for k, v in ends.items() if k not in set(cells['dong'])}
print('심야 이동 끝(01~04시, 2km 이상) 하룻밤', round(sum(ends.values())), '/ 격자에 나눔', round(cells['e'].sum()), '/ 격자 없는 동', lost)
sf = pd.read_csv(SAFE_CSV, dtype=str, encoding='utf-8-sig')
sxy = xy(sf['경도'].astype(float), sf['위도'].astype(float))
bm = json.load(open(os.path.join(APP, 'data', 'v7', 'bike_meta.json'), encoding='utf-8'))
buf = gzip.open(os.path.join(APP, 'data', 'v7', 'bike.bin.gz')).read()
arr = {nm: np.frombuffer(buf, dtype=dt_, count=n, offset=off) for nm, dt_, off, n in bm['arrays']}
blon, blat = arr['bsx'] / 1e6, arr['bsy'] / 1e6
bxy = xy(blon, blat)
print('N버스 정류소', len(sxy), '/ 따릉이 대여소', len(bxy))
cxy = xy(cells['lon'], cells['lat'])
kN, kB = cKDTree(sxy), cKDTree(bxy)
dN, iN = kN.query(cxy)
dB, _ = kB.query(cxy)
cells['dN'], cells['iN'], cells['dB'] = dN, iN, dB
wmin = lambda m: DETOUR * m / WALK
bmin = lambda m: DETOUR * m / BIKE
stop_has_bike = kB.query(sxy)[0] <= PAIR_B
need = (cells['dN'] > FAR_N) & (cells['dB'] > NEAR_B) & (cells['e'] > 0)
E = cells['e'].to_numpy()
site = cells.drop_duplicates('cell').reset_index(drop=True)
site = site[site['dB'] > NEAR_B].reset_index(drop=True)
sxy_site = xy(site['lon'], site['lat'])
kC = cKDTree(cxy)
near = kC.query_ball_point(sxy_site, NEAR_B)
need_a, dN_a, iN_a = need.to_numpy(), cells['dN'].to_numpy(), cells['iN'].to_numpy()
covered = np.zeros(len(cells), bool)
def site_gain(j):
    g = n_ = wd = 0.0
    for c in near[j]:
        if not need_a[c] or covered[c]:
            continue
        bk = np.hypot(*(sxy[iN_a[c]] - sxy_site[j]))
        if DETOUR * bk > MAX_BIKE:
            continue
        sv = wmin(dN_a[c]) - (wmin(np.hypot(*(cxy[c] - sxy_site[j]))) + bmin(bk) + OVER)
        if sv > 0:
            g += E[c] * sv; n_ += E[c]; wd += E[c] * dN_a[c]
    return g, n_, wd
cands = []
gains = np.array([site_gain(j)[0] for j in range(len(site))])
for _ in range(N_CAND):
    j = int(np.argmax(gains))
    if gains[j] <= 0:
        break
    g, n_, wd = site_gain(j)
    ds, js = kN.query(sxy_site[j])
    db, jb = kB.query(sxy_site[j])
    pd_, pb = kB.query(sxy[js])
    cands.append({'x': R5(site['lon'][j]), 'y': R5(site['lat'][j]), 'dong': site['dong'][j], 'gain': round(g, 1), 'n': round(n_, 1),
                  'dN': round(wd / n_) if n_ else None, 'stop': sf['정류소명'][js], 'ars': sf['ARS'][js], 'stopD': round(float(ds)),
                  'sx': R5(sf['경도'].astype(float)[js]), 'sy': R5(sf['위도'].astype(float)[js]),
                  'bD': round(float(db)), 'bName': bm['names'][jb], 'pair': bool(pd_ <= PAIR_B), 'pairName': bm['names'][pb] if pd_ <= PAIR_B else None,
                  'pairD': round(float(pd_))})
    for c in near[j]:
        covered[c] = True
    gains = np.array([site_gain(i)[0] if gains[i] > 0 else 0.0 for i in range(len(site))])
print('후보', len(cands), '/ 1위', cands[0] if cands else None)
dong_b = {}
for dg, g in cells.groupby('dong'):
    e = g['e']
    dong_b[dg] = [round(float(e.sum()), 1), round(float(e[g['dN'] > FAR_N].sum()), 1), round(float(e[g['dB'] > NEAR_B].sum()), 1),
                  round(float(e[(g['dN'] > FAR_N) & (g['dB'] > NEAR_B)].sum()), 1),
                  round(float((e * g['dN']).sum() / e.sum())) if e.sum() > 0 else None]
tot = cells['e'].sum()
bstat = {'ends': round(tot), 'far': round(cells.loc[cells['dN'] > FAR_N, 'e'].sum()), 'nob': round(cells.loc[cells['dB'] > NEAR_B, 'e'].sum()),
         'farnob': round(cells.loc[need, 'e'].sum()), 'cand_gain': round(sum(c['gain'] for c in cands)), 'cand_n': round(sum(c['n'] for c in cands)),
         'cand_pair': sum(c['pair'] for c in cands), 'stations': len(bxy), 'stop_bike': int(stop_has_bike.sum()), 'stops': len(sxy)}
print('따릉이', bstat)

# ---------- 3) 안심 정류소 ----------
ST = {'있음': 1, '일부(넓이로 환산)': 2, '없음(층 뺌)': 0}      # 자료 상태: 1 있음, 2 일부(넓이로 환산), 0 없음(층 뺌)
def num(v):
    if v is None or (isinstance(v, float) and math.isnan(v)) or v == '':
        return None
    return float(v)
cols = ['x', 'y', 'nm', 'ars', 'gu', 'dong', 'rt', 'n', 'cctv', 'light', 'bell', 'sC', 'sL', 'sB', 'spct', 'prio', 'rank', 'depot', 'anshim',
        'cctv5', 'light5', 'bell5']
rows = []
for r in sf.to_dict('records'):
    sp, rk = num(r['안전지수_백분위']), num(r['순위'])
    rows.append([R5(r['경도']), R5(r['위도']), r['정류소명'], r['ARS'], r['구'], r['행정동'], str(r['N노선']).replace('·', ' '),
                 round(float(r['N하차_01_04시']), 1), num(r['CCTV카메라_250m']), num(r['보안등_250m']), num(r['비상벨_250m']),
                 ST[r['CCTV_자료']], ST[r['보안등_자료']], ST[r['비상벨_자료']],
                 None if sp is None else round(sp, 4), 1 if r['우선정류소'] == 'Y' else 0, None if rk is None else int(rk),
                 1 if r['차고지_환승_이름'] == 'Y' else 0, int(float(r['안심귀갓길_수_250m'] or 0)),
                 num(r['CCTV카메라_500m']), num(r['보안등_500m']), num(r['비상벨_500m'])])
def thin(col):
    out = []
    for gu, g in sf.groupby('구'):
        if gu.endswith('구') and '시' not in gu and (g[col] == '없음(층 뺌)').mean() >= 0.5:      # 서울 구만(고양시덕양구 등 빼고)
            out.append(gu)
    return sorted(out)
n14 = sf['N하차_01_04시'].astype(float)
prio = sf['우선정류소'] == 'Y'
sstat = {'stops': len(sf), 'n': round(float(n14.sum())), 'prio': int(prio.sum()), 'prio_n': round(float(n14[prio].sum())),
         'prio_noanshim': int((prio & (sf['안심귀갓길_수_250m'].astype(int) == 0)).sum()), 'ranked': int(sf['순위'].notna().sum()),
         'thinL': thin('보안등_자료'), 'thinB': thin('비상벨_자료'), 'thinC': thin('CCTV_자료'),
         'top20': round(float(n14.quantile(0.8)), 1)}
print('안심 정류소', sstat)

out = {'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
       'taxi': {'demo': True, 'slots': SLOTS, 'rate': RATE, 'nights': DEMO_N, 'srcNights': nights, 'months': '2026-08~10', 'seed': SEED,
                'r02': {k: round(v, 4) for k, v in r02.items()}, 'stat': tstat, 'o': taxi['o'], 'd': taxi['d']},
       'bike': {'stations': [[R5(x), R5(y)] for x, y in zip(blon, blat)], 'names': bm['names'], 'dongs': dong_b, 'cands': cands, 'stat': bstat,
                'par': {'walk': WALK, 'bike': BIKE, 'detour': DETOUR, 'over': OVER, 'farN': FAR_N, 'nearB': NEAR_B, 'pairB': PAIR_B, 'maxBike': MAX_BIKE},
                'src_b': f"따릉이 대여소 {len(bxy):,}곳({bm['made'][:10]} 기준)"},
       'safe': {'cols': cols, 'rows': rows, 'stat': sstat}}
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('저장', OUT, round(os.path.getsize(OUT) / 1e6, 2), 'MB')
