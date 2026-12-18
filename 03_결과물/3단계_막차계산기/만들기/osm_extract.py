# OSM(geofabrik 남한 2026-11-27)에서 서울 지도 타일, 검색 및 계단 자료 뽑기: 막차계산기 다운로드 버전 지도용
# 사용: python osm_extract.py <south-korea.osm.pbf> <출력 폴더>
import json, sys, time, os
import osmium

PBF, OUT = sys.argv[1], sys.argv[2]
W, S, E, N = 126.70, 37.38, 127.27, 37.75          # 서울 + 둘레
inb = lambda lon, lat: W <= lon <= E and S <= lat <= N

HW_MAJOR = {'motorway': ('highway', 6), 'motorway_link': ('highway', 11), 'trunk': ('highway', 7), 'trunk_link': ('highway', 11),
            'primary': ('major_road', 9), 'primary_link': ('major_road', 12), 'secondary': ('major_road', 10), 'secondary_link': ('major_road', 12),
            'tertiary': ('major_road', 11), 'tertiary_link': ('major_road', 12),
            'residential': ('minor_road', 13), 'unclassified': ('minor_road', 12), 'living_street': ('minor_road', 13), 'road': ('minor_road', 13),
            'service': ('minor_road', 14), 'pedestrian': ('path', 13), 'footway': ('path', 14), 'path': ('path', 14), 'steps': ('path', 14),
            'cycleway': ('path', 14), 'track': ('path', 14), 'corridor': ('path', 15), 'bridleway': ('path', 14)}
RAIL = {'rail', 'subway', 'light_rail', 'monorail', 'narrow_gauge'}
LANDUSE = {('leisure', 'park'): 'park', ('leisure', 'garden'): 'park', ('leisure', 'playground'): 'playground', ('leisure', 'pitch'): 'pitch',
           ('leisure', 'golf_course'): 'golf_course', ('leisure', 'nature_reserve'): 'nature_reserve', ('landuse', 'grass'): 'grass',
           ('landuse', 'forest'): 'forest', ('natural', 'wood'): 'wood', ('natural', 'scrub'): 'scrub', ('natural', 'grassland'): 'grassland',
           ('landuse', 'recreation_ground'): 'park', ('landuse', 'cemetery'): 'cemetery', ('landuse', 'military'): 'military',
           ('landuse', 'industrial'): 'industrial', ('amenity', 'school'): 'school', ('amenity', 'university'): 'university',
           ('amenity', 'college'): 'college', ('amenity', 'hospital'): 'hospital', ('landuse', 'railway'): 'railway',
           ('aeroway', 'aerodrome'): 'aerodrome', ('natural', 'sand'): 'sand', ('natural', 'beach'): 'beach', ('landuse', 'meadow'): 'grass',
           ('leisure', 'stadium'): 'pitch', ('leisure', 'sports_centre'): 'pitch', ('landuse', 'farmland'): 'farmland'}
PLACE = {'city': ('locality', 4), 'borough': ('locality', 10), 'town': ('locality', 9), 'suburb': ('neighbourhood', 12),
         'quarter': ('neighbourhood', 13), 'neighbourhood': ('neighbourhood', 15)}
SEARCH_KEYS = ('amenity', 'shop', 'tourism', 'office', 'leisure', 'building', 'railway', 'public_transport', 'place', 'historic',
               'healthcare', 'man_made', 'highway', 'landuse', 'natural', 'sport', 'craft', 'club', 'emergency')

files = {k: open(os.path.join(OUT, f'{k}.ndjson'), 'w', encoding='utf-8') for k in
         ('roads', 'water', 'landuse', 'buildings', 'places', 'search', 'steps', 'entrances', 'transit')}
cnt = {k: 0 for k in files}

def put(layer, geom, props):
    files[layer].write(json.dumps({'type': 'Feature', 'geometry': geom, 'properties': props}, ensure_ascii=False, separators=(',', ':')) + '\n')
    cnt[layer] += 1

def rnd(c):
    return [round(c[0], 6), round(c[1], 6)]

def way_coords(w):
    out = []
    for n in w.nodes:
        try:
            out.append(rnd((n.lon, n.lat)))
        except osmium.InvalidLocationError:
            return None
    return out

def ring_coords(r):
    out = []
    for n in r:
        try:
            out.append(rnd((n.lon, n.lat)))
        except osmium.InvalidLocationError:
            return None
    return out

def area_geom(a):
    polys = []
    for outer in a.outer_rings():
        o = ring_coords(outer)
        if not o or len(o) < 4:
            continue
        rings = [o]
        for inner in a.inner_rings(outer):
            i = ring_coords(inner)
            if i and len(i) >= 4:
                rings.append(i)
        polys.append(rings)
    if not polys:
        return None
    return {'type': 'Polygon', 'coordinates': polys[0]} if len(polys) == 1 else {'type': 'MultiPolygon', 'coordinates': polys}

def any_in(coords):
    return any(inb(c[0], c[1]) for c in coords[:: max(1, len(coords) // 8)] + [coords[-1]])

def name_of(t):
    return t.get('name:ko') or t.get('name') or ''

def search_kind(t):
    for k in ('railway', 'public_transport', 'amenity', 'shop', 'tourism', 'office', 'leisure', 'healthcare', 'historic', 'place', 'building', 'landuse', 'natural', 'man_made', 'highway', 'sport', 'craft', 'club', 'emergency'):
        if k in t:
            return f'{k}={t[k]}'
    return ''

t0 = time.time()
keys = ('highway', 'railway', 'building', 'landuse', 'leisure', 'natural', 'waterway', 'water', 'amenity', 'shop', 'tourism', 'office',
        'place', 'public_transport', 'historic', 'healthcare', 'man_made', 'aeroway', 'sport', 'craft', 'club', 'emergency', 'type')
fp = osmium.FileProcessor(PBF).with_locations().with_areas().with_filter(osmium.filter.KeyFilter(*keys))
n = 0
for o in fp:
    n += 1
    if n % 2000000 == 0:
        print(f'{n:,} objects {time.time() - t0:.0f}s', {k: v for k, v in cnt.items()}, flush=True)
    t = o.tags
    if o.is_node():
        lon, lat = o.location.lon, o.location.lat
        if not inb(lon, lat):
            continue
        pt = {'type': 'Point', 'coordinates': rnd((lon, lat))}
        nm = name_of(t)
        if t.get('place') in PLACE and nm:
            kind, mz = PLACE[t['place']]
            put('places', pt, {'kind': kind, 'kind_detail': t['place'], 'name': nm, 'min_zoom': mz, 'population_rank': 0})
        if t.get('railway') == 'subway_entrance' or t.get('entrance') == 'subway':
            put('entrances', pt, {'name': nm, 'ref': t.get('ref', ''), 'wheelchair': t.get('wheelchair', ''), 'id': o.id})
        if t.get('railway') in ('station', 'halt') or t.get('public_transport') == 'station':
            put('transit', pt, {'name': nm, 'railway': t.get('railway', ''), 'station': t.get('station', ''), 'subway': t.get('subway', ''),
                                'line': t.get('line', '') or t.get('ref', ''), 'operator': t.get('operator', ''), 'id': o.id})
        if t.get('highway') == 'elevator' or t.get('highway') == 'steps':
            put('steps', pt, {'kind': t.get('highway')})
        if nm and any(k in t for k in SEARCH_KEYS):
            put('search', pt, {'n': nm, 'k': search_kind(t), 'a': t.get('addr:full') or ' '.join(x for x in (t.get('addr:street', ''), t.get('addr:housenumber', '')) if x)})
    elif o.is_way():
        hw, rw = t.get('highway'), t.get('railway')
        ww = t.get('waterway')
        if hw in HW_MAJOR or rw in RAIL or ww in ('river', 'stream', 'canal', 'drain'):
            cs = way_coords(o)
            if not cs or len(cs) < 2 or not any_in(cs):
                continue
            g = {'type': 'LineString', 'coordinates': cs}
            if hw in HW_MAJOR:
                kind, mz = HW_MAJOR[hw]
                p = {'kind': kind, 'kind_detail': hw, 'min_zoom': mz}
                nm = name_of(t)
                if nm: p['name'] = nm
                if t.get('ref'): p['ref'] = t['ref']
                if t.get('tunnel') in ('yes', 'building_passage', 'culvert'): p['tunnel'] = 1
                if t.get('bridge') == 'yes': p['bridge'] = 1
                if t.get('layer'): p['layer'] = t['layer']
                put('roads', g, p)
                if hw == 'steps':
                    put('steps', g, {'kind': 'steps', 'id': o.id, 'conveying': t.get('conveying', ''), 'ramp': t.get('ramp', '')})
            elif rw in RAIL:
                p = {'kind': 'rail', 'kind_detail': rw, 'min_zoom': 10}
                if t.get('tunnel') in ('yes',) or t.get('location') == 'underground' or rw == 'subway' and t.get('tunnel') != 'no' and t.get('bridge') != 'yes' and t.get('embankment') is None:
                    p['tunnel'] = 1 if t.get('tunnel') == 'yes' or t.get('location') == 'underground' else 0
                nm = name_of(t)
                if nm: p['name'] = nm
                put('roads', g, p)
            else:
                put('water', g, {'kind': 'river' if ww in ('river', 'canal') else 'stream', 'name': name_of(t), 'min_zoom': 12})
    elif o.is_area():
        if 'building' not in t and not any((k, t.get(k)) in LANDUSE for k in ('leisure', 'landuse', 'natural', 'amenity', 'aeroway')) \
                and not (t.get('natural') == 'water' or t.get('waterway') == 'riverbank' or t.get('landuse') in ('reservoir', 'basin')) \
                and not (name_of(t) and any(k in t for k in SEARCH_KEYS)):
            continue
        g = area_geom(o)
        if not g:
            continue
        ring = g['coordinates'][0] if g['type'] == 'Polygon' else g['coordinates'][0][0]
        if not any_in(ring):
            continue
        if t.get('natural') == 'water' or t.get('waterway') == 'riverbank' or t.get('landuse') in ('reservoir', 'basin'):
            put('water', g, {'kind': 'water', 'kind_detail': t.get('water', ''), 'name': name_of(t), 'min_zoom': 0})
        lu = next((LANDUSE[(k, t.get(k))] for k in ('leisure', 'landuse', 'natural', 'amenity', 'aeroway') if (k, t.get(k)) in LANDUSE), None)
        if lu:
            put('landuse', g, {'kind': lu, 'name': name_of(t)})
        if 'building' in t and t.get('building') != 'no':
            put('buildings', g, {'kind': 'building'})
        nm = name_of(t)
        if nm and any(k in t for k in SEARCH_KEYS):
            xs = [c[0] for c in ring]; ys = [c[1] for c in ring]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            put('search', {'type': 'Point', 'coordinates': [round(cx, 6), round(cy, 6)]},
                {'n': nm, 'k': search_kind(t), 'a': t.get('addr:full') or ' '.join(x for x in (t.get('addr:street', ''), t.get('addr:housenumber', '')) if x)})
for f in files.values():
    f.close()
print('done', f'{time.time() - t0:.0f}s', cnt, flush=True)
