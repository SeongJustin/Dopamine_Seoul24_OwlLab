# -*- coding: utf-8 -*-
"""juso_geocode_police.py 결과에서 좌표가 빈 줄만 좌표 API를 천천히 다시 부름."""
import csv, json, os, re, time, urllib.parse, urllib.request
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fn = os.path.join(BASE, '01_원천데이터', '안전_야간', '경찰_지구대파출소', '서울_지구대파출소_좌표_20261209.csv')
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
key = lambda f: next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
def get(u):
    try: return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
    except Exception as e: return {'_e': str(e)[:80]}
rows = list(csv.DictReader(open(fn, encoding='utf-8-sig'))); msgs = {}
for r in rows:
    if r['x'] or not r['찾은주소']: continue
    s = (get('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': r['찾은주소'].split(' (')[0], 'resultType': 'json', 'countPerPage': 1})).get('results', {}).get('juso') or [None])[0]
    if not s: msgs['검색 없음'] = msgs.get('검색 없음', 0) + 1; continue
    for a in range(3):
        c = get('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': s['admCd'], 'rnMgtSn': s['rnMgtSn'], 'udrtYn': s['udrtYn'], 'buldMnnm': s['buldMnnm'], 'buldSlno': s['buldSlno'], 'resultType': 'json'}))
        cm = c.get('results', {}).get('common', {}); cj = c.get('results', {}).get('juso') or []
        if cj and cj[0].get('entX'):
            ex, ey = float(cj[0]['entX']), float(cj[0]['entY']); lon, lat = tr.transform(ex, ey)
            r.update(entX=ex, entY=ey, x=round(lon, 7), y=round(lat, 7)); r['맞춘수준'] = r['맞춘수준'].replace(', 좌표 없음', ''); break
        m = (cm.get('errorCode'), cm.get('errorMessage'), c.get('_e')); time.sleep(2 + 3 * a)
    else: msgs[str(m)] = msgs.get(str(m), 0) + 1
    time.sleep(0.5)
with open(fn, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print('좌표 있음', sum(1 for r in rows if r['x']), '/', len(rows), '남은 원인', msgs)
