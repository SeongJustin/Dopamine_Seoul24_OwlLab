"""서울 도로망 정리: 표준노드링크 + 버스전용차로(위치 및 고시 운영시간) → 02_가공데이터/지도_도로망
 - 서울_도로망.gpkg  레이어: 링크_전체(서울 표준링크 전체, 왕복차로수, 6차로 이상 및 버스전용차로 표시), 링크_왕복6차로이상, 링크_버스전용차로, 노드, 버스전용차로_위치_OA22396
 - 버스전용차로_구간_운영시간.csv  (고시문 2025-09-11 기준 89개 구간)
"""
import os, re, sys
import numpy as np, pandas as pd, geopandas as gpd
from shapely.ops import unary_union

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UP = os.path.join(PROJ, '01_원천데이터')
MAP = os.path.join(UP, '지도_도로망')
NL = 'zip://' + os.path.join(MAP, 'ITS_전국표준노드링크_20261111.zip').replace('\\', '/') + '!'
OUT = os.path.join(PROJ, '02_가공데이터', '지도_도로망')
CRS = 'EPSG:5186'   # 표준노드링크 ITRF2000 중부원점(가산 200000/600000) = Korea 2000 / Central Belt 2010

# 1) 서울 경계
b = gpd.read_file(f'{UP}/경계/admdongkor_HangJeongDong_ver20261001.geojson')
seoul = b[b['sido'] == '11'].to_crs(CRS)
poly = unary_union(seoul.geometry).buffer(300)
minx, miny, maxx, maxy = poly.bounds

# 2) 링크 및 노드 (서울 경계 + 300m)
L = gpd.read_file(f'{NL}MOCT_LINK.shp', encoding='cp949', bbox=(minx, miny, maxx, maxy)).set_crs(CRS, allow_override=True)
L = L[L.intersects(poly)].copy()
N = gpd.read_file(f'{NL}MOCT_NODE.shp', encoding='cp949', bbox=(minx, miny, maxx, maxy)).set_crs(CRS, allow_override=True)
N = N[N.intersects(poly)].copy()
for c in ('LANES', 'MAX_SPD'):
    L[c] = pd.to_numeric(L[c], errors='coerce')
rev = {(f, t): ln for f, t, ln in zip(L['F_NODE'], L['T_NODE'], L['LANES'])}
L['반대방향_차로수'] = [rev.get((t, f), np.nan) for f, t in zip(L['F_NODE'], L['T_NODE'])]
L['왕복차로수'] = np.where(L['반대방향_차로수'].notna(), L['LANES'] + L['반대방향_차로수'], np.nan)
# 반대 방향 링크를 못 찾은 경우(분리된 차도, 일방통행): 한 방향 3차로 이상이면 왕복 6차로 이상으로 봄
L['왕복6차로이상'] = np.where(L['왕복차로수'].notna(), L['왕복차로수'] >= 6, L['LANES'] >= 3)
RANK = {'101': '고속국도', '102': '도시고속화도로', '103': '일반국도', '104': '특별시도 및 광역시도', '105': '국가지원지방도',
        '106': '지방도', '107': '시도 및 군도', '108': '기타'}
L['도로등급'] = L['ROAD_RANK'].map(RANK).fillna(L['ROAD_RANK'])

# 3) 버스전용차로 고시문 → 구간표 (도로명은 서울 표준링크 도로명으로 판별)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_buslane_notice import parse as parse_notice
known = set(L['ROAD_NAME'].dropna()) | {'경부고속도로', '김포대로', '원효로', '종로'}
T = parse_notice(os.path.join(MAP, 'OA-12871_버스전용차로고시문_20250911.pdf'), known)
T.loc[len(T)] = {'유형': '기타(경부고속도로)', '운영시간': '07~21시(명절 연휴 07~다음날 01시)', '밤(23~05시) 전용': '아니오',
                 '도로명': '경부고속도로', '운영구간': '양재IC ~ 한남대교 남단', '거리_km': 6.8, '운영개시': "'04. 7."}
T.loc[len(T)] = {'유형': '기타(김포대로)', '운영시간': '07~10시, 17~21시(토, 공휴일 제외)', '밤(23~05시) 전용': '아니오',
                 '도로명': '김포대로', '운영구간': '서울시계 → 개화교', '거리_km': 0.2, '운영개시': "'22. 1."}
print(T.groupby('유형')['거리_km'].agg(['count', 'sum']).round(1).to_string())

# 4) 버스전용차로 위치(OA-22396) → 링크에 표시
#  - 물리 유형은 위치자료 코드로: A058_KND_C 017=중앙, 005=가로변 (도로명 대조로 확인: 017의 약 90%가 고시 중앙 도로, 005의 약 90%가 가로변 도로)
#  - 운영시간은 고시문으로: 중앙 24시간 / 가로변 전일제 07~21시, 시간제 07~10시 및 17~21시 / 기타(경부고속도로, 김포대로)
#  - 교차로에서 버스전용차로를 가로지르는 짧은 링크는 방향(각도 30도 이내)으로 걸러냄
BL = gpd.read_file('zip://' + os.path.join(MAP, 'OA-22396_버스전용차로위치_20260213.zip').replace('\\', '/') + '!A058_L/A058_L.shp').to_crs(CRS)
BL['길이_m'] = BL.length.round(1)
buf = unary_union(BL.geometry.buffer(15))
inter = L.geometry.intersection(buf)
L['버스전용차로_겹침비율'] = (inter.length / L.length.replace(0, np.nan)).fillna(0).round(2)
cand = L[L['버스전용차로_겹침비율'] >= 0.5][['geometry']].copy()
cand['mid'] = cand.geometry.interpolate(0.5, normalized=True)
mj = gpd.sjoin_nearest(gpd.GeoDataFrame(cand.drop(columns='geometry'), geometry='mid', crs=CRS),
                       BL[['A058_KND_C', 'geometry']], max_distance=20, how='left', distance_col='_d')
mj = mj[~mj.index.duplicated()]
def bearing(g):
    c = np.asarray(g.coords if g.geom_type == 'LineString' else g.geoms[0].coords)
    return np.degrees(np.arctan2(c[-1][1] - c[0][1], c[-1][0] - c[0][0]))
def local_bearing(line, pt):
    d = line.project(pt); p0 = line.interpolate(max(d - 10, 0)); p1 = line.interpolate(min(d + 10, line.length))
    return np.degrees(np.arctan2(p1.y - p0.y, p1.x - p0.x))
ang = {}
for i, r in mj.iterrows():
    if pd.isna(r['index_right']):
        continue
    ln = BL.geometry.loc[r['index_right']]
    ln = ln if ln.geom_type == 'LineString' else max(ln.geoms, key=lambda g: g.length)
    dd = abs(bearing(L.geometry.loc[i]) - local_bearing(ln, r['mid'])) % 180
    ang[i] = min(dd, 180 - dd)
L['_각도차'] = pd.Series(ang)
L['_코드'] = mj['A058_KND_C']
ok = (L['버스전용차로_겹침비율'] >= 0.5) & (L['_각도차'] <= 30)
nm = L['ROAD_NAME'].fillna('')
def names_of(prefix):
    return set().union(*[{x for x in re.split(r'[·․,\s]+', str(v)) if x} for v in T.loc[T['유형'].str.startswith(prefix), '도로명']])
full, part = names_of('가로변(전일제)'), names_of('가로변(시간제)')
gita = nm.isin(['경부고속도로', '김포대로'])
L['버스전용차로'] = np.select([ok & gita, ok & (L['_코드'] == '017'), ok & (L['_코드'] == '005')],
                         ['기타(' + nm + ')', '중앙', '가로변'], default='')
L['버스전용_운영시간'] = np.select(
    [L['버스전용차로'] == '중앙', L['버스전용차로'] == '기타(경부고속도로)', L['버스전용차로'] == '기타(김포대로)',
     (L['버스전용차로'] == '가로변') & nm.isin(full) & ~nm.isin(part), (L['버스전용차로'] == '가로변') & nm.isin(part) & ~nm.isin(full),
     L['버스전용차로'] == '가로변'],
    ['24시간', '평일 07~21시(고속도로)', '07~10시, 17~21시(토, 공휴일 제외)', '07~21시(전일제, 토, 공휴일 제외)',
     '07~10시, 17~21시(시간제, 토, 공휴일 제외)', '낮 시간만(전일제 또는 시간제: 고시문 구간 확인)'], default='')
L['밤_버스전용'] = np.where(L['버스전용차로'] == '중앙', '예', np.where(L['버스전용차로'] != '', '아니오', ''))
L = L.drop(columns=['_각도차', '_코드'])

# 5) 저장 (경위도 WGS84)
keep = ['LINK_ID', 'F_NODE', 'T_NODE', 'ROAD_NAME', '도로등급', 'ROAD_RANK', 'ROAD_TYPE', 'ROAD_NO', 'LANES', '반대방향_차로수', '왕복차로수',
        '왕복6차로이상', 'MAX_SPD', 'CONNECT', 'MULTI_LINK', 'REST_VEH', 'LENGTH', '버스전용차로', '버스전용_운영시간', '밤_버스전용', '버스전용차로_겹침비율', 'UPDATEDATE', 'geometry']
Lout = L[keep].rename(columns={'LANES': '차로수(한방향)', 'MAX_SPD': '제한속도', 'LENGTH': '길이_m'}).to_crs('EPSG:4326')
gp = f'{OUT}/서울_도로망.gpkg'
Lout.to_file(gp, layer='링크_전체', driver='GPKG')
Lout[Lout['왕복6차로이상'] == True].to_file(gp, layer='링크_왕복6차로이상', driver='GPKG')
Lout[Lout['버스전용차로'] != ''].to_file(gp, layer='링크_버스전용차로', driver='GPKG')
N[['NODE_ID', 'NODE_TYPE', 'NODE_NAME', 'TURN_P', 'geometry']].to_crs('EPSG:4326').to_file(gp, layer='노드', driver='GPKG')
BL[['MGRNU', 'A058_KND_C', 'A058_KND2_', 'FRM_CDE', 'GU_CDE', '길이_m', 'geometry']].to_crs('EPSG:4326').to_file(gp, layer='버스전용차로_위치_OA22396', driver='GPKG')
T.to_csv(f'{OUT}/버스전용차로_구간_운영시간.csv', index=False, encoding='utf-8-sig')
km = lambda m: round(Lout.loc[m, '길이_m'].sum() / 1000, 1)
print('링크', len(Lout), '노드', len(N), '| 총연장 km', km(Lout.index == Lout.index))
print('왕복6차로이상 링크', int((Lout['왕복6차로이상'] == True).sum()), 'km(방향별 합)', km(Lout['왕복6차로이상'] == True))
print('버스전용차로 표시:', {k: (int((Lout['버스전용차로'] == k).sum()), km(Lout['버스전용차로'] == k)) for k in Lout['버스전용차로'].unique() if k})
print('운영시간:', {k: km(Lout['버스전용_운영시간'] == k) for k in Lout['버스전용_운영시간'].unique() if k})
print('도로등급:', Lout['도로등급'].value_counts().to_dict())
