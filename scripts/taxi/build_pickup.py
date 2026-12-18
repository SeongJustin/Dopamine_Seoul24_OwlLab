# -*- coding: utf-8 -*-
"""택시 승하차점: 걷는 길 노드 → 차도 링크 위 점

규칙
  - 차도: car_graph/edges.parquet(build_car_graph.py, 가장 큰 강연결 요소 + 나가는 쪽과 들어오는 쪽)의 링크 중 승하차를 허용하는 것만.
    뺌: ROAD_RANK 101, 102(고속국도, 도시고속도로), ROAD_TYPE 001, 002, 004(고가, 지하, 터널 등), CONNECT=1(연결로, 램프),
        REST_VEH=5(자동차전용), 제한속도 70km/h 이상.
    버스전용차로: gpkg '밤_버스전용' = 예는 모두 '중앙' 버스전용차로(24시간)라 길가 승하차를 막지 않음 → 빼지 않음.
      가로변 버스전용차로는 '밤_버스전용' = 아니오(밤에는 운영 안 함).
  - 걷는 노드: walk.bin(막차계산기 걷는 길 그래프) 노드 가운데 계단과 통로(2), 지하와 터널(32), 건물 안(128)이 아닌 걷는 조각에 붙은 노드.
  - 승차점 = 걷는 노드에서 30m 안의 허용 링크 위 가장 가까운 점. 걷는 노드가 링크 진행 방향 오른쪽(우측 통행)일 때만 씀.
    노드가 링크 선에서 3m 안이면(차도 가운데 줄 위나 좁은 길) 방향을 따지지 않음.
    반대 차로는 걷는 길(횡단보도)로 건너가 그쪽 노드에서 타므로 따로 두지 않음.
  - 하차점도 같은 표를 씀(오른쪽에 내림).
출력: 02_가공데이터/택시_따릉이/car_graph/pickup.parquet  walk_node, edge(edges.parquet 행 번호), t(링크 시작부터의 길이 비율 0~1), dist_m
      같은 폴더 _README_pickup.txt
"""
import gzip, json, os, struct, time
import numpy as np, pandas as pd, sqlite3
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
GPKG = os.path.join(BASE, '02_가공데이터', '지도_도로망', '서울_도로망.gpkg')
CARG = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'car_graph')
APPD = os.path.join(BASE, '03_결과물', '3단계_막차계산기', 'data')
R_M, CENTER_M, SEG_M = 30.0, 3.0, 20.0
LON0, LAT0 = 126.98, 37.55
KX, KY = 111320.0 * np.cos(np.radians(LAT0)), 110574.0


def proj(lon, lat):
    return (np.asarray(lon) - LON0) * KX, (np.asarray(lat) - LAT0) * KY


def gpkg_lines(blob):
    """GeoPackage LineString / MultiLineString → [[(x, y), ...], ...]"""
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
            xy = [(pts[i * dim], pts[i * dim + 1]) for i in range(n)]
            return [xy], off + 9 + 8 * n * dim
        if base == 5:
            m = struct.unpack_from(bo + 'I', w, off + 5)[0]
            out, o = [], off + 9
            for _ in range(m):
                ls, o = one(o)
                out += ls
            return out, o
        raise ValueError(f'WKB 형 {t}')
    return one(0)[0]


def walk_nodes():
    meta = json.load(open(os.path.join(APPD, 'walk_meta.json'), encoding='utf-8'))
    raw = gzip.open(os.path.join(APPD, 'walk.bin.gz')).read()
    A = {nm: np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder('<'), count=n, offset=o) for nm, dt, o, n in meta['arrays']}
    ok = (A['eflag'] & (2 | 32 | 128)) == 0
    elig = np.zeros(meta['N'], bool)
    elig[A['eu'][ok]] = True
    elig[A['ev'][ok]] = True
    return A['nx'] / 1e6, A['ny'] / 1e6, elig


def main():
    t0 = time.time()
    E = pd.read_parquet(os.path.join(CARG, 'edges.parquet'), columns=['link_id', 'len_m'])
    c = sqlite3.connect(GPKG)
    L = pd.read_sql('select LINK_ID, geom, ROAD_RANK, ROAD_TYPE, CONNECT, REST_VEH, "제한속도" as vmax from "링크_전체"', c)
    L = L.set_index('LINK_ID').reindex(E['link_id'].astype(str).values)
    assert L['geom'].notna().all(), '차도 그래프 링크가 gpkg에 없음'
    vmax = pd.to_numeric(L['vmax'], errors='coerce').fillna(30).values
    bad = (L['ROAD_RANK'].isin(['101', '102']).values | L['ROAD_TYPE'].isin(['001', '002', '004']).values
           | (L['CONNECT'].values == '1') | (L['REST_VEH'].values == '5') | (vmax >= 70))
    allowed = np.flatnonzero(~bad)
    # 링크 선 → 짧은 조각(≤ 20m)
    sx0, sy0, sx1, sy1, sedge, sl0 = [], [], [], [], [], []
    glen = np.zeros(len(E))
    first = None
    for ei in allowed:
        lines = gpkg_lines(L['geom'].values[ei])
        acc = 0.0
        for ln in lines:
            a = np.asarray(ln, float)
            if first is None:
                first = a[0]
            x, y = proj(a[:, 0], a[:, 1])
            for k in range(len(a) - 1):
                dx, dy = x[k + 1] - x[k], y[k + 1] - y[k]
                d = float(np.hypot(dx, dy))
                if d == 0:
                    continue
                m = max(1, int(np.ceil(d / SEG_M)))
                for j in range(m):
                    sx0.append(x[k] + dx * j / m); sy0.append(y[k] + dy * j / m)
                    sx1.append(x[k] + dx * (j + 1) / m); sy1.append(y[k] + dy * (j + 1) / m)
                    sedge.append(ei); sl0.append(acc + d * j / m)
                acc += d
        glen[ei] = acc
    assert 124 < first[0] < 132 and 33 < first[1] < 39, f'gpkg 좌표가 경위도가 아님: {first}'
    sx0, sy0, sx1, sy1 = map(np.array, (sx0, sy0, sx1, sy1))
    sedge, sl0 = np.array(sedge, np.int32), np.array(sl0)
    print(f'허용 링크 {len(allowed):,}/{len(E):,}, 조각 {len(sedge):,}, {time.time() - t0:.0f}초', flush=True)

    lon, lat, elig = walk_nodes()
    wi = np.flatnonzero(elig)
    px, py = proj(lon[wi], lat[wi])
    tree = cKDTree(np.c_[(sx0 + sx1) / 2, (sy0 + sy1) / 2])
    K = 12
    _, jj = tree.query(np.c_[px, py], k=K, distance_upper_bound=R_M + SEG_M / 2 + 1)
    has = jj < len(sedge)
    jj = np.where(has, jj, 0)
    ax, ay, bx, by = sx0[jj], sy0[jj], sx1[jj], sy1[jj]
    vx, vy = bx - ax, by - ay
    wx, wy = px[:, None] - ax, py[:, None] - ay
    L2 = vx * vx + vy * vy
    u = np.clip((wx * vx + wy * vy) / L2, 0, 1)
    qx, qy = ax + u * vx, ay + u * vy
    dist = np.hypot(px[:, None] - qx, py[:, None] - qy)
    cross = vx * wy - vy * wx                      # > 0 왼쪽, < 0 오른쪽(x 동, y 북)
    ok = has & (dist <= R_M) & ((cross < 0) | (dist <= CENTER_M))
    dist_ok = np.where(ok, dist, np.inf)
    best = dist_ok.argmin(axis=1)
    rows = np.flatnonzero(np.isfinite(dist_ok[np.arange(len(wi)), best]))
    bj = jj[rows, best[rows]]
    seg_len = np.sqrt(L2[rows, best[rows]])
    along = sl0[bj] + u[rows, best[rows]] * seg_len
    eidx = sedge[bj]
    tfrac = np.clip(along / np.maximum(glen[eidx], 1e-6), 0, 1)
    P = pd.DataFrame({'walk_node': wi[rows].astype(np.int32), 'edge': eidx.astype(np.int32),
                      't': tfrac.astype(np.float32), 'dist_m': dist[rows, best[rows]].astype(np.float32)})
    out = os.path.join(CARG, 'pickup.parquet')
    P.to_parquet(out + '.tmp', index=False)
    os.replace(out + '.tmp', out)
    rk = L['ROAD_RANK'].values[P['edge'].values]
    ne = P['edge'].nunique()
    lines = [f'만든 때 {time.strftime("%Y-%m-%d %H:%M")}, scripts/taxi/build_pickup.py',
             f'허용 링크 {len(allowed):,}/{len(E):,}(뺀 것: 고속국도, 도시고속도로, 고가, 지하, 터널, 연결로, 자동차전용, 제한속도 70 이상)',
             f'걷는 노드 {len(lon):,} 중 지상 걷는 조각 노드 {len(wi):,} → 승하차점 있는 노드 {len(P):,}({len(P) / len(wi):.1%}), 쓰인 링크 {ne:,}({ne / len(allowed):.1%})',
             f'거리 중앙값 {P.dist_m.median():.1f}m, 3m 안(방향 안 따짐) {(P.dist_m <= CENTER_M).mean():.1%}',
             '도로 등급별 승하차점 노드: ' + ', '.join(f'{k} {v:,}' for k, v in pd.Series(rk).value_counts().sort_index().items()),
             f'{time.time() - t0:.0f}초']
    open(os.path.join(CARG, '_README_pickup.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
