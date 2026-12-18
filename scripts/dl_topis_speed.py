# -*- coding: utf-8 -*-
"""TOPIS 자료실 '서울시 차량통행속도' 월 xlsx 받기
 목록: POST /refroom/selectRefRoomListASC.do (blbdDivCd=06, bdwrDivCd=<연도>), 받기: POST /downloadFileRefRoom.do
 → 01_원천데이터/도로속도_TOPIS/TOPIS_차량통행속도_<YYYYMM>.xlsx (있는 달은 건너뜀). 인자: 받을 YYYYMM들"""
import os, re, sys, json, time, urllib.parse, urllib.request
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '도로속도_TOPIS')
H = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://topis.seoul.go.kr/refRoom/openRefRoom_1.do'}
def post(url, d, t=300):
    return urllib.request.urlopen(urllib.request.Request(url, urllib.parse.urlencode(d).encode(), H), timeout=t).read()
want = sys.argv[1:]
for y in sorted({w[:4] for w in want}):
    rows = json.loads(post('https://topis.seoul.go.kr/refroom/selectRefRoomListASC.do', {'blbdDivCd': '06', 'bdwrDivCd': y, 'mainBdwrRowNum': 12}))['rows']
    for r in rows:
        m = re.match(r'(\d+)월', r.get('bdwrTtlNm') or '')
        if not m: continue
        ym = f'{y}{int(m.group(1)):02d}'
        fn = os.path.join(OUT, f'TOPIS_차량통행속도_{ym}.xlsx')
        if ym not in want or os.path.exists(fn): continue
        for i in range(3):
            try:
                b = post('https://topis.seoul.go.kr/downloadFileRefRoom.do', {'apndFileNm': r['apndFileNm'], 'apndFilePathNm': r['apndFilePathNm'], 'bdwrSeq': r['bdwrSeq'], 'blbdDivCd': '06'})
                if b[:2] == b'PK' and len(b) > 1e6:
                    open(fn, 'wb').write(b); print(ym, f'{len(b)/1e6:.1f}MB', flush=True); break
                print(ym, '형식 이상', len(b), b[:60], flush=True)
            except Exception as e:
                print(ym, '오류', e, flush=True)
            time.sleep(5)
        time.sleep(1)
