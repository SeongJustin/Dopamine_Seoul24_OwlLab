# -*- coding: utf-8 -*-
"""서울 지구대 및 파출소 주소 → 좌표
 1) 도로명주소 검색 API(키 줄 'juso'+'search')로 행정코드, 도로명코드 및 건물번호, 2) 좌표제공 API(키 줄 'coordinate')로 출입구 좌표(UTM-K 5179) → 경위도.
 키 값은 찍지 않음. 출력: 01_원천데이터/안전_야간/경찰_지구대파출소/서울_지구대파출소_좌표_20261209.csv
 열: 원래 열 + 찾은주소, 검색결과수, 맞춘수준(정확 1건/여러 건 중 첫째/주소 정리 뒤/실패), x(경도), y(위도), entX 및 entY"""
import csv, json, os, re, time, urllib.parse, urllib.request
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(BASE, '01_원천데이터', '안전_야간', '경찰_지구대파출소')
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
def key(f):
    return next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
def get(url):
    for i in range(3):
        try: return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
        except Exception: time.sleep(2 * (i + 1))
    return {}
def search(addr):
    j = get('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': addr, 'resultType': 'json', 'countPerPage': 10, 'currentPage': 1}))
    r = j.get('results', {}); return r.get('common', {}), r.get('juso') or []
rows = [x for x in csv.DictReader(open(os.path.join(D, '경찰청_전국_지구대_파출소_주소_현황_20251231.csv'), encoding='cp949')) if x['주소'].startswith('서울')]
out, err = [], None
for r in rows:
    a = re.sub(r'\s+', ' ', r['주소']).strip(); lvl = '실패'
    cm, js = search(a)
    if cm.get('errorCode') not in (None, '0'): err = (cm.get('errorCode'), cm.get('errorMessage'))
    if js: lvl = '정확 1건' if len(js) == 1 else f'여러 건({len(js)}) 중 첫째'
    else:
        a2 = re.sub(r'(\d+)\s*길', r'\1길', re.sub(r'\(.*?\)|,.*$', '', a)).strip()
        a2 = re.sub(r'^(서울특별시 \S+구 \S+?(로|길) ?\d+(-\d+)?).*$', r'\1', a2)
        cm, js = search(a2)
        if js: lvl = f'주소 정리 뒤({len(js)}건)'
    rec = dict(r, 찾은주소='', 검색결과수=len(js), 맞춘수준=lvl, x='', y='', entX='', entY='')
    if js:
        s = js[0]; rec['찾은주소'] = s.get('roadAddr', '')
        c = get('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': s['admCd'], 'rnMgtSn': s['rnMgtSn'], 'udrtYn': s['udrtYn'], 'buldMnnm': s['buldMnnm'], 'buldSlno': s['buldSlno'], 'resultType': 'json'}))
        cj = (c.get('results', {}).get('juso') or [])
        if cj and cj[0].get('entX'):
            ex, ey = float(cj[0]['entX']), float(cj[0]['entY']); lon, lat = tr.transform(ex, ey)
            rec.update(entX=ex, entY=ey, x=round(lon, 7), y=round(lat, 7))
        else: rec['맞춘수준'] += ', 좌표 없음'
    out.append(rec); time.sleep(0.1)
fn = os.path.join(D, '서울_지구대파출소_좌표_20261209.csv')
with open(fn, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
from collections import Counter
print(len(out), Counter(o['맞춘수준'].split('(')[0].split(',')[0] for o in out), '좌표 있음', sum(1 for o in out if o['x'] != ''), '오류', err)
