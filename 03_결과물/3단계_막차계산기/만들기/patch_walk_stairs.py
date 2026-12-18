# -*- coding: utf-8 -*-
"""walk.bin의 계단 표시(eflag 2)만 다시 판정해 덮어쓴다. 노드 및 조각 번호와 다른 배열은 그대로다.

build_walk.py(서울)는 OSM 계단이 도보 링크와 나란히 10m 안에 있으면 그 링크 전체를 계단으로 표시한다.
그래서 지하철역 및 지하보도 출입구 계단이 평지 인도 옆에 붙어 있으면 인도가 계단이 된다
(예: 연세대학교앞 정류소 → 연세로 교차로 성산로 인도 93m, 신촌역 출구 옆 신촌로 인도).
이 스크립트는 두 경우의 표시를 뺀다.
  1) 원자료(OA-21208)에 육교, 터널 및 지하철망 표시가 없는 링크에서, 지하나 실내 쪽으로 이어지는 OSM 계단
     (끝 노드가 출입구 노드이거나 지하나 실내 길 노드이거나 그 3m 안, 또는 계단 자체가 tunnel, indoor 또는 layer<0)을
     빼고 다시 셌을 때 계단 점이 2개 미만인 링크
  2) 원자료에 터널이나 지하철망 표시가 있어도 차도와 같이 쓰는 링크(링크 유형 둘째 자리 1, 예: 철교 밑 굴다리 차도 옆길)
     (지하(32) 표시는 그대로 둠)
내려가는 계단 자체는 원자료의 터널 및 지하철망 링크와 OA-21213 지하도 링크(build_walk.py가 따로 계단 표시)가 맡는다.

  python patch_walk_stairs.py extract <osm.pbf> <out.json>      # OSM 계단과 지하 및 실내 쪽 노드 좌표 뽑기(pbf 읽기 5~30분)
  python patch_walk_stairs.py apply <osm_exit.json> [--write]   # 바뀔 조각 수를 세고, --write면 data/walk.bin.gz를 고침
build_walk.py로 walk.bin을 다시 만들면 이 스크립트도 다시 실행한다.
"""
import csv, gzip, json, math, os, re, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
PROJ = os.path.dirname(os.path.dirname(APP))
OA = os.path.join(PROJ, '01_원천데이터', '지도_도로망', 'OA-21208_도보네트워크', 'OA-21208_도보네트워크_서울전체_CSV내려받기_20261129.csv')
BOX = (126.70, 37.38, 127.27, 37.75)
KX, KY = 111320 * math.cos(math.radians(37.55)), 110540
NEAR_M = 3.0


def extract(pbf, out):
    import osmium
    W, S, E, N = BOX
    inb = lambda x, y: W <= x <= E and S <= y <= N
    def neg(v):
        try: return float(v) < 0
        except (TypeError, ValueError): return False
    t0 = time.time()
    fp = osmium.FileProcessor(osmium.io.FileBuffer(open(pbf, 'rb').read(), 'pbf')).with_locations() \
        .with_filter(osmium.filter.KeyFilter('highway', 'railway', 'entrance'))
    steps, under = [], {}
    for o in fp:
        t = o.tags
        if o.is_node():
            if 'entrance' in t or t.get('railway') == 'subway_entrance':
                if inb(o.location.lon, o.location.lat): under[o.id] = (round(o.location.lon, 7), round(o.location.lat, 7))
            continue
        hw = t.get('highway') if o.is_way() else None
        if hw is None: continue
        try: nd = [(n.ref, round(n.lon, 7), round(n.lat, 7)) for n in o.nodes]
        except osmium.InvalidLocationError: continue
        if not any(inb(x, y) for _, x, y in nd): continue
        if hw == 'steps':
            steps.append({'id': o.id, 'ids': [nd[0][0], nd[-1][0]], 'cs': [(x, y) for _, x, y in nd],
                          'tunnel': t.get('tunnel', ''), 'layer': t.get('layer', ''), 'indoor': t.get('indoor', '')})
        elif t.get('tunnel') in ('yes', 'building_passage') or neg(t.get('layer')) or t.get('indoor') == 'yes' or hw == 'corridor':
            for i, x, y in nd: under[i] = (x, y)
    json.dump({'steps': steps, 'under': {str(k): v for k, v in under.items()}}, open(out, 'w', encoding='utf-8'))
    print('OSM 계단', len(steps), '지하 및 실내 쪽 노드', len(under), f'{time.time() - t0:.0f}초')


def load_walk():
    meta = json.load(open(os.path.join(APP, 'data', 'walk_meta.json'), encoding='utf-8'))
    raw = gzip.open(os.path.join(APP, 'data', 'walk.bin.gz'), 'rb').read()
    A = {nm: np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder('<'), count=n, offset=off) for nm, dt, off, n in meta['arrays']}
    off = next(o for nm, _, o, _ in meta['arrays'] if nm == 'eflag')
    return meta, raw, A, off


def oa_links(A):
    """walk 조각 → OA-21208 링크. 양 끝 좌표(1e-5도 반올림)로 맞추고, 안 맞으면(링크가 나뉜 조각)
    양 끝과 가운데가 모두 1.5m 안에 드는 링크로 맞춤"""
    from scipy.spatial import cKDTree
    nodes, links = {}, []
    rd = csv.reader(open(OA, encoding='cp949', newline='')); head = next(rd)
    for r in rd:
        d = dict(zip(head, r))
        if d['노드링크 유형'] == 'NODE':
            m = re.match(r'POINT\s*\(([\d.]+) ([\d.]+)\)', d['노드 WKT'] or '')
            if m: nodes[int(d['노드 ID'])] = (float(m[1]), float(m[2]))
        else:
            links.append(d)
    R = lambda p: (round(p[0] * 1e5), round(p[1] * 1e5))
    L, LS, P, PI = {}, [], [], []
    for d in links:
        if not (d['링크 유형 코드'] or '1').startswith('1'): continue
        cs = [(float(x), float(y)) for x, y in re.findall(r'([\d.]+) ([\d.]+)', d['링크 WKT'])]
        if len(cs) < 2: continue
        pa = nodes.get(int(d['시작노드 ID']), cs[0])
        pb = nodes.get(int(d['종료노드 ID']), cs[-1])
        L.setdefault((R(pa), R(pb)), d); L.setdefault((R(pb), R(pa)), d)
        k = len(LS); xy = np.array(cs) * [KX, KY]; LS.append((d, xy))
        for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
            n = max(1, int(math.hypot(x2 - x1, y2 - y1) // 4))
            for i in range(n + 1):
                P.append((x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n)); PI.append(k)
    T = cKDTree(np.array(P)); PI = np.array(PI)
    def sd(p, xy):
        a, b = xy[:-1], xy[1:]; ab = b - a; l2 = (ab ** 2).sum(1)
        t = np.clip(((p - a) * ab).sum(1) / np.where(l2 == 0, 1, l2), 0, 1)
        return float(np.min(np.hypot(*(a + ab * t[:, None] - p).T)))
    nx, ny = A['nx'] / 1e6, A['ny'] / 1e6
    def find(e):
        u, v = A['eu'][e], A['ev'][e]
        d = L.get((R((nx[u], ny[u])), R((nx[v], ny[v]))))
        if d is not None: return d
        g0, g1 = A['goff'][e], A['goff'][e + 1]
        xs = np.concatenate([[nx[u]], A['gxy'][g0 * 2:g1 * 2:2] / 1e6, [nx[v]]]) * KX
        ys = np.concatenate([[ny[u]], A['gxy'][g0 * 2 + 1:g1 * 2:2] / 1e6, [ny[v]]]) * KY
        pts = [np.array((xs[0], ys[0])), np.array((xs[-1], ys[-1])), np.array((xs[len(xs) // 2] + xs[(len(xs) - 1) // 2], ys[len(ys) // 2] + ys[(len(ys) - 1) // 2])) / 2]
        for k in sorted(set(PI[T.query_ball_point(pts[2], 6)])):
            if all(sd(p, LS[k][1]) <= 1.5 for p in pts): return LS[k][0]
        return None
    return find


def apply(src, write):
    from scipy.spatial import cKDTree
    D = json.load(open(src, encoding='utf-8'))
    U = {int(k): v for k, v in D['under'].items()}
    UT = cKDTree(np.array([(x * KX, y * KY) for x, y in U.values()]))
    def neg(v):
        try: return float(v) < 0
        except (TypeError, ValueError): return False
    def is_exit(s):
        if s['tunnel'] in ('yes', 'building_passage') or s['indoor'] == 'yes' or neg(s['layer']): return True
        for i, (x, y) in zip(s['ids'], (s['cs'][0], s['cs'][-1])):
            if i in U or UT.query_ball_point((x * KX, y * KY), NEAR_M): return True
        return False
    pts, bear, ext = [], [], []
    n_exit = 0
    for s in D['steps']:
        x_ = is_exit(s); n_exit += x_
        for (x1, y1), (x2, y2) in zip(s['cs'], s['cs'][1:]):          # build_walk._sample_ref와 같은 10m 점
            dx, dy = (x2 - x1) * KX, (y2 - y1) * KY; L = math.hypot(dx, dy)
            if L < 0.5: continue
            b = math.degrees(math.atan2(dy, dx)) % 180; n = max(1, int(L // 10))
            for i in range(n + 1):
                t = i / n; pts.append(((x1 + (x2 - x1) * t) * KX, (y1 + (y2 - y1) * t) * KY)); bear.append(b); ext.append(x_)
    T = cKDTree(np.array(pts)); bear = np.array(bear); ext = np.array(ext)
    print('OSM 계단', len(D['steps']), '그 가운데 지하나 실내로 이어지는 계단', n_exit)

    meta, raw, A, off = load_walk()
    ef = A['eflag'].copy(); goff, gxy, nx, ny = A['goff'], A['gxy'], A['nx'], A['ny']
    link = oa_links(A)
    def steps_hits(e):
        xs = np.concatenate([[nx[A['eu'][e]]], gxy[goff[e] * 2:goff[e + 1] * 2:2], [nx[A['ev'][e]]]]) / 1e6 * KX
        ys = np.concatenate([[ny[A['eu'][e]]], gxy[goff[e] * 2 + 1:goff[e + 1] * 2:2], [ny[A['ev'][e]]]]) / 1e6 * KY
        seg = np.hypot(np.diff(xs), np.diff(ys)); cum = np.concatenate([[0], np.cumsum(seg)]); tot = cum[-1] if cum[-1] > 0 else 1
        lb = math.degrees(math.atan2(ys[-1] - ys[0], xs[-1] - xs[0])) % 180
        a = g = 0
        for q in (0.25, 0.5, 0.75):
            d = q * tot; i = min(int(np.searchsorted(cum, d, side='right')) - 1, len(seg) - 1); t = (d - cum[i]) / seg[i] if seg[i] else 0
            px, py = xs[i] + (xs[i + 1] - xs[i]) * t, ys[i] + (ys[i + 1] - ys[i]) * t
            for j in T.query_ball_point([px, py], 10):
                db = abs(bear[j] - lb); db = min(db, 180 - db)
                if db < 35: a += 1; g += not ext[j]
        return a, g
    out = {'1_출구계단만': [], '2_차도굴다리': []}
    kept_ug = 0
    for e in np.nonzero(ef & 2)[0]:
        e = int(e); d = link(e)
        if d is None: continue                                            # OA-21213 지하도 링크 및 서울 밖 OSM 길은 그대로
        if d['육교'] == '1': continue
        a, g = steps_hits(e)
        if d['터널'] == '1' or d['지하철네트워크'] == '1':
            if (d['링크 유형 코드'] or '')[1:2] == '1' and g < 2: out['2_차도굴다리'].append(e)
            continue
        if a >= 2 and g < 2:
            # 지하(32) 길에 바로 이어지는 짧은 조각(15m 미만)은 내려가는 계단 자체일 수 있어 그대로 둠
            # (원자료는 출구 노드에서 지하로 가는 링크에 계단을 둠: 출구 노드 사이 지상 인도는 뺌)
            if A['elen'][e] < 15 and any(ef[A['adj'][k]] & 32 for x in (A['eu'][e], A['ev'][e]) for k in range(A['aoff'][x], A['aoff'][x + 1])):
                kept_ug += 1; continue
            out['1_출구계단만'].append(e)
    print('지하 길에 닿아 그대로 둔 조각', kept_ug)
    for k, v in out.items():
        print(k, len(v), '조각, 길이 합', round(float(A['elen'][v].sum())), 'm')
    for e in (133245, 136371, 133103, 137782, 136017):
        print('  조각', e, '계단 표시', bool(ef[e] & 2), '→ 뺌' if any(e in v for v in out.values()) else '→ 그대로')
    if not write:
        return
    for v in out.values():
        ef[v] &= ~np.uint8(2)
    buf = bytearray(raw); buf[off:off + len(ef)] = ef.tobytes()
    dst = os.path.join(APP, 'data', 'walk.bin.gz')
    with gzip.GzipFile(dst + '.tmp', 'wb', compresslevel=9, mtime=0) as f:
        f.write(bytes(buf))
    os.replace(dst + '.tmp', dst)
    print('고침:', dst, '계단 표시', int((A['eflag'] & 2 > 0).sum()), '→', int((ef & 2 > 0).sum()))


if __name__ == '__main__':
    if len(sys.argv) >= 4 and sys.argv[1] == 'extract':
        extract(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 3 and sys.argv[1] == 'apply':
        apply(sys.argv[2], '--write' in sys.argv)
    else:
        print(__doc__)
