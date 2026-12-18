"""ITS 표준노드링크에서 서울 둘레 링크 및 노드만 뽑기(속성 + 좌표)
사용: python links.py <좌표계, 예 EPSG:5186>
입력: 01_원천데이터/지도_도로망/ITS_전국표준노드링크_20261111.zip을 같은 폴더에 풀어 둔 MOCT_LINK.shp
출력: data/seoul_links.pkl (rr_expwy.py가 읽음)
"""
import os, sys, shapefile, pickle, numpy as np
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rrcfg
R = os.path.join(rrcfg.RAW, '지도_도로망') + os.sep
sf = shapefile.Reader(R + 'MOCT_LINK.shp', encoding='cp949')
flds = [f[0] for f in sf.fields[1:]]
print(flds)
tr = Transformer.from_crs(sys.argv[1], 'EPSG:4326', always_xy=True)   # 인자 좌표계는 MOCT_LINK.prj를 따름(대개 EPSG:5186)
W, S, E, N = 126.70, 37.38, 127.25, 37.75
out = []
for sr in sf.iterShapeRecords():
    pts = np.asarray(sr.shape.points)
    if len(pts) == 0:
        continue
    lon, lat = tr.transform(pts[:, 0], pts[:, 1])
    if lon.max() < W or lon.min() > E or lat.max() < S or lat.min() > N:
        continue
    rec = dict(zip(flds, sr.record))
    out.append((rec, np.c_[lon, lat]))
pickle.dump(out, open(os.path.join(rrcfg.RRD, 'seoul_links.pkl'), 'wb'))
print('서울 둘레 링크', len(out))
