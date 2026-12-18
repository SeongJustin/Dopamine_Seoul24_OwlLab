# -*- coding: utf-8 -*-
"""올빼미랩 콘솔(서울시 모드) 시험판 자료: data/console.json 만들기
사용: python build_console.py <프로젝트 폴더> <transit.json(.gz)> <out.json>
- 행정동 경계(서울 427개), 01~04시 공백 동쌍 상위 300 및 정류소 없는 동(02_가공데이터/심야수요_공백의 공백 분석 결과), 동별 500m 안 N노선
- N노선 경로(경로좌표, 약 3.5m로 줄임)와 운행 재배분 입력(scripts/s1_optimize_runs.py와 같은 정의, 2026-08~10 밤, 평일 밤 및 휴일 전날 밤):
  하룻밤 운행 n = 정류소별 밤 합계(21~05시)의 중앙값을 밤마다 낸 뒤 그 중앙값, 운행 시간 S = 기본자료 첫차~막차.
  승차 B 및 가장 붐비는 구간의 운행 1회당 재차 L: 환경 변수 OLB_TOPIS=1이고 02_가공데이터/실측_TOPIS의 승차인원_N노선_정류장별.csv 및 구간재차_N노선_구간별.csv가
  있으면 s1_optimize_runs.py와 같게(밤 유형별, L은 밤 전체 재차합 ÷ 밤 전체 통과 횟수의 가장 큰 구간). 아니면(기본) B는 월별 승하차(23~05시 하루 평균 승차:
  밤 유형을 나누지 못함), L은 넣지 않음(콘솔의 혼잡도 셈을 끔).
- 배차 간격 변동계수: 버스 위치 실측 기록 0.32(금요일과 토요일 밤, 노선 중앙값).
- 첫 운행 조정: 막차계산기 자료(transit.json: 지하철은 서울교통공사 1~9호선만, 도시 및 광역철도는 뺌)로 서울 안 지하철역마다(지하철역_N버스_연계.csv의 274역, 역사마스터 좌표에서 400m) 그 역 마지막 지하철 및
  400m 안 일반 버스 마지막 탈 시각 뒤 400m 안 N버스 정류소 첫 통과(밤 첫차: 자정 전 통과 포함)까지 빈 시간(요일별).
  N버스 첫 통과는 정류소 첫차 예정(02_가공데이터/막차계산기/N버스_정류소_시각표.csv의 첫차예정: API 첫차를 로거 첫 통과로 보정,
  정류소마다 노선 중 가장 이른 것). 그 파일이 없으면 막차계산기 N버스 차편의 첫 통과를 씀.
  빈 시간은 분 단위로 반올림하고(파이썬 round: .5는 짝수 쪽) '30분 이상'으로 셈. 타고 내릴 수 없는 '(가상)' 정류소는 뺌.
  400m 안에 N버스 정류소가 없는 역도 넣음(noN, 가장 가까운 N정류소 거리).
"""
import csv, datetime as dt, glob, gzip, json, os, sys, collections
import numpy as np, pandas as pd

PROJ, TRANSIT, OUT = sys.argv[1:4]
METRO19 = set('123456789')      # 첫 운행 조정의 '역 마지막 지하철'은 서울교통공사 1~9호선만
D02 = os.path.join(PROJ, '02_가공데이터'); D01 = os.path.join(PROJ, '01_원천데이터')
R5 = lambda v: round(float(v), 5)

# ---------- 행정동 ----------
g = json.load(open(os.path.join(D01, '경계', 'admdongkor_HangJeongDong_ver20261001.geojson'), encoding='utf-8'))
dongs = []
for f in g['features']:
    p = f['properties']
    if str(p.get('sido')) != '11':
        continue
    geom = f['geometry']; polys = geom['coordinates'] if geom['type'] == 'MultiPolygon' else [geom['coordinates']]
    rings = [[[[R5(x), R5(y)] for x, y in ring] for ring in poly] for poly in polys]
    xs = [x for poly in rings for x, y in poly[0]]; ys = [y for poly in rings for x, y in poly[0]]
    dongs.append({'c': str(p['adm_cd2'])[:8], 'n': p['adm_nm'].replace('서울특별시 ', ''), 'g': rings,
                  'cx': R5(sum(xs) / len(xs)), 'cy': R5(sum(ys) / len(ys))})
print('행정동', len(dongs))

# ---------- 공백 분석 결과(심야수요_공백) ----------
B = os.path.join(D02, '심야수요_공백')
pairs = [{'o': r['출발동코드'], 'd': r['도착동코드'], 'cls': r['분류(500m)'], 'trips': float(r['밤평균이동(정상달·120분이하·01~04시·2km이상)']),
          'car': float(r['차량비율'])} for r in csv.DictReader(open(os.path.join(B, '공백_동쌍_상위.csv'), encoding='utf-8-sig'))]
nostop = [{'c': r['행정동코드'], 'dist': float(r['가장가까운_N정류소(m)']), 'trips': float(r['밤평균 출발+도착(정상달·120분이하·01~04시·2km이상)'])}
          for r in csv.DictReader(open(os.path.join(B, '정류소없는동_상위.csv'), encoding='utf-8-sig'))]
dongN = {r['행정동코드']: {'b': r['경계500m안_노선'].split(), 'near': float(r['경계에서_가장가까운_N정류소(m)'] or 0)}
         for r in csv.DictReader(open(os.path.join(B, '동별_N노선.csv'), encoding='utf-8-sig'))}
print('공백 동쌍', len(pairs), '정류소 없는 동', len(nostop), '동별 N노선', len(dongN))

# ---------- N노선 경로 ----------
def simplify(pts, tol=3.5):      # 3.5m: 확대해도 도로에서 벗어나 보이지 않게
    kx, ky = 88200, 111000
    if len(pts) < 3: return pts
    P = np.array([[x * kx, y * ky] for x, y in pts])
    keep = np.zeros(len(P), bool); keep[0] = keep[-1] = True; st = [(0, len(P) - 1)]
    while st:
        a, b = st.pop()
        if b <= a + 1: continue
        A, Bv = P[a], P[b]; d = Bv - A; L = np.hypot(*d)
        seg = P[a + 1:b]
        q = seg - A
        dist = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / L if L > 0 else np.hypot(q[:, 0], q[:, 1])
        i = int(np.argmax(dist))
        if dist[i] > tol: keep[a + 1 + i] = True; st += [(a, a + 1 + i), (a + 1 + i, b)]
    return [pts[i] for i in range(len(pts)) if keep[i]]
shp = collections.defaultdict(list)
for r in csv.DictReader(open(os.path.join(D01, '노선정류소', 'data.go.kr-15000193_N노선_경로좌표_20261128.csv'), encoding='utf-8-sig')):
    shp[r['노선']].append((int(r['순번']), float(r['gpsX']), float(r['gpsY'])))
shapes = {k: [[R5(x), R5(y)] for x, y in simplify([(x, y) for _, x, y in sorted(v)])] for k, v in shp.items()}
print('N노선 경로', {k: len(v) for k, v in shapes.items()})

# ---------- 운행 재배분 입력(s1_optimize_runs.py 모형과 같은 꼴) ----------
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30', '100100592': 'N16', '100100593': 'N13',
        '100100610': 'N15', '104000011': 'N31', '111000016': 'N75', '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}
hol = set()
for f in glob.glob(os.path.join(D01, '달력_특일', '*.csv')):
    for r in csv.DictReader(open(f, encoding='utf-8-sig')):
        if r.get('isHoliday') == 'Y': hol.add(r['locdate'])
def ntype(night):
    nxt = night + dt.timedelta(days=1)
    return '휴일전날' if nxt.weekday() >= 5 or nxt.strftime('%Y%m%d') in hol else '평일'
N0, N1 = dt.date(2026, 8, 1), dt.date(2026, 10, 31)
H = [f'버스운행횟수_{h:02d}시' for h in range(24)]
cnt = pd.read_csv(os.path.join(D02, '실측_TOPIS', '운행횟수_N노선_정류장별.csv'), dtype={'기준_날짜': str, '노선_ID': str, '정류장_ID': str},
                  usecols=['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'] + H)
cnt = cnt[cnt['노선_ID'].isin(CITY)]
cnt['date'] = pd.to_datetime(cnt['기준_날짜'], format='%Y%m%d').dt.date
# 밤 D = D의 21~23시 + D+1의 00~05시
ev = cnt[(cnt['date'] >= N0) & (cnt['date'] <= N1)][['date', '노선_ID', '정류장_ID', '정류장_순서'] + H[21:24]].copy(); ev['night'] = ev['date']
mo = cnt[(cnt['date'] > N0) & (cnt['date'] <= N1 + dt.timedelta(days=1))][['date', '노선_ID', '정류장_ID', '정류장_순서'] + H[0:6]].copy()
mo['night'] = mo['date'] - dt.timedelta(days=1)
night = pd.merge(ev.drop(columns='date'), mo.drop(columns='date'), on=['night', '노선_ID', '정류장_ID', '정류장_순서'], how='outer').fillna(0)
# 반쪽 밤 빼기: 저녁(D) 또는 새벽(D+1) 날짜가 자료에 없는 밤(2026-10-05~18이 빠져 10-04 및 10-18 밤이 반쪽), s1_optimize_runs.py와 같게
DATES = set(cnt['date'].unique())
FULL = {d for d in night['night'].unique() if d in DATES and d + dt.timedelta(days=1) in DATES}
HALF = sorted(set(night['night'].unique()) - FULL)
night = night[night['night'].isin(FULL)]
print('반쪽 밤(뺌)', [str(d) for d in HALF], '/ 남은 밤', len(FULL))
hrs = [21, 22, 23, 0, 1, 2, 3, 4, 5]
night['total'] = night[[f'버스운행횟수_{h:02d}시' for h in hrs]].sum(axis=1)
night['nt'] = night['night'].map(ntype)
rid_n = night.groupby(['노선_ID', 'nt', 'night'])['total'].median().reset_index()      # 정류소 중앙값 = 하룻밤 운행(편도 통과) 횟수
nrun = rid_n.groupby(['노선_ID', 'nt'])['total'].median().to_dict()
TOP = os.path.join(D02, '실측_TOPIS')
F_BOARD, F_LOAD = os.path.join(TOP, '승차인원_N노선_정류장별.csv'), os.path.join(TOP, '구간재차_N노선_구간별.csv')
def load_hourly(path, idcols, prefix, hour_fmt):
    """(s1_optimize_runs.py와 같음) 일별 및 시간대별 파일 → (밤, idcols..., 값) 긴 표. 밤 D = D의 21~23시 + D+1의 00~05시"""
    lo, hi = int(N0.strftime('%Y%m%d')), int((N1 + dt.timedelta(days=1)).strftime('%Y%m%d'))
    hcols = [prefix + hour_fmt(h) for h in (21, 22, 23, 0, 1, 2, 3, 4, 5)]
    keep = []
    for ch in pd.read_csv(path, dtype=str, chunksize=400000, encoding='utf-8-sig'):
        ch = ch[ch['노선_ID'].isin(CITY)]
        dnum = ch['기준_날짜'].astype(int)
        ch = ch[(dnum >= lo) & (dnum <= hi)]
        if len(ch):
            keep.append(ch[['기준_날짜'] + idcols + hcols])
    df = pd.concat(keep, ignore_index=True)
    lg = df.melt(id_vars=['기준_날짜'] + idcols, value_vars=hcols, var_name='h', value_name='v')
    lg['h'] = lg['h'].str.replace(prefix, '', regex=False).str.replace('시', '', regex=False).astype(int)
    lg['v'] = pd.to_numeric(lg['v'], errors='coerce').fillna(0.0)
    day = pd.to_datetime(lg['기준_날짜'], format='%Y%m%d')
    lg['night'] = (day - pd.to_timedelta((lg['h'] <= 5).astype(int), unit='D')).dt.date
    lg = lg[(lg['night'] >= N0) & (lg['night'] <= N1) & lg['night'].isin(FULL)]      # 운행횟수와 같은 밤만(반쪽 밤 빼고)
    lg['nt'] = lg['night'].map(ntype)
    return lg
# 승차는 기본으로 월별 승하차(밤 유형을 나누지 못함)만 씀. 환경 변수 OLB_TOPIS=1이면 TOPIS 밤 유형별 승차와 구간 재차를 씀(운행일 선택과 혼잡도 반영이 보이고 승차 값이 바뀜)
USE_TOPIS = os.environ.get('OLB_TOPIS') == '1'
B_TOPIS = USE_TOPIS and os.path.isfile(F_BOARD)
if B_TOPIS:
    bo = load_hourly(F_BOARD, ['노선_ID', '정류장_ID'], '승차_승객_수_', lambda h: f'{h:02d}시')
    B_NT = bo.groupby(['노선_ID', 'nt', 'night'])['v'].sum().groupby(level=[0, 1]).mean().to_dict()       # (노선, 밤 유형) → 밤 평균 승차
    B_SRC = 'TOPIS 정류장별 승차(2026-08~10, 밤 유형별 21~05시 하룻밤 합의 평균)'
else:
    rid_ = pd.read_csv(os.path.join(D02, 'night_ridership_monthly.csv'), dtype={'표준버스정류장ID': str, 'ARS': str})
    rid_ = rid_[rid_['사용년월'].isin([202608, 202609, 202610]) & rid_['hour'].isin([23, 0, 1, 2, 3, 4, 5])]
    rb = rid_.groupby(['노선번호', '표준버스정류장ID', 'hour'])[['일평균승차', '일평균하차']].mean().reset_index()
    B_SRC = '서울시 버스 정류장별 시간대별 승하차(2026-08~10 달마다 하루 평균, 23~05시): 밤 유형을 나누지 못해 두 밤이 같음'
L_OK = USE_TOPIS and os.path.isfile(F_LOAD)
LP = {}
if L_OK:
    ld = load_hourly(F_LOAD, ['노선_ID', '출발_정류장_ID'], '재차인원합_', lambda h: f'{h}시')
    for nt_ in ('평일', '휴일전날'):
        Lt = ld[ld['nt'] == nt_]; Rt = night[night['nt'] == nt_]; nn = Rt['night'].nunique()
        lsum = Lt.groupby(['노선_ID', '출발_정류장_ID'])['v'].sum()
        rsum = Rt.groupby(['노선_ID', '정류장_ID'])['total'].sum(); rsum.index = rsum.index.set_names(['노선_ID', '출발_정류장_ID'])
        j = pd.concat([lsum.rename('load'), rsum.rename('runs')], axis=1).dropna()
        j = j[j['runs'] >= nn]
        j['per_run'] = j['load'] / j['runs']
        for rid__, v in j.groupby(level=0)['per_run'].max().items():
            LP[(rid__, nt_)] = float(v)      # 밤 전체 재차합 ÷ 밤 전체 통과 횟수가 가장 큰 구간(시간대별로 나누면 과대 추정)
L_SRC = 'TOPIS 구간별 재차(2026-08~10, 밤 전체 재차합 ÷ 그 구간 출발 정류소의 밤 전체 통과)' if L_OK else ''
base = json.load(open(os.path.join(D02, '막차계산기', '막차계산기_기본자료.json'), encoding='utf-8'))['N노선']
def tmin(s):
    if not s: return None
    h, m = map(int, str(s).split(':')[:2]); t = h * 60 + m
    return t + 1440 if t < 12 * 60 else t
routes = []
for rid, nm in sorted(CITY.items(), key=lambda kv: kv[1]):
    r = {'id': nm, 'rid': rid}
    b = base.get(nm, {})
    r['first'], r['last'] = b.get('첫차'), b.get('막차')
    f0, f1 = tmin(r['first']), tmin(r['last'])
    r['S'] = round((f1 - f0) / 60, 2) if f0 and f1 and f1 > f0 else 4.5
    for nt, key in (('평일', 'wd'), ('휴일전날', 'he')):
        r['n_' + key] = float(nrun.get((rid, nt), 0))
        if B_TOPIS:
            r['B_' + key] = round(float(B_NT.get((rid, nt), 0)), 1)
        else:
            r['B_' + key] = round(float(rb[rb['노선번호'] == nm]['일평균승차'].sum()), 1)
        r['L_' + key] = round(LP[(rid, nt)], 2) if (rid, nt) in LP else None
    r['shape'] = shapes.get(nm, [])
    routes.append(r)
    print(nm, {k: v for k, v in r.items() if k not in ('shape',)})

# ---------- 첫 운행 조정: 역마다 막차 뒤 N버스 첫 출발까지 ----------
op = gzip.open if TRANSIT.endswith('.gz') else open
T = json.load(op(TRANSIT, 'rt', encoding='utf-8')); S = T['stops']
def dec_bus(e):
    out = [e[0]]
    for x in e[1:]: out.append(out[-1] + x * 10)
    return out
NOSVC = 17 * 3600
stn = collections.defaultdict(list)
for i, s in enumerate(S):
    if s[3] == 0 and s[7] >= 0 and s[1] is not None: stn[s[7]].append(i)
SX = np.array([s[1] if s[1] is not None else np.nan for s in S], float); SY = np.array([s[2] if s[2] is not None else np.nan for s in S], float)
KIND = np.array([s[3] for s in S])
VIRT = np.array(['(가상)' in (s[0] or '') for s in S])          # 타고 내릴 수 없는 가상 정류소(막차계산기도 뺌)
nkey = lambda nm: nm[:-1] if nm.endswith('역') else nm
# 역과 기준점: 지하철역_N버스_연계.csv(서울 안 274역, 역사마스터 좌표). 역마다 기준점 하나
# (승강장마다 재면 여의도 등 결과가 달라지므로 역마다 역사마스터 좌표 하나에서 잼)
m14 = {}
for r_ in csv.DictReader(open(os.path.join(D02, '막차계산기', '지하철역_N버스_연계.csv'), encoding='utf-8-sig')):
    if r_['서울안'] == 'Y' and r_['경도'] and r_['위도']:
        m14[r_['역사명']] = (float(r_['경도']), float(r_['위도']))
groups, unmatched = {}, []
by_name = {}
for gi, ix in stn.items():
    for i_ in ix:                                   # 묶음 안 모든 이름(총신대입구 및 이수는 한 묶음)
        key_ = nkey(S[i_][0])
        if gi not in by_name.setdefault(key_, []): by_name[key_].append(gi)
n_split = 0
for nm14, (cx, cy) in m14.items():
    gis = by_name.get(nm14) or by_name.get(nkey(nm14))     # '서울역'은 연계표에 '서울역'으로 있음
    if not gis:
        unmatched.append(nm14); continue
    # 연계표 역마다 하나. 막차계산기에서 한 묶음인 총신대입구(4호선) 및 이수(7호선)는 이름이 같은 승강장만 씀(없으면 묶음 전체)
    ix_all = [i for g_ in gis for i in stn[g_]]
    ix = [i for i in ix_all if nkey(S[i][0]) == nkey(nm14)] or ix_all
    n_split += int(len(ix) < len(ix_all))
    gi = len(groups)
    dmin = np.hypot((SX - cx) * 88200, (SY - cy) * 111000)
    dmin = np.where(np.isnan(dmin), np.inf, dmin)
    nb = [int(i) for i in np.where((dmin <= 400) & ((KIND == 1) | (KIND == 2)) & ~VIRT)[0]]      # '(가상)' 정류소는 타지 못함
    nn_ = [int(i) for i in np.where((dmin <= 400) & (KIND == 1) & ~VIRT)[0]]
    allN = np.where((KIND == 1) & ~VIRT, dmin, np.inf)
    groups[gi] = {'name': nm14 if nm14.endswith('역') else nm14 + '역', 'x': R5(cx), 'y': R5(cy), 'ix': ix, 'nb': nb, 'nn': nn_, 'nearN': int(np.argmin(allN)), 'nearNd': float(allN.min())}
print('연계표 서울 안 역', len(m14), '/ 막차계산기 역과 맞춤', len(groups), '/ 못 맞춤', unmatched, '/ 묶음에서 이름 같은 승강장만 쓴 역', n_split)
print('서울 안 역 묶음', len(groups), '/ 400m 안 N정류소 없음', sum(1 for G in groups.values() if not G['nn']))
# N버스 정류소 첫 통과: 정류소 첫차 예정(시각표 csv, 로거로 보정). 없으면 막차계산기 N버스 차편
F_NT = os.path.join(D02, '막차계산기', 'N버스_정류소_시각표.csv')
first_ars = {}
if os.path.isfile(F_NT):
    for r_ in csv.DictReader(open(F_NT, encoding='utf-8-sig')):
        a_, v_ = (r_.get('ARS') or '').strip(), (r_.get('첫차예정') or '').strip()
        if not a_ or not v_ or '(가상)' in (r_.get('정류소명') or ''): continue
        h_, m_ = map(int, v_.split(':')[:2]); t_ = h_ * 3600 + m_ * 60
        if h_ < 12: t_ += 24 * 3600                      # s1_lastbus_data.py(hms night=True)와 같게 정오 전은 다음 날
        if t_ < 20 * 3600: continue
        if a_ not in first_ars or t_ < first_ars[a_][0]: first_ars[a_] = (t_, r_['노선'])
FIRST_CSV = bool(first_ars)
FIRST_SRC = ('N버스 정류소 첫차 예정(API 첫차를 버스 위치 실측 기록의 첫 통과로 보정)' if FIRST_CSV
             else '막차계산기 N버스 차편의 정류소 첫 통과(정류소 시각표가 없어 대신 씀: 첫차 예정과 몇 분 다른 역이 있음)')
n_nf = sum(1 for i, s_ in enumerate(S) if s_[3] == 1 and not VIRT[i] and (s_[4] or '').strip() not in first_ars)
print('N버스 첫 통과 출처:', FIRST_SRC, '/ 정류소', len(first_ars), '/ 막차계산기 N정류소 중 첫차 예정 없음', n_nf)
rmin = lambda sec: int(round(sec / 60))             # 분 단위로 반올림(파이썬 round: .5는 짝수 쪽)
gap = []
for day in ('평일', '토요일', '휴일'):
    stop_last = collections.defaultdict(float); stop_first_nb = collections.defaultdict(lambda: 1e9); stop_first_rt = {}
    if FIRST_CSV:
        for i, s_ in enumerate(S):
            if s_[3] == 1 and not VIRT[i] and (s_[4] or '').strip() in first_ars:
                stop_first_nb[i], stop_first_rt[i] = first_ars[s_[4].strip()]
    for r in T['routes']:
        if r['mode'] == 'subway':
            # 1~9호선(서울교통공사 시각표)만: 막차계산기에 함께 든 도시 및 광역철도 노선은 뺌
            if str(r['line']) not in METRO19: continue
            trips = r['tripsByDay'].get(day) or []
            for t in trips:
                for i, s in enumerate(r['stops'][:-1]):
                    stop_last[s] = max(stop_last[s], t[i][1])
        elif r['mode'] == 'bus':
            lb = (r.get('lastBoardByDay') or {}).get(day)
            for e in (r.get('tr') or {}).get(day) or []:
                ts = dec_bus(e)
                for i, s in enumerate(r['stops'][:len(ts) - 1]):
                    if VIRT[s] or (lb and (lb[i] == NOSVC or (lb[i] is not None and ts[i] > lb[i]))): continue
                    stop_last[s] = max(stop_last[s], ts[i])
        elif r['mode'] == 'nbus' and not FIRST_CSV:
            # 정류소 밤 첫차 = 그 밤 첫 통과(자정 전 통과 포함: 자정 뒤만 보면 토요일과 휴일에 막차 전에 이미 N버스가 서는 역도 빈다고 나옴).
            # N버스 차편은 23시 뒤에만 있음(앞날 밤 차편과 섞이지 않음)
            for t in r['trips']:
                for i, s in enumerate(r['stops'][:-1]):
                    if t[i] >= 22 * 3600 and t[i] < stop_first_nb[s]: stop_first_nb[s] = t[i]; stop_first_rt[s] = r['line']
    for gi, G in groups.items():
        ls = max([stop_last[i] for i in G['ix']] or [0])
        if ls <= 0: continue
        lbus = max([stop_last[i] for i in G['nb']] or [0])
        row = {'g': gi, 'name': G['name'], 'x': G['x'], 'y': G['y'], 'day': day, 'lastSub': ls, 'lastBus': lbus}
        fn = min([stop_first_nb[i] for i in G['nn']] or [1e9])
        if not G['nn']:
            k = G['nearN']
            row.update({'noN': True, 'nStop': S[k][0], 'nx': S[k][1], 'ny': S[k][2], 'nDist': round(G['nearNd'])})   # 400m 안에 N버스 정류소가 없음
        elif fn >= 1e9:
            continue                                        # 정류소는 있으나 첫차 예정이 없음(빈 시간을 내지 않음)
        else:
            fs = min(G['nn'], key=lambda i: stop_first_nb[i])
            row.update({'firstN': fn, 'nStop': S[fs][0], 'nRoute': stop_first_rt.get(fs), 'nx': S[fs][1], 'ny': S[fs][2],
                        'gapSub': rmin(fn - ls), 'gapAll': rmin(fn - max(ls, lbus))})
        gap.append(row)
stat = {}
for day in ('평일', '토요일', '휴일'):
    g_ = [x for x in gap if x['day'] == day and not x.get('noN')]
    stat[day] = {'n': len([x for x in gap if x['day'] == day]), 'noN': sum(1 for x in gap if x['day'] == day and x.get('noN')),
                 'sub': sum(1 for x in g_ if x['gapSub'] > 0), 'sub30': sum(1 for x in g_ if x['gapSub'] >= 30),
                 'all': sum(1 for x in g_ if x['gapAll'] > 0), 'all30': sum(1 for x in g_ if x['gapAll'] >= 30)}
    print(day, '역', stat[day]['n'], '/ N정류소 없음', stat[day]['noN'], '/ 지하철 뒤 빈 시간 >0', stat[day]['sub'], '/ 30분 이상', stat[day]['sub30'],
          '/ 일반 버스까지 뒤 >0', stat[day]['all'], '/ 30분 이상', stat[day]['all30'])
print('30분 이상인 곳(지하철 뒤, 토):', sorted([(x['name'], x['gapSub']) for x in gap if x['day'] == '토요일' and not x.get('noN') and x['gapSub'] >= 30], key=lambda z: -z[1]))

# headline.share '44~85' = 02_가공데이터/심야수요_공백/요약.csv(scripts/s1_gap_metrics.py)의 달구분 '정상', 이동시간 '120분이하',
#   시간 '01~04시', 수단 '모든 수단' 줄에서 100 − 직결(%)을 정류소 기준 3가지(500m 44.3, 동안 68.4 및 중심500m 85.2)로 본 범위
out = {'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
       'headline': {'share': '44~85', 'text': '01~04시 2km 이상 이동 중 한 번에 가는 N버스가 없는 비율(정류소 기준 3가지)',
                    'unmet': '8.6'},   # 미충족 수요: 정류소없음(%) 500m 기준(동안 27.5, 중심500m 59.1은 산정 기준에만)
       'dongs': dongs, 'pairs': pairs, 'nostop': nostop, 'dongN': dongN, 'routes': routes, 'gap': gap, 'gapStat': stat, 'firstSrc': FIRST_SRC,
       # CV 0.32 = scripts/s1_cv_measure.py의 노선 CV(정류소 CV의 중앙값)를 노선끼리 다시 중앙값으로 낸 값(11/27 금요일 밤과 11/28 토요일 밤)
       'model': {'W_WAIT': 2.0, 'CV': 0.32, 'CV_src': '버스 위치 실측 기록(금요일과 토요일 밤, 노선 중앙값)', 'CAP': 50, 'K_OVER': 60.0,
                 'B_by_nt': B_TOPIS, 'B_src': B_SRC, 'L_ok': L_OK, 'L_src': L_SRC,
                 # 모형 출처: 운행 재배분 모형(scripts/s1_optimize_runs.py)과 같은 식. 운행 횟수는 TOPIS 정류장별 운행횟수 2026-08~10 밤 유형별 하룻밤 운행의 중앙값(반쪽 밤 빼고)
                 'nights': len(FULL), 'half': [str(d) for d in HALF]}}
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('저장', OUT, round(os.path.getsize(OUT) / 1e6, 2), 'MB')
