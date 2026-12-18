# -*- coding: utf-8 -*-
"""행사_스포츠 경기 일정 → 행사 일정 표준 형식: 01_원천데이터/문화행사/스포츠경기_<시작>_<끝>.csv
 열 date, start, lon, lat, league, venue, home, away, note 및 attendance (UTF-8 BOM). 서울 경기장 경기만(좌표는 juso 검색+좌표 API로 경기장 주소에서)."""
import csv, json, os, re, urllib.parse, urllib.request
from pyproj import Transformer
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(BASE, '01_원천데이터', '행사_스포츠')
VEN = {'잠실': ('잠실야구장', '서울특별시 송파구 올림픽로 25'), '고척': ('고척스카이돔', '서울특별시 구로구 경인로 430'),
       '서울 월드컵 경기장': ('서울월드컵경기장', '서울특별시 마포구 월드컵로 240'), '목동 종합 운동장': ('목동종합운동장', '서울특별시 양천구 안양천로 939'),
       '잠실 올림픽 주경기장': ('잠실올림픽주경기장', '서울특별시 송파구 올림픽로 25')}
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace').splitlines()
key = lambda f: next(re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', l)[-1] for l in t if f(l.lower()))
KS = key(lambda l: 'juso' in l and 'search' in l); KC = key(lambda l: 'coordinate' in l)
tr = Transformer.from_crs(5179, 4326, always_xy=True)
g = lambda u: json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=30).read().decode('utf-8'))
XY = {}
for k, (nm, a) in VEN.items():
    s = g('https://business.juso.go.kr/addrlink/addrLinkApi.do?' + urllib.parse.urlencode({'confmKey': KS, 'keyword': a, 'resultType': 'json', 'countPerPage': 1}))['results']['juso'][0]
    c = g('https://business.juso.go.kr/addrlink/addrCoordApi.do?' + urllib.parse.urlencode({'confmKey': KC, 'admCd': s['admCd'], 'rnMgtSn': s['rnMgtSn'], 'udrtYn': s['udrtYn'], 'buldMnnm': s['buldMnnm'], 'buldSlno': s['buldSlno'], 'resultType': 'json'}))['results']['juso'][0]
    XY[k] = tuple(round(v, 6) for v in tr.transform(float(c['entX']), float(c['entY']))); print(nm, a, XY[k])
out = []
for f in ('KBO_경기일정_2022_2026.csv', 'K리그_경기일정_2022_2026.csv'):
    for r in csv.DictReader(open(os.path.join(S, f), encoding='utf-8-sig')):
        if r['경기장'] not in VEN or not r['시작'] or not re.match(r'\d\d:\d\d', r['시작']): continue
        lon, lat = XY[r['경기장']]
        out.append({'date': r['날짜'].replace('.', '-'), 'start': r['시작'][:5], 'lon': lon, 'lat': lat, 'league': 'KBO' if r['리그'] == 'KBO' else 'K리그',
                    'venue': VEN[r['경기장']][0], 'home': r['홈'], 'away': r['원정'], 'note': r.get('비고', ''), 'attendance': r.get('관중', '')})
out.sort(key=lambda r: (r['date'], r['start']))
fn = os.path.join(BASE, '01_원천데이터', '문화행사', f"스포츠경기_{out[0]['date'].replace('-', '')}_{out[-1]['date'].replace('-', '')}.csv")
with open(fn, 'w', encoding='utf-8-sig', newline='') as fo:
    w = csv.DictWriter(fo, fieldnames=list(out[0])); w.writeheader(); w.writerows(out)
print(fn, len(out), '17시 이후', sum(r['start'] >= '17:00' for r in out))
