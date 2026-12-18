# -*- coding: utf-8 -*-
"""딥러닝 고정 변수 추가(static_nodes_v2.parquet) + 정류소 밤 안전 점수

무엇을
  1) static_nodes.parquet(노선 × 정류소 2,100행)의 열 및 행 순서는 그대로 두고, 밤 안전 및 야간 활동 자료로
     만든 s2_ 열을 더해 static_nodes_v2.parquet로 쓴다. 열마다 설명, 출처, 날짜 및 덮는 범위는 static_nodes_v2_meta.json.
  2) routes.json 정류소(1,490곳)마다 밤 안전 점수 safety_u 및 safety_all(0~1, 1 = 가장 안전)을 만들어 stop_safety.csv로 쓰고,
     계산 방법을 stop_safety_설명.md에 적는다.
입력
  02_가공데이터/딥러닝/패널/static_nodes.parquet, 02_가공데이터/2단계_최적화/routes.json
  원천 파일은 scripts/dl/night_safety_sources.py 머리말 목록(그 파일들만 연다)
출력
  02_가공데이터/딥러닝/패널/static_nodes_v2.parquet 및 static_nodes_v2_meta.json
  02_가공데이터/2단계_최적화/stop_safety.csv(utf-8-sig, stop = 9자리 정류소 ID 글자) 및 stop_safety_설명.md
새 열(반경 및 거리는 WGS84 → EPSG:5186 미터, cKDTree(static_nodes.py와 같은 방법), 반경 경계 포함)
  s2_<자료>_250 및 _500: 반경 안 개수(보안등 표준은 설치개수 합, 스마트폴은 수량 합, 나머지는 점 수)
      light_std 보안등(표준데이터), light_poi 보안등(공통POI), streetlight 가로등, smartpole 스마트폴, anshim_fac 안심귀갓길 시설물,
      jikimi 안심지킴이집, cvs 영업 중 편의점, rest 영업 중 휴게음식점 전체
  s2_dist_<자료>: 가장 가까운 곳까지 거리(m). streetlight, cvs, taxi(택시승차대), police(지구대 및 파출소, 좌표 파일이 없으면 NaN),
      anshim_route(안심귀갓길 뼈대: 시설물 점을 길마다 최소 신장 트리로 이은 선, 300m 넘는 연결은 끊음)
  s2_taas_<종류>_300 및 _500: TAAS 다발지 곳 수(조회 연도가 달라도 중심 30m 안이면 한 곳). ped 보행자, old 보행노인, drunk 음주, risk 사고위험지역
  s2_gu_cctv_km2: 소속 구의 범죄예방 및 수사용 CCTV 대수 ÷ 구 넓이(가장 최근 시점). 서울 밖 노드는 NaN
  s2_light_std_dense 및 s2_light_poi_dense: 소속 구가 그 보안등 자료로 '촘촘'(서울 경계 안 점이 ㎢당 100개 이상)이면 1, 아니면 0(서울 밖 0)
  s2_crime_<층>_<값>: 범죄주의구간 정류소 파일이 있을 때만(정류소 ID로 붙임, 없으면 열 없음: 파일이 생긴 뒤 다시 돌리면 붙음)
시험(돌 때마다. 하나라도 어긋나면 멈추고 아무것도 쓰지 않음)
  ① 노드 20개를 무작위로 골라 모든 개수 및 거리 열을 전수 계산과 비교 ② 기존 열 및 행 순서가 static_nodes.parquet와 같음
  ③ 모든 자료 점이 서울 상자 안 ④ stop_safety의 stop이 routes.json 정류소와 1:1, 점수 0~1
돌리기(프로젝트 맨 위): python scripts/dl/static_nodes_v2.py   (필요: numpy, pandas, pyarrow, shapely, scipy, openpyxl 및 pyproj)
  한 프로세스(병렬 없음), 1분 안팎.
"""
import json
import os
import sys
import time
from datetime import datetime

import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import night_safety_sources as S  # noqa: E402

T0 = time.time()
PANEL = os.path.join(S.BASE, '02_가공데이터', '딥러닝', '패널')
IN = os.path.join(PANEL, 'static_nodes.parquet')
OUT = os.path.join(PANEL, 'static_nodes_v2.parquet')
META = os.path.join(PANEL, 'static_nodes_v2_meta.json')
OPT = os.path.join(S.BASE, '02_가공데이터', '2단계_최적화')
ROUTES = os.path.join(OPT, 'routes.json')
SAFE_CSV = os.path.join(OPT, 'stop_safety.csv')
SAFE_MD = os.path.join(OPT, 'stop_safety_설명.md')
R_STOP = 250
COUNTS = [('light_std', (250, 500)), ('light_poi', (250, 500)), ('streetlight', (250, 500)), ('smartpole', (250, 500)),
          ('anshim_fac', (250, 500)), ('jikimi', (250, 500)), ('cvs', (250, 500)), ('rest', (250, 500)),
          ('taas_ped', (300, 500)), ('taas_old', (300, 500)), ('taas_drunk', (300, 500)), ('taas_risk', (300, 500))]
DISTS = ['streetlight', 'cvs', 'taxi', 'police']
UNIT = {'light_std': '설치개수 합', 'smartpole': '수량 합'}
CRIME_MAIN = 's2_crime_all_max66'      # 정류소 점수에 쓰는 범죄주의구간 값(전체 층, 66m 안 가장 높은 등급)


def log(*a):
    print(f'[{time.time() - T0:5.1f}s]', *a, flush=True)


_XY, _TREE = {}, {}


def xy_of(L):
    if L['key'] not in _XY:
        _XY[L['key']] = S.tm(L['lon'], L['lat'])
    return _XY[L['key']]


def tree_of(L):
    if L['key'] not in _TREE:
        _TREE[L['key']] = cKDTree(xy_of(L))
    return _TREE[L['key']]


def count_within(L, P, r):
    w = L['w']
    return np.array([w[i].sum() if len(i) else 0.0 for i in tree_of(L).query_ball_point(P, r)])


def nearest(L, P):
    return tree_of(L).query(P, k=1)[0]


def route_dist(geoms, P):
    ii, d = shapely.STRtree(geoms).query_nearest(shapely.points(P), return_distance=True, all_matches=False)
    out = np.full(len(P), np.inf)
    np.minimum.at(out, ii[0], d)
    return out


def gu_names(lon, lat):
    G = S.gu_table()
    gi = S.gu_index(lon, lat)
    return pd.Series([G['names'][j] if j >= 0 else None for j in gi], dtype=object)


def atomic_write(path, writer):
    tmp = path + '.tmp'
    writer(tmp)
    os.replace(tmp, path)


def write_text(path, text):
    def w(p):
        with open(p, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(text)
    atomic_write(path, w)


def write_json(path, obj):
    def w(p):
        with open(p, 'w', encoding='utf-8', newline='\n') as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=1, default=float)
    atomic_write(path, w)


# ------------------------------------------------------------------ 1. 노드 변수
def node_features(sn, L, rgeoms, gu_dens, crime):
    P = S.tm(sn['x'], sn['y'])
    F = {}
    for key, rads in COUNTS:
        for r in rads:
            F[f's2_{key}_{r}'] = count_within(L[key], P, r)
    for key in DISTS:
        F[f's2_dist_{key}'] = nearest(L[key], P) if key in L else np.full(len(P), np.nan)
    F['s2_dist_anshim_route'] = route_dist(rgeoms, P)
    gu = gu_names(sn['x'], sn['y'])
    F['s2_gu_cctv_km2'] = gu.map(gu_dens).to_numpy(float)
    F['s2_light_std_dense'] = gu.isin(S.dense_gu(L['light_std'])).astype(float).to_numpy()
    F['s2_light_poi_dense'] = gu.isin(S.dense_gu(L['light_poi'])).astype(float).to_numpy()
    F = pd.DataFrame(F)
    if crime is not None:
        cj = crime.set_index('stop').reindex(sn['stop'].astype(str).to_numpy())
        for c in crime.columns[1:]:
            F[c] = cj[c].to_numpy(float)
    # 행정동(static_nodes adm_nm)의 구와 경계로 찾은 구가 같은지
    adm_gu = sn['adm_nm'].astype(str).str.split().str[1].where(sn['adm_nm'].astype(str).str.startswith('서울특별시'))
    gu_mismatch = int(((adm_gu.fillna('') != gu.fillna('').to_numpy())).sum())
    return F, P, gu, gu_mismatch


def brute_test(F, P, L, rgeoms, n=20, seed=20261209):
    """노드 n개를 골라 모든 개수 및 거리 열을 전수(모든 점과의 거리)로 다시 센다."""
    rng = np.random.default_rng(seed)
    pick = rng.choice(len(P), size=n, replace=False)
    bad, checked = [], 0
    for key, rads in COUNTS:
        xy, w = xy_of(L[key]), L[key]['w']
        for i in pick:
            d = np.hypot(xy[:, 0] - P[i, 0], xy[:, 1] - P[i, 1])
            for r in rads:
                b = float(w[d <= r].sum())
                checked += 1
                if abs(b - F[f's2_{key}_{r}'].iloc[i]) > 1e-6:
                    bad.append((f's2_{key}_{r}', int(i), b, float(F[f's2_{key}_{r}'].iloc[i])))
    for key in DISTS:
        if key not in L:
            continue
        xy = xy_of(L[key])
        for i in pick:
            b = float(np.hypot(xy[:, 0] - P[i, 0], xy[:, 1] - P[i, 1]).min())
            checked += 1
            if abs(b - F[f's2_dist_{key}'].iloc[i]) > 1e-6:
                bad.append((f's2_dist_{key}', int(i), b, float(F[f's2_dist_{key}'].iloc[i])))
    for i in pick:
        b = float(shapely.distance(shapely.points(P[i]), rgeoms).min())
        checked += 1
        if abs(b - F['s2_dist_anshim_route'].iloc[i]) > 1e-6:
            bad.append(('s2_dist_anshim_route', int(i), b, float(F['s2_dist_anshim_route'].iloc[i])))
    return dict(nodes=[int(i) for i in pick], values_checked=checked, mismatches=bad)


# ------------------------------------------------------------------ 2. 정류소 밤 안전 점수
def pct(s):
    return s.rank(pct=True, method='average')


def minmax(s):
    lo, hi = s.min(), s.max()
    return (s - lo) / (hi - lo) if hi > lo else s * 0 + 1.0


def stop_safety(L, crime):
    R = json.load(open(ROUTES, encoding='utf-8'))
    rows, xy_conflict = {}, 0
    for rn in sorted(R):
        for s in R[rn]['stops']:
            sid = str(s['id']).strip()
            r = rows.setdefault(sid, dict(stop=sid, name=s.get('nm', ''), lon=float(s['x']), lat=float(s['y']), routes=set()))
            xy_conflict += int((r['lon'], r['lat']) != (float(s['x']), float(s['y'])))
            r['routes'].add(rn)
    st = pd.DataFrame(list(rows.values())).sort_values('stop').reset_index(drop=True)
    st['routes'] = st['routes'].map(lambda x: '·'.join(sorted(x)))
    st['gu'] = gu_names(st['lon'], st['lat']).fillna('').to_numpy()
    st['in_seoul'] = (st['gu'] != '').astype(int)
    P = S.tm(st['lon'], st['lat'])
    st['cctv_cam_250'] = count_within(L['cctv'], P, R_STOP)
    st['bell_250'] = count_within(L['bell'], P, R_STOP)
    st['cvs_250'] = count_within(L['cvs'], P, R_STOP)
    st['police_m'] = nearest(L['police'], P) if 'police' in L else np.nan
    st['streetlight_250'] = count_within(L['streetlight'], P, R_STOP)
    st['light_std_250'] = count_within(L['light_std'], P, R_STOP)
    st['light_poi_250'] = count_within(L['light_poi'], P, R_STOP)
    std_d, poi_d = S.dense_gu(L['light_std']), S.dense_gu(L['light_poi'])
    st['light_src'] = np.where(st['gu'].isin(std_d), 'std', np.where(st['gu'].isin(poi_d), 'poi', ''))
    st['light_250'] = np.where(st['light_src'] == 'std', st['light_std_250'],
                               np.where(st['light_src'] == 'poi', st['light_poi_250'], np.nan))
    if crime is not None and CRIME_MAIN in crime.columns:
        cj = crime.set_index('stop').reindex(st['stop'])
        st['crime_in_file'] = cj[CRIME_MAIN].notna().to_numpy() | cj.notna().any(axis=1).to_numpy()
        # 파일에 있는 정류소인데 66m 안 주의구간이 없으면(빈 값) 등급 0(주의구간 없음)으로 봄
        st['crime_all_max66'] = np.where(st['crime_in_file'], cj[CRIME_MAIN].fillna(0).to_numpy(float), np.nan)
    # 백분위(높을수록 안전)
    st['p_cctv'] = pct(st['cctv_cam_250'])
    st['p_bell'] = pct(st['bell_250'])
    st['p_cvs'] = pct(st['cvs_250'])
    U = ['p_cctv', 'p_bell', 'p_cvs']
    if st['police_m'].notna().any():
        st['p_police'] = pct(-st['police_m'])
        U.append('p_police')
    if 'crime_all_max66' in st and st['crime_all_max66'].notna().any():
        st['p_crime'] = pct(-st['crime_all_max66'])
        U.append('p_crime')
    st['p_light'] = st.groupby('light_src')['light_250'].rank(pct=True, method='average').where(st['light_src'] != '')
    st['n_u'] = st[U].notna().sum(axis=1)
    st['n_all'] = st[U + ['p_light']].notna().sum(axis=1)
    st['safety_u_mean'] = st[U].mean(axis=1)
    st['safety_all_mean'] = st[U + ['p_light']].mean(axis=1)
    st['safety_u'] = minmax(st['safety_u_mean'])
    st['safety_all'] = minmax(st['safety_all_mean'])
    return st, U, dict(xy_conflict=xy_conflict, routes=len(R), route_stop_rows=sum(len(R[r]['stops']) for r in R))


def write_md(st, U, L, meta_s):
    std_d, poi_d = sorted(S.dense_gu(L['light_std'])), sorted(S.dense_gu(L['light_poi']))
    G = S.gu_table()
    none_d = sorted(set(G['names']) - set(std_d) - set(poi_d))
    sl = L['streetlight']['meta']
    kor = {'p_cctv': 'CCTV 카메라 대수(방범 목적)', 'p_bell': '안전비상벨 수', 'p_cvs': '영업 중 편의점 수',
           'p_police': '가장 가까운 지구대 및 파출소까지 거리(가까울수록 높음)', 'p_crime': '범죄주의구간 등급(전체, 66m 안 최고: 낮을수록 높음)'}
    q = st['safety_u'].quantile([0.1, 0.5, 0.9]).round(3).tolist()
    pol = L.get('police', {}).get('meta', {})
    lines = [
        '# 정류소 밤 안전 점수 (stop_safety.csv) 설명',
        '',
        f'만든 때: {datetime.now():%Y-%m-%d %H:%M}, 만든 코드: `scripts/dl/static_nodes_v2.py` (자료 읽기 `scripts/dl/night_safety_sources.py`)',
        '',
        '## 1. 한 줄 = 정류소 하나',
        f'- `routes.json`의 N노선 {meta_s["routes"]}개 정류소 {meta_s["route_stop_rows"]:,}줄에서 정류소 ID가 다른 것 {len(st):,}곳. '
        '심야 유형(평일, 휴일 전날)과 상관없이 같은 정류소 목록입니다.',
        '- `stop`: 9자리 정류소 ID(글자). 읽을 때 `pd.read_csv(..., dtype={"stop": str})`처럼 글자로 읽으세요. 파일은 utf-8-sig입니다.',
        '- 좌표 `lon`, `lat`은 routes.json 값(WGS84), `gu`는 행정동 경계로 찾은 구(서울 밖이면 빈칸).',
        f'- `in_seoul` = 0인 서울 밖 정류소 {int((st["in_seoul"] == 0).sum())}곳({", ".join(st.loc[st["in_seoul"] == 0, "name"].astype(str))})은 '
        '안전시설 자료가 서울 것뿐이라 점수가 낮게 나옵니다. 실제로 덜 안전하다는 뜻이 아니므로 최적화에서는 "모름"으로 다루세요.',
        '',
        '## 2. 계산 (단순한 백분위 평균)',
        f'1. 정류소 반경 {R_STOP} m 안의 시설 수를 셉니다(거리는 EPSG:5186 미터).',
        f'2. 요소마다 {len(st):,}곳 안에서 백분위 순위(0~1, 같은 값은 평균 순위)를 매깁니다. 많을수록(지구대는 가까울수록, 범죄주의 등급은 낮을수록) 높습니다.',
        '3. `safety_u_mean` = 아래 "서울 전체에 고르게 있는 요소" 백분위의 평균. `safety_u` = 그 평균을 0~1로 늘린 값'
        '(가장 높은 정류소 = 1 = 가장 안전, 가장 낮은 정류소 = 0).',
        '4. `safety_all_mean`, `safety_all` = 위 요소에 보안등 백분위를 더한 평균(보안등 자료가 있는 구만), 0~1로 늘린 값.',
        '',
        '### safety_u에 쓴 요소 (서울 25개 구 모두 같은 기준으로 있는 자료)',
    ]
    for c in U:
        lines.append(f'- `{c}`: {kor[c]}')
    lines += [
        '',
        '### 쓰지 않은 것과 까닭',
        f'- 가로등(OA-22205, {sl["kept"]:,}개): 점이 있는 구 {sl["gu_covered"]}개(강북구 0개), 구별 ㎢당 '
        f'{min(sl["gu_per_km2"].values()):.1f}~{max(sl["gu_per_km2"].values()):.1f}개로 고르지 않음. 관리번호가 올림픽대로, 강변북로, 교량, 지하차도 등 '
        '서울시 관리 도로 위주라 골목 밝기를 뜻하지 않습니다 → 점수에서 뺌(값은 `streetlight_250`에 참고로 둠).',
        '- 지구대 및 파출소: 좌표 파일이 있으면 씁니다' + (f'(이 결과: {pol.get("kept", 0)}곳, 주소와 다른 곳을 찾은 {len(pol.get("dropped_address_mismatch", []))}곳은 뺌).' if pol else '(이 결과에는 없어 뺌).'),
        '- 범죄주의구간: `01_원천데이터/안전_야간/범죄주의구간/범죄주의구간_N버스정류소_*.csv`가 있으면 `p_crime`으로 들어갑니다'
        + (' (이 결과에 들어감).' if 'p_crime' in U else ' (이 결과에는 파일이 없어 빠짐: 파일이 생긴 뒤 코드를 다시 돌리면 들어감).'),
        '',
        '### 보안등 (safety_all에만)',
        f'- 구마다 서울 경계 안 보안등 점이 ㎢당 {S.DENSE_KM2:.0f}개 이상이면 그 구는 자료가 "촘촘"하다고 봅니다'
        '(자연 경계: 표준데이터는 노원구 164, 서대문구 27, 공통POI는 도봉구 162, 강남구 30 사이).',
        f'- 전국보안등정보표준데이터(2026-12-09 받음, 설치개수 합)가 촘촘한 {len(std_d)}개 구: {", ".join(std_d)} → `light_src` = std',
        f'- 표준데이터가 성긴 구 가운데 공통POI가 촘촘한 구: {", ".join(sorted(set(poi_d) - set(std_d)))} → `light_src` = poi(공통POI 점 수)',
        f'- 둘 다 성긴 구: {", ".join(none_d) if none_d else "없음"} → 보안등 요소 없음(`safety_all` = 다른 요소만의 평균)',
        '- 두 자료는 같은 구에서도 개수가 1~2.6배 달라 그대로 섞지 않고, 같은 출처를 쓰는 정류소끼리 백분위를 매깁니다(`p_light`).',
        f'- 반경 {R_STOP} m 원이 이웃한 "자료 없는 구"에 걸치면 보안등이 적게 세어질 수 있습니다(경계 정류소 몇 곳).',
        '',
        '## 3. 열',
        '| 열 | 뜻 |',
        '|---|---|',
        '| stop, name, routes, lon, lat, gu | 정류소 ID(글자), 이름, 지나는 N노선, 좌표, 구 |',
        '| in_seoul | 서울 경계 안이면 1, 밖이면 0(밖은 자료가 없어 점수가 낮게 나옴) |',
        f'| cctv_cam_250 | 반경 {R_STOP} m 안 CCTV 카메라 대수(생활방범, 어린이보호, 다목적, 차량방범, 막차계산기 build_walk_safe_cb.py와 같은 거르기) |',
        f'| bell_250 | 반경 {R_STOP} m 안 안전비상벨(화장실, 건물, 주차장 안 제외, build_walk_safe_cb.py와 같음) |',
        f'| cvs_250 | 반경 {R_STOP} m 안 영업 중 편의점(휴게음식점 인허가, 2026-12-09) |',
        '| police_m | 가장 가까운 지구대 및 파출소까지 m(좌표 파일 없으면 빈칸) |',
        '| crime_all_max66 | 범죄주의구간 전체 층 66m 안 최고 등급(파일이 있을 때만, 주의구간이 없으면 0) |',
        f'| streetlight_250 | 반경 {R_STOP} m 안 가로등(참고, 점수에 안 씀) |',
        f'| light_std_250, light_poi_250 | 반경 {R_STOP} m 안 보안등: 표준데이터 설치개수 합, 공통POI 점 수 |',
        '| light_src, light_250 | 이 정류소 구에서 쓰는 보안등 자료(std, poi 또는 빈칸)와 그 개수 |',
        '| p_* | 요소별 백분위(0~1, 높을수록 안전) |',
        '| n_u, n_all | safety_u, safety_all에 들어간 요소 수 |',
        '| safety_u_mean, safety_all_mean | 백분위 평균 |',
        '| safety_u, safety_all | 0~1로 늘린 점수(1 = 가장 안전) |',
        '',
        '## 4. 결과',
        f'- 정류소 {len(st):,}곳, safety_u 10% / 50% / 90% = {q[0]} / {q[1]} / {q[2]}',
        f'- safety_all에 보안등이 들어간 정류소 {int(st["p_light"].notna().sum()):,}곳 (std {int((st["light_src"] == "std").sum())}, poi {int((st["light_src"] == "poi").sum())})',
        '- 점수는 시설이 "얼마나 있는가"를 나타낸 것이지 실제 범죄나 사고 위험을 나타낸 것이 아닙니다(범죄주의구간이 들어가면 그만큼 위험을 반영).',
        '- 자료 날짜: CCTV 및 비상벨 2026-11-28, 편의점 2026-12-09, 지구대 좌표 2026-12-09, 보안등 표준 기관별 2018-05~2026-11(동대문 없음), 공통POI 2026-12-09.',
    ]
    write_text(SAFE_MD, '\n'.join(lines) + '\n')


# ------------------------------------------------------------------ 열 설명(meta)
def col_meta(L, gm, rg_info, crime_meta, U):
    def src(k):
        m = L[k]['meta']
        return dict(files=m['files'], date=m['date'], kept_points=m['kept'], gu_covered=m['gu_covered'], notes=m['notes'])
    desc = {'light_std': '보안등 설치개수 합(전국보안등정보표준데이터 서울)', 'light_poi': '보안등, 방범등 점 수(공통POI)',
            'streetlight': '가로등 점 수(서울시 관리 도로 위주)', 'smartpole': '스마트폴 수량 합', 'anshim_fac': '안심귀갓길 안전시설물 점 수',
            'jikimi': '안심지킴이집 수(2019 목록 + 동대문 2026)', 'cvs': '영업 중 편의점 수', 'rest': '영업 중 휴게음식점 수(모든 업태)',
            'taas_ped': 'TAAS 보행자 사고다발지 곳 수', 'taas_old': 'TAAS 보행노인 사고다발지 곳 수', 'taas_drunk': 'TAAS 음주운전 사고다발지 곳 수',
            'taas_risk': 'TAAS 사고위험지역(모든 교통사고) 곳 수'}
    C = {}
    for key, rads in COUNTS:
        for r in rads:
            C[f's2_{key}_{r}'] = dict(desc=f'반경 {r} m 안 {desc[key]}', unit=UNIT.get(key, '개'), **src(key))
    for key in DISTS:
        if key in L:
            C[f's2_dist_{key}'] = dict(desc=f'가장 가까운 {L[key]["name"]}까지 거리', unit='m', **src(key))
        else:
            C[f's2_dist_{key}'] = dict(desc='가장 가까운 지구대 및 파출소까지 거리', unit='m', files=[], date='',
                                       notes=['좌표 파일(01_원천데이터/안전_야간/경찰_지구대파출소/*좌표*.csv)이 없어 NaN'])
    C['s2_dist_anshim_route'] = dict(desc='가장 가까운 안심귀갓길 뼈대(시설물 점을 길마다 최소 신장 트리로 이은 선)까지 거리', unit='m',
                                     **src('anshim_fac'), skeleton=rg_info,
                                     caveat='안심귀갓길 선 자료가 없음(OA-21697도 점 자료). 시설물이 성긴 길은 실제 길과 수십 m 다를 수 있음')
    C['s2_gu_cctv_km2'] = dict(desc='소속 구 범죄예방 및 수사용 CCTV 대수 ÷ 구 넓이', unit='대/㎢', files=gm['files'],
                               date=f'{gm["latest_file_asof"]} 파일의 {gm["latest_column"]} 열', notes=[gm['rule'], '서울 밖 노드는 NaN'])
    for k in ('light_std', 'light_poi'):
        C[f's2_{k}_dense'] = dict(desc=f'소속 구가 {L[k]["name"]} 자료로 촘촘하면 1(서울 경계 안 점 ㎢당 {S.DENSE_KM2:.0f}개 이상), 아니면 0(서울 밖 0)',
                                  unit='0/1', dense_gu=sorted(S.dense_gu(L[k])), files=L[k]['meta']['files'], date=L[k]['meta']['date'],
                                  gu_per_km2=L[k]['meta']['gu_per_km2'])
    if crime_meta.get('file'):
        for c in crime_meta['columns']:
            C[c] = dict(desc='범죄주의구간 정류소 값(등급 1~10, 높을수록 위험; _near_m은 m)', files=[crime_meta['file']], date='2026-12-09')
    return C


def main():
    log('시작')
    sn = pd.read_parquet(IN)
    base = sn.copy()
    log(f'static_nodes {sn.shape}')
    L, _, extra = S.load_all()
    log('자료 읽음')
    rgeoms, rg_info = S.anshim_route_geoms(dict(lon=L['anshim_fac']['lon'], lat=L['anshim_fac']['lat'], route=L['anshim_fac']['route']))
    gu_dens, _, gm = S.load_gu_cctv()
    crime, crime_meta = S.load_crime_caution()
    log(f'안심귀갓길 뼈대 {rg_info}, 범죄주의구간 {crime_meta.get("file")}')
    F, P, _, gu_mismatch = node_features(sn, L, rgeoms, gu_dens.to_dict(), crime)
    out = pd.concat([sn.reset_index(drop=True), F], axis=1)
    # 시험
    tests = {}
    bt = brute_test(F, P, L, rgeoms)
    tests['brute_force_20_nodes'] = bt
    assert not bt['mismatches'], f'전수 계산과 다름: {bt["mismatches"][:5]}'
    assert out[list(base.columns)].equals(base), '기존 열 및 행 순서가 바뀜'
    tests['row_order_and_old_columns_unchanged'] = True
    bb = {k: dict(kept=v['meta']['kept'], dropped_outside_bbox=v['meta']['dropped_outside_bbox'], dropped_no_xy=v['meta']['dropped_no_xy'],
                  all_inside_bbox=bool(S.in_bbox(v['lon'], v['lat']).all())) for k, v in L.items()}
    assert all(v['all_inside_bbox'] for v in bb.values()), '서울 상자 밖 점이 남음'
    tests['bbox'] = bb
    tests['node_gu_vs_adm_nm_mismatch'] = gu_mismatch
    st, U, meta_s = stop_safety(L, crime)
    R = json.load(open(ROUTES, encoding='utf-8'))
    rid = {str(s['id']).strip() for r in R.values() for s in r['stops']}
    assert set(st['stop']) == rid and st['stop'].is_unique, 'stop_safety 정류소가 routes.json과 1:1이 아님'
    assert st['safety_u'].between(0, 1).all() and st['safety_all'].between(0, 1).all(), '점수가 0~1 밖'
    assert st['stop'].str.fullmatch(r'\d{9}').all(), '9자리 숫자가 아닌 정류소 ID'
    tests['stop_safety'] = dict(stops=len(st), routes_json_unique_stops=len(rid), matched=int(st['stop'].isin(rid).sum()),
                                xy_conflict=meta_s['xy_conflict'], components_u=U)
    log(f'시험 통과: 전수 {bt["values_checked"]}값, 노드 구 불일치 {gu_mismatch}')
    # 쓰기
    atomic_write(OUT, lambda p: out.to_parquet(p, index=False))
    cols_out = ['stop', 'name', 'routes', 'lon', 'lat', 'gu', 'in_seoul', 'cctv_cam_250', 'bell_250', 'cvs_250', 'police_m', 'crime_all_max66',
                'streetlight_250', 'light_std_250', 'light_poi_250', 'light_src', 'light_250',
                'p_cctv', 'p_bell', 'p_cvs', 'p_police', 'p_crime', 'p_light', 'n_u', 'n_all',
                'safety_u_mean', 'safety_all_mean', 'safety_u', 'safety_all']
    so = st[[c for c in cols_out if c in st.columns]].copy()
    for c in so.columns:
        if so[c].dtype.kind == 'f':
            so[c] = so[c].round(6 if c in ('lon', 'lat') else 4)
    atomic_write(SAFE_CSV, lambda p: so.to_csv(p, index=False, encoding='utf-8-sig'))
    write_md(st, U, L, meta_s)
    newcols = [c for c in out.columns if c.startswith('s2_')]
    desc = out[newcols].describe().T[['count', 'mean', 'min', '50%', 'max']].round(2)
    meta = dict(made=f'{datetime.now():%Y-%m-%d %H:%M}', script='scripts/dl/static_nodes_v2.py', sources_module='scripts/dl/night_safety_sources.py',
                input=S.rel(IN), output=S.rel(OUT), rows=int(len(out)), old_columns=len(base.columns), new_columns=newcols,
                crs='반경, 거리: WGS84 → EPSG:5186(서울 중부 TM) 미터, cKDTree 반경 경계 포함',
                bbox=dict(lon=S.BBOX[:2], lat=S.BBOX[2:], rule='열린 구간, 밖의 점은 버림(build_walk_safe_cb.py와 같은 상자)'),
                dense_rule=f'보안등 자료가 구 단위로 촘촘: 서울 경계 안 점 수 ÷ 구 넓이 ≥ {S.DENSE_KM2:.0f}/㎢ (자연 경계: 표준 노원 164, 서대문 27, POI 도봉 162, 강남 30)',
                columns=col_meta(L, gm, rg_info, crime_meta, U), column_stats=desc.to_dict(orient='index'),
                sources={k: v['meta'] for k, v in L.items()}, gu_cctv=gm, crime_caution=crime_meta,
                jikimi_unmatched_2019=extra['jikimi_unmatched'].to_dict(orient='records'), tests=tests)
    write_json(META, meta)
    log(f'저장 {S.rel(OUT)} {out.shape}, {S.rel(SAFE_CSV)} {so.shape}, {S.rel(SAFE_MD)}, {S.rel(META)}')
    print(desc.to_string())
    print(st[['safety_u', 'safety_all', 'n_u', 'n_all']].describe().round(3).to_string())
    print(st['light_src'].value_counts().to_dict())


if __name__ == '__main__':
    main()
