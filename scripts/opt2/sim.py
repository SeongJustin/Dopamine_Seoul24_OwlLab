"""2단계 최적화: 심야버스 평가기(시뮬레이터)

한 밤을 분 단위로 모사함. 노선끼리 갈아타기는 없음(갈아타기 및 연결 기다리기는 sim_v1.py).
- 버스: 한 바퀴(출발 정류소 → 루프를 돌아 출발 정류소로 돌아옴). 구간 시간 = 노선, 구간 및 시간대 중앙값 × 차량 계수 × 구간 흔들림
  (로그정규, 85% 값으로 폭을 맞춤). TOPIS 구간 시간에 보통 정차가 이미 들어 있어(로거 한 바퀴 시간과 중앙값 비 1.02),
  정차는 승차 1명당 0.03분만 더함. 정원 넘으면 못 태움.
- 제어(선택): 간격 지키기: 통제 정류소에서 앞 차 출발 뒤 α × 계획 간격이 안 됐으면 기다림(최대 hold_max분).
- 승객: 정류소 및 시간대 승차율(TOPIS)로 포아송 도착. 그 정류소의 계획 운행 창(첫 통과 lead분 전(기본 30분) ~ 마지막 통과 3분 전) 안으로 넣음.
  내릴 곳은 OD 행 비율. 도착 방식: 무작위(밖에서 기다림) 또는 앱 사용자 비율만큼 '다음 차 2~4분 전'에 나옴.
- 지표: 대기 평균, 표준편차 및 20분/30분 넘음 비율, 만차로 못 탄 사람(한 번 이상 지나친 사람), 막차 뒤 도착, 최대 재차, 차량 시간.
시각 단위: 밤 분(0시 = 0, 23:30 = -30, 01:00 = 60).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, heapq, math, zlib
import numpy as np, pandas as pd


def _bus_sd(sigma_v, noise_k):
    """버스 한 대의 바퀴 전체 배율(vf) 흔들림 크기. 평가기 검증(e4_validate.py)에서 실측 12밤의 바퀴 시간 흔들림이 k 0.25 평가기의 약 2배로 나와
    OPT2_BUS_SD(예 0.028)를 주면 k와 따로 그 값을 씀(민감도 변형). 없으면 sigma_v × noise_k(기본): 어느 쪽이든 난수 흐름은 같음"""
    v = os.environ.get('OPT2_BUS_SD')
    return float(v) if v else sigma_v * noise_k

D = opt2cfg.DATA
R = json.load(open(f"{D}/routes.json", encoding='utf-8'))
HOURS = [23, 0, 1, 2, 3, 4, 5]
SEG = pd.read_parquet(f"{D}/seg_time{os.environ.get('OPT2_SEGSFX', '')}.parquet")   # OPT2_SEGSFX=_<이름>이면 딥러닝(B) 구간 시간으로 평가(기본은 그대로)
DAYTYPE = {'평일': ['평일밤(일~목)'], '휴일전날': ['금요일밤', '토요일밤']}


def hour_index(t):
    h = int(math.floor(t / 60.0))          # -1 = 23시, 0 = 0시 …
    return min(max(h + 1, 0), len(HOURS) - 1)


class Net:
    """노선별 정적 자료(구간 시간, OD 및 승차율).
    speed=True: 구간 시간 중앙값에 노선별 보정 배율(로거 완주 한 바퀴 실측 ÷ 계획, data/speed_factor.json)을 곱함.
    od='card'(선택): 내릴 곳 분포를 카드 OD(od_card_<밤유형>.npz)로 바꿈: 기본은 추정 OD(IPF)."""
    def __init__(self, ntype, speed=False, od=None):
        self.ntype = ntype
        self.speed = speed
        od_card, card_n = None, 0
        if od is not None and str(od).startswith('card'):      # 'card' = 11월 1~23일, 'card_aug_oct' = 8~10월
            sfx = str(od)[4:]
            od_card = np.load(f"{D}/od_card{sfx}_{ntype}.npz")
            card_n = json.load(open(f"{D}/od_card{sfx}_meta.json", encoding='utf-8'))['counts'][ntype]
        od = np.load(f"{D}/od{os.environ.get('OPT2_ODSFX', '')}_{ntype}.npz")   # OPT2_ODSFX=_nov 이면 11월 수요(prep_nov.py)로 평가
        self.r = {}
        seg = SEG[SEG['daytype'].isin(DAYTYPE[ntype])]
        seg = seg.groupby(['route', 'seq_from', 'hour'])[['med_s', 'p85_s']].mean().reset_index()
        for rt, info in R.items():
            N, T = len(info['stops']), info['turn']
            med = np.full((N, len(HOURS)), np.nan); p85 = np.full((N, len(HOURS)), np.nan)
            g = seg[seg['route'] == rt]
            for _, x in g.iterrows():
                k = int(x['seq_from']) - 1
                if 0 <= k < N and int(x['hour']) in HOURS:
                    hi = HOURS.index(int(x['hour']))
                    med[k, hi] = x['med_s'] / 60.0; p85[k, hi] = x['p85_s'] / 60.0
            # 빈 칸: 같은 구간 다른 시간대 평균 → 노선 전체 중앙값
            for k in range(N):
                row = med[k]
                if np.isnan(row).all():
                    med[k] = np.nanmedian(med); p85[k] = np.nanmedian(p85)
                else:
                    med[k] = np.where(np.isnan(row), np.nanmean(row), row)
                    p85[k] = np.where(np.isnan(p85[k]), np.nanmean(p85[k]), p85[k])
            sig = np.clip(np.log(np.maximum(p85, med * 1.01) / med) / 1.0364, 0.03, 0.8)
            if speed:
                fac = json.load(open(f"{D}/speed_factor.json", encoding='utf-8'))[ntype].get(rt, 1.0)
                med = med * fac
            OD = od[f"{rt}__OD"]; lam = od[f"{rt}__lam"]
            rowsum = OD.sum(1)
            P = np.where(rowsum[:, None] > 0, OD / np.where(rowsum > 0, rowsum, 1)[:, None], 0.0)
            if od_card is not None:                      # 카드 OD 줄(01~03시, 기간 전체 통행 수)을 추정 OD 줄 쪽으로 α명만큼 당겨 섞음
                C = od_card[rt] * card_n
                cs = C.sum(1)
                alpha = 3.0
                mix = (C + alpha * P) / np.where((cs + alpha) > 0, cs + alpha, 1)[:, None]
                P = np.where((cs + alpha * (rowsum > 0))[:, None] > 0, mix, 0.0)
                P = np.where(P.sum(1)[:, None] > 0, P / np.where(P.sum(1) > 0, P.sum(1), 1)[:, None], 0.0)
            self.r[rt] = {'name': rt, 'N': N, 'T': T, 'med': med, 'sig': sig, 'P': P, 'lam': lam}


def plan_passes(net, rt, runs, speed=1.0):
    """중앙값 구간 시간으로 낸 계획 통과 시각: runs = [(start_idx, dep_min)] → list of arrays(stop별 시각, 출발 순서대로 정류소 index)"""
    r = net.r[rt]; N = r['N']
    out = []
    for s0, t0 in runs:
        t = t0; seq = []; times = []
        k = s0
        for step in range(N + 1):
            seq.append(k % N); times.append(t)
            if step == N:
                break
            t += r['med'][k % N, hour_index(t)] * speed
            k += 1
        out.append((np.array(seq), np.array(times)))
    return out


def simulate(net, scen, seed=0, cap=50, crush=70, app_share=0.0, sigma_v=0.06, dwell=(0.0, 0.03, 0.0),
             control=None, demand_scale=1.0, routes=None, record_pass=False, noise_k=1.0, route_rng=False, dep_sd=0.0,
             app_live=None, app_eta_sd=1.5, win_scen=None, dep_sd_by_route=None, lead=30.0):
    """scen: {route: [(start_idx, dep_min), ...]}. control: {'every': k, 'alpha': 0.8, 'hold_max': 3, 'H': 계획 간격}.
    cap = 편한 정원(혼잡 지표 기준), crush = 꽉 찬 정원(이보다 많으면 승차 실패).
    win_scen: 승객 도착 창(정류소 첫 및 마지막 계획 통과)을 이 안(보통 현행)의 것으로 고정: 시간표를 바꿔도
      승객은 지금 시각대로 나옴. 마지막 통과를 당긴 안에서는 그 뒤에 온 승객이 못 탄 승객이 됨. 기본(None)은 창이 그 안의 시간표를 따라감.
    app_live(기본 끔): 앱 승객이 '계획' 대신 '실제' 도착(실시간 도착 정보)을 보고 나오게 함.
      같은 seed 및 같은 시간표로 앱 없이 먼저 돌린 통과 표(record_pass=True의 세 번째 값)를 넣음. 정차 0이고 제어가 없으면
      버스 움직임이 승객과 무관해 두 번 돌려도 버스는 똑같음. 도착 예측 오차는 정규(app_eta_sd분).
    돌려줌: 승객 표, 버스 표, (record_pass면) 통과 표"""
    rng0 = np.random.default_rng(seed)
    pax_rows, bus_rows, pass_rows = [], [], []
    # route_rng: 노선마다 승객용 및 버스용 난수를 seed와 노선 이름으로 따로 정함 → 다른 노선 운행 수 및 순서와 무관한 같은 승객
    # dep_sd: 차고지 출발 흔들림(분, 정규): 모든 안에 똑같이 줌(dep_sd_by_route가 있으면 노선별)
    for rt in (routes or (sorted(scen.keys()) if route_rng else scen.keys())):
        runs = sorted(scen[rt], key=lambda x: x[1])
        if not runs:
            continue
        if route_rng:
            hh_ = zlib.crc32(rt.encode())
            rng = np.random.default_rng([seed, hh_, 1]); brng = np.random.default_rng([seed, hh_, 2])
        else:
            rng = brng = rng0
        r = net.r[rt]; N = r['N']
        plan = plan_passes(net, rt, runs)
        # 정류소별 계획 통과 시각(창 및 앱 승객용)
        stop_plan = [[] for _ in range(N)]
        for seq, times in plan:
            for i, t in zip(seq[:-1], times[:-1]):          # 마지막 도착(종점)은 태우지 않음
                stop_plan[i].append(t)
        for i in range(N):
            stop_plan[i].sort()
        win = stop_plan                                     # 승객 도착 창의 근거(win_scen이면 그 안의 통과)
        if win_scen is not None and win_scen.get(rt):
            win = [[] for _ in range(N)]
            for seq, times in plan_passes(net, rt, sorted(win_scen[rt], key=lambda x: x[1])):
                for i, t in zip(seq[:-1], times[:-1]):
                    win[i].append(t)
            for i in range(N):
                win[i].sort()
        live_plan = None
        if app_live is not None and app_share > 0:
            lv = app_live[app_live['route'] == rt]
            live_plan = [np.sort(lv.loc[lv['stop'] == i, 't'].to_numpy()) for i in range(N)]
        # 승객 만들기
        q = [[] for _ in range(N)]        # 정류소별 [도착, 내릴 곳, 승객번호]
        pid = 0
        for i in range(N):
            if not win[i] or r['P'][i].sum() == 0:
                continue
            first, last = win[i][0], win[i][-1]
            for hi, h in enumerate(HOURS):
                lam = r['lam'][i, hi] * demand_scale
                if lam <= 0:
                    continue
                n = rng.poisson(lam)
                if n == 0:
                    continue
                h0 = (h - 24 if h >= 12 else h) * 60.0
                lo, hi_t = max(h0, first - lead), min(h0 + 60.0, last - 3.0)     # 첫 통과 lead분 전(기본 30분, 민감도 10분) ~ 마지막 통과 3분 전
                if hi_t <= lo:                                 # 그 시간에 운행 창이 없음 → 가까운 창 끝 쪽으로
                    arr = (last - 3.0 - rng.uniform(0, 10, n)) if h0 >= last - 3.0 else (first - rng.uniform(0, 10, n))
                else:
                    arr = rng.uniform(lo, hi_t, n)
                if app_share > 0:                              # 앱 사용자: 다음 계획 차(app_live면 실제 차) 2~4분 전
                    app = rng.random(n) < app_share
                    sp = np.array(stop_plan[i]) if live_plan is None else live_plan[i]
                    for k in np.nonzero(app)[0]:
                        j = np.searchsorted(sp, arr[k])
                        if j < len(sp):
                            if live_plan is None:
                                arr[k] = max(sp[j] - rng.uniform(2, 4), arr[k] - 60)
                            else:
                                arr[k] = max(sp[j] - rng.uniform(2, 4) + rng.normal(0, app_eta_sd), arr[k] - 60)
                dest = rng.choice(N, size=n, p=r['P'][i])
                for a, d in zip(arr, dest):
                    q[i].append((float(a), int(d), pid)); pid += 1
        for i in range(N):
            q[i].sort()
        npax = pid
        board_t = np.full(npax, np.nan); passed = np.zeros(npax, np.int32)
        arr_t = np.zeros(npax); stop_of = np.zeros(npax, np.int32); dest_of = np.zeros(npax, np.int32)
        for i in range(N):
            for a, d, p_ in q[i]:
                arr_t[p_] = a; stop_of[p_] = i; dest_of[p_] = d
        ptr = [0] * N                                   # 정류소 줄에서 아직 안 탄 맨 앞
        # 버스 사건(시각, 버스, 단계)
        nb = len(runs)
        vf = np.exp(brng.normal(0, _bus_sd(sigma_v, noise_k), nb)) if noise_k > 0 else np.ones(nb)
        Zseg = None
        if route_rng:                                       # 늘 표준정규를 뽑고 크기만 곱함 → 출발 흔들림 크기가 안마다 달라도(현행은 남은 흔들림만) 같은 난수 흐름
            dsd = dep_sd_by_route.get(rt, dep_sd) if dep_sd_by_route is not None else dep_sd   # 시간표가 현행과 같은 노선은 현행의 남은 흔들림
            ddep = brng.standard_normal(nb) * dsd
            Zseg = brng.standard_normal((nb, N + 1))        # 버스 및 구간별 구간 흔들림을 미리 뽑음(사건 순서가 바뀌어도 같은 버스는 같은 흔들림)
        else:
            ddep = brng.normal(0, dep_sd, nb) if dep_sd > 0 else np.zeros(nb)
        onboard = [dict() for _ in range(nb)]           # 내릴 곳 → 인원 목록
        load = np.zeros(nb, np.int32); maxload = np.zeros(nb, np.int32)
        last_dep = {}                                   # 정류소 → 앞 차 출발 시각(간격 지키기용)
        heap = []
        for b, (s0, t0) in enumerate(runs):
            heapq.heappush(heap, (t0 + ddep[b], b, 0))
        t_end = np.zeros(nb)
        crowd_min = np.zeros(nb)                          # 편한 정원 넘은 승객 × 분
        passes = []
        while heap:
            t, b, step = heapq.heappop(heap)
            i = (runs[b][0] + step) % N
            # 내림
            alight = onboard[b].pop(i, [])
            na = len(alight)
            load[b] -= na
            nbd = 0
            if step < N:                                 # 마지막 도착은 태우지 않음
                qi = q[i]; p0 = ptr[i]
                room = crush - load[b]
                k = p0
                while k < len(qi) and qi[k][0] <= t:
                    a, d, p_ = qi[k]
                    if room > 0:
                        board_t[p_] = t; onboard[b].setdefault(d, []).append(p_); load[b] += 1; room -= 1; nbd += 1
                        k += 1
                    else:
                        # 만차: 남은 사람 모두 '지나친 차' 1회
                        for kk in range(k, len(qi)):
                            if qi[kk][0] <= t:
                                passed[qi[kk][2]] += 1
                            else:
                                break
                        break
                # 탄 사람은 앞에서부터 빠짐(FIFO): 만차로 남은 사람은 그대로 맨 앞
                ptr[i] = k
                maxload[b] = max(maxload[b], load[b])
            dw = (dwell[0] + dwell[1] * nbd + dwell[2] * na) if (nbd + na) > 0 else 0.0
            tdep = t + dw
            if control and step < N and step > 0 and step % control['every'] == 0 and i in last_dep:
                H = control.get('H_by_route', {}).get(rt, control.get('H', 20.0))   # 노선별 계획 간격(평가기 검증 e4_validate에서 운전원 간격 맞춤을 모사할 때)
                need = last_dep[i] + control['alpha'] * H
                if tdep < need:
                    tdep = min(need, tdep + control['hold_max'])
            if record_pass and step < N:
                passes.append((b, i, tdep))
            if step < N:
                last_dep[i] = tdep
                k_seg = i
                # noise_k: 구간 흔들림 크기 배율(평가기 맞춤용, 1이면 자료의 구간 흔들림(버스 몫을 뺀 것) 그대로)
                sd_seg = noise_k * max(r['sig'][k_seg, hour_index(tdep)] ** 2 - sigma_v ** 2, 0.0004) ** 0.5
                if Zseg is not None:
                    tt = r['med'][k_seg, hour_index(tdep)] * vf[b] * (math.exp(sd_seg * Zseg[b, step]) if sd_seg > 0 else 1.0)
                else:
                    tt = r['med'][k_seg, hour_index(tdep)] * vf[b] * (math.exp(brng.normal(0, sd_seg)) if sd_seg > 0 else 1.0)
                crowd_min[b] += max(int(load[b]) - cap, 0) * tt
                heapq.heappush(heap, (tdep + tt, b, step + 1))
            else:
                t_end[b] = tdep
        # 승객 결과
        w = board_t - arr_t
        stranded = np.isnan(board_t)
        pax_rows.append(pd.DataFrame({'route': rt, 'stop': stop_of, 'arr': arr_t, 'wait': w, 'passed': passed,
                                      'stranded': stranded}))
        bus_rows.append(pd.DataFrame({'route': rt, 'bus': range(nb), 'start': [s for s, _ in runs], 'dep': [t0 for _, t0 in runs],
                                      'end': t_end, 'maxload': maxload, 'crowd_pax_min': crowd_min}))
        if record_pass:
            pass_rows.append(pd.DataFrame(passes, columns=['bus', 'stop', 't']).assign(route=rt))
    P = pd.concat(pax_rows, ignore_index=True) if pax_rows else pd.DataFrame()
    B = pd.concat(bus_rows, ignore_index=True) if bus_rows else pd.DataFrame()
    if record_pass:
        return P, B, pd.concat(pass_rows, ignore_index=True)
    return P, B


def kpi(P, B, cap=50):
    """승객 및 버스 표 → 지표. 막차 뒤 도착(stranded)은 대기에서 빼고 따로 셈."""
    ok = ~P['stranded']
    w = P.loc[ok, 'wait']
    return {
        'pax': int(len(P)), 'mean_wait': round(float(w.mean()), 2), 'sd_wait': round(float(w.std()), 2),
        'p_wait_gt20': round(float((w > 20).mean()), 4), 'p_wait_gt30': round(float((w > 30).mean()), 4),
        'p95_wait': round(float(w.quantile(0.95)), 1),
        'passed_by_full': int((P['passed'] > 0).sum()), 'stranded': int(P['stranded'].sum()),
        'bus_hours': round(float(((B['end'] - B['dep']) / 60).sum()), 1), 'runs': int(len(B)),
        'buses_over_cap': int((B['maxload'] > cap).sum()), 'crowd_pax_hours': round(float(B['crowd_pax_min'].sum() / 60), 1),
    }


def headway_cv(PS, min_buses=4):
    """통과 표 → 노선별 정류소 간격 CV의 정류소 중앙값(첫 간격과 끝 간격 포함)."""
    out = {}
    for rt, g in PS.groupby('route'):
        cvs = []
        for i, h in g.groupby('stop'):
            t = np.sort(h['t'].to_numpy())
            if len(t) >= min_buses:
                d = np.diff(t)
                if d.mean() > 0:
                    cvs.append(d.std() / d.mean())
        out[rt] = round(float(np.median(cvs)), 3) if cvs else None
    return out
