# 막차계산기 transit.json에 반딧불이01(서울 심야 광역형 순환 노선, 2026-11-27 운행 시작)을 넣음
# 사용: python patch_transit_firefly.py <지금 transit.json.gz> <새 transit.json.gz> <firefly_tt 폴더> <정류소_113000009.csv> <firefly.json>
#   firefly_tt 폴더: scripts/opt2/firefly_tt.py가 밤 위치 기록(2분 간격)에서 되짚은 차량별 정류소 통과 시각(firefly_tt_<밤>.csv, 여러 밤)
#   정류소 csv: 기록기가 받은 노선 정류소(노선정보조회 API, 01_원천데이터/실시간_반딧불이로그/노선정보_<날>/)
#   firefly.json: 막차계산기 data/firefly.json(노선 모양 line만 씀)
# - 시간표: 밤마다 강남역 출발 8회(회차 수가 8인 밤만)의 회차별 출발 중앙값 + 정류소마다 '출발 뒤 시간'의 중앙값(모든 밤 및 회차).
#   요일 구분 없음(8밤 모두 같은 시간표: 주말 포함). 정류소 막차(lastBoard)는 두지 않음(마지막 차편이 곧 막차).
# - 방향 둘: 0 = 강남역 → 홍대입구역(순번 1~31), 1 = 홍대입구역 → 강남역(순번 31~64, 회차 정류소 31을 맨 앞에: N버스와 같은 방식).
# - 정류소는 새로 만들지 않고 지금 버전의 같은 ARS 정류소(N버스 정류소가 있으면 그것, 없으면 일반 버스 정류소)를 씀: 걷는 길 및 갈아타기가 그대로 붙음.
# - 확인: 정류소 64곳이 모두 같은 ARS로 맞음, 좌표 차 60m 안, 차편마다 시각이 늘어남, 추월 없음, 다른 값은 하나도 안 바뀜.
import ast, collections, csv, glob, gzip, json, math, os, statistics, sys
import numpy as np

OLD, OUT, TTDIR, STOPCSV, FFJSON = sys.argv[1:6]
HERE = os.path.dirname(os.path.abspath(__file__))
LINE, COLOR = '반딧불이01', '#C98A00'


def shape_funcs():
    """build_transit.py의 버스 경로 모양 함수(sh_*)와 상수(SH_*)만 읽어 씀(patch_transit_nbus.py와 같음)"""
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


def hav(x1, y1, x2, y2):
    k = math.pi / 180
    a = math.sin((y2 - y1) * k / 2) ** 2 + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2
    return 12742000 * math.asin(math.sqrt(a))


raw = open(OLD, 'rb').read()
T = json.loads(gzip.decompress(raw))
if any(r.get('mode') == 'fbus' for r in T['routes']):
    sys.exit('[ERROR] 이미 반딧불이 노선이 들어 있는 버전입니다: 넣기 전 버전을 주세요.')

# ---- 정류소: 같은 ARS의 지금 버전 정류소
rows = sorted(csv.DictReader(open(STOPCSV, encoding='utf-8-sig')), key=lambda r: int(r['seq']))
assert [int(r['seq']) for r in rows] == list(range(1, len(rows) + 1)), '정류소 순번이 1부터 이어지지 않음'
byars = collections.defaultdict(list)
for i, s in enumerate(T['stops']):
    if s[3] in (1, 2):
        byars[str(s[4])].append(i)
sidx, far = [], []
for r in rows:
    c = byars.get(r['arsId'])
    if not c:
        sys.exit(f"[ERROR] 순번 {r['seq']} {r['stationNm']}({r['arsId']})와 같은 ARS 정류소가 지금 버전에 없음")
    x, y = float(r['gpsX']), float(r['gpsY'])
    c.sort(key=lambda i: (T['stops'][i][3] != 1, hav(x, y, T['stops'][i][1], T['stops'][i][2])))
    i = c[0]
    d = hav(x, y, T['stops'][i][1], T['stops'][i][2])
    if d > 60:
        sys.exit(f"[ERROR] 순번 {r['seq']} {r['stationNm']}: 지금 버전 정류소와 {d:.0f}m 떨어짐")
    sidx.append(i); far.append(d)
turn = max(int(r['seq']) for r in rows if r['direction'] == rows[0]['direction'])   # 방향 0의 마지막 = 회차 정류소
dir0, dir1 = rows[0]['direction'], rows[-1]['direction']

# ---- 시간표(밤 분: 0 = 자정, 앞이면 음수)
nights = {}
for f in sorted(glob.glob(os.path.join(TTDIR, 'firefly_tt_*.csv'))):
    trips = collections.defaultdict(dict)
    for r in csv.DictReader(open(f, encoding='utf-8-sig')):
        trips[int(r['trip'])][int(r['seq'])] = float(r['t'])
    nights[os.path.basename(f)[11:19]] = [trips[k] for k in sorted(trips)]
full = {n: tr for n, tr in nights.items() if len(tr) == 8}
if len(full) < 3:
    sys.exit(f'[ERROR] 회차가 8개인 밤이 {len(full)}개뿐')
deps = [statistics.median(tr[k][1] for tr in full.values()) for k in range(8)]
N = len(rows)
off = []
for q in range(1, N + 1):
    v = [tp[q] - tp[1] for tr in nights.values() for tp in tr if q in tp and 1 in tp]
    if not v:
        sys.exit(f'[ERROR] 순번 {q}의 통과 시각이 한 번도 없음')
    off.append(statistics.median(v))
off = list(np.maximum.accumulate(off))                     # 출발 뒤 시간은 줄지 않게
sec = lambda m: int(round(86400 + m * 60))
times = [[sec(d + o) for o in off] for d in deps]          # 차편 × 순번(1~N)
for t in times:
    assert all(b >= a for a, b in zip(t, t[1:])), '차편 안에서 시각이 줄어듦'
for a, b in zip(times, times[1:]):
    assert all(y > x for x, y in zip(a, b)), '추월'

# ---- 노선 모양(firefly.json line = [[위도, 경도]]): build_transit.py와 같은 맞춤
F = shape_funcs()
ff = json.load(open(FFJSON, encoding='utf-8'))
path = [(p[1], p[0]) for p in ff['line']]


def make(seqs, k):
    st = [sidx[q - 1] for q in seqs]
    tr = [[t[q - 1] for q in seqs] for t in times]
    gaps = [b[0] - a[0] for a, b in zip(tr, tr[1:])]
    r = {'id': f'F01-{k}', 'mode': 'fbus', 'line': LINE, 'name': LINE, 'dir': dir0 if k == 0 else dir1, 'color': COLOR,
         'stops': st, 'trips': tr, 'hw': round(statistics.median(gaps) / 60, 1)}
    sxy = [(T['stops'][s][1], T['stops'][s][2]) for s in st]
    M, _ = F['sh_match'](path, sxy)
    if sum(m is not None for m in M) >= 2:
        r['sh'], r['si'] = F['sh_build'](path, M)
    return r


R0 = make(list(range(1, turn + 1)), 0)
R1 = make(list(range(turn, N + 1)), 1)
T['routes'] += [R0, R1]
T['src']['fbus'] = (f"반딧불이01: 밤 위치 기록 {len(nights)}밤({min(nights)}~{max(nights)}, 2분 간격)에서 되짚은 차량별 정류소 통과 시각. "
                    f"강남역 출발은 회차 8개인 {len(full)}밤의 회차별 중앙값, 정류소 시각은 출발 뒤 시간의 중앙값. 요일 구분 없음. 요금 3,000원(광역버스 기준, 서울시 발표)")
json_txt = json.dumps(T, ensure_ascii=False, separators=(',', ':'))
open(OUT, 'wb').write(gzip.compress(json_txt.encode('utf-8'), 9))

# ---- 다른 값이 그대로인지
O = json.loads(gzip.decompress(raw)); B = json.loads(gzip.decompress(open(OUT, 'rb').read()))
assert B['routes'][:len(O['routes'])] == O['routes'] and len(B['routes']) == len(O['routes']) + 2
assert all(B[k] == O[k] for k in O if k not in ('routes', 'src')) and all(B['src'][k] == O['src'][k] for k in O['src'])
hm = lambda s: f'{(s // 3600) % 24:02d}:{s // 60 % 60:02d}'
print(f'[OK] 반딧불이01 넣음: 정류소 {N}곳(지금 버전과 좌표 차 최대 {max(far):.0f}m), 방향0 {len(R0["stops"])}곳, 방향1 {len(R1["stops"])}곳, 차편 8, '
      f'강남역 출발 {", ".join(hm(t[0]) for t in times)}, 한 바퀴 {round((times[0][-1] - times[0][0]) / 60)}분, 배차 {R0["hw"]}분, 모양 {"있음" if "sh" in R0 and "sh" in R1 else "없음"}')
print(f'    밤 {len(nights)}개({", ".join(sorted(nights))}), 회차 8개인 밤 {len(full)}개 → {OUT} ({os.path.getsize(OUT):,} B)')
