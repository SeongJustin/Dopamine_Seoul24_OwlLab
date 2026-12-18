# -*- coding: utf-8 -*-
"""택시 수요 알림(시연) 자료: 03_결과물/3단계_막차계산기/data/taxi_sim.json.gz 만들기(화면은 data/taxi_sim.json으로 부르고 serve.py가 풀어 보냄)
사용: python scripts/app/build_taxi_sim.py [--out <파일>]      (shapely, pandas 및 pyarrow 필요, 몇 초)
화면은 taxi.html과 js/taxi.js. 화면이 이 자료로 '가상 하룻밤'(요청과 빈 차)을 만들어 실행함(난수 고정).

넣는 것(모두 이미 만든 가공 자료에서 가져오고 원자료는 넣지 않음)
1) 동: data/console.json의 행정동 427곳(통계청 SGIS 경계, vuski/admdongkor CC BY 4.0)
   경계는 0.0001도(약 10m)로 줄이고(shapely simplify, 모양 유지) 소수 5자리. 대표점 = 밤 인구 가중 가운데(동 밖이면 동 안 대표점).
2) 택시를 고른 가상 검색(타는 동 × 30분 칸, 4주 합): data/console_layers.json의 taxi.o(콘솔 '연계 레이어 → 택시 수요'의 공유본 원본으로
   만들기/build_console_layers.py가 만듦. 생활이동 OD 2026-08~10, N버스로 한 번에 못 가는 동쌍의 00~04시 차량 이동 × 2% × 4주, 시드 20261218).
   화면은 이것을 하룻밤 평균(÷ 밤 수)으로 나눠 '이용 가정'만큼 키운 값을 오늘 밤 기댓값으로 씀.
3) 내리는 동 비율: 02_가공데이터/2단계_노선재설계/data/od_0103.parquet(R2 입력, 같은 기간과 같은 거르기로 센 01시, 02~03시 하룻밤 평균 차량 이동)의
   N버스로 한 번에 못 가는 동쌍(500m 기준 환승1회, 정류소없음, 그밖. build_console_layers.py와 같은 분류)만, 타는 동마다 많은 순 24곳.
   그런 동쌍이 없는 타는 동은 2km 넘는 동에 '콘솔 4주 표의 그 동 합 × exp(-거리/5km)'로 나눔(가정).
4) 밤 인구 칸: 02_가공데이터/2단계_노선재설계/data/pop_cells_dong_v2.parquet(생활인구 250m 01시와 02시 평균, 2026-08~10). 요청과 빈 차 자리를 고를 때
   그 동의 칸을 무게 비로 뽑음(빈 차가 강이나 산 한가운데로 가지 않게). 인구 원값은 넣지 않고 동 안 상대 무게(가장 많은 칸 = 9)를 1~9 단계로만 넣음.
   칸이 없는 동은 동 안 점 6개(무게 1).
5) 밤 속도: data/v7/car_meta.json과 car.bin.gz(막차계산기 택시 길, TOPIS 차량통행속도 2026-09-05~10-30의 밤 유형별, 시간대별 중앙값)의
   링크 길이 가중 조화 평균(km/h), 00~04시.
출처: 생활이동 및 생활인구 = 서울특별시·KT, 서울시 통신데이터. 행정동 경계 = 통계청 SGIS(vuski/admdongkor, CC BY 4.0).
"""
import argparse, csv, datetime as dt, gzip, json, math, os
from collections import defaultdict
import numpy as np, pandas as pd
from shapely.geometry import MultiPolygon, Point, Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
APP = os.path.join(PROJ, '03_결과물', '3단계_막차계산기')
D02 = os.path.join(PROJ, '02_가공데이터')
GAP = os.path.join(D02, '심야수요_공백')
RRD = os.path.join(D02, '2단계_노선재설계', 'data')
NT = {'평일': 'wd', '휴일전날': 'he'}
CROSS = {'11230536': ['11230515', '11230533']}      # 옛 용신동 → 신설동, 용두동(build_console_layers.py 및 s1_gap_metrics.py와 같음)
HARD = {'환승1회', '정류소없음', '그밖'}
KX, KY = 111320 * math.cos(math.radians(37.55)), 110950   # 경도, 위도 1도 → m(서울 가운데 37.55도, build_console_layers.py와 같음)
TOP_D, SIMP, SEED = 24, 0.0001, 20261218
HOURS = [0, 1, 2, 3, 4]

ap = argparse.ArgumentParser()
ap.add_argument('--out', default=os.path.join(APP, 'data', 'taxi_sim.json.gz'), help='.gz로 끝나면 gzip으로 씀(기본)')
args = ap.parse_args()
r5 = lambda v: round(float(v), 5)

# ---------- 1) 동 ----------
C = json.load(open(os.path.join(APP, 'data', 'console.json'), encoding='utf-8'))
dongs = C['dongs']
codes = [d['c'] for d in dongs]
idx = {c: i for i, c in enumerate(codes)}
geoms = [MultiPolygon([Polygon(p[0], p[1:]) for p in d['g']]) for d in dongs]
print('동', len(codes))

# ---------- 4) 밤 인구 칸 ----------
cells = pd.read_parquet(os.path.join(RRD, 'pop_cells_dong_v2.parquet'))
cells = cells[cells['dong'].isin(idx)].copy()
cells['x'] = ((cells['lon'] - 127.0) * KX).round(-1).astype(int)
cells['y'] = ((cells['lat'] - 37.55) * KY).round(-1).astype(int)
# 인구 원값은 넣지 않고 동 안 상대 무게만 1~9 단계로(자리 뽑기에만 씀)
mx = cells.groupby('dong')['pop'].transform('max').clip(lower=1e-9)
cells['p'] = np.clip(np.round(9 * cells['pop'] / mx), 1, 9).astype(int)
rng = np.random.default_rng(SEED)
cell_out, centers, no_cell = [], [], []
for i, c in enumerate(codes):
    g = geoms[i]
    cc = cells[cells['dong'] == c]
    if len(cc):
        flat = []
        for x, y, p in zip(cc['x'], cc['y'], cc['p']):
            flat += [int(x), int(y), int(p)]
        w = cc['pop'].clip(lower=0).to_numpy(float) + 1e-9
        lon = 127.0 + float((cc['x'] * w).sum() / w.sum()) / KX
        lat = 37.55 + float((cc['y'] * w).sum() / w.sum()) / KY
    else:
        no_cell.append(c)
        x0, y0, x1, y1 = g.bounds
        flat, got = [], 0
        while got < 6:
            lon_, lat_ = rng.uniform(x0, x1), rng.uniform(y0, y1)
            if g.contains(Point(lon_, lat_)):
                flat += [int(round((lon_ - 127.0) * KX, -1)), int(round((lat_ - 37.55) * KY, -1)), 1]
                got += 1
        lon, lat = None, None
    if lon is None or not g.contains(Point(lon, lat)):
        rp = g.representative_point()
        lon, lat = rp.x, rp.y
    cell_out.append(flat)
    centers.append([r5(lon), r5(lat)])
print('인구 칸', len(cells), '/ 칸 없는 동', no_cell)

out_dongs = []
for i, d in enumerate(dongs):
    h = geoms[i].simplify(SIMP, preserve_topology=True)
    polys = list(h.geoms) if h.geom_type == 'MultiPolygon' else [h]
    gg = [[[[r5(x), r5(y)] for x, y in p.exterior.coords]] + [[[r5(x), r5(y)] for x, y in r.coords] for r in p.interiors] for p in polys]
    out_dongs.append({'c': d['c'], 'n': d['n'], 'g': gg, 'p': centers[i]})

# ---------- 2) 택시를 고른 가상 검색(콘솔 공유본 원본) ----------
LJ = json.load(open(os.path.join(APP, 'data', 'console_layers.json'), encoding='utf-8'))
TX = LJ['taxi']
W = len(TX['slots'])
o4w = {}
for nt in ('wd', 'he'):
    tab = [[0] * W for _ in codes]
    miss = 0
    for c, v in TX['o'][nt].items():
        if c in idx:
            tab[idx[c]] = [int(x) for x in v]
        else:
            miss += 1
    o4w[nt] = tab
    print(f'택시 4주 {nt}: 합 {sum(map(sum, tab)):,}, 동 없음 {miss}')

# ---------- 3) 내리는 동 비율(od_0103에서 N버스로 한 번에 못 가는 동쌍) ----------
DR = {}
for r in csv.DictReader(open(os.path.join(GAP, '동별_N노선.csv'), encoding='utf-8-sig')):
    DR[r['행정동코드']] = set(r['경계500m안_노선'].split())
RD = defaultdict(set)
for c, rs in DR.items():
    for rt in rs:
        RD[rt].add(c)
_cls = {}
def routes_of(c):
    if c in DR:
        return DR[c]
    if c in CROSS:
        return set().union(*(DR.get(x, set()) for x in CROSS[c]))
    return None
def classify(o, d):
    k = (o, d)
    if k not in _cls:
        ro, rd = routes_of(o), routes_of(d)
        if ro is None or rd is None: v = '코드불일치'
        elif not ro or not rd: v = '정류소없음'
        elif ro & rd: v = '직결'
        elif any(RD[a] & RD[b] for a in ro for b in rd): v = '환승1회'
        else: v = '그밖'
        _cls[k] = v
    return _cls[k]
chk = [(r['출발동코드'], r['도착동코드'], r['분류(500m)']) for r in csv.DictReader(open(os.path.join(GAP, '공백_동쌍_상위.csv'), encoding='utf-8-sig'))]
bad = [(o, d, c) for o, d, c in chk if classify(o, d) != c]
print('분류 확인(공백_동쌍_상위.csv)', len(chk), '쌍, 다름', len(bad))
assert not bad

od = pd.read_parquet(os.path.join(RRD, 'od_0103.parquet'))
od = od[(od['o'] != od['d']) & od['o'].isin(idx) & od['d'].isin(idx) & od['o'].isin(DR) & od['d'].isin(DR) & (od['dist_m'] >= 2000) & (od['C'] > 0)].copy()
od['cls'] = [classify(o, d) for o, d in zip(od['o'], od['d'])]
od = od[od['cls'].isin(HARD)]
cxy = np.array([[(p[0] - 127.0) * KX, (p[1] - 37.55) * KY] for p in centers])
dest, dstat = {}, {}
for ntk, nt in NT.items():
    t = od[od['night_type'] == ntk]
    by = {o: g for o, g in t.groupby('o')}
    tot4 = np.array([sum(v) for v in o4w[nt]], float) + 1e-9
    out, cover, fb = [], [], 0
    for i, c in enumerate(codes):
        if c in by and by[c]['C'].sum() > 0:
            g = by[c].sort_values('C', ascending=False)
            top = g.head(TOP_D)
            cover.append(float(top['C'].sum() / g['C'].sum()))
            ws = top['C'].to_numpy(float)
            ds = [idx[x] for x in top['d']]
        else:                                                   # 가정: 2km 넘는 동에 콘솔 4주 합 × exp(-거리/5km)
            fb += 1
            dd = np.hypot(cxy[:, 0] - cxy[i, 0], cxy[:, 1] - cxy[i, 1])
            sc = np.where(dd >= 2000, tot4 * np.exp(-dd / 5000.0), 0.0)
            order = np.argsort(-sc)[:TOP_D]
            order = [j for j in order if sc[j] > 0]
            ws = sc[order]
            ds = [int(j) for j in order]
        ws = np.maximum(1, np.round(ws / ws.sum() * 1000)).astype(int)
        flat = []
        for j, w in zip(ds, ws):
            flat += [int(j), int(w)]
        out.append(flat)
    dest[nt] = out
    dstat[nt] = {'pairs': int(len(t)), 'origins': int(len(by)), 'fallback': fb, 'top_cover': round(float(np.mean(cover)), 3) if cover else None}
    print(f'내리는 동 {nt}: 동쌍 {len(t):,}, 타는 동 {len(by)}, 대신 나눔 {fb}, 상위 {TOP_D}곳이 덮는 비율(평균) {dstat[nt]["top_cover"]}')

# ---------- 5) 밤 속도(TOPIS, 막차계산기 택시 길) ----------
cm = json.load(open(os.path.join(APP, 'data', 'v7', 'car_meta.json'), encoding='utf-8'))
raw = gzip.decompress(open(os.path.join(APP, 'data', 'v7', 'car.bin.gz'), 'rb').read())
arr = {n: np.frombuffer(raw, dtype=t, count=k, offset=off) for n, t, off, k in cm['arrays']}
E = cm['E']
elen = arr['elen'].astype(float)
espd = np.maximum(arr['espd'].reshape(E, len(cm['ntypes']), len(cm['hours'])).astype(float) * cm['speedScale'], 3.0)
speed = {}
for t_i, nt in enumerate(cm['ntypes']):
    speed[nt] = [round(float(elen.sum() / (elen / espd[:, t_i, cm['hours'].index(h)]).sum()), 1) for h in HOURS]
print('밤 속도 km/h(00~04시)', speed)

# ---------- 쓰기 ----------
out = {
    'v': 1,
    'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
    'script': 'scripts/app/build_taxi_sim.py',
    'demo': True,
    'slots': TX['slots'], 'rate': TX['rate'], 'nights': TX['nights'], 'months': TX['months'], 'seed4w': TX['seed'],
    'kx': round(KX, 3), 'ky': KY,
    'speedHours': HOURS, 'speed': speed, 'speedSrc': cm['speedSource'],
    'dongs': out_dongs,
    'o4w': o4w,
    'dest': dest, 'destTop': TOP_D, 'destStat': dstat,
    'cells': cell_out,
    'src': {
        'demand': '콘솔 연계 레이어 택시 수요 공유본 원본(data/console_layers.json taxi.o: 생활이동 OD로 만든 가상 검색 4주, 2%)',
        'dest': '02_가공데이터/2단계_노선재설계/data/od_0103.parquet(01시, 02~03시 하룻밤 평균 차량 이동, N버스로 한 번에 못 가는 동쌍)',
        'cells': '02_가공데이터/2단계_노선재설계/data/pop_cells_dong_v2.parquet(생활인구 250m 01시와 02시 평균), 동 안 상대 무게 1~9 단계만',
        'boundary': '통계청 SGIS 행정동 경계(vuski/admdongkor, CC BY 4.0), data/console.json과 같음',
    },
    'attr': '출처: 서울특별시·KT, 서울시 통신데이터',
}
raw_out = json.dumps(out, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
gz_out = gzip.compress(raw_out, 9, mtime=0)
os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
# .gz는 serve.py가 풀어 보내고, 정적 호스팅에서는 브라우저가 풂. mtime 0이라 내용이 같으면 파일도 같음
with open(args.out, 'wb') as f:
    f.write(gz_out if args.out.endswith('.gz') else raw_out)
print('씀', args.out, f'JSON {len(raw_out):,} 바이트, gzip {len(gz_out):,} 바이트')
