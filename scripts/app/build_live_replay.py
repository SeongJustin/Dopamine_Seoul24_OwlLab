# -*- coding: utf-8 -*-
"""막차계산기 '기록한 밤 위치 재생'(live.html) 자료 만들기(서버와 API 키 없이 정적 호스팅에서 도는 시연 자료)

사용(프로젝트 맨 위에서, numpy 필요):
  python scripts/app/build_live_replay.py scan                         기록한 밤마다 기록기별 시작, 끝 및 빈 구간 표(밤 고르기 근거)
  python scripts/app/build_live_replay.py build [--night YYYYMMDD]     자료 만들기(밤을 안 주면 scan이 고른 밤)

들어가는 것(가공 결과만 넣고 원자료, 차량 ID, 차량 번호는 넣지 않음. 차는 '노선 + 순번'):
  data/live_replay.json.gz       첫 로딩: 밤 정보, N버스(노선 모양, 정류소, 앱 시각표, 앱 도착 범위, 차 위치), 반딧불이 및 시각별 대수
  data/live_replay_rbus.json.gz  뒤이어 읽음: 그 밤 기록된 일반 버스 노선(모양 및 정류소)과 차 위치
위치 표현: 노선마다 '바퀴 좌표' g(m)를 씀. 방향 0은 모양 위 거리, 회차는 방향 0 끝 → 방향 1 처음 직선, 방향 1은 o1부터.
  차 위치는 step초마다 g 값(앞 값과의 차)으로 적고, 화면은 그 사이를 g로 이어 그림(노선 모양을 따라 움직임).
  N버스: scripts/app/gtfs_rt_replay.py(GTFS-Realtime 재생)의 Replay.state()를 그대로 씀. 두 기록 사이(20분 안, 앞으로 감, 초속 25m 안)는
    모양을 따라 시간에 비례해 옮기고, 그 밖은 마지막 기록 자리를 15분까지 둠('멈춤' 표시). 차편 짝(trip)도 그 파일의 규칙.
  일반 버스: 일반버스 막차 기록기(노선마다 막차 시간대에 3분 간격)의 GPS를 앱 transit.json 노선 모양에 붙여(순번 근처 구간, 150m 안) 같은 규칙으로.
  반딧불이: 반딧불이 기록기(2분 간격)의 지난 정류소 순번 + 구간 안 거리 → 정류소를 이은 선 위 거리.
밤 고르기(scan): 기록기마다 응답 원문(jsonl.gz)의 호출 시각으로 계획 창 안 5분 넘는 빈 구간을 셈 → 위치 기록기 셋이 모두 온전한 밤 →
  휴일 전날 밤 → N버스 차가 많이 잡힌 밤 → 일반 버스 및 반딧불이 기록이 많은 밤 순.
"""
import argparse, bisect, collections, csv, datetime as dt, gzip, io, itertools, json, math, os, re, sys, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
RAW = os.path.join(PROJ, '01_원천데이터')
LOG_N = os.path.join(RAW, '실시간_N버스로그')          # scripts/nbus_logger.py OUTROOT
LOG_R = os.path.join(RAW, '실시간_일반버스막차')        # scripts/rbus_lastbus_logger.py OUTROOT
LOG_F = os.path.join(RAW, '실시간_반딧불이로그')        # scripts/firefly_logger.py OUTROOT
LOG_C = os.path.join(RAW, '실시간_도시데이터')          # scripts/citydata_logger.py OUTROOT(위치 기록기는 아니고 표에 참고로 넣음)
APP = os.path.join(PROJ, '03_결과물', '3단계_막차계산기')
TRANSIT = os.path.join(APP, 'data', 'transit.json.gz')
ARRIVAL = os.path.join(APP, 'data', 'arrival_range.json')
HOLIDAYS = os.path.join(APP, 'data', 'holidays.json')
GTFS = os.path.join(PROJ, '03_결과물', '3단계_GTFS', 'nbus_gtfs.zip')
OUT_MAIN = os.path.join(APP, 'data', 'live_replay.json.gz')
OUT_RBUS = os.path.join(APP, 'data', 'live_replay_rbus.json.gz')
KST = dt.timezone(dt.timedelta(hours=9))
GAP_MIN = 5            # 빈 구간: 이 분보다 길게 기록이 없음
STEP = 30              # 차 위치를 적는 간격(초)
WEEK = '월화수목금토일'

sys.path.insert(0, HERE)


def night_base(night):
    return dt.datetime(int(night[:4]), int(night[4:6]), int(night[6:8]))


def secs(night, stamp):
    """'YYYY-MM-DD HH:MM:SS', 'YYYY-MM-DDTHH:MM:SS', 'YYYYMMDDHHMMSS' 꼴 → 밤 0시 기준 초"""
    s = stamp.strip().replace('T', ' ')
    if re.fullmatch(r'\d{14}', s):
        t = dt.datetime.strptime(s, '%Y%m%d%H%M%S')
    else:
        t = dt.datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S')
    return int((t - night_base(night)).total_seconds())


def hms(v, sec=False):
    v = int(round(v))
    h, m, s = v // 3600, v % 3600 // 60, v % 60
    return f'{h % 24:02d}:{m:02d}' + (f':{s:02d}' if sec else '')


def holidays():
    try:
        return set(json.load(open(HOLIDAYS, encoding='utf-8')).get('days', {}))
    except Exception:
        return set()


def night_type(night, hol=None):
    """밤 n = n일 23시 ~ n+1일 새벽. 다음 날이 토, 일 또는 공휴일이면 휴일 전날 밤(he), 아니면 평일 밤(wd). 앱 app.js nightType과 같음"""
    hol = holidays() if hol is None else hol
    nx = night_base(night) + dt.timedelta(days=1)
    return 'he' if nx.weekday() >= 5 or nx.strftime('%Y-%m-%d') in hol else 'wd'


def night_label(night):
    b = night_base(night)
    return f'{b:%Y-%m-%d}({WEEK[b.weekday()]}) 밤'


# ---------------------------------------------------------------- scan: 밤 고르기
def first_col_times(path, night, col=0):
    """CSV 한 열(시각)만 빠르게 읽어 머리줄을 뺀 밤 0시 기준 초 목록"""
    out = []
    if not os.path.exists(path):
        return out
    with open(path, 'rb') as fh:
        fh.readline()
        for line in fh:
            if col == 0:
                cell = line.split(b',', 1)[0]
            else:
                cell = line.split(b',')[col]
            try:
                out.append(secs(night, cell.decode('utf-8', 'replace').lstrip('﻿')))
            except ValueError:
                continue
    return out


def gaps(ts, limit=GAP_MIN * 60, lo=None, hi=None):
    """기록 시각 목록 → (빈 구간 수, 가장 긴 빈 구간 초, 빈 구간 목록). lo, hi(계획 창)가 있으면 창 처음 및 끝의 빈 곳도 셈"""
    u = sorted(set(ts))
    if not u:
        return None
    pts = ([lo] if lo is not None and lo < u[0] else []) + u + ([hi] if hi is not None and hi > u[-1] else [])
    gs = [(a, b) for a, b in zip(pts, pts[1:]) if b - a > limit]
    return len(gs), max([b - a for a, b in zip(pts, pts[1:])] or [0]), gs


def plan_window(logfile, kind, night):
    """기록_로그.txt의 계획 창(밤 0시 기준 초). 못 읽으면 기록기 코드의 기본값"""
    txt = open(logfile, encoding='utf-8', errors='replace').read() if os.path.exists(logfile) else ''
    if kind == 'n':
        m = re.search(r'기록 예정: (\d\d)-(\d\d) (\d\d):(\d\d) ~ (\d\d)-(\d\d) (\d\d):(\d\d)', txt)
        if m:
            return (int(m[3]) * 3600 + int(m[4]) * 60, 86400 + int(m[7]) * 3600 + int(m[8]) * 60)
        return 23 * 3600, 86400 + 5 * 3600 + 32 * 60
    if kind == 'r':
        m = re.search(r'기록 (\d\d):(\d\d) ~ (\d\d)-(\d\d) (\d\d):(\d\d)', txt)
        if m:
            a = int(m[1]) * 3600 + int(m[2]) * 60
            return (a if a >= 12 * 3600 else a + 86400), 86400 + int(m[5]) * 3600 + int(m[6]) * 60
        return None
    if kind == 'f':
        return 23 * 3600, 86400 + 5 * 3600 + 40 * 60
    if kind == 'c':
        m = re.search(r'기록 예정 (\d\d)-(\d\d) (\d\d):(\d\d) ~ (\d\d)-(\d\d) (\d\d):(\d\d)', txt)
        if m:
            return int(m[3]) * 3600 + int(m[4]) * 60, 86400 + int(m[7]) * 3600 + int(m[8]) * 60
        return 22 * 3600 + 1800, 86400 + 5 * 3600 + 1800
    return None


RAW_T = re.compile(rb'^\{"t": "([0-9T:\- ]{19})"')


def raw_call_times(paths, night):
    """응답 원문(jsonl.gz)의 호출 시각. 차가 없어 빈 응답이어도 기록기가 부른 때. 빈 응답 및 오류도 셈(기록기가 살아 있었는지)"""
    out, bad = [], 0
    for p in paths:
        if not os.path.exists(p):
            continue
        with gzip.open(p, 'rb') as fh:
            for line in fh:
                m = RAW_T.match(line)
                if m:
                    out.append(secs(night, m[1].decode()))
                if b'"http": 200' not in line[:200] and b'"hc": "0"' not in line[:300] and b'"hc": "4"' not in line[:300]:
                    bad += 1
    return out, bad


def scan_night(night):
    """기록기마다 {'calls', 'rows', 'start', 'end'(호출 기준), 'dstart', 'dend'(차 기록 기준), 'plan', 'ngap', 'maxgap', 'ok'}
    빈 구간은 응답 원문의 호출 시각으로 셈(차가 안 다니는 때도 기록기는 부름). 차 기록(CSV 행)은 처음과 끝만 적음"""
    res = {}
    d = os.path.join(LOG_N, f'{night}_밤')                     # N버스: 위치 + 도착(4분 엇갈려 둘을 합쳐야 한 바퀴 간격)
    if os.path.isdir(d):
        raws = sorted(os.path.join(d, x) for x in os.listdir(d) if x.startswith('원본_') and x.endswith('.jsonl.gz'))
        tc, bad = raw_call_times(raws, night)
        tp = first_col_times(os.path.join(d, f'위치_{night}.csv'), night)
        res['n'] = summarize(tc, tp, plan_window(os.path.join(d, '기록_로그.txt'), 'n', night),
                             extra={'bad': bad, 'veh_peak': veh_peak(os.path.join(d, f'위치_{night}.csv'))})
    d = os.path.join(LOG_R, f'{night}_밤')
    if os.path.isdir(d):
        tc, bad = raw_call_times([os.path.join(d, f'원본_위치_{night}.jsonl.gz')], night)
        tr = first_col_times(os.path.join(d, f'위치_{night}.csv'), night)
        res['r'] = summarize(tc, tr, plan_window(os.path.join(d, '기록_로그.txt'), 'r', night),
                             extra={'bad': bad, 'routes': route_count(os.path.join(d, f'위치_{night}.csv'))})
    d = os.path.join(LOG_F, f'{night}_밤')
    if os.path.isdir(d):
        tc, bad = raw_call_times([os.path.join(d, '위치_원문.jsonl.gz')], night)
        tf = first_col_times(os.path.join(d, '반딧불이_위치.csv'), night)
        res['f'] = summarize(tc, tf, plan_window(os.path.join(d, '기록_로그.txt'), 'f', night), extra={'bad': bad})
    d = os.path.join(LOG_C, f'{night}_밤')
    if os.path.isdir(d):
        tc = first_col_times(os.path.join(d, f'인구_{night}.csv'), night)
        res['c'] = summarize(tc, tc, plan_window(os.path.join(d, '기록_로그.txt'), 'c', night), limit=25 * 60)
    return res


def summarize(calls, rows, plan, extra=None, limit=GAP_MIN * 60):
    if not calls:
        return {'calls': 0, 'rows': len(rows), 'ok': False, **(extra or {})}
    lo, hi = plan if plan else (None, None)
    g = gaps(calls, limit, lo, hi)
    start, end = min(calls), max(calls)
    late = (start - plan[0]) if plan else 0
    early = (plan[1] - end) if plan else 0
    ok = g[0] == 0 and late <= 10 * 60 and early <= 10 * 60
    out = {'calls': len(calls), 'rows': len(rows), 'start': start, 'end': end, 'dstart': min(rows) if rows else None,
           'dend': max(rows) if rows else None, 'plan': plan, 'ngap': g[0], 'maxgap': g[1], 'gaplist': g[2][:4], 'ok': ok}
    out.update(extra or {})
    return out


def veh_peak(path):
    """위치 기록 한 바퀴(poll_time 10분 칸)에 잡힌 차 수의 최댓값(붐빈 밤 견주기용)"""
    if not os.path.exists(path):
        return 0
    by = collections.defaultdict(set)
    with open(path, encoding='utf-8-sig', newline='') as fh:
        for r in csv.DictReader(fh):
            by[r['poll_time'][:15]].add(r['vehId'])
    return max((len(v) for v in by.values()), default=0)


def route_count(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding='utf-8-sig', newline='') as fh:
        return len({r['route'] for r in csv.DictReader(fh)})


def all_nights():
    ns = set()
    for root in (LOG_N, LOG_R, LOG_F):
        if os.path.isdir(root):
            ns |= {x[:8] for x in os.listdir(root) if re.fullmatch(r'\d{8}_밤', x)}
    return sorted(ns)


def pick_night(table):
    """위치 기록기 셋(N버스, 일반 버스 및 반딧불이)이 모두 온전한 밤 → 휴일 전날 밤(붐빔) → N버스 차가 많이 잡힌 밤"""
    hol = holidays()

    def score(n):
        r = table[n]
        full = sum(1 for k in ('n', 'r', 'f') if r.get(k, {}).get('ok'))
        have = sum(1 for k in ('n', 'r', 'f') if r.get(k, {}).get('rows'))
        gsum = sum(r.get(k, {}).get('ngap', 9) for k in ('n', 'r', 'f'))
        rows = sum(r.get(k, {}).get('rows', 0) for k in ('r', 'f'))       # 같으면 일반 버스 및 반딧불이 차 기록이 많은 밤
        return (full, have, -gsum, night_type(n, hol) == 'he', r.get('n', {}).get('veh_peak', 0), rows)
    return max(table, key=score), score


def cmd_scan(a):
    t0 = time.time()
    table = {n: scan_night(n) for n in all_nights()}
    best, score = pick_night(table)
    hol = holidays()
    print(f'밤마다 기록기 상태: 호출(응답 원문 jsonl.gz의 호출 시각) 처음~끝(계획 창), 빈 구간 = 계획 창 안에서 {GAP_MIN}분 넘게 호출 없음'
          '(N버스는 위치 + 도착 호출을 합침. 도시데이터는 20분 간격이라 25분 넘게, 행 시각으로 셈). 차 기록 = 차가 잡힌 첫 행과 끝 행')
    hdr = '| 밤 | 유형 | N버스 위치, 도착 | 빈 구간 | 일반 버스 막차 | 빈 구간 | 반딧불이 | 빈 구간 | 도시데이터(참고) | 빈 구간 | 판정 |'
    print(hdr)
    print('|' + '---|' * (hdr.count('|') - 1))
    for n, r in table.items():
        def cell(k):
            x = r.get(k)
            if not x or not x.get('calls'):
                return '없음', '-'
            se = f"{hms(x['start'])}~{hms(x['end'])}"
            if x.get('plan'):
                se += f" (계획 {hms(x['plan'][0])}~{hms(x['plan'][1])})"
            if k in ('n', 'r', 'f') and x.get('dstart') is not None:
                se += f", 차 기록 {hms(x['dstart'])}~{hms(x['dend'])}"
            if k == 'n':
                se += f", 최대 {x.get('veh_peak', 0)}대"
            if k == 'r':
                se += f", 노선 {x.get('routes', 0)}"
            if x.get('bad'):
                se += f", 오류 응답 {x['bad']}"
            gp = f"{x['ngap']} (최장 {x['maxgap'] // 60}분)"
            return se, gp
        cells = [c for k in ('n', 'r', 'f', 'c') for c in cell(k)]
        s = score(n)
        verdict = f"온전 {s[0]}/3" + (' ← 고름' if n == best else '')
        print(f"| {night_label(n)} | {'휴일 전날' if night_type(n, hol) == 'he' else '평일'} | " + ' | '.join(cells) + f' | {verdict} |')
    print(f'\n고른 밤: {best} ({night_label(best)}), 점수 {score(best)}, {time.time() - t0:.1f}초')
    if a.json:
        json.dump({'best': best, 'table': table}, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    return best, table


# ---------------------------------------------------------------- 공통: 모양(폴리라인)과 거리(js/live.js와 같은 계산)
R_EARTH = 6371008.8          # gtfs_rt_replay.hav와 같은 값(GTFS shape_dist_traveled도 이 값으로 1e-5 좌표에서 잰 거리)


def hav(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(min(1.0, a)))


def pl_encode(pts):
    """[(위도, 경도)] → 구글 폴리라인(1e-5)"""
    out, plat, plon = [], 0, 0
    for lat, lon in pts:
        ilat, ilon = int(round(lat * 1e5)), int(round(lon * 1e5))
        for v in (ilat - plat, ilon - plon):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1f)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        plat, plon = ilat, ilon
    return ''.join(out)


def pl_decode(s):
    pts, i, lat, lon = [], 0, 0, 0
    while i < len(s):
        vals = []
        for _ in (0, 1):
            sh = res = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                res |= (b & 0x1f) << sh
                sh += 5
                if b < 0x20:
                    break
            vals.append(~(res >> 1) if res & 1 else res >> 1)
        lat += vals[0]
        lon += vals[1]
        pts.append((lat / 1e5, lon / 1e5))
    return pts


def cum_of(pts):
    c = [0.0]
    for a, b in zip(pts, pts[1:]):
        c.append(c[-1] + hav(a[0], a[1], b[0], b[1]))
    return c


def delta(vals):
    out, p = [], 0
    for v in vals:
        v = int(round(v))
        out.append(v - p)
        p = v
    return out


class Shape:
    """방향 하나의 점과 누적 거리(1e-5로 둥글린 점에서 잰 거리. live.js가 같은 값을 다시 잼)"""
    def __init__(self, pts):
        self.pl = pl_encode(pts)
        self.pts = pl_decode(self.pl)
        self.cum = cum_of(self.pts)

    def at(self, s):
        s = min(max(s, 0.0), self.cum[-1])
        k = min(max(bisect.bisect_right(self.cum, s) - 1, 0), len(self.pts) - 2)
        f = 0.0 if self.cum[k + 1] == self.cum[k] else (s - self.cum[k]) / (self.cum[k + 1] - self.cum[k])
        a, b = self.pts[k], self.pts[k + 1]
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


class Route:
    """노선 하나의 바퀴 좌표 g(m). gtfs_rt_replay.Static.point와 같은 규칙.
    방향 0: g = 모양 위 거리(d0~d1로 묶음), 회차: 방향 0 끝 정류소 → 방향 1 첫 정류소 직선(gap), 방향 1: g − o1"""
    def __init__(self, kind, name, shapes, d0s, d1s, o1=None, gap=None, ta=None):
        self.kind, self.name, self.shapes = kind, name, shapes
        if len(shapes) > 1:
            self.ta = ta or (shapes[0].at(d1s[0]) + shapes[1].at(d0s[1]))
            self.gap = hav(*self.ta) if gap is None else gap
            self.o1 = d1s[0] + self.gap if o1 is None else o1
        else:
            self.ta, self.gap, self.o1 = None, 0.0, float('inf')

    def dir_of(self, g):
        return 1 if len(self.shapes) > 1 and g >= self.o1 else 0


# ---------------------------------------------------------------- 차 위치를 step초 격자에 놓기(gtfs_rt_replay.Replay.state와 같은 규칙)
def sample_track(route, obs, grid0, step, RT):
    """obs: [{'t', 'g', 'run'}](시각 순, run = {'dir', ...}) → [(격자 번호, g, 'interp'|'hold', run)]"""
    ts = [o['t'] for o in obs]
    out = []
    k0 = math.ceil((ts[0] - grid0) / step)
    k1 = math.floor((ts[-1] + RT.HOLD_MAX - grid0) / step)
    for k in range(k0, k1 + 1):
        t = grid0 + k * step
        i = bisect.bisect_right(ts, t) - 1
        if i < 0:
            continue
        a = obs[i]
        b = obs[i + 1] if i + 1 < len(obs) else None
        spd = (b['g'] - a['g']) / max(1, b['t'] - a['t']) if b is not None else 0
        if b is not None and b['t'] - a['t'] <= RT.INTERP_MAX and b['g'] >= a['g'] - 30 \
                and (b['run'] is a['run'] or (a['run']['dir'] == 0 and b['run']['dir'] == 1)) and spd <= RT.V_MAX:
            g = a['g'] + (t - a['t']) / max(1, b['t'] - a['t']) * (b['g'] - a['g'])
            mode = 'interp'
        elif t - a['t'] <= RT.HOLD_MAX:
            g, mode = a['g'], 'hold'
        else:
            continue
        di = route.dir_of(g)
        run = a['run'] if (mode == 'hold' or di == a['run']['dir'] or b is None) else b['run']
        out.append((k, g, mode, run))
    return out


def split_runs(route, obs, RT):
    """기록을 방향 및 바퀴마다 운행으로(gtfs_rt_replay.Replay._runs와 같은 규칙)"""
    runs, cur = [], None
    for o in obs:
        di = route.dir_of(o['g'])
        if cur is None or di != cur['dir'] or o['g'] < cur['obs'][-1]['g'] - 500 or o['t'] - cur['obs'][-1]['t'] > RT.RUN_GAP:
            cur = {'dir': di, 'obs': [], 'trip': -1, 'last': False}
            runs.append(cur)
        cur['obs'].append(o)
        o['run'] = cur
        cur['last'] = cur['last'] or o.get('last', False)
    return runs


def pack_vehicle(ridx, n, samples):
    """[(k, g, mode, run)] → {'r', 'n', 'runs': [[방향, 차편 번호(-1), 막차 0/1]], 's': [[k0, g 차이들, 멈춤 구간, 운행 표지]]}
    멈춤 구간 = [i0, i1, …](i0 ≤ i < i1 이 'hold'), 운행 표지 = [i, 운행 번호, …](그 표본부터 그 운행)"""
    runs, rid_of, segs, cur = [], {}, [], None
    for k, g, mode, run in samples:
        if id(run) not in rid_of:
            rid_of[id(run)] = len(runs)
            runs.append([run['dir'], run.get('trip', -1), 1 if run.get('last') else 0])
        ri = rid_of[id(run)]
        if cur is None or k != cur['k0'] + len(cur['g']):
            cur = {'k0': k, 'g': [], 'h': [], 'm': [], 'mode': None, 'run': None}
            segs.append(cur)
        i = len(cur['g'])
        cur['g'].append(g)
        if mode != cur['mode']:
            if mode == 'hold' or cur['mode'] == 'hold':
                cur['h'].append(i)
            cur['mode'] = mode
        if ri != cur['run']:
            cur['m'] += [i, ri]
            cur['run'] = ri
    out = []
    for s in segs:
        h = s['h'] + ([len(s['g'])] if len(s['h']) % 2 else [])
        out.append([s['k0'], delta(s['g']), h, s['m']])
    return {'r': ridx, 'n': n, 'runs': runs, 's': out}


# ---------------------------------------------------------------- N버스
def build_nbus(night, grid0, step):
    import gtfs_rt_replay as RT
    S = RT.Static(GTFS)
    R = RT.Replay(S, night, LOG_N)
    A = json.load(open(ARRIVAL, encoding='utf-8'))
    z = zipfile.ZipFile(GTFS)
    names = {r['stop_id']: r['stop_name'] for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'), encoding='utf-8-sig'))}
    routes, rmap, trip_ix = [], {}, {}
    for rid in sorted(S.off, key=lambda r: int(re.sub(r'\D', '', S.routes[r]['route_short_name']) or 0)):
        line = S.routes[rid]['route_short_name']
        dirs, shapes, d0s, d1s = [], [], [], []
        for di in (0, 1):
            p = S.pat.get((rid, di))
            if not p:
                continue
            pts, cum = S.shapes[p['shape']]
            sh = Shape([(y, x) for x, y in pts])
            if max(abs(a - b) for a, b in zip(sh.cum, cum)) > 0.5:
                raise SystemExit(f'[ERROR] {line}-{di}: 모양 거리가 GTFS와 다름')
            ar = A['routes'][f'{line}-{di}']
            if [s[3] for s in ar['stops']] != p['sid']:
                raise SystemExit(f'[ERROR] {line}-{di}: arrival_range.json 정류소가 GTFS와 다름')
            tids = sorted(S.by_rd[(rid, di)])
            app_t = [list(itertools.accumulate(x)) for x in ar['trips']]
            if [S.tt[t]['t'] for t in tids] != app_t:
                raise SystemExit(f'[ERROR] {line}-{di}: 앱 시각표(arrival_range.json)와 GTFS 차편 시각이 다름')
            for j, t in enumerate(tids):
                trip_ix[t] = j
            stops = [[names.get(sid, ''), s[2], round(s[1], 6), round(s[0], 6), round(d, 1)] for sid, s, d in zip(p['sid'], ar['stops'], p['d'])]
            dirs.append({'head': ar['dir'], 'sh': sh.pl, 'd0': round(p['d'][0], 1), 'd1': round(p['d'][-1], 1),
                         'stops': stops, 'trips': ar['trips'], 'q': ar['q']})
            shapes.append(sh); d0s.append(p['d'][0]); d1s.append(p['d'][-1])
        o0, o1, gap = S.off[rid]
        p0, p1 = S.pat[(rid, 0)], S.pat.get((rid, 1))
        ta = (S.stops[p0['sid'][-1]][1], S.stops[p0['sid'][-1]][0], S.stops[p1['sid'][0]][1], S.stops[p1['sid'][0]][0]) if p1 else None
        route = Route('n', line, shapes, d0s, d1s, o1=o1, gap=gap, ta=ta)
        rmap[rid] = len(routes)
        routes.append({'k': 'n', 'name': line, 'o1': round(o1, 1), 'gap': round(gap, 1), 'ta': [round(x, 6) for x in ta] if ta else None,
                       'dirs': dirs, '_route': route, '_rid': rid})
    for run in R.runs:                                   # 차편 짝(gtfs_rt_replay의 규칙) → 앱 차편 번호 및 막차 표시
        run['trip'] = trip_ix.get(run['trip'], -1) if run['trip'] else -1
        run['last'] = any(o['last'] for o in run['obs'])
    per = collections.defaultdict(list)
    first = {}
    k0 = math.ceil((R.t0 - grid0) / step)
    k1 = math.floor((R.t1 + RT.HOLD_MAX - grid0) / step)
    for k in range(k0, k1 + 1):
        for v in R.state(grid0 + k * step):
            key = (v['veh'], v['route'])
            per[key].append((k, v['g'], v['mode'], v['run']))
            first.setdefault(key, k)
    veh, seq = [], collections.Counter()
    for key in sorted(per, key=lambda x: (rmap[S.rid_of[x[1]]], first[x])):
        rid = S.rid_of[key[1]]
        seq[key[1]] += 1
        veh.append(pack_vehicle(rmap[rid], seq[key[1]], per[key]))
    meta = {'t0': R.t0, 't1': R.t1, 'tracks': len(R.tracks), 'runs': len(R.runs), 'matched': sum(1 for r in R.runs if r['trip'] >= 0),
            'skip': dict(R.skip), 'src': os.path.relpath(R.src, PROJ)}
    return routes, veh, meta


# ---------------------------------------------------------------- 반딧불이
def build_firefly(night, grid0, step):
    import gtfs_rt_replay as RT
    d = os.path.join(LOG_F, f'{night}_밤')
    pos = os.path.join(d, '반딧불이_위치.csv')
    if not os.path.exists(pos):
        return [], [], None
    infos = sorted(x for x in os.listdir(LOG_F) if x.startswith('노선정보_') and x[5:] <= night) or sorted(x for x in os.listdir(LOG_F) if x.startswith('노선정보_'))
    info = os.path.join(LOG_F, infos[-1])
    routes, veh, meta = [], [], {'info': os.path.relpath(info, PROJ), 'src': os.path.relpath(pos, PROJ)}
    rows = list(csv.DictReader(open(pos, encoding='utf-8-sig')))
    for stf in sorted(x for x in os.listdir(info) if x.startswith('정류소_') and x.endswith('.csv')):
        st = list(csv.DictReader(open(os.path.join(info, stf), encoding='utf-8-sig')))
        st.sort(key=lambda r: int(r['seq']))
        rid, rname = st[0]['busRouteId'], st[0]['busRouteNm']
        pts = [(float(r['gpsY']), float(r['gpsX'])) for r in st]
        sh = Shape(pts)
        stops = [[r['stationNm'], r['arsId'] if r['arsId'] not in ('0', '') else '', round(p[0], 6), round(p[1], 6), round(c, 1), r['direction']]
                 for r, p, c in zip(st, sh.pts, sh.cum)]
        route = Route('f', rname, [sh], [0.0], [sh.cum[-1]])
        ridx = len(routes)
        head = ' ↔ '.join(dict.fromkeys(r['direction'] for r in reversed(st)))     # 예: 강남역 ↔ 홍대입구역
        try:
            it = json.load(open(os.path.join(info, '노선요약.json'), encoding='utf-8'))[0]['item']
            head = f"{it['stStationNm']} ↔ {it['edStationNm']}"
        except Exception:
            pass
        routes.append({'k': 'f', 'name': rname, 'o1': None, 'gap': 0, 'ta': None,
                       'dirs': [{'head': head, 'sh': sh.pl, 'd0': 0, 'd1': round(sh.cum[-1], 1), 'stops': stops}], '_route': route})
        # 구간 안 거리(sectDist) ÷ 구간 노선 거리(fullSectDist) 비율을 정류소 사이 직선 위에 옮김
        full = [float(r['fullSectDist'] or 0) for r in st]
        tracks = collections.defaultdict(dict)
        for r in rows:
            if r['busRouteId'] != rid:
                continue
            try:
                k = int(r['sectOrd']) - 1
                t = secs(night, r['dataTm'])
                part = float(r['sectDist'] or 0)
            except (ValueError, KeyError):
                continue
            if not 0 <= k < len(st):
                continue
            if k + 1 < len(st):
                seg_route = full[k + 1] if full[k + 1] > 0 else (sh.cum[k + 1] - sh.cum[k])
                f = min(max(part / seg_route, 0.0), 1.0) if seg_route > 0 else 0.0
                g = sh.cum[k] + f * (sh.cum[k + 1] - sh.cum[k])
            else:
                g = sh.cum[k]
            tracks[r['vehId']][t] = {'t': t, 'g': g, 'last': r.get('islastyn') == '1'}
        seq = 0
        for vid in sorted(tracks, key=lambda v: min(tracks[v])):
            obs = [tracks[vid][t] for t in sorted(tracks[vid])]
            split_runs(route, obs, RT)
            smp = sample_track(route, obs, grid0, step, RT)
            if smp:
                seq += 1
                veh.append(pack_vehicle(ridx, seq, smp))
        meta[rname] = {'obs': sum(len(v) for v in tracks.values()), 'veh': len(tracks)}
    return routes, veh, meta


# ---------------------------------------------------------------- 일반 버스(막차 기록기)
def build_rbus(night, grid0, step):
    import numpy as np
    import gtfs_rt_replay as RT
    pos = os.path.join(LOG_R, f'{night}_밤', f'위치_{night}.csv')
    if not os.path.exists(pos):
        return [], [], None
    TR = json.load(gzip.open(TRANSIT, 'rt', encoding='utf-8'))
    ST = TR['stops']
    by = collections.defaultdict(dict)
    for r in TR['routes']:
        if r['mode'] == 'bus':
            by[r['name']][int(r['id'].rsplit('-', 1)[1])] = r
    rows = list(csv.DictReader(open(pos, encoding='utf-8-sig')))
    lat0 = 37.55
    KX, KY = math.radians(1) * R_EARTH * math.cos(math.radians(lat0)), math.radians(1) * R_EARTH

    class D:
        def __init__(self, r):
            self.sh = Shape(pl_decode(r['sh']))
            si, last = list(r['si']), 0
            for i, v in enumerate(si):                 # 모양에 못 맞춘 정류소(-1)는 앞 정류소 자리로
                if v < 0:
                    si[i] = last
                else:
                    last = v
            self.si = [min(max(v, 0), len(self.sh.pts) - 1) for v in si]
            self.stops = r['stops']
            self.xy = np.array([(p[1] * KX, p[0] * KY) for p in self.sh.pts])
            self.cum = np.array(self.sh.cum)

        def proj(self, lat, lon, k0, k1):
            n = len(self.si)
            k0, k1 = max(0, min(n - 1, k0)), max(0, min(n - 1, k1))
            win = self.si[k0:k1 + 1]
            a, b = min(win), max(win)
            if b == a:
                b = min(a + 1, len(self.sh.pts) - 1)
            if b == a:
                return 1e9, float(self.cum[a])
            A_, B_ = self.xy[a:b], self.xy[a + 1:b + 1]
            q = np.array([lon * KX, lat * KY])
            AB = B_ - A_
            L2 = (AB ** 2).sum(1)
            L2[L2 == 0] = 1e-9
            t = np.clip(((q - A_) * AB).sum(1) / L2, 0, 1)
            X = A_ + AB * t[:, None]
            dd = np.hypot(X[:, 0] - q[0], X[:, 1] - q[1])
            j = int(dd.argmin())
            return float(dd[j]), float(self.cum[a + j] + t[j] * (self.cum[a + j + 1] - self.cum[a + j]))

    routes, veh, meta = [], [], {'src': os.path.relpath(pos, PROJ), 'far': 0, 'nogps': 0, 'obs': 0, 'proj_d': []}
    rows_by = collections.defaultdict(list)
    for r in rows:
        rows_by[r['route']].append(r)
    for name in sorted(rows_by, key=lambda n: (re.sub(r'\D.*', '', n).zfill(5), n)):
        if name not in by:
            meta.setdefault('noroute', []).append(name)
            continue
        dd = {k: D(v) for k, v in sorted(by[name].items())}
        dl = [dd[k] for k in sorted(dd)]
        route = Route('r', name, [x.sh for x in dl], [0.0] * len(dl), [x.sh.cum[-1] for x in dl])
        ridx = len(routes)
        rinfo = by[name][0]
        dirs = []
        for k in sorted(dd):
            x = dd[k]
            dirs.append({'head': by[name][k]['dir'], 'sh': x.sh.pl, 'd0': 0, 'd1': round(x.sh.cum[-1], 1),
                         'stops': [[ST[i][0], str(ST[i][4] or ''), x.si[j]] for j, i in enumerate(x.stops)]})
        routes.append({'k': 'r', 'name': name, 'type': rinfo.get('type', ''), 'color': rinfo.get('color', ''),
                       'o1': None if route.o1 == float('inf') else round(route.o1, 1), 'gap': round(route.gap, 1),
                       'ta': [round(v, 6) for v in route.ta] if route.ta else None, 'dirs': dirs, '_route': route})
        n0 = len(dl[0].stops)
        tracks = collections.defaultdict(dict)
        for r in rows_by[name]:
            if not r.get('gpsY') or not r.get('gpsX'):
                meta['nogps'] += 1
                continue
            try:
                lat, lon, so = float(r['gpsY']), float(r['gpsX']), int(r['sectOrd'])
                t = secs(night, r['dataTm'])
            except (ValueError, KeyError):
                continue
            meta['obs'] += 1
            best = None
            for di, kc in ((0, so - 1), (1, so - n0 - 1)):    # 순번 근처(앞 2, 뒤 3 정류소) 모양에 붙임
                if di >= len(dl) or (di == 0 and kc - 2 > n0 + 2) or (di == 1 and kc + 3 < 0):
                    continue
                dist, s = dl[di].proj(lat, lon, kc - 2, kc + 3)
                if best is None or dist < best[0]:
                    best = (dist, di, s)
            if best is None or best[0] > 150:
                meta['far'] += 1
                continue
            meta['proj_d'].append(best[0])
            g = (route.o1 if best[1] else 0.0) + best[2]
            tracks[r['vehId']][t] = {'t': t, 'g': g, 'last': r.get('islastyn') == '1'}
        seq = 0
        for vid in sorted(tracks, key=lambda v: min(tracks[v])):
            obs = [tracks[vid][t] for t in sorted(tracks[vid])]
            split_runs(route, obs, RT)
            smp = sample_track(route, obs, grid0, step, RT)
            if smp:
                seq += 1
                veh.append(pack_vehicle(ridx, seq, smp))
    pd = sorted(meta.pop('proj_d'))
    if pd:
        meta['proj_m'] = {'median': round(pd[len(pd) // 2], 1), 'p90': round(pd[int(len(pd) * .9)], 1), 'p99': round(pd[int(len(pd) * .99)], 1)}
    return routes, veh, meta


# ---------------------------------------------------------------- 묶기
def counts(veh_all, routes, nsteps, every):
    """격자 every칸마다 종류별 차 수(그 시각에 그려지는 차)"""
    kinds = {'n': [0] * nsteps, 'r': [0] * nsteps, 'f': [0] * nsteps}
    for v in veh_all:
        k = routes[v['r']]['k']
        for s in v['s']:
            for i in range(len(s[1])):
                kinds[k][s[0] + i] += 1
    return {k: v[::every] for k, v in kinds.items()}


def dump(obj, path):
    raw = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    buf = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=buf, compresslevel=9, mtime=0) as g:
        g.write(raw)
    data = buf.getvalue()
    if os.path.exists(path) and open(path, 'rb').read() == data:
        return len(raw), len(data), False
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)
    return len(raw), len(data), True


def cmd_build(a):
    t_start = time.time()
    night = a.night
    if not night:
        table = {n: scan_night(n) for n in all_nights()}
        night = pick_night(table)[0]
    scan = scan_night(night)
    step = a.step
    grid0 = 18 * 3600                                    # 격자 처음 = 밤 18:00(차가 없는 앞쪽은 자료에 없음)
    nroutes, nveh, nmeta = build_nbus(night, grid0, step)
    froutes, fveh, fmeta = build_firefly(night, grid0, step)
    rroutes, rveh, rmeta = build_rbus(night, grid0, step)
    for v in fveh:
        v['r'] += len(nroutes)
    main_routes = nroutes + froutes
    allk = [s[0] for v in nveh + fveh + rveh for s in v['s']]
    alle = [s[0] + len(s[1]) - 1 for v in nveh + fveh + rveh for s in v['s']]
    k_lo, k_hi = min(allk), max(alle)
    nsteps = k_hi + 1
    every = 300 // step
    cn = counts(nveh + fveh, main_routes, nsteps, every)
    cr = counts(rveh, rroutes, nsteps, every)
    if k_lo < 0:
        raise SystemExit('[ERROR] 격자 처음(18:00)보다 이른 기록이 있음. grid0를 당기세요')
    c0 = k_lo // every
    cnt = {'k0': c0 * every, 'n': cn['n'][c0:], 'f': cn['f'][c0:], 'r': cr['r'][c0:]}

    def rng(vs):
        ks = [s[0] for v in vs for s in v['s']]
        ke = [s[0] + len(s[1]) - 1 for v in vs for s in v['s']]
        return [grid0 + min(ks) * step, grid0 + max(ke) * step] if ks else None

    def rec(k, x):                                      # 화면에 적을 기록기 상태(scan) 한 줄
        if not x or not x.get('calls'):
            return None
        return {'calls': [x['start'], x['end']], 'plan': x.get('plan'), 'data': [x.get('dstart'), x.get('dend')], 'gaps': x['ngap'],
                'maxgap': x['maxgap'], 'bad': x.get('bad', 0)}
    made = dt.datetime.now(KST).strftime('%Y-%m-%d %H:%M')
    nt = night_type(night)
    head = {
        'v': 1, 'made': made, 'night': night, 'label': night_label(night), 'nt': nt, 'step': step, 'grid0': grid0,
        'k0': k_lo, 'k1': k_hi, 'cnt': {'every': every, **cnt},
        'range': {'n': rng(nveh), 'f': rng(fveh), 'r': rng(rveh)},
        'scan': {k: rec(k, scan.get(k)) for k in ('n', 'r', 'f')},
        'nbus': {'matched': nmeta['matched'], 'runs': nmeta['runs'], 'tracks': nmeta['tracks']},
        'rbusRoutes': len(rroutes), 'seg': 5, 'minNights': 4,
    }
    strip = lambda rs: [{k: v for k, v in r.items() if not k.startswith('_')} for r in rs]
    main = {**head, 'routes': strip(main_routes), 'veh': nveh + fveh}
    rb = {'v': 1, 'made': made, 'night': night, 'routes': strip(rroutes), 'veh': rveh}
    main['eval'] = eval_eta(Live(main, rb), main)              # 화면에 적는 도착 예상 정확도(이 밤 기록 기준)
    main['rbusProj'] = rmeta.get('proj_m')
    s1 = dump(main, a.out_main)
    s2 = dump(rb, a.out_rbus)
    print(f'밤 {night} ({night_label(night)}, {"휴일 전날 밤" if nt == "he" else "평일 밤"}), 격자 {step}초, {hms(grid0 + k_lo * step)}~{hms(grid0 + k_hi * step)}')
    print(f'  N버스: 노선 {len(nroutes)}, 차 {len(nveh)}, 운행 {nmeta["runs"]}(차편 짝 {nmeta["matched"]}), 뺀 기록 {nmeta["skip"]}')
    print(f'  반딧불이: 노선 {len(froutes)}, 차 {len(fveh)}, ' + str(fmeta or {}))
    print(f'  일반 버스: 노선 {len(rroutes)}, 차 {len(rveh)}, 기록 {rmeta["obs"]}, 모양에서 150m 넘어 뺀 기록 {rmeta["far"]}, GPS 없음 {rmeta["nogps"]}, 붙인 거리 {rmeta.get("proj_m")}')
    print(f'  {os.path.relpath(a.out_main, PROJ)}: {s1[0]:,} B → gz {s1[1]:,} B{"" if s1[2] else " (같아서 그대로 둠)"}')
    print(f'  {os.path.relpath(a.out_rbus, PROJ)}: {s2[0]:,} B → gz {s2[1]:,} B{"" if s2[2] else " (같아서 그대로 둠)"}')
    print(f'  합계 gz {s1[1] + s2[1]:,} B, {time.time() - t_start:.1f}초')


# ---------------------------------------------------------------- 도착 예상 정확도: 만든 자료를 화면(live.js)과 같은 방법으로 다시 읽어 잼
class Live:
    """live_replay*.json.gz → 노선 및 차(live.js와 같은 풀이)"""
    def __init__(self, main, rb):
        self.seg = main.get('seg', 5)
        self.raw = main['routes'] + rb['routes']
        self.routes = [self._route(r) for r in self.raw]
        off = len(main['routes'])
        self.veh = [self._veh(v, 0) for v in main['veh']] + [self._veh(v, off) for v in rb['veh']]

    @staticmethod
    def _route(r):
        shapes = []
        for d in r['dirs']:
            sh = Shape.__new__(Shape)
            sh.pl, sh.pts = d['sh'], pl_decode(d['sh'])
            sh.cum = cum_of(sh.pts)
            shapes.append(sh)
        o1 = r['o1'] if r.get('o1') is not None else float('inf')
        return Route(r['k'], r['name'], shapes, [d['d0'] for d in r['dirs']], [d['d1'] for d in r['dirs']], o1=o1, gap=r.get('gap') or 0.0,
                     ta=tuple(r['ta']) if r.get('ta') else None)

    def _veh(self, v, off):
        segs = []
        for k0, gd, h, m in v['s']:
            g = list(itertools.accumulate(gd))
            ri, cur, mi = [], m[1], 0
            for i in range(len(g)):
                while mi < len(m) and m[mi] <= i:
                    cur = m[mi + 1]
                    mi += 2
                ri.append(cur)
            hf = [False] * len(g)
            for j in range(0, len(h), 2):
                for i in range(h[j], h[j + 1]):
                    hf[i] = True
            segs.append({'k0': k0, 'g': g, 'ri': ri, 'hf': hf})
        return {'r': v['r'] + off, 'n': v['n'], 'runs': v['runs'], 'segs': segs}


def interp_t(ds, ts, s):
    if s <= ds[0]:
        return ts[0]
    if s >= ds[-1]:
        return ts[-1]
    k = bisect.bisect_right(ds, s) - 1
    while k + 1 < len(ds) and ds[k + 1] == ds[k]:
        k += 1
    return ts[k] + (ts[k + 1] - ts[k]) * (s - ds[k]) / (ds[k + 1] - ds[k])


def eval_eta(L, main):
    """N버스 정류소 도착 예상 4가지 ↔ 기록상 통과(재생 위치가 정류소를 지난 시각). 5분마다 달리는 차 × 앞 정류소(40분 안)"""
    grid0, step = main['grid0'], main['step']
    err = collections.defaultdict(list)
    cover = [0, 0]
    for v in L.veh:
        R = L.routes[v['r']]
        if R.kind != 'n':
            continue
        raw = L.raw[v['r']]
        for s in v['segs']:
            g, ri, hf, n = s['g'], s['ri'], s['hf'], len(s['g'])
            cross = {}                                   # (운행, 정류소) → 기록상 통과 시각(표본 사이 선형)
            for i2 in range(n - 1):
                if ri[i2 + 1] != ri[i2] and v['runs'][ri[i2 + 1]][0] != v['runs'][ri[i2]][0]:
                    continue
                g1, g2 = g[i2], g[i2 + 1]
                if not (0 < g2 - g1 <= 900):
                    continue
                di = v['runs'][ri[i2]][0]
                if di >= len(raw['dirs']):
                    continue
                off = R.o1 if di else 0.0
                for q_i, st_ in enumerate(raw['dirs'][di]['stops']):
                    tg = off + st_[4]
                    if g1 < tg <= g2 and (ri[i2], q_i) not in cross:
                        cross[(ri[i2], q_i)] = grid0 + (s['k0'] + i2) * step + step * (tg - g1) / (g2 - g1)
            for i in range(0, n, 10):
                if hf[i]:
                    continue
                t = grid0 + (s['k0'] + i) * step
                di, j = v['runs'][ri[i]][0], v['runs'][ri[i]][1]
                if j < 0 or di >= len(raw['dirs']):
                    continue
                D = raw['dirs'][di]
                ds = [x[4] for x in D['stops']]
                T = list(itertools.accumulate(D['trips'][j]))
                off = R.o1 if di else 0.0
                sv = g[i] - off
                if sv < ds[0] - 1 or sv > ds[-1]:
                    continue
                sw = None                                # 10분 전 자리(같은 운행이고 멈춤이 아닌 자리)
                if i >= 20 and ri[i - 20] == ri[i] and not hf[i - 20]:
                    sw = g[i - 20] - off
                before = sv <= ds[0] + 1
                Ts = interp_t(ds, T, sv)
                for q_i in range(len(ds)):
                    if ds[q_i] <= sv + 20 or '(가상)' in D['stops'][q_i][0]:
                        continue
                    act = cross.get((ri[i], q_i))
                    if act is None or act - t > 40 * 60 or act < t:
                        continue
                    hz = act - t
                    rem = T[q_i] - Ts
                    if before:
                        p_delay = p_pace = p_speed = max(t, T[0]) + (T[q_i] - T[0])
                    else:
                        p_delay = t + rem
                        k = 1.0
                        if sw is not None:
                            sched = Ts - interp_t(ds, T, sw)
                            if sched >= 120:
                                k = min(max(600 / sched, 0.6), 1.7)
                        p_pace = t + rem * k
                        vv = (sv - sw) / 600 if sw is not None and sv - sw > 300 else (ds[q_i] - sv) / max(60, rem)
                        p_speed = t + (ds[q_i] - sv) / min(max(vv, 2.0), 16.0)
                    b = 'a' if hz < 600 else 'b' if hz < 1200 else 'c'
                    for name, p in (('sched', T[q_i]), ('delay', p_delay), ('pace', p_pace), ('speed', p_speed)):
                        err[(name, b)].append(p - act)
                        err[(name, '*')].append(p - act)
                    qq = D['q'][j][q_i // L.seg] if j < len(D['q']) and q_i // L.seg < len(D['q'][j]) else None
                    if qq and qq[3] >= main.get('minNights', 4):
                        cover[1] += 1
                        if T[q_i] + qq[0] * 60 <= act <= T[q_i] + qq[2] * 60:
                            cover[0] += 1
    out = {'pairs': len(err[('sched', '*')]), 'cover': cover, 'm': {}}
    for name in ('sched', 'delay', 'pace', 'speed'):
        out['m'][name] = {}
        for b in ('*', 'a', 'b', 'c'):
            e = err[(name, b)]
            if e:
                ae = [abs(x) / 60 for x in e]
                out['m'][name][b] = [round(sum(ae) / len(ae), 2), round(sum(x <= 2 for x in ae) / len(ae), 3), len(e)]
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('scan')
    p.add_argument('--json', default=None, help='표를 JSON으로도 저장')
    p = sub.add_parser('build')
    p.add_argument('--night', default=None)
    p.add_argument('--step', type=int, default=STEP)
    p.add_argument('--out-main', default=OUT_MAIN)
    p.add_argument('--out-rbus', default=OUT_RBUS)
    a = ap.parse_args()
    if a.cmd == 'scan':
        cmd_scan(a)
    else:
        cmd_build(a)


if __name__ == '__main__':
    main()
