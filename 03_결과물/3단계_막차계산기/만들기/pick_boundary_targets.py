# 경계 거점 고르기: 서울 시계에서 가까운 N버스 정류소를 묶어 경기 버스 환승 거점 후보를 만듦(gg_bus_collect.py --targets 및 build_boundary.py가 씀)
# 사용: python pick_boundary_targets.py [거점 수(기본 20)] [출력 csv]
#   기본 출력: <프로젝트>/02_가공데이터/막차계산기/경계거점_대상.csv. Python(shapely, pyproj), 1분 안.
# 방법
# - 서울 경계: 01_원천데이터/경계 행정동 GeoJSON에서 서울(시도 11) 동을 합친 바깥 선. 거리는 EPSG:5179(m).
# - N버스 정류소: 막차계산기 transit.json.gz의 N버스 노선 정류소(앱과 같은 14개 노선).
# - 경계에서 MAX_D 안(또는 서울 밖)의 정류소를 경계에 가까운 순으로 보며, 이미 고른 거점에서 SEP 안이면 그 거점에 묶음.
#   남태령 및 복정(시범, 2026-11-30에 받음)은 맨 앞에 두고 받지 않음(받기 N). 우선 = 경계에 가까운 순(노선이 많으면 조금 앞).
# - 바깥 쪽 시군: 거점에서 가장 가까운 경기 또는 인천 동의 시군(방면 힌트).
# - 같이 씀: 서울 밖에 서는 서울 버스 노선(앱 transit.json의 일반 버스 중 정류소 하나라도 서울 밖) → 경계거점_서울버스_서울밖.csv.
#   gg_bus_collect.py --seoul-keep가 이 목록에 없는 서울 노선은 경유 정류소를 받지 않음(서울 안에서만 다녀 경계 환승에 안 쓰임).
import csv, gzip, json, math, os, re, sys, warnings
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

warnings.filterwarnings('ignore', category=DeprecationWarning)
HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))
K = int(sys.argv[1]) if len(sys.argv) > 1 else 20
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(PROJ, '02_가공데이터', '막차계산기', '경계거점_대상.csv')
GEO = os.path.join(PROJ, '01_원천데이터', '경계', 'admdongkor_HangJeongDong_ver20261001.geojson')
TRANSIT = os.path.join(HERE, '..', 'data', 'transit.json.gz')
MAX_D, SEP, PILOT_SEP = 1500.0, 1500.0, 1500.0
PILOT = [  # id, 이름, 경도, 위도, GBIS 기준역(2026-11-30 자료)
    ('namtaeryeong', '남태령', 126.989134, 37.463873, '남태령역'),
    ('bokjeong', '복정', 127.126732, 37.471052, '복정역'),
]

to_m = Transformer.from_crs('EPSG:4326', 'EPSG:5179', always_xy=True).transform
g = json.load(open(GEO, encoding='utf-8'))
seoul, outer, outer_meta = [], [], []
for f in g['features']:
    p = f['properties']
    if p['sido'] == '11':
        seoul.append(shape(f['geometry']))
    elif p['sido'] in ('41', '28'):        # 경기 및 인천
        geo = shape(f['geometry'])
        x0, y0, x1, y1 = geo.bounds
        if 126.55 < x1 and x0 < 127.35 and 37.30 < y1 and y0 < 37.80:
            outer.append(transform(to_m, geo))
            outer_meta.append('인천 ' + p['sggnm'] if p['sido'] == '28' else p['sggnm'])
S = transform(to_m, unary_union(seoul))
edge = S.boundary
tree = STRtree(outer)
print(f'서울 경계 길이 {edge.length / 1000:.1f}km, 바깥 동 {len(outer)}개')


def side_city(pt):
    i = tree.nearest(pt)
    nm = outer_meta[int(i)]
    m = re.match(r'(.+?)[시군]', nm)
    return m.group(1) if m and not nm.startswith('인천') else nm


t = json.load(gzip.open(TRANSIT))
ST = t['stops']
stops = {}
for r in t['routes']:
    if r['mode'] != 'nbus':
        continue
    for i in r['stops']:
        s = stops.setdefault(i, {'i': i, 'name': ST[i][0], 'x': ST[i][1], 'y': ST[i][2], 'ars': str(ST[i][4]), 'lines': set()})
        s['lines'].add(r['line'])
# 서울 밖에 서는 서울 버스 노선
out_lines = {}
for r in t['routes']:
    if r['mode'] != 'bus':
        continue
    n = sum(1 for i in r['stops'] if ST[i][1] is not None and not S.contains(Point(to_m(ST[i][1], ST[i][2]))))
    out_lines[r['line']] = max(out_lines.get(r['line'], 0), n)
KEEP = os.path.join(os.path.dirname(OUT), '경계거점_서울버스_서울밖.csv')
with open(KEEP, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['노선', '서울밖_정류소'])
    for ln, n in sorted(out_lines.items()):
        if n:
            w.writerow([ln, n])
print(f'서울 버스 {len(out_lines)}개 노선 중 서울 밖에 서는 노선 {sum(1 for n in out_lines.values() if n)}개 → {KEEP}')
for s in stops.values():
    pt = Point(to_m(s['x'], s['y']))
    s['pt'] = pt
    s['inside'] = S.contains(pt)
    s['d'] = edge.distance(pt)
cand = sorted((s for s in stops.values() if s['d'] <= MAX_D or not s['inside']), key=lambda s: (s['d'] - 150 * len(s['lines'])))
print(f'N버스 정류소 {len(stops)}곳 중 경계 {MAX_D:.0f}m 안 또는 서울 밖 {len(cand)}곳')


def short(nm):
    nm = nm.split('.')[0]
    for a in ('(중)', '(경유)'):
        nm = nm.replace(a, '')
    return nm.strip()


hubs = []
for hid, nm, x, y, base in PILOT:
    pt = Point(to_m(x, y))
    hubs.append({'id': hid, 'name': nm, 'x': x, 'y': y, 'pt': pt, 'base': base, 'get': 'N', 'members': [], 'd': edge.distance(pt)})
for s in cand:
    near = [h for h in hubs if h['pt'].distance(s['pt']) <= (PILOT_SEP if h['get'] == 'N' else SEP)]
    if near:
        min(near, key=lambda h: h['pt'].distance(s['pt']))['members'].append(s)
        continue
    hubs.append({'id': '', 'name': short(s['name']), 'x': s['x'], 'y': s['y'], 'pt': s['pt'], 'base': '', 'get': 'Y', 'members': [s], 'd': s['d']})
new = [h for h in hubs if h['get'] == 'Y']
for h in new:
    h['lines'] = sorted({ln for m in h['members'] for ln in m['lines']})
    h['score'] = h['d'] - 150 * len(h['lines'])
new.sort(key=lambda h: h['score'])
pick = new[:max(0, K - len(PILOT))]
names = {}
for h in pick:                              # 같은 이름이면 뒤에 구분
    n = h['name']
    names[n] = names.get(n, 0) + 1
    if names[n] > 1:
        h['name'] = f'{n}{names[n]}'
for rank, h in enumerate(pick, 1):
    h['rank'] = rank + len(PILOT)
for i, h in enumerate(hubs[:len(PILOT)]):
    h['rank'] = i + 1
    h['lines'] = sorted({ln for m in h['members'] for ln in m['lines']})
# 화면 순서: 시범 둘 다음 서울 중심에서 북쪽부터 시계 방향
cx, cy = to_m(126.9780, 37.5665)
pick.sort(key=lambda h: (math.degrees(math.atan2(h['pt'].x - cx, h['pt'].y - cy)) + 360) % 360)
out = hubs[:len(PILOT)] + pick
for n, h in enumerate(out, 1):
    if not h['id']:
        h['id'] = f'gb{n:02d}'
    h['side'] = side_city(h['pt'])
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.writer(f)
    w.writerow(['순서', 'id', '이름', '경도', '위도', '받기', 'GBIS기준', '우선', '경계까지_m', '서울밖', '바깥시군', 'N노선', 'N정류소', '정류소명'])
    for n, h in enumerate(out, 1):
        ms = h['members']
        w.writerow([n, h['id'], h['name'], f"{h['x']:.6f}", f"{h['y']:.6f}", h['get'], h['base'] or h['name'], h['rank'], round(h['d']),
                    'Y' if not S.contains(h['pt']) else '', h['side'], ' '.join(h['lines']), ' '.join(m['ars'] for m in ms),
                    ' / '.join(sorted({m['name'] for m in ms}))])
for n, h in enumerate(out, 1):
    print(f"{n:2d} {h['id']:13s} {h['name']:12s} 우선 {h['rank']:2d} 경계 {h['d']:5.0f}m 바깥 {h['side']:4s} N {' '.join(h['lines'])}, 정류소 {len(h['members'])}")
print('→', OUT)
