# -*- coding: utf-8 -*-
"""생활안전지도 범죄주의구간(WMS 그림)을 N버스 정류소 지점 값으로
 GetFeatureInfo가 안 돼(400) 정류소마다 ±66m(133m 네모, 약 2m/화소) 그림을 받아 화소 색 → 범례 등급(1~10).
 등급은 도로 위에 칠해지므로: 반경 30m 및 66m 안 최대 등급, 가장 가까운 칠해진 화소의 등급과 거리(m).
 입력: 02_가공데이터/딥러닝/패널/static_nodes.parquet (stop, x=경도, y=위도: 고유 정류소)
 출력: 01_원천데이터/안전_야간/범죄주의구간/범죄주의구간_N버스정류소_20261209.csv"""
import io, os, re, time, urllib.parse, urllib.request
import numpy as np, pandas as pd
from PIL import Image
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '안전_야간', '범죄주의구간'); os.makedirs(OUT, exist_ok=True)
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace')
K = next(re.findall(r'[A-Za-z0-9-]{16,}', l)[-1] for l in t.splitlines() if 'safe map' in l.lower())
LAYERS = [('전체', 87, 'Tot'), ('폭력', 83, 'Violn'), ('절도', 84, 'Theft'), ('성폭력', 85, 'Rape'), ('강도', 86, 'Brglr')]
LEG = {1: '#ffffb2', 2: '#fee88b', 3: '#fed165', 4: '#fdb751', 5: '#fd9b43', 6: '#fa7a35', 7: '#f45629', 8: '#ea3420', 9: '#d31a23', 10: '#bd0026'}
PAL = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in LEG.values()]); GR = np.array(list(LEG))
N = 67; DLAT = 0.0006; DLON = 0.00076   # 반폭(도) ≈ 66m
nodes = pd.read_parquet(os.path.join(BASE, '02_가공데이터', '딥러닝', '패널', 'static_nodes.parquet'))[['stop', 'x', 'y']].drop_duplicates('stop')
yy, xx = np.mgrid[0:N, 0:N]; c = (N - 1) / 2
dm = np.hypot((xx - c) * (2 * DLON / N) * 88200, (yy - c) * (2 * DLAT / N) * 111000)   # 화소 중심까지 거리(m)
rows = []
for k, (_, r) in enumerate(nodes.iterrows()):
    rec = {'stop': r.stop, 'x': r.x, 'y': r.y}
    for nm, i, sty in LAYERS:
        q = urllib.parse.urlencode(dict(service='WMS', request='GetMap', version='1.1.1', layers='A2SM_CRMNLHSPOT_TOT', styles=f'A2SM_CrmnlHspot_Tot_{sty}',
                                        format='image/png', transparent='TRUE', srs='EPSG:4326', width=N, height=N,
                                        bbox=f'{r.x - DLON},{r.y - DLAT},{r.x + DLON},{r.y + DLAT}'))
        img = None
        for a in range(4):
            try:
                b = urllib.request.urlopen(f'http://www.safemap.go.kr/openapi2/IF_{i:04d}_WMS?serviceKey={urllib.parse.quote(K)}&{q}', timeout=40).read()
                if b.startswith(b'\x89PNG'): img = np.asarray(Image.open(io.BytesIO(b)).convert('RGBA')).astype(int); break
            except Exception: pass
            time.sleep(3 * (a + 1))
        if img is None:
            rec.update({f'{nm}_max30': np.nan, f'{nm}_max66': np.nan, f'{nm}_near': np.nan, f'{nm}_near_m': np.nan, f'{nm}_ok': 0}); continue
        rgb, al = img[..., :3], img[..., 3]
        d = ((rgb[..., None, :] - PAL[None, None]) ** 2).sum(-1); g = GR[d.argmin(-1)]
        m = (al > 200) & (d.min(-1) < 900)
        gm = np.where(m, g, 0)
        rec[f'{nm}_max30'] = int(gm[dm <= 30].max()); rec[f'{nm}_max66'] = int(gm[dm <= 66].max())
        if m.any():
            j = np.argmin(np.where(m, dm, 1e9)); rec[f'{nm}_near'] = int(g.flat[j]); rec[f'{nm}_near_m'] = round(float(dm.flat[j]), 1)
        else:
            rec[f'{nm}_near'] = 0; rec[f'{nm}_near_m'] = np.nan
        rec[f'{nm}_ok'] = 1
        time.sleep(0.05)
    rows.append(rec)
    if k % 100 == 0: print(k, len(nodes), flush=True)
df = pd.DataFrame(rows)
fn = os.path.join(OUT, '범죄주의구간_N버스정류소_20261209.csv'); df.to_csv(fn, index=False, encoding='utf-8-sig')
print('저장', fn, df.shape, '그림 실패', int((df.filter(like='_ok') == 0).sum().sum()))
print(df.filter(like='_max66').describe().round(2).to_string())
