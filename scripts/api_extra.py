"""한 번만 받는 보충 자료: python scripts/api_extra.py로 실행
 1) 서울시 노선정보조회 서비스(공공데이터포털 15000193): N노선 19개의 기본정보, 경유정류소 및 경로좌표
 2) 기상청 ASOS 시간자료: 2023-11부터 어제까지 빠진 달을 채워 한 파일로 합침
이미 받은 항목은 건너뜀. 결과 요약: 04_실행파일_메모/결과메모/api_extra_결과.txt
"""
import csv, json, os, sys, time, urllib.parse
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api_collect as ac   # 키 읽기, 호출, 응답 해석 및 CSV 저장은 api_collect와 같은 방식

OUT = os.path.join(ac.BASE, '04_실행파일_메모', '결과메모', 'api_extra_결과.txt')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
ROUTES = [('N13', '100100593'), ('N15', '100100610'), ('N16', '100100592'), ('N26', '100100586'),
          ('N30', '100100591'), ('N31', '104000011'), ('N37', '100100585'), ('N51', '117000002'),
          ('N61', '100100589'), ('N62', '100100588'), ('N64', '115000010'), ('N72', '111000017'),
          ('N73', '123000013'), ('N75', '111000016'), ('N6000', '124000016'), ('N6002', '115000009'),
          ('N6701', '122000004'), ('N6703', '122000006'), ('심야A21', '101000005')]
WS = 'http://ws.bus.go.kr/api/rest/busRouteInfo/'


def ws_items(body):
    """서울시 버스 API(json) → (headerCd, headerMsg, items)"""
    try:
        j = json.loads(body)
    except Exception:
        return None, (body or '')[:120].replace('\n', ' '), []
    h = j.get('msgHeader') or {}
    items = (j.get('msgBody') or {}).get('itemList') or []
    if isinstance(items, dict):
        items = [items]
    return str(h.get('headerCd')), h.get('headerMsg'), items


def route_info():
    folder = os.path.join(ac.RAW, '노선정류소')
    os.makedirs(folder, exist_ok=True)
    pre = 'data.go.kr-15000193_N노선_'
    have = [f for f in os.listdir(folder) if f.startswith(pre)]
    if have:
        ac.log(f'[노선정보] 이미 있음 → 건너뜀 ({len(have)}개 파일)')
        return
    ops = [('기본정보', 'getRouteInfo'), ('경유정류소', 'getStaionByRoute'), ('경로좌표', 'getRoutePath')]
    out = {k: [] for k, _ in ops}
    bad = []
    for name, rid in ROUTES:
        for label, op in ops:
            code, body = ac.get(f'{WS}{op}?serviceKey={ac.KEY}&busRouteId={rid}&resultType=json')
            hc, hm, items = ws_items(body)
            if hc != '0' or not items:
                bad.append(f'{name} {op}: HTTP {code} / {hc} {hm}')
            for i, it in enumerate(items, 1):
                out[label].append({'노선': name, '노선ID': rid, '순번': i, **it})
            time.sleep(0.2)
        n_st = sum(1 for r in out['경유정류소'] if r['노선'] == name)
        n_pt = sum(1 for r in out['경로좌표'] if r['노선'] == name)
        print(f'   노선정보 {name}: 경유정류소 {n_st}, 경로점 {n_pt}', flush=True)
    if not any(out.values()):
        ac.log(f'[노선정보] 받은 자료 없음: 첫 오류: {bad[:2]}')
        return
    stamp = date.today().strftime('%Y%m%d')
    for label, rows in out.items():
        if rows:
            ac.write_csv(os.path.join(folder, f'{pre}{label}_{stamp}.csv'), rows, lead=('노선', '노선ID', '순번'))
    ac.log(f'[노선정보] 기본정보 {len(out["기본정보"])}행, 경유정류소 {len(out["경유정류소"]):,}행, 경로좌표 {len(out["경로좌표"]):,}행'
           f' → 01_원천데이터\\노선정류소' + (f'  (문제 {len(bad)}건, 예: {bad[:2]})' if bad else ''))


def month_iter(d0, d1):
    m = date(d0.year, d0.month, 1)
    while m <= d1:
        nm = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        yield max(m, d0), min(nm - timedelta(days=1), d1)
        m = nm


def asos_fill():
    folder = os.path.join(ac.RAW, '기상_ASOS')
    files = sorted(f for f in os.listdir(folder) if f.startswith('ASOS_서울108_시간자료_') and f.endswith('.csv'))
    if not files:
        ac.log('[ASOS 보충] 기존 파일이 없음 → python scripts/api_collect.py를 먼저 실행')
        return
    old = os.path.join(folder, files[-1])
    rows = list(csv.DictReader(open(old, encoding='utf-8-sig')))
    have = {r['tm'] for r in rows}
    want0, want1 = date(2023, 11, 1), date.today() - timedelta(days=1)
    todo = []
    for s, e in month_iter(want0, want1):
        n = sum(1 for t in have if t[:7] == f'{s:%Y-%m}')
        need = ((e - s).days + 1) * 24
        if n < need - 24:            # 하루치 이상 비면 그 달을 다시 받음
            todo.append((s, e))
    if not todo:
        ac.log(f'[ASOS 보충] 2023-11부터 어제까지 이미 있음 → 건너뜀 ({files[-1]})')
        return
    new, calls, bad = [], 0, []
    for s, e in todo:
        page, got = 1, 0
        while True:
            q = urllib.parse.urlencode({'pageNo': page, 'numOfRows': 999, 'dataType': 'JSON', 'dataCd': 'ASOS',
                                        'dateCd': 'HR', 'startDt': f'{s:%Y%m%d}', 'startHh': '00',
                                        'endDt': f'{e:%Y%m%d}', 'endHh': '23', 'stnIds': '108'})
            code, body = ac.get(f'https://apis.data.go.kr/1360000/AsosHourlyInfoService/getWthrDataList?serviceKey={ac.KEY}&{q}')
            calls += 1
            rc, rm, items, tc = ac.parse_dg(body)
            if not ac.ok_code(rc):
                bad.append(f'{s:%Y-%m} HTTP {code} {rc} {rm}')
                break
            new += items
            got += len(items)
            if got >= tc or not items:
                break
            page += 1
            time.sleep(0.3)
        print(f'   ASOS {s:%Y-%m}: 누적 {len(new):,}행', flush=True)
        time.sleep(0.3)
    if not new:
        ac.log(f'[ASOS 보충] 받은 자료 없음: 호출 {calls}회, 첫 오류: {bad[:1]}')
        return
    merged = {r['tm']: r for r in rows}
    for r in new:
        if r.get('tm'):
            merged.setdefault(r['tm'], r)
    allrows = [merged[k] for k in sorted(merged)]
    a, b = allrows[0]['tm'][:10].replace('-', ''), allrows[-1]['tm'][:10].replace('-', '')
    fn = os.path.join(folder, f'ASOS_서울108_시간자료_{a}_{b}.csv')
    ac.write_csv(fn, allrows, lead=('tm', 'stnId', 'stnNm', 'ta', 'rn', 'ws', 'hm', 'dsnw', 'dc10Tca'))
    chk = {r['tm'] for r in csv.DictReader(open(fn, encoding='utf-8-sig'))}
    note = ''
    if os.path.abspath(fn) != os.path.abspath(old) and have <= chk:
        os.remove(old)                # 새 파일이 옛 파일 내용을 모두 포함할 때만 옛 파일 정리
        note = f', 옛 파일 {files[-1]} 은 새 파일에 모두 포함되어 정리'
    ac.log(f'[ASOS 보충] {len(new):,}행 추가 → 합계 {len(allrows):,}행 {os.path.basename(fn)}  (호출 {calls}회{note})'
           + (f'  오류 {len(bad)}개월: {bad[:3]}' if bad else ''))


def main():
    ac.log(f'=== 보충 자료 수집  {datetime.now():%Y-%m-%d %H:%M} ===')
    if not os.path.exists(ac.KEYFILE):
        ac.log('api key.txt 파일이 없습니다.')
    else:
        ac.KEY = ac.read_key()
        if not ac.KEY:
            ac.log('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        else:
            for fn in (route_info, asos_fill):
                try:
                    fn()
                except Exception as e:
                    ac.log(f'[{fn.__name__}] 예외: {type(e).__name__}: {e}')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(ac.LOG) + '\n')
    print(f'\n결과 저장: {OUT}')


if __name__ == '__main__':
    main()
