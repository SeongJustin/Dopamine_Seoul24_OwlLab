# -*- coding: utf-8 -*-
"""사업성 숫자: ① 남은 주말 공백을 메우는 추가 운행비 ② 가격 ③ 시장 규모.
① 일반 버스까지 넣어도 토요일 막차 뒤 30분 이상 빌 수 있는 역(check_regular_bus_gap.py 요약 JSON, 정류소 API 출처)마다
   첫 N버스를 주는 노선의 첫 운행을 그만큼 당긴다고 보고(노선마다 가장 큰 값), 하룻밤 추가 운행 시간을 하한~상한으로 낸다.
   대당 1시간 비용 = 운전직 시급 12,749원(2024 표준운송원가 표16, 자율운영 2~12월) × 2.0(연장 1.5배 + 야간 가산 0.5배, 표16 방식)
                    × (1 + 4대보험 11.98%(표10: 국민연금 4.5, 건강 4.004, 고용 1.55 및 산재 1.926%) + 퇴직급여 1/12)
                    + 연료 및 타이어비(대형 2~12월 127,422 + 2,465원(대당 하루)) ÷ 하루 운행 18시간(대당 2명 × 8시간+연장 1시간, 표14 및 표16)
   1년 밤 수 = 119(2027년 토요일+관공서 공휴일, 우주항공청 2027 월력요항의 '주5일제 휴일 119일'과 같음)
   비교: 버스 1대를 1년 더 두는 비용 = 표준운송원가 896,815원(대당 하루, 자율운영 대형 2~12월) × 365일
② 가격(가정, 근거는 아래 상수 주석): 지자체 콘솔 연 구독, 사업자 노선 리포트 건당
③ 시장: 1차 고객 = 광역 지자체 8곳 + 특례시 5곳(2026.11 기준)
N버스 첫차를 로거 위치로 보정한 출처(이름이 '정류소 API'로 시작)를 쓴다: 남태령 및 복정은 공백이 없어 빠짐.
   3년 차 목표는 구독(1차 시장 안)과 사업자 리포트(1차 시장 밖)를 나눠 적는다. 휴일근로 가산(0.5배)을 더한 1시간 비용도 참고로 낸다.
첫차 출처 셋(정류소 API, 로거 11/27 및 로거 11/28, 모두 위치 보정)마다 따로 계산해 범위로 낸다
   (공백 역 0~4곳 및 지도 별표가 세 출처를 합친 값이라 비용도 같은 범위로). 하룻밤 추가 운행은 분으로 적는다(1.3시간처럼 반올림하면 식이 안 맞음).
출력: 02_가공데이터/비용_운영/주말공백_추가운행비.csv, 04_실행파일_메모/결과메모/사업성_숫자_결과.txt(덧붙임), 02_가공데이터/비용_운영/biz.json"""
import csv, datetime as dt, json, math, os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
LC = os.path.join(P, '02_가공데이터', '막차계산기')
COST = os.path.join(P, '02_가공데이터', '비용_운영')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')

# ---- 표준운송원가 값(파일에서 읽어 확인)
def cost_rows():
    f = os.path.join(COST, '서울시_2024년도_표준운송원가_운송비용정산지침_대당1일원가_정리.csv')
    out = {}
    for r in csv.DictReader(open(f, encoding='utf-8-sig')):
        if r['표번호'] == '표11' and r['적용기간'] == '2월~12월' and r['차종'] == '대형':
            out[(r['구분'], r['항목'], r['세부'])] = int(r['금액_원'])
    return out
cr = cost_rows()
FUEL, TIRE = cr[('가동비', '연료비', '')], cr[('가동비', '타이어비', '')]
TOTAL_DAY = sum(v for (g, item, sub), v in cr.items() if item == '소계')     # 가동비 소계 + 보유비 소계
t16 = open(os.path.join(COST, '서울시_2024년도_표준운송원가_운송비용정산지침_표16.csv'), encoding='utf-8-sig').read()
WAGE = int(t16.split('시 급,1시간,"')[1].split('"')[0].replace(',', ''))
INS = 0.045 + 0.04004 + 0.0155 + 0.01926
PER_H = WAGE * 2.0 * (1 + INS + 1 / 12) + (FUEL + TIRE) / 18
PER_H_HOL = WAGE * 2.5 * (1 + INS + 1 / 12) + (FUEL + TIRE) / 18     # 참고: 휴일근로 가산 0.5배를 더하면
NIGHTS = 119

# ---- ① 남은 주말 공백 → 노선별 첫 운행 당기기
def hm(s):
    if not s:
        return None
    h, m = s.split(':')[:2]
    return int(h) * 60 + int(m)
def dist_m(x1, y1, x2, y2):
    k = math.pi / 180
    a = math.sin((y2 - y1) * k / 2) ** 2 + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))
_bs = json.load(open(os.path.join(LC, '토요일공백_일반버스포함_요약.json'), encoding='utf-8'))['by_source']
SRC = next(k for k in _bs if k.startswith('정류소 API'))
stops = list(csv.DictReader(open(os.path.join(LC, 'N버스_정류소_시각표.csv'), encoding='utf-8-sig')))
link = {r['역사명']: r for r in csv.DictReader(open(os.path.join(LC, '지하철역_N버스_연계.csv'), encoding='utf-8-sig'))}


def shift_for(summ):
    need, detail = {}, []                            # 노선 → [하한, 상한](분)
    for st in summ['g30_hi_list']:
        v = summ['stations'][st]
        r = link[st]
        x, y = float(r['경도']), float(r['위도'])
        near = [s for s in stops if s['첫차예정'] and dist_m(float(s['경도']), float(s['위도']), x, y) <= 400]
        first = min(near, key=lambda s: hm(s['첫차예정']))
        rt = first['노선']
        lo, hi = need.get(rt, [0, 0])
        need[rt] = [max(lo, v['comb_lo']), max(hi, v['comb_hi'])]
        detail.append([st, v['sat_last'], first['첫차예정'], rt, first['정류소명'], v['n_gap'], v['comb_lo'], v['comb_hi']])
    m_lo, m_hi = sum(a for a, b in need.values()), sum(b for a, b in need.values())
    return {'need': need, 'detail': detail, 'm_lo': m_lo, 'm_hi': m_hi,
            'y_lo': m_lo / 60 * NIGHTS * PER_H, 'y_hi': m_hi / 60 * NIGHTS * PER_H}


PER = {k: shift_for(v) for k, v in _bs.items()}
need, detail = PER[SRC]['need'], PER[SRC]['detail']
h_lo, h_hi = PER[SRC]['m_lo'] / 60, PER[SRC]['m_hi'] / 60
y_lo, y_hi = PER[SRC]['y_lo'], PER[SRC]['y_hi']
M_LO = min(v['m_hi'] for v in PER.values())          # 출처별 하룻밤 추가 운행(상한, 분)의 범위
M_HI = max(v['m_hi'] for v in PER.values())
Y_LO = min(v['y_hi'] for v in PER.values())
Y_HI = max(v['y_hi'] for v in PER.values())
GAP_ALL = []                                          # 세 출처를 합친 역(지도 별표와 같은 범위)
for v in PER.values():
    for d in v['detail']:
        if d[0] not in GAP_ALL:
            GAP_ALL.append(d[0])
ROUTES_ALL = {}                                       # 노선 → [출처별 상한 중 최소, 최대](분), 그 노선이 필요한 출처만
for v in PER.values():
    for rt, (a, b) in v['need'].items():
        lo_, hi_ = ROUTES_ALL.get(rt, [b, b])
        ROUTES_ALL[rt] = [min(lo_, b), max(hi_, b)]
BUS_YEAR = TOTAL_DAY * 365

# ---- ② 가격 (가정)
PRICE_METRO = 30_000_000   # 광역 지자체 콘솔 연 구독(분기 조정 보고서 포함). 비교 대상 단건 용역은 순천 '2025년 시내버스 운행노선 경영진단 용역'
                           # 추정가격 54,533,636원(나라장터 R25BK01042968), 부산 '시내버스 경영 및 서비스 평가 용역' 2025년 예산 1억 원(부산시 발주계획)
PRICE_CITY = 15_000_000    # 특례시 및 그 밖의 시 연 구독
PRICE_REPORT = 3_000_000   # 새 심야 사업자 노선 분석 리포트 건당 ≈ SW기술자 일평균임금 396,307원(2025 적용, KOSA) × 약 7.5일
# ---- ③ 시장
N_METRO = 8                # 서울, 부산, 대구, 인천, 대전, 울산, 세종 및 전남광주(2026.7.1 통합특별시 출범)
N_CITY = 5                 # 수원, 용인, 고양, 창원 및 화성(2025.1.1 특례시)
SAM = N_METRO * PRICE_METRO + N_CITY * PRICE_CITY
SOM_SUB = 3 * PRICE_METRO + 2 * PRICE_CITY                     # 3년 차 구독: 서울+광역 2곳, 특례시 2곳(1차 시장 안)
SOM_REP = 20 * PRICE_REPORT                                     # 3년 차 사업자 리포트 연 20건(1차 시장 밖)
SOM = SOM_SUB + SOM_REP

with open(os.path.join(COST, '주말공백_추가운행비.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['첫차출처', '역', '토요일막차', '첫N버스(s1_lastbus_data.py 시각표)', '노선', '정류소', 'N버스만_공백(분)', '일반버스포함_하한(분)', '일반버스포함_상한(분)'])
    for k, v in PER.items():
        w.writerows([[k] + d for d in v['detail']])
KST = dt.timezone(dt.timedelta(hours=9))
eok = lambda v: f'{v / 1e8:.2f}억'
man = lambda v: f'{v / 1e4:,.0f}만'
lines = [f'=== 사업성 숫자  {dt.datetime.now(KST):%Y-%m-%d %H:%M} ===',
         f'대당 1시간 추가 운행비 {PER_H:,.0f}원 (시급 {WAGE:,}원 × 2.0 × (1+{INS:.4f}+1/12) + 연료 및 타이어 {(FUEL + TIRE):,}원÷18시간)'
         f'; 참고: 휴일근로 가산 0.5배를 더하면 {PER_H_HOL:,.0f}원(+{PER_H_HOL / PER_H - 1:.0%})',
         f'남은 주말 공백 역(일반 버스 포함 상한 30분 이상, {SRC}): ' + ', '.join(f'{d[0]}(N {d[5]}분→{d[6]}~{d[7]}분, {d[3]} {d[2]})' for d in detail),
         f'노선별 첫 운행 당기기(분, 하한~상한): ' + ', '.join(f'{k} {a}~{b}' for k, (a, b) in need.items())
         + f' → 하룻밤 {PER[SRC]["m_lo"]}~{PER[SRC]["m_hi"]}분 × {NIGHTS}밤 = 연 {man(y_lo)}~{man(y_hi)}원',
         '출처별(상한): ' + ' / '.join(f'{k.split(", ")[0]}: ' + ', '.join(f'{d[0]}' for d in v['detail']) + ' → '
                                      + ', '.join(f'{rt} {b}분' for rt, (a, b) in v['need'].items()) + f' = 하룻밤 {v["m_hi"]}분, 연 {man(v["y_hi"])}원'
                                      for k, v in PER.items()),
         f'→ 세 출처 범위: 남은 역 {", ".join(GAP_ALL)}, 하룻밤 {M_LO}~{M_HI}분, 연 {man(Y_LO)}~{man(Y_HI)}원',
         f'비교: 버스 1대를 1년 더 두는 비용 {TOTAL_DAY:,}원(대당 하루) × 365 = {eok(BUS_YEAR)}원',
         f'가격(가정): 광역 지자체 연 {man(PRICE_METRO)}원, 특례시 연 {man(PRICE_CITY)}원, 사업자 리포트 건당 {man(PRICE_REPORT)}원',
         f'시장: 1차 고객 광역 {N_METRO}곳 + 특례시 {N_CITY}곳 → 연 {eok(SAM)}원(구독), 3년 차 목표 연 {eok(SOM)}원 = 구독 {eok(SOM_SUB)}원(서울+광역 2 및 특례시 2, 1차 시장의 {SOM_SUB / SAM:.0%})'
         f' + 사업자 리포트 {eok(SOM_REP)}원(연 20건, 1차 시장 밖)']
print('\n'.join(lines))
with open(os.path.join(MEMO, '사업성_숫자_결과.txt'), 'a', encoding='utf-8') as fh:
    fh.write('\n'.join(lines) + '\n\n')
biz = {'per_hour': round(PER_H), 'nights': NIGHTS, 'gap_left': [d[0] for d in detail],
       'shift_h_lo': round(h_lo, 1), 'shift_h_hi': round(h_hi, 1), 'year_lo_man': round(y_lo / 1e4), 'year_hi_man': round(y_hi / 1e4),
       'bus_year_eok': round(BUS_YEAR / 1e8, 2), 'price_metro_man': PRICE_METRO // 10000, 'price_city_man': PRICE_CITY // 10000,
       'price_report_man': PRICE_REPORT // 10000, 'n_metro': N_METRO, 'n_city': N_CITY,
       'sam_eok': round(SAM / 1e8, 2), 'som_eok': round(SOM / 1e8, 2), 'som_sub_eok': round(SOM_SUB / 1e8, 2), 'som_rep_eok': round(SOM_REP / 1e8, 2),
       'per_hour_hol': round(PER_H_HOL), 'src': SRC, 'routes': {k: v for k, v in need.items()},
       'shift_min_lo': M_LO, 'shift_min_hi': M_HI, 'year_src_lo_man': round(Y_LO / 1e4), 'year_src_hi_man': round(Y_HI / 1e4),
       'gap_left_all': GAP_ALL, 'routes_all': ROUTES_ALL, 'sources': list(PER)}
os.makedirs(COST, exist_ok=True)
json.dump(biz, open(os.path.join(COST, 'biz.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
