"""학습한 거점 기다리기 정책(hold_rl2)을 CPU 정밀 평가기(sim_v1)로 확인
빠른 평가기(vec_torch, GPU)에서 고른 정책이 승객 하나하나, 정원 및 사건 순서까지 따지는 정밀 평가기에서도 나은지 본다.
견주는 안(모두 같은 시간표 = 시작 안, 공통 난수 짝):
  none        기다리기 없음
  fixed       공동 탐색의 고정 H(정책 상한으로 자름, 시간대 같음, λ 없음): hold_rl2의 '고정 H'와 같은 안
  learned_H   학습한 정책의 H(거점 × 시간대)만, λ 조건 없음: λ 효과와 H 효과를 나눠 보려고
  learned     학습한 정책 H + λ(상황 반응형), 차 안 승객은 그 차의 실제 승객
  learned_plan  같은 정책, 차 안 승객은 계획 부하(빠른 평가기와 같은 셈): --plan-load일 때만
규칙은 sim_v1 mode='state'(빠른 평가기와 같은 꼴: 갈아탈 손님 기댓값 ≥ theta, 0 < 늦음 ≤ H, λ 조건).
난수: --seed0(기본 7000)부터 --n벌. 출발 변동 std. k 기본 0.25.
지표: joint_validate와 같은 J_user(처음 대기 + 20분 초과 × 20 + 승차 실패 × 60 + Σ c_x(갈아탈 때 대기) + 0.2 × 기다리는 동안 차 안 승객 분)
      와 처음 대기, 갈아탈 때 대기, 승차 실패한 승객(갈아타다 승차 실패한 승객) 및 기다린 버스 분.
사용: python scripts/opt2/hold_confirm_v1.py <wd|he> <정책 json 이름 또는 경로> [--start goal] [--n 200] [--workers 0] [--k 0.25]
      [--seed0 7000] [--plan-load] [--xmass alight|uniform] [--tag 이름]
  xmass: 갈아탈 손님 기댓값. alight(그 차의 그 정류소행 승객 × 갈아탈 확률, 빠른 평가기와 같음) 또는 uniform(시간대 흐름 ÷ 운행 수)
출력: <OPT2_LOGS>/hold_confirm_v1_<이름>.md, _mean.csv 및 _diff.csv
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time
from multiprocessing import Pool
import numpy as np, pandas as pd
import sim, sim_v1, eval_v6, opt_v6 as o

X_FREE, TAU_X, X_CAP, W_ONB = 10.0, 10.0, 40.0, 0.2
G = {}
HOLD_SCEN = os.environ.get('OPT2_HOLD_SCEN', '')   # 기다리기 정책을 다른 시간표(scen_v6_<이름>_<밤>) 위에서 잼. 비우면 시작 안 시간표 그대로


def scen_suffix():
    """출력 이름에 붙일 시간표 표시: 시작 안 시간표와 섞이지 않게"""
    return f'_on_{HOLD_SCEN}' if HOLD_SCEN else ''


def scen_note():
    return f', 시간표 scen_v6_{HOLD_SCEN}' if HOLD_SCEN else ''


def cx(w):
    w = np.minimum(w, X_CAP)
    return np.where(w <= X_FREE, w, X_FREE + TAU_X * (np.exp((w - X_FREE) / TAU_X) - 1.0))


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def policy_tables(pj, nt, start):
    """정책 json → {(노선, 정류소): [7]} H, λ, 고정 H 표(같은 거점, 상한으로 자름)"""
    hmax = float(pj.get('hmax', 5.0))
    hubs = [(str(rt), int(ib)) for rt, ib in pj['hubs']]
    H = {h: [float(x) for x in pj['H_by_hour'][j]] for j, h in enumerate(hubs)}
    L = None
    if pj.get('lam_by_hour') is not None:
        L = {h: [float(x) for x in pj['lam_by_hour'][j]] for j, h in enumerate(hubs)}
    fp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    key = {(str(rt), int(ib)): float(h) for rt, ib, h in json.load(open(fp, encoding='utf-8'))['hubs']} if os.path.exists(fp) else {}
    F = {h: [min(key.get(h, 0.0), hmax)] * 7 for h in hubs}
    return H, L, F, hmax, float(pj.get('theta', 0.3))


def plan_loads(nt, start, hubs):
    """빠른 평가기와 같은 계획 부하(VecNet R['load'][정류소][시간대])"""
    import vec_joint as vj
    vn = vj.VecNet(nt, start)
    out = {}
    for k, rt in enumerate(vn.rts):
        ld = np.asarray(vj.to_np(vn.R[k]['load']), float)
        for (r_, ib) in hubs:
            if r_ == rt:
                out[(r_, ib)] = [float(x) for x in ld[ib]]
    return out


def _init(nt, start, k, tables):
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f"scen_v6_base_{nt}")
    sig, sig_b = eval_v6.dep_sigma(nt)
    X = sim_v1.prepare_xfer(net, f"{o.D}/xfer_{nt}.csv", base, noise_k=k, dep_sd=sig_b, route_rng=True, dwell=(0.0, 0.0, 0.0),
                            win_scen=base, walk_max=15.0)                    # joint_validate 및 빠른 평가기와 같게 걷기 15분 이하
    G.update(net=net, base=base, X=X, scen=eval_v6.load(f"scen_v6_{HOLD_SCEN or start}_{nt}"), sig=sig, sig_b=sig_b, k=k, T=tables)


def hold_for(name):
    T = G['T']
    if name == 'none':
        return None
    h = {'w': 0.0, 'mode': 'state', 'theta': T['theta'], 'gap_last': X_CAP, 'xmass': T.get('xmass', 'alight')}
    if name == 'fixed':
        h.update(H_by_hour=T['F'])
    elif name == 'learned_H':
        h.update(H_by_hour=T['H'])
    elif name == 'learned':
        h.update(H_by_hour=T['H'], lam_by_hour=T['L'])
    elif name == 'learned_plan':
        h.update(H_by_hour=T['H'], lam_by_hour=T['L'], lam_load=T['PL'])
    return h


def _one(args):
    name, sd = args
    sc = G['scen']
    dm = eval_v6.dep_map(sc, G['base'], G['sig'], G['sig_b'])
    P, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=hold_for(name), route_rng=True, dep_sd=G['sig'],
                           dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'])
    kk = sim_v1.kpi(P, B)
    ok = ~P['stranded']
    first = P.loc[ok & ~P['xfer'], 'wait'].to_numpy(); xw = P.loc[ok & P['xfer'], 'wait'].to_numpy()
    n_st = int(P['stranded'].sum()); n_xst = int((P['stranded'] & P['xfer']).sum())
    J = (first.sum() + 20.0 * (first > 20).sum() + 60.0 * (n_st - n_xst) + cx(xw).sum() + cx(np.full(n_xst, X_CAP)).sum()
         + W_ONB * kk['hold_pax_min'])
    kk.update({'J_user': float(J), 'xfer_gt10': float((xw > 10).mean()) if len(xw) else np.nan,
               'n_hold': int((B['hold_min'] > 0).sum()), 'name': name, 'seed': sd})
    return kk


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    pol = sys.argv[2]
    start = arg('--start', 'goal'); ns = arg('--n', 200, int); k = arg('--k', 0.25, float); seed0 = arg('--seed0', 7000, int)
    workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1)
    pp = pol if os.path.isfile(pol) else os.path.join(o.D, pol if pol.endswith('.json') else pol + '.json')
    pj = json.load(open(pp, encoding='utf-8'))
    H, L, F, hmax, theta = policy_tables(pj, nt, start)
    names = ['none', 'fixed', 'learned_H'] + (['learned'] if L is not None else [])
    tables = {'H': H, 'L': L, 'F': F, 'theta': theta, 'PL': None, 'xmass': arg('--xmass', 'alight')}
    if '--plan-load' in sys.argv and L is not None:
        tables['PL'] = plan_loads(nt, start, list(H))
        names.append('learned_plan')
    tag = arg('--tag', os.path.splitext(os.path.basename(pp))[0].replace('holds_rl2_', ''))
    L_dir = opt2cfg.LOGS
    os.makedirs(L_dir, exist_ok=True)
    t0 = time.time()
    print(f'=== 정밀 평가기(sim_v1)로 기다리기 정책 확인, {nt}, 시작 안 {start}, 정책 {os.path.basename(pp)}, 거점 {len(H)}, '
          f'상한 {hmax:g}분, theta {theta}, 갈아탈 손님 {tables["xmass"]}, k {k}, 난수 {seed0}부터 {ns}벌, 안 {names}, 작업 프로세스 {workers}', flush=True)
    jobs = [(nm, sd) for sd in range(seed0, seed0 + ns) for nm in names]
    rows = []
    with Pool(workers, initializer=_init, initargs=(nt, start, k, tables)) as pool:
        for j, r in enumerate(pool.imap_unordered(_one, jobs, chunksize=1)):
            rows.append(r)
            if (j + 1) % max(len(names) * 20, 1) == 0:
                print(f'  {j + 1}/{len(jobs)} ({time.time() - t0:.0f}s)', flush=True)
    df = pd.DataFrame(rows)
    cols = ['J_user', 'mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'xfer_p_gt20', 'stranded', 'xfer_stranded',
            'passed_by_full', 'hold_bus_min', 'hold_pax_min', 'n_hold']
    cols = [c for c in cols if c in df.columns]
    M = df.groupby('name')[cols].mean().reindex(names)
    d = df.set_index(['name', 'seed'])[cols]
    out = []
    for nm in names:
        for ref in ('none', 'fixed'):
            if nm == ref or (ref == 'fixed' and nm == 'none'):
                continue
            dd = d.loc[nm] - d.loc[ref]
            out.append({'안': nm, '기준': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    pd.set_option('display.width', 250)
    print(M.round(3).to_string()); print(O.to_string(index=False))
    base_nm = f'hold_confirm_v1_{tag}'
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    md = [f'# 정밀 평가기(sim_v1)로 기다리기 정책 확인: {nt}, {os.path.basename(pp)}', '',
          f'- 시작 안 {start}, 거점 {len(H)}, 상한 {hmax:g}분, theta {theta}, k {k}, 난수 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), '
          f'{time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초', '',
          '## 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for nm in names:
        md.append(f'| {nm} | ' + ' | '.join(f'{M.loc[nm, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 |',
           '|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
