# -*- coding: utf-8 -*-
"""짧은 회차 운행(반대쪽 끝까지 가지 않고 c에서 P턴해 돌아오는 운행)
실행: 아래 '실행' 줄의 사용법(계획 B, C′, C, D → 정밀 평가 200밤 공통 난수 짝).
- 종점 대기 구간 목록, c 후보(c′ 300 m 이하), 종점별 동시 차량(route_peak_short)
- 값 식 G(목적지별 앞 및 뒤 차), 후보 (종점, 시각) = policy_trim.reinvest와 같은 규칙, 탐욕 삽입(C, D 같은 함수)
"""
import os, sys, math
_HERE = os.path.dirname(os.path.abspath(__file__))     # scripts/opt2(sim 및 policy_trim 등을 같은 폴더에서 읽음)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import numpy as np
import sim
import policy_trim as pt
import sim_short as ss

R = sim.R
DW_DIST, DW_MIN = 800.0, 8.0          # 종점 대기 구간: 두 정류소 거리 800 m 미만 및 어느 시간대든 중앙값 8분 이상('h01' = 01시 중앙값만 보는 기준, --dwell-rule h01)
CP_MAX = 300.0                        # c와 c′ 거리 위 한도(m)
C_MIN_STOPS = 8                       # c는 종점에서 8정류소 이상
TURN = ss.TURN


def hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a['y'], a['x'], b['y'], b['x']))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def dwell_segments(net, rule='any'):
    """종점 대기 구간(구간 k = 정류소 k → k+1). 짧은 운행이 지나지 않으면(P턴 단계는 어떤 구간도 지나지 않음) 같은 출발 전 구간 운행이
    그 구간에 들어갈 시각의 중앙값을 냄. rule='any': 어느 시간대든 8분 이상, 'h01': 01시만"""
    assert rule in ('any', 'h01')
    out = {}
    for rt, r in net.r.items():
        st = R[rt]['stops']; N = r['N']
        big = r['med'].max(axis=1) if rule == 'any' else r['med'][:, ss.H01]
        out[rt] = sorted(k for k in range(N) if hav(st[k], st[(k + 1) % N]) < DW_DIST and big[k] >= DW_MIN)
    return out


def c_options(net, rt, s0, len_cap=1.0):
    """(c, c′) 후보: 종점에서 8정류소 이상 ~ 회차 앞, c′ = 반대 방향에서 가장 가까운 정류소(300 m 이하), c′ = c + 1(전 구간과 같음)은 뺌.
    len_cap: c가 종점에서 한 방향 정류소 수의 몇 %까지인지(길이 민감도)"""
    r = net.r[rt]; N, T = r['N'], r['T']; st = R[rt]['stops']
    if s0 == 0:
        span, opp, nd = range(0, T), range(T, N), T
    elif s0 == T:
        span, opp, nd = range(T, N), range(0, T), N - T
    else:
        raise ValueError((rt, s0))
    out = []
    for c in span:
        d = c - s0
        if d < C_MIN_STOPS or d / nd > len_cap + 1e-9:
            continue
        best = min(opp, key=lambda k: hav(st[c], st[k]))
        if hav(st[c], st[best]) > CP_MAX or best == (c + 1) % N:
            continue
        out.append((c, best))
    return out


def route_peak_short(runs, turn=TURN, s0=None):
    """동시에 도는 운행 수의 최대(운행 = 출발 ~ 계획 끝(charged) + turn). s0를 주면 그 종점 출발만. 전 구간만이면 policy_trim.route_peak와 같은 셈"""
    ev = []
    for ru in runs:
        if s0 is not None and ru['s0'] != s0:
            continue
        ev += [(ru['t0'], 1), (ru['t0'] + ru['charged'] + turn, -1)]
    c = m = 0
    for _, e in sorted(ev, key=lambda x: (x[0], x[1])):
        c += e; m = max(m, c)
    return m


def terminal_caps(base_runs, turn=TURN):
    return {rt: {s: route_peak_short(v, turn, s) for s in sorted({ru['s0'] for ru in v})} for rt, v in base_runs.items()}


def pass_table(net, rt, runs):
    """runs의 계획 통과(마지막 도착 제외): tau (R, N) 통과 시각(nan = 안 지남), posb (R, N) 타는 자리(-1), posl (R, N) 마지막 자리(-1), full (R,)"""
    N = net.r[rt]['N']; n = len(runs)
    tau = np.full((n, N), np.nan); posb = np.full((n, N), -1, np.int64); posl = np.full((n, N), -1, np.int64); full = np.zeros(n, bool)
    for a, ru in enumerate(runs):
        seq, times = ru['seq'], ru['times']; L = len(seq) - 1
        for k in range(L):
            s = int(seq[k])
            if posb[a, s] < 0:
                posb[a, s] = k; tau[a, s] = times[k]
        posl[a, seq] = np.arange(L + 1)
        full[a] = ru['kind'] == 'F'
    return tau, posb, posl, full


def gain_of(net, rt, cand, tab, elig_full='all'):
    """G = Σ_x Σ_y λ(x, 시)/60 × P[x, y] × (t_x − 앞 차_xy)(뒤 차_xy − t_x). 앞 및 뒤 차_xy = x에서 y까지 태워 갈 수 있는 운행의 x 통과 시각
    (전 구간 운행은 기본 규칙대로 모두 태움). 전 구간 후보는 모든 y(e = 1), OD 행이 빈 정류소는 λ 전부: 짧은 운행이 없으면 policy_trim.gain과 같음"""
    r = net.r[rt]; N = r['N']; P = r['P']; lam = r['lam']
    tau, posb, posl, full = tab
    seq, times = cand['seq'], cand['times']; L = len(seq) - 1
    xs = seq[:L]; ts = times[:L]
    if cand['kind'] == 'F' and elig_full == 'all':
        W = P[xs]
    else:
        pc = np.full(N, -1, np.int64); pc[seq] = np.arange(L + 1)
        W = P[xs] * (pc[None, :] > np.arange(L)[:, None])
    tx = tau[:, xs]; pb = posb[:, xs]
    fl = full if elig_full == 'all' else np.zeros_like(full)
    serve = (pb[:, :, None] >= 0) & (fl[:, None, None] | (posl[:, None, :] > pb[:, :, None]))
    with np.errstate(invalid='ignore'):
        before = tx < ts[None, :]
        after = tx >= ts[None, :]
    prev = np.where(serve & before[:, :, None], tx[:, :, None], -np.inf).max(0)
    nxt = np.where(serve & after[:, :, None], tx[:, :, None], np.inf).min(0)
    ok = np.isfinite(prev) & np.isfinite(nxt)
    gap = np.where(ok, (ts[:, None] - np.where(ok, prev, 0.0)) * (np.where(ok, nxt, 0.0) - ts[:, None]), 0.0)
    hi = np.array([sim.hour_index(t) for t in ts])
    lamk = lam[xs, hi] / 60.0
    g = float((lamk[:, None] * W * gap).sum())
    if cand['kind'] == 'F':
        empty = P[xs].sum(1) == 0
        if empty.any():
            sa = pb >= 0
            pv = np.where(sa & before, tx, -np.inf).max(0); nx = np.where(sa & after, tx, np.inf).min(0)
            ok2 = np.isfinite(pv) & np.isfinite(nx) & empty
            g += float((lamk * np.where(ok2, (ts - np.where(ok2, pv, 0.0)) * (np.where(ok2, nx, 0.0) - ts), 0.0)).sum())
    return g


def skip_share(net, rt, ru):
    """짧은 운행이 건너뛴 정류소의 계획 승차(λ, 같은 출발 전 구간 운행의 통과 시간대) ÷ 전 구간 운행 승차 합: 0.10 이하면 '거의 전 구간'"""
    r = net.r[rt]; N = r['N']
    seq, times = sim.plan_passes(net, rt, [(ru['s0'], ru['t0'])])[0]
    lam = np.array([r['lam'][int(s), sim.hour_index(t)] for s, t in zip(seq[:-1], times[:-1])])
    on = np.zeros(N, bool); on[ru['seq'][:-1]] = True
    tot = lam.sum()
    return float(lam[~on[seq[:-1]]].sum() / tot) if tot > 0 else 0.0


def cand_slots(runs, blocked, rt):
    """policy_trim.reinvest의 cands와 같은 규칙: 노선 전체 운행(두 종점 및 짧은 운행 섞음)을 출발 순으로 놓고, 이웃 간격 ≥ 6분이면
    가운데 시각 round(…, 2), 종점 = 앞 출발의 종점, 막힌 자리는 뺌"""
    out = []
    for j in range(len(runs) - 1):
        a, b = runs[j], runs[j + 1]
        if b['t0'] - a['t0'] < pt.MIN_PAIR_GAP:
            continue
        x0 = round(0.5 * (a['t0'] + b['t0']), 2)
        if any(bb == rt and lo < x0 < hi for bb, lo, hi in blocked):
            continue
        out.append((int(a['s0']), x0))
    return out


def insert_greedy(net, plan, budget, blocked, cap_ok, allow_short=False, len_cap=1.0, pturn=4.0, dwell=None, pay='pturn',
                  cost_turn=TURN, tol=0.0, order=None, elig_full='all'):
    """탐욕 삽입(C, D 같은 함수). plan: {노선: [run]}. cost = charged + cost_turn, 값 = G ÷ (cost/60).
    예산 및 상한에 걸린 후보는 그 후보만 빼고 계속. cap_ok(rt, 넣은 뒤 runs) → bool.
    돌려줌: plan, added, used(분)"""
    plan = {rt: sorted(v, key=lambda x: x['t0']) for rt, v in plan.items()}
    order = order or list(plan.keys())

    def cands(rt):
        tab = pass_table(net, rt, plan[rt])
        out = []
        for s0, x0 in cand_slots(plan[rt], blocked, rt):
            opts = [ss.make_run(net, rt, s0, x0, pay=pay)]
            if allow_short:
                for c, cp in c_options(net, rt, s0, len_cap):
                    opts.append(ss.make_run(net, rt, s0, x0, c, cp, pturn=pturn, dwell_segs=dwell[rt], pay=pay))
            for ru in opts:
                g = gain_of(net, rt, ru, tab, elig_full)
                if g > 0:
                    cost = ru['charged'] + cost_turn
                    out.append((g / (cost / 60.0), g, cost, ru))
        return out

    best = {rt: cands(rt) for rt in order}
    added, used = [], 0.0
    while True:
        pick = None
        for rt in order:
            for c in best[rt]:
                if used + c[2] > budget + tol:
                    continue
                if pick is None or c[0] > pick[1][0]:
                    pick = (rt, c)
        if pick is None:
            break
        rt, c = pick
        v, g, cost, ru = c
        if not cap_ok(rt, plan[rt] + [ru]):
            best[rt] = [z for z in best[rt] if z is not c]
            continue
        fits_full = None
        if ru['kind'] == 'S':          # 같은 자리에 전 구간 운행을 넣었다면 차량 상한에 걸렸나(D의 이득 나누기용)
            fits_full = bool(cap_ok(rt, plan[rt] + [ss.make_run(net, rt, ru['s0'], ru['t0'], pay=pay)]))
        plan[rt].append(ru); plan[rt].sort(key=lambda x: x['t0'])
        used += cost
        added.append({'route': rt, 'start': ru['s0'], 'dep': ru['t0'], 'kind': ru['kind'], 'c': ru['c'], 'cp': ru['cp'],
                      'fits_full': fits_full, 'skip_share': (round(skip_share(net, rt, ru), 4) if ru['kind'] == 'S' else 0.0),
                      'dur_min': round(ru['dur'], 2), 'charged_min': round(ru['charged'], 2), 'cost_min': round(cost, 2),
                      'dwell_min': round(sum(x[2] for x in ru['dwell']), 2), 'gain_pax_min': round(g, 2), 'gain_per_bus_h': round(v, 2)})
        best[rt] = cands(rt)
    return plan, added, used


# 실행: 계획(B, C′, C, D) → 정밀 평가(공통 난수 짝)
# 사용(프로젝트 맨 위, numpy, pandas, pyarrow 및 numba가 있는 Python):
#   OPT2_DATA=<운행일 폴더> OPT2_LOGS=<결과 폴더> python scripts/opt2/policy_short.py wd [--q 0.05,0.10,0.20] [--nights 200] [--workers 2]
#        [--pturn 4] [--pay pturn|none|start] [--recog 1.0] [--len-cap 1.0] [--cap terminal|route] [--budget used|freed] [--keep-ends]
#        [--elig-full all|reach] [--no-pturn-jitter] [--od card_aug_oct] [--tag short] [--plan-only | --eval-only] [--seed0 6000]
#        [--base <안 이름>] [--trips-base <운행별 승차 표>]
#   계획은 기본 OD로만(OPT2_ODSFX가 있으면 --eval-only만). 계획 파일: <OPT2_DATA>/scen_v6_<tag>_<안>_<밤>.json(전 구간) + short_<tag>_<안>_<밤>.json
#   --base(기본 base = 현행): A = scen_v6_<안>_<밤>(예: 최종 안). 빼기(B), 다시 넣기(C, D), 종점별 차량 상한 및 난수 짝을 이 안에서 시작.
#     승객 도착 창(win_scen)과 갈아타기 확률(prepare_xfer)은 늘 현행 시간표(수요 모형: 최종 안 평가와 같음). 짝 운행 출발 변동은
#     노선별 eval_v6.dep_map(std: 현행과 같은 노선만 잔여 변동분, 나머지 1.1분), 새 운행은 1.1분. 거점 기다리기는 넣지 않음(simulate_short에 없음).
#     운행별 승차 표가 없으면 policy_trim ①과 같은 평가(sim_v1, 기다리기 없음, k 0.25 및 난수 5000번대 40밤)로 재서
#     <OPT2_DATA>/policy_short_trips_<안>_<밤>.csv에 씀(--trips-base를 주면 그 경로)
import argparse, json, time
from multiprocessing import Pool
import pandas as pd
import opt2cfg, sim_v1, eval_v6
import opt_v6 as o
import joint_validate as jv

GW = {}
PLAN_DIR = os.environ.get('OPT2_PLANDIR') or opt2cfg.DATA      # 계획 json 폴더(시험 때만 바꿈)
COLS = ['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'stranded', 'xfer_stranded', 'passed_by_full', 'J_user', 'bus_hours', 'runs',
        'crowd_pax_hours', 'n_short', 'short_boards', 'ncross']


def trim_keep_ends(base, trips, q, max_gap, metric='boards'):
    """policy_trim.trim과 같되 종점별 첫 출발 및 막 출발은 빼지 않음(보조 B첫막)"""
    thr = float(trips[metric].quantile(q))
    cand = trips[trips[metric] <= thr].sort_values([metric, 'route', 'dep'])
    keep = {rt: sorted(v, key=lambda x: x[1]) for rt, v in base.items()}
    removed, blocked = [], []
    for r in cand.itertuples():
        runs = keep[r.route]
        j = next((i for i, (s, t) in enumerate(runs) if int(s) == int(r.start) and abs(float(t) - float(r.dep)) < 1e-6), None)
        if j is None or j == 0 or j == len(runs) - 1:
            continue
        same = [t for s, t in runs if int(s) == int(r.start)]
        if abs(float(r.dep) - min(same)) < 1e-6 or abs(float(r.dep) - max(same)) < 1e-6:
            continue
        if runs[j + 1][1] - runs[j - 1][1] > max_gap:
            continue
        removed.append({'route': r.route, 'start': int(r.start), 'dep': float(r.dep), 'boards': float(r.boards), 'maxload': float(r.maxload),
                        'dur_min': float(r.dur_plan)})
        blocked.append((r.route, float(runs[j - 1][1]), float(runs[j + 1][1])))
        del runs[j]
    return keep, removed, blocked, thr


MEASURE_NIGHTS, MEASURE_SEED0, MEASURE_K = 40, 5000, 0.25     # 운행별 승차 재기: policy_trim ① 기본값과 같음(--k와 따로: 민감도도 같은 계획)


def trips_path(base_name, nt):
    return os.path.join(opt2cfg.DATA, f'policy_short_trips_{base_name}_{nt}.csv')


def measure_trips(nt, base_name, path, workers):
    """A(현행이 아닌 안)의 운행별 탄 사람 표: policy_trim ①과 같은 평가(policy_trim.run_pool: sim_v1, 기다리기 없음, 출발 변동 dep_map,
    승객 도착 창 및 갈아타기는 현행)와 같은 줄 계산. 밤 순서를 정해 모아 같은 입력이면 같은 표. 반쯤 쓴 파일을 남기지 않게 tmp → 이름 바꿈"""
    res = pt.run_pool(nt, MEASURE_K, [base_name], [(base_name, sd, True) for sd in range(MEASURE_SEED0, MEASURE_SEED0 + MEASURE_NIGHTS)], workers)
    res.sort(key=lambda r: r['seed'])
    B = pd.concat([pd.DataFrame(r['bus']) for r in res], ignore_index=True)
    B['dur'] = B['end'] - B['dep']
    T = B.groupby(['route', 'start', 'dep'], as_index=False).agg(boards=('boards', 'mean'), maxload=('maxload', 'mean'), dur=('dur', 'mean'))
    net = sim.Net(nt, speed=True)
    T['dur_plan'] = [pt.plan_dur(net, r.route, int(r.start), float(r.dep)) for r in T.itertuples()]
    T['hour'] = np.floor(T['dep'] / 60.0).astype(int) % 24
    tmp = path + f'.{os.getpid()}.tmp'
    T.assign(kind=base_name).to_csv(tmp, index=False, encoding='utf-8-sig')
    os.replace(tmp, path)
    return T


def spec_of(ru):
    return [ru['s0'], ru['t0']] if ru['kind'] == 'F' else [ru['s0'], ru['t0'], ru['c'], ru['cp'], ru['pturn'], [x[0] for x in ru['dwell']]]


def plan_paths(tag, name, nt):
    """(묶음 파일, 보통 꼴 시나리오 파일). 묶음 = 전 구간 + 짧은 운행 + 설정. 보통 꼴(scen_v6_*, 전 구간 운행만)은 짧은 운행이 없는 안만 씀"""
    return (os.path.join(PLAN_DIR, f'plan_{tag}_{name}_{nt}.json'), os.path.join(PLAN_DIR, f'scen_v6_{tag}_{name}_{nt}.json'))


def save_plan(tag, name, nt, plan, meta):
    p1, p2 = plan_paths(tag, name, nt)
    full = {rt: [[ru['s0'], ru['t0']] for ru in sorted(v, key=lambda x: x['t0']) if ru['kind'] == 'F'] for rt, v in plan.items()}
    short = {rt: [spec_of(ru) for ru in sorted(v, key=lambda x: x['t0']) if ru['kind'] == 'S'] for rt, v in plan.items()}
    short = {k: v for k, v in short.items() if v}
    json.dump({'meta': meta, 'full': full, 'short': short}, open(p1, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    if not short:
        json.dump(full, open(p2, 'w', encoding='utf-8'), ensure_ascii=False)
    elif os.path.exists(p2):
        raise RuntimeError(f'짧은 운행이 있는 안인데 보통 꼴 파일이 있음(전 구간 운행만 읽는 도구가 짧은 운행 없이 읽음): {p2}')
    return p1


def load_plan(net, tag, name, nt):
    p1, _ = plan_paths(tag, name, nt)
    pl = json.load(open(p1, encoding='utf-8'))
    meta = pl['meta']; pay = meta['pay']
    dwell = dwell_segments(net, meta.get('dwell_rule', 'h01'))
    runs = {}
    for rt, v in pl['full'].items():
        for x in v:
            assert len(x) == 2, f'전 구간 운행이 두 칸이 아님: {rt} {x}'
        runs[rt] = [ss.make_run(net, rt, s0, t0, pay=pay) for s0, t0 in v]
    for rt, v in pl['short'].items():
        for s0, t0, c, cp, pturn, dsegs in v:
            ru = ss.make_run(net, rt, s0, t0, c, cp, pturn=pturn, dwell_segs=dwell[rt], pay=pay)
            assert [x[0] for x in ru['dwell']] == list(dsegs), (rt, s0, t0, c, dsegs)
            runs.setdefault(rt, []).append(ru)
    return runs


def served_mask(net, plan):
    """노선마다 (정류소, 목적지)를 태워 갈 수 있는 짧은 운행이 있는지: 짧은 운행이 있는 노선만"""
    out = {}
    for rt, v in plan.items():
        sh = [ru for ru in v if ru['kind'] == 'S']
        if not sh:
            continue
        N = net.r[rt]['N']; m = np.zeros((N, N), bool)
        for ru in sh:
            seq = ru['seq']; L = len(seq) - 1
            pl = np.full(N, -1); pl[seq] = np.arange(L + 1)
            for k in range(L):
                m[int(seq[k])] |= pl > k
        out[rt] = m
    return out


def j_user(P, kk):
    ok = ~P['stranded']
    first = P.loc[ok & ~P['xfer'], 'wait'].to_numpy(); xw = P.loc[ok & P['xfer'], 'wait'].to_numpy()
    n_st = int(P['stranded'].sum()); n_xst = int((P['stranded'] & P['xfer']).sum())
    return float(first.sum() + 20.0 * (first > 20).sum() + 60.0 * (n_st - n_xst) + jv.cx(xw).sum() + jv.cx(np.full(n_xst, jv.X_CAP)).sum()
                 + jv.W_ONB * kk['hold_pax_min'])                     # policy_trim._one 및 joint_validate와 같은 목적식


def _init(nt, k, tag, names, od, recog, elig_full, pj, mask_of, base_name='base'):
    net = sim.Net(nt, speed=True, od=(od or None))
    base = eval_v6.load(f'scen_v6_base_{nt}')                     # 현행: 승객 도착 창 및 갈아타기 확률의 기준(늘 현행)
    sig, sig_b = eval_v6.dep_sigma(nt)
    X = sim_v1.prepare_xfer(net, f"{o.D}/xfer_{nt}.csv", base, noise_k=k, dep_sd=sig_b, route_rng=True, dwell=(0.0, 0.0, 0.0),
                            win_scen=base, walk_max=15.0)                      # policy_trim._init과 같은 설정
    A = base if base_name == 'base' else eval_v6.load(f'scen_v6_{base_name}_{nt}')     # 안 'base'(A) 및 난수 짝의 기준
    dsb = sig_b if base_name == 'base' else eval_v6.dep_map(A, base, sig, sig_b)       # 짝 운행 출발 변동(현행 = 잔여 변동분, 다른 안 = 노선별 std)
    plans = {nm: (ss.runs_from_scen(net, A) if nm == 'base' else load_plan(net, tag, nm, nt)) for nm in names}
    masks = {qq: served_mask(net, plans[dn]) for qq, dn in mask_of.items()}
    GW.update(net=net, base=A, today=base, dsb=dsb, X=X, sig=sig, sig_b=sig_b, k=k, plans=plans, recog=recog, elig_full=elig_full, pj=pj,
              masks=masks)


def _one(a):
    nm, sd = a
    P, B = ss.simulate_short(GW['net'], GW['plans'][nm], GW['base'], seed=sd, noise_k=GW['k'], xfer=GW['X'], dep_sd_base=GW['dsb'],
                             dep_sd_new=GW['sig'], win_scen=GW['today'], recog=GW['recog'], elig_full=GW['elig_full'], xfer_rng='key',
                             pturn_jitter=GW['pj'])
    kk = sim_v1.kpi(P, B)
    kk['J_user'] = j_user(P, kk)
    sh = B['kind'] == 'S'
    kk.update({'name': nm, 'seed': sd, 'n_short': int(sh.sum()), 'short_boards': float(B.loc[sh, 'boards'].sum()), 'ncross': int(B['ncross'].sum())})
    rr = []
    for rt in sorted(GW['plans'][nm]):
        q = P[(P['route'] == rt) & ~P['xfer']]
        okq = ~q['stranded']; wq = q.loc[okq, 'wait'].to_numpy()
        rr.append({'route': rt, 'mean_wait': float(wq.mean()) if len(wq) else np.nan, 'p_gt20': float((wq > 20).mean()) if len(wq) else np.nan,
                   'stranded': int(q['stranded'].sum()), 'passed': int((q['passed'] > 0).sum()), 'pax': int(len(q))})
    kk['routes'] = rr
    cb = {}
    for qq, mk in GW['masks'].items():          # c 너머 승객(그 노선의 어떤 짧은 운행에도 못 타는 (정류소, 목적지), 처음 승객)
        ws, n, st = 0.0, 0, 0
        for rt, m in mk.items():
            q = P[(P['route'] == rt) & ~P['xfer']]
            sel = ~m[q['stop'].to_numpy(), q['dest'].to_numpy()]
            g = q[sel]
            ok = ~g['stranded']
            ws += float(g.loc[ok, 'wait'].sum()); n += int(ok.sum()); st += int(g['stranded'].sum())
        cb[qq] = (ws / n if n else np.nan, n, st)
    kk['cbeyond'] = cb
    return kk


def run_pool(nt, k, tag, names, od, recog, elig_full, pj, mask_of, jobs, workers, base_name='base'):
    out = []
    with Pool(workers, initializer=_init, initargs=(nt, k, tag, names, od, recog, elig_full, pj, mask_of, base_name)) as pool:
        for r in pool.imap_unordered(_one, jobs, chunksize=2):
            out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nt')
    ap.add_argument('--q', default='0.05,0.10,0.20')
    ap.add_argument('--nights', type=int, default=200)
    ap.add_argument('--seed0', type=int, default=6000)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--pturn', type=float, default=4.0)
    ap.add_argument('--pay', default='pturn', choices=ss.PAY_MODES)
    ap.add_argument('--recog', type=float, default=1.0)
    ap.add_argument('--len-cap', type=float, default=1.0)
    ap.add_argument('--cap', default='terminal', choices=['terminal', 'route'])
    ap.add_argument('--budget', default='used', choices=['used', 'freed'])
    ap.add_argument('--keep-ends', action='store_true')
    ap.add_argument('--elig-full', default='all', choices=['all', 'reach'])
    ap.add_argument('--no-pturn-jitter', action='store_true')
    ap.add_argument('--dwell-rule', default='any', choices=['any', 'h01'])
    ap.add_argument('--od', default='')
    ap.add_argument('--tag', default='short')
    ap.add_argument('--trips-base', default='', help='A의 운행별 승차 표(기본: 현행이면 <OPT2_LOGS>/policy_trimrc_<밤>_trips_base.csv, '
                                                     '다른 안이면 <OPT2_DATA>/policy_short_trips_<안>_<밤>.csv: 없으면 재서 씀)')
    ap.add_argument('--base', default='base', help='A = scen_v6_<이 이름>_<밤>(기본 base = 현행). 승객 도착 창, 갈아타기 확률은 늘 현행')
    ap.add_argument('--plan-only', action='store_true')
    ap.add_argument('--eval-only', action='store_true')
    a = ap.parse_args()
    nt = {'he': '휴일전날', 'wd': '평일'}.get(a.nt, a.nt)
    qs = [float(x) for x in a.q.split(',')]
    QQ = [f'{int(round(q * 100)):02d}' for q in qs]
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    stem = os.path.join(L, f'policy_{a.tag}_{nt}' + (f'_od{a.od}' if a.od else '') + (os.environ.get('OPT2_ODSFX', '') or ''))
    lines = []

    def w(s=''):
        print(s, flush=True); lines.append(s)

    t0 = time.time()
    names = ['base'] + [f'{x}{qq}' for qq in QQ for x in ('b', 'cl', 'c', 'd')]
    info = {}
    if not a.eval_only:
        assert not os.environ.get('OPT2_ODSFX') and not a.od, '계획은 기본 OD로만(다른 OD는 --eval-only로 평가)'
        net = sim.Net(nt, speed=True)
        base = eval_v6.load(f'scen_v6_{a.base}_{nt}')
        tp = a.trips_base or (os.path.join(L, f'policy_trimrc_{nt}_trips_base.csv') if a.base == 'base' else trips_path(a.base, nt))
        mmsg = '있는 표를 씀'
        if a.base != 'base' and not os.path.exists(tp):
            t_m = time.time()
            measure_trips(nt, a.base, tp, a.workers)
            mmsg = (f'없어서 잼(policy_trim ①과 같은 평가, 기다리기 없음, k {MEASURE_K}, 난수 {MEASURE_SEED0}번부터 {MEASURE_NIGHTS}밤, '
                    f'{time.time() - t_m:.0f}s)')
        T = pd.read_csv(tp, encoding='utf-8-sig')
        dw = dwell_segments(net, a.dwell_rule)
        A = ss.runs_from_scen(net, base)
        capT = terminal_caps(A)
        capR = {rt: route_peak_short(v, TURN) for rt, v in A.items()}
        term_ok = lambda rt, rr: all(route_peak_short(rr, TURN, s) <= c for s, c in capT[rt].items()) and {x['s0'] for x in rr} <= set(capT[rt])
        route_ok = lambda rt, rr: route_peak_short(rr, TURN) <= capR[rt]
        cap_ok = term_ok if a.cap == 'terminal' else route_ok
        meta = {'nt': nt, 'pturn': a.pturn, 'pay': a.pay, 'len_cap': a.len_cap, 'cap': a.cap, 'budget': a.budget, 'keep_ends': a.keep_ends,
                'elig_full': a.elig_full, 'dwell_rule': a.dwell_rule, 'dwell_segments': {k: v for k, v in dw.items() if v},
                'made': time.strftime('%Y-%m-%d %H:%M')}
        if a.base != 'base':
            meta.update(base=a.base, trips_base=os.path.basename(tp))
        w(f'=== 짧은 회차 실험, {nt}, {time.strftime("%Y-%m-%d %H:%M")}, 꼬리표 {a.tag}')
        if a.base != 'base':
            w(f'A(안 이름 base) = scen_v6_{a.base}_{nt}: 빼기, 다시 넣기, 종점별 차량 상한, 난수 짝의 시작 안. 승객 도착 창, 갈아타기 확률은 현행 시간표, '
              f'대응 운행 출발 변동은 노선별(eval_v6.dep_map std), 거점 기다리기 없음')
            w(f'A의 운행별 탄 사람 표: {tp}, {mmsg}')
        w(f'설정: P턴 {a.pturn}분, 종점 대기 {a.pay}, 알아보는 비율 {a.recog}, 길이 위 한도 {a.len_cap:.0%}, 차량 상한 {a.cap}, D 예산 {a.budget}'
          f'{", 종점별 첫 출발 및 막 출발 지킴" if a.keep_ends else ""}, 전 구간 태우기 {a.elig_full}')
        w(f'종점 대기 구간(800 m 미만, {"어느 시간대든" if a.dwell_rule == "any" else "01시"} 8분 이상): {meta["dwell_segments"]}')
        w(f'종점별 차량 상한({"현행" if a.base == "base" else "A"}, 다음 바퀴 전 {TURN:.0f}분): {capT}')
        trips = []
        for q, qq in zip(qs, QQ):
            kept, removed, blocked, thr = (trim_keep_ends if a.keep_ends else pt.trim)(base, T, q, 60.0, 'boards')
            kr = ss.runs_from_scen(net, kept)
            rem = sum(x['dur_min'] for x in removed); freed = rem + TURN * len(removed)
            cl, add_cl, used_cl = insert_greedy(net, kr, rem, blocked, route_ok, allow_short=False, cost_turn=0.0, tol=pt.TOL_MIN, order=list(kept))
            cn, add_c, used_c = insert_greedy(net, kr, freed, blocked, cap_ok, allow_short=False, cost_turn=TURN, tol=pt.TOL_MIN, order=list(kept))
            bud, tol = (used_c, 0.0) if a.budget == 'used' else (freed, pt.TOL_MIN)
            dn, add_d, used_d = insert_greedy(net, kr, bud, blocked, cap_ok, allow_short=True, len_cap=a.len_cap, pturn=a.pturn, dwell=dw,
                                              pay=a.pay, cost_turn=TURN, tol=tol, order=list(kept), elig_full=a.elig_full)
            if a.budget == 'used':
                assert used_d <= used_c + 1e-9, f'D 차 시간 {used_d:.2f}분 > C {used_c:.2f}분: 상한에 여유가 붙음'
            assert all((x['c'] is None) or (x['cp'] != (x['c'] + 1) % net.r[x['route']]['N']) for x in add_d), '정류소가 전 구간과 같은 짧은 운행'
            for nm, pl in ((f'b{qq}', kr), (f'cl{qq}', cl), (f'c{qq}', cn), (f'd{qq}', dn)):
                save_plan(a.tag, nm, nt, pl, dict(meta, q=q, scen=nm))
            ns = sum(1 for x in add_d if x['kind'] == 'S')
            info[qq] = {'threshold_boards': round(thr, 2), 'removed': len(removed), 'removed_plan_h': round(rem / 60, 2), 'freed_car_h': round(freed / 60, 2),
                        'cl_added': len(add_cl), 'cl_plan_h': round(used_cl / 60, 2), 'c_added': len(add_c), 'c_car_h': round(used_c / 60, 2),
                        'd_added': len(add_d), 'd_short': ns, 'd_car_h': round(used_d / 60, 2), 'd_budget_h': round(bud / 60, 2),
                        'd_fits_full': sum(1 for x in add_d if x['fits_full']), 'd_near_full': sum(1 for x in add_d if x['kind'] == 'S' and x['skip_share'] <= 0.10)}
            w(f'q {q:.2f}(탄 사람 {thr:.1f}명 이하): 뺀 운행 {len(removed)}회, 계획 {rem / 60:.2f}시간, 차 시간 {freed / 60:.2f}시간 → '
              f"참고 C′ {len(add_cl)}회 {used_cl / 60:.2f}시간(계획), C {len(add_c)}회 {used_c / 60:.2f}시간(차), "
              f"D {len(add_d)}회(짧은 {ns}회, 거의 전 구간 {info[qq]['d_near_full']}, 전 구간도 들어갈 자리 {info[qq]['d_fits_full']}) {used_d / 60:.2f}시간(차, 예산 {bud / 60:.2f})")
            trips += [dict(x, scen=f'removed{qq}') for x in removed] + [dict(x, scen=f'cl{qq}') for x in add_cl] + \
                     [dict(x, scen=f'c{qq}') for x in add_c] + [dict(x, scen=f'd{qq}') for x in add_d]
        pd.DataFrame(trips).to_csv(stem + '_trips.csv', index=False, encoding='utf-8-sig')
        w(f'계획 {time.time() - t0:.0f}s, 넣은 운행 표 {stem}_trips.csv')
        if a.plan_only:
            open(stem + '_plan.txt', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
            return
    t1 = time.time()
    jobs = [(nm, sd) for nm in names for sd in range(a.seed0, a.seed0 + a.nights)]
    rows = run_pool(nt, a.k, a.tag, names, a.od, a.recog, a.elig_full, not a.no_pturn_jitter, {qq: f'd{qq}' for qq in QQ}, jobs, a.workers,
                    a.base)
    RT = pd.DataFrame([dict(x, name=r['name'], seed=r['seed']) for r in rows for x in r.pop('routes')])
    CB = pd.DataFrame([{'name': r['name'], 'seed': r['seed'], 'qq': qq, 'cb_wait': v[0], 'cb_n': v[1], 'cb_stranded': v[2]}
                       for r in rows for qq, v in r.pop('cbeyond').items()])
    df = pd.DataFrame(rows)
    w(f'정밀 평가 {a.nights}밤({a.seed0}번부터) × {len(names)}안, k {a.k}, OD {a.od or os.environ.get("OPT2_ODSFX") or "기본"}, {time.time() - t1:.0f}s'
      + ('' if a.base == 'base' else f', A(base) = {a.base}(거점 기다리기 없음)'))
    M = df.groupby('name')[COLS + ['pax']].mean().reindex(names)
    w(M.round(3).to_string())
    d = df.set_index(['name', 'seed'])[COLS]

    def pair(x, y):
        dd = d.loc[x] - d.loc[y]
        return {'scen': x, 'vs': y, **{f'd_{c}': round(float(dd[c].mean()), 4) for c in COLS},
                **{f'se_{c}': round(float(dd[c].std() / np.sqrt(len(dd))), 4) for c in ('mean_wait', 'J_user', 'stranded', 'passed_by_full')}}
    out = []
    for qq in QQ:
        out += [pair(f'd{qq}', f'c{qq}'), pair(f'd{qq}', 'base'), pair(f'd{qq}', f'b{qq}'), pair(f'c{qq}', 'base'), pair(f'c{qq}', f'b{qq}'),
                pair(f'cl{qq}', 'base'), pair(f'b{qq}', 'base'), pair(f'd{qq}', f'cl{qq}')]
    O = pd.DataFrame(out)
    O.to_csv(stem + '_diff.csv', index=False, encoding='utf-8-sig')
    w('공통 난수 대응 차이(평균 ± 표준오차, 음수 = 좋아짐): 주 비교는 평일 q0.05의 D − C:')
    for r in out:
        w(f"  {r['scen']} − {r['vs']}: J(사용자) {r['d_J_user']:+,.0f} ± {r['se_J_user']:,.0f}, 처음 대기 {r['d_mean_wait']:+.3f} ± {r['se_mean_wait']:.3f}분, "
          f"20분 넘음 {r['d_p_wait_gt20'] * 100:+.2f}%p, 승차 실패 {r['d_stranded']:+.1f} ± {r['se_stranded']:.1f}명, 만차 통과 {r['d_passed_by_full']:+.1f}명, "
          f"버스 시간 {r['d_bus_hours']:+.1f}시간, 운행 {r['d_runs']:+.0f}회, 짧은 운행 {r['d_n_short']:+.0f}회")
    w('c 너머 승객(D의 어떤 짧은 운행에도 못 타는 (정류소, 목적지), 짧은 운행이 있는 노선의 처음 승객) 평균 대기 짝 차이:')
    cbr = []
    for qq in QQ:
        c = CB[CB['qq'] == qq].set_index(['name', 'seed'])
        if c['cb_n'].sum() == 0:
            w(f'  q0.{qq}: D에 짧은 운행 없음'); continue
        for x, y in ((f'd{qq}', f'b{qq}'), (f'd{qq}', f'c{qq}'), (f'd{qq}', 'base')):
            dd = (c.loc[x, 'cb_wait'] - c.loc[y, 'cb_wait']).dropna()
            cbr.append({'qq': qq, 'scen': x, 'vs': y, 'd_wait': float(dd.mean()), 'se': float(dd.std() / np.sqrt(len(dd))), 'n_pax': float(c.loc[x, 'cb_n'].mean())})
            w(f'  q0.{qq} {x} − {y}: {dd.mean():+.3f} ± {dd.std() / np.sqrt(len(dd)):.3f}분 (승객 {c.loc[x, "cb_n"].mean():.0f}명/밤)')
    rr = []
    for x, y in [(f'd{qq}', f'c{qq}') for qq in QQ] + [(f'd{qq}', 'base') for qq in QQ] + [(f'c{qq}', 'base') for qq in QQ]:
        for rt in sorted(RT['route'].unique()):
            xa = RT[(RT['name'] == x) & (RT['route'] == rt)].set_index('seed'); ya = RT[(RT['name'] == y) & (RT['route'] == rt)].set_index('seed')
            dm = (xa['mean_wait'] - ya['mean_wait']).dropna(); ds = (xa['stranded'] - ya['stranded'])
            se_m = float(dm.std() / np.sqrt(len(dm))) if len(dm) > 1 else np.nan
            se_s = float(ds.std() / np.sqrt(len(ds))) if len(ds) > 1 else np.nan
            worse = (dm.mean() > max(2 * se_m, 0.05)) or (ds.mean() > max(2 * se_s, 1.0))
            rr.append({'scen': x, 'vs': y, 'route': rt, 'd_mean_wait': round(float(dm.mean()), 3), 'se_mean_wait': round(se_m, 3),
                       'd_stranded': round(float(ds.mean()), 2), 'se_stranded': round(se_s, 2), 'worse': bool(worse)})
    RR = pd.DataFrame(rr)
    RR.to_csv(stem + '_routes.csv', index=False, encoding='utf-8-sig')
    for (x, y), g in RR.groupby(['scen', 'vs'], sort=False):
        ws = g[g['worse']]
        w(f'  {x} − {y} 나빠지는 노선 {len(ws)}개: ' + ', '.join(f"{r.route}({r.d_mean_wait:+.2f}분, 승차 실패 {r.d_stranded:+.1f})" for r in ws.itertuples()))
    netc = sim.Net(nt, speed=True)                    # 차 시간(계획 + 10분)과 넣은 차 1시간당 J
    carh = {nm: sum(ru['charged'] + TURN for v in (ss.runs_from_scen(netc, eval_v6.load(f'scen_v6_{a.base}_{nt}')) if nm == 'base'
                                                   else load_plan(netc, a.tag, nm, nt)).values() for ru in v) / 60.0 for nm in names}
    w('차 시간(계획 + 10분, 시간), 넣은 차 1시간당 J 변화(B 대비, 음수 = 좋아짐):')
    cj = {}
    for qq in QQ:
        b_h, c_h, d_h = carh[f'b{qq}'], carh[f'c{qq}'], carh[f'd{qq}']
        jc = float((d.loc[f'c{qq}', 'J_user'] - d.loc[f'b{qq}', 'J_user']).mean()); jd = float((d.loc[f'd{qq}', 'J_user'] - d.loc[f'b{qq}', 'J_user']).mean())
        cj[qq] = {'A': carh['base'], 'B': b_h, 'C': c_h, 'D': d_h, 'J_per_h_C': jc / max(c_h - b_h, 1e-9), 'J_per_h_D': jd / max(d_h - b_h, 1e-9)}
        w(f'  q0.{qq}: A {carh["base"]:.2f}, B {b_h:.2f}, C {c_h:.2f}(+{c_h - b_h:.2f}), D {d_h:.2f}(+{d_h - b_h:.2f}), D − C {d_h - c_h:+.2f}시간, '
          f'J/넣은 차 1시간 C {cj[qq]["J_per_h_C"]:,.0f}, D {cj[qq]["J_per_h_D"]:,.0f}')
    summ = {'nt': nt, 'tag': a.tag, 'args': vars(a), 'q': info, 'diff': out, 'cbeyond': cbr, 'car_hours': cj, 'mean': M.reset_index().to_dict('list')}
    json.dump(summ, open(stem + '.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    w(f'끝 {time.time() - t0:.0f}s, 결과 {stem}.txt, _diff.csv, _routes.csv, _trips.csv, .json')
    open(stem + '.txt', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    main()
