"""안 여러 개를 정밀 평가기(sim.py, eval_v6과 같은 설정)로 공통 난수 대응 비교
사용: python scripts/opt2/eval_tag.py <he|wd> <결과 이름> <안1> <안2> ... [--ns 40] [--k 0.25]
  안 = data/scen_<안>_<밤>.json 의 <안> (예: v6_base v6_tt v6w_tt v6pm_tt). 첫 안이 비교 기준.
결과: <OPT2_LOGS>/eval_<결과 이름>_<밤>.csv(안별 평균), _diff_(기준 대비 차이 및 표준오차), _routes_(노선별 평균 대기 차이)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import time
import numpy as np, pandas as pd
import sim, eval_v6 as ev

args = [a for a in sys.argv[1:]]
ns, k = 40, 0.25
if '--ns' in args:
    i = args.index('--ns'); ns = int(args[i + 1]); del args[i:i + 2]
if '--k' in args:
    i = args.index('--k'); k = float(args[i + 1]); del args[i:i + 2]
nt = {'he': '휴일전날', 'wd': '평일'}.get(args[0], args[0])
tag = args[1]
NAMES = args[2:]
sig, sig_b = ev.dep_sigma(nt)
net = sim.Net(nt, speed=True)
seeds = list(range(1000, 1000 + ns))
base = ev.load(f"scen_v6_base_{nt}")
t0 = time.time(); tot, per = {}, {}
for nm in NAMES:
    sc = ev.load(f"scen_{nm}_{nt}")
    dm = ev.dep_map(sc, base, sig, sig_b)
    T, Pr = ev.run(net, sc, seeds, k, sig, base, dm, 30.0)
    tot[nm], per[nm] = T, Pr
    print(f"{nm}: 평균 대기 {T['mean_wait'].mean():.3f}분, 표준편차 {T['sd_wait'].mean():.3f}, 20분 넘음 {T['p_wait_gt20'].mean() * 100:.2f}%"
          f", 운행 {T['bus_hours'].mean():.1f}시간 ({time.time() - t0:.0f}s)", flush=True)
M = pd.DataFrame({nm: tot[nm].mean(numeric_only=True) for nm in tot}).loc[ev.COLS]
M.to_csv(f"{opt2cfg.LOGS}/eval_{tag}_{nt}.csv", encoding='utf-8-sig')
C = ['mean_wait', 'sd_wait', 'p_wait_gt20', 'p95_wait', 'passed_by_full', 'stranded', 'crowd_pax_hours', 'bus_hours']
b0 = NAMES[0]
rows = []
for nm in NAMES[1:]:
    d = tot[nm][C] - tot[b0][C]
    rows.append({'scenario': nm, 'vs': b0, **{f'd_{c}': round(d[c].mean(), 4) for c in C},
                 **{f'se_{c}': round(d[c].std() / np.sqrt(ns), 4) for c in ('mean_wait', 'sd_wait', 'p_wait_gt20', 'crowd_pax_hours')}})
D_ = pd.DataFrame(rows)
D_.to_csv(f"{opt2cfg.LOGS}/eval_{tag}_diff_{nt}.csv", index=False, encoding='utf-8-sig')
b = per[b0].set_index(['route', 'seed'])
rr = []
for nm in NAMES[1:]:
    d = (per[nm].set_index(['route', 'seed'])[['mean_wait', 'p_wait_gt20']] - b[['mean_wait', 'p_wait_gt20']]).groupby('route')
    m = d.mean(); se = d.std() / np.sqrt(ns)
    for rt in m.index:
        rr.append({'scenario': nm, 'route': rt, 'd_mean_wait': round(m.loc[rt, 'mean_wait'], 3), 'se': round(se.loc[rt, 'mean_wait'], 3),
                   'd_p20': round(m.loc[rt, 'p_wait_gt20'], 4), 'worse': bool(m.loc[rt, 'mean_wait'] > max(2 * se.loc[rt, 'mean_wait'], 0.05))})
pd.DataFrame(rr).to_csv(f"{opt2cfg.LOGS}/eval_{tag}_routes_{nt}.csv", index=False, encoding='utf-8-sig')
pd.set_option('display.width', 250)
print(D_.to_string(index=False))
print('done', round(time.time() - t0), 's')
