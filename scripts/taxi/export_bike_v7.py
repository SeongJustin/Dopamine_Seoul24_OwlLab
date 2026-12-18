# -*- coding: utf-8 -*-
"""막차계산기 따릉이 자료(data/v7) 내보내기

입력: 02_가공데이터/택시_따릉이/bike_graph/(build_bike_graph.py), bike_avail/p_station_slot.parquet(bike_avail_b0.py),
      01_원천데이터/실시간_도시데이터/<밤>_밤*/따릉이_*.csv(대여소 좌표와 이름: 가장 최근 밤),
      03_결과물/3단계_막차계산기/data/walk.bin.gz, walk_meta.json, transit.json.gz(읽기만)
하는 일
  1) 대여소 → 걷는 길 노드(지상, 가장 가까운 것), 자전거 길 노드(가장 가까운 것, 100m 안)
  2) 대여소 → 대여소 자전거 시간: 자전거 길에서 시간 다익스트라(자전거길 15km/h, 차도 13km/h, 큰길 차도 11km/h, 끌고 걷기 1.2m/s,
     횡단보도 1.2m/s + 30초, 탐 간선으로 신호 노드에 들어갈 때 30초), 상한 = 시간 30분(1,800초) 그리고 가장 짧은 길 7km
     (길이는 화면용으로 가장 짧은 길 거리를 씀: 시간이 가장 짧은 길의 길이와 조금 다를 수 있음)
  3) 정류소 ↔ 대여소 걷기: 정류소 걷는 길 노드(역은 출입구마다, 승강장 시간 포함)에서 걷기 5분(300초) 안, 정류소마다 가까운 순 4곳
  4) 대여소 × 20분 칸(22:30~05:30, 22칸) × 밤 유형(he, wd): 자전거 2대 이상 있을 확률 × 255 (B0 층 모형)
출력: 03_결과물/3단계_막차계산기/data/v7/bike.bin.gz + bike_meta.json(대여소 이름과 번호)
  배열: bsx, bsy(int32 대여소 경위도 × 1e6), bsw(int32 걷는 길 노드), bswd(float32 대여소 ↔ 걷는 노드 m),
        bbo(int32 [B + 1] CSR), bbd(int32 도착 대여소), bbt(uint16 초), bbm(uint16 m),
        sbo(int32 [S + 1] CSR), sbs(int32 대여소), sbt(uint16 걷기 초),
        bav(uint8 [B × 22 × 2] 확률 × 255, 순서 [대여소][칸][he=0, wd=1])
CPU 한 프로세스. 몇 분.
"""
import glob, gzip, heapq, json, os, time
import numpy as np, pandas as pd
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
BG = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'bike_graph')
AV = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'bike_avail', 'p_station_slot.parquet')
CITY = os.path.join(BASE, '01_원천데이터', '실시간_도시데이터')
APPD = os.path.join(BASE, '03_결과물', '3단계_막차계산기', 'data')
OUTD = os.path.join(APPD, 'v7')
SPEED, CROSS_WAIT = 1.2, 30
V_KIND = {1: 15 / 3.6, 2: 13 / 3.6, 3: 1.2, 4: 1.2, 5: 11 / 3.6}
SIG_WAIT, T_CAP, L_CAP = 30.0, 1800.0, 7000.0
STOP_WALK, STOP_K, NSLOT = 300.0, 4, 22
LAT0 = 37.55
KX, KY = 111320 * np.cos(np.radians(LAT0)), 110540


def night_counts():
    """밤 기록 수(밤 유형별): 밤 n의 n+1이 토, 일 또는 공휴일이면 he(bike_avail_b0.py와 같은 규칙)"""
    import datetime as dt
    h = pd.read_csv(os.path.join(BASE, '01_원천데이터', '달력_특일', '특일_공휴일_2024_2027.csv'), dtype=str, encoding='utf-8-sig')
    hol = set(h.loc[h['isHoliday'] == 'Y', 'locdate'].str[:8])
    out = {'he': 0, 'wd': 0}
    for d in sorted({os.path.basename(os.path.dirname(x))[:8] for x in glob.glob(os.path.join(CITY, '*_밤*', '따릉이_*.csv'))}):
        n1 = dt.datetime.strptime(d, '%Y%m%d').date() + dt.timedelta(days=1)
        out['he' if (n1.weekday() >= 5 or n1.strftime('%Y%m%d') in hol) else 'wd'] += 1
    return out


def walk_graph():
    meta = json.load(open(os.path.join(APPD, 'walk_meta.json'), encoding='utf-8'))
    raw = gzip.open(os.path.join(APPD, 'walk.bin.gz')).read()
    A = {nm: np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder('<'), count=n, offset=o) for nm, dt, o, n in meta['arrays']}
    wt = (A['elen'] / SPEED + np.where(A['eflag'] & 4, CROSS_WAIT, 0)).astype(np.float64)
    return A, wt


def main():
    t0 = time.time()
    # 대여소(가장 최근 밤 파일의 마지막 관측)
    f = sorted(glob.glob(os.path.join(CITY, '*_밤*', '따릉이_*.csv')))[-1]
    st = pd.read_csv(f, encoding='utf-8-sig').drop_duplicates('stationId', keep='last')
    av = pd.read_parquet(AV)
    st = st[st.stationId.isin(av.stationId.unique())].sort_values('stationId').reset_index(drop=True)
    B = len(st)
    slon, slat = st.stationLongitude.values.astype(float), st.stationLatitude.values.astype(float)
    # 걷는 길
    A, wt = walk_graph()
    nx, ny = A['nx'] / 1e6, A['ny'] / 1e6
    ground = np.zeros(nx.size, bool)
    okw = (A['eflag'] & 32) == 0
    ground[A['eu'][okw]] = True; ground[A['ev'][okw]] = True
    gi = np.flatnonzero(ground)
    d, j = cKDTree(np.c_[nx[gi] * KX, ny[gi] * KY]).query(np.c_[slon * KX, slat * KY])
    bsw, bswd = gi[j].astype(np.int32), d.astype(np.float32)
    # 자전거 길
    N = pd.read_parquet(os.path.join(BG, 'nodes.parquet'))
    E = pd.read_parquet(os.path.join(BG, 'edges.parquet'))
    db, jb = cKDTree(np.c_[N.lon.values * KX, N.lat.values * KY]).query(np.c_[slon * KX, slat * KY])
    bnode = jb.astype(np.int64)
    far = db > 100
    print(f'대여소 {B:,}, 걷는 노드 거리 중앙값 {np.median(bswd):.0f}m, 자전거 노드 100m 밖 {int(far.sum())}곳, {time.time() - t0:.0f}초', flush=True)
    sig = N.sig.values.astype(bool)
    u, v, L, k, ow = E.u.values, E.v.values, E.len_m.values.astype(float), E.kind.values, E.oneway.values
    tt = L / np.vectorize(V_KIND.get)(k) + np.where(k == 4, CROSS_WAIT, 0)
    ride = np.isin(k, (1, 2, 5))
    fwd_t = tt + np.where(ride & sig[v], SIG_WAIT, 0)
    bwd_t = tt + np.where(ride & sig[u], SIG_WAIT, 0)
    two = ow == 0
    rows = np.r_[u, v[two]]; cols = np.r_[v, u[two]]
    nn = len(N)
    # 중복 간선(같은 노드 쌍)은 sum이 아니라 min으로 합침
    def min_csr(r, c, w):
        o = np.lexsort((w, c, r))
        r, c, w = r[o], c[o], w[o]
        keep = np.r_[True, (r[1:] != r[:-1]) | (c[1:] != c[:-1])]
        return sp.csr_matrix((w[keep], (r[keep], c[keep])), shape=(nn, nn))
    Gt = min_csr(rows, cols, np.r_[fwd_t, bwd_t[two]])
    Gl = min_csr(rows, cols, np.r_[L, L[two]])
    ok_src = ~far
    bbo, bbd, bbt, bbm = [0], [], [], []
    BATCH = 64
    res_t = np.full((B, B), np.inf, np.float32); res_l = np.full((B, B), np.inf, np.float32)
    idx = np.flatnonzero(ok_src)
    for b0 in range(0, len(idx), BATCH):
        bi = idx[b0:b0 + BATCH]
        Dt = dijkstra(Gt, directed=True, indices=bnode[bi], limit=T_CAP)
        Dl = dijkstra(Gl, directed=True, indices=bnode[bi], limit=L_CAP)
        res_t[bi] = Dt[:, bnode]; res_l[bi] = Dl[:, bnode]
        if b0 // BATCH % 10 == 0:
            print(f'  {b0 + len(bi):,}/{len(idx):,}, {time.time() - t0:.0f}초', flush=True)
    res_t[:, far] = np.inf
    for a in range(B):
        ok = np.isfinite(res_t[a]) & np.isfinite(res_l[a]) & (np.arange(B) != a)
        dd = np.flatnonzero(ok)
        bbd += dd.tolist(); bbt += np.round(res_t[a, dd]).astype(int).tolist(); bbm += np.round(res_l[a, dd]).astype(int).tolist()
        bbo.append(len(bbd))
    print(f'대여소 쌍 {len(bbd):,}(대여소마다 평균 {len(bbd) / B:.0f}곳), {time.time() - t0:.0f}초', flush=True)
    # 정류소 ↔ 대여소 걷기
    T = json.load(gzip.open(os.path.join(APPD, 'transit.json.gz')))
    aoff, adj, eu, ev = A['aoff'], A['adj'], A['eu'], A['ev']
    st_at = {}
    for b in range(B):
        st_at.setdefault(int(bsw[b]), []).append(b)
    sbo, sbs, sbt = [0], [], []
    for s, stp in enumerate(T['stops']):
        srcs = []
        if stp[3] in (1, 2):
            if stp[5] >= 0:
                srcs.append((stp[5], stp[6] / SPEED))
        else:
            g = T['stations'][stp[7]] if stp[7] >= 0 else None
            if g and g['ent']:
                srcs += [(e[3], 240.0 if e[4] else 180.0) for e in g['ent']]
            elif stp[5] >= 0:
                srcs.append((stp[5], 240 + stp[6] / SPEED))
        best = {}
        if srcs:
            base = min(a for _, a in srcs)
            dist, h = {}, []
            for n, a in srcs:
                if a < dist.get(n, 1e18):
                    dist[n] = a; heapq.heappush(h, (a, n))
            while h:
                dcur, n = heapq.heappop(h)
                if dcur > dist.get(n, 1e18):
                    continue
                for b in st_at.get(n, ()):
                    w = dcur + bswd[b] / SPEED
                    if w - base <= STOP_WALK + 240 and w < best.get(b, 1e18):
                        best[b] = w
                for kk in range(aoff[n], aoff[n + 1]):
                    e = adj[kk]
                    m = ev[e] if eu[e] == n else eu[e]
                    nd = dcur + wt[e]
                    if nd - base <= STOP_WALK and nd < dist.get(m, 1e18):
                        dist[m] = nd; heapq.heappush(h, (nd, m))
        items = sorted(best.items(), key=lambda kv: kv[1])[:STOP_K]
        sbs += [b for b, _ in items]; sbt += [int(min(round(w), 65535)) for _, w in items]
        sbo.append(len(sbs))
    print(f'정류소 ↔ 대여소 항목 {len(sbs):,}(대여소가 있는 정류소 {sum(1 for a, b in zip(sbo, sbo[1:]) if b > a):,}/{len(T["stops"]):,}), {time.time() - t0:.0f}초', flush=True)
    # 확률
    sid = {s: i for i, s in enumerate(st.stationId.values)}
    bav = np.zeros((B, NSLOT, 2), np.uint8)
    a2 = av[av.stationId.isin(sid)]
    bav[a2.stationId.map(sid).values, a2.slot.values, np.where(a2.ntype.values == 'he', 0, 1)] = np.round(a2.p_ge2.values * 255).astype(np.uint8)
    arrays = [('bsx', np.round(slon * 1e6).astype('<i4')), ('bsy', np.round(slat * 1e6).astype('<i4')), ('bsw', bsw.astype('<i4')),
              ('bswd', bswd.astype('<f4')), ('bbo', np.array(bbo, '<i4')), ('bbd', np.array(bbd, '<i4')),
              ('bbt', np.clip(bbt, 0, 65535).astype('<u2')), ('bbm', np.clip(bbm, 0, 65535).astype('<u2')),
              ('sbo', np.array(sbo, '<i4')), ('sbs', np.array(sbs, '<i4')), ('sbt', np.array(sbt, '<u2')), ('bav', bav.reshape(-1))]
    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'script': 'scripts/taxi/export_bike_v7.py', 'B': B, 'S': len(T['stops']),
            'names': st.stationName.astype(str).tolist(), 'ids': st.stationId.astype(str).tolist(), 'slots': NSLOT, 'slot0': '22:30', 'slotMin': 20,
            'ntypes': ['he', 'wd'], 'avail': 'P(자전거 2대 이상) B0 층 모형(bike_avail_b0.py) — 밤 기록 ' + ', '.join(sorted({os.path.basename(os.path.dirname(x)) for x in glob.glob(os.path.join(CITY, "*_밤*", "따릉이_*.csv"))})),
            'nights': night_counts(), 'speeds': {'자전거길': 15, '차도': 13, '큰길 차도': 11, '끌고 걷기 m/s': 1.2}, 'capSec': T_CAP, 'capM': L_CAP, 'stopWalkMax': STOP_WALK, 'arrays': []}
    os.makedirs(OUTD, exist_ok=True)
    off, parts = 0, []
    DT = {np.dtype('<i4'): 'int32', np.dtype('<f4'): 'float32', np.dtype(np.uint8): 'uint8', np.dtype('<u2'): 'uint16'}
    for nm, a in arrays:
        a = np.ascontiguousarray(a)
        pad = (-off) % 8
        parts.append(b'\0' * pad); off += pad
        meta['arrays'].append([nm, DT[a.dtype], off, int(a.size)])
        parts.append(a.tobytes()); off += a.nbytes
    with gzip.open(os.path.join(OUTD, 'bike.bin.gz.tmp'), 'wb', compresslevel=9) as fh:
        for p in parts:
            fh.write(p)
    os.replace(os.path.join(OUTD, 'bike.bin.gz.tmp'), os.path.join(OUTD, 'bike.bin.gz'))
    json.dump(meta, open(os.path.join(OUTD, 'bike_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(f'bike.bin {off / 1e6:.1f}MB(풀었을 때), gz {os.path.getsize(os.path.join(OUTD, "bike.bin.gz")) / 1e6:.1f}MB, {time.time() - t0:.0f}초')


if __name__ == '__main__':
    main()
