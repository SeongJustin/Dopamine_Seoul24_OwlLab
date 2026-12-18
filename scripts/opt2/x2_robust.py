"""변동 속 거점 맞추기(표본 평균) + 지하철 막차 연계(x3_feeders): 운행 출발 옮김을 시뮬레이터 변동 표본 K개의 평균 갈아타기 벌점으로 고름
왜: x2_pulse_bound(결정적 셈)는 환승 벌점을 −17% 줄이지만 정밀 평가기(변동 포함)에서는 효과가 거의 없음 → 변동을 넣고 고름.
방법:
  1) 시작 안을 sim.simulate(record_pass, 정차 0 및 제어 없음 → 버스 움직임은 승객과 무관)로 K밤 돌려 운행 k 및 정류소 i의 통과 시각 편차 dev_m(k,i) = 실제 − 계획을 얻음.
  2) 운행을 δ_k 옮기면 통과 시각 ≈ 계획 + δ_k + dev_m(k,i)로 봄(시간대가 바뀌어 구간 시간이 달라지는 부분은 무시).
  3) 갈아타기 사건(x2_pulse_bound.build_events, 걷기 10분 이하, 다른 노선 및 흐름 큰 쌍부터 --cover) + (--feeds) 지하철 막차 사건(x3_feeders.py, 고정 도착)마다
     표본 m의 대기 = 걸어 닿은 뒤(+여유) 처음 오는 운행까지, 비용 = 흐름 × 평균_m c_x(대기). 좌표 하강 + 흔들기(정수 옮김, 첫차 그대로, 막차 현행~+10분, 앞뒤 간격 1±band 및 N30 고정).
  4) 고른 옮김을 표본 밖 K밤(다른 난수)으로 다시 잼(과적합 확인).
쓰기: python scripts/opt2/x2_robust.py <wd|he> [--plan base] [--samples 24] [--k 0.25] [--cover 0.8] [--delta 10] [--band 0.3] [--buffer 1] [--time 600]
       [--feeds] [--feed-share 0.05] [--feed-weight 1] [--save 이름] [--seed0 41000]
출력: <OPT2_LOGS>/x2_robust_<밤>.md(덧붙임) 및 (--save) <OPT2_DATA>/scen_v6_<이름>_<밤>.json
탐색용 값: 정밀 평가기(scen_grid_eval)로 다시 재기 전의 값.
"""
import os, sys, json, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import opt2cfg, sim, eval_v6
import x2_pulse_bound as xb

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}
CAP = xb.CAP


def build_events_ia(X, st, cover):
    """x2_pulse_bound.build_events와 같되 내리는 정류소 ia도 돌려줌: (ra, ka, a0, rb, ib, w, f, ia)"""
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
            ev.append((ra, int(k), float(a0), rb, int(ib), float(w), f / m.sum(), int(ia)))
    return ev, float(g.sum()), float(g.loc[keep].sum())


def det_matrix(net, plan):
    """노선 → (runs, DET[k, stop]) 계획 통과 시각(정류소 번호 기준, 마지막 닫는 구간 앞까지)"""
    out = {}
    for rt, runs in plan.items():
        if rt not in net.r or not runs:
            continue
        r = net.r[rt]; N = int(r['N'])
        s0s = np.array([int(x[0]) for x in runs], np.int64); t0s = np.array([float(x[1]) for x in runs])
        S, Tm = xb.fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), N, s0s, t0s)
        M = np.full((len(runs), N), np.nan)
        for k in range(len(runs)):
            for j in range(N):
                M[k, (int(s0s[k]) + j) % N] = Tm[k, j]
        out[rt] = M
    return out


def dev_samples(net, plan, base, K, k, seed0, sig):
    """표본 m마다 {rt: DEV[k, stop]} (실제 − 계획, 통과하지 않은 곳 NaN). 버스 번호 b = 출발 시각 순(안정 정렬)의 b번째 운행."""
    DET = det_matrix(net, plan)
    out = []
    for m in range(K):
        P, B, PS = sim.simulate(net, plan, seed=seed0 + m, noise_k=k, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0),
                                win_scen=base, record_pass=True)
        dv = {}
        for rt, g in PS.groupby('route'):
            if rt not in DET:
                continue
            runs = plan[rt]
            order = np.argsort(np.array([float(x[1]) for x in runs]), kind='stable')
            A = np.full(DET[rt].shape, np.nan)
            kk = order[g['bus'].to_numpy()]
            A[kk, g['stop'].to_numpy()] = g['t'].to_numpy()
            dv[rt] = A - DET[rt]
        out.append(dv)
    return out


def build_arrays(ev, st, vid, devs, delta):
    """사건 → 표본 배열. ev: (ra, ka, a0, rb, ib, w, f, ia): ra == 'SUB'이면 고정 도착(ka, ia 없음)."""
    K = len(devs)
    E = len(ev)
    cands = []
    for ra, ka, a0, rb, ib, w, f, ia in ev:
        dep = st[rb][1].get(ib)
        cc = []
        if dep is not None:
            for j in np.argsort(dep[:, 1]):
                kb, d0 = int(dep[j, 0]), float(dep[j, 1])
                if d0 < a0 + w - 2 * delta - 15:
                    continue
                cc.append((kb, d0))
                if d0 >= a0 + w + 2 * delta + 15:
                    break
        cands.append(cc)
    Kc = max(1, max(len(c) for c in cands))
    CR = np.full((E, Kc), -1, np.int64); CD = np.full((E, Kc), np.inf); DD = np.zeros((E, Kc, K))
    KA = np.zeros(E, np.int64); A0 = np.zeros(E); DA = np.zeros((E, K)); F = np.zeros(E)
    for e, ((ra, ka, a0, rb, ib, w, f, ia), cc) in enumerate(zip(ev, cands)):
        KA[e] = vid[('SUB', 0)] if ra == 'SUB' else vid[(ra, ka)]
        A0[e] = a0 + w; F[e] = f
        if ra != 'SUB':
            DA[e] = [np.nan_to_num(dv[ra][ka, ia]) if ra in dv else 0.0 for dv in devs]
        for j, (kb, d0) in enumerate(cc):
            CR[e, j] = vid[(rb, kb)]; CD[e, j] = d0
            DD[e, j] = [dv[rb][kb, ib] if rb in dv else 0.0 for dv in devs]
    DD = np.where(np.isnan(DD), np.inf, DD)                          # 그 정류소를 지나지 않은 표본 = 승차 실패
    return dict(CR=CR, CD=CD, DD=DD, KA=KA, A0=A0, DA=DA, F=F)


def first_wait_setup(net, plan, nt):
    """노선 → (M[k, i] 계획 통과(분), LAM[i, 시] 분당 승차(stop_hour, 밤 평균)): 처음 대기 어림"""
    SH = pd.read_parquet(os.path.join(D, 'stop_hour.parquet'))
    SH = SH[SH['ntype'] == nt]
    out = {}
    for rt, M in det_matrix(net, plan).items():
        idx_of = {int(s_['seq']): i for i, s_ in enumerate(sim.R[rt]['stops'])}
        lam = np.zeros((M.shape[1], 24))
        g = SH[SH['route'] == rt]
        for sq, h, b in zip(g['seq'], g['hour'], g['board']):
            i = idx_of.get(int(sq))
            if i is not None and i < M.shape[1]:
                lam[i, int(h) % 24] += float(b) / 60.0
        out[rt] = (np.nan_to_num(M, nan=1e6), lam)
    return out


def fw_cost(M, lam, d):
    """정류소마다 통과 시각을 줄 세워 앞뒤 간격 h → 승차율 λ(앞 통과 시각의 시간대) × (h²/2 + 20 × max(h−20, 0)) 합: 처음 대기 + 20분 넘김 벌점 어림"""
    T = np.sort(M + d[:, None], axis=0)
    h = np.diff(T, axis=0)
    ok = (T[1:] < 1e5)
    hr = np.floor(np.where(ok, T[:-1], 0.0) / 60.0).astype(np.int64) % 24
    l = lam[np.arange(M.shape[1])[None, :], hr]
    return float(np.sum(np.where(ok, l * (h * h / 2.0 + 20.0 * np.maximum(h - 20.0, 0.0)), 0.0)))


def ecost(arr, idx, dl, buffer):
    CR, CD, DD, KA, A0, DA, F = (arr[x] for x in ('CR', 'CD', 'DD', 'KA', 'A0', 'DA', 'F'))
    A = (A0[idx] + dl[KA[idx]])[:, None] + DA[idx]                    # (n, K)
    cr = CR[idx]
    Dd = np.where((cr >= 0)[:, :, None], CD[idx][:, :, None] + dl[np.maximum(cr, 0)][:, :, None] + DD[idx], np.inf)   # (n, Kc, K)
    gap = np.where(Dd >= A[:, None, :] + buffer - 1e-9, Dd - A[:, None, :], np.inf)
    wt = np.minimum(gap.min(1), CAP)                                   # (n, K)
    return F[idx] * xb.cx(wt).mean(1), F[idx] * wt.mean(1)


def search(arr, runs, vid, st, bnd, delta, band, secs, buffer, seed=0, FW=None, w1=0.0):
    rng = np.random.default_rng(seed)
    nR = len(runs); E = len(arr['F'])
    aff = [set() for _ in range(nR)]
    for e in range(E):
        aff[arr['KA'][e]].add(e)
        for g in arr['CR'][e][arr['CR'][e] >= 0]:
            aff[g].add(e)
    aff = [np.array(sorted(x), np.int64) for x in aff]
    LO = np.array([bnd.get(rk, (0.0, 0.0))[0] for rk in runs]); HI = np.array([bnd.get(rk, (0.0, 0.0))[1] for rk in runs])
    fixed = (HI - LO) < 0.5
    t0 = np.zeros(nR); nb = {}
    for rt, (rr, at) in st.items():
        for k, (s0, t) in enumerate(rr):
            t0[vid[(rt, k)]] = t
        for s0 in sorted(set(s for s, _ in rr)):
            ks = sorted([k for k, (s, t) in enumerate(rr) if s == s0], key=lambda k: rr[k][1])
            gl = [vid[(rt, k)] for k in ks]
            for i, g in enumerate(gl):
                nb[g] = (gl[i - 1] if i > 0 else -1, gl[i + 1] if i + 1 < len(gl) else -1)

    def ok(g, v, dl):
        if not (LO[g] - 1e-9 <= v <= HI[g] + 1e-9):
            return False
        p, n = nb.get(g, (-1, -1))
        for a, b in ((p, g), (g, n)):
            if a < 0 or b < 0:
                continue
            da = v if a == g else dl[a]; db = v if b == g else dl[b]
            h0 = t0[b] - t0[a]; h = h0 + db - da
            if h < 3.0 or not ((1 - band) * h0 - 1e-9 <= h <= (1 + band) * h0 + 1e-9):
                return False
        return True
    dl = np.zeros(nR)
    rix = {rt: np.array([vid[(rt, k)] for k in range(len(st[rt][0]))]) for rt in st}
    rt_of = {vid[(rt, k)]: rt for rt in st for k in range(len(st[rt][0]))}
    use_fw = FW is not None and w1 > 0
    fw = {rt: fw_cost(FW[rt][0], FW[rt][1], dl[rix[rt]]) for rt in st} if use_fw else {}
    cur = ecost(arr, np.arange(E), dl, buffer)[0]; tot = cur.sum() + w1 * sum(fw.values())
    best, best_dl = tot, dl.copy()
    vals = np.arange(-int(delta), int(delta) + 1, dtype=float)
    ts = time.time(); sweeps = kicks = 0
    while time.time() - ts < secs:
        improved = True
        while improved and time.time() - ts < secs:
            improved = False; sweeps += 1
            for g in rng.permutation(nR):
                if fixed[g] or (len(aff[g]) == 0 and not use_fw):
                    continue
                rt = rt_of.get(g)
                idx = aff[g]; old = dl[g]; bv = old
                bc = (cur[idx].sum() if len(idx) else 0.0) + (w1 * fw[rt] if use_fw else 0.0)
                for v in vals:
                    if v == old or not ok(g, v, dl):
                        continue
                    dl[g] = v
                    c = (ecost(arr, idx, dl, buffer)[0].sum() if len(idx) else 0.0) + (w1 * fw_cost(FW[rt][0], FW[rt][1], dl[rix[rt]]) if use_fw else 0.0)
                    if c < bc - 1e-9:
                        bv, bc = v, c
                dl[g] = bv
                if bv != old:
                    if len(idx):
                        cur[idx] = ecost(arr, idx, dl, buffer)[0]
                    if use_fw:
                        fw[rt] = fw_cost(FW[rt][0], FW[rt][1], dl[rix[rt]])
                    tot = cur.sum() + w1 * sum(fw.values()); improved = True
        if tot < best - 1e-9:
            best, best_dl = tot, dl.copy()
        dl = best_dl.copy(); kicks += 1
        free = np.where(~fixed)[0]
        for g in rng.choice(free, size=min(6, len(free)), replace=False):
            v = float(rng.integers(-int(delta), int(delta) + 1))
            if ok(g, v, dl):
                dl[g] = v
        cur = ecost(arr, np.arange(E), dl, buffer)[0]
        if use_fw:
            fw = {rt: fw_cost(FW[rt][0], FW[rt][1], dl[rix[rt]]) for rt in st}
        tot = cur.sum() + w1 * sum(fw.values())
    return best_dl, dict(sweeps=sweeps, kicks=kicks, secs=round(time.time() - ts, 1), obj=float(best))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--plan', default='base')
    ap.add_argument('--samples', type=int, default=24)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--cover', type=float, default=0.8)
    ap.add_argument('--delta', type=float, default=10.0)
    ap.add_argument('--band', type=float, default=0.3)
    ap.add_argument('--buffer', type=float, default=1.0)
    ap.add_argument('--tol-last', type=float, default=10.0)
    ap.add_argument('--time', type=float, default=600.0)
    ap.add_argument('--feeds', action='store_true', help='x3_feeders.py가 만든 지하철 막차 사건(x3_feed_<밤>.csv)을 더함')
    ap.add_argument('--feed-share', type=float, default=0.05)
    ap.add_argument('--feed-weight', type=float, default=1.0, help='지하철 연계 사건 무게(1 = N버스 갈아타기와 같게)')
    ap.add_argument('--no-xfer', action='store_true', help='N버스끼리 갈아타기 사건을 빼고 지하철 연계만')
    ap.add_argument('--first-weight', type=float, default=1.0, help='처음 대기 어림 무게(0이면 갈아타기만: x2_pulse_bound와 같은 목적)')
    ap.add_argument('--seed0', type=int, default=41000)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--save', default='')
    a = ap.parse_args()
    nt = NT[a.night]
    t00 = time.time()
    xb.BAND[0] = a.band
    net = sim.Net(nt, speed=True)
    base = json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8'))
    plan = json.load(open(os.path.join(D, f'scen_v6_{a.plan}_{nt}.json'), encoding='utf-8'))
    st = xb.stop_times(net, plan)
    ev = []
    nx = nf = 0
    if not a.no_xfer:
        X = pd.read_csv(os.path.join(D, f'xfer_{nt}.csv'))
        X = X[(X['walk'] <= 10) & (X['ra'] != X['rb'])]
        ev, _, _ = build_events_ia(X, st, a.cover)
        nx = len(ev)
    if a.feeds:
        Fd = pd.read_csv(os.path.join(D, f'x3_feed_{nt}.csv'), encoding='utf-8-sig')
        for r in Fd.itertuples(index=False):
            if r.rb in st:
                ev.append(('SUB', 0, float(r.a0), r.rb, int(r.ib), float(r.walk), float(r.alight_pt) * a.feed_share * a.feed_weight, -1))
        nf = len(ev) - nx
    sig, _ = eval_v6.dep_sigma(nt)
    print(f'{nt} 사건 갈아타기 {nx}, 지하철 {nf}, 표본 {a.samples}밤 만드는 중', flush=True)
    devs = dev_samples(net, plan, base, a.samples, a.k, a.seed0, sig)
    devs_out = dev_samples(net, plan, base, a.samples, a.k, a.seed0 + 5000, sig)
    runs = [(rt, k) for rt in st for k in range(len(st[rt][0]))] + [('SUB', 0)]
    vid = {rk: i for i, rk in enumerate(runs)}
    bnd = xb.run_bounds(st, base, a.delta, a.tol_last)
    bnd[('SUB', 0)] = (0.0, 0.0)
    arr = build_arrays(ev, st, vid, devs, a.delta)
    arr_o = build_arrays(ev, st, vid, devs_out, a.delta)
    print(f'표본 배열 {time.time() - t00:.0f}s, 후보 열 {arr["CR"].shape[1]}', flush=True)
    E = len(ev); isx = np.array([e[0] != 'SUB' for e in ev])
    z = np.zeros(len(runs))
    c0, w0 = ecost(arr, np.arange(E), z, a.buffer); co0, wo0 = ecost(arr_o, np.arange(E), z, a.buffer)
    FW = first_wait_setup(net, plan, nt)
    dl, info = search(arr, runs, vid, st, bnd, a.delta, a.band, a.time, a.buffer, a.seed, FW, a.first_weight)
    fw0 = sum(fw_cost(FW[rt][0], FW[rt][1], np.zeros(len(st[rt][0]))) for rt in st)
    fw1 = sum(fw_cost(FW[rt][0], FW[rt][1], np.array([dl[vid[(rt, k)]] for k in range(len(st[rt][0]))])) for rt in st)
    c1, w1 = ecost(arr, np.arange(E), dl, a.buffer); co1, wo1 = ecost(arr_o, np.arange(E), dl, a.buffer)

    def part(c, w, m):
        fsum = arr['F'][m].sum()
        return c[m].sum(), (w[m].sum() / fsum if fsum > 0 else np.nan)
    lines = [f'## {time.strftime("%Y-%m-%d %H:%M")} {nt}, 시작 {a.plan}, 표본 {a.samples}밤(k {a.k}, 출발 변동 {sig:.2f}분), Δ ±{a.delta:g}분, 간격 1±{a.band:g}배, 여유 {a.buffer:g}분, 처음 대기 무게 {a.first_weight:g}'
             + (f', 지하철 연계(비율 {a.feed_share:g}, 무게 {a.feed_weight:g})' if a.feeds else ''), '',
             f'사건: 갈아타기 {nx}, 지하철 {nf}, 풀이 좌표 하강 {info["sweeps"]}번, 흔들기 {info["kicks"]}번, {info["secs"]}초', '',
             '| 묶음 | 표본 안: 시작 → 고른 옮김 | 표본 밖: 시작 → 고른 옮김 | 평균 대기(표본 밖, 분) |', '|---|---|---|---|']
    for nm, m in (('N버스 갈아타기', isx), ('지하철 → N버스', ~isx), ('합', np.ones(E, bool))):
        if m.sum() == 0:
            continue
        a_, _ = part(c0, w0, m); b_, _ = part(c1, w1, m); ao, wa = part(co0, wo0, m); bo, wb = part(co1, wo1, m)
        lines.append(f'| {nm} | {a_:.0f} → {b_:.0f} ({100 * (b_ - a_) / a_:+.1f}%) | {ao:.0f} → {bo:.0f} ({100 * (bo - ao) / ao:+.1f}%) | {wa:.2f} → {wb:.2f} |')
    lines.append(f'| 처음 대기 어림(결정적, λ × (h²/2 + 20 × (h−20)+)) | {fw0:.0f} → {fw1:.0f} ({100 * (fw1 - fw0) / fw0:+.2f}%, {fw1 - fw0:+.0f}) | | 무게 {a.first_weight:g} |')
    mv = dl[:-1][[rt != 'N30' for rt, k in runs[:-1]]]
    lines += ['', f'옮김: |δ| 평균 {np.mean(np.abs(mv)):.2f}분, 3분 넘게 옮긴 운행 {int((np.abs(mv) > 3).sum())}개 / {len(mv)}개']
    if a.save:
        out = {rt: [[int(s0), round(float(t) + float(dl[vid[(rt, k)]]), 3)] for k, (s0, t) in enumerate(st[rt][0])] for rt in st}
        for rt in plan:
            out.setdefault(rt, plan[rt])
        json.dump(out, open(os.path.join(D, f'scen_v6_{a.save}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        lines.append(f'저장: `scen_v6_{a.save}_{nt}.json`')
    lines += ['', '읽는 법: 갈아타기 벌점 c_x × 흐름의 표본 평균. 표본 밖 = 고를 때 쓰지 않은 다른 난수 밤(과적합 확인). 처음 대기는 목적에 없음: 정밀 평가기(scen_grid_eval)로 확인.', '']
    os.makedirs(L, exist_ok=True)
    with open(os.path.join(L, f'x2_robust_{nt}.md'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
