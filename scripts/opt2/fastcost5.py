"""시간표 목적식(numba): 노선 하나의 시간표(운행별 출발 정류소 s0 및 출발 시각 t0)를 계획 기준으로 셈. opt_v6.RouteCost가 씀.
승객 도착(평가기 sim.simulate와 같은 가정):
  정류소 i의 창 [f − lead, l − 3]. f, l = '현행' 시간표의 첫 통과와 마지막 통과(wfirst, wlast)로 고정 → 시간표를 바꿔도 승객은 현행 시각대로 나옴.
  lead = 첫차 전 도착 폭(opt_v6는 30분과 10분 두 가정을 평균).
  시간대 k의 승차 λ_k 명은 그 시간대와 창이 겹치는 [a, b]에 고르게 옴(겹치는 구간이 짧아도 그 시간대 승차를 모두 그 구간에 배분).
  시간대가 창보다 뒤면(시작 ≥ l − 3) [l − 13, l − 3]에, 앞이면 [f − 10, f]에 고르게 옴.
  온 사람은 다음 통과에 탐(정원은 혼잡 항에서만 셈). 안의 마지막 통과 뒤에 온 승객은 승차 실패한 승객(stranded).
운행 시간대 묶기(넘은 분 × wspan, 기준 bfirst 및 blast = 현행): 첫 통과 늦추기 및 막차 당기기(안쪽)는 tol_in, 첫차 앞당기기는 tol_out_first,
  막차 늦추기는 tol까지 허용.
혼잡 = 정원 cap 넘은 승객 × 구간 분, 만차 = crush 넘은 승객 × 구간 분. 차량 수(fleet > 0일 때): 넘친 차 × 분 × wfleet + 1,000.
마지막 도착이 end_max + 30분을 넘으면 (마지막 도착 − end_max) × 1,000.
J = 대기 + w20 × 20분 초과 × 20 + wcap × 혼잡 + wcrush × 만차 + w_strand × 승차 실패한 승객 + 벌점
돌려줌: (J, wait_pm, pax, over20, crowd_pm, crush_pm, maxload, pen_total, max_conc, pen_span, pen_fleet, stranded)
  pax는 승차 실패한 승객을 포함: 평균 대기 및 20분 초과 비율은 탄 승객(pax − stranded)으로 나눔(opt_v6, 평가기 kpi와 같음).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg  # 자료 및 기록 폴더 준비
import math
import numpy as np
from numba import njit

EDGES = np.array([-60, 0, 60, 120, 180, 240, 300, 360], np.float64)


@njit(cache=True)
def _hidx(t):
    h = int(math.floor(t / 60.0)) + 1
    if h < 0:
        return 0
    if h > 6:
        return 6
    return h


@njit(cache=True)
def plan_matrix(med, N, s0s, t0s):
    n = s0s.shape[0]
    S = np.zeros((n, N + 1), np.int64); Tm = np.zeros((n, N + 1))
    for b in range(n):
        t = t0s[b]; k = s0s[b]
        for step in range(N + 1):
            S[b, step] = k % N; Tm[b, step] = t
            if step < N:
                t += med[k % N, _hidx(t)]
            k += 1
    return S, Tm


@njit(cache=True)
def _segments(rates_h, first, last, lead):
    """정류소 하나의 도착 밀도 조각(시작, 끝, 명/분): 평가기와 같은 배치(첫차 전 lead분부터)"""
    lo = first - lead; hi = last - 3.0
    seg = np.zeros((9, 3)); ns = 0
    for k in range(7):
        lam = rates_h[k]
        if lam <= 0:
            continue
        h0 = EDGES[k]; h1 = EDGES[k + 1]
        a = h0 if h0 > lo else lo
        b = h1 if h1 < hi else hi
        if b > a:
            seg[ns, 0] = a; seg[ns, 1] = b; seg[ns, 2] = lam / (b - a); ns += 1
        else:
            if h0 >= hi:
                seg[ns, 0] = hi - 10.0; seg[ns, 1] = hi; seg[ns, 2] = lam / 10.0; ns += 1
            else:
                seg[ns, 0] = first - 10.0; seg[ns, 1] = first; seg[ns, 2] = lam / 10.0; ns += 1
    return seg, ns


@njit(cache=True)
def cost(med, lam, P, N, s0s, t0s, w20, wcap, wcrush, cap, crush, fleet, end_max,
         bfirst, blast, wspan, tol, wfleet, turn_gap, wfirst, wlast, tol_in, w_strand, tol_out_first, lead):
    n = s0s.shape[0]
    S, Tm = plan_matrix(med, N, s0s, t0s)
    pen = 0.0; pen_span = 0.0; pen_fleet = 0.0
    mx_end = Tm[:, N].max()
    if mx_end > end_max + 30.0:
        pen += (mx_end - end_max) * 1e3
    pt = np.full((N, n), 1e18); pb = np.zeros((N, n), np.int64); cnt = np.zeros(N, np.int64)
    for b in range(n):
        for step in range(N):
            i = S[b, step]
            pt[i, cnt[i]] = Tm[b, step]; pb[i, cnt[i]] = b; cnt[i] += 1
    wait = 0.0; over20 = 0.0; pax = 0.0; strand = 0.0
    collect = np.zeros((n, N))
    for i in range(N):
        c = cnt[i]
        if c == 0:
            continue
        for a in range(1, c):
            kt = pt[i, a]; kb = pb[i, a]; j = a - 1
            while j >= 0 and pt[i, j] > kt:
                pt[i, j + 1] = pt[i, j]; pb[i, j + 1] = pb[i, j]; j -= 1
            pt[i, j + 1] = kt; pb[i, j + 1] = kb
        first = pt[i, 0]; last = pt[i, c - 1]
        if bfirst[i] < 1e17:
            if first >= bfirst[i]:
                d = first - bfirst[i] - tol_in             # 안쪽(첫 통과 늦추기)
            else:
                d = bfirst[i] - first - tol_out_first      # 바깥쪽(첫 통과 당기기): 허용은 tol_out_first로 따로(기본 0분)
            if d > 0:
                pen_span += d * wspan
        if blast[i] > -1e17:
            if last <= blast[i]:
                d = blast[i] - last - tol_in               # 안쪽(막차 당기기)
            else:
                d = last - blast[i] - tol                  # 바깥쪽(막차 늦추기)
            if d > 0:
                pen_span += d * wspan
        if lam[i].sum() == 0:
            continue
        wf = wfirst[i] if wfirst[i] < 1e17 else first
        wl = wlast[i] if wlast[i] > -1e17 else last
        seg, ns = _segments(lam[i], wf, wl, lead)
        for q in range(ns):
            s_a = seg[q, 0]; s_b = seg[q, 1]; dens = seg[q, 2]
            pax += dens * (s_b - s_a)
            prev = -1e9
            for a in range(c):
                t = pt[i, a]; b = pb[i, a]
                u = s_a if s_a > prev else prev
                v = s_b if s_b < t else t
                if v > u:
                    m = dens * (v - u)
                    wait += dens * ((t - u) ** 2 - (t - v) ** 2) / 2.0
                    collect[b, i] += m
                    lim = t - 20.0
                    v2 = v if v < lim else lim
                    if v2 > u:
                        over20 += dens * (v2 - u)
                prev = t
                if prev >= s_b:
                    break
            if prev < s_b:                                   # 마지막 통과 뒤에 온 승객 = 승차 실패한 승객
                u = s_a if s_a > prev else prev
                strand += dens * (s_b - u)
    crowd = 0.0; crushv = 0.0; maxload = 0.0
    for b in range(n):
        tot = 0.0
        for i in range(N):
            tot += collect[b, i]
        if tot == 0.0:
            continue
        al = np.zeros(N)
        for i in range(N):
            if collect[b, i] > 0:
                for j in range(N):
                    al[j] += collect[b, i] * P[i, j]
        load = 0.0
        for step in range(N):
            i = S[b, step]
            if step > 0:
                load += collect[b, i] - al[i]
            else:
                load += collect[b, i]
            if load > cap:
                mm = med[i, _hidx(Tm[b, step])]
                crowd += (load - cap) * mm
                if load > crush:
                    crushv += (load - crush) * mm
            if load > maxload:
                maxload = load
    mxc = 0.0
    if fleet > 0:
        ev_t = np.zeros(2 * n); ev_d = np.zeros(2 * n)
        for b in range(n):
            ev_t[b] = Tm[b, 0]; ev_d[b] = 1.0
            ev_t[n + b] = Tm[b, N] + turn_gap; ev_d[n + b] = -1.0
        order = np.argsort(ev_t + 1e-9 * ev_d)
        cc = 0.0; tprev = 0.0; exc = 0.0
        for q in range(2 * n):
            k = order[q]
            if q > 0 and cc > fleet:
                exc += (cc - fleet) * (ev_t[k] - tprev)
            cc += ev_d[k]; tprev = ev_t[k]
            if cc > mxc:
                mxc = cc
        if exc > 0:
            pen_fleet = wfleet * exc + 1000.0
    pen += pen_span + pen_fleet
    J = wait + w20 * over20 * 20.0 + wcap * crowd + wcrush * crushv + w_strand * strand + pen
    return J, wait, pax, over20, crowd, crushv, maxload, pen, mxc, pen_span, pen_fleet, strand
