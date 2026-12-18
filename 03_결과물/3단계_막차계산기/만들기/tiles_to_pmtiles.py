# {z}/{x}/{y}.mvt 폴더 → seoul.pmtiles(타일 gzip 압축): 파일 하나로 옮기기 쉽게
# 사용: python tiles_to_pmtiles.py <tiles 폴더> <out.pmtiles>
import gzip, os, sys
from pmtiles.writer import Writer
from pmtiles.tile import zxy_to_tileid, TileType, Compression
SRC, OUT = sys.argv[1], sys.argv[2]
W, S, E, N = 126.70, 37.38, 127.27, 37.75
items = []
for z in os.listdir(SRC):
    for x in os.listdir(os.path.join(SRC, z)):
        for f in os.listdir(os.path.join(SRC, z, x)):
            y = int(f.split('.')[0])
            items.append((zxy_to_tileid(int(z), int(x), y), os.path.join(SRC, z, x, f)))
items.sort()
raw = comp = 0
with open(OUT, 'wb') as fh:
    w = Writer(fh)
    for tid, p in items:
        d = open(p, 'rb').read(); raw += len(d)
        g = gzip.compress(d, 9); comp += len(g)
        w.write_tile(tid, g)
    w.finalize({'tile_type': TileType.MVT, 'tile_compression': Compression.GZIP, 'min_zoom': 10, 'max_zoom': 14,
                'min_lon_e7': int(W * 1e7), 'min_lat_e7': int(S * 1e7), 'max_lon_e7': int(E * 1e7), 'max_lat_e7': int(N * 1e7),
                'center_zoom': 12, 'center_lon_e7': int(126.99 * 1e7), 'center_lat_e7': int(37.55 * 1e7)},
               {'name': '막차계산기 서울 지도', 'attribution': '© OpenStreetMap contributors (ODbL)', 'description': 'geofabrik south-korea 2026-11-27 → 서울 z10~14',
                'vector_layers': [{'id': k, 'fields': {}} for k in ('earth', 'water', 'landuse', 'roads', 'buildings', 'places')]})
print('tiles', len(items), 'raw MB', round(raw / 1e6, 1), 'gzip MB', round(comp / 1e6, 1), 'file MB', round(os.path.getsize(OUT) / 1e6, 1))
