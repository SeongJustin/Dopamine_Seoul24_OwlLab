"""휴식 규정을 그 안이 쓰는 차량 수 그대로 지키도록 출발 시각을 조금 옮김 (rest_fleet_check.py 다음 단계).

규정(시행규칙 제44조의6): 1회 운행 2시간 미만 10분, 2~4시간 15분, 4시간 이상 30분 쉼.
휴식 규칙(--rule 또는 환경 변수 REST_RULE, 기본 LAW_RT: rest_fleet_check.py 머리 참고):
  LAW_RT  왕복 해석(종점에서 쉬지 않고 회차하면 기점→기점이 1회 운행): 이 파일의 기본 셈.
  LAW_OW  편도 해석(반대쪽 끝에서도 쉼): 같은 기점의 다음 출발 전 쉼 = 두 반쪽 법정 쉼의 합(N30은 10 + 10 = 20분).
  R15, R30  15 및 30분 일괄(민감도).  FIXED10은 고칠 것이 없음(상한과 같은 셈).
차량 상한 = 그 안 자신이 10분 쉼으로 쓰는 대수(기점별): 차를 늘리지 않고 규정만 맞춤.
고칠 노선 = 규칙 쉼으로 센 기점별 필요 대수가 그 상한보다 많은 노선(지금은 N30: 한 바퀴 2시간 20분 안팎, 4대 및 8회).
방법: 그 노선만 opt_v6 목적식(RouteCost, 차량 수 벌점의 다음 바퀴 전 쉼 = 그 안 운행의 규칙 쉼 최댓값)으로 다시 담금질(opt_v6.anneal 및 repair).
  시작은 안의 운행 그대로 + 늦추기 및 당기기 탐욕 둘(차를 상한 안에서 쓰게 출발을 늦추거나 당김), 씨앗 여럿 중 규칙을 지키고 J가 가장 작은 것.
  (탐욕만 쓰면 N30 평일 막차가 4.8분 늦어지며 노선 J +7,068이라 담금질을 씀)
옮긴 노선의 J는 같은 목적식(쉼만 규칙으로)으로 전후를 셈(전 = 10분 쉼으로 센 그 안의 J).

쓰기: python scripts/opt2/rest_law_fix.py <he|wd> <안1,안2,...> [--rule LAW_RT|LAW_OW|R15|R30] [--force] [--check]
  --force  결과 파일이 이미 있어도 덮음(없으면 이미 있는 파일은 건드리지 않고 건너뜀)
  --check  쓰지 않고, 이미 있는 결과 파일과 같은지만 봄(회귀 시험)
출력: <OPT2_DATA>/scen_v6_<안><꼬리표>_<밤>.json: 꼬리표 LAW_RT '_law', LAW_OW '_lawow', R15 '_r15' 및 R30 '_r30'
  (고칠 것이 없으면 만들지 않음), <OPT2_LOGS>/rest_law_fix_<밤>.md(덧붙임)
"""
import os, sys, json, time, heapq, argparse
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import sim
import fastcost5 as fc
import rest_fleet_check as rfc

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}


def loop_at(r, s0, t):
    S, Tm = fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), int(r['N']), np.array([int(s0)], np.int64), np.array([float(t)]))
    return float(Tm[0, -1] - Tm[0, 0])


def rest_at(r, s0, t, rule):
    """(s0, t)에서 떠난 한 바퀴의 (바퀴 분, 다음 출발 전 규칙 쉼 분)"""
    _, st, en, h1 = rfc.run_times(r, [(int(s0), float(t))])
    lp = float(en[0] - st[0])
    return lp, rfc.rest_min(lp, float(h1[0]), rule)


def need(r, runs, rule):
    """한 기점 운행 묶음의 최소 차량 수(규칙 쉼)"""
    return rfc.need(r, runs, rule, by_dep=False)


def delay_fix(r, runs, cap, rule):
    free = [-1e18] * cap
    heapq.heapify(free)
    out = []
    for s0, t in sorted(runs, key=lambda z: z[1]):
        f = heapq.heappop(free)
        t2 = max(t, f)
        lp, rs = rest_at(r, s0, t2, rule)
        heapq.heappush(free, t2 + lp + rs)
        out.append((s0, t2))
    return out


def advance_fix(r, runs, cap, rule):
    nxt = [-1e18] * cap                          # 최대 힙(부호 바꿈): 차마다 다음 출발 시각
    heapq.heapify(nxt)
    out = []
    for s0, t in sorted(runs, key=lambda z: -z[1]):
        nd = -heapq.heappop(nxt)
        t2 = t
        for _ in range(6):                        # 바퀴 시간이 출발 시각에 따라 조금 바뀌므로 몇 번 되풀이
            lp, rs = rest_at(r, s0, t2, rule)
            if nd >= 1e17 or t2 + lp + rs <= nd + 1e-9:
                break
            t2 = min(t, nd - lp - rs)
        heapq.heappush(nxt, -t2)
        out.append((s0, t2))
    return sorted(out, key=lambda z: z[1])


def fix_route(o, r, rt, runs, base_rt, rule, seeds=4, iters=6000):
    """상한(10분 쉼 필요 대수, 기점별) 안에서 규칙 쉼을 맞춤. 돌려줌: 새 운행, 옮김 목록, J 전, J 후, 방법"""
    groups = sorted({s for s, _ in runs})
    grp = lambda c, s0: [x for x in c if x[0] == s0]
    caps = {s0: need(r, grp(runs, s0), 'FIXED10') for s0 in groups}
    if all(need(r, grp(runs, s0), rule) <= caps[s0] for s0 in groups):
        return runs, [], None, None, None
    turn_rule = float(rfc.rests(r, runs, rule).max())
    rc = o.RouteCost(r, rt, base_rt, rule='FIXED10')
    j0 = rc(runs)                                          # 지금 셈(10분 쉼)
    rc.turn = turn_rule                                    # 담금질 및 뒤 J는 규칙 쉼으로
    starts = [('그대로', list(runs))]
    for fn in (delay_fix, advance_fix):
        h = []
        for s0 in groups:
            h += fn(r, grp(runs, s0), caps[s0], rule)
        starts.append((fn.__name__, sorted(h, key=lambda z: z[1])))
    best = None
    for how, st in starts:
        for sd in range(seeds):
            c, _ = o.anneal(rc, st, iters=iters, seed=sd)
            c, _ = o.repair(rc, c)
            ok = all(need(r, grp(c, s0), rule) <= caps[s0] for s0 in groups)
            d = rc(c, detail=True)
            if ok and d['pen'] <= o.SPAN_FEAS and (best is None or d['J'] < best[0]):
                best = (d['J'], c, f'{how} → 담금질(씨앗 {sd})')
    if best is None:
        raise SystemExit(f'{rt}: 규칙 {rule} 쉼 {turn_rule:g}분, 상한 {caps} 안에서 실행 가능한 안을 못 찾음')
    j1, new, how = best
    new = sorted([(int(s), float(t)) for s, t in new], key=lambda z: z[1])
    a0 = sorted(runs, key=lambda z: z[1])
    moved = [(s0, a[1], b[1]) for a, b, s0 in zip(a0, new, [x[0] for x in a0]) if abs(a[1] - b[1]) > 1e-6]
    return new, moved, j0, j1, how


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=list(NT))
    ap.add_argument('plans')
    ap.add_argument('--rule', default=None, help='휴식 규칙(없으면 환경 변수 REST_RULE, 그것도 없으면 LAW_RT)')
    ap.add_argument('--force', action='store_true', help='결과 파일이 이미 있어도 덮음')
    ap.add_argument('--check', action='store_true', help='쓰지 않고 이미 있는 결과 파일과 같은지만 봄')
    a = ap.parse_args()
    rule = rfc.rest_rule(a.rule)
    sfx = rfc.LAW_SUFFIX[rule]
    nt, plans = NT[a.night], [p for p in a.plans.split(',') if p]
    if rule == 'FIXED10':
        print('FIXED10: 상한과 같은 셈이라 고칠 것 없음')
        return 0
    os.environ['REST_RULE'] = rule
    import opt_v6 as o
    net = sim.Net(nt, speed=True)
    base = json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8'))
    md = [f'## {nt}, {time.strftime("%Y-%m-%d %H:%M")}, 휴식 규칙 {rule}' + (' (확인만)' if a.check else ''), '',
          '| 안 | 노선 | 옮긴 출발(분, 23시 기준 아님: 안 파일의 분) | 방법 | 노선 J 전 → 후 |', '|---|---|---|---|---|']
    bad = 0
    for pn in plans:
        p = os.path.join(D, f'scen_v6_{pn}_{nt}.json')
        if not os.path.exists(p):
            print('없음', p)
            bad += 1
            continue
        q = os.path.join(D, f'scen_v6_{pn}{sfx}_{nt}.json')
        if os.path.exists(q) and not (a.force or a.check):
            md.append(f'| {pn} | - | 이미 있음({os.path.basename(q)}): 건너뜀(--force면 덮음) | - | - |')
            print(pn, nt, '이미 있음: 건너뜀', q)
            continue
        sc = json.load(open(p, encoding='utf-8'))
        out, changed = {}, []
        for rt, runs in sc.items():
            runs = [(int(s), float(t)) for s, t in runs]
            if rt not in net.r:
                out[rt] = runs
                continue
            new, moved, j0, j1, how = fix_route(o, net.r[rt], rt, runs, [(int(s), float(t)) for s, t in base[rt]], rule)
            # 반올림하지 않음: 담금질 및 늦추기가 '앞 차 도착 + 쉼 = 다음 출발'로 딱 맞춘 출발은 소수 넷째 자리 반올림만으로도
            # 규칙을 어김(확인: jointgsopwe0t15_goal_law 휴일전날 N30 148.00152 → 148.0015, 0.00002분 모자라 9대)
            out[rt] = [[s, float(t)] for s, t in new] if moved else [[s, t] for s, t in runs]
            if moved:
                grp = sorted({x[0] for x in out[rt]})
                cap = {s0: need(net.r[rt], [x for x in runs if x[0] == s0], 'FIXED10') for s0 in grp}
                got = {s0: need(net.r[rt], [tuple(x) for x in out[rt] if x[0] == s0], rule) for s0 in grp}
                assert all(got[s0] <= cap[s0] for s0 in grp), f'{pn} {rt}: 저장할 운행이 규칙 {rule}을 어김 {got} > {cap}'
            if moved:
                changed.append(rt)
                md.append(f'| {pn} | {rt} | ' + ', '.join(f'{x:.1f}→{y:.1f}' for _, x, y in moved) +
                          f' | {how} | {j0:,.1f} → {j1:,.1f} ({j1 - j0:+,.1f}) |')
                print(pn, nt, rule, rt, how, 'moved', [(round(x, 1), round(y, 1)) for _, x, y in moved], 'J', round(j0, 1), '->', round(j1, 1))
        if not changed:
            md.append(f'| {pn} | - | 고칠 것 없음 | - | - |')
            print(pn, nt, rule, '고칠 것 없음')
            continue
        if a.check:
            if not os.path.exists(q):
                print(pn, nt, '[확인] 비교할 파일 없음', q)
                bad += 1
                continue
            old = json.load(open(q, encoding='utf-8'))
            same = set(old) == set(out) and all(
                len(old[rt]) == len(out[rt]) and all(int(x[0]) == int(y[0]) and abs(float(x[1]) - float(y[1])) < 1e-3 for x, y in zip(old[rt], out[rt]))
                for rt in out)
            print(pn, nt, '[확인]', '같음' if same else '다름', q)
            md.append(f'| {pn} | - | [확인] {os.path.basename(q)}와 ' + ('같음' if same else '**다름**') + ' | - | - |')
            bad += 0 if same else 1
            continue
        json.dump(out, open(q, 'w', encoding='utf-8'), ensure_ascii=False)
        print('->', q)
    md.append('')
    with open(os.path.join(L, f'rest_law_fix_{nt}.md'), 'a', encoding='utf-8') as f:
        f.write('\n'.join(md) + '\n')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
