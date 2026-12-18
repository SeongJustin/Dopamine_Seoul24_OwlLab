"""밀집 정류소(01~03시 승차 상위 50칸) 출발 승객의 지표: v6 시나리오, eval_v6과 같은 평가기 설정(창 고정, 출발 시각 변동 σ는 dep_jitter_v4.json, 현행은 잔여 변동분). 안: 현행, 시간표만, +40시간, +80시간 및 목표 우선안(base, tt, add40, add80, goal)
사용: python scripts/opt2/eval_dense_v6.py <평일|휴일전날>"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import numpy as np, pandas as pd
import sim, eval_v6
ntype = sys.argv[1]
net = sim.Net(ntype, speed=True)
SG, SB = eval_v6.dep_sigma(ntype)
BASE = eval_v6.load(f"scen_v6_base_{ntype}")
rows = []
for rt, r in net.r.items():
    for i in range(r['N']):
        rows.append((rt, i, sim.R[rt]['stops'][i]['nm'], float(r['lam'][i, 2:5].sum())))
S = pd.DataFrame(rows, columns=['route', 'stop', 'nm', 'b13']).sort_values('b13', ascending=False)
dense = set(map(tuple, S.head(50)[['route', 'stop']].to_numpy()))
print('밀집 50칸 01~03시 승차 합', round(S.head(50)['b13'].sum()), '/ 전체', round(S['b13'].sum()), '예:', S.head(8)['nm'].tolist(), flush=True)
out = []
for k in (0.25, 0.5):
    for nm in ('base', 'tt', 'add40', 'add80', 'goal'):
        scen = eval_v6.load(f"scen_v6_{nm}_{ntype}")
        acc = {'dense': [], 'other': []}
        for sd in range(6000, 6010):
            P, B = sim.simulate(net, scen, seed=sd, noise_k=k, route_rng=True, dep_sd=SG, dep_sd_by_route=eval_v6.dep_map(scen, BASE, SG, SB), dwell=(0.0, 0.0, 0.0), win_scen=BASE)
            key = list(zip(P['route'], P['stop']))
            m = np.array([kk in dense for kk in key])
            for lab, mm in (('dense', m), ('other', ~m)):
                q = P[mm]; ok = ~q['stranded']; w = q.loc[ok, 'wait']
                acc[lab].append({'pax': len(q), 'mean': w.mean(), 'p20': (w > 20).mean(), 'p95': w.quantile(0.95), 'passed': int((q['passed'] > 0).sum()), 'stranded': int(q['stranded'].sum())})
        for lab in ('dense', 'other'):
            d = pd.DataFrame(acc[lab]).mean()
            out.append({'k': k, 'scenario': nm, 'group': lab, **{c: round(float(v), 4) for c, v in d.items()}})
            print(out[-1], flush=True)
pd.DataFrame(out).to_csv(f"{opt2cfg.LOGS}/eval_dense_v6_{ntype}.csv", index=False, encoding='utf-8-sig')
