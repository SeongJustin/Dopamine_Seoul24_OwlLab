"""R2 새 노선 효과 계산(미리 정한 평가 계획대로)
단계
  calib: 현행 망(14노선, 실제 배차 및 실제 차량)으로 노선별 01~03시 승차(대중교통 몫 T만)를 카드 승차와 견주어
          밤 종류별 수요 배율 s = 카드 합 ÷ 모형 합을 정하고, 노선별 검증 표를 남김. 차량 모형 확인표도 남김.
  first: 후보(휴일전날, 평일 풀 합집합)마다 및 차량 n마다 '현행 + 후보'의 한 주 가중 이득을 잼(예산 > 0 기준, 기증 노선 없음)
          나눠 돌릴 때 --shard i/n (결과 out/eval5/first_<i>of<n>.csv)
  celf : 예산(+0/+10/+20/+40대)마다 게으른 욕심쟁이(CELF)로 고르기. 기준 둘('이득', '이득 ÷ 차량')을 다 돌려 나은 쪽.
          단계마다 우선순위 위 TOPK개는 지금 상태에서 다시 잼(이득이 줄어드는 성질이 깨질 수 있어서).
목적: 한 주 = 평일 5밤 + 휴일전날 2밤. 각 밤 J = Σ 수요 × 일반화 시간(rr_net.evaluate, 밤 인구 표본점) × 밤 종류 배율 s.
차량 모형: 현행 노선 r은 실제 차량 n_r(실시간 N버스 기록 11/27~11/30 밤마다 본 차량 수, 합 140)과 실제 배차 h_r로
  쉼 L_r = n_r × h_r − 한 바퀴_r 을 정하고, 차량을 바꾸면 h = (한 바퀴 + L_r) ÷ n. 새 노선은 L = 현행 노선 L_r의 중앙값(쉼 보정),
  배차는 H_MAX(40분) 이하가 되는 n만. '+0' = 실제 140대 안에서: 새 노선 차는 현행 노선에서 한 대씩 '빼서 가장 덜 손해 보는' 곳에서 가져옴.
사용: python rr_eval5.py calib | first [--shard i/n] | celf [--budgets 0,10,20,40] [--maxr 30]   (세 단계 모두 [--lnew 10] 가능)
      민감도는 RR_EVAL_TAG=<이름> 을 켜서 out/eval5_<이름> 에 따로 남김
인구판: 새 인구(RR_POP=v2 등)는 표본점(rr_net)과 후보 풀(out/pool5_<판>, RR_POOL_DIR로 바꿈)을 그 판으로 읽음. 결과 폴더에
      pop_version.txt(인구 및 풀)를 남기고, 다른 인구 및 풀로 만든 폴더(도장 없는 폴더 = v1 및 pool5)에는 쓰지 않고 멈춤 → 새 RR_EVAL_TAG(예: op_p2)를 씀
"""
import os, sys, json, time, heapq, math
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('RR_PTS', 'pop')
import rrcfg
import rr_net as rn

STAGE = sys.argv[1] if len(sys.argv) > 1 else 'calib'
ARG = sys.argv[2:]


def opt(name, default):
    return ARG[ARG.index(name) + 1] if name in ARG else default


NIGHTS = {'휴일전날': 2.0, '평일': 5.0}                    # 한 주 가중
N_OBS = {'N13': 12, 'N15': 13, 'N16': 12, 'N26': 10, 'N30': 4, 'N31': 8, 'N37': 8, 'N51': 8,
         'N61': 16, 'N62': 12, 'N64': 8, 'N72': 9, 'N73': 8, 'N75': 12}   # 11/27~11/30 밤마다 본 차량 수(140~141대)
H_MAX = 40.0
# '+0' 기증 한도(미리 정한 규칙: '카드 01~03시 최대 재차가 높은 노선은 빼지 않음'):
# 현행 노선 r에서 차를 빼서 n대가 되면 01~02시 최대 대당 재차가 PEAK[r] × n0 ÷ n 으로 는다고 보고, 이것이 PAX_CAP(기본 정원 50명 =
# 좌석 24 + 입석 26)을 넘지 않는 데까지만 뺌. PEAK = 03_결과물/5_노선별_차내혼잡_재차인원_분석.xlsx '시간대별_피크'의 01 및 02시 대당 재차 최대
# (STCIS 토요일 밤 하루). 민감도: RR_PAX=24(좌석만, 서서 가는 사람 없게)
PAX_CAP = float(os.environ.get('RR_PAX', '50'))
PEAK_0103 = {'N13': 48.0, 'N15': 45.4545, 'N16': 27.0, 'N26': 46.2264, 'N30': 38.9706, 'N31': 40.0, 'N37': 30.5556, 'N51': 41.791,
             'N61': 12.2517, 'N62': 18.8742, 'N64': 26.9231, 'N72': 53.0, 'N73': 38.0, 'N75': 25.0}
DONOR_RULE = f'pax{PAX_CAP:g}'
# 한 예산에 더할 새 노선 수 상한 30: 예산, 멈춤 문턱(V의 0.1%) 및 '+0' 기증 한도가 먼저 걸리게 넉넉히 둠.
# 작업자에게는 환경변수 RR_MAXR로 넘김
MAXR = int(os.environ.get('RR_MAXR', '30'))
RUN_RULE = f'{DONOR_RULE}-maxr{MAXR}'
N_OPTS = [2, 3, 4, 6, 8]
ALPHA = float(opt('--alpha', os.environ.get('RR_ALPHA', '0.1')))   # RR_ALPHA로 택시 및 차 이동의 무게(기본 0.1)를 바꿈: rr_eval5_sens(인자를 못 받음)용, 결과는 다른 RR_EVAL_TAG 폴더에
TOPK = int(opt('--topk', 30))
MIN_GAIN = float(os.environ.get('RR_MINGAIN', '0.001'))     # 한 걸음 이득이 V의 0.1% 아래면 멈춤
TAG = os.environ.get('RR_EVAL_TAG', '')                     # 민감도 실행은 다른 폴더에(예: RR_EVAL_TAG=lnew10 → out/eval5_lnew10)
OUT = os.path.join(rrcfg.RRO, 'eval5_test' if os.environ.get('RR_EVAL_TEST') else ('eval5_' + TAG if TAG else 'eval5'))
CODE_VER = 'v5.1-ffdedup'   # calib, first 및 celf가 같은 코드판인지 확인하는 표시(ffdedup = 반딧불이 정류소 중복 없앰)
os.makedirs(OUT, exist_ok=True)
POP_STAMP = f'pop={rrcfg.POP or "v1"} pool={rrcfg.POOL_DIR}'   # 이 폴더 결과를 만든 인구판 및 후보 풀


def _pop_guard():
    """인구판, 풀이 다른 결과가 한 폴더에 섞이지 않게. 기본(v1 인구판 및 pool5)이고 도장이 없으면 아무것도 쓰지 않음(그 폴더는 그대로 둠)"""
    f = os.path.join(OUT, 'pop_version.txt')
    if os.path.exists(f):
        have = open(f, encoding='utf-8').read().strip()
        if have != POP_STAMP:
            sys.exit(f'[멈춤] {OUT} 의 결과는 {have} 로 만든 것: 지금 {POP_STAMP}. 다른 RR_EVAL_TAG를 쓸 것')
        return
    if POP_STAMP == 'pop=v1 pool=pool5':
        return
    if [x for x in os.listdir(OUT) if x != 'pop_version.txt']:
        sys.exit(f'[멈춤] {OUT} 에 도장 없는(= v1, pool5) 결과가 있음:{POP_STAMP} 로는 새 RR_EVAL_TAG를 쓸 것')
    open(f, 'w', encoding='utf-8').write(POP_STAMP + chr(10))


_pop_guard()


def load_pool():
    """두 풀 합집합: 같은 정류소 순서는 하나로, 같은 차고지 안 정류소 자카드 ≥ 0.85면 두 거점 덮음 작은 값이 높은 쪽을 남김"""
    if os.environ.get('RR_EVAL_TEST'):                      # 코드 시험용: 후보 대신 현행 노선 복사본(새 노선 효과가 아님)
        R = rn.current_routes()
        return [{'cid': f'T{i + 1}', 'id': f'TEST-{r["name"]}', 'src': 'test', 'method': 'T', 'stops': r['stops'], 'gid': -1, 'cov_A': 1.0, 'cov_B': 1.0,
                 'cycle_min': 150.0, 'A_nm': r['name'], 'B_nm': '복사'} for i, r in enumerate(R[:3])]
    recs = []
    for nt in NIGHTS:
        for r in json.load(open(os.path.join(rrcfg.RRO, rrcfg.POOL_DIR, f'pool_{nt}.json'), encoding='utf-8')):   # 기본 pool5, RR_POP=v2면 pool5_v2
            r = dict(r); r['src'] = nt; recs.append(r)
    seen, uniq = {}, []
    for r in recs:
        k = tuple(r['stops'])
        if k in seen:
            uniq[seen[k]]['src'] += ',' + r['src']
            continue
        seen[k] = len(uniq); uniq.append(r)
    def cov(r):
        v = [x for x in (r.get('cov_A'), r.get('cov_B')) if x is not None and x == x]
        return min(v) if v else 0.0
    keep = []
    by_g = {}
    for r in sorted(uniq, key=lambda r: (-round(cov(r), 2), r['cycle_min'], r['id'])):
        S = set(r['stops']); dup = False
        for q in by_g.get(r['gid'], []):
            if len(S & q) / len(S | q) >= 0.85:
                dup = True; break
        if not dup:
            by_g.setdefault(r['gid'], []).append(S); keep.append(r)
    for i, r in enumerate(keep):
        r['cid'] = f"C{i + 1:04d}"
    return keep


FF_ON = os.environ.get('RR_FF', '1') == '1'
FF_HW = 24.0      # 반딧불이01 01~03시 배차(분). 12/1~2 실제 되짚기 출발 00:57 및 01:23 및 01:47 및 02:13(간격 26, 24 및 26분): 24분을 씀
FF_HW_EVAL = float(os.environ.get('RR_FF_HW', FF_HW))   # 평가(J)에서만 쓰는 반딧불이 배차(분). 보정(calib)은 지금 배차 FF_HW 그대로. 기본은 FF_HW와 같음


def ff_route(data):
    import glob
    fs = sorted(glob.glob(os.path.join(rrcfg.RAW, '실시간_반딧불이로그', '노선정보_*', '정류소_113000009.csv')))
    if not fs:
        return []
    f = pd.read_csv(fs[-1], encoding='utf-8-sig')
    f = f.drop_duplicates('seq').sort_values('seq')              # 기록기가 같은 날 두 번 켜져 목록이 두 번 붙은 파일도 한 바퀴로
    f = f[~f.stationNm.astype(str).str.contains('가상')]
    st = [int(x) for x in pd.to_numeric(f.station, errors='coerce').dropna().astype('int64') if int(x) in data.stop_xy]
    return [{'name': 'FF01', 'stops': st, 'headway': FF_HW}] if len(st) > 5 else []


class Night:
    def __init__(self, nt, alpha=None, pts='pop', walk_max=None, lnew_fn=None):
        """기본값은 본 계산과 같음. 민감도(rr_eval5_sens.py)만 alpha, pts, walk_max 및 lnew_fn을 바꿈"""
        self.nt = nt
        self.data = rn.Data(nt, K=6, alpha=ALPHA if alpha is None else alpha, pts=pts)
        if walk_max is not None:
            self.data.ps = self.data.ps[self.data.ps.d_m <= walk_max].reset_index(drop=True)
        self.lnew_fn = lnew_fn
        v = pd.read_csv(os.path.join(rrcfg.RRO, f'validate_{nt}.csv'))
        self.h_act = dict(zip(v.route, v.headway))
        self.cur = rn.current_routes(self.h_act)
        self.names = [r['name'] for r in self.cur]
        net = rn.Net(self.data, self.cur)
        self.cyc = net.cycle - rn.LAYOVER                     # 달리는 한 바퀴(분)
        self.n0 = np.array([N_OBS[n] for n in self.names], float)
        self.n_min = np.array([min(N_OBS[n], max(2, math.ceil(PEAK_0103[n] * N_OBS[n] / PAX_CAP - 1e-9))) for n in self.names], float)  # 기증 한도
        self.L = self.n0 * np.array([self.h_act[n] for n in self.names]) - self.cyc
        self.L_new = float(opt('--lnew', os.environ.get('RR_LNEW', np.median(self.L))))  # 새 노선 쉼: 현행 쉼 중앙값(기본) 또는 --lnew 10 및 RR_LNEW=10(민감도)
        self.s = 1.0
        self._net = {}
        self.ff = ff_route(self.data) if FF_ON else []         # 반딧불이01: 고정 노선(차량 예산 밖), 01~03시 평균 배차 FF_HW분

    def h_cur(self, n):
        return (self.cyc + self.L) / np.asarray(n, float)

    def h_new(self, cyc, n):
        return (cyc + (self.L_new if self.lnew_fn is None else self.lnew_fn(cyc))) / n

    def J(self, n_cur, add):
        """add = [(후보 rec, n)] → 배율 적용한 J"""
        key = tuple(a[0]['cid'] for a in add)
        if key not in self._net:
            if len(self._net) > 64:
                self._net.clear()
            self._net[key] = rn.Net(self.data, self.cur + self.ff + [{'name': a[0]['cid'], 'stops': a[0]['stops'], 'headway': 30.0} for a in add])
        net = self._net[key]
        k0 = len(self.cur) + len(self.ff)
        h = np.r_[self.h_cur(n_cur), [FF_HW_EVAL] * len(self.ff), [self.h_new(net.cycle[k0 + i] - rn.LAYOVER, a[1]) for i, a in enumerate(add)]]
        return self.s * rn.evaluate(net, h)['J']


def calib():
    rows, info = calib_core()
    info['_code'] = CODE_VER
    pd.DataFrame(rows).to_csv(os.path.join(OUT, 'calib_routes.csv'), index=False, encoding='utf-8-sig')
    json.dump(info, open(os.path.join(OUT, 'calib.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def calib_core(make_night=None, pts='pop', walk_max=None):
    """현행 망(+반딧불이01)의 01~03시 N노선 승차를 카드 승차에 맞추는 밤 종류 배율. make_night(nt)는 민감도용"""
    rows, info = [], {}
    for nt in NIGHTS:
        t0 = time.time()
        N = Night(nt) if make_night is None else make_night(nt)
        d0 = rn.Data(nt, K=6, alpha=0.0, pts=pts)               # 카드와 같은 무리(대중교통 몫 T만)
        if walk_max is not None:
            d0.ps = d0.ps[d0.ps.d_m <= walk_max].reset_index(drop=True)
        net = rn.Net(d0, N.cur + N.ff)                          # 평가와 같은 망(반딧불이01 포함)
        ev = rn.evaluate(net, np.r_[N.h_cur(N.n0), [FF_HW] * len(N.ff)], detail=True)
        board, split = rn.route_flows(net, ev)
        board = board[:len(N.cur)]                              # N노선만(카드 자료가 N노선)
        card = np.load(os.path.join(rrcfg.OPTD, f'od_card_aug_oct_{nt}.npz'))
        cs = np.array([float(card[n].sum()) for n in N.names])
        s = cs.sum() / board.sum()
        for i, n in enumerate(N.names):
            rows.append({'night': nt, 'route': n, 'model': round(board[i], 1), 'model_scaled': round(board[i] * s, 1), 'card': round(cs[i], 1),
                         'model_share': round(board[i] / board.sum(), 4), 'card_share': round(cs[i] / cs.sum(), 4),
                         'n_obs': int(N.n0[i]), 'headway_act': round(N.h_act[n], 1), 'cycle_model': round(N.cyc[i], 1), 'layover_implied': round(N.L[i], 1)})
        r = np.corrcoef(board, cs)[0, 1]
        mape = float(np.mean(np.abs(board / board.sum() - cs / cs.sum()) / (cs / cs.sum())))
        info[nt] = {'scale_s': round(float(s), 4), 'model_board': round(float(board.sum())), 'card_board': round(float(cs.sum())), 'ff_in_net': bool(N.ff),
                    'corr_route': round(float(r), 3), 'share_mape': round(mape, 3), 'L_new_median': round(N.L_new, 1),
                    'vehicles_obs': int(N.n0.sum()), 'served': round(ev['served'], 3), 'sec': round(time.time() - t0)}
        print(nt, info[nt], flush=True)
    return rows, info


def nights_scaled():
    info = json.load(open(os.path.join(OUT, 'calib.json'), encoding='utf-8'))
    NS = {}
    for nt in NIGHTS:
        N = Night(nt); N.s = info[nt]['scale_s']; NS[nt] = N
    return NS


def V(NS, n_cur, add):
    return sum(w * NS[nt].J(n_cur[nt], add) for nt, w in NIGHTS.items())


def first():
    sh = opt('--shard', '1/1'); i, n = (int(x) for x in sh.split('/'))
    pool = load_pool()
    mine = [r for k, r in enumerate(pool) if k % n == i - 1]
    NS = nights_scaled()
    rows, V0 = first_core(NS, mine)
    pd.DataFrame(rows).to_csv(os.path.join(OUT, f'first_{i}of{n}.csv'), index=False, encoding='utf-8-sig')
    print('done', len(mine), 'candidates', 'V0', round(V0))


def first_core(NS, mine):
    n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
    V0 = V(NS, n0, [])
    rows, t0 = [], time.time()
    for k, r in enumerate(mine):
        cyc = r['cycle_min'] - rn.LAYOVER
        for nv in N_OPTS:
            if max(NS[nt].h_new(cyc, nv) for nt in NIGHTS) > H_MAX:
                continue
            g = V0 - V(NS, n0, [(r, nv)])
            rows.append({'cid': r['cid'], 'id': r['id'], 'src': r['src'], 'method': r['method'], 'n': nv, 'gain': g, 'gain_per_veh': g / nv,
                         'gain_pct': g / V0 * 100, 'cycle_min': r['cycle_min'], 'code': CODE_VER})
        if (k + 1) % 20 == 0:
            print(f'  {k + 1}/{len(mine)} ({time.time() - t0:.0f}s)', flush=True)
    print(f'  first {len(mine)}개 {time.time() - t0:.0f}s', flush=True)
    return rows, V0


def donor_seq(NS, n_cur, add, kmax=8):
    """'+0': 지금 망(현행 + 이미 더한 노선)에서 현행 노선 차를 한 대씩 '빼서 가장 덜 손해 보는' 곳에서 kmax대까지 차례로 뺀 상태 목록.
    한 대 뺄 때마다 모든 노선의 손해를 다시 잼. 후보는 n대가 필요하면 n번째 상태를 씀(후보 없이 잰 손해: 근사)"""
    n = {nt: n_cur[nt].copy() for nt in NIGHTS}
    Vb = V(NS, n, add)
    seq = []
    for _ in range(kmax):
        best = None
        for j in range(len(NS['평일'].names)):
            nn = {nt: n[nt].copy() for nt in NIGHTS}
            ok = True
            for nt in NIGHTS:
                nn[nt][j] -= 1
                if nn[nt][j] < NS[nt].n_min[j] or NS[nt].h_cur(nn[nt])[j] > H_MAX + 5.0:
                    ok = False
            if not ok:
                continue
            loss = V(NS, nn, add) - Vb
            if best is None or loss < best[0]:
                best = (loss, j, nn)
        if best is None:
            break
        Vb += best[0]; n = best[2]; seq.append(n)
    return seq


def _stale():
    """calib.json 및 first_*.csv가 지금 코드판으로 만든 것인지. 아니면 True"""
    try:
        if json.load(open(os.path.join(OUT, 'calib.json'), encoding='utf-8')).get('_code') != CODE_VER:
            return True
    except Exception:
        return True
    fs = [f for f in sorted(os.listdir(OUT)) if f.startswith('first_')]
    if not fs:
        return True
    for f in fs:
        d = pd.read_csv(os.path.join(OUT, f))
        if 'code' not in d.columns or (d['code'].astype(str) != CODE_VER).any():
            return True
    return False


def celf():
    if _stale():
        # 옛 코드판 first 파일은 old<시각>_ 이름으로 비켜 둠
        print(f'celf: calib, first가 지금 코드판({CODE_VER})이 아니라서 calib → first부터 다시 계산함', flush=True)
        stamp = time.strftime('%H%M%S')
        for f in [f for f in os.listdir(OUT) if f.startswith('first_')]:
            os.replace(os.path.join(OUT, f), os.path.join(OUT, f'old{stamp}_{f}'))
        calib()
        first()
    budgets = [float(x) for x in opt('--budgets', '0,10,20,40').split(',')]
    maxr = int(opt('--maxr', MAXR))
    pool = load_pool(); byc = {r['cid']: r for r in pool}
    F = pd.concat([pd.read_csv(os.path.join(OUT, f)) for f in sorted(os.listdir(OUT)) if f.startswith('first_')])
    NS = nights_scaled()
    out = celf_core(NS, F, byc, budgets, maxr)
    pd.DataFrame(out).to_csv(os.path.join(OUT, 'celf.csv'), index=False, encoding='utf-8-sig')


def celf_core(NS, F, byc, budgets, maxr, verbose=True, crits=('gain', 'gain_per_veh')):
    out = []
    for B in budgets:
        for crit in crits:
            n_cur = {nt: NS[nt].n0.copy() for nt in NIGHTS}
            add, used = [], 0.0
            Vs = V(NS, n_cur, add)
            heap = [(-getattr(row, crit), row.cid, int(row.n), 0) for row in F.itertuples() if row.gain > 0]
            heapq.heapify(heap); step = 0
            while heap and len(add) < maxr:
                step += 1
                seq = donor_seq(NS, n_cur, add) if B == 0 else None

                def fresh(cid, nv):
                    """지금 상태에서 후보(cid, n대)의 이득 및 점수. 못 넣으면 None"""
                    if any(a[0]['cid'] == cid for a in add):
                        return None
                    if B > 0 and used + nv > B:
                        return None
                    if B > 0:
                        nc = n_cur
                    else:
                        if nv > len(seq):
                            return None
                        nc = seq[nv - 1]
                    g = Vs - V(NS, nc, add + [(byc[cid], nv)])
                    return (g if crit == 'gain' else g / nv), g, nc
                # 위 TOPK개는 지금 상태에서 다시 잼(이득이 줄어드는 성질이 깨질 수 있어서), 그 뒤는 맨 위가 이번 단계 값일 때까지 보통 CELF
                cache = {}
                top = [heapq.heappop(heap) for _ in range(min(TOPK, len(heap)))]
                for _, cid, nv, _ in top:
                    f = fresh(cid, nv)
                    if f is not None:
                        cache[(cid, nv)] = f
                        heapq.heappush(heap, (-f[0], cid, nv, step))
                best = None
                while heap:
                    negsc, cid, nv, stamp = heapq.heappop(heap)
                    if stamp == step:
                        f = cache.get((cid, nv))
                        if f is not None:
                            best = (f[0], cid, nv, f[1], f[2])
                        break
                    f = fresh(cid, nv)
                    if f is None:
                        continue
                    cache[(cid, nv)] = f
                    heapq.heappush(heap, (-f[0], cid, nv, step))
                if best is None or best[3] <= MIN_GAIN * Vs:
                    break
                sc, cid, nv, g, nc = best
                heap = [h for h in heap if h[1] != cid]; heapq.heapify(heap)
                add.append((byc[cid], nv)); n_cur = nc; used += nv; Vs -= g
                out.append({'budget': B, 'crit': crit, 'step': len(add), 'cid': cid, 'id': byc[cid]['id'], 'n': nv, 'gain': g, 'V': Vs,
                            'route_veh': json.dumps({nm: int(x) for nm, x in zip(NS['평일'].names, n_cur['평일'])})})
                if verbose:
                    print(B, crit, len(add), cid, byc[cid]['A_nm'], '→', byc[cid]['B_nm'], nv, round(g), round(Vs), flush=True)
    return out


if __name__ == '__main__':
    {'calib': calib, 'first': first, 'celf': celf}[STAGE]()
