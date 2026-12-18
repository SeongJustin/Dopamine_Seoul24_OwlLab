# -*- coding: utf-8 -*-
"""밤 이동과 N버스 공백 지표 (01~04시 기준, s1_od_night_extract.py의 v3 결과를 입력으로 쓰면 01시, 02~03시 및 04시도 따로 셈).

기준 시간대: 일반(주간) 버스가 토요일에도 00시대까지 다녀(check_regular_bus_gap.py: 서울 전체 정류장 통과 00시 약 8.9만 회 →
    01시 1.8만 → 02시 0.2만), 00시 이동은 N버스만의 문제가 아니다. 그래서 기본 시간대를 일반 버스가 끊기는 01~04시(01시대엔 아직 일부, 02시부터 N버스뿐)로 두고,
    00시, 00~04시, 23시는 비교용으로 함께 센다. 공백 동쌍 및 정류소 없는 동 순위도 01~04시 기준.

입력: 02_가공데이터/생활이동_OD_심야/v3/월별/od_night_YYYYMM.csv.gz (s1_od_night_extract.py 결과, 01 / 02-03 / 04 나눔. 없으면 v2/, 그것도 없으면 월별/)
      01_원천데이터/노선정류소/data.go.kr-15000193_N노선_경유정류소_*.csv (시내 N버스 14개 노선 정류소 좌표)
      01_원천데이터/경계/admdongkor_HangJeongDong_*.geojson (행정동 경계, adm_cd2 앞 8자리 = 생활이동 코드)

정류소 기준: 동 경계에서 500m 안에 어떤 노선의 정류소가 있으면 그 노선이 그 동을 지난다고 본다.
  비교용으로 '동 중심에서 500m 안'(더 엄격)과 '동 안'(동 안에 정류소가 있을 때만)도 함께 센다.
분류(출발 및 도착 동 기준, 같은 동 안 이동은 따로):
  직결       두 동을 함께 지나는 N버스 노선이 있음
  환승1회    출발 동 노선과 도착 동 노선이 한 동에서 만남
  정류소없음 출발 또는 도착 동 500m 안에 N버스 정류소가 없음
  그밖       두 번 이상 갈아타야 함
  코드불일치 경계 파일에 없는 동 코드(옛 코드 대응표에도 없음)
  ※ 방향, 운행 시각 및 배차 간격은 보지 않는 '최대한 좋게 본' 분류다.
옛 동 코드: 용신동(11230536)은 2026년 신설동(11230515) 및 용두동(11230533)으로 나뉘어, 두 동의 노선을 합쳐 본다.
달 구분: 처리 방식이 다른 달(2024-11, 2024-12, 2025-01, 2026-02)은 '이상한 달'로 따로 센다.
이동시간: v2나 v3 입력이면 '모든 이동'과 '120분 이하'를 함께 센다(4시간 넘는 '이동'이 섞여 있어서).

출력: 02_가공데이터/심야수요_공백/
  요약.csv            기준(500m/동안), 달 구분, 이동시간, 시간대 및 수단별 밤평균 이동과 분류 비율
  월별_분류별.csv      월, 밤유형, 시간대, 수단, 분류(두 기준), 거리 및 이동시간별 이동 합계와 밤 수
  공백_동쌍_상위.csv   정상 달, 120분 이하, 01~04시 및 2km 이상에서 직결이 아닌 동 쌍 상위 300 (500m 기준)
  정류소없는동_상위.csv 500m 안에 N버스 정류소가 없는 동의 01~04시 출발+도착 (정상 달, 120분 이하 및 2km 이상)
  동별_N노선.csv       동마다 500m 안을 지나는 노선, 동 안 노선, 가장 가까운 정류소까지 거리
  정류소_행정동.csv    N버스 정류소 → 행정동
결과 메모: 04_실행파일_메모/결과메모/1단계_심야수요_공백_결과.txt
사용: python s1_gap_metrics.py
"""
import csv, datetime as dt, glob, gzip, json, math, os, re
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
SRC_ROOT = os.environ.get('S1_OUT') or os.path.join(P, '02_가공데이터', '생활이동_OD_심야')
OUT = os.environ.get('S2_OUT') or os.path.join(P, '02_가공데이터', '심야수요_공백')
MEMO = os.environ.get('S2_MEMO') or os.path.join(P, '04_실행파일_메모', '결과메모')
CITY = ['N13', 'N15', 'N16', 'N26', 'N30', 'N31', 'N37', 'N51', 'N61', 'N62', 'N64', 'N72', 'N73', 'N75']
WALK_M = 500
ANOMALY = {'202411', '202412', '202501', '202602'}
CROSS = {'11230536': ['11230515', '11230533']}      # 옛 코드 → 나뉜 새 동
HB_OF = {'01': '01시', '02': '02~03시', '03': '02~03시', '02-03': '02~03시', '04': '04시', '01-04': '01~04시', '00': '00시', '23': '23시'}
LATE_HB = {'01시', '02~03시', '04시', '01~04시'}            # 01~04시를 이루는 칸(v2 입력은 '01~04시' 한 칸)
HB_SETS = {'01~04시': LATE_HB, '00시': {'00시'}, '00~04시': {'00시'} | LATE_HB, '23시': {'23시'},
           '01시': {'01시'}, '02~03시': {'02~03시'}, '04시': {'04시'}}
GRPNAME = {'T': '대중교통', 'C': '차량', 'W': '도보', 'O': '기타'}
CATS = ['직결', '환승1회', '정류소없음', '그밖', '코드불일치']
KX = 111320 * math.cos(math.radians(37.55))
KY = 110950


def xy(lon, lat):
    return (lon - 127.0) * KX, (lat - 37.55) * KY


def load_dongs():
    f = sorted(glob.glob(os.path.join(P, '01_원천데이터', '경계', '*.geojson')))[-1]
    gj = json.load(open(f, encoding='utf-8'))
    dongs = {}
    for ft in gj['features']:
        pr = ft['properties']
        if pr.get('sido') != '11':
            continue
        g = ft['geometry']
        polys = g['coordinates'] if g['type'] == 'MultiPolygon' else [g['coordinates']]
        rings = [[xy(x, y) for x, y in ring] for poly in polys for ring in poly]
        polys_xy = [[[xy(x, y) for x, y in ring] for ring in poly] for poly in polys]
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        outer = max((poly[0] for poly in polys_xy), key=lambda r: abs(ring_area(r)))
        dongs[pr['adm_cd2'][:8]] = {'name': pr['adm_nm'].replace('서울특별시 ', ''), 'polys': polys_xy, 'rings': rings,
                                    'bbox': (min(xs), min(ys), max(xs), max(ys)), 'center': ring_centroid(outer)}
    return f, dongs


def ring_area(r):
    return sum(r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1] for i in range(len(r) - 1)) / 2


def ring_centroid(r):
    a = ring_area(r) or 1e-9
    cx = sum((r[i][0] + r[i + 1][0]) * (r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1]) for i in range(len(r) - 1)) / (6 * a)
    cy = sum((r[i][1] + r[i + 1][1]) * (r[i][0] * r[i + 1][1] - r[i + 1][0] * r[i][1]) for i in range(len(r) - 1)) / (6 * a)
    return cx, cy


def inside_ring(x, y, ring):
    c = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            c = not c
        j = i
    return c


def inside(x, y, d):
    for poly in d['polys']:
        if inside_ring(x, y, poly[0]) and not any(inside_ring(x, y, h) for h in poly[1:]):
            return True
    return False


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    qx, qy = ax + t * dx, ay + t * dy
    return math.hypot(px - qx, py - qy)


def dist_to_dong(x, y, d, limit):
    b = d['bbox']
    if x < b[0] - limit or x > b[2] + limit or y < b[1] - limit or y > b[3] + limit:
        return None
    if inside(x, y, d):
        return 0.0
    best = None
    for ring in d['rings']:
        for i in range(len(ring) - 1):
            v = seg_dist(x, y, ring[i][0], ring[i][1], ring[i + 1][0], ring[i + 1][1])
            if best is None or v < best:
                best = v
    return best


def month_files():
    for ver in ('v3', 'v2'):
        fs = sorted(glob.glob(os.path.join(SRC_ROOT, ver, '월별', 'od_night_*.csv.gz')))
        if fs:
            return ver, os.path.join(SRC_ROOT, ver, '월별'), fs
    v1 = sorted(glob.glob(os.path.join(SRC_ROOT, '월별', 'od_night_*.csv.gz')))
    return 'v1', os.path.join(SRC_ROOT, '월별'), v1


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(MEMO, exist_ok=True)
    _, dongs = load_dongs()
    stopf = sorted(glob.glob(os.path.join(P, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_경유정류소_*.csv')))[-1]
    DR500, DRin, DRc = defaultdict(set), defaultdict(set), defaultdict(set)
    near = defaultdict(lambda: 1e9)
    stops_out, uniq, sxy = [], set(), []
    for r in csv.DictReader(open(stopf, encoding='utf-8-sig')):
        if r['노선'] not in CITY:
            continue
        try:
            lon, lat = float(r['gpsX']), float(r['gpsY'])
        except ValueError:
            continue
        x, y = xy(lon, lat)
        uniq.add(r['station'])
        sxy.append((x, y))
        home = ''
        for code, d in dongs.items():
            cx, cy = d['center']
            if abs(x - cx) <= WALK_M and abs(y - cy) <= WALK_M and math.hypot(x - cx, y - cy) <= WALK_M:
                DRc[code].add(r['노선'])
            v = dist_to_dong(x, y, d, WALK_M)
            if v is None:
                continue
            if v == 0.0:
                home = code
                DRin[code].add(r['노선'])
            if v <= WALK_M:
                DR500[code].add(r['노선'])
            if v < near[code]:
                near[code] = v
        stops_out.append([r['노선'], r['station'], r['arsId'], r['stationNm'], lon, lat, home, dongs[home]['name'] if home else '서울 밖'])
    for code, d in dongs.items():          # 500m 안에 정류소가 없는 동은 3km까지 넓혀 가장 가까운 정류소 거리를 잰다
        if DR500.get(code):
            continue
        for x, y in set(sxy):
            v = dist_to_dong(x, y, d, 3000)
            if v is not None and v < near[code]:
                near[code] = v
    RD500, RDin, RDc = defaultdict(set), defaultdict(set), defaultdict(set)
    for DR, RD in ((DR500, RD500), (DRin, RDin), (DRc, RDc)):
        for code, rs in DR.items():
            for rt in rs:
                RD[rt].add(code)
    with open(os.path.join(OUT, '정류소_행정동.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['노선', '정류소ID', 'ARS', '정류소명', '경도', '위도', '행정동코드', '행정동'])
        w.writerows(stops_out)
    with open(os.path.join(OUT, '동별_N노선.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['행정동코드', '행정동', f'경계{WALK_M}m안_노선', f'중심{WALK_M}m안_노선', '동안_노선', '경계에서_가장가까운_N정류소(m)'])
        for code in sorted(dongs):
            w.writerow([code, dongs[code]['name'], ' '.join(sorted(DR500.get(code, []))), ' '.join(sorted(DRc.get(code, []))),
                        ' '.join(sorted(DRin.get(code, []))), round(near[code]) if near[code] < 1e9 else ''])

    def routes_of(code, DR):
        if code in dongs:
            return DR.get(code, set())
        if code in CROSS:
            out = set()
            for c in CROSS[code]:
                out |= DR.get(c, set())
            return out
        return None

    cache = {}

    def classify(o, d, which):
        k = (o, d, which)
        if k in cache:
            return cache[k]
        DR, RD = {'500m': (DR500, RD500), '중심500m': (DRc, RDc), '동안': (DRin, RDin)}[which]
        ro, rd = routes_of(o, DR), routes_of(d, DR)
        if ro is None or rd is None:
            c = '코드불일치'
        elif not ro or not rd:
            c = '정류소없음'
        elif ro & rd:
            c = '직결'
        elif any(RD[a] & RD[b] for a in ro for b in rd):
            c = '환승1회'
        else:
            c = '그밖'
        cache[k] = c
        return c

    ver, mon_dir, files = month_files()
    agg = defaultdict(float)
    pair = defaultdict(lambda: [0.0, 0.0])
    nostop = defaultdict(float)
    nights = defaultdict(int)
    unknown = defaultdict(float)
    months = []
    for f in files:
        ym = re.search(r'(\d{6})', os.path.basename(f)).group(1)
        months.append(ym)
        mp = os.path.join(mon_dir, f'meta_{ym}.csv')
        if os.path.exists(mp):
            for r in csv.DictReader(open(mp, encoding='utf-8')):
                nights[(ym, r['night_type'])] = int(r['nights'])
        norm = ym not in ANOMALY
        print(f'  {ym} 읽는 중 ({ver})', flush=True)
        with gzip.open(f, 'rt', encoding='utf-8') as fh:
            rd = csv.reader(fh)
            head = next(rd)
            ix = {h: i for i, h in enumerate(head)}
            has_tt = 'tt' in ix
            for row in rd:
                o, d, hour = row[ix['o']], row[ix['d']], row[ix['hour']]
                if not (o.startswith('11') and d.startswith('11')):
                    continue
                hb = HB_OF.get(hour)
                if hb is None:
                    continue
                nt, grp = row[ix['night_type']], row[ix['grp']]
                tt = row[ix['tt']] if has_tt else '모름'
                c = float(row[ix['cnt']])
                far = '2km이상' if float(row[ix['dist_m']]) >= 2000 else '2km미만'
                if o == d:
                    c5 = ci = cc = '같은동'
                else:
                    c5, ci, cc = classify(o, d, '500m'), classify(o, d, '동안'), classify(o, d, '중심500m')
                agg[(ym, nt, hb, grp, c5, ci, cc, far, tt)] += c
                if c5 == '코드불일치':
                    for x in (o, d):
                        if x not in dongs and x not in CROSS:
                            unknown[x] += c
                if hb in LATE_HB and norm and tt != '120분초과' and far == '2km이상':
                    if c5 in ('환승1회', '정류소없음', '그밖'):
                        a = pair[(o, d)]
                        a[0] += c
                        if grp == 'C':
                            a[1] += c
                    if c5 == '정류소없음':
                        for x in (o, d):
                            if x in dongs and not DR500.get(x):
                                nostop[x] += c
    norm_nights = sum(v for (ym, nt), v in nights.items() if ym not in ANOMALY) or 1
    with open(os.path.join(OUT, '월별_분류별.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['월', '달구분', '밤유형', '시간', '수단', f'분류_경계{WALK_M}m', '분류_동안', f'분류_중심{WALK_M}m', '거리', '이동시간', '이동합계', '밤수'])
        for (ym, nt, hb, grp, c5, ci, cc, far, tt), c in sorted(agg.items()):
            w.writerow([ym, '이상' if ym in ANOMALY else '정상', nt, hb, GRPNAME.get(grp, grp), c5, ci, cc, far, tt, round(c), nights.get((ym, nt), 0)])

    def share(which, mgroup, ttf, hb, grps):
        tot = defaultdict(float)
        for (ym, _, h, grp, c5, ci, cc, far, tt), c in agg.items():
            if h not in HB_SETS[hb] or far != '2km이상' or c5 == '같은동':
                continue
            if mgroup == '정상' and ym in ANOMALY or mgroup == '이상' and ym not in ANOMALY:
                continue
            if ttf == '120분이하' and tt == '120분초과':
                continue
            if grps and grp not in grps:
                continue
            tot[{'500m': c5, '동안': ci, '중심500m': cc}[which]] += c
        n = sum(v for (ym, nt), v in nights.items() if mgroup == '전체' or (mgroup == '정상') == (ym not in ANOMALY)) or 1
        s = sum(tot.values()) or 1
        return {k: 100 * tot.get(k, 0) / s for k in CATS}, s / n

    rows = []
    for which in ('500m', '중심500m', '동안'):
        for mg in ('정상', '전체', '이상'):
            for ttf in (('120분이하', '모든이동') if ver in ('v2', 'v3') else ('모든이동',)):
                for hb in ('01~04시', '00시', '00~04시', '23시') + (('01시', '02~03시', '04시') if ver == 'v3' else ()):
                    for label, grps in (('모든 수단', None), ('차량(택시 포함)', {'C'}), ('대중교통', {'T'})):
                        sh, per = share(which, mg, ttf, hb, grps)
                        rows.append([which, mg, ttf, hb, label, round(per)] + [round(sh[k], 1) for k in CATS])
    with open(os.path.join(OUT, '요약.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['정류소기준', '달구분', '이동시간', '시간', '수단', '밤평균이동(2km이상)'] + [f'{k}(%)' for k in CATS])
        w.writerows(rows)
    top = sorted(pair.items(), key=lambda kv: -kv[1][0])[:300]
    with open(os.path.join(OUT, '공백_동쌍_상위.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['출발동코드', '출발동', '도착동코드', '도착동', f'분류({WALK_M}m)', '밤평균이동(정상달·120분이하·01~04시·2km이상)', '차량비율'])
        for (o, d), (c, cc) in top:
            w.writerow([o, dongs.get(o, {}).get('name', o), d, dongs.get(d, {}).get('name', d), classify(o, d, '500m'),
                        round(c / norm_nights, 1), round(cc / c, 3) if c else ''])
    with open(os.path.join(OUT, '정류소없는동_상위.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['행정동코드', '행정동', '가장가까운_N정류소(m)', '밤평균 출발+도착(정상달·120분이하·01~04시·2km이상)'])
        for x, c in sorted(nostop.items(), key=lambda kv: -kv[1]):
            w.writerow([x, dongs[x]['name'], round(near[x]) if near[x] < 1e9 else '', round(c / norm_nights, 1)])

    def line(which, mg, ttf, hb, label='모든 수단'):
        for r in rows:
            if r[0] == which and r[1] == mg and r[2] == ttf and r[3] == hb and r[4] == label:
                return f"[{which}, {mg} 달, {ttf}, {hb}, {label}] 밤평균 {r[5]:,}건: 직결 {r[6]}%, 환승1회 {r[7]}%, 정류소없음 {r[8]}%, 그밖 {r[9]}%, 코드불일치 {r[10]}%"
        return ''
    ttm = '120분이하' if ver in ('v2', 'v3') else '모든이동'
    nostop_dongs = [c for c in dongs if not DR500.get(c)]
    lines = [f'=== 밤 이동, N버스 공백 (01~04시 기준, 01시, 02~03시 및 04시 따로)  {dt.datetime.now():%Y-%m-%d %H:%M} ===',
             f'자료: s1_od_night_extract.py {ver} {months[0] if months else "-"}~{months[-1] if months else "-"} ({len(months)}개월, 밤 {sum(nights.values())}개 중 정상 달 {norm_nights}개). 서울 안 다른 동 사이 2km 이상',
             f'정류소 기준: 동 경계에서 {WALK_M}m 안 N버스 정류소 → {WALK_M}m 안에 정류소 없는 동 {len(nostop_dongs)}/{len(dongs)}곳 '
             f'(동 중심 {WALK_M}m 기준 {len([c for c in dongs if not DRc.get(c)])}곳, 동 안 기준 {len([c for c in dongs if not DRin.get(c)])}곳)',
             '이상한 달(처리 방식 다름): ' + ', '.join(sorted(ANOMALY)) + ': 기본 값은 정상 달로 계산',
             line('500m', '정상', ttm, '01~04시'), line('중심500m', '정상', ttm, '01~04시'), line('동안', '정상', ttm, '01~04시'),
             line('500m', '정상', ttm, '01~04시', '차량(택시 포함)'), line('500m', '정상', ttm, '01~04시', '대중교통'),
             line('500m', '정상', '모든이동', '01~04시') if ver in ('v2', 'v3') else '', line('500m', '이상', ttm, '01~04시'),
             ('시간대별(01시엔 시내버스가 아직 있고 04시엔 첫차): ' + line('500m', '정상', ttm, '02~03시')) if ver == 'v3' else '',
             ('   ' + line('중심500m', '정상', ttm, '02~03시') + ' / ' + line('동안', '정상', ttm, '02~03시')) if ver == 'v3' else '',
             ('   ' + line('500m', '정상', ttm, '01시') + ' / ' + line('500m', '정상', ttm, '04시')) if ver == 'v3' else '',
             '비교(00~04시 묶음, 일반 버스가 다니는 시간): ' + line('500m', '정상', ttm, '00~04시'),
             '비교: ' + line('500m', '정상', ttm, '00시'), '비교: ' + line('500m', '정상', ttm, '23시'),
             '공백 상위 동 쌍(정상 달, 120분 이하, 01~04시, 2km 이상, 직결 아님): ' + ', '.join(
                 f"{dongs.get(o, {}).get('name', o)}→{dongs.get(d, {}).get('name', d)} {c / norm_nights:.0f}" for (o, d), (c, cc) in top[:5]),
             '500m 안에 N버스 정류소 없는 동 상위: ' + ', '.join(f"{dongs[x]['name']}({round(near[x])}m)" for x, _ in sorted(nostop.items(), key=lambda kv: -kv[1])[:6]),
             '경계에 없는 동 코드: ' + (', '.join(f'{k} 이동 {v:,.0f}' for k, v in sorted(unknown.items(), key=lambda kv: -kv[1])[:5]) if unknown else '없음 (용신동은 신설동, 용두동으로 대응)'),
             f'출력: {os.path.relpath(OUT, P)}']
    lines = [x for x in lines if x]
    print('\n'.join(lines), flush=True)
    with open(os.path.join(MEMO, '1단계_심야수요_공백_결과.txt'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')


if __name__ == '__main__':
    main()
