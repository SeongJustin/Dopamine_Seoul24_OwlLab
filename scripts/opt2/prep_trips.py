"""2단계 최적화: 로거 위치 기록으로 실제 운행(차량별 한 바퀴의 출발 시각 및 정류소 통과 시각) 되짚기

되짚기 규칙: ① 있을 수 없는 앞뛰기(20정류소 넘게, 12분 안이거나 분당 1.2정류소(노선 평균 속도의 약 2배) 넘게) 앞의 관측은 버림,
 ② 출발 시각 = max(출발 순번에서 마지막으로 본 위치 시각, 첫 '움직인' 관측에서 계획 구간 시간으로 거꾸로 셈한 시각)
    차고지 및 회차지에서 위치 시각(dataTm)이 오래된 값으로 반복될 때 출발이 이르게 잡히지 않게,
 ③ 처음 잡힌 위치가 끝에서 16정류소 안(기점 1~16, 반대쪽 끝 −6~+15)이면 그 끝 출발로 보고 출발 시각을 거꾸로 셈.

입력: 01_원천데이터/실시간_N버스로그/<밤>_밤/위치_<밤>.csv (노선마다 약 8분 간격으로 부른 차량 위치)
출력: data/trips_<밤>.csv   노선, 차량, 한 바퀴 번호, 출발 순번, 출발 시각(밤 분), 끝 시각 및 관측 수
      data/pass_<밤>.parquet 차량이 정류소 순번을 지난 시각(관측 사이를 선형으로 이음, 밤 분)
밤 분: 밤 날짜 0시 = 0분, 23시 = -60분, 01시 = 60분 … (자정 넘는 계산을 쉽게)
한 바퀴: 순번 1..N 한 바퀴. 반대쪽 끝(방향이 바뀌는 곳)에서 출발한 차는 N을 지나 1로 넘어가 출발 순번 앞까지 돎.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json
import numpy as np, pandas as pd
import sim

U = opt2cfg.ROOT
OUT = opt2cfg.DATA
R = json.load(open(f"{OUT}/routes.json", encoding='utf-8'))


def night_min(ts, night):
    base = pd.Timestamp(f"{night[:4]}-{night[4:6]}-{night[6:]}") + pd.Timedelta(days=1)
    return (ts - base).dt.total_seconds() / 60.0


NTYPE = {'20261126': '평일', '20261127': '휴일전날', '20261128': '휴일전날', '20261129': '평일', '20261130': '평일'}
_NETS = {}


def plan_tt(net, rt, lo, u1, t_at):
    """순번 lo에서 u1까지(누적 위치, 1부터) 계획 구간 시간 합: 시각 t_at 근처 시간대 중앙값"""
    r = net.r[rt]; N = r['N']; hi = sim.hour_index(t_at)
    tt = 0.0
    for k in range(int(round(lo)) - 1, int(round(u1)) - 1):
        tt += r['med'][k % N, hi]
    return tt


def rebuild(night):
    ntype = NTYPE.get(night, '평일')
    if ntype not in _NETS:
        _NETS[ntype] = sim.Net(ntype)
    net = _NETS[ntype]
    p = pd.read_csv(f"{U}/01_원천데이터/실시간_N버스로그/{night}_밤/위치_{night}.csv", dtype={'vehId': str})
    p = p[p['route'].isin(R.keys())].copy()
    # dataTm(차량 위치가 찍힌 시각)이 있으면 그것을, 없으면 부른 시각
    dtm = pd.to_datetime(p['dataTm'].astype('Int64').astype(str), format='%Y%m%d%H%M%S', errors='coerce')
    p['ts'] = dtm.fillna(pd.to_datetime(p['poll_time']))
    p['m'] = night_min(p['ts'], night)
    p = p.drop_duplicates(['route', 'vehId', 'm', 'sectOrd'])
    trips, passes = [], []
    for (rt, v), h in p.sort_values('m').groupby(['route', 'vehId']):
        N = len(R[rt]['stops']); turn = R[rt]['turn']
        s = h['sectOrd'].to_numpy().astype(float); m = h['m'].to_numpy()
        # 있을 수 없는 앞으로 뛰기(20정류소 넘게, 12분 안이거나 분당 1.2정류소 넘게: 차고지 및 회차지에서 대기 중 순번 1로 찍힌 것 등) 앞의 관측은 버림
        cut = 0
        for i in range(1, len(s)):
            fwd = s[i] - s[i - 1]
            dt_ = m[i] - m[i - 1]
            # 차고지 대기 중 찍힌 위치는 위치 시각(dataTm)이 오래된 채로 남아 시간 차가 12분을 넘기도 함
            #  → 시간 차 대신 속도로도 판단(분당 1.2정류소 넘게 앞으로 뜀 = 있을 수 없음, 노선 평균 속도의 약 2배)
            if fwd > 20 and (dt_ < 12 or fwd / max(dt_, 1e-6) > 1.2):
                cut = i
        s, m = s[cut:], m[cut:]
        if len(s) < 2:
            continue
        u = s.copy(); off = 0.0
        for i in range(1, len(s)):                      # 넘어가기 펴기 → 누적 위치
            if s[i] < s[i - 1] - 20:
                off += N
            u[i] = s[i] + off
        for i in range(1, len(u)):                      # 위치가 잠깐 뒤로 튀면 앞 값 유지
            u[i] = max(u[i], u[i - 1])
        # 출발 순번: 처음 위치가 기점(1)이나 반대쪽 끝(turn+1) 근처면 그 끝, 아니면 처음 본 순번(중간에서 처음 잡힌 차)
        s0 = s[0]
        if s0 <= 16:                                    # 기점 1~16정류소 안에서 처음 잡힘 → 기점 출발
            st0 = 1
        elif (turn + 1 - 6) <= s0 <= (turn + 1 + 15):   # 반대쪽 끝 −6~+15 → 반대쪽 끝 출발
            st0 = turn + 1
        else:
            st0 = int(s0)
        # 반대쪽 끝 바로 앞(−6~−1)에서 처음 잡힌 차는 그 끝에서 떠날 차가 끝 근처에 서 있는 것으로 봄 →
        #   출발 순번은 끝(turn+1), 끝 앞에서 본 관측도 '아직 끝에 있음'으로 써서 출발 시각을 셈(통과 기록에는 넣지 않음)
        pre = float(s0) if st0 > s0 else None
        lo = float(st0) if st0 <= s0 or pre is not None else float(s0)
        k = 0
        while True:
            hi = lo + N - 1                                # 한 바퀴 = 출발 순번에서 N-1 구간
            lb = pre if (pre is not None and k == 0) else lo
            sel = (u >= lb - 0.5) & (u <= hi + 0.5)
            if sel.sum() < 2:
                break
            uu, mm = u[sel], m[sel]
            at0 = mm[uu <= lo + 0.5]
            mvk = np.nonzero(uu >= lo + 2)[0]
            t_back = None
            if len(mvk):                                 # 첫 '움직인' 관측에서 거꾸로 셈한 출발
                j = mvk[0]
                t_back = float(mm[j] - plan_tt(net, rt, lo, uu[j], mm[j]))
            if len(at0):
                t0 = float(at0.max())
                if t_back is not None:
                    t0 = max(t0, t_back)                 # 끝에서 마지막으로 본 시각보다 이르게 떠날 수 없고, 움직임과도 맞아야 함
            elif t_back is not None:
                t0 = t_back
            else:
                t0 = float(mm[0])
            done = bool(uu.max() >= hi - 3)
            trips.append((rt, v, k, int(((lo - 1) % N) + 1), round(t0, 1), round(float(mm.max()), 1), done, int(sel.sum()),
                          int(st0 in (1, turn + 1))))
            g = pd.DataFrame({'u': uu, 'm': mm}).groupby('u')['m'].max().reset_index()
            grid = np.arange(np.ceil(max(g['u'].min(), lo)), np.floor(g['u'].max()) + 1)
            if len(grid) >= 2:
                tt = np.interp(grid, g['u'].to_numpy(), g['m'].to_numpy())
                for gi, ti in zip(grid, tt):
                    passes.append((rt, v, k, int(((gi - 1) % N) + 1), float(ti)))
            if not done:
                break
            k += 1
            lo = hi + 1
    T = pd.DataFrame(trips, columns=['route', 'veh', 'cycle', 'start_seq', 't_dep', 't_last', 'complete', 'nobs', 'at_terminal'])
    P = pd.DataFrame(passes, columns=['route', 'veh', 'cycle', 'seq', 't'])
    T.to_csv(f"{OUT}/trips_{night}.csv", index=False, encoding='utf-8-sig')
    P.to_parquet(f"{OUT}/pass_{night}.parquet")
    return T, P


if __name__ == '__main__':
    for night in (sys.argv[1:] or ['20261127', '20261128', '20261129']):
        T, P = rebuild(night)
        s = T.groupby('route').agg(runs=('veh', 'size'), first=('t_dep', 'min'), last=('t_dep', 'max'), complete=('complete', 'sum'))
        print(night, len(T), 'cycles,', int(T['complete'].sum()), 'complete')
        print(s.round(0).T.to_string())
