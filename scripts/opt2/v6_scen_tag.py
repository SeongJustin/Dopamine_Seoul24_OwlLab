"""v6 예산 곡선으로 시나리오 만들기(꼬리표판): v6<꼬리표>_curves에서 골라 scen_v6<꼬리표>_*로 저장. 그 밖은 v6_scen과 같음
 - 곡선은 opt_v6(손질 뒤 실행 가능성 판정).
 - 평가기 보호(v6_guard.py → data/v6_simguard_<밤유형>.json): {'tt': [노선], 'excl': {노선: [n, ...]}}
   tt = 현행 운행 수에서 현행 시간표를 씀, excl = 그 운행 수를 고를 수 없게 함(선택용 난수 3000~, 흔들림 같게, 첫차 전 도착 30, 10분 및 지나침 포함).
 - 목표 우선을 판정 정의 셋으로: goal(계획 P20, 첫차 전 도착 30분), goal_nopre(첫차 전 도착을 뺀 P20 = 폭 0분), goal_lead10(폭 10분).
   goal_ext: 운행 시간대 묶기로 5%를 못 맞추는 노선에 한해 막차 늦추기 허용을 크게 푼 곡선(v6_curves_ext, 막차 시각 변경 및 공지 필요)에서 고름.
   막차를 늦춰도 5%를 못 맞추는 노선은 바꾸지 않음(목표 우선 안 그대로).
실행 가능성 절대 기준: opt_v6.feasible.
비용: 하한 = 늘어난 운행 시간 × 37,893원(운행 시간 비례: 2024 표준운송원가 가동비 735,978원 ÷ 하루 약 19.42시간: 기사 인건비, 연료 및 타이어;
          야간 가산, 교대 최소 근무 및 차고지 회송 빠짐), 상한 = 늘어난 차 × 896,815원(차 1대 및 1일 표준운송원가 전부 = 가동비 + 보유비 160,837원, 보수적).
목표 우선: 노선마다 보호 조건을 지키는 n 가운데 계획 20분 초과 ≤ 5% 및 평균 ≤ 20분이면 가장 싼 n.
          못 맞추면 '도달할 수 있는 가장 작은 계획 20분 초과 + δ(0.3%p)' 안에서 가장 싼 n(평평한 구간의 소수점 차이로 고르지 않게). δ 0.1 및 0.5%p 민감도도 냄.
사용: python3 v6_scen_tag.py <평일|휴일전날|he|wd> [꼬리표]  (꼬리표는 env V6TAG로도)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json
import pandas as pd
import opt_v6 as o

D = o.D
ntype = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
TAG = os.environ.get('V6TAG', sys.argv[2] if len(sys.argv) > 2 else '')   # 곡선 및 결과 이름 꼬리표(w = 실무 정원, pm = 두 곡선을 칸마다 더 나은 쪽으로 합친 곡선)
J = json.load(open(f"{D}/v6{TAG}_curves_{ntype}.json", encoding='utf-8'))
base_d = J['base']
curves = {rt: {int(n): c for n, c in cv.items()} for rt, cv in J['curves'].items()}
base = json.load(open(f"{D}/scen_v6_base_{ntype}.json", encoding='utf-8'))
base_alloc = {rt: len(v) for rt, v in base.items()}
H0 = sum(base_d[rt]['hours'] for rt in base)
V0 = sum(base_d[rt]['vehicles'] for rt in base)
EXT = None
if os.path.exists(f"{D}/v6_curves_ext_{ntype}.json"):
    E = json.load(open(f"{D}/v6_curves_ext_{ntype}.json", encoding='utf-8'))
    EXT = {rt: {int(n): c for n, c in cv.items()} for rt, cv in E['curves'].items()}
    EXT_TOL = E['tol_last']
rows = []


def row(name, alloc, note, src):
    s = {'runs': 0, 'hours': 0.0, 'J': 0.0, 'wait_pm': 0.0, 'pax': 0.0, 'over20': 0.0, 'crowd_pm': 0.0, 'crush_pm': 0.0, 'vehicles': 0.0, 'stranded': 0.0}
    ext_max = 0.0
    for rt, n in alloc.items():
        c = src(rt, n); s['runs'] += n
        for k in ('hours', 'J', 'wait_pm', 'pax', 'over20', 'crowd_pm', 'crush_pm', 'vehicles', 'stranded'):
            s[k] += c[k]
        ext_max = max(ext_max, c.get('last_ext_max', 0.0))
    dh = s['hours'] - H0; dv = s['vehicles'] - V0
    low = dh * o.COST_PER_HOUR
    high = max(low, dv * o.COST_PER_BUS_DAY if dv > 0 else 0.0)
    pb = s['pax'] - s['stranded']
    rows.append({'scenario': name, 'runs': s['runs'], 'vehicles': int(round(s['vehicles'])), 'extra_veh': int(round(dv)),
                 'hours': round(s['hours'], 1), 'extra_h': round(dh, 2), 'cost_low': int(round(low, -3)), 'cost_high': int(round(max(high, low), -3)),
                 'mean_wait': round(s['wait_pm'] / pb, 2), 'p_over20': round(s['over20'] / pb, 4), 'stranded': round(s['stranded'], 1),
                 'crowd_pm': round(s['crowd_pm']), 'crush_pm': round(s['crush_pm']), 'J': round(s['J']), 'last_ext_max': round(ext_max, 2), 'note': note,
                 **{rt: alloc[rt] for rt in sorted(alloc)}})


SGJ = json.load(open(f"{D}/v6_simguard_{ntype}.json", encoding='utf-8')) if os.path.exists(f"{D}/v6_simguard_{ntype}.json") else {'tt': [], 'excl': {}, 'excl_ext': {}}
if EXT:
    for rt, ns_ in SGJ.get('excl_ext', {}).items():
        for n in ns_:
            EXT.get(rt, {}).pop(int(n), None)
for rt in SGJ['tt']:                             # 평가기에서 현행보다 나빠진 노선: 운행 수가 현행과 같으면 현행 시간표를 그대로 씀
    n0 = base_alloc[rt]
    curves[rt][n0] = dict(base_d[rt]); curves[rt][n0]['runs'] = [list(x) for x in base[rt]]
for rt, ns_ in SGJ['excl'].items():              # 평가기에서 나빠진 (노선, 운행 수)는 고르지 않음
    for n in ns_:
        if n != base_alloc[rt]:
            curves[rt].pop(int(n), None)
print('평가기 보호: 현행 시간표', SGJ['tt'], '/ 고르지 않는 운행 수', SGJ['excl'])
GF = []
for rt in curves:
    n0 = base_alloc[rt]; c = curves[rt][n0]; b = base_d[rt]
    if not (o.feasible(c) and o.plan_ok(c, b)):
        curves[rt][n0] = dict(base_d[rt]); curves[rt][n0]['runs'] = [list(x) for x in base[rt]]; GF.append(rt)
print('계획 보호 조건(또는 실행 불가)으로 현행 시간표를 쓰는 노선(현행 운행 수일 때):', GF)


def put(name, alloc, note, src=None):
    src = src or (lambda rt, n: curves[rt][n])
    scen = {rt: src(rt, alloc[rt])['runs'] for rt in sorted(alloc)}
    json.dump(scen, open(f"{D}/scen_v6{TAG}_{name}_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
    row(name, alloc, note, src)


row('base', base_alloc, '현행(여러 밤 중앙값)', lambda rt, n: base_d[rt])
put('tt', base_alloc, '시간표만(노선별 운행 수 그대로)')
opt = o.options(curves, base_d, guard=True)
excluded = {rt: [n for n in sorted(curves[rt]) if n not in [x[0] for x in opt[rt]]] for rt in curves}
print('보호 조건, 실행 가능성으로 뺀 n:', {rt: v for rt, v in excluded.items() if v})
for extra in (0, 10, 20, 40, 60, 80, 120, 160):
    alloc = o.dp_alloc(opt, H0 + (0.5 if extra == 0 else extra))
    if alloc is None:
        print('가능한 배분 없음', extra); continue
    put('fixed' if extra == 0 else f'add{extra}', alloc, '예산 고정(운행 시간 ≤ 현행 + 0.5시간)' if extra == 0 else f'현행 + {extra}시간')


def safe_pts(cv, b):
    return [n for n in sorted(cv) if o.feasible(cv[n]) and o.plan_ok(cv[n], b)]


def goal_pick(cv, b, delta, key, mkey):
    safe = safe_pts(cv, b)
    ok = [n for n in safe if cv[n][key] <= 0.05 and cv[n][mkey] <= 20.0]
    if ok:
        return min(ok, key=lambda n: cv[n]['hours']), None
    pool = safe or [n for n in cv if o.feasible(cv[n])]
    pmin = min(cv[n][key] for n in pool)
    n = min((n for n in pool if cv[n][key] <= pmin + delta), key=lambda n: cv[n]['hours'])
    return n, (round(cv[n][key] * 100, 2), round(pmin * 100, 2))


def goal_alloc(delta, key='p_over20', mkey='mean_wait'):
    goal, flag = {}, []
    for rt, cv in curves.items():
        goal[rt], f = goal_pick(cv, base_d[rt], delta, key, mkey)
        if f:
            flag.append((rt, goal[rt]) + f)
    return goal, flag


goal, flag = goal_alloc(0.003)
put('goal', goal, '목표 우선(노선별 계획 P20 ≤ 5%, 평균 ≤ 20분, 현행보다 나쁘지 않음, 가장 싼 n; 못 맞추면 최소 + 0.3%p 안 가장 싼 n)')
print('목표 못 맞춘 노선(노선, 고른 n, 계획 P20 %, 도달 최소 %):', flag)
g0, f0 = goal_alloc(0.003, 'p_over20_lead0', 'mean_wait_lead0')
put('goal_nopre', g0, '목표 우선: 판정 P20에서 첫차 전 도착을 뺌(폭 0분)')
print('목표 못 맞춘 노선(첫차 전 도착 뺀 P20):', f0)
g10, f10 = goal_alloc(0.003, 'p_over20_lead10', 'mean_wait_lead10')
put('goal_lead10', g10, '목표 우선: 판정 P20을 첫차 전 도착 폭 10분으로')
print('목표 못 맞춘 노선(폭 10분 P20):', f10)
for dl in (0.001, 0.005):
    g2, _ = goal_alloc(dl)
    row(f'goal_d{int(dl * 1000)}', g2, f'목표 우선 δ = {dl * 100:.1f}%p(민감도)', lambda rt, n: curves[rt][n])
if EXT:                                           # 막차 시각 변경안: 못 맞춘 노선만 ext 곡선에서
    gx, fx, srcx = dict(goal), [], {}
    for rt in [f[0] for f in flag if f[0] in EXT]:
        n, f = goal_pick(EXT[rt], base_d[rt], 0.003, 'p_over20', 'mean_wait')
        if f is None:                                  # 막차를 늦춰 5%를 맞출 때만 막차 변경안을 씀
            gx[rt] = n; srcx[rt] = EXT[rt]
        fx.append((rt, n, round(EXT[rt][n]['p_over20'] * 100, 2), round(EXT[rt][n].get('last_ext_max', 0.0), 1), f, '씀' if f is None else '안 씀(늦춰도 못 맞춤: 목표 우선 안 그대로)'))
    put('goal_ext', gx, f'목표 우선 + 못 맞춘 노선은 막차 늦추기 허용 {EXT_TOL:g}분(막차 시각 변경, 공지 필요)',
        lambda rt, n: (srcx[rt][n] if rt in srcx else curves[rt][n]))
    print('막차 시각 변경안(노선, n, 계획 P20 %, 막차 가장 많이 늦춘 분, 못 맞춤이면 (P20, 최소)):', fx)
df = pd.DataFrame(rows)
df.to_csv(f"{opt2cfg.LOGS}/v6_scenarios{TAG}_{ntype}.csv", index=False, encoding='utf-8-sig')
pd.set_option('display.width', 280)
print(df.drop(columns=['note']).to_string(index=False))
