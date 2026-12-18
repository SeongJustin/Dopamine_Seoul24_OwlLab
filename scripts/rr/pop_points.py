"""평가기 표본점을 밤 인구 가중으로 만들기

동 다각형 안에 고르게 뿌린 점은 산, 공원, 캠퍼스에 떨어져 '못 가는 수요'를 가짜로 만듦. 그래서 서울 생활인구 250m 격자(내국인, 01 및 02시, 11/21 및 22 = 휴일 전날 밤, 11/24~27 = 평일 밤 평균; pop/pop250_night.parquet)의
격자 가운데를 동 다각형으로 나눠, 동마다 밤 인구 누적 분포에서 황금비 수열 u_k = frac(0.5 + 0.618034 × k)로 30점을 고름
(앞 K개만 써도 인구 분포를 고르게 대표). 같은 격자가 여러 번 뽑히면 격자 안에서 정해진 작은 거리(≤ 90m)만큼 옮겨 겹치지 않게 함.
밤 인구 격자가 없는 동은 동 안에 고르게 뿌린 점을 씀.
결과: data/dong_pts_pop.parquet(dong, k, x, y; EPSG:5186), data/pt_stop_pop.parquet(pt, node_id, d_m: 800m 안 정류소, 마을버스만 서는 곳 뺌)
출처 표시: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m)

인구판 선택(셈 방법은 그대로):
  - 환경변수 RR_POP(rrcfg.POP, 예: v2 = 8/1~10/30 밤 전부, pop250_prep_v2.py)이면 data/pop250_night_<판>.parquet를 읽고
    결과 이름 뒤에 _<판>을 붙임(dong_pts_pop_v2, pt_stop_pop_v2 및 pop_cells_dong_v2). 비우면 기본 v1 인구판 이름을 쓰고, 이미 있으면 멈춤
    (v1 결과 보존, 다시 만들려면 RR_ALLOW_V1_OVERWRITE=1).
  - 행정동 경계: <BASE>/geo/HangJeongDong_ver20261001.geojson이 없으면 01_원천데이터/경계/admdongkor_HangJeongDong_ver20261001.geojson.
  - geopandas가 없으면 shapely STRtree로 같은 '점이 다각형 안(within)' 결합을 함(결과 열 및 순서 같음).
사용: python scripts/rr/pop_points.py   (새 인구: RR_POP=v2 python scripts/rr/pop_points.py)
"""
import os, sys, math
import numpy as np, pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rrcfg

RRD = rrcfg.RRD
SFX = rrcfg.POP_SFX
SOURCE = '출처: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m)'
if SFX:
    POP = os.path.join(rrcfg.RRD, f'pop250_night{SFX}.parquet')
else:
    POP = os.path.join(rrcfg.RRD, 'pop250_night.parquet') if os.path.exists(os.path.join(rrcfg.RRD, 'pop250_night.parquet')) else os.path.join(rrcfg.BASE, 'pop', 'pop250_night.parquet')
GEO = os.path.join(rrcfg.BASE, 'geo', 'HangJeongDong_ver20261001.geojson')
if not os.path.exists(GEO):
    GEO = os.path.join(rrcfg.RAW, '경계', 'admdongkor_HangJeongDong_ver20261001.geojson')
OUT_CELLS = os.path.join(RRD, f'pop_cells_dong{SFX}.parquet')
OUT_PTS = os.path.join(RRD, f'dong_pts_pop{SFX}.parquet')
OUT_PS = os.path.join(RRD, f'pt_stop_pop{SFX}.parquet')
rrcfg.guard_v1([OUT_CELLS, OUT_PTS, OUT_PS], 'pop_points')
print('인구', os.path.basename(POP), '| 경계', os.path.basename(GEO), '| 결과 꼬리', SFX or '(v1)', flush=True)


def sjoin_within(C):
    """격자 가운데 점(C.x, C.y; EPSG:5186) → 들어가는 서울 행정동 코드 cd(8자리, 없으면 NaN).
    geopandas.sjoin(how='left', predicate='within')와 같은 결과: C의 행 순서 그대로, 두 동에 들면 행을 늘림"""
    try:
        import geopandas as gpd
    except ImportError:
        gpd = None
    if gpd is not None:
        G = gpd.read_file(GEO)
        G = G[G['sido'] == '11'].copy(); G['cd'] = G['adm_cd2'].str[:8]
        Gm = G.to_crs(5186)[['cd', 'geometry']]
        P = gpd.GeoDataFrame(C, geometry=gpd.points_from_xy(C.x, C.y), crs=5186)
        return pd.DataFrame(gpd.sjoin(P, Gm, how='left', predicate='within').drop(columns=['geometry', 'index_right'], errors='ignore'))
    import json, shapely
    from shapely.geometry import shape
    gj = json.load(open(GEO, encoding='utf-8'))
    t4 = Transformer.from_crs('EPSG:4326', 'EPSG:5186', always_xy=True)
    cds, geoms = [], []
    for f in gj['features']:
        p = f['properties']
        if str(p.get('sido')) != '11':
            continue
        g = shapely.transform(shape(f['geometry']), lambda xy: np.column_stack(t4.transform(xy[:, 0], xy[:, 1])))
        cds.append(str(p['adm_cd2'])[:8]); geoms.append(g)
    tree = shapely.STRtree(geoms)
    pi, gi = tree.query(shapely.points(C.x.values, C.y.values), predicate='within')
    o = np.lexsort((gi, pi)); pi, gi = pi[o], gi[o]
    miss = np.setdiff1d(np.arange(len(C)), pi)
    rows = np.r_[pi, miss]; cd = np.r_[np.array(cds, dtype=object)[gi], np.full(len(miss), np.nan, dtype=object)]
    o = np.argsort(rows, kind='stable')
    J = C.iloc[rows[o]].copy()
    J['cd'] = cd[o]
    return J


C = pd.read_parquet(POP)
C['adm8'] = C.adm8.astype(str).str.strip()
C['pop'] = (C.pop_he + C.pop_wd) / 2.0
tr = Transformer.from_crs('EPSG:5179', 'EPSG:5186', always_xy=True)
C['x'], C['y'] = tr.transform(C.x.values, C.y.values)
J = sjoin_within(C)
print('격자', len(C), '동에 들어간 격자', int(J.cd.notna().sum()), '| 행정동코드와 같은 비율', round(float((J.cd == J.adm8).mean()), 3))
# 동별 밤 인구 격자(거점 대표 정류소 및 거점 덮음용): 좌표는 rr5.py와 같은 경위도 × MXY(m)
_CS = math.cos(math.radians(37.55))
J2 = J[J.cd.notna()][['cell', 'cd', 'lon', 'lat', 'pop_he', 'pop_wd', 'pop']].copy()
J2['mx'] = J2.lon * 111320.0 * _CS; J2['my'] = J2.lat * 110540.0
J2 = J2.rename(columns={'cd': 'dong'})
J2.attrs['source'] = SOURCE
J2.to_parquet(OUT_CELLS, index=False)
old = pd.read_parquet(os.path.join(RRD, 'dong_pts.parquet'))
GR = 0.6180339887498949
OFF = [(0, 0), (60, 0), (0, 60), (-60, 0), (0, -60), (45, 45), (-45, 45), (-45, -45), (45, -45), (90, 0)]
rows, n_pop, n_old = [], 0, 0
for cd in sorted(old.dong.unique()):
    g = J[(J.cd == cd) & (J['pop'] > 0)].sort_values('cell')
    if len(g) == 0 or g['pop'].sum() <= 0:
        o = old[old.dong == cd].sort_values('k')
        rows += [(cd, int(k), float(x), float(y)) for k, x, y in zip(o.k, o.x, o.y)]
        n_old += 1
        continue
    cdf = np.cumsum(g['pop'].values) / g['pop'].sum()
    used = {}
    for k in range(30):
        u = (0.5 + GR * k) % 1.0
        i = int(np.searchsorted(cdf, u, side='left'))
        i = min(i, len(g) - 1)
        m = used.get(i, 0); used[i] = m + 1
        dx, dy = OFF[m % len(OFF)]
        rows.append((cd, k, float(g.x.values[i] + dx), float(g.y.values[i] + dy)))
    n_pop += 1
DP = pd.DataFrame(rows, columns=['dong', 'k', 'x', 'y'])
DP.attrs['source'] = SOURCE
DP.to_parquet(OUT_PTS, index=False)
print('동', DP.dong.nunique(), '| 밤 인구로 고른 동', n_pop, '| 밤 인구가 없어 동 안에 고르게 뿌린 점을 쓴 동', n_old)
S = pd.read_parquet(os.path.join(RRD, 'stops.parquet'))
S = S[S.rtypes.fillna('') != '마을'].reset_index(drop=True)
XY = pd.read_parquet(os.path.join(RRD, 'stops_xy.parquet')).set_index('node_id')
S = S[S.node_id.isin(XY.index)].reset_index(drop=True)
sx = XY.loc[S.node_id.values][['x', 'y']].values
t = cKDTree(sx)
lst = t.query_ball_point(DP[['x', 'y']].values, r=800)
pi, si, dd = [], [], []
for i, l in enumerate(lst):
    for j in l:
        pi.append(i); si.append(int(S.node_id.iat[j])); dd.append(float(np.hypot(DP.x.iat[i] - sx[j, 0], DP.y.iat[i] - sx[j, 1])))
PS = pd.DataFrame({'pt': pi, 'node_id': si, 'd_m': dd})
PS.attrs['source'] = SOURCE
PS.to_parquet(OUT_PS, index=False)
cov = PS.groupby('pt').d_m.min().reindex(range(len(DP)))
print('표본점', len(DP), '| 800m 안 정류소 없는 점', int(cov.isna().sum()), '(동 안에 고르게 뿌린 점', end=' ')
PS0 = pd.read_parquet(os.path.join(RRD, 'pt_stop.parquet'))
print(int(len(old) - PS0.pt.nunique()), ') | 가장 가까운 정류소 중앙값 m', round(float(cov.median())), '(동 안에 고르게 뿌린 점', round(float(PS0.groupby('pt').d_m.min().median())), ')')
print('저장', os.path.basename(OUT_CELLS), os.path.basename(OUT_PTS), os.path.basename(OUT_PS), '|', SOURCE)
