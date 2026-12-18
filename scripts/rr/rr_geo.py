"""구간(정류소 a→b)마다 실제 도로선 만들기

- 노선 도로 경로: 01_원천데이터/노선정류소/일반노선_경로/노선경로.csv(일반 노선 경로 API) + data.go.kr-15000193_N노선_경로좌표(N노선)
- 노선마다 정류소 순서를 도로 꺾은선에 차례로(앞으로만) 투영 → 이어진 두 정류소 사이 꺾은선 = 그 구간의 도로선
- 같은 구간을 여러 노선이 지나면 가장 짧은 도로선을 씀(곧장 가는 노선이 있으면 새 노선도 그 길로 갈 수 있음; 같으면 간선 → N → 지선 순)
- 구간마다: 도로 길이 L, 직선 길이 S, 들어올 때 방향(끝 40m) 및 나갈 때 방향(처음 40m), 구간 안 되돌기(꺾은선이 150도 넘게 돌아 들어온 길 80m 안으로 옴)
- 고리 및 유턴 구간(uedge)은 끝 둘레에서만 쓰게 함:
    유턴 = 처음 100m 방향과 끝 100m 방향이 135도 넘게 반대 + 끝이 처음 방향 앞쪽으로 가지 않음(0.3) + 도로 − 직선 ≥ 150m
    고리 = 도로 ≥ 2.5 × 직선 이고 도로 − 직선 ≥ 300m(블록 한 바퀴). 다리 램프처럼 90도 안팎으로 꺾는 구간은 빠짐
결과: data/edge_geo.pkl {(a, b): {pts, L, S, h_in, h_out, uedge, route}}
사용: python3 rr_geo.py
"""
import os, sys, pickle, math
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rrcfg

CS = math.cos(math.radians(37.55))
MXY = np.array([111320.0 * CS, 110540.0])
RAW = rrcfg.RAW
G1 = os.path.join(RAW, '노선정류소', '일반노선_경로', '노선경로.csv')
G2 = os.path.join(RAW, '노선정류소', 'data.go.kr-15000193_N노선_경로좌표_20261128.csv')
PRI = {'간선': 0, 'N': 1, '지선': 2, '순환': 3}


def unit(v):
    d = float(np.hypot(*v))
    return v / d if d > 0 else np.array([np.nan, np.nan])


def end_heading(P, back=True, span=40.0):
    """꺾은선 P의 끝(back=True)으로 들어오는 방향 / 처음에서 나가는 방향(span m 구간)"""
    if len(P) < 2:
        return np.array([np.nan, np.nan])
    if back:
        Q = P[::-1]
        acc, j = 0.0, 1
        while j < len(Q) and acc < span:
            acc += float(np.hypot(*(Q[j] - Q[j - 1]))); j += 1
        return unit(Q[0] - Q[min(j, len(Q) - 1)])
    acc, j = 0.0, 1
    while j < len(P) and acc < span:
        acc += float(np.hypot(*(P[j] - P[j - 1]))); j += 1
    return unit(P[min(j, len(P) - 1)] - P[0])


def main():
    g1 = pd.read_csv(G1, encoding='utf-8-sig')[['route_id', 'route_nm', 'route_type', 'no', 'gpsX', 'gpsY']]
    g2 = pd.read_csv(G2, encoding='utf-8-sig').rename(columns={'노선ID': 'route_id', '노선': 'route_nm'})
    g2['route_type'] = 'N'
    G = pd.concat([g1, g2[['route_id', 'route_nm', 'route_type', 'no', 'gpsX', 'gpsY']]], ignore_index=True)
    G['x'] = G.gpsX * MXY[0]; G['y'] = G.gpsY * MXY[1]
    geo = {int(r): g.sort_values('no')[['x', 'y']].values for r, g in G.groupby('route_id')}
    rtype = dict(zip(G.route_id.astype(int), G.route_type.astype(str)))
    S = pd.read_parquet(os.path.join(rrcfg.RRD, 'stops.parquet'))
    xy = {int(n): np.array([x * MXY[0], y * MXY[1]]) for n, x, y in zip(S.node_id, S.lon, S.lat)}
    Q = pd.read_parquet(os.path.join(rrcfg.RRD, 'route_seq.parquet')).sort_values(['route_id', 'seq'])
    edges, st = {}, {'노선': 0, '정류소 투영 성공': 0, '실패': 0}
    for rid, g in Q.groupby('route_id', sort=True):
        rid = int(rid)
        if rid not in geo or len(geo[rid]) < 3:
            continue
        Pg = geo[rid]
        C = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Pg, axis=0).T))]
        seq = [int(s) for s in g.node_id.values]
        nm = str(g.route_nm.iloc[0])
        st['노선'] += 1
        prev, pos = 0, []
        for k, s in enumerate(seq):
            if s not in xy:
                pos.append(None); continue
            p = xy[s]
            dd = float(np.hypot(*(p - xy[seq[k - 1]]))) if k and seq[k - 1] in xy else 1000.0
            lim = C[prev] + (2000.0 if k == 0 else max(3000.0, 4.0 * dd))
            j1 = min(len(Pg) - 1, max(prev + 1, int(np.searchsorted(C, lim, side='right'))))
            A = Pg[prev:j1]; B = Pg[prev + 1:j1 + 1]
            AB = B - A; L2 = np.maximum((AB ** 2).sum(1), 1e-9)
            t = np.clip(((p - A) * AB).sum(1) / L2, 0, 1)
            pr = A + t[:, None] * AB
            d = np.hypot(*(pr - p).T)
            j = int(np.argmin(d))
            if d[j] <= 60.0:
                jj = prev + j
                pos.append((jj, pr[j], C[jj] + t[j] * math.sqrt(L2[j])))
                prev = jj
                st['정류소 투영 성공'] += 1
            else:
                pos.append(None); st['실패'] += 1
        pri = PRI.get(rtype.get(rid, ''), 9)
        for k in range(len(seq) - 1):
            a, b = seq[k], seq[k + 1]
            if pos[k] is None or pos[k + 1] is None:
                continue
            (ja, pa, ca), (jb, pb, cb) = pos[k], pos[k + 1]
            if cb < ca:
                continue
            old = edges.get((a, b))
            if old is not None and (old['L'], old['pri']) <= (float(cb - ca), pri):   # 같은 구간은 가장 짧은 도로선(곧장 가는 노선이 있으면 그 길로 갈 수 있음)
                continue
            pts = np.vstack([pa[None], Pg[ja + 1:jb + 1], pb[None]])
            edges[(a, b)] = {'pts': pts, 'L': float(cb - ca), 'route': nm, 'pri': pri}
    for (a, b), e in edges.items():
        P = e['pts']
        e['S'] = float(np.hypot(*(xy[b] - xy[a])))
        e['h_in'] = end_heading(P, back=True)
        e['h_out'] = end_heading(P, back=False)
        hs, he = end_heading(P, back=False, span=100.0), end_heading(P, back=True, span=100.0)
        disp = xy[b] - xy[a]
        dn = float(np.hypot(*disp))
        cosv = float(hs @ he) if np.isfinite(hs).all() and np.isfinite(he).all() else 1.0
        ahead = float(disp @ hs) / dn if dn > 0 and np.isfinite(hs).all() else 1.0
        e['turn_deg'] = float(np.degrees(np.arccos(np.clip(cosv, -1, 1))))
        # 유턴: 처음 100m 방향과 끝 100m 방향이 135도 넘게 반대이고, 끝이 처음 방향 앞쪽으로 멀리 가지 않았으며 도로가 직선보다 150m 넘게 김
        # 고리: 도로가 직선의 2.5배 넘고 300m 넘게 김(블록 한 바퀴 등). 다리 램프(90도 안팎)는 빠짐
        e['uturn'] = bool(e['L'] - e['S'] >= 150.0 and cosv < math.cos(math.radians(135.0)) and ahead < 0.3)
        e['loop'] = bool(e['L'] >= 2.5 * e['S'] and e['L'] - e['S'] >= 300.0)
        e['uedge'] = e['uturn'] or e['loop']
    pickle.dump(edges, open(os.path.join(rrcfg.RRD, 'edge_geo.pkl'), 'wb'))
    n_u = sum(e['uedge'] for e in edges.values())
    print(st, '| 도로선 있는 구간', len(edges), '| 고리, 유턴 구간', n_u)


if __name__ == '__main__':
    main()
