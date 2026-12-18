"""2단계 최적화 v6: 현행안과 노선별 시간표 곡선(운행 수 n마다 가장 좋은 시간표) 만들기
 - 현행안(baseline_v3): 재구성한 운행(prep_trips.py)을 같은 밤 유형 여러 밤(NIGHTS)에서 출발 자리별 중앙값으로 합침.
   TOPIS 시간대 운행 횟수(TOPIS_RUNS)보다 적으면 가장 큰 출발 틈 가운데에 채움(마지막 수단). 점검표(밤별 기점/반대쪽 끝 출발 수,
   TOPIS 시간대 운행 횟수와의 차이)를 함께 찍음.
 - 목적식(fastcost5, RouteCost): 승객 도착 창을 현행 시간표로 고정, 승차 실패한 승객 1명 = 60분, 평균 대기 및 20분 초과의 분모는 탄 승객.
   견고 목적식 J = (J[첫차 전 도착 폭 30분] + J[폭 10분]) ÷ 2. 평균 대기, 20분 초과 및 승차 실패한 승객 등 세부 지표는 폭 30분 값,
   폭 10분 값은 J10 및 crowd10 등으로 따로 둠.
 - 운행 시간대 묶기: 정류소마다 첫 통과는 현행과 같게(앞당기기 및 늦추기 0분), 막차(마지막 통과)는 당기지 않고 늦추기는 5분(TOL)까지.
   넘친 분 × WSPAN 1,000 벌점.
 - 곡선(curve): 노선마다 운행 수 n = 현행 − 3(최소 3) ~ 현행 + 12에서 담금질(anneal) 뒤 손질(repair: 허용을 넘긴 막차 및 첫차를 만든
   운행을 넘친 만큼 옮김, 벌점을 줄일 때만 받음). 곡선 점마다 계획 20분 초과를 첫차 전 도착 폭 0 및 10분으로도 냄(목표 판정 정의 셋).
 - 실행 가능(feasible): 차량 벌점 0, 그 밖 벌점 0 및 운행 시간대 벌점 ≤ 10(넘친 양 합 0.01분).
 - 계획 보호(plan_ok): J, 평균 대기, 20분 초과 및 승차 실패한 승객이 현행 이하, 정원 초과 부담(폭 30분과 10분의 평균)은 현행 + max(30 승객×분, 5%) 이하.
 - 구간 시간: 노선별 보정 배율(data/speed_factor.json)을 곱한 Net(speed=True).
 - 차량 벌점의 '한 바퀴 뒤 쉼': 휴식 규칙 REST_RULE(rest_fleet_check, 기본 LAW_RT = 법정 및 왕복 해석)로
   노선마다 정함(RouteCost.turn = 그 노선에서 나올 수 있는 규칙 쉼의 최댓값, N30은 LAW_RT 15분 및 LAW_OW 20분).
   REST_RULE=FIXED10이면 한 바퀴 뒤 10분 셈(TURN)과 같음. 현행안 재구성(baseline_v3)은 규칙과 상관없이 10분 그대로.
 - options 및 dp_alloc(예산 안에서 노선마다 n을 하나씩 고르는 배낭 문제)과 비용 상수(COST_PER_HOUR 등)는 v6_scen.py 등이 가져다 씀.
결과: data/scen_v6_base_<밤>.json(현행안), data/v6_curves_<밤>.json(현행 지표 base, 곡선 curves 및 meta)
  --ext <허용 분> <노선,...>: 막차 늦추기 허용을 크게 푼 곡선(막차 시각 변경안, 공지 필요, 현행 운행 수 ~ +12회)
      → data/v6_curves_ext_<밤>.json(먼저 만든 scen_v6_base를 씀)
사용: python3 opt_v6.py <평일|휴일전날|he|wd> [탐색 수=8000] [--ext <막차 허용 분> <노선,노선,...>]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, math, time
import numpy as np, pandas as pd
import sim
import fastcost5 as fc
import rest_fleet_check as rfc         # 휴식 규칙 한 곳(REST_RULE)

D = opt2cfg.DATA
W20, WCAP, WCRUSH, CAP, CRUSH = 1.0, 1.0, 10.0, 50.0, 70.0
WSPAN, TOL, WFLEET, TURN = 1000.0, 5.0, 1000.0, 10.0     # WSPAN: 운행 시간대 벌점 무게(넘친 분 × 1,000), TOL: 막차 늦추기 허용(분), WFLEET: 차량 벌점 무게, TURN: 10분 고정 셈(FIXED10)의 한 바퀴 뒤 쉬는 분
REST_RULE = rfc.rest_rule()            # 휴식 규칙(환경 변수 REST_RULE, 기본 LAW_RT): 목적식의 차량 벌점, 차량 수 셈(RouteCost.turn 및 max_conc)
TOL_IN, W_STRAND = 0.0, 60.0          # 안쪽 줄이기 허용 0분, 승차 실패한 승객 1명 = 60분
TOL_OUT_FIRST, LEAD = 0.0, 30.0       # 첫차 앞당기기 허용 0분, 첫차 전 도착 폭 30분(민감도는 평가에서 10분)
SPAN_FEAS = 10.0                       # 실행 가능 = 운행 시간대 벌점 ≤ 10(넘친 양 합 0.01분), 손질(repair) 뒤에 판정
LEAD_ALT = 10.0                        # 견고 목적식: J = (J[폭 30분] + J[폭 10분]) ÷ 2. None이면 폭 30분만 쓰는 목적식
CROWD_TOL_ABS, CROWD_TOL_REL = 30.0, 0.05   # 계획 보호의 정원 초과 허용: 두 가정 평균이 현행 + max(30 승객×분, 5%)까지(아주 작은 차이로 되돌리지 않게)
FLEET0 = {'N30': 4}
LOOPS = {'N30': 2}
END_MAX0, DEP_FLOOR = 360.0, -70.0
COST_PER_HOUR = 37893
COST_PER_BUS_DAY = 896815      # 2024 표준운송원가 대형 1대 하루(가동비 735,978 + 보유비 160,837: 감가상각, 보험, 정비, 관리 및 차고지 등)
# 37,893원/시간 = 가동비 735,978 ÷ 하루 약 19.4시간(운전직 인건비, 연료 및 타이어) → 운행 시간 비용에 기사 및 연료가 들어 있음
TOPIS_RUNS = {'N13': 12, 'N15': 13, 'N16': 12, 'N26': 10, 'N30': 8, 'N31': 8, 'N37': 8, 'N51': 8, 'N61': 16, 'N62': 12,
              'N64': 8, 'N72': 9, 'N73': 8, 'N75': 12}
NIGHTS = {'휴일전날': ['20261127', '20261128'], '평일': ['20261129', '20261130']}   # 평일 밤 둘


# 현행안
def plan(r, runs):
    s0s = np.array([int(x[0]) for x in runs], np.int64); t0s = np.array([float(x[1]) for x in runs], np.float64)
    return fc.plan_matrix(np.ascontiguousarray(r['med']), int(r['N']), s0s, t0s)


def max_conc(r, runs, turn=None, rule=None):
    """노선 전체의 동시 차량 수 최댓값. turn을 주면 바퀴마다 그 분만큼 쉼(10분 고정 셈), 아니면 휴식 규칙(rule, 기본 REST_RULE)의 바퀴별 쉼"""
    if not runs:
        return 0
    S, Tm = plan(r, runs)
    rest = np.full(len(runs), float(turn)) if turn is not None else rfc.rests(r, runs, rule or REST_RULE)
    ev = sorted([(Tm[b, 0], 1) for b in range(len(runs))] + [(Tm[b, -1] + rest[b], -1) for b in range(len(runs))])
    c = mx = 0
    for _, d in ev:
        c += d; mx = max(mx, c)
    return mx


def runs_from_trips(night):
    T = pd.read_csv(f"{D}/trips_{night}.csv", encoding='utf-8-sig')
    T = T[(T['cycle'] == 0) | (T['route'].isin(LOOPS.keys()))]
    out, dropped = {}, []
    R = sim.R
    for rt, g in T.groupby('route'):
        turn = R[rt]['turn'] + 1
        runs = []
        for _, x in g.iterrows():
            s_ = int(x['start_seq'])
            if s_ <= 9:
                runs.append((0, float(x['t_dep']) - (s_ - 1) * 1.0))
            elif abs(s_ - turn) <= 8:
                runs.append((turn - 1, float(x['t_dep']) - max(s_ - turn, 0) * 1.0))
            else:
                dropped.append((night, rt, s_, round(float(x['t_dep']))))
        out[rt] = sorted(runs, key=lambda z: z[1])
    return out, dropped


def combine_nights(per_night, max_gap=15.0):
    """노선 및 출발 끝마다 출발 수가 가장 많은 밤을 기준으로, 다른 밤의 가장 가까운 출발(±15분)과 짝지어 중앙값"""
    out = {}
    routes = sorted({rt for d in per_night for rt in d})
    for rt in routes:
        res = []
        for s0 in sorted({x[0] for d in per_night for x in d.get(rt, [])}):
            lists = [sorted(t for ss, t in d.get(rt, []) if ss == s0) for d in per_night]
            ref_i = max(range(len(lists)), key=lambda k: (len(lists[k]), k))
            ref = lists[ref_i]
            used = [set() for _ in lists]
            for t in ref:
                vals = [t]
                for k, L in enumerate(lists):
                    if k == ref_i or not L:
                        continue
                    cand = [(abs(x - t), j) for j, x in enumerate(L) if j not in used[k] and abs(x - t) <= max_gap]
                    if cand:
                        dmin, j = min(cand); used[k].add(j); vals.append(L[j])
                res.append((s0, float(np.median(vals))))
        out[rt] = sorted(res, key=lambda z: z[1])
    return out


def topis_l1(net, ntype, scen):
    """현행안의 정류소 및 시간대별 계획 통과 수 vs TOPIS 시간대 운행횟수(밤 평균): 정류소당 차이 합(L1)"""
    H = pd.read_parquet(f"{D}/stop_hour.parquet")
    H = H[(H['ntype'] == ntype)]
    out = {}
    hrs = [23, 0, 1, 2, 3, 4, 5]
    for rt, runs in scen.items():
        r = net.r[rt]; N = r['N']
        S, Tm = plan(r, runs)
        cnt = np.zeros((N, 7))
        for b in range(len(runs)):
            for step in range(N):
                h = int(math.floor(Tm[b, step] / 60.0)) + 1
                if 0 <= h <= 6:
                    cnt[S[b, step], h] += 1
        g = H[H['route'] == rt]
        top = np.zeros((N, 7))
        for _, x in g.iterrows():
            k = int(x['seq']) - 1
            if 0 <= k < N and int(x['hour']) in hrs:
                top[k, hrs.index(int(x['hour']))] = x['runs']
        out[rt] = round(float(np.abs(cnt - top).sum(1).mean()), 2)
    return out


def baseline_v3(net, ntype):
    nights = NIGHTS[ntype]
    per, dropped, qa = [], [], {}
    for nt_ in nights:
        rr, dd = runs_from_trips(nt_)
        per.append(rr); dropped += dd
        qa[nt_] = {rt: (sum(1 for s0, _ in v if s0 == 0), sum(1 for s0, _ in v if s0 != 0)) for rt, v in rr.items()}
    scen = combine_nights(per)
    filled = []
    for rt, n in TOPIS_RUNS.items():
        runs = scen.get(rt, [])
        r = net.r[rt]
        while len(runs) < n:
            a_deps = sorted(t for s0, t in runs if s0 == 0)
            if len(a_deps) < 2:
                break
            gaps = sorted([(a_deps[k + 1] - a_deps[k], k) for k in range(len(a_deps) - 1)], reverse=True)
            put = None
            for gsz, k in gaps:
                cand = runs + [(0, a_deps[k] + gsz / 2)]
                if rt in FLEET0 and max_conc(r, cand, turn=TURN) > FLEET0[rt]:     # 현행 재구성은 휴식 규칙과 상관없이 10분 고정 셈
                    continue
                put = (0, a_deps[k] + gsz / 2); break
            if put is None:
                break
            runs.append(put); filled.append((rt, round(put[1], 1)))
        scen[rt] = sorted(runs, key=lambda z: z[1])
    return scen, dropped, filled, qa


# 목적식
class RouteCost:
    def __init__(self, r, rt, base_runs, tol=None, lead=None, rule=None):
        self.r, self.rt = r, rt
        self.tol = TOL if tol is None else float(tol)          # 막차 늦추기 허용(기본 5분, --ext 곡선은 크게)
        self.lead = LEAD if lead is None else float(lead)
        self.med = np.ascontiguousarray(r['med'], np.float64); self.lam = np.ascontiguousarray(r['lam'], np.float64)
        self.P = np.ascontiguousarray(r['P'], np.float64); self.N = int(r['N']); self.T = int(r['T'])
        S, Tm = plan(r, base_runs)
        N = self.N
        bf = np.full(N, 1e18); bl = np.full(N, -1e18)
        for b in range(len(base_runs)):
            for step in range(N):
                i = S[b, step]; t = Tm[b, step]
                bf[i] = min(bf[i], t); bl[i] = max(bl[i], t)
        self.bfirst, self.blast = bf, bl
        self.end_max = max(END_MAX0, float(Tm[:, -1].max()) + 5.0)
        self.dep_min = max(DEP_FLOOR, min(t for _, t in base_runs) - 5.0)
        self.L = {0: self.loop(0, 60.0), self.T: self.loop(self.T, 60.0)}
        self.base_runs = list(base_runs)
        self.n0 = len(base_runs)
        self.rule = rfc.rest_rule(rule or REST_RULE)
        # 차량 벌점의 한 바퀴 뒤 쉼: 차량 상한이 있는 노선(FLEET0)만 씀: 출발 가능 범위를 5분 간격으로 훑은 규칙 쉼의 최댓값
        self.turn = (rfc.route_turn(r, self.base_runs, self.rule, self.dep_min, self.end_max - max(self.L.values()))
                     if rt in FLEET0 else TURN)

    def loop(self, s0, t0):
        S, Tm = plan(self.r, [(s0, t0)])
        return float(Tm[0, -1] - t0)

    def fleet(self, n):
        if self.rt not in FLEET0:
            return 0.0
        return float(max(FLEET0[self.rt], math.ceil(n / LOOPS[self.rt])))

    def __call__(self, runs, detail=False):
        s0s = np.array([int(x[0]) for x in runs], np.int64); t0s = np.array([float(x[1]) for x in runs], np.float64)
        out = fc.cost(self.med, self.lam, self.P, self.N, s0s, t0s, W20, WCAP, WCRUSH, CAP, CRUSH, self.fleet(len(runs)),
                      self.end_max, self.bfirst, self.blast, WSPAN, self.tol, WFLEET, self.turn, self.bfirst, self.blast, TOL_IN, W_STRAND,
                      TOL_OUT_FIRST, self.lead)
        J30 = out[0]
        if LEAD_ALT is not None:
            alt = fc.cost(self.med, self.lam, self.P, self.N, s0s, t0s, W20, WCAP, WCRUSH, CAP, CRUSH, self.fleet(len(runs)),
                          self.end_max, self.bfirst, self.blast, WSPAN, self.tol, WFLEET, self.turn, self.bfirst, self.blast, TOL_IN, W_STRAND,
                          TOL_OUT_FIRST, float(LEAD_ALT))
            Jr = 0.5 * (J30 + alt[0])
        else:
            alt, Jr = None, J30
        if not detail:
            return Jr
        J, wait, pax, o20, cr, cu, ml, pen, mxc, psp, pfl, st = out
        J = Jr
        S, Tm = plan(self.r, runs)
        hours = float((Tm[:, -1] - Tm[:, 0]).sum() / 60.0)
        pb = max(pax - st, 1e-9)                       # 탄 승객(평가기 kpi와 같은 분모)
        return {'J': J, 'wait_pm': wait, 'pax': pax, 'mean_wait': wait / pb, 'over20': o20,
                'p_over20': o20 / pb, 'crowd_pm': cr, 'crush_pm': cu, 'maxload': ml, 'stranded': st,
                'pen': pen, 'pen_span': psp, 'pen_fleet': pfl, 'max_conc': mxc, 'fleet': self.fleet(len(runs)),
                'hours': hours, 'n': len(runs), 'vehicles': float(max_conc(self.r, runs, rule=self.rule)),
                'J30': J30, 'J10': (alt[0] if alt is not None else float('nan')), 'crowd10': (alt[4] if alt is not None else float('nan')),
                'crush10': (alt[5] if alt is not None else float('nan')), 'maxload10': (alt[6] if alt is not None else float('nan'))}

    def at_lead(self, runs, lead):
        """같은 시간표를 첫차 전 도착 폭 lead로 계획 평가(평균 대기, 20분 초과 및 승차 실패): 목표 판정 정의 바꿔 보기용"""
        s0s = np.array([int(x[0]) for x in runs], np.int64); t0s = np.array([float(x[1]) for x in runs], np.float64)
        J, wait, pax, o20, cr, cu, ml, pen, mxc, psp, pfl, st = fc.cost(
            self.med, self.lam, self.P, self.N, s0s, t0s, W20, WCAP, WCRUSH, CAP, CRUSH, self.fleet(len(runs)),
            self.end_max, self.bfirst, self.blast, WSPAN, self.tol, WFLEET, self.turn, self.bfirst, self.blast, TOL_IN, W_STRAND,
            TOL_OUT_FIRST, float(lead))
        pb = max(pax - st, 1e-9)
        return wait / pb, o20 / pb, st

    def passes(self, runs):
        """정류소별 첫 및 마지막 통과와 그 운행 번호"""
        S, Tm = plan(self.r, runs)
        N = self.N
        first = np.full(N, 1e18); last = np.full(N, -1e18); wf = np.zeros(N, np.int64); wl = np.zeros(N, np.int64)
        for b in range(len(runs)):
            for step in range(N):
                i = S[b, step]; t = Tm[b, step]
                if t < first[i]:
                    first[i] = t; wf[i] = b
                if t > last[i]:
                    last[i] = t; wl[i] = b
        return first, last, wf, wl


def detail_plus(rc, runs):
    """계획 지표 + 목표 판정 정의 바꿔 보기(첫차 전 도착 폭 0 및 10분) + 운행 시간대가 현행과 얼마나 다른지(막차 늦춘 최대 분, 첫차 차이 최대 분)"""
    runs = [tuple(x) for x in runs]
    d = rc(runs, detail=True); d['runs'] = [list(x) for x in runs]
    for ld in (0.0, 10.0):
        mw, p20, st_ = rc.at_lead(runs, ld)
        d[f'mean_wait_lead{ld:g}'] = float(mw); d[f'p_over20_lead{ld:g}'] = float(p20)
    first, last, wf, wl = rc.passes(runs)
    has_b = (rc.blast > -1e17) & (rc.bfirst < 1e17)
    d['last_ext_max'] = float(max(0.0, np.max(np.where(has_b, last - rc.blast, 0.0))))
    d['first_dev_max'] = float(np.max(np.abs(np.where(has_b, first - rc.bfirst, 0.0))))
    return d


def repair(rc, runs, max_shift=0.5, rounds=12):
    """담금질 뒤 손질: 운행 시간대 묶기를 조금 어긴 정류소가 있으면 그 통과를 만든 운행을 어긴 만큼(+0.001분) 옮김.
      막차: 현행 + 허용(rc.tol)보다 늦으면 그 운행을 앞당김, 현행보다 이르면(안쪽 허용 TOL_IN) 늦춤.
      첫차: 현행보다 이르면(바깥 허용 TOL_OUT_FIRST) 늦춤, 현행보다 늦으면(안쪽 허용 TOL_IN) 앞당김.
    가장 큰 어김부터 하나씩, 한 번에 max_shift분 넘게는 옮기지 않음(큰 어김은 손질 대상이 아님: 실행 가능성 판정에서 빠짐).
    운행 시간대 벌점(pen_span)이 줄 때만 받음. 돌려줌: (운행, 옮긴 횟수)"""
    cur = sorted([tuple(x) for x in runs], key=lambda x: x[1])
    d0 = rc(cur, detail=True)
    if d0['pen_span'] <= 0:
        return cur, 0
    best, bpen, moved = cur, d0['pen_span'], 0
    has_b = (rc.blast > -1e17) & (rc.bfirst < 1e17)
    for _ in range(rounds):
        first, last, wf, wl = rc.passes(best)
        vf = np.where(has_b, first - rc.bfirst, 0.0)
        vl = np.where(has_b, last - rc.blast, 0.0)
        cands = []                                                      # (어긴 크기, 운행 번호, 옮길 분: + 늦춤 / − 앞당김)
        i = int(np.argmax(vl - rc.tol))
        if vl[i] - rc.tol > 0:
            cands.append((vl[i] - rc.tol, int(wl[i]), -(vl[i] - rc.tol) - 0.001))
        i = int(np.argmax(-vl - TOL_IN))
        if -vl[i] - TOL_IN > 0:
            cands.append((-vl[i] - TOL_IN, int(wl[i]), (-vl[i] - TOL_IN) + 0.001))
        i = int(np.argmax(-vf - TOL_OUT_FIRST))
        if -vf[i] - TOL_OUT_FIRST > 0:
            cands.append((-vf[i] - TOL_OUT_FIRST, int(wf[i]), (-vf[i] - TOL_OUT_FIRST) + 0.001))
        i = int(np.argmax(vf - TOL_IN))
        if vf[i] - TOL_IN > 0:
            cands.append((vf[i] - TOL_IN, int(wf[i]), -(vf[i] - TOL_IN) - 0.001))
        if not cands:
            break
        size, b, sh = max(cands)
        if abs(sh) > max_shift:
            break
        cand = list(best); s0, t0 = cand[b]; cand[b] = (s0, round(t0 + sh, 4))
        cand = sorted(cand, key=lambda x: x[1])
        dn = rc(cand, detail=True)
        if dn['pen_span'] < bpen - 1e-9:
            best, bpen, moved = cand, dn['pen_span'], moved + 1
        else:
            break
    return best, moved


# 탐색
def anneal(rc, runs, iters=6000, seed=0):
    rng = np.random.default_rng(seed)
    allow_terminal = rc.rt not in FLEET0
    cur = sorted(runs, key=lambda x: x[1]); Jc = rc(cur)
    best, Jb = list(cur), Jc
    temp = max(Jc * 0.002, 1.0)
    for it in range(iters):
        cand = list(cur)
        k = int(rng.integers(len(cand)))
        s0, t0 = cand[k]
        u = rng.random()
        if allow_terminal and u < 0.15:
            s0 = rc.T if s0 == 0 else 0
        elif u < 0.30:                                       # 고르게: 같은 끝 출발의 앞뒤 회차 한가운데로
            same = sorted(t for j, (s, t) in enumerate(cand) if s == s0 and j != k)
            prv = [t for t in same if t < t0]; nxt = [t for t in same if t > t0]
            if prv and nxt:
                t0 = (prv[-1] + nxt[0]) / 2.0
            else:
                t0 = t0 + float(rng.integers(-10, 11))
        else:
            step = float(rng.integers(1, 11)) * (1 if rng.random() < 0.5 else -1)
            t0 = t0 + step
        t0 = min(max(t0, rc.dep_min), rc.end_max - rc.L[s0])
        cand[k] = (s0, round(t0, 2))
        Jn = rc(cand)
        tcur = temp * (1 - it / iters) + 1e-6
        if Jn < Jc or rng.random() < math.exp(-(Jn - Jc) / tcur):
            cur, Jc = cand, Jn
            if Jn < Jb:
                best, Jb = list(cand), Jn
    return sorted(best, key=lambda x: x[1]), Jb


def even_start(rc, n):
    L = rc.L[0]
    if rc.rt in FLEET0:                                       # 차량별 연결: k번째 회 = 차 (k mod F), 바퀴 (k div F)
        F = int(rc.fleet(n)); h = (L + rc.turn + 2.0) / F
        return [(0, rc.dep_min + (k % F) * h + (k // F) * (L + rc.turn + 2.0)) for k in range(n)]
    last = min(rc.end_max - L - 2.0, max(t for _, t in rc.base_runs))
    first = rc.dep_min + 5.0
    if n == 1:
        return [(0, first)]
    return [(0, first + k * (last - first) / (n - 1)) for k in range(n)]


def insert_best(rc, runs):
    rs = sorted(runs, key=lambda x: x[1])
    best, Jb = None, 1e30
    for k in range(len(rs) - 1):
        for s0 in ({rs[k][0], rs[k + 1][0]} if rc.rt not in FLEET0 else {0}):
            cand = rs + [(s0, (rs[k][1] + rs[k + 1][1]) / 2.0)]
            J = rc(cand)
            if J < Jb:
                best, Jb = cand, J
    if best is None:
        best = rs + [(0, rs[-1][1] + 10.0)]
    return sorted(best, key=lambda x: x[1])


def remove_best(rc, runs):
    rs = sorted(runs, key=lambda x: x[1])
    best, Jb = None, 1e30
    for k in range(len(rs)):
        cand = rs[:k] + rs[k + 1:]
        J = rc(cand)
        if J < Jb:
            best, Jb = cand, J
    return best


def curve(rc, n_lo, n_hi, iters, seed=0):
    S, info = {}, {}
    def pick(n, starts):
        res = []
        for j, st in enumerate(starts):
            b, J = anneal(rc, st, iters=iters, seed=seed + 101 * n + j)
            res.append((J, b, j))
        res.sort(key=lambda x: x[0])
        return res[0]
    n0 = rc.n0
    fixed = {}
    J, b, j = pick(n0, [rc.base_runs, even_start(rc, n0)])
    b, fixed[n0] = repair(rc, b)
    S[n0] = b; info[n0] = j
    for n in range(n0 + 1, n_hi + 1):
        J, b, j = pick(n, [insert_best(rc, S[n - 1]), even_start(rc, n)])
        b, fixed[n] = repair(rc, b)                                   # 다음 n이 손질한 안을 물려받게 바로 저장
        S[n] = b; info[n] = j
    for n in range(n0 - 1, n_lo - 1, -1):
        J, b, j = pick(n, [remove_best(rc, S[n + 1]), even_start(rc, n)])
        b, fixed[n] = repair(rc, b)
        S[n] = b; info[n] = j
    out = {}
    for n in sorted(S):
        d = detail_plus(rc, S[n]); d['start_used'] = int(info[n]); d['repaired'] = int(fixed[n])
        out[n] = {k: (float(v) if isinstance(v, (np.floating, float, int, np.integer)) and k != 'runs' else v) for k, v in d.items()}
    return out


# 예산
def feasible(c):
    return c['pen_fleet'] == 0 and c['pen_span'] <= SPAN_FEAS and c['pen'] - c['pen_span'] - c['pen_fleet'] == 0   # 현행과 견주지 않는 절대 기준


def plan_ok(c, b):
    """계획 보호 조건: J(견고 평균), 평균 대기, 20분 초과 및 승차 실패한 승객이 현행 이하, 정원 초과 부담(crowd)의 폭 30 및 10분 평균이
    현행 + max(30 승객×분, 5%) 이하(두 폭을 각각 현행 이하로 묶으면 N26 +11, N62 +7 승객×분 같은 아주 작은 차이로도 현행으로 되돌려져서 평균으로 봄)"""
    ok = (c['J'] <= b['J'] + 1e-6 and c['p_over20'] <= b['p_over20'] + 1e-6 and c['mean_wait'] <= b['mean_wait'] + 1e-6
          and c['stranded'] <= b['stranded'] + 1e-6)
    if LEAD_ALT is not None and 'crowd10' in c and 'crowd10' in b:   # 두 가정 평균의 정원 초과 부담이 현행보다 '뜻있게' 늘지 않을 것
        cb = 0.5 * (b['crowd_pm'] + b['crowd10']); cc = 0.5 * (c['crowd_pm'] + c['crowd10'])
        ok = ok and cc <= cb + max(CROWD_TOL_ABS, CROWD_TOL_REL * cb)
    return ok


def options(curves, base_d, guard=True):
    opt = {}
    for rt, cv in curves.items():
        b = base_d[rt]
        o = []
        for n, c in cv.items():
            if not feasible(c):
                continue
            if guard and not plan_ok(c, b):
                continue
            o.append((int(n), c['J'], c['hours']))
        opt[rt] = sorted(o)
    return opt


def dp_alloc(opt, budget_h, unit=0.01):
    """Σ시간 ≤ budget에서 ΣJ 최소: 노선마다 하나씩 고르는 배낭 문제(정확)"""
    B = int(math.floor(budget_h / unit + 0.5))
    INF = 1e30
    dp = np.full(B + 1, INF); dp[0] = 0.0
    choice = []
    for rt in sorted(opt):
        nd = np.full(B + 1, INF); ch = np.full(B + 1, -1, np.int64)
        for oi, (n, J, h) in enumerate(opt[rt]):
            w = int(round(h / unit))
            if w > B:
                continue
            cand = np.full(B + 1, INF); cand[w:] = dp[:B + 1 - w] + J
            better = cand < nd
            nd[better] = cand[better]; ch[better] = oi
        choice.append((rt, ch)); dp = nd
    b = int(np.argmin(dp))
    if dp[b] >= INF:
        return None
    alloc = {}
    # 재구성: 각 노선 선택 시 쓴 예산을 빼며 거꾸로
    for rt, ch in reversed(choice):
        oi = int(ch[b]); n, J, h = opt[rt][oi]
        alloc[rt] = n
        b -= int(round(h / unit))
    return alloc


if __name__ == '__main__':
    ntype = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    args = sys.argv[2:]
    ext = None
    if '--ext' in args:
        k = args.index('--ext'); ext = (float(args[k + 1]), args[k + 2].split(',')); args = args[:k] + args[k + 3:]
    iters = int(args[0]) if args else 8000
    net = sim.Net(ntype, speed=True)
    t0 = time.time()
    if ext is not None:                                                # 막차 시각 변경안 곡선(현행 운행 수 ~ +12회)
        tol_x, rts = ext
        base = {rt: [tuple(x) for x in v] for rt, v in json.load(open(f"{D}/scen_v6_base_{ntype}.json", encoding='utf-8')).items()}
        curves = {}
        for rt in rts:
            rc = RouteCost(net.r[rt], rt, base[rt], tol=tol_x)
            n0 = rc.n0
            curves[rt] = curve(rc, n0, n0 + 12, iters)
            print(rt, '막차 허용', tol_x, '분: P20', [round(curves[rt][n]['p_over20'] * 100, 2) for n in sorted(curves[rt])],
                  'pen', [round(curves[rt][n]['pen']) for n in sorted(curves[rt])], f'({time.time() - t0:.0f}s)', flush=True)
        json.dump({'tol_last': tol_x, 'curves': {rt: {str(n): c for n, c in cv.items()} for rt, cv in curves.items()}, 'meta': {'iters': iters}},
                  open(f"{D}/v6_curves_ext_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
        print('done', round(time.time() - t0), 's'); sys.exit(0)
    base, dropped, filled, qa = baseline_v3(net, ntype)
    print(ntype, 'base runs', {k: len(v) for k, v in base.items()}, 'total', sum(len(v) for v in base.values()))
    print(' 중간에서 처음 잡혀 뺀 운행', dropped)
    print(' 채운 운행', filled)
    print(' 밤별 (기점, 반대쪽 끝) 출발 수', qa)
    print(' 현행안 기점/반대쪽 끝', {rt: (sum(1 for s0, _ in v if s0 == 0), sum(1 for s0, _ in v if s0 != 0)) for rt, v in base.items()})
    print(' TOPIS 시간대 운행횟수와의 차이(정류소당 L1)', topis_l1(net, ntype, base), flush=True)
    json.dump(base, open(f"{D}/scen_v6_base_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
    curves, base_d = {}, {}
    for rt in sorted(base):
        rc = RouteCost(net.r[rt], rt, base[rt])
        base_d[rt] = detail_plus(rc, base[rt]); base_d[rt].pop('runs', None)
        n0 = rc.n0
        lo, hi = max(n0 - 3, 3), n0 + 12
        curves[rt] = curve(rc, lo, hi, iters)
        cv = curves[rt]
        mono = all(cv[n + 1]['J'] <= cv[n]['J'] + 1e-6 for n in range(lo, hi))
        bd = base_d[rt]
        print(f"{rt} n0={n0} base J {bd['J']:.0f} wait {bd['mean_wait']:.2f} p20 {bd['p_over20']:.3f} pen {bd['pen']:.0f} veh {bd['vehicles']:.0f} | "
              f"tt J {cv[n0]['J']:.0f} wait {cv[n0]['mean_wait']:.2f} p20 {cv[n0]['p_over20']:.3f} pen {cv[n0]['pen']:.0f} | mono {mono} "
              f"J: {[round(cv[n]['J']) for n in sorted(cv)]} | 손질 {sum(1 for n in cv if cv[n]['repaired'])} 실행 불가 {[n for n in sorted(cv) if not feasible(cv[n])]} ({time.time() - t0:.0f}s)", flush=True)
    json.dump({'base': {rt: {k: (float(v) if not isinstance(v, (list, str)) else v) for k, v in d.items()} for rt, d in base_d.items()},
               'curves': {rt: {str(n): c for n, c in cv.items()} for rt, cv in curves.items()},
               'meta': {'iters': iters, 'nights': NIGHTS[ntype], 'filled': filled, 'dropped': dropped}},
              open(f"{D}/v6_curves_{ntype}.json", 'w', encoding='utf-8'), ensure_ascii=False)
    print('done', round(time.time() - t0), 's')
