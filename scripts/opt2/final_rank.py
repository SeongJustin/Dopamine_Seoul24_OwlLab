"""최종 순위: 공동 탐색 결과 여러 개를 휴식 규정에 맞춘 뒤 같은 밤 및 같은 난수 짝으로 한 번에 견주고, 노선 보호를 통과한 안 가운데 고름

왜: 여러 시작점 탐색(ms10*), 다른 목적식 탐색(sf, cv, w3) 및 기준 안(t10 optx_law)을 같은 잣대(정밀 평가기, 고를 때 안 쓴 새 밤)로
    줄 세워 최종 안을 고름.
순서:
 1) 후보 준비: 탐색이 중간 저장(resume done=false)이면 뺌. 원본이 없으면 뺌. 휴식 규정 고친 안(_law)이 있으면
    원본과 어긋나지 않는지 봄(다른 노선이 규정 때문에 옮길 노선뿐인지): 어긋나면 옛 _law를 .stale_<시각>으로 옮기고 다시 만듦.
    _law가 없으면 rest_law_fix.py로 만듦(고칠 것이 없으면 원본). 내용이 같은 후보(해시)는 하나만.
 2) 1차 평가: scen_grid_eval.py --plans(현행 + 기준 안 + 후보) --routes, 새 밤 --n벌(seed0 --seed0).
 3) 노선 보호: 노선마다 같은 짝 차이가 max(2 × 표준오차, 한도)를 넘으면 나빠짐(joint_validate와 같은 규칙,
    처음 대기 0.05분, 20분 넘김 0.5%p, 못 탐 1명, 꽉 차 지나침 1명). 고르는 기준은 현행 대비 노선 손님 불편(평가표에 cost 열이
    있으면 처음 대기 합 + 20분 넘김 20 + 못 탐 60의 1인당 값, 없으면 처음 대기), 시작 안 대비는 표에만 적음. 판정은 순위 위
    --top-m개(기본 8)만, 모든 노선 같은 흔들림(eq, --n-eq밤)으로 함.
 4) 현행 되돌림 안: 현행 대비 처음 대기가 나빠지는 노선을 현행 시간표로 되돌린 안(<안>_rb)을 만들어(차량 수가 늘면 만들지 않음)
    2차 평가(같은 밤)로 잼. 되돌린 안도 같은 규칙으로 노선 보호를 봄.
 5) 순위: 계획 항(혼잡 및 만차, joint_validate.plan_terms, 배차 고르기 무게 0: 후보 탐색과 같음)을 더한 ΔJ_full(못 구하면 ΔJ_user) 작은 순.
    노선 보호를 통과한 안에서 위 --top개를 final_pick_<tag>.json에 적음(모자라면 못 통과한 안으로 채우고 표시).
 6) 마지막 가능성 검사: 고르기 전에 안마다 노선별 필요 차량을 휴식 규칙(--rule 또는 REST_RULE, 기본 LAW_RT)으로
    다시 셈(기점별, rest_fleet_check.need). 상한 = max(현행을 10분 쉼으로 센 대수 = 인가 차량, 그 안을 10분 쉼으로 센 대수 = 계획한 대수).
    넘는 노선이 하나라도 있으면 '불가'로 고르지 않음(벌점으로 상쇄하지 않음). 휴식 규정 고친 안의 꼬리표도 규칙을 따름(LAW_RT '_law', LAW_OW '_lawow').
사용: python scripts/opt2/final_rank.py <wd|he> --cands a,b,... [--keep tt,optx] [--n 800] [--seed0 51000] [--ks 0.25] [--ds 1]
      [--workers 6] [--tag final_<밤>] [--top 2] [--top-m 8] [--n-eq 400] [--no-repair] [--dry] [--rule LAW_RT]
      마지막 가능성 검사만: python scripts/opt2/final_rank.py <wd|he> --cands a,b --check-rest [--rule LAW_OW]
출력: <OPT2_LOGS>/final_rank_<tag>.md(준비, 노선 보호, 순위), final_pick_<tag>.json, scen_grid_<tag>(.md, _summary, _nights 및 _routes)
      - scen_grid_<tag>_rb(되돌림 안 2차) 및 <OPT2_DATA>/scen_v6_<안>_rb_<밤>.json
"""
import os, sys, time, json, argparse, subprocess, hashlib

os.environ.setdefault('CUDA_VISIBLE_DEVICES', '-1')       # 계획 항 계산은 CPU로 충분(GPU를 쓰지 않음)
os.environ.setdefault('OPT2_W_EVEN', '0')                  # 후보 탐색(we0)과 같은 계획 항 무게
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import opt2cfg

HERE = os.path.dirname(os.path.abspath(__file__))
D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}
THR = (('mean_wait', 0.05), ('p_gt20', 0.005), ('stranded', 1.0), ('passed', 1.0))
RCOLS = [c for c, _ in THR]
COST_ON = False     # main: 노선 표에 cost(노선 손님 불편)가 있으면 True: 보호 판정을 cost로


def scen(p, nt):
    return os.path.join(D, f'scen_v6_{p}_{nt}.json')


def md5(p):
    return hashlib.md5(open(p, 'rb').read()).hexdigest()


def key(p):
    return 'pl_' + p if p.startswith('joint') else p        # scen_grid_eval 안 묶음의 이름


def start_of(p):
    p = p.split('_rb')[0]                                   # 되돌림 안 <안>_rb_<tag>
    for sfx in ('_lawow', '_law', '_r15', '_r30'):          # 휴식 규정 고친 안 꼬리표(rest_fleet_check.LAW_SUFFIX)
        if p.endswith(sfx):
            p = p[:-len(sfx)]
            break
    return p.rsplit('_', 1)[-1]


RULE = None     # main에서 정함(--rule 또는 환경 변수 REST_RULE, 기본 LAW_RT)


def rule_now():
    import rest_fleet_check as rf
    return rf.rest_rule(RULE)


def last_line(r):
    t = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()
    return t[-1][:160] if t else ''


_NET = {}


def net_of(nt):
    if nt not in _NET:
        import sim
        _NET[nt] = sim.Net(nt, speed=True)
    return _NET[nt]


def need_dep(nt, sc):
    """노선별 필요 차량 합 (10분 쉼 conc10_dep, 휴식 규칙 쉼 conc_rule_dep): rest_fleet_check.route_need"""
    import rest_fleet_check as rf
    net = net_of(nt)
    a = b = 0
    for rt, runs in sc.items():
        if rt in net.r:
            x = rf.route_need(net.r[rt], runs, rule_now())
            a += x['conc10_dep']
            b += x['conc_rule_dep']
    return a, b


def law_routes(nt, sc):
    """휴식 규칙 쉼으로 세면 기점별 차량이 10분 쉼보다 더 드는 노선(rest_law_fix가 고칠 수 있는 노선)"""
    import rest_fleet_check as rf
    net = net_of(nt)
    out = set()
    for rt, runs in sc.items():
        if rt in net.r:
            x = rf.route_need(net.r[rt], runs, rule_now())
            if x['conc_rule_dep'] > x['conc10_dep']:
                out.add(rt)
    return out


def rest_check(nt, p):
    """마지막 가능성 검사: 노선마다 휴식 규칙으로 센 필요 차량(기점별)이 상한 = max(현행 10분 쉼 대수, 그 안 10분 쉼 대수)를 넘는지.
    돌려줌: (통과 여부, {노선: (규칙 대수, 상한)} 넘은 노선만, 규칙 대수 합, 상한 합)"""
    import rest_fleet_check as rf
    net = net_of(nt)
    base_sc = json.load(open(scen('base', nt), encoding='utf-8'))
    sc = json.load(open(scen(p, nt), encoding='utf-8'))
    bad, tot, cap_t = {}, 0, 0
    for rt, runs in sc.items():
        if rt not in net.r or not runs:
            continue
        r = net.r[rt]
        need_r = rf.need(r, runs, rule_now())
        cap = max(rf.need(r, base_sc.get(rt, []), 'FIXED10'), rf.need(r, runs, 'FIXED10'))
        tot += need_r
        cap_t += cap
        if need_r > cap:
            bad[rt] = (need_r, cap)
    return (not bad), bad, tot, cap_t


def law_consistent(nt, orig, law):
    o, w = json.load(open(orig, encoding='utf-8')), json.load(open(law, encoding='utf-8'))
    if set(o) != set(w):
        return False, '노선 목록이 다름'
    diff = {rt for rt in o if sorted(map(tuple, o[rt])) != sorted(map(tuple, w[rt]))}
    bad = diff - law_routes(nt, o)
    return (not bad), (f'규정과 상관없는 노선이 다름: {", ".join(sorted(bad))}' if bad else '')


def prep(c, a, nt):
    """후보 하나 → (평가에 넣을 안, 고를 수 있는지, 설명)"""
    rs = os.path.join(D, f'resume_{c}_{nt}.json')
    if os.path.exists(rs):
        try:
            if not json.load(open(rs, encoding='utf-8')).get('done'):
                return None, False, '탐색이 중간 저장 상태(resume done=false): 뺌'
        except Exception:
            return None, False, '이어 돌기 상태 파일을 읽지 못함: 뺌'
    import rest_fleet_check as rf
    sfx = rf.LAW_SUFFIX[rule_now()]
    if not sfx:                     # FIXED10(10분 고정 셈): 고칠 것 없음
        return (c, True, 'FIXED10: 휴식 규정 고치기 안 함') if os.path.exists(scen(c, nt)) else (None, False, '**원본 없음: 뺌**')
    orig, law = scen(c, nt), scen(c + sfx, nt)
    if not os.path.exists(orig):
        if os.path.exists(law):     # 원본 없이 고친 안만 있는 경우: 빼지 말고 그대로 씀
            return c + sfx, True, f'**원본 없음: 휴식 규정 고친 안({sfx})을 그대로 씀(원본과 맞는지 확인 못 함)**'
        return None, False, '**원본 없음(탐색이 안 돌았거나 실패): 뺌**'
    if os.path.exists(law):
        ok, why = law_consistent(nt, orig, law)
        if ok:
            return c + sfx, True, f'휴식 규정 고친 안({sfx})이 이미 있고 원본과 맞음'
        if a.dry:
            return c, False, f'[시험] 옛 _law가 원본과 어긋남({why}): 다시 만들 것'
        stale = law[:-len('.json')] + f'.stale_{time.strftime("%m%d%H%M")}.json'
        os.replace(law, stale)
        print(f'{c}: 옛 _law가 원본과 어긋남({why}) → {os.path.basename(stale)}로 옮기고 다시 만듦', flush=True)
    if a.dry:
        return c, True, '[시험] 휴식 규정 고치기 건너뜀'
    t0 = time.time()
    r = subprocess.run([sys.executable, os.path.join(HERE, 'rest_law_fix.py'), a.night, c, '--rule', rule_now()],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    dt = time.time() - t0
    if os.path.exists(law):
        return c + sfx, True, f'휴식 규정 고침(rest_law_fix {rule_now()}, {dt:.0f}초)'
    if r.returncode == 0:
        return c, True, f'고칠 것 없음: 이미 규정을 지킴({dt:.0f}초)'
    return c, False, f'규정 고치기 실패(코드 {r.returncode}): 재기만 하고 고르지 않음: {last_line(r)}'


def grid(a, plans, tag, n, ks, eq=False):
    """eq=True: 모든 노선에 같은 출발 흔들림(OPT2_DEP_EQ=1, eval_v6의 eq: 보호 선택용)으로, 순위 밤과 다른 밤(seed0 + 5000)에서"""
    cmd = [sys.executable, os.path.join(HERE, 'scen_grid_eval.py'), a.night, '--plans', ','.join(plans), '--n', str(n),
           '--seed0', str(a.seed0 + (5000 if eq else 0)), '--ds', a.ds, '--ks', ks, '--workers', str(a.workers), '--tag', tag, '--routes']
    print('[돌림] ' + ('[eq] ' if eq else '') + ' '.join(cmd[1:]), flush=True)
    env = dict(os.environ, OPT2_DEP_EQ='1') if eq else None
    return subprocess.call(cmd, env=env), ('OPT2_DEP_EQ=1 ' if eq else '') + ' '.join(cmd[1:])


def summary(tag, ds, k):
    s = pd.read_csv(os.path.join(L, f'scen_grid_{tag}_summary.csv'), encoding='utf-8-sig')
    s = s[np.isclose(s['ds'], ds) & np.isclose(s['k'], k)]
    return {(r['안'][3:] if r['안'].startswith('pl_') else r['안']): r for _, r in s.iterrows()}


def route_flags(R, ds, k, name, ref):
    """노선별 같은 짝 차이(name − ref): {노선: (나빠진 항목, Δ처음 대기, se)}.
    'cost' = 노선 손님 불편(처음 대기 합 + 20분 넘김 20 + 못 탐 60) 차이를 기준 안 승객 수로 나눈 1인당 값이
    max(2 × se, 0.05분)를 넘으면 나빠짐: 못 탄 손님을 줄이며 대기가 조금 는 노선은 나빠짐으로 보지 않음(맞바꿈)"""
    cols = RCOLS + [c for c in ('cost', 'n') if c in R.columns]
    s = R[np.isclose(R['ds'], ds) & np.isclose(R['k'], k)]
    x = s[s['name'] == key(name)].set_index(['route', 'seed'])[cols]
    y = s[s['name'] == key(ref)].set_index(['route', 'seed'])[cols]
    if x.empty or y.empty:
        return None
    g = (x - y).dropna(how='all').groupby(level='route')
    m, se = g.mean(), g.std(ddof=1).div(np.sqrt(g.count()))
    nb = y.groupby(level='route')['n'].mean() if 'n' in cols else None
    out = {}
    for rt in m.index:
        w = [c for c, thr in THR if m.loc[rt, c] > max(2 * se.loc[rt, c], thr)]
        if nb is not None and 'cost' in cols and nb.get(rt, 0) > 0:
            cpp, spp = m.loc[rt, 'cost'] / nb[rt], se.loc[rt, 'cost'] / nb[rt]
            if cpp > max(2 * spp, 0.05):
                w.append('cost')
        out[rt] = (w, float(m.loc[rt, 'mean_wait']), float(se.loc[rt, 'mean_wait']))
    return out


def bad_wait(fk):
    """{k: flags} → 어느 k에서라도 나빠지는 노선(합집합). 노선 불편(cost)을 잰 표면 cost로, 없으면(cost 열이 없는 표) 처음 대기로 판정"""
    crit = 'cost' if COST_ON else 'mean_wait'
    out = set()
    for fl in (fk or {}).values():
        out |= {rt for rt, (w, _, _) in (fl or {}).items() if crit in w}
    return sorted(out)


def fmt_flags(fk, only_bad=True):
    if fk is None:
        return '(값 없음)'
    parts = []
    for k, fl in fk.items():
        if fl is None:
            parts.append(f'k{k:g}: (값 없음)')
            continue
        xs = [f'{rt} {m:+.3f}±{s:.3f}' + (f'({",".join(w)})' if w else '') for rt, (w, m, s) in sorted(fl.items(), key=lambda z: -z[1][1])
              if (w or not only_bad)]
        parts.append(f'k{k:g}: ' + (', '.join(xs[:5]) if xs else '없음'))
    return ' / '.join(parts)


def plan_J(nt, names):
    """계획 항 J_plan(혼잡, 만차 및 배차 고르기 무게 OPT2_W_EVEN): 못 구하면 {}"""
    try:
        import joint_validate as jvm
        return {p: float(jvm.plan_terms(nt, p)['J_plan']) for p in names}
    except Exception as e:
        print(f'[알림] 계획 항을 못 구함({type(e).__name__}: {str(e)[:120]}): ΔJ_user로만 줄 세움', flush=True)
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--cands', required=True)
    ap.add_argument('--keep', default='tt,optx')
    ap.add_argument('--n', type=int, default=800)
    ap.add_argument('--seed0', type=int, default=51000)
    ap.add_argument('--ks', default='0.25')
    ap.add_argument('--ds', default='1')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--tag', default='')
    ap.add_argument('--top', type=int, default=2)
    ap.add_argument('--rank-k', default='0.25', help='순위를 정하는 k(공식 std 평가)')
    ap.add_argument('--n-eq', type=int, default=400, help='노선 보호 확인(eq) 밤 수')
    ap.add_argument('--top-m', type=int, default=8, help='노선 보호를 확인할 순위 위 후보 수')
    ap.add_argument('--no-repair', action='store_true', help='현행 되돌림 안을 만들지 않음')
    ap.add_argument('--require', default='', help='꼭 재야 하는 후보(쉼표): 하나라도 빠지면 표는 쓰되 종료 코드 4')
    ap.add_argument('--dry', action='store_true', help='준비만 보여 줌(휴식 규정 고치기, 평가 없음)')
    ap.add_argument('--rule', default=None, help='휴식 규칙(LAW_RT, LAW_OW, FIXED10, R15, R30, 없으면 환경 변수 REST_RULE, 그것도 없으면 LAW_RT)')
    ap.add_argument('--check-rest', action='store_true', help='--cands 안들의 마지막 가능성 검사만 하고 끝냄')
    a = ap.parse_args()
    global RULE
    import rest_fleet_check as rf
    RULE = rf.rest_rule(a.rule)
    os.environ['REST_RULE'] = RULE                         # 부르는 rest_law_fix 및 평가도 같은 규칙
    nt, tag = NT[a.night], a.tag or f'final_{a.night}'
    if a.check_rest:
        bad_n = 0
        for p in [c for c in a.cands.split(',') if c]:
            if not os.path.exists(scen(p, nt)):
                print(f'{p}: 없음')
                bad_n += 1
                continue
            ok, bad, tot, cap = rest_check(nt, p)
            bad_n += 0 if ok else 1
            print(f'{p}, {nt}, {RULE}: ' + ('통과' if ok else '불가') + f': 필요 {tot}대 / 상한 {cap}대' +
                  ('' if ok else ', 넘는 노선 ' + ', '.join(f'{rt} {x}>{c}' for rt, (x, c) in sorted(bad.items()))))
        return 0 if bad_n == 0 else 5
    keep = [k for k in a.keep.split(',') if k and os.path.exists(scen(k, nt))]
    cands = list(dict.fromkeys(c for c in a.cands.split(',') if c))
    rows, plans, pickable, origin, seen = [], [], {}, {}, {}
    for c in cands:
        p, ok, why = prep(c, a, nt)
        if p:
            h = md5(scen(p, nt))
            if h in seen:
                rows.append((c, '-', f'{seen[h]}와 내용이 같음: 뺌'))
                continue
            seen[h] = p
            plans.append(p)
            origin[p] = c
            if ok:
                pickable[p] = c
        rows.append((c, p or '-', why))
        print(f'{c}: {why}', flush=True)
    os.makedirs(L, exist_ok=True)
    mdp = os.path.join(L, f'final_rank_{tag}.md')
    ds0, k0 = float(a.ds.split(',')[0]), float(a.ks.split(',')[0])
    md = [f'# 최종 순위: {nt}, {time.strftime("%Y-%m-%d %H:%M")}', '',
          f'- 후보 {len(cands)}개 → 평가 {len(plans)}개, 기준 안 {", ".join(keep)}, 새 밤 {a.n}벌(seed0 {a.seed0}), k {a.ks}, 수요 배율 {a.ds}',
          f'- 순위: 공식 평가(std, k {a.rank_k}, {a.n}밤). 노선 보호: 순위 위 {a.top_m}개만 모든 노선 같은 흔들림(eq, eval_v6의 보호 선택용)으로 '
          f'{a.n_eq}밤, k {a.ks}에서 현행과 같은 짝으로 견줌: 노선 손님 불편(처음 대기 합 + 20분 넘김 20 + 못 탐 60) 1인당 차이가 '
          f'max(2 × se, 0.05분)를 넘으면 나빠짐(std는 현행과 같은 노선에 작은 흔들림을 줘 되돌리기만 해도 득을 보고, '
          f'처음 대기만 보면 못 탄 손님을 줄인 노선까지 되돌림). 되돌림 안(_rb) = 그런 노선을 현행 시간표로(차량 수가 늘면 안 만듦).',
          '', '## 후보 준비', '', '| 이름 | 평가에 넣은 안 | 어떻게 |', '|---|---|---|']
    md += [f'| {x} | {y} | {z} |' for x, y, z in rows]
    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    req0 = [x for x in a.require.split(',') if x]
    miss0 = [c for c in req0 if c not in set(origin.values())]
    if miss0 and not a.dry:     # 평가 전에 멈춤: final_pick을 쓰지 않아 뒤 작업이 빠진 채 돌지 않게
        md += ['', f'**[오류] 꼭 재야 할 후보가 빠짐: {", ".join(miss0)}: 평가하지 않고 멈춤(입력 파일을 준비한 뒤 다시). 종료 코드 4**', '']
        open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
        print('[오류] 꼭 재야 할 후보가 빠짐:', ', '.join(miss0), flush=True)
        return 4
    if a.dry:
        print(f'[시험] 평가 안 {len(plans)}개: {", ".join(plans)}', flush=True)
        return 0
    global COST_ON
    KS = [float(x) for x in a.ks.split(',') if x]          # 노선 보호 판정 k: 한 k에서라도 나빠지면 못 통과
    kr = float(a.rank_k)                                   # 순위 k(공식 std 평가)
    k0 = kr
    rc, cmd1 = grid(a, keep + plans, tag, a.n, f'{kr:g}')
    if rc != 0:
        print(f'[오류] scen_grid_eval 종료 코드 {rc}', flush=True)
        return rc
    S = summary(tag, ds0, kr)
    JP = plan_J(nt, ['base'] + plans)

    def full_of(p, r):
        djp = (JP[p] - JP['base']) if (p in JP and 'base' in JP) else None
        return float(r['dJ']) + (djp or 0.0), djp
    # 노선 보호 판정 및 되돌릴 노선 고르기는 순위 위 --top-m개만, 모든 노선 같은 흔들림(eq)으로: 공식 std는 현행과 같은
    # 노선에 작은 흔들림을 줘 현행으로 되돌리기만 해도 거저 득을 봄(std로는 좋아 보이던 되돌림 안이 eq로는 나빠지기도 함)
    ranked = sorted([p for p in plans if p in pickable and p in S], key=lambda p: full_of(p, S[p])[0])
    top = ranked[:a.top_m]
    info, cmd_e = {}, ''
    if top:
        rc_e, cmd_e = grid(a, keep + top, tag + '_eq', a.n_eq, a.ks, eq=True)
        if rc_e == 0:
            Re = pd.read_csv(os.path.join(L, f'scen_grid_{tag}_eq_routes.csv'), encoding='utf-8-sig')
            COST_ON = 'cost' in Re.columns
            for p in top:
                info[p] = {'base': {k: route_flags(Re, ds0, k, p, 'base') for k in KS},
                           'start': {k: route_flags(Re, ds0, k, p, start_of(p)) for k in KS} if start_of(p) in keep else None}
            for k_ in keep:
                info[k_] = {'base': {k: route_flags(Re, ds0, k, k_, 'base') for k in KS}, 'start': None}
        else:
            print(f'[오류] eq 노선 보호 확인 종료 코드 {rc_e}: 보호를 확인 못 한 채 고름', flush=True)
    # 현행 되돌림 안(위 후보 가운데 eq에서 나빠지는 노선만 되돌림)
    variants, vrows = [], []
    if not a.no_repair and info:
        base_sc = json.load(open(scen('base', nt), encoding='utf-8'))
        for p in top:
            bad = bad_wait(info[p]['base'])
            if not bad:
                continue
            sc = json.load(open(scen(p, nt), encoding='utf-8'))
            new = {rt: (base_sc[rt] if rt in bad and rt in base_sc else runs) for rt, runs in sc.items()}
            (n0, l0), (n1, l1) = need_dep(nt, sc), need_dep(nt, new)
            if n1 > n0 or l1 > l0:     # 10분 쉼 및 규정 쉼 둘 다 차가 늘면 안 만듦(현행 N30은 규정 쉼이면 1대 더 듦)
                vrows.append(f'| {p} | {", ".join(bad)} | 만들지 않음(차 10분 쉼 {n0} → {n1}, 규정 쉼 {l0} → {l1}대) |')
                continue
            v = f'{p}_rb_{tag}'        # 순위 꼬리표를 붙여 다른 순위 작업과 파일이 겹치지 않게
            json.dump(new, open(scen(v, nt), 'w', encoding='utf-8'), ensure_ascii=False)
            variants.append(v)
            origin[v] = origin.get(p, p)
            if p in pickable:
                pickable[v] = pickable[p]
            vrows.append(f'| {p} | {", ".join(bad)} | {v} (차 10분 쉼 {n0} → {n1}, 규정 쉼 {l0} → {l1}대) |')
    S2, cmd2, cmd2e = {}, '', ''
    if variants:
        rc2, cmd2 = grid(a, keep + variants, tag + '_rb', a.n, f'{kr:g}')
        rc2e, cmd2e = grid(a, keep + variants, tag + '_rb_eq', a.n_eq, a.ks, eq=True)
        if rc2 == 0 and rc2e == 0:
            S2 = summary(tag + '_rb', ds0, kr)
            R2e = pd.read_csv(os.path.join(L, f'scen_grid_{tag}_rb_eq_routes.csv'), encoding='utf-8-sig')
            for v in variants:
                info[v] = {'base': {k: route_flags(R2e, ds0, k, v, 'base') for k in KS},
                           'start': {k: route_flags(R2e, ds0, k, v, start_of(v)) for k in KS} if start_of(v) in keep else None}
            JP.update(plan_J(nt, variants))
        else:
            print(f'[오류] 되돌림 안 평가 종료 코드 std {rc2}, eq {rc2e}: 되돌림 안 없이 고름', flush=True)
            variants = []
    allp = plans + variants
    rk = []
    for p in allp:
        r = (S2 if p in variants else S).get(p)
        if r is None:
            continue
        djp = (JP[p] - JP['base']) if (p in JP and 'base' in JP) else None
        checked = p in info
        bw = bad_wait(info[p]['base']) if checked else []
        rk.append({'plan': p, 'search': origin.get(p, p), 'variant': p in variants, 'pickable': p in pickable,
                   'dJ': float(r['dJ']), 'se': float(r['se']), 'dJ_pct': float(r['dJ_pct']), 'dJ_plan': djp,
                   'dJ_full': float(r['dJ']) + djp if djp is not None else None, 'd_mean_wait': float(r['d_mean_wait']),
                   'd_stranded': float(r['d_stranded']), 'checked': checked, 'route_ok': checked and not bw, 'worse_vs_base': bw,
                   'flags_base': fmt_flags(info[p]['base']) if checked else '(보호 확인 안 함: 순위 위 후보가 아님)',
                   'flags_start': fmt_flags(info[p]['start']) if checked else ''})
    use_full = all(z['dJ_full'] is not None for z in rk) and bool(rk)
    sk = (lambda z: z['dJ_full']) if use_full else (lambda z: z['dJ'])
    rk.sort(key=sk)
    rest_rows = []
    for z in rk:                                  # 마지막 가능성 검사(휴식 규칙): 불가면 고르지 않음
        ok_r, bad_r, tot_r, cap_r = rest_check(nt, z['plan'])
        z['rest_ok'], z['rest_rule'], z['rest_need'], z['rest_cap'] = ok_r, RULE, tot_r, cap_r
        z['rest_bad'] = {rt: list(v) for rt, v in bad_r.items()}
        rest_rows.append(f"| {z['plan']} | {tot_r} | {cap_r} | " + ('통과' if ok_r else '**불가**: ' + ', '.join(f'{rt} {x}>{c}' for rt, (x, c) in sorted(bad_r.items()))) + ' |')
    good = [z for z in rk if z['pickable'] and z['route_ok'] and z['rest_ok']]
    rest = [z for z in rk if z['pickable'] and z['rest_ok'] and z['checked'] and not z['route_ok']] + \
        [z for z in rk if z['pickable'] and z['rest_ok'] and not z['checked']]
    picks = [z['plan'] for z in (good + rest)[:a.top]]
    json.dump({'night': a.night, 'tag': tag, 'made': time.strftime('%Y-%m-%d %H:%M'), 'n': a.n, 'seed0': a.seed0, 'ds': ds0, 'k': k0,
               'rank_by': 'dJ_full' if use_full else 'dJ_user', 'picks': picks,
               'picks_route_ok': [p for p in picks if any(z['plan'] == p and z['route_ok'] for z in rk)], 'rank': rk},
              open(os.path.join(L, f'final_pick_{tag}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    crit_s = '노선 손님 불편(처음 대기 + 20분 넘김 + 못 탐)' if COST_ON else '처음 대기 평균'
    md += ['', f'## 현행 되돌림 안(위 {a.top_m}개 후보, eq, {crit_s} 기준)', '', '| 안 | 현행보다 나빠지는 노선 | 되돌림 안 |', '|---|---|---|'] \
        + (vrows or ['| - | 없음 | - |'])
    md += ['', '## 기준 안의 노선(현행 대비, eq)', ''] + [f'- {k}: {fmt_flags(info[k]["base"])}' for k in keep if k in info]
    md += ['', f'## 마지막 가능성 검사: 휴식 규칙 {RULE}(노선, 기점별 필요 차량 ≤ max(인가 = 현행 10분 쉼, 그 안 10분 쉼), 불가면 고르지 않음)', '',
           '| 안 | 규칙 필요 대수 | 상한 합 | 판정 |', '|---|---|---|---|'] + (rest_rows or ['| - | - | - | - |'])
    md += ['', f'## 순위(공식 std, 수요 × {ds0:g}, k {kr:g}, {"ΔJ_full = ΔJ_user + Δ계획 항" if use_full else "ΔJ_user"} 작은 순): '
           f'노선 보호(eq, {crit_s}, 현행 대비, k {a.ks} 모두)를 통과한 안에서 위 {a.top}개를 고름(★). '
           f'표의 노선 항목 괄호는 나빠진 항목(cost = 노선 손님 불편, 1인당 0.05분 넘게).', '',
           '| 순위 | 안 | ΔJ_user ± se | Δ계획 항 | ΔJ_full | Δ처음 대기(분) | 노선 보호(현행) | 현행 대비 나빠지는 노선 | 시작 안 대비 나빠지는 노선 |',
           '|---|---|---|---|---|---|---|---|---|']
    for i, z in enumerate(rk):
        jp = '' if z['dJ_plan'] is None else format(z['dJ_plan'], '+,.0f')
        jf = '' if z['dJ_full'] is None else format(z['dJ_full'], ',.0f')
        star = ' ★' if z['plan'] in picks else ''
        note = '' if z['pickable'] else ' (고르지 않음)'
        ok = '통과' if z['route_ok'] else '못 통과'
        md.append(f"| {i + 1}{star} | {z['plan']}{note} | {z['dJ']:,.0f} ± {z['se']:,.0f} | {jp} | {jf} | {z['d_mean_wait']:+.3f} | "
                  f"{ok} | {z['flags_base']} | {z['flags_start']} |")
    if not any(z['rest_ok'] for z in rk if z['pickable']):
        md += ['', f'**[오류] 휴식 규칙 {RULE}을 지키는 안이 없음: 고르지 않음(rest_law_fix로 맞춘 뒤 다시)**']
        print(f'[오류] 휴식 규칙 {RULE}을 지키는 안이 없음', flush=True)
    if not good:     # 노선 보호를 통과한 안이 없으면 크게 알림(고르기는 못 통과한 안으로 채움)
        md += ['', '**[경고] 노선 보호(현행 대비, 모든 k)를 통과한 안이 없음: 위 안은 못 통과한 안으로 채움. 노선 표를 보고 정할 것**']
        print('[경고] 노선 보호를 통과한 안이 없음', flush=True)
    md += ['', '```', cmd1] + ([cmd_e] if cmd_e else []) + ([cmd2, cmd2e] if cmd2 else []) + ['```', '']
    req = [x for x in a.require.split(',') if x]
    miss_req = [c for c in req if c not in set(origin.values())]
    if miss_req:
        md += ['', f'**[오류] 꼭 재야 할 후보가 빠짐: {", ".join(miss_req)}: 입력 파일을 준비한 뒤 다시 돌릴 것(종료 코드 4)**', '']
    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('고른 안:', ', '.join(picks) or '(없음)', ', 노선 보호 통과:', ', '.join(z['plan'] for z in good[:a.top]) or '없음', flush=True)
    if miss_req:
        print('[오류] 꼭 재야 할 후보가 빠짐:', ', '.join(miss_req), flush=True)
        return 4
    return 0 if picks else 3


if __name__ == '__main__':
    sys.exit(main())
