"""시간표 + 거점 기다리기 공동 최적화: 묶음 평가기와 탐색
NumPy(CPU)와 CuPy(GPU)에서 같은 코드로 돎: 배열 모듈 xp만 바꿈.

목표: 바깥에서 기다리는 시간을 줄임.
  J = Σ 처음 대기(정류소 바깥) + 20분 넘은 승객 × 20분 + 승차 실패한 승객 × 60분        (현행 시간표 목적식과 같은 흐름 적분)
    + Σ 갈아탈 때 바깥 대기 c_x(w): 10분까지 그대로, 넘으면 10 + τx × (e^{(w−10)/τx} − 1), τx = 10분, 40분에서 자름(다음 차 없음 = 40분)
    + Σ 거점 기다리기로 차 안에서 늦어진 시간 c_b(d) = 0.2 × [d (5분까지) | 5 + τb × (e^{(d−5)/τb} − 1)], τb = 5분
    + 혼잡(계획 기준, 시간표 목적식과 같은 셈): 정원 50명 넘은 승객 × 구간 분 × 1 + 70명 넘은 승객 × 구간 분 × 10
    + 배차간격 고르기(계획 기준): 정류소마다 이웃한 두 간격 차이 d에 대해 도착 밀도 × d²/4 × W_EVEN(=1)
      (처음 대기 적분 안에 이미 같은 크기의 '불균등 성분'이 들어 있으므로 W_EVEN = 1이면 고르게 하려는 힘이 2배)
    + 운행 시간대 묶기 벌점(정류소별 첫 통과 = 현행, 막차 = 현행 ~ +5분, 계획 기준)
    + 노선 보호 벌점(노선별 처음 대기 평균이 현행보다 0.05분 넘게 나빠지면)
받아들이기: 고른 난수에서 가장 좋은 후보를, 따로 뽑은 확인용 난수에서 공통 난수 대응 차이로 다시 재어
  평균 개선이 표준오차 × Z_VAL(=2)보다 클 때만 받음: 난수에 맞춰진 개선을 받지 않게.
결정 변수: 노선별 운행 출발 시각(운행 수 및 출발 끝 그대로, N30은 차량 수 때문에 고정), 거점(갈아타 오는 흐름이 많은 노선 및 정류소 30곳)별
  최대 기다림 H(0~10분). 받는 차는 거점을 떠나려 할 때 H분 안에 갈아탈 사람(θ = 0.3명 이상)이 닿으면 그때 + 0.3분까지 기다리고,
  그 뒤 정류소는 모두 늦어짐(뒤 정류소의 바깥 대기가 늘어나는 비용이 그대로 들어감).
평가: 구간 변동(sim.py와 같은 모양: 버스 속도 × 구간별 로그정규) 및 출발 변동을 S벌 뽑아 같은 난수로 후보 C개를 한꺼번에 계산.
  정원은 보지 않음(좋은 후보는 CPU 정밀 평가기 sim_v1로 다시 확인).
사용: python vec_joint.py <평일|휴일전날|he|wd> [시작 안=tt] [시간(시)=1] [후보 C=256] [난수 S=32] [장치=gpu|cpu] [speedtest] [--hmax 분]
  --hmax 5: 거점 최대 기다림 상한(기본 10). 10보다 작으면 결과 및 기록 파일 이름에 _h<분>을 붙임(정차 5분 이내)
  마지막에 speedtest를 붙이면 기록을 joint_speedtest_<시작 안>_<밤유형>.txt에 쓰고 결과 파일은 저장하지 않음(속도 시험용).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, math, time
import numpy as np, pandas as pd

import sim, opt_v6 as o

W20 = float(os.environ.get('OPT2_W20', '1.0'))             # env로 바꿀 수 있게(파레토 및 무게 민감도)
W_STRAND = float(os.environ.get('OPT2_W_STRAND', '60.0'))
CVAR_A = float(os.environ.get('OPT2_CVAR', '0'))           # 나쁜 밤 목적식(CVaR): 나쁜 밤 비율 α(예 0.1). 0이면 쓰지 않음
CVAR_L = float(os.environ.get('OPT2_CVAR_L', '0.5'))       # 섞는 비율 λ: 밤마다 (1-λ) × J + λ × (η + (J-η)+/α) → 평균하면 (1-λ) × 평균 + λ × CVaR 상한(Rockafellar-Uryasev), η = 시작 안의 1-α 분위
SAFE_B = float(os.environ.get('OPT2_SAFE_B', '0'))         # 정류소 안전 무게 β(stop_safety_w): 처음 대기 및 20분 넘김에 w = 1 + β(1 − 안전 점수)를 곱함. 0이면 무게 없음
SAFE_NORM = os.environ.get('OPT2_SAFE_NORM', '1') == '1'   # 1이면 승객 가중 평균 무게가 1이 되게 나눔(대기 총량의 무게는 그대로, 정류소 사이 우선순위만 바꿈)
X_FREE, TAU_X, X_CAP = 10.0, 10.0, 40.0
W_ONB, B_FREE, TAU_B = 0.2, 5.0, 5.0
WSPAN = 1000.0
W_GUARD = float(os.environ.get('OPT2_W_GUARD', '5000.0'))     # env로 바꿀 수 있게(목적식 무게 민감도)
GUARD_TOL = float(os.environ.get('OPT2_GUARD_TOL', '0.05'))
THETA, H_MAX, N_HUBS, WALK_MAX = 0.3, 10, 30, 15.0
MIN_GAIN = 2e-5                                     # 받아들일 최소 개선(J의 비율)
TOL_LAST = float(os.environ.get('OPT2_TOL_LAST', str(o.TOL)))   # 막차 늦추기 허용(분, 계획 기준 벌점 WSPAN). 비우면 opt_v6.TOL(5분) 그대로
W_EVEN = float(os.environ.get('OPT2_W_EVEN', '1.0'))  # 배차간격 고르기 가중치. env로 바꿀 수 있게, 기본 1.0
Z_VAL = 2.0                                         # 확인용 난수에서 요구하는 개선 / 표준오차
XMASS = 'alight'                                    # 갈아타는 흐름을 운행에 나누는 방식: 'alight' = 그 정류소에서 내리는 사람 수(계획)에 비례(정밀 평가 sim_v1과 같은 뜻),
                                                    # 'equal' = 그 시간대 운행에 똑같이(대조용)
GUARD_REF = os.environ.get('OPT2_GUARD_REF', 'base')   # 노선 보호 기준: 'base' = 현행(기본), 'start' = 시작안(시간표만 또는 목표 우선 안)보다 나빠지지 않기
FF_LINKS = os.environ.get('OPT2_FF', '')          # 반딧불이01 → N버스 갈아타기 연결 파일(data 폴더 안 이름, firefly_links.py가 만듦). 비우면 쓰지 않음
FF_W = float(os.environ.get('OPT2_FF_W', '1.0'))   # 반딧불이 갈아타기 비용 무게
WCAP, WCRUSH, CAP, CRUSH = o.WCAP, o.WCRUSH, o.CAP, o.CRUSH   # 혼잡: 시간표 목적식과 같은 값(1, 10, 50명, 70명)
SIGMA_V, NOISE_K = 0.06, 0.25
xp = np
DT = np.float64                                     # GPU에서는 float32(빠르고 메모리 절반)


def use_gpu():
    global xp, DT
    import cupy
    xp = cupy; DT = np.float32
    return cupy


def fa(a):
    return xp.asarray(np.asarray(a, dtype=np.float64), dtype=DT)


def cx(w):
    w = xp.minimum(w, X_CAP)
    return xp.where(w <= X_FREE, w, X_FREE + TAU_X * (xp.exp((w - X_FREE) / TAU_X) - 1.0))


def cb(d):
    return W_ONB * xp.where(d <= B_FREE, d, B_FREE + TAU_B * (xp.exp((d - B_FREE) / TAU_B) - 1.0))


def hidx(t):
    return xp.clip(xp.floor(t / 60.0).astype(xp.int64) + 1, 0, 6)


def tal(a, idx, axis):
    return xp.take_along_axis(a, idx, axis=axis)


class VecNet:
    def __init__(self, ntype, start='tt', lead=30.0, noise_k=NOISE_K, dep_sd=None):
        import eval_v6
        dsig, dsig_b = eval_v6.dep_sigma(ntype)                                       # 출발 변동: 바뀐 노선 dsig, 현행 그대로인 노선 dsig_b(정밀 평가와 같은 약속)
        if dep_sd is not None:
            dsig = dsig_b = dep_sd
        self.nt, self.start, self.lead, self.k, self.dep_sd = ntype, start, lead, noise_k, (dsig, dsig_b)
        net = sim.Net(ntype, speed=True)
        D = o.D
        base = {rt: [tuple(x) for x in v] for rt, v in json.load(open(f"{D}/scen_v6_base_{ntype}.json", encoding='utf-8')).items()}
        st = {rt: [tuple(x) for x in v] for rt, v in json.load(open(f"{D}/scen_v6_{start}_{ntype}.json", encoding='utf-8')).items()}
        self.rts = sorted(st)
        self.ri = {rt: k for k, rt in enumerate(self.rts)}
        self.R = []
        for rt in self.rts:
            r = net.r[rt]; N = int(r['N'])
            rc = o.RouteCost(r, rt, base[rt])
            runs = sorted(st[rt], key=lambda x: (x[0], x[1]))
            brun = sorted(base[rt], key=lambda x: (x[0], x[1]))
            same = sorted((int(x[0]), round(float(x[1]), 3)) for x in st[rt]) == sorted((int(x[0]), round(float(x[1]), 3)) for x in base[rt])
            sig = np.asarray(r['sig'], float)
            sd = noise_k * np.sqrt(np.maximum(sig ** 2 - SIGMA_V ** 2, 0.0004))
            lam = np.asarray(r['lam'], float)
            seg = np.zeros((N, 9, 3))
            for i in range(N):
                if rc.bfirst[i] < 1e17 and lam[i].sum() > 0:
                    s, ns = o.fc._segments(lam[i], rc.bfirst[i], rc.blast[i], lead)
                    seg[i, :ns] = s[:ns]
            s0 = np.array([int(x[0]) for x in runs])
            steps_at = (np.arange(N)[None, :] - s0[:, None]) % N                     # 운행 b가 정류소 i를 지나는 순번
            extra_w = {}
            if SAFE_B > 0:                                                            # 정류소 안전 무게(stop_safety_w)
                import stop_safety_w as ssw
                assert ssw.table() is not None, f'안전 점수 파일 없음: {ssw.FILE}'
                wv = ssw.weights([s['id'] for s in sim.R[rt]['stops']], SAFE_B)
                assert len(wv) == N, (rt, len(wv), N)
                extra_w = {'dens_w': seg[:, :, 2] * wv[:, None], '_wv': wv, '_paxi': (seg[:, :, 2] * (seg[:, :, 1] - seg[:, :, 0])).sum(1)}
            self.R.append({
                'rt': rt, 'N': N, 'n': len(runs), 's0': s0, 'steps_at': xp.asarray(steps_at),
                'stop': xp.asarray((s0[:, None] + np.arange(N + 1)[None, :]) % N),
                't0': np.array([float(x[1]) for x in runs]), 'base_t0': (np.array([float(x[1]) for x in brun]) if [x[0] for x in brun] == list(s0) else None),
                'base_runs': brun,
                'med': fa(r['med']), 'sd': fa(sd),
                'segA': fa(seg[:, :, 0]), 'segB': fa(seg[:, :, 1]), 'dens': fa(seg[:, :, 2]),
                'pax': float((seg[:, :, 2] * (seg[:, :, 1] - seg[:, :, 0])).sum()),
                'bfirst': fa(np.where(rc.bfirst < 1e17, rc.bfirst, np.nan)),
                'blast': fa(np.where(rc.blast > -1e17, rc.blast, np.nan)),
                'movable': rt not in o.FLEET0 and not same,                              # 보호 장치가 현행으로 돌려놓은 노선(시작 안 = 현행)은 그대로
                'same_as_base': same, 'dep_sd': float(dsig_b if same else dsig),
                'load': fa(self._base_load(r, base[rt])),
                'P_od': fa(np.asarray(r['P'], float)),                                 # 정류소 i에서 탄 승객이 j에서 내릴 비율
                'qs': [q for q in range(9) if (seg[:, q, 2] > 0).any()],                # 밀도가 있는 조각 번호(stop_waits 돌 때)
                **extra_w,
            })
        self.safe_mean_w = 1.0
        if SAFE_B > 0:                                                                # 무게 나누기(SAFE_NORM) 뒤 장치 배열로
            if SAFE_NORM:
                self.safe_mean_w = float(sum((R['_wv'] * R['_paxi']).sum() for R in self.R) / max(sum(R['_paxi'].sum() for R in self.R), 1e-9))
            for R in self.R:
                R['dens_w'] = fa(R['dens_w'] / self.safe_mean_w)
            print(f'[안전 무게] β {SAFE_B}, 승객 가중 평균 무게 {self.safe_mean_w:.4f}' + (' → 1로 나눔' if SAFE_NORM else ' (나누지 않음)'), flush=True)
        self._links(ntype)
        self._ext_links()
        self._al = {}                                       # plan_terms를 evaluate 없이 불러도 되게

    def _base_load(self, r, runs):
        """현행 계획에서 정류소 및 시간대별 평균 차 안 승객(거점 기다리기 비용용, 흐름 근사)"""
        N = int(r['N']); S, Tm = o.plan(r, runs)
        lam = np.asarray(r['lam'], float); P = np.asarray(r['P'], float); n = len(runs)
        board = np.zeros((n, N))
        for i in range(N):
            ts = sorted((Tm[b, st], b) for b in range(n) for st in range(N) if S[b, st] == i)
            prev = None
            for t, b in ts:
                h = int(min(max(math.floor(t / 60.0) + 1, 0), 6))
                board[b, i] = lam[i, h] / 60.0 * ((t - prev) if prev is not None else 30.0)
                prev = t
        acc = np.zeros((N, 7)); cnt = np.zeros((N, 7))
        for b in range(n):
            load = 0.0; al = board[b] @ P
            for st in range(N):
                i = S[b, st]
                load += board[b, i] - (al[i] if st > 0 else 0.0)
                h = int(min(max(math.floor(Tm[b, st] / 60.0) + 1, 0), 6))
                acc[i, h] += max(load, 0.0); cnt[i, h] += 1
        return acc / np.maximum(cnt, 1)

    def _links(self, ntype):
        X = pd.read_csv(f"{o.D}/xfer_{ntype}.csv")
        X = X[(X.walk <= WALK_MAX) & X.ra.isin(self.rts) & X.rb.isin(self.rts) & (X.ra != X.rb)]
        g = X.groupby(['ra', 'ia', 'rb', 'ib']).agg(walk=('walk', 'first'), flow=('flow', 'sum')).reset_index()
        g = g[g.flow >= 0.05].reset_index(drop=True)
        fh = X.groupby(['ra', 'ia', 'rb', 'ib', 'hour']).flow.sum()
        F = np.zeros((len(g), 7))
        key = {kk: j for j, kk in enumerate(zip(g.ra, g.ia, g.rb, g.ib))}
        for (ra, ia, rb, ib, hr), v in fh.items():
            j = key.get((ra, ia, rb, ib))
            if j is not None:
                F[j, sim.HOURS.index(int(hr))] += v
        g['ka'] = g.ra.map(self.ri); g['kb'] = g.rb.map(self.ri)
        self.links = {}
        for (ka, kb), q in g.groupby(['ka', 'kb']):
            idx = q.index.values
            self.links[(int(ka), int(kb))] = {'ia': q.ia.values.astype(int), 'ib': q.ib.values.astype(int), 'walk': fa(q.walk.values),
                                              'F': fa(F[idx])}
        inflow = g.groupby(['kb', 'ib']).flow.sum().sort_values(ascending=False)
        self.hubs = [(int(kb), int(ib)) for (kb, ib) in inflow.index[:N_HUBS]]
        self.hub_in = []                                   # 거점마다 들어오는 연결을 앞 노선별로 묶음(흐름 0.3명/밤 이상만)
        for kb, ib in self.hubs:
            q = g[(g.kb == kb) & (g.ib == ib) & (g.flow >= THETA)]
            grp = []
            for ka, qq in q.groupby('ka'):
                grp.append((int(ka), qq.ia.values.astype(int), fa(qq.walk.values), fa(F[qq.index.values])))
            self.hub_in.append(grp)
        self.hub_flow = inflow.values[:N_HUBS]
        self.xfer_total = float(g.flow.sum())

    def _ext_links(self):
        """고정된 바깥 노선(반딧불이01)에서 내려 N버스로 갈아타는 연결. 도착(걷기 포함) 시각과 흐름은 파일에서 읽음."""
        self.ext, self.ff_total = [], 0.0
        if not FF_LINKS:
            return
        Jx = json.load(open(os.path.join(o.D, FF_LINKS), encoding='utf-8'))
        for g in Jx['groups']:
            if g['route'] not in self.ri:
                continue
            self.ext.append({'kb': self.ri[g['route']], 'ib': np.asarray(g['ib'], int), 'x': fa(np.asarray(g['arr'], float)),
                             'F': fa(np.asarray(g['F'], float))})
            self.ff_total += float(np.sum(g['F']))

    # 계산
    def plan(self, k, t0):
        """t0 [C, n] → 계획 통과 T [C, n, N+1], 구간 시간 segT [C, n, N], 구간 시간대 hr [C, n, N]"""
        R = self.R[k]; N = R['N']; C, n = t0.shape
        T = xp.empty((C, n, N + 1), dtype=DT); segT = xp.empty((C, n, N), dtype=DT); hr = xp.empty((C, n, N), dtype=xp.int64)
        t = t0.copy(); stop = R['stop']
        for s in range(N + 1):
            T[:, :, s] = t
            if s < N:
                h = hidx(t); hr[:, :, s] = h
                d = R['med'][xp.broadcast_to(stop[None, :, s], (C, n)), h]
                segT[:, :, s] = d; t = t + d
        return T, segT, hr

    def plan_terms(self, k, T, segT):
        """계획 시각(변동 없음)으로 혼잡 및 배차간격 고르기: 각 [C]
        혼잡은 fastcost5.cost와 같은 셈: 정류소마다 계획 통과 순서대로 그 사이에 온 승객을 그 차가 태우고(collect),
        내릴 비율은 승하차 행렬 P로, 차 안 승객이 정원(50) 및 만차(70)를 넘은 만큼 × 다음 구간 시간(분)."""
        R = self.R[k]; N = R['N']; C, n, _ = T.shape
        Pp = self.times_at(k, T, np.arange(N))                                          # [C, n, N] 운행 b의 정류소 i 계획 통과
        order = xp.argsort(Pp, axis=1)
        Ps = tal(Pp, order, 1)                                                           # 정류소별 통과 순서
        prev = xp.concatenate([xp.full(Ps[:, :1].shape, -1e9, dtype=DT), Ps[:, :-1]], axis=1)
        a = R['segA'][None, None]; b = R['segB'][None, None]; dn = R['dens'][None, None]   # [1, 1, N, 9]
        t = Ps[..., None]; pv = prev[..., None]
        u = xp.maximum(a, pv); v = xp.minimum(b, t)
        col_s = xp.where((v > u) & (dn > 0), dn * (v - u), 0.0).sum(axis=-1)           # [C, n, N] 통과 순서대로 태운 승객
        col = tal(col_s, xp.argsort(order, axis=1), 1)                                   # 운행 순서로 되돌림
        al = (col[..., :, None] * R['P_od'][None, None]).sum(axis=-2)                    # [C, n, N] 내릴 승객(행렬곱 대신: cuBLAS 없이도 돌게)
        st = xp.broadcast_to(R['stop'][None, :, :N], (C, n, N))
        step0 = (xp.arange(N) > 0).astype(DT)
        load = xp.cumsum(tal(col, st, 2) - tal(al, st, 2) * step0, axis=2)              # [C, n, N] 각 정류소를 떠날 때 차 안 승객
        crowd = (xp.maximum(load - CAP, 0.0) * segT).sum(axis=(1, 2))
        crush = (xp.maximum(load - CRUSH, 0.0) * segT).sum(axis=(1, 2))
        maxload = load.max(axis=(1, 2))
        if n >= 3:
            h = Ps[:, 1:] - Ps[:, :-1]
            dlt = h[:, 1:] - h[:, :-1]                                                   # [C, n-2, N] 이웃한 두 간격의 차이
            tm = Ps[:, 1:-1][..., None]
            dmid = xp.where((tm >= a) & (tm < b), dn, 0.0).sum(axis=-1)                 # 가운데 차가 지날 때의 도착 밀도(명/분)
            even = (dmid * dlt ** 2 / 4.0).sum(axis=(1, 2))
        else:
            even = xp.zeros(C, dtype=DT)
        self._al[k] = al                                                                  # [C, n, N] 운행 및 정류소별 내리는 사람(계획): 갈아타는 흐름 나누기용
        return crowd, crush, maxload, even

    def make_noise(self, S, seed):
        rs = np.random.default_rng(int(seed)); out = []
        for R in self.R:
            n, N = R['n'], R['N']
            out.append((fa(np.exp(rs.standard_normal((S, n)) * SIGMA_V * self.k)), fa(rs.standard_normal((S, n, N))),
                        fa(rs.standard_normal((S, n)) * R['dep_sd'])))
        return out

    def realize(self, k, T, segT, hr, noise):
        R = self.R[k]; vf, Z, eps = noise[k]
        sd = R['sd'][R['stop'][None, :, :-1], hr]                                   # [C, n, N]
        seg = segT[:, None] * vf[None, :, :, None] * xp.exp(sd[:, None] * Z[None])  # [C, S, n, N]
        cs = xp.cumsum(seg, axis=-1)
        Tr = xp.concatenate([xp.zeros_like(cs[..., :1]), cs], axis=-1) + T[:, None, :, :1] + eps[None, :, :, None]
        return Tr                                                                    # [C, S, n, N+1]

    def stop_waits(self, k, Tr):
        """정류소 바깥 대기 흐름 적분: 도착 밀도 조각(최대 9개)을 하나씩 돌며 더함(5차원 배열을 쓰지 않아
        GPU 메모리를 9분의 1로 줄임, 값은 같음). (t−u)² − (t−v)² = (v−u)(2t−u−v)"""
        R = self.R[k]; N = R['N']; C, S, n, _ = Tr.shape
        P = tal(Tr, xp.broadcast_to(R['steps_at'][None, None], (C, S, n, N)), 3)       # [C, S, n, N]
        P = xp.sort(xp.moveaxis(P, 2, 3), axis=-1)                                      # [C, S, N, n]
        prev = xp.concatenate([xp.full(P[..., :1].shape, -1e9, dtype=DT), P[..., :-1]], axis=-1)
        last = P[..., -1:]                                                              # [C, S, N, 1]
        P20 = P - 20.0
        wait = xp.zeros((C, S), dtype=DT); over = xp.zeros((C, S), dtype=DT); strand = xp.zeros((C, S), dtype=DT)
        for q in R['qs']:
            a = R['segA'][:, q][None, None, :, None]; b = R['segB'][:, q][None, None, :, None]; dn = R['dens'][:, q][None, None, :, None]
            dw = R['dens_w'][:, q][None, None, :, None] if 'dens_w' in R else dn       # 안전 무게(없으면 dn 그대로)
            u = xp.maximum(a, prev); v = xp.minimum(b, P)
            ok = (v > u) & (dn > 0)
            wait = wait + xp.where(ok, dw * (v - u) * (2.0 * P - u - v) * 0.5, 0.0).sum(axis=(2, 3))
            v2 = xp.minimum(v, P20)
            over = over + xp.where(ok & (v2 > u), dw * (v2 - u), 0.0).sum(axis=(2, 3))
            us = xp.maximum(a, last)
            strand = strand + xp.where((b > us) & (dn > 0), dn * (b - us), 0.0).sum(axis=(2, 3))
        return wait, over, strand                                                       # 각 [C, S]

    def xmass(self, ka, ias, Fr, plan_a):
        """갈아타는 흐름(시간대별 명/밤)을 앞 노선 운행에 나눔 → [C, n_a, L]
        'alight': 그 시간대 운행들 가운데 그 정류소에서 내리는 사람 수(계획) 비율대로(정밀 평가 sim_v1: 내리는 승객마다 같은 확률로 갈아탐)
        'equal' : 그 시간대 운행 수로 똑같이(대조용)"""
        hp = hidx(self.times_at(ka, plan_a, ias))                                            # [C, n_a, L]
        Fl = Fr[xp.arange(len(ias))[None, None, :], hp]                                      # [C, n_a, L] 그 운행 시간대의 흐름
        oh = (hp[..., None] == xp.arange(7)).astype(DT)                                      # [C, n_a, L, 7]
        if XMASS == 'alight' and ka in self._al:
            w = self._al[ka][:, :, xp.asarray(ias)]                                          # [C, n_a, L] 내리는 사람
            w = xp.maximum(w, 0.0)
            den = (w[..., None] * oh).sum(axis=1)                                            # [C, L, 7]
            cnt = oh.sum(axis=1)                                                             # [C, L, 7]
            d_run = tal(den, xp.moveaxis(hp, 1, 2), 2).swapaxes(1, 2)                        # [C, n_a, L]
            c_run = tal(cnt, xp.moveaxis(hp, 1, 2), 2).swapaxes(1, 2)
            share = xp.where(d_run > 1e-6, w / xp.maximum(d_run, 1e-6), 1.0 / xp.maximum(c_run, 1.0))
            return Fl * share
        cnt = oh.sum(axis=1)
        return Fl / xp.maximum(tal(cnt, xp.moveaxis(hp, 1, 2), 2).swapaxes(1, 2), 1)

    def times_at(self, k, Tarr, stops):
        """Tarr [C, S, n, N+1](또는 [C, n, N+1]) → 정류소 목록 stops(L)에서 운행별 시각 [..., n, L]"""
        R = self.R[k]; idx = R['steps_at'][:, xp.asarray(stops)]                        # [n, L] (CuPy: 색인도 GPU 배열로)
        shp = Tarr.shape[:-1] + (len(stops),)
        return tal(Tarr, xp.broadcast_to(idx.reshape((1,) * (Tarr.ndim - 2) + idx.shape), shp), Tarr.ndim - 1)

    def evaluate(self, t0s, H, noise, base_ref=None):
        C = t0s[0].shape[0]
        pen = xp.zeros(C, dtype=DT); plans, Trs = [], []
        self._al = {}
        crowd = xp.zeros(C, dtype=DT); crush = xp.zeros(C, dtype=DT); even = xp.zeros(C, dtype=DT); maxload = xp.zeros(C, dtype=DT)
        for k, R in enumerate(self.R):
            T, segT, hr = self.plan(k, t0s[k])
            cr_k, cu_k, ml_k, ev_k = self.plan_terms(k, T, segT)
            crowd = crowd + cr_k; crush = crush + cu_k; even = even + ev_k; maxload = xp.maximum(maxload, ml_k)
            Pp = self.times_at(k, T, np.arange(R['N']))                                    # [C, n, N] 계획 통과
            f = Pp.min(axis=1); l = Pp.max(axis=1)
            bf, bl = R['bfirst'], R['blast']; m = ~xp.isnan(bf)
            dev_f = xp.where(m, xp.abs(f - xp.nan_to_num(bf)), 0.0)
            dl = l - xp.nan_to_num(bl)
            dev_l = xp.where(m, xp.maximum(dl - TOL_LAST - 0.01, 0.0) + xp.maximum(-dl - 0.01, 0.0), 0.0)     # 0.01분: float32 반올림 여유
            pen = pen + WSPAN * (xp.maximum(dev_f - 0.01, 0.0) + dev_l).sum(axis=1)
            plans.append(T)
            Trs.append(self.realize(k, T, segT, hr, noise))
        S = Trs[0].shape[1]
        hold_cost = xp.zeros((C, S), dtype=DT); hold_min = xp.zeros((C, S), dtype=DT)
        dep_extra = {}                                                                   # 노선별 [C,S,n,N+1] 거점 정류소에서 기다린 분(떠나는 시각 = 닿은 시각 + 이것)
        if H is not None:
            for h_i, (kb, ib) in enumerate(self.hubs):
                Hh = H[:, h_i].astype(DT)
                if float(Hh.max()) <= 0:
                    continue
                d = self.times_at(kb, Trs[kb], np.array([ib]))[..., 0]                       # [C, S, n_b]
                need = xp.zeros_like(d)
                for ka, ias, wks, Fr in self.hub_in[h_i]:
                    x = self.times_at(ka, Trs[ka], ias) + wks[None, None, None, :]               # [C, S, n_a, L]
                    mass = self.xmass(ka, ias, Fr, plans[ka])                                     # [C, n_a, L]
                    dl = x[:, :, None] - d[:, :, :, None, None]                                  # [C, S, n_b, n_a, L]
                    okh = (dl > 0) & (dl <= Hh[:, None, None, None, None]) & (mass[:, None, None] >= THETA)
                    need = xp.maximum(need, xp.where(okh, dl + 0.3, 0.0).max(axis=(-1, -2)))
                need = xp.minimum(need, Hh[:, None, None])
                if float(need.max()) <= 0:
                    continue
                Rb = self.R[kb]
                after = (xp.arange(Rb['N'] + 1)[None, :] > Rb['steps_at'][:, ib][:, None])     # [n_b, N+1] 거점 다음 정류소부터 늦어짐
                at_hub = (xp.arange(Rb['N'] + 1)[None, :] == Rb['steps_at'][:, ib][:, None])  # [n_b, N+1] 거점 정류소
                Trs[kb] = Trs[kb] + need[..., None] * after[None, None]
                add = need[..., None] * at_hub[None, None]
                dep_extra[kb] = dep_extra[kb] + add if kb in dep_extra else add               # 거점에서 떠나는 시각 = 닿은 시각 + need (기다려 준 승객이 탐)
                ld = Rb['load'][ib][hidx(d)]
                hold_cost = hold_cost + (ld * cb(need)).sum(axis=-1)
                hold_min = hold_min + need.sum(axis=-1)
        J = xp.zeros((C, S), dtype=DT); per_w = []
        for k, R in enumerate(self.R):
            wait, over, strand = self.stop_waits(k, Trs[k])
            J = J + wait + W20 * over * 20.0 + W_STRAND * strand
            per_w.append((wait / max(R['pax'], 1e-9)).mean(axis=1))                         # 노선 평균 처음 대기 [C]
        xcost = xp.zeros((C, S), dtype=DT); xw = xp.zeros((C, S), dtype=DT); xm = xp.zeros(C, dtype=DT); x10 = xp.zeros((C, S), dtype=DT)
        for (ka, kb), Lk in self.links.items():
            ia, ib = Lk['ia'], Lk['ib']
            A = self.times_at(ka, Trs[ka], ia)                                               # [C, S, n_a, L]
            Tb = Trs[kb] + dep_extra[kb] if kb in dep_extra else Trs[kb]                    # 받는 차: 떠나는 시각(거점에서 기다린 분 포함)
            Bs = xp.sort(self.times_at(kb, Tb, ib), axis=2)                                  # [C, S, n_b, L]
            x = A + Lk['walk'][None, None, None, :]
            idx = (Bs[:, :, None, :, :] < x[:, :, :, None, :]).sum(axis=3)                   # [C, S, n_a, L]
            nb = Bs.shape[2]
            nxt = tal(Bs, xp.minimum(idx, nb - 1), 2)
            w = xp.where(idx < nb, nxt - x, X_CAP)
            mass = self.xmass(ka, ia, Lk['F'], plans[ka])                                    # [C, n_a, L]
            xcost = xcost + (mass[:, None] * cx(w)).sum(axis=(2, 3))
            xw = xw + (mass[:, None] * w).sum(axis=(2, 3)); x10 = x10 + (mass[:, None] * (w > 10)).sum(axis=(2, 3))
            xm = xm + mass.sum(axis=(1, 2))
        ffc = xp.zeros((C, S), dtype=DT); ffw = xp.zeros((C, S), dtype=DT)
        for E in self.ext:                                                                   # 반딧불이 → N버스(반딧불이 시각은 고정)
            kb = E['kb']
            Tb = Trs[kb] + dep_extra[kb] if kb in dep_extra else Trs[kb]
            Bs = xp.sort(self.times_at(kb, Tb, E['ib']), axis=2)                             # [C, S, n_b, L]
            x = xp.broadcast_to(E['x'][None, None], (C, S) + tuple(E['x'].shape))            # [C, S, n_t, L]
            idx = (Bs[:, :, None, :, :] < x[:, :, :, None, :]).sum(axis=3)
            nb = Bs.shape[2]
            nxt = tal(Bs, xp.minimum(idx, nb - 1), 2)
            w = xp.where(idx < nb, nxt - x, X_CAP)
            ffc = ffc + (E['F'][None, None] * cx(w)).sum(axis=(2, 3))
            ffw = ffw + (E['F'][None, None] * w).sum(axis=(2, 3))
        xcost = xcost + FF_W * ffc
        guard = xp.zeros(C, dtype=DT)
        if base_ref is not None:
            for k in range(len(self.R)):
                guard = guard + W_GUARD * xp.maximum(per_w[k] - base_ref[k] - GUARD_TOL, 0.0)
        Js = J + xcost + hold_cost                                                           # [C, S] 난수마다(공통 난수 대응 비교용)
        eta = getattr(self, 'cvar_eta', None)
        if CVAR_A > 0 and eta is not None:                                                   # 나쁜 밤 목적식: 밤마다 바꿔 넣으므로 공통 난수 대응 비교 및 받아들이기가 그대로 맞음
            Js = (1.0 - CVAR_L) * Js + CVAR_L * (eta + xp.maximum(Js - eta, 0.0) / CVAR_A)
        Jdet = pen + guard + WCAP * crowd + WCRUSH * crush + W_EVEN * even                   # [C] 난수와 무관(계획 기준)
        Jt = Js.mean(axis=1) + Jdet
        return {'J': Jt, 'J_stop': J.mean(axis=1), 'x_cost': xcost.mean(axis=1), 'hold_cost': hold_cost.mean(axis=1), 'hold_min': hold_min.mean(axis=1),
                'pen': pen, 'guard': guard, 'x_wait': xw.mean(axis=1) / xp.maximum(xm, 1e-9), 'x_gt10': x10.mean(axis=1) / xp.maximum(xm, 1e-9),
                'crowd': crowd, 'crush': crush, 'even': even, 'maxload': maxload, 'Js': Js, 'Jdet': Jdet,
                'per_w': per_w, 'ff_cost': ffc.mean(axis=1), 'ff_wait': ffw.mean(axis=1) / max(self.ff_total, 1e-9)}


def to_np(a):
    return a.get() if hasattr(a, 'get') else np.asarray(a)


def search(vn, hours, C, S, seed=1, log=None, save=None, init=None):
    rng = np.random.default_rng(seed)
    t0 = [R['t0'].copy() for R in vn.R]
    H = np.zeros(len(vn.hubs), dtype=np.int64)
    if init is not None:                                                      # 다른 방법(경사하강)의 결과에서 이어 가기
        t0 = [np.asarray(a, dtype=float).copy() for a in init[0]]; H = np.minimum(np.asarray(init[1], dtype=np.int64), H_MAX)
    mov = [k for k, R in enumerate(vn.R) if R['movable']]
    wts = np.array([vn.R[k]['pax'] for k in mov]); wts = wts / wts.sum()
    hub_w = vn.hub_flow / vn.hub_flow.sum()
    steps = np.array([-5, -3, -2, -1, -0.5, 0.5, 1, 2, 3, 5])

    def batch(cands_t0, cands_H, noise, base_ref):
        t0s = [fa(np.stack([c[k] for c in cands_t0])) for k in range(len(vn.R))]
        return vn.evaluate(t0s, xp.asarray(np.stack(cands_H)), noise, base_ref)

    def base_reference(noise):
        bt0 = [np.array(R['t0']) if (GUARD_REF == 'start' or R['base_t0'] is None) else R['base_t0'] for R in vn.R]
        out = batch([bt0], [np.zeros_like(H)], noise, None)
        return [to_np(x)[0] for x in out['per_w']]

    def paired(out, i, j):
        """공통 난수 대응 차이(i − j): 평균, 표준오차"""
        d = to_np(out['Js'])[i].astype(np.float64) - to_np(out['Js'])[j].astype(np.float64)
        d = d + float(to_np(out['Jdet'])[i]) - float(to_np(out['Jdet'])[j])
        se = float(d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else 0.0
        return float(d.mean()), se

    def new_noise(sn):
        nz = vn.make_noise(S, sn); vz = vn.make_noise(S, 10_000_000 + sn)          # 고르는 난수 / 확인용 난수(따로)
        return nz, [fa(np.array([v])) for v in base_reference(nz)], vz, [fa(np.array([v])) for v in base_reference(vz)]

    t_start = time.time(); it = 0; seed_n = seed * 1000; n_acc = 0; n_rej = 0
    noise, bref, vnoise, vbref = new_noise(seed_n)
    cur = batch([t0], [H], noise, bref); Jc = float(to_np(cur['J'])[0])

    def f0(key):
        return float(to_np(cur[key])[0])

    def report(tag):
        el = max(time.time() - t_start, 1e-9)
        msg = (f"{tag} it {it} {el:.0f}s ({it / el:.2f} it/s) J {Jc:.1f} stop {f0('J_stop'):.1f} xfer {f0('x_cost'):.1f} "
               f"hold {f0('hold_cost'):.1f} crowd {f0('crowd'):.1f} crush {f0('crush'):.1f} even {f0('even'):.1f} maxload {f0('maxload'):.1f} "
               f"pen {f0('pen'):.1f} guard {f0('guard'):.1f} xwait {f0('x_wait'):.2f} x>10 {f0('x_gt10') * 100:.1f}% "
               + (f"ffwait {f0('ff_wait'):.2f} " if vn.ext else '') + f"받음 {n_acc} 확인탈락 {n_rej} holds {int((H > 0).sum())} H {H.tolist()}")
        print(msg, flush=True)
        if log:
            open(log, 'a', encoding='utf-8').write(msg + '\n')
    head = (f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} {vn.nt} 시작 안 {vn.start} | 후보 C {C}, 난수 S {S}(+확인 {S}), {hours}시간, "
            f"{'GPU' if xp is not np else 'CPU'} {np.dtype(DT).name} | 노선 {len(vn.R)}, 거점 {len(vn.hubs)} | "
            f"W_EVEN {W_EVEN}, 막차 허용 +{TOL_LAST:g}분, 혼잡 {WCAP}/{WCRUSH}(정원 {CAP}/{CRUSH}), Z_VAL {Z_VAL}, 보호 기준 {GUARD_REF}" + (f", 반딧불이 연결 {FF_LINKS}(흐름 {vn.ff_total:.0f}명, 무게 {FF_W})" if vn.ext else '') + " | "
            f"출발 변동 {vn.dep_sd[0]:.2f}/{vn.dep_sd[1]:.2f}분 | 그대로 두는 노선 {[R['rt'] for R in vn.R if not R['movable']]}")
    print(head, flush=True)
    if log:
        open(log, 'a', encoding='utf-8').write(head + '\n')
    report('start')
    last_save = time.time()
    while time.time() - t_start < hours * 3600:
        it += 1
        cands_t0, cands_H = [], []
        for c in range(C):
            nt0 = [a.copy() for a in t0]; nH = H.copy()
            for _ in range(1 + int(rng.random() < 0.3) + int(rng.random() < 0.1)):
                if rng.random() < 0.75:
                    k = mov[rng.choice(len(mov), p=wts)]; j = rng.integers(vn.R[k]['n'])
                    nt0[k][j] = round(nt0[k][j] + float(rng.choice(steps)), 2)
                else:
                    h = rng.choice(len(H), p=hub_w)
                    nH[h] = int(np.clip(nH[h] + rng.choice([-3, -2, -1, 1, 2, 3]), 0, H_MAX))
            cands_t0.append(nt0); cands_H.append(nH)
        out = batch(cands_t0, cands_H, noise, bref)
        Js = to_np(out['J']); thr = max(1e-6, MIN_GAIN * abs(Jc))
        top = [int(b) for b in np.argsort(Js)[:3] if Js[b] < Jc - thr]            # 고르는 난수에서 좋아진 상위 3개
        if top:
            vo = batch([t0] + [cands_t0[b] for b in top], [H] + [cands_H[b] for b in top], vnoise, vbref)
            best, best_m = None, 0.0
            for q, b in enumerate(top):
                m, se = paired(vo, q + 1, 0)                                         # 확인용 난수에서 공통 난수 대응 차이
                if m < -max(Z_VAL * se, thr) and m < best_m:
                    best, best_m = b, m
            if best is not None:
                t0 = cands_t0[best]; H = cands_H[best]; n_acc += 1
                cur = {kk: (vv[best:best + 1] if not isinstance(vv, list) else [x[best:best + 1] for x in vv]) for kk, vv in out.items()}
                Jc = float(Js[best])
            else:
                n_rej += 1
        if it % 50 == 0:                                                     # 난수를 바꿔 현재 안을 다시 잼(난수에 맞춰지는 것을 막음)
            seed_n += 1; noise, bref, vnoise, vbref = new_noise(seed_n)
            cur = batch([t0], [H], noise, bref); Jc = float(to_np(cur['J'])[0])
            report('re')
        if save and time.time() - last_save > 600:
            save(t0, H); last_save = time.time()
    report('end')
    if save:
        save(t0, H)
    # 마지막 확인: 새 난수 큰 묶음으로 시작 안 및 결과를 공통 난수 대응으로 비교(보호 벌점은 뺌)
    nb = max(S * 4, 64)
    big = vn.make_noise(nb, 999)
    st0 = [R['t0'].copy() for R in vn.R]
    fin = batch([st0, t0, t0], [np.zeros_like(H), np.zeros_like(H), H], big, None)
    J3 = to_np(fin['J'])
    m1, s1 = paired(fin, 1, 0); m2, s2 = paired(fin, 2, 0)

    def L3(key, nd=1, mul=1.0):
        return [round(float(x) * mul, nd) for x in to_np(fin[key])]
    msg = (f"final(난수 {nb}벌, 보호 벌점 뺌) J 시작 {J3[0]:.1f} / 결과 시간표 {J3[1]:.1f} / 결과 시간표 + 기다리기 {J3[2]:.1f} | "
           f"시작 대비 차이(공통 난수 대응, ±표준오차) 시간표 {m1:+.1f}±{s1:.1f} / + 기다리기 {m2:+.1f}±{s2:.1f} | "
           f"갈아탈 때 대기 {L3('x_wait', 2)} 10분 초과 {L3('x_gt10', 1, 100.0)}% | 처음 대기 J {L3('J_stop')} | "
           f"혼잡 {L3('crowd')} 만차 {L3('crush')} 고르기 {L3('even')} 최대 승객 {L3('maxload')}")
    print(msg, flush=True)
    if log:
        open(log, 'a', encoding='utf-8').write(msg + '\n')
    return t0, H


if __name__ == '__main__':
    if '--hmax' in sys.argv:                                          # 거점 기다리기 상한(분)
        _i = sys.argv.index('--hmax'); H_MAX = int(sys.argv[_i + 1]); del sys.argv[_i:_i + 2]
        assert 0 < H_MAX <= 10, H_MAX
    HS = f'_h{H_MAX}' if H_MAX < 10 else ''
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = sys.argv[2] if len(sys.argv) > 2 else 'tt'
    hours = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    C = int(sys.argv[4]) if len(sys.argv) > 4 else 256
    S = int(sys.argv[5]) if len(sys.argv) > 5 else 32
    devname = sys.argv[6] if len(sys.argv) > 6 else 'gpu'
    if devname == 'gpu':
        cp = use_gpu()
        nm = cp.cuda.runtime.getDeviceProperties(0)['name']
        print('GPU', nm.decode() if isinstance(nm, bytes) else nm, '| 메모리(GB)', round(cp.cuda.runtime.memGetInfo()[1] / 2 ** 30, 1), flush=True)
    vn = VecNet(nt, start)
    print(nt, start, '노선', len(vn.rts), '갈아타기 연결 쌍', sum(len(L['ia']) for L in vn.links.values()), '흐름(명/밤)', round(vn.xfer_total, 1),
          '거점', len(vn.hubs), flush=True)
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    speedtest = len(sys.argv) > 7 and sys.argv[7] == 'speedtest'
    log = os.path.join(L, f'joint_speedtest{HS}_{start}_{nt}.txt' if speedtest else f'joint{HS}_{start}_{nt}.txt')
    print('기록 파일:', log, flush=True)

    def save(t0, H):
        scen = {}
        for k, R in enumerate(vn.R):
            scen[R['rt']] = [[int(s), float(t)] for s, t in sorted(zip(R['s0'], t0[k]), key=lambda x: x[1])]
        json.dump(scen, open(os.path.join(o.D, f'scen_v6_joint{HS}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        json.dump({'hubs': [[vn.rts[kb], ib, int(h)] for (kb, ib), h in zip(vn.hubs, H)], 'theta': THETA, 'hmax': H_MAX,
                   'params': {'X_FREE': X_FREE, 'TAU_X': TAU_X, 'X_CAP': X_CAP, 'W_ONB': W_ONB, 'B_FREE': B_FREE, 'TAU_B': TAU_B}},
                  open(os.path.join(o.D, f'holds_joint{HS}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    while True:
        try:
            search(vn, hours, C, S, log=log, save=(None if speedtest else save))
            break
        except Exception as e:                                         # GPU 메모리가 모자라면 후보 수를 반으로 줄여 다시
            if ('memory' in str(e).lower() or 'Memory' in type(e).__name__) and C > 16:
                C //= 2
                print('GPU 메모리 부족 → 후보 수', C, '로 다시', flush=True)
                if xp is not np:
                    xp.get_default_memory_pool().free_all_blocks()
                continue
            raise
