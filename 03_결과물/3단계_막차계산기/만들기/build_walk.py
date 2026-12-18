# 걷는 길 그래프(walk.bin) 만들기: 막차계산기 다운로드 버전
#   osm 모드:     python build_walk.py osm <osm/roads.ndjson> <out 폴더> [안전 점 csv...]
#   seoul 모드(기본): python build_walk.py seoul <OA-21208 서울전체 CSV> <osm/roads.ndjson> <osm/steps.ndjson> <행정동 geojson> <out 폴더> [safe:… elev:… lift:… ug:지하도 ovp:육교 lit:보안등 폴더]
#   oa21208 모드(API 버전): python build_walk.py oa21208 <OA-21208 폴더> <osm/roads.ndjson> <osm/steps.ndjson> <out 폴더> [안전 점 csv...]
#   안전 점 csv: '경로|x열|y열|인코딩', '경로|x열|y열|인코딩|열=값,값'(그 값만) 또는 '경로|x열|y열|인코딩|열!=값,값'(그 값 빼고)
# 출력: walk.bin(이진) + walk_meta.json
# flags 비트: 1 = 큰길(왕복 4차로급 이상 도로 옆), 2 = 계단, 육교, 지하보도 및 지하철 통로, 4 = 횡단보도, 8 = 공원 안 길, 16 = 골목(작은 길),
#            32 = 지하 및 터널, 64 = 안심(CCTV나 비상벨 40m 안), 128 = 건물 안
import csv, gzip, glob, json, math, os, re, sys, collections
import numpy as np

R = 6371008.8
def hav(x1, y1, x2, y2):
    p1, p2 = math.radians(y1), math.radians(y2)
    dp, dl = p2 - p1, math.radians(x2 - x1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))
def plen(cs):
    return sum(hav(*a, *b) for a, b in zip(cs, cs[1:]))

BIG_HW = {'trunk', 'trunk_link', 'primary', 'primary_link', 'secondary', 'secondary_link', 'tertiary', 'tertiary_link'}
MINOR_HW = {'residential', 'unclassified', 'living_street', 'road', 'service'}
PATH_HW = {'footway', 'path', 'pedestrian', 'steps', 'cycleway', 'track', 'bridleway'}

class Graph:
    def __init__(self):
        self.nid = {}; self.nx = []; self.ny = []
        self.eu = []; self.ev = []; self.elen = []; self.eflag = []; self.ename = []; self.egeo = []
        self.names = []; self.name_ix = {}
    def node(self, x, y, key=None):
        k = key if key is not None else (round(x * 1e6), round(y * 1e6))
        i = self.nid.get(k)
        if i is None:
            i = self.nid[k] = len(self.nx); self.nx.append(x); self.ny.append(y)
        return i
    def name(self, s):
        if not s: return -1
        i = self.name_ix.get(s)
        if i is None:
            i = self.name_ix[s] = len(self.names); self.names.append(s)
        return i
    def edge(self, u, v, cs, flags, name=-1, length=None):
        if u == v and len(cs) < 3:
            return
        self.eu.append(u); self.ev.append(v); self.elen.append(length if length else plen(cs)); self.eflag.append(flags)
        self.ename.append(name); self.egeo.append(cs[1:-1])

def write(g, out, extra_meta=None):
    N, E = len(g.nx), len(g.eu)
    nx = np.round(np.array(g.nx) * 1e6).astype('<i4'); ny = np.round(np.array(g.ny) * 1e6).astype('<i4')
    eu = np.array(g.eu, '<i4'); ev = np.array(g.ev, '<i4'); el = np.array(g.elen, '<f4'); ef = np.array(g.eflag, '<u1'); en = np.array(g.ename, '<i4')
    goff = np.zeros(E + 1, '<i4'); pts = []
    for i, cs in enumerate(g.egeo):
        goff[i + 1] = goff[i] + len(cs); pts.extend(cs)
    gxy = np.round(np.array(pts if pts else [[0, 0]], dtype=float) * 1e6).astype('<i4').reshape(-1) if pts else np.zeros(0, '<i4')
    # CSR 이웃 목록(양방향)
    deg = np.bincount(np.concatenate([eu, ev]), minlength=N)
    aoff = np.zeros(N + 1, '<i4'); aoff[1:] = np.cumsum(deg)
    adj = np.zeros(2 * E, '<i4'); fill = aoff[:-1].copy()
    for e in range(E):
        a, b = eu[e], ev[e]
        adj[fill[a]] = e; fill[a] += 1
        adj[fill[b]] = e; fill[b] += 1
    parts = [('nx', nx), ('ny', ny), ('eu', eu), ('ev', ev), ('elen', el), ('ename', en), ('goff', goff), ('gxy', gxy), ('aoff', aoff), ('adj', adj), ('eflag', ef)]
    meta = {'N': N, 'E': E, 'names': g.names, 'arrays': []}
    if extra_meta: meta.update(extra_meta)
    off = 0
    for nm, a in parts:
        meta['arrays'].append([nm, str(a.dtype), off, int(a.size)]); off += a.nbytes; off = (off + 7) // 8 * 8
    with open(os.path.join(out, 'walk.bin'), 'wb') as fh:
        pos = 0
        for (nm, a), (_, _, o, _) in zip(parts, meta['arrays']):
            fh.write(b'\0' * (o - pos)); fh.write(a.tobytes()); pos = o + a.nbytes
    json.dump(meta, open(os.path.join(out, 'walk_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('nodes', N, 'edges', E, 'geom pts', len(pts), 'bin MB', round(os.path.getsize(os.path.join(out, 'walk.bin')) / 1e6, 1),
          'flags', collections.Counter(int(f) for f in ef).most_common(12))

LAT0 = math.radians(37.55); KX, KY = 111320 * math.cos(LAT0), 110540

def load_safe_points(specs):
    """안전 점(CCTV 및 비상벨) 좌표 → m 단위 배열. 서울 범위 밖 및 좌표 없는 행은 뺌"""
    pts, notes = [], []
    for spec in specs:
        path, xcol, ycol, enc, *flt = spec
        col, op, vals = None, None, None
        if flt and flt[0]:
            m = re.match(r'(.+?)(!=|=)(.*)', flt[0])
            col, op, vals = m.group(1), m.group(2), set(m.group(3).split(','))
        n0 = len(pts)
        for r in csv.DictReader(open(path, encoding=enc, errors='replace')):
            if col is not None:
                v = (r.get(col) or '').strip()
                if (op == '=' and v not in vals) or (op == '!=' and v in vals):
                    continue
            try:
                x, y = float(r[xcol]), float(r[ycol])
            except (KeyError, ValueError, TypeError):
                continue
            if 126.7 < x < 127.3 and 37.4 < y < 37.75:
                pts.append((x * KX, y * KY))
        notes.append(f'{os.path.basename(path)} {len(pts) - n0:,}곳' + (f' ({flt[0]})' if flt and flt[0] else ''))
    print('안심 점', len(pts), notes)
    return (np.array(pts) if pts else None), notes

def mark_safe(g, safe_xy, radius=40, step=20, share=0.5, more=()):
    """길 조각마다 20m 간격 점을 찍어, 그 절반 이상이 안전 점(CCTV 및 비상벨) 40m 안이면 '안심'(64).
    more=[(점들, 반경, 비율)]: 보안등처럼 촘촘한 점은 '25m 안이 80% 이상'처럼 따로 기준을 주고, 둘 중 하나만 맞아도 안심으로 봄"""
    from scipy.spatial import cKDTree
    tree = cKDTree(safe_xy)
    P, owner = [], []
    for e in range(len(g.eu)):
        cs = [(g.nx[g.eu[e]], g.ny[g.eu[e]])] + list(g.egeo[e]) + [(g.nx[g.ev[e]], g.ny[g.ev[e]])]
        xs = np.array([c[0] for c in cs]) * KX; ys = np.array([c[1] for c in cs]) * KY
        seg = np.hypot(np.diff(xs), np.diff(ys)); cum = np.concatenate([[0], np.cumsum(seg)]); tot = cum[-1]
        k = max(1, int(tot // step))
        for q in ((np.arange(k) + 0.5) / k * tot):
            i = min(int(np.searchsorted(cum, q, side='right')) - 1, len(seg) - 1)
            t = (q - cum[i]) / seg[i] if seg[i] > 0 else 0
            P.append((xs[i] + (xs[i + 1] - xs[i]) * t, ys[i] + (ys[i + 1] - ys[i]) * t)); owner.append(e)
    P = np.array(P); owner = np.array(owner)
    total = np.bincount(owner, minlength=len(g.eu))
    d, _ = tree.query(P, k=1, distance_upper_bound=radius)
    inside = np.bincount(owner, weights=(d <= radius).astype(float), minlength=len(g.eu))
    ok = inside >= share * np.maximum(total, 1)
    n_main = int(ok.sum())
    for xy2, r2, sh2 in more:
        d2, _ = cKDTree(xy2).query(P, k=1, distance_upper_bound=r2)
        in2 = np.bincount(owner, weights=(d2 <= r2).astype(float), minlength=len(g.eu))
        ok2 = in2 >= sh2 * np.maximum(total, 1)
        print(f'  보안등 기준({r2}m 안 {int(sh2 * 100)}%)만으로 안심', int(ok2.sum()), '/ 새로 더해진 조각', int((ok2 & ~ok).sum()))
        ok |= ok2
    n = 0
    for e in np.nonzero(ok)[0]:
        g.eflag[e] |= 64; n += 1
    print('안심 길 조각', n, '/', len(g.eu), '(CCTV 및 비상벨 기준', n_main, ')')

def from_osm(roads_path, out, safe_specs=()):
    g = Graph()
    ways = []
    cnt = collections.Counter()
    for line in open(roads_path, encoding='utf-8'):
        f = json.loads(line); p = f['properties']
        hw = p.get('kind_detail')
        if p['kind'] == 'rail' or hw in ('motorway', 'motorway_link', 'corridor') or p.get('tunnel') and hw not in PATH_HW:
            continue
        cs = [tuple(c) for c in f['geometry']['coordinates']]
        ways.append((cs, p)); 
        for c in cs: cnt[c] += 1
    for cs, p in ways:
        hw = p.get('kind_detail')
        fl = 0
        if hw in BIG_HW: fl |= 1
        if hw == 'steps': fl |= 2
        if hw in MINOR_HW: fl |= 16
        if hw in PATH_HW and hw != 'pedestrian': fl |= 8
        if p.get('tunnel'): fl |= 32
        nm = g.name(p.get('name', ''))
        start = 0
        for i in range(1, len(cs)):
            if i == len(cs) - 1 or cnt[cs[i]] > 1:
                seg = list(cs[start:i + 1])
                g.edge(g.node(*seg[0]), g.node(*seg[-1]), seg, fl, nm)
                start = i
    extra = {'source': 'OpenStreetMap(geofabrik 2026-11-27)'}
    if safe_specs:
        safe_xy, notes = load_safe_points(safe_specs)
        if safe_xy is not None:
            mark_safe(g, safe_xy)
            extra.update({'hasSafe': True, 'safeSource': notes})
    write(g, out, extra)

def _lines_xy(path):
    for line in open(path, encoding='utf-8'):
        f = json.loads(line)
        yield f['geometry'], f['properties']

def _seg_dist(pt, xs, ys):
    """점(m)에서 꺾은선(m)까지 가장 가까운 거리"""
    best = float('inf')
    for i in range(len(xs) - 1):
        ax, ay, bx, by = xs[i], ys[i], xs[i + 1], ys[i + 1]
        dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
        best = min(best, math.hypot(pt[0] - (ax + t * dx), pt[1] - (ay + t * dy)))
    return best

def _sample_ref(roads_path, steps_path):
    """OSM 도로 및 계단을 10m 간격 점으로 → (점 좌표 m, 방위, 종류): 도보 링크에 큰길, 이름 및 계단을 붙일 때 씀"""
    from scipy.spatial import cKDTree
    lat0 = math.radians(37.55); kx, ky = 111320 * math.cos(lat0), 110540
    pts, bear, kind, name, svc = [], [], [], [], []
    def add_line(cs, k, nm, sv=False):
        for (x1, y1), (x2, y2) in zip(cs, cs[1:]):
            dx, dy = (x2 - x1) * kx, (y2 - y1) * ky
            L = math.hypot(dx, dy)
            if L < 0.5: continue
            b = math.degrees(math.atan2(dy, dx)) % 180
            n = max(1, int(L // 10))
            for i in range(n + 1):
                t = i / n
                pts.append(((x1 + (x2 - x1) * t) * kx, (y1 + (y2 - y1) * t) * ky)); bear.append(b); kind.append(k); name.append(nm); svc.append(sv)
    for g, p in _lines_xy(roads_path):
        hw = p.get('kind_detail')
        if p['kind'] == 'rail' or g['type'] != 'LineString': continue
        k = 1 if hw in BIG_HW else 2 if hw in MINOR_HW else 3 if hw == 'steps' else 4 if hw in PATH_HW else 0
        if k == 0: continue
        add_line(g['coordinates'], k, p.get('name', ''), hw == 'service')
    tree = cKDTree(np.array(pts))
    _sample_ref.svc = np.array(svc)            # service 길(주차장 및 건물 안 길 등): 긴 횡단보도 가리기에서 뺌
    return tree, np.array(bear), np.array(kind), name, kx, ky

def from_oa21208(folder, roads_path, steps_path, out, safe_csvs=()):
    """서울시 자치구별 도보 네트워크(OA-21208) → 그래프. OSM으로 큰길(왕복 4차로급 이상 도로 옆), 길 이름 및 계단을 붙임"""
    g = Graph()
    nodes, links = {}, {}
    for f in sorted(glob.glob(os.path.join(folder, '*.csv.gz'))):
        for r in csv.DictReader(gzip.open(f, 'rt', encoding='utf-8-sig')):
            if r['NODE_TYPE'] == 'NODE':
                m = re.match(r'POINT\(([\d.]+) ([\d.]+)\)', r['NODE_WKT'] or '')
                if m: nodes[int(float(r['NODE_ID']))] = (float(m.group(1)), float(m.group(2)), r['NODE_TYPE_CD'])
            else:
                lid = int(float(r['LNKG_ID']))
                if lid in links: continue
                cs = [tuple(map(float, xy.split())) for xy in re.findall(r'([\d.]+ [\d.]+)', r['LNKG_WKT'] or '')]
                if len(cs) < 2: continue
                links[lid] = (int(float(r['BGNG_LNKG_ID'])), int(float(r['END_LNKG_ID'])), float(r['LNKG_LEN'] or 0), cs,
                              {k: r[k] for k in ('EXPN_CAR_RD', 'SBWY_NTW', 'BRG', 'TNL', 'OVRP', 'CRSWK', 'PARK', 'BLDG', 'LNKG_TYPE_CD')})
    print('OA-21208 nodes', len(nodes), 'links', len(links))
    tree, bear, kind, rname, kx, ky = _sample_ref(roads_path, steps_path)
    safe_tree = None
    if safe_csvs:
        from scipy.spatial import cKDTree
        sp = []
        for path, xcol, ycol, enc in safe_csvs:
            for r in csv.DictReader(open(path, encoding=enc, errors='replace')):
                try:
                    x, y = float(r[xcol]), float(r[ycol])
                except (KeyError, ValueError, TypeError):
                    continue
                if 126.7 < x < 127.3 and 37.4 < y < 37.75: sp.append((x * kx, y * ky))
        if sp: safe_tree = cKDTree(np.array(sp)); print('안심 점', len(sp))
    stat = collections.Counter()
    for lid, (a, b, L, cs, fl) in links.items():
        if a in nodes: ua = g.node(nodes[a][0], nodes[a][1], ('n', a))
        else: ua = g.node(*cs[0])
        if b in nodes: vb = g.node(nodes[b][0], nodes[b][1], ('n', b))
        else: vb = g.node(*cs[-1])
        f = 0
        if fl['CRSWK'] == '1': f |= 4
        if fl['OVRP'] == '1': f |= 2
        if fl['TNL'] == '1': f |= 2 | 32
        if fl['SBWY_NTW'] == '1': f |= 2 | 32
        if fl['PARK'] == '1': f |= 8
        if fl['BLDG'] == '1': f |= 128
        # 링크 위 점 3개(1/4, 1/2, 3/4)로 가까운 OSM 길 찾기
        xs = np.array([c[0] for c in cs]) * kx; ys = np.array([c[1] for c in cs]) * ky
        seg = np.hypot(np.diff(xs), np.diff(ys)); cum = np.concatenate([[0], np.cumsum(seg)]); tot = cum[-1] if cum[-1] > 0 else 1
        lb = math.degrees(math.atan2(ys[-1] - ys[0], xs[-1] - xs[0])) % 180
        votes = collections.Counter(); names = collections.Counter(); steps = 0
        for q in (0.25, 0.5, 0.75):
            d = q * tot; i = min(int(np.searchsorted(cum, d, side='right')) - 1, len(seg) - 1); t = (d - cum[i]) / seg[i] if seg[i] else 0
            px, py = xs[i] + (xs[i + 1] - xs[i]) * t, ys[i] + (ys[i + 1] - ys[i]) * t
            for j in tree.query_ball_point([px, py], 22):
                db = abs(bear[j] - lb); db = min(db, 180 - db)
                k = kind[j]
                if k == 3 and db < 35 and math.hypot(*(tree.data[j] - [px, py])) < 10: steps += 1
                if db < 30 and k in (1, 2, 4):
                    votes[k] += 1
                    if rname[j]: names[rname[j]] += 1
        if steps >= 2: f |= 2
        if votes:
            top = votes.most_common(1)[0][0]
            if top == 1: f |= 1
            elif top == 2: f |= 16
            else: f |= 8
        elif not (f & (4 | 2 | 128)):
            f |= 8                      # 차도와 떨어진 보행로(공원 및 단지 안 등)
        if safe_tree is not None:
            mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
            if safe_tree.query_ball_point([mx, my], 40): f |= 64
        nm = g.name(names.most_common(1)[0][0]) if names else -1
        g.edge(ua, vb, cs, f, nm, L if L > 0 else None)
        stat[f & 31] += 1
    print('flag mix', stat.most_common(10))
    write(g, out, {'source': '서울시 자치구별 도보 네트워크 공간정보(OA-21208, 2026-11-28 받음) + OpenStreetMap(큰길, 길 이름, 계단)', 'hasSafe': bool(safe_tree is not None)})

# ---------------- seoul 모드: 열린데이터광장 'CSV 내려받기' 도보 네트워크(서울 전체) + 서울 밖은 OSM ----------------
CSV_COLS = {'노드링크 유형': 'NODE_TYPE', '노드 WKT': 'NODE_WKT', '노드 ID': 'NODE_ID', '노드 유형 코드': 'NODE_TYPE_CD', '링크 WKT': 'LNKG_WKT',
            '링크 ID': 'LNKG_ID', '링크 유형 코드': 'LNKG_TYPE_CD', '시작노드 ID': 'BGNG_LNKG_ID', '종료노드 ID': 'END_LNKG_ID', '링크 길이': 'LNKG_LEN',
            '고가도로': 'EXPN_CAR_RD', '지하철네트워크': 'SBWY_NTW', '교량': 'BRG', '터널': 'TNL', '육교': 'OVRP', '횡단보도': 'CRSWK', '공원,녹지': 'PARK', '건물내': 'BLDG'}

def read_oa_csv(path):
    """OA-21208 서울 전체 CSV(cp949, 한글 머리글) → nodes {id: (x, y, 유형)}, links {id: (a, b, 길이, 좌표, 속성)}. 보행자가 못 다니는 링크(유형코드 첫 자리 0)는 뺌"""
    rd = csv.reader(open(path, encoding='cp949', newline=''))
    head = next(rd); ix = {CSV_COLS.get(h, h): i for i, h in enumerate(head)}
    nodes, links, skipped = {}, {}, collections.Counter()
    for r in rd:
        g = lambda k: r[ix[k]]
        if g('NODE_TYPE') == 'NODE':
            m = re.match(r'POINT\s*\(([\d.]+) ([\d.]+)\)', g('NODE_WKT') or '')
            if m: nodes[int(g('NODE_ID'))] = (float(m.group(1)), float(m.group(2)), g('NODE_TYPE_CD'))
        else:
            code = g('LNKG_TYPE_CD') or '1'
            if not code.startswith('1'):
                skipped[code] += 1; continue
            cs = [tuple(map(float, xy.split())) for xy in re.findall(r'([\d.]+ [\d.]+)', g('LNKG_WKT') or '')]
            if len(cs) < 2: continue
            links[int(g('LNKG_ID'))] = (int(g('BGNG_LNKG_ID')), int(g('END_LNKG_ID')), float(g('LNKG_LEN') or 0), cs,
                                        {k: g(k) for k in ('EXPN_CAR_RD', 'SBWY_NTW', 'BRG', 'TNL', 'OVRP', 'CRSWK', 'PARK', 'BLDG', 'LNKG_TYPE_CD')})
    print('OA-21208 CSV: 노드', len(nodes), '링크', len(links), '보행자 통행 불가로 뺀 링크', dict(skipped))
    return nodes, links

def osm_segments(roads_path):
    """from_osm과 같은 규칙으로 OSM 길을 교차점마다 자른 조각 [(좌표들, flags, 이름)]"""
    ways, cnt = [], collections.Counter()
    for line in open(roads_path, encoding='utf-8'):
        f = json.loads(line); p = f['properties']; hw = p.get('kind_detail')
        if p['kind'] == 'rail' or hw in ('motorway', 'motorway_link', 'corridor') or p.get('tunnel') and hw not in PATH_HW:
            continue
        cs = [tuple(c) for c in f['geometry']['coordinates']]
        ways.append((cs, p))
        for c in cs: cnt[c] += 1
    segs = []
    for cs, p in ways:
        hw = p.get('kind_detail'); fl = 0
        if hw in BIG_HW: fl |= 1
        if hw == 'steps': fl |= 2
        if hw in MINOR_HW: fl |= 16
        if hw in PATH_HW and hw != 'pedestrian': fl |= 8
        if p.get('tunnel'): fl |= 32
        start = 0
        for i in range(1, len(cs)):
            if i == len(cs) - 1 or cnt[cs[i]] > 1:
                segs.append((list(cs[start:i + 1]), fl, p.get('name', ''))); start = i
    return segs

def seoul_polygon(geo_path):
    import shapely
    from shapely.geometry import shape
    gj = json.load(open(geo_path, encoding='utf-8'))
    polys = [shape(f['geometry']) for f in gj['features'] if str(f['properties'].get('adm_cd2', f['properties'].get('adm_cd', ''))).startswith('11')]
    return shapely.union_all(polys).buffer(0)

def read_station_csv(path):
    """OA-21213 지하도 및 OA-21210 육교(노드+링크), OA-21212 엘리베이터 및 OA-21211 리프트(노드): 도보 네트워크와 같은 노드 ID를 씀"""
    rd = csv.reader(open(path, encoding='cp949', newline=''))
    head = next(rd); ix = {h: i for i, h in enumerate(head)}
    nodes, links = {}, {}
    for r in rd:
        g = lambda k: r[ix[k]] if k in ix else ''
        if g('노드링크 유형') == 'NODE':
            m = re.match(r'POINT\s*\(([\d.]+) ([\d.]+)\)', g('노드 WKT') or '')
            if m:
                nodes[int(g('노드 ID'))] = {'x': float(m.group(1)), 'y': float(m.group(2)), 't': g('노드 유형 코드'), 'st': g('지하철역명'),
                                            'elev': g('엘리베이터') == '1', 'lift': g('리프트') == '1'}
        elif g('노드링크 유형') == 'LINK':
            cs = [tuple(map(float, xy.split())) for xy in re.findall(r'([\d.]+ [\d.]+)', g('링크 WKT') or '')]
            if len(cs) >= 2:
                links[int(g('링크 ID'))] = (int(g('시작노드 ID')), int(g('종료노드 ID')), float(g('링크 길이') or 0), cs, g('링크 유형 코드'))
    return nodes, links

def drop_small_components(g, min_nodes):
    """노드가 min_nodes보다 적은 떨어진 조각(경계 띠에서 잘린 OSM 길 등)은 뺌: 출발 및 도착 점이 그런 조각에 붙어 길을 못 찾는 일을 막음"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    N = len(g.nx); eu = np.array(g.eu); ev = np.array(g.ev)
    nc, lab = connected_components(coo_matrix((np.ones(len(eu)), (eu, ev)), shape=(N, N)), directed=False)
    size = np.bincount(lab)
    keep_node = size[lab] >= min_nodes
    inv = {i: k for k, i in g.nid.items()}
    g2 = Graph(); g2.names = g.names; g2.name_ix = g.name_ix
    dropped = 0
    for e in range(len(g.eu)):
        a, b = g.eu[e], g.ev[e]
        if not keep_node[a]:
            dropped += 1; continue
        ua = g2.node(g.nx[a], g.ny[a], inv.get(a)); vb = g2.node(g.nx[b], g.ny[b], inv.get(b))
        g2.eu.append(ua); g2.ev.append(vb); g2.elen.append(g.elen[e]); g2.eflag.append(g.eflag[e]); g2.ename.append(g.ename[e]); g2.egeo.append(g.egeo[e])
    print('떨어진 작은 조각 뺌: 길 조각', dropped, '노드', int((~keep_node).sum()), '(조각', int((size < min_nodes).sum()), '개)')
    return g2

def from_seoul(csv_path, roads_path, steps_path, geo_path, out, safe_specs=(), elev_csv=None, lift_csv=None, ug_csv=None, ovp_csv=None, lit_dir=None):
    import shapely
    from scipy.spatial import cKDTree
    nodes, links = read_oa_csv(csv_path)
    # 역, 지하도 및 육교 자료의 노드(도보 네트워크 링크가 가리키는데 OA-21208 노드 목록에는 없는 2,175개가 여기 있음)
    xnodes, ug_links = {}, {}
    for path in (ug_csv, ovp_csv, elev_csv, lift_csv):
        if not path: continue
        nd, lk = read_station_csv(path)
        tag = 'elev' if path == elev_csv else 'lift' if path == lift_csv else 'ug' if path == ug_csv else 'ovp'
        for k, v in nd.items():
            cur = xnodes.setdefault(k, dict(v, src=set()))
            cur['src'].add(tag)
            if tag == 'elev': cur['elev'] = True
            if tag == 'lift': cur['lift'] = True
            if v.get('st') and not cur.get('st'): cur['st'] = v['st']
        if tag == 'ug': ug_links = lk
    for k, v in xnodes.items():
        if k not in nodes: nodes[k] = (v['x'], v['y'], v['t'])
    print('역, 지하도 및 육교 노드', len(xnodes), '지하도 링크', len(ug_links))
    g = Graph()
    tree, bear, kind, rname, kx, ky = _sample_ref(roads_path, steps_path)
    stat = collections.Counter()
    for lid, (a, b, L, cs, fl) in links.items():
        ua = g.node(nodes[a][0], nodes[a][1], ('n', a)) if a in nodes else g.node(*cs[0])
        vb = g.node(nodes[b][0], nodes[b][1], ('n', b)) if b in nodes else g.node(*cs[-1])
        f = 0
        xs = np.array([c[0] for c in cs]) * kx; ys = np.array([c[1] for c in cs]) * ky
        seg = np.hypot(np.diff(xs), np.diff(ys)); cum = np.concatenate([[0], np.cumsum(seg)]); tot = cum[-1] if cum[-1] > 0 else 1
        # 엘리베이터 및 리프트 노드에 닿는 링크는 계단으로 보지 않음(계단 없는 길에서 엘리베이터가 고립되지 않게)
        ev_end = any((xnodes.get(x) or {}).get('elev') or (xnodes.get(x) or {}).get('lift') for x in (a, b))
        # 횡단보도 표시는 60m 이하 링크, 또는 120m 이하이면서 곧은(현/길이 ≥ 0.97) 공원 밖 링크만
        # (원자료에 공원길 등 수백 m 링크가 횡단보도로 표시된 것이 있음. 넓은 도로의 곧은 횡단보도는 살림)
        Lc = L if L > 0 else tot
        straight = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0]) / tot if tot > 0 else 1.0
        # 60~120m는 링크 가운데가 차도(OSM 큰길 및 작은길)를 가로지르고(25m 안, 50도 넘게 엇갈림) 자전거길 및 숲길 이름이 아닐 때만
        # (곧은 링크만 남겨도 한강 자전거길 및 숲길 등 횡단보도가 아닌 링크가 섞이므로)
        long_cross = fl['CRSWK'] == '1' and 60 < Lc <= 120 and straight >= 0.97 and fl['PARK'] != '1'
        if fl['CRSWK'] == '1' and Lc <= 60: f |= 4
        if fl['OVRP'] == '1': f |= 2
        if fl['TNL'] == '1': f |= 32 | (0 if ev_end else 2)
        if fl['SBWY_NTW'] == '1': f |= 32 | (0 if ev_end else 2)
        if fl['PARK'] == '1': f |= 8
        if fl['BLDG'] == '1': f |= 128
        lb = math.degrees(math.atan2(ys[-1] - ys[0], xs[-1] - xs[0])) % 180
        votes = collections.Counter(); names = collections.Counter(); steps = 0; crosses = False
        for q in (0.25, 0.5, 0.75):
            d = q * tot; i = min(int(np.searchsorted(cum, d, side='right')) - 1, len(seg) - 1); t = (d - cum[i]) / seg[i] if seg[i] else 0
            px, py = xs[i] + (xs[i + 1] - xs[i]) * t, ys[i] + (ys[i + 1] - ys[i]) * t
            if long_cross and q == 0.5:
                # 차도(service 길은 빼고)가 이 링크를 실제로 가로질러야: 50도 넘게 엇갈린 차도 점이 링크 선에서 7m 안
                svc_ = _sample_ref.svc
                for j in tree.query_ball_point([px, py], 25):
                    db = abs(bear[j] - lb); db = min(db, 180 - db)
                    if kind[j] in (1, 2) and not svc_[j] and db >= 50 and _seg_dist(tree.data[j], xs, ys) <= 7: crosses = True; break
            for j in tree.query_ball_point([px, py], 22):
                db = abs(bear[j] - lb); db = min(db, 180 - db); k = kind[j]
                if k == 3 and db < 35 and math.hypot(*(tree.data[j] - [px, py])) < 10: steps += 1
                if db < 30 and k in (1, 2, 4):
                    votes[k] += 1
                    if rname[j]: names[rname[j]] += 1
        # 지하철 및 지하보도 출구 계단이 평지 인도 옆에 붙은 경우도 여기서 계단이 됨 → 만든 뒤 patch_walk_stairs.py로 뺌
        if steps >= 2 and not ev_end: f |= 2
        if long_cross and crosses and not any(re.search(r'자전거|숲길|산책|둘레길|트레킹|탐방', nm_) for nm_ in names): f |= 4
        if votes:
            top = votes.most_common(1)[0][0]
            f |= 1 if top == 1 else 16 if top == 2 else 8
        elif not (f & (4 | 2 | 128)):
            f |= 16 if fl['LNKG_TYPE_CD'][1:2] == '1' else 8     # 차도와 같이 쓰는 길은 골목, 아니면 보행로
        nm = g.name(names.most_common(1)[0][0]) if names else -1
        g.edge(ua, vb, cs, f, nm, L if L > 0 else None)
        stat[f & 31] += 1
    # 지하도 링크: 지하(32). 엘리베이터 및 리프트 없는 지하철 출입구에 닿는 링크는 계단으로 봄(2)
    n_ug = 0
    for lid, (a, b, L, cs, code) in ug_links.items():
        if a not in nodes or b not in nodes or (code and not code.startswith('1')): continue
        ua = g.node(nodes[a][0], nodes[a][1], ('n', a)); vb = g.node(nodes[b][0], nodes[b][1], ('n', b))
        f = 32
        ev_end = any((xnodes.get(x) or {}).get('elev') or (xnodes.get(x) or {}).get('lift') for x in (a, b))
        for x in (a, b):
            xn = xnodes.get(x)
            if xn and xn['t'] == '1' and not (xn.get('elev') or xn.get('lift')) and not ev_end: f |= 2
        g.edge(ua, vb, cs, f, -1, L if L > 0 else None); n_ug += 1
    n_oa_nodes, n_oa_edges = len(g.nx), len(g.eu)
    print('OA 그래프: 노드', n_oa_nodes, '길 조각', n_oa_edges, '(지하도', n_ug, ') flag mix', stat.most_common(8))
    # 서울 밖(경계 안쪽 150m 띠 포함)은 OSM 길
    seoul = seoul_polygon(geo_path)
    inner = seoul.buffer(-0.0015)
    segs = osm_segments(roads_path)
    mids = np.array([cs[len(cs) // 2] for cs, _, _ in segs])
    keep = ~shapely.contains_xy(inner, mids[:, 0], mids[:, 1])
    n_osm = 0
    for (cs, fl, nm), k in zip(segs, keep):
        if not k: continue
        g.edge(g.node(*cs[0]), g.node(*cs[-1]), cs, fl, g.name(nm)); n_osm += 1
    # 경계 띠의 OSM 노드를 가장 가까운 OA 노드(25m 안)에 이음
    oa_xy = np.c_[np.array(g.nx[:n_oa_nodes]) * kx, np.array(g.ny[:n_oa_nodes]) * ky]
    oa_tree = cKDTree(oa_xy)
    band = seoul.buffer(0.0015)
    osm_ids = np.arange(n_oa_nodes, len(g.nx))
    ox, oy = np.array(g.nx[n_oa_nodes:]), np.array(g.ny[n_oa_nodes:])
    inband = shapely.contains_xy(band, ox, oy)
    d, j = oa_tree.query(np.c_[ox[inband] * kx, oy[inband] * ky], k=1, distance_upper_bound=25)
    n_conn = 0
    for nid, dd, jj in zip(osm_ids[inband], d, j):
        if np.isfinite(dd):
            g.edge(int(nid), int(jj), [(g.nx[nid], g.ny[nid]), (g.nx[jj], g.ny[jj])], 0, -1, max(float(dd), 1.0)); n_conn += 1
    print('OSM(서울 밖, 경계 띠) 길 조각', n_osm, '경계 잇기', n_conn)
    g = drop_small_components(g, 300)
    extra = {'source': '서울시 자치구별 도보 네트워크(OA-21208, 2026-11-29 열린데이터광장 CSV 내려받기 491,082행) + OpenStreetMap(큰길, 길 이름, 계단, 서울 밖 길)',
             'oaNodes': n_oa_nodes, 'oaEdges': n_oa_edges}
    if safe_specs:
        safe_xy, notes = load_safe_points(safe_specs)
        more = []
        if lit_dir:
            lit_specs = [(p, '경도', '위도', 'utf-8-sig') for p in sorted(glob.glob(os.path.join(lit_dir, '*.csv')))]
            lit_xy, lit_notes = load_safe_points(lit_specs)
            if lit_xy is not None:
                more.append((lit_xy, 25, 0.8))
                n_lit = sum(int(re.search(r'([\d,]+)곳', x).group(1).replace(',', '')) for x in lit_notes)
                notes = notes + [f'보안등 {n_lit:,}곳(전국보안등정보표준데이터 서울 자치구별 파일: 25m 안 80% 이상이면 안심)']
        if safe_xy is not None:
            mark_safe(g, safe_xy, more=more); extra.update({'hasSafe': True, 'safeSource': notes})
    # 계단 없는 길로 닿지 않는 엘리베이터 및 리프트 노드는 50m 안의 계단 없는 큰 덩어리 노드에 이음(여의나루 등)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    eu_, ev_, fl_ = np.array(g.eu), np.array(g.ev), np.array(g.eflag)
    ok = (fl_ & 2) == 0
    NN = len(g.nx)
    _, lab = connected_components(coo_matrix((np.ones(int(ok.sum())), (eu_[ok], ev_[ok])), shape=(NN, NN)), directed=False)
    main = np.argmax(np.bincount(lab))
    mi = np.nonzero(lab == main)[0]
    mtree = cKDTree(np.c_[np.array(g.nx)[mi] * kx, np.array(g.ny)[mi] * ky])
    n_link = 0
    for nid, v in xnodes.items():
        key = ('n', nid)
        if key not in g.nid or not (v.get('elev') or v.get('lift')): continue
        i = g.nid[key]
        if lab[i] == main: continue
        d, j = mtree.query([g.nx[i] * kx, g.ny[i] * ky], k=1, distance_upper_bound=50)
        if np.isfinite(d):
            jj = int(mi[j])
            g.edge(i, jj, [(g.nx[i], g.ny[i]), (g.nx[jj], g.ny[jj])], 0, -1, max(float(d), 1.0)); n_link += 1
    print('엘리베이터 및 리프트 잇기(계단 없는 길)', n_link)
    # 역 엘리베이터, 리프트 및 지하철 출입구 노드(도보 네트워크와 같은 노드 ID)
    # 역 접근 노드: [그래프 노드, 경도, 위도, 종류(elev 엘리베이터, lift 리프트 및 ent 출입구), 역 이름, 노드 유형]
    st_nodes, cnt = [], collections.Counter()
    for nid, v in xnodes.items():
        key = ('n', nid)
        if key not in g.nid or not v.get('st'): continue
        kindname = 'elev' if v['elev'] else 'lift' if v['lift'] else 'ent' if v['t'] == '1' else None
        if not kindname: continue
        i = g.nid[key]
        st_nodes.append([i, round(v['x'], 6), round(v['y'], 6), kindname, v['st'], v['t']]); cnt[kindname] += 1
    print('역 접근 노드', dict(cnt), '역 수', len({x[4] for x in st_nodes}))
    extra['stationNodes'] = st_nodes
    write(g, out, extra)

if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'osm':
        from_osm(sys.argv[2], sys.argv[3], [spec.split('|') for spec in sys.argv[4:]])
    elif mode == 'seoul':
        rest = sys.argv[7:]
        safe = [a[5:].split('|') for a in rest if a.startswith('safe:')]
        elev = next((a[5:] for a in rest if a.startswith('elev:')), None)
        lift = next((a[5:] for a in rest if a.startswith('lift:')), None)
        ug = next((a[3:] for a in rest if a.startswith('ug:')), None)
        ovp = next((a[4:] for a in rest if a.startswith('ovp:')), None)
        lit = next((a[4:] for a in rest if a.startswith('lit:')), None)
        from_seoul(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6], safe, elev, lift, ug, ovp, lit)
    elif mode == 'oa21208':
        safe = []
        for spec in sys.argv[6:]:           # 경로|x열|y열|인코딩
            p_, x_, y_, e_ = spec.split('|'); safe.append((p_, x_, y_, e_))
        from_oa21208(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], safe)
