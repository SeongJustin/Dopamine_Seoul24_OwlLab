# -*- coding: utf-8 -*-
"""로거 위치 기록으로 N버스가 정류소(순번)를 처음 지나간 시각을 잰다

왜: 정류소 첫차 예정 시각(API firstTm)이 두 회사가 함께 운행하는(공동배차) 노선에서 다른 쪽 기점에서 출발하는 차를
    빠뜨린다. 예: N15는 남태령 쪽에서도 자정 무렵 북쪽으로 출발하는데 API는 남태령역 북행 첫차를 02:26으로 준다.
    N13도 복정역환승센터에서 23시대에 출발하는데 API 첫차는 01:2x다.
입력: 01_원천데이터/실시간_N버스로그/<날짜>_밤/위치_<날짜>.csv (nbus_logger 위치 기록, 약 8분 간격)
방법: 차량별 기록을 시간순으로 놓고 구간순번(sectOrd)이 s1 → s2로 늘면(30 미만 차이) 그 사이 정류소 s1+1..s2를
      뒤 기록 시각 t2까지 지나간 것으로 본다. 기록 간격 때문에 실제보다 늦게 잡히는 쪽(첫차를 늦게 보는 쪽)이다.
      차량의 맨 처음 기록은 그 정류소 s0를 t0까지 지난 것으로 본다. 그 s0가 방향이 시작되는 정류소(기점 및 반환점 ts)에서
      8정류소 안이면 ts~s0도 t0까지 지난 것으로 본다(반대쪽 기점에서 출발한 차가 처음 잡힐 때: 예: N15 남태령 북행 77번).
      운행 중(isrunyn=1)인 기록만 쓰고, 기점에서 기다리다 순번 1에서 10 넘게 뛰는 기록은 뺀다. 로거가 켜지기 전(보통 23시 전) 통과는 모른다.
시각: 그 밤 날짜 0시 기준 초, 정오 전이면 +24시간(check_firsttm_gap.py의 api_t, s1_lastbus_data.py의 hms(night)와 같은 기준)
규칙: 기본으로 엄격 규칙을 씀(환경변수 FP_LOOSE=1이면 느슨한 규칙)
      ① 처음 기록 바로 다음에 순번이 30 넘게 뛰면 그 처음 기록은 버림(회송 및 위치 오류)
      ② 차가 처음 머문 순번의 기록은 마지막 것만 씀(기점 및 회차지에서 기다리는 차를 '통과'로 세지 않게: 복정 23:08 → 23:30)
      ③ 첫 방향(순번 1 쪽) 통과가 노선 기본정보의 기점 첫 출발(firstBusTm)보다 이르면 버림(회차지로 가는 이동 등)
      ④ 다만 기점(순번 1)에서 기다린 기록은 버리지 않고 firstBusTm에 떠난 것으로 봄(버리면 N64 개화 기점 첫차가 둘째 차 00:08로 잡힘)
      ⑤ last_pass(): 밤마다 (노선, 순번)을 마지막으로 지난 시각. 이동 기록 s1 → s2의 앞 시각 t1을 써서 실제보다 이르게 잡음
         (막차를 늦게 안내하지 않는 쪽). 로거가 05:00 전에 끝난 밤은 'full': False로 표시
      ⑥ last_pass(P, starts=...): 차의 마지막 전진 이동이 방향 시작 순번에 닿거나 넘어가면(s1 ≤ ts ≤ s2) ts부터는 세지 않음
         (막차를 마치고 회차지 뒤 차고지로 들어가는 이동: 예: N75 89→92에서 멈춤. 마지막 기록 직전에 새 방향으로 들어간 차도 같이 빠짐)
      FP_TOL로 START_TOL(기본 8)을 바꿔 민감도를 볼 수 있음
쓰는 곳: check_firsttm_gap.py(출처별 첫차 보정), s1_lastbus_data.py(N버스 정류소 첫차 및 막차 보정)
사용: from firstpass_logger import first_pass
      starts = direction_starts(N버스 정류소 행들)   # {'N15': [1, 77], ...} 방향이 시작되는 순번
      fp = first_pass(P, starts=starts)  → {'20261128': {'first': {('N15', 77): 초, ...}, 'start': 초, 'end': 초}, ...}
      lp = last_pass(P, starts=starts)  → {'20261128': {'last': {('N75', 91): 초, ...}, 'start', 'end', 'full'}, ...}
      python firstpass_logger.py  → 밤마다 기록 범위와 관측한 정류소 수를 보여 줌"""
import csv, glob, os, sys
from collections import defaultdict


def _sec(ts):
    h, m = int(ts[11:13]), int(ts[14:16])
    s = int(ts[17:19]) if len(ts) >= 19 and ts[17:19].isdigit() else 0
    v = h * 3600 + m * 60 + s
    return v + 86400 if h < 12 else v


START_TOL = int(os.environ.get('FP_TOL', '8'))
STRICT = os.environ.get('FP_LOOSE') != '1'
FULL_END = 29 * 3600          # 로거가 05:00 넘어서까지 돈 밤만 막차 보정에 씀


def route_first_dep(P):
    """노선 기본정보(15000193)의 기점 첫 출발 firstBusTm → {노선: 초(정오 전이면 +24시간)}"""
    fs = sorted(glob.glob(os.path.join(P, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_기본정보_*.csv')))
    out = {}
    if fs:
        for r in csv.DictReader(open(fs[-1], encoding='utf-8-sig')):
            t = (r.get('firstBusTm') or '').strip()
            if len(t) >= 12 and t[8:12].isdigit():
                h, m = int(t[8:10]), int(t[10:12])
                out[r['busRouteNm']] = h * 3600 + m * 60 + (86400 if h < 12 else 0)
    return out


def direction_starts(rows):
    """노선별로 방향이 시작되는 순번 목록. rows: '노선', '순번', '방향' 열이 있는 정류소 행(N버스_정류소_시각표.csv 등)"""
    by = defaultdict(list)
    for r in rows:
        by[r['노선']].append((int(r['순번']), r.get('방향', '')))
    out = {}
    for rt, v in by.items():
        v.sort()
        out[rt] = [1] + [s for (s0, d0), (s, d) in zip(v, v[1:]) if d != d0]
    return out


def _nights(P, nights):
    for d in sorted(glob.glob(os.path.join(P, '01_원천데이터', '실시간_N버스로그', '*_밤'))):
        night = os.path.basename(d)[:8]
        if nights and night not in nights:
            continue
        fs = sorted(glob.glob(os.path.join(d, '위치_*.csv')))
        if fs:
            yield night, fs[0]


def _tracks(path):
    """차량별 (시각, 순번) 기록과 그 밤 기록 범위"""
    tr = defaultdict(list)
    t_lo = t_hi = None
    with open(path, encoding='utf-8-sig', newline='') as fh:
        for r in csv.DictReader(fh):
            if (r.get('isrunyn') or '1') != '1':
                continue
            try:
                s = int(r.get('sectOrd') or 0)
                t = _sec(r['poll_time'])
            except (ValueError, KeyError, TypeError):
                continue
            if s <= 0:
                continue
            tr[(r['route'], r['vehId'])].append((t, s))
            t_lo = t if t_lo is None else min(t_lo, t)
            t_hi = t if t_hi is None else max(t_hi, t)
    return tr, t_lo, t_hi


def _clean(pts):
    pts.sort()
    # 기점 대기: 순번 1에 있다가 다음 기록에서 10 넘게 뛰는 기록은 뺌
    clean = [x for i, x in enumerate(pts) if not (x[1] == 1 and i + 1 < len(pts) and pts[i + 1][1] > 10)]
    if STRICT:
        while len(clean) > 1 and abs(clean[1][1] - clean[0][1]) > 30:      # ①
            clean.pop(0)
        k = 0
        while k + 1 < len(clean) and clean[k + 1][1] == clean[0][1]:       # ②
            k += 1
        clean = clean[k:]
    return clean


def first_pass(P, nights=None, starts=None, first_dep='auto'):
    """first_dep: {노선: 기점 첫 출발 초}. 'auto'면 노선 기본정보에서 읽음(엄격 규칙일 때만 씀)"""
    if first_dep == 'auto':
        first_dep = route_first_dep(P) if STRICT else {}
    out = {}
    for night, path in _nights(P, nights):
        tr, t_lo, t_hi = _tracks(path)
        first = {}

        def put(rt, s, t):
            st = (starts or {}).get(rt) or [1]
            if first_dep and rt in first_dep and (len(st) < 2 or s < st[1]) and t < first_dep[rt]:
                if s != 1:
                    return                                                # ③
                t = first_dep[rt]                                         # ④ 기점에서 기다린 차는 기점 첫 출발 시각에 떠난 것으로 봄
            k = (rt, s)
            if k not in first or t < first[k]:
                first[k] = t
        for (rt, _v), pts in tr.items():
            clean = _clean(pts)
            if not clean:
                continue
            t0, s0 = clean[0]
            put(rt, s0, t0)
            ts = max([x for x in (starts or {}).get(rt, []) if x <= s0], default=None)
            if ts is not None and s0 - ts <= START_TOL:
                for s in range(ts, s0):
                    put(rt, s, t0)
            for (t1, s1), (t2, s2) in zip(clean, clean[1:]):
                if s1 < s2 and s2 - s1 < 30:
                    for s in range(s1 + 1, s2 + 1):
                        put(rt, s, t2)
        out[night] = {'first': first, 'start': t_lo, 'end': t_hi}
    return out


def last_pass(P, nights=None, starts=None):
    """밤마다 (노선, 순번)을 마지막으로 지난 시각(초): ⑤. 이동 s1 → s2(30 미만)에서 s1..s2를 앞 시각 t1에 지난 것으로 봄
    starts({노선: 방향 시작 순번 목록})가 있으면 ⑥: 차의 마지막 전진 이동이 방향 시작 순번 ts에 닿거나 넘어가면 ts 앞까지만 셈"""
    out = {}
    for night, path in _nights(P, nights):
        tr, t_lo, t_hi = _tracks(path)
        last = {}
        for (rt, _v), pts in tr.items():
            clean = sorted(pts)          # 첫차용 정리 규칙은 쓰지 않음: 기점에 있던 시각(t1)도 그 정류소를 지난 시각으로 봄
            mv = [(t1, s1, s2) for (t1, s1), (t2, s2) in zip(clean, clean[1:]) if s1 < s2 and s2 - s1 < 30]
            for i, (t1, s1, s2) in enumerate(mv):
                hi = s2
                if starts and i == len(mv) - 1:                            # ⑥ 마지막 전진 이동
                    ts = [x for x in starts.get(rt, []) if s1 <= x <= s2]
                    if ts:
                        hi = min(ts) - 1
                for s in range(s1, hi + 1):
                    k = (rt, s)
                    if k not in last or t1 > last[k]:
                        last[k] = t1
        out[night] = {'last': last, 'start': t_lo, 'end': t_hi, 'full': t_hi is not None and t_hi >= FULL_END}
    return out

if __name__ == '__main__':
    P = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    f = lambda t: '-' if t is None else f'{t // 3600:02d}:{t % 3600 // 60:02d}'
    tt = os.path.join(P, '02_가공데이터', '막차계산기', 'N버스_정류소_시각표.csv')
    st = direction_starts(csv.DictReader(open(tt, encoding='utf-8-sig'))) if os.path.exists(tt) else None
    for n, v in first_pass(P, sys.argv[1:] or None, st).items():
        print(f"{n}: 기록 {f(v['start'])}~{f(v['end'])}, 처음 통과를 본 (노선, 순번) {len(v['first']):,}개")
    for n, v in last_pass(P, sys.argv[1:] or None, st).items():
        print(f"{n}: 마지막 통과를 본 (노선, 순번) {len(v['last']):,}개{'' if v['full'] else ' (05시 전에 끝난 밤: 막차 보정에 안 씀)'}")
