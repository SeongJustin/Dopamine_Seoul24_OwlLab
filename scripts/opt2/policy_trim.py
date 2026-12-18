# -*- coding: utf-8 -*-
"""이용이 적은 운행 빼기 및 평일에서 휴일 전날로 옮기기: 이용이 적은 운행을 빼고, 아낀 버스 시간을 다른 운행에 넣었을 때 효과를 셈
 빼고 다시 넣기: 수요응답형으로 바꾸지 않고 이용이 적은 운행은 그냥 빼고, 아낀 비용(버스 시간)을 다른 운행에 넣음
 평일 → 휴일 전날(--from-wd): 평일 밤에서 뺀 버스 시간을 한 해 합이 같도록 휴일 전날 밤에 넣음(같은 예산)
사용: python scripts/opt2/policy_trim.py <he|wd|휴일전날|평일> [--q 0.05,0.10] [--measure 40] [--nights 200] [--workers 2] [--k 0.25] [--max-gap 60] [--tag 이름] [--from-wd 이름] [--no-fixed] [--metric boards|maxload] [--veh-cap N] [--route-cap]
                            [--max-gap 60] [--tag trim] [--from-wd <평일 결과 json>] [--no-fixed]
 ① 운행별 승차: 현행(scen_v6_base)을 정밀 평가기(sim_v1, joint_validate와 같은 설정 및 기다리기 없음)로 --measure 밤
    (난수 5000번대: 확인용 6000번대와 따로) 돌려 운행(버스 한 바퀴)별 평균 탄 사람 수(갈아탄 사람 포함)를 잼
 ② 빼기: 탄 사람(--metric maxload면 가장 붐빌 때 재차 인원)이 전체 운행의 하위 q 비율 이하인 운행을 적은 것부터 뺌. 노선마다 첫 및 마지막 출발은 남기고(운행 시간대는 그대로),
    빼고 나서 앞뒤 출발 간격이 --max-gap분을 넘으면 빼지 않음
 ③ 넣기: 뺀 운행의 계획 버스 시간(중앙값 구간 시간으로 낸 한 바퀴)만큼 운행을 더함(합이 뺀 만큼 + 0.5시간 안: 예산 고정 안 scen_v6_fixed와 같은 약속).
    후보 = 노선의 이웃한 두 출발의 가운데 시각(앞 출발과 같은 출발 정류소, 두 출발 간격 6분 이상).
    값 = Σ 정류소 λ(그 시간대 승차율/분) × (x − 앞 차 통과) × (뒤 차 통과 − x)  ÷ 한 바퀴 시간
         (x = 새 차 통과 시각. 무작위로 나온 승객이 덜 기다리는 분의 기대값: 정원 및 갈아타기는 ④에서 평가기가 셈)
    값이 큰 것부터 한 대씩 넣음. 뺀 운행이 있던 간격(그 노선의 앞뒤 출발 사이)에는 다시 넣지 않음
 ④ 확인: 현행, 뺀 안, 빼고 넣은 안(및 예산 고정 안 scen_v6_fixed)을 공통 난수 --nights 밤(6000번대: joint_validate와 같은 밤)으로
    정밀 평가하고 현행 대비 공통 난수 대응 차이(평균 ± 표준오차)를 냄. 노선별 처음 대기도 비교해 나빠지는 노선을 표시
 --from-wd: 평일 → 휴일 전날 옮기기. 평일 결과 json의 q별 뺀 버스 시간 × (한 해 평일 밤 수 ÷ 휴일 전날 밤 수)를
    휴일 전날 현행에 ③으로 더하기만 한 안(<tag><q>)을 만들어 확인하고,
    한 해 합 = 평일 밤 수 × 평일 J 차이(뺀 안) + 휴일 전날 밤 수 × 휴일 전날 J 차이(더한 안)를 '평일 안에서 다시 넣기'(평일 밤 수 × 빼고 넣은 안)와 견줌
    밤 유형: 그 밤 다음 날이 토, 일 또는 공휴일이면 휴일 전날(build_panel.py 달력과 같은 규칙, 특일_공휴일_2024_2027.csv)
 출력(OPT2_LOGS): policy_<tag>_<밤>.txt(요약), _diff.csv(현행 대비 대응 차이), _routes.csv(노선별), _trips.csv(운행별 승차, 뺀/넣은 운행) 및 .json
       (OPT2_DATA): scen_v6_<tag><q>_<밤>.json(뺀 안 또는 더한 안) 및 scen_v6_<tag><q>re_<밤>.json(빼고 넣은 안)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import argparse, datetime as dt, json, time
from multiprocessing import Pool
import numpy as np, pandas as pd
import sim, sim_v1, eval_v6, opt_v6 as o
import joint_validate as jv

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
MIN_PAIR_GAP = 6.0          # 두 출발 간격이 이보다 좁으면 가운데에 넣지 않음(새 간격 3분 이상)
TOL_MIN = 30.0              # 넣은 버스 시간 ≤ 뺀 버스 시간 + 0.5시간
ROUTE_TURN = 10.0           # --route-cap: 노선별 동시 차량을 셀 때 다음 바퀴 전 쉬는 시간(opt_v6.TURN과 같음)
G = {}


def _init(nt, k, names):
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f"scen_v6_base_{nt}")
    sig, sig_b = eval_v6.dep_sigma(nt)
    X = sim_v1.prepare_xfer(net, f"{o.D}/xfer_{nt}.csv", base, noise_k=k, dep_sd=sig_b, route_rng=True, dwell=(0.0, 0.0, 0.0),
                            win_scen=base, walk_max=15.0)                   # joint_validate._init과 같은 설정
    scen = {nm: (base if nm == 'base' else eval_v6.load(f"scen_v6_{nm}_{nt}")) for nm in names}
    G.update(net=net, base=base, X=X, scen=scen, sig=sig, sig_b=sig_b, k=k)


def _one(a):
    name, sd, want_bus = a
    sc = G['scen'][name]
    dm = eval_v6.dep_map(sc, G['base'], G['sig'], G['sig_b'])
    P, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=None, route_rng=True, dep_sd=G['sig'],
                           dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'])
    kk = sim_v1.kpi(P, B)
    ok = ~P['stranded']
    first = P.loc[ok & ~P['xfer'], 'wait'].to_numpy(); xw = P.loc[ok & P['xfer'], 'wait'].to_numpy()
    n_st = int(P['stranded'].sum()); n_xst = int((P['stranded'] & P['xfer']).sum())
    J = (first.sum() + 20.0 * (first > 20).sum() + 60.0 * (n_st - n_xst) + jv.cx(xw).sum() + jv.cx(np.full(n_xst, jv.X_CAP)).sum()
         + jv.W_ONB * kk['hold_pax_min'])                                   # joint_validate와 같은 목적식
    kk.update({'J_user': float(J), 'name': name, 'seed': sd})
    rr = []
    for rt in sorted(sc):
        q = P[(P['route'] == rt) & ~P['xfer']]
        okq = ~q['stranded']; wq = q.loc[okq, 'wait'].to_numpy()
        rr.append({'route': rt, 'mean_wait': float(wq.mean()) if len(wq) else np.nan, 'p_gt20': float((wq > 20).mean()) if len(wq) else np.nan,
                   'stranded': int(q['stranded'].sum()), 'passed': int((q['passed'] > 0).sum()), 'pax': int(len(q))})
    kk['routes'] = rr
    if want_bus:
        kk['bus'] = B[['route', 'start', 'dep', 'end', 'boards', 'maxload']].to_dict('list')
    return kk


def run_pool(nt, k, names, jobs, workers):
    out = []
    with Pool(workers, initializer=_init, initargs=(nt, k, names)) as pool:
        for r in pool.imap_unordered(_one, jobs, chunksize=2):
            out.append(r)
    return out


def plan_dur(net, rt, s0, t0):
    seq, times = sim.plan_passes(net, rt, [(s0, t0)])[0]
    return float(times[-1] - times[0])


def stop_passes(net, rt, runs):
    N = int(net.r[rt]['N'])
    ps = [[] for _ in range(N)]
    for seq, times in sim.plan_passes(net, rt, sorted(runs, key=lambda x: x[1])):
        for i, t in zip(seq[:-1], times[:-1]):                 # 마지막 도착(종점)은 태우지 않음(sim과 같음)
            ps[int(i)].append(float(t))
    return [np.sort(np.array(p)) for p in ps]


def gain(net, rt, ps, s0, x0):
    r = net.r[rt]
    seq, times = sim.plan_passes(net, rt, [(s0, x0)])[0]
    g = 0.0
    for i, x in zip(seq[:-1], times[:-1]):
        p = ps[int(i)]
        if len(p) < 2:
            continue
        j = int(np.searchsorted(p, x))
        if j == 0 or j >= len(p):
            continue
        g += r['lam'][int(i), sim.hour_index(x)] / 60.0 * (x - p[j - 1]) * (p[j] - x)
    return g, float(times[-1] - times[0])


def route_peak(net, rt, runs, turn=0.0):
    """한 노선에서 계획상 동시에 도는 버스 수의 최대(한 바퀴 = 출발 ~ 계획 도착 + turn분).
    turn = 10이면 opt_v6.max_conc와 같은 셈(다음 바퀴 전 10분: N30 현행 4대 = opt_v6.FLEET0)"""
    ev = []
    for s0, t0 in runs:
        d = plan_dur(net, rt, s0, t0)
        ev += [(t0, 1), (t0 + d + turn, -1)]
    c = m = 0
    for _, e in sorted(ev, key=lambda x: (x[0], x[1])):
        c += e; m = max(m, c)
    return m


def peak_vehicles(net, plan):
    """노선마다 계획상 동시에 도는 버스 수의 최대(한 바퀴 = 출발 ~ 계획 도착) 합"""
    return sum(route_peak(net, rt, runs) for rt, runs in plan.items())


def plan_hours(net, plan):
    return sum(plan_dur(net, rt, s0, t0) for rt, runs in plan.items() for s0, t0 in runs) / 60.0


def trim(base, trips, q, max_gap, metric='boards'):
    thr = float(trips[metric].quantile(q))
    cand = trips[trips[metric] <= thr].sort_values([metric, 'route', 'dep'])
    keep = {rt: sorted(v, key=lambda x: x[1]) for rt, v in base.items()}
    removed, blocked = [], []
    for r in cand.itertuples():
        runs = keep[r.route]
        j = next((i for i, (s, t) in enumerate(runs) if int(s) == int(r.start) and abs(float(t) - float(r.dep)) < 1e-6), None)
        if j is None or j == 0 or j == len(runs) - 1:
            continue
        if runs[j + 1][1] - runs[j - 1][1] > max_gap:
            continue
        removed.append({'route': r.route, 'start': int(r.start), 'dep': float(r.dep), 'boards': float(r.boards), 'maxload': float(r.maxload),
                        'dur_min': float(r.dur_plan)})
        blocked.append((r.route, float(runs[j - 1][1]), float(runs[j + 1][1])))
        del runs[j]
    return keep, removed, blocked, thr


def reinvest(net, plan, budget_min, blocked, veh_cap=None, route_cap=None):
    """veh_cap: 넣은 뒤 동시 버스 최대 합(peak_vehicles)이 이 값을 넘는 운행은 넣지 않음(None = 제한 없음)
    route_cap: {노선: 대수}: 넣은 뒤 그 노선의 동시 차량(다음 바퀴 전 ROUTE_TURN분, opt_v6.max_conc와 같은 셈)이 이 값을 넘으면 넣지 않음
               (노선마다 운수사 차가 따로라 다른 노선에서 뺀 차를 옮겨 쓸 수 없다고 봄)"""
    plan = {rt: sorted(v, key=lambda x: x[1]) for rt, v in plan.items()}
    rp = {rt: route_peak(net, rt, plan[rt]) for rt in plan} if veh_cap is not None else None

    def cands(rt):
        runs = plan[rt]
        ps = stop_passes(net, rt, runs)
        out = []
        for j in range(len(runs) - 1):
            (s0, t0), (s1, t1) = runs[j], runs[j + 1]
            if t1 - t0 < MIN_PAIR_GAP:
                continue
            x0 = round(0.5 * (t0 + t1), 2)
            if any(b == rt and lo < x0 < hi for b, lo, hi in blocked):
                continue
            g, dur = gain(net, rt, ps, int(s0), x0)
            if g > 0:
                out.append((g / (dur / 60.0), g, dur, int(s0), x0))
        return out

    best = {rt: cands(rt) for rt in plan}
    added, used = [], 0.0
    while True:
        pick = None
        for rt, cs in best.items():
            for c in cs:
                if used + c[2] > budget_min + TOL_MIN:
                    continue
                if pick is None or c[0] > pick[1][0]:
                    pick = (rt, c)
        if pick is None:
            break
        rt, c = pick
        v, g, dur, s0, x0 = c
        if route_cap is not None and route_peak(net, rt, plan[rt] + [(s0, x0)], ROUTE_TURN) > route_cap[rt]:
            best[rt] = [z for z in best[rt] if z is not c]
            continue
        if rp is not None:
            new = route_peak(net, rt, plan[rt] + [(s0, x0)])
            if sum(rp.values()) - rp[rt] + new > veh_cap:
                best[rt] = [z for z in best[rt] if z is not c]
                continue
            rp[rt] = new
        plan[rt].append((s0, x0)); plan[rt].sort(key=lambda x: x[1])
        used += dur
        added.append({'route': rt, 'start': s0, 'dep': x0, 'gain_pax_min': round(g, 2), 'dur_min': round(dur, 2), 'gain_per_bus_h': round(v, 2)})
        best[rt] = cands(rt)
    return plan, added, used


def night_counts(year):
    h = pd.read_csv(os.path.join(PROJ, '01_원천데이터', '달력_특일', '특일_공휴일_2024_2027.csv'), dtype=str, encoding='utf-8-sig')
    hol = set(h.loc[h['isHoliday'] == 'Y', 'locdate'].str[:8])
    d0 = dt.date(year, 1, 1)
    he = wd = 0
    for i in range((dt.date(year + 1, 1, 1) - d0).days):
        nx = d0 + dt.timedelta(days=i + 1)
        if nx.weekday() >= 5 or nx.strftime('%Y%m%d') in hol:
            he += 1
        else:
            wd += 1
    return wd, he


COLS = ['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'stranded', 'xfer_stranded', 'passed_by_full', 'J_user', 'J_full',
        'bus_hours', 'runs', 'crowd_pax_hours']


def save_scen(name, nt, plan):
    p = os.path.join(o.D, f'scen_v6_{name}_{nt}.json')
    assert not os.path.exists(p) or name.startswith(('trim', 'wd2he')), p     # 다른 안을 덮어쓰지 않음
    json.dump({rt: [[int(s), round(float(t), 2)] for s, t in sorted(v, key=lambda x: x[1])] for rt, v in plan.items()},
              open(p, 'w', encoding='utf-8'), ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nt')
    ap.add_argument('--q', default='0.05,0.10')
    ap.add_argument('--measure', type=int, default=40)
    ap.add_argument('--nights', type=int, default=200)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--max-gap', type=float, default=60.0)
    ap.add_argument('--tag', default=None)
    ap.add_argument('--from-wd', default=None)
    ap.add_argument('--no-fixed', action='store_true')
    ap.add_argument('--metric', default='boards', choices=['boards', 'maxload'])   # 이용이 적은 운행: 탄 사람 수(기본) 또는 가장 붐빌 때 재차 인원
    ap.add_argument('--veh-cap', type=int, default=None)   # 다시 넣을 때 동시 버스 최대 합 상한(0 = 현행 값 그대로: 차량을 늘리지 않음)
    ap.add_argument('--route-cap', action='store_true')    # 다시 넣을 때 노선마다 동시 차량(다음 바퀴 전 10분)을 현행 이하로
    a = ap.parse_args()
    nt = {'he': '휴일전날', 'wd': '평일'}.get(a.nt, a.nt)
    mode = 'add' if a.from_wd else 'trim'
    tag = a.tag or ('wd2he' if mode == 'add' else 'trim')
    qs = [float(x) for x in a.q.split(',')]
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    stem = os.path.join(L, f'policy_{tag}_{nt}')
    lines = []

    def w(s=''):
        print(s, flush=True); lines.append(s)

    t0 = time.time()
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f"scen_v6_base_{nt}")
    H0 = plan_hours(net, base); V0 = peak_vehicles(net, base)
    vcap = None if a.veh_cap is None else (V0 if a.veh_cap == 0 else a.veh_cap)
    rcap = {rt: route_peak(net, rt, base[rt], ROUTE_TURN) for rt in base} if a.route_cap else None
    w(f'=== {"평일 → 휴일 전날 더하기" if mode == "add" else "이용이 적은 운행 빼고 다시 넣기"}, {nt}, {time.strftime("%Y-%m-%d %H:%M")}')
    w(f'현행: 운행 {sum(len(v) for v in base.values())}회, 계획 버스 시간 {H0:.1f}시간, 동시에 도는 버스 최대 합 {V0}대, 노선 {len(base)}개'
      + ('' if vcap is None else f', 다시 넣을 때 동시 버스 최대 합 {vcap}대 넘지 않음')
      + ('' if rcap is None else f', 다시 넣을 때 노선별 동시 차량(다음 바퀴 전 {ROUTE_TURN:.0f}분) 현행 이하 {rcap}'))
    info, trips_out, names = {}, [], ['base']
    if mode == 'trim':
        res = run_pool(nt, a.k, ['base'], [('base', sd, True) for sd in range(5000, 5000 + a.measure)], a.workers)
        B = pd.concat([pd.DataFrame(r['bus']) for r in res], ignore_index=True)
        B['dur'] = B['end'] - B['dep']
        T = B.groupby(['route', 'start', 'dep'], as_index=False).agg(boards=('boards', 'mean'), maxload=('maxload', 'mean'), dur=('dur', 'mean'))
        T['dur_plan'] = [plan_dur(net, r.route, int(r.start), float(r.dep)) for r in T.itertuples()]
        T['hour'] = np.floor(T['dep'] / 60.0).astype(int) % 24
        w(f'① 운행별 탄 사람(현행, {a.measure}밤 평균, {time.time() - t0:.0f}s): 운행 {len(T)}회, 중앙값 {T["boards"].median():.1f}명, '
          f'아래 5% {T["boards"].quantile(0.05):.1f}명, 아래 10% {T["boards"].quantile(0.10):.1f}명, 위 10% {T["boards"].quantile(0.90):.1f}명')
        T.assign(kind='현행').to_csv(stem + '_trips_base.csv', index=False, encoding='utf-8-sig')
        for q in qs:
            qq = f'{int(round(q * 100)):02d}'
            kept, removed, blocked, thr = trim(base, T, q, a.max_gap, a.metric)
            rem_min = sum(x['dur_min'] for x in removed)
            nm_t, nm_r = f'{tag}{qq}', f'{tag}{qq}re'
            save_scen(nm_t, nt, kept)
            plan_re, added, used = reinvest(net, kept, rem_min, blocked, vcap, rcap)
            save_scen(nm_r, nt, plan_re)
            names += [nm_t, nm_r]
            info[qq] = {'threshold_boards': round(thr, 2), 'removed': len(removed), 'removed_hours': round(rem_min / 60, 2),
                        'added': len(added), 'added_hours': round(used / 60, 2),
                        'peak_veh': {nm_t: peak_vehicles(net, kept), nm_r: peak_vehicles(net, plan_re)},
                        'removed_by_hour': {int(k): int(v) for k, v in pd.Series([int(np.floor(x['dep'] / 60.0)) % 24 for x in removed], dtype=int).value_counts().sort_index().items()},
                        'removed_by_route': pd.Series([x['route'] for x in removed]).value_counts().astype(int).to_dict(),
                        'added_by_route': pd.Series([x['route'] for x in added]).value_counts().astype(int).to_dict()}
            w(f'② q {q:.2f}({"탄 사람" if a.metric == "boards" else "최대 재차"} {thr:.1f}명 이하): 뺀 운행 {len(removed)}회, {rem_min / 60:.1f}시간(현행의 {rem_min / 60 / H0:.1%}): '
              f'시간대별 {info[qq]["removed_by_hour"]}, 노선별 {info[qq]["removed_by_route"]}')
            w(f'③ 다시 넣음: {len(added)}회, {used / 60:.1f}시간: 노선별 {info[qq]["added_by_route"]}, '
              f'동시 버스 최대 합 {V0} → 뺀 안 {info[qq]["peak_veh"][nm_t]}, 넣은 안 {info[qq]["peak_veh"][nm_r]}')
            trips_out += [dict(x, kind=f'뺌 q{qq}') for x in removed] + [dict(x, kind=f'넣음 q{qq}') for x in added]
    else:
        src = json.load(open(a.from_wd, encoding='utf-8'))
        yrs = {y: night_counts(y) for y in (2025, 2026)}
        n_wd, n_he = yrs[2026]
        w(f'한 해 밤 수(2026, 다음 날이 토, 일 또는 공휴일이면 휴일 전날): 평일 {n_wd}, 휴일 전날 {n_he} (2025: {yrs[2025][0]}, {yrs[2025][1]})')
        for q in qs:
            qq = f'{int(round(q * 100)):02d}'
            h_wd = float(src['q'][qq]['removed_hours'])
            budget = h_wd * 60.0 * n_wd / n_he
            nm = f'{tag}{qq}'
            plan_add, added, used = reinvest(net, base, budget, [], vcap, rcap)
            save_scen(nm, nt, plan_add)
            names.append(nm)
            info[qq] = {'wd_removed_hours': h_wd, 'budget_hours': round(budget / 60, 2), 'added': len(added), 'added_hours': round(used / 60, 2),
                        'peak_veh': {nm: peak_vehicles(net, plan_add)}, 'added_by_route': pd.Series([x['route'] for x in added]).value_counts().astype(int).to_dict()}
            w(f'q {q:.2f}: 평일 밤마다 뺀 {h_wd:.2f}시간 × {n_wd} ÷ {n_he} = 휴일 전날 밤마다 {budget / 60:.2f}시간 → 넣음 {len(added)}회, {used / 60:.2f}시간: '
              f'노선별 {info[qq]["added_by_route"]}, 동시 버스 최대 합 {V0} → {info[qq]["peak_veh"][nm]}')
            trips_out += [dict(x, kind=f'넣음 q{qq}') for x in added]
        info['nights'] = {'wd': n_wd, 'he': n_he, 'year': 2026, 'y2025': list(yrs[2025])}
    if not a.no_fixed and mode == 'trim' and os.path.exists(os.path.join(o.D, f'scen_v6_fixed_{nt}.json')):
        names.append('fixed')
        info['fixed_peak_veh'] = peak_vehicles(net, eval_v6.load(f'scen_v6_fixed_{nt}'))
        info['fixed_hours'] = round(plan_hours(net, eval_v6.load(f'scen_v6_fixed_{nt}')), 2)
    pd.DataFrame(trips_out).to_csv(stem + '_trips.csv', index=False, encoding='utf-8-sig')
    # ④ 확인
    t1 = time.time()
    rows = run_pool(nt, a.k, names, [(nm, sd, False) for nm in names for sd in range(6000, 6000 + a.nights)], a.workers)
    RT = pd.DataFrame([dict(x, name=r['name'], seed=r['seed']) for r in rows for x in r.pop('routes')])
    df = pd.DataFrame(rows)
    PT = {nm: jv.plan_terms(nt, nm) for nm in names}
    for c in ('crowd_plan', 'crush_plan', 'even_plan', 'J_plan'):
        df[c] = df['name'].map(lambda nm: PT[nm][c])
    df['J_full'] = df['J_user'] + df['J_plan']
    w(f'④ 정밀 평가 {a.nights}밤 × {len(names)}안(k {a.k}, 기다리기 없음, {time.time() - t1:.0f}s)')
    M = df.groupby('name')[COLS + ['pax']].mean()
    w(M.round(3).to_string())
    d = df.set_index(['name', 'seed'])[COLS]
    out = []
    for nm in names[1:]:
        dd = d.loc[nm] - d.loc['base']
        out.append({'scen': nm, 'vs': 'base', **{f'd_{c}': round(float(dd[c].mean()), 4) for c in COLS},
                    **{f'se_{c}': round(float(dd[c].std() / np.sqrt(len(dd))), 4) for c in ('mean_wait', 'J_user', 'J_full', 'stranded', 'passed_by_full')}})
    O = pd.DataFrame(out)
    O.to_csv(stem + '_diff.csv', index=False, encoding='utf-8-sig')
    w('현행 대비 공통 난수 대응 차이(평균 ± 표준오차):')
    for r in out:
        w(f"  {r['scen']}: 처음 대기 {r['d_mean_wait']:+.3f} ± {r['se_mean_wait']:.3f}분, 20분 넘음 {r['d_p_wait_gt20'] * 100:+.2f}%p, "
          f"승차 실패 {r['d_stranded']:+.1f} ± {r['se_stranded']:.1f}명, 만차 통과 {r['d_passed_by_full']:+.1f}명, "
          f"J(사용자) {r['d_J_user']:+,.0f} ± {r['se_J_user']:,.0f}, J(전체) {r['d_J_full']:+,.0f} ± {r['se_J_full']:,.0f}, "
          f"버스 시간 {r['d_bus_hours']:+.1f}시간, 운행 {r['d_runs']:+.0f}회")
    # 노선별(처음 대기 승객): 현행 대비 대응 차이, 나빠짐 = 차이 > 2 × 표준오차이고 0.05분 넘음, 또는 승차 실패한 사람 +1명 넘고 2 × 표준오차 넘음
    rr = []
    for nm in names[1:]:
        for rt in sorted(RT['route'].unique()):
            x = RT[(RT['name'] == nm) & (RT['route'] == rt)].set_index('seed')
            y = RT[(RT['name'] == 'base') & (RT['route'] == rt)].set_index('seed')
            if x.empty or y.empty:
                continue
            dm = (x['mean_wait'] - y['mean_wait']).dropna(); ds = (x['stranded'] - y['stranded'])
            se_m = float(dm.std() / np.sqrt(len(dm))) if len(dm) > 1 else np.nan
            se_s = float(ds.std() / np.sqrt(len(ds))) if len(ds) > 1 else np.nan
            worse = (dm.mean() > max(2 * se_m, 0.05)) or (ds.mean() > max(2 * se_s, 1.0))
            rr.append({'scen': nm, 'route': rt, 'd_mean_wait': round(float(dm.mean()), 3), 'se_mean_wait': round(se_m, 3),
                       'd_stranded': round(float(ds.mean()), 2), 'se_stranded': round(se_s, 2), 'pax_base': round(float(y['pax'].mean()), 1), 'worse': bool(worse)})
    R = pd.DataFrame(rr)
    R.to_csv(stem + '_routes.csv', index=False, encoding='utf-8-sig')
    for nm in names[1:]:
        ws = R[(R['scen'] == nm) & R['worse']]
        w(f'  {nm} 나빠지는 노선 {len(ws)}개: ' + ', '.join(f"{r.route}({r.d_mean_wait:+.2f}분, 승차 실패 {r.d_stranded:+.1f})" for r in ws.itertuples()))
    summ = {'nt': nt, 'mode': mode, 'tag': tag, 'metric': a.metric, 'k': a.k, 'nights': a.nights, 'measure': a.measure, 'max_gap': a.max_gap,
            'base_hours': round(H0, 2), 'base_peak_veh': V0, 'veh_cap': vcap, 'route_cap': rcap, 'q': info, 'diff': {r['scen']: r for r in out}}
    if mode == 'add':
        wdd = src['diff']
        n_wd, n_he = info['nights']['wd'], info['nights']['he']
        w(f'한 해 합(J 사용자, 승객×분 기준, 음수 = 좋아짐; 평일 {n_wd}밤, 휴일 전날 {n_he}밤):')
        ann = {}
        for q in qs:
            qq = f'{int(round(q * 100)):02d}'
            ttag = src['tag']
            a_wd = wdd[f'{ttag}{qq}']; a_wre = wdd[f'{ttag}{qq}re']; a_he = summ['diff'][f'{tag}{qq}']
            move = n_wd * a_wd['d_J_user'] + n_he * a_he['d_J_user']
            se_move = float(np.hypot(n_wd * a_wd['se_J_user'], n_he * a_he['se_J_user']))
            within = n_wd * a_wre['d_J_user']; se_within = n_wd * a_wre['se_J_user']
            ann[qq] = {'move_wd_to_he': round(move), 'se_move': round(se_move), 'within_wd': round(within), 'se_within': round(se_within)}
            w(f'  q {q:.2f}: 휴일 전날로 옮김 {move:+,.0f} ± {se_move:,.0f}(평일 {n_wd} × {a_wd["d_J_user"]:+,.0f} + 휴일 전날 {n_he} × {a_he["d_J_user"]:+,.0f}), '
              f'평일 안에서 다시 넣음 {within:+,.0f} ± {se_within:,.0f}')
        summ['annual'] = ann
    json.dump(summ, open(stem + '.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=float)
    w(f'끝 {time.time() - t0:.0f}s, 결과 {stem}.txt, _diff.csv, _routes.csv, _trips.csv, .json')
    open(stem + '.txt', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
