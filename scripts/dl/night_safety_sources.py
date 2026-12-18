# -*- coding: utf-8 -*-
"""밤 안전 및 야간 활동 자료 읽기 모듈

무엇을: 안전 및 야간 자료를 읽어, 모두 같은 꼴(WGS84 경위도 점 + 가중치 + meta)로 돌려준다.
  scripts/dl/static_nodes_v2.py(노드 고정 변수 및 정류소 밤 안전 점수)가 쓴다.
  좌표는 모두 WGS84로 바꾼 뒤, 서울 상자(경도 126.7~127.3, 위도 37.4~37.75: build_walk_safe_cb.py와 같음) 밖의 점은
  버리고 그 수를 meta에 적는다. 자료마다 읽은 줄, 남긴 줄, 버린 까닭 및 구별 개수(서울 25개 구)를 meta로 같이 돌려준다.

입력(01_원천데이터 아래 이 파일들만 연다. 원천 파일은 고치지 않는다)
  안전_야간/data.go.kr-15013094_CCTV정보_서울_20261128.csv (cp949): build_walk_safe_cb.py와 같은 거르기, 카메라대수 가중
  안전_야간/LOCALDATA_안전비상벨위치정보_서울_20261128.csv (cp949): build_walk_safe_cb.py와 같은 거르기
  안전_야간/보안등_표준데이터/보안등표준_서울_20261209.csv: 전국보안등정보표준데이터 서울(installationCo = 설치개수 가중)
  안전_야간/보안등_공통POI/공통POI_보안등_서울_20261209.csv: 좌표 EPSG:3857
  안전_야간/가로등/OA-22205_서울시 가로등 위치 정보_20261118.csv (cp949)
  안전_야간/OA-23001_서울특별시 스마트폴 설치현황(2025.12).xlsx: 위도 및 경도 있는 줄만, 수량 가중
  안전_야간/OA-21696_안심귀갓길안전시설물_SHP_20230703.zip: 점 shp + dbf(EUC-KR), safe_return.py load_anshim과 같은 읽기
  안전_야간/OA-21697_안심귀갓길 서비스 통합데이터_SHP.zip: 점 shp(선 자료가 아님). 지킴이집 좌표 검증에만 씀
  안전_야간/안심지킴이집/OA-15178_서울특별시 안심지킴이집 정보_201910.xlsx: 주소만 있음 → 휴게음식점 인허가 주소 및 이름으로 좌표를 찾음
  안전_야간/안심지킴이집/OA-22566_서울특별시_동대문구_안심지킴이집_20260210.csv: 위도 및 경도 있음
  안전_야간/TAAS_사고다발/보행자, 보행노인 및 음주 사고다발 csv, 사고위험지역_서울_2017_2025.csv(좌표 EPSG:5179)
  안전_야간/CCTV_구별/OA-21097_*.xlsx: 구별 범죄예방 및 수사용 CCTV 대수(4개 시점)
  안전_야간/경찰_지구대파출소/*좌표*.csv: 가장 새 파일. 없으면 지구대 값은 빈 값(NaN)으로 둠
  안전_야간/범죄주의구간/범죄주의구간_N버스정류소_*.csv: 있으면 읽음(정류소별 등급 1~10). 없으면 None
  인허가_야간영업/LOCALDATA_휴게음식점_서울_20261209.csv: 좌표는 EPSG:5174(Bessel 중부원점, 10.405초 보정; 아래 crs_check로 확인)
  택시/OA-22228_택시승차대 목록_<날짜>.xlsx: 가장 새 파일
  경계/admdongkor_HangJeongDong_ver20261001.geojson: 서울 25개 구 경계(구별 넓이, 점이 속한 구)
출력: 없음(함수만). 직접 돌리면 자료별 요약을 찍는다(1분 안쪽, 한 프로세스):
  python scripts/dl/night_safety_sources.py   (필요: numpy, pandas, openpyxl, shapely, pyproj 및 scipy)
"""
import glob
import json
import os
import re
import struct
import zipfile

import numpy as np
import openpyxl
import pandas as pd
import shapely
from pyproj import Transformer
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, minimum_spanning_tree
from scipy.spatial import cKDTree
from shapely import wkt as shp_wkt
from shapely.geometry import shape

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
RAW = os.path.join(BASE, '01_원천데이터')
SAFE = os.path.join(RAW, '안전_야간')
GEO = os.path.join(RAW, '경계', 'admdongkor_HangJeongDong_ver20261001.geojson')

BBOX = (126.7, 127.3, 37.4, 37.75)          # 서울 상자(열린 구간): scripts/taxi/build_walk_safe_cb.py safe_points와 같음
TO_TM = Transformer.from_crs('EPSG:4326', 'EPSG:5186', always_xy=True)
TO_WGS = {c: Transformer.from_crs(c, 'EPSG:4326', always_xy=True) for c in ('EPSG:3857', 'EPSG:5174', 'EPSG:2097', 'EPSG:5179')}
CCTV_PURPOSE = {'생활방범', '어린이보호', '다목적', '차량방범'}    # build_walk_safe_cb.py와 같음
BELL_EXCLUDE = {'화장실', '건물', '주차장'}                        # build_walk_safe_cb.py와 같음
DENSE_KM2 = 100.0      # 보안등 자료가 '촘촘한' 구: 서울 경계 안 점이 ㎢당 100개 이상(자연 경계: 아래 light_dense 설명)
TAAS_MERGE_M = 30.0    # TAAS 다발지: 조회 연도가 달라도 중심이 30m 안이면 한 곳으로 묶음
ROUTE_GAP_M = 300.0    # 안심귀갓길 뼈대: 같은 길의 시설물 점을 최소 신장 트리로 잇되 300m 넘는 연결은 끊음
TAAS_FILES = {'ped': ('보행자사고다발_서울_2019_2025.csv', '보행자 사고다발지'),
              'old': ('보행노인사고다발_서울_2012_2025.csv', '보행노인 사고다발지'),
              'drunk': ('음주사고다발_서울_2019_2025.csv', '음주운전 사고다발지'),
              'risk': ('사고위험지역_서울_2017_2025.csv', '사고위험지역(모든 교통사고)')}
CRIME_LAYERS = {'전체': 'all', '폭력': 'violence', '절도': 'theft', '성폭력': 'sexual', '강도': 'robbery'}


def rel(p):
    return os.path.relpath(p, BASE).replace('\\', '/')


def num(s):
    s = pd.Series(s)
    if s.dtype == object or pd.api.types.is_string_dtype(s):
        s = s.astype('string').str.strip()
    return pd.to_numeric(s, errors='coerce')


def read_csv_any(p):
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return pd.read_csv(p, encoding=enc, dtype=str, low_memory=False), enc
        except UnicodeDecodeError:
            continue
    return pd.read_csv(p, encoding='cp949', encoding_errors='replace', dtype=str, low_memory=False), 'cp949(replace)'


def tm(lon, lat):
    x, y = TO_TM.transform(np.asarray(lon, float), np.asarray(lat, float))
    return np.c_[x, y]


def in_bbox(lon, lat):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    return (lon > BBOX[0]) & (lon < BBOX[1]) & (lat > BBOX[2]) & (lat < BBOX[3])


# 서울 구 경계
_GU = None


def gu_table():
    """서울 25개 구: names(가나다순), polys(EPSG:5186, prepared), km2"""
    global _GU
    if _GU is None:
        g = json.load(open(GEO, encoding='utf-8'))
        parts = {}
        for f in g['features']:
            p = f['properties']
            if str(p.get('sido')) == '11':
                parts.setdefault(p['sggnm'], []).append(shape(f['geometry']))

        def f_tm(a):
            x, y = TO_TM.transform(a[:, 0], a[:, 1])
            return np.c_[x, y]

        names = sorted(parts)
        polys = np.array([shapely.make_valid(shapely.union_all(shapely.transform(np.array(parts[n], dtype=object), f_tm)))
                          for n in names], dtype=object)
        for p in polys:
            shapely.prepare(p)
        if len(names) != 25:
            raise ValueError(f'서울 구 수가 25가 아님: {len(names)}')
        _GU = dict(names=names, polys=polys, km2=np.array([shapely.area(p) / 1e6 for p in polys]),
                   ndong=sum(len(v) for v in parts.values()))
    return _GU


def gu_index(lon, lat):
    """점마다 서울 구 번호(gu_table 순서), 서울 밖 = -1"""
    G = gu_table()
    xy = tm(lon, lat)
    out = np.full(len(xy), -1)
    for j, poly in enumerate(G['polys']):
        x0, y0, x1, y1 = shapely.bounds(poly)
        cand = np.where((out < 0) & (xy[:, 0] >= x0) & (xy[:, 0] <= x1) & (xy[:, 1] >= y0) & (xy[:, 1] <= y1))[0]
        if len(cand):
            out[cand[shapely.contains_xy(poly, xy[cand, 0], xy[cand, 1])]] = j
    return out


def make_layer(key, name, files, lon, lat, w=None, rows_read=None, date='', notes=None, extra=None):
    """점 자료 하나: 좌표 없는 줄 및 서울 상자 밖 점을 버리고 구별 개수를 센다."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    w = np.ones(len(lon)) if w is None else np.asarray(w, float)
    has = np.isfinite(lon) & np.isfinite(lat)
    ok = has & in_bbox(np.where(has, lon, 0), np.where(has, lat, 0))
    L = dict(key=key, name=name, lon=lon[ok], lat=lat[ok], w=w[ok])
    G = gu_table()
    gi = gu_index(L['lon'], L['lat'])
    cnt = np.bincount(gi[gi >= 0], minlength=len(G['names']))
    L['gu'] = gi
    L['meta'] = dict(
        name=name, files=[rel(f) for f in files], date=date,
        rows_read=int(len(lon) if rows_read is None else rows_read), rows_after_filter=int(len(lon)),
        dropped_no_xy=int((~has).sum()), dropped_outside_bbox=int((has & ~ok).sum()), kept=int(ok.sum()),
        weight_sum=round(float(L['w'].sum()), 1), kept_outside_seoul_polygon=int((gi < 0).sum()),
        gu_covered=int((cnt > 0).sum()), gu_counts={n: int(c) for n, c in zip(G['names'], cnt)},
        gu_per_km2={n: round(float(c / a), 1) for n, c, a in zip(G['names'], cnt, G['km2'])},
        notes=list(notes or []))
    if extra:
        L['meta'].update(extra)
    return L


def dense_gu(layer, thr=DENSE_KM2):
    """서울 경계 안 점(가중치 아님)이 ㎢당 thr개 이상인 구 이름 집합"""
    return {g for g, v in layer['meta']['gu_per_km2'].items() if v >= thr}


# CCTV 및 비상벨(build_walk_safe_cb.py와 같은 거르기)
def load_cctv():
    p = os.path.join(SAFE, 'data.go.kr-15013094_CCTV정보_서울_20261128.csv')
    d = pd.read_csv(p, encoding='cp949', encoding_errors='replace', dtype=str, low_memory=False)
    keep = d['설치목적구분'].fillna('').str.strip().isin(CCTV_PURPOSE).to_numpy()
    cam = num(d['카메라대수']).fillna(1).to_numpy()
    return make_layer('cctv', 'CCTV(방범 목적, 카메라 대수)', [p], num(d['WGS84경도'])[keep], num(d['WGS84위도'])[keep], cam[keep],
                      rows_read=len(d), date='2026-11-28',
                      notes=[f'설치목적구분 = {", ".join(sorted(CCTV_PURPOSE))}만(build_walk_safe_cb.py와 같음). 가중치 = 카메라대수(빈 값 1)'])


def load_bell():
    p = os.path.join(SAFE, 'LOCALDATA_안전비상벨위치정보_서울_20261128.csv')
    d = pd.read_csv(p, encoding='cp949', encoding_errors='replace', dtype=str, low_memory=False)
    keep = (~d['설치장소유형'].fillna('').str.strip().isin(BELL_EXCLUDE)).to_numpy()
    return make_layer('bell', '안전비상벨', [p], num(d['WGS84경도'])[keep], num(d['WGS84위도'])[keep], rows_read=len(d),
                      date='2026-11-28', notes=[f'설치장소유형 ≠ {", ".join(sorted(BELL_EXCLUDE))}(build_walk_safe_cb.py와 같음)'])


# 보안등, 가로등 및 스마트폴
def load_light_std():
    """전국보안등정보표준데이터 서울(설치개수 합). 좌표 보충판(보안등표준_서울_좌표보충_*.csv: 강남 및 마포 지번 주소를
    juso로 좌표, 열 x, y, 좌표출처)이 있으면 그 파일을 읽어 원래 좌표가 없는 줄만 x 및 y로 채움. 동대문구(표준데이터에 없음)는
    data.go.kr 15012186 동대문구 보안등정보(datagokr15012186_동대문구_보안등정보_*.csv, 위도, 경도 및 설치개수)를 더함."""
    base = os.path.join(SAFE, '보안등_표준데이터')
    p = os.path.join(base, '보안등표준_서울_20261209.csv')
    sup = sorted(glob.glob(os.path.join(base, '보안등표준_서울_좌표보충_*.csv')), key=os.path.getmtime)
    src = sup[-1] if sup else p
    d, _ = read_csv_any(src)
    lon, lat = num(d['longitude']), num(d['latitude'])
    notes = []
    if sup:
        cx, cy = num(d['x']), num(d['y'])
        fill = (lon.isna() | lat.isna()) & cx.notna() & cy.notna()
        lon, lat = lon.where(~fill, cx), lat.where(~fill, cy)
        notes.append(f'좌표 보충판 {os.path.basename(src)}: 원래 좌표가 없던 {int(fill.sum()):,}줄에 x, y(주소 → 좌표, 건물 출입구 근사)를 씀')
    n = num(d['installationCo']).fillna(1)
    nocoord = d.loc[lat.isna() | lon.isna(), 'insttNm'].value_counts().to_dict()
    ref = d.groupby('insttNm')['referenceDate'].max().to_dict()
    files, rows = [src], len(d)
    ddm = sorted(glob.glob(os.path.join(base, 'datagokr15012186_동대문구_보안등정보_*.csv')), key=os.path.getmtime)
    if ddm:
        e, _ = read_csv_any(ddm[-1])
        lon = pd.concat([lon, num(e['경도'])], ignore_index=True)
        lat = pd.concat([lat, num(e['위도'])], ignore_index=True)
        n = pd.concat([n, num(e['설치개수']).fillna(1)], ignore_index=True)
        files.append(ddm[-1]); rows += len(e)
        notes.append(f'동대문구: {os.path.basename(ddm[-1])} {len(e):,}줄(위도, 경도, 설치개수, 기준일 {e["데이터기준일자"].max()})')
    else:
        notes.append('동대문구는 이 자료에 없음')
    return make_layer('light_std', '보안등(전국보안등정보표준데이터 + 동대문구 보안등정보, 설치개수 합)', files, lon, lat, n, rows_read=rows, date='2026-12-09 받음',
                      notes=['좌표 없는 줄(기관별): ' + ', '.join(f'{k} {v:,}' for k, v in nocoord.items()),
                             '기관별 데이터기준일자(가장 늦은 날): ' + ', '.join(f'{k.replace("서울특별시 ", "")} {v}' for k, v in sorted(ref.items()))] + notes)


def load_light_poi():
    p = os.path.join(SAFE, '보안등_공통POI', '공통POI_보안등_서울_20261209.csv')
    d, _ = read_csv_any(p)
    x, y = num(d['XMAP_CRTS']).to_numpy(), num(d['YMAP_CRTS']).to_numpy()
    lon, lat = TO_WGS['EPSG:3857'].transform(x, y)
    not11 = int((d['STDG_CTPV_CD'].astype('string').str.strip() != '11').sum())
    return make_layer('light_poi', '보안등, 방범등(공통POI, 점 수)', [p], lon, lat, rows_read=len(d), date='2026-12-09 받음',
                      notes=[f'좌표 EPSG:3857(XMAP_CRTS, YMAP_CRTS) → WGS84. 시도 코드가 11이 아닌 줄 {not11}개(대부분 서울 상자 밖이라 버려짐)',
                             '같은 자리에 겹친 점도 따로 셈(SN이 모두 다름)'])


def load_streetlight():
    p = os.path.join(SAFE, '가로등', 'OA-22205_서울시 가로등 위치 정보_20261118.csv')
    d, _ = read_csv_any(p)
    return make_layer('streetlight', '가로등(서울시 OA-22205)', [p], num(d['경도']), num(d['위도']), rows_read=len(d), date='2026-11-18',
                      notes=['관리번호가 올림픽대로, 강변북로, 내부순환로, 교량, 지하차도 등 서울시 관리 도로 위주: 골목 밝기 자료가 아님'])


def _xlsx_rows(p, sheet=0):
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    ws = wb.worksheets[sheet] if isinstance(sheet, int) else wb[sheet]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


def _cell(v):
    return '' if v is None else str(v).strip()


def load_smartpole():
    p = os.path.join(SAFE, 'OA-23001_서울특별시 스마트폴 설치현황(2025.12).xlsx')
    rows = _xlsx_rows(p, 0)
    hi = next(i for i, r in enumerate(rows) if '위도' in [_cell(v) for v in r] and '경도' in [_cell(v) for v in r])
    h = [_cell(v) for v in rows[hi]]
    col = {nm: h.index(nm) for nm in ('기관명', '위도', '경도', '수량') if nm in h}
    body = [r for r in rows[hi + 1:] if any(_cell(v) for v in r)]
    d = pd.DataFrame({nm: [r[j] if j < len(r) else None for r in body] for nm, j in col.items()})
    lon, lat = num(d['경도']), num(d['위도'])
    n = num(d['수량']).fillna(1) if '수량' in d else None
    noxy = d.loc[lon.isna() | lat.isna(), '기관명'].astype('string').value_counts().to_dict()
    return make_layer('smartpole', '스마트폴(수량 합)', [p], lon, lat, n, rows_read=len(d), date='2025-12',
                      notes=['위도나 경도가 빈 줄은 버림(기관별): ' + ', '.join(f'{k} {v}' for k, v in noxy.items())])


# 안심귀갓길(점 shp)
def read_point_shp(zpath):
    """zip 안의 점 shp + dbf(EUC-KR)를 순수 파이썬으로 읽는다(safe_return.py load_anshim과 같은 방법)."""
    z = zipfile.ZipFile(zpath)
    nm = {i.filename.lower().rsplit('.', 1)[-1]: i for i in z.infolist()}
    prj = z.read(nm['prj']).decode('ascii', 'replace') if 'prj' in nm else ''
    if 'WGS_1984' not in prj:
        raise ValueError(f'좌표계가 WGS84가 아님: {zpath}')
    b = z.read(nm['shp'])
    if struct.unpack('>i', b[:4])[0] != 9994 or struct.unpack('<i', b[32:36])[0] != 1:
        raise ValueError(f'점(Point) shp가 아님: {zpath}')
    xs, ys, pos = [], [], 100
    while pos + 8 <= len(b):
        clen = struct.unpack('>i', b[pos + 4:pos + 8])[0]
        pos += 8
        if struct.unpack('<i', b[pos:pos + 4])[0] == 1:
            x, y = struct.unpack('<dd', b[pos + 4:pos + 20])
        else:
            x = y = np.nan
        xs.append(x)
        ys.append(y)
        pos += clen * 2
    db = z.read(nm['dbf'])
    n = struct.unpack('<I', db[4:8])[0]
    hl, rl = struct.unpack('<HH', db[8:12])
    fields, p = [], 32
    while db[p] != 0x0D:
        fields.append((db[p:p + 11].split(b'\0')[0].decode('cp949'), db[p + 16]))
        p += 32
    rows = []
    for k in range(n):
        r = db[hl + k * rl: hl + (k + 1) * rl]
        off, row = 1, {'_deleted': r[:1] == b'*'}
        for f, ln in fields:
            row[f] = r[off:off + ln].decode('cp949', 'replace').strip()
            off += ln
        rows.append(row)
    df = pd.DataFrame(rows)
    if len(df) != len(xs):
        raise ValueError(f'shp {len(xs)}개 ≠ dbf {len(df)}개: {zpath}')
    df['lon'], df['lat'] = xs, ys
    return df[~df['_deleted']].reset_index(drop=True), len(df)


def load_anshim_fac():
    p = os.path.join(SAFE, 'OA-21696_안심귀갓길안전시설물_SHP_20230703.zip')
    df, n0 = read_point_shp(p)
    L = make_layer('anshim_fac', '안심귀갓길 안전시설물(점 수)', [p], df['lon'], df['lat'], rows_read=n0, date='2022 조사, 2023-07-03 공개',
                   notes=['시설코드별 점 수(코드 이름은 코드유형 xlsx에 있음: 여기서는 열지 않음): '
                          + ', '.join(f'{k} {v:,}' for k, v in df['시설코드'].value_counts().sort_index().items()),
                          f'안심귀갓길 {df["안심귀갓길"].nunique()}곳'])
    keep = np.isfinite(df['lon'].to_numpy()) & in_bbox(df['lon'].fillna(0), df['lat'].fillna(0))
    L['route'] = df.loc[keep, '안심귀갓길'].to_numpy()
    return L


def anshim_route_geoms(fac):
    """안심귀갓길 선 자료가 없어(OA-21697도 점 자료) 시설물 점으로 길 뼈대를 만든다.
    같은 안심귀갓길(ID)의 점들(같은 자리는 하나로)을 최소 신장 트리로 잇고 ROUTE_GAP_M보다 긴 연결은 끊는다.
    선분 및 외톨이 점을 EPSG:5186 도형 배열로 돌려준다."""
    xy = tm(fac['lon'], fac['lat'])
    geoms, nseg, npt = [], 0, 0
    for rid in pd.unique(fac['route']):
        P = np.unique(np.round(xy[fac['route'] == rid], 1), axis=0)
        used = np.zeros(len(P), bool)
        if len(P) > 1:
            D = np.hypot(P[:, None, 0] - P[None, :, 0], P[:, None, 1] - P[None, :, 1])
            T = minimum_spanning_tree(D).tocoo()
            for i, j, w in zip(T.row, T.col, T.data):
                if w <= ROUTE_GAP_M:
                    geoms.append(shapely.linestrings([P[i], P[j]]))
                    used[i] = used[j] = True
                    nseg += 1
        for k in np.where(~used)[0]:
            geoms.append(shapely.points(P[k]))
            npt += 1
    return np.array(geoms, dtype=object), dict(routes=int(len(pd.unique(fac['route']))), segments=nseg, lone_points=npt)


def load_anshim_svc():
    p = os.path.join(SAFE, 'OA-21697_안심귀갓길 서비스 통합데이터_SHP.zip')
    df, n0 = read_point_shp(p)
    return df, n0, p


# 휴게음식점 인허가(편의점 포함)
def load_rest():
    p = os.path.join(RAW, '인허가_야간영업', 'LOCALDATA_휴게음식점_서울_20261209.csv')
    d, _ = read_csv_any(p)
    for c in ('TRDSTATEGBN', 'TRDSTATENM', 'UPTAENM', 'BPLCNM', 'SITEWHLADDR', 'RDNWHLADDR'):
        d[c] = d[c].astype('string').str.strip()
    X, Y = num(d['X']).to_numpy(), num(d['Y']).to_numpy()
    ok = np.isfinite(X) & np.isfinite(Y)
    lon, lat = np.full(len(d), np.nan), np.full(len(d), np.nan)
    lon[ok], lat[ok] = TO_WGS['EPSG:5174'].transform(X[ok], Y[ok])
    d['lon'], d['lat'], d['X_'], d['Y_'] = lon, lat, X, Y
    op = (d['TRDSTATEGBN'] == '01').fillna(False).to_numpy()
    cv = op & (d['UPTAENM'] == '편의점').fillna(False).to_numpy()
    note = (f'영업상태 TRDSTATEGBN = 01(영업/정상)만. 좌표(X, Y)는 EPSG:5174 → WGS84. '
            f'전체 {len(d):,}줄, 영업 중 {op.sum():,}, 그중 편의점 {cv.sum():,}')
    rest = make_layer('rest', '영업 중 휴게음식점(전체 업태)', [p], lon[op], lat[op], rows_read=len(d), date='2026-12-09 받음', notes=[note])
    cvs = make_layer('cvs', '영업 중 편의점(휴게음식점 업태 = 편의점)', [p], lon[cv], lat[cv], rows_read=len(d), date='2026-12-09 받음',
                     notes=[note])
    return rest, cvs, d


# 주소, 이름 맞추기(지킴이집 좌표 찾기, 좌표계 확인 및 지구대 확인)
_ROAD = re.compile(r'([가-힣A-Za-z0-9]+(?:로|길))\s*(\d+)(?:-(\d+))?(?![\d가-힣])')
_JIBUN = re.compile(r'([가-힣]+\d*가|[가-힣]+?\d*동)\s*(산\s*)?(\d+)(?:-(\d+))?(?!\d)')
_BRANDS = ('씨유', 'cu', '지에스25', 'gs25', '세븐일레븐', '7eleven', '세븐', '미니스톱', 'ministop', '이마트24', 'emart24',
           '바이더웨이', '위드미', '홈플러스365', '365플러스', '스토리웨이', '씨스페이스', 'cspace')


def addr_norm(a):
    a = re.sub(r'\([^)]*\)', ' ', str(a))
    a = a.replace('번지', ' ')
    a = re.sub(r'지하\s*', ' ', a)
    a = re.sub(r'(\d)호(?![가-힣])', r'\1', a)
    a = re.sub(r'\s+', ' ', a)
    a = re.sub(r'(로|길)\s+(\d+[가-힣]?(?:번?길))', r'\1\2', a)   # '월드컵로 36길' → '월드컵로36길'
    return a.strip()


def find_gu(a, default=None):
    names = set(gu_table()['names'])
    for t in re.split(r'[\s,]+', str(a)):
        if t in names:
            return t
    return default


def road_key(a, gu=None):
    if not isinstance(a, str) or not a.strip():
        return None
    a = addr_norm(a)
    m = _ROAD.search(a)
    return None if m is None else ('R', find_gu(a, gu), m.group(1), m.group(2), m.group(3) or '0')


def jibun_key(a, gu=None):
    if not isinstance(a, str) or not a.strip():
        return None
    a = addr_norm(a)
    m = _JIBUN.search(a)
    if m is None:
        return None
    dong = re.sub(r'^(\D+?)\d+동$', r'\1동', m.group(1))       # 행정동 꼴(상봉2동) → 법정동(상봉동)
    return ('J', find_gu(a, gu), dong, ('산' if m.group(2) else '') + m.group(3), m.group(4) or '0')


def name_norm(s):
    s = re.sub(r'\([^)]*\)', '', str(s).lower())
    s = re.sub(r'[\s\-_.·,&/\'"]+', '', s)
    for b in _BRANDS:
        s = s.replace(b, '')
    return re.sub(r'점$', '', s)


def _addr_index(d):
    """휴게음식점 인허가 줄 번호를 도로명 및 지번 열쇠로 찾는 표"""
    idx = {}
    for col, kf in (('RDNWHLADDR', road_key), ('SITEWHLADDR', jibun_key)):
        for i, a in zip(d.index, d[col].to_numpy()):
            k = kf(a) if isinstance(a, str) else None
            if k is not None and k[1] is not None:
                idx.setdefault(k, []).append(i)
    return idx


def _pick(d, ids):
    """같은 주소 후보: 편의점을 먼저, 좌표 가운데값"""
    c = d.loc[ids]
    c = c[np.isfinite(c['lon'])]
    if c.empty:
        return None
    cv = c[c['UPTAENM'] == '편의점']
    c = cv if len(cv) else c
    return float(np.median(c['lon'])), float(np.median(c['lat']))


def crs_check(d, refs):
    """휴게음식점 X 및 Y를 EPSG:5174 / 2097로 바꿨을 때 같은 도로명주소 편의점(경위도 있는 목록)과의 거리(m)"""
    sub = d[np.isfinite(d['X_'])]
    keys = {}
    for i, a in zip(sub.index, sub['RDNWHLADDR'].to_numpy()):
        k = road_key(a) if isinstance(a, str) else None
        if k is not None:
            keys.setdefault(k, []).append(i)
    rows = []
    for _, r in refs.iterrows():
        k = road_key(r['addr'], r['gu'])
        if k in keys:
            ids = keys[k]
            rows.append((float(np.median(sub.loc[ids, 'X_'])), float(np.median(sub.loc[ids, 'Y_'])), r['lon'], r['lat']))
    out = {'matched_refs': len(rows)}
    if not rows:
        return out
    A = np.array(rows)
    ref = tm(A[:, 2], A[:, 3])
    for c in ('EPSG:5174', 'EPSG:2097'):
        lo, la = TO_WGS[c].transform(A[:, 0], A[:, 1])
        dd = np.hypot(*(tm(lo, la) - ref).T)
        out[c] = dict(median_m=round(float(np.median(dd)), 1), p25_m=round(float(np.percentile(dd, 25)), 1),
                      share_within_50m=round(float((dd <= 50).mean()), 3))
    return out


# 안심지킴이집
def _jikimi_2019():
    p = os.path.join(SAFE, '안심지킴이집', 'OA-15178_서울특별시 안심지킴이집 정보_201910.xlsx')
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    rows = []
    for ws in wb.worksheets:
        gu = re.sub(r'^\d+\.', '', ws.title).strip()
        vals = [list(r) for r in ws.iter_rows(values_only=True)]
        hi = next(i for i, r in enumerate(vals) if '소재지' in [_cell(v) for v in r])
        h = [_cell(v) for v in vals[hi]]
        ia = h.index('소재지')
        ib = h.index('브랜드') if '브랜드' in h else None
        inm = h.index('지점명') if '지점명' in h else None
        for r in vals[hi + 1:]:
            a = _cell(r[ia]) if ia < len(r) else ''
            if not a:
                continue
            rows.append(dict(gu=gu, brand=_cell(r[ib]) if ib is not None else '', name=_cell(r[inm]) if inm is not None else '', addr=a))
    wb.close()
    J = pd.DataFrame(rows).drop_duplicates(['gu', 'name', 'addr']).reset_index(drop=True)
    return J, p


def load_jikimi(rest_full):
    """2019-10 서울 전체 목록(주소만) + 동대문구 2026-02 목록(경위도). 동대문구는 2026 목록으로 바꿔 넣음.
    2019 목록 좌표: ① 지번 및 도로명 주소가 같은 휴게음식점 인허가 줄(편의점 먼저)의 좌표 가운데값 ② 안 되면 같은 구의 같은 가게 이름(상표 뗀) 편의점
    (후보가 150m 넘게 흩어져 있으면 버림). 검증: 2026 동대문 목록 및 2022 안심귀갓길 서비스(시설코드 402, 가게 이름 및 경찰서 관리)와 이름이 같은 가게 거리."""
    J, p19 = _jikimi_2019()
    d = rest_full
    idx = _addr_index(d)
    cv = d[(d['UPTAENM'] == '편의점') & np.isfinite(d['lon'])]
    byname = {}
    for i, a, a2, nm in zip(cv.index, cv['SITEWHLADDR'].to_numpy(), cv['RDNWHLADDR'].to_numpy(), cv['BPLCNM'].to_numpy()):
        g = find_gu(a) if isinstance(a, str) else None
        g = g or (find_gu(a2) if isinstance(a2, str) else None)
        k = name_norm(nm)
        if g and len(k) >= 2:
            byname.setdefault((g, k), []).append(i)
    how, lo, la = [], [], []
    for _, r in J.iterrows():
        got = None
        for kf, tag in ((jibun_key, 'jibun'), (road_key, 'road')):
            k = kf(r['addr'], r['gu'])
            if k is not None:
                k = (k[0], k[1] or r['gu']) + k[2:]
                if k in idx:
                    got = _pick(d, idx[k])
                    if got:
                        how.append(tag)
                        break
        if got is None:
            k = (r['gu'], name_norm(r['name']))
            ids = byname.get(k, []) if len(k[1]) >= 2 else []
            if ids:
                c = tm(d.loc[ids, 'lon'], d.loc[ids, 'lat'])
                if np.hypot(*(c - np.median(c, axis=0)).T).max() <= 150:
                    got = (float(np.median(d.loc[ids, 'lon'])), float(np.median(d.loc[ids, 'lat'])))
                    how.append('name')
        if got is None:
            how.append('')
            got = (np.nan, np.nan)
        lo.append(got[0])
        la.append(got[1])
    J['how'], J['lon'], J['lat'] = how, lo, la
    p26 = os.path.join(SAFE, '안심지킴이집', 'OA-22566_서울특별시_동대문구_안심지킴이집_20260210.csv')
    D26, _ = read_csv_any(p26)
    D26 = D26[D26['운영여부'].astype('string').str.strip().fillna('Y') == 'Y']
    D26 = D26.assign(lon=num(D26['경도']).to_numpy(), lat=num(D26['위도']).to_numpy(), gu='동대문구')
    # 검증: 이름이 같은 가게
    svc, _, _ = load_anshim_svc()
    s402 = svc[svc['시설코드'] == '402'].copy()
    s402['gu'] = s402['시군구명'].str.replace('서울특별시 ', '', regex=False)
    refs = pd.concat([pd.DataFrame(dict(gu='동대문구', name=D26['점포명'], lon=D26['lon'], lat=D26['lat'])),
                      pd.DataFrame(dict(gu=s402['gu'], name=s402['비고'], lon=s402['lon'], lat=s402['lat']))], ignore_index=True)
    refs['k'] = [f'{g}|{name_norm(n)}' for g, n in zip(refs['gu'], refs['name'])]
    J['k'] = [f'{g}|{name_norm(n)}' for g, n in zip(J['gu'], J['name'])]
    rk = refs.drop_duplicates('k').set_index('k')
    jm = J[J['how'].ne('') & J['k'].isin(rk.index) & J['name'].ne('')]
    val = {'pairs': int(len(jm))}
    if len(jm):
        a = tm(jm['lon'], jm['lat'])
        b = tm(rk.loc[jm['k'], 'lon'], rk.loc[jm['k'], 'lat'])
        dd = np.hypot(*(a - b).T)
        val.update(median_m=round(float(np.median(dd)), 1), share_within_50m=round(float((dd <= 50).mean()), 3),
                   share_within_150m=round(float((dd <= 150).mean()), 3))
    # 좌표계 확인 자료(도로명주소 + 경위도): 동대문 2026 및 서비스 402
    crs_refs = pd.concat([pd.DataFrame(dict(gu='동대문구', addr=D26['소재지도로명주소'], lon=D26['lon'], lat=D26['lat'])),
                          pd.DataFrame(dict(gu=s402['gu'], addr=s402['세부위치'], lon=s402['lon'], lat=s402['lat']))], ignore_index=True)
    use = J[J['gu'] != '동대문구']
    lon = np.r_[use['lon'].to_numpy(float), D26['lon'].to_numpy(float)]
    lat = np.r_[use['lat'].to_numpy(float), D26['lat'].to_numpy(float)]
    per_gu = J.groupby('gu')['how'].apply(lambda s: round(float(s.ne('').mean()), 2)).to_dict()
    L = make_layer('jikimi', '안심지킴이집(2019-10 서울 목록 + 2026-02 동대문 목록)', [p19, p26], lon, lat,
                   rows_read=len(J) + len(D26), date='2019-10, 동대문 2026-02-10',
                   notes=[f'2019 목록 {len(J)}곳 중 좌표 찾음 {int(J["how"].ne("").sum())}곳 '
                          f'(지번 {int((J["how"] == "jibun").sum())}, 도로명 {int((J["how"] == "road").sum())}, 이름 {int((J["how"] == "name").sum())}), '
                          f'동대문구 {int((J["gu"] == "동대문구").sum())}곳은 2026 목록 {len(D26)}곳으로 바꿈',
                          '2018 목록(OA-15178 2018-05, 2018-09)은 2019 목록보다 오래되어 쓰지 않음',
                          '2019 목록은 7년 전 자료: 지금 지킴이집이 아닐 수 있음',
                          f'검증(이름이 같은 가게, 2026 동대문 및 2022 안심귀갓길 서비스 402): {val}'],
                   extra=dict(match_rate_by_gu_2019=per_gu, validation=val, crs_refs=len(crs_refs)))
    unmatched = J[J['how'] == ''][['gu', 'brand', 'name', 'addr']]
    return L, crs_refs, unmatched


# 택시승차대 및 지구대
def load_taxi():
    fs = sorted(glob.glob(os.path.join(RAW, '택시', 'OA-22228_택시승차대 목록_*.xlsx')))
    p = fs[-1]
    rows = _xlsx_rows(p, 0)
    hi = next(i for i, r in enumerate(rows) if any('Poi_X' in _cell(v) for v in r))
    h = [_cell(v) for v in rows[hi]]
    jx = next(j for j, v in enumerate(h) if 'Poi_X' in v)
    jy = next(j for j, v in enumerate(h) if 'Poi_Y' in v)
    body = [r for r in rows[hi + 1:] if any(_cell(v) for v in r)]
    lon = num([r[jx] for r in body])
    lat = num([r[jy] for r in body])
    return make_layer('taxi', '택시승차대', [p], lon, lat, rows_read=len(body), date=re.search(r'_(\d{8})', p).group(1))


def _road_main(a):
    k = road_key(a)
    return None if k is None else (k[2], int(k[3]))


def load_police():
    """*좌표*.csv(가장 새 것). 경위도 열: lon/lat, 경도/위도, longitude/latitude 및 x/y 가운데 경위도 범위인 것.
    '주소'와 '찾은주소'가 있으면, 길 이름이 다르거나 건물번호가 10 넘게 다르면(≈100m 넘게 다른 곳) 뺀다."""
    fs = sorted(glob.glob(os.path.join(SAFE, '경찰_지구대파출소', '*좌표*.csv')), key=os.path.getmtime)
    if not fs:
        return None
    p = fs[-1]
    d, _ = read_csv_any(p)
    cols = {c.strip().lower(): c for c in d.columns}
    lon = lat = None
    for a, b in (('lon', 'lat'), ('경도', '위도'), ('longitude', 'latitude'), ('x', 'y')):
        if a in cols and b in cols:
            lo_, la_ = num(d[cols[a]]), num(d[cols[b]])
            if lo_.notna().any() and lo_.dropna().between(124, 132).all() and la_.dropna().between(33, 39).all():
                lon, lat, used = lo_, la_, (cols[a], cols[b])
                break
    if lon is None:
        raise ValueError(f'경위도 열을 못 찾음: {p} {list(d.columns)}')
    keep = np.ones(len(d), bool)
    dropped = []
    if '주소' in d.columns and '찾은주소' in d.columns:
        for i, (a, b) in enumerate(zip(d['주소'], d['찾은주소'])):
            if not (isinstance(b, str) and b.strip()):
                continue
            k0, k1 = _road_main(a), _road_main(b)
            if k0 is None or k1 is None:
                continue
            if k0[0] != k1[0] or abs(k0[1] - k1[1]) > 10:
                keep[i] = False
                dropped.append(f'{d.iloc[i].get("관서명", "")}({a} → {b})')
    lvl = d['맞춘수준'].value_counts().to_dict() if '맞춘수준' in d.columns else {}
    L = make_layer('police', '지구대 및 파출소', [p], lon[keep], lat[keep], rows_read=len(d), date=re.search(r'_(\d{8})', p).group(1),
                   notes=[f'경위도 열 = {used[0]}, {used[1]}', f'맞춘수준: {lvl}',
                          f'찾은 주소의 길 이름이나 건물번호가 원래 주소와 달라 뺀 곳 {len(dropped)}곳: ' + '; '.join(dropped)],
                   extra=dict(dropped_address_mismatch=dropped))
    return L


# TAAS 사고다발지
def load_taas():
    """종류마다: 중심점을 30m 안끼리 한 곳으로 묶은 층(layer) + 다발지 다각형(WGS84) 및 조회연도(다각형마다)"""
    out = {}
    tw = TO_WGS['EPSG:5179']
    for key, (fn, name) in TAAS_FILES.items():
        p = os.path.join(SAFE, 'TAAS_사고다발', fn)
        d, _ = read_csv_any(p)
        yr = num(d['조회연도']).to_numpy()
        if key == 'risk':
            lon, lat = tw.transform(num(d['cntpnt_utmk_x_crd']).to_numpy(), num(d['cntpnt_utmk_y_crd']).to_numpy())
            polys = [shapely.transform(shp_wkt.loads(s), lambda a: np.c_[tw.transform(a[:, 0], a[:, 1])]) for s in d['geom_wkt']]
        else:
            lon, lat = num(d['lo_crd']).to_numpy(), num(d['la_crd']).to_numpy()
            polys = [shape(json.loads(s)) for s in d['geom_json']]
        lon, lat = np.asarray(lon, float), np.asarray(lat, float)
        ok = np.isfinite(lon) & np.isfinite(lat) & in_bbox(np.nan_to_num(lon), np.nan_to_num(lat))
        lo, la = lon[ok], lat[ok]
        xy = tm(lo, la)
        pr = cKDTree(xy).query_pairs(TAAS_MERGE_M, output_type='ndarray')
        A = coo_matrix((np.ones(len(pr)), (pr[:, 0], pr[:, 1])), shape=(len(xy), len(xy)))
        ncl, lab = connected_components(A, directed=False)
        cnt = np.bincount(lab)
        clon, clat = np.bincount(lab, weights=lo) / cnt, np.bincount(lab, weights=la) / cnt
        yrs = sorted({int(y) for y in yr[np.isfinite(yr)]})
        pk = np.array(polys, dtype=object)[ok]
        area = shapely.area(shapely.transform(pk, lambda a: np.c_[TO_TM.transform(a[:, 0], a[:, 1])]))
        L = make_layer(f'taas_{key}', name + '(곳)', [p], clon, clat, rows_read=len(d), date=f'조회연도 {yrs[0]}~{yrs[-1]}',
                       notes=[f'다발지 {int(ok.sum())}건(조회연도 × 곳)을 중심 {TAAS_MERGE_M:.0f}m 안끼리 묶어 {ncl}곳으로 셈',
                              f'조회연도: {yrs}', f'다발지 다각형 넓이 가운데값 {np.median(area):,.0f}㎡'],
                       extra=dict(records_kept=int(ok.sum()), places=int(ncl)))
        out[key] = dict(layer=L, polys=pk, year=yr[ok])
    return out


# 구별 CCTV(범죄예방 및 수사용)
def load_gu_cctv():
    files = sorted(glob.glob(os.path.join(SAFE, 'CCTV_구별', 'OA-21097_*.xlsx')))
    names = set(gu_table()['names'])
    recs = []
    for f in files:
        rows = _xlsx_rows(f, 0)
        title = ' '.join(_cell(v) for r in rows[:3] for v in r)
        m = re.search(r"'(\d{2})\.(\d{1,2})\.(\d{1,2})", title)
        asof = f'20{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}' if m else ''
        hi = next(i for i, r in enumerate(rows) if '구분' in [_cell(v) for v in r])
        h = [_cell(v) for v in rows[hi]]
        ci = h.index('구분')
        ycols = [(j, h[j]) for j in range(ci + 1, len(h)) if h[j]]
        for r in rows[hi + 1:]:
            g = _cell(r[ci]) if ci < len(r) else ''
            if g in names:
                for j, lab in ycols:
                    recs.append(dict(file=os.path.basename(f), asof=asof, gu=g, col=lab, n=float(num([r[j]]).iloc[0])))
    T = pd.DataFrame(recs)
    last = T[T['asof'] == T['asof'].max()]
    col = last['col'].iloc[-1]
    cur = last[last['col'] == col].set_index('gu')['n']
    # 같은 연도 열이 파일마다 같은지
    diff = T.groupby(['gu', 'col'])['n'].nunique()
    G = gu_table()
    km2 = pd.Series(G['km2'], index=G['names'])
    dens = (cur / km2).round(2)
    snap = T.groupby(['asof', 'gu'])['n'].last().unstack(0)     # 파일마다 마지막 열(그 파일 기준일 값)
    meta = dict(files=[rel(f) for f in files], latest_file_asof=str(T['asof'].max()), latest_column=col,
                rule='구별 범죄예방 및 수사용 CCTV 대수(통합관제센터 연계분, 누적) ÷ 구 넓이(행정동 경계 합, ㎢)',
                seoul_total_latest=float(cur.sum()), columns_disagreeing_between_files=int((diff > 1).sum()),
                per_gu_latest={g: dict(n=float(cur[g]), km2=round(float(km2[g]), 2), per_km2=float(dens[g])) for g in G['names']},
                snapshots={a: {g: float(v) for g, v in snap[a].items()} for a in snap.columns})
    return dens, cur, meta


# 범죄주의구간(정류소별, 있을 때만)
def load_crime_caution():
    fs = sorted(glob.glob(os.path.join(SAFE, '범죄주의구간', '범죄주의구간_N버스정류소_*.csv')))
    if not fs:
        return None, dict(file=None, note='범죄주의구간 정류소 파일 없음: 파일이 생긴 뒤 다시 돌리면 자동으로 붙음')
    p = fs[-1]
    d, enc = read_csv_any(p)
    d['stop'] = d['stop'].astype('string').str.strip().str.replace(r'\.0$', '', regex=True)
    ren = {}
    for c in d.columns:
        m = re.match(r'^(전체|폭력|절도|성폭력|강도)_(max30|max66|near|near_m)$', str(c).strip())
        if m:
            ren[c] = f's2_crime_{CRIME_LAYERS[m.group(1)]}_{m.group(2)}'
    if not ren:
        raise ValueError(f'범죄주의구간 열 이름을 모름: {list(d.columns)}')
    ndup = int(d['stop'].duplicated().sum())
    out = d[['stop'] + list(ren)].rename(columns=ren).drop_duplicates('stop').reset_index(drop=True)
    for c in ren.values():
        out[c] = num(out[c]).to_numpy()
    return out, dict(file=rel(p), encoding=enc, rows=int(len(d)), duplicated_stops=ndup, columns=list(ren.values()))


# 한꺼번에
def load_all(with_rest_full=False):
    L, extra = {}, {}
    for f in (load_cctv, load_bell, load_light_std, load_light_poi, load_streetlight, load_smartpole, load_anshim_fac, load_taxi):
        x = f()
        L[x['key']] = x
        print(f'  {x["key"]:12s} 읽음 {x["meta"]["rows_read"]:>7,} → 남김 {x["meta"]["kept"]:>7,} (상자 밖 {x["meta"]["dropped_outside_bbox"]:,}, '
              f'좌표 없음 {x["meta"]["dropped_no_xy"]:,}), 점 있는 구 {x["meta"]["gu_covered"]}', flush=True)
    rest, cvs, full = load_rest()
    L['rest'], L['cvs'] = rest, cvs
    jk, crs_refs, unmatched = load_jikimi(full)
    L['jikimi'] = jk
    rest['meta']['crs_check'] = cvs['meta']['crs_check'] = crs_check(full, crs_refs)
    extra['jikimi_unmatched'] = unmatched
    pol = load_police()
    if pol is not None:
        L['police'] = pol
    taas = load_taas()
    for k, v in taas.items():
        L[v['layer']['key']] = v['layer']
    for k in ('rest', 'cvs', 'jikimi', 'police') + tuple(f'taas_{t}' for t in TAAS_FILES):
        if k in L:
            m = L[k]['meta']
            print(f'  {k:12s} 읽음 {m["rows_read"]:>7,} → 남김 {m["kept"]:>7,} (상자 밖 {m["dropped_outside_bbox"]:,}, 좌표 없음 {m["dropped_no_xy"]:,})'
                  f', 점 있는 구 {m["gu_covered"]}', flush=True)
    if with_rest_full:
        extra['rest_full'] = full
    return L, taas, extra


if __name__ == '__main__':
    L, taas, extra = load_all()
    print(json.dumps(L['cvs']['meta']['crs_check'], ensure_ascii=False))
    print(json.dumps(L['jikimi']['meta']['notes'], ensure_ascii=False, indent=1))
    for k in ('light_std', 'light_poi'):
        print(k, '촘촘한 구:', sorted(dense_gu(L[k])))
    dens, cur, gm = load_gu_cctv()
    print('구별 CCTV ㎢당:', dens.sort_values().round(0).to_dict())
    cc, cm = load_crime_caution()
    print('범죄주의구간:', cm)
