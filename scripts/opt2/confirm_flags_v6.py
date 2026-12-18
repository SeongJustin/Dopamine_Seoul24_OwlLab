"""최종 평가에서 '나빠지는 노선'으로 표시된 (안, 노선)을 노선 하나만 난수 200벌(새 난수 20000~20199)로 다시 확인
노선별 난수라 노선 하나만 돌려도 전체 평가와 같은 값. 같은 시간표를 쓰는 (안, 노선)은 한 번만 셈.
변동 std(현행은 잔여 변동분) 및 eq(모두 같게) 둘 다, k = 0.25 및 0.5, 첫차 전 도착 폭은 표시가 나온 평가와 같게.
사용: python scripts/opt2/confirm_flags_v6.py <평일|휴일전날> [난수 벌 수=200]
결과: <OPT2_LOGS>/confirm_flags_v6_<밤유형>.csv: 평균 대기, 20분 초과, 승차 실패 및 만차 통과 차이 ± 표준오차와 '200벌에서도 걸림' 여부
첫 묶음(20000~)에서 걸리면 둘째 묶음(30000~)으로 한 번 더 보고, 두 묶음 모두 걸릴 때만 '남음'.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time, hashlib
import numpy as np, pandas as pd
import sim, eval_v6 as ev

nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
NS = int(sys.argv[2]) if len(sys.argv) > 2 else 200
L = opt2cfg.LOGS
sig, sig_base = ev.dep_sigma(nt)
base = ev.load(f"scen_v6_base_{nt}")
net = sim.Net(nt, speed=True)
jobs = {}
for sfx, lead in (('', 30.0), ('_lead10', 10.0), ('_eq', 30.0)):
    fn = f"{L}/eval_v6_worse_{nt}{sfx}.json"
    if not os.path.exists(fn):
        continue
    w = json.load(open(fn, encoding='utf-8'))
    for k in ('0.25', '0.5'):
        for x in w.get(k, {}).get('worse', []):
            nm, rt = x[0], x[1]
            runs = ev.load(f"scen_v6_{nm}_{nt}")[rt]
            key = (rt, hashlib.md5(json.dumps(runs).encode()).hexdigest()[:8], lead)
            jobs.setdefault(key, {'rt': rt, 'runs': runs, 'lead': lead, 'from': set()})['from'].add(f"{nm}{sfx}@k{k}")
print(nt, '다시 볼 (노선, 시간표, 폭):', len(jobs), flush=True)
t0 = time.time()
rows = []
seeds = range(20000, 20000 + NS)
for (rt, hsh, lead), j in sorted(jobs.items()):
    B = {rt: base[rt]}; A = {rt: j['runs']}
    same = sorted(map(tuple, A[rt])) == sorted(map(tuple, B[rt]))
    for mode in ('std', 'eq'):
        sb = sig if mode == 'eq' else sig_base
        for k in (0.25, 0.5):
            def one_set(seed_list):
                d = []
                for sd in seed_list:
                    r = []
                    for sc, s_rt in ((B, sb), (A, sb if same else sig)):
                        P, Bb = sim.simulate(net, sc, seed=sd, noise_k=k, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0), win_scen=B,
                                             dep_sd_by_route={rt: s_rt}, lead=lead)
                        kk = sim.kpi(P, Bb)
                        r.append([kk['mean_wait'], kk['p_wait_gt20'], kk['stranded'], kk['passed_by_full']])
                    d.append(np.array(r[1]) - np.array(r[0]))
                d = np.array(d); m = d.mean(0); se = d.std(0, ddof=1) / np.sqrt(len(d))
                fl = (m[0] > max(0.1, 2 * se[0])) or (m[1] > max(0.005, 2 * se[1])) or (m[2] > max(1.0, 2 * se[2])) or (m[3] > max(2.0, 2 * se[3]))
                return m, se, bool(fl)
            m, se, flag = one_set(seeds)
            flag2, m2 = None, None
            if flag:                                   # 둘째 새 난수 묶음(30000~)에서도 걸릴 때만 남김
                m2, se2, flag2 = one_set(range(30000, 30000 + NS))
            rows.append({'route': rt, 'timetable': hsh, 'n': len(j['runs']), 'lead': lead, 'mode': mode, 'k': k, 'from': ' '.join(sorted(j['from'])),
                         'd_mean': round(m[0], 3), 'se_mean': round(se[0], 3), 'd_p20_pp': round(m[1] * 100, 2), 'se_p20_pp': round(se[1] * 100, 2),
                         'd_stranded': round(m[2], 2), 'se_stranded': round(se[2], 2), 'd_passed': round(m[3], 2), 'se_passed': round(se[3], 2),
                         'flag_set1': flag, 'flag_set2': flag2,
                         'd_mean_2': (round(m2[0], 3) if m2 is not None else None), 'd_p20_pp_2': (round(m2[1] * 100, 2) if m2 is not None else None),
                         'd_stranded_2': (round(m2[2], 2) if m2 is not None else None), 'd_passed_2': (round(m2[3], 2) if m2 is not None else None),
                         'still_flag': bool(flag and flag2)})
            print(rows[-1], f'({time.time() - t0:.0f}s)', flush=True)
df = pd.DataFrame(rows)
df.to_csv(f"{L}/confirm_flags_v6_{nt}.csv", index=False, encoding='utf-8-sig')
if len(df):
    g = df.groupby(['route', 'timetable', 'lead']).still_flag.any()
    print(f'{NS}벌에서도 걸리는 (노선, 시간표, 폭):', [k for k, v in g.items() if v], '/ 모두', len(g))
print('done', round(time.time() - t0), 's')
