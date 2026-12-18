# -*- coding: utf-8 -*-
"""스트레스 시험: 수요가 늘거나 줄 때, 운행 일부가 빠질 때(차량 고장 및 결행)도 시간표 안의 개선이 남는지 봄
 "수요가 바뀌면? 버스가 고장 나면?"에 숫자로 답하려고.
사용: python stress_eval.py <he|wd|휴일전날|평일> [--plans base,tt,goal,add40] [--nights 200] [--workers 5] [--k 0.25]
                            [--scales 0.8,1.0,1.2] [--cancel 0,0.03] [--tag stress]
 - 조건 = 수요 배율(sim_v1 demand_scale: 정류소 및 시간대 승차율에 곱함) × 결행 확률(운행마다 따로 빠짐)
 - 결행: 밤(난수), 노선 및 계획 출발 시각으로 정한 난수로 뺌 → 두 안에 같은 운행(같은 노선 및 출발)이 있으면 같이 빠짐(공통 난수 대응 비교 유지).
   출발 변동 크기는 결행 전 안으로 정함(eval_v6.dep_map). 승객 도착 창은 현행 시간표 그대로(정밀 평가와 같음)
 - 평가: 정밀 평가기(sim_v1, joint_validate와 같은 설정 및 기다리기 없음), 공통 난수 6000번대 --nights 밤, 조건마다 안 − 현행 대응 차이
 출력(OPT2_LOGS): stress_<tag>_<밤>.txt 및 .csv(조건 × 안: 수준과 현행 대비 차이 ± 표준오차)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import argparse, time, zlib
from multiprocessing import Pool
import numpy as np, pandas as pd
import sim, sim_v1, eval_v6, opt_v6 as o
import joint_validate as jv

G = {}
COLS = ['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'stranded', 'passed_by_full', 'J_user', 'bus_hours', 'runs']


def _init(nt, k, names):
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f"scen_v6_base_{nt}")
    sig, sig_b = eval_v6.dep_sigma(nt)
    X = sim_v1.prepare_xfer(net, f"{o.D}/xfer_{nt}.csv", base, noise_k=k, dep_sd=sig_b, route_rng=True, dwell=(0.0, 0.0, 0.0),
                            win_scen=base, walk_max=15.0)
    scen = {nm: (base if nm == 'base' else eval_v6.load(f"scen_v6_{nm}_{nt}")) for nm in names}
    G.update(net=net, base=base, X=X, scen=scen, sig=sig, sig_b=sig_b, k=k)


def cancel(sc, seed, p):
    if p <= 0:
        return sc
    out = {}
    for rt, runs in sc.items():
        keep = []
        for s0, t0 in runs:
            u = np.random.default_rng([seed, zlib.crc32(rt.encode()), int(round(float(t0) * 100)) + 100000, 7]).random()
            if u >= p:
                keep.append((s0, t0))
        out[rt] = keep
    return out


def _one(a):
    name, sd, scale, p = a
    sc0 = G['scen'][name]
    dm = eval_v6.dep_map(sc0, G['base'], G['sig'], G['sig_b'])
    sc = cancel(sc0, sd, p)
    P, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=None, route_rng=True, dep_sd=G['sig'],
                           dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'], demand_scale=scale)
    kk = sim_v1.kpi(P, B)
    ok = ~P['stranded']
    first = P.loc[ok & ~P['xfer'], 'wait'].to_numpy(); xw = P.loc[ok & P['xfer'], 'wait'].to_numpy()
    n_st = int(P['stranded'].sum()); n_xst = int((P['stranded'] & P['xfer']).sum())
    J = (first.sum() + 20.0 * (first > 20).sum() + 60.0 * (n_st - n_xst) + jv.cx(xw).sum() + jv.cx(np.full(n_xst, jv.X_CAP)).sum()
         + jv.W_ONB * kk['hold_pax_min'])
    kk.update({'J_user': float(J), 'name': name, 'seed': sd, 'scale': scale, 'p': p})
    return kk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nt')
    ap.add_argument('--plans', default='base,tt,goal,add40')
    ap.add_argument('--nights', type=int, default=200)
    ap.add_argument('--workers', type=int, default=5)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--scales', default='0.8,1.0,1.2')
    ap.add_argument('--cancel', default='0,0.03')
    ap.add_argument('--tag', default='stress')
    a = ap.parse_args()
    nt = {'he': '휴일전날', 'wd': '평일'}.get(a.nt, a.nt)
    names = [x for x in a.plans.split(',') if x]
    assert names[0] == 'base'
    names = [nm for nm in names if nm == 'base' or os.path.exists(os.path.join(o.D, f'scen_v6_{nm}_{nt}.json'))]
    scales = [float(x) for x in a.scales.split(',')]
    ps = [float(x) for x in a.cancel.split(',')]
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    stem = os.path.join(L, f'stress_{a.tag}_{nt}')
    t0 = time.time()
    jobs = [(nm, sd, s, p) for s in scales for p in ps for nm in names for sd in range(6000, 6000 + a.nights)]
    rows = []
    with Pool(a.workers, initializer=_init, initargs=(nt, a.k, names)) as pool:
        for r in pool.imap_unordered(_one, jobs, chunksize=2):
            rows.append(r)
    df = pd.DataFrame(rows)
    lines = [f'=== 스트레스 시험, {nt}, 안 {names}, {a.nights}밤(6000번대) · k {a.k}, {time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}s']
    out = []
    for s in scales:
        for p in ps:
            d = df[(df.scale == s) & (df.p == p)].set_index(['name', 'seed'])[COLS]
            b = d.loc['base']
            lines.append(f'-- 수요 ×{s:g}, 결행 {p:.0%}: 현행 처음 대기 {b["mean_wait"].mean():.3f}분, 20분 넘음 {b["p_wait_gt20"].mean():.2%}, '
                         f'승차 실패 {b["stranded"].mean():.1f}명, 만차 통과 {b["passed_by_full"].mean():.1f}명, 운행 {b["runs"].mean():.1f}회')
            for nm in names:
                x = d.loc[nm]
                row = {'scale': s, 'cancel': p, 'scen': nm, **{c: round(float(x[c].mean()), 4) for c in COLS}}
                if nm != 'base':
                    dd = x - b
                    row.update({f'd_{c}': round(float(dd[c].mean()), 4) for c in COLS})
                    row.update({f'se_{c}': round(float(dd[c].std() / np.sqrt(len(dd))), 4) for c in ('mean_wait', 'J_user', 'stranded')})
                    lines.append(f'   {nm}: 처음 대기 {row["d_mean_wait"]:+.3f} ± {row["se_mean_wait"]:.3f}분, 20분 넘음 {row["d_p_wait_gt20"] * 100:+.2f}%p, '
                                 f'승차 실패 {row["d_stranded"]:+.1f} ± {row["se_stranded"]:.1f}, 만차 통과 {row["d_passed_by_full"]:+.1f}, '
                                 f'J {row["d_J_user"]:+,.0f} ± {row["se_J_user"]:,.0f}')
                out.append(row)
    pd.DataFrame(out).to_csv(stem + '.csv', index=False, encoding='utf-8-sig')
    open(stem + '.txt', 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines), flush=True)


if __name__ == '__main__':
    main()
