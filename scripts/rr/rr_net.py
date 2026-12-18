"""노선 재설계: 망 평가기

망(노선 묶음 + 노선별 배차 간격)을 받아, 밤 01~03시 동 OD마다 '일반화 시간'을 계산하고 노선별 승객을 배정함.
  일반화 시간 = 걷기 × 1.5 + 기다림(배차 간격의 절반) × 1.5 + 차 안 시간 + [갈아타기 벌점 5분 + 갈아타기 걷기 × 1.5 + 둘째 기다림 × 1.5]
  걷기 시간 = 직선거리 × 1.3 ÷ 72m/분(밤 걷기 1.2m/s), 정류소는 800m 안만. 갈아타기는 1회까지(같은 정류소 또는 200m 안).
  출발 및 도착 동의 표본점 K개씩(점 쌍 K × K의 평균), 어느 점에서든 갈 수 없으면 상한(CAP)으로 셈.
노선은 정류소 순서(한 바퀴: 기점 → 회차 → 기점 쪽)로 주고, 승객은 순서 앞에서 뒤로만 탐(끝을 넘어 이어 타지 않음).
구간 시간은 구간 표(data/edges.parquet)의 밤 시간(t_night, 초). 없는 구간은 거리식.
계산은 numba(CPU). 망 하나 평가에 1초 안팎(정류소 2천~3천 곳, OD 12만 쌍, K = 6).
"""
import json, math
import numpy as np, pandas as pd
import numba as nb

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import rrcfg
RR = rrcfg.RRD
W_WALK, W_WAIT, W_IVT, XFER_PEN = 1.5, 1.5, 1.0, 5.0
WALK_MPM, DETOUR, MAX_WALK, XFER_DIST = 72.0, 1.3, 800.0, 200.0
CAP = 120.0           # 갈 수 없거나 너무 먼 OD의 일반화 시간 상한(분)
WALK_ALT = False      # True면 점 쌍마다 '걸어서만 가기'(걷기 × 1.5, 직선 × 1.3 ÷ 72m/분)도 대안으로 봄: 값 = min(버스, 걷기, 상한) (기본은 끔)
LAYOVER = 10.0        # 한 바퀴 끝 쉬는 시간(분): 필요한 차 수 계산용


class Data:
    """정류소, 구간, 표본점 및 OD를 한 번 읽어 둠"""
    def __init__(self, ntype, K=6, alpha=0.1, min_w=0.0, pts=None):
        """pts: 'unif'(동 안 고르게 뿌린 점) / 'pop'(밤 인구 가중 점). 기본은 환경변수 RR_PTS, 없으면 'unif'
        pts='pop'이고 RR_POP(rrcfg.POP, 예: v2)이 있으면 그 인구로 만든 표본점(dong_pts_pop_v2 및 pt_stop_pop_v2)을 읽음"""
        pts = pts or _os.environ.get('RR_PTS', 'unif')
        sfx = ('_pop' + rrcfg.POP_SFX) if pts == 'pop' else ''
        self.pts = pts
        self.pop = (rrcfg.POP or 'v1') if pts == 'pop' else '-'
        S = pd.read_parquet(f'{RR}/stops.parquet')
        self.stop_lonlat = dict(zip(S.node_id.astype('int64'), zip(S.lon, S.lat)))
        XY = pd.read_parquet(f'{RR}/stops_xy.parquet')
        self.stop_xy = dict(zip(XY.node_id.astype('int64'), zip(XY.x, XY.y)))
        E = pd.read_parquet(f'{RR}/edges.parquet')
        self.edge_t = dict(zip(zip(E.a.astype('int64'), E.b.astype('int64')), E.t_night.astype(float)))
        allpts = pd.read_parquet(f'{RR}/dong_pts{sfx}.parquet')
        DP = allpts[allpts.k < K].reset_index(drop=True)
        self.dongs = sorted(DP.dong.unique())
        di = {d: i for i, d in enumerate(self.dongs)}
        self.pt_dong = DP.dong.map(di).values.astype(np.int64)
        self.pt_xy = DP[['x', 'y']].values
        self.K = K
        PS = pd.read_parquet(f'{RR}/pt_stop{sfx}.parquet')
        keep = allpts.index[allpts.k < K].values                     # 원래 점 번호 → 새 번호
        remap = -np.ones(len(allpts), np.int64); remap[keep] = np.arange(len(keep))
        PS = PS[remap[PS.pt.values] >= 0].copy(); PS['pt'] = remap[PS.pt.values]
        self.ps = PS
        OD = pd.read_parquet(f'{RR}/od_0103.parquet')
        OD = OD[OD.night_type == ntype]
        OD = OD[OD.o.isin(di) & OD.d.isin(di)]
        w = OD['T'].values + alpha * OD['C'].values
        m = w > min_w
        self.od_o = OD.o.map(di).values[m].astype(np.int64); self.od_d = OD.d.map(di).values[m].astype(np.int64)
        self.od_w = w[m].astype(np.float64); self.od_T = OD['T'].values[m]; self.od_C = OD['C'].values[m]
        self.alpha = alpha
        # 동별 표본점 목록
        order = np.argsort(self.pt_dong, kind='stable')
        self.dong_pts = order.reshape(len(self.dongs), K) if len(order) == len(self.dongs) * K else None
        assert self.dong_pts is not None

    def seg_time(self, a, b):
        t = self.edge_t.get((a, b))
        if t is not None:
            return t / 60.0
        (x1, y1), (x2, y2) = self.stop_xy.get(a, (np.nan, np.nan)), self.stop_xy.get(b, (np.nan, np.nan))
        if np.isnan(x1) or np.isnan(x2):
            lo1, la1 = self.stop_lonlat[a]; lo2, la2 = self.stop_lonlat[b]
            d = 6371000.0 * 2 * math.asin(math.sqrt(math.sin(math.radians(la2 - la1) / 2) ** 2 + math.cos(math.radians(la1)) * math.cos(math.radians(la2)) * math.sin(math.radians(lo2 - lo1) / 2) ** 2))
        else:
            d = math.hypot(x2 - x1, y2 - y1)
        return (38.2 + d / 7.48) / 60.0


class Net:
    """노선 묶음: routes = [{'name', 'stops': [node_id...], 'headway': 분}]"""
    def __init__(self, data, routes):
        self.data = data
        self.routes = routes
        U = sorted({s for r in routes for s in r['stops']})
        self.U = np.array(U, np.int64)
        ui = {s: i for i, s in enumerate(U)}
        idx, off, cum = [], [0], []
        self.cycle = []
        for r in routes:
            st = r['stops']
            t = [0.0]
            for a, b in zip(st[:-1], st[1:]):
                t.append(t[-1] + data.seg_time(a, b))
            idx += [ui[s] for s in st]; cum += t; off.append(len(idx))
            self.cycle.append(t[-1] + LAYOVER)
        self.r_idx = np.array(idx, np.int64); self.r_off = np.array(off, np.int64); self.r_cum = np.array(cum, np.float64)
        self.cycle = np.array(self.cycle)
        # 정류소 좌표(망 정류소만)
        xy = np.array([data.stop_xy.get(s, (np.nan, np.nan)) for s in U])
        self.xy = xy
        # 갈아타기 가능한 정류소 쌍(200m 안, 같은 정류소 포함) → 걷기 비용
        from scipy.spatial import cKDTree
        ok = ~np.isnan(xy[:, 0])
        tr = cKDTree(np.where(ok[:, None], xy, 1e9))
        pairs = tr.query_pairs(XFER_DIST, output_type='ndarray')
        n = len(U)
        tw_i, tw_j, tw_c = [np.arange(n)], [np.arange(n)], [np.zeros(n)]
        if len(pairs):
            d = np.hypot(*(xy[pairs[:, 0]] - xy[pairs[:, 1]]).T)
            c = W_WALK * d * DETOUR / WALK_MPM
            tw_i += [pairs[:, 0], pairs[:, 1]]; tw_j += [pairs[:, 1], pairs[:, 0]]; tw_c += [c, c]
        self.tw_i = np.concatenate(tw_i).astype(np.int64); self.tw_j = np.concatenate(tw_j).astype(np.int64); self.tw_c = np.concatenate(tw_c)
        # 표본점 → 망 정류소(800m 안)
        PS = data.ps
        m = PS.node_id.isin(ui)
        P2 = PS[m]
        pt = P2.pt.values.astype(np.int64); si = P2.node_id.map(ui).values.astype(np.int64)
        wc = W_WALK * P2.d_m.values * DETOUR / WALK_MPM
        o = np.argsort(pt, kind='stable'); pt, si, wc = pt[o], si[o], wc[o]
        npt = len(data.pt_xy)
        self.p_off = np.zeros(npt + 1, np.int64)
        np.add.at(self.p_off, pt + 1, 1); self.p_off = np.cumsum(self.p_off)
        self.p_si, self.p_wc = si, wc

    def vehicles(self, headways):
        return float(np.sum(self.cycle / np.asarray(headways)))


@nb.njit(cache=True)
def _direct(n, r_idx, r_off, r_cum, wait):
    """한 노선만 타는 비용 C1과 그 노선 번호, 타는 자리 및 내리는 자리(노선 안 순번)"""
    C = np.full((n, n), 1e9, np.float32)
    R = np.full((n, n), -1, np.int32)
    for r in range(len(r_off) - 1):
        a0, a1 = r_off[r], r_off[r + 1]
        w = wait[r]
        for i in range(a0, a1):
            u = r_idx[i]
            for j in range(i + 1, a1):
                v = r_idx[j]
                c = w + (r_cum[j] - r_cum[i])
                if c < C[u, v]:
                    C[u, v] = c; R[u, v] = r
    return C, R


@nb.njit(cache=True)
def _transfer(n, r_idx, r_off, r_cum, wait, tw_i, tw_j, tw_c, xfer_pen, C, R, R2):
    """갈아타기 1회: 노선 r1에서 a번째에 타서 i번째에 내려 걸어(tw) r2의 j번째에서 타고 b번째에 내림.
    노선 쌍마다 M[a, b] = min_{i ≥ a, j ≤ b, (i, j) 갈아타기 쌍} (cum1[i] + tw − cum2[j]) 를 격자 동적계획으로 구함"""
    nr = len(r_off) - 1
    # 갈아타기 쌍을 CSR로: 정류소 u → 걸어서 닿는 정류소
    cnt = np.zeros(n + 1, np.int64)
    for k in range(len(tw_i)):
        cnt[tw_i[k] + 1] += 1
    for k in range(n):
        cnt[k + 1] += cnt[k]
    nbr = np.empty(len(tw_i), np.int64); nbc = np.empty(len(tw_i), np.float64)
    fill = cnt[:-1].copy()
    for k in range(len(tw_i)):
        p = fill[tw_i[k]]; nbr[p] = tw_j[k]; nbc[p] = tw_c[k]; fill[tw_i[k]] += 1
    for r2 in range(nr):
        b0, b1 = r_off[r2], r_off[r2 + 1]
        L2 = b1 - b0
        pos = -np.ones(n, np.int64)          # 정류소 → r2 안 첫 순번(같은 정류소가 두 번이면 앞의 것)
        for j in range(L2 - 1, -1, -1):
            pos[r_idx[b0 + j]] = j
        for r1 in range(nr):
            if r1 == r2:
                continue
            a0, a1 = r_off[r1], r_off[r1 + 1]
            L1 = a1 - a0
            G = np.full((L1, L2), 1e18)
            anyp = False
            for i in range(L1):
                u = r_idx[a0 + i]
                for q in range(cnt[u], cnt[u + 1]):
                    j = pos[nbr[q]]
                    if j >= 0:
                        g = r_cum[a0 + i] + nbc[q] - r_cum[b0 + j]
                        if g < G[i, j]:
                            G[i, j] = g; anyp = True
            if not anyp:
                continue
            # M[a, b] = min over i ≥ a, j ≤ b of G[i, j]
            for a in range(L1 - 1, -1, -1):
                for b in range(L2):
                    m = G[a, b]
                    if a + 1 < L1 and G[a + 1, b] < m:
                        m = G[a + 1, b]
                    if b > 0 and G[a, b - 1] < m:
                        m = G[a, b - 1]
                    G[a, b] = m
            base = wait[r1] + wait[r2] + xfer_pen
            for a in range(L1):
                u = r_idx[a0 + a]
                for b in range(L2):
                    if G[a, b] > 1e17:
                        continue
                    v = r_idx[b0 + b]
                    c = base + G[a, b] - r_cum[a0 + a] + r_cum[b0 + b]
                    if c < C[u, v]:
                        C[u, v] = c; R[u, v] = r1; R2[u, v] = r2
    return C


@nb.njit(cache=True)
def _od(C, p_off, p_si, p_wc, dong_pts, od_o, od_d, cap, pt_xy, walk_alt, walk_coef):
    """OD 동 쌍마다 표본점 K × K 평균 일반화 시간과, 점 쌍마다 고른 (타는 정류소, 내리는 정류소) 및 점 쌍 값 PC.
    walk_alt면 점 쌍 값의 시작을 min(상한, 걷기 일반화 시간)으로 둠(버스가 그보다 나을 때만 버스, BS1 ≥ 0)"""
    nd, K = dong_pts.shape
    n = C.shape[0]
    no = len(od_o)
    GT = np.empty(no, np.float64)
    PC = np.empty((no, K, K), np.float32)
    BS1 = -np.ones((no, K, K), np.int32); BS2 = -np.ones((no, K, K), np.int32)
    # 출발 동마다 B[p, v] = min_{s1 ∈ near(p)} wc + C[s1, v]
    order = np.argsort(od_o)
    cur_o = -1
    B = np.full((K, n), 1e9, np.float64); BA = -np.ones((K, n), np.int32)
    for t in range(no):
        k = order[t]
        o = od_o[k]
        if o != cur_o:
            cur_o = o
            for pp in range(K):
                p = dong_pts[o, pp]
                for v in range(n):
                    B[pp, v] = 1e9; BA[pp, v] = -1
                for q in range(p_off[p], p_off[p + 1]):
                    s1 = p_si[q]; w1 = p_wc[q]
                    for v in range(n):
                        c = w1 + C[s1, v]
                        if c < B[pp, v]:
                            B[pp, v] = c; BA[pp, v] = s1
        d = od_d[k]
        tot = 0.0
        for qq in range(K):
            qd = dong_pts[d, qq]
            for pp in range(K):
                best = cap; b1 = -1; b2 = -1
                if walk_alt:
                    p = dong_pts[o, pp]
                    dx = pt_xy[p, 0] - pt_xy[qd, 0]; dy = pt_xy[p, 1] - pt_xy[qd, 1]
                    wg = walk_coef * np.sqrt(dx * dx + dy * dy)
                    if wg < best:
                        best = wg
                for q in range(p_off[qd], p_off[qd + 1]):
                    s2 = p_si[q]
                    c = B[pp, s2] + p_wc[q]
                    if c < best:
                        best = c; b2 = s2; b1 = BA[pp, s2]
                tot += best
                PC[k, pp, qq] = best
                BS1[k, pp, qq] = b1; BS2[k, pp, qq] = b2
        GT[k] = tot / (K * K)
    return GT, BS1, BS2, PC


def evaluate(net, headways, detail=False):
    data = net.data
    n = len(net.U)
    wait = W_WAIT * np.asarray(headways, np.float64) / 2.0
    C, R = _direct(n, net.r_idx, net.r_off, net.r_cum, wait)
    R2 = np.full((n, n), -1, np.int32)
    C = _transfer(n, net.r_idx, net.r_off, net.r_cum, wait, net.tw_i, net.tw_j, net.tw_c, XFER_PEN, C, R, R2)
    GT, BS1, BS2, PC = _od(C, net.p_off, net.p_si, net.p_wc, data.dong_pts, data.od_o, data.od_d, CAP,
                           np.ascontiguousarray(data.pt_xy, np.float64), WALK_ALT, W_WALK * DETOUR / WALK_MPM)
    w = data.od_w
    out = {'J': float((w * GT).sum()), 'w': float(w.sum()), 'mean_GT': float((w * GT).sum() / w.sum()),
           'served': float((w * (GT < CAP - 1e-6)).sum() / w.sum()),
           'vehicles': net.vehicles(headways)}
    if detail:
        out.update({'GT': GT, 'BS1': BS1, 'BS2': BS2, 'PC': PC, 'C': C, 'R': R, 'R2': R2})
    return out


def route_flows(net, ev, weight=None):
    """점 쌍마다 고른 길로 노선별 승차(한 밤 01~03시 합): 직결은 R, 갈아타기는 R 및 R2"""
    data = net.data
    w = data.od_w if weight is None else weight
    BS1, BS2, R, R2 = ev['BS1'], ev['BS2'], ev['R'], ev['R2']
    K = data.K
    nr = len(net.routes)
    board = np.zeros(nr)
    m = BS1 >= 0
    s1 = np.where(m, BS1, 0); s2 = np.where(m, BS2, 0)
    r1 = np.where(m, R[s1, s2], -1); r2 = np.where(m, R2[s1, s2], -1)
    ww = (w / (K * K))[:, None, None] * np.ones_like(BS1, dtype=float)
    for r in range(nr):
        board[r] += ww[r1 == r].sum() + ww[r2 == r].sum()
    direct = ww[(r1 >= 0) & (r2 < 0)].sum(); xfer = ww[r2 >= 0].sum(); none = ww[r1 < 0].sum()
    return board, {'direct': direct, 'transfer': xfer, 'none': none}


def current_routes(headways_by_route=None):
    """현행 N노선 14개(rrcfg.OPTD/routes.json의 정류소 순서)"""
    R = json.load(open(_os.path.join(rrcfg.OPTD, 'routes.json'), encoding='utf-8'))
    out = []
    for rt, info in R.items():
        out.append({'name': rt, 'stops': [int(s['id']) for s in info['stops']],
                    'headway': (headways_by_route or {}).get(rt, 30.0)})
    return out
