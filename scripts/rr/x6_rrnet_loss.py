"""R2 평가기(rr_net)가 본 '+0'안 차 내주기 손해: 정밀 평가기(x6_r2_donor.py → scen_grid_eval)와 견주기

eval5_op(RR_EVAL_TAG=op, 운행일 자료, 인구 v1)의 calib.json 배율로 밤 종류마다
  J(n0, 새 노선 없음), J(내준 뒤 n, 새 노선 없음), J(내준 뒤 n, 새 노선 더함)
을 잼 → 내준 손해(rr_net) = J(n) − J(n0), 새 노선 이득 = J(n) − J(n, 새 노선), 순이득 = J(n0) − J(n, 새 노선).
rr_net의 J = 01~03시 동 OD 수요 × 일반화 시간((걷기 + 기다림(배차의 절반)) × 1.5 + 차 안 + 갈아타기 벌점) × 배율 s. 단위는 사람 × 분(가중).
사용: (OPT2_DATA=02_가공데이터/2단계_최적화_운행일 RR_EVAL_TAG=op) python scripts/rr/x6_rrnet_loss.py [--budget 0] [--crit gain_per_veh]
출력: <OPT2_LOGS>/x6_rrnet_loss.md(뒤에 이어 씀)
"""
import os, sys, json, time
os.environ.setdefault('RR_EVAL_TAG', 'op')
_argv = sys.argv[1:]
sys.argv = [sys.argv[0]]                      # rr_eval5가 import 때 sys.argv를 읽음 → 비워 둠
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import rr_eval5 as ev


def arg(name, default):
    return _argv[_argv.index(name) + 1] if name in _argv else default


def main():
    budget = float(arg('--budget', 0)); crit = arg('--crit', 'gain_per_veh')
    c = pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv'), encoding='utf-8-sig')
    g = c[(c['budget'] == budget) & (c['crit'] == crit)].sort_values('step')
    rv = json.loads(g.iloc[-1]['route_veh'])
    pool = {r['cid']: r for r in ev.load_pool()}
    add = [(pool[r.cid], int(r.n)) for r in g.itertuples()]
    NS = ev.nights_scaled()
    names = NS['평일'].names
    nd = {nt: np.array([rv[n] for n in names], float) for nt in ev.NIGHTS}
    n0 = {nt: NS[nt].n0.copy() for nt in ev.NIGHTS}
    new_str = ' + '.join(f'{r.cid}({int(r.n)})' for r in g.itertuples())
    lines = [f'## {time.strftime("%Y-%m-%d %H:%M")} R2 budget {budget:g}, {crit}: {new_str}', '',
             '- 차를 내준 노선: ' + ', '.join(f'{n} {int(n0["평일"][i])} → {int(nd["평일"][i])}' for i, n in enumerate(names) if nd['평일'][i] < n0['평일'][i]),
             '- R2 평가기(rr_net, eval5_op 배율), 01~03시 OD, 사람×분(가중). 같은 손해를 정밀 평가기로 잰 값은 `scen_grid_x6_<wd|he>.md`(x6d − x6c).', '',
             '| 밤 | J 현행 | J 내준 뒤(새 노선 없음) | 내준 손해 | J 내준 뒤 + 새 노선 | 새 노선 이득 | 순이득(현행 − 내준 뒤 + 새 노선) | 노선별 내준 손해 |',
             '|---|---|---|---|---|---|---|---|']
    for nt in ev.NIGHTS:
        N = NS[nt]
        J0 = N.J(n0[nt], []); Jd = N.J(nd[nt], []); Ja = N.J(nd[nt], add)
        per = []
        for i, n in enumerate(names):
            if nd[nt][i] < n0[nt][i]:
                one = n0[nt].copy(); one[i] = nd[nt][i]
                per.append(f'{n} {N.J(one, []) - J0:+.0f}')
        lines.append(f'| {nt} | {J0:.0f} | {Jd:.0f} | {Jd - J0:+.0f} | {Ja:.0f} | {Jd - Ja:+.0f} | {J0 - Ja:+.0f} | {", ".join(per)} |')
        print(lines[-1], flush=True)
    lines += ['', '노선별 내준 손해 = 그 노선만 줄였을 때(다른 노선 그대로). 참고용 분석입니다.', '', '']
    logs = os.environ.get('OPT2_LOGS', '.')
    os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, 'x6_rrnet_loss.md'), 'a', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
