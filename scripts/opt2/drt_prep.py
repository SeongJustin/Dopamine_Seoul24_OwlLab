# -*- coding: utf-8 -*-
"""심야 DRT 배치 시뮬레이션: 입력 자료 만들기

단계(차례로):
  od     생활이동 OD v3(정상 달 20개월)에서 01~04시, 120분 이하 및 서울 안 다른 동 이동을 (밤 유형, 출발동, 도착동, 시간 칸, 수단, 2km 이상 여부)로 모음
         → <OUT>/od_0104.parquet (cnt = 그 유형 밤 합, per_night = cnt ÷ 밤 수), <OUT>/nights.json
  mult   밤별요약.csv에서 밤마다 01~04시 서울 안 이동 합 ÷ 유형 평균 → <OUT>/night_mult.csv (밤마다 수요 배수, 시뮬레이터가 뽑아 씀)
  cand   구역 후보(CANDIDATES)마다 DRT 대상 수요 합 → <OUT>/zone_candidates.csv (구역 고르기 근거)
  zones  고른 구역(ZONES)마다 DRT 수요 표 → <OUT>/zones.json, <OUT>/dem_<구역>.csv
  matrix 구역마다 점(동마다 차도 노드 K개, 구역 안 N정류소)과 01~05시 이동 시간 및 거리 행렬(차도 그래프, TOPIS 밤 속도) → <OUT>/mat_<구역>.npz
분류는 s1_gap_metrics.py와 같음(동 경계 500m 안 N버스 노선, 02_가공데이터/심야수요_공백/동별_N노선.csv):
  직결 = 두 동을 함께 지나는 노선 있음 / 환승1회 = 두 동 노선이 한 동에서 만남 / 정류소없음 = 한쪽 500m 안에 정류소 없음 / 그밖
DRT 대상(가정): 01~04시, 2km 이상, 120분 이하 및 직결 아닌 이동 중
  kind 0 구역 안      출발 및 도착 모두 구역 → 문 앞에서 문 앞까지
  kind 1 밖으로 연계  출발만 구역, 도착 동을 지나는 N노선이 구역 안에 정류소를 가짐 → DRT로 그 정류소, N버스로 갈아탐
  kind 2 안으로 연계  도착만 구역, 출발 동을 지나는 N노선이 구역 안에 정류소를 가짐 → N버스로 그 정류소, DRT로 집까지
  kind 9 연계 노선 없음(참고만), kind -1 직결(대상 아님)
출처: 생활이동 OD는 서울특별시·KT, 서울시 통신데이터(원자료는 넣지 않고 동 단위 집계만 씀)
사용: PYTHONUTF8=1 python scripts/opt2/drt_prep.py od mult cand zones matrix
"""
import csv, glob, json, os, re, sys, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
OD_DIR = os.path.join(PROJ, '02_가공데이터', '생활이동_OD_심야', 'v3', '월별')
NIGHTLY = os.path.join(PROJ, '02_가공데이터', '생활이동_OD_심야', 'v3', '밤별요약.csv')
GAP = os.path.join(PROJ, '02_가공데이터', '심야수요_공백')
CAR = os.path.join(PROJ, '02_가공데이터', '택시_따릉이', 'car_graph')
CONSOLE = os.path.join(PROJ, '03_결과물', '3단계_막차계산기', 'data', 'console.json')
OUT = os.environ.get('DRT_DATA') or os.path.join(PROJ, '02_가공데이터', '심야DRT')
ANOMALY = {'202411', '202412', '202501', '202602'}          # s1_gap_metrics.py와 같은 '이상한 달'
CROSS = {'11230536': ['11230515', '11230533']}                # 옛 용신동 → 나뉜 두 동
HOURS = ('01', '02-03', '04')
NT = {'평일': 'wd', '휴일전날': 'he'}
SLOT_H = ('01', '02', '03', '04', '05')                       # 행렬 시각 칸(그 시각대 TOPIS 속도)
K_PER_DONG = 12                                               # 동마다 승하차 점 수
SEED = 20261215


def _codes(names, gu, lst):
    inv = {v: k for k, v in names.items()}
    return [inv[f'{gu} {n}'] for n in lst]


# 구역 후보: (id, 이름, [(구, [동...])...]). Z1은 시범 구역(강남 및 서초 축), 나머지는 콘솔 공백 상위 동쌍 및 정류소 없는 동이 모인 곳
CANDIDATES = [
    ('Z1', '강남, 서초 축(시범)', [('강남구', ['압구정동', '신사동', '청담동', '논현1동', '논현2동', '역삼1동', '역삼2동']), ('서초구', ['잠원동'])]),
    ('Z2', '송파, 강동(방이, 가락, 길동)', [('송파구', ['방이1동', '방이2동', '오금동', '송파1동', '송파2동', '석촌동', '가락본동', '가락1동', '잠실본동']),
                                 ('강동구', ['길동', '성내3동', '둔촌1동'])]),
    ('Z3', '광진(화양, 구의, 자양)', [('광진구', ['화양동', '군자동', '구의1동', '구의2동', '구의3동', '자양1동', '자양2동', '자양3동', '자양4동'])]),
    ('Z4', '강서, 양천(화곡, 신월)', [('강서구', ['화곡1동', '화곡2동', '화곡3동', '화곡4동', '화곡본동', '화곡6동', '화곡8동', '우장산동', '발산1동']),
                               ('양천구', ['신월1동', '신월2동', '신월3동', '신월4동', '신월5동', '신월6동', '신월7동'])]),
    ('Z5', '강북(수유, 번동, 삼각산)', [('강북구', ['수유1동', '수유2동', '수유3동', '삼각산동', '번1동', '번2동', '번3동', '송천동', '인수동', '우이동'])]),
    ('Z6', '노원(상계, 중계)', [('노원구', ['상계1동', '상계2동', '상계3·4동', '상계5동', '상계6·7동', '상계8동', '상계9동', '상계10동', '중계본동', '중계2·3동'])]),
    ('C7', '용산(이태원, 한남)', [('용산구', ['이태원1동', '이태원2동', '한남동', '한강로동', '용산2가동', '보광동'])]),
    ('C8', '마포(홍대, 합정)', [('마포구', ['서교동', '합정동', '망원1동', '망원2동', '연남동', '성산1동'])]),
    ('C9', '송파(강동 뺌)', [('송파구', ['방이1동', '방이2동', '오금동', '송파1동', '송파2동', '석촌동', '가락본동', '가락1동', '잠실본동'])]),
    ('C10', '강서(화곡만)', [('강서구', ['화곡1동', '화곡2동', '화곡3동', '화곡4동', '화곡본동', '화곡6동', '화곡8동', '우장산동', '발산1동'])]),
]
ZONE_IDS = ['Z1', 'Z2', 'Z3', 'Z4', 'Z5', 'Z6']               # 시뮬레이션할 구역(cand 결과로 고름)


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def step_od():
    import pyarrow as pa, pyarrow.csv as pc, pyarrow.compute as pcm
    os.makedirs(OUT, exist_ok=True)
    files = sorted(glob.glob(os.path.join(OD_DIR, 'od_night_*.csv.gz')))
    parts, nights, used = [], {'평일': 0, '휴일전날': 0}, []
    for f in files:
        ym = re.search(r'(\d{6})', os.path.basename(f)).group(1)
        if ym in ANOMALY:
            continue
        for r in csv.DictReader(open(os.path.join(OD_DIR, f'meta_{ym}.csv'), encoding='utf-8')):
            nights[r['night_type']] += int(r['nights'])
        t0 = time.time()
        tb = pc.read_csv(f, convert_options=pc.ConvertOptions(
            column_types={'o': pa.string(), 'd': pa.string(), 'hour': pa.string()},
            include_columns=['night_type', 'o', 'd', 'hour', 'grp', 'tt', 'cnt', 'dist_m', 'time_min']))
        m = pcm.and_(pcm.is_in(tb['hour'], value_set=pa.array(HOURS)), pcm.not_equal(tb['tt'], '120분초과'))
        m = pcm.and_(m, pcm.not_equal(tb['o'], tb['d']))
        df = tb.filter(m).to_pandas()
        del tb
        df = df[df.o.str.startswith('11') & df.d.str.startswith('11')]
        df['far'] = (df.dist_m >= 2000).astype(np.int8)
        df['cd'] = df.cnt * df.dist_m
        df['ct'] = df.cnt * df.time_min
        g = df.groupby(['night_type', 'o', 'd', 'hour', 'grp', 'far'], as_index=False)[['cnt', 'cd', 'ct']].sum()
        parts.append(g)
        used.append(ym)
        log(f'{ym} 줄 {len(df):,} → {len(g):,} ({time.time() - t0:.1f}초)')
    A = pd.concat(parts).groupby(['night_type', 'o', 'd', 'hour', 'grp', 'far'], as_index=False)[['cnt', 'cd', 'ct']].sum()
    A['nt'] = A.night_type.map(NT)
    A['per_night'] = A.cnt / A.night_type.map(nights)
    A['dist_m'] = A.cd / A.cnt
    A['time_min'] = A.ct / A.cnt
    A = A.drop(columns=['cd', 'ct', 'night_type'])
    A.to_parquet(os.path.join(OUT, 'od_0104.parquet'), index=False)
    json.dump({'months': used, 'nights': nights, 'made': time.strftime('%Y-%m-%d %H:%M'),
               'filter': '01, 02-03, 04시, 120분 이하, 서울 안 다른 동, 정상 달'},
              open(os.path.join(OUT, 'nights.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    tot = A.groupby('nt').per_night.sum()
    far = A[A.far == 1].groupby('nt').per_night.sum()
    log(f'od_0104.parquet {len(A):,}줄, 달 {len(used)}개, 밤 {nights}, 밤 평균 이동 {tot.round(0).to_dict()} (2km 이상 {far.round(0).to_dict()})')


def step_mult():
    N = pd.read_csv(NIGHTLY, dtype={'night': str, 'hour': str})
    N = N[N.hour.isin(['01', '02', '03', '04'])]
    N = N[~N.night.str[:6].isin(ANOMALY)]
    S = N.groupby(['night', 'night_type'], as_index=False).cnt_seoul_internal.sum()
    med = S.groupby('night_type').cnt_seoul_internal.transform('median')
    bad = S.cnt_seoul_internal < 0.5 * med                     # 반쪽 밤(달 끝 등)은 뺌
    S = S[~bad].copy()
    S['nt'] = S.night_type.map(NT)
    S['mult'] = S.cnt_seoul_internal / S.groupby('nt').cnt_seoul_internal.transform('mean')
    S[['night', 'nt', 'cnt_seoul_internal', 'mult']].to_csv(os.path.join(OUT, 'night_mult.csv'), index=False, encoding='utf-8-sig')
    q = S.groupby('nt').mult.describe(percentiles=[.1, .5, .9])
    log(f'night_mult.csv 밤 {len(S)} (반쪽 밤 {int(bad.sum())} 뺌)\n{q.round(3).to_string()}')


# 분류 (s1_gap_metrics.py와 같은 규칙)
def load_routes():
    R = pd.read_csv(os.path.join(GAP, '동별_N노선.csv'), dtype=str).fillna('')
    DR = {r['행정동코드']: set(r['경계500m안_노선'].split()) for _, r in R.iterrows()}
    names = dict(zip(R['행정동코드'], R['행정동']))
    RD = {}
    for c, rs in DR.items():
        for rt in rs:
            RD.setdefault(rt, set()).add(c)
    return DR, RD, names


def routes_of(code, DR):
    if code in DR:
        return DR[code]
    if code in CROSS:
        out = set()
        for c in CROSS[code]:
            out |= DR.get(c, set())
        return out
    return None


def classify(o, d, DR, RD, cache):
    k = (o, d)
    if k in cache:
        return cache[k]
    ro, rd = routes_of(o, DR), routes_of(d, DR)
    if ro is None or rd is None:
        c = '코드불일치'
    elif not ro or not rd:
        c = '정류소없음'
    elif ro & rd:
        c = '직결'
    elif any(RD[a] & RD[b] for a in ro for b in rd):
        c = '환승1회'
    else:
        c = '그밖'
    cache[k] = c
    return c


def zone_list(names, ids=None):
    out = []
    for zid, nm, parts in CANDIDATES:
        if ids is not None and zid not in ids:
            continue
        dongs = []
        for gu, lst in parts:
            dongs += _codes(names, gu, lst)
        out.append({'id': zid, 'name': nm, 'dongs': dongs})
    return out


def zone_stops(zone):
    S = pd.read_csv(os.path.join(GAP, '정류소_행정동.csv'), dtype=str)
    S = S[S['행정동코드'].isin(zone['dongs'])].copy()
    S['lon'] = S['경도'].astype(float)
    S['lat'] = S['위도'].astype(float)
    return S


def zone_demand(A, zone, DR, RD, cache, far_only=True):
    """구역 수요 표(밤 유형, 출발동, 도착동, 시간 칸 및 수단마다): kind, 갈아탈 노선 후보(routes), 밤 평균(per_night), 평균 거리"""
    Z = set(zone['dongs'])
    zr = set(zone_stops(zone)['노선'])
    B = A[(A.o.isin(Z) | A.d.isin(Z))]
    if far_only:
        B = B[B.far == 1]
    B = B.assign(pd_=B.per_night * B.dist_m)
    G = B.groupby(['nt', 'o', 'd', 'hour', 'grp'], as_index=False)[['per_night', 'pd_']].sum()
    G['dist_m'] = G.pd_ / G.per_night
    G = G.drop(columns='pd_')
    rows = []
    for o, d in G[['o', 'd']].drop_duplicates().itertuples(index=False):
        c = classify(o, d, DR, RD, cache)
        if c in ('직결', '코드불일치'):
            kind, rts = -1, ''
        elif o in Z and d in Z:
            kind, rts = 0, ''
        elif o in Z:
            f = sorted((routes_of(d, DR) or set()) & zr)
            kind, rts = (1, ' '.join(f)) if f else (9, '')
        else:
            f = sorted((routes_of(o, DR) or set()) & zr)
            kind, rts = (2, ' '.join(f)) if f else (9, '')
        rows.append((o, d, c, kind, rts))
    K = pd.DataFrame(rows, columns=['o', 'd', 'cls', 'kind', 'routes'])
    return G.merge(K, on=['o', 'd'])[['nt', 'o', 'd', 'hour', 'grp', 'cls', 'kind', 'routes', 'per_night', 'dist_m']]


def dong_area_km2(g):
    tot = 0.0
    for poly in g:
        for k, ring in enumerate(poly):
            r = np.asarray(ring)
            x = (r[:, 0] - 127) * 111320 * np.cos(np.radians(37.55))
            y = (r[:, 1] - 37.55) * 110950
            a = 0.5 * abs(np.dot(x[:-1], y[1:]) - np.dot(x[1:], y[:-1]))
            tot += a if k == 0 else -a
    return tot / 1e6


def step_cand():
    A = pd.read_parquet(os.path.join(OUT, 'od_0104.parquet'))
    DR, RD, names = load_routes()
    geo = {x['c']: x['g'] for x in json.load(open(CONSOLE, encoding='utf-8'))['dongs']}
    cache, rows = {}, []
    for z in zone_list(names):
        D = zone_demand(A, z, DR, RD, cache)
        s = D.groupby(['nt', 'kind']).per_night.sum().unstack(fill_value=0)
        car = D[D.grp == 'C'].groupby(['nt', 'kind']).per_night.sum().unstack(fill_value=0)
        ar = sum(dong_area_km2(geo[c]) for c in z['dongs'])
        nos = [names[c] for c in z['dongs'] if not DR.get(c)]
        for nt in ('he', 'wd'):
            r = s.loc[nt] if nt in s.index else pd.Series(dtype=float)
            el = sum(r.get(k, 0) for k in (0, 1, 2))
            ec = sum(car.loc[nt].get(k, 0) for k in (0, 1, 2)) if nt in car.index else 0
            rows.append({'zone': z['id'], 'name': z['name'], 'nt': nt, 'dongs': len(z['dongs']), 'km2': round(ar, 1),
                         'nostop_dongs': ' '.join(nos), 'direct': round(r.get(-1, 0), 1), 'k0_in': round(r.get(0, 0), 1),
                         'k1_out': round(r.get(1, 0), 1), 'k2_into': round(r.get(2, 0), 1), 'k9_none': round(r.get(9, 0), 1),
                         'eligible': round(el, 1), 'eligible_car_share': round(ec / el, 3) if el else None,
                         'eligible_per_km2': round(el / ar, 1) if ar else None})
    C = pd.DataFrame(rows)
    C.to_csv(os.path.join(OUT, 'zone_candidates.csv'), index=False, encoding='utf-8-sig')
    log('zone_candidates.csv\n' + C.drop(columns=['name', 'nostop_dongs']).to_string())


def step_zones():
    A = pd.read_parquet(os.path.join(OUT, 'od_0104.parquet'))
    DR, RD, names = load_routes()
    cache, meta = {}, []
    for z in zone_list(names, ZONE_IDS):
        D = zone_demand(A, z, DR, RD, cache)
        D.to_csv(os.path.join(OUT, f'dem_{z["id"]}.csv'), index=False, encoding='utf-8-sig')
        S = zone_stops(z)
        s = D.groupby(['nt', 'kind']).per_night.sum().unstack(fill_value=0).round(1)
        log(f'{z["id"]} {z["name"]} 동 {len(z["dongs"])}, 정류소 {S["정류소ID"].nunique()}, 노선 {sorted(set(S["노선"]))}\n{s.to_string()}')
        meta.append({'id': z['id'], 'name': z['name'], 'dongs': z['dongs'], 'dong_names': [names.get(c, c) for c in z['dongs']],
                     'routes': sorted(set(S['노선'])), 'n_stops': int(S['정류소ID'].nunique())})
    json.dump(meta, open(os.path.join(OUT, 'zones.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


# 행렬
def pip(lon, lat, poly):
    """점 배열이 다각형들(바깥 고리 + 구멍) 안에 있는지: 짝홀 규칙"""
    inside = np.zeros(len(lon), dtype=bool)
    for rings in poly:
        cur = np.zeros(len(lon), dtype=bool)
        for k, ring in enumerate(rings):
            r = np.asarray(ring)
            c = np.zeros(len(lon), dtype=bool)
            for a, b, cc, dd in zip(r[:-1, 0], r[:-1, 1], r[1:, 0], r[1:, 1]):
                if dd == b:
                    continue
                c ^= ((b > lat) != (dd > lat)) & (lon < (cc - a) * (lat - b) / (dd - b) + a)
            cur = cur | c if k == 0 else cur & ~c
        inside |= cur
    return inside


def haversine(lon1, lat1, lon2, lat2):
    R = 6371000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))


def _tree_len(pred, order, elen, src):
    """최단 시간 나무를 따라 거리 누적: order = 시간 오름차순 노드, elen[n] = pred[n]→n 링크 길이"""
    out = np.full(len(pred), np.inf)
    out[src] = 0.0
    for n in order:
        p = pred[n]
        if p >= 0:
            out[n] = out[p] + elen[n]
    return out


def step_matrix():
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    try:
        from numba import njit
        tree_len = njit(_tree_len)
    except Exception:
        tree_len = _tree_len
    E = pd.read_parquet(os.path.join(CAR, 'edges.parquet'))
    Nd = pd.read_parquet(os.path.join(CAR, 'nodes.parquet'))
    Pk = pd.read_parquet(os.path.join(CAR, 'pickup.parquet'))
    from scipy.sparse.csgraph import connected_components
    pe = Pk.edge.unique()
    okn = np.unique(np.concatenate([E.u.values[pe], E.v.values[pe]]))       # 승하차점이 붙은 링크의 노드(고속, 고가 및 터널 등 뺀 링크)
    geo = {x['c']: x['g'] for x in json.load(open(CONSOLE, encoding='utf-8'))['dongs']}
    nn = len(Nd)
    _, lab = connected_components(csr_matrix((np.ones(len(E)), (E.u.values, E.v.values)), shape=(nn, nn)), directed=True, connection='strong')
    okn = okn[lab[okn] == np.bincount(lab).argmax()]                         # 서로 오갈 수 있는 가장 큰 덩어리만(한 방향 끝 노드 뺌)
    lon, lat = Nd.lon.values, Nd.lat.values
    eu, ev, el = E.u.values.astype(np.int64), E.v.values.astype(np.int64), E.len_m.values.astype(float)
    key = eu * nn + ev
    for zi, z in enumerate(json.load(open(os.path.join(OUT, 'zones.json'), encoding='utf-8'))):
        t0 = time.time()
        rng = np.random.default_rng([SEED, zi])
        pts, kind, dong = [], [], []
        hub = {'name': [], 'routes': [], 'sid': [], 'lon': [], 'lat': []}
        for c in z['dongs']:
            g = geo[c]
            b = np.array([p for poly in g for ring in poly for p in ring])
            cand = okn[(lon[okn] >= b[:, 0].min()) & (lon[okn] <= b[:, 0].max()) & (lat[okn] >= b[:, 1].min()) & (lat[okn] <= b[:, 1].max())]
            cand = cand[pip(lon[cand], lat[cand], g)]
            for n in rng.choice(cand, size=min(K_PER_DONG, len(cand)), replace=False):
                pts.append(int(n)); kind.append(0); dong.append(c)
                for k in hub:
                    hub[k].append('' if k in ('name', 'routes', 'sid') else np.nan)
        S = zone_stops(z)
        for sid, g in S.groupby('정류소ID'):
            x, y = g.lon.iloc[0], g.lat.iloc[0]
            n = int(okn[np.argmin(haversine(x, y, lon[okn], lat[okn]))])
            pts.append(n); kind.append(1); dong.append(g['행정동코드'].iloc[0])
            hub['name'].append(g['정류소명'].iloc[0]); hub['routes'].append(' '.join(sorted(set(g['노선']))))
            hub['sid'].append(sid); hub['lon'].append(x); hub['lat'].append(y)
        pts = np.array(pts, dtype=np.int64)
        T = np.zeros((2, len(SLOT_H), len(pts), len(pts)), dtype=np.float32)
        Dm = np.zeros_like(T)
        for a, nt in enumerate(('he', 'wd')):
            for b, h in enumerate(SLOT_H):
                v = E[f'v_{nt}_{h}'].values.astype(float)
                w = el / (np.maximum(v, 3.0) / 3.6)                             # 초
                o = np.lexsort((w, key))                                         # 같은 노드 쌍은 가장 빠른 링크
                sel = o[np.r_[True, key[o][1:] != key[o][:-1]]]
                G = csr_matrix((w[sel], (eu[sel], ev[sel])), shape=(nn, nn))
                ks, ls = key[sel], el[sel]
                srt = np.argsort(ks)
                ks, ls = ks[srt], ls[srt]
                dist, pred = dijkstra(G, directed=True, indices=pts, return_predecessors=True)
                T[a, b] = dist[:, pts]
                for i in range(len(pts)):
                    pr = pred[i].astype(np.int64)
                    idx = np.nonzero(pr >= 0)[0]
                    elen = np.zeros(nn)
                    elen[idx] = ls[np.searchsorted(ks, pr[idx] * nn + idx)]
                    order = np.argsort(dist[i])
                    order = order[np.isfinite(dist[i][order])]
                    Dm[a, b, i] = tree_len(pr, order.astype(np.int64), elen, int(pts[i]))[pts]
        sl = haversine(lon[pts][:, None], lat[pts][:, None], lon[pts][None, :], lat[pts][None, :])
        m = sl > 500
        circ = Dm[0, 1][m] / sl[m]
        unreach = int((~np.isfinite(T)).sum())
        if unreach:
            raise SystemExit(f'{z["id"]}: 못 닿는 쌍 {unreach}개: 점 고르기를 확인할 것')
        np.savez_compressed(os.path.join(OUT, f'mat_{z["id"]}.npz'), node=pts, lon=lon[pts], lat=lat[pts], kind=np.array(kind, dtype=np.int8),
                            dong=np.array(dong), hub_name=np.array(hub['name']), hub_routes=np.array(hub['routes']), hub_sid=np.array(hub['sid']),
                            hub_lon=np.array(hub['lon']), hub_lat=np.array(hub['lat']), straight=sl.astype(np.float32), T=T, D=Dm,
                            slots=np.array(SLOT_H), nts=np.array(['he', 'wd']))
        spd = {f'{nt}_{h}': round(float(Dm[a, b][m].sum() / T[a, b][m].sum() * 3.6), 1) for a, nt in enumerate(('he', 'wd')) for b, h in enumerate(SLOT_H)}
        log(f'{z["id"]} 점 {len(pts)} (동 {kind.count(0)}, 정류소 {kind.count(1)}), 못 닿는 쌍 {unreach}, '
            f'굴곡 계수(망 거리 ÷ 직선, 500m 넘는 쌍) 중앙값 {np.median(circ):.2f} (10~90% {np.percentile(circ, 10):.2f}~{np.percentile(circ, 90):.2f}), '
            f'평균 속도 km/h {spd}, {time.time() - t0:.0f}초')


if __name__ == '__main__':
    steps = sys.argv[1:] or ['od', 'mult', 'cand', 'zones', 'matrix']
    for s in steps:
        {'od': step_od, 'mult': step_mult, 'cand': step_cand, 'zones': step_zones, 'matrix': step_matrix}[s]()
