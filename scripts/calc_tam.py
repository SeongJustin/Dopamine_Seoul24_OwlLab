# -*- coding: utf-8 -*-
"""TAM(국내 전체 시장) 계산

계산 기준(출처는 아래 '고객 수와 출처'):
 - B2B에서 빼는 기준을 '준공영제 지역 업체(노선을 지자체가 정하고 그 지자체가 이미 구독 고객)'로 한 줄로 정하고,
   광역 9곳 지역 조합 회원 202곳에 더해 시 단위 준공영제 창원(2021.9 협약 9개사) 및 청주(2021.1 협약 6개사) 15곳을 뺌.
   경기 업체(경기조합 회원 108곳, 2026.4)는 남김: 2027 공공관리제 전면 시행 뒤에도 노선입찰형 노선 분석 수요가 있음.
   대신 '경기 업체를 모두 빼도'의 값을 함께 냄(108곳은 시외 및 농어촌만 있는 업체도 든 수라 빼는 쪽으로 넉넉함).
 - 일반 시 70곳을 리포트 단가로 본 민감도를 tam.json에 넣어 각주에 씀.
 - 광역 9곳 지역 업체 202곳, 농어촌버스 업체 88곳, 광역시 소속 군 6곳은 뺌. 단가, SAM 및 SOM은 biz.json에서 읽음.
TAM은 주간 노선 분석까지 넓힌 국내 시장입니다(심야만이 아님). 가격은 가정(근거: calc_biz_numbers.py 상수 주석).

고객 수와 출처
 - 시 75 및 군 82: e-나라지표 '자치단체 행정구역 및 인구현황'(행정안전부), 2025.12.31 기준(2026-10-06 갱신).
   2026.7.1 전남광주 통합(전남 시, 군은 그대로) 및 인천 구 개편(자치구만 바뀜) 뒤에도 같은 수.
 - 광역 8(서울, 부산, 대구, 인천, 대전, 울산, 세종 및 전남광주) + 제주특별자치도 1(행정시만 있어 도가 노선을 정함).
 - 광역시 소속 군 6: 부산 기장, 대구 달성 및 군위, 인천 강화 및 옹진, 울산 울주(버스는 대부분 광역시 시내버스).
 - 시내버스 업체 397 및 농어촌버스 업체 88: 전국버스운송사업조합연합회 통계 '종업원 취업현황'(2026년 8월 말 기준).
 - 준공영제 지역 업체: 같은 연합회 '조합별 업체 현황'(2026.4 기준) 명부의 계는 서울 61, 부산 33, 대구 27, 인천 41,
   광주 10, 대전 14, 울산 7, 제주 9 = 202(모두 시내버스) + 창원 9(뉴시스 2021.7.26) 및 청주 6(2020.7.21 보도, 2021.1 시행)
   = 협약 당시 업체 수(2026년 수는 확인 못 함). 397과 날짜가 달라 '준공영제 지역 밖 시내버스 업체 180곳'은 근삿값이고,
   공영, 같은 주소 계열사 및 5대 이하 업체가 섞여 있어 '살 수 있는 업체 수의 상한'입니다.
   전남 시군과 세종 지역 업체(각 조합 명부에 없음)는 빼지 않음.
 - 경기조합 회원 108: 같은 연합회 '조합별 업체 현황'(2026.4 기준) 경기 명부의 계. 경기 공공관리제(2027 전면 시행)는 MTN 2023.7.20 및 서울신문 2026.7.21 보도.
가정
 - 광역 9곳 = 연 구독 3,000만 원, 시 75곳(특례시 5곳 포함) = 연 구독 1,500만 원(calc_biz_numbers.py PRICE_CITY '특례시 및 그 밖의 시').
 - 군 76곳 및 준공영제 지역 밖 시내버스 업체 180곳 = 노선 분석 리포트 연 1건(300만 원).
 - 넣지 않음: 준공영제 지역 업체(지자체 구독과 겹침), 농어촌버스 업체(군 리포트와 같은 노선망), 도 단위 광역버스 계획,
   마을 및 전세버스, 심야 DRT, 셔틀 및 자율주행 운영사(TAM 밖 확장 고객), 택시 및 따릉이 연계 제휴, 해외.
출력: 04_실행파일_메모/결과메모/사업성_숫자_결과.txt(덧붙임), 02_가공데이터/비용_운영/tam.json
"""
import datetime as dt, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
COST = os.path.join(P, '02_가공데이터', '비용_운영')
B = json.load(open(os.path.join(COST, 'biz.json'), encoding='utf-8'))

# 단가, SAM 및 SOM(biz.json)
PRICE_METRO = B['price_metro_man'] * 10_000
PRICE_CITY = B['price_city_man'] * 10_000
PRICE_REPORT = B['price_report_man'] * 10_000
N_METRO_SAM, N_CITY_SAM = B['n_metro'], B['n_city']
SAM = round(B['sam_eok'] * 1e8)
SOM_SUB, SOM_REP = round(B['som_sub_eok'] * 1e8), round(B['som_rep_eok'] * 1e8)
SOM = SOM_SUB + SOM_REP
SOM_SUB_METRO, SOM_SUB_CITY, SOM_REP_N = 3, 2, 20          # calc_biz_numbers.py SOM_SUB 및 SOM_REP의 구성
assert SAM == N_METRO_SAM * PRICE_METRO + N_CITY_SAM * PRICE_CITY, 'biz.json SAM과 단가, 고객 수가 맞지 않음'
assert SOM_SUB == SOM_SUB_METRO * PRICE_METRO + SOM_SUB_CITY * PRICE_CITY and SOM_REP == SOM_REP_N * PRICE_REPORT, 'SOM 구성이 다름'

# 고객 수
N_METRO, N_JEJU = 8, 1
N_SI, N_SI_SPECIAL = 75, 5                                   # 시(특례시 포함), 특례시
N_GUN, N_GUN_IN_METRO = 82, 6
N_OP_CITY, N_OP_RURAL = 397, 88
N_OP_METRO_REGION = 61 + 33 + 27 + 41 + 10 + 14 + 7 + 9     # 202, 2026.4 조합 명부(광역 9곳 지역)
N_OP_SEMI_CITY = 9 + 6                                       # 15, 창원 및 청주 준공영제 협약 업체(시 단위 준공영제)
N_OP_GG = 108                                                # 경기조합 회원(2026.4): 남김, '모두 빼도' 값에만 씀
N_OP_TAM = N_OP_CITY - N_OP_METRO_REGION - N_OP_SEMI_CITY   # 180, 준공영제 지역 밖 시내버스 업체(근삿값 및 상한)
N_GUN_TAM = N_GUN - N_GUN_IN_METRO                          # 76
assert N_OP_GG < N_OP_TAM

seg = [
    ('B2G 광역 구독', N_METRO + N_JEJU, PRICE_METRO),
    ('B2G 시 구독', N_SI, PRICE_CITY),
    ('B2G 군 리포트', N_GUN_TAM, PRICE_REPORT),
    ('B2B 준공영제 지역 밖 시내버스 업체 리포트', N_OP_TAM, PRICE_REPORT),
]
TAM = sum(n * p for _, n, p in seg)
B2G = sum(n * p for name, n, p in seg if name.startswith('B2G'))
B2B = TAM - B2G

# 포함 관계(고객 종류별)
#  SAM: 광역 8 ⊂ 광역 9(같은 단가), 특례시 5 ⊂ 시 75(같은 단가)
#  SOM 구독: 광역 3 ⊂ SAM 광역 8, 특례시 2 ⊂ SAM 특례시 5
#  SOM 리포트 20건: 리포트를 사는 고객(군 76 + 업체 180) × 연 1건 안이며, SAM(구독) 밖, TAM 안
assert N_METRO_SAM <= N_METRO + N_JEJU and N_CITY_SAM <= N_SI
assert SOM_SUB_METRO <= N_METRO_SAM and SOM_SUB_CITY <= N_CITY_SAM
assert SOM_REP_N <= N_GUN_TAM + N_OP_TAM
SUB_POOL = (N_METRO + N_JEJU) * PRICE_METRO + N_SI * PRICE_CITY      # TAM의 구독 몫
REPORT_POOL = (N_GUN_TAM + N_OP_TAM) * PRICE_REPORT                  # TAM의 리포트 몫
assert SUB_POOL + REPORT_POOL == TAM
assert SOM_SUB <= SAM <= SUB_POOL and SOM_REP <= REPORT_POOL

# 민감도
N_SI_GENERAL = N_SI - N_SI_SPECIAL                                    # 일반 시 70
TAM_CITY_REPORT = TAM - N_SI_GENERAL * (PRICE_CITY - PRICE_REPORT)   # 일반 시 70곳을 리포트 단가로
TAM_NO_GG = TAM - N_OP_GG * PRICE_REPORT                              # 경기 업체를 모두 뺌(넉넉히 108곳)
TAM_WITH_SEMI = TAM + N_OP_SEMI_CITY * PRICE_REPORT                   # 창원 및 청주 넣은 기준(광역 9곳 지역 업체만 뺌)

eok = lambda v: f'{v / 1e8:.2f}억'
KST = dt.timezone(dt.timedelta(hours=9))
lines = [f'=== TAM(국내 전체 시장)  {dt.datetime.now(KST):%Y-%m-%d %H:%M} ===']
for name, n, p in seg:
    lines.append(f'{name}: {n}곳 × {p / 1e4:,.0f}만 원 = {eok(n * p)} 원')
lines += [
    f'TAM = {eok(TAM)} 원/년 (B2G {eok(B2G)} + B2B {eok(B2B)}), SAM {eok(SAM)} = TAM의 {SAM / TAM:.1%}, SOM {eok(SOM)} = TAM의 {SOM / TAM:.1%}',
    f'SOM 구성: 구독 {eok(SOM_SUB)}(SAM의 {SOM_SUB / SAM:.1%}) + 리포트 {eok(SOM_REP)}(SAM 밖, 리포트 고객 {N_GUN_TAM + N_OP_TAM}곳 중 {SOM_REP_N}건)',
    f'민감도: 일반 시 {N_SI_GENERAL}곳을 리포트 단가로 {eok(TAM_CITY_REPORT)}({TAM_CITY_REPORT / TAM - 1:+.1%}), 경기 업체 {N_OP_GG}곳 모두 빼면 {eok(TAM_NO_GG)}'
    f', 농어촌 업체 {N_OP_RURAL}곳 더하면 {eok(TAM + N_OP_RURAL * PRICE_REPORT)}, 창원 및 청주 {N_OP_SEMI_CITY}곳 넣으면(광역 9곳 지역 업체만 뺀 기준) {eok(TAM_WITH_SEMI)}']
print('\n'.join(lines))
with open(os.path.join(MEMO, '사업성_숫자_결과.txt'), 'a', encoding='utf-8') as fh:
    fh.write('\n'.join(lines) + '\n\n')
out = {'tam_eok': round(TAM / 1e8, 2), 'tam_b2g_eok': round(B2G / 1e8, 2), 'tam_b2b_eok': round(B2B / 1e8, 2),
       'n_metro_tam': N_METRO + N_JEJU, 'n_si': N_SI, 'n_si_general': N_SI_GENERAL, 'n_gun': N_GUN, 'n_gun_in_metro': N_GUN_IN_METRO,
       'n_gun_tam': N_GUN_TAM, 'n_op_rural': N_OP_RURAL, 'n_op_tam': N_OP_TAM, 'n_op_city': N_OP_CITY,
       'n_op_metro_region': N_OP_METRO_REGION, 'n_op_semi_city': N_OP_SEMI_CITY, 'n_op_gg': N_OP_GG,
       'n_gov_tam': N_METRO + N_JEJU + N_SI + N_GUN_TAM,
       'tam_city_report_eok': round(TAM_CITY_REPORT / 1e8, 2), 'tam_no_gg_eok': round(TAM_NO_GG / 1e8, 2),
       'sam_share': round(SAM / TAM, 3), 'som_share': round(SOM / TAM, 3), 'som_sub_of_sam': round(SOM_SUB / SAM, 3),
       'src_admin': 'e-나라지표 자치단체 행정구역 및 인구현황(행정안전부, 2025.12.31 기준)',
       'src_op': '전국버스운송사업조합연합회 통계(업종별 2026.8 말, 조합별 명부 2026.4), 창원 및 청주 준공영제 협약 보도(2020, 2021)'}
os.makedirs(COST, exist_ok=True)
json.dump(out, open(os.path.join(COST, 'tam.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
