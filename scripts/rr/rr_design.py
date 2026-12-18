"""노선 재설계: 배차 간격 정하기와 망 비교 틀
- alloc_headways: 차량 수 F 안에서 노선별 배차 간격을 제곱근 규칙으로 정함
    기다림 비용 Σ_r w × B_r × h_r/2 를 Σ_r CT_r/h_r = F 아래에서 최소 → h_r ∝ √(CT_r / B_r)
    (B_r = 노선 승차, CT_r = 순환 시간 + 회차 대기). h는 [H_MIN, H_MAX]로 자름.
- solve: 배차 간격 → 평가 → 노선 승차 → 배차 간격 … 을 몇 번 되풀이(감쇠)해 맞춤
- Graph: 버스가 실제로 다니는 구간(마을버스만 다니는 구간 뺌)으로 방향 그래프, 정류소 사이 최단 시간 길
"""
import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
import pandas as pd
import rr_net as rn

H_MIN, H_MAX = 10.0, 40.0


def alloc_headways(cycle, board, fleet, hmin=H_MIN, hmax=H_MAX):
    cycle = np.asarray(cycle, float); B = np.maximum(np.asarray(board, float), 1.0)
    base = np.sqrt(cycle / B)
    lo, hi = 1e-6, 1e6
    for _ in range(100):                                  # λ를 이분 탐색: Σ CT/h(λ) = F
        lam = np.sqrt(lo * hi)
        h = np.clip(lam * base, hmin, hmax)
        veh = (cycle / h).sum()
        if veh > fleet:
            lo = lam
        else:
            hi = lam
    return np.clip(hi * base, hmin, hmax)


def solve(net, fleet, iters=4, damp=0.5, h0=None, weight=None):
    """배차 간격과 배정을 번갈아 맞춤. 돌려줌: (마지막 평가 ev, 배차 간격 h, 노선 승차 board, route_flows의 split)"""
    h = np.array(h0 if h0 is not None else [r.get('headway', 30.0) for r in net.routes], float)
    ev = None
    for it in range(iters):
        ev = rn.evaluate(net, h, detail=True)
        board, _ = rn.route_flows(net, ev, weight)
        hn = alloc_headways(net.cycle, board, fleet)
        h = np.exp(damp * np.log(hn) + (1 - damp) * np.log(h))
    ev = rn.evaluate(net, h, detail=True)
    board, split = rn.route_flows(net, ev, weight)
    return ev, h, board, split


NORTH_GU = {'11110', '11140', '11170', '11200', '11215', '11230', '11260', '11290', '11305', '11320', '11350', '11380', '11410', '11440'}
LONG_M = 1200.0       # 정류소 없이 이보다 긴 구간은 빼되, 한강 다리(남북을 건너는 구간)는 둠
CITY = ('간선', '지선', 'N', '순환')


class Graph:
    """정류소 방향 그래프(구간 밤 시간, 분). 마을버스만 다니는 구간은 뺌.
    stop_road=True면 더 뺌(버스는 정류장이 있는 길로 다녀야 하므로 강변북로를 지나는 구간 등을 제외):
      ① 시내버스(간선, 지선, N, 순환)가 하나도 안 다니는 구간(공항 및 광역버스만) ② 가상 정류소(강변북로 위 '(가상)' 점)를 지나는 구간
      ③ 정류소 없이 1.2km 넘게 가는 구간(고속화도로 및 자동차 전용도로로 보고): 단, 한강 남북을 건너는 다리 구간은 둠."""
    def __init__(self, data, drop_maeul=True, stop_road=True, turnback=None):
        E = pd.read_parquet(f'{rn.RR}/edges.parquet')
        if drop_maeul:
            E = E[~E.only_maeul]
        S = pd.read_parquet(f'{rn.RR}/stops.parquet')
        self.xy = {int(a): (float(x), float(y)) for a, x, y in zip(S.node_id, S.lon, S.lat)}
        if stop_road:
            nm = dict(zip(S.node_id.astype(int), S.name.astype(str)))
            gu = dict(zip(S.node_id.astype(int), S.dong.astype(str).str[:5]))
            city = E.rtypes.astype(str).apply(lambda t: any(c in t for c in CITY))
            virt = [('가상' in nm.get(int(a), '')) or ('가상' in nm.get(int(b), '')) for a, b in zip(E.a, E.b)]
            cross = [(gu.get(int(a), '') in NORTH_GU) != (gu.get(int(b), '') in NORTH_GU) for a, b in zip(E.a, E.b)]
            keep = city.values & ~np.array(virt) & ((E.dist_m.values <= LONG_M) | np.array(cross))
            self.dropped = {'공항, 광역만': int((~city).sum()), '가상 정류소': int(np.sum(virt)), '1.2km 넘는 구간(다리 빼고)': int(((E.dist_m.values > LONG_M) & ~np.array(cross)).sum())}
            E = E[keep]
        if turnback:   # 기존 노선이 방향을 뒤집는 구간(rr_turn)은 중간 길찾기에서 뺌: 새 노선은 두 끝에서만 방향을 바꿈
            tb = np.array([(int(a), int(b)) in turnback for a, b in zip(E.a, E.b)])
            self.dropped = dict(getattr(self, 'dropped', {}), **{'방향 뒤집는 구간(끝에서만 씀)': int(tb.sum())})
            E = E[~tb]
        self.dist = {(int(a), int(b)): float(d) for a, b, d in zip(E.a, E.b, E.dist_m)}
        nodes = np.unique(np.concatenate([E.a.values, E.b.values]))
        self.nodes = nodes
        self.idx = {int(s): i for i, s in enumerate(nodes)}
        ai = np.array([self.idx[int(a)] for a in E.a.values]); bi = np.array([self.idx[int(b)] for b in E.b.values])
        w = E.t_night.values / 60.0
        self.ai, self.bi, self.w = ai, bi, w
        self.G = sp.csr_matrix((w, (ai, bi)), shape=(len(nodes), len(nodes)))
        self.Gd = sp.csr_matrix((np.maximum(E.dist_m.values.astype(float), 1.0), (ai, bi)), shape=(len(nodes), len(nodes)))

    def length_m(self, stops):
        """정류소 순서를 따라간 길이(m): 구간이 없으면 직선 × 1.3"""
        L = 0.0
        for a, b in zip(stops[:-1], stops[1:]):
            d = self.dist.get((int(a), int(b)))
            if d is None:
                (x1, y1), (x2, y2) = self.xy.get(int(a), (0, 0)), self.xy.get(int(b), (0, 0))
                d = 1.3 * 6371000.0 * np.hypot(np.radians(x2 - x1) * np.cos(np.radians(37.55)), np.radians(y2 - y1))
            L += d
        return L

    def sp_len(self, a, b):
        """a → b 버스 길 최단 거리(m): 굴곡도의 분모(국토부 '기종점 최적운행거리')"""
        if a not in self.idx or b not in self.idx:
            return np.nan
        D = dijkstra(self.Gd, directed=True, indices=self.idx[a])
        return float(D[self.idx[b]])

    def path(self, a, b):
        """정류소 a → b 최단 시간 길(정류소 목록). 못 가면 None"""
        if a not in self.idx or b not in self.idx:
            return None
        D, P = dijkstra(self.G, directed=True, indices=self.idx[a], return_predecessors=True)
        j = self.idx[b]
        if not np.isfinite(D[j]):
            return None
        out = [j]
        while out[-1] != self.idx[a]:
            out.append(P[out[-1]])
        return [int(self.nodes[k]) for k in out[::-1]]

    def dist_to_path(self, outbound):
        """모든 정류소에서 가는 길(정류소를 순서대로 이은 꺾은선)까지의 거리(m): 길 건너 정류소는 수십 m 안에 들어옴"""
        cs = np.cos(np.radians(37.55))
        P = np.array([self.xy[n] for n in outbound if n in self.xy]) * np.array([111320 * cs, 110540])
        Q = np.array([self.xy.get(int(n), (0.0, 0.0)) for n in self.nodes]) * np.array([111320 * cs, 110540])
        A, B = P[:-1], P[1:]
        AB = B - A; L2 = np.maximum((AB ** 2).sum(1), 1e-9)
        best = np.full(len(Q), np.inf)
        for k in range(0, len(A), 64):
            a_, ab, l2 = A[k:k + 64], AB[k:k + 64], L2[k:k + 64]
            t = np.clip(((Q[:, None, :] - a_[None]) * ab[None]).sum(2) / l2[None], 0, 1)
            proj = a_[None] + t[..., None] * ab[None]
            best = np.minimum(best, np.sqrt(((Q[:, None, :] - proj) ** 2).sum(2)).min(1))
        return best

    def path_back(self, b, a, outbound, near_m=100.0, pen=4.0):
        """돌아오는 길 b → a를 가는 길(outbound 정류소 목록)을 거꾸로 따라오게: 두 끝 정류소가 모두 가는 길 정류소에서
        near_m 안인 구간은 그대로, 아닌 구간은 시간 × pen으로 잡고 가장 짧은 길을 찾음(일방통행처럼 같은 길로 못 오는 곳만 벗어남)."""
        if a not in self.idx or b not in self.idx:
            return None
        dd = self.dist_to_path(outbound)
        near = dd <= near_m
        w2 = np.where(near[self.ai] & near[self.bi], self.w, self.w * pen)
        G2 = sp.csr_matrix((w2, (self.ai, self.bi)), shape=self.G.shape)
        D, Pr = dijkstra(G2, directed=True, indices=self.idx[b], return_predecessors=True)
        j = self.idx[a]
        if not np.isfinite(D[j]):
            return None
        out = [j]
        while out[-1] != self.idx[b]:
            out.append(Pr[out[-1]])
        return [int(self.nodes[k]) for k in out[::-1]]


def overlap(G, p_out, p_back, near_m=200.0):
    """두 방향이 같은 길을 쓰는 정도: 오는 길 정류소 중 가는 길 꺾은선 near_m 안 비율과 그 반대 비율의 작은 쪽"""
    d1 = dict(zip((int(n) for n in G.nodes), G.dist_to_path(p_out)))
    d2 = dict(zip((int(n) for n in G.nodes), G.dist_to_path(p_back)))
    s1 = float(np.mean([d1[n] <= near_m for n in p_back]))
    s2 = float(np.mean([d2[n] <= near_m for n in p_out]))
    return min(s1, s2)


CIRC_MAX = 1.25   # 국토부 2016 인·면허업무처리요령 개정안: 노선 신설 시 굴곡도(기종점 최적운행거리 대비 실제운행거리) 1.25 이하


def route_between(G, T, oa, ob, near_m=120.0, pen=20.0, min_share=0.5, circ_max=CIRC_MAX):
    """왕복 노선: 끝 A(oa, 차고지 = 기점 및 종점)에서 출발 → 끝 B(ob)에서 기존 노선처럼 방향을 바꿈 → 같은 길로 돌아와 A에서 회차 대기.
    oa, ob: rr_turn 회차 자리(arr = 들어오는 정류소, dep = 나가는 정류소).
    조건: ① 두 방향 같은 길 비율 ≥ min_share ② 두 끝 말고는 방향을 뒤집지 않음(rr_turn.check_tour)
         ③ 굴곡도(방향마다: 따라간 길이 ÷ 최단 버스 길 거리) ≤ circ_max
    반환: (정보 dict 또는 None, 버린 까닭)"""
    import rr_turn as tt
    a0, a1, b0, b1 = int(oa['dep']), int(oa['arr']), int(ob['arr']), int(ob['dep'])
    best = None
    p1 = G.path(a0, b0)
    if p1:
        p2 = G.path_back(b1, a1, p1, near_m, pen)
        if p2:
            best = (p1, p2, overlap(G, p1, p2))
    q2 = G.path(b1, a1)
    if q2:
        q1 = G.path_back(a0, b0, q2, near_m, pen)
        if q1:
            sh = overlap(G, q1, q2)
            if best is None or sh > best[2]:
                best = (q1, q2, sh)
    if best is None:
        return None, '길 없음'
    out, back, share = best
    if share < min_share:
        return None, '같은 길 아님'
    tour = out + (back[1:] if back[0] == out[-1] else back)
    kb = len(out) - 1                                   # B에서 방향 바꾸는 구간 순번(tour[kb] = B 들어오는 정류소)
    if tour[-1] != a0:
        tour = tour + [a0]
    ka = len(tour) - 2                                  # A(차고지)에서 다시 나가는 구간
    allowed = {kb - 1, kb, kb + 1, ka - 1, ka}
    bad = tt.check_tour(T, tour, allowed)
    if bad:
        return None, '중간 유턴'
    L1, L2 = G.length_m(out), G.length_m(back)
    s1, s2 = G.sp_len(a0, b0), G.sp_len(b1, a1)
    c1, c2 = L1 / s1 if s1 > 0 else np.nan, L2 / s2 if s2 > 0 else np.nan
    if not (c1 <= circ_max and c2 <= circ_max):
        return None, '굴곡도'
    xa, ya = T['xy'][a0]; xb, yb = T['xy'][b0]
    straight = float(np.hypot(xa - xb, ya - yb))
    return {'stops': tour, 'same_road': share, 'len_out_km': L1 / 1000, 'len_back_km': L2 / 1000, 'circ_out': c1, 'circ_back': c2,
            'circ_straight': (L1 / straight if straight > 0 else np.nan), 'kb': kb}, ''
