# -*- coding: utf-8 -*-
"""juso_geocode_lights.py 캐시에서 좌표가 빈 주소만 다시: 검색은 됐는데 좌표 API가 거절한 것은 천천히 재시도,
 검색 결과 0건은 부번을 떼고 본번(예: 개포동 1057)으로 다시 검색(가까운 건물 근사, found 열에 'B:' 표시).
 끝나면 juso_geocode_lights.py를 다시 실행해 좌표 보충 파일을 만듦(캐시만 씀)."""
import csv, json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cf = os.path.join(BASE, '01_원천데이터', '안전_야간', '보안등_표준데이터', '_지오코딩캐시.csv')
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
key = lambda f: next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
def g(u):
    for i in range(5):
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
            if (j.get('results', {}).get('common', {}).get('errorCode') or '0') == '0': return j
        except Exception: pass
        time.sleep(3 * (i + 1))
    return {}
rows = {r['addr']: r for r in csv.DictReader(open(cf, encoding='utf-8-sig'))}
todo = [a for a, r in rows.items() if not r['x']]; print('다시', len(todo), flush=True)
def save():
    with open(cf, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['addr', 'x', 'y', 'found', 'n']); w.writeheader(); w.writerows(rows.values())
for k, a in enumerate(todo):
    q = re.sub(r'(서울특별시 \S+구 )(\S+?)\d+동 ', r'\1\2동 ', a); tag = ''
    js = g('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': q, 'resultType': 'json', 'countPerPage': 5})).get('results', {}).get('juso') or []
    if not js and re.search(r'\d+-\d+$', q):
        js = g('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': re.sub(r'-\d+$', '', q), 'resultType': 'json', 'countPerPage': 5})).get('results', {}).get('juso') or []; tag = 'B:'
    if js:
        s = js[0]
        c = (g('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': s['admCd'], 'rnMgtSn': s['rnMgtSn'], 'udrtYn': s['udrtYn'], 'buldMnnm': s['buldMnnm'], 'buldSlno': s['buldSlno'], 'resultType': 'json'})).get('results', {}).get('juso') or [{}])[0]
        if c.get('entX'):
            lon, lat = tr.transform(float(c['entX']), float(c['entY'])); rows[a].update(x=round(lon, 7), y=round(lat, 7), found=tag + s.get('jibunAddr', ''), n=len(js))
    if k % 500 == 0: save(); print(k, len(todo), '채움', sum(1 for r in rows.values() if r['x']), flush=True)
    time.sleep(0.25)
save(); print('끝 채움', sum(1 for r in rows.values() if r['x']), '/', len(rows), flush=True)
subprocess.run([sys.executable, os.path.join(BASE, 'scripts', 'juso_geocode_lights.py')])
