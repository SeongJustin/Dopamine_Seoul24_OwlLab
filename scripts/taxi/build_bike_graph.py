# -*- coding: utf-8 -*-
"""따릉이용 자전거 길 그래프

자료: 01_원천데이터/지도_도로망/geofabrik_south-korea-261127.osm.pbf(이미 받은 것), 서울 + 둘레 상자 안 길만.
길 종류(kind)
  1 자전거길 탐(15km/h): highway=cycleway, 또는 bicycle=yes, designated 또는 permissive인 보도, 보행자길, path, track, bridleway
  2 차도 탐(13km/h): tertiary(+ _link), unclassified, residential, living_street, road, service
  5 큰길 차도 탐(11km/h: 밤에도 차가 빨라 이면도로와 자전거길을 먼저 고르도록 느리게 잡음): primary, secondary(+ _link)
      일방통행(oneway=yes 또는 -1)은 지킴. 단 oneway:bicycle=no 이거나 cycleway=opposite*이면 양방향.
  3 끌고 걷기(1.2m/s): footway, pedestrian(bicycle 표시 없음). 일방통행 무시
  4 횡단보도 끌고 건넘(1.2m/s + 신호 기다림 30초): footway=crossing
  뺌: motorway, trunk(+ _link), motorroad=yes(자동차전용 표시), 계단(steps), 터널(tunnel=yes 또는 building_passage), 지하(layer < 0이고 covered/indoor),
      bicycle=no, dismount가 아닌 금지(access=no 또는 private), 산길과 숲길(bicycle 표시가 없는 path, track, bridleway,
      이름에 숲길, 둘레길, 등산이 든 길), 면(area=yes), 공사 중과 계획(construction, proposed).
      bicycle=dismount는 끌고 걷기(3)로 바꿈.
자동차전용 겹침 빼기: 차도(2, 5) 길 가운데 표준노드링크의 자동차전용(REST_VEH=5), 도시고속도로(ROAD_RANK 101, 102),
  연결로(CONNECT=1) 링크와 12m 안에서 나란히(방향 코사인 0.9 이상) 겹치는 점이 절반 이상인 길은 뺌(10m 간격 점). 자전거길(1)은 한강 자전거길이
  도시고속도로 옆을 지나므로 이 검사를 하지 않음. 남은 겹침 길이를 _README에 적음.
신호: highway=traffic_signals 또는 crossing=traffic_signals 노드. 탐(1, 2, 5) 간선이 신호 노드에 들어갈 때 30초(export_bike_v7.py에서 셈).
그래프: 길이 만나는 노드, 길 끝, 신호 노드만 남기고 사이 노드는 줄여 길이로 합침. 서로 오갈 수 있는 가장 큰 강연결 요소만 남김.
출력: 02_가공데이터/택시_따릉이/bike_graph/
  nodes.parquet  idx, osm_id, lon, lat, sig(신호 노드 0/1)
  edges.parquet  u, v, len_m, kind(1~5), oneway(1이면 u → v만), nsig(사이 신호 노드 수)
  _README.txt
CPU 한 프로세스. pbf 전체를 한 번 읽음(몇 분).
"""
import os, sqlite3, struct, time
import numpy as np, pandas as pd
import osmium
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
PBF = os.path.join(BASE, '01_원천데이터', '지도_도로망', 'geofabrik_south-korea-261127.osm.pbf')
OUT = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'bike_graph')
GPKG = os.path.join(BASE, '02_가공데이터', '지도_도로망', '서울_도로망.gpkg')
LON0, LAT0 = 126.98, 37.55
KX, KY = 111320.0 * np.cos(np.radians(LAT0)), 110574.0
BIG = {'primary', 'primary_link', 'secondary', 'secondary_link'}
W, S, E, N = 126.70, 37.38, 127.27, 37.75          # 서울 + 둘레
ROAD = {'primary', 'primary_link', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link',
        'unclassified', 'residential', 'living_street', 'road', 'service'}
NOGO = {'motorway', 'motorway_link', 'trunk', 'trunk_link', 'steps', 'construction', 'proposed', 'raceway', 'bus_guideway', 'platform', 'corridor', 'elevator'}
BIKE_OK = {'yes', 'designated', 'permissive'}
BAD_NAME = ('숲길', '둘레길', '등산')
R = 6371008.8


def hav(lon1, lat1, lon2, lat2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 2 * R * np.arcsin(np.sqrt(a))


def classify(t):
    """→ (kind, oneway) 또는 None"""
    hw = t.get('highway')
    if hw is None or hw in NOGO or t.get('area') == 'yes' or t.get('motorroad') == 'yes':
        return None
    if t.get('tunnel') in ('yes', 'building_passage') or (t.get('layer', '0').lstrip('-').isdigit() and int(t.get('layer', '0')) < 0
                                                           and (t.get('covered') == 'yes' or t.get('indoor') == 'yes')):
        return None
    if t.get('access') in ('no', 'private') and t.get('bicycle') not in BIKE_OK:
        return None
    name = t.get('name', '')
    if any(b in name for b in BAD_NAME) and t.get('bicycle') not in BIKE_OK:
        return None
    bic = t.get('bicycle')
    if bic == 'no':
        return None
    ow = 0
    if hw == 'cycleway' or (hw in ('footway', 'pedestrian', 'path', 'track', 'bridleway') and bic in BIKE_OK):
        kind = 1
    elif hw in BIG:
        kind = 5
    elif hw in ROAD:
        kind = 2
    elif hw == 'footway' and t.get('footway') == 'crossing':
        kind = 4
    elif hw in ('footway', 'pedestrian'):
        kind = 3
    else:                                            # path, track, bridleway 등 bicycle 표시 없음 → 산길로 봄
        return None
    if bic == 'dismount' and kind in (1, 2, 5):
        kind = 3
    if kind in (1, 2, 5):
        o = t.get('oneway')
        if o in ('yes', 'true', '1') or (o is None and t.get('junction') == 'roundabout'):
            ow = 1
        elif o == '-1':
            ow = -1
        if t.get('oneway:bicycle') == 'no' or str(t.get('cycleway', '')).startswith('opposite') \
                or str(t.get('cycleway:left', '')).startswith('opposite') or str(t.get('cycleway:right', '')).startswith('opposite'):
            ow = 0
    return kind, ow


def proj(lon, lat):
    return (np.asarray(lon, float) - LON0) * KX, (np.asarray(lat, float) - LAT0) * KY


def gpkg_lines(blob):
    """GeoPackage LineString / MultiLineString → [[(x, y), ...], ...] (build_pickup.py와 같음)"""
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    w = memoryview(blob)[8 + env:]

    def one(off):
        bo = '<' if w[off] == 1 else '>'
        t = struct.unpack_from(bo + 'I', w, off + 1)[0]
        dim = 3 if (t // 1000 in (1, 2) or t & 0x80000000) else 2
        base = t % 1000 if t < 0x80000000 else t & 0xFFFF
        if base == 2:
            n = struct.unpack_from(bo + 'I', w, off + 5)[0]
            pts = struct.unpack_from(bo + 'd' * (n * dim), w, off + 9)
            return [[(pts[i * dim], pts[i * dim + 1]) for i in range(n)]], off + 9 + 8 * n * dim
        if base == 5:
            m = struct.unpack_from(bo + 'I', w, off + 5)[0]
            out, o = [], off + 9
            for _ in range(m):
                ls, o = one(o)
                out += ls
            return out, o
        raise ValueError(f'WKB 형 {t}')
    return one(0)[0]


def dense(x, y, step=10.0):
    """선(x, y) → step m 간격 점과 방향 단위 벡터"""
    dx, dy = np.diff(x), np.diff(y)
    d = np.hypot(dx, dy)
    ok = d > 0
    dx, dy, d, x0, y0 = dx[ok], dy[ok], d[ok], x[:-1][ok], y[:-1][ok]
    if not len(d):
        return np.zeros((0, 2)), np.zeros((0, 2))
    m = np.maximum(1, np.ceil(d / step).astype(int))
    k = np.repeat(np.arange(len(d)), m)
    t = (np.arange(m.sum()) - np.repeat(np.cumsum(m) - m, m) + 0.5) / np.repeat(m, m)
    P = np.c_[x0[k] + dx[k] * t, y0[k] + dy[k] * t]
    D = np.c_[dx[k] / d[k], dy[k] / d[k]]
    return P, D


def forbidden_overlap(ways, tol=12.0, cos=0.9, share=0.5):
    """차도(2, 5) 길 가운데 자동차전용, 도시고속도로, 연결로 링크와 나란히 겹치는 길 → 뺄 길 표시, 남은 겹침 길이(m, 종류별)"""
    c = sqlite3.connect(GPKG)
    L = pd.read_sql('select geom, ROAD_RANK, CONNECT, REST_VEH from "링크_전체"', c)
    bad = (L['ROAD_RANK'].isin(['101', '102']) | (L['CONNECT'].astype(str) == '1') | (L['REST_VEH'].astype(str) == '5')).values
    P, D = [], []
    first = None
    for g in L['geom'].values[bad]:
        for ln in gpkg_lines(g):
            a = np.asarray(ln, float)
            if first is None:
                first = a[0]
            x, y = proj(a[:, 0], a[:, 1])
            p, d = dense(x, y)
            P.append(p); D.append(d)
    assert first is not None and 124 < first[0] < 132 and 33 < first[1] < 39, f'gpkg 좌표가 경위도가 아님: {first}'
    P, D = np.vstack(P), np.vstack(D)
    tree = cKDTree(P)
    drop = np.zeros(len(ways), bool)
    left = {}
    for wi, (refs, lons, lats, kind, ow) in enumerate(ways):
        x, y = proj(lons, lats)
        p, d = dense(x, y)
        if not len(p):
            continue
        dd, jj = tree.query(p, distance_upper_bound=tol)
        hit = dd <= tol
        if hit.any():
            j = jj[hit]
            par = np.zeros(len(p), bool)
            par[np.flatnonzero(hit)] = np.abs((d[hit] * D[j]).sum(1)) >= cos
        else:
            par = hit
        if kind in (2, 5) and par.mean() >= share:
            drop[wi] = True
        else:
            seg = np.hypot(np.diff(x), np.diff(y)).sum()
            left[kind] = left.get(kind, 0.0) + seg * par.mean()
    return drop, left, int(bad.sum())


class H(osmium.SimpleHandler):
    def __init__(self):
        super().__init__()
        self.sig = set()
        self.ways = []                               # (refs, lons, lats, kind, ow)

    def node(self, n):
        t = n.tags
        if (t.get('highway') == 'traffic_signals' or t.get('crossing') == 'traffic_signals') and n.location.valid():
            if W <= n.location.lon <= E and S <= n.location.lat <= N:
                self.sig.add(n.id)

    def way(self, w):
        c = classify(w.tags)
        if c is None:
            return
        refs, lons, lats = [], [], []
        inside = False
        for nd in w.nodes:
            if not nd.location.valid():
                return
            lo, la = nd.location.lon, nd.location.lat
            inside |= (W <= lo <= E and S <= la <= N)
            refs.append(nd.ref); lons.append(lo); lats.append(la)
        if inside and len(refs) >= 2:
            self.ways.append((refs, lons, lats, c[0], c[1]))


def main():
    t0 = time.time()
    h = H()
    buf = open(PBF, 'rb').read()                    # libosmium이 한글 경로를 못 열어 바이트로 넘김
    h.apply_buffer(buf, 'pbf', locations=True, idx='flex_mem')
    del buf
    print(f'pbf 읽음: 길 {len(h.ways):,}, 신호 노드 {len(h.sig):,}, {time.time() - t0:.0f}초', flush=True)
    drop, left, nbad = forbidden_overlap(h.ways)
    dkm = sum(float(np.hypot(np.diff(proj(w[1], w[2])[0]), np.diff(proj(w[1], w[2])[1])).sum()) for w, x in zip(h.ways, drop) if x) / 1000
    h.ways = [w for w, x in zip(h.ways, drop) if not x]
    ovl = f'자동차전용 겹침(표준노드링크 금지 링크 {nbad:,}개): 뺀 차도 길 {int(drop.sum()):,}개, {dkm:,.1f}km, 남은 나란한 겹침 ' + \
          ', '.join(f'종류{k} {v / 1000:,.2f}km' for k, v in sorted(left.items()))
    print(ovl + f', {time.time() - t0:.0f}초', flush=True)
    # 남길 노드: 길 끝, 두 길 이상이 쓰는 노드, 신호 노드
    use = {}
    for refs, *_ in h.ways:
        for r in refs:
            use[r] = use.get(r, 0) + 1
        use[refs[0]] = use.get(refs[0], 0) + 1
        use[refs[-1]] = use.get(refs[-1], 0) + 1
    keep = {r for r, k in use.items() if k >= 2} | (h.sig & use.keys())
    nid, nlon, nlat = {}, [], []
    eu, ev, el, ek, eo, es = [], [], [], [], [], []

    def node(r, lo, la):
        i = nid.get(r)
        if i is None:
            i = nid[r] = len(nlon); nlon.append(lo); nlat.append(la)
        return i
    for refs, lons, lats, kind, ow in h.ways:
        lo, la = np.asarray(lons), np.asarray(lats)
        seg = hav(lo[:-1], la[:-1], lo[1:], la[1:])
        if ow == -1:                                 # 뒤집어 u → v 한 방향으로
            refs, lo, la, seg, ow = refs[::-1], lo[::-1], la[::-1], seg[::-1], 1
        start, acc, nsig = 0, 0.0, 0
        for k in range(1, len(refs)):
            acc += seg[k - 1]
            r = refs[k]
            if r in keep or k == len(refs) - 1:
                if refs[start] != r and acc > 0:
                    eu.append(node(refs[start], lo[start], la[start])); ev.append(node(r, lo[k], la[k]))
                    el.append(acc); ek.append(kind); eo.append(ow); es.append(nsig)
                start, acc, nsig = k, 0.0, 0
            elif r in h.sig:
                nsig += 1
    eu, ev = np.array(eu, np.int32), np.array(ev, np.int32)
    print(f'줄인 그래프: 노드 {len(nlon):,}, 간선 {len(eu):,}, {time.time() - t0:.0f}초', flush=True)
    # 가장 큰 강연결 요소(일방통행 탐 간선은 한 방향, 나머지는 양방향)
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    eo = np.array(eo, np.int8)
    two = eo == 0
    rows = np.r_[eu, ev[two]]; cols = np.r_[ev, eu[two]]
    G = sp.csr_matrix((np.ones(len(rows), np.int8), (rows, cols)), shape=(len(nlon), len(nlon)))
    ncomp, lab = connected_components(G, directed=True, connection='strong')
    big = np.bincount(lab).argmax()
    okn = lab == big
    oke = okn[eu] & okn[ev]
    newi = np.full(len(nlon), -1, np.int32); newi[okn] = np.arange(okn.sum(), dtype=np.int32)
    osm_ids = np.array(list(nid.keys()), np.int64)
    sig = np.isin(osm_ids, np.fromiter(h.sig, np.int64, len(h.sig)))
    nodes = pd.DataFrame({'idx': np.arange(okn.sum(), dtype=np.int32), 'osm_id': osm_ids[okn],
                          'lon': np.array(nlon)[okn], 'lat': np.array(nlat)[okn], 'sig': sig[okn].astype(np.int8)})
    edges = pd.DataFrame({'u': newi[eu[oke]], 'v': newi[ev[oke]], 'len_m': np.array(el, np.float32)[oke],
                          'kind': np.array(ek, np.int8)[oke], 'oneway': eo[oke], 'nsig': np.array(es, np.int16)[oke]})
    os.makedirs(OUT, exist_ok=True)
    for df, name in ((nodes, 'nodes'), (edges, 'edges')):
        p = os.path.join(OUT, f'{name}.parquet')
        df.to_parquet(p + '.tmp', index=False)
        os.replace(p + '.tmp', p)
    km = edges.groupby('kind')['len_m'].sum() / 1000
    names = {1: '자전거길', 2: '차도', 3: '끌고 걷기', 4: '횡단보도', 5: '큰길 차도'}
    lines = [f'만든 때 {time.strftime("%Y-%m-%d %H:%M")}, scripts/taxi/build_bike_graph.py',
             f'OSM 길 {len(h.ways):,}, 신호 노드 {len(h.sig):,} → 줄인 노드 {len(nlon):,}, 간선 {len(eu):,}',
             f'가장 큰 강연결 요소: 노드 {len(nodes):,}({okn.mean():.1%}), 간선 {len(edges):,}({oke.mean():.1%}), 연결 요소 수 {ncomp:,}',
             '종류별 길이(km): ' + ', '.join(f'{names[k]} {v:,.0f}' for k, v in km.items()),
             f'일방통행 간선 {int((edges.oneway == 1).sum()):,}, 신호 노드(남은 것) {int(nodes.sig.sum()):,}, 사이 신호 {int(edges.nsig.sum()):,}',
             ovl,
             f'{time.time() - t0:.0f}초']
    open(os.path.join(OUT, '_README.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
