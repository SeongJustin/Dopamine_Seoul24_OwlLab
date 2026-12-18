# 장소 검색 목록: OSM 이름 있는 곳 + 지하철역 + 행정동 + N버스 정류소 → data/search.json
# 사용: python build_search.py <osm/search.ndjson> <막차계산기 자료 폴더> <행정동 geojson> <out.json> [transit.json]
#   transit.json을 주면 지하철역은 그 역 묶음(1~9호선 시각표 역, 서울 밖 역 포함)으로, 없으면 역 연계표(지하철역_N버스_연계.csv, 서울 안)로
import csv, json, sys, collections
SRC, D14, GEO, OUT = sys.argv[1:5]
TRANSIT = sys.argv[5] if len(sys.argv) > 5 else None
KINDS = ['지하철역', '동', 'N버스 정류소', '버스정류장', '역', '교차로', '아파트·주거', '음식점', '카페', '술집', '편의점·마트',
         '학교', '병원·약국', '공원', '숙소', '관광·문화', '공공기관', '은행', '종교', '가게', '회사', '건물', '다리', '산', '장소']
KI = {k: i for i, k in enumerate(KINDS)}

def kind(k):
    key, _, v = k.partition('=')
    if key == 'railway' or (key == 'public_transport' and v == 'station'):
        return '역'
    if key in ('public_transport', 'highway') and v in ('platform', 'stop_position', 'bus_stop'):
        return '버스정류장'
    if key == 'highway' and v == 'traffic_signals':
        return '교차로'
    if key == 'highway':
        return None
    if (key == 'building' and v in ('apartments', 'residential', 'terrace', 'house', 'dormitory')) or (key == 'landuse' and v == 'residential'):
        return '아파트·주거'
    if key == 'amenity':
        if v in ('restaurant', 'fast_food', 'food_court'): return '음식점'
        if v in ('cafe', 'ice_cream'): return '카페'
        if v in ('bar', 'pub', 'nightclub'): return '술집'
        if v in ('school', 'kindergarten', 'university', 'college', 'prep_school', 'language_school', 'driving_school'): return '학교'
        if v in ('hospital', 'clinic', 'doctors', 'dentist', 'pharmacy', 'veterinary'): return '병원·약국'
        if v in ('townhall', 'police', 'post_office', 'library', 'fire_station', 'courthouse', 'community_centre', 'social_facility'): return '공공기관'
        if v in ('bank', 'atm'): return '은행'
        if v == 'place_of_worship': return '종교'
        if v in ('theatre', 'cinema', 'arts_centre'): return '관광·문화'
        if v in ('parking', 'parking_entrance', 'bicycle_parking', 'shelter', 'toilets', 'bench', 'waste_basket', 'recycling', 'vending_machine', 'charging_station', 'parking_space'):
            return None
        return '장소'
    if key == 'shop':
        return '편의점·마트' if v in ('convenience', 'supermarket', 'department_store', 'mall') else '가게'
    if key == 'tourism':
        return '숙소' if v in ('hotel', 'motel', 'guest_house', 'hostel', 'apartment') else '관광·문화'
    if key == 'leisure':
        return '공원' if v in ('park', 'garden', 'playground', 'nature_reserve') else '장소'
    if key == 'office':
        return '공공기관' if v == 'government' else '회사'
    if key == 'healthcare':
        return '병원·약국'
    if key == 'building':
        if v in ('school', 'university', 'kindergarten', 'college'): return '학교'
        if v in ('church', 'temple', 'cathedral', 'chapel'): return '종교'
        if v in ('hospital',): return '병원·약국'
        if v in ('hotel',): return '숙소'
        return '건물'
    if key == 'man_made' and v == 'bridge':
        return '다리'
    if key == 'natural' and v == 'peak':
        return '산'
    if key in ('historic',):
        return '관광·문화'
    if key in ('landuse', 'natural', 'man_made', 'sport', 'craft', 'club', 'emergency'):
        return None if key in ('landuse',) and v not in ('residential',) else '장소'
    if key == 'place':
        return '동' if v in ('quarter', 'neighbourhood', 'suburb') else '장소'
    return '장소'

items = []
seen = set()
def add(name, lon, lat, k, extra=''):
    name = name.split('  Address:')[0].strip()         # OSM 이름 칸에 주소 및 설명 글이 붙은 경우 앞의 이름만
    if not name or k is None:
        return
    key = (name, round(lon * 2000), round(lat * 2000))      # 약 50m 칸에서 같은 이름은 하나만
    if key in seen:
        return
    seen.add(key)
    row = [name, round(lon, 5), round(lat, 5), KI[k]]
    if extra:
        row.append(extra)
    items.append(row)

# 1) 지하철역(transit.json이 있으면 그 역 묶음, 없으면 역 연계표의 서울 안 역 좌표)
if TRANSIT:
    T = json.load(open(TRANSIT, encoding='utf-8'))
    for g in T['stations']:
        if g.get('x') is None or not any(T['stops'][si][5] >= 0 for si in g['stops']):
            continue
        lines = sorted({str(T['stops'][si][4]) for si in g['stops']}, key=lambda v: (len(v), v))
        add(g['name'], g['x'], g['y'], '지하철역', '·'.join(lines))
for r in ([] if TRANSIT else csv.DictReader(open(f'{D14}/지하철역_N버스_연계.csv', encoding='utf-8-sig'))):
    if r.get('경도') and r.get('서울안') == 'Y':
        nm = r['역사명']
        add(nm if nm.endswith('역') else nm + '역', float(r['경도']), float(r['위도']), '지하철역', r.get('호선', ''))
# 2) 행정동 중심
gj = json.load(open(GEO, encoding='utf-8'))
def centroid(geom):
    best, cx, cy = 0, 0, 0
    polys = geom['coordinates'] if geom['type'] == 'MultiPolygon' else [geom['coordinates']]
    for poly in polys:
        ring = poly[0]
        a = x = y = 0.0
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            c = x1 * y2 - x2 * y1
            a += c; x += (x1 + x2) * c; y += (y1 + y2) * c
        if a and abs(a) > best:
            best, cx, cy = abs(a), x / (3 * a), y / (3 * a)
    return cx, cy
for f in gj['features']:
    p = f['properties']
    if not str(p.get('adm_cd2', p.get('adm_cd', ''))).startswith('11'):
        continue
    full = p.get('adm_nm', '')            # 서울특별시 관악구 신림동
    parts = full.split()
    nm = ' '.join(parts[1:]) if len(parts) >= 3 else full
    cx, cy = centroid(f['geometry'])
    add(nm, cx, cy, '동')
# 3) N버스 정류소
for r in csv.DictReader(open(f'{D14}/N버스_정류소_시각표.csv', encoding='utf-8-sig')):
    add(r['정류소명'], float(r['경도']), float(r['위도']), 'N버스 정류소', r['ARS'])
n_own = len(items)
# 4) OSM
for line in open(SRC, encoding='utf-8'):
    f = json.loads(line)
    p = f['properties']
    lon, lat = f['geometry']['coordinates']
    add(p['n'], lon, lat, kind(p['k']), p.get('a', ''))
c = collections.Counter(KINDS[r[3]] for r in items)
json.dump({'v': 1, 'kinds': KINDS, 'items': items}, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('items', len(items), 'own', n_own, dict(c.most_common()))
