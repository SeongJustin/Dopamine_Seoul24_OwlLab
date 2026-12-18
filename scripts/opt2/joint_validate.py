"""공동 최적화(시간표 + 거점 기다리기) 결과를 CPU 정밀 평가기(sim_v1: 정원, 갈아타기 및 기다리기 포함)로 확인
견주는 안: ① 현행(기다리기 없음) ② 시작 안(기다리기 없음) ③ 공동 최적화 시간표(기다리기 없음) ④ 공동 최적화 시간표 + 거점별 기다리기
난수: 6000번대(탐색 및 최종 평가와 따로), 출발 변동 std(현행은 잔여 변동분), k = 0.25, 0.5.
지표: 처음 대기(바깥) 평균 및 20분 초과, 갈아탈 때 바깥 대기 평균, 10분 초과 및 20분 초과, 승차 실패한 승객(갈아타다 승차 실패한 승객 포함),
      기다린 버스 분 및 그동안 차 안 승객 분, 사용자 목적식 값(처음 대기 + 20분 초과×20 + 승차 실패×60 + Σ c_x(갈아탈 때 대기) + 0.2 × 차 안 지연).
      계획 기준 항(탐색 목적식과 같은 셈): 혼잡(정원 50명 넘은 승객×분), 만차(70명) 및 배차간격 고르기 → J_full = J_user + 혼잡 + 10×만차 + W_EVEN×고르기.
사용: python joint_validate.py <평일|휴일전날|he|wd> [시작 안=tt] [난수 벌 수=40] [작업자 수=0(CPU−1)] [k 목록=0.25,0.5] [결과 이름=joint]
  결과 이름: joint(국소 탐색 vec_joint) 또는 jointg(경사하강 vec_grad): scen_v6_<이름>_<시작 안>_<밤>.json 및 holds_<이름>_…를 확인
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


def cx_t(w, tau):
    """갈아타기 대기 벌점을 τ만 바꿔 셈(무게 민감도용, τ = TAU_X이면 cx와 같음)"""
    w = np.minimum(w, X_CAP)
    return np.where(w <= X_FREE, w, X_FREE + tau * (np.exp((w - X_FREE) / tau) - 1.0))


def cx(w):
    w = np.minimum(w, X_CAP)
    return np.where(w <= X_FREE, w, X_FREE + TAU_X * (np.exp((w - X_FREE) / TAU_X) - 1.0))


def plan_terms(nt, scen_name):
    """계획 시각으로 혼잡, 만차 및 배차간격 고르기(탐색 vec_joint와 같은 함수, CPU)"""
    import vec_joint as vj
    vn = vj.VecNet(nt, scen_name)
    cr = cu = ev = 0.0
    for k, R in enumerate(vn.R):
        T, segT, hr = vn.plan(k, vj.fa(R['t0'][None, :]))
        a, b_, c_, d_ = vn.plan_terms(k, T, segT)
        cr += float(a[0]); cu += float(b_[0]); ev += float(d_[0])
    return {'crowd_plan': cr, 'crush_plan': cu, 'even_plan': ev, 'J_plan': vj.WCAP * cr + vj.WCRUSH * cu + vj.W_EVEN * ev}


TAG = 'joint'


def _init(nt, start, k, tag='joint'):
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f"scen_v6_base_{nt}")
    sig, sig_b = eval_v6.dep_sigma(nt)
    if os.environ.get('OPT2_DEP_EQ') == '1':     # eval_v6의 eq: 현행을 포함해 모든 노선에 같은 변동(보호 선택용, 비대칭 없앤 대조)
        sig_b = sig
    X = sim_v1.prepare_xfer(net, f"{o.D}/xfer_{nt}.csv", base, noise_k=k, dep_sd=sig_b, route_rng=True, dwell=(0.0, 0.0, 0.0), win_scen=base,
                            walk_max=15.0)                                  # 걷기 15분 이하 및 다른 노선 연결만(탐색 평가기와 같게)
    hj = json.load(open(f"{o.D}/holds_{tag}_{start}_{nt}.json", encoding='utf-8'))
    w_by = {(rt, int(ib)): float(h) for rt, ib, h in hj['hubs'] if h > 0}
    scen = {'base': base, 'start': eval_v6.load(f"scen_v6_{start}_{nt}"), 'joint': eval_v6.load(f"scen_v6_{tag}_{start}_{nt}")}
    G.update(net=net, base=base, X=X, w_by=w_by, scen=scen, sig=sig, sig_b=sig_b, k=k)
    try:                                                                        # 정류소 안전 무게(stop_safety_w, 파일이 있을 때만)
        import stop_safety_w as ssw
        G['safe_w'] = None if ssw.table() is None else {bt: {rt: ssw.weights([s['id'] for s in sim.R[rt]['stops']], bt) for rt in sim.R} for bt in (0.5, 1.0)}
    except Exception as e:
        print(f'[경고] 안전 무게를 못 읽음: {e}', flush=True); G['safe_w'] = None


def _one(args):
    name, sd = args
    sc = G['scen']['joint' if name.startswith('joint') else name]
    dm = eval_v6.dep_map(sc, G['base'], G['sig'], G['sig_b'])
    hold = {'w': 0.0, 'min_flow': 0.3, 'mode': 'conn', 'w_by_stop': G['w_by']} if name == 'joint_hold' else None
    P, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=hold, route_rng=True, dep_sd=G['sig'],
                           dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'])
    kk = sim_v1.kpi(P, B)
    ok = ~P['stranded']
    first = P.loc[ok & ~P['xfer'], 'wait'].to_numpy(); xw = P.loc[ok & P['xfer'], 'wait'].to_numpy()
    n_st = int(P['stranded'].sum()); n_xst = int((P['stranded'] & P['xfer']).sum())
    J = (first.sum() + 20.0 * (first > 20).sum() + 60.0 * (n_st - n_xst) + cx(xw).sum() + cx(np.full(n_xst, X_CAP)).sum()
         + W_ONB * kk['hold_pax_min'])
    kk.update({'J_user': float(J), 'xfer_gt10': float((xw > 10).mean()) if len(xw) else np.nan, 'name': name, 'seed': sd})
    # 무게 민감도: J_user 성분을 그대로 남김(J_user 값은 바뀌지 않음): weight_sens.py가 무게 격자에서 J를 다시 셈
    kk.update({'c_first': float(first.sum()), 'c_n20': int((first > 20).sum()), 'c_st': n_st - n_xst, 'c_xst': n_xst,
               'c_xlin': float(np.minimum(xw, X_CAP).sum() + n_xst * X_CAP), 'c_holdpax': float(kk['hold_pax_min']),
               **{f'c_x{int(t * 10)}': float(cx_t(xw, t).sum() + n_xst * float(cx_t(np.array([X_CAP]), t)[0])) for t in (7.5, 10.0, 15.0)}})
    # 정류소 안전 무게를 준 처음 대기 성분(β 0.5, 1.0): J_user_safe(β) = J_user − c_first − 20 × c_n20 + c_first_sβ + 20 × c_n20_sβ
    if G.get('safe_w') is not None:
        fp = P.loc[ok & ~P['xfer'], ['route', 'stop', 'wait']]
        kk['c_nfirst'] = int(len(fp))                                           # 무게 나누기용: 나눈 성분 = c_first_sβ × c_nfirst / c_wsum_sβ
        for bt, key in ((0.5, 's05'), (1.0, 's10')):
            wv = np.concatenate([G['safe_w'][bt][rt][fp.loc[fp['route'] == rt, 'stop'].to_numpy()] for rt in fp['route'].unique()]) if len(fp) else np.zeros(0)
            ww = np.concatenate([fp.loc[fp['route'] == rt, 'wait'].to_numpy() for rt in fp['route'].unique()]) if len(fp) else np.zeros(0)
            kk[f'c_first_{key}'] = float((wv * ww).sum()); kk[f'c_n20_{key}'] = float((wv * (ww > 20)).sum()); kk[f'c_wsum_{key}'] = float(wv.sum())
    # 노선별(처음 대기 승객): 합계에 묻히는 '나빠지는 노선'을 찾으려고
    rr = []
    for rt in sorted(sc):
        q = P[(P['route'] == rt) & ~P['xfer']]
        okq = ~q['stranded']; wq = q.loc[okq, 'wait'].to_numpy()
        rr.append({'route': rt, 'mean_wait': float(wq.mean()) if len(wq) else np.nan, 'p_gt20': float((wq > 20).mean()) if len(wq) else np.nan,
                   'stranded': int(q['stranded'].sum()), 'passed': int((q['passed'] > 0).sum()) if 'passed' in q else 0,
                   # 노선별 손님 불편 = J_user의 처음 대기 성분(대기 합 + 20분 넘김 20 + 승차 실패 60)과 승객 수
                   'cost': float(wq.sum() + 20.0 * (wq > 20).sum() + 60.0 * q['stranded'].sum()), 'n': int(len(q))})
    kk['routes'] = rr
    return kk


if __name__ == '__main__':
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = sys.argv[2] if len(sys.argv) > 2 else 'tt'
    ns = int(sys.argv[3]) if len(sys.argv) > 3 else 40
    workers = int(sys.argv[4]) if len(sys.argv) > 4 and int(sys.argv[4]) > 0 else max(1, (os.cpu_count() or 2) - 1)
    KS = [float(x) for x in sys.argv[5].split(',')] if len(sys.argv) > 5 and sys.argv[5] not in ('', '-') else [0.25, 0.5]
    TAG = sys.argv[6] if len(sys.argv) > 6 else 'joint'
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    rows = []
    t0 = time.time()
    for k in KS:
        jobs = [(nm, sd) for nm in ('base', 'start', 'joint', 'joint_hold') for sd in range(6000, 6000 + ns)]
        with Pool(workers, initializer=_init, initargs=(nt, start, k, TAG)) as pool:
            for r in pool.imap_unordered(_one, jobs, chunksize=2):
                r['k'] = k; rows.append(r)
        print(f'k={k} 끝 ({time.time() - t0:.0f}s)', flush=True)
    RT = pd.DataFrame([dict(r_, name=r['name'], seed=r['seed'], k=r['k']) for r in rows for r_ in r.pop('routes')])
    df = pd.DataFrame(rows)
    PT = {'base': plan_terms(nt, 'base'), 'start': plan_terms(nt, start)}
    PT['joint'] = PT['joint_hold'] = plan_terms(nt, f'{TAG}_{start}')
    for c in ('crowd_plan', 'crush_plan', 'even_plan', 'J_plan'):
        df[c] = df['name'].map(lambda nm: PT[nm][c])
    df['J_full'] = df['J_user'] + df['J_plan']
    cols = ['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'xfer_p_gt20', 'stranded', 'xfer_stranded', 'passed_by_full',
            'hold_bus_min', 'hold_pax_min', 'J_user', 'crowd_plan', 'crush_plan', 'even_plan', 'J_full']
    M = df.groupby(['k', 'name'])[cols].mean()
    pd.set_option('display.width', 250)
    print(M.round(3).to_string())
    # 공통 난수 대응 차이(현행 대비, 시작 안 대비)
    out = []
    for k in KS:
        d = df[df.k == k].set_index(['name', 'seed'])[cols]
        for nm in ('start', 'joint', 'joint_hold'):
            for ref in ('base', 'start'):
                if nm == ref:
                    continue
                dd = d.loc[nm] - d.loc[ref]
                out.append({'k': k, 'scen': nm, 'vs': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                            'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1), 'se_J_full': round(float(dd['J_full'].std() / np.sqrt(ns)), 1),
                            'se_mean_wait': round(float(dd['mean_wait'].std() / np.sqrt(ns)), 3)})
    O = pd.DataFrame(out)
    print(O.to_string(index=False))
    sfx = ('' if TAG == 'joint' else f'_{TAG}') + os.environ.get('OPT2_JV_SFX', '')   # OPT2_JV_SFX(예 _n800): 같은 안을 밤 수를 바꿔 다시 잴 때 앞 결과를 덮어쓰지 않게
    M.to_csv(os.path.join(L, f'joint_validate{sfx}_{start}_{nt}.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L, f'joint_validate_diff{sfx}_{start}_{nt}.csv'), index=False, encoding='utf-8-sig')
    # 노선별 공통 난수 대응 차이(결과 − 시작 안): 처음 대기 평균, 20분 초과, 승차 실패 및 꽉 찬 차 통과, 나빠짐 표시(차이 > 2 × 표준오차이고 0.05분 / 0.5%p / 1명 넘음)
    rows_r = []
    for k in KS:
        for nm in ('joint', 'joint_hold'):
            a = RT[(RT.k == k) & (RT.name == nm)].set_index(['route', 'seed']); b = RT[(RT.k == k) & (RT.name == 'start')].set_index(['route', 'seed'])
            d = (a[['mean_wait', 'p_gt20', 'stranded', 'passed']] - b[['mean_wait', 'p_gt20', 'stranded', 'passed']]).groupby('route')
            m = d.mean(); se = d.std() / np.sqrt(ns)
            for rt in m.index:
                worse = [c for c, thr in (('mean_wait', 0.05), ('p_gt20', 0.005), ('stranded', 1.0), ('passed', 1.0))
                         if m.loc[rt, c] > max(2 * se.loc[rt, c], thr)]
                rows_r.append({'k': k, 'scen': nm, 'route': rt, **{f'd_{c}': round(float(m.loc[rt, c]), 4) for c in m.columns},
                               **{f'se_{c}': round(float(se.loc[rt, c]), 4) for c in m.columns}, 'worse': ','.join(worse)})
    RR_ = pd.DataFrame(rows_r)
    RR_.to_csv(os.path.join(L, f'joint_validate_routes{sfx}_{start}_{nt}.csv'), index=False, encoding='utf-8-sig')
    W = RR_[RR_.worse != '']
    print('나빠지는 노선(공통 난수 대응, 2 × 표준오차 넘게):', 'none' if W.empty else W[['k', 'scen', 'route', 'worse']].to_string(index=False))
    print('done', round(time.time() - t0), 's')
