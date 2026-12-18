# -*- coding: utf-8 -*-
"""보안등 표준데이터 중 좌표 없는 구(강남 및 마포)의 지번 주소 → 좌표
 고유 주소마다 juso 검색(지번 주소) → 첫 결과 건물의 출입구 좌표(UTM-K → 경위도). 보안등은 그 필지 및 건물 앞 근사.
 캐시: 01_원천데이터/안전_야간/보안등_표준데이터/_지오코딩캐시.csv (이어 받기)
 출력: 보안등표준_서울_좌표보충_20261209.csv (원래 줄 전부 + x, y 및 좌표출처)"""
import csv, json, os, re, time, urllib.parse, urllib.request
import pandas as pd
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(BASE, '01_원천데이터', '안전_야간', '보안등_표준데이터')
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
key = lambda f: next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
def g(u):
    for i in range(4):
        try: return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
        except Exception: time.sleep(3 * (i + 1))
    return {}
d = pd.read_csv(os.path.join(D, '보안등표준_서울_20261209.csv'), dtype=str)
need = d.latitude.isna() & d.lnmadr.notna()
addrs = sorted(set(d.loc[need, 'lnmadr'].str.replace(r'\s+', ' ', regex=True).str.strip()))
cf = os.path.join(D, '_지오코딩캐시.csv'); cache = {}
if os.path.exists(cf):
    for r in csv.DictReader(open(cf, encoding='utf-8-sig')): cache[r['addr']] = r
new = not os.path.exists(cf); fo = open(cf, 'a', encoding='utf-8-sig', newline='')
w = csv.DictWriter(fo, fieldnames=['addr', 'x', 'y', 'found', 'n']); new and w.writeheader()
todo = [a for a in addrs if a not in cache]; print('주소', len(addrs), '남음', len(todo), flush=True)
for k, a in enumerate(todo):
    q = re.sub(r'(서울특별시 \S+구 )(\S+?)\d+동 ', r'\1\2동 ', a)   # 공덕1동 → 공덕동 (행정동 → 법정동)
    js = g('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': q, 'resultType': 'json', 'countPerPage': 5})).get('results', {}).get('juso') or []
    rec = {'addr': a, 'x': '', 'y': '', 'found': '', 'n': len(js)}
    if js:
        s = js[0]
        c = (g('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': s['admCd'], 'rnMgtSn': s['rnMgtSn'], 'udrtYn': s['udrtYn'], 'buldMnnm': s['buldMnnm'], 'buldSlno': s['buldSlno'], 'resultType': 'json'})).get('results', {}).get('juso') or [{}])[0]
        if c.get('entX'):
            lon, lat = tr.transform(float(c['entX']), float(c['entY'])); rec.update(x=round(lon, 7), y=round(lat, 7), found=s.get('jibunAddr', ''))
    w.writerow(rec); cache[a] = rec
    if k % 500 == 0: fo.flush(); print(k, len(todo), flush=True)
    time.sleep(0.05)
fo.close()
d['addr'] = d.lnmadr.str.replace(r'\s+', ' ', regex=True).str.strip()
d['x'] = d.longitude.astype(object); d['y'] = d.latitude.astype(object); d['좌표출처'] = d.latitude.notna().map({True: '표준데이터', False: ''})
d.loc[need, 'x'] = d.loc[need, 'addr'].map(lambda a: str((cache.get(a) or {}).get('x', '')))
d.loc[need, 'y'] = d.loc[need, 'addr'].map(lambda a: str((cache.get(a) or {}).get('y', '')))
d.loc[need & d.x.fillna('').astype(str).ne(''), '좌표출처'] = 'juso 지번주소 지오코딩(건물 출입구 근사)'
d.drop(columns='addr').to_csv(os.path.join(D, '보안등표준_서울_좌표보충_20261209.csv'), index=False, encoding='utf-8-sig')
print('좌표 보충', (d.좌표출처.str.startswith('juso')).sum(), '/', int(need.sum()), ', 구별', d[need].groupby('insttNm').apply(lambda s: f"{s.좌표출처.str.startswith('juso').sum()}/{len(s)}").to_dict())
