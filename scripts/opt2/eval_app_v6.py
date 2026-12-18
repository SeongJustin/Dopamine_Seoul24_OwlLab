"""앱 안내 비율에 따른 대기: v6 시나리오, eval_v6과 같은 평가기 설정(창 고정, 출발 시각 변동 σ는 dep_jitter_v4.json, 현행은 잔여 변동분)
평가기: Net(speed=True), 노선별 공통 난수, 정차 0, k = 0.25와 0.5, 난수 10벌(2000~2009). 현행, 시간표만, +40시간 및 목표 우선안.
앱 승객 두 가지:
  plan = 시간표(계획) 도착 2~4분 전에 나옴: 차가 변동으로 일찍 오면 놓칠 수 있음(보수적, 시간표만 아는 경우)
  live = 실시간 도착 정보를 보고 실제 도착 2~4분 전에 나옴(예측 오차 정규 1.5분): 같은 seed로 앱 없이 먼저 돌린 통과 표를 씀
         (정차 0이라 버스 움직임은 승객과 무관 → 두 번 돌려도 버스는 같음)
사용: python scripts/opt2/eval_app_v6.py <평일|휴일전날>"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import pandas as pd
import sim, eval_v6
ntype = sys.argv[1]
net = sim.Net(ntype, speed=True)
SG, SB = eval_v6.dep_sigma(ntype)
BASE = eval_v6.load(f"scen_v6_base_{ntype}")
KW = dict(route_rng=True, dwell=(0.0, 0.0, 0.0), win_scen=BASE)
C = ('mean_wait', 'sd_wait', 'p_wait_gt20', 'p_wait_gt30', 'p95_wait', 'passed_by_full')
rows = []
for k in (0.25, 0.5):
    for nm in ('base', 'tt', 'add40', 'goal'):
        scen = eval_v6.load(f"scen_v6_{nm}_{ntype}")
        dsd = SG
        dm = eval_v6.dep_map(scen, BASE, SG, SB)
        acc = {}
        for sd in range(2000, 2010):
            P, B, PS = sim.simulate(net, scen, seed=sd, noise_k=k, record_pass=True, dep_sd=dsd, dep_sd_by_route=dm, **KW)
            acc.setdefault(('none', 0.0), []).append(sim.kpi(P, B))
            for share in (0.3, 0.6):
                P, B = sim.simulate(net, scen, seed=sd, noise_k=k, app_share=share, dep_sd=dsd, dep_sd_by_route=dm, **KW)
                acc.setdefault(('plan', share), []).append(sim.kpi(P, B))
                P, B = sim.simulate(net, scen, seed=sd, noise_k=k, app_share=share, app_live=PS, dep_sd=dsd, dep_sd_by_route=dm, **KW)
                acc.setdefault(('live', share), []).append(sim.kpi(P, B))
        for (mode, share), ks in acc.items():
            m = pd.DataFrame(ks).mean(numeric_only=True)
            rows.append({'k': k, 'scenario': nm, 'mode': mode, 'app_share': share, **{c: round(float(m[c]), 4) for c in C}})
            print(rows[-1], flush=True)
pd.DataFrame(rows).to_csv(f"{opt2cfg.LOGS}/eval_app_v6_{ntype}.csv", index=False, encoding='utf-8-sig')
