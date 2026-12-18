# -*- coding: utf-8 -*-
"""올빼미랩 콘솔 '성과 지표' 및 '현장 조건' 탭 자료: data/console_metrics.json 및 data/did_demo.csv 만들기
사용: python build_console_metrics.py [<프로젝트 폴더>] [<out.json>]
성과 지표(지표마다 지금 값, 목표, 측정 방법 및 근거 파일):
- 30분 넘게 비는 역: 02_가공데이터/막차계산기/토요일공백_일반버스포함_요약.json(check_regular_bus_gap.py: TOPIS 정류장 및 노선별
  운행횟수 2026-08~09 토요일 9일, N버스 첫 통과는 위치 보정 자료 셋). 자료마다의 30분 이상 역 수 범위 가운데 가장 작은 값~가장 큰 값.
- 20분 넘게 기다리는 승객 비율(모형): 04_실행파일_메모/결과메모/2단계_최적화_운행일/eval_v6_<밤>_k0.25.csv의 base 및 add40.
- 시범 구간 01~04시 승차: 국토부 교통카드 경유 정류장 이용량(01_원천데이터/국토부_교통카드), 최근 1년. 카드 날짜는 운행일이라 밤 d = 파일 d의 01~04시
  (한글날 전날, 금, 토 밤 파일이 가장 많아 확인). 시범 노선 N13, N15, N16 및 N61, 시범 구간 = 아래 ZONE_DONG 행정동과 남태령 및 복정 정류소(모든 N노선).
- N15 혼잡: 버스 위치 기록(01_원천데이터/실시간_N버스로그/*_밤/위치_*.csv)의 congetion 3, 4 및 5 가운데 5의 비율
  (scripts/s1_crowd_measure.py와 같은 셈), 5.5시간 넘게 기록한 휴일 전날 밤.
- 배차 간격 변동계수: 02_가공데이터/1단계_배차간격_11밤/노선별_CV_요약.csv(scripts/s1_cv_measure.py)의 노선 값 중앙값.
- 참고(야간경제): 실시간 도시데이터(01_원천데이터/실시간_도시데이터)의 시범 구역 장소 00~02시대 인구(최소 및 최대의 가운데)를 밤마다 더한 값.
현장 조건(미리 계산한 값, 정밀 평가기, 출발 흔들림 k 0.5, 시간표만, 거점 기다리기는 넣지 않음):
- 수요 배율(1.0, 1.2, 1.4) × 결행률(0, 5, 10%) 격자 stress_worst_final_[cy12_ | cm202512_]<밤>.csv: 8~10월 수요, 한 해 평균 및 2025-12
  수요로 직접 돌린 것(현행, 시간표만 및 최종 1안, 6000번대 같은 밤). 운행 +20~+160시간 안은 stress_worst_cc1_<밤>.csv(8~10월 수요,
  시간표만 add*, 공동 탐색 jointgcc1_add*). 차이는 같은 파일 및 같은 밤의 현행 대비.
- 그 밖의 달: 카드 달별 수요 평가 scen_grid_cm1000_<YYYYMM>[b]_<he|wd>_nights.csv(2024-12는 다시 만든 판 b)와 8~10월 같은 셈
  scen_grid_molit4000의 차이를 8~10월 격자에 더하고, 수요 배율은 그 달 수요 총량 비(od_cm<달> ÷ od_<밤>)를 곱해 읽음.
  이 어림이 맞는지는 직접 격자가 있는 두 수요(한 해 평균 및 2025-12)로 견준 가장 큰 차이(check)로 보임: 콘솔 evalScenario와 같은 식.
- 운행비 및 요금 수입은 콘솔이 data/fare_offset.json(분담률 분석 탭과 같은 파일)을 바로 읽음.
이중차분 시연 자료(data/did_demo.csv): 2026-09-05~10-30 밤 노선별 01~04시 카드 승차, 10-03 밤부터 시범 노선 값만 ×1.10(시연용).
"""
import csv, datetime as dt, glob, json, os, re, sys, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = sys.argv[1] if len(sys.argv) > 1 else os.path.abspath(os.path.join(HERE, '..', '..', '..'))
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, '..', 'data', 'console_metrics.json')
OUT_DEMO = os.path.join(os.path.dirname(OUT), 'did_demo.csv')
sys.path.insert(0, os.path.join(PROJ, 'scripts', 'opt2'))
import did_eval                                                    # 밤 유형 규칙 및 이중차분을 콘솔과 같게

D01, D02 = os.path.join(PROJ, '01_원천데이터'), os.path.join(PROJ, '02_가공데이터')
D_OPR = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
HOL = did_eval.load_holidays(os.path.join(os.path.dirname(OUT), 'holidays.json'))

PILOT = ['N13', 'N15', 'N16', 'N61']                               # 시범 노선: 강남 및 서초 축은 N13과 N61, 남태령 및 복정은 N15와 N13, 공백 역은 N16, N61, N13
ZONE_DONG = ['압구정동', '청담동', '역삼1동', '역삼2동', '논현1동', '논현2동', '잠원동']
ZONE_STOP = r'남태령역|복정역환승'
ZONE_PLACE = ['압구정로데오거리', '청담동 명품거리', '신논현역·논현역', '역삼역', '잠원한강공원']
CARD_FROM, CARD_TO = '20251101', '20261031'                        # 최근 1년(fare_offset.py와 같게)
H14 = ('01', '02', '03', '04')                                     # 01~04시(share_bridge.py의 창과 같게)
DEMO_FROM, DEMO_TO, DEMO_START, DEMO_X = '2026-09-05', '2026-10-30', '2026-10-03', 1.10
NTK = {'wd': '평일', 'he': '휴일전날'}
NTL = {'wd': '평일 밤', 'he': '휴일 전날 밤'}                         # 화면의 '근거' 이름
GRID_NAME = {'base': '8~10월 수요', 'cy12': '한 해 평균 수요', '202512': '2025-12 수요'}
FINAL1 = {'he': 'jointgms10p15s16_optx_law', 'wd': 'jointgms10p15s16_optx_law_rb_final_wd'}   # card_eval_summary.py의 최종 1안
LEVELS = [0, 20, 40, 60, 80, 120, 160]
SCALES, CANCELS = [1.0, 1.2, 1.4], [0.0, 0.05, 0.1]
MET = ['mean_wait', 'p_wait_gt20', 'stranded', 'xfer_mean_wait', 'passed_by_full', 'runs', 'bus_hours']
MET_MONTH = ['mean_wait', 'p_wait_gt20', 'stranded', 'xfer_mean_wait', 'passed_by_full']
r4 = lambda v: None if v is None or not np.isfinite(v) else round(float(v), 4)
t0 = time.time()


def need(p):
    if not os.path.exists(p):
        sys.exit(f'[ERROR] 없음: {p}')
    return p


# ================= 성과 지표 =================
ind = []

# 1) 30분 넘게 비는 역(토요일 밤, 일반 버스까지 넣음)
p = need(os.path.join(D02, '막차계산기', '토요일공백_일반버스포함_요약.json'))
g = json.load(open(p, encoding='utf-8'))['by_source']
lo = min(v['g30_lo'] for v in g.values()); hi = max(v['g30_hi'] for v in g.values())
lo2 = min(v['th2_g30_lo'] for v in g.values()); hi2 = max(v['th2_g30_hi'] for v in g.values())
nonly = sorted({v['n_only_30'] for v in g.values()})
names = list(dict.fromkeys(n for v in g.values() for n in v['g30_hi_list']))
ind.append({'id': 'gap30', 'name': '심야버스를 30분 넘게 기다려야 하는 역', 'unit': '곳', 'now': f'{lo}~{hi}', 'now_sub': f'노선 2개 이상 기준 {lo2}~{hi2}곳',
            'target': '0곳', 'status': 'out' if hi > 0 else 'in',
            'how': '열차 시각표, TOPIS 운행 횟수, 실측 위치로 보정한 N버스 첫 통과: 토요일 밤, 지하철 막차와 일반 버스 뒤',
            'detail': f"범위 위쪽 역: {', '.join(names)}. 일반 버스를 빼고 N버스만 보면 {nonly[0]}~{nonly[-1]}곳. 11밤 위치 기록으로 다시 봐도 이 역들의 첫 통과는 표보다 늦어 공백이 그대로.",
            'data': 'TOPIS 정류장 및 노선별 운행횟수(OA-21220) 2026-08~09 토요일 9일, 버스 위치 기록', 'src': ['토요일 밤 역별 공백 집계(일반 버스 포함)', 'N버스 첫 통과 실측(위치 기록 11밤)']})

# 2) 20분 넘게 기다리는 승객 비율(모형, k 0.25)
v20 = {}
for nt in ('평일', '휴일전날'):
    p = need(os.path.join(D_OPR, f'eval_v6_{nt}_k0.25.csv'))
    e = pd.read_csv(p, encoding='utf-8-sig', index_col=0)
    v20[nt] = {'base': float(e.loc['p_wait_gt20', 'base']), 'add40': float(e.loc['p_wait_gt20', 'add40'])}
pc = lambda x: f'{x * 100:.0f}'
ind.append({'id': 'wait20', 'name': 'N버스 전체에서 20분 넘게 기다리는 승객 비율(모형)', 'unit': '%',
            'now': f"{pc(min(v['base'] for v in v20.values()))}~{pc(max(v['base'] for v in v20.values()))}",
            'now_sub': f"평일 {v20['평일']['base'] * 100:.1f}%, 휴일 전날 {v20['휴일전날']['base'] * 100:.1f}%",
            'target': f"{pc(min(v['add40'] for v in v20.values()))}~{pc(max(v['add40'] for v in v20.values()))}%(운행 +40시간)", 'status': 'model',
            'how': '실측 위치와 TOPIS 승차를 시뮬레이터에 넣어 다시 셈(정밀 평가기, 출발 흔들림 k 0.25)',
            'detail': f"운행 +40시간 안: 평일 {v20['평일']['add40'] * 100:.1f}%, 휴일 전날 {v20['휴일전날']['add40'] * 100:.1f}%. 운행을 늘려야 닿는 목표라 '현장 조건' 탭에서 운행 추가를 바꿔 볼 수 있음.",
            'data': '시뮬레이터(2026-08~10 운행일 수요)', 'src': ['정밀 평가기 결과(평일 밤, 휴일 전날 밤, 출발 흔들림 k 0.25)']})


# 3) 시범 구간 01~04시 승차(국토부 교통카드): 노선별 밤 합과 시범 구간 정류소 합
def card_nights():
    rows = []
    fs = sorted(glob.glob(os.path.join(D01, '국토부_교통카드', '국토부_경유정류장이용량_N노선_*.csv')))
    for f in fs:
        d8 = os.path.basename(f)[-12:-4]
        if not (CARD_FROM <= d8 <= CARD_TO):
            continue
        x = pd.read_csv(f, dtype={'tzon': str}, usecols=['emd_nm', 'rte_nm', 'sttn_nm', 'tzon', 'ride_nope'], encoding='utf-8-sig')
        x = x[x['tzon'].str.zfill(2).isin(H14)]
        x = x.assign(route=x['rte_nm'].str.extract(r'^(N\d+)')[0])
        z = x['emd_nm'].isin(ZONE_DONG) | x['sttn_nm'].fillna('').str.contains(ZONE_STOP)
        night = f'{d8[:4]}-{d8[4:6]}-{d8[6:]}'                     # 카드 날짜 = 운행일(그날 23시 ~ 다음 날 05시)
        a, b = x.groupby('route')['ride_nope'].sum(), x[z].groupby('route')['ride_nope'].sum()
        rows += [(night, r, int(v), int(b.get(r, 0))) for r, v in a.items()]
    d = pd.DataFrame(rows, columns=['night', 'route', 'ride', 'zone'])
    d['nt'] = [did_eval.night_type(n, HOL) for n in d['night']]
    return d


cn = card_nights()
nn = cn['night'].nunique()
print(f'카드 밤 {nn}, 노선 {cn["route"].nunique()}, {cn["night"].min()}~{cn["night"].max()}, {time.time() - t0:.0f}초')
per = cn[cn['route'].isin(PILOT)].groupby(['night', 'nt'])[['ride']].sum().reset_index()
zon = cn.groupby(['night', 'nt'])[['zone']].sum().reset_index()
ride = {nt: float(per.loc[per['nt'] == nt, 'ride'].mean()) for nt in NTK}
zone = {nt: float(zon.loc[zon['nt'] == nt, 'zone'].mean()) for nt in NTK}
nights_by = {nt: int((per['nt'] == nt).sum()) for nt in NTK}
zr = cn.groupby('route')['zone'].sum() / nn                        # 시범 구간 하룻밤 승차(노선별)
SPILL = sorted(r for r, v in zr.items() if r not in PILOT and v >= 1)   # 시범 구간을 지나는 대조 노선(효과가 번질 수 있음)
ind.append({'id': 'ride', 'name': '시범 구간 01~04시 N버스 승차', 'unit': '명/밤',
            'now': f"{zone['wd']:,.0f}, {zone['he']:,.0f}", 'now_sub': '시범 구간 정류소 승차, 평일, 휴일 전날 밤 평균',
            'target': '+10%(시행 전후 이중차분)', 'status': 'did',
            'how': 'TOPIS 시간대별 승차(OA-21219)를 시행 전후로 견줌: 대조 노선과의 이중차분(아래)',
            'detail': f"시범 노선 {', '.join(PILOT)} 전체 01~04시 승차는 평일 {ride['wd']:,.0f}, 휴일 전날 {ride['he']:,.0f}명/밤. "
                      f"시범 구간 = {', '.join(ZONE_DONG)}과 남태령, 복정 정류소(모든 N노선). 최근 1년 밤 평일 {nights_by['wd']}, 휴일 전날 {nights_by['he']}개.",
            'data': f'국토교통부 노선별 경유 정류장별 이용량(교통카드) {CARD_FROM[:4]}-{CARD_FROM[4:6]}~{CARD_TO[:4]}-{CARD_TO[4:6]}',
            'src': []})

# 4) N15 혼잡(버스 위치 기록): s1_crowd_measure.py와 같은 셈을 모든 밤 및 노선에
crow = []
for f in sorted(glob.glob(os.path.join(D01, '실시간_N버스로그', '*_밤', '위치_*.csv'))):
    d = pd.read_csv(f, usecols=['poll_time', 'route', 'vehId', 'congetion'], encoding='utf-8-sig')
    n8 = os.path.basename(os.path.dirname(f))[:8]
    night = f'{n8[:4]}-{n8[4:6]}-{n8[6:]}'
    t = pd.to_datetime(d['poll_time'])
    hrs = (t.max() - t.min()).total_seconds() / 3600
    v = d[d['congetion'].isin([3, 4, 5])]
    for r, x in v.groupby('route'):
        crow.append({'night': night, 'nt': did_eval.night_type(night, HOL), 'hours': round(hrs, 1), 'route': r,
                     'pct': round(100 * float((x['congetion'] == 5).mean()), 1), 'rows': int(len(x))})
crow = pd.DataFrame(crow)
n15 = crow[(crow['route'] == 'N15') & (crow['hours'] >= 5.5)]
he15 = n15[n15['nt'] == 'he'].sort_values('night')
wd15 = n15[n15['nt'] == 'wd']
ind.append({'id': 'crowd', 'name': "N15에서 '혼잡'으로 표시된 비율", 'unit': '%',
            'now': f"{he15['pct'].min():.0f}~{he15['pct'].max():.0f}", 'now_sub': f"휴일 전날 밤 {len(he15)}개: " + ', '.join(f"{p:.1f}" for p in he15['pct']),
            'target': '10% 이하', 'status': 'out' if he15['pct'].max() > 10 else 'in',
            'how': "버스 위치 기록(AVL)의 혼잡도 표시: 여유, 보통, 혼잡 가운데 '혼잡'의 몫",
            'detail': f"평일 밤 {len(wd15)}개는 {wd15['pct'].min():.1f}~{wd15['pct'].max():.1f}%. 기록 밤 {crow['night'].min()}~{crow['night'].max()} 가운데 5.5시간 넘게 기록한 밤만.",
            'data': f"버스 위치 기록(서울시 버스위치정보, 밤 {crow['night'].nunique()}개)", 'src': ['N15 혼잡 비율 집계(위치 기록 11밤)'],
            'nights': [{'night': r.night, 'nt': r.nt, 'pct': r.pct} for r in n15.sort_values('night').itertuples()]})

# 5) 배차 간격 변동계수(노선별 중앙값의 중앙값)
p = need(os.path.join(D02, '1단계_배차간격_11밤', '노선별_CV_요약.csv'))
cv = pd.read_csv(p, encoding='utf-8-sig')
cvm = float(np.median(cv['CV_정류소중앙값']))
over = cv[cv['CV_정류소중앙값'] > 0.30].sort_values('CV_정류소중앙값', ascending=False)
ind.append({'id': 'cv', 'name': '배차 간격의 변동계수', 'unit': '', 'now': f'{cvm:.3f}', 'now_sub': f"14개 노선 중앙값, 노선별 {cv['CV_정류소중앙값'].min():.2f}~{cv['CV_정류소중앙값'].max():.2f}",
            'target': '0.30 이하 유지', 'status': 'in' if cvm <= 0.30 else 'out',   # 반올림하지 않고 비교(0.304가 반올림돼 '달성'으로 보이지 않게)
            'how': '버스 위치 기록(AVL)으로 정류소마다 지난 시각의 간격 → 표준편차 ÷ 평균, 노선마다 정류소 중앙값',
            'detail': f"0.30 넘는 노선 {len(over)}개: " + ', '.join(f"{r.노선} {r.CV_정류소중앙값:.2f}" for r in over.itertuples()) + f". 기록 밤 {int(cv['밤수'].max())}개(5.5시간 넘게 기록하고 평균 간격이 계획의 0.75~1.3배인 밤).",
            'data': '버스 위치 기록 2026-11-26~12-06 밤', 'src': ['노선별 배차 간격 변동계수 집계(위치 기록 11밤)'],
            'routes': [{'route': r.노선, 'cv': round(float(r.CV_정류소중앙값), 3)} for r in cv.itertuples()]})

# 6) 막차계산기 이용자
ind.append({'id': 'users', 'name': '막차계산기 이용자', 'unit': '명', 'now': '배포 전', 'now_sub': '시범 때 앱 마켓 통계로 셈',
            'target': '3,000명', 'status': 'later', 'how': '앱 설치 수(앱 마켓 통계)', 'detail': '대학, 직장 커뮤니티에서 모집. 이들의 검색이 시범 구간 수요 자료가 됨.',
            'data': '앱 마켓 통계', 'src': []})

# 참고) 야간경제: 시범 구역 장소 00~02시대 실시간 인구
pop = []
for f in sorted(glob.glob(os.path.join(D01, '실시간_도시데이터', '*_밤', '인구_*.csv'))):
    n8 = os.path.basename(os.path.dirname(f))[:8]
    night = f'{n8[:4]}-{n8[4:6]}-{n8[6:]}'
    d = pd.read_csv(f, usecols=['AREA_NM', 'AREA_PPLTN_MIN', 'AREA_PPLTN_MAX', 'PPLTN_TIME'], encoding='utf-8-sig')
    d = d[d['AREA_NM'].isin(ZONE_PLACE)].dropna(subset=['PPLTN_TIME']).drop_duplicates(['AREA_NM', 'PPLTN_TIME'])
    tt_ = pd.to_datetime(d['PPLTN_TIME'], errors='coerce')
    nx = (dt.date.fromisoformat(night) + dt.timedelta(days=1))
    d = d[(tt_.dt.date == nx) & tt_.dt.hour.isin([0, 1, 2])]
    if d.empty:
        continue
    mid = (d['AREA_PPLTN_MIN'] + d['AREA_PPLTN_MAX']) / 2
    by = mid.groupby(d['AREA_NM']).mean()
    if len(by) == len(ZONE_PLACE):
        pop.append({'night': night, 'nt': did_eval.night_type(night, HOL), 'sum': float(by.sum())})
pop = pd.DataFrame(pop)
if len(pop):
    pv = {nt: pop.loc[pop['nt'] == nt, 'sum'] for nt in NTK}
    ind.append({'id': 'night_pop', 'ref': True, 'name': '시범 구역 장소 00~03시 실시간 인구(참고)', 'unit': '명',
                'now': f"{pv['wd'].mean():,.0f}, {pv['he'].mean():,.0f}", 'now_sub': '평일, 휴일 전날 밤 평균, 다섯 곳 합',
                'target': '시행 전후 비교(참고 지표)', 'status': 'later',
                'how': '실시간 도시데이터 장소별 인구(최소, 최대의 가운데)를 00~03시(0, 1, 2시 기록)에 평균해 다섯 곳을 더함, 상권 밤 추정매출도 같은 방식으로 견줌',
                'detail': f"{', '.join(ZONE_PLACE)}. 기록 밤 {len(pop)}개(평일 {len(pv['wd'])}, 휴일 전날 {len(pv['he'])}).",
                'data': f"서울시 실시간 도시데이터 인구 {pop['night'].min()}~{pop['night'].max()} 밤, 출처: 서울특별시·KT, 서울시 통신데이터", 'src': []})
print('성과 지표', len(ind), f'{time.time() - t0:.0f}초')


# ================= 현장 조건 =================
def grid(df, scen, col):
    """scale × cancel 3×3(행 = 수요 배율, 열 = 결행률)"""
    out = []
    for s in SCALES:
        row = []
        for c in CANCELS:
            q = df[(np.isclose(df['scale'], s)) & (np.isclose(df['cancel'], c)) & (df['scen'] == scen)]
            if len(q) != 1:
                sys.exit(f'[ERROR] 격자 칸 없음: {scen} ×{s} 결행 {c} ({len(q)}줄)')
            row.append(r4(q[col].iloc[0]))
        out.append(row)
    return out


def month_means(path, names):
    d = pd.read_csv(path, encoding='utf-8-sig')
    d = d[(np.isclose(d['k'], 0.5)) & (np.isclose(d['ds'], 1.0))]
    out = {}
    for key, nm in names.items():
        x = d[d['name'] == nm]
        if x.empty:
            sys.exit(f'[ERROR] {os.path.basename(path)}에 {nm} 없음')
        out[key] = {m: r4(x[m].mean()) for m in MET_MONTH}
    out['n'] = int(d['seed'].nunique())
    return out


def stress_nights(csv_path):
    """스트레스 시험 기록(.txt) 첫 줄의 밤 수"""
    t = csv_path[:-4] + '.txt'
    m = re.search(r'(\d+)밤\(6000번대\) · k ([\d.]+)', open(t, encoding='utf-8').readline()) if os.path.exists(t) else None
    if not m or abs(float(m.group(2)) - 0.5) > 1e-9:
        sys.exit(f'[ERROR] {t}: 밤 수와 k를 못 읽음')
    return int(m.group(1))


def od_total(path):
    z = np.load(need(path))
    return float(sum(z[k].sum() for k in z.files if k.endswith('__OD')))


def lin(xs, ys, x):
    """꺾은선 보간(끝 구간은 늘여 씀): 콘솔 js의 lin과 같음"""
    i = 0 if x <= xs[1] else len(xs) - 2
    for k in range(len(xs) - 1):
        if xs[k] <= x <= xs[k + 1]:
            i = k
            break
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


def at(G, s, c):
    return lin(CANCELS, [lin(SCALES, [G[i][j] for i in range(3)], s) for j in range(3)], c)


D_SCEN = os.path.join(D02, '2단계_최적화_운행일')
DIRECT = {'base': '', 'cy12': 'cy12_', '202512': 'cm202512_'}      # 수요 × 결행 격자를 그 수요로 직접 돌린 것
COND = {'k': 0.5, 'S': SCALES, 'C': CANCELS, 'A': LEVELS, 'M': MET, 'direct': list(DIRECT), 'nt': {}, 'check': {}}
for nt, ntk in NTK.items():
    e = {'grid': {}, 'month': {}}
    for key, pre in DIRECT.items():
        p = need(os.path.join(D_OPR, f'stress_worst_final_{pre}{ntk}.csv'))
        X = pd.read_csv(p, encoding='utf-8-sig')
        e['grid'][key] = {'base': {m: grid(X, 'base', m) for m in MET}, 'final': {m: grid(X, FINAL1[nt], 'd_' + m) for m in MET},
                          'tt': {m: grid(X, 'tt', 'd_' + m) for m in MET}, 'n': stress_nights(p), 'src': f'수요 × 결행 격자({GRID_NAME[key]}, {NTL[nt]})'}
    # 운행 늘린 안(8~10월 수요): 시간표만 add* 및 공동 탐색 jointgcc1_add*, 같은 파일 현행 대비
    p = need(os.path.join(D_OPR, f'stress_worst_cc1_{ntk}.csv'))
    X = pd.read_csv(p, encoding='utf-8-sig')
    e['add'] = {'final': [{m: grid(X, f'jointgcc1_add{a}', 'd_' + m) for m in MET} for a in LEVELS[1:]],
                'tt': [{m: grid(X, f'add{a}', 'd_' + m) for m in MET} for a in LEVELS[1:]], 'n': stress_nights(p), 'src': f'운행 추가 안 평가(8~10월 수요, {NTL[nt]})'}
    # 달 수요: 현행, 최종 1안 및 시간표만(같은 밤 1,000벌, k 0.5). 8~10월(molit)도 같은 셈으로 재어 차이만 씀
    base_od = od_total(os.path.join(D_SCEN, f'od_{ntk}.npz'))
    names = {'base': 'base', 'final': 'pl_' + FINAL1[nt], 'tt': 'tt'}
    pm = need(os.path.join(D_OPR, f'scen_grid_molit4000_{nt}_nights.csv'))
    e['month']['molit'] = dict(month_means(pm, names), r=1.0, src=f'달별 수요 평가(8~10월 기준, {NTL[nt]})')
    for f in sorted(glob.glob(os.path.join(D_OPR, f'scen_grid_cm1000_*_{nt}_nights.csv'))):
        ym = re.search(r'cm1000_(\d{6}b?)_', f).group(1)
        if ym.endswith('b') or not os.path.exists(f.replace(f'_{ym}_', f'_{ym}b_')):
            r = od_total(os.path.join(D_SCEN, f'od_cm{ym[:6]}_{ntk}.npz')) / base_od
            e['month'][ym[:6]] = dict(month_means(f, names), r=r4(r), src=f'달별 수요 평가({ym[:4]}-{ym[4:6]}, {NTL[nt]})')
    py = need(os.path.join(D_OPR, f'scen_grid_cy12_4000_{nt}_nights.csv'))
    e['month']['cy12'] = dict(month_means(py, names), r=r4(od_total(os.path.join(D_SCEN, f'od_cy12_{ntk}.npz')) / base_od), src=f'달별 수요 평가(한 해 평균, {NTL[nt]})')
    # 직접 격자가 없는 달의 어림(콘솔 evalScenario와 같은 식)이 맞는지: 직접 격자가 있는 두 수요로 견줌
    chk = {}
    for key in ('cy12', '202512'):
        mo, ref, Gb, Gx = e['month'][key], e['month']['molit'], e['grid']['base'], e['grid'][key]
        r = mo['r']
        err = {}
        for m in ('mean_wait', 'p_wait_gt20', 'stranded'):
            worst = 0.0
            for i, s in enumerate(SCALES):
                for j, c in enumerate(CANCELS):
                    b = at(Gb['base'][m], s * r, c) - at(Gb['base'][m], r, 0) + Gb['base'][m][0][0] + (mo['base'][m] - ref['base'][m])
                    d = at(Gb['final'][m], s * r, c) - at(Gb['final'][m], r, 0) + Gb['final'][m][0][0] \
                        + ((mo['final'][m] - mo['base'][m]) - (ref['final'][m] - ref['base'][m]))
                    xb, xf = Gx['base'][m][i][j], Gx['base'][m][i][j] + Gx['final'][m][i][j]
                    worst = max(worst, abs(b - xb), abs(b + d - xf))
            err[m] = r4(worst)
        chk[key] = err
    COND['check'][nt] = chk
    COND['nt'][nt] = e
    print(nt, '달', len(e['month']), '어림 확인', chk)

ym = sorted(k for k in COND['nt']['wd']['month'] if k.isdigit())
COND['months'] = [['base', '8~10월(최적화 수요)'], ['cy12', '한 해 평균(2025-11~2026-10)']] + [[k, f'{k[:4]}-{k[4:]}'] for k in ym]

# ================= 이중차분 시연 자료 =================
dm = cn[(cn['night'] >= DEMO_FROM) & (cn['night'] <= DEMO_TO)].sort_values(['night', 'route'])
with open(OUT_DEMO, 'w', encoding='utf-8-sig', newline='') as fo:
    w = csv.writer(fo, lineterminator='\n')
    w.writerow(['밤', '노선', '구분', '지표', '값'])
    for r in dm.itertuples():
        pilot = r.route in PILOT
        v = round(r.ride * DEMO_X) if pilot and r.night >= DEMO_START else r.ride
        w.writerow([r.night, r.route, '시범' if pilot else '대조', '01~04시 승차', v])
rows, _ = did_eval.parse_rows(did_eval.read_text(OUT_DEMO))
chk_demo = did_eval.did(rows, start=DEMO_START, scale='log', hol=HOL)
print('시연 자료', len(dm), '줄, 로그 이중차분', {k: round(v.get('pct', float('nan')), 2) for k, v in chk_demo['by'].items()})
DEMO = {'file': 'data/did_demo.csv', 'start': DEMO_START, 'from': DEMO_FROM, 'to': DEMO_TO, 'x': DEMO_X, 'pilot': PILOT,
        'control': sorted(set(dm['route']) - set(PILOT)), 'scale': 'log', 'metric': '01~04시 승차',
        'note': f"{DEMO_FROM}~{DEMO_TO} 밤 실제 교통카드 01~04시 승차(노선별)에 {DEMO_START} 밤부터 시범 노선 값만 ×{DEMO_X:.2f}을 임의로 곱한 시연용 자료: 실제 시범 결과가 아님",
        'data': '국토교통부 노선별 경유 정류장별 이용량(공공데이터포털 15142057)'}

out = {'made': time.strftime('%Y-%m-%d %H:%M'), 'pilot': {'routes': PILOT, 'spill': SPILL, 'dongs': ZONE_DONG, 'stops': ['남태령역', '복정역'],
                                                       'stations': ['남태령역', '복정역', '충무로역', '봉은사역', '마포역', '동대입구역']},
       'indicators': ind, 'cond': COND, 'did_demo': DEMO}
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('저장', OUT, f'{os.path.getsize(OUT) / 1024:.0f}KB', OUT_DEMO, f'{os.path.getsize(OUT_DEMO) / 1024:.0f}KB', f'{time.time() - t0:.0f}초')
