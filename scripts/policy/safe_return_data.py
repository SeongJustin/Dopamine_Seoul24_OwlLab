# -*- coding: utf-8 -*-
"""safe_return.py 자료 읽기: 승하차, 정류소 표, 안전시설, 구 경계, 안심귀갓길 시설물 및 새 안전 점수"""
import calendar
import json
import os
import re
import struct
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely.geometry import shape

ROOT = Path(os.environ['PROJ']) if os.environ.get('PROJ') else Path(__file__).resolve().parents[2]
RAW = ROOT / '01_원천데이터'
SAFE = RAW / '안전_야간'
MONTHS = [(2025, 11), (2025, 12)] + [(2026, m) for m in range(1, 11)]
HOURS = range(0, 6)
THIN, MIN_COVER, FULL = 0.20, 0.50, 0.98
TO_TM = Transformer.from_crs('EPSG:4326', 'EPSG:5186', always_xy=True)


def num(s):
    return pd.to_numeric(s, errors='coerce')


def tm(lon, lat):
    x, y = TO_TM.transform(np.asarray(lon, float), np.asarray(lat, float))
    return np.c_[x, y]


def read_any(p):
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return pd.read_csv(p, encoding=enc, dtype=str, low_memory=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f'인코딩을 모름: {p}')


def count_within(P, xy, w, r):
    if len(xy) == 0:
        return np.zeros(len(P))
    idx = cKDTree(xy).query_ball_point(P, r)
    return np.array([w[i].sum() if len(i) else 0.0 for i in idx])


# ---------------------------------------------------------------- 1. 밤 하차
def read_hourly():
    ids = ['사용년월', '노선번호', '표준버스정류장ID', '버스정류장ARS번호', '역명', '교통수단타입코드']
    hcol = {(f'{h:02d}' if h == 0 else str(h)) + '시하차총승객수': f'h{h}' for h in HOURS}
    fr, info = [], []
    for y, m in MONTHS:
        p = RAW / '시간대별승하차' / f'OA-12913_{y}년_버스노선별_정류장별_시간대별_승하차_인원_정보({m:02d}월).csv'
        d = pd.read_csv(p, encoding='cp949', usecols=ids + list(hcol), dtype={c: str for c in ids})
        ym = f'{y}{m:02d}'
        got = set(d['사용년월'].unique())
        if got != {ym}:
            raise ValueError(f'{p.name}: 사용년월 {got} ≠ {ym}')
        d = d.rename(columns=hcol)
        hc = list(hcol.values())
        d[hc] = d[hc].fillna(0).astype(float)
        d['ym'], d['days'] = ym, calendar.monthrange(y, m)[1]
        d['isN'] = d['노선번호'].str.startswith('N')
        info.append(dict(ym=ym, rows=len(d), n_rows=int(d['isN'].sum()),
                         type_mismatch=int(((d['교통수단타입코드'] == '051') != d['isN']).sum()),
                         n14=float(d.loc[d['isN'], ['h1', 'h2', 'h3', 'h4']].to_numpy().sum() / d['days'].iloc[0])))
        fr.append(d.drop(columns=['사용년월', '교통수단타입코드']))
    return pd.concat(fr, ignore_index=True), pd.DataFrame(info)


def night_by_stop(D):
    hc = [f'h{h}' for h in HOURS]
    N = D[D['isN']]
    key = ['표준버스정류장ID', 'ym']
    g = N.groupby(key)[hc].sum()
    dm = N.groupby(key)['days'].first()
    S = g.groupby(level=0).sum()
    S['days'] = dm.groupby(level=0).sum()
    S['months'] = dm.groupby(level=0).size()
    yms = dm.reset_index().groupby('표준버스정류장ID')['ym']
    S['first_ym'], S['last_ym'] = yms.min(), yms.max()
    for h in HOURS:
        S[f'n{h}'] = S[f'h{h}'] / S['days']
    # 일반 노선: N이 운행한 달만 같은 정류소에서 더함
    O = D[~D['isN'] & D['표준버스정류장ID'].isin(S.index)]
    og = O.groupby(key)[hc].sum().reindex(g.index).fillna(0).groupby(level=0).sum()
    for h in HOURS:
        S[f'o{h}'] = og[f'h{h}'] / S['days']
    S['n14'] = S[['n1', 'n2', 'n3', 'n4']].sum(axis=1)
    S['o14'] = S[['o1', 'o2', 'o3', 'o4']].sum(axis=1)
    # 이름 및 ARS: 그 정류소가 마지막으로 운행한 달, 뒤의 (순번) 떼기
    N2 = N.assign(nm=N['역명'].str.replace(r'\(\d{5}\)$', '', regex=True).str.strip())
    L = N2[N2['ym'] == N2.groupby('표준버스정류장ID')['ym'].transform('max')]
    nm = L.groupby('표준버스정류장ID').agg(name=('nm', lambda s: s.value_counts().index[0]),
                                       ars=('버스정류장ARS번호', lambda s: s.value_counts().index[0]))
    return S.join(nm)


# ---------------------------------------------------------------- 2. 정류소 및 안전시설
def stop_table():
    sn = pd.read_parquet(ROOT / '02_가공데이터' / '딥러닝' / '패널' / 'static_nodes.parquet')
    xy = tm(sn['x'], sn['y'])
    sn['tx'], sn['ty'] = xy[:, 0], xy[:, 1]
    g = sn.groupby('stop', sort=True)
    st = pd.DataFrame({
        'lon': g['x'].mean(), 'lat': g['y'].mean(), 'tx': g['tx'].mean(), 'ty': g['ty'].mean(),
        'spread_m': np.hypot(g['tx'].max() - g['tx'].min(), g['ty'].max() - g['ty'].min()),
        'routes': g['route'].agg(lambda s: '·'.join(sorted(set(s)))),
        'adm_cd': g['adm_cd'].first(), 'adm_nm': g['adm_nm'].first()})
    for c in ('cctv_250', 'cctv_500', 'light_250', 'light_500', 'bell_250', 'bell_500'):
        st['sn_' + c] = g[c].first()
    st['gu'] = st['adm_nm'].str.split().str[1]
    st['dong'] = st['adm_nm'].str.split().str[2:].str.join(' ')
    meta = dict(nodes=len(sn), routes=sn['route'].nunique(), x_range=(float(sn['x'].min()), float(sn['x'].max())))
    return st.reset_index().rename(columns={'stop': 'stop_id'}), meta


def load_layers():
    out, meta = {}, {}
    b = read_any(SAFE / 'LOCALDATA_안전비상벨위치정보_서울_20261128.csv')
    la, lo = num(b['WGS84위도']), num(b['WGS84경도'])
    ok = (la.notna() & lo.notna()).to_numpy()
    out['bell'] = (tm(lo[ok], la[ok]), np.ones(int(ok.sum())))
    meta['bell'] = dict(rows=len(b))
    c = read_any(SAFE / 'data.go.kr-15013094_CCTV정보_서울_20261128.csv')
    la, lo = num(c['WGS84위도']), num(c['WGS84경도'])
    ok = (la.notna() & lo.notna()).to_numpy()
    xy = tm(lo[ok], la[ok])
    cam = num(c['카메라대수']).fillna(1).to_numpy()[ok]
    out['cctv'] = (xy, cam)
    out['cctv_site'] = (xy, np.ones(int(ok.sum())))
    meta['cctv'] = dict(rows=len(c), cams=float(cam.sum()),
                        purpose=c['설치목적구분'].value_counts().to_dict())
    files, parts = [], []
    for p in sorted((SAFE / '보안등_자치구별').glob('*.csv')):
        d = read_any(p)
        la, lo = num(d.get('위도')), num(d.get('경도'))
        ok = (la.between(37.3, 37.8) & lo.between(126.7, 127.3)).to_numpy()
        n = num(d.get('설치개수')).fillna(1).to_numpy()
        base = d.get('데이터기준일자')
        files.append(dict(gu=re.search(r'서울특별시_(\S+?구)_', p.name).group(1),
                          date=str(base.dropna().max()) if base is not None else ''))
        if ok.any():
            parts.append(np.c_[tm(lo[ok], la[ok]), n[ok]])
    Lp = np.vstack(parts)
    out['light'] = (Lp[:, :2], Lp[:, 2])
    meta['light'] = dict(files=pd.DataFrame(files), xy=len(Lp))
    for k, (xy_, _) in out.items():
        if not np.isfinite(xy_).all():
            raise ValueError(f'{k}: 좌표에 빈 값')
    return out, meta


def load_gu():
    g = json.loads((RAW / '경계' / 'admdongkor_HangJeongDong_ver20261001.geojson').read_text(encoding='utf-8'))
    parts = {}
    for f in g['features']:
        p = f['properties']
        if str(p.get('sido')) == '11':
            parts.setdefault(p['sggnm'], []).append(shape(f['geometry']))

    def to_tm_arr(a):
        x, y = TO_TM.transform(a[:, 0], a[:, 1])
        return np.c_[x, y]

    names = sorted(parts)
    polys = np.array([shapely.make_valid(shapely.union_all(shapely.transform(np.array(parts[n], dtype=object), to_tm_arr)))
                      for n in names], dtype=object)
    return names, polys, sum(len(v) for v in parts.values())


def gu_of_points(xy, polys):
    out = np.full(len(xy), -1, dtype=int)
    for j, poly in enumerate(polys):
        shapely.prepare(poly)
        x0, y0, x1, y1 = shapely.bounds(poly)
        cand = np.where((out < 0) & (xy[:, 0] >= x0) & (xy[:, 0] <= x1) & (xy[:, 1] >= y0) & (xy[:, 1] <= y1))[0]
        if len(cand):
            out[cand[shapely.contains_xy(poly, xy[cand, 0], xy[cand, 1])]] = j
    return out


def circle_shares(P, r, polys):
    """정류소 반경 r 원이 구마다 차지하는 넓이 비율 (정류소 × 25)"""
    circ = shapely.buffer(shapely.points(P), r, quad_segs=16)
    ci, pj = shapely.STRtree(polys).query(circ, predicate='intersects')
    a = shapely.area(shapely.intersection(circ[ci], polys[pj]))
    A = np.zeros((len(P), len(polys)))
    np.add.at(A, (ci, pj), a)
    return A / shapely.area(circ)[:, None]


def adjusted(P, r, A, pts, gidx, good):
    """자료 있는 구 안의 점만 세고, 원 가운데 자료 있는 넓이 비율로 나눠 원 하나 기준 개수로 바꾼다."""
    xy, w = pts
    keep = (gidx >= 0) & good[np.clip(gidx, 0, None)]
    cnt = count_within(P, xy[keep], w[keep], r)
    cover = A[:, good].sum(axis=1)
    return np.where(cover >= MIN_COVER, cnt / np.maximum(cover, 1e-9), np.nan), cover


def load_anshim():
    """OA-21696 안심귀갓길 안전시설물(점 shp + dbf)을 zip 안에서 읽는다."""
    z = zipfile.ZipFile(SAFE / 'OA-21696_안심귀갓길안전시설물_SHP_20230703.zip')
    nm = {i.filename.lower().rsplit('.', 1)[-1]: i for i in z.infolist()}
    b = z.read(nm['shp'])
    if struct.unpack('>i', b[:4])[0] != 9994 or struct.unpack('<i', b[32:36])[0] != 1:
        raise ValueError('점(Point) shp가 아님')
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
        raise ValueError(f'shp {len(xs)}개 ≠ dbf {len(df)}개')
    df['lon'], df['lat'] = xs, ys
    return df[~df['_deleted']].reset_index(drop=True)


def load_stop_safety(stop_ids):
    """정류소 안전 점수 표를 정류소 순서대로 붙임(없으면 None)"""
    p = ROOT / '02_가공데이터' / '2단계_최적화' / 'stop_safety.csv'
    if not p.exists():
        return None, None
    d = pd.read_csv(p, dtype={'stop': str}, encoding='utf-8-sig')
    d['stop'] = d['stop'].str.strip().str.replace(r'\.0$', '', regex=True)
    key = pd.Series(stop_ids).astype(str).str.strip().str.replace(r'\.0$', '', regex=True).to_numpy()
    d = d.drop_duplicates('stop').set_index('stop').reindex(key).reset_index(drop=True)
    meta = dict(file=str(p.relative_to(ROOT)).replace('\\', '/'),
                mtime=datetime.fromtimestamp(p.stat().st_mtime).strftime('%Y-%m-%d %H:%M'),
                matched=int(d['safety_u'].notna().sum()),
                n_crime=int((d.get('crime_all_max66', pd.Series(dtype=float)) > 0).sum()))
    return d, meta
