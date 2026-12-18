"""운수종사자 휴식 규정으로 시간표 안마다 필요한 차량 수를 다시 셈 (차량 돌려쓰기 앞 점검).

근거: 여객자동차 운수사업법 시행규칙 제44조의6 ①: 시내버스는 기점부터 종점(종점에서 쉬지 않고 회차하면 기점)까지
1회 운행 뒤 10분 이상, 그 운행이 2시간 이상이면 15분 이상, 4시간 이상이면 30분 이상 쉬게 해야 함.

셈: 안(scen_v6_<안>_<밤>.json, {노선: [[출발 끝, 출발 분], ...]})의 운행을 한 바퀴씩 펼침(opt_v6와 같은
fastcost5.plan_matrix, sim.Net(speed=True) 구간 시간). 한 대가 한 바퀴를 마치고 쉰 뒤에 다음 바퀴를 탈 수 있다고 보고
동시에 묶여 있는 차량 수의 최댓값을 셈(구간 그래프라 이 값이 그 노선 혼자서 쓰는 최소 차량 수).
  conc10  = 바퀴마다 10분 쉼(opt_v6.max_conc 및 policy_trim과 같은 셈)
  conclaw = 바퀴 시간에 따라 10, 15 또는 30분 쉼(규정)
  _dep    = 출발 끝(기점)마다 따로 셈해 더함(차가 제 기점으로 돌아오는 경우의 필요 대수, 위의 값보다 크거나 같음)
현행(base)보다 차가 더 드는 노선을 따로 적음. 종점에서 쉬는 노선이면 1회 운행이 반 바퀴라 규정 휴식이 더 짧을 수 있음:
여기 셈은 한 바퀴 기준(보수적인 쪽).
  conc_rule 및 conc_rule_dep = 아래 휴식 규칙(REST_RULE)으로 센 값

휴식 규칙 한 곳: opt_v6(시간표 목적식의 차량 벌점), rest_law_fix(규정 맞춤), fare_offset(증차 비용),
final_rank(마지막 가능성 검사) 및 duty_gap_check(근무 점검)가 모두 이 파일의 rest_rule, rest_min 및 need를 씀.
  LAW_RT  (기본 및 적용 규칙) 시행규칙 제44조의6 제1항 괄호: 종점에서 쉬지 않고 회차하면 1회 운행 = 기점→종점→기점 한 바퀴, 그 시간으로 10, 15 또는 30분, 기점에서 쉼(우리 시간표의 운영).
  LAW_OW  종점에서도 쉬는 운영으로 바꿀 때(제1항 본문): 1회 운행 = 기점→종점, 종점→기점. 편도마다 그 시간으로 10, 15 또는 30분을 쉼.
          반대쪽 끝에서 쉰 만큼 뒤 반 바퀴가 늦어지므로 같은 기점의 다음 출발 전 쉼을 둘의 합으로 셈(차량 수가 같게 나옴).
  FIXED10 10분 고정 셈: 한 바퀴 뒤 10분(opt_v6.TURN 및 fare_offset.LAYOVER), 비교용.
  R15, R30  15분 및 30분 일괄(민감도).
  정하는 법: 각 스크립트의 --rule 또는 환경 변수 REST_RULE(둘 다 없으면 LAW_RT).
  규정 맞춘 안 이름 꼬리표(LAW_SUFFIX): LAW_RT '_law', LAW_OW '_lawow', R15 '_r15', R30 '_r30'.

쓰기: python scripts/opt2/rest_fleet_check.py [he wd] [--plans a,b,...] [--rule LAW_RT] [--tag 꼬리표]  (안을 비우면 그 밤의 scen_v6_* 전부)
출력: <OPT2_LOGS>/rest_fleet[_꼬리표]_<밤>.csv(안 × 노선), rest_fleet[_꼬리표]_요약.md
"""
import os, sys, json, glob, time, argparse
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import sim
import fastcost5 as fc

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}


def law_rest(loop_min):
    return 10.0 if loop_min < 120.0 else (15.0 if loop_min < 240.0 else 30.0)


REST_RULES = {
    'LAW_RT': '시행규칙 제44조의6 제1항, 종점에서 쉬지 않고 회차(기점→종점→기점 한 바퀴 시간으로 10, 15, 30분)',
    'LAW_OW': '시행규칙 제44조의6 제1항, 종점에서도 쉬는 운영(편도마다 10, 15, 30분)',
    'FIXED10': '10분 고정 셈(한 바퀴 뒤 10분)',
    'R15': '15분 일괄(민감도)',
    'R30': '30분 일괄(민감도)',
}
DEFAULT_RULE = 'LAW_RT'
_ALIAS = {'L10': 'FIXED10', 'TURN10': 'FIXED10', 'FO10': 'FIXED10', 'LAW': 'LAW_RT', 'RT': 'LAW_RT', 'OW': 'LAW_OW'}
LAW_SUFFIX = {'LAW_RT': '_law', 'LAW_OW': '_lawow', 'R15': '_r15', 'R30': '_r30', 'FIXED10': ''}


def rest_rule(rule=None):
    """휴식 규칙 이름: 인자 > 환경 변수 REST_RULE > 기본 LAW_RT"""
    r = str(rule or os.environ.get('REST_RULE') or DEFAULT_RULE).strip().upper()
    r = _ALIAS.get(r, r)
    if r not in REST_RULES:
        raise ValueError(f'REST_RULE {r!r}는 모름: {", ".join(REST_RULES)} 가운데 하나')
    return r


def rest_min(loop_min, h1_min=None, rule=None):
    """한 바퀴(loop_min분)를 마친 차가 같은 기점에서 다음 출발까지 쉬어야 하는 분. h1_min = 기점→반대쪽 끝(LAW_OW에 씀)"""
    r = rest_rule(rule)
    if r == 'FIXED10':
        return 10.0
    if r == 'R15':
        return 15.0
    if r == 'R30':
        return 30.0
    if r == 'LAW_RT':
        return law_rest(loop_min)
    if h1_min is None:
        raise ValueError('LAW_OW는 기점→반대쪽 끝 시간(h1)이 있어야 함')
    return law_rest(h1_min) + law_rest(loop_min - h1_min)


def run_times(r, runs):
    """운행 [(출발 끝, 출발 분)] → (출발 끝, 출발 시각, 기점에 돌아온 시각, 기점→반대쪽 끝 분) 배열.
    구간 시간은 opt_v6 및 fare_offset과 같은 계획 시각(fastcost5.plan_matrix = sim.plan_passes)"""
    s0s = np.array([int(x[0]) for x in runs], np.int64)
    t0s = np.array([float(x[1]) for x in runs], np.float64)
    if len(runs) == 0:
        z = np.zeros(0)
        return s0s, z, z, z
    N, T = int(r['N']), int(r['T'])
    S, Tm = fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), N, s0s, t0s)
    other = np.where(s0s == 0, T, 0)
    k = (other - s0s) % N                          # 반대쪽 끝에 닿는 단계
    st, en = Tm[:, 0], Tm[:, -1]
    h1 = Tm[np.arange(len(runs)), k] - st
    return s0s, st, en, h1


def rests(r, runs, rule=None):
    """운행마다 다음 출발 전 쉼(분)"""
    s0s, st, en, h1 = run_times(r, runs)
    return np.array([rest_min(e - s, h, rule) for s, e, h in zip(st, en, h1)], np.float64)


def need(r, runs, rule=None, by_dep=True):
    """규칙 쉼으로 센 최소 차량 수. by_dep=True: 출발 끝(기점)마다 따로 세어 더함(차가 제 기점으로 돌아옴: fare_offset.plan과 같은 셈)"""
    s0s, st, en, h1 = run_times(r, runs)
    if len(st) == 0:
        return 0
    rs = np.array([rest_min(e - s, h, rule) for s, e, h in zip(st, en, h1)], np.float64)
    if not by_dep:
        return conc(st, en + rs)
    return int(sum(conc(st[s0s == s0], (en + rs)[s0s == s0]) for s0 in np.unique(s0s)))


def route_turn(r, runs, rule=None, dep_min=None, dep_max=None, step=5.0):
    """시간표 목적식(fastcost5.cost)이 받는 '한 바퀴 뒤 쉼' 한 값: 그 노선에서 나올 수 있는 쉼의 최댓값(보수적인 쪽).
    FIXED10이면 10. 그 밖에는 runs의 쉼과 dep_min~dep_max를 step분 간격으로 훑은 출발(runs에 나온 출발 끝마다)의 쉼 가운데 최댓값"""
    rr = rest_rule(rule)
    if rr in ('FIXED10', 'R15', 'R30'):
        return rest_min(0.0, 0.0, rr)
    cand = [(int(s), float(t)) for s, t in runs]
    if dep_min is not None and dep_max is not None:
        ends = sorted({s for s, _ in cand}) or [0]
        cand += [(s0, float(t)) for s0 in ends for t in np.arange(dep_min, dep_max + 1e-9, step)]
    return float(rests(r, cand, rr).max()) if cand else 10.0


def conc(starts, ends):
    """출발 시각 및 (끝 + 쉼) 시각으로 동시 차량 수 최댓값. 같은 시각이면 끝을 먼저(그 차를 바로 다시 씀)"""
    if len(starts) == 0:
        return 0
    ev = sorted([(float(t), 1) for t in starts] + [(float(t), -1) for t in ends])
    c = mx = 0
    for _, d in ev:
        c += d
        mx = max(mx, c)
    return mx


def route_need(r, runs, rule=None):
    rr = rest_rule(rule)
    if len(runs) == 0:
        return dict(n=0, loop_min=np.nan, loop_max=np.nan, n_ge120=0, conc10=0, conclaw=0, conc10_dep=0, conclaw_dep=0,
                    oneway_max=np.nan, rule=rr, conc_rule=0, conc_rule_dep=0)
    s0s, st, en, h1 = run_times(r, runs)
    loop = en - st
    rest = np.array([law_rest(x) for x in loop])
    rest_r = np.array([rest_min(e - s, h, rr) for s, e, h in zip(st, en, h1)])
    out = dict(n=len(runs), loop_min=float(loop.min()), loop_max=float(loop.max()), n_ge120=int((loop >= 120).sum()),
               conc10=conc(st, en + 10.0), conclaw=conc(st, en + rest), oneway_max=float(max(h1.max(), (loop - h1).max())),
               rule=rr, conc_rule=conc(st, en + rest_r))
    c10 = cl = cr = 0
    for s0 in np.unique(s0s):
        m = s0s == s0
        c10 += conc(st[m], en[m] + 10.0)
        cl += conc(st[m], en[m] + rest[m])
        cr += conc(st[m], en[m] + rest_r[m])
    out['conc10_dep'], out['conclaw_dep'], out['conc_rule_dep'] = c10, cl, cr
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nights', nargs='*', default=['he', 'wd'])
    ap.add_argument('--plans', default='')
    ap.add_argument('--rule', default=None, help='휴식 규칙(LAW_RT, LAW_OW, FIXED10, R15, R30, 없으면 환경 변수 REST_RULE, 그것도 없으면 LAW_RT)')
    ap.add_argument('--tag', default='', help='출력 이름 꼬리표(rest_fleet_<꼬리표>_<밤>.csv): 비우면 꼬리표 없는 이름')
    a = ap.parse_args()
    rule = rest_rule(a.rule)
    sfx = f'_{a.tag}' if a.tag else ''
    import pandas as pd
    md = [f'# 휴식 규정으로 다시 센 필요 차량 수 ({time.strftime("%Y-%m-%d %H:%M")})', '',
          '규정: 한 바퀴 2시간 미만 10분, 2~4시간 15분, 4시간 이상 30분 쉼(시행규칙 제44조의6). '
          'conc10 = 10분 쉼(opt_v6 및 policy_trim과 같은 셈), conclaw = 규정 쉼(LAW_RT), _dep = 기점별로 따로 셈. 값은 노선별 최댓값의 합(대). '
          f'conc_rule = 휴식 규칙 {rule}({REST_RULES[rule]})로 센 값.', '']
    for nk in a.nights:
        nt = NT[nk]
        net = sim.Net(nt, speed=True)
        files = sorted(glob.glob(os.path.join(D, f'scen_v6_*_{nt}.json')))
        names = [os.path.basename(f)[len('scen_v6_'):-len(f'_{nt}.json')] for f in files]
        want = [p for p in a.plans.split(',') if p] or names
        plans = {n: json.load(open(os.path.join(D, f'scen_v6_{n}_{nt}.json'), encoding='utf-8')) for n in want if n in names}
        rows = []
        for pn, sc in plans.items():
            for rt, runs in sc.items():
                if rt not in net.r:
                    continue
                rows.append(dict(plan=pn, route=rt, **route_need(net.r[rt], runs, rule)))
        df = pd.DataFrame(rows)
        df.to_csv(os.path.join(L, f'rest_fleet{sfx}_{nt}.csv'), index=False, encoding='utf-8-sig')
        base = df[df.plan == 'base'].set_index('route')
        lp = base[['loop_min', 'loop_max', 'n_ge120']].copy()
        md += [f'## {nt}', '', f'현행 바퀴 시간(분): 2시간 넘는 바퀴가 있는 노선 {int((lp.n_ge120 > 0).sum())}개 / {len(lp)}개: ' +
               ', '.join(f'{rt} {r.loop_min:.0f}~{r.loop_max:.0f}' for rt, r in lp[lp.n_ge120 > 0].sort_values('loop_max', ascending=False).iterrows()), '']
        g = df.groupby('plan')[['n', 'conc10', 'conclaw', 'conc10_dep', 'conclaw_dep', 'conc_rule_dep']].sum()
        b = g.loc['base']
        md += [f'| 안 | 운행 수 | conc10 | conclaw | conc10_dep | conclaw_dep | conc_rule_dep({rule}) | 현행보다 더 드는 노선(conclaw_dep 기준) |',
               '|---|---|---|---|---|---|---|---|']
        for pn in g.index:
            x = df[df.plan == pn].set_index('route')
            more = []
            for rt in x.index:
                if rt in base.index and x.loc[rt, 'conclaw_dep'] > base.loc[rt, 'conclaw_dep']:
                    more.append(f'{rt}+{int(x.loc[rt, "conclaw_dep"] - base.loc[rt, "conclaw_dep"])}')
            r = g.loc[pn]
            md.append(f'| {pn} | {int(r.n)} | {int(r.conc10)} ({int(r.conc10 - b.conc10):+d}) | {int(r.conclaw)} ({int(r.conclaw - b.conclaw):+d}) | '
                      f'{int(r.conc10_dep)} ({int(r.conc10_dep - b.conc10_dep):+d}) | {int(r.conclaw_dep)} ({int(r.conclaw_dep - b.conclaw_dep):+d}) | '
                      f'{int(r.conc_rule_dep)} ({int(r.conc_rule_dep - b.conc_rule_dep):+d}) | {", ".join(more) or "-"} |')
        md.append('')
        print(nt, 'plans', len(plans), 'base conc10', int(b.conc10), 'conclaw', int(b.conclaw), 'conc10_dep', int(b.conc10_dep), 'conclaw_dep', int(b.conclaw_dep))
    p = os.path.join(L, f'rest_fleet{sfx}_요약.md')
    open(p, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('->', p)


if __name__ == '__main__':
    main()
