# -*- coding: utf-8 -*-
"""TAAS(도로교통공단 오픈API) 서울 사고다발 및 위험지역 받기
 안전 귀가 안내에 쓸 정류장~집 도보 구간의 보행 사고 위험(보행자, 보행노인, 음주 다발지, 사고위험지역)을 받음.
 키: 'api key.txt'의 'taas' 줄(값은 찍지 않음). 각 API 하루 2,000회: 이 스크립트는 API마다 25개 구 × 연도 수만큼 부르고, 한 번에 1,000행이 차면 다음 쪽을 더 부름.
 출력: 01_원천데이터/안전_야간/TAAS_사고다발/<종류>_서울_<첫해>_<끝해>.csv (+ 응답 원문 jsonl)
"""
import csv, json, os, re, time, urllib.parse, urllib.request
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '안전_야간', 'TAAS_사고다발')
GU = ['110', '140', '170', '200', '215', '230', '260', '290', '305', '320', '350', '380', '410', '440', '470',
      '500', '530', '545', '560', '590', '620', '650', '680', '710', '740']
KINDS = [('보행자사고다발', 'frequentzone/pedstrians', range(2019, 2026)),
         ('보행노인사고다발', 'frequentzone/oldman', range(2012, 2026)),
         ('음주사고다발', 'frequentzone/drunk', range(2019, 2026)),
         ('사고위험지역', 'accident/riskArea', range(2017, 2026))]
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace')
K = next(re.findall(r'[A-Za-z0-9%+/=_-]{16,}', l)[-1] for l in t.splitlines() if 'taas' in l.lower())
QK = urllib.parse.quote(K, safe='%')
os.makedirs(OUT, exist_ok=True)


def get(path, y, gu, page):
    u = (f'https://opendata.koroad.or.kr/data/rest/{path}?authKey={QK}&searchYearCd={y}&siDo=11&guGun={gu}'
         f'&type=json&numOfRows=1000&pageNo={page}')
    for i in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read().decode('utf-8', 'replace'))
        except Exception as e:
            err = str(e).replace(K, '***').replace(QK, '***'); time.sleep(3 * (i + 1))
    raise RuntimeError(err[:120])


for name, path, years in KINDS:
    rows, calls, codes = [], 0, {}
    raw = open(os.path.join(OUT, f'{name}_응답원문.jsonl'), 'w', encoding='utf-8')
    for y in years:
        for gu in GU:
            page = 1
            while True:
                j = get(path, y, gu, page); calls += 1
                rc = j.get('resultCode'); codes[rc] = codes.get(rc, 0) + 1
                raw.write(json.dumps({'y': y, 'gu': gu, 'page': page, 'resp': j}, ensure_ascii=False) + '\n')
                items = (j.get('items') or {}).get('item') or []
                if isinstance(items, dict): items = [items]
                for it in items:
                    rows.append(dict(it, 조회연도=y, 조회구=gu))
                if len(items) < 1000: break
                page += 1
            time.sleep(0.15)
    raw.close()
    p = os.path.join(OUT, f'{name}_서울_{min(years)}_{max(years)}.csv')
    if rows:
        cols = list(dict.fromkeys(k for r in rows for k in r))
        with open(p, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    print(f'{name}: {len(rows):,}행, 호출 {calls}, 결과코드 {codes}', flush=True)
