# 막차계산기 transit.json에 새벽동행 자율주행 버스(새벽A148, A160, A504, A741, 평일 03:30쯤 출발해 왕복 1회)를 넣음
# 사용: python patch_transit_dawn.py <지금 transit.json.gz(반딧불이까지 넣은 버전)> <새 transit.json.gz> <자율주행_경유정류소 csv> <자율주행_기본정보 csv> <자율주행_경로좌표 csv>
#   csv: 서울시 노선정보조회 API(공공데이터포털 15000193)로 받은 01_원천데이터/노선정류소/data.go.kr-15000193_자율주행_*.csv
# - 시각: 정류소마다 API 예정 시각(beginTm, 분 단위)과, 노선 첫차 시각(firstBusTm)에 출발을 맞춘 시각(정류소 사이 간격은 API 예정 시각 그대로,
#   첫 정류소 → 둘째 정류소는 거리 ÷ 구간 속도)이 몇 분 어긋남(A741은 API 둘째 정류소가 첫차보다 이름). 둘 중 타는 시각은 이른 쪽,
#   내리는 시각은 늦은 쪽으로 둠: 한 번뿐인 차를 놓치지 않게.
# - 요일: 평일 아침에만 다님(서울시 발표). 막차계산기는 자정~04시를 앞날 운행일(+24시간)로 셈하므로 앞날 밤 운행일 '평일' 및 '휴일'(일요일 밤)에
#   +86400초로 넣고, 다음 날 아침이 평일이 아닌 밤(금요일 밤 및 공휴일 앞 밤)은 앱이 엔진에 dawn: false를 넘겨 막음(engine.js DAWN).
# - 정류소는 지금 버전의 같은 ARS 정류소를 씀(정류소 수가 바뀌면 택시 및 따릉이 자료를 다시 만들어야 하므로 새로 만들지 않음: 못 맞추면 멈춤).
# - 방향 둘: 'direction'이 바뀌는 곳에서 나눔(돌아오는 방향 맨 앞에 회차 정류소). 노선 모양은 경로좌표로 build_transit.py와 같은 맞춤.
import ast, collections, csv, gzip, json, math, os, sys
import numpy as np

OLD, OUT, STOPCSV, INFOCSV, PATHCSV = sys.argv[1:6]
HERE = os.path.dirname(os.path.abspath(__file__))
COLOR = '#7A4FD6'
DAYS = ('평일', '휴일')


def shape_funcs():
    tree = ast.parse(open(os.path.join(HERE, 'build_transit.py'), encoding='utf-8').read())
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith('sh_'):
            keep.append(node)
        elif isinstance(node, ast.Assign):
            names = [e.id for t in node.targets for e in (t.elts if isinstance(t, ast.Tuple) else [t]) if isinstance(e, ast.Name)]
            if names and all(x.startswith('SH_') for x in names):
                keep.append(node)
    ns = {'math': math, 'np': np, 'collections': collections}
    exec(compile(ast.Module(body=keep, type_ignores=[]), 'build_transit.py', 'exec'), ns)
    return ns


def hm2s(s):
    s = (s or '').strip()
    if ':' not in s or s == ':':
        return None
    h, m = s.split(':')[:2]
    return int(h) * 3600 + int(m) * 60


raw = open(OLD, 'rb').read()
T = json.loads(gzip.decompress(raw))
if any(r.get('mode') == 'abus' for r in T['routes']):
    sys.exit('[ERROR] 이미 자율주행 노선이 들어 있는 버전: 넣기 전 버전을 넣을 것')
byars = collections.defaultdict(list)
for i, s in enumerate(T['stops']):
    if s[3] in (1, 2):
        byars[str(s[4])].append(i)
info = {r['노선']: r for r in csv.DictReader(open(INFOCSV, encoding='utf-8-sig'))}
stops = collections.defaultdict(list)
for r in csv.DictReader(open(STOPCSV, encoding='utf-8-sig')):
    stops[r['노선']].append(r)
paths = collections.defaultdict(list)
for r in csv.DictReader(open(PATHCSV, encoding='utf-8-sig')):
    paths[r['노선']].append((int(r['순번']), float(r['gpsX']), float(r['gpsY'])))
F = shape_funcs()
new, notes = [], []
for line in sorted(stops):
    rs = sorted(stops[line], key=lambda r: int(r['seq']))
    assert [int(r['seq']) for r in rs] == list(range(1, len(rs) + 1)), line
    t0 = hm2s(info[line]['firstBusTm'][8:10] + ':' + info[line]['firstBusTm'][10:12])   # 'YYYYMMDDHHMMSS'
    api = [hm2s(r['beginTm']) for r in rs]
    if api[0] is None:                                    # 첫 정류소는 비어 있음 → 둘째 정류소 − 거리 ÷ 구간 속도(15~60km/h로 자름)
        v = min(60, max(15, float(rs[1]['sectSpd'] or 25))) / 3.6
        api[0] = api[1] - int(round(float(rs[1]['fullSectDist']) / v / 60)) * 60
    if any(a is None for a in api):
        sys.exit(f'[ERROR] {line}: 비어 있는 예정 시각 {[r["seq"] for r, a in zip(rs, api) if a is None][:5]}')
    anch = [t0 + (a - api[0]) for a in api]               # 첫차 시각에 출발을 맞춘 시각
    dep = [min(a, b) for a, b in zip(api, anch)]
    arr = [max(a, b) for a, b in zip(api, anch)]
    for k in range(1, len(rs)):                           # 줄지 않게
        dep[k] = max(dep[k], dep[k - 1]); arr[k] = max(arr[k], arr[k - 1], dep[k])
    sidx = []
    for r in rs:
        c = byars.get(r['arsId'])
        if not c:
            sys.exit(f"[ERROR] {line} 순번 {r['seq']} {r['stationNm']}({r['arsId']})와 같은 ARS 정류소가 지금 버전에 없음")
        x, y = float(r['gpsX']), float(r['gpsY'])
        c.sort(key=lambda i: (T['stops'][i][3] != 1, (T['stops'][i][1] - x) ** 2 + (T['stops'][i][2] - y) ** 2))
        sidx.append(c[0])
    turn = max(int(r['seq']) for r in rs if r['direction'] == rs[0]['direction'])
    path = [(x, y) for _, x, y in sorted(paths[line])]
    for k, seqs in enumerate((list(range(1, turn + 1)), list(range(turn, len(rs) + 1)))):
        if len(seqs) < 2:
            continue
        st = [sidx[q - 1] for q in seqs]
        trip = [[arr[q - 1] + 86400, dep[q - 1] + 86400] for q in seqs]
        r = {'id': f'{line}-{k}', 'mode': 'abus', 'line': line.replace('새벽', ''), 'name': line, 'dir': rs[seqs[-1] - 1]['direction'] if k == 0 else rs[-1]['direction'],
             'color': COLOR, 'stops': st, 'tripsByDay': {d: [trip] for d in DAYS}}
        M, _ = F['sh_match'](path, [(T['stops'][s][1], T['stops'][s][2]) for s in st])
        if sum(m is not None for m in M) >= 2:
            r['sh'], r['si'] = F['sh_build'](path, M)
        new.append(r)
    hm = lambda s: f'{s // 3600:02d}:{s // 60 % 60:02d}'
    notes.append(f'{line}: 정류소 {len(rs)}, 회차 {turn}, 첫차 {hm(t0)}, API 둘째 정류소 {hm(api[1])}, 맞춘 시각과 차 최대 {max(abs(a - b) for a, b in zip(api, anch)) // 60}분, '
                 f'끝 {hm(arr[-1])}')
T['routes'] += new
T['src']['abus'] = ('새벽동행 자율주행 버스(새벽A148, A160, A504, A741): 서울시 노선정보조회 API(2026-12-18) 정류소별 예정 시각과 첫차 시각. 둘이 어긋나면 '
                    '타는 시각은 이른 쪽, 내리는 시각은 늦은 쪽. 평일 아침에만 운행(다음 날 아침이 평일인 밤에만 씀), 왕복 1회. 심야A21은 2026.7부터 운행 중단(기록기 9밤 차량 없음)이라 넣지 않음')
open(OUT, 'wb').write(gzip.compress(json.dumps(T, ensure_ascii=False, separators=(',', ':')).encode('utf-8'), 9))
O = json.loads(gzip.decompress(raw)); B = json.loads(gzip.decompress(open(OUT, 'rb').read()))
assert B['routes'][:len(O['routes'])] == O['routes'] and len(B['routes']) == len(O['routes']) + len(new)
assert all(B[k] == O[k] for k in O if k not in ('routes', 'src')) and all(B['src'][k] == O['src'][k] for k in O['src'])
print(f'[OK] 자율주행 {len(stops)}노선, {len(new)}방향 넣음 → {OUT} ({os.path.getsize(OUT):,} B)')
for n in notes:
    print('   ', n)
