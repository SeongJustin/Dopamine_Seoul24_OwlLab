"""갈아타기 및 기다리기 규칙 비교: v6 시나리오, eval_v6과 같은 평가기 설정(창 고정, 출발 시각 변동 σ는 dep_jitter_v4.json, 현행은 잔여 변동분)
평가기: Net(speed=True) 구간 시간 보정, 노선별 공통 난수(route_rng; 구간 변동은 버스 및 구간마다 미리 뽑음 → 규칙끼리 같은 변동),
정차 0, 구간 변동 k = 0.25(모든 규칙)와 0.5(주요 규칙), 난수 3000~. 현행안, 시간표만, +40시간 및 목표 우선안.
규칙별로 '없음' 대비 차이와 표준오차(공통 난수 대응)를 냄.
사용: python scripts/opt2/eval_xfer_v6.py <평일|휴일전날> [난수 벌 수=8]"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import time
import numpy as np, pandas as pd
import sim, sim_v1, eval_v6
D = opt2cfg.DATA
ntype = sys.argv[1]; ns = int(sys.argv[2]) if len(sys.argv) > 2 else 8
net = sim.Net(ntype, speed=True)
SG, SB = eval_v6.dep_sigma(ntype)
base = eval_v6.load(f"scen_v6_base_{ntype}")
KW = dict(route_rng=True, dwell=(0.0, 0.0, 0.0), win_scen=base)
xf = pd.read_csv(f"{D}/xfer_{ntype}.csv", dtype={'sb': str})
R = sim.R
top = xf.groupby('sb')['flow'].sum().sort_values(ascending=False).head(12).index.tolist()
hub = {(rt, k) for rt, info in R.items() for k, s in enumerate(info['stops']) if s['id'] in top}
nmap = {s['id']: s['nm'] for info in R.values() for s in info['stops']}
print('거점(펄스) 정류소', [nmap[s] for s in top], '노선, 정류소 칸', len(hub), flush=True)
POLS = {'없음': None,
        '무조건 연결 3분': {'w': 3.0, 'min_flow': 1.0, 'mode': 'conn'},
        '이득 따져 연결 5분': {'w': 5.0, 'min_flow': 0.0, 'mode': 'cb', 'down': 3.0},
        '거점 펄스 5분': {'w': 5.0, 'min_flow': 0.0, 'mode': 'pulse'},
        '막차만 무조건 10분': {'w': 10.0, 'min_flow': 0.0, 'mode': 'conn', 'last_gap': 60.0},
        '거점 막차만 무조건 10분': {'w': 10.0, 'min_flow': 0.0, 'mode': 'conn', 'last_gap': 60.0, 'hub_only': True},
        '막차만 이득 따져 10분': {'w': 10.0, 'min_flow': 0.0, 'mode': 'cb', 'down': 3.0, 'last_gap': 60.0}}
MAIN = ['없음', '무조건 연결 3분', '이득 따져 연결 5분', '거점 펄스 5분']
COLS = ['mean_wait', 'sd_wait', 'p_wait_gt20', 'n_xfer', 'xfer_mean_wait', 'xfer_p_gt10', 'xfer_p_gt20', 'all_mean_wait',
        'passed_by_full', 'stranded', 'xfer_stranded', 'hold_bus_min', 'hold_pax_min']
t0 = time.time()
for k in (0.25, 0.5):
    X = sim_v1.prepare_xfer(net, f"{D}/xfer_{ntype}.csv", base, noise_k=k, dep_sd=SB, **KW)
    print(f'k={k} prepare', round(time.time() - t0, 1), 's', '하룻밤 갈아타기 기대', round(sum(X['inflow'].values())), flush=True)
    rows, diffs = [], []
    for nmx in ('base', 'tt', 'add40', 'goal'):
        scen = eval_v6.load(f"scen_v6_{nmx}_{ntype}")
        per = {}
        for pn, pol in POLS.items():
            if k == 0.5 and pn not in MAIN:
                continue
            ks = []
            t1 = time.time()
            for sd in range(3000, 3000 + ns):
                hs = hub if pol and (pol['mode'] == 'pulse' or pol.get('hub_only')) else None
                P, B = sim_v1.simulate(net, scen, seed=sd, noise_k=k, xfer=X, hold=pol, hub_stops=hs, dep_sd=SG, dep_sd_by_route=eval_v6.dep_map(scen, base, SG, SB), **KW)
                ks.append(sim_v1.kpi(P, B))
            T = pd.DataFrame(ks); per[pn] = T
            m = T.mean(numeric_only=True)
            rows.append({'k': k, 'scenario': nmx, 'policy': pn, **{c: round(float(m[c]), 4) for c in COLS}})
            print(rows[-1], f'({time.time() - t1:.0f}s)', flush=True)
            if pn != '없음':
                d = T[['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_p_gt20', 'stranded', 'xfer_stranded']] - per['없음'][['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_p_gt20', 'stranded', 'xfer_stranded']]
                diffs.append({'k': k, 'scenario': nmx, 'policy': pn,
                              **{f'd_{c}': round(float(d[c].mean()), 4) for c in d.columns},
                              **{f'se_{c}': round(float(d[c].std() / np.sqrt(ns)), 4) for c in ('mean_wait', 'xfer_mean_wait', 'xfer_stranded')}})
    pd.DataFrame(rows).to_csv(f"{opt2cfg.LOGS}/eval_xfer_v6_{ntype}_k{k:g}.csv", index=False, encoding='utf-8-sig')
    pd.DataFrame(diffs).to_csv(f"{opt2cfg.LOGS}/eval_xfer_v6_diff_{ntype}_k{k:g}.csv", index=False, encoding='utf-8-sig')
    print(pd.DataFrame(diffs).to_string(index=False), flush=True)
print('done', round(time.time() - t0), 's')
