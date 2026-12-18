# -*- coding: utf-8 -*-
"""서울 생활인구(250m 격자, 내국인) 일별 파일 받기 (R2 노선 재설계: 거점 덮음 및 평가 표본점을 밤 인구로 가중)

출처: 서울 열린데이터광장 OA-22784 '[내국인] 서울 생활인구(250m)' (열: 일자, 시간, 행정동코드, 250m격자(예: 다사53005450), 생활인구합계, 성 및 연령별)
이용 조건: 분석 결과물은 출처 표시('출처: 서울특별시·KT, 서울시 통신데이터') 뒤 이용 가능. 원본 파일 재배포 및 판매 금지.
받는 날(각 파일의 0~3시가 전날 밤): 11/21(토, 금요일 밤 = 휴일 전날), 11/22(일, 토요일 밤 = 휴일 전날),
  11/24(화), 11/25(수), 11/26(목) 및 11/27(금) = 월~목요일 밤(평일). 파일당 약 15MB.
저장: 01_원천데이터/생활인구_250m/250_LOCAL_RESD_<YYYYMMDD>.zip, 받기_기록.txt (이미 받은 파일은 건너뜀)
"""
import os, sys, time, urllib.request, urllib.parse
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '생활인구_250m')
URL = 'https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false'
REF = 'https://data.seoul.go.kr/dataList/OA-22784/S/1/datasetView.do'
DAYS = ['20261121', '20261122', '20261124', '20261125', '20261126', '20261127']


def log(s):
    line = f'{datetime.now():%H:%M:%S} {s}'
    print(line, flush=True)
    with open(os.path.join(OUT, '받기_기록.txt'), 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def main():
    os.makedirs(OUT, exist_ok=True)
    log(f'=== 서울 생활인구(250m) 일별 파일 받기: {", ".join(DAYS)} ===')
    ok = 0
    for d in DAYS:
        path = os.path.join(OUT, f'250_LOCAL_RESD_{d}.zip')
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            log(f'{d}: 이미 있음({os.path.getsize(path) / 1e6:.1f}MB): 건너뜀')
            ok += 1
            continue
        data = urllib.parse.urlencode({'infId': 'OA-22784', 'seqNo': '', 'seq': d[2:], 'infSeq': '1'}).encode()
        req = urllib.request.Request(URL, data=data, headers={'User-Agent': 'Mozilla/5.0', 'Referer': REF})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                body = r.read()
        except Exception as e:
            log(f'{d}: 받기 실패 {type(e).__name__}')
            continue
        if body[:4] != b'PK\x03\x04' or len(body) < 1_000_000:
            log(f'{d}: zip이 아님(크기 {len(body)}바이트, 앞부분 {body[:60]!r}): 저장 안 함')
            continue
        tmp = path + '.part'
        with open(tmp, 'wb') as f:
            f.write(body)
        os.replace(tmp, path)
        log(f'{d}: 받음 {len(body) / 1e6:.1f}MB')
        ok += 1
        time.sleep(1.0)
    log(f'끝: {ok}/{len(DAYS)}개')
    return 0 if ok == len(DAYS) else 1


if __name__ == '__main__':
    sys.exit(main())
