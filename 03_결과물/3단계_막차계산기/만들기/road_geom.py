# -*- coding: utf-8 -*-
"""콘솔 지도 선을 도로망(표준노드링크)을 따라가게 다시 그리는 후처리.

정류소끼리 직선으로 이은 선(반딧불이01)을 도로망 최단 경로로 바꿈. 자료 파일의 도형 키만 더하거나 바꾸고,
다른 내용은 고치기 전과 같게 둠(저장 형식도 원래 빌더와 같게).

  python road_geom.py firefly          # data/firefly.json에 line(도로선) 키를 더함 + console_plans.json f6.ff_line 바꿈

도로망: 02_가공데이터/지도_도로망/서울_도로망.gpkg 의 '링크_전체'(방향 있는 차도 링크, WGS84).
정류소는 가까운 링크(60m 안, 최대 6개)에 붙이고, 앞 정류소의 링크 → 뒤 정류소의 링크 사이 최단 경로(방향 지킴)를 고름.
같은 링크 안에서 순서가 맞으면 그 조각만 씀. 경로가 직선 거리의 3배를 넘거나 못 찾으면 그 구간은 직선으로 두고 알림.
"""
import json
import math
import os
import sqlite3
import sys

import networkx as nx
import numpy as np
import shapely
import shapely.ops

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
PROJ = os.path.abspath(os.path.join(APP, '..', '..'))
GPKG = os.path.join(PROJ, '02_가공데이터', '지도_도로망', '서울_도로망.gpkg')
MX, MY = 111320.0 * math.cos(math.radians(37.55)), 110540.0
SNAP_M, SNAP_K, DETOUR = 60.0, 6, 3.0


def _wkb(blob):
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    return bytes(blob[8 + env:])


def xy(lon, lat):
    return (lon * MX, lat * MY)


class Roads:
    def __init__(self):
        con = sqlite3.connect(GPKG)
        rows = con.execute('select geom, F_NODE, T_NODE from "링크_전체"').fetchall()
        con.close()
        self.lines, self.fn, self.tn = [], [], []
        for g, f, t in rows:
            geo = shapely.from_wkb(_wkb(g))
            if geo.geom_type == 'MultiLineString':
                geo = shapely.line_merge(geo)
                if geo.geom_type != 'LineString':
                    geo = max(geo.geoms, key=lambda x: x.length)
            c = np.asarray(geo.coords)[:, :2]
            self.lines.append(shapely.LineString(np.c_[c[:, 0] * MX, c[:, 1] * MY]))
            self.fn.append(f)
            self.tn.append(t)
        self.tree = shapely.STRtree(self.lines)
        G = nx.DiGraph()
        for i, ln in enumerate(self.lines):
            f, t, w = self.fn[i], self.tn[i], ln.length
            if not G.has_edge(f, t) or G[f][t]['w'] > w:
                G.add_edge(f, t, w=w, i=i)
        self.G = G

    def cands(self, p):
        pt = shapely.Point(p)
        idx = self.tree.query(pt.buffer(SNAP_M))
        out = []
        for i in idx:
            d = self.lines[i].distance(pt)
            if d <= SNAP_M:
                out.append((d, int(i), self.lines[i].project(pt)))
        out.sort()
        return out[:SNAP_K]

    def piece(self, i, a, b):
        """링크 i의 a~b(m, 앞에서부터) 조각 좌표"""
        ln = self.lines[i]
        if b - a < 0.5:
            return [ln.interpolate(a).coords[0]]
        seg = shapely.ops.substring(ln, a, b)
        return list(seg.coords)

    def route(self, p, q):
        """p → q(투영 좌표 m) 도로 경로 좌표 목록과 길이. 못 찾으면 None"""
        cp, cq = self.cands(p), self.cands(q)
        best = None
        for dp, i, ap in cp:
            for dq, j, aq in cq:
                if i == j and aq >= ap:
                    L = aq - ap + dp + dq
                    if best is None or L < best[0]:
                        best = (L, [p] + self.piece(i, ap, aq) + [q])
                    continue
                s, t = self.tn[i], self.fn[j]
                try:
                    L = nx.shortest_path_length(self.G, s, t, weight='w') if s != t else 0.0
                except nx.NetworkXNoPath:
                    continue
                L += (self.lines[i].length - ap) + aq + dp + dq
                if best is not None and L >= best[0]:
                    continue
                path = nx.shortest_path(self.G, s, t, weight='w') if s != t else [s]
                pts = [p] + self.piece(i, ap, self.lines[i].length)
                for u, v in zip(path[:-1], path[1:]):
                    pts += list(self.lines[self.G[u][v]['i']].coords)
                pts += self.piece(j, 0.0, aq) + [q]
                best = (L, pts)
        return best


def to_ll(pts, nd=6):
    out = []
    for x, y in pts:
        c = [round(y / MY, nd), round(x / MX, nd)]
        if not out or out[-1] != c:
            out.append(c)
    return out


def simplify_ll(ll, tol_m=2.0):
    if len(ll) < 3:
        return ll
    ln = shapely.LineString([(lon * MX, lat * MY) for lat, lon in ll]).simplify(tol_m, preserve_topology=False)
    return to_ll(ln.coords)


def road_line(R, stops_ll, label):
    """정류소 [(lat, lon)…] 차례대로 도로를 따라 이은 [[lat, lon]…]. 못 이은 구간은 직선으로 두고 찍음"""
    out, bad, tot, straight = [], [], 0.0, 0.0
    P = [xy(lon, lat) for lat, lon in stops_ll]
    for k in range(len(P) - 1):
        p, q = P[k], P[k + 1]
        d = math.dist(p, q)
        r = R.route(p, q)
        if r is None or r[0] > max(DETOUR * d, d + 400):
            bad.append((k, round(d), None if r is None else round(r[0])))
            seg = [p, q]
            straight += d
        else:
            # 정류소 좌표(도로에서 최대 60m)로 꺾여 들어갔다 나오는 가시를 없애려고 도로 위 붙은 점끼리만 이음
            seg = r[1][1:-1] if len(r[1]) > 2 else r[1]
            tot += r[0]
        ll = to_ll(seg)
        out += ll if not out else ll[1:]
    print(f'[{label}] 구간 {len(P) - 1}개, 도로 경로 {tot / 1000:.1f}km, 직선으로 둔 구간 {len(bad)}개 {straight:.0f}m {bad[:8]}')
    return simplify_ll(out)


def off_road(R, ll, gap=25.0, minlen=300.0):
    """선 위 10m 간격 점 중 도로에서 gap m 넘게 떨어진 연속 구간(길이 minlen 넘는 것) 목록"""
    ln = shapely.LineString([xy(lon, lat) for lat, lon in ll])
    n = max(2, int(ln.length // 10))
    pts = [ln.interpolate(t) for t in np.linspace(0, ln.length, n)]
    far = []
    for pt in pts:
        idx = R.tree.query(pt.buffer(gap))
        far.append(not any(R.lines[i].distance(pt) <= gap for i in idx))
    runs, cur = [], 0
    for f in far + [False]:
        if f:
            cur += 1
        else:
            if cur * (ln.length / n) > minlen:
                runs.append(round(cur * ln.length / n))
            cur = 0
    return runs


def do_firefly():
    fp = os.path.join(APP, 'data', 'firefly.json')
    raw = open(fp, 'rb').read()
    F = json.loads(raw)
    # 원래 저장 형식 확인(json.dumps(ensure_ascii=False))
    assert json.dumps(F, ensure_ascii=False).encode('utf-8') == raw, 'firefly.json 저장 형식이 예상과 다름'
    R = Roads()
    stops = [(s['y'], s['x']) for s in F['stops']]
    if F['stops'][0]['nm'] != F['stops'][-1]['nm']:
        stops.append(stops[0])          # 순환 노선: 마지막 정류소 → 처음 정류소
    line = road_line(R, stops, 'firefly')
    print('  도로에서 25m 넘게 벗어난 300m 넘는 구간:', off_road(R, line), '/ 고치기 전:', off_road(R, [list(s) for s in stops]))
    pp = os.path.join(APP, 'data', 'console_plans.json')
    praw = open(pp, 'rb').read()
    P = json.loads(praw)
    assert json.dumps(P, ensure_ascii=False, separators=(',', ':')).encode('utf-8') == praw, 'console_plans.json 저장 형식이 예상과 다름'
    ffl = P['f6'].get('ff_line')
    print('  console_plans f6.ff_line 점', len(ffl) if ffl else None, '예시', ffl[:2] if ffl else None)
    F2 = dict(F)
    F2['line'] = line
    open(fp, 'wb').write(json.dumps(F2, ensure_ascii=False).encode('utf-8'))
    if ffl:
        nd = len(str(ffl[0][0]).split('.')[-1])
        P['f6']['ff_line'] = [[round(a, nd), round(b, nd)] for a, b in line] if isinstance(ffl[0], list) else ffl
        open(pp, 'wb').write(json.dumps(P, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    # 도형 말고 같은지
    G2 = json.loads(open(fp, 'rb').read()); G2.pop('line'); F0 = dict(F); F0.pop('line', None)
    assert G2 == F0
    Q2 = json.loads(open(pp, 'rb').read()); Q2['f6'].pop('ff_line'); P0 = json.loads(praw); P0['f6'].pop('ff_line', None)
    assert Q2 == P0
    print('  썼음: firefly.json(line 점', len(line), '), console_plans.json f6.ff_line')


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'firefly'
    if what == 'firefly':
        do_firefly()
    else:
        sys.exit('알 수 없는 대상: ' + what)
