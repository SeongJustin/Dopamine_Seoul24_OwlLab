# -*- coding: utf-8 -*-
"""노선별 경유 정류소(공식 회차지 표시 포함) 받기 (R2 노선 재설계: 추정한 회차 자리를 공식 회차 정류소로 확인)

- 서울시 노선정보조회 서비스 getStaionByRoute(노선 1개 = 1회): 노선 정류소 순서 + 회차지여부(transYn: Y = 회차) 및 회차지ID(trnstnid)
  (공공데이터포털 '서울특별시_노선정보조회 서비스' 15000193 / 서울 열린데이터광장 OA-1095: firefly_logger.py가 반딧불이01 정류소를 받는 것과 같은 기능 및 키)
- 대상: TOPIS 노선마스터(OA-21230)의 간선, 지선, 순환 노선과 N노선(마을, 공항 및 광역은 R2에 안 써서 뺌)
- 한도: 공공데이터포털 개발계정은 기능별 하루 1,000회: N버스 로거와 같은 호출수 파일에 'station'으로 세고 하루 950회까지만.
  같은 날 다시 실행하면 이어받음. 밤 22:00~06:00에는 실행하지 않음(로거와 겹치지 않게).
- 키는 api key.txt의 공공데이터포털 키(api_dayroutes와 같은 방식으로 읽음)이며 화면 및 파일에 남기지 않음.
- 저장: 01_원천데이터/노선정류소/노선별경유정류소_<YYYYMMDD>/경유정류소.csv, 응답원문.jsonl.gz
        실행 기록: 01_원천데이터/노선정류소/노선별경유정류소_받기_기록.txt
옵션: --test 노선 3개만
"""
import csv, gzip, json, os, sys, time
from datetime import datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api_dayroutes as ad

CAP = 950
COLS = ['busRouteId', 'busRouteNm', 'seq', 'section', 'station', 'arsId', 'stationNm', 'gpsX', 'gpsY', 'direction',
        'transYn', 'trnstnid', 'fullSectDist', 'sectSpd', 'routeType', 'beginTm', 'lastTm', 'stationNo']


def routes():
    path = os.path.join(ad.RAW, '마스터_TOPIS', 'OA-21230_노선마스터.csv')
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    out = []
    for r in csv.DictReader(txt.splitlines()):
        nm, ty = r['노선_명칭'], r['노선_유형']
        if ty in ('간선', '지선', '순환') or nm.startswith('N'):
            out.append((r['노선_ID'], nm, ty))
    return out


def main():
    test = '--test' in sys.argv
    now = datetime.now()
    if not test and (now.hour >= 22 or now.hour < 6):
        print('밤 22시~06시에는 실행하지 않습니다(N버스 로거와 겹치지 않게). 낮에 다시 실행해 주세요.')
        return 1
    if not os.path.exists(ad.KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return 1
    ad.KEY = ad.read_key()
    if not ad.KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return 1
    rs = routes()
    folder = os.path.join(ad.RAW, '노선정류소', ('test_' if test else '') + f'노선별경유정류소_{now:%Y%m%d}')
    os.makedirs(folder, exist_ok=True)
    ad.LOGFILE = os.path.join(folder, '기록_로그.txt') if test else os.path.join(ad.RAW, '노선정류소', '노선별경유정류소_받기_기록.txt')
    if test:
        rs = rs[:3]
    out = os.path.join(folder, '경유정류소.csv')
    done = ad.done_ids(out) if os.path.exists(out) else set()
    todo = [r for r in rs if r[0] not in done]
    ad.log(f'=== 노선별 경유 정류소 받기{" (동작 확인)" if test else ""}: 대상 {len(rs)}개, 남은 {len(todo)}개, 오늘 호출 {ad.used("station")}/{CAP} ===')
    new = not os.path.exists(out)
    st_ok = st_none = st_err = 0
    with open(out, 'a', encoding='utf-8-sig' if new else 'utf-8', newline='') as fo, \
            gzip.open(os.path.join(folder, '응답원문.jsonl.gz'), 'at', encoding='utf-8') as fr:
        w = csv.writer(fo)
        if new:
            w.writerow(['route_id', 'route_nm', 'route_type'] + COLS)
        for k, (rid, nm, ty) in enumerate(todo):
            if ad.used('station') >= CAP:
                ad.log(f'오늘 상한 {CAP}회에 닿아 멈춤: 받은 데까지는 이 폴더에 남음')
                break
            st, body = ad.call(f'{ad.WS}busRouteInfo/getStaionByRoute?serviceKey={ad.KEY}&busRouteId={rid}&resultType=json')
            ad.add_count('station')
            j, hc, items = ad.parse(body or '')
            if st != 200 or hc not in ('0', '4'):
                why = ad.bad_reason(st, hc, body)
                st_err += 1
                ad.log(f'  {nm}: 오류 HTTP {st} / {hc}')
                if why in ('key', 'limit'):
                    ad.log(('키 문제' if why == 'key' else '한도 초과 응답') + ': 멈춤')
                    break
                continue
            fr.write(json.dumps({'route_id': rid, 'route_nm': nm, 'body': j}, ensure_ascii=False) + '\n')
            if not items:
                st_none += 1
                continue
            for it in items:
                w.writerow([rid, nm, ty] + [it.get(c, '') for c in COLS])
            st_ok += 1
            if (k + 1) % 50 == 0:
                ad.log(f'  {k + 1}/{len(todo)} …')
            time.sleep(0.15)
    ad.log(f'끝: 받음 {st_ok}, 빈 응답 {st_none}, 오류 {st_err}, 오늘 호출 {ad.used("station")}회')
    return 0


if __name__ == '__main__':
    sys.exit(main())
