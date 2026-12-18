"""v6 시나리오를 카드 OD(8~10월, 추정 OD와 같은 기간)로 다시 평가(eval_v6과 같은 평가기 설정): 내릴 곳 분포가 바뀌어도 결론이 같은지
승차율(정류소 및 시간대)은 그대로 TOPIS, 내릴 곳만 카드 OD 줄(추정 OD 쪽으로 3명분 당겨 섞음).
사용: python scripts/opt2/eval_odcard_v6.py <평일|휴일전날>"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import numpy as np, pandas as pd
import sim, eval_v6
ntype = sys.argv[1]
SG, SB = eval_v6.dep_sigma(ntype)
BASE = eval_v6.load(f"scen_v6_base_{ntype}")
KW = dict(route_rng=True, dwell=(0.0, 0.0, 0.0), win_scen=BASE)
C = ('mean_wait', 'sd_wait', 'p_wait_gt20', 'p_wait_gt30', 'p95_wait', 'passed_by_full', 'stranded', 'crowd_pax_hours', 'buses_over_cap')
rows = []
nets = {'ipf': sim.Net(ntype, speed=True), 'card': sim.Net(ntype, speed=True, od='card_aug_oct')}
for k in (0.25, 0.5):
    T = {}
    for odn, net in nets.items():
        for nm in ('base', 'tt', 'fixed', 'add40', 'add80', 'goal'):
            try:
                scen = eval_v6.load(f"scen_v6_{nm}_{ntype}")
            except FileNotFoundError:
                continue
            ks = [sim.kpi(*sim.simulate(net, scen, seed=sd, noise_k=k, dep_sd=SG, dep_sd_by_route=eval_v6.dep_map(scen, BASE, SG, SB), **KW)) for sd in range(1000, 1010)]
            T[(odn, nm)] = pd.DataFrame(ks)
            m = T[(odn, nm)].mean(numeric_only=True)
            rows.append({'k': k, 'od': odn, 'scenario': nm, **{c: round(float(m[c]), 4) for c in C}})
            print(rows[-1], flush=True)
    # 현행 대비 차이(같은 OD 안에서): OD에 따라 개선 폭이 달라지는지
    for odn in nets:
        for nm in ('tt', 'fixed', 'add40', 'add80', 'goal'):
            if (odn, nm) not in T:
                continue
            d = T[(odn, nm)] - T[(odn, 'base')]
            print('k', k, odn, nm, 'Δ평균', round(d['mean_wait'].mean(), 3), '±', round(d['mean_wait'].std() / np.sqrt(len(d)), 3),
                  'Δ20분초과', round(d['p_wait_gt20'].mean() * 100, 2), '%p', 'Δ지나침', round(d['passed_by_full'].mean(), 1), flush=True)
pd.DataFrame(rows).to_csv(f"{opt2cfg.LOGS}/eval_odcard_v6_{ntype}.csv", index=False, encoding='utf-8-sig')
