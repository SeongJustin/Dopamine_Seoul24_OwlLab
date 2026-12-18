# -*- coding: utf-8 -*-
"""전국보안등정보표준데이터(data.go.kr 15017320, tn_pubr_public_scrty_lmp_api) 서울 25개 구
 관리기관명(instt_nm)='서울특별시 <구>'로 구마다 받음. 출력: 01_원천데이터/안전_야간/보안등_표준데이터/보안등표준_서울_20261209.csv"""
import csv, json, os, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import api_collect as ac
ac.KEY = ac.read_key()
if not ac.KEY:
    sys.exit('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
GU = '종로구 중구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 서대문구 마포구 양천구 강서구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구'.split()
OUT = os.path.join(ac.RAW, '안전_야간', '보안등_표준데이터'); os.makedirs(OUT, exist_ok=True)
rows, cnt = [], {}
for g in GU:
    page, got = 1, 0
    while True:
        code, b = ac.get('https://api.data.go.kr/openapi/tn_pubr_public_scrty_lmp_api?serviceKey=' + ac.KEY + '&' +
                         urllib.parse.urlencode(dict(pageNo=page, numOfRows=1000, type='json', instt_nm=f'서울특별시 {g}')))
        try: j = json.loads(b); body = j['response']['body'] if 'response' in j else j['body']
        except Exception: print(g, page, '오류', code, ac.mask(b)[:100]); break
        it = (body or {}).get("items") or []
        it = it.get('item', []) if isinstance(it, dict) else it
        if isinstance(it, dict): it = [it]
        rows += it; got += len(it)
        tc = int((body or {}).get('totalCount') or 0)
        if got >= tc or not it: break
        page += 1; time.sleep(0.1)
    cnt[g] = got; print(g, got, flush=True)
cols = list(dict.fromkeys(k for r in rows for k in r))
with open(os.path.join(OUT, '보안등표준_서울_20261209.csv'), 'w', encoding='utf-8-sig', newline='') as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
print('합계', len(rows), cnt)
