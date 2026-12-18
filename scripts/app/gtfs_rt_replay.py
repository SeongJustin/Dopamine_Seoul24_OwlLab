# 기록된 N버스 위치로 GTFS-Realtime(VehiclePositions 및 TripUpdates)을 다시 틀기(파이썬 표준 라이브러리만 씀)
# 사용
#   python gtfs_rt_replay.py snap  --night <YYYYMMDD> --at 01:30 [--out <폴더>]     그 순간의 피드(.pb)와 읽기용 .json
#   python gtfs_rt_replay.py serve --night <YYYYMMDD> [--at 23:30] [--speed 1] [--interval 30] [--port 8797] [--loop] [--date YYYYMMDD | --live]
#        127.0.0.1에만 묶인 HTTP 서버. interval초마다 재생 시각이 interval × speed초씩 나아가고 피드가 바뀜
#        /vehicle_positions.pb, /trip_updates.pb, /feed.pb(둘 다), 같은 이름 .json(읽기용), /status.json 및 /gtfs.zip
#   python gtfs_rt_replay.py decode <피드.pb>                                       .pb를 읽어 JSON으로
#   다른 프로그램에서: build_feed(night, at, kind='feed', date=None) -> bytes  (feed_message는 같은 것을 dict로 줌. 그 밖에 nights, get_replay)
# 공통: --gtfs <nbus_gtfs.zip>(기본 03_결과물/3단계_GTFS/nbus_gtfs.zip) 및 --logs <실시간_N버스로그 폴더>
# 방법
#   위치: 01_원천데이터/실시간_N버스로그/<밤>_밤/위치_<밤>.csv(서울시 버스위치 API, 노선마다 약 7.5분 간격). 차마다 dataTm(위치 시각),
#     sectOrd(지난 정류소 순번 = GTFS stop_sequence) 및 sectDist/fullSectDist(구간 안 비율)로 노선 모양 위 거리를 내고,
#     두 기록 사이(20분 안, 앞으로 가고 초속 25m 안일 때)는 모양을 따라 시간에 비례해 옮김(재생용이라 다음 기록을 미리 씀). 그 밖은 마지막 기록 자리(15분까지).
#     방향 0 기점에 찍혔는데 다음 기록과 이어지지 않는 기록(반대쪽 끝에서 출발하는 차의 운행 전 자리로 보임)은 뺌.
#   trip 맞추기: 차의 기록을 방향 및 바퀴마다 '운행'으로 나누고, 같은 노선 및 방향 trip마다 (기록 시각 − 그 자리의 시각표 시각)의
#     절댓값 중앙값을 비용으로 작은 쌍부터 하나씩 짝지음(20분 넘으면 짝 없음 → 노선 및 방향만 적음). 운행 전체 기록을 써서 미리 맞춤.
#     기점 및 종점에만 찍힌 운행은 맞추지 않음.
#   예측(TripUpdate): 지금 자리의 지연(재생 시각 − 그 자리의 시각표 시각)을 남은 정류소에 그대로 더함. 기점에서 출발 전이면 지연 0.
import argparse, bisect, csv, datetime as dt, http.server, io, json, math, os, socketserver, struct, sys, threading, time, zipfile, collections

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
GTFS = os.path.join(PROJ, '03_결과물', '3단계_GTFS', 'nbus_gtfs.zip')
LOGS = os.path.join(PROJ, '01_원천데이터', '실시간_N버스로그')
KST = dt.timezone(dt.timedelta(hours=9))
INTERP_MAX, HOLD_MAX, RUN_GAP, MATCH_MAX = 20 * 60, 15 * 60, 30 * 60, 20 * 60
V_MAX = 25.0                                     # m/s. 두 기록 사이를 이보다 빨리 가야 하면 그 사이를 옮겨 그리지 않음
OCC = {'3': 1, '4': 2, '5': 3, '6': 4}          # 서울 버스위치 congetion(3 여유, 4 보통, 5 혼잡, 6 매우혼잡) → OccupancyStatus(어림)

# ---------------- GTFS-Realtime 인코딩 및 디코딩(gtfs-realtime.proto에서 쓰는 필드만) ----------------
# 필드: 번호 → (이름, 형, 반복 여부, 하위 메시지)
SCHEMA = {
    'FeedMessage': {1: ('header', 'message', 0, 'FeedHeader'), 2: ('entity', 'message', 1, 'FeedEntity')},
    'FeedHeader': {1: ('gtfs_realtime_version', 'string', 0, None), 2: ('incrementality', 'enum', 0, None), 3: ('timestamp', 'uint64', 0, None)},
    'FeedEntity': {1: ('id', 'string', 0, None), 2: ('is_deleted', 'bool', 0, None), 3: ('trip_update', 'message', 0, 'TripUpdate'),
                   4: ('vehicle', 'message', 0, 'VehiclePosition')},
    'TripUpdate': {1: ('trip', 'message', 0, 'TripDescriptor'), 2: ('stop_time_update', 'message', 1, 'StopTimeUpdate'),
                   3: ('vehicle', 'message', 0, 'VehicleDescriptor'), 4: ('timestamp', 'uint64', 0, None), 5: ('delay', 'int32', 0, None)},
    'StopTimeEvent': {1: ('delay', 'int32', 0, None), 2: ('time', 'int64', 0, None), 3: ('uncertainty', 'int32', 0, None)},
    'StopTimeUpdate': {1: ('stop_sequence', 'uint32', 0, None), 2: ('arrival', 'message', 0, 'StopTimeEvent'),
                       3: ('departure', 'message', 0, 'StopTimeEvent'), 4: ('stop_id', 'string', 0, None), 5: ('schedule_relationship', 'enum', 0, None)},
    'VehiclePosition': {1: ('trip', 'message', 0, 'TripDescriptor'), 2: ('position', 'message', 0, 'Position'), 3: ('current_stop_sequence', 'uint32', 0, None),
                        4: ('current_status', 'enum', 0, None), 5: ('timestamp', 'uint64', 0, None), 6: ('congestion_level', 'enum', 0, None),
                        7: ('stop_id', 'string', 0, None), 8: ('vehicle', 'message', 0, 'VehicleDescriptor'), 9: ('occupancy_status', 'enum', 0, None)},
    'Position': {1: ('latitude', 'float', 0, None), 2: ('longitude', 'float', 0, None), 3: ('bearing', 'float', 0, None),
                 4: ('odometer', 'double', 0, None), 5: ('speed', 'float', 0, None)},
    'TripDescriptor': {1: ('trip_id', 'string', 0, None), 2: ('start_time', 'string', 0, None), 3: ('start_date', 'string', 0, None),
                       4: ('schedule_relationship', 'enum', 0, None), 5: ('route_id', 'string', 0, None), 6: ('direction_id', 'uint32', 0, None)},
    'VehicleDescriptor': {1: ('id', 'string', 0, None), 2: ('label', 'string', 0, None), 3: ('license_plate', 'string', 0, None)},
}
REQUIRED = {'FeedMessage': ['header'], 'FeedHeader': ['gtfs_realtime_version'], 'FeedEntity': ['id'], 'TripUpdate': ['trip'],
            'Position': ['latitude', 'longitude']}
BY_NAME = {m: {v[0]: (k,) + v[1:] for k, v in f.items()} for m, f in SCHEMA.items()}
WIRE = {'string': 2, 'message': 2, 'bool': 0, 'enum': 0, 'uint32': 0, 'uint64': 0, 'int32': 0, 'int64': 0, 'float': 5, 'double': 1}


def _varint(v):
    if v < 0:
        v += 1 << 64                      # int32 및 int64 음수는 10바이트(2의 보수 64비트)
    out = bytearray()
    while True:
        b = v & 0x7f; v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b); return bytes(out)


def _enc(msg, d):
    out = bytearray()
    for name in d:
        if name not in BY_NAME[msg]:
            raise KeyError(f'{msg}에 없는 필드: {name}')
    for name in REQUIRED.get(msg, []):
        if name not in d:
            raise ValueError(f'{msg}.{name}(필수)가 없음')
    for num in sorted(SCHEMA[msg]):
        name, typ, rep, sub = SCHEMA[msg][num]
        if name not in d:
            continue
        vals = d[name] if rep else [d[name]]
        for v in vals:
            out += _varint((num << 3) | WIRE[typ])
            if typ == 'message':
                b = _enc(sub, v); out += _varint(len(b)) + b
            elif typ == 'string':
                b = v.encode('utf-8'); out += _varint(len(b)) + b
            elif typ == 'bool':
                out += _varint(1 if v else 0)
            elif typ in ('enum', 'uint32', 'uint64', 'int32', 'int64'):
                out += _varint(int(v))
            elif typ == 'float':
                out += struct.pack('<f', v)
            elif typ == 'double':
                out += struct.pack('<d', v)
    return bytes(out)


def encode_feed(feed):
    return _enc('FeedMessage', feed)


def _rvarint(b, i):
    v = s = 0
    while True:
        x = b[i]; i += 1
        v |= (x & 0x7f) << s; s += 7
        if x < 0x80:
            return v, i
        if s > 70:
            raise ValueError('varint가 너무 김')


def _dec(msg, b):
    d, i, n = {}, 0, len(b)
    while i < n:
        key, i = _rvarint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            v, i = _rvarint(b, i)
        elif wt == 1:
            v = b[i:i + 8]; i += 8
        elif wt == 2:
            L, i = _rvarint(b, i); v = b[i:i + L]; i += L
        elif wt == 5:
            v = b[i:i + 4]; i += 4
        else:
            raise ValueError(f'모르는 wire type {wt}')
        if i > n:
            raise ValueError('메시지가 중간에 끊김')
        f = SCHEMA[msg].get(num)
        if f is None:
            continue                          # 모르는 필드는 건너뜀
        name, typ, rep, sub = f
        if WIRE[typ] != wt:
            raise ValueError(f'{msg}.{name}의 wire type이 다름({wt})')
        if typ == 'message':
            v = _dec(sub, bytes(v))
        elif typ == 'string':
            v = bytes(v).decode('utf-8')
        elif typ == 'bool':
            v = bool(v)
        elif typ in ('int32', 'int64'):
            v = v - (1 << 64) if v >= 1 << 63 else v
        elif typ == 'float':
            v = struct.unpack('<f', v)[0]
        elif typ == 'double':
            v = struct.unpack('<d', v)[0]
        if rep:
            d.setdefault(name, []).append(v)
        else:
            d[name] = v
    for name in REQUIRED.get(msg, []):
        if name not in d:
            raise ValueError(f'{msg}.{name}(필수)가 없음')
    return d


def decode_feed(raw):
    return _dec('FeedMessage', bytes(raw))


def canon(d):
    return json.loads(json.dumps(d))


# ---------------- 정적 GTFS ----------------
def hav(lon1, lat1, lon2, lat2):
    R = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(min(1.0, a)))


def tsec(s):
    h, m, x = s.split(':')
    return int(h) * 3600 + int(m) * 60 + int(x)


class Static:
    def __init__(self, path):
        z = zipfile.ZipFile(path)
        rd = lambda n: list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig')))
        self.path = path
        self.routes = {r['route_id']: r for r in rd('routes.txt')}
        self.rid_of = {r['route_short_name']: r['route_id'] for r in self.routes.values()}
        self.trips = {t['trip_id']: t for t in rd('trips.txt')}
        self.stops = {s['stop_id']: (float(s['stop_lon']), float(s['stop_lat'])) for s in rd('stops.txt')}
        sh = collections.defaultdict(list)
        for r in rd('shapes.txt'):
            sh[r['shape_id']].append((int(r['shape_pt_sequence']), float(r['shape_pt_lon']), float(r['shape_pt_lat']), float(r['shape_dist_traveled'])))
        self.shapes = {}
        for k, v in sh.items():
            v.sort()
            self.shapes[k] = ([(x, y) for _, x, y, _ in v], [d for *_, d in v])
        st = collections.defaultdict(list)
        for r in rd('stop_times.txt'):
            st[r['trip_id']].append((int(r['stop_sequence']), r['stop_id'], tsec(r['arrival_time']), float(r['shape_dist_traveled'])))
        self.tt = {}
        for k, v in st.items():
            v.sort()
            self.tt[k] = {'seq': [x[0] for x in v], 'sid': [x[1] for x in v], 't': [x[2] for x in v], 'd': [x[3] for x in v]}
        # 노선 및 방향마다 정류소 틀(한 방향의 trip은 정류소가 모두 같음)과 순번 → (방향, 자리)
        self.pat = {}
        self.by_rd = collections.defaultdict(list)
        for tid, t in self.trips.items():
            key = (t['route_id'], int(t['direction_id']))
            self.by_rd[key].append(tid)
            p = self.tt[tid]
            if key in self.pat:
                if self.pat[key]['seq'] != p['seq'] or self.pat[key]['sid'] != p['sid']:
                    raise SystemExit(f'[ERROR] {key}: 한 방향 안에 정류소 틀이 둘 이상')
            else:
                self.pat[key] = {'seq': p['seq'], 'sid': p['sid'], 'd': p['d'], 'shape': t['shape_id']}
        self.seq_of = {}
        self.off = {}
        for rid in self.routes:
            p0, p1 = self.pat.get((rid, 0)), self.pat.get((rid, 1))
            if not p0:
                continue
            for di, p in ((0, p0), (1, p1)):
                if p:
                    for k, s in enumerate(p['seq']):
                        self.seq_of[(rid, s)] = (di, k)
            gap = hav(*self.stops[p0['sid'][-1]], *self.stops[p1['sid'][0]]) if p1 else 0.0
            self.off[rid] = (0.0, p0['d'][-1] + gap, gap)
        # 노선마다 바퀴 좌표 g → 방향 0 출발부터의 시각표 시간(각 방향 첫 차편 기준). 기록이 말이 되는지 볼 때 씀
        self.prof = {}
        for rid in self.off:
            T0 = self.tt[sorted(self.by_rd[(rid, 0)])[0]]
            gs, ts = list(T0['d']), [x - T0['t'][0] for x in T0['t']]
            if (rid, 1) in self.pat:
                T1 = self.tt[sorted(self.by_rd[(rid, 1)])[0]]
                o1, e0 = self.off[rid][1], ts[-1]
                gs += [o1 + x for x in T1['d']]; ts += [e0 + x - T1['t'][0] for x in T1['t']]
            self.prof[rid] = (gs, ts)

    def point(self, rid, g):
        """노선 바퀴 좌표 g(m) → (경도, 위도, 방위각, 방향, 방향 안 거리)"""
        o1 = self.off[rid][1]
        p0 = self.pat[(rid, 0)]
        if g < o1 and (rid, 1) in self.pat and g > p0['d'][-1]:          # 회차 구간: 방향 0 끝 정류소 → 방향 1 첫 정류소 직선
            a = self.stops[p0['sid'][-1]]; b = self.stops[self.pat[(rid, 1)]['sid'][0]]
            f = (g - p0['d'][-1]) / max(1e-9, self.off[rid][2])
            return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, bearing(a, b), 0, p0['d'][-1]
        di = 1 if (rid, 1) in self.pat and g >= o1 else 0
        p = self.pat[(rid, di)]
        s = min(max(g - (o1 if di else 0.0), p['d'][0]), p['d'][-1])
        pts, cum = self.shapes[p['shape']]
        k = min(max(bisect.bisect_right(cum, s) - 1, 0), len(pts) - 2)
        f = 0.0 if cum[k + 1] == cum[k] else (s - cum[k]) / (cum[k + 1] - cum[k])
        a, b = pts[k], pts[k + 1]
        return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, bearing(a, b), di, s


def bearing(a, b):
    y = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2)); x = b[1] - a[1]
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def interp(xs, ys, x):
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    k = bisect.bisect_right(xs, x) - 1
    while k + 1 < len(xs) and xs[k + 1] == xs[k]:
        k += 1
    return ys[k] + (ys[k + 1] - ys[k]) * (x - xs[k]) / (xs[k + 1] - xs[k])


# ---------------- 기록 ----------------
def night_epoch(night):
    return int(dt.datetime(int(night[:4]), int(night[4:6]), int(night[6:8]), tzinfo=KST).timestamp())


def fmt_ts(ts):
    return dt.datetime.fromtimestamp(ts, KST).strftime('%Y-%m-%d %H:%M:%S') if ts else None


class Replay:
    def __init__(self, S, night, logs=LOGS):
        self.S, self.night = S, night
        self.base = night_epoch(night)
        p = os.path.join(logs, f'{night}_밤', f'위치_{night}.csv')
        if not os.path.exists(p):
            raise SystemExit(f'[ERROR] 위치 기록이 없음: {p}')
        self.src = p
        seen = {}
        skip = collections.Counter()
        with open(p, encoding='utf-8-sig') as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            rid = S.rid_of.get(r['route'])
            if rid is None:
                skip['정적 피드에 없는 노선(' + r['route'] + ')'] += 1; continue
            try:
                so = int(r['sectOrd']); tm = dt.datetime.strptime(r['dataTm'], '%Y%m%d%H%M%S').replace(tzinfo=KST)
            except (ValueError, KeyError):
                skip['시각이나 순번을 못 읽음'] += 1; continue
            if (rid, so) not in S.seq_of:
                skip['순번이 노선에 없음'] += 1; continue
            t = int(tm.timestamp()) - self.base
            seen[(r['vehId'], r['route'], t)] = r | {'_t': t, '_rid': rid, '_so': so}
        self.skip = skip
        tracks = collections.defaultdict(list)
        for (veh, rt, t), r in sorted(seen.items(), key=lambda kv: kv[0][2]):
            tracks[(veh, rt)].append(self._obs(r))
        self.tracks = {k: self._clean(v) for k, v in tracks.items()}
        self._ts = {k: [o['t'] for o in v] for k, v in self.tracks.items()}     # state()가 재생 시각마다 씀
        self.t0 = min(v[0]['t'] for v in self.tracks.values())
        self.t1 = max(v[-1]['t'] for v in self.tracks.values())
        self._runs()
        self._match()

    def _obs(self, r):
        S, rid, so = self.S, r['_rid'], r['_so']
        di, k = S.seq_of[(rid, so)]
        p = S.pat[(rid, di)]
        try:
            full, part = float(r['fullSectDist'] or 0), float(r['sectDist'] or 0)
        except ValueError:
            full, part = 0.0, 0.0
        f = min(max(part / full, 0.0), 1.0) if full > 0 else 0.0
        o0, o1, gap = S.off[rid]
        if k + 1 < len(p['d']):
            g = (o1 if di else 0.0) + p['d'][k] + f * (p['d'][k + 1] - p['d'][k])
        elif di == 0 and (rid, 1) in S.pat:
            g = p['d'][k] + f * gap                         # 회차 구간
        else:
            g = (o1 if di else 0.0) + p['d'][k]
        return {'t': r['_t'], 'g': g, 'rid': rid, 'so': so, 'k0': di == 0 and k == 0, 'stop': r.get('stopFlag') == '1',
                'last': r.get('islastyn') == '1', 'full': r.get('isFullFlag') == '1', 'cong': r.get('congetion', '0')}

    def _speed(self, a, b):
        return (b['g'] - a['g']) / max(1, b['t'] - a['t'])

    def _odd(self, a, b):
        """a → b가 말이 안 되게 빠름: V_MAX를 넘거나 시각표 시간의 60%도 안 걸림"""
        if b['rid'] != a['rid'] or b['g'] <= a['g']:
            return False
        gs, ts = self.S.prof[a['rid']]
        need = interp(gs, ts, b['g']) - interp(gs, ts, a['g'])
        return self._speed(a, b) > V_MAX or b['t'] - a['t'] < 0.6 * need

    def _clean(self, obs):
        """방향 0 기점에 찍혔는데 다음 기록과 이어지지 않는 기록(다른 쪽 기점에서 출발하는 차의 운행 전 자리로 보임)은 뺌"""
        keep = []
        for o in reversed(obs):
            if keep and o['k0'] and self._odd(o, keep[-1]):
                self.skip['기점 기록인데 다음 기록과 이어지지 않음'] += 1
                continue
            keep.append(o)
        return keep[::-1]

    def _runs(self):
        """차 기록을 방향 및 바퀴마다 운행으로 나눔"""
        S = self.S
        self.runs = []
        for key, obs in self.tracks.items():
            cur = None
            for o in obs:
                di = 1 if (o['rid'], 1) in S.pat and o['g'] >= S.off[o['rid']][1] else 0
                if cur is None or di != cur['dir'] or o['g'] < cur['obs'][-1]['g'] - 500 or o['t'] - cur['obs'][-1]['t'] > RUN_GAP:
                    cur = {'veh': key[0], 'route': key[1], 'rid': o['rid'], 'dir': di, 'obs': [], 'trip': None, 'cost': None}
                    self.runs.append(cur)
                cur['obs'].append(o); o['run'] = cur

    def _match(self):
        S = self.S
        cand = []
        for ri, run in enumerate(self.runs):
            key = (run['rid'], run['dir'])
            p = S.pat.get(key)
            if not p:
                continue
            o1 = S.off[run['rid']][1] if run['dir'] else 0.0
            pts = [(o['t'], o['g'] - o1) for o in run['obs']]
            use = [x for x in pts if x[1] > p['d'][0] + 1 and x[1] < p['d'][-1] - 1]
            if not use:
                continue                                   # 기점 및 종점에만 있는 운행은 trip을 맞추지 않음
            for tid in S.by_rd[key]:
                T = S.tt[tid]
                if use[-1][0] < T['t'][0] - 1800 or use[0][0] > T['t'][-1] + 1800:
                    continue
                diffs = sorted(abs(t - interp(T['d'], T['t'], d)) for t, d in use)
                c = diffs[len(diffs) // 2]
                if c <= MATCH_MAX:
                    cand.append((c, -len(use), ri, tid))
        used_r, used_t = set(), set()
        for c, _, ri, tid in sorted(cand):
            if ri in used_r or tid in used_t:
                continue
            used_r.add(ri); used_t.add(tid)
            self.runs[ri]['trip'], self.runs[ri]['cost'] = tid, c

    def state(self, t):
        """재생 시각 t(밤 0시 기준 초)의 차마다 상태"""
        S, out = self.S, []
        for key, obs in self.tracks.items():
            i = bisect.bisect_right(self._ts[key], t) - 1
            if i < 0:
                continue
            a = obs[i]; b = obs[i + 1] if i + 1 < len(obs) else None
            if b is not None and b['t'] - a['t'] <= INTERP_MAX and b['g'] >= a['g'] - 30 and b['run']['rid'] == a['run']['rid'] \
                    and (b['run'] is a['run'] or (a['run']['dir'] == 0 and b['run']['dir'] == 1)) and self._speed(a, b) <= V_MAX:
                f = (t - a['t']) / max(1, b['t'] - a['t'])
                g = a['g'] + f * (b['g'] - a['g'])
                spd = max(0.0, self._speed(a, b))
                mode, obs_t = 'interp', t
            elif t - a['t'] <= HOLD_MAX:
                g, spd, mode, obs_t = a['g'], None, 'hold', a['t']
            else:
                continue
            lon, lat, brg, di, s = S.point(a['rid'], g)
            run = a['run'] if (mode == 'hold' or di == a['run']['dir'] or b is None) else b['run']
            out.append({'veh': key[0], 'route': key[1], 'rid': a['rid'], 'dir': di, 's': s, 'g': g, 'lon': lon, 'lat': lat, 'bearing': brg,
                        'speed': spd, 'mode': mode, 'obs_t': obs_t, 'stop': a['stop'] and mode == 'hold', 'last': a['last'],
                        'full': a['full'], 'cong': a['cong'], 'run': run})
        return out

    def feeds(self, t, shift=0):
        """재생 시각 t의 (VehiclePositions, TripUpdates) 피드 dict. shift: 날짜를 옮길 초(하루 단위)"""
        S = self.S
        ep = self.base + t + shift
        sdate = dt.datetime.fromtimestamp(self.base + shift + 12 * 3600, KST).strftime('%Y%m%d')
        hdr = {'gtfs_realtime_version': '2.0', 'incrementality': 0, 'timestamp': ep}
        vp, tu = [], []
        for v in sorted(self.state(t), key=lambda x: (x['route'], x['veh'])):
            p = S.pat[(v['rid'], v['dir'])]
            k = max(0, bisect.bisect_right(p['d'], v['s'] + 1.0) - 1)
            tid = v['run']['trip'] if v['run']['dir'] == v['dir'] else None
            if tid is not None:
                trip = {'trip_id': tid, 'route_id': v['rid'], 'direction_id': v['dir'], 'start_date': sdate, 'schedule_relationship': 0}
            else:
                trip = {'route_id': v['rid'], 'direction_id': v['dir']}
            at_end = k == len(p['seq']) - 1
            if v['stop'] and v['s'] - p['d'][k] < 30 or at_end:
                status, j = 1, k                               # STOPPED_AT
            else:
                status, j = 2, k + 1                           # IN_TRANSIT_TO
            veh = {'id': v['veh'], 'label': v['route'] + (' 막차' if v['last'] else '')}
            pos = {'latitude': v['lat'], 'longitude': v['lon'], 'bearing': round(v['bearing'], 1)}
            if v['speed'] is not None:
                pos['speed'] = round(v['speed'], 2)
            e = {'trip': trip, 'vehicle': veh, 'position': pos, 'current_stop_sequence': p['seq'][j], 'stop_id': p['sid'][j],
                 'current_status': status, 'timestamp': self.base + v['obs_t'] + shift}
            occ = 5 if v['full'] else OCC.get(v['cong'])
            if occ is not None:
                e['occupancy_status'] = occ
            vp.append({'id': f"vp_{v['veh']}", 'vehicle': e})
            if tid is None or at_end:
                continue
            T = S.tt[tid]
            if v['s'] <= T['d'][0] + 1:
                delay = max(0, t - T['t'][0])                  # 기점에서 출발 전: 시각표대로(늦었으면 그만큼)
            else:
                delay = int(round(t - interp(T['d'], T['t'], v['s'])))
            stus = []
            for q in range(k + 1 if status == 2 else k, len(T['seq'])):
                ev = {'delay': delay, 'time': self.base + shift + T['t'][q] + delay}
                stus.append({'stop_sequence': T['seq'][q], 'stop_id': T['sid'][q], 'arrival': ev, 'departure': dict(ev)})
            tu.append({'id': f'tu_{tid}', 'trip_update': {'trip': trip, 'vehicle': veh, 'stop_time_update': stus, 'timestamp': ep, 'delay': delay}})
        return {'header': hdr, 'entity': vp}, {'header': dict(hdr), 'entity': tu}


def hms(v):
    v = int(round(v))
    return f'{v // 3600:02d}:{v % 3600 // 60:02d}:{v % 60:02d}'


def parse_at(s):
    p = [int(x) for x in s.split(':')]
    h, m, sec = p[0], p[1], (p[2] if len(p) > 2 else 0)
    return (h + 24 if h < 12 else h) * 3600 + m * 60 + sec


def readable(feed):
    """사람이 보기 쉽게: 시각 숫자 옆에 한국 시각"""
    d = canon(feed)
    d['header']['timestamp_kst'] = fmt_ts(d['header'].get('timestamp'))
    return d


# ---------------- 다른 프로그램(시연 서버)에서 부르기 ----------------
_CACHE, _CLOCK = {}, threading.Lock()
KINDS = {'vehicle_positions': 'vp', 'vp': 'vp', 'trip_updates': 'tu', 'tu': 'tu', 'feed': 'all', 'all': 'all'}


def nights(logs=LOGS):
    """위치 기록이 있는 밤(YYYYMMDD) 목록"""
    return sorted(x[:8] for x in os.listdir(logs) if x.endswith('_밤') and os.path.exists(os.path.join(logs, x, f'위치_{x[:8]}.csv')))


def get_replay(night, gtfs=GTFS, logs=LOGS):
    """밤 하나의 Replay. 처음 한 번 만들고(1~2초) 그 뒤는 저장해 둔 것을 씀. 정적 피드 파일이 바뀌면 다시 만듦. .t0, .t1 = 기록 처음과 끝(밤 0시 기준 초)"""
    g = os.path.abspath(gtfs)
    mt = os.path.getmtime(g)
    with _CLOCK:
        S = _CACHE.get(('S', g, mt))
        if S is None:
            S = _CACHE[('S', g, mt)] = Static(g)
        key = ('R', night, g, mt, os.path.abspath(logs))
        R = _CACHE.get(key)
        if R is None:
            R = _CACHE[key] = Replay(S, night, logs)
    return R


def service_day(now=None):
    """지금(한국 시각)이 속한 운행일 YYYYMMDD: 12시 전은 앞날"""
    return ((now or dt.datetime.now(KST)) - dt.timedelta(hours=12)).strftime('%Y%m%d')


def resolve_at(R, at):
    """at → 밤 0시 기준 초. 'HH:MM', 'HH:MM:SS'(12시 전은 다음 날 새벽), 초(int), 'now'(지금 시각을 그 밤 기록 범위 안으로) 가운데 하나"""
    if at == 'now':
        now = dt.datetime.now(KST)
        sd = service_day(now)
        t = (now - dt.datetime(int(sd[:4]), int(sd[4:6]), int(sd[6:]), tzinfo=KST)).total_seconds()
        return int(min(max(t, R.t0), R.t1))
    return parse_at(at) if isinstance(at, str) else int(at)


def feed_message(night, at, kind='feed', date=None, gtfs=GTFS, logs=LOGS):
    """build_feed와 같은 피드를 dict로(인코딩 전)"""
    k = KINDS.get(kind)
    if k is None:
        raise ValueError(f'kind는 {sorted(KINDS)} 가운데 하나')
    R = get_replay(night, gtfs, logs)
    t = resolve_at(R, at)
    if date == 'today':
        date = service_day()
    shift = 0
    if date:
        shift = (dt.date(int(date[:4]), int(date[4:6]), int(date[6:])) - dt.date(int(night[:4]), int(night[4:6]), int(night[6:]))).days * 86400
    vp, tu = R.feeds(t, shift)
    return vp if k == 'vp' else tu if k == 'tu' else {'header': vp['header'], 'entity': vp['entity'] + tu['entity']}


def build_feed(night, at, kind='feed', date=None, gtfs=GTFS, logs=LOGS):
    """밤 night(YYYYMMDD) 위치 기록을 at 시각으로 재생한 GTFS-Realtime 피드(protobuf 바이트).
    kind: 'vehicle_positions', 'trip_updates', 'feed'(둘 합침) 가운데 하나. at: resolve_at 참고.
    date: 피드 날짜(start_date 및 시각)를 이 운행일(YYYYMMDD)로 옮김. None이면 기록한 밤 그대로, 'today'면 지금 운행일."""
    return encode_feed(feed_message(night, at, kind, date, gtfs, logs))


# ---------------- 명령 ----------------
def cmd_snap(a, R):
    t = parse_at(a.at)
    out = a.out or os.path.join(PROJ, '03_결과물', '3단계_GTFS', '실시간_예시', f'{a.night}_{a.at.replace(":", "")}')
    os.makedirs(out, exist_ok=True)
    shift = day_shift(a, R)
    for name, F in zip(('vehicle_positions', 'trip_updates'), R.feeds(t, shift)):
        raw = encode_feed(F)
        open(os.path.join(out, name + '.pb'), 'wb').write(raw)
        json.dump(readable(decode_feed(raw)), open(os.path.join(out, name + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f'{name}: 항목 {len(F["entity"])}, {len(raw)}B → {os.path.join(out, name + ".pb")}')
    summary(R)


def summary(R):
    m = [r for r in R.runs if r['trip']]
    cs = sorted(r['cost'] / 60 for r in m)
    print(f"밤 {R.night}: 기록 {fmt_ts(R.base + R.t0)} ~ {fmt_ts(R.base + R.t1)}, 차 {len(R.tracks)}, 운행 {len(R.runs)}, trip과 짝 {len(m)} "
          f"(비용 중앙값 {cs[len(cs) // 2]:.1f}분, 90% {cs[int(len(cs) * 0.9)]:.1f}분), 짝 없는 운행 {len(R.runs) - len(m)}, 뺀 기록 {dict(R.skip)}" if cs else '짝 없음')


def day_shift(a, R):
    if not getattr(a, 'date', None):
        return 0
    d = dt.date(int(a.date[:4]), int(a.date[4:6]), int(a.date[6:]))
    n = dt.date(int(R.night[:4]), int(R.night[4:6]), int(R.night[6:]))
    return (d - n).days * 86400


def cmd_serve(a, R):
    t_start = parse_at(a.at) if a.at else R.t0
    if a.live:                                         # 오늘 밤(12시 전이면 어젯밤) 날짜로 옮기고, 밤 시간이면 지금 시각부터
        now = dt.datetime.now(KST)
        svc = (now - dt.timedelta(hours=12)).date()
        a.date = svc.strftime('%Y%m%d')
        if not a.at:
            t_start = int(min(max((now - dt.datetime(svc.year, svc.month, svc.day, tzinfo=KST)).total_seconds(), R.t0), R.t1))
    shift = day_shift(a, R)
    wall0 = time.time()
    cache, lock = {}, threading.Lock()
    span = max(1, R.t1 + HOLD_MAX - t_start)

    def now_t():
        step = int((time.time() - wall0) // a.interval)
        adv = step * a.interval * a.speed
        if a.loop:
            adv %= span
        else:
            adv = min(adv, span)
        return int(t_start + adv), step

    def get():
        t, step = now_t()
        with lock:
            if cache.get('step') != step:
                vp, tu = R.feeds(t, shift)
                both = {'header': vp['header'], 'entity': vp['entity'] + tu['entity']}
                cache.clear()
                cache.update(step=step, t=t, vp=encode_feed(vp), tu=encode_feed(tu), both=encode_feed(both), n=(len(vp['entity']), len(tu['entity'])))
            return dict(cache)

    gz = open(R.S.path, 'rb').read()

    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(body)))
            self.send_header('Access-Control-Allow-Origin', '*'); self.send_header('Cache-Control', 'no-store')
            self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            path = self.path.split('?')[0].rstrip('/') or '/'
            c = get()
            pb = {'/vehicle_positions': c['vp'], '/trip_updates': c['tu'], '/feed': c['both']}
            base = path.rsplit('.', 1)[0]
            if path.endswith('.pb') and base in pb:
                return self._send(200, pb[base], 'application/x-protobuf')
            if path.endswith('.json') and base in pb:
                return self._send(200, json.dumps(readable(decode_feed(pb[base])), ensure_ascii=False, indent=1).encode('utf-8'), 'application/json; charset=utf-8')
            if path == '/status.json':
                st = {'night': R.night, 'replay_time': hms(c['t']), 'replay_epoch_kst': fmt_ts(R.base + c['t'] + shift), 'step': c['step'],
                      'interval_s': a.interval, 'speed': a.speed, 'loop': a.loop, 'vehicles': c['n'][0], 'trip_updates': c['n'][1],
                      'source': os.path.relpath(R.src, PROJ), 'gtfs': os.path.relpath(R.S.path, PROJ)}
                return self._send(200, json.dumps(st, ensure_ascii=False, indent=1).encode('utf-8'), 'application/json; charset=utf-8')
            if path == '/gtfs.zip':
                return self._send(200, gz, 'application/zip')
            if path == '/':
                txt = ('올빼미랩 N버스 GTFS-Realtime 재생(기록 다시 틀기, 실시간 아님)\n'
                       '/vehicle_positions.pb  /trip_updates.pb  /feed.pb  (.json은 읽기용)\n/status.json  /gtfs.zip\n')
                return self._send(200, txt.encode('utf-8'), 'text/plain; charset=utf-8')
            return self._send(404, b'not found', 'text/plain')

        def log_message(self, *x):
            pass

    class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = False

    srv = Srv(('127.0.0.1', a.port), H)
    summary(R)
    sys.stdout.flush()
    print(f'재생 서버: http://127.0.0.1:{a.port}/  (밤 {R.night}, {hms(t_start)}부터 {a.interval}초마다 {a.interval * a.speed:g}초씩, '
          f'피드 날짜 {fmt_ts(R.base + shift)[:10]}, 끝내기 Ctrl+C)', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('snap', 'serve'):
        p = sub.add_parser(name)
        p.add_argument('--night', required=True, help='YYYYMMDD(밤 폴더 <날짜>_밤)')
        p.add_argument('--gtfs', default=GTFS)
        p.add_argument('--logs', default=LOGS)
        p.add_argument('--date', default=None, help='피드 날짜를 이 운행일(YYYYMMDD)로 옮김(시각은 그대로)')
        if name == 'snap':
            p.add_argument('--at', required=True, help='HH:MM(12시 전은 다음 날 새벽)')
            p.add_argument('--out', default=None)
        if name == 'serve':
            p.add_argument('--at', default=None)
            p.add_argument('--speed', type=float, default=1.0)
            p.add_argument('--interval', type=int, default=30)
            p.add_argument('--port', type=int, default=8797)
            p.add_argument('--loop', action='store_true')
            p.add_argument('--live', action='store_true', help='날짜를 오늘 밤으로 옮기고(밤 시간이면) 지금 시각부터 틀기')
    p = sub.add_parser('decode')
    p.add_argument('pb')
    a = ap.parse_args()
    if a.cmd == 'decode':
        print(json.dumps(readable(decode_feed(open(a.pb, 'rb').read())), ensure_ascii=False, indent=1))
        return
    R = Replay(Static(a.gtfs), a.night, a.logs)
    if a.cmd == 'snap':
        cmd_snap(a, R)
    else:
        cmd_serve(a, R)


if __name__ == '__main__':
    main()
