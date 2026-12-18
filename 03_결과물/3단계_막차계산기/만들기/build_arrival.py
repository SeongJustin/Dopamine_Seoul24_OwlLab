# N버스 실측 보정 도착 시각 범위(arrival_range.json) 및 정류소 첫 통과(first_pass.json): 막차계산기 js/arrival.js가 씀
# 사용: python build_arrival.py [2단계 자료 폴더] [출력 폴더]
#   기본: <프로젝트>/02_가공데이터/2단계_최적화_운행일, ../data   (프로젝트 폴더는 환경 변수 PROJ로 바꿈). Python(numpy, pandas 및 pyarrow), 몇 초.
# 앱 시각표와 같은 계산: prep_nbus_trips.py를 그대로 돌려(출력은 임시 폴더) 밤 유형별 현행안 운행, 계획 통과 시각(PLAN), 방향 안 차편 순번(RANK) 및
#   로거 운행 짝(MATCH)을 얻고, 그 출력이 data/transit.json.gz의 N버스 차편과 같은지 먼저 봄(다르면 멈춤: 앱 자료와 2단계 자료가 어긋난 것).
#   방향의 정류소는 prep의 dir_stops(방향 1 맨 앞 회차 정류소가 있는 노선은 그 칸 포함: transit.json과 같은 순서).
# 도착 범위(arrival_range.json):
#   - 로거 밤(trips_<밤>.csv 및 pass_<밤>.parquet: 위치 기록을 차량별로 이은 정류소 통과 시각, 11/27~12/8 12밤)의 실제 운행을
#     그 밤 유형의 현행안 운행에 기점 및 출발 시각으로 짝지음(순서를 지키는 짝, 짝이 없으면 6분 벌점).
#   - 짝지은 운행의 (정류소 통과 − 앱 시각)을 앱 차편 × 구간(방향 안 정류소 5개씩)마다 모아 10, 50 및 90% 값(분: 10%는 내림, 90%는 올림)과
#     기록된 밤 수를 적음. 그 운행이 앱 방향 시각표에서 몇 번째 차편인지는 prep_nbus_trips.py의 RANK(방향 첫 정류소 시각 순).
#     방향 1 맨 앞 회차 정류소 칸은 표본에서 뺌(로거의 그 순번 통과는 방향 0 끝에 닿은 시각: 쉬는 시간 전).
#     기록된 밤이 4개보다 적은 칸은 0(화면에 보이지 않음). 11/26 밤은 00:12~02:56만 기록돼 2단계 통과 자료에 없어 쓰지 않음.
# 첫 통과(first_pass.json): 노선, 방향 및 정류소마다
#   app = 앱 시각표(평일 및 휴일전날 평균)의 첫 차편, wd 및 he = 밤 유형별 현행안 계획의 첫 통과(양쪽 기점 출발을 모두 넣음),
#   obs_wd 및 obs_he = 로거 위치 기록의 첫 통과(scripts/firstpass_logger.py 엄격 규칙: 23:05 전에 기록을 시작한 밤만) 중앙값과 밤 수.
#     반대쪽 끝에서 떠나기 전 순번 1로 찍힌 대기 기록(바로 다음 기록이 방향 1 시작 순번 −6~+16: 위치도 순번 1 정류소 그대로인 API 자리값)은
#     묶음째 뺌(firstpass_logger는 그 묶음의 마지막 하나만 뺌: 공용 파일이라 여기서 _tracks를 감쌈). 방향 1 맨 앞 회차 정류소 줄의 obs는
#     방향 0 마지막 줄과 같은 순번 값(로거는 방향을 가리지 못함),
#   api = 정류소 API 첫차 예정(N버스_정류소_시각표.csv 첫차예정_API: 반대쪽 기점에서 출발한 차를 빠뜨림),
#   first_wd 및 first_he = 화면에 쓰는 '첫 통과(양쪽 기점 반영)': 계획과 로거 가운데 이른 쪽
#   (회차 정류소에서 떠나는 차처럼 계획 모형이 다음 정류소에서 출발시키는 경우도 로거로 잡힘. 예: N13 복정역환승센터).
# 시각은 모두 초(앞날 0시 기준: 자정 넘으면 86400 넘음, transit.json과 같음). 빈 값은 null.
import contextlib, csv, gzip, io, json, math, os, runpy, statistics, sys, tempfile, time, collections
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))
DATA = sys.argv[1] if len(sys.argv) > 1 else os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')
OUTD = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, '..', 'data')
STOPS_CSV = os.path.join(PROJ, '02_가공데이터', '막차계산기', 'N버스_정류소_시각표.csv')
SEG = 5                 # 구간 = 방향 안 정류소 5개
MIN_NIGHTS = 4          # 도착 범위를 적는 가장 적은 밤 수
FP_START_MAX = 23 * 3600 + 300    # 첫 통과는 23:05 전에 기록을 시작한 밤만

# ── 앱 시각표와 같은 계산(prep_nbus_trips.py) ──
prep = os.path.join(HERE, 'prep_nbus_trips.py')
argv0 = sys.argv
with tempfile.TemporaryDirectory(prefix='owl_arrival_') as td:
    tmp_out = os.path.join(td, 'nbus_trips.json')
    sys.argv = [prep, DATA, tmp_out]
    with contextlib.redirect_stdout(io.StringIO()):
        G = runpy.run_path(prep, run_name='__main__')
    with open(tmp_out, encoding='utf-8') as f:
        mine = json.load(f)
sys.argv = argv0
sim, NT, nights, ntype_of = G['sim'], G['NT'], G['nights'], G['ntype_of']
PLAN, RANK, MATCH, LOGS, dir_stops, turn_on = G['PLAN'], G['RANK'], G['MATCH'], G['LOGS'], G['dir_stops'], G['turn_on']
R = sim.R
TR = json.load(gzip.open(os.path.join(HERE, '..', 'data', 'transit.json.gz'), 'rt', encoding='utf-8'))
APP = {r['id']: r for r in TR['routes'] if r['mode'] == 'nbus'}
for rt, v in mine['노선'].items():
    for di, d in enumerate(v['방향']):
        if d['차편'] != APP[f'{rt}-{di}']['trips']:
            sys.exit(f'[ERROR] {rt}-{di}: prep_nbus_trips.py로 다시 낸 차편이 transit.json.gz와 다름: 앱 N버스 시각표를 먼저 다시 만드세요')
csv_rows = collections.defaultdict(list)
for r in csv.DictReader(open(STOPS_CSV, encoding='utf-8-sig')):
    csv_rows[r['노선']].append(r)
for rt in csv_rows:
    csv_rows[rt].sort(key=lambda r: int(r['순번']))


# ── 로거 밤: 실제 운행 ↔ 현행안 운행(prep의 MATCH), (통과 − 앱 시각) 모으기 ──
samp = collections.defaultdict(list)      # (노선-방향, 차편, 구간) → [(밤, 분)]
stat = collections.Counter(G['MATCH_STAT'])
dep_diff = []
for n in nights:
    nt = ntype_of(n)
    OBS = LOGS[n][1]
    for rt, ri, veh, cyc, dd in MATCH[n]:
        dep_diff.append(dd)
        obs = OBS.get((rt, veh, cyc))
        if not obs:
            continue
        for di in (0, 1):
            j = RANK[(nt, rt, di)][ri]
            trip = APP[f'{rt}-{di}']['trips'][j]
            for i, st in enumerate(dir_stops(rt, di)):
                if i == 0 and turn_on(rt, di):                           # 회차 정류소 칸: 로거는 방향 0 끝에 닿은 시각
                    continue
                t = obs.get(st + 1)
                if t is None:
                    continue
                samp[(f'{rt}-{di}', j, i // SEG)].append((n, (86400 + 60.0 * t - trip[i]) / 60.0))
                stat['samples'] += 1

out_r, cells, kept, mids = {}, 0, 0, collections.defaultdict(list)
for rid, r in APP.items():
    rt, di = rid.split('-')[0], int(rid.split('-')[1])
    rows = [csv_rows[rt][st] for st in dir_stops(rt, di)]
    if len(rows) != len(r['stops']):
        sys.exit(f'[ERROR] {rid}: 정류소 수가 transit.json과 다름')
    stops = []
    for k, s in enumerate(r['stops']):
        st = TR['stops'][s]
        if st[4] != rows[k]['ARS']:
            sys.exit(f'[ERROR] {rid} {k}: ARS가 정류소 시각표와 다름 ({st[4]}, {rows[k]["ARS"]})')
        stops.append([st[1], st[2], st[4], rows[k]['정류소ID']])
    nseg = (len(stops) + SEG - 1) // SEG
    tt, qq = [], []
    for j, trip in enumerate(r['trips']):
        tt.append([trip[0]] + [trip[i] - trip[i - 1] for i in range(1, len(trip))])
        row = []
        for g in range(nseg):
            v = samp.get((rid, j, g), [])
            nn = len({x[0] for x in v})
            cells += 1
            if nn < MIN_NIGHTS:
                row.append(0)
                continue
            d = np.array([x[1] for x in v])
            lo, mid, hi = np.percentile(d, [10, 50, 90])
            row.append([int(math.floor(lo)), int(round(mid)), int(math.ceil(hi)), nn])
            kept += 1
            mids[rt].append(mid)
        qq.append(row)
    out_r[rid] = {'line': rt, 'dir': r['dir'], 'stops': stops, 'trips': tt, 'q': qq}

made = time.strftime('%Y-%m-%d %H:%M')
src_nights = [f'{n[4:6]}/{n[6:]}' for n in nights]
arr = {'v': 1, 'made': made, 'seg': SEG, 'minNights': MIN_NIGHTS, 'nights': nights,
       'note': (f'N버스 로거 {len(nights)}밤({src_nights[0]}~{src_nights[-1]} 밤, 위치 기록을 이은 정류소 통과 시각)과 앱 시각표의 차이. '
                'routes[노선-방향]: stops = [경도, 위도, ARS, 정류소ID](transit.json과 같은 순서), '
                'trips = 차편마다 앱 시각(초, transit.json과 같음): 첫 값은 첫 정류소 시각, 다음 값부터는 앞 정류소와의 차, '
                'q = 차편 × 구간마다 [10%(내림), 50%, 90%(올림) 분(실제 − 앱), 기록된 밤 수]: 0은 기록이 모자람. '
                '방향 1 맨 앞이 회차 정류소인 노선은 그 칸을 표본에서 뺌(로거의 그 순번 통과는 방향 0 끝에 닿은 시각: 그 칸이 든 구간은 뒤 정류소 표본으로 셈)'),
       'routes': out_r}
json.dump(arr, open(os.path.join(OUTD, 'arrival_range.json.tmp'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
os.replace(os.path.join(OUTD, 'arrival_range.json.tmp'), os.path.join(OUTD, 'arrival_range.json'))

# ── 첫 통과 ──
sys.path.insert(0, os.path.join(PROJ, 'scripts'))
import firstpass_logger as FPL   # noqa: E402
STARTS = FPL.direction_starts([r for rs in csv_rows.values() for r in rs])
FP0 = FPL.first_pass(PROJ, starts=STARTS)                    # 감싸기 전(대조용)
_tracks0, SEQ1 = FPL._tracks, collections.Counter()


def _tracks_seq1(path):
    '''반대쪽 끝에서 떠나기 전 순번 1로 찍힌 대기 기록 묶음(바로 다음 기록이 방향 1 시작 순번 −6~+16)을 뺌'''
    tr, t_lo, t_hi = _tracks0(path)
    for key, pts in tr.items():
        st = STARTS.get(key[0]) or []
        if len(st) < 2:
            continue
        pts.sort()
        keep, i = [], 0
        while i < len(pts):
            if pts[i][1] == 1:
                j = i
                while j + 1 < len(pts) and pts[j + 1][1] == 1:
                    j += 1
                if j + 1 < len(pts) and st[1] - 6 <= pts[j + 1][1] <= st[1] + 16:
                    SEQ1[os.path.basename(path)] += j - i + 1
                    i = j + 1
                    continue
            keep.append(pts[i])
            i += 1
        tr[key] = keep
    return tr, t_lo, t_hi


FPL._tracks = _tracks_seq1
FP = FPL.first_pass(PROJ, starts=STARTS)
FPL._tracks = _tracks0
fp_diff = [(n, k, FP0[n]['first'].get(k), FP[n]['first'].get(k)) for n in FP for k in set(FP[n]['first']) | set(FP0[n]['first'])
           if FP0[n]['first'].get(k) != FP[n]['first'].get(k)]
fp_n = {n: v for n, v in FP.items() if v['start'] is not None and v['start'] <= FP_START_MAX}
fp_skip = sorted(set(FP) - set(fp_n))
nt_key = {'평일': 'wd', '휴일전날': 'he'}


def tsec(s):
    s = (s or '').strip()
    if ':' not in s:
        return None
    h, m = s.split(':')[:2]
    return int(h) * 3600 + int(m) * 60 + (86400 if int(h) < 12 else 0)


COLS = ['sid', 'ars', 'name', 'seq', 'app', 'wd', 'he', 'obs_wd', 'obs_he', 'api', 'first_wd', 'first_he']
fp_routes, chk = {}, []
for rt in sorted(R, key=lambda x: int(x[1:])):
    ds = []
    for di in (0, 1):
        app_trips = APP[f'{rt}-{di}']['trips']
        rows = []
        for i, st in enumerate(dir_stops(rt, di)):
            c = csv_rows[rt][st]
            seq = st + 1
            row = {'sid': c['정류소ID'], 'ars': c['ARS'], 'name': c['정류소명'], 'seq': seq, 'app': min(t[i] for t in app_trips)}
            for nt in NT:
                k = nt_key[nt]
                row[k] = int(round(86400 + 60 * min(pr[di][i] for pr in PLAN[(nt, rt)])))
                v = [fp_n[n]['first'][(rt, seq)] for n in fp_n if ntype_of(n) == nt and (rt, seq) in fp_n[n]['first']]
                row['obs_' + k] = [int(statistics.median(v)), len(v)] if v else None
            row['api'] = tsec(c.get('첫차예정_API'))
            for k in ('wd', 'he'):
                o = row['obs_' + k]
                row['first_' + k] = min(row[k], o[0]) if o else row[k]
            rows.append([row[k] for k in COLS])
            chk.append((rt, di, i, row))
        ds.append({'dir': di, 'to': APP[f'{rt}-{di}']['dir'], 'rows': rows})
    fp_routes[rt] = ds
fp = {'v': 1, 'made': made,
      'note': ('정류소 첫 통과(양쪽 기점 반영). routes[노선] = 방향마다 {dir: transit.json 방향 번호(노선-방향), to: 방면, rows: 정류소 순서대로 cols 값}. '
               '시각은 초(앞날 0시 기준, 자정 넘으면 86400 넘음). sid = 정류소ID, ars = 정류소 번호, seq = 노선 순번, '
               'app = 앱 시각표(평일과 휴일전날 평균) 첫 차편, wd와 he = 밤 유형별 현행안 계획 첫 통과(양쪽 기점 출발), '
               f'obs_wd와 obs_he = 로거 위치 기록 첫 통과 [중앙값, 밤 수](약 8분 간격 기록이라 늦게 잡히는 쪽, {len(fp_n)}밤), '
               'api = 정류소 API 첫차 예정(반대쪽 기점 출발 차를 빠뜨림), first_wd와 first_he = 계획과 로거 가운데 이른 쪽(화면에 씀). '
               'wd = 평일 밤(다음 날이 평일), he = 휴일 전날 밤(다음 날이 토, 일, 공휴일). '
               '방향 1 맨 앞이 회차 정류소인 노선(transit.json과 같음)은 그 줄의 seq와 obs가 방향 0 마지막 줄과 같음(로거는 방향을 가리지 못함). '
               '반대쪽 끝에서 떠나기 전 순번 1로 찍힌 대기 기록은 뺌'),
      'cols': COLS, 'nights': sorted(fp_n), 'routes': fp_routes}
json.dump(fp, open(os.path.join(OUTD, 'first_pass.json.tmp'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
os.replace(os.path.join(OUTD, 'first_pass.json.tmp'), os.path.join(OUTD, 'first_pass.json'))

# ── 찍기 ──
hm = lambda s: '-' if s is None else f'{int(s) // 3600 % 24:02d}:{int(s) % 3600 // 60:02d}'
dd = np.array(dep_diff)
allv = np.array([x[1] for v in samp.values() for x in v])
print(f'로거 {len(nights)}밤 {nights[0]}~{nights[-1]}, 계획 운행 {stat["plan_runs"]}, 실제 운행(기점 출발) {stat["actual"]}, 짝 {stat["paired"]}, 통과 표본 {stat["samples"]:,}')
print('기점 출발 차(실제 − 현행안, 분) 5/50/95%:', np.percentile(dd, [5, 50, 95]).round(1).tolist())
print('정류소 통과 차(실제 − 앱, 분) 10/50/90%:', np.percentile(allv, [10, 50, 90]).round(1).tolist())
print(f'차편 × 구간 칸 {cells:,}개 중 {kept:,}개({kept / cells * 100:.1f}%)에 범위 적음(밤 {MIN_NIGHTS}개 이상)')
print('노선별 칸 가운데 값(50%)의 중앙값(분):', {rt: round(float(np.median(v)), 1) for rt, v in sorted(mids.items(), key=lambda z: int(z[0][1:]))})
late_trips = {}
for rid, r in out_r.items():
    js = [j for j, row in enumerate(r['q']) if sum(1 for c in row if c) >= len(row) / 2 and np.median([c[1] for c in row if c]) >= 8]
    if js:
        late_trips[rid] = [f"{hm(r['trips'][j][0])}(+{int(np.median([c[1] for c in r['q'][j] if c]))}분)" for j in js]
print('기록이 앱보다 8분 넘게 늦은 차편(구간 가운데 값의 중앙값, 첫 정류소 앱 시각):', late_trips)
print('첫 통과 로거 밤:', len(fp_n), '(뺀 밤', fp_skip, ')')
print(f'순번 1 대기 기록 뺌: {sum(SEQ1.values())}개(밤마다 {dict(sorted((k[3:11], v) for k, v in SEQ1.items()))}) → 바뀐 (밤, 노선, 순번) 첫 통과 {len(fp_diff)}개',
      [(n, k[0], k[1], hm(a), hm(b)) for n, k, a, b in sorted(fp_diff, key=lambda z: (z[0], z[1]))[:12]])
print('회차 정류소에서 타기(방향 1 맨 앞):', [rt for rt in sorted(R, key=lambda x: int(x[1:])) if turn_on(rt, 1)])
for rt, di, i, row in chk:
    if (rt, row['seq']) in {('N15', 76), ('N15', 77), ('N13', 77), ('N13', 78), ('N37', 1), ('N73', 1)}:
        print(f"  {rt} 순번 {row['seq']} {row['name']}({row['ars']}) 방향{di}: 앱 {hm(row['app'])}, 계획 평일 {hm(row['wd'])} 휴일전날 {hm(row['he'])}, "
              f"로거 평일 {hm(row['obs_wd'][0]) if row['obs_wd'] else '-'} 휴일전날 {hm(row['obs_he'][0]) if row['obs_he'] else '-'}, API {hm(row['api'])} → "
              f"첫 통과 {hm(row['first_wd'])} / {hm(row['first_he'])}")
late = [(rt, row['seq'], row['name'], (row['api'] - row['first_wd']) / 60) for rt, di, i, row in chk if row['api'] and row['api'] - row['first_wd'] >= 1800]
print(f'API 첫차가 첫 통과보다 30분 넘게 늦은 정류소 {len(late)}곳:', [(a, b, c, round(d)) for a, b, c, d in sorted(late, key=lambda z: -z[3])[:12]])
# 앱 경로 계산보다 로거가 20분 넘게 이르게 본 정류소: 회차 정류소에서 떠나는 차를 앱이 다음 정류소(방향 1 첫 정류소)부터 태우는 곳
early = [(rt, di, i, row) for rt, di, i, row in chk
         if any(o and row['app'] - o[0] >= 1200 for o in (row['obs_wd'], row['obs_he']))]
for rt, di, i, row in early:
    o = min(x[0] for x in (row['obs_wd'], row['obs_he']) if x)
    print(f"  앱보다 로거 첫 통과가 이른 곳: {rt} 방향{di} 순번 {row['seq']} {row['name']}({row['ars']}): 앱 {hm(row['app'])}, 로거 {hm(o)}")
for f in ('arrival_range.json', 'first_pass.json'):
    print('→', os.path.join(OUTD, f), round(os.path.getsize(os.path.join(OUTD, f)) / 1e3), 'KB')
