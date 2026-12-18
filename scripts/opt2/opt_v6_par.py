"""opt_v6 예산 곡선을 노선별로 나눠 여러 CPU에서 동시에 + 탐색을 크게 늘려 '지금 해가 충분히 좋은가' 확인

opt_v6.py와 같은 목적식 및 같은 현행안. 다른 점:
 - 노선마다 따로(작업자 여러 개) 계산.
 - 탐색 수(iters)와 반복(reps: 난수 씨앗을 바꿔 같은 곡선을 여러 번)을 늘리고, n마다 실행 가능한 것 가운데 가장 좋은 것(계획 J)을 씀.
 - 결과를 v6p_curves_<밤유형>.json으로 따로 내고, 기존 v6_curves(8,000번 × 1회)와 노선 및 n별로 J를 견준 표(수렴 확인)를 냄.
   개선이 아주 작으면(예: 0.5% 미만) 지금 해가 거의 최선이라는 근거가 됨. 크면 v6p 곡선으로 시나리오를 다시 만듦.
사용: python opt_v6_par.py <평일|휴일전날> [탐색 수=40000] [작업자 수=CPU−1] [반복=4]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time
from multiprocessing import Pool
import numpy as np
import sim, opt_v6

D = opt_v6.D


def _work(args):
    ntype, rt, base_rt, iters, reps = args
    net = sim.Net(ntype, speed=True)
    rc = opt_v6.RouteCost(net.r[rt], rt, [tuple(x) for x in base_rt])
    n0 = rc.n0
    lo, hi = max(n0 - 3, 3), n0 + 12
    best = None
    for rep in range(reps):
        cv = opt_v6.curve(rc, lo, hi, iters, seed=1000 * (rep + 1))
        if best is None:
            best = cv
        else:
            for n in cv:                                   # 실행 가능한 안을 먼저, 그다음 J
                if (not opt_v6.feasible(cv[n]), cv[n]['J']) < (not opt_v6.feasible(best[n]), best[n]['J']):
                    best[n] = cv[n]
    mono = all(best[n + 1]['J'] <= best[n]['J'] + 1e-6 for n in range(lo, hi))
    infeas = [n for n in sorted(best) if not opt_v6.feasible(best[n])]
    return rt, best, (mono, infeas)


if __name__ == '__main__':
    ntype = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])     # he 및 wd 줄임말도 받음(한글 없이 부를 때)
    iters = int(sys.argv[2]) if len(sys.argv) > 2 else 40000
    workers = int(sys.argv[3]) if len(sys.argv) > 3 and int(sys.argv[3]) > 0 else max(1, (os.cpu_count() or 2) - 1)   # 0이면 CPU − 1
    reps = int(sys.argv[4]) if len(sys.argv) > 4 else 4
    base = {rt: [tuple(x) for x in v] for rt, v in json.load(open(f"{D}/scen_v6_base_{ntype}.json", encoding='utf-8')).items()}
    old = json.load(open(f"{D}/v6_curves_{ntype}.json", encoding='utf-8'))
    t0 = time.time()
    jobs = [(ntype, rt, base[rt], iters, reps) for rt in sorted(base)]
    curves = {}
    with Pool(workers) as pool:
        for rt, cv, (mono, infeas) in pool.imap_unordered(_work, jobs):
            curves[rt] = cv
            print(f"{rt} 끝 mono {mono} 실행 불가 n {infeas} ({time.time() - t0:.0f}s)", flush=True)
    json.dump({'base': old['base'], 'curves': {rt: {str(n): c for n, c in cv.items()} for rt, cv in curves.items()},
               'meta': {'iters': iters, 'reps': reps, 'workers': workers, 'from': 'opt_v6_par'}},
              open(f"{D}/v6p_curves_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
    # 수렴 확인 표: 노선 및 n별 (기존 J − 새 J) ÷ 기존 J
    rows, worst = [], 0.0
    for rt in sorted(curves):
        for n, c in sorted(curves[rt].items()):
            oc = old['curves'][rt].get(str(n))
            if oc is None:
                continue
            imp = (oc['J'] - c['J']) / max(oc['J'], 1e-9)
            rows.append((rt, n, round(oc['J']), round(c['J']), round(imp * 100, 3)))
            worst = max(worst, imp)
    imps = np.array([r[4] for r in rows])
    print('\n노선 및 n별 J 개선(%): 중앙값', round(float(np.median(imps)), 3), '/ 95% 지점', round(float(np.percentile(imps, 95)), 3),
          '/ 최대', round(float(imps.max()), 3), '/ 1% 넘게 나아진 칸', int((imps > 1).sum()), '/', len(imps))
    with open(f"{opt2cfg.LOGS}/converge_{ntype}.csv", 'w', encoding='utf-8-sig') as f:
        f.write('route,n,J_old,J_new,improve_pct\n')
        for r in rows:
            f.write(','.join(str(x) for x in r) + '\n')
    print('done', round(time.time() - t0), 's, workers', workers, 'iters', iters, 'reps', reps)
