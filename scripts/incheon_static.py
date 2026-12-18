# -*- coding: utf-8 -*-
"""인천 버스 정적 자료 전부 받기
- 공공데이터포털 6280000(인천 BIS). 서버가 '04' 오류를 자주 줘서, 한 호출마다 될 때까지 다시 부름(최대 40번).
- 받는 것: ① 노선 목록(노선번호 검색어 여러 개로 모아 노선ID 중복 제거) ② 노선마다 노선 정보(첫차, 막차 및 배차 등)
  ③ 노선마다 경유 정류소(순서 및 좌표) → 정류소 목록은 ③에서 중복 제거해 만듦.
- 이어 받기: 노선별 결과를 _cache/에 저장, 다시 실행하면 있는 것은 건너뜀. 하루 한도(22) 및 키 오류(30~33)면 멈추고 rc 2.
- XML 항목 이름을 그대로 CSV 열 이름으로 씀.
- 저장: 01_원천데이터/인천_버스/정적_<YYYYMMDD>/ (노선목록, 노선정보, 노선경유정류소 및 정류소 .csv, 끝나면 _완료.txt)
키는 api_collect.read_key(값은 찍지 않음). 호출은 초당 1회.
사용: python scripts/incheon_static.py
"""
import csv, json, os, re, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import api_collect as ac

API = 'https://apis.data.go.kr/6280000'
ROOT = os.path.join(BASE, '01_원천데이터', '인천_버스')
TERMS = [str(i) for i in range(10)] + ['M', 'N', '광역', '좌석', '급행', '간선', '지선', '순환', '마을', '심야', '드림', '공항', '송도', '영종', '강화', '옹진']
GAP = 1.0
TRIES = 40
_last = [0.0]


class Stop(Exception):
    pass


def mask(s, key):
    """키 값과 URL에 넣는 인코딩된 키(quote)를 모두 가림"""
    s = str(s)
    if key:
        s = s.replace(key, '***').replace(urllib.parse.quote(key, safe=''), '***')
    return s


def log(s):
    print(f'{datetime.now():%m-%d %H:%M:%S} [인천수집] {s}', flush=True)


def call(key, path, **params):
    """성공하면 (rows, total): rows는 항목 dict 목록. 결과 없음도 성공([]). 한도 및 키 오류면 Stop."""
    k = key if '%' in key else urllib.parse.quote(key, safe='')
    url = f'{API}/{path}?serviceKey={k}&' + urllib.parse.urlencode(params)
    last = ''
    for t in range(1, TRIES + 1):
        w = _last[0] + GAP - time.time()
        if w > 0:
            time.sleep(w)
        _last[0] = time.time()
        try:
            txt = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=40).read().decode('utf-8', 'replace')
        except Exception as e:
            last = f'{type(e).__name__}: {mask(e, key)[:80]}'
            time.sleep(min(2 * t, 20))
            continue
        txt = mask(txt, key)
        m = re.search(r'returnReasonCode>\s*(\d+)', txt)
        if m:
            code = m.group(1)
            if code == '22':
                raise Stop('하루 호출 한도 초과(22)')
            if code in ('20', '30', '31', '32', '33'):
                raise Stop(f'키, 권한 오류({code})')
            last = f'게이트웨이 오류 {code}'
            time.sleep(min(t, 10))
            continue
        try:
            root = ET.fromstring(txt)
        except ET.ParseError:
            last = '응답을 읽지 못함: ' + re.sub(r'\s+', ' ', txt)[:80]
            time.sleep(min(t, 10))
            continue
        items = root.findall('.//itemList') or root.findall('.//item')
        rows = [{c.tag: (c.text or '').strip() for c in it} for it in items]
        tot = root.findtext('.//totalCount') or ''
        rc = (root.findtext('.//resultCode') or '').strip()
        if not rows and rc not in ('', '0', '00'):
            msg = (root.findtext('.//resultMsg') or '').strip()
            if not re.search(r'NODATA|없|NO_DATA|결과', msg + rc, re.I):
                last = f'resultCode {rc} {msg[:40]}'
                time.sleep(min(t, 10))
                continue
        return rows, int(tot) if tot.isdigit() else None
    raise RuntimeError(f'{path} {params}: {TRIES}번 모두 실패({last})')


def pages(key, path, n=100, **params):
    out, p = [], 1
    while True:
        rows, tot = call(key, path, pageNo=p, numOfRows=n, **params)
        out += rows
        if len(rows) < n or (tot is not None and len(out) >= tot) or p >= 200:
            return out
        p += 1


def save_csv(fn, rows):
    cols = []
    for r in rows:
        for c in r:
            if c not in cols:
                cols.append(c)
    with open(fn, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def pick(r, *names):
    for n in names:
        for k, v in r.items():
            if k.upper() == n:
                return v
    return ''


def cache_file(cache, kind, rid):
    """노선별 캐시 파일 경로: 노선ID(API 값)에서 영문, 숫자, _ 및 - 말고는 _로 바꿔 파일 이름에 씀"""
    safe = re.sub(r'[^0-9A-Za-z_-]', '_', str(rid))
    return os.path.join(cache, f'{kind}_{safe}.json')


def main():
    key = ac.read_key()
    out = os.path.join(ROOT, f'정적_{datetime.now():%Y%m%d}')
    old = sorted(d for d in os.listdir(ROOT) if d.startswith('정적_')) if os.path.isdir(ROOT) else []
    if old and not os.path.exists(os.path.join(ROOT, old[-1], '_완료.txt')):
        out = os.path.join(ROOT, old[-1])          # 덜 끝난 폴더 이어 받기
    cache = os.path.join(out, '_cache')
    os.makedirs(cache, exist_ok=True)
    log(f'시작 → {os.path.relpath(out, BASE)}')
    try:
        # ① 노선 목록
        rfn = os.path.join(cache, 'routes.json')
        routes = json.load(open(rfn, encoding='utf-8')) if os.path.exists(rfn) else {}
        done_terms = set(routes.pop('_terms', []))
        for t in TERMS:
            if t in done_terms:
                continue
            for r in pages(key, 'busRouteService/getBusRouteNo', routeNo=t):
                rid = pick(r, 'ROUTEID')
                if rid:
                    routes[rid] = r
            done_terms.add(t)
            json.dump(dict(routes, _terms=sorted(done_terms)), open(rfn, 'w', encoding='utf-8'), ensure_ascii=False)
            log(f'노선 검색 "{t}" → 누적 노선 {len(routes)}')
        if len(routes) < 100:
            log(f'[확인 필요] 노선이 {len(routes)}개뿐: 검색이 부분 일치가 아닐 수 있음')
        save_csv(os.path.join(out, '노선목록.csv'), list(routes.values()))
        # ②③ 노선별 정보 및 경유 정류소
        ids = sorted(routes)
        for i, rid in enumerate(ids, 1):
            for kind, path in (('info', 'busRouteService/getBusRouteId'), ('sec', 'busRouteService/getBusRouteSectionList')):
                fn = cache_file(cache, kind, rid)
                if os.path.exists(fn):
                    continue
                rows = pages(key, path, routeId=rid)
                json.dump(rows, open(fn, 'w', encoding='utf-8'), ensure_ascii=False)
            if i % 20 == 0 or i == len(ids):
                log(f'노선별 받기 {i}/{len(ids)}')
        info, sec, stops = [], [], {}
        for rid in ids:
            for r in json.load(open(cache_file(cache, 'info', rid), encoding='utf-8')):
                info.append(dict(r, _ROUTEID=rid))
            for r in json.load(open(cache_file(cache, 'sec', rid), encoding='utf-8')):
                sec.append(dict(r, _ROUTEID=rid))
                sid = pick(r, 'BSTOPID', 'NODEID', 'STATIONID')
                if sid and sid not in stops:
                    stops[sid] = {k: v for k, v in r.items() if not re.match(r'(?i)ROUTE|PATHSEQ|DIR', k)}
        save_csv(os.path.join(out, '노선정보.csv'), info)
        save_csv(os.path.join(out, '노선경유정류소.csv'), sec)
        save_csv(os.path.join(out, '정류소.csv'), list(stops.values()))
        msg = f'노선 {len(ids)}, 노선정보 {len(info)}행, 경유정류소 {len(sec)}행, 정류소 {len(stops)}개'
        open(os.path.join(out, '_완료.txt'), 'w', encoding='utf-8').write(f'{datetime.now():%Y-%m-%d %H:%M} {msg}\n')
        log(f'끝:{msg}')
        return 0
    except Stop as e:
        log(f'멈춤: {e}: 다음 시도 때 이어 받음')
        return 2
    except RuntimeError as e:
        log(f'멈춤: {e}: 다음 시도 때 이어 받음')
        return 1


if __name__ == '__main__':
    sys.exit(main())
