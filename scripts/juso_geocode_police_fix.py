# -*- coding: utf-8 -*-
"""지구대 및 파출소 좌표 다시 찾기(10곳): 주소 끝 관서명만 떼고 그대로 검색 → 도로명+건물번호가 같은 결과만 받음.
 안 되면 '<구> <관서명><구분>' 건물명 검색. 맞춘수준 열에 방법을 적음."""
import csv, json, os, re, time, urllib.parse, urllib.request
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fn = os.path.join(BASE, '01_원천데이터', '안전_야간', '경찰_지구대파출소', '서울_지구대파출소_좌표_20261209.csv')
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
key = lambda f: next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
g = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
def search(q):
    return g('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': q, 'resultType': 'json', 'countPerPage': 20})).get('results', {}).get('juso') or []
TARGET = '돈암 길음 청량리 성수 노량진 화양 석관 구로3 용마 당곡'.split()
rows = list(csv.DictReader(open(fn, encoding='utf-8-sig')))
for r in rows:
    if r['관서명'] not in TARGET: continue
    a = re.sub(r'\s+', ' ', r['주소']).strip()
    a = re.sub(r'\s*\S*(지구대|파출소)\s*$', '', a)
    m = re.search(r'(\S+(?:로|길))\s*(\d+)(?:-(\d+))?\s*$', a)
    pick, how = None, ''
    if m:
        road, mn, sl = m.group(1), m.group(2), m.group(3) or '0'
        for s in search(a):
            if s.get('rn') == road and s.get('buldMnnm') == mn and s.get('buldSlno') == sl: pick, how = s, '주소 그대로(도로명, 번호 일치)'; break
    if not pick:
        gu = re.search(r'(\S+구)', a).group(1)
        js = search(f"{gu} {r['관서명']}{r['구분']}")
        js = [s for s in js if r['관서명'] in (s.get('bdNm') or '')]
        if js: pick, how = js[0], f"건물명 검색({js[0].get('bdNm')})"
    if not pick:
        print(r['관서명'], '못 찾음', a); r['맞춘수준'] = '실패'; r.update(x='', y='', entX='', entY='', 찾은주소=''); continue
    c = g('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': pick['admCd'], 'rnMgtSn': pick['rnMgtSn'], 'udrtYn': pick['udrtYn'], 'buldMnnm': pick['buldMnnm'], 'buldSlno': pick['buldSlno'], 'resultType': 'json'}))['results']['juso'][0]
    ex, ey = float(c['entX']), float(c['entY']); lon, lat = tr.transform(ex, ey)
    r.update(찾은주소=pick['roadAddr'], 맞춘수준='다시 찾음: ' + how, entX=ex, entY=ey, x=round(lon, 7), y=round(lat, 7))
    print(r['관서명'], '|', a, '→', pick['roadAddr'], '|', how); time.sleep(0.5)
with open(fn, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
