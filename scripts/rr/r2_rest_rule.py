"""새 노선 R2 v2: 휴식 규칙(REST_RULE)별로 새 노선의 쉼을 다시 잡아 이득(일반화 시간 줄어든 몫)을 다시 잼

R2 평가기(rr_eval5.Night)는 새 노선 배차를 h_new = (달리는 한 바퀴 + L_new) / 대수로 둠. L_new = 현행 노선 쉼 중앙값
(평일 21.7분 및 휴일전날 18.7분). 휴식 규칙이 요구하는 쉼이 이보다 길면 그만큼 배차가 길어짐:
  L = max(L_new, 규칙 쉼(달리는 한 바퀴))
  LAW_RT : 한 바퀴(차고지 → 회차 → 차고지, 회차지에서 쉬지 않음)가 2시간 미만 10분, 2~4시간 15분 및 4시간 이상 30분
  LAW_OW : 반쪽(가는 길, 오는 길)마다 10, 15 및 30분을 쉼 → 합. 새 노선은 왕복 경로라 반쪽 = 한 바퀴 ÷ 2로 둠(근사)
  FIXED10: 10분(L_new가 늘 더 길어 그대로), 회귀 확인용
계획은 decide_final.json의 예산별 최종 안(+10, +20, +40). 이득은 x12_r2v2_check.eval_plans(본 계산과 같은 평가기 및 보정 배율).
쓰기: python scripts/rr/r2_rest_rule.py [--budgets 10,40] [--out <json>]
출력: --out(기본 04_실행파일_메모/결과메모/2단계_최적화/법정휴식_20261218/r2_rest_rule.json) + 화면 표
"""
import os, sys, json, time, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
os.environ.setdefault('RR_POP', 'v2')
os.environ.setdefault('RR_PTS', 'pop')
os.environ.setdefault('RR_EVAL_TAG', 'op_p2')
os.environ.setdefault('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'opt2'))

import numpy as np
import rr_eval5 as ev
import rr_net as rn
import x12_r2v2_check as X
from rest_fleet_check import law_rest

RULES = ('FIXED10', 'LAW_RT', 'LAW_OW')


def rule_rest(rule, cyc):
    if rule == 'FIXED10':
        return 10.0
    if rule == 'LAW_RT':
        return law_rest(cyc)
    return 2.0 * law_rest(cyc / 2.0)                      # LAW_OW: 반쪽 = 한 바퀴 ÷ 2(근사)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--budgets', default='10,40')
    ap.add_argument('--out', default=os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화', '법정휴식_20261218', 'r2_rest_rule.json'))
    a = ap.parse_args()
    t0 = time.time()
    dec = json.load(open(os.path.join(ev.OUT, 'sens', 'decide_final.json'), encoding='utf-8'))
    plans = {f'b{b}': {'add': dec[b]['add'], 'n_cur': dec[b]['n_cur']} for b in a.budgets.split(',') if b in dec}
    NS = ev.nights_scaled()
    B = X.byc()
    Lb = {nt: float(NS[nt].L_new) for nt in X.NIGHTS}
    routes = {}
    for lab, P in plans.items():
        for c, n in P['add']:
            cyc = float(B[c]['cycle_min'] - rn.LAYOVER)
            routes[c] = {'run_min': round(cyc, 2), 'n': int(n),
                         **{f'rest_{r}': rule_rest(r, cyc) for r in RULES},
                         **{f'h_{nt}_base': round((cyc + Lb[nt]) / n, 3) for nt in X.NIGHTS}}
    out = {'made': time.strftime('%Y-%m-%d %H:%M'), 'L_new': Lb, 'plans': {k: v['add'] for k, v in plans.items()}, 'routes': routes, 'rules': {}}
    for rule in (None,) + RULES:
        for nt in X.NIGHTS:
            NS[nt].lnew_fn = None if rule is None else (lambda cyc, L0=Lb[nt], rr=rule: max(L0, rule_rest(rr, float(cyc))))
        D = X.eval_plans(NS, plans, {'rule': rule or 'model'})
        out['rules'][rule or 'model'] = {r.plan: {'gain_pct': float(r.gain_pct), 'V0': float(r.V0), 'V': float(r.V), 'ok': bool(r.ok)} for r in D.itertuples()}
        print(rule or 'model', {r.plan: round(float(r.gain_pct), 4) for r in D.itertuples()}, f'({time.time() - t0:.0f}s)', flush=True)
    for nt in X.NIGHTS:
        NS[nt].lnew_fn = None
    for c, x in routes.items():
        for r in RULES:
            for nt in X.NIGHTS:
                x[f'h_{nt}_{r}'] = round((x['run_min'] + max(Lb[nt], x[f'rest_{r}'])) / x['n'], 3)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(out, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('->', a.out, f'{time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
