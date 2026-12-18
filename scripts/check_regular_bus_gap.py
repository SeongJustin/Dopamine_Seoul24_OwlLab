# -*- coding: utf-8 -*-
"""점검: 토요일 지하철 막차 뒤 '공백'을 일반 버스까지 넣어 다시 잰다.
목적: s1_lastbus_data.py 및 check_firsttm_gap.py의 공백은 N버스만 보는데, 막차 뒤에도 일반(주간) 버스가 다니면 공백이 아니다.
방법: TOPIS 정류장 및 노선별 시간대별 운행횟수(OA-21220)로, 역 400m 안 정류장에 N버스가 아닌 노선
      (간선, 지선, 순환, 광역, 마을, 경기, 인천 및 공항 등)이 토요일 밤 몇 시 칸까지 다니는지 센다.
- 기준_날짜 D의 00시 및 01시 칸은 D일 밤(자정 넘어)의 운행이다(운행일 기준). 근거(아래 [확인] 줄): 휴일 다음 평일의
  00시 운행횟수는 평소 수준이고(9/28 월, 8/18 화), 휴일 당일 00시는 줄어든다(9/24 목, 8/17 월).
- 1시간 칸 자료라 막차가 23:40이면 23시 칸 운행이 막차 전인지 뒤인지 모른다 → 일반 버스까지 넣은 공백을 범위(하한~상한)로 낸다.
- 일반 버스는 막차 시각 칸부터 끊김 없이 이어지는 칸까지만 '다닌다'고 본다(드문 늦은 운행 하나로 공백이 메워졌다고 보지 않음).
  하한: 마지막 운행 칸의 끝(+60분)까지 일반 버스가 다녔다고 볼 때, 상한: 그 칸의 시작(막차 칸이면 막차 시각)에 끊겼다고 볼 때.
입력: 02_가공데이터/막차계산기/지하철역_N버스_연계.csv, 토요일공백_자료별.csv
      01_원천데이터/마스터_TOPIS/OA-21231_정류장마스터.csv, OA-21230_노선마스터.csv
      01_원천데이터/운행횟수_TOPIS/OA-21220_tpss_sta_route_hturn_{MONTHS}.zip (기본 202608 및 202609)
출력: 02_가공데이터/막차계산기/토요일공백_일반버스포함.csv, 토요일공백_일반버스포함_요약.json(calc_biz_numbers.py가 읽음),
      04_실행파일_메모/결과메모/1단계_토요일공백_일반버스_결과.txt(덧붙임)
규칙: - '이어지는 칸'은 02시 칸까지만 본다(MAX_H): 03시 칸에는 그 운행일 아침 첫차(03:5x)가 섞임.
      - '시내버스만' 민감도는 간선, 지선, 순환 및 마을(광역 뺌). 서울 전체 밤 운행에 시내버스만의 합도 함께 낸다.
      - 민감도: 한 시간에 일반 노선이 2개 이상 지나야 '다닌다'고 볼 때(th2)도 함께 낸다(1개만 지나도 다닌다고 보면 공백을 작게 잡음).
      - N버스 첫차는 check_firsttm_gap.py(로거 위치로 보정한 값)를 쓴다.
사용: python check_regular_bus_gap.py [202607 202608 ...]"""
import csv, datetime as dt, json, math, os, statistics, sys, zipfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.environ.get('PROJ') or os.path.dirname(HERE)
RAW = os.path.join(P, '01_원천데이터')
OUT = os.path.join(P, '02_가공데이터', '막차계산기')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
MONTHS = sys.argv[1:] or ['202608', '202609']
NEAR_M = 400
HOURS = {'22': 26, '23': 27, '24': 4, '25': 5, '26': 6, '27': 7}   # 밤 시각(24=자정~1시, 25=1~2시 …) → CSV 열 번호(0부터)


def rd(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return list(csv.DictReader(raw.decode(enc).splitlines()))
        except UnicodeDecodeError:
            continue
    raise SystemExit(f'읽기 실패: {path}')


def dist_m(x1, y1, x2, y2):
    k = math.pi / 180
    a = math.sin((y2 - y1) * k / 2) ** 2 + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def hm(s):
    if not s:
        return None
    h, m = s.split(':')[:2]
    return int(h) * 60 + int(m)


link = [r for r in rd(os.path.join(OUT, '지하철역_N버스_연계.csv'))
        if r['서울안'] == 'Y' and r.get(f'{NEAR_M}m안_N정류소수') not in ('', '0', None)]
gaps = defaultdict(dict)                                   # 역 → {출처: 토요일 N버스 공백(분)}
for r in rd(os.path.join(OUT, '토요일공백_자료별.csv')):
    if r['토요일_막차뒤_첫N버스까지(분)'] != '':
        gaps[r['역사명']][r['첫차시각_출처']] = int(r['토요일_막차뒤_첫N버스까지(분)'])
SRC = sorted({s for g in gaps.values() for s in g})
stops = [(s['정류장_ID'], float(s['경도']), float(s['위도']))
         for s in rd(os.path.join(RAW, '마스터_TOPIS', 'OA-21231_정류장마스터.csv')) if s['경도'] and s['위도']]
rmaster = {r['노선_ID']: r for r in rd(os.path.join(RAW, '마스터_TOPIS', 'OA-21230_노선마스터.csv'))}


_NC = {}


def is_n(rid):
    if rid not in _NC:
        nm = rmaster.get(rid, {}).get('노선_명칭', '')
        _NC[rid] = nm.startswith('N') or '심야' in nm
    return _NC[rid]


near = {}
for r in link:
    x, y = float(r['경도']), float(r['위도'])
    near[r['역사명']] = {i for i, a, b in stops
                       if abs(a - x) < 0.006 and abs(b - y) < 0.005 and dist_m(a, b, x, y) <= NEAR_M}
idset = {i.encode() for v in near.values() for i in v}

# 토요일(그리고 참고로 일요일) 밤, 정류장별 및 시각 칸별로 '일반 노선' 집합
runs = defaultdict(set)                    # (날짜, 정류장, 시각칸) → {노선}
allsum = defaultdict(int)                  # (토요일, 'N'|'일반', 시각칸) → 서울 전체 정류장 통과 횟수
WD = {}
city = defaultdict(set)                    # 서울 시내버스(간선, 지선, 순환 및 마을)만
CITY_T = ('간선', '지선', '순환', '마을')
MAX_H = 26                                  # '이어지는 칸'은 02시 칸까지(03시 칸엔 아침 첫차가 섞임)
_TY = {}
dates = set()
for ym in MONTHS:
    zp = os.path.join(RAW, '운행횟수_TOPIS', f'OA-21220_tpss_sta_route_hturn_{ym}.zip')
    if not os.path.exists(zp):
        print('없음:', zp)
        continue
    with zipfile.ZipFile(zp) as z:
        for m in z.namelist():
            with z.open(m) as fh:
                fh.readline()
                for line in fh:
                    d0 = line[1:9]
                    wd0 = WD.get(d0)
                    if wd0 is None:
                        wd0 = WD[d0] = dt.date(int(d0[:4]), int(d0[4:6]), int(d0[6:])).weekday()
                    if wd0 == 5:                                   # 서울 전체 토요일 밤 시간대별 합(정류장 통과 횟수)
                        f0 = line.split(b',')
                        rid0 = f0[1].strip(b'"').decode()
                        cls = 'N' if is_n(rid0) else '일반'
                        ty0 = _TY.get(rid0)
                        if ty0 is None:
                            ty0 = _TY[rid0] = rmaster.get(rid0, {}).get('노선_유형', '')
                        for h, c in HOURS.items():
                            v = f0[c].strip(b'"')
                            if v:
                                allsum[(d0.decode(), cls, h)] += int(v)
                                if cls == '일반' and ty0 in CITY_T:
                                    allsum[(d0.decode(), '시내', h)] += int(v)
                    if line[24:33] not in idset:
                        continue
                    f = line.decode('ascii', 'replace').rstrip().replace('"', '').split(',')
                    if len(f) < 28:
                        continue
                    d = f[0]
                    wd = dt.date(int(d[:4]), int(d[4:6]), int(d[6:])).weekday()
                    if wd not in (5, 6) or is_n(f[1]):
                        continue
                    dates.add(d)
                    typ = rmaster.get(f[1], {}).get('노선_유형', '')
                    for h, c in HOURS.items():
                        if f[c] not in ('', '0'):
                            runs[(d, f[2], h)].add(f[1])
                            if typ in CITY_T:
                                city[(d, f[2], h)].add(f[1])
sat = sorted(d for d in dates if dt.date(int(d[:4]), int(d[4:6]), int(d[6:])).weekday() == 5)


def routes_at(station, d, h, table):
    s = set()
    for i in near[station]:
        s |= table.get((d, i, h), set())
    return s


def last_contig(cnt, bL, th=1):
    """막차 시각 칸(bL)부터 일반 노선이 th개 이상 끊김 없이 이어지는 마지막 칸(02시 칸까지). 막차 칸에도 없으면 None.
    (드문 늦은 운행, 예를 들어 01시 0개인데 02시 1개인 경우는 이어지지 않으므로 넣지 않음)"""
    if cnt.get(str(bL), 0) < th:
        return None
    h = bL
    while h + 1 <= MAX_H and cnt.get(str(h + 1), 0) >= th:
        h += 1
    return h


def combined(L, gap, last_h):
    """막차 L(분), N버스 공백 gap(분), 일반 버스 마지막 운행 칸 last_h(22~26, 없으면 None) → (하한, 상한)"""
    F = L + gap
    bL = L // 60
    if last_h is None or last_h < bL:
        return gap, gap
    lo = max(0, F - (last_h * 60 + 60))
    hi = max(0, F - max(L, last_h * 60)) if last_h > bL else gap
    return lo, hi


rows, res = [], defaultdict(list)
for r in link:
    nm = r['역사명']
    L = hm(r['토요일막차(마지막출발)'])
    per_sat = []
    bL = L // 60 if L is not None else 23
    for d in sat:
        cnt = {h: len(routes_at(nm, d, h, runs)) for h in HOURS}
        ccnt = {h: len(routes_at(nm, d, h, city)) for h in HOURS}
        per_sat.append((d, cnt, last_contig(cnt, bL), last_contig(ccnt, bL), last_contig(cnt, bL, 2)))
    med = {h: statistics.median(x[1][h] for x in per_sat) for h in HOURS} if per_sat else {}
    lasts = [x[2] for x in per_sat if x[2] is not None]
    last_med = int(statistics.median_low(lasts)) if lasts else None
    clast = [x[3] for x in per_sat if x[3] is not None]
    last_city_med = int(statistics.median_low(clast)) if clast else None
    l2 = [x[4] for x in per_sat if x[4] is not None]
    last2_med = int(statistics.median_low(l2)) if l2 else None
    for src in SRC:
        g = gaps.get(nm, {}).get(src)
        if g is None or L is None:
            continue
        lo, hi = combined(L, g, last_med)
        clo, chi = combined(L, g, last_city_med)
        lo2, hi2 = combined(L, g, last2_med)
        res[src].append((nm, L, g, lo, hi, clo, chi, med, last_med, lo2, hi2))
        rows.append([nm, r['호선'], src, r['토요일막차(마지막출발)'], g, lo, hi, clo, chi, lo2, hi2,
                     med.get('23', ''), med.get('24', ''), med.get('25', ''), med.get('26', ''),
                     '' if last_med is None else f'{last_med % 24:02d}시', len(per_sat)])

with open(os.path.join(OUT, '토요일공백_일반버스포함.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['역사명', '호선', 'N버스_첫차시각_출처', '토요일막차', 'N버스만_공백(분)',
                '일반버스포함_공백_하한(분)', '일반버스포함_공백_상한(분)', '시내버스만포함_하한(분)', '시내버스만포함_상한(분)',
                '노선2개이상기준_하한(분)', '노선2개이상기준_상한(분)',
                '일반노선수_23시(토요일중앙값)', '일반노선수_00시', '일반노선수_01시', '일반노선수_02시', '일반버스_마지막운행칸(중앙값)', '토요일수'])
    w.writerows(rows)

KST = dt.timezone(dt.timedelta(hours=9))
fmt = lambda m: f'{m // 60:02d}:{m % 60:02d}'
lines = [f'=== 1단계 점검: 토요일 막차 공백에 일반 버스 넣기  {dt.datetime.now(KST):%Y-%m-%d %H:%M} ===',
         f'자료: OA-21220 정류장 및 노선별 시간대별 운행횟수 {", ".join(MONTHS)}, 토요일 {len(sat)}일({sat[0] if sat else "-"}~{sat[-1] if sat else "-"}), 역 {NEAR_M}m 안 모든 정류장, N 및 심야 노선을 뺀 모든 노선',
         '[확인] 00시, 01시 칸은 그 날짜 밤(운행일 기준): 휴일 다음 평일 00시가 평소 수준, 휴일 당일 00시가 줄어듦']
for src in SRC:
    v = res[src]
    g1 = [x for x in v if x[2] > 0]
    g30 = [x for x in v if x[2] >= 30]
    lo30 = [x for x in v if x[3] >= 30]
    hi30 = [x for x in v if x[4] >= 30]
    lo1 = [x for x in v if x[3] > 0]
    hi1 = [x for x in v if x[4] > 0]
    clo30 = [x for x in v if x[5] >= 30]
    chi30 = [x for x in v if x[6] >= 30]
    a30 = [x for x in v if x[9] >= 30]
    b30 = [x for x in v if x[10] >= 30]
    lines.append(f'[{src}] N버스만: 공백 역 {len(g1)}곳, 30분 이상 {len(g30)}곳 → 일반 버스까지 넣으면: 공백 역 {len(lo1)}~{len(hi1)}곳, '
                 f'30분 이상 {len(lo30)}~{len(hi30)}곳 (시내버스만 넣으면 30분 이상 {len(clo30)}~{len(chi30)}곳, '
                 f'한 시간에 일반 노선 2개 이상일 때만 다닌다고 보면 공백 역 {sum(1 for x in v if x[9] > 0)}~{sum(1 for x in v if x[10] > 0)}곳, 30분 이상 {len(a30)}~{len(b30)}곳)')
    for x in sorted(g30, key=lambda x: -x[2]):
        nm, L, g, lo, hi, clo, chi, med, lm, lo2, hi2 = x
        lines.append(f'    {nm}: 토 막차 {fmt(L)}, 첫 N버스 {fmt(L + g)}(공백 {g}분) | 일반 노선 수 23시 {med["23"]:g}, 00시 {med["24"]:g}, 01시 {med["25"]:g}'
                     f' → 일반 버스 포함 공백 {lo}~{hi}분 (노선 2개 이상 기준 {lo2}~{hi2}분)')
hs = ['23', '24', '25', '26', '27']
med_all = {cls: {h: statistics.median(allsum.get((d, cls, h), 0) for d in sat) for h in hs} for cls in ('일반', '시내', 'N')} if sat else {}
if med_all:
    lines.append('서울 전체 토요일 밤 정류장 통과 횟수(토요일 중앙값): N 아닌 모든 노선(경기, 인천 포함): ' + ' → '.join(f'{int(h) % 24:02d}시 {med_all["일반"][h]:,.0f}' for h in hs)
                 + ' | 서울 시내버스(간선, 지선, 순환, 마을)만: ' + ' → '.join(f'{int(h) % 24:02d}시 {med_all["시내"][h]:,.0f}' for h in hs)
                 + ' | N 노선: ' + ' → '.join(f'{int(h) % 24:02d}시 {med_all["N"][h]:,.0f}' for h in hs))
    lines.append('주의: 03시 칸 일반 노선 운행에는 그 운행일 아침 첫차(03:5x)가 섞여, 이어지는 칸은 02시까지만 봄')
lines.append('범위 뜻: 하한=일반 버스가 마지막 운행 칸 끝까지 다녔다고 볼 때, 상한=그 칸 시작(또는 막차 시각)에 끊겼다고 볼 때. 방향은 따지지 않음(아무 노선이나)')
summ = {'months': MONTHS, 'saturdays': sat, 'citywide_sat_median': med_all, 'by_source': {}}
for src in SRC:
    v = res[src]
    summ['by_source'][src] = {
        'n_only_gap_st': sum(1 for x in v if x[2] > 0), 'n_only_30': sum(1 for x in v if x[2] >= 30),
        'gap_st_lo': sum(1 for x in v if x[3] > 0), 'gap_st_hi': sum(1 for x in v if x[4] > 0),
        'g30_lo': sum(1 for x in v if x[3] >= 30), 'g30_hi': sum(1 for x in v if x[4] >= 30),
        'g30_hi_list': [x[0] for x in sorted(v, key=lambda x: -x[4]) if x[4] >= 30],
        'th2_gap_st_lo': sum(1 for x in v if x[9] > 0), 'th2_gap_st_hi': sum(1 for x in v if x[10] > 0),
        'th2_g30_lo': sum(1 for x in v if x[9] >= 30), 'th2_g30_hi': sum(1 for x in v if x[10] >= 30),
        'city_g30_lo': sum(1 for x in v if x[5] >= 30), 'city_g30_hi': sum(1 for x in v if x[6] >= 30),
        'stations': {x[0]: {'sat_last': fmt(x[1]), 'n_gap': x[2], 'comb_lo': x[3], 'comb_hi': x[4], 'th2_lo': x[9], 'th2_hi': x[10]}
                     for x in v if x[2] >= 30 or x[4] > 0}}
json.dump(summ, open(os.path.join(OUT, '토요일공백_일반버스포함_요약.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
lines.append('출력: 02_가공데이터\\막차계산기\\토요일공백_일반버스포함.csv')
print('\n'.join(lines))
with open(os.path.join(MEMO, '1단계_토요일공백_일반버스_결과.txt'), 'a', encoding='utf-8') as fh:
    fh.write('\n'.join(lines) + '\n\n')
