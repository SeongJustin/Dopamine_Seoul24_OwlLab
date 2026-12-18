# -*- coding: utf-8 -*-
"""심야 DRT 배치 시뮬레이터

무엇을: 구역(행정동 묶음)에 수요응답형 승합차 V대를 01~05시에 두고, 생활이동 OD로 뽑은 승객 요청을
  '가장 빨리 닿는 차 + 합승 끼워 넣기'로 배차할 때 처리율, 기다림, 차내 시간, 가동률 및 차-km를 셈(1인당 비용은 drt_report.py).
입력: drt_prep.py 결과(02_가공데이터/심야DRT/): dem_<구역>.csv(수요 표), mat_<구역>.npz(점, 01~05시 이동 시간 및 거리), night_mult.csv(밤 배수)
      03_결과물/3단계_막차계산기/data/console.json(N노선 첫차, 막차 및 운행 수 → 배차 간격)
요청 만들기(밤마다, 공통 난수로 안끼리 비교):
  밤 배수 m을 그 유형 밤들(정상 달 20개월)에서 뽑고, 시간 칸(01, 02~03 및 04시)마다 요청 수 ~ 포아송(칸 수요 × m × 전환율 최댓값),
  시각은 칸 안에서 고르게, (출발동, 도착동)은 수요 비율대로. 출발 및 도착 점은 그 동의 차도 점 12개 중 하나(고르게).
  연계 요청의 정류소는 갈아탈 노선 정류소 중 DRT로 가장 빨리 닿는 곳(밖으로), 집에 가장 빨리 닿는 곳(안으로).
  전환율 p 안은 요청마다 뽑은 u < p ÷ 최댓값인 것만 씀 → p가 작은 안의 요청은 큰 안의 부분집합(공통 난수 대응).
  DRT 구간 길이가 400m 안이면 걸어간다고 보고 요청으로 치지 않음.
배차(요청이 오는 즉시, 미리 예약 없음):
  차마다 지금 계획(태우기, 내리기 순서)에 새 승객의 태우기 및 내리기를 끼울 수 있는 모든 자리를 보고,
  모든 승객의 '요청 뒤 기다림 ≤ 최대 대기'와 '차내 시간 ≤ 직행 + max(최소 여유, 직행 × 우회 비율)', 자리 수를 지키는 자리 중
  (늘어난 계획 끝 시각 + 새 승객 기다림)이 가장 작은 차 및 자리를 고름. 최대 대기 안에 닿는 차는 모두 봄(kcand로 줄일 수 있음).
  끼울 차가 없으면 배차 실패(포기: 택시 등으로 간다고 봄). 가는 중인 다음 정류소는 바꾸지 않음(처리율을 낮게 잡는 쪽).
  빈 차는 마지막 내린 곳에서 기다림(되돌아가기 없음). 차는 01:00에 구역 동마다 고르게 흩어져 시작.
이동 시간: 차도 그래프(표준노드링크) 최단 시간 경로, 링크 속도 = TOPIS 밤 시각대 속도(휴일전날 및 평일, 01~05시), 구간 출발 시각의 칸을 씀.
가정 기본값: 자리 8석, 최대 대기 15분, 우회 비율 0.5 및 최소 여유 5분, 승하차 30초, 전환율 5, 10, 20%.
가동률 = 운행 및 승하차 시간 ÷ (차 수 × 근무 시간), 근무 시간 = 01:00 ~ 마지막 내림(최소 4시간).
쓰기:
  python scripts/opt2/drt_sim.py grid --zones Z1,Z2 --nights 30 --workers 4  → 결과메모/2단계_최적화_운행일/drt_grid_<구역>.csv (밤마다 한 줄)
  python scripts/opt2/drt_sim.py sens --zones Z1 --nights 30 --workers 4     → drt_sens_<구역>.csv (최대 대기, 우회, 자리, 승하차, 후보 차 수 및 수요 종류)
"""
import argparse, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
from numba import njit

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
DATA = os.environ.get('DRT_DATA') or os.path.join(PROJ, '02_가공데이터', '심야DRT')
LOGS = os.environ.get('DRT_LOGS') or os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
CONSOLE = os.path.join(PROJ, '03_결과물', '3단계_막차계산기', 'data', 'console.json')
sys.path.insert(0, os.path.join(PROJ, 'scripts', 'taxi'))

SEED = 20261215
NTS = ('he', 'wd')
BANDS = (('01', 0.0, 3600.0), ('02-03', 3600.0, 10800.0), ('04', 10800.0, 14400.0))   # 01:00부터 초
P_LEVELS = (0.05, 0.10, 0.20)
PMAX = 0.20
V_LIST = (2, 4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 80, 100, 120, 150)
WALK_M = 400.0
MAXS = 48
BASE = {'cap': 8, 'wmax': 900.0, 'detour': 0.5, 'detour_min': 300.0, 'dwell': 30.0, 'kcand': 10 ** 6}   # kcand: 볼 차 수(기본 모두)


# 시뮬레이터 핵심
@njit(cache=True)
def _slot(t, ns):
    s = int(t // 3600.0)
    if s < 0:
        return 0
    if s > ns - 1:
        return ns - 1
    return s


@njit(cache=True)
def _advance(v, t, T, Dm, ns, loc, tl, nst, load, spt, styp, sreq, ptime, dtime, vkm, vkm_e, busy, dwell):
    """차 v가 t까지 끝낸 정류소를 처리"""
    while nst[v] > 0:
        s = _slot(tl[v], ns)
        pt = spt[v, 0]
        arr = tl[v] + T[s, loc[v], pt]
        if arr + dwell > t:
            break
        km = Dm[s, loc[v], pt] / 1000.0
        vkm[v] += km
        if load[v] == 0:
            vkm_e[v] += km
        busy[v] += arr - tl[v] + dwell
        r = sreq[v, 0]
        if styp[v, 0] == 1:
            ptime[r] = arr
            load[v] += 1
        else:
            dtime[r] = arr
            load[v] -= 1
        loc[v] = pt
        tl[v] = arr + dwell
        n = nst[v]
        for k in range(n - 1):
            spt[v, k] = spt[v, k + 1]
            styp[v, k] = styp[v, k + 1]
            sreq[v, k] = sreq[v, k + 1]
        nst[v] = n - 1


@njit(cache=True)
def _best_insert(v, i, t, P, D, rt, maxride, T, ns, loc, tl, nst, load, spt, styp, sreq, ptime, cap, wmax, dwell,
                 dep_o, ld_o, arr_o, pk, newt):
    """차 v에 요청 i를 끼울 가장 좋은 자리 → (비용, a, b). a = 태우기를 넣을 원래 순번, b = 내리기를 넣을 원래 순번(a ≤ b)"""
    n = nst[v]
    fixed = 1 if (n > 0 and tl[v] <= t) else 0
    st = tl[v] if n > 0 else max(tl[v], t)
    # 원래 계획의 시각 및 실은 사람
    cur = loc[v]
    ct = st
    ld = load[v]
    for k in range(n):
        s = _slot(ct, ns)
        a_ = ct + T[s, cur, spt[v, k]]
        arr_o[k] = a_
        ld += styp[v, k]
        ld_o[k] = ld
        dep_o[k] = a_ + dwell
        cur = spt[v, k]
        ct = dep_o[k]
        pk[k] = -1
        if styp[v, k] == -1:                     # 이 내리기의 태우기 순번(계획 안에 있으면)
            for j in range(k):
                if styp[v, j] == 1 and sreq[v, j] == sreq[v, k]:
                    pk[k] = j
                    break
    old_end = ct
    best = np.inf
    ba = -1
    bb = -1
    for a in range(fixed, n + 1):
        if a == 0:
            c0 = loc[v]
            t0 = st
            l0 = load[v]
        else:
            c0 = spt[v, a - 1]
            t0 = dep_o[a - 1]
            l0 = ld_o[a - 1]
        arrP = t0 + T[_slot(t0, ns), c0, P]
        if arrP - rt[i] > wmax:
            break                                 # 뒤 자리는 더 늦게 닿음(최단 경로 삼각 부등식)
        if l0 + 1 > cap:
            continue
        cur = P
        ct = arrP + dwell
        ld = l0 + 1
        ok_mid = True
        for b in range(a, n + 1):
            # 지금 상태 = 원래 a..b-1 정류소를 P 뒤에 지난 뒤. 여기에 D를 넣어 봄
            arrD = ct + T[_slot(ct, ns), cur, D]
            if arrD - arrP > maxride[i]:
                break                             # D를 더 뒤에 넣으면 더 늦음
            c2 = arrD + dwell
            cur2 = D
            l2 = ld - 1
            ok = True
            for k in range(b, n):
                pt = spt[v, k]
                ar = c2 + T[_slot(c2, ns), cur2, pt]
                r = sreq[v, k]
                if styp[v, k] == 1:
                    if ar - rt[r] > wmax:
                        ok = False
                        break
                    l2 += 1
                    if l2 > cap:
                        ok = False
                        break
                else:
                    j = pk[k]
                    if j < 0:
                        p0 = ptime[r]
                    elif j < a:
                        p0 = arr_o[j]
                    else:
                        p0 = newt[j]
                    if ar - p0 > maxride[r]:
                        ok = False
                        break
                    l2 -= 1
                newt[k] = ar
                c2 = ar + dwell
                cur2 = pt
            if ok:
                cost = (c2 - old_end) + (arrP - rt[i])
                if cost < best:
                    best = cost
                    ba = a
                    bb = b
            if b == n:
                break
            # 원래 b번 정류소를 P와 D 사이로 옮겨 다음 b를 봄
            pt = spt[v, b]
            ar = ct + T[_slot(ct, ns), cur, pt]
            r = sreq[v, b]
            if styp[v, b] == 1:
                if ar - rt[r] > wmax:
                    ok_mid = False
                ld += 1
                if ld > cap:
                    ok_mid = False
            else:
                j = pk[b]
                if j < 0:
                    p0 = ptime[r]
                elif j < a:
                    p0 = arr_o[j]
                else:
                    p0 = newt[j]
                if ar - p0 > maxride[r]:
                    ok_mid = False
                ld -= 1
            if not ok_mid:
                break                             # 이 정류소가 어기면 D를 더 뒤에 넣어도 어김
            newt[b] = ar
            ct = ar + dwell
            cur = pt
    return best, ba, bb


@njit(cache=True)
def simulate(T, Dm, rt, rp, rd, maxride, start_pts, V, cap, wmax, dwell, kcand, maxs):
    """요청(시각 순)을 받아 배차. 돌려줌: 태운 시각, 내린 시각 및 차(-1 = 실패), 차마다 km, 빈 차 km 및 운행+승하차 시간(초)"""
    ns = T.shape[0]
    R = rt.shape[0]
    loc = np.empty(V, np.int64)
    for v in range(V):
        loc[v] = start_pts[v % start_pts.shape[0]]
    tl = np.zeros(V)
    nst = np.zeros(V, np.int64)
    load = np.zeros(V, np.int64)
    spt = np.zeros((V, maxs), np.int64)
    styp = np.zeros((V, maxs), np.int64)
    sreq = np.zeros((V, maxs), np.int64)
    ptime = np.full(R, -1.0)
    dtime = np.full(R, -1.0)
    veh = np.full(R, -1, np.int64)
    vkm = np.zeros(V)
    vkm_e = np.zeros(V)
    busy = np.zeros(V)
    ea = np.empty(V)
    dep_o = np.zeros(maxs)
    ld_o = np.zeros(maxs, np.int64)
    arr_o = np.zeros(maxs)
    pk = np.zeros(maxs, np.int64)
    newt = np.zeros(maxs)
    nsp = np.zeros(maxs, np.int64)
    nsy = np.zeros(maxs, np.int64)
    nsr = np.zeros(maxs, np.int64)
    for i in range(R):
        t = rt[i]
        P = rp[i]
        D = rd[i]
        for v in range(V):
            _advance(v, t, T, Dm, ns, loc, tl, nst, load, spt, styp, sreq, ptime, dtime, vkm, vkm_e, busy, dwell)
        for v in range(V):
            n = nst[v]
            if n + 2 > maxs:
                ea[v] = np.inf
                continue
            if n > 0 and tl[v] <= t:
                s = _slot(tl[v], ns)
                a0 = tl[v] + T[s, loc[v], spt[v, 0]] + dwell
                e = a0 + T[_slot(a0, ns), spt[v, 0], P]
            else:
                st = tl[v] if n > 0 else max(tl[v], t)
                e = st + T[_slot(st, ns), loc[v], P]
            ea[v] = e if e - t <= wmax else np.inf
        order = np.argsort(ea)
        best = np.inf
        bv = -1
        ba = -1
        bb = -1
        for kk in range(min(kcand, V)):
            v = order[kk]
            if not np.isfinite(ea[v]):
                break
            c, a, b = _best_insert(v, i, t, P, D, rt, maxride, T, ns, loc, tl, nst, load, spt, styp, sreq, ptime, cap, wmax, dwell,
                                   dep_o, ld_o, arr_o, pk, newt)
            if c < best:
                best = c
                bv = v
                ba = a
                bb = b
        if bv < 0:
            continue
        v = bv
        n = nst[v]
        m = 0
        for k in range(n + 1):
            if k == ba:
                nsp[m] = P
                nsy[m] = 1
                nsr[m] = i
                m += 1
            if k == bb:
                nsp[m] = D
                nsy[m] = -1
                nsr[m] = i
                m += 1
            if k < n:
                nsp[m] = spt[v, k]
                nsy[m] = styp[v, k]
                nsr[m] = sreq[v, k]
                m += 1
        for k in range(m):
            spt[v, k] = nsp[k]
            styp[v, k] = nsy[k]
            sreq[v, k] = nsr[k]
        if n == 0:
            tl[v] = max(tl[v], t)
        nst[v] = m
        veh[i] = v
    for v in range(V):
        _advance(v, np.inf, T, Dm, ns, loc, tl, nst, load, spt, styp, sreq, ptime, dtime, vkm, vkm_e, busy, dwell)
    return ptime, dtime, veh, vkm, vkm_e, busy


# 자료 및 요청
def hm(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def headways():
    """노선 및 밤 유형 → 평균 배차 간격(초) = (막차 − 첫차) ÷ (운행 수 − 1) (console.json routes, 가정: 고르게 다님)"""
    out = {}
    for r in json.load(open(CONSOLE, encoding='utf-8'))['routes']:
        span = hm(r['last']) - hm(r['first'])
        for nt in NTS:
            n = r.get(f'n_{nt}') or 0
            out[(r['id'], nt)] = span * 60.0 / (n - 1) if n > 1 else np.nan
    return out


def load_zone(zid):
    M = np.load(os.path.join(DATA, f'mat_{zid}.npz'))
    dem = pd.read_csv(os.path.join(DATA, f'dem_{zid}.csv'), dtype={'o': str, 'd': str, 'routes': str, 'hour': str}, keep_default_na=False)
    dem = dem[dem.kind.isin([0, 1, 2])]
    cells = {nt: g.groupby(['kind', 'o', 'd', 'hour', 'routes'], as_index=False).per_night.sum().rename(columns={'per_night': 'lam'})
             for nt, g in dem.groupby('nt')}
    kind, dong = M['kind'], M['dong']
    dongs = list(dict.fromkeys(dong[kind == 0]))
    pts_of = {c: np.nonzero((kind == 0) & (dong == c))[0] for c in dongs}
    hubs = np.nonzero(kind == 1)[0]
    hr = [set(M['hub_routes'][h].split()) for h in hubs]
    starts = np.array([pts_of[c][j] for j in range(max(len(x) for x in pts_of.values())) for c in dongs if j < len(pts_of[c])], dtype=np.int64)
    zones = {z['id']: z for z in json.load(open(os.path.join(DATA, 'zones.json'), encoding='utf-8'))}
    return {'id': zid, 'name': zones[zid]['name'], 'zi': list(zones).index(zid), 'T': M['T'].astype(np.float64), 'D': M['D'].astype(np.float64),
            'cells': cells, 'pts_of': pts_of, 'hubs': hubs, 'hub_routes': hr, 'starts': starts, 'dongs': dongs}


def night_mults(nt, n):
    S = pd.read_csv(os.path.join(DATA, 'night_mult.csv'))
    m = S[S.nt == nt].mult.values
    rng = np.random.default_rng([SEED, NTS.index(nt), 7])
    return rng.choice(m, size=n, replace=True)


def gen_night(Z, nt, ni, mult, hw, fare_fn):
    """밤 하나의 요청(전환율 최댓값 PMAX 기준). 난수는 (구역, 밤 유형, 밤 번호)로만 정해짐"""
    rng = np.random.default_rng([SEED, Z['zi'], NTS.index(nt), ni])
    C = Z['cells'][nt]
    ts, ks, os_, ds, rs = [], [], [], [], []
    for name, a, b in BANDS:
        cb = C[C.hour == name]
        lam = cb.lam.values
        L = lam.sum()
        n = rng.poisson(L * mult * PMAX) if L > 0 else 0
        if n == 0:
            continue
        idx = rng.choice(len(cb), size=n, p=lam / L)
        ts.append(rng.uniform(a, b, n))
        ks.append(cb.kind.values[idx]); os_.append(cb.o.values[idx]); ds.append(cb.d.values[idx]); rs.append(cb.routes.values[idx])
    t = np.concatenate(ts); k = np.concatenate(ks); o = np.concatenate(os_); d = np.concatenate(ds); rts = np.concatenate(rs)
    srt = np.argsort(t, kind='stable')
    t, k, o, d, rts = t[srt], k[srt], o[srt], d[srt], rts[srt]
    n = len(t)
    a = NTS.index(nt)
    T, Dm = Z['T'][a], Z['D'][a]
    slot = np.clip((t // 3600).astype(int), 0, T.shape[0] - 1)
    uo, ud, u = rng.random(n), rng.random(n), rng.random(n)
    P = np.full(n, -1, np.int64)
    D = np.full(n, -1, np.int64)
    bw = np.full(n, np.nan)
    route = np.array([''] * n, dtype=object)
    hubs, hr = Z['hubs'], Z['hub_routes']
    for i in range(n):
        if k[i] in (0, 1):
            ps = Z['pts_of'][o[i]]
            P[i] = ps[int(uo[i] * len(ps))]
        if k[i] in (0, 2):
            ps = Z['pts_of'][d[i]]
            D[i] = ps[int(ud[i] * len(ps))]
        if k[i] in (1, 2):
            want = set(rts[i].split())
            cand = np.array([h for h, s in zip(hubs, hr) if s & want])
            tt = T[slot[i], P[i], cand] if k[i] == 1 else T[slot[i], cand, D[i]]
            h = cand[int(np.argmin(tt))]
            if k[i] == 1:
                D[i] = h
            else:
                P[i] = h
            hs = sorted((hw.get((r, nt), np.nan), r) for r in (want & hr[list(hubs).index(h)]))
            bw[i] = hs[0][0] / 2.0
            route[i] = hs[0][1]
    direct = T[slot, P, D]
    dist = Dm[slot, P, D]
    fare = np.array([fare_fn(3600.0 + t[i], [(dist[i], direct[i])])['fare'] for i in range(n)], dtype=float)
    return {'t': t, 'kind': k, 'o': o, 'd': d, 'P': P, 'D': D, 'u': u, 'direct': direct, 'dist': dist, 'bus_wait': bw,
            'route': route, 'fare': fare, 'walk': dist < WALK_M, 'mult': mult}


def run_one(Z, nt, req, p, V, prm, kinds=(0, 1, 2)):
    sel = (req['u'] < p / PMAX - 1e-12) & ~req['walk'] & np.isin(req['kind'], kinds)
    a = NTS.index(nt)
    rt, rp, rd, direct = req['t'][sel], req['P'][sel], req['D'][sel], req['direct'][sel]
    maxride = direct + np.maximum(prm['detour_min'], prm['detour'] * direct)
    pt, dt, veh, vkm, vkm_e, busy = simulate(Z['T'][a], Z['D'][a], rt, rp, rd, maxride, Z['starts'], int(V), int(prm['cap']),
                                             float(prm['wmax']), float(prm['dwell']), int(prm['kcand']), MAXS)
    srv = veh >= 0
    kd = req['kind'][sel]
    wait = (pt - rt)[srv]
    ride = (dt - pt)[srv]
    row = {'req': int(sel.sum()), 'served': int(srv.sum()), 'walk': int(((req['u'] < p / PMAX - 1e-12) & req['walk']).sum())}
    for x in (0, 1, 2):
        row[f'req_k{x}'] = int((kd == x).sum())
        row[f'srv_k{x}'] = int((srv & (kd == x)).sum())
    row.update({
        'wait_mean': float(wait.mean()) / 60 if len(wait) else np.nan,
        'wait_p90': float(np.percentile(wait, 90)) / 60 if len(wait) else np.nan,
        'wait_max': float(wait.max()) / 60 if len(wait) else np.nan,
        'ride_mean': float(ride.mean()) / 60 if len(ride) else np.nan,
        'ride_p90': float(np.percentile(ride, 90)) / 60 if len(ride) else np.nan,
        'direct_mean': float(direct[srv].mean()) / 60 if srv.any() else np.nan,
        'detour_mean': float((ride / np.maximum(direct[srv], 1)).mean()) if len(ride) else np.nan,
        'vkm': float(vkm.sum()), 'vkm_empty': float(vkm_e.sum()), 'busy_h': float(busy.sum()) / 3600,
        'span_h': max(4.0, float(dt[srv].max()) / 3600) if srv.any() else 4.0,
        'pax_km': float(req['dist'][sel][srv].sum()) / 1000,
        'taxi_sum': float(req['fare'][sel][srv].sum()),
        'bus_wait_mean': float(np.nanmean(req['bus_wait'][sel][srv & (kd > 0)])) / 60 if (srv & (kd > 0)).any() else np.nan,
        'last_drop_h': float(dt[srv].max()) / 3600 + 1 if srv.any() else np.nan,
    })
    row['util'] = row['busy_h'] / (V * row['span_h'])
    return row


# 격자
def _task(args):
    zid, nt, p, nights, prm, vlist, kinds, tag = args
    import taxi_fare
    Z = load_zone(zid)
    hw = headways()
    mults = night_mults(nt, nights)
    reqs = [gen_night(Z, nt, ni, mults[ni], hw, taxi_fare.fare) for ni in range(nights)]
    rows, prev_full = [], False
    for V in vlist:
        rr = []
        for ni, req in enumerate(reqs):
            r = run_one(Z, nt, req, p, V, prm, kinds)
            r.update({'zone': zid, 'nt': nt, 'p': p, 'V': V, 'night': ni, 'mult': round(float(req['mult']), 4), 'variant': tag})
            rr.append(r)
        rows += rr
        rate = sum(r['served'] for r in rr) / max(1, sum(r['req'] for r in rr))
        full = rate >= 0.995
        if full and prev_full:
            break                                  # 두 번 이어 99.5% 넘으면 차를 더 늘려 보지 않음
        prev_full = full
    return rows


COLS = ['variant', 'zone', 'nt', 'p', 'V', 'night', 'mult', 'req', 'served', 'walk', 'req_k0', 'srv_k0', 'req_k1', 'srv_k1', 'req_k2', 'srv_k2',
        'wait_mean', 'wait_p90', 'wait_max', 'ride_mean', 'ride_p90', 'direct_mean', 'detour_mean', 'vkm', 'vkm_empty', 'busy_h', 'span_h', 'util',
        'pax_km', 'taxi_sum', 'bus_wait_mean', 'last_drop_h']


def warm():
    """병렬 전에 한 번 컴파일(캐시)"""
    T = np.zeros((1, 2, 2))
    T[0, 0, 1] = T[0, 1, 0] = 60.0
    simulate(T, T, np.array([0.0]), np.array([0]), np.array([1]), np.array([600.0]), np.array([0]), 1, 2, 900.0, 0.0, 1, 8)


def run_tasks(tasks, workers):
    warm()
    rows = []
    t0 = time.time()
    if workers <= 1:
        for a in tasks:
            rows += _task(a)
            print(f'  {a[0]} {a[1]} p={a[2]} {a[7]} 끝 ({time.time() - t0:.0f}초)', flush=True)
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            for a, rr in zip(tasks, ex.map(_task, tasks)):
                rows += rr
                print(f'  {a[0]} {a[1]} p={a[2]} {a[7]} 끝 ({time.time() - t0:.0f}초)', flush=True)
    return pd.DataFrame(rows)[COLS]


SENS = [  # (이름, 바꿀 값, 수요 종류)
    ('base', {}, (0, 1, 2)),
    ('wmax10', {'wmax': 600.0}, (0, 1, 2)),
    ('wmax20', {'wmax': 1200.0}, (0, 1, 2)),
    ('detour03', {'detour': 0.3}, (0, 1, 2)),
    ('detour10', {'detour': 1.0}, (0, 1, 2)),
    ('cap4', {'cap': 4}, (0, 1, 2)),
    ('cap12', {'cap': 12}, (0, 1, 2)),
    ('dwell60', {'dwell': 60.0}, (0, 1, 2)),
    ('kcand12', {'kcand': 12}, (0, 1, 2)),
    ('inonly', {}, (0,)),
    ('feederonly', {}, (1, 2)),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['grid', 'sens'])
    ap.add_argument('--zones', default='Z1')
    ap.add_argument('--nts', default='he,wd')
    ap.add_argument('--nights', type=int, default=30)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--p', default=None, help='전환율 목록(기본 0.05,0.1,0.2, sens는 0.1)')
    ap.add_argument('--variants', default=None)
    a = ap.parse_args()
    os.makedirs(LOGS, exist_ok=True)
    zones, nts = a.zones.split(','), a.nts.split(',')
    if a.mode == 'grid':
        ps = [float(x) for x in a.p.split(',')] if a.p else list(P_LEVELS)
        for zid in zones:
            tasks = [(zid, nt, p, a.nights, BASE, V_LIST, (0, 1, 2), 'base') for nt in nts for p in ps]
            df = run_tasks(tasks, a.workers)
            f = os.path.join(LOGS, f'drt_grid_{zid}.csv')
            df.to_csv(f, index=False, encoding='utf-8-sig')
            print(f'{zid} → {f} ({len(df)}줄)', flush=True)
    else:
        ps = [float(x) for x in a.p.split(',')] if a.p else [0.10]
        want = a.variants.split(',') if a.variants else [s[0] for s in SENS]
        for zid in zones:
            tasks = []
            for name, ch, kinds in SENS:
                if name not in want:
                    continue
                prm = dict(BASE, **ch)
                tasks += [(zid, nt, p, a.nights, prm, V_LIST, kinds, name) for nt in nts for p in ps]
            df = run_tasks(tasks, a.workers)
            f = os.path.join(LOGS, f'drt_sens_{zid}.csv')
            df.to_csv(f, index=False, encoding='utf-8-sig')
            print(f'{zid} → {f} ({len(df)}줄)', flush=True)


if __name__ == '__main__':
    main()
