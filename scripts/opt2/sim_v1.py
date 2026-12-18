"""2단계 최적화: 평가기 v1: 노선 사이 갈아타기 + 연결 기다리기(앞 차가 뒤 차 기다림) + 거점 펄스

sim.py와 같은 버스 및 승객 모형(구간 시간 로그정규 × noise_k, 편한 정원 50 및 꽉 찬 정원 70, FIFO)에 다음을 더함.
 1) 모든 노선을 한 사건 줄(heap)에서 함께 돌림.
 2) 갈아타기: 노선 ra 정류소 ia에서 내린 승객이 시간대별 확률로 노선 rb 정류소 ib로 걸어가(걷는 시간) 줄에 섬.
    확률 = (환승 흐름, xfer_<밤유형>.csv: xfer_rebuild.py) ÷ (현행 시간표에서 그 정류소 및 시간대에 내리는 사람 수, 미리 돌려 셈).
    갈아타는 사람이 생기는 만큼 rb 및 ib의 따로 오는 승객(TOPIS 승차)은 줄임(전체 승차 수를 그대로 두려고).
 3) 연결 기다리기(hold): 차 x가 정류소를 떠나려 할 때, 갈아탈 사람을 태워 오는 다른 노선 차 y가 w분 안에 닿을 것으로
    보이면(현재 위치 + 구간 중앙값으로 예측) 그때까지(최대 w분) 기다렸다가 다시 태우고 떠남.
    mode='conn': 환승 흐름이 min_flow(명/밤) 이상인 모든 연결. mode='pulse': 정한 거점 정류소에서만, 흐름이 있는 모든 연결.
    mode='cb': 이득 및 손해 비교: (그 차가 데려올 갈아탈 사람 기댓값 × 놓치면 기다릴 다음 차까지 간격)이
               (기다리는 분 × (차 안 승객 + 뒤에서 늦어질 사람 어림 down))보다 클 때만 기다림.
 4) 지표: 처음 기다림과 갈아탈 때 기다림을 따로, 기다린 차 시간 및 그동안 차 안 승객이 늦어진 분(기다리기의 비용).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg  # 자료 및 기록 폴더 준비
import heapq, math, bisect, zlib
import numpy as np, pandas as pd
import sim

HOURS = sim.HOURS
hour_index = sim.hour_index


def prepare_xfer(net, xfer_csv, base_scen, seeds=(11, 12, 13), noise_k=0.25, walk_max=None, **simkw):
    """환승 확률 표: out[(r,i,hi)] = (p_total, [(rb, ib, walk, cum_prob)]), inflow[(r,i,hi)] = 명/밤
    walk_max:주면 걷기 walk_max분 이하 및 다른 노선으로 가는 연결만 씀(공동 탐색 평가기 vec_joint와 같은 자료)"""
    X = pd.read_csv(xfer_csv)
    if walk_max is not None:
        X = X[(X['walk'] <= walk_max) & (X['ra'] != X['rb'])]
    # 현행 시간표에서 정류소 및 시간대별 내리는 사람 수(밤 평균)
    cnt = {}
    for sd in seeds:
        P, B, AL = simulate(net, base_scen, seed=sd, noise_k=noise_k, xfer=None, return_alight=True, **simkw)
        for k, v in AL.items():
            cnt[k] = cnt.get(k, 0.0) + v / len(seeds)
    out, inflow = {}, {}
    for (ra, ia, hr), g in X.groupby(['ra', 'ia', 'hour']):
        hi = HOURS.index(int(hr))
        f = float(g['flow'].sum())
        e = cnt.get((ra, int(ia), hi), 0.0)
        if e <= 0:
            continue
        p = min(1.0, f / e)
        w = g['flow'].to_numpy() / f
        tg = [(rb, int(ib), float(wk), float(c)) for rb, ib, wk, c in zip(g['rb'], g['ib'], g['walk'], np.cumsum(w))]
        out[(ra, int(ia), hi)] = (p, tg)
        for rb, ib, wk, fl in zip(g['rb'], g['ib'], g['walk'], g['flow']):
            k = (rb, int(ib), hi)
            inflow[k] = inflow.get(k, 0.0) + float(fl) * p * e / f if f > 0 else 0.0
    # 연결 목록(받는 쪽 기준): (rb, ib) → [(ra, ia, walk, 밤 흐름)]
    conn = {}
    for (ra, ia, rb, ib), g in X.groupby(['ra', 'ia', 'rb', 'ib']):
        byh = {HOURS.index(int(h)): float(f) for h, f in zip(g['hour'], g['flow'])}
        conn.setdefault((rb, int(ib)), []).append((ra, int(ia), float(g['walk'].iloc[0]), float(g['flow'].sum()), byh))
    return {'out': out, 'inflow': inflow, 'conn': conn, 'alight': cnt}


def simulate(net, scen, seed=0, cap=50, crush=70, app_share=0.0, sigma_v=0.06, dwell=(0.0, 0.03, 0.0), noise_k=0.25,
             demand_scale=1.0, xfer=None, hold=None, return_alight=False, hub_stops=None, route_rng=False, dep_sd=0.0, win_scen=None,
             dep_sd_by_route=None, lead=30.0):
    """route_rng: 노선마다 승객 및 버스 난수를 seed와 노선 이름으로 따로 정함(sim.py와 같은 규칙: 승객 [seed, crc, 1],
    버스 [seed, crc, 2]). 구간 흔들림은 버스 및 구간마다 미리 뽑아 두어(사건 순서와 무관) 기다리기 규칙끼리도 같은 흔들림을 씀.
    갈아탈지 및 어디로 갈지는 승객마다 미리 뽑은 균등난수로 정함([seed, crc, 3]). dep_sd: 차고지 출발 흔들림(분)."""
    rng = np.random.default_rng(seed)
    routes = [rt for rt in scen if scen[rt]]
    if route_rng:
        routes = sorted(routes)
    # 버스
    buses = []                                   # (route, s0, t0)
    for rt in routes:
        for s0, t0 in sorted(scen[rt], key=lambda x: x[1]):
            buses.append((rt, int(s0), float(t0)))
    nb = len(buses)
    Z = None; prng = {}; urng = {}
    ddep = np.zeros(nb)
    if route_rng:
        vf = np.ones(nb); Z = [None] * nb
        b0 = 0
        for rt in routes:
            nbr = len(scen[rt]); Nr = net.r[rt]['N']
            hh_ = zlib.crc32(rt.encode())
            brng = np.random.default_rng([seed, hh_, 2])
            if noise_k > 0:
                vf[b0:b0 + nbr] = np.exp(brng.normal(0, sim._bus_sd(sigma_v, noise_k), nbr))   # OPT2_BUS_SD가 있으면 버스 흔들림 크기를 따로(sim._bus_sd)
            sd_r = dep_sd_by_route.get(rt, dep_sd) if dep_sd_by_route else dep_sd
            ddep[b0:b0 + nbr] = brng.standard_normal(nbr) * sd_r     # 늘 표준정규 × 크기(크기만 달라도 같은 난수 흐름)
            zz = brng.standard_normal((nbr, Nr + 1))
            for j in range(nbr):
                Z[b0 + j] = zz[j]
            prng[rt] = np.random.default_rng([seed, hh_, 1])
            urng[rt] = np.random.default_rng([seed, hh_, 3])
            b0 += nbr
        xrng = np.random.default_rng([seed, 7])
    else:
        vf = np.exp(rng.normal(0, sim._bus_sd(sigma_v, noise_k), nb)) if noise_k > 0 else np.ones(nb)
        xrng = rng
    pu_x, pu_t = [], []                          # route_rng: 승객별 갈아탈지 및 갈 곳 균등난수
    # 계획 통과(승객 도착 창용)와 누적 중앙값(예측용)
    stop_plan = {}
    cum = {}
    for rt in routes:
        r = net.r[rt]; N = r['N']
        sp = [[] for _ in range(N)]
        for seq, times in sim.plan_passes(net, rt, [(s0, t0) for (rr, s0, t0) in buses if rr == rt]):
            for i, t in zip(seq[:-1], times[:-1]):
                sp[i].append(t)
        for i in range(N):
            sp[i].sort()
        stop_plan[rt] = sp
        cum[rt] = np.vstack([np.concatenate([[0.0], np.cumsum(r['med'][:, h])]) for h in range(len(HOURS))])   # (7, N+1)
    # 승객(따로 오는 사람)
    q = {}                                      # (rt, i) → 정렬된 [arr, dest, pid]
    pax_arr, pax_stop, pax_route, pax_x = [], [], [], []
    pid = 0
    inflow = xfer['inflow'] if xfer else {}
    for rt in routes:
        r = net.r[rt]; N = r['N']; sp = stop_plan[rt]
        rng_p = prng[rt] if route_rng else rng
        wp = sp                                       # win_scen(현행)이 있으면 승객 도착 창을 그 안으로 고정
        if win_scen is not None and win_scen.get(rt):
            wp = [[] for _ in range(N)]
            for seq, times in sim.plan_passes(net, rt, sorted(win_scen[rt], key=lambda x: x[1])):
                for i_, t_ in zip(seq[:-1], times[:-1]):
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
                if app_share > 0:
                    app = rng_p.random(n) < app_share
                    spa = np.array(sp[i])
                    for k in np.nonzero(app)[0]:
                        j = np.searchsorted(spa, arr[k])
                        if j < len(spa):
                            arr[k] = max(spa[j] - rng_p.uniform(2, 4), arr[k] - 60)
                dest = rng_p.choice(N, size=n, p=r['P'][i])
                if route_rng:
                    uu = urng[rt].random((n, 2))
                    pu_x.extend(uu[:, 0].tolist()); pu_t.extend(uu[:, 1].tolist())
                for a, d in zip(arr, dest):
                    lst.append([float(a), int(d), pid]); pax_arr.append(float(a)); pax_stop.append(i); pax_route.append(rt); pax_x.append(False)
                    pid += 1
            lst.sort()
            q[(rt, i)] = lst
    ptr = {k: 0 for k in q}
    board_t = {}; passed = {}
    # 사건
    onboard = [dict() for _ in range(nb)]
    load = np.zeros(nb, np.int32); maxload = np.zeros(nb, np.int32)
    nboard = np.zeros(nb, np.int32)                  # 운행(버스)별 탄 사람 수(이용이 적은 운행 찾기: policy_trim.py)
    crowd_min = np.zeros(nb); hold_min = np.zeros(nb); hold_pax_min = np.zeros(nb)
    t_end = np.full(nb, np.nan)
    nxt = {}                                    # 버스 → (다음 사건 시각, 다음 단계)
    heap = []
    ctr = 0
    for b, (rt, s0, t0) in enumerate(buses):
        heapq.heappush(heap, (t0 + ddep[b], ctr, b, 0, 0)); ctr += 1
        nxt[b] = (t0 + ddep[b], 0)
    by_route = {}
    for b, (rt, s0, t0) in enumerate(buses):
        by_route.setdefault(rt, []).append(b)
    alight_cnt = {}
    conn = xfer['conn'] if xfer else {}
    outp = xfer['out'] if xfer else {}
    w_hold = hold['w'] if hold else 0.0
    min_flow = hold.get('min_flow', 0.0) if hold else 0.0
    mode = hold.get('mode', 'conn') if hold else None
    cb_down = hold.get('down', 3.0) if hold else 0.0          # 기다리는 동안 뒤 정류소에서 늦어질 사람(어림)
    nh_cache = {}
    last_gap = hold.get('last_gap') if hold else None
    hub_only = bool(hold.get('hub_only', False)) if hold else False
    w_by = hold.get('w_by_stop') if hold else None          # 거점별 최대 기다림 {(노선, 정류소 순번): 분}: 공동 최적화 결과 확인용
    # mode='state': 학습한 거점 기다리기 정책(hold_rl2) 확인용: 빠른 평가기(vec_torch.evaluate lam=…)와 같은 규칙.
    #   거점에서 차가 떠나려 할 때, 다른 노선 차 y의 갈아탈 손님이 dl분 늦게 닿을 것으로 보이면(0 < dl ≤ H[거점, 시간대])
    #   그 차가 데려올 갈아탈 손님 기댓값 e_y(시간대 흐름 ÷ 그 시간대 운행 수)가 theta 이상이고,
    #   λ가 있으면 e_y × (다음 차까지 계획 간격 − dl) ≥ λ[거점, 시간대] × 차 안 승객 × dl 일 때만 기다림(가장 늦은 손님 + 0.3분, H까지).
    #   차 안 승객은 lam_load='actual'(그 차의 실제 승객, 기본) 또는 {(노선, 정류소): [7시간대 계획 부하]}(빠른 평가기와 같음).
    #   다음 차가 없으면(막차) 간격 gap_last분(빠른 평가기 X_CAP 40분).
    H_by = hold.get('H_by_hour') if hold else None          # {(노선, 정류소 순번): [23, 0, 1, 2, 3, 4 및 5시 분]}
    L_by = hold.get('lam_by_hour') if hold else None        # 같은 꼴의 λ, None이면 λ 조건 없음(H와 theta만)
    theta = float(hold.get('theta', 0.3)) if hold else 0.0
    lam_load = hold.get('lam_load', 'actual') if hold else 'actual'
    gap_last = float(hold.get('gap_last', 40.0)) if hold else 40.0
    #   xmass='alight'(기본, 빠른 평가기 XMASS='alight'와 같은 뜻): e_y = 그 차 y에 타고 있는 ia행 승객 수 × (ia에서 내린 사람이 이 거점으로
    #   갈아탈 확률, 환승 표 out의 p_total × 이 연결 몫). 'uniform': 시간대 흐름 ÷ 그 시간대 운행 수(운행마다 똑같이)
    xmass = hold.get('xmass', 'alight') if hold else 'alight'
    #   xmass='app': 앱(막차계산기)으로 갈아탈 뜻을 알린 손님은 실제 수, 안 알린 손님은 'alight'와 같은 기댓값으로 셈.
    #   app_q = 알리는 손님 몫(1 = 모두). 실제 갈아탐은 내릴 때 승객별 균등난수(pu_x 및 pu_t)로 정해지므로 같은 난수로 미리 셈(route_rng 필요).
    #   앱 사용 여부는 pu_t의 아랫자리((pu_t × 7919) mod 1 < app_q)로 정해 새 난수를 뽑지 않음 → 다른 안과 난수 짝이 그대로.
    app_q = float(hold.get('app_q', 1.0)) if hold else 1.0
    if xmass == 'app' and mode == 'state' and not route_rng:
        raise ValueError("xmass='app'은 route_rng=True에서만 씀")
    dbg = hold.get('_dbg') if hold else None                # 시험용: 목록을 주면 (거점, 앞 차 정류소, 떠날 시각, 늦음, e_y, 다음 차 간격, 차 안) 기록
    pconn = {}

    def p_conn(ra, ia, hy, rb, ib):
        kq = (ra, ia, hy, rb, ib)
        v = pconn.get(kq)
        if v is None:
            v = 0.0
            o_ = outp.get((ra, ia, hy))
            if o_ is not None:
                c_prev = 0.0
                for rb_, ib_, wk_, c_ in o_[1]:
                    if rb_ == rb and ib_ == ib:
                        v += o_[0] * (c_ - c_prev)
                    c_prev = c_
            pconn[kq] = v
        return v

    def app_count(y, ra, ia, hy, rb, ib):
        """(xmass='app') 차 y에서 ia에 내려 (rb, ib)로 갈아탈 손님: 앱으로 알린 손님은 실제 수 + 안 알린 손님은 기댓값(위 설명)"""
        lst = onboard[y].get(ia, ())
        if not lst:
            return 0.0
        o_ = outp.get((ra, ia, hy))
        if o_ is None:
            return 0.0
        p_tot, tg = o_
        n_app = 0; n_non = 0
        for p_ in lst:
            u = pu_t[p_]
            if app_q < 1.0 and (u * 7919.0) % 1.0 >= app_q:
                n_non += 1
                continue
            if pu_x[p_] < p_tot:
                for rb_, ib_, wk_, c_ in tg:              # 내릴 때(위 kind 0)와 같은 규칙으로 갈 곳을 고름
                    if u <= c_:
                        break
                if rb_ == rb and ib_ == ib:
                    n_app += 1
        return n_app + (n_non * p_conn(ra, ia, hy, rb, ib) if n_non else 0.0)

    def board_at(b, rt, i, t):
        lst = q.get((rt, i))
        if lst is None:
            return 0
        p0 = ptr[(rt, i)]
        room = crush - load[b]
        k = p0; nbd = 0
        while k < len(lst) and lst[k][0] <= t:
            a, d, p_ = lst[k]
            if room > 0:
                board_t[p_] = t; onboard[b].setdefault(d, []).append(p_); load[b] += 1; room -= 1; nbd += 1; k += 1
            else:
                for kk in range(k, len(lst)):
                    if lst[kk][0] <= t:
                        passed[lst[kk][2]] = passed.get(lst[kk][2], 0) + 1
                    else:
                        break
                break
        ptr[(rt, i)] = k
        maxload[b] = max(maxload[b], load[b])
        nboard[b] += nbd
        return nbd

    def predict_arrival(y, ra, ia, t_now):
        """버스 y(노선 ra)가 정류소 ia에 닿을 예상 시각(이미 지났거나 이번 바퀴에 안 가면 None)"""
        ty, sy = nxt.get(y, (None, None))
        if ty is None:
            return None
        r = net.r[ra]; N = r['N']; s0 = buses[y][1]
        if sy > N - 1:
            return None
        k = (s0 + sy) % N
        d = (ia - k) % N
        if sy + d > N - 1:
            return None
        hidx = hour_index(ty)
        c = cum[ra][hidx]
        if k + d <= N:
            tt = c[k + d] - c[k]
        else:
            tt = (c[N] - c[k]) + c[(k + d) - N]
        return ty + tt * vf[y]

    while heap:
        t, _, b, step, kind = heapq.heappop(heap)
        rt, s0, t0 = buses[b]
        r = net.r[rt]; N = r['N']
        i = (s0 + step) % N
        nbd = 0; na = 0
        if kind == 0:
            alight = onboard[b].pop(i, [])
            na = len(alight); load[b] -= na
            if na:
                hi = hour_index(t)
                if return_alight:
                    alight_cnt[(rt, i, hi)] = alight_cnt.get((rt, i, hi), 0) + na
                if xfer:
                    o = outp.get((rt, i, hi))
                    if o is not None:
                        p_tot, tg = o
                        if route_rng:
                            us = [pu_t[p_] for p_ in alight if pu_x[p_] < p_tot]
                        else:
                            nx = rng.binomial(na, p_tot) if p_tot < 1 else na
                            us = None
                        for kx in range(len(us) if us is not None else nx):
                            u = us[kx] if us is not None else rng.random()
                            for rb, ib, wk, c in tg:
                                if u <= c:
                                    break
                            rr = net.r[rb]
                            if rr['P'][ib].sum() == 0:
                                continue
                            d = int(xrng.choice(rr['N'], p=rr['P'][ib]))
                            a = t + wk
                            lst = q.setdefault((rb, ib), [])
                            ptr.setdefault((rb, ib), 0)
                            bisect.insort(lst, [a, d, pid])
                            pax_arr.append(a); pax_stop.append(ib); pax_route.append(rb); pax_x.append(True)
                            if route_rng:
                                pu_x.append(float(xrng.random())); pu_t.append(float(xrng.random()))
                            pid += 1
            if step < N:
                nbd = board_at(b, rt, i, t)
            dw = (dwell[0] + dwell[1] * nbd + dwell[2] * na) if (nbd + na) > 0 else 0.0
            tdep = t + dw
            # 상황 반응형 기다리기(mode='state'): 위 설명. 기다리면 다시 태우는 사건(kind 1)으로 넘김
            if mode == 'state' and H_by is not None and 0 < step < N:
                hv = H_by.get((rt, i))
                hi_d = hour_index(tdep)
                w_st = float(hv[hi_d]) if hv is not None else 0.0
                if w_st > 0:
                    spn = stop_plan[rt][i]
                    j = bisect.bisect_right(spn, tdep + 0.5)
                    gap_next = (spn[j] - tdep) if j < len(spn) else gap_last
                    lv = L_by.get((rt, i)) if L_by is not None else None
                    lam_h = float(lv[hi_d]) if lv is not None else None
                    if lam_h is not None:
                        ld = float(load[b]) if lam_load == 'actual' else float(lam_load.get((rt, i), [0.0] * 7)[hi_d])
                    best = None
                    for ra, ia, wk, fl, byh in conn.get((rt, i), []):
                        for y in by_route.get(ra, []):
                            pa = predict_arrival(y, ra, ia, t)
                            if pa is None:
                                continue
                            ready = pa + wk
                            dl = ready - tdep
                            if not (0.0 < dl <= w_st):
                                continue
                            hy = hour_index(pa)
                            if xmass == 'alight':
                                e_y = len(onboard[y].get(ia, ())) * p_conn(ra, ia, hy, rt, i)
                            elif xmass == 'app':
                                e_y = app_count(y, ra, ia, hy, rt, i)
                            else:
                                kk = (ra, ia, hy)
                                n_h = nh_cache.get(kk)
                                if n_h is None:
                                    spa = stop_plan[ra][ia]
                                    lo_h = (HOURS[hy] - 24 if HOURS[hy] >= 12 else HOURS[hy]) * 60.0
                                    n_h = max(1, sum(1 for x in spa if lo_h <= x < lo_h + 60.0)); nh_cache[kk] = n_h
                                e_y = byh.get(hy, 0.0) / n_h
                            if dbg is not None:
                                dbg.append((rt, i, ra, ia, round(tdep, 2), round(dl, 2), round(e_y, 3), round(gap_next, 1), int(load[b])))
                            if e_y < theta:
                                continue
                            if lam_h is not None and e_y * max(gap_next - dl, 0.0) < lam_h * ld * dl:
                                continue
                            best = ready if best is None else max(best, ready)
                    if best is not None:
                        hend = min(tdep + w_st, best + 0.3)
                        hold_min[b] += hend - tdep; hold_pax_min[b] += load[b] * (hend - tdep)
                        heapq.heappush(heap, (hend, ctr, b, step, 1)); ctr += 1
                        nxt[b] = (hend, step)
                        continue
            # 연결 기다리기
            w_here = (w_by.get((rt, i), 0.0) if w_by is not None else w_hold)
            if hold and w_here > 0 and step < N and step > 0 and ((mode in ('conn', 'cb') and not (hub_only and (hub_stops is None or (rt, i) not in hub_stops))) or (mode == 'pulse' and hub_stops is not None and (rt, i) in hub_stops)):
                best = None; best_net = 0.0
                skip = False
                if mode == 'cb' or last_gap is not None:   # 이 정류소에서 이 노선 다음 차까지 계획 간격(갈아탈 사람이 놓치면 기다릴 시간)
                    spn = stop_plan[rt][i]
                    j = bisect.bisect_right(spn, tdep + 0.5)
                    gap_next = (spn[j] - tdep) if j < len(spn) else 60.0     # 막차면 60분 손해로 봄
                    if last_gap is not None and gap_next < last_gap:
                        skip = True                  # 막차 연결 보장: 다음 차까지 last_gap분 넘게 남은(막차 무렵) 차만 기다림
                for ra, ia, wk, fl, byh in (conn.get((rt, i), []) if not skip else []):
                    if fl < min_flow:
                        continue
                    for y in by_route.get(ra, []):
                        pa = predict_arrival(y, ra, ia, t)
                        if pa is None:
                            continue
                        ready = pa + wk
                        if tdep < ready <= tdep + w_here:
                            if mode == 'cb':
                                hy = hour_index(pa)
                                kk = (ra, ia, hy)
                                n_h = nh_cache.get(kk)
                                if n_h is None:
                                    spa = stop_plan[ra][ia]
                                    lo_h = (HOURS[hy] - 24 if HOURS[hy] >= 12 else HOURS[hy]) * 60.0
                                    n_h = max(1, sum(1 for x in spa if lo_h <= x < lo_h + 60.0)); nh_cache[kk] = n_h
                                e_y = byh.get(hy, 0.0) / n_h                       # 이 차 y가 데려올 갈아탈 사람(기댓값)
                                h_len = ready + 0.3 - tdep
                                gain = e_y * max(gap_next - h_len, 0.0)
                                loss = h_len * (load[b] + cb_down)
                                if gain - loss > best_net:
                                    best_net = gain - loss; best = ready
                            else:
                                best = ready if best is None else max(best, ready)
                if best is not None:
                    hend = min(tdep + w_here, best + 0.3)
                    hold_min[b] += hend - tdep; hold_pax_min[b] += load[b] * (hend - tdep)
                    heapq.heappush(heap, (hend, ctr, b, step, 1)); ctr += 1
                    nxt[b] = (hend, step)
                    continue
        else:
            nbd = board_at(b, rt, i, t)
            tdep = t + (dwell[1] * nbd if nbd else 0.0)
        if step < N:
            hix = hour_index(tdep)
            sd_seg = noise_k * max(r['sig'][i, hix] ** 2 - sigma_v ** 2, 0.0004) ** 0.5
            if Z is not None:
                tt = r['med'][i, hix] * vf[b] * (math.exp(sd_seg * Z[b][step]) if sd_seg > 0 else 1.0)
            else:
                tt = r['med'][i, hix] * vf[b] * (math.exp(rng.normal(0, sd_seg)) if sd_seg > 0 else 1.0)
            crowd_min[b] += max(int(load[b]) - cap, 0) * tt
            heapq.heappush(heap, (tdep + tt, ctr, b, step + 1, 0)); ctr += 1
            nxt[b] = (tdep + tt, step + 1)
        else:
            t_end[b] = tdep
            nxt[b] = (None, None)
    n = len(pax_arr)
    bt = np.array([board_t.get(p, np.nan) for p in range(n)])
    P = pd.DataFrame({'route': pax_route, 'stop': pax_stop, 'arr': pax_arr, 'wait': bt - np.array(pax_arr),
                      'passed': [passed.get(p, 0) for p in range(n)], 'stranded': np.isnan(bt), 'xfer': pax_x})
    B = pd.DataFrame({'route': [x[0] for x in buses], 'start': [x[1] for x in buses], 'dep': [x[2] for x in buses], 'end': t_end,
                      'maxload': maxload, 'crowd_pax_min': crowd_min, 'hold_min': hold_min, 'hold_pax_min': hold_pax_min,
                      'boards': nboard})
    if return_alight:
        return P, B, alight_cnt
    return P, B


def kpi(P, B, cap=50):
    ok = ~P['stranded']
    w = P.loc[ok, 'wait']
    first = P.loc[ok & ~P['xfer'], 'wait']; xw = P.loc[ok & P['xfer'], 'wait']
    return {
        'pax': int((~P['xfer']).sum()), 'mean_wait': round(float(first.mean()), 3), 'sd_wait': round(float(first.std()), 3),
        'p_wait_gt20': round(float((first > 20).mean()), 4), 'p_wait_gt30': round(float((first > 30).mean()), 4),
        'p95_wait': round(float(first.quantile(0.95)), 2),
        'n_xfer': int(P['xfer'].sum()), 'xfer_mean_wait': round(float(xw.mean()), 3) if len(xw) else float('nan'),
        'xfer_p_gt10': round(float((xw > 10).mean()), 4) if len(xw) else float('nan'),
        'xfer_p_gt20': round(float((xw > 20).mean()), 4) if len(xw) else float('nan'),
        'all_mean_wait': round(float(w.mean()), 3),
        'passed_by_full': int((P['passed'] > 0).sum()), 'stranded': int(P['stranded'].sum()),
        'xfer_stranded': int((P['stranded'] & P['xfer']).sum()),
        'bus_hours': round(float(((B['end'] - B['dep']) / 60).sum()), 1), 'runs': int(len(B)),
        'crowd_pax_hours': round(float(B['crowd_pax_min'].sum() / 60), 1),
        'hold_bus_min': round(float(B['hold_min'].sum()), 1), 'hold_pax_min': round(float(B['hold_pax_min'].sum()), 1),
    }
