"""OSM에서 철도 노선(route=subway, light_rail, train 및 monorail 관계)과 그 길(way) 좌표를 뽑음.
사용: python osm_rail.py <geofabrik .osm.pbf> <osm 폴더>\rail.json [minlon minlat maxlon maxlat] (build_transit.py가 지하철 및 철도 선로 모양에 씀)"""
import sys, json, osmium
PBF, OUT = sys.argv[1], sys.argv[2]
BB = tuple(map(float, sys.argv[3:7])) if len(sys.argv) > 6 else (126.3, 36.6, 128.0, 38.1)
ROUTES = {'subway', 'light_rail', 'train', 'monorail', 'railway'}

class Rel(osmium.SimpleHandler):
    def __init__(self):
        super().__init__(); self.rels = []
    def relation(self, r):
        t = dict(r.tags)
        if t.get('type') in ('route', 'route_master') and t.get('route') in ROUTES or t.get('route_master') in ROUTES:
            self.rels.append({'id': r.id, 'tags': t, 'members': [(m.type, m.ref, m.role) for m in r.members]})

h = Rel(); h.apply_file(PBF)
need = {ref for R in h.rels for (ty, ref, role) in R['members'] if ty == 'w'}
print('relations', len(h.rels), 'member ways', len(need), flush=True)

class Ways(osmium.SimpleHandler):
    def __init__(self):
        super().__init__(); self.ways = {}
    def way(self, w):
        t = w.tags.get('railway')
        if w.id in need or t in ('subway', 'rail', 'light_rail', 'monorail', 'narrow_gauge'):
            try:
                pts = [(n.ref, round(n.location.lon, 7), round(n.location.lat, 7)) for n in w.nodes]
            except osmium.InvalidLocationError:
                return
            if not any(BB[0] <= x <= BB[2] and BB[1] <= y <= BB[3] for _, x, y in pts):
                return
            self.ways[w.id] = {'n': [p[0] for p in pts], 'c': [[p[1], p[2]] for p in pts], 'railway': t, 'name': w.tags.get('name'),
                               'service': w.tags.get('service'), 'usage': w.tags.get('usage'), 'tunnel': w.tags.get('tunnel'), 'level': w.tags.get('layer')}
hw = Ways(); hw.apply_file(PBF, locations=True, idx='sparse_mem_array')
print('ways kept', len(hw.ways), flush=True)
json.dump({'rels': h.rels, 'ways': hw.ways}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False)
