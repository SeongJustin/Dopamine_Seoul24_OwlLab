# -*- coding: utf-8 -*-
"""막차계산기 택시 자료(data/v7) 내보내기

입력: 02_가공데이터/택시_따릉이/car_graph/(nodes, edges, pickup.parquet: build_car_graph.py, build_pickup.py)
      03_결과물/3단계_막차계산기/data/walk.bin.gz, walk_meta.json, transit.json.gz(정류소 → 걷는 길 노드, 읽기만)
출력: 03_결과물/3단계_막차계산기/data/v7/car.bin.gz + car_meta.json
  배열(모두 little-endian)
    nx, ny        int32  노드 경위도 × 1e6
    eu, ev        int32  링크 시작 노드, 끝 노드
    elen          float32 링크 길이(m)
    espd          uint8  [E × 18] 속도(km/h × 2): 휴일 전날 밤 21, 22, 23, 0, 1, 2, 3, 4, 5시, 이어서 평일 밤 같은 순서(B0, 8주 중앙값)
    pkn, pke      int32  승하차점: 걷는 길 노드 → 차도 링크(출발지와 도착지 근처 승하차, build_pickup.py 규칙)
    pkt           uint8  링크 시작에서의 비율 × 255
    sco           int32  [S + 1] 정류소별 승하차 링크 목록의 시작(CSR)
    sce           int32  정류소 근처 승하차 링크
    sct           uint8  그 링크 위 비율 × 255
    scs           uint16 정류소 ↔ 승하차점 걷기(초, 역은 승강장 ↔ 출입구 시간 포함)
  정류소 ↔ 승하차점: 정류소의 걷는 길 노드(역은 출입구마다)에서 걷기 4분(240초) 안의 승하차점, 링크마다 가장 가까운 것, 정류소마다 가까운 순 6개까지.
CPU 한 프로세스.
"""
import gzip, heapq, json, os, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
CARG = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'car_graph')
APPD = os.path.join(BASE, '03_결과물', '3단계_막차계산기', 'data')
OUTD = os.path.join(APPD, 'v7')
SPEED, CROSS_WAIT = 1.2, 30          # engine.js와 같음
WALK_MAX, KMAX = 240.0, 6
HOURS = [21, 22, 23, 0, 1, 2, 3, 4, 5]


def walk_graph():
    meta = json.load(open(os.path.join(APPD, 'walk_meta.json'), encoding='utf-8'))
    raw = gzip.open(os.path.join(APPD, 'walk.bin.gz')).read()
    A = {nm: np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder('<'), count=n, offset=o) for nm, dt, o, n in meta['arrays']}
    tm = A['elen'] / SPEED + np.where(A['eflag'] & 4, CROSS_WAIT, 0)
    return A, tm.astype(np.float64)


def stop_access(T):
    """engine.js load()의 TR.access와 같은 규칙: 정류소 → [(걷는 길 노드, 덧붙는 초)]"""
    out = []
    for s, st in enumerate(T['stops']):
        acc = []
        if st[3] in (1, 2):
            if st[5] >= 0:
                acc.append((st[5], st[6] / SPEED))
        else:
            g = T['stations'][st[7]] if st[7] >= 0 else None
            if g and g['ent']:
                acc += [(e[3], 240.0 if e[4] else 180.0) for e in g['ent']]
            elif st[5] >= 0:
                acc.append((st[5], 240 + st[6] / SPEED))
        out.append(acc)
    return out


def main():
    t0 = time.time()
    nodes = pd.read_parquet(os.path.join(CARG, 'nodes.parquet'))
    E = pd.read_parquet(os.path.join(CARG, 'edges.parquet'))
    P = pd.read_parquet(os.path.join(CARG, 'pickup.parquet'))
    vcols = [f'v_{t}_{h:02d}' for t in ('he', 'wd') for h in HOURS]
    spd = np.clip(np.round(E[vcols].to_numpy(np.float32) * 2), 2, 255).astype(np.uint8)
    A, wt = walk_graph()
    aoff, adj, eu, ev = A['aoff'], A['adj'], A['eu'], A['ev']
    T = json.load(gzip.open(os.path.join(APPD, 'transit.json.gz')))
    acc = stop_access(T)
    pk_edge = np.full(A['nx'].size, -1, np.int64)
    pk_edge[P.walk_node.values] = np.arange(len(P))
    pk_e, pk_t = P.edge.values, P.t.values
    # 정류소마다 걷기 다익스트라(240초)
    sco, sce, sct, scs = [0], [], [], []
    nstop_with = 0
    for s, srcs in enumerate(acc):
        best = {}
        if srcs:
            base = min(a for _, a in srcs)
            dist = {}
            h = []
            for n, add in srcs:
                if add < dist.get(n, 1e18):
                    dist[n] = add; heapq.heappush(h, (add, n))
            while h:
                d, n = heapq.heappop(h)
                if d > dist.get(n, 1e18) or d > WALK_MAX + 240:
                    continue
                j = pk_edge[n]
                if j >= 0:
                    e = int(pk_e[j])
                    if e not in best or d < best[e][1]:
                        best[e] = (float(pk_t[j]), d)
                for k in range(aoff[n], aoff[n + 1]):
                    e = adj[k]
                    m = ev[e] if eu[e] == n else eu[e]
                    nd = d + wt[e]
                    if nd < dist.get(m, 1e18) and nd - base <= WALK_MAX:
                        dist[m] = nd; heapq.heappush(h, (nd, m))
        items = sorted(best.items(), key=lambda kv: kv[1][1])[:KMAX]
        if items:
            nstop_with += 1
        for e, (tt, d) in items:
            sce.append(e); sct.append(int(round(tt * 255))); scs.append(int(min(round(d), 65535)))
        sco.append(len(sce))
    print(f'정류소 {len(acc):,} 중 승하차점 있음 {nstop_with:,}, 항목 {len(sce):,}, {time.time() - t0:.0f}초', flush=True)
    arrays = [('nx', np.round(nodes.lon.values * 1e6).astype('<i4')), ('ny', np.round(nodes.lat.values * 1e6).astype('<i4')),
              ('eu', E.u.values.astype('<i4')), ('ev', E.v.values.astype('<i4')), ('elen', E.len_m.values.astype('<f4')),
              ('espd', spd.reshape(-1)), ('pkn', P.walk_node.values.astype('<i4')), ('pke', P.edge.values.astype('<i4')),
              ('pkt', np.round(P.t.values * 255).astype(np.uint8)), ('sco', np.array(sco, '<i4')), ('sce', np.array(sce, '<i4')),
              ('sct', np.array(sct, np.uint8)), ('scs', np.array(scs, '<u2'))]
    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'script': 'scripts/taxi/export_car_v7.py', 'N': int(len(nodes)), 'E': int(len(E)),
            'hours': HOURS, 'ntypes': ['he', 'wd'], 'speedScale': 0.5, 'arrays': [],
            'speedSource': 'TOPIS 차량통행속도 B0(직전 8주 같은 밤 유형 중앙값, 2026-09-05~10-30 밤) + 관측 없는 링크는 도로 등급 및 차로 수 중앙값',
            'stopWalkMax': WALK_MAX, 'stopK': KMAX}
    os.makedirs(OUTD, exist_ok=True)
    off, parts = 0, []
    DT = {np.dtype('<i4'): 'int32', np.dtype('<f4'): 'float32', np.dtype(np.uint8): 'uint8', np.dtype('<u2'): 'uint16'}
    for nm, a in arrays:
        a = np.ascontiguousarray(a)
        pad = (-off) % 8
        parts.append(b'\0' * pad); off += pad
        meta['arrays'].append([nm, DT[a.dtype], off, int(a.size)])
        parts.append(a.tobytes()); off += a.nbytes
    with gzip.open(os.path.join(OUTD, 'car.bin.gz.tmp'), 'wb', compresslevel=9) as fh:
        for p in parts:
            fh.write(p)
    os.replace(os.path.join(OUTD, 'car.bin.gz.tmp'), os.path.join(OUTD, 'car.bin.gz'))
    json.dump(meta, open(os.path.join(OUTD, 'car_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'car.bin {off / 1e6:.1f}MB(풀었을 때), gz {os.path.getsize(os.path.join(OUTD, "car.bin.gz")) / 1e6:.1f}MB, {time.time() - t0:.0f}초')


if __name__ == '__main__':
    main()
