# -*- coding: utf-8 -*-
"""서울시 문화행사 정보(OA-15486, culturalEventInfo) 전체 받기
 심야 수요가 튀는 원인(공연, 축제가 끝나는 시각과 장소)을 수요 예측 변수로 쓰려고 받음.
 키: api_seoul.py와 같이 'api key.txt'에서 'seoul' 또는 '열린'이 든 첫 줄의 마지막 긴 토큰(일반 인증키). 값은 찍지 않음.
 출력: 01_원천데이터/문화행사/서울시_문화행사정보_<YYYYMMDD>.csv (받은 열 그대로)
"""
import csv, json, os, re, sys, time, urllib.request
from datetime import date

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '문화행사')


def read_key():
    t = open(os.path.join(BASE, 'api key.txt'), 'rb').read().decode('utf-8-sig', errors='replace')
    for line in t.splitlines():
        if 'seoul' in line.lower() or '열린' in line:
            toks = re.findall(r'[A-Za-z0-9]{16,}', line)
            if toks:
                return toks[-1]
    return None


def main():
    key = read_key()
    if not key:
        print('서울 열린데이터 키 줄을 찾지 못함'); return 2
    os.makedirs(OUT, exist_ok=True)
    rows, total, s = [], None, 1
    while True:
        e = s + 999
        url = f'http://openapi.seoul.go.kr:8088/{key}/json/culturalEventInfo/{s}/{e}/'
        t = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=60).read().decode('utf-8', 'replace')
        j = json.loads(t).get('culturalEventInfo') or {}
        if total is None:
            total = int(j.get('list_total_count') or 0)
            print(f'전체 {total:,}건, 결과 {(j.get("RESULT") or {}).get("CODE")}')
        got = j.get('row') or []
        rows += got
        if not got or e >= total:
            break
        s = e + 1
        time.sleep(0.3)
    if not rows:
        print('받은 행 없음: ' + t.replace(key, '***')[:300]); return 1
    p = os.path.join(OUT, f'서울시_문화행사정보_{date.today():%Y%m%d}.csv')
    with open(p, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction='ignore')
        w.writeheader(); w.writerows(rows)
    print(f'저장 {p}, {len(rows):,}행')
    return 0


if __name__ == '__main__':
    sys.exit(main())
