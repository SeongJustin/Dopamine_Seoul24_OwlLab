"""거점 맞추기(펄스 환승) 상한: 정수계획(scipy milp 및 HiGHS)으로 '운행 출발을 조금씩 옮겨 갈아타기 대기를 얼마나 줄일 수 있나'의 상한 
모형(결정적: 변동 없음, 구간 시간 = Net(speed=True) 중앙값):
  변수 δ_k: 운행 k의 출발 옮김(분, −Δ~+Δ). 운행이 옮겨지면 그 운행의 모든 정류소 시각이 같이 옮겨진다고 봄(시간대가 바뀌어 구간 시간이 달라지는 것은 무시).
  갈아타기 사건 e = (내리는 노선 ra, 정류소 ia 및 운행 ka, 타는 노선 rb 및 정류소 ib, 걷기 w, 밤 흐름 f_e):
     xfer_<밤>.csv(걷기 ≤ 10분 및 다른 노선)의 시간대별 흐름을 그 시간대에 ia를 지나는 ra 운행에 똑같이 나눔. 흐름이 큰 정류소 쌍부터 --cover(기본 0.8) 비율까지.
  승객은 '걸어서 닿은 뒤 처음 오는 rb 운행'을 탐: 후보 운행 c마다 y_ec ∈ {0,1}, Σ_c y_ec + y_e0 = 1(y_e0 = 이어지는 운행 없음 → 대기 cap 40분),
     wait_e ≥ (d_c + δ_c) − (a_e + δ_ka) − w − M(1 − y_ec),  (d_c + δ_c) − (a_e + δ_ka) − w ≥ −M(1 − y_ec)  → 최소화가 첫 운행을 고름.
  비용: 평가기와 같은 갈아타기 벌점 c_x(w) = w(10분까지), 10 + 10(e^{(w−10)/10} − 1)(넘으면, 40분에서 멈춤)을 접선 여러 개로(볼록).
  제약: N30은 움직이지 않음(공동 탐색과 같음). 같은 노선 및 같은 기점의 출발 순서 유지, 앞뒤 출발 간격 ≥ 3분.
        --mode even이면 앞뒤 간격을 현행의 0.7~1.3배로 묶음(처음 대기를 크게 해치지 않는 '이룰 수 있는' 상한), free면 간격 제한 없음(순수 상한).
  목적: Σ f_e × c_x(wait_e) 최소. 같은 셈으로 현행 및 비교 안(공동 탐색 결과 등)의 값도 냄 → 공동 탐색이 상한의 몇 %를 얻었는지.
쓰기: python scripts/opt2/x2_pulse_bound.py <wd|he> [--plan base] [--cover 0.8] [--delta 10] [--mode even|free] [--time 900] [--compare a,b]
출력: <OPT2_LOGS>/x2_pulse_bound_<밤>.md(덧붙임) 및 x2_shift_<밤>_<mode>_d<Δ>.json(운행별 δ)
"""
import os, sys, json, time, argparse
import numpy as np, pandas as pd
from scipy.optimize import milp, LinearConstraint, Bounds
from scipy.sparse import coo_matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import sim
import fastcost5 as fc

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}
X_FREE, TAU, CAP = 10.0, 10.0, 40.0
BAND = [0.3]                                   # even: 앞뒤 간격을 현행의 1±BAND배로(--band)


def cx(w):
    w = np.minimum(np.maximum(w, 0.0), CAP)
    return np.where(w <= X_FREE, w, X_FREE + TAU * (np.exp((w - X_FREE) / TAU) - 1.0))


def stop_times(net, plan):
    """{rt: (runs[(s0,t0)], {stop: array of (k, time)})}: 운행별 정류소 통과 시각(한 바퀴, 결정적)"""
    out = {}
    for rt, runs in plan.items():
        if rt not in net.r or not runs:
            continue
        r = net.r[rt]
        s0s = np.array([int(x[0]) for x in runs], np.int64); t0s = np.array([float(x[1]) for x in runs], np.float64)
        S, Tm = fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), int(r['N']), s0s, t0s)
        N = int(r['N'])
        at = {}
        for k in range(len(runs)):
            for j in range(N):
                at.setdefault((int(s0s[k]) + j) % N, []).append((k, float(Tm[k, j])))
        out[rt] = ([(int(a), float(b)) for a, b in runs], {s: np.array(v) for s, v in at.items()})
    return out


def build_events(X, st, cover):
    """흐름 큰 정류소 쌍부터 cover 비율까지 → 사건 목록: (ra, ka, a0, rb, ib, w, f)"""
    g = X.groupby(['ra', 'ia', 'rb', 'ib', 'walk']).flow.sum().sort_values(ascending=False)
    keep = g[(g.cumsum() / g.sum()).shift(fill_value=0.0) < cover].index
    Xk = X.set_index(['ra', 'ia', 'rb', 'ib', 'walk']).loc[keep].reset_index()
    ev = []
    for (ra, ia, rb, ib, w, h), gg in Xk.groupby(['ra', 'ia', 'rb', 'ib', 'walk', 'hour']):
        if ra not in st or rb not in st:
            continue
        f = float(gg.flow.sum())
        arr = st[ra][1].get(int(ia))
        if arr is None:
            continue
        m = (arr[:, 1] >= 60.0 * h) & (arr[:, 1] < 60.0 * (h + 1))
        if not m.any():
            continue
        for k, a0 in arr[m]:
            ev.append((ra, int(k), float(a0), rb, int(ib), float(w), f / m.sum()))
    return ev, float(g.sum()), float(g.loc[keep].sum())


def det_cost(ev, st, shift=None, buffer=0.0):
    """사건마다 첫 운행 대기 → Σ f × c_x, 평균 대기(분)"""
    shift = shift or {}
    tot = wsum = fsum = 0.0
    for ra, ka, a0, rb, ib, w, f in ev:
        a = a0 + shift.get((ra, ka), 0.0) + w
        dep = st[rb][1].get(ib)
        if dep is None:
            wt = CAP
        else:
            d = dep[:, 1] + np.array([shift.get((rb, int(k)), 0.0) for k in dep[:, 0]])
            ok = d >= a + buffer - 1e-9
            wt = float(min(d[ok].min() - a, CAP)) if ok.any() else CAP
        tot += f * float(cx(np.array([wt]))[0]); wsum += f * wt; fsum += f
    return tot, wsum / max(fsum, 1e-9)


def run_bounds(st, basep, delta, tol_last=10.0):
    """운행별 옮김 범위(공동 탐색과 같은 규칙): 노선 및 기점마다 첫차는 그대로, 막차는 현행 막차 ~ 현행 + tol_last분 안, N30 및 운행 하나뿐인 기점은 움직이지 않음.
    첫차 및 막차도 ±Δ로 움직이게 두면 막차가 앞당겨져 승차 실패한 승객이 크게 늘기 때문(정밀 평가기에서 승차 실패가 10배 넘게 늘어남)."""
    bnd = {}
    for rt, (rr, at) in st.items():
        bb = basep.get(rt, [])
        for s0 in sorted(set(s for s, _ in rr)):
            ks = sorted([k for k, (s, t) in enumerate(rr) if s == s0], key=lambda k: rr[k][1])
            for k in ks:
                bnd[(rt, k)] = (-delta, delta)
            tb = sorted(float(t) for s, t in bb if int(s) == s0)
            if tb:
                t_last = rr[ks[-1]][1]
                lo, hi = max(-delta, tb[-1] - t_last), min(delta, tb[-1] + tol_last - t_last)
                bnd[(rt, ks[-1])] = (lo, hi) if lo <= hi + 1e-9 else (0.0, 0.0)
            else:
                bnd[(rt, ks[-1])] = (0.0, 0.0)
            bnd[(rt, ks[0])] = (0.0, 0.0)
            if rt == 'N30':
                for k in ks:
                    bnd[(rt, k)] = (0.0, 0.0)
    return bnd


def solve(ev, st, plan, delta, mode, tlim, bnd=None):
    runs = [(rt, k) for rt in st for k in range(len(st[rt][0]))]
    vid = {rk: i for i, rk in enumerate(runs)}
    nR = len(runs)
    rows, cols, vals, lo, hi = [], [], [], [], []
    nrow = [0]

    def add(coefs, l, h):
        r = nrow[0]
        for c, v in coefs:
            rows.append(r); cols.append(c); vals.append(v)
        lo.append(l); hi.append(h); nrow[0] += 1
    # 변수 배치: [δ (nR)] [wait (E)] [cost (E)] [y ...]
    E = len(ev)
    W0, C0 = nR, nR + E
    ycols = []
    nv = nR + 2 * E
    tang = [(X_FREE + TAU * (np.exp((x - X_FREE) / TAU) - 1.0), np.exp((x - X_FREE) / TAU)) for x in np.linspace(X_FREE, CAP, 7)]
    for e, (ra, ka, a0, rb, ib, w, f) in enumerate(ev):
        dep = st[rb][1].get(ib)
        cand = []
        if dep is not None:
            order = np.argsort(dep[:, 1])
            for j in order:
                kb, d0 = int(dep[j, 0]), float(dep[j, 1])
                if d0 < a0 + w - 2 * delta:
                    continue
                cand.append((kb, d0))
                if d0 >= a0 + w + 2 * delta:
                    break
        yc = []
        always = False
        for kb, d0 in cand:
            if rb == ra and kb == ka:
                continue
            c = nv; nv += 1; yc.append(c)
            da, db = vid[(ra, ka)], vid[(rb, kb)]
            g0 = d0 - a0 - w
            m1 = max(g0 + 2 * delta, 0.0)          # 제약마다 가장 작은 M(전체 M이면 풀이가 시간 안에 해를 못 찾음)
            m2 = max(2 * delta - g0, 0.0)
            # wait ≥ g0 + δb − δa − m1(1 − y)  →  wait − δb + δa − m1 × y ≥ g0 − m1
            add([(W0 + e, 1.0), (db, -1.0), (da, 1.0), (c, -m1)], g0 - m1, np.inf)
            if m2 > 0:
                # g0 + δb − δa ≥ −m2(1 − y)  →  δb − δa − m2 × y ≥ −m2 − g0
                add([(db, 1.0), (da, -1.0), (c, -m2)], -m2 - g0, np.inf)
            else:
                always = True                       # 어떻게 옮겨도 탈 수 있는 운행: 그 뒤 후보는 필요 없음
        if always:
            add([(c, 1.0) for c in yc], 1.0, 1.0)
            ycols += yc
        else:
            y0 = nv; nv += 1
            add([(W0 + e, 1.0), (y0, -CAP)], 0.0, np.inf)                  # 이어지는 운행 없음 → 대기 cap
            add([(c, 1.0) for c in yc] + [(y0, 1.0)], 1.0, 1.0)
            ycols += yc + [y0]
        # cost ≥ wait, cost ≥ 접선
        add([(C0 + e, 1.0), (W0 + e, -1.0)], 0.0, np.inf)
        for x, (val, slope) in zip(np.linspace(X_FREE, CAP, 7), tang):
            add([(C0 + e, 1.0), (W0 + e, -slope)], val - slope * x, np.inf)
    # 출발 순서 및 간격
    for rt, (rr, at) in st.items():
        for s0 in sorted(set(s for s, _ in rr)):
            ks = sorted([k for k, (s, t) in enumerate(rr) if s == s0], key=lambda k: rr[k][1])
            for k1, k2 in zip(ks[:-1], ks[1:]):
                h0 = rr[k2][1] - rr[k1][1]
                if mode == 'even':
                    add([(vid[(rt, k2)], 1.0), (vid[(rt, k1)], -1.0)], -BAND[0] * h0, BAND[0] * h0)
                add([(vid[(rt, k2)], 1.0), (vid[(rt, k1)], -1.0)], 3.0 - h0, np.inf)
    lb = np.zeros(nv); ub = np.full(nv, np.inf)
    for (rt, k), i in vid.items():
        if bnd is not None:
            lb[i], ub[i] = bnd[(rt, k)]
        elif rt == 'N30':
            lb[i] = ub[i] = 0.0
        else:
            lb[i], ub[i] = -delta, delta
    lb[W0:W0 + E] = 0.0; ub[W0:W0 + E] = CAP
    lb[C0:C0 + E] = 0.0
    ub[ycols] = 1.0
    integ = np.zeros(nv); integ[ycols] = 1
    cvec = np.zeros(nv)
    for e, x in enumerate(ev):
        cvec[C0 + e] = x[6]
    A = coo_matrix((vals, (rows, cols)), shape=(nrow[0], nv)).tocsr()
    t0 = time.time()
    res = milp(cvec, constraints=LinearConstraint(A, np.array(lo), np.array(hi)), integrality=integ, bounds=Bounds(lb, ub),
               options=dict(time_limit=tlim, disp=False, mip_rel_gap=1e-3))
    info = dict(status=int(res.status), msg=str(res.message)[:80], vars=nv, bins=len(ycols), rows=nrow[0], secs=round(time.time() - t0, 1),
                obj=float(res.fun) if res.x is not None else None, bound=float(getattr(res, 'mip_dual_bound', np.nan) or np.nan))
    shift = {rk: float(res.x[i]) for rk, i in vid.items()} if res.x is not None else None
    return shift, info


def local_search(ev, st, delta, mode, secs, seed=0, buffer=0.0, bnd=None):
    """정수 옮김(−Δ~+Δ, 1분 단위) 좌표 하강 + 흔들어 다시 내려가기. 사건 비용은 정확(첫 운행 대기 및 c_x). 정수계획이 시간 안에 해를 못 낼 때 쓰는 '이룰 수 있는 값'"""
    rng = np.random.default_rng(seed)
    runs = [(rt, k) for rt in st for k in range(len(st[rt][0]))]
    vid = {rk: i for i, rk in enumerate(runs)}
    nR = len(runs)
    E = len(ev)
    K = 1
    cands = []
    for ra, ka, a0, rb, ib, w, f in ev:
        dep = st[rb][1].get(ib)
        cc = []
        if dep is not None:
            for j in np.argsort(dep[:, 1]):
                kb, d0 = int(dep[j, 0]), float(dep[j, 1])
                if d0 < a0 + w - 2 * delta:
                    continue
                cc.append((vid[(rb, kb)], d0))
                if d0 >= a0 + w + 2 * delta:
                    break
        cands.append(cc); K = max(K, len(cc))
    CR = np.full((E, K), -1, np.int64); CD = np.full((E, K), np.inf)
    for e, cc in enumerate(cands):
        for j, (g, d0) in enumerate(cc):
            CR[e, j], CD[e, j] = g, d0
    KA = np.array([vid[(x[0], x[1])] for x in ev]); A0 = np.array([x[2] + x[5] for x in ev]); F = np.array([x[6] for x in ev])
    aff = [set() for _ in range(nR)]
    for e in range(E):
        aff[KA[e]].add(e)
        for g in CR[e][CR[e] >= 0]:
            aff[g].add(e)
    aff = [np.array(sorted(x), np.int64) for x in aff]

    def ecost(idx, dl):
        A = A0[idx] + dl[KA[idx]]
        cr = CR[idx]
        Dd = np.where(cr >= 0, CD[idx] + dl[np.maximum(cr, 0)], np.inf)
        gap = np.where(Dd >= A[:, None] + buffer - 1e-9, Dd - A[:, None], np.inf)   # buffer: 변동에 안 끊기게 걸어 닿은 뒤 여유(분): 대기에는 그대로 셈
        wt = np.minimum(gap.min(1), CAP)
        return F[idx] * cx(wt)
    # 출발 순서 및 간격 이웃
    nb = {}
    t0 = np.zeros(nR)
    for rt, (rr, at) in st.items():
        for k, (s0, t) in enumerate(rr):
            t0[vid[(rt, k)]] = t
        for s0 in sorted(set(s for s, _ in rr)):
            ks = sorted([k for k, (s, t) in enumerate(rr) if s == s0], key=lambda k: rr[k][1])
            gl = [vid[(rt, k)] for k in ks]
            for i, g in enumerate(gl):
                nb[g] = (gl[i - 1] if i > 0 else -1, gl[i + 1] if i + 1 < len(gl) else -1)
    LO = np.array([bnd[rk][0] if bnd else (0.0 if rk[0] == 'N30' else -delta) for rk in runs])
    HI = np.array([bnd[rk][1] if bnd else (0.0 if rk[0] == 'N30' else delta) for rk in runs])
    fixed = (HI - LO) < 0.5                                                     # 정수 옮김이 0뿐인 운행(첫차, N30 또는 막차 범위가 좁은 것)

    def ok(g, v, dl):
        if not (LO[g] - 1e-9 <= v <= HI[g] + 1e-9):
            return False
        p, n = nb[g]
        for a, b in ((p, g), (g, n)):
            if a < 0 or b < 0:
                continue
            da = v if a == g else dl[a]; db = v if b == g else dl[b]
            h0 = t0[b] - t0[a]; h = h0 + db - da
            if h < 3.0 or (mode == 'even' and not ((1 - BAND[0]) * h0 - 1e-9 <= h <= (1 + BAND[0]) * h0 + 1e-9)):
                return False
        return True
    dl = np.zeros(nR)
    cur = ecost(np.arange(E), dl); tot = cur.sum()
    best_dl, best = dl.copy(), tot
    vals = np.arange(-int(delta), int(delta) + 1, dtype=float)
    tstart = time.time(); sweeps = kicks = 0
    while time.time() - tstart < secs:
        improved = True
        while improved and time.time() - tstart < secs:
            improved = False; sweeps += 1
            for g in rng.permutation(nR):
                if fixed[g] or len(aff[g]) == 0:
                    continue
                idx = aff[g]; base_c = cur[idx].sum(); old = dl[g]
                bv, bc = old, base_c
                for v in vals:
                    if v == old or not ok(g, v, dl):
                        continue
                    dl[g] = v
                    c = ecost(idx, dl).sum()
                    if c < bc - 1e-9:
                        bv, bc = v, c
                dl[g] = bv
                if bv != old:
                    cur[idx] = ecost(idx, dl); tot = cur.sum(); improved = True
        if tot < best - 1e-9:
            best, best_dl = tot, dl.copy()
        # 흔들기: 가장 좋은 해에서 운행 몇 개를 무작위로 옮겨 다시 내려감
        dl = best_dl.copy(); kicks += 1
        for g in rng.choice(np.where(~fixed)[0], size=6, replace=False):
            v = float(rng.integers(-int(delta), int(delta) + 1))
            if ok(g, v, dl):
                dl[g] = v
        cur = ecost(np.arange(E), dl); tot = cur.sum()
    shift = {rk: float(best_dl[i]) for rk, i in vid.items()}
    return shift, dict(sweeps=sweeps, kicks=kicks, secs=round(time.time() - tstart, 1), obj=float(best))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--plan', default='base')
    ap.add_argument('--cover', type=float, default=0.8)
    ap.add_argument('--delta', type=float, default=10.0)
    ap.add_argument('--mode', default='even', choices=['even', 'free'])
    ap.add_argument('--time', type=float, default=900.0)
    ap.add_argument('--compare', default='')
    ap.add_argument('--method', default='ls', choices=['ls', 'milp'])
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--band', type=float, default=0.3, help='even: 앞뒤 출발 간격을 시작 안의 1±band배 안으로')
    ap.add_argument('--tol-last', type=float, default=10.0, help='막차를 현행보다 늦출 수 있는 한도(분, 공동 탐색 막차 허용과 같게)')
    ap.add_argument('--buffer', type=float, default=0.0, help='갈아타기 여유(분): 이보다 빠듯한 연결은 승차 실패로 봄(변동 대비)')
    ap.add_argument('--save', default='', help='옮긴 시간표를 scen_v6_<이름>_<밤>.json으로 저장(정밀 평가기로 다시 재기용)')
    a = ap.parse_args()
    nt = NT[a.night]
    BAND[0] = a.band
    net = sim.Net(nt, speed=True)
    plan = json.load(open(os.path.join(D, f'scen_v6_{a.plan}_{nt}.json'), encoding='utf-8'))
    st = stop_times(net, plan)
    X = pd.read_csv(os.path.join(D, f'xfer_{nt}.csv'))
    X = X[(X['walk'] <= 10) & (X['ra'] != X['rb'])]
    ev, ftot, fkeep = build_events(X, st, a.cover)
    c0, w0 = det_cost(ev, st, buffer=a.buffer)
    print(f'{nt} 사건 {len(ev)}, 흐름 {fkeep:.0f}/{ftot:.0f}명, {a.plan} 값 {c0:.1f} (평균 대기 {w0:.2f}분)', flush=True)
    basep = json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8'))
    bnd = run_bounds(st, basep, a.delta, a.tol_last)
    if a.method == 'milp':
        shift, info = solve(ev, st, plan, a.delta, a.mode, a.time, bnd)
    else:
        shift, info = local_search(ev, st, a.delta, a.mode, a.time, a.seed, a.buffer, bnd)
        info.update(vars=0, bins=0, rows=0, status=0, msg=f'좌표 하강 {info["sweeps"]}번, 흔들기 {info["kicks"]}번', bound=np.nan)
    print(info, flush=True)
    lines = [f'## {time.strftime("%Y-%m-%d %H:%M")} {nt}, 시작 {a.plan}, mode {a.mode}, Δ ±{a.delta:g}분, 흐름 {a.cover:.0%}({fkeep:.0f}/{ftot:.0f}명/밤), 사건 {len(ev)}, 갈아타기 여유 {a.buffer:g}분, 첫차 고정, 막차 현행~+{a.tol_last:g}분, 간격 1±{a.band:g}배', '',
             (f'정수계획: 변수 {info["vars"]} (이진 {info["bins"]}), 제약 {info["rows"]}, {info["secs"]}초, 상태 {info["status"]} {info["msg"]}' if a.method == 'milp' else f'풀이: 정수 옮김 좌표 하강 + 흔들기(정확한 사건 비용, 증명된 상한은 아님), {info["secs"]}초, {info["msg"]}, 난수 {a.seed}'), '',
             '| 안 | 갈아타기 벌점 합(c_x × 흐름) | 현행 대비 | 평균 대기(분) |', '|---|---|---|---|',
             f'| {a.plan}(시작) | {c0:.1f} | - | {w0:.2f} |']
    if shift is not None:
        c1, w1 = det_cost(ev, st, shift, buffer=a.buffer)
        lines.append(f'| {"정수계획" if a.method == "milp" else "찾은 최선"}(옮김 ±{a.delta:g}분) | {c1:.1f} | {100 * (c1 - c0) / c0:+.1f}% | {w1:.2f} |')
        if np.isfinite(info['bound']):
            lines.append(f'| (풀이 하한: 이보다 좋을 수 없음) | {info["bound"]:.1f} | {100 * (info["bound"] - c0) / c0:+.1f}% | |')
        mv = [v for (rt, k), v in shift.items() if rt != 'N30']
        lines += ['', f'옮김: |δ| 평균 {np.mean(np.abs(mv)):.2f}분, 최대 {np.max(np.abs(mv)):.1f}분, 3분 넘게 옮긴 운행 {int((np.abs(mv) > 3).sum())}개 / {len(mv)}개']
        if a.save:
            out = {rt: [[int(s0), round(float(t) + shift.get((rt, k), 0.0), 3)] for k, (s0, t) in enumerate(st[rt][0])] for rt in st}
            for rt in plan:
                out.setdefault(rt, plan[rt])
            json.dump(out, open(os.path.join(D, f'scen_v6_{a.save}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
            lines.append(f'저장: `scen_v6_{a.save}_{nt}.json`(시작 안 + 옮김, 여유 {a.buffer:g}분)')
        json.dump({f'{rt}|{k}': round(v, 3) for (rt, k), v in shift.items()},
                  open(os.path.join(L, f'x2_shift_{nt}_{a.mode}_d{a.delta:g}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    for cp in [c for c in a.compare.split(',') if c]:
        f = os.path.join(D, f'scen_v6_{cp}_{nt}.json')
        if not os.path.exists(f):
            continue
        st2 = stop_times(net, json.load(open(f, encoding='utf-8')))
        ev2, _, _ = build_events(X, st2, a.cover)
        c2, w2 = det_cost(ev2, st2, buffer=a.buffer)
        lines.append(f'| 비교: {cp}(같은 셈, 그 안의 운행으로 사건을 다시 만듦) | {c2:.1f} | {100 * (c2 - c0) / c0:+.1f}% | {w2:.2f} |')
    lines += ['', '읽는 법: 결정적(변동 없음) 셈이라 절대값은 평가기와 다름: 같은 셈 안에서 비율만 봄. even = 앞뒤 간격 현행의 0.7~1.3배(처음 대기를 크게 해치지 않음), '
              'free = 간격 제한 없음(갈아타기만 본 순수 상한). 처음 대기와 혼잡은 목적에 없음.', '']
    p = os.path.join(L, f'x2_pulse_bound_{nt}.md')
    with open(p, 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
