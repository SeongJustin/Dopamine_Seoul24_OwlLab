"""새 노선(R2) '+0'안: 차를 내준 노선의 시간표 손해를 정밀 평가기로

R2 '+0'안(eval5_op 'main' = 기준 gain_per_veh, C0109(4) + C0245(4) + C0290(4) + C0055(3), 새 노선 15대)은 현행 140대 안에서
새 노선 차를 기존 노선에서 가져옴(celf_par.csv 마지막 단계의 route_veh). R2 평가기(rr_net)는 기다림을 '배차 간격의 절반'으로만 셈 →
여기서는 차를 내준 노선의 시간표를 같은 방법(opt_v6.curve: 담금질 + 손질, 탐색 --iters)으로 n대에 맞춰 다시 만들고, 나머지 노선은
기준 안 그대로 둔 안을 저장 → 정밀 평가기(scen_grid_eval)로 기존 N버스 승객의 손해(J_user)를 잼.
  x6c  = 기준 안 + 차를 내준 노선만 같은 방법으로 n0대(그대로) 다시 만든 것(대조: 방법 차이를 뺌)
  x6d  = 기준 안 + 차를 내준 노선을 n대(줄인 대수)로 다시 만든 것  → 내준 손해 = x6d − x6c
  기준 안: --base(기본 tt = 예산 고정 시간표만). --tag로 이름 앞을 바꿈(예: 공동 탐색 기준 안 바탕이면 --base jointgsopwe0t10_tt_law --tag x6j)
주의: 정밀 평가기는 정류소 및 시간대 승차가 고정 → 새 노선으로 옮겨 갈 승객이 기존 노선에 그대로 남음(손해를 조금 크게 봄).
      N30은 바퀴 두 번 묶음(FLEET0)이라 차를 내주지 않음(R2도 N30은 그대로).
사용: python x6_r2_donor.py <wd|he> [--base tt] [--tag x6] [--iters 8000] [--budget 0] [--crit gain_per_veh] [--workers 6]
출력: <OPT2_DATA>/scen_v6_<tag>c_<밤>.json 및 scen_v6_<tag>d_<밤>.json, <OPT2_LOGS>/x6_r2_donor_<밤>.md(덧붙임)
"""
import os, sys, json, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
from multiprocessing import Pool
import pandas as pd
import sim, opt_v6

D = opt2cfg.DATA
LOGS = opt2cfg.LOGS if hasattr(opt2cfg, 'LOGS') else os.environ.get('OPT2_LOGS', '.')
PROJ = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
CELF = os.path.join(PROJ, '02_가공데이터', '2단계_노선재설계', 'out', 'eval5_op', 'celf_par.csv')


def _work(args):
    nt, rt, base_rt, n_new, iters = args
    net = sim.Net(nt, speed=True)
    runs = [tuple(x) for x in base_rt]
    rc = opt_v6.RouteCost(net.r[rt], rt, runs)
    n0 = rc.n0
    cv = opt_v6.curve(rc, min(n_new, n0), n0, iters)
    out = {}
    for n in (n0, n_new):
        c = cv[n]
        out[n] = {'runs': [[int(s), float(t)] for s, t in c['runs']], 'J': float(c['J']), 'mean_wait': float(c['mean_wait']),
                  'p_over20': float(c['p_over20']), 'stranded': float(c['stranded']), 'pen': float(c['pen']),
                  'vehicles': float(c['vehicles']), 'hours': float(c['hours']), 'feasible': bool(opt_v6.feasible(c))}
    return rt, n0, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night')
    ap.add_argument('--base', default='tt')
    ap.add_argument('--tag', default='x6')
    ap.add_argument('--iters', type=int, default=8000)
    ap.add_argument('--budget', type=float, default=0.0)
    ap.add_argument('--crit', default='gain_per_veh')
    ap.add_argument('--workers', type=int, default=6)
    a = ap.parse_args()
    nt = {'he': '휴일전날', 'wd': '평일'}.get(a.night, a.night)
    c = pd.read_csv(CELF, encoding='utf-8-sig')
    g = c[(c['budget'] == a.budget) & (c['crit'] == a.crit)].sort_values('step')
    if g.empty:
        sys.exit(f'celf_par에 budget {a.budget}, crit {a.crit} 줄이 없음')
    rv = json.loads(g.iloc[-1]['route_veh'])
    newr = ' + '.join(f'{r.cid}({int(r.n)})' for r in g.itertuples())
    base_plan = json.load(open(os.path.join(D, f'scen_v6_{a.base}_{nt}.json'), encoding='utf-8'))
    ref_runs = json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8'))
    n_obs = {rt: len(v) for rt, v in ref_runs.items()}
    donors = {rt: int(rv[rt]) for rt in rv if rt in n_obs and rt != 'N30' and int(rv[rt]) < n_obs[rt]}
    print(f'{nt} R2 budget {a.budget:g}, {a.crit}: {newr}, 차를 내준 노선 {donors} (현행 {[(r, n_obs[r]) for r in donors]})', flush=True)
    t0 = time.time()
    jobs = [(nt, rt, ref_runs[rt], donors[rt], a.iters) for rt in sorted(donors)]
    res = {}
    with Pool(min(a.workers, len(jobs))) as pool:
        for rt, n0, out in pool.imap_unordered(_work, jobs):
            res[rt] = (n0, out)
            print(f'  {rt} n0 {n0} → {donors[rt]}: 계획 J {out[n0]["J"]:.0f} → {out[donors[rt]]["J"]:.0f}, 평균 대기 {out[n0]["mean_wait"]:.2f} → '
                  f'{out[donors[rt]]["mean_wait"]:.2f}분, 20분 넘김 {100 * out[n0]["p_over20"]:.1f} → {100 * out[donors[rt]]["p_over20"]:.1f}%, '
                  f'실행 가능 {out[n0]["feasible"]}/{out[donors[rt]]["feasible"]} ({time.time() - t0:.0f}s)', flush=True)
    pc = {rt: [list(x) for x in v] for rt, v in base_plan.items()}
    pd_ = {rt: [list(x) for x in v] for rt, v in base_plan.items()}
    for rt, (n0, out) in res.items():
        pc[rt] = out[n0]['runs']
        pd_[rt] = out[donors[rt]]['runs']
    for nm, p in (('c', pc), ('d', pd_)):
        json.dump(p, open(os.path.join(D, f'scen_v6_{a.tag}{nm}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    tot = {nm: sum(len(v) for v in p.values()) for nm, p in (('c', pc), ('d', pd_))}
    lines = [f'## {time.strftime("%Y-%m-%d %H:%M")} {nt}, 기준 안 {a.base}, R2 budget {a.budget:g}({a.crit}) {newr}', '',
             f'- 차를 내준 노선(현행 → R2 뒤): ' + ', '.join(f'{rt} {n_obs[rt]} → {donors[rt]}' for rt in sorted(donors)) +
             f', 합 {sum(n_obs[r] - donors[r] for r in donors)}대, 안 운행 수 {tot["c"]} → {tot["d"]}',
             f'- 시간표 다시 만들기: opt_v6.curve(담금질 {a.iters}번 × 시작 2개 + 손질), 현행 운행에서 출발해 한 대씩 빼며(remove_best) 내려감', '',
             '| 노선 | n0 → n | 계획 J | 평균 대기(분) | 20분 넘김(%) | 승차 실패(명) | 운행 시간 | 실행 가능 |', '|---|---|---|---|---|---|---|---|']
    for rt in sorted(res):
        n0, out = res[rt]; n = donors[rt]
        lines.append(f'| {rt} | {n0} → {n} | {out[n0]["J"]:.0f} → {out[n]["J"]:.0f} | {out[n0]["mean_wait"]:.2f} → {out[n]["mean_wait"]:.2f} | '
                     f'{100 * out[n0]["p_over20"]:.1f} → {100 * out[n]["p_over20"]:.1f} | {out[n0]["stranded"]:.1f} → {out[n]["stranded"]:.1f} | '
                     f'{out[n0]["hours"]:.1f} → {out[n]["hours"]:.1f} | {out[n0]["feasible"]}/{out[n]["feasible"]} |')
    lines += ['', f'저장: `scen_v6_{a.tag}c_{nt}.json`(대조), `scen_v6_{a.tag}d_{nt}.json`(차를 내준 뒤). 정밀 확인은 scen_grid_eval(--plans {a.tag}c,{a.tag}d,...).',
              '계획 J는 노선 하나의 계획 셈(fastcost5, 변동 없음): 정밀 평가기 값과 다름. 탐색용 결과.', '', '']
    os.makedirs(LOGS, exist_ok=True)
    with open(os.path.join(LOGS, f'x6_r2_donor_{nt}.md'), 'a', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print('\n'.join(lines), flush=True)


if __name__ == '__main__':
    main()
