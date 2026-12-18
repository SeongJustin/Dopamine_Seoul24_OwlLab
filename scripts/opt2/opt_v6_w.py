"""정원 기준을 실무 값으로 바꾼 예산 곡선: 가중치 민감도용

opt_v6.main(v6_curves)과 같은 계산(같은 탐색 수, 같은 난수 씨앗 및 같은 노선별 n 범위)에서 정원 기준만 바꿈:
  편한 정원 CAP 50 → 47명(서울 저상 시내버스 법정 정원, 입석 포함)
  꽉 참   CRUSH 70 → 67명(서울 시내버스 평일 혼잡 상위 구간 평균 탑승 67~69명)
  무게(정원 넘은 승객 및 분 1, 꽉 참 10)와 나머지 목적식은 그대로.
현행 기준값(base)도 바뀐 정원으로 다시 계산(계획 보호 조건이 같은 잣대로 비교되게).
결과: data/v6<태그>_curves_<밤>.json (기본 태그 w)
사용: python3 opt_v6_w.py <he|wd> [탐색 수=8000] [작업자 수=0 → CPU−2] [반복=1] [CAP=47] [CRUSH=67] [태그=w]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg  # 자료 및 기록 폴더 준비
import json, time
from multiprocessing import Pool
import sim, opt_v6

D = opt_v6.D


def _work(args):
    ntype, rt, base_rt, iters, reps, cap, crush = args
    opt_v6.CAP, opt_v6.CRUSH = cap, crush                 # 작업자(Windows는 새 프로세스)마다 바꿔 넣음
    net = sim.Net(ntype, speed=True)
    runs = [tuple(x) for x in base_rt]
    rc = opt_v6.RouteCost(net.r[rt], rt, runs)
    bd = opt_v6.detail_plus(rc, runs)
    bd.pop('runs', None)
    n0 = rc.n0
    lo, hi = max(n0 - 3, 3), n0 + 12
    best = None
    for rep in range(reps):
        cv = opt_v6.curve(rc, lo, hi, iters, seed=0 if rep == 0 else 1000 * rep)
        if best is None:
            best = cv
        else:
            for n in cv:
                if (not opt_v6.feasible(cv[n]), cv[n]['J']) < (not opt_v6.feasible(best[n]), best[n]['J']):
                    best[n] = cv[n]
    infeas = [n for n in sorted(best) if not opt_v6.feasible(best[n])]
    return rt, best, bd, infeas


if __name__ == '__main__':
    ntype = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    iters = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
    workers = int(sys.argv[3]) if len(sys.argv) > 3 and int(sys.argv[3]) > 0 else max(1, (os.cpu_count() or 3) - 2)
    reps = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    cap = float(sys.argv[5]) if len(sys.argv) > 5 else 47.0
    crush = float(sys.argv[6]) if len(sys.argv) > 6 else 67.0
    tag = sys.argv[7] if len(sys.argv) > 7 else 'w'
    base = json.load(open(f"{D}/scen_v6_base_{ntype}.json", encoding='utf-8'))
    old = json.load(open(f"{D}/v6_curves_{ntype}.json", encoding='utf-8'))
    print(f'=== {ntype} 정원 {cap:g}/{crush:g}명, 탐색 {iters} × {reps}, 작업자 {workers} → v6{tag}_curves ===', flush=True)
    t0 = time.time()
    jobs = [(ntype, rt, base[rt], iters, reps, cap, crush) for rt in sorted(base)]
    curves, base_d = {}, {}
    with Pool(workers) as pool:
        for rt, cv, bd, infeas in pool.imap_unordered(_work, jobs):
            curves[rt], base_d[rt] = cv, bd
            ob = old['base'][rt]
            print(f"{rt} 끝, 현행 J {ob['J']:.0f} → {bd['J']:.0f} (정원 넘은 승객, 분 {ob['crowd_pm']:.0f} → {bd['crowd_pm']:.0f})"
                  f", 실행 불가 n {infeas} ({time.time() - t0:.0f}s)", flush=True)
    json.dump({'base': {rt: {k: (float(v) if not isinstance(v, (list, str)) else v) for k, v in d.items()} for rt, d in base_d.items()},
               'curves': {rt: {str(n): c for n, c in cv.items()} for rt, cv in curves.items()},
               'meta': {'iters': iters, 'reps': reps, 'CAP': cap, 'CRUSH': crush, 'from': 'opt_v6_w'}},
              open(f"{D}/v6{tag}_curves_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
    print('done', round(time.time() - t0), 's', flush=True)
