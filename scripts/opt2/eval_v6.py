"""v6 시나리오 평가: 현행과 시간표 안들(data/scen_v6_<안>_<밤>.json, 안 = tt, fixed, add20~add160, goal, goal_nopre, goal_lead10 및 goal_ext 중 있는 것)을
공통 난수로 평가기(sim.simulate)에서 견줌
 - Net(speed=True), 노선별 공통 난수(구간 변동도 버스 및 구간마다 미리 뽑음 → 안끼리 같은 변동), 정차 0
 - 승객 도착 창을 현행 시간표로 고정(win_scen = 현행) → 시간표를 바꿔도 승객은 현행 시각대로 나옴. 승차 실패한 승객(stranded)을 표에 넣음.
 - 출발 변동 σ = 두 밤 대응 차이로 재측정한 1.1분(data/dep_jitter_v4.json). 현행은 여러 밤 중앙값이라 이미 변동 일부를 품고 있어
   잔여 변동분 σ × √(1 − 1/m)만 줌(m = 현행을 만든 밤 수; 한 밤이면 0). σ를 인자로 바꿔 민감도를 볼 수 있음(예 2.4분).
 - 변동 방식: std = 시간표가 현행과 같은 노선은 잔여 변동분, 바뀐 노선만 σ(보수적, 기본),
   eq = 현행을 포함해 모든 안 및 모든 노선에 같은 변동(비대칭 없앤 대조: 보호 선택에 씀).
 - 구간 변동 k = 0.25와 0.5(결과를 범위로). 첫차 전 도착 폭 lead를 바꿔 민감도를 볼 수 있음.
 - 현행보다 나빠지는 노선: 노선별 공통 난수 대응 차이가 max(한도, 2 × 표준오차)를 넘으면(평균 대기 0.1분, 20분 초과 0.5%p, 승차 실패한 승객 1명,
   꽉 찬 차 지나침 2명). 기본 난수 40벌.
결과: <OPT2_LOGS>/eval_v6_<밤>_k<k>.csv(안별 평균), eval_v6_diff_<밤>_k<k>.csv, eval_v6_routes_<밤>_k<k>.csv 및 eval_v6_worse_<밤>.json
  (σ, lead, 첫 난수, eq를 기본과 다르게 주면 이름 끝에 _dep, _lead, _s 및 _eq, env OPT2_ODSFX가 있으면 그 꼬리표도 붙음)
사용: python scripts/opt2/eval_v6.py <평일|휴일전날|he|wd> [난수 벌 수=40] [σ(분, '-' = 다시 잰 값)] [k 목록=0.25,0.5] [lead=30] [첫 난수=1000] [std|eq]
     노선 보호 선택에는 첫 난수 3000, eq 방식(기본 평가의 1000, std와 겹치지 않게)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time
import numpy as np, pandas as pd
import sim, opt_v6 as opt_v4

D = opt2cfg.DATA
NAMES = ['base', 'tt', 'fixed', 'add20', 'add40', 'add80', 'add120', 'add160', 'goal', 'goal_nopre', 'goal_lead10', 'goal_ext']
COLS = ['mean_wait', 'sd_wait', 'p_wait_gt20', 'p_wait_gt30', 'p95_wait', 'passed_by_full', 'stranded', 'crowd_pax_hours', 'bus_hours', 'runs']


def load(nm):
    s = json.load(open(f"{D}/{nm}.json", encoding='utf-8'))
    return {k: [tuple(x) for x in v] for k, v in s.items()}


def dep_sigma(ntype, sigma=None):
    sg = sigma if sigma is not None else json.load(open(f"{D}/dep_jitter_v4.json", encoding='utf-8'))['sigma_one_night']
    m = len(opt_v4.NIGHTS[ntype])
    return float(sg), float(sg * (1.0 - 1.0 / m) ** 0.5)


def dep_map(scen, base, sig, sig_base):
    """노선별 출발 변동: 시간표가 현행과 똑같은 노선은 현행의 잔여 변동분(sig_base), 바뀐 노선은 sig: 바뀌지 않은 노선이 변동 차이만으로
    나빠 보이지 않게(공정한 비교를 노선 단위로)"""
    out = {}
    for rt, runs in scen.items():
        b = base.get(rt)
        same = b is not None and sorted((int(x[0]), round(float(x[1]), 3)) for x in runs) == sorted((int(x[0]), round(float(x[1]), 3)) for x in b)
        out[rt] = sig_base if same else sig
    return out


def run(net, scen, seeds, k, dep, win, dep_by_route=None, lead=30.0):
    tot, per = [], []
    for sd in seeds:
        P, B = sim.simulate(net, scen, seed=sd, noise_k=k, route_rng=True, dep_sd=dep, dwell=(0.0, 0.0, 0.0), win_scen=win,
                            dep_sd_by_route=dep_by_route, lead=lead)
        tot.append(sim.kpi(P, B))
        for rt in scen:
            pr = P[P['route'] == rt]
            kk = sim.kpi(pr, B[B['route'] == rt])
            per.append({'route': rt, 'seed': sd, 'mean_wait': kk['mean_wait'], 'p_wait_gt20': kk['p_wait_gt20'],
                        'passed_by_full': kk['passed_by_full'], 'stranded': kk['stranded']})
    return pd.DataFrame(tot), pd.DataFrame(per)


if __name__ == '__main__':
    ntype = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])     # he, wd 줄임말도 받음(한글 없이 부를 때)
    ns = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    sig_in = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] != '-' else None
    ks = [float(x) for x in sys.argv[4].split(',')] if len(sys.argv) > 4 and sys.argv[4] != '-' else [0.25, 0.5]
    lead = float(sys.argv[5]) if len(sys.argv) > 5 else 30.0
    s0 = int(sys.argv[6]) if len(sys.argv) > 6 else 1000
    mode = sys.argv[7] if len(sys.argv) > 7 else 'std'
    assert mode in ('std', 'eq')
    sig, sig_base = dep_sigma(ntype, sig_in)
    sfx = ('' if sig_in is None else f'_dep{sig_in:g}') + ('' if lead == 30.0 else f'_lead{lead:g}') + ('' if s0 == 1000 else f'_s{s0}') + ('' if mode == 'std' else '_eq') + os.environ.get('OPT2_ODSFX', '')   # 수요 꼬리표(OPT2_ODSFX)도 붙임
    net = sim.Net(ntype, speed=True)
    seeds = list(range(s0, s0 + ns))
    base = load(f"scen_v6_base_{ntype}")
    t0 = time.time()
    if mode == 'eq':
        sig_base = sig                                                   # 변동 같게(현행도 안과 같은 σ)
    out = {'dep_sigma': sig, 'dep_sigma_base': round(sig_base, 3), 'nights': opt_v4.NIGHTS[ntype], 'mode': mode, 'seeds': [s0, s0 + ns - 1], 'lead': lead}
    print(ntype, '출발 변동: 안', sig, '분 / 현행(잔여 변동분)', round(sig_base, 2), '분, 현행을 만든 밤', opt_v4.NIGHTS[ntype], '| 첫차 전 도착 폭', lead, '분 | 난수', s0, '~', s0 + ns - 1, '| 변동 방식', mode, flush=True)
    for k in ks:
        tot, per = {}, {}
        for nm in NAMES:
            try:
                scen = load(f"scen_v6_{nm}_{ntype}")
            except FileNotFoundError:
                continue
            dm = dep_map(scen, base, sig, sig_base)
            if k == ks[0]:
                print(nm, '현행과 같은 시간표 노선(남은 변동):', sorted(rt for rt, v in dm.items() if v == sig_base and sig_base != sig), flush=True)
            T, Pr = run(net, scen, seeds, k, sig, base, dm, lead)
            tot[nm] = T; per[nm] = Pr
        M = pd.DataFrame({nm: tot[nm].mean(numeric_only=True) for nm in tot}).loc[COLS]
        print(f'\n=== {ntype} k = {k} (난수 {ns}벌, 출발 변동 {sig}/{sig_base:.2f}분) ({time.time() - t0:.0f}s)')
        print(M.round(3).to_string())
        M.to_csv(f"{opt2cfg.LOGS}/eval_v6_{ntype}_k{k:g}{sfx}.csv", encoding='utf-8-sig')
        rows = []
        for nm in tot:
            if nm == 'base':
                continue
            d = tot[nm][['mean_wait', 'p_wait_gt20', 'passed_by_full', 'stranded']] - tot['base'][['mean_wait', 'p_wait_gt20', 'passed_by_full', 'stranded']]
            rows.append({'scenario': nm, 'd_mean': round(d['mean_wait'].mean(), 3), 'se_mean': round(d['mean_wait'].std() / np.sqrt(ns), 3),
                         'd_p20': round(d['p_wait_gt20'].mean(), 4), 'se_p20': round(d['p_wait_gt20'].std() / np.sqrt(ns), 4),
                         'd_passed': round(d['passed_by_full'].mean(), 1), 'se_passed': round(d['passed_by_full'].std() / np.sqrt(ns), 1),
                         'd_stranded': round(d['stranded'].mean(), 1),
                         'se_stranded': round(d['stranded'].std() / np.sqrt(ns), 1)})
        D_ = pd.DataFrame(rows); print(D_.to_string(index=False))
        D_.to_csv(f"{opt2cfg.LOGS}/eval_v6_diff_{ntype}_k{k:g}{sfx}.csv", index=False, encoding='utf-8-sig')
        b = per['base'].set_index(['route', 'seed'])
        worse = []
        for nm in per:
            if nm == 'base':
                continue
            x = per[nm].set_index(['route', 'seed'])
            cm = ['mean_wait', 'p_wait_gt20', 'stranded', 'passed_by_full']
            dd = (x[cm] - b[cm]).groupby(level=0)
            m = dd.mean(); se = dd.std() / np.sqrt(ns)
            for rt in m.index:
                why = []
                if m.loc[rt, 'mean_wait'] > max(0.1, 2 * se.loc[rt, 'mean_wait']):
                    why.append('대기')
                if m.loc[rt, 'p_wait_gt20'] > max(0.005, 2 * se.loc[rt, 'p_wait_gt20']):
                    why.append('20분초과')
                if m.loc[rt, 'stranded'] > max(1.0, 2 * se.loc[rt, 'stranded']):
                    why.append('승차실패')
                if m.loc[rt, 'passed_by_full'] > max(2.0, 2 * se.loc[rt, 'passed_by_full']):
                    why.append('지나침')
                if why:
                    worse.append((nm, rt, round(m.loc[rt, 'mean_wait'], 2), round(se.loc[rt, 'mean_wait'], 2), round(m.loc[rt, 'p_wait_gt20'] * 100, 1),
                                  round(m.loc[rt, 'stranded'], 1), round(m.loc[rt, 'passed_by_full'], 1), round(se.loc[rt, 'passed_by_full'], 1), ', '.join(why)))
        print('현행보다 나빠지는 노선(안, 노선, 평균 대기 차이, 표준오차, 20분 초과 차이 %p, 승차 실패 차이, 지나침 차이, 그 표준오차, 까닭):', worse)
        out[str(k)] = {'worse': worse}
        R_ = pd.concat({nm: per[nm].groupby('route')[['mean_wait', 'p_wait_gt20', 'passed_by_full', 'stranded']].mean() for nm in per})
        R_.to_csv(f"{opt2cfg.LOGS}/eval_v6_routes_{ntype}_k{k:g}{sfx}.csv", encoding='utf-8-sig')
    json.dump(out, open(f"{opt2cfg.LOGS}/eval_v6_worse_{ntype}{sfx}.json", 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('done', round(time.time() - t0), 's')
