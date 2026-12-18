# -*- coding: utf-8 -*-
"""딥러닝 고정 변수: 노드(노선 × 정류소 2,100개)별 고정 변수 표
정류소 좌표 기준 반경 안 개수 및 거리를 센다(좌표는 모두 WGS84 → 서울 중부 TM(EPSG:5186) 미터로 바꿔 계산).
  공급 및 연결: N노선 첫차 및 막차 예정, 계획 배차, 실측 밤 운행, 가장 가까운 지하철역 거리 및 막차, 반경 안 역 수,
     같은 정류소 노선 수(일반 노선 포함), 중앙차로 정류소, 일반 버스 막차(그 정류소에서 가장 늦은 막차), 주변 정류소 수
  장소 및 상권: 영업 중인 일반음식점, 주점류, 단란주점, 유흥주점 수(250, 500 및 1000m), 따릉이 대여소 수,
     상권 추정매출 2025(21~24시 및 00~06시, 500m 및 1km 안 상권 합), 소속 행정동 밤 매출
  안전 및 보행: 안전비상벨, CCTV(카메라 대수), 보안등 수(250 및 500m)
출력: static_nodes.parquet (노드 순서 = build_panel.py와 같음: 노선 이름순, routes.json 정류소 순서)
"""
import glob, io, json, os, re, zipfile
import numpy as np, pandas as pd, geopandas as gpd
from pyproj import Transformer
from scipy.spatial import cKDTree

U = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + os.sep   # 프로젝트 맨 위 폴더
RAW = U + '01_원천데이터/'
APP = U + '02_가공데이터/막차계산기/'
OUT = U + '02_가공데이터/딥러닝/패널/static_nodes.parquet'
to_tm = Transformer.from_crs('EPSG:4326', 'EPSG:5186', always_xy=True)


def rd(p, **kw):
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return pd.read_csv(p, encoding=enc, dtype=str, low_memory=False, **kw)
        except UnicodeDecodeError:
            continue
    raise ValueError(p)


def rdzip(zp, **kw):
    z = zipfile.ZipFile(zp)
    info = [i for i in z.infolist() if i.filename.lower().endswith('.csv')][0]
    raw = z.open(info).read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            return pd.read_csv(io.StringIO(txt), **kw)
        except UnicodeDecodeError:
            continue
    raise ValueError(zp)


def tm(lon, lat):
    x, y = to_tm.transform(np.asarray(lon, float), np.asarray(lat, float))
    return np.c_[x, y]


def tmin(s):
    """'23:30' 및 '27:12' → 21시부터 분(없으면 NaN)"""
    out = []
    for v in s:
        m = re.match(r'^(\d{1,2}):(\d{2})', str(v)) if isinstance(v, str) else None
        if not m:
            out.append(np.nan); continue
        h, mi = int(m.group(1)), int(m.group(2))
        if h < 12:
            h += 24
        out.append((h - 21) * 60 + mi)
    return np.array(out, float)


def counts(tree_pts, w, P, radii):
    if len(tree_pts) == 0:
        return {r: np.zeros(len(P)) for r in radii}
    t = cKDTree(tree_pts)
    res = {}
    for r in radii:
        idx = t.query_ball_point(P, r)
        res[r] = np.array([w[i].sum() if len(i) else 0.0 for i in idx]) if w is not None else np.array([len(i) for i in idx], float)
    return res


def main():
    R = json.load(open(U + '02_가공데이터/2단계_최적화/routes.json', encoding='utf-8'))
    rn = sorted(R)
    rows = []
    for ri, r in enumerate(rn):
        st = R[r]['stops']; N = len(st); T = R[r]['turn']
        for s in st:
            rows.append({'route': r, 'ri': ri, 'seq': int(s['seq']), 'stop': str(s['id']), 'x': s['x'], 'y': s['y'],
                         'pos': (int(s['seq']) - 1) / max(N - 1, 1), 'dirB': int(int(s['seq']) > T), 'nstops': N})
    D = pd.DataFrame(rows)
    P = tm(D['x'], D['y'])
    f = {}
    # 공급 및 연결: N 시각표 및 실측
    tt = rd(APP + 'N버스_정류소_시각표.csv')
    tt['key'] = tt['노선'] + '|' + tt['순번']
    D['key'] = D['route'] + '|' + D['seq'].astype(str)
    tt = tt.set_index('key')
    j = tt.reindex(D['key'])
    if j['정류소ID'].notna().mean() < 0.95:
        print('[주의] 시각표 붙임 비율', j['정류소ID'].notna().mean())
    f['n_first'] = tmin(j['첫차_보정'].fillna(j['첫차예정'])) if '첫차_보정' in j else tmin(j['첫차예정'])
    f['n_last'] = tmin(j['막차_보정'].fillna(j['막차예정'])) if '막차_보정' in j else tmin(j['막차예정'])
    for c, k in (('배차간격_계획(분)', 'n_headway_plan'), ('실측_밤평균운행', 'n_runs_obs'), ('실측_평균배차(분)', 'n_headway_obs'),
                 ('따릉이_300m', 'bike_300m_tt')):
        f[k] = pd.to_numeric(j[c], errors='coerce').to_numpy()
    D['dong'] = j['행정동'].fillna('').to_numpy()
    # 지하철역(역사마스터: 수도권 전체) 거리 및 반경 안 수, 막차(연계표)
    sm = rd(RAW + '마스터_TOPIS/OA-21232_역사마스터.csv')
    sm = sm[pd.to_numeric(sm['위도'], errors='coerce').between(37.2, 37.8) & pd.to_numeric(sm['경도'], errors='coerce').between(126.6, 127.4)]
    SP = tm(sm['경도'].astype(float), sm['위도'].astype(float))
    t = cKDTree(SP)
    d1, _ = t.query(P, k=1)
    f['subway_dist'] = d1
    for r in (500, 1000):
        f[f'subway_n{r}'] = np.array([len(x) for x in t.query_ball_point(P, r)], float)
    link = rd(APP + '지하철역_N버스_연계.csv')
    link = link[pd.to_numeric(link['경도'], errors='coerce').notna() & pd.to_numeric(link['위도'], errors='coerce').notna()].reset_index(drop=True)
    link['last_wd'] = tmin(link['평일막차(마지막출발)']); link['last_sat'] = tmin(link['토요일막차(마지막출발)'])
    LP = tm(link['경도'].astype(float), link['위도'].astype(float))
    tl = cKDTree(LP)
    dl, il = tl.query(P, k=1)
    f['subway_last_wd'] = np.where(dl < 1500, link['last_wd'].to_numpy()[il], np.nan)
    f['subway_last_sat'] = np.where(dl < 1500, link['last_sat'].to_numpy()[il], np.nan)
    # 정류소 마스터: 주변 정류소 수, 중앙차로
    stm = rd(RAW + '마스터_TOPIS/OA-21231_정류장마스터.csv')
    stm = stm[pd.to_numeric(stm['위도'], errors='coerce').notna()]
    BP = tm(stm['경도'].astype(float), stm['위도'].astype(float))
    for r, v in counts(BP, None, P, (300, 500)).items():
        f[f'busstops_{r}'] = v
    cen = set(stm.loc[stm['정류장_유형'].str.contains('중앙', na=False), '정류장_ID'])
    f['median_lane'] = D['stop'].isin(cen).astype(float).to_numpy()
    # 같은 정류소 노선 수 및 일반 버스 막차
    fl = rd(RAW + '노선정류소/일반노선_첫막차/20261203_평일/정류소별_첫막차.csv')
    fl = fl[~fl['route_nm'].str.startswith('N', na=False)]
    lt = pd.to_datetime(fl['lastTm'].str[:12], format='%Y%m%d%H%M', errors='coerce')
    base = pd.Timestamp('2026-12-03 21:00')
    fl['last_min'] = (lt - base).dt.total_seconds() / 60
    fl.loc[fl['last_min'] < -600, 'last_min'] = np.nan
    g = fl.groupby('stId').agg(nroutes=('route_id', 'nunique'), last_max=('last_min', 'max'),
                               n_after24=('last_min', lambda s: (s > 180).sum()))
    gj = g.reindex(D['stop'])
    f['routes_at_stop'] = gj['nroutes'].fillna(0).to_numpy()
    f['regular_last_max'] = gj['last_max'].to_numpy()
    f['regular_n_after24'] = gj['n_after24'].fillna(0).to_numpy()
    # 장소 및 상권: 인허가(영업 중): 좌표정보는 중부원점 TM(EPSG:5174 및 Bessel) → 5186
    t5174 = Transformer.from_crs('EPSG:5174', 'EPSG:5186', always_xy=True)
    for nm, key in (('일반음식점', 'food'), ('단란주점영업', 'danran'), ('유흥주점영업', 'yuheung')):
        df = rd(RAW + f'인허가_야간영업/LOCALDATA_{nm}_서울_20261128.csv')
        df = df[df['영업상태명'].str.contains('영업', na=False)]
        xx = pd.to_numeric(df['좌표정보(X)'], errors='coerce'); yy = pd.to_numeric(df['좌표정보(Y)'], errors='coerce')
        ok = xx.notna() & yy.notna()
        X, Y = t5174.transform(xx[ok].to_numpy(), yy[ok].to_numpy())
        pts = np.c_[X, Y]
        print(f'{nm}: 영업 중 {len(df):,}, 좌표 {ok.sum():,}, TM 범위 x {np.percentile(X, 1):.0f}~{np.percentile(X, 99):.0f}, y {np.percentile(Y, 1):.0f}~{np.percentile(Y, 99):.0f} (정류소 x {P[:, 0].min():.0f}~{P[:, 0].max():.0f}, y {P[:, 1].min():.0f}~{P[:, 1].max():.0f})')
        for r, v in counts(pts, None, P, (250, 500, 1000)).items():
            f[f'{key}_{r}'] = v
        if key == 'food':
            bar = df[ok]['업태구분명'].fillna('').str.contains('호프|통닭|감성주점|소주|정종|라이브카페|기타 휴게', regex=True).to_numpy()
            for r, v in counts(pts[bar], None, P, (250, 500, 1000)).items():
                f[f'bar_{r}'] = v
    # 따릉이
    bk = rd(RAW + '따릉이/OA-13252_공공자전거_대여소정보_26.6월기준_변환.csv')
    bk = bk[pd.to_numeric(bk['위도'], errors='coerce').notna()]
    for r, v in counts(tm(bk['경도'].astype(float), bk['위도'].astype(float)), None, P, (300, 500)).items():
        f[f'bike_{r}'] = v
    # 안전 및 보행
    bell = rd(RAW + '안전_야간/LOCALDATA_안전비상벨위치정보_서울_20261128.csv')
    bell = bell[pd.to_numeric(bell['WGS84위도'], errors='coerce').notna()]
    for r, v in counts(tm(bell['WGS84경도'].astype(float), bell['WGS84위도'].astype(float)), None, P, (250, 500)).items():
        f[f'bell_{r}'] = v
    cc = rd(RAW + '안전_야간/data.go.kr-15013094_CCTV정보_서울_20261128.csv')
    cc = cc[pd.to_numeric(cc['WGS84위도'], errors='coerce').notna()]
    cw = pd.to_numeric(cc['카메라대수'], errors='coerce').fillna(1).to_numpy()
    for r, v in counts(tm(cc['WGS84경도'].astype(float), cc['WGS84위도'].astype(float)), cw, P, (250, 500)).items():
        f[f'cctv_{r}'] = v
    lights = []
    for p in glob.glob(RAW + '안전_야간/보안등_자치구별/*.csv'):
        df = rd(p)
        la = pd.to_numeric(df.get('위도'), errors='coerce'); lo = pd.to_numeric(df.get('경도'), errors='coerce')
        n = pd.to_numeric(df.get('설치개수'), errors='coerce').fillna(1)
        ok = la.between(37.3, 37.8) & lo.between(126.7, 127.3)
        if ok.any():
            lights.append(np.c_[tm(lo[ok], la[ok]), n[ok].to_numpy()])
    L = np.vstack(lights)
    for r, v in counts(L[:, :2], L[:, 2], P, (250, 500)).items():
        f[f'light_{r}'] = v
    print(f'보안등 좌표 있는 줄 {len(L):,} (자치구 일부는 좌표 없음 → 0으로 셈)')
    # 상권 추정매출(2025 분기 평균): 상권 중심 500m 및 1km 안 합
    zp = RAW + '상권/OA-15560_상권분석_영역상권.zip'
    z = zipfile.ZipFile(zp)
    shp = [i.filename for i in z.infolist() if i.filename.lower().endswith('.shp')][0]
    gdf = gpd.read_file(f'zip://{zp}!{shp}', encoding='cp949')
    if gdf.crs is None:
        gdf = gdf.set_crs('EPSG:5181')
    gdf = gdf.to_crs('EPSG:5186')
    code_col = [c for c in gdf.columns if 'CD' in c.upper() and 'TRDAR' in c.upper()] or [c for c in gdf.columns if '코드' in c]
    code_col = code_col[0]
    cent = gdf.geometry.centroid
    cxy = np.c_[cent.x, cent.y]
    sales = rdzip(RAW + '상권/OA-15572_추정매출_상권_2025.zip', dtype={'상권_코드': str})
    sq = sales.groupby(['상권_코드', '기준_년분기_코드'])[['시간대_21~24_매출_금액', '시간대_00~06_매출_금액', '당월_매출_금액']].sum()
    sq = sq.groupby(level=0).mean()
    sg = sq.reindex(gdf[code_col].astype(str)).fillna(0).to_numpy()
    print(f'영역상권 {len(gdf)}개, 매출 붙은 상권 {(sg[:, 2] > 0).sum()}')
    tt_ = cKDTree(cxy)
    for r in (500, 1000):
        idx = tt_.query_ball_point(P, r)
        for k, nm in enumerate(('sales_2124', 'sales_0006', 'sales_month')):
            f[f'{nm}_{r}'] = np.array([sg[i, k].sum() if len(i) else 0 for i in idx]) / 1e8
    # 행정동(경계 geojson 점 안 다각형) + 행정동 밤 매출
    adm = gpd.read_file(RAW + '경계/admdongkor_HangJeongDong_ver20261001.geojson').to_crs('EPSG:5186')
    pts = gpd.GeoDataFrame(D[['stop']], geometry=gpd.points_from_xy(P[:, 0], P[:, 1]), crs='EPSG:5186')
    jn = gpd.sjoin(pts, adm, how='left', predicate='within')
    jn = jn[~jn.index.duplicated()]
    adm_code_col = 'adm_cd2' if 'adm_cd2' in jn else [c for c in adm.columns if 'adm_cd' in c][0]
    D['adm_cd'] = jn[adm_code_col].astype(str).str[:8].to_numpy()
    D['adm_nm'] = jn['adm_nm'].astype(str).to_numpy() if 'adm_nm' in jn else ''
    ds = rdzip(RAW + '상권/OA-22175_추정매출_행정동_2025.zip', dtype={'행정동_코드': str})
    dq = ds.groupby(['행정동_코드', '기준_년분기_코드'])[['시간대_21~24_매출_금액', '시간대_00~06_매출_금액']].sum().groupby(level=0).mean()
    dj = dq.reindex(D['adm_cd'])
    f['dong_sales_2124'] = dj['시간대_21~24_매출_금액'].fillna(0).to_numpy() / 1e8
    f['dong_sales_0006'] = dj['시간대_00~06_매출_금액'].fillna(0).to_numpy() / 1e8
    print(f'행정동 붙음 {(D["adm_cd"] != "nan").mean():.3f}, 행정동 매출 붙음 {dj.iloc[:, 0].notna().mean():.3f}')
    F = pd.DataFrame(f)
    out = pd.concat([D.drop(columns=['key']).reset_index(drop=True), F], axis=1)
    out.to_parquet(OUT, index=False)
    print(f'저장 {OUT}: {out.shape}, 빈 값 비율 상위:', out.isna().mean().sort_values(ascending=False).head(8).round(3).to_dict())
    print(out.describe().T[['mean', 'min', 'max']].round(2).to_string())


if __name__ == '__main__':
    main()
