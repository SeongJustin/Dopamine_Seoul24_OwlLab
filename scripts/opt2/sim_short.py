# -*- coding: utf-8 -*-
"""짧은 회차 운행 평가기: sim_v1.simulate에 짧은 운행을 더한 것

sim_v1과 다른 점
- 버스마다 정류소 순서 seq(전 구간 = 한 바퀴 s0 … s0, 짧은 운행 = s0 … c, P턴, c′ … s0). 끝 판정은 step < len(seq) − 1.
- P턴 구간 시간 = P턴분 × vf × 흔들림 + 건너뛴 종점 대기(같은 출발 전 구간 운행이 그 구간에 들어갈 계획 시각의 중앙값 × vf × 그 구간 흔들림).
- 짧은 운행은 내릴 곳이 그 운행의 남은 정류소 안인 승객만 태움(알아보는 비율 recog). 전 구간 운행은 기본 규칙(모두 태움, elig_full='all')
  또는 민감도(남은 정류소 안만, 'reach').
- 줄 처리: 승객 번호(pid)로 탄 사람을 적고, 못 타는(자격 없는) 사람은 건너뜀. 자격 있는 사람만 지나침 +1.
- 난수: 기준 안 A(base_scen)의 노선별 운행 순번 난수(vf, ddep 및 Z, sim_v1과 같은 순서)를 (같은 종점, 출발 차 ≤ 0.01분) 짝(전 구간 운행만)에게 줌.
  짝 있는 운행은 출발 시각도 A 값을 씀(파일의 반올림 차이를 지움).
  짝 없는 운행(새 운행)은 운행 열쇠 [seed, crc, 4, s0, round(t0×100) + 10⁶, c + 1 (전 구간 0)].
  처음 승객 알아보기 [seed, crc, 5]. 갈아탄 승객은 승객 열쇠 [seed, 8, 처음 승객 번호, 갈아탄 횟수](xfer_rng='key') 또는 sim_v1과 같은 방식('legacy', 난수 [seed, 7] 한 줄).
- 출발 흔들림: 짝 있는 운행 = A의 표준정규 × dep_sd_base, 새 운행 = 자기 표준정규 × dep_sd_new.
- 정차 0, 기다리기 및 앱 없음.
"""
import os, sys
_HERE = os.path.dirname(os.path.abspath(__file__))     # scripts/opt2(sim 및 policy_trim 등을 같은 폴더에서 읽음)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import heapq, math, bisect, zlib
import numpy as np, pandas as pd
import sim

HOURS = sim.HOURS
hour_index = sim.hour_index
H01 = HOURS.index(1)
TURN = 10.0                  # 운행 사이 쉬는 시간(opt_v6.TURN과 같음)
KEY_OFF = 1_000_000          # 운행 열쇠: round(t0 × 100)이 음수일 수 있어 더함
PAY_MODES = ('pturn', 'none', 'start')


def seq_of(N, s0, c=None, cp=None):
    """정류소 순서. c가 None이면 전 구간(N + 1칸), 아니면 s0 … c, c′ … s0"""
    if c is None:
        return [(s0 + k) % N for k in range(N + 1)]
    out = [s0]; k = s0
    while k != c:
        k = (k + 1) % N; out.append(k)
        assert len(out) <= N + 1, (s0, c, cp)
    out.append(cp); k = cp
    while k != s0:
        k = (k + 1) % N; out.append(k)
        assert len(out) <= 2 * N + 2, (s0, c, cp)
    return out


def make_run(net, rt, s0, t0, c=None, cp=None, pturn=4.0, dwell_segs=(), pay='pturn'):
    """계획 운행 하나. 전 구간이면 sim.plan_passes와 같은 계획 시각(같은 덧셈 순서).
    pturn=None이면 회차 구간도 원래 구간 시간(시험용: 전 구간을 짧은 운행 표현으로)"""
    assert pay in PAY_MODES
    r = net.r[rt]; N = r['N']
    s0 = int(s0); t0 = float(t0)
    seq = seq_of(N, s0, c, cp)
    L = len(seq) - 1
    kp = None; dwell = []
    if c is not None:
        kp = next(k for k in range(L) if seq[k] == c and seq[k + 1] == cp)
        trav = {seq[k] for k in range(L) if (k != kp or pturn is None)}
        if pturn is not None and pay != 'none':
            ft = sim.plan_passes(net, rt, [(s0, t0)])[0][1]
            for j in sorted(dwell_segs):
                if j not in trav:
                    m = (j - s0) % N
                    h = hour_index(ft[m])
                    dwell.append((int(j), int(h), float(r['med'][j, h])))
    dsum = sum(x[2] for x in dwell)
    t = t0; times = [t]
    for k in range(L):
        if kp is not None and k == kp and pturn is not None:
            tt = pturn + (dsum if pay == 'pturn' else 0.0)
        else:
            tt = r['med'][seq[k], hour_index(t)]
        t += tt; times.append(t)
    dur = float(times[-1] - times[0])
    return {'rt': rt, 's0': s0, 't0': t0, 'c': (None if c is None else int(c)), 'cp': (None if cp is None else int(cp)),
            'pturn': pturn, 'seq': np.array(seq, dtype=np.int64), 'times': np.array(times), 'kp': kp, 'dwell': dwell, 'pay': pay,
            'dur': dur, 'charged': dur + (dsum if pay == 'start' else 0.0), 'kind': 'F' if c is None else 'S'}


def runs_from_scen(net, scen, **kw):
    """시나리오 json(두 칸) → 전 구간 운행 목록"""
    out = {}
    for rt, v in scen.items():
        for x in v:
            assert len(x) == 2, f'두 칸이 아닌 운행: {rt} {x}'
        out[rt] = [make_run(net, rt, s0, t0, **kw) for s0, t0 in v]
    return out


def simulate_short(net, runs, base_scen, seed=0, cap=50, crush=70, sigma_v=0.06, noise_k=0.25, xfer=None, demand_scale=1.0,
                   dep_sd_base=0.0, dep_sd_new=0.0, win_scen=None, lead=30.0, recog=1.0, elig_full='all', xfer_rng='key',
                   pturn_jitter=True, pair_short=False, pair_tol=0.01, short_rule='reach', pax=None):
    """runs: {노선: [make_run 결과]}. base_scen: 기준 안 A {노선: [(s0, t0)]}(난수 짝). win_scen 기본 = base_scen.
    dep_sd_base: 숫자(모든 짝 운행 같은 크기) 또는 {노선: 분}(노선별: A가 현행이 아닐 때 eval_v6.dep_map처럼).
    돌려줌: 승객 표 P, 버스 표 B (sim_v1.kpi에 그대로 넣을 수 있음)
    시험용: short_rule='all'(짧은 운행도 모두 태움), pax=[(노선, 정류소, 온 시각, 내릴 곳)](처음 승객을 직접 줌)"""
    assert elig_full in ('all', 'reach') and xfer_rng in ('key', 'legacy') and short_rule in ('reach', 'all')
    if win_scen is None:
        win_scen = base_scen
    routes = sorted(rt for rt in runs if runs[rt])
    # 버스 및 난수
    buses = []                    # run dict
    vf, ddep, Zs, Zp, Zd, pairA, tdep0 = [], [], [], [], [], [], []      # tdep0: 계획 출발(짝 있는 운행은 A의 출발 시각)
    prng, urng, rrng = {}, {}, {}
    for rt in routes:
        N = net.r[rt]['N']
        hh_ = zlib.crc32(rt.encode())
        A = sorted(base_scen.get(rt, []), key=lambda x: x[1])
        nA = len(A)
        dsb = dep_sd_base[rt] if isinstance(dep_sd_base, dict) else dep_sd_base     # 짝 운행 출발 흔들림 크기(노선별도 받음)
        brng = np.random.default_rng([seed, hh_, 2])
        vfA = np.exp(brng.normal(0, sigma_v * noise_k, nA)) if noise_k > 0 else np.ones(nA)
        ddA = brng.standard_normal(nA)
        zzA = brng.standard_normal((nA, N + 1))
        used = [False] * nA
        for ru in sorted(runs[rt], key=lambda x: x['t0']):
            j = None
            if ru['kind'] == 'F' or pair_short:        # 짝은 전 구간 운행끼리만(pair_short는 시험용: 짧은 운행도 짝지음)
                cand = [k for k, (sA, tA) in enumerate(A) if int(sA) == ru['s0'] and abs(float(tA) - ru['t0']) <= pair_tol]
                assert len(cand) <= 1, (rt, ru['s0'], ru['t0'], cand)
                if cand:
                    j = cand[0]
                    assert not used[j], ('A 운행 하나에 짝 둘', rt, ru['s0'], ru['t0'])
                    used[j] = True
            buses.append(ru); pairA.append(-1 if j is None else j); tdep0.append(ru['t0'] if j is None else float(A[j][1]))
            L = len(ru['seq']) - 1
            if j is not None:
                vf.append(float(vfA[j])); ddep.append(float(ddA[j]) * dsb); Zs.append(zzA[j]); Zp.append(0.0); Zd.append(np.zeros(len(ru['dwell'])))
            else:
                ck = 0 if ru['c'] is None else ru['c'] + 1
                kr = np.random.default_rng([seed, hh_, 4, ru['s0'], int(round(ru['t0'] * 100)) + KEY_OFF, ck])
                v = kr.normal(0, 1.0)
                vf.append(float(np.exp(v * sigma_v * noise_k)) if noise_k > 0 else 1.0)
                ddep.append(float(kr.standard_normal()) * dep_sd_new)
                Zs.append(kr.standard_normal(L + 1)); Zp.append(float(kr.standard_normal())); Zd.append(kr.standard_normal(len(ru['dwell'])))
        prng[rt] = np.random.default_rng([seed, hh_, 1])
        urng[rt] = np.random.default_rng([seed, hh_, 3])
        rrng[rt] = np.random.default_rng([seed, hh_, 5])
    nb = len(buses)
    xrng = np.random.default_rng([seed, 7])
    # 버스별 자리표(남은 정류소 판정): 정류소 → 마지막으로 나오는 자리
    posl = []
    for ru in buses:
        d = {}
        for k, s in enumerate(ru['seq']):
            d[int(s)] = k
        posl.append(d)
    # 승객(따로 오는 사람): sim_v1과 같은 순서 및 같은 난수
    q = {}
    pax_arr, pax_stop, pax_route, pax_x, pax_dest = [], [], [], [], []
    pu_x, pu_t, pu_r, root, depth = [], [], [], [], []
    pid = 0
    inflow = xfer['inflow'] if xfer else {}
    for rt in (routes if pax is None else []):
        r = net.r[rt]; N = r['N']
        rng_p = prng[rt]
        wp = [[] for _ in range(N)]
        for seq_, times_ in sim.plan_passes(net, rt, sorted(win_scen[rt], key=lambda x: x[1])):
            for i_, t_ in zip(seq_[:-1], times_[:-1]):
                wp[i_].append(t_)
        for i_ in range(N):
            wp[i_].sort()
        for i in range(N):
            if not wp[i] or r['P'][i].sum() == 0:
                continue
            first, last = wp[i][0], wp[i][-1]
            lst = []
            for hi, h in enumerate(HOURS):
                lam = r['lam'][i, hi] * demand_scale
                if xfer:
                    lam = max(lam - inflow.get((rt, i, hi), 0.0) * demand_scale, 0.0)
                if lam <= 0:
                    continue
                n = rng_p.poisson(lam)
                if n == 0:
                    continue
                h0 = (h - 24 if h >= 12 else h) * 60.0
                lo, hi_t = max(h0, first - lead), min(h0 + 60.0, last - 3.0)
                if hi_t <= lo:
                    arr = (last - 3.0 - rng_p.uniform(0, 10, n)) if h0 >= last - 3.0 else (first - rng_p.uniform(0, 10, n))
                else:
                    arr = rng_p.uniform(lo, hi_t, n)
                dest = rng_p.choice(N, size=n, p=r['P'][i])
                uu = urng[rt].random((n, 2))
                pu_x.extend(uu[:, 0].tolist()); pu_t.extend(uu[:, 1].tolist())
                pu_r.extend(rrng[rt].random(n).tolist())
                for a, d in zip(arr, dest):
                    lst.append([float(a), int(d), pid]); pax_arr.append(float(a)); pax_stop.append(i); pax_route.append(rt); pax_x.append(False)
                    pax_dest.append(int(d)); root.append(pid); depth.append(0)
                    pid += 1
            lst.sort()
            q[(rt, i)] = lst
    if pax is not None:
        for rt_, i_, a_, d_ in pax:
            q.setdefault((rt_, int(i_)), []).append([float(a_), int(d_), pid])
            pax_arr.append(float(a_)); pax_stop.append(int(i_)); pax_route.append(rt_); pax_x.append(False); pax_dest.append(int(d_))
            root.append(pid); depth.append(0); pu_x.append(0.5); pu_t.append(0.5); pu_r.append(0.5)
            pid += 1
        for k_ in q:
            q[k_].sort()
    ptr = {k: 0 for k in q}
    board_t = {}; board_bus = {}; passed = {}
    onboard = [dict() for _ in range(nb)]
    load = np.zeros(nb, np.int32); maxload = np.zeros(nb, np.int32); nboard = np.zeros(nb, np.int32); ncross = np.zeros(nb, np.int32)
    nalight = np.zeros(nb, np.int32)
    crowd_min = np.zeros(nb)
    t_end = np.full(nb, np.nan)
    heap = []; ctr = 0
    for b, ru in enumerate(buses):
        heapq.heappush(heap, (tdep0[b] + ddep[b], ctr, b, 0, 0)); ctr += 1
    outp = xfer['out'] if xfer else {}

    def reach(b, step, d):
        return posl[b].get(d, -1) > step

    def board_at(b, rt, i, t, step):
        lst = q.get((rt, i))
        if lst is None:
            return 0
        p0 = ptr[(rt, i)]
        room = crush - load[b]
        short = buses[b]['kind'] == 'S'
        allok = (short_rule == 'all') if short else (elig_full == 'all')
        k = p0; nbd = 0
        while k < len(lst) and lst[k][0] <= t:
            a, d, p_ = lst[k]
            k += 1
            if p_ in board_t:
                continue
            if not allok:
                if not reach(b, step, d):
                    continue
                if short and recog < 1.0 and pu_r[p_] >= recog:
                    continue
            if room > 0:
                board_t[p_] = t; board_bus[p_] = b; onboard[b].setdefault(d, []).append(p_); load[b] += 1; room -= 1; nbd += 1
                if allok and not reach(b, step, d):
                    ncross[b] += 1
            else:
                passed[p_] = passed.get(p_, 0) + 1
        k2 = p0
        while k2 < len(lst) and lst[k2][2] in board_t:
            k2 += 1
        ptr[(rt, i)] = k2
        maxload[b] = max(maxload[b], load[b])
        nboard[b] += nbd
        return nbd

    sig_med = {rt: np.median(net.r[rt]['sig'], axis=0) for rt in routes}     # P턴 흔들림: 노선 및 시간대 구간 σ의 중앙값
    while heap:
        t, _, b, step, kind = heapq.heappop(heap)
        ru = buses[b]; rt = ru['rt']
        r = net.r[rt]
        seq = ru['seq']; L = len(seq) - 1
        i = int(seq[step])
        alight = onboard[b].pop(i, [])
        na = len(alight); load[b] -= na; nalight[b] += na
        if na and xfer:
            hi = hour_index(t)
            o = outp.get((rt, i, hi))
            if o is not None:
                p_tot, tg = o
                for p_ in alight:
                    if pu_x[p_] >= p_tot:
                        continue
                    u = pu_t[p_]
                    for rb, ib, wk, c in tg:
                        if u <= c:
                            break
                    rr = net.r[rb]
                    if rr['P'][ib].sum() == 0:
                        continue
                    kr = np.random.default_rng([seed, 8, root[p_], depth[p_] + 1])
                    if xfer_rng == 'key':
                        d = int(kr.choice(rr['N'], p=rr['P'][ib])); ux, ut = kr.random(2); urc = kr.random()
                    else:
                        d = int(xrng.choice(rr['N'], p=rr['P'][ib])); ux = float(xrng.random()); ut = float(xrng.random()); urc = kr.random()
                    a = t + wk
                    lst = q.setdefault((rb, ib), [])
                    ptr.setdefault((rb, ib), 0)
                    bisect.insort(lst, [a, d, pid])
                    pax_arr.append(a); pax_stop.append(ib); pax_route.append(rb); pax_x.append(True); pax_dest.append(d)
                    pu_x.append(float(ux)); pu_t.append(float(ut)); pu_r.append(float(urc))
                    root.append(root[p_]); depth.append(depth[p_] + 1)
                    pid += 1
        if step < L:
            board_at(b, rt, i, t, step)
        tdep = t
        if step < L:
            hix = hour_index(tdep)
            if ru['kp'] is not None and step == ru['kp'] and ru['pturn'] is not None:
                sdp = noise_k * max(float(sig_med[rt][hix]) ** 2 - sigma_v ** 2, 0.0004) ** 0.5
                tt = ru['pturn'] * vf[b] * (math.exp(sdp * Zp[b]) if (pturn_jitter and sdp > 0) else 1.0)
                if ru['pay'] == 'pturn':
                    for (j, h, m), z in zip(ru['dwell'], Zd[b]):
                        sdj = noise_k * max(r['sig'][j, h] ** 2 - sigma_v ** 2, 0.0004) ** 0.5
                        tt += m * vf[b] * (math.exp(sdj * z) if sdj > 0 else 1.0)
            else:
                seg = i
                sd_seg = noise_k * max(r['sig'][seg, hix] ** 2 - sigma_v ** 2, 0.0004) ** 0.5
                tt = r['med'][seg, hix] * vf[b] * (math.exp(sd_seg * Zs[b][step]) if sd_seg > 0 else 1.0)
            crowd_min[b] += max(int(load[b]) - cap, 0) * tt
            heapq.heappush(heap, (tdep + tt, ctr, b, step + 1, 0)); ctr += 1
        else:
            t_end[b] = tdep
    n = len(pax_arr)
    bt = np.array([board_t.get(p, np.nan) for p in range(n)])
    bb = np.array([board_bus.get(p, -1) for p in range(n)])
    kinds = np.array([ru['kind'] for ru in buses] + ['-'])
    P = pd.DataFrame({'route': pax_route, 'stop': pax_stop, 'arr': pax_arr, 'wait': bt - np.array(pax_arr),
                      'passed': [passed.get(p, 0) for p in range(n)], 'stranded': np.isnan(bt), 'xfer': pax_x,
                      'dest': pax_dest, 'root': root, 'depth': depth, 'bus': bb, 'bus_kind': kinds[bb]})
    B = pd.DataFrame({'route': [ru['rt'] for ru in buses], 'start': [ru['s0'] for ru in buses], 'dep': tdep0,
                      'end': t_end, 'maxload': maxload, 'crowd_pax_min': crowd_min, 'hold_min': np.zeros(nb), 'hold_pax_min': np.zeros(nb),
                      'boards': nboard, 'kind': [ru['kind'] for ru in buses], 'c': [ru['c'] for ru in buses], 'cp': [ru['cp'] for ru in buses],
                      'dwell_plan': [sum(x[2] for x in ru['dwell']) for ru in buses], 'dur_plan': [ru['dur'] for ru in buses],
                      'pairA': pairA, 'ncross': ncross, 'nalight': nalight})
    return P, B
