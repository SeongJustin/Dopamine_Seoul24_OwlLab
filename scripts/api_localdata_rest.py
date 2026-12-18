# -*- coding: utf-8 -*-
"""서울시 휴게음식점 인허가(LOCALDATA_072405, 편의점 업태 포함) 전체 받기
 안전 귀가 안내에 쓸 심야에 불 켜진 가게(편의점 등)의 위치를 받음. 키는 'api key.txt'에서 'seoul'이 들고 '(2)'가 없는 첫 줄의 마지막 긴 토큰(값은 찍지 않음).
 출력: 01_원천데이터/인허가_야간영업/LOCALDATA_휴게음식점_서울_<YYYYMMDD>.csv
"""
import csv, json, os, re, sys, time, urllib.request
from datetime import date
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', 'replace')
K = next((re.findall(r'[A-Za-z0-9]{16,}', l)[-1] for l in t.splitlines() if 'seoul' in l.lower() and '(2)' not in l and re.findall(r'[A-Za-z0-9]{16,}', l)), None)
if not K:
    sys.exit("'api key.txt'에 seoul 키 줄이 없음")
rows, s, total = [], 1, None
while True:
    u = f'http://openapi.seoul.go.kr:8088/{K}/json/LOCALDATA_072405/{s}/{s + 999}/'
    for i in range(4):
        try:
            j = json.loads(urllib.request.urlopen(u, timeout=60).read().decode('utf-8', 'replace'))['LOCALDATA_072405']; break
        except Exception as e:
            err = str(e).replace(K, '***'); time.sleep(5 * (i + 1))
    else:
        print('실패', s, err[:100]); sys.exit(1)
    total = total or j['list_total_count']; rows += j.get('row') or []
    if s % 20000 == 1: print(f'{len(rows):,}/{total:,}', flush=True)
    s += 1000
    if s > total: break
    time.sleep(0.2)
p = os.path.join(BASE, '01_원천데이터', '인허가_야간영업', f'LOCALDATA_휴게음식점_서울_{date.today():%Y%m%d}.csv')
with open(p, 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction='ignore'); w.writeheader(); w.writerows(rows)
print(f'저장 {os.path.basename(p)}, {len(rows):,}행')
