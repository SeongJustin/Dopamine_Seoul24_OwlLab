# -*- coding: utf-8 -*-
"""막차계산기 기본 자료 만들기.

입력(01_원천데이터):
  지하철/data.go.kr-15098251_서울교통공사_열차운행시각표_*.csv   역별 및 열차별 도착/출발 시각 (cp949)
  노선정류소/data.go.kr-15000193_N노선_기본정보_*.csv           N노선 배차간격(계획), 첫차 및 막차
  노선정류소/data.go.kr-15000193_N노선_경유정류소_*.csv         N노선 정류소 순서 및 좌표
  노선정류소/N버스_정류소별_첫막차예정_API.csv                   정류소별 N버스 첫차 및 막차 예정 시각
  노선정류소/OA-15067_버스정류소위치정보_*.xlsx                 지하철역 좌표 추정용(역 이름이 붙은 버스정류소)
  (있으면) 따릉이/*.csv                                         따릉이 대여소 좌표 → N정류소 300m 안 대여소 수
  (있으면) 02_가공데이터/1단계_최적화/노선별_운행재배분.csv       실제 밤 평균 운행 횟수
  (있으면) 02_가공데이터/심야수요_공백/정류소_행정동.csv          정류소 행정동(s1_gap_metrics.py 결과)
출력(02_가공데이터/막차계산기/):
  지하철_역별_첫막차.csv     요일, 호선, 역 및 방향별 첫차, 막차, 막차 행선지
  지하철_역간_막차.csv.gz    같은 호선 두 역 사이 마지막 열차(출발 및 도착 시각)
  N버스_정류소_시각표.csv    노선 및 정류소별 첫차와 막차 예정, 배차간격(계획/실측), 좌표
  지하철역_N버스_연계.csv    역 400m 안 N버스 정류소, 지하철 막차 뒤 첫 N버스까지 걸리는 시간
  막차계산기_기본자료.json   앱에서 바로 읽는 묶음
결과 메모: 04_실행파일_메모/결과메모/1단계_막차계산기_데이터_결과.txt
시각은 자정을 넘으면 24:10처럼 24를 더해 적는다(시각표 관례).
종착역 '도착'만 있는 행을 막차 출발로 세지 않는다. 역 좌표는 TOPIS 역사마스터(OA-21232)를 먼저 쓴다.
  토요일 막차와 그 뒤 첫 N버스까지의 공백도 함께 낸다. 시각표는 서울교통공사 노선만 들어 있다(9호선 1단계, 신분당선,
  우이신설선, 신림선, 공항철도 및 코레일 구간 없음). N버스 시각은 '예정' 시각이라 날마다 조금씩 다르다.
첫차 보정: N버스 정류소 첫차 예정 시각(API)이 공동배차 노선의 다른 쪽 기점에서 출발하는 차를 빠뜨린다
  (N15 남태령 북행, N13 복정 등). 로거 위치 기록으로 본 처음 통과 시각(firstpass_logger.py, 기록한 모든 밤 중 가장 이른 값)이
  더 이르면 그 값을 첫차예정으로 쓰고, 원래 API 값은 첫차예정_API 열에 남긴다(위치 기록은 약 8분 간격이라 통과를 늦게 잡는 쪽).
막차 보정: 첫차 보정은 firstpass_logger의 엄격 규칙(기점 및 회차지에서 기다린 기록, 기점 첫 출발 전 통과 뺌)을 따른다.
  정류소 막차 예정 시각(API)도 실제보다 이른 곳이 많아(보정한 곳의 중앙값 약 2시간), 로거가 05시 넘어서까지 기록한 밤 모두에서 마지막 통과가
  관측된 정류소는 그 밤들 중 가장 이른 마지막 통과(이동 기록의 앞 시각)가 API보다 늦으면 그 값을 막차예정으로 쓴다(원래 값은 막차예정_API 열).
차고지 이동 제외: 막차 보정에서 차고지로 들어가는 마지막 이동(마지막 전진 이동이 방향 시작
  순번에 닿거나 넘어가는 것, 예: N75 89→92)을 빼고, 기점(순번 1)에서 기다린 첫차는 노선 기점 첫 출발(firstBusTm)에 떠난 것으로 본다.
  결과 메모에 노선별로 센 수와 서로 다른 정류소 수를 함께 적는다.
사용: python s1_lastbus_data.py
"""
import csv, datetime as dt, glob, gzip, json, math, os, re, statistics, sys, zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
RAW = os.path.join(P, '01_원천데이터')
OUT = os.environ.get('S4_OUT') or os.path.join(P, '02_가공데이터', '막차계산기')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
CITY = ['N13', 'N15', 'N16', 'N26', 'N30', 'N31', 'N37', 'N51', 'N61', 'N62', 'N64', 'N72', 'N73', 'N75']
DAYNAME = {'DAY': '평일', 'SAT': '토요일', 'END': '휴일'}
NEAR_M = 400
KST = dt.timezone(dt.timedelta(hours=9))               # 서버 시간대와 관계없이 한국 시각으로 적음


def latest(pattern):
    fs = sorted(glob.glob(os.path.join(RAW, pattern)))
    return fs[-1] if fs else None


def hms(s, night=False):
    """'24:10:30' / '001626' / '20261129003000' -> 초. night=True면 정오 전 시각은 다음날로 본다."""
    s = (s or '').strip().strip('"')
    if not s or s == ':':
        return None
    try:
        if ':' in s:
            p = [int(x) for x in s.split(':') if x != '']
            if not p:
                return None
            h, m, sec = (p + [0, 0])[:3]
        else:
            s = s[-6:] if len(s) >= 6 else s.zfill(6)
            h, m, sec = int(s[:2]), int(s[2:4]), int(s[4:6])
    except ValueError:
        return None
    if (night and h < 12) or (not night and h < 4):
        h += 24
    return h * 3600 + m * 60 + sec


def fmt(t):
    if t is None:
        return ''
    t = int(round(t / 60))
    return f'{t // 60:02d}:{t % 60:02d}'


def dist_m(x1, y1, x2, y2):
    k = math.pi / 180
    a = (math.sin((y2 - y1) * k / 2) ** 2
         + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(a))


def read_xlsx(path):
    """첫 시트를 행 목록으로. openpyxl이 없으면 zip 안 XML을 직접 읽는다."""
    try:
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    except ImportError:
        pass
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    z = zipfile.ZipFile(path)
    ss = []
    if 'xl/sharedStrings.xml' in z.namelist():
        for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
            ss.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
    rows = []
    for row in ET.fromstring(z.read('xl/worksheets/sheet1.xml')).iter('{%s}row' % ns['m']):
        cur = {}
        for c in row.findall('m:c', ns):
            ref = re.match(r'([A-Z]+)', c.get('r')).group(1)
            col = 0
            for ch in ref:
                col = col * 26 + ord(ch) - 64
            v = c.find('m:v', ns)
            if c.get('t') == 's' and v is not None:
                val = ss[int(v.text)]
            elif c.get('t') == 'inlineStr':
                val = ''.join(t.text or '' for t in c.iter('{%s}t' % ns['m']))
            else:
                val = v.text if v is not None else None
            cur[col - 1] = val
        rows.append([cur.get(i) for i in range(max(cur) + 1)] if cur else [])
    return rows


def subway():
    f = latest('지하철/data.go.kr-15098251_*.csv')
    rd = csv.reader(open(f, encoding='cp949', newline=''))
    head = [h.strip('"﻿') for h in next(rd)]
    ix = {h: i for i, h in enumerate(head)}
    trips = defaultdict(list)
    names = {}
    for r in rd:
        if len(r) < len(head):
            continue
        g = lambda k: r[ix[k]].strip('"')
        dep, arr = hms(g('열차출발시간')), hms(g('열차도착시간'))
        if dep is None and arr is None:
            continue
        line, code, day = g('호선'), g('역사코드'), g('주중주말')
        names[code] = g('역사명')
        trips[(day, line, g('방향'), g('열차코드'), g('출발역'), g('도착역'))].append(
            (dep if dep is not None else arr, dep, arr if arr is not None else dep, code))
    first_last = {}
    pair = {}
    for (day, line, dr, train, _, de), st in trips.items():
        st.sort()
        for _, dep, _, code in st:
            if dep is None:          # 종착역 도착만 있는 행: 이 역에서 떠나는 열차가 아님
                continue
            k = (day, line, code, dr)
            a = first_last.setdefault(k, [dep, dep, de, 0])
            if dep < a[0]:
                a[0] = dep
            if dep > a[1]:
                a[1], a[2] = dep, de
            if dep >= 23 * 3600:
                a[3] += 1
        if st[-1][0] < 21 * 3600:
            continue
        for i in range(len(st)):
            _, dep_i, _, ci = st[i]
            if dep_i is None:
                continue
            for j in range(i + 1, len(st)):
                tj_arr, cj = st[j][2], st[j][3]
                if cj == ci:
                    continue
                k = (day, line, ci, cj)
                if k not in pair or dep_i > pair[k][0]:
                    pair[k] = (dep_i, tj_arr, train, de)
    return f, names, first_last, pair


def norm_station(nm):
    b = re.split(r'[(]', str(nm))[0].strip().replace(' ', '')
    return b[:-1] if b.endswith('역') and len(b) > 2 else b


def master_coords():
    f = latest('마스터_TOPIS/OA-21232_역사마스터.csv')
    pts = defaultdict(list)
    if not f:
        return pts
    for enc in ('cp949', 'utf-8-sig'):
        try:
            for r in csv.DictReader(open(f, encoding=enc)):
                try:
                    pts[norm_station(r['역사명'])].append((float(r['경도']), float(r['위도'])))
                except (KeyError, ValueError):
                    continue
            break
        except UnicodeDecodeError:
            pts.clear()
    return pts


def station_coords(names):
    mpts = master_coords()
    f = latest('노선정류소/OA-15067_버스정류소위치정보_*.xlsx')
    rows = read_xlsx(f)
    head = [str(h) for h in rows[0]]
    iname, ix, iy = head.index('정류소명'), head.index('X좌표'), head.index('Y좌표')
    stops = []
    for r in rows[1:]:
        try:
            stops.append((str(r[iname]), float(r[ix]), float(r[iy])))
        except (TypeError, ValueError, IndexError):
            continue
    toks = [(set(t for t in re.split(r'[.\s()·]', s) if t), x, y) for s, x, y in stops]
    coords = {}
    for nm in set(names.values()):
        mp = mpts.get(norm_station(nm))
        if mp:
            # 같은 이름이 서울 밖에도 있을 수 있어(예: 양평) 서울 범위 안 좌표를 먼저 쓴다
            inner = [p for p in mp if 126.76 <= p[0] <= 127.19 and 37.42 <= p[1] <= 37.71] or mp
            coords[nm] = (statistics.median(x for x, _ in inner), statistics.median(y for _, y in inner), '역사마스터')
            continue
        base = re.split(r'[(]', nm)[0].strip()
        keys = {base if base.endswith('역') else base + '역'}
        for a in re.findall(r'\(([^)]+)\)', nm):
            a = a.split('.')[0].strip()
            if a and not a.endswith('앞'):
                keys.add(a if a.endswith('역') else a + '역')
        hit = [(x, y) for ts, x, y in toks if any(t.startswith(k) for t in ts for k in keys)]
        strict = False
        if not hit and len(base) >= 3:
            # '남부터미널', '경찰병원'처럼 정류소 이름에 '역'이 안 붙는 역: 이름이 똑같은 정류소만, 한곳에 모여 있을 때만 쓴다
            hit = [(x, y) for ts, x, y in toks if base in ts]
            strict = True
        if not hit:
            continue
        mx, my = statistics.median(x for x, _ in hit), statistics.median(y for _, y in hit)
        hit2 = [(x, y) for x, y in hit if dist_m(x, y, mx, my) <= 800] or hit
        if strict and len(hit2) < len(hit):
            continue
        coords[nm] = (statistics.median(x for x, _ in hit2), statistics.median(y for _, y in hit2), f'역이름 정류소 {len(hit2)}곳')
    return f, coords


def nbus():
    base = {}
    for r in csv.DictReader(open(latest('노선정류소/data.go.kr-15000193_N노선_기본정보_*.csv'), encoding='utf-8-sig')):
        base[r['노선']] = {'배차간격_계획(분)': int(r['term']) if r['term'].strip().isdigit() else None,
                         '첫차': fmt(hms(r['firstBusTm'], night=True)), '막차': fmt(hms(r['lastBusTm'], night=True)),
                         '기점': r['stStationNm'], '종점': r['edStationNm'], '길이(km)': r['length'],
                         '운수사': re.sub(r'\s+[\d-]+$', '', r['corpNm']).strip()}
    real = {}
    rf = os.path.join(P, '02_가공데이터', '1단계_최적화', '노선별_운행재배분.csv')
    if os.path.exists(rf):
        for r in csv.DictReader(open(rf, encoding='utf-8-sig')):
            if r.get('밤유형') == '전체':
                real[r['노선']] = (r.get('현행운행', ''), r.get('현행배차(분)', ''))
    sched = {}
    for r in csv.DictReader(open(os.path.join(RAW, '노선정류소', 'N버스_정류소별_첫막차예정_API.csv'), encoding='utf-8-sig')):
        if r['status'] == '정상':
            v = (hms(r['firstBusTm'], True), hms(r['lastBusTm'], True))
            sched[(r['route'], r['ars'], r['seq'])] = v
            sched.setdefault((r['route'], r['ars']), v)
    dong = {}
    df = os.path.join(P, '02_가공데이터', '심야수요_공백', '정류소_행정동.csv')
    if os.path.exists(df):
        for r in csv.DictReader(open(df, encoding='utf-8-sig')):
            dong[(r['노선'], r['정류소ID'])] = r['행정동']
    stops = []
    for r in csv.DictReader(open(latest('노선정류소/data.go.kr-15000193_N노선_경유정류소_*.csv'), encoding='utf-8-sig')):
        if r['노선'] not in CITY:
            continue
        fs, ls = sched.get((r['노선'], r['arsId'], r['seq'])) or sched.get((r['노선'], r['arsId'])) or (None, None)
        try:
            x, y = float(r['gpsX']), float(r['gpsY'])
        except ValueError:
            continue
        stops.append({'노선': r['노선'], '순번': int(r['seq']), '정류소ID': r['station'], 'ARS': r['arsId'],
                      '정류소명': r['stationNm'], '방향': r['direction'], '경도': x, '위도': y,
                      '행정동': dong.get((r['노선'], r['station']), ''), '첫차예정': fs, '막차예정': ls})
    # 로거 위치 기록으로 본 처음 통과가 더 이르면 그 값을 씀
    for s in stops:
        s['첫차예정_API'], s['첫차_로거관측'], s['첫차_보정'] = s['첫차예정'], None, ''
    try:
        sys.path.insert(0, HERE)
        from firstpass_logger import first_pass, direction_starts
        fp = first_pass(P, starts=direction_starts(stops))
        for s in stops:
            obs = [v['first'][(s['노선'], s['순번'])] for v in fp.values() if (s['노선'], s['순번']) in v['first']]
            if obs:
                s['첫차_로거관측'] = min(obs)
                if s['첫차예정'] is None or min(obs) < s['첫차예정']:
                    s['첫차예정'], s['첫차_보정'] = min(obs), 'Y'
    except Exception as ex:
        print(f'로거 위치 기록으로 첫차를 보정하지 못함({type(ex).__name__}): API 값 그대로 씀', flush=True)
    # 막차도 로거의 마지막 통과로 보정. API 값이 없는 곳은 채우지 않음(기점은 마지막 통과가 덜 잡힘)
    for s in stops:
        s['막차예정_API'], s['막차_로거관측'], s['막차_보정'] = s['막차예정'], None, ''
    try:
        from firstpass_logger import last_pass, direction_starts
        lp = [v for v in last_pass(P, starts=direction_starts(stops)).values() if v['full']]
        for s in stops:
            obs = [v['last'].get((s['노선'], s['순번'])) for v in lp]
            if lp and all(o is not None for o in obs):
                s['막차_로거관측'] = min(obs)
                if s['막차예정'] is not None and min(obs) > s['막차예정']:
                    s['막차예정'], s['막차_보정'] = min(obs), 'Y'
    except Exception as ex:
        print(f'로거 위치 기록으로 막차를 보정하지 못함({type(ex).__name__}): API 값 그대로 씀', flush=True)
    return base, real, stops


def bikes():
    pts = []
    for f in glob.glob(os.path.join(RAW, '따릉이', '*.csv')):
        for enc in ('utf-8-sig', 'cp949'):
            try:
                rd = csv.DictReader(open(f, encoding=enc))
                fields = rd.fieldnames or []
                hx = next((h for h in fields if h and ('경도' in h or h.upper() in ('LOT', 'LONGITUDE', 'STATIONLONGITUDE'))), None)
                hy = next((h for h in fields if h and ('위도' in h or h.upper() in ('LAT', 'LATITUDE', 'STATIONLATITUDE'))), None)
                if not hx or not hy:
                    break
                for r in rd:
                    try:
                        pts.append((float(r[hx]), float(r[hy])))
                    except (TypeError, ValueError):
                        pass
                break
            except UnicodeDecodeError:
                continue
    return pts


def seoul_checker():
    fs = sorted(glob.glob(os.path.join(RAW, '경계', '*.geojson')))
    polys = []
    if fs:
        gj = json.load(open(fs[-1], encoding='utf-8'))
        for ft in gj['features']:
            if ft['properties'].get('sido') != '11':
                continue
            g = ft['geometry']
            for poly in (g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]):
                xs = [p[0] for p in poly[0]]
                ys = [p[1] for p in poly[0]]
                polys.append(((min(xs), min(ys), max(xs), max(ys)), poly))

    def ring_in(x, y, ring):
        c = False
        j = len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
                c = not c
            j = i
        return c

    def in_seoul(x, y):
        for (x0, y0, x1, y1), poly in polys:
            if x0 <= x <= x1 and y0 <= y <= y1 and ring_in(x, y, poly[0]) and not any(ring_in(x, y, h) for h in poly[1:]):
                return True
        return False
    return in_seoul


def gap_after(last, fb, lb):
    if last is None or not fb:
        return None
    if min(fb) <= last <= max(lb or fb):
        return 0
    after = [t for t in fb if t >= last]
    return (min(after) - last) if after else None


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(MEMO, exist_ok=True)
    f_sub, names, first_last, pair = subway()
    with open(os.path.join(OUT, '지하철_역별_첫막차.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['요일', '호선', '역사코드', '역사명', '방향', '첫차', '막차', '막차행선지', '23시이후열차수'])
        for (day, line, code, dr), (a, b, de, n23) in sorted(first_last.items()):
            w.writerow([DAYNAME.get(day, day), line, code, names[code], dr, fmt(a), fmt(b), de, n23])
    with gzip.open(os.path.join(OUT, '지하철_역간_막차.csv.gz'), 'wt', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['요일', '호선', '출발역코드', '출발역', '도착역코드', '도착역', '막차출발', '도착', '열차코드', '행선지'])
        for (day, line, ci, cj), (ti, tj, train, de) in sorted(pair.items()):
            w.writerow([DAYNAME.get(day, day), line, ci, names[ci], cj, names[cj], fmt(ti), fmt(tj), train, de])
    f_bus, coords = station_coords(names)
    base, real, stops = nbus()
    bike = bikes()
    by_route = defaultdict(list)
    for s in stops:
        by_route[s['노선']].append(s)
    with open(os.path.join(OUT, 'N버스_정류소_시각표.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['노선', '순번', '정류소ID', 'ARS', '정류소명', '방향', '경도', '위도', '행정동', '첫차예정', '막차예정',
                    '배차간격_계획(분)', '실측_밤평균운행', '실측_평균배차(분)'] + (['따릉이_300m'] if bike else [])
                   + ['첫차예정_API', '첫차_로거관측(가장이른)', '첫차_보정', '막차예정_API', '막차_로거관측(두 밤 중 이른)', '막차_보정'])
        for rt in CITY:
            for s in sorted(by_route[rt], key=lambda s: s['순번']):
                rr = real.get(rt, ('', ''))
                row = [rt, s['순번'], s['정류소ID'], s['ARS'], s['정류소명'], s['방향'], s['경도'], s['위도'], s['행정동'],
                       fmt(s['첫차예정']), fmt(s['막차예정']), base.get(rt, {}).get('배차간격_계획(분)'), rr[0], rr[1]]
                if bike:
                    s['따릉이'] = sum(1 for x, y in bike if abs(x - s['경도']) < 0.004 and abs(y - s['위도']) < 0.003
                                    and dist_m(x, y, s['경도'], s['위도']) <= 300)
                    row.append(s['따릉이'])
                w.writerow(row + [fmt(s['첫차예정_API']), fmt(s['첫차_로거관측']), s['첫차_보정'],
                                  fmt(s['막차예정_API']), fmt(s['막차_로거관측']), s['막차_보정']])
    lines_of = defaultdict(set)
    last_by = defaultdict(dict)
    for (day, line, code, dr), (a, b, de, n23) in first_last.items():
        nm = names[code]
        lines_of[nm].add(line)
        last_by[day][nm] = max(last_by[day].get(nm, 0), b)
    last_any = last_by['DAY']
    diffs = [first_last[(d, l, c, r)][1] - first_last[('SAT', l, c, r)][1] for (d, l, c, r) in first_last
             if d == 'DAY' and ('SAT', l, c, r) in first_last]
    in_seoul = seoul_checker()
    link = []
    for nm in sorted(lines_of):
        c = coords.get(nm)
        row = {'역사명': nm, '호선': '·'.join(sorted(lines_of[nm])), '평일막차(마지막출발)': fmt(last_any.get(nm)),
               '토요일막차(마지막출발)': fmt(last_by['SAT'].get(nm))}
        if not c:
            row['좌표근거'] = '못찾음'
            link.append(row)
            continue
        near = [s for s in stops if abs(s['경도'] - c[0]) < 0.006 and abs(s['위도'] - c[1]) < 0.005
                and dist_m(s['경도'], s['위도'], c[0], c[1]) <= NEAR_M]
        routes = sorted({s['노선'] for s in near})
        fb = [s['첫차예정'] for s in near if s['첫차예정']]
        lb = [s['막차예정'] for s in near if s['막차예정']]
        gap = gap_after(last_any.get(nm), fb, lb) if near else None
        gap_sat = gap_after(last_by['SAT'].get(nm), fb, lb) if near else None
        row.update({'서울안': 'Y' if in_seoul(c[0], c[1]) else 'N',
                    '토요일_막차뒤_첫N버스까지(분)': '' if gap_sat is None else round(gap_sat / 60)})
        row.update({'경도': round(c[0], 6), '위도': round(c[1], 6), '좌표근거': c[2],
                    f'{NEAR_M}m안_N정류소수': len(near), 'N노선': ' '.join(routes),
                    'N버스첫차예정(가장이른)': fmt(min(fb)) if fb else '',
                    'N버스막차예정(가장늦은)': fmt(max(lb)) if lb else '',
                    '막차뒤_첫N버스까지(분)': '' if gap is None else round(gap / 60)})
        link.append(row)
    cols = ['역사명', '호선', '서울안', '경도', '위도', '좌표근거', '평일막차(마지막출발)', '토요일막차(마지막출발)', f'{NEAR_M}m안_N정류소수', 'N노선',
            'N버스첫차예정(가장이른)', 'N버스막차예정(가장늦은)', '막차뒤_첫N버스까지(분)', '토요일_막차뒤_첫N버스까지(분)']
    with open(os.path.join(OUT, '지하철역_N버스_연계.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in link:
            w.writerow({k: r.get(k, '') for k in cols})
    js = {'만든시각': f'{dt.datetime.now(KST):%Y-%m-%d %H:%M}',
          '자료': {'지하철': os.path.basename(f_sub), '정류소좌표': os.path.basename(f_bus)},
          'N노선': {rt: dict(base.get(rt, {}),
                           실측_밤평균운행=real.get(rt, ('', ''))[0], 실측_평균배차=real.get(rt, ('', ''))[1],
                           정류소=[[s['순번'], s['ARS'], s['정류소명'], round(s['경도'], 6), round(s['위도'], 6),
                                 fmt(s['첫차예정']), fmt(s['막차예정'])]
                                for s in sorted(by_route[rt], key=lambda s: s['순번'])]) for rt in CITY},
          '지하철역': {r['역사명']: {k: r.get(k) for k in ('호선', '경도', '위도', '평일막차(마지막출발)', 'N노선', '막차뒤_첫N버스까지(분)')
                                 if r.get(k) not in (None, '')} for r in link}}
    with open(os.path.join(OUT, '막차계산기_기본자료.json'), 'w', encoding='utf-8') as fh:
        json.dump(js, fh, ensure_ascii=False, separators=(',', ':'))
    found = [r for r in link if r.get('좌표근거') != '못찾음']
    seoul_st = [r for r in found if r.get('서울안') == 'Y']
    no_n = [r for r in seoul_st if not r.get(f'{NEAR_M}m안_N정류소수')]
    with_n = [r for r in seoul_st if r.get(f'{NEAR_M}m안_N정류소수')]
    waits = [r for r in with_n if r.get('막차뒤_첫N버스까지(분)') not in (None, '') and r['막차뒤_첫N버스까지(분)'] > 0]
    waits_sat = [r for r in with_n if r.get('토요일_막차뒤_첫N버스까지(분)') not in (None, '') and r['토요일_막차뒤_첫N버스까지(분)'] > 0]
    early = [r for r in link if r.get('평일막차(마지막출발)') and r['평일막차(마지막출발)'] < '24:00']
    med_wait = statistics.median([r['막차뒤_첫N버스까지(분)'] for r in waits]) if waits else '-'
    med_sat = statistics.median([r['토요일_막차뒤_첫N버스까지(분)'] for r in waits_sat]) if waits_sat else '-'
    uniq_stops = len({s['정류소ID'] for s in stops})
    nfix = [s for s in stops if s['첫차_보정'] == 'Y']
    nfix20 = [s for s in nfix if s['첫차예정_API'] is not None and s['첫차예정_API'] - s['첫차예정'] >= 1200]
    lfix = [s for s in stops if s['막차_보정'] == 'Y']
    lfix20 = [s for s in lfix if s['막차예정'] - s['막차예정_API'] >= 1200]
    lmed = statistics.median([(s['막차예정'] - s['막차예정_API']) / 60 for s in lfix]) if lfix else 0
    uq = lambda xs: len({s['정류소ID'] for s in xs})                      # 서로 다른 정류소 수
    lby = defaultdict(list)
    for s in lfix:
        lby[s['노선']].append((s['막차예정'] - s['막차예정_API']) / 60)
    lrt = sorted((statistics.median(v), k) for k, v in lby.items())
    lrt_txt = f', 노선별 중앙값 {lrt[0][0]:.0f}분({lrt[0][1]})~{lrt[-1][0]:.0f}분({lrt[-1][1]})' if lrt else ''
    lines = [f'=== 막차계산기 기본 자료  {dt.datetime.now(KST):%Y-%m-%d %H:%M} ===',
             f'지하철 시각표 {os.path.basename(f_sub)}: 역 {len(lines_of)}곳, 역별 첫차 및 막차 {len(first_last):,}줄, 역간 막차 {len(pair):,}쌍',
             f'평일 마지막 열차가 자정 전에 떠나는 역 {len(early)}곳',
             f'역 좌표 {len(found)}/{len(link)}곳(역사마스터 {sum(1 for r in found if r["좌표근거"] == "역사마스터")}곳, 나머지는 역 이름 붙은 버스정류소로 추정), 그중 서울 안 {len(seoul_st)}곳 - 못 찾은 역: '
             + ', '.join(r['역사명'] for r in link if r.get('좌표근거') == '못찾음')[:300],
             f'N버스 시내 14개 노선 정류소 {len(stops):,}개(노선별로 센 수), 서로 다른 정류소 {uniq_stops:,}곳, 첫차 및 막차 예정 시각 있는 곳 {sum(1 for s in stops if s["첫차예정"]):,}개',
             f'토요일 막차는 평일보다 중앙값 {statistics.median(diffs) / 60:.0f}분 이름(역, 호선, 방향 조합 {len(diffs)}개, 30분 이상 이른 것 {sum(1 for d in diffs if d >= 1800)}개)' if diffs else '토요일 비교 없음',
             f'서울 안 역 {len(seoul_st)}곳 중 {NEAR_M}m 안에 N버스 정류소가 없는 역 {len(no_n)}곳: ' + ', '.join(r['역사명'] for r in no_n)[:400],
             f'N버스 정류소가 {NEAR_M}m 안에 있는 서울 역 {len(with_n)}곳 중 막차 뒤 첫 N버스까지 빈 시간이 생기는 역: 평일 {len(waits)}곳(중앙값 {med_wait}분), '
             f'토요일 {len(waits_sat)}곳(중앙값 {med_sat}분, 30분 이상 {sum(1 for r in waits_sat if r["토요일_막차뒤_첫N버스까지(분)"] >= 30)}곳)',
             f'N버스 첫차 보정(로거 위치 기록의 처음 통과가 더 이른 곳): {len(nfix):,}개, 그중 20분 이상 당겨진 곳 {len(nfix20):,}개: 원래 값은 첫차예정_API 열'
             f' (노선별로 센 수, 서로 다른 정류소로는 {uq(nfix):,}곳, {uq(nfix20):,}곳)',
             f'N버스 막차 보정(05시 넘어 기록한 밤 모두에서 마지막 통과가 더 늦은 곳, 그 밤들 중 이른 값): {len(lfix):,}개, 그중 20분 이상 늦춰진 곳 {len(lfix20):,}개(중앙값 {lmed:.0f}분): 원래 값은 막차예정_API 열'
             f' (노선별로 센 수, 서로 다른 정류소로는 {uq(lfix):,}곳, {uq(lfix20):,}곳{lrt_txt})',
             '따릉이: ' + (f'대여소 {len(bike):,}곳 반영' if bike else '자료 없음(01_원천데이터/따릉이/ 에 대여소 CSV를 두고 다시 실행)'),
             f'출력: {os.path.relpath(OUT, P)}']
    print('\n'.join(lines), flush=True)
    with open(os.path.join(MEMO, '1단계_막차계산기_데이터_결과.txt'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')


if __name__ == '__main__':
    main()
