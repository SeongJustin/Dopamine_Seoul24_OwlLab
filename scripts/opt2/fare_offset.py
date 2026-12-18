# -*- coding: utf-8 -*-
"""요금 수입 및 순비용: 늘어난 승객이 내는 요금을 운행비에서 뺌

무엇을: 분담률 전환 모형(share_bridge.json)의 레버, 대안과 비용 곡선(운행 늘린 안 위 공동 탐색 jointgcc1_add* 및 시간표만 add*)마다
  늘어난 N버스 승차 × 승차 1건당 요금 수입 = 늘어난 요금 수입
  늘어난 운행비(서울시 표준운송원가 정산 방식, 아래)
  운행비 − 요금 수입 = 순비용(음수면 요금 수입이 더 큼),  요금 수입 ÷ 운행비 = 회수율
을 낮음, 가운데 및 높음으로 냄. 최적화 목적식(승객 시간)과 전환 모형의 분담률(%p)은 바꾸지 않음: 돈 쪽만 셈.

늘어난 승차(실제 N버스 승차 기준):
  전환 모형은 01~04시 생활이동 '대중교통' 이동(N버스가 닿는 직결 및 환승 1회 이동, R2는 모든 대중교통 이동)에 탄력성을 곱해 옮겨 오는 이동을 셈.
  요금은 실제로 타는 사람만 내므로, 전환 모형이 낸 늘어난 비율을 실제 N버스 밤 승차(국토부 교통카드 23~05시, 최근 1년 하루 평균)에 곱함.
승차 1건당 요금 수입(원):
  심야버스 교통카드 요금(2023.8.12부터) 일반 2,500, 청소년 1,600, 어린이 1,400 × 이용자 유형 비율(같은 카드 자료)
  - 우대(경로, 장애인, 국가유공자)는 낮음 및 가운데 0원, 높음은 일반 요금
  × (1 − 정기권 비율)    기후동행카드 이용자는 더 타도 요금이 늘지 않음. 가운데 11.8%(2024.9 서울시 발표), 낮음 16.6%(2026.1 기사), 높음 0%
  × (1 − 환승 승차 비율)  통합환승은 기본요금을 한 번만 냄 → 갈아탄 승차는 0원(STCIS 2026-11-14 01~04시 환승통행 ÷ 전수단통행)
운행비(서울시 2024년도 표준운송원가 정산지침의 정산 단위):
  N버스는 차 한 대가 하룻밤 한 바퀴를 돎. 운행을 늘리면 차와 기사 한 교대가 늚.
  늘어난 운행 대수 = 노선별 늘어난 운행 수 ÷ 그 노선 현행 차 1대당 운행 수(지침의 적용운행대수 = 적용운행회수 ÷ 대당운행가능회수)
  늘어난 차량     = 시나리오 시간표로 다시 센 최소 차량 수의 차(같은 출발점, 돌아와 휴식 규칙의 쉼 뒤 다음 운행). R2는 늘린 차 수
                    휴식 규칙: --rule 또는 환경 변수 REST_RULE(기본 LAW_RT, rest_fleet_check.py 머리).
                    안의 차량은 규칙 쉼으로, 견주는 기준 안의 차량은 10분 쉼(= 인가 차량 및 rest_law_fix가 맞추는 상한)으로 셈.
                    REST_RULE=FIXED10이면 한 바퀴 뒤 10분 셈(LAYOVER 10분)과 같음.
                    규칙 때문에 더 드는 차(rest_extra_veh)는 보유비만 더함(가운데 및 높음): 기사 한 교대까지 더한 값은 *_sx(민감도)
  늘어난 거리     = 늘어난 운행 수 × 노선 한 바퀴 길이(서울시 노선정보). R2는 늘린 차 × 현행 차 1대 하룻밤 거리
  낮음   = 운행 대수 × 밤 한 교대(표11 운전직 인건비 ÷ 하루 두 교대) + 거리 × km 단가(연료, 타이어 및 정비): 예비차 및 낮 차량을 씀
  가운데 = 낮음 + 늘어난 차량 × 보유비(표11, 정비비는 km 단가에 있으므로 뺌): 새 차 인가
  높음   = 가운데 + 운행 대수 × (밤 근무 전체 야간 가산 + 휴일전날 휴일근로 가산, 한 주 가중)
  시간 단가(비교용, *_h) = 늘어난 버스×시간 × 1시간 운행비(biz.json per_hour: 연장근무 시급 2.0배 + 연료 및 타이어 ÷ 18시간)
범위: 순비용 '좋은 쪽' = 낮은 운행비 − 높은 요금 수입, '나쁜 쪽' = 높은 운행비 − 낮은 요금 수입

읽는 것: 03_결과물/3단계_막차계산기/data/share_bridge.json(전환 모형을 다시 돌리면 이것도 다시), 02_가공데이터/비용_운영/biz.json,
  02_가공데이터/비용_운영/서울시_2024년도_표준운송원가_운송비용정산지침_대당1일원가_정리.csv 및 _표16.csv,
  02_가공데이터/2단계_최적화_운행일/scen_v6_*.json, 04_실행파일_메모/결과메모/2단계_최적화_운행일/joint_validate*_*.csv 및 eval_v6_*_k0.25.csv,
  01_원천데이터/노선정류소/data.go.kr-15000193_N노선_기본정보_20261128.csv(노선 길이),
  01_원천데이터/국토부_교통카드/국토부_경유정류장이용량_N노선_*.csv(처음 한 번 → 02_가공데이터/비용_운영/N버스_밤승차_이용자유형.csv),
  01_원천데이터/STCIS/STCIS_시군구_시간대_환승통행·수단통행_20261114.csv
나오는 것(같은 이름의 앞 결과는 _이전판/요금수입_이전판/으로 옮겨 둠):
  03_결과물/3단계_막차계산기/data/fare_offset.json, 04_실행파일_메모/결과메모/2단계_최적화/요금수입_순비용.md 및 요금수입_순비용_그림.png
돌리기(numpy, pandas 및 matplotlib): PYTHONUTF8=1 python scripts/opt2/fare_offset.py [--remake-card] [--rule LAW_RT] [--out-dir 폴더 --tag 꼬리표]
  --out-dir를 주면 앱 자료(fare_offset.json)를 건드리지 않고 그 폴더에 fare_offset_<꼬리표>.json, 요금수입_순비용_<꼬리표>.md 및 _그림.png를 씀
"""
import argparse
import ast
import glob
import heapq
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
os.environ.setdefault('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'))      # 다리와 같은 운행일 자료
os.environ.setdefault('OPT2_LOGS', os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일'))
sys.path.insert(0, HERE)

import numpy as np
import pandas as pd

import share_bridge as SB          # 전환 모형과 같은 셈(바탕 이동, 탄력성, wait_lever 및 한 주 가중)
import sim
import rest_fleet_check as rfc     # 휴식 규칙 한 곳(REST_RULE)

P_BRIDGE = SB.OUT_JSON
D_COST = os.path.join(ROOT, '02_가공데이터', '비용_운영')
P_BIZ = os.path.join(D_COST, 'biz.json')
P_COST = os.path.join(D_COST, '서울시_2024년도_표준운송원가_운송비용정산지침_대당1일원가_정리.csv')
P_T16 = os.path.join(D_COST, '서울시_2024년도_표준운송원가_운송비용정산지침_표16.csv')
P_RREVAL = os.path.join(ROOT, 'scripts', 'rr', 'rr_eval5.py')
P_LEN = os.path.join(ROOT, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_기본정보_20261128.csv')
D_CARD = os.path.join(ROOT, '01_원천데이터', '국토부_교통카드')
P_STCIS = os.path.join(ROOT, '01_원천데이터', 'STCIS', 'STCIS_시군구_시간대_환승통행·수단통행_20261114.csv')
P_MIX = os.path.join(D_COST, 'N버스_밤승차_이용자유형.csv')
OUT_JSON = os.path.join(ROOT, '03_결과물', '3단계_막차계산기', 'data', 'fare_offset.json')
OUT_DIR = SB.OUT_DIR
OUT_MD = os.path.join(OUT_DIR, '요금수입_순비용.md')
OUT_PNG = os.path.join(OUT_DIR, '요금수입_순비용_그림.png')
OLD = os.path.join(ROOT, '_이전판', '요금수입_이전판')
KT = 1.0   # 분담률 산정 시간대 이동 → 밤 전체(23~05시) 이동 배율(main에서 정함: 이동 1건당 비용의 분모를 밤 전체로)

NIGHTS, LV, wk = SB.NIGHTS, SB.LV, SB.wk
NIGHT_H = ('23', '00', '01', '02', '03', '04', '05')
CARD_FROM, CARD_TO = '20251101', '20261031'          # 최근 1년(날마다 파일이 있음)
YEAR_NIGHTS = 365                                     # N버스는 날마다 다님(하룻밤 값은 한 주 가중 평균)
CC_LEVELS = (20, 40, 60, 80, 120, 160)               # 비용 곡선(공동 탐색 jointgcc1_add*)
TT_LEVELS = (20, 40, 80, 120, 160)                   # 시간표만 add*(eval_v6 표에 있는 것)

# 요금 및 정기권
FARE = {'일반인': 2500, '청소년': 1600, '어린이': 1400}
PREF = ('경로', '장애인', '국가유공자')
PASS_USERS_2409, TRANSIT_USERS_2409, PASS_USERS_2601 = 509877, 4327603, 720000
PASS = {'lo': PASS_USERS_2601 / TRANSIT_USERS_2409, 'mid': PASS_USERS_2409 / TRANSIT_USERS_2409, 'hi': 0.0}
HOURS_DAY = 18                                        # 시간 단가 셈의 하루 운행 시간

# 운행비(정산지침 단가)
TIRE_KM, MAINT_KM = 9.967, 35.852        # 표10: 타이어비 및 정비비 운행거리당 표준가액(CNG저상, 원/km)
SHIFTS_STD = 2                           # 표14 및 표17: 대당 필요 인일 = 2인/대 × 365일(하루 두 교대). N버스는 밤 한 교대
NIGHT_H_SHIFT, NIGHT_H_STD = 6.5, 2.5    # 높음: 밤 근무 6.5시간 모두 야간 가산(표16 급여에는 하루 2.5시간만 들어 있음)
HOL_H = 5.0                              # 높음: 휴일전날 밤 00~05시 휴일근로 가산
LAYOVER = 10.0                           # 분: 10분 고정 셈(FIXED10)에서 같은 출발점으로 돌아온 차가 다음 운행을 시작하기까지
REST_RULE = rfc.rest_rule()              # 휴식 규칙(main의 --rule이 바꿈): 차량 수 셈(plan)
SEOUL_REV_2018, SEOUL_COST_2018 = 12978, 15824        # 억 원: 서울 시내버스 총운송수입 및 총운송비용(2018)

SRC = {
    'fare': "서울시 '내 손안에 서울' 2023.8.10 「8월 12일 03시부터 서울버스 요금 조정…'조조할인' 유지」: 심야버스 교통카드 일반 2,500, 청소년 1,600, "
            '어린이 1,400원. https://mediahub.seoul.go.kr/archives/2008762',
    'fare_now': "서울시 교통 요금 안내(수정일 2025.7.11, 2026.12.14 확인): 버스 요금표 '230812기준', 통합환승: 기본요금은 높은 쪽, 10km 넘으면 5km마다 "
                '일반 100원. https://news.seoul.go.kr/traffic/traffic_price?tr_code=sweb',
    'pass': '서울신문 2024.10.11 「서울 대중교통 이용자 12%, 기후동행카드 쓴다」(서울시 발표): 지난달 기준 하루 평균 이용자 509,877명, '
            '서울 대중교통 이용자 4,327,603명의 11.8%. https://m.go.seoul.co.kr/news/2024/10/11/20241011029001',
    'pass_new': "서울시 '내 손안에 서울' 2026.1.16 시민기자 기사: 하루 평균 이용자 72만 명(기준 시점 안 적힘). https://mediahub.seoul.go.kr/archives/2016774",
    'pass_n': "서울시 '내 손안에 서울' 2024.1.25 시민기자 기사: 기후동행카드로 심야버스도 탐. https://mediahub.seoul.go.kr/archives/2010091",
    'pass_loss': '비즈한국 2025.12.11(2026.11.12 갱신), 기후동행카드 손실금: 서울교통공사와 시내버스는 서울시와 반씩, 코레일, 마을버스 및 민자철도는 '
                 '서울시가 전부(서울시 설명 인용 보도). http://bizhankook.com/articles/30918.html',
    'card': '국토교통부 노선별 경유 정류장별 이용량(공공데이터포털 15142057): N버스 14개 노선, 이용자 유형별, 시간대별 승차',
    'stcis': '교통카드 빅데이터 통합정보시스템(STCIS) 시군구 시간대 환승통행 및 수단통행, 2026-11-14(토)',
    'route': '서울시 노선정보조회 서비스(공공데이터포털 15000193): N노선 한 바퀴 길이(length), 2026-11-28',
    'guide': '서울시 2024년도 표준운송원가에 따른 운송비용 정산지침: 본문 정산 방법, 표10(km당 단가, N버스 운영회사 관리직 1인), 표11(대당 1일 원가), '
             '표14, 16(운전직). https://news.seoul.go.kr/traffic/archives/30896',
    'seoul_sub': "서울시 교통 누리집 「시내버스 준공영제」: 운송수입금 공동관리, 표준운송원가로 낸 총비용 대비 총수입 부족분을 시 예산으로 보전. "
                 'https://news.seoul.go.kr/traffic/archives/1706',
    'seoul_2025': "서울시 '내 손안에 서울' 2025.11.12 해명자료: 재정지원 2023년 8,915억, 2024년 4,000억, 2025년 4,575억 원, 정비비와 타이어비는 "
                  '운행거리당, 보험료와 감가상각비는 인가대수 기준 정산. https://mediahub.seoul.go.kr/archives/2016162',
    'seoul_2018': "서울시 '내 손안에 서울' 2019.10.17 설명자료: 2018년 총운송수입 1조 2,978억 원, 총운송비용 1조 5,824억 원. "
                  'https://mediahub.seoul.go.kr/archives/1255585',
    'umta': '미국 교통부 도시대중교통청(UMTA) 1984.4 「Bus Route Costing Procedures: Final Report」(DOT-I-84-24): 운행 변경 비용은 차량 시간과 '
            '거리 2변수 모형, 피크 차량을 넣은 3변수 모형은 고정비가 섞여 크게 잡힘, 운전원은 지급 시간으로 셈. https://rosap.ntl.bts.gov/view/dot/409',
    'dft': '영국 교통부(DfT) 2016.2 「Value for Money of Tendered Bus Services」: 요금 수입 = 평균 요금 × 승객, 운행비 = 버스 km × 평균 운행비, '
           '정부 비용 = 보조금. https://www.gov.uk/government/uploads/system/uploads/attachment_data/file/499183/Value_for_Money_of_Tendered_Bus_Services.pdf',
    'od': '생활이동 OD 출처: 서울특별시·KT, 서울시 통신데이터',
}


def backup(p):
    if os.path.exists(p):
        os.makedirs(OLD, exist_ok=True)
        b, e = os.path.splitext(os.path.basename(p))
        shutil.move(p, os.path.join(OLD, f'{b}_{time.strftime("%Y%m%d_%H%M%S", time.localtime(os.path.getmtime(p)))}{e}'))


# 승차 및 요금
def card_mix(remake=False):
    """최근 1년 N버스 밤(23~05시) 승차: 하루 평균과 이용자 유형 비율. 원자료는 한 번만 읽고 날짜 및 유형별 합만 남김"""
    if remake or not os.path.exists(P_MIX):
        rows = []
        for f in sorted(glob.glob(os.path.join(D_CARD, '국토부_경유정류장이용량_N노선_*.csv'))):
            d8 = os.path.basename(f)[-12:-4]
            if not (CARD_FROM <= d8 <= CARD_TO):
                continue
            x = pd.read_csv(f, dtype={'tzon': str}, usecols=['users_type_nm', 'tzon', 'ride_nope'])
            g = x[x['tzon'].isin(NIGHT_H)].groupby('users_type_nm')['ride_nope'].sum()
            rows += [{'date': d8, 'type': k, 'ride': int(v)} for k, v in g.items()]
        if not rows:
            sys.exit(f'[ERROR] {D_CARD}에 {CARD_FROM}~{CARD_TO} 카드 자료가 없음')
        os.makedirs(os.path.dirname(P_MIX), exist_ok=True)
        pd.DataFrame(rows).to_csv(P_MIX, index=False, encoding='utf-8-sig')
    d = pd.read_csv(P_MIX, dtype={'date': str})
    days = d['date'].nunique()
    if days < 300:
        print(f'[경고] 카드 자료 날 수가 {days}일: 1년이 다 차지 않음')
    by = d.groupby('type')['ride'].sum()
    unknown = [k for k in by.index if k not in FARE and k not in PREF]
    if unknown:
        sys.exit(f'[ERROR] 요금을 모르는 이용자 유형: {unknown}')
    return {'days': int(days), 'from': d['date'].min(), 'to': d['date'].max(), 'per_night': float(by.sum()) / days,
            'share': {k: float(v / by.sum()) for k, v in by.items()}}


def stcis_xfer():
    s = pd.read_csv(P_STCIS, encoding='utf-8-sig')
    s = s[s['시간대'] != '전체'].copy()
    s['h'] = s['시간대'].astype(int)
    q = s[s['h'].between(1, 4)]
    return {'date': str(s['일자'].iloc[0]), 'gu': int(s['시군구'].nunique()),
            'share': float(q['환승통행_발생'].sum() / q['전수단통행_발생'].sum()),
            'share_arr': float(q['환승통행_도착'].sum() / q['전수단통행_발생'].sum())}


def fare_per_ride(mix, xf):
    sh = mix['share']
    pay = sum(FARE[k] * v for k, v in sh.items() if k in FARE)              # 우대 0원
    pref = sum(v for k, v in sh.items() if k in PREF)
    full = pay + FARE['일반인'] * pref                                         # 우대도 일반 요금
    return {'lo': pay * (1 - PASS['lo']) * (1 - xf), 'mid': pay * (1 - PASS['mid']) * (1 - xf), 'hi': full * (1 - PASS['hi']) * (1 - xf),
            'pay': pay, 'full': full, 'pref': pref}


# 운행비 단가
def std_table():
    c = pd.read_csv(P_COST, encoding='utf-8-sig')
    return c[(c['표번호'] == '표11') & (c['적용기간'] == '2월~12월') & (c['차종'] == '대형')]


def one(q, gu, it):
    x = q[(q['구분'] == gu) & (q['항목'] == it)]
    if len(x) != 1:
        sys.exit(f'[ERROR] 표11 {gu} {it} 줄이 {len(x)}개')
    return float(x['금액_원'].iloc[0])


def unit_cost():
    """차 1대 하룻밤 운행비의 재료(표11 대형 2~12월, 표10 및 표16)"""
    q = std_table()
    drv = q[(q['구분'] == '가동비') & (q['항목'] == '운전직인건비')]
    if len(drv) != 4:
        sys.exit(f'[ERROR] 표11 운전직 인건비 줄이 {len(drv)}개(급여, 퇴직, 법정복리, 기타복리 넷이어야 함)')
    pay = float(drv[drv['세부'] == '급여']['금액_원'].iloc[0])
    ins = float(drv[drv['세부'] == '법정복리']['금액_원'].iloc[0]) / pay
    m = re.search(r'시 급,1시간,"([\d,]+)"', open(P_T16, encoding='utf-8-sig').read())
    if not m:
        sys.exit('[ERROR] 표16에서 운전직 시급을 못 찾음')
    wage = int(m.group(1).replace(',', ''))
    drv_day = float(drv['금액_원'].sum())
    fuel_day, tire_day = one(q, '가동비', '연료비'), one(q, '가동비', '타이어비')
    own_day, maint_day = one(q, '보유비', '소계'), one(q, '보유비', '정비비')
    km_day = tire_day / TIRE_KM                     # 표준 하루 거리(타이어비 ÷ km당 단가): 연료비를 km당으로 바꿀 때 씀
    fuel_km = fuel_day / km_day
    prem = wage * 0.5 * (1 + ins + 1 / 12)          # 가산 0.5배 1시간(4대보험 및 퇴직 포함)
    night_x, hol_x = (NIGHT_H_SHIFT - NIGHT_H_STD) * prem, HOL_H * prem
    return {'drv_day': drv_day, 'shift': drv_day / SHIFTS_STD, 'own_day': own_day, 'maint_day': maint_day, 'own': own_day - maint_day,
            'std_day': one(q, '합계', '표준운송원가합계'), 'fuel_day': fuel_day, 'tire_day': tire_day, 'km_day': km_day, 'fuel_km': fuel_km,
            'km_cost': fuel_km + TIRE_KM + MAINT_KM, 'wage': wage, 'ins': ins, 'night_x': night_x, 'hol_x': hol_x,
            'extra': wk({'휴일전날': night_x + hol_x, '평일': night_x})}


def hour_cost():
    """시간 단가 셈의 1시간 운행비(비교용)"""
    b = json.load(open(P_BIZ, encoding='utf-8'))
    own = one(std_table(), '보유비', '소계')
    hi = wk({'휴일전날': b['per_hour_hol'] + own / HOURS_DAY, '평일': b['per_hour'] + own / HOURS_DAY})
    return {'lo': float(b['per_hour']), 'mid': float(b['per_hour']), 'hi': hi, 'hol': float(b['per_hour_hol']), 'own_day': own, 'own_h': own / HOURS_DAY}


# 운행, 차량 및 거리
_NET, _LEN, _PLAN = {}, {}, {}


def route_len():
    if not _LEN:
        t = pd.read_csv(P_LEN, encoding='utf-8-sig')
        _LEN.update({str(k): float(v) for k, v in zip(t['노선'], t['length'])})
    return _LEN


def plan(nt, tag):
    """노선별 (운행 수, 최소 차량 수(휴식 규칙 REST_RULE), km, 계획 운행 시간, 최소 차량 수(10분 쉼 = 상한)).
    차 한 대는 같은 출발점에서 운행이 끝나고 규칙 쉼(rest_fleet_check.rest_min) 뒤 다음 운행을 시작할 수 있음(출발점별로 셈)"""
    key = (nt, tag, REST_RULE)
    if key in _PLAN:
        return _PLAN[key]
    p = os.path.join(SB.D_SCEN, f'scen_v6_{tag}_{nt}.json')
    if not os.path.exists(p):
        sys.exit(f'[ERROR] 시나리오 없음: {p}')
    if nt not in _NET:
        _NET[nt] = sim.Net(nt, speed=True)
    lens, out = route_len(), {}
    for rt, runs in json.load(open(p, encoding='utf-8')).items():
        if not runs:
            continue
        if rt not in lens:
            sys.exit(f'[ERROR] 노선 길이가 없음: {rt}')
        rs = sorted(runs, key=lambda x: x[1])
        hours = 0.0
        for (s0, _), (_, t) in zip(rs, sim.plan_passes(_NET[nt], rt, rs)):
            hours += (t[-1] - t[0]) / 60.0
        r = _NET[nt].r[rt]
        veh, veh10 = rfc.need(r, rs, REST_RULE), rfc.need(r, rs, 'FIXED10')     # 출발점별 최소 차량(규칙 쉼 및 10분 쉼)
        out[rt] = (len(rs), veh, len(rs) * lens[rt], hours, veh10)
    _PLAN[key] = out
    return out


def total(nt, tag, i):
    return sum(x[i] for x in plan(nt, tag).values())


_FJ = None


def final_j():
    """share_bridge.final_joint() 값(한 번만 셈): 최종 안은 joint_validate가 아니라 big2 8,000밤 + hold_holdout R1"""
    global _FJ
    if _FJ is None:
        _FJ = SB.final_joint()
    return _FJ


def hold_h(nt, tag):
    if tag == SB.FINAL[nt]['tag']:
        return final_j()[nt]['hold_bus_min'] / 60.0
    p = os.path.join(SB.D_OPR, f'joint_validate_{tag}_{nt}.csv')
    if not os.path.exists(p):
        return 0.0
    b = pd.read_csv(p)
    b = b[b['name'] == 'joint_hold']
    return float(b['hold_bus_min'].mean()) / 60.0 if len(b) else 0.0


def change(tags, ref, hold=False):
    """tags = {밤: 안} → 한 주 가중 (늘어난 버스×시간, 운행 대수, 차량, km, 규칙 때문에 더 드는 차 xv). 운행 대수 = 노선별 늘어난 운행 수 ÷ 현행 차 1대당 운행 수.
    차량 = 안의 규칙 쉼 차량 − 기준 안의 10분 쉼 차량(인가 차량 및 규정 맞춤 상한). FIXED10이면 10분 고정 셈과 같음"""
    bh, op, veh, km, xv = {}, {}, {}, {}, {}
    for nt in NIGHTS:
        a, r, b = plan(nt, tags[nt]), plan(nt, ref), plan(nt, 'base')
        if set(a) - set(b) or set(r) - set(b):
            sys.exit(f'[ERROR] 현행에 없는 노선: {sorted((set(a) | set(r)) - set(b))}')
        bh[nt] = total(nt, tags[nt], 3) - total(nt, ref, 3) + (hold_h(nt, tags[nt]) if hold else 0.0)
        op[nt] = sum((a.get(rt, (0,))[0] - r.get(rt, (0,))[0]) * b[rt][4] / b[rt][0] for rt in set(a) | set(r))   # 현행 차 1대당 운행 수(10분 쉼 = 인가)
        veh[nt] = total(nt, tags[nt], 1) - total(nt, ref, 4)
        xv[nt] = total(nt, tags[nt], 1) - total(nt, tags[nt], 4)
        km[nt] = total(nt, tags[nt], 2) - total(nt, ref, 2)
    return {'bh': wk(bh), 'op': wk(op), 'veh': wk(veh), 'km': wk(km), 'xv': wk(xv)}


def n_obs():
    m = re.search(r'^N_OBS\s*=\s*(\{.*?\})', open(P_RREVAL, encoding='utf-8').read(), re.S | re.M)
    if not m:
        sys.exit('[ERROR] rr_eval5.py에서 N_OBS를 못 찾음')
    return ast.literal_eval(m.group(1))


# 늘어난 이동(전환 모형과 같은 셈)
def joint_per(tags):
    """share_bridge.best_joint와 같은 값: joint_hold − 현행(공통 k 평균). 최종 안이면 share_bridge.final_joint와 같은 값"""
    if all(tags.get(nt) == SB.FINAL[nt]['tag'] for nt in NIGHTS):
        return {nt: {k: final_j()[nt][k] for k in ('dW1', 'dWx', 'W1', 'Wx', 'dSt')} for nt in NIGHTS}
    per = {}
    for nt in NIGHTS:
        f = os.path.join(SB.D_OPR, f'joint_validate_diff_{tags[nt]}_{nt}.csv')
        raw = os.path.join(SB.D_OPR, f'joint_validate_{tags[nt]}_{nt}.csv')
        if not (os.path.exists(f) and os.path.exists(raw)):
            return None
        d = pd.read_csv(f)
        r = d[(d['scen'] == 'joint_hold') & (d['vs'] == 'base')]
        b = pd.read_csv(raw)
        b = b[b['name'] == 'base']
        ks = sorted(set(r['k']) & set(b['k']))
        if not ks:
            return None
        r, b = r[r['k'].isin(ks)], b[b['k'].isin(ks)]
        per[nt] = {'dW1': float(r['d_mean_wait'].mean()), 'dWx': float(r['d_xfer_mean_wait'].mean()), 'W1': float(b['mean_wait'].mean()),
                   'Wx': float(b['xfer_mean_wait'].mean()), 'dSt': float(r['d_stranded'].mean())}
    return per


def tt_per(EV, col, Wx):
    """share_bridge의 운행 +40시간과 같은 셈(시간표만 안에 더한 증분, 환승 대기 0)"""
    return {nt: {'dW1': float(EV[nt].loc['mean_wait', col] - EV[nt].loc['mean_wait', 'tt']), 'dWx': 0.0,
                 'W1': float(EV[nt].loc['mean_wait', 'base']), 'Wx': Wx[nt],
                 'dSt': float(EV[nt].loc['stranded', col] - EV[nt].loc['stranded', 'tt'])} for nt in NIGHTS}


def tags_in(text, fallback=None):
    """전환 모형 글에서 밤별 안 이름. 글에 이름이 없으면(보고서 글에 안 이름이 없는 경우) fallback(share_bridge의 고정 안)"""
    out = {}
    for nt in NIGHTS:
        m = re.search(rf'{nt} (joint[^\s(]+)', text)
        if not m and fallback:
            return dict(fallback)
        if not m:
            sys.exit(f'[ERROR] 다리 글에서 {nt} 안 이름을 못 찾음: {text[:120]}')
        out[nt] = m.group(1)
    return out


# 돈
def ratio(rev, cost):
    net = {'good': cost['lo'] - rev['hi'], 'mid': cost['mid'] - rev['mid'], 'bad': cost['hi'] - rev['lo']}
    on = cost['lo'] > 1.0                                           # 운행비가 늘지 않으면 회수율은 뜻이 없음
    rec = {'good': rev['hi'] / cost['lo'] if on else None, 'mid': rev['mid'] / cost['mid'] if on else None,
           'bad': rev['lo'] / cost['hi'] if on else None}
    return net, rec


def money(trips, k, ch, F, U, C):
    ride = {lv: trips[lv] * k for lv in LV}
    rev = {lv: ride[lv] * F[lv] for lv in LV}
    run = ch['op'] * U['shift'] + ch['km'] * U['km_cost']
    cost = {'lo': run, 'mid': run + ch['veh'] * U['own'], 'hi': run + ch['veh'] * U['own'] + ch['op'] * U['extra']}
    cost_h = {lv: ch['bh'] * C[lv] for lv in LV}
    net, rec = ratio(rev, cost)
    net_h, rec_h = ratio(rev, cost_h)
    xv = float(ch.get('xv', 0.0))                                      # 휴식 규칙 때문에 더 드는 차: 기사 한 교대까지 더한 민감도
    cost_sx = {lv: cost[lv] + xv * U['shift'] for lv in LV}
    net_sx, rec_sx = ratio(rev, cost_sx)
    yr = lambda d: {s: v * YEAR_NIGHTS / 1e8 for s, v in d.items()}
    tn = {lv: trips[lv] * KT for lv in LV}                             # 밤 전체(23~05시) 옮겨 오는 이동
    cpt = {'mid': cost['mid'] / tn['mid'] if tn['mid'] > 0 and cost['mid'] > 0 else None,
           'net_mid': net['mid'] / tn['mid'] if tn['mid'] > 0 and cost['mid'] > 0 else None, 'kt': KT}
    return {'bus_hours': ch['bh'], 'op_veh': ch['op'], 'veh': ch['veh'], 'km': ch['km'], 'trips': trips, 'trips_night': tn, 'cost_per_trip': cpt,
            'k': k, 'ride': ride, 'rev': rev,
            'cost': cost, 'net': net, 'recovery': rec, 'cost_h': cost_h, 'net_h': net_h, 'recovery_h': rec_h,
            'rest_extra_veh': xv, 'cost_sx': cost_sx, 'net_sx': net_sx, 'recovery_sx': rec_sx,
            'year_eok': {'rev': yr(rev), 'cost': yr(cost), 'net': yr(net), 'net_h': yr(net_h), 'cost_sx': yr(cost_sx), 'net_sx': yr(net_sx)}}


def fixed(n, km_per_veh, bh_per_veh):
    """차 n대를 통째로 더하는 레버(R2)"""
    return {'bh': n * bh_per_veh, 'op': float(n), 'veh': float(n), 'km': n * km_per_veh}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--remake-card', action='store_true', help='카드 원자료에서 밤 승차 집계를 다시 만듦')
    ap.add_argument('--rule', default=None, help='휴식 규칙(LAW_RT, LAW_OW, FIXED10, R15, R30, 없으면 환경 변수 REST_RULE, 그것도 없으면 LAW_RT)')
    ap.add_argument('--out-dir', default='', help='앱 자료 대신 이 폴더에 씀(앞 결과를 옮기지 않음)')
    ap.add_argument('--tag', default='', help='--out-dir에 쓸 파일 이름 꼬리표(비우면 규칙 이름)')
    a = ap.parse_args()
    global REST_RULE, OUT_JSON, OUT_MD, OUT_PNG
    REST_RULE = rfc.rest_rule(a.rule)
    if a.out_dir:
        t = a.tag or REST_RULE
        os.makedirs(a.out_dir, exist_ok=True)
        OUT_JSON = os.path.join(a.out_dir, f'fare_offset_{t}.json')
        OUT_MD = os.path.join(a.out_dir, f'요금수입_순비용_{t}.md')
        OUT_PNG = os.path.join(a.out_dir, f'요금수입_순비용_{t}_그림.png')
    print(f'[휴식 규칙] {REST_RULE}: {rfc.REST_RULES[REST_RULE]}')

    J = json.load(open(P_BRIDGE, encoding='utf-8'))
    mix = card_mix(a.remake_card)
    xf = stcis_xfer()
    F = fare_per_ride(mix, xf['share'])
    U = unit_cost()
    C = hour_cost()
    B = mix['per_night']
    served = J['base']['seg']['dir'] + J['base']['seg']['x1']
    T = J['base']['T']
    use = J['base'].get('use')
    if not use:
        sys.exit('[ERROR] share_bridge.json에 N버스 이용(base.use)이 없음: share_bridge.py를 먼저 다시 돌림')
    K = {'served': B / use, 'T': B / use}            # 전환 모형 이동 = 분담률 산정 시간대 N버스 통행 × 레버 비율 → 같은 비율을 밤 전체(23~05시) 승차에(통행 → 승차 배율 포함)
    global KT
    KT = J['base']['rides']['night'] / J['base']['rides']['window']   # 분담률 산정 시간대 이동 → 밤 전체 이동(같은 비율)

    obs = n_obs()
    nveh = int(sum(obs.values()))
    miss = {nt: {rt: (x[4], obs.get(rt)) for rt, x in plan(nt, 'base').items() if x[4] != obs.get(rt)} for nt in NIGHTS}   # 10분 쉼으로 센 현행 = 인가
    if any(miss.values()):
        print(f'[경고] 시간표로 센 현행 차량 수가 운행 대수와 다름: {miss}')
    bh_base = wk({nt: total(nt, 'base', 3) for nt in NIGHTS})
    km_base = wk({nt: total(nt, 'base', 2) for nt in NIGHTS})
    pass_base = wk({nt: total(nt, 'base', 0) for nt in NIGHTS})
    per_veh, per_veh_km = bh_base / nveh, km_base / nveh
    U['veh_night'] = {'lo': U['shift'] + per_veh_km * U['km_cost']}
    U['veh_night']['mid'] = U['veh_night']['lo'] + U['own']
    U['veh_night']['hi'] = U['veh_night']['mid'] + U['extra']
    a40 = change({nt: 'add40' for nt in NIGHTS}, 'tt')
    chk = {'plan_add40_tt': a40['bh'], 'eval_add40_tt': next(x for x in J['levers'] if x['id'] == 'add40')['what']['버스·시간'],
           'plan_base': bh_base, 'km_base': km_base, 'pass_base': pass_base, 'fleet_mismatch': miss,
           'base_veh_rule': {nt: total(nt, 'base', 1) for nt in NIGHTS}, 'rest_rule': REST_RULE}

    rev_avg = {lv: B * F[lv] for lv in LV}                          # 지금 N버스 전체(평균 요금 수입은 정기권 및 환승 정산분이 있어 이보다 큼)
    _, rec_avg = ratio(rev_avg, {lv: nveh * U['veh_night'][lv] for lv in LV})
    avg = {'rev': rev_avg, 'rec': rec_avg, 'rec_h': rev_avg['mid'] / (bh_base * C['mid']), 'rec_std': rev_avg['mid'] / (nveh * U['std_day']),
           'seoul_2018': SEOUL_REV_2018 / SEOUL_COST_2018}

    rows = []
    for L in J['levers']:
        if L['id'] == 'joint':
            ch, base = change(tags_in(L['basis'], {nt: SB.FINAL[nt]['tag'] for nt in NIGHTS}), 'base', hold=True), 'served'
        elif L['id'] == 'add40':
            ch, base = a40, 'served'
        elif L['id'] == 'r2':
            ch, base = fixed(int(re.search(r'\+(\d+)대', L['name']).group(1)), per_veh_km, per_veh), 'T'
        elif L['id'] == 'app':
            ch, base = {'bh': 0.0, 'op': 0.0, 'veh': 0.0, 'km': 0.0}, 'served'
        else:
            sys.exit(f'[ERROR] 모르는 레버 {L["id"]}')
        rows.append({'id': L['id'], 'name': L['name'], 'kind': 'lever', 'base': base, **money(L['trips'], K[base], ch, F, U, C)})
    for i, x in enumerate(J['alts']):
        nm = x['name']
        if nm.startswith('목표 우선 공동 탐색'):
            ch, base = change(tags_in(nm, SB.GOAL_TAGS), 'base', hold=True), 'served'
        elif nm.startswith('운행 약 +200시간'):
            ch, base = change({nt: 'goal_ext' for nt in NIGHTS}, 'tt'), 'served'
        elif nm.startswith('운행 +120시간'):
            ch, base = change({nt: 'add120' for nt in NIGHTS}, 'tt'), 'served'
        elif 'R2' in nm:
            ch, base = fixed(int(re.search(r'\+(\d+)대', nm).group(1)), per_veh_km, per_veh), 'T'
        else:
            sys.exit(f'[ERROR] 모르는 대안 {nm}')
        rows.append({'id': x.get('id') or f'alt{i + 1}', 'name': nm.split(' — ')[0], 'kind': 'alt', 'base': base,
                     **money(x['trips'], K[base], ch, F, U, C)})

    # 묶음: 부품(레버, 대안)의 운행 대수, 차량 및 거리와 옮겨 오는 이동을 더해 같은 단가로 셈
    byid = {r['id']: r for r in rows}
    bundles = []
    for b in J.get('bundles', []):
        ps = [byid[i] for i in b['parts']]
        ch = {'bh': sum(p['bus_hours'] for p in ps), 'op': sum(p['op_veh'] for p in ps), 'veh': sum(p['veh'] for p in ps),
              'km': sum(p['km'] for p in ps), 'xv': sum(p.get('rest_extra_veh', 0.0) for p in ps)}
        bundles.append({'id': b['id'], 'name': b['name'], 'kind': 'bundle', 'base': 'served', 'parts': b['parts'], 'after': b['after'],
                        **money(b['trips'], K['served'], ch, F, U, C)})

    # 비용 곡선: 공동 탐색(운행 늘린 안 위) + 시간표만
    M = SB.base_market(J['window'])
    jt = tags_in(next(x for x in J['levers'] if x['id'] == 'joint')['basis'], {nt: SB.FINAL[nt]['tag'] for nt in NIGHTS})
    pj = joint_per(jt)
    if pj is None:
        sys.exit(f'[ERROR] 레버 1 안의 joint_validate 결과가 없음: {jt}')
    curve = [{'id': 'cc0', 'name': '+0, 차량 그대로(시간표와 거점 기다리기)', 'kind': 'cc', 'level': 0, 'base': 'served',
              **money(SB.wait_lever(M, pj, SB.EPS_W), K['served'], change(jt, 'base', hold=True), F, U, C)}]
    for X in CC_LEVELS:
        tag = f'jointgcc1_add{X}'
        per = joint_per({nt: tag for nt in NIGHTS})
        if per is None:
            print(f'[건너뜀] {tag} 결과 없음')
            continue
        curve.append({'id': f'cc{X}', 'name': f'+{X}, 공동 탐색', 'kind': 'cc', 'level': X, 'base': 'served',
                      **money(SB.wait_lever(M, per, SB.EPS_W), K['served'], change({nt: tag for nt in NIGHTS}, 'base', hold=True), F, U, C)})
    EV = SB.eval_table()
    Wx = {nt: pj[nt]['Wx'] for nt in NIGHTS}
    for X in TT_LEVELS:
        col = f'add{X}'
        if any(col not in EV[nt].columns for nt in NIGHTS):
            continue
        curve.append({'id': f'tt{X}', 'name': f'+{X}, 시간표만', 'kind': 'tt', 'level': X, 'base': 'served',
                      **money(SB.wait_lever(M, tt_per(EV, col, Wx), SB.EPS_W), K['served'], change({nt: col for nt in NIGHTS}, 'tt'), F, U, C)})

    made = time.strftime('%Y-%m-%d %H:%M')
    out = {'made': made, 'bridge_made': J['made'], 'window': J['window'],
           'ride': {'per_night': B, 'days': mix['days'], 'from': mix['from'], 'to': mix['to'], 'share': mix['share'], 'served': served, 'T': T,
                    'use': use, 'k': K, 'bpt': J['base'].get('bpt', 1.0), 'kt': KT},
           'fare': {lv: F[lv] for lv in LV}, 'fare_parts': {'pay': F['pay'], 'full': F['full'], 'pref': F['pref'], 'fare': FARE, 'pass': PASS,
                                                             'xfer': xf},
           'unit_cost': U, 'hour_cost': C, 'per_vehicle_hours': per_veh, 'per_vehicle_km': per_veh_km, 'n_vehicles': nveh,
           'check': chk, 'check_avg': avg, 'year_nights': YEAR_NIGHTS, 'rows': rows, 'curve': curve, 'bundles': bundles, 'sources': SRC,
           'rest_rule': {'rule': REST_RULE, 'desc': rfc.REST_RULES[REST_RULE],
                         'veh': '안의 차량 = 규칙 쉼으로 센 최소 차량, 기준 안의 차량 = 10분 쉼으로 센 최소 차량(인가 차량, 규정 맞춤 상한)',
                         'sx': '*_sx = 규칙 때문에 더 드는 차(rest_extra_veh)에 기사 한 교대(unit_cost.shift)까지 더한 민감도'},
           'basis': {'cost': '서울시 표준운송원가 정산 단위(운행 대수, 거리, 차량)', 'cost_h': '시간 단가: 버스×시간 × 1시간 운행비(비교용)'},
           'note': ('요금 수입은 전환 모형의 늘어난 비율을 실제 N버스 밤 승차에 곱해 셈(연구 문헌 탄력성 범위: 관측 아님). 운행비는 서울시 표준운송원가 '
                    '정산 단위로 셈: 낮음 = 예비차를 씀, 가운데 = 새 차 인가, 높음 = 밤 및 휴일 가산 더함. 순비용은 서울시 쪽(준공영제) 기준.')}
    for p in ((OUT_JSON, OUT_MD, OUT_PNG) if not a.out_dir else ()):
        backup(p)
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    draw_png(out)
    write_md(out)

    vn = U['veh_night']
    print(f'[승차] N버스 밤 하루 평균 {B:,.0f}건 ({mix["from"]}~{mix["to"]}, {mix["days"]}일), 배율 {K["served"]:.3f} / {K["T"]:.3f}')
    print('[요금] 승차 1건당 ' + ' / '.join(f'{F[lv]:,.0f}' for lv in LV) + '원')
    print(f'[운행비] 차 1대 하룻밤 {vn["lo"]:,.0f} / {vn["mid"]:,.0f} / {vn["hi"]:,.0f}원 (밤 한 교대 {U["shift"]:,.0f}, km {U["km_cost"]:.1f}원 × '
          f'{per_veh_km:.1f}km, 보유비 {U["own"]:,.0f}), 시간 단가 {per_veh * C["mid"]:,.0f}원')
    print(f'[현행] 운행 {pass_base:.0f}번, 차량 {nveh}대, {km_base:,.0f}km, 계획 {bh_base:.1f}버스×시간, 회수율 {rec_avg["mid"] * 100:.0f}% '
          f'(시간 단가 {avg["rec_h"] * 100:.0f}%, 서울 시내버스 2018 {avg["seoul_2018"] * 100:.0f}%)')
    for r in rows + bundles + curve:
        rc, rh = r['recovery']['mid'], r['recovery_h']['mid']
        print(f'  {r["name"][:28]:<28} 차 {r["veh"]:+6.1f} 운행대수 {r["op_veh"]:+6.1f} {r["km"]:+7.0f}km  운행비 {r["cost"]["mid"] / 1e4:6.0f}만  '
              f'수입 {r["rev"]["mid"] / 1e4:5.0f}만  회수 ' + (f'{rc * 100:4.0f}%' if rc is not None else '   -') +
              ('  (시간 단가 ' + (f'{rh * 100:.0f}%' if rh is not None else '-') + ')'))
    print('[나옴]', OUT_JSON); print('[나옴]', OUT_MD); print('[나옴]', OUT_PNG)


# 글 및 그림
def man(x):
    return f'{x / 1e4:,.0f}'


def pct(x):
    return '-' if x is None else f'{x * 100:.0f}%'


def rec3(r):
    if r['mid'] is None:
        return '운행비 안 늚'
    return f'{pct(r["mid"])} ({pct(r["bad"])}~{pct(r["good"])})'


def short(nm):
    """표에 넣을 짧은 이름: '(…, X 대신)' → '(X 대신)'"""
    return re.sub(r'\([^()]*?,\s*([^,()]*대신)\)', r'(\1)', nm)


def vk(r):
    return '0' if abs(r['veh']) < 0.05 and abs(r['km']) < 0.5 else f'{r["veh"]:+.1f}대, {r["km"]:,.0f}km'


def sep(ws):
    """pandoc 파이프 표 구분 줄: 줄표 수가 열 너비 비율(첫 열 왼쪽, 나머지 오른쪽 맞춤)"""
    return '|' + '|'.join(('-' * n) if i == 0 else ('-' * n + ':') for i, n in enumerate(ws)) + '|'


def tbl_main(w, rows, head):
    w(f'| {head} | +차량, 거리 | 늘어난 승차(건) | 운행비 | 요금 수입 | 순비용 | 회수율(범위) |')
    w(sep((24, 13, 9, 8, 8, 8, 17)))
    for r in rows:
        w(f'| {short(r["name"])} | {vk(r)} | {r["ride"]["mid"]:,.0f} | {man(r["cost"]["mid"])} | {man(r["rev"]["mid"])} | '
          f'{man(r["net"]["mid"])} | {rec3(r["recovery"])} |')


def tbl_cmp(w, rows, head):
    w(f'| {head} | 시간 단가 운행비 | 정산 단가 운행비(낮음~높음) | 시간 단가 회수율 | 정산 단가 회수율 |')
    w(sep((24, 12, 20, 12, 12)))
    for r in rows:
        if r['cost']['mid'] <= 1 and r['cost_h']['mid'] <= 1:
            continue
        c = r['cost']
        w(f'| {short(r["name"])} | {man(r["cost_h"]["mid"])} | {man(c["mid"])} ({man(c["lo"])}~{man(c["hi"])}) | '
          f'{pct(r["recovery_h"]["mid"])} | {pct(r["recovery"]["mid"])} |')


def write_md(o):
    L = []
    w = L.append
    F, C, R, U, A, ck = o['fare'], o['hour_cost'], o['ride'], o['unit_cost'], o['check_avg'], o['check']
    rows, curve = o['rows'], o['curve']
    lev = {r['id']: r for r in rows}
    a40, j0, ap, r2 = lev['add40'], lev['joint'], lev['app'], lev['r2']
    vn = U['veh_night']
    ccs = [r for r in curve if r['kind'] == 'cc' and r['recovery']['mid'] is not None]
    w('---')
    w('title: "요금 수입과 순비용: 늘어난 승객의 요금을 운행비에서 뺌"')
    w('subtitle: "올빼미랩, 운행비는 서울시 표준운송원가 정산 방식(운행 대수, 거리, 차량), 요금 수입은 늘어난 실제 N버스 승차, scripts/opt2/fare_offset.py"')
    w(f'date: "만든 시각 {o["made"]}, 전환 모형 {o["bridge_made"]}"')
    w('---')
    w('')
    w('## 1. 한눈에')
    w('')
    w('- 실무도 순비용은 운행비 − 요금 수입, 회수율은 요금 수입 ÷ 운행비로 셉니다. 서울시 준공영제 재정지원(표준운송원가로 정산한 총운송비용 − '
      '총운송수입금), 미국 교통부 노선 원가 산정 보고서, 영국 교통부 입찰 버스 가치 평가가 모두 이 틀입니다(2절).')
    w(f'- 다른 점은 운행비를 세는 단위입니다. 서울시는 운전직 인건비를 운행 대수(교대)로, 연료, 타이어 및 정비비를 운행거리로, 보험, 감가상각, 차고지 및 '
      f'이윤을 차량 대수로 정산합니다. N버스는 차 한 대가 하룻밤 한 바퀴만 돌아서(현행 운행 {ck["pass_base"]:.0f}번, 차량 {o["n_vehicles"]}대) 운행을 '
      '늘리면 차와 기사 한 교대가 통째로 늡니다. 늘어난 운행 시간에 연장근무 시급만 곱하는 시간 단가 셈은 이 비용을 작게 잡습니다.')
    w(f'- 차 1대가 하룻밤 더 돌 때 운행비는 가운데 **{man(vn["mid"])}만 원**(낮음 {man(vn["lo"])}만 ~ 높음 {man(vn["hi"])}만 원)입니다. '
      f'시간 단가 셈으로는 {man(o["per_vehicle_hours"] * C["mid"])}만 원입니다.')
    w(f'- **운행 +40시간**(차 {a40["veh"]:+.1f}대)은 운행비의 **{pct(a40["recovery"]["mid"])}**({pct(a40["recovery"]["bad"])}~'
      f'{pct(a40["recovery"]["good"])})를 요금으로 돌려받습니다. **새 노선 R2 +10대**는 {pct(r2["recovery"]["mid"])}입니다. '
      f'시간 단가 셈으로는 각각 {pct(a40["recovery_h"]["mid"])}, {pct(r2["recovery_h"]["mid"])}입니다.')
    if ccs:
        w('- **비용 곡선(공동 탐색, 가운데 값)** 회수율: ' + ', '.join(f'+{r["level"]}시간 {pct(r["recovery"]["mid"])}' for r in ccs)
          + f'(시간 단가 셈 {pct(ccs[0]["recovery_h"]["mid"])} ~ {pct(ccs[-1]["recovery_h"]["mid"])}). 운행을 늘리면 늘어난 운행비의 절반 넘게를 시 재정이 메웁니다.')
    w(f'- 차를 더 쓰지 않는 레버는 그대로입니다. **시간표와 거점 기다리기**는 늘어난 요금 수입 하룻밤 {man(j0["rev"]["mid"])}만 원'
      f'(1년 {j0["year_eok"]["rev"]["mid"]:.1f}억 원), **막차계산기**는 하룻밤 {man(ap["rev"]["mid"])}만 원이 그대로 남습니다.')
    w(f'- 맞춰 보기: 시간 단가로 지금 N버스 전체를 세면 요금 수입이 운행비의 {pct(A["rec_h"])}가 되어, 서울 시내버스 전체 회수율 '
      f'{pct(A["seoul_2018"])}(2018년)와 맞지 않습니다. 정산 단가로는 {pct(A["rec"]["mid"])}({pct(A["rec"]["bad"])}~{pct(A["rec"]["good"])})입니다.')
    w('')
    w(f'![요금 수입과 운행비]({os.path.basename(OUT_PNG)})')
    w('')
    w('## 2. 실무에서는 어떻게 셈하나')
    w('')
    w('### 서울시: 준공영제 재정지원')
    w('')
    w('- 모든 회사의 운송수입금을 함께 모으고, 해마다 정하는 표준운송원가로 낸 총비용에서 총수입을 뺀 부족분을 시 예산으로 메웁니다.')
    w('- 2024년 정산지침의 정산 단위: 운전직 인건비는 적용운행대수(운행 횟수 ÷ 노선별 대당 운행 가능 횟수) × 대당 단가, 연료비는 운행거리 ÷ 표준연비 × '
      'CNG 단가, 타이어비와 정비비는 운행거리 × km당 표준가액, 정비직, 관리직 및 임원 인건비와 보험료, 감가상각비, 차고지비 및 이윤은 인가 차량 대수 × '
      '대당 단가입니다.')
    w(f'- 대당 1일 표준원가(대형, 2~12월)는 {U["std_day"]:,.0f}원입니다. 운전직 {U["drv_day"]:,.0f}, 연료 {U["fuel_day"]:,.0f}, 타이어 '
      f'{U["tire_day"]:,.0f}원(가동비)에 보유비 {U["own_day"]:,.0f}원을 더한 값입니다.')
    w('- 운전직 단가는 하루 두 교대 기준입니다(대당 2인 × 365일 ÷ 1인 근무일 254일 = 2.87명). N버스만 따로 둔 조항은 N버스 운영회사에 관리직 1인 '
      '인건비를 더 주는 것 하나입니다.')
    w(f'- 재정지원은 2023년 8,915억 원(코로나로 수입이 줄어든 해), 2024년 4,000억 원, 2025년 4,575억 원입니다. 2018년 총운송수입 1조 2,978억 원 ÷ '
      f'총운송비용 1조 5,824억 원 = {pct(A["seoul_2018"])}입니다.')
    w('')
    w('### 미국 교통부: 노선 원가 산정 보고서(1984)')
    w('')
    w('- 운행을 바꿀 때의 비용은 늘어난 차량 시간 × 시간 단가 + 늘어난 차량 거리 × 거리 단가(2변수 모형)로 봅니다. 피크 차량 수까지 넣는 3변수 모형은 '
      '운행을 조금 바꿔도 변하지 않는 고정비가 섞여 비용을 크게 잡는다고 적었습니다.')
    w('- 운전원 비용은 차량 시간보다 근무 규칙(하루 보장 시간, 연장, 분할 근무 가산)으로 정해지는 지급 시간으로 세야 맞다고 보고, 그렇게 세는 방법을 '
      '제안했습니다.')
    w('')
    w('### 영국 교통부: 입찰 버스 가치 평가(2016)')
    w('')
    w('- 요금 수입 = 평균 요금 × 승객 수, 운행비 = 버스 km × km당 평균 운행비, 정부 비용 = 보조금으로 셉니다. km당 평균 운행비는 상업, 입찰 노선을 '
      '합친 평균이라 크게 잡혔을 수 있다고 적었습니다.')
    w('')
    w('### 우리 셈과 대조')
    w('')
    w('| 항목 | 실무 | 시간 단가 | 정산 단가 |')
    w('|' + '|'.join(['-' * 14, '-' * 30, '-' * 24, '-' * 30]) + '|')
    w('| 틀 | 운행비 − 요금 수입, 요금 수입 ÷ 운행비 | 같음 | 같음 |')
    w('| 운전직 인건비 | 운행 대수(교대) × 대당 단가, 지급 시간 기준 | 늘어난 운행 시간 × 연장근무 시급 2.0배 | 늘어난 운행 대수 × 밤 한 교대'
      '(대당 단가 ÷ 2) |')
    w('| 연료, 타이어 및 정비비 | 운행거리 × km 단가 | 연료와 타이어만, 하루 비용 ÷ 18시간 | 늘어난 거리 × km 단가(정비비 넣음) |')
    w('| 보유비(보험, 감가상각, 차고지, 이윤 등) | 인가 차량 대수 × 대당 단가 | 높음에만, ÷ 18시간 | 늘어난 차량 × 대당 단가(가운데부터, 낮음은 '
      '예비차를 써서 0) |')
    w('| 요금 수입 | 총운송수입금(환승, 기후동행카드 정산분 포함) | 승차 1건당 순요금 × 늘어난 승차 | 같음 |')
    w('| 기후동행카드 | 손실금을 시와 시내버스가 반씩: 시내버스 부담분도 수입금 공동관리로 결국 시 재정 | 더 타도 요금 수입 0 | 같음 |')
    w('')
    lv_rows = [r for r in rows if r['kind'] != 'alt']
    alt_rows = [r for r in rows if r['kind'] == 'alt']
    w('## 3. 레버별(하룻밤, 한 주 가중)')
    w('')
    w('가운데 값, 금액은 만 원/밤. 순비용이 음수면 요금 수입이 운행비보다 큽니다. 회수율 괄호는 나쁜 쪽(운행비 높음, 요금 수입 낮음) ~ 좋은 쪽.')
    w('')
    tbl_main(w, lv_rows, '레버')
    w('')
    w('### 범위와 1년(365밤) 값')
    w('')
    w('| 레버 | 요금 수입(낮음~높음, 만 원/밤) | 순비용(좋은 쪽~나쁜 쪽, 만 원/밤) | 1년 요금 수입(억 원) | 1년 순비용(억 원) |')
    w(sep((26, 18, 18, 12, 12)))
    for r in lv_rows:
        y = r['year_eok']
        w(f'| {short(r["name"])} | {man(r["rev"]["lo"])}~{man(r["rev"]["hi"])} | {man(r["net"]["good"])}~{man(r["net"]["bad"])} | '
          f'{y["rev"]["mid"]:.2f} | {y["net"]["mid"]:+.2f} |')
    w('')
    w('### 전환 모형에 넣지 않은 대안(가운데 값, 만 원/밤)')
    w('')
    tbl_main(w, alt_rows, '대안')
    w('')
    if o.get('bundles'):
        w('### 묶음(`몫바꾸기_다리.md` 3절과 같은 묶음)')
        w('')
        w(f'부품의 운행 대수, 차량, 거리를 더해 같은 단가로 셈. 이동 1건당 운행비 = 하룻밤 운행비 ÷ 밤 전체(23~05시) 옮겨 오는 이동'
          f'(분담률 산정 시간대 이동 × {KT:.3f}, 가운데 값: 분자와 분모의 시간대를 맞춤).')
        w('')
        w('| 묶음 | +차량, 거리 | 운행비(낮음, 가운데, 높음, 만 원/밤) | 1년 운행비(가운데, 억 원) | 요금 수입(만 원/밤) | 이동 1건당 운행비(원, 23~05시) | 전환 모형 끝(낮음 / 가운데 / 높음) |')
        w(sep((26, 13, 16, 9, 8, 9, 15)))
        for b in o['bundles']:
            c, t, af = b['cost'], b['trips']['mid'], b['after']
            w(f'| {b["name"].split(":")[0]}: {b["name"].split(":", 1)[1].strip()} | {vk(b)} | {man(c["lo"])}, {man(c["mid"])}, {man(c["hi"])} | '
              f'{b["year_eok"]["cost"]["mid"]:.1f} | {man(b["rev"]["mid"])} | {b["cost_per_trip"]["mid"]:,.0f} | '
              f'{af["lo"]:.2f}% / {af["mid"]:.2f}% / {af["hi"]:.2f}% |')
        w('')
    w('### 시간 단가 셈과 견줌(운행비가 느는 것만, 만 원/밤)')
    w('')
    tbl_cmp(w, lv_rows + alt_rows, '레버 및 대안')
    w('')
    w('## 4. 비용 곡선: 운행을 늘린 만큼')
    w('')
    w('공동 탐색(운행 늘린 안 위에서 시간표와 거점 기다리기를 함께 찾은 안, `jointgcc1_add…`)과 시간표만 늘린 안(`add…`). 공동 탐색은 현행 대비, '
      '시간표만은 시간표만 안 대비입니다. 가운데 값, 금액은 만 원/밤.')
    w('')
    tbl_main(w, curve, '안')
    w('')
    w('### 시간 단가 셈과 견줌(만 원/밤)')
    w('')
    tbl_cmp(w, curve, '안')
    w('')
    w('## 5. 셈과 바탕 숫자')
    w('')
    fp = o['fare_parts']
    sh = R['share']
    w('### 승차 1건당 요금 수입')
    w('')
    w('| | 낮음 | 가운데 | 높음 |')
    w('|---|---:|---:|---:|')
    w(f'| 유형 비율로 낸 요금(원) | {fp["pay"]:,.0f} | {fp["pay"]:,.0f} | {fp["full"]:,.0f} |')
    w(f'| 정기권(기후동행카드) 비율 | {fp["pass"]["lo"] * 100:.1f}% | {fp["pass"]["mid"] * 100:.1f}% | {fp["pass"]["hi"] * 100:.1f}% |')
    w(f'| 갈아탄 승차 비율(0원) | {fp["xfer"]["share"] * 100:.1f}% | {fp["xfer"]["share"] * 100:.1f}% | {fp["xfer"]["share"] * 100:.1f}% |')
    w(f'| **승차 1건당 요금 수입(원)** | **{F["lo"]:,.0f}** | **{F["mid"]:,.0f}** | **{F["hi"]:,.0f}** |')
    w('')
    w(f'- 요금: 심야버스 교통카드 일반 {FARE["일반인"]:,}, 청소년 {FARE["청소년"]:,}, 어린이 {FARE["어린이"]:,}원(2023.8.12부터, 2025.7 요금표도 같음).')
    w('- 이용자 유형 비율(N버스 14개 노선 23~05시 승차, ' + f'{R["from"]}~{R["to"]} {R["days"]}일): '
      + ', '.join(f'{k} {v * 100:.2f}%' for k, v in sorted(sh.items(), key=lambda kv: -kv[1])) + '. 우대는 낮음과 가운데 0원, 높음은 일반 요금.')
    w(f'- 정기권 비율: 가운데는 서울시 발표(2024년 9월, 하루 평균 이용자 {PASS_USERS_2409:,}명 ÷ 서울 대중교통 이용자 {TRANSIT_USERS_2409:,}명), 낮음은 '
      f'2026년 1월 기사의 하루 {PASS_USERS_2601:,}명을 같은 분모로 나눈 값. 정기권 이용자는 더 타도 요금이 늘지 않습니다.')
    w(f'- 갈아탄 승차 비율: STCIS {fp["xfer"]["date"]} 서울 {fp["xfer"]["gu"]}개 구 01~04시 환승통행 ÷ 전수단통행(발생 {fp["xfer"]["share"] * 100:.1f}%, '
      f'도착 기준 {fp["xfer"]["share_arr"] * 100:.1f}%). 10km를 넘을 때 5km마다 붙는 100원은 넣지 않았습니다(작게 잡음).')
    w('')
    w('### 차 1대 하룻밤 운행비')
    w('')
    km = o['per_vehicle_km']
    w('| 항목 | 낮음 | 가운데 | 높음 | 셈 |')
    w('|' + '-' * 14 + '|' + '|'.join('-' * 8 + ':' for _ in range(3)) + '|' + '-' * 40 + '|')
    w(f'| 운전직(밤 한 교대) | {U["shift"]:,.0f} | {U["shift"]:,.0f} | {U["shift"]:,.0f} | 표11 운전직 인건비(급여, 퇴직, 4대보험, 기타복리) '
      f'{U["drv_day"]:,.0f}원 ÷ 하루 두 교대 |')
    w(f'| 밤 및 휴일 가산 | 0 | 0 | {U["extra"]:,.0f} | 밤 근무 {NIGHT_H_SHIFT}시간 모두 야간 가산(표16 급여에는 {NIGHT_H_STD}시간만) + 휴일전날 '
      f'00~05시 휴일근로 가산, 한 주 가중 |')
    w(f'| 거리({km:.0f}km) | {km * U["km_cost"]:,.0f} | {km * U["km_cost"]:,.0f} | {km * U["km_cost"]:,.0f} | km당 연료 {U["fuel_km"]:.0f} + '
      f'타이어 {TIRE_KM} + 정비 {MAINT_KM}원 |')
    w(f'| 보유비 | 0 | {U["own"]:,.0f} | {U["own"]:,.0f} | 표11 보유비 {U["own_day"]:,.0f}원 − 정비비 {U["maint_day"]:,.0f}원(거리에 들어 있음) |')
    w(f'| **합계** | **{vn["lo"]:,.0f}** | **{vn["mid"]:,.0f}** | **{vn["hi"]:,.0f}** | |')
    w('')
    w('- 낮음은 예비차나 낮 차량을 밤에 쓰는 경우(보유비 0), 가운데는 새 차를 인가하는 경우입니다.')
    w(f'- 연료비 km당: 표11 하루 연료비 {U["fuel_day"]:,.0f}원 ÷ 표준 하루 거리 {U["km_day"]:.0f}km(하루 타이어비 {U["tire_day"]:,.0f}원 ÷ km당 '
      f'{TIRE_KM}원). 표준연비와 CNG 단가는 지침에 숫자가 없어 이렇게 냈습니다.')
    w(f'- 시급 {U["wage"]:,}원(표16), 4대보험 {U["ins"] * 100:.2f}%(표11 법정복리 ÷ 급여), 퇴직 1/12.')
    w(f'- 지침을 그대로 적용해 N버스 1대 하룻밤을 대당 1일 표준원가({U["std_day"]:,.0f}원)로 정산한다면 운행비는 이보다 큽니다. 이때 지금 N버스 회수율은 '
      f'{pct(A["rec_std"])}입니다. N버스 운전직의 정산 단가는 공개 지침에 따로 없어 확인하지 못했습니다.')
    w('')
    w('### 늘어난 차량, 운행 대수, 거리')
    w('')
    rr_ = o.get('rest_rule', {}).get('rule', 'FIXED10')
    w(f'- 시나리오 시간표(구간 시간 중앙값)로 운행마다 출발 시각과 도착 시각을 내고, 같은 출발점으로 돌아와 '
      + ('10분' if rr_ == 'FIXED10' else f'휴식 규칙 {rr_}({rfc.REST_RULES[rr_]})의 쉼') + ' 뒤 다음 운행을 할 수 있다고 보고 '
      f'최소 차량 수를 셌습니다. 현행은 노선마다 실제 운행 대수와 같습니다(10분 쉼으로 센 합 {o["n_vehicles"]}대).'
      + ('' if rr_ == 'FIXED10' else ' 기준 안(현행, 시간표만)의 차량은 10분 쉼으로 센 대수(인가 차량, rest_law_fix가 맞추는 상한)로 둡니다.'))
    w('- 운행 대수 = 노선별 늘어난 운행 수 ÷ 현행 차 1대당 운행 수(N30만 2번, 나머지는 1번): 정산지침의 적용운행대수와 같은 셈입니다.')
    w(f'- 거리 = 운행 수 × 노선 한 바퀴 길이. 현행 하룻밤 {ck["km_base"]:,.0f}km, 차 1대 {km:.1f}km, 계획 운행 {ck["plan_base"]:.1f}버스×시간'
      f'(평균 {ck["km_base"] / ck["plan_base"]:.1f}km/h). R2는 늘린 차 수 × 현행 차 1대 하룻밤 거리입니다.')
    w(f'- 확인: 운행 +40시간은 계획 {ck["plan_add40_tt"]:.2f}버스×시간, 평가기 {ck["eval_add40_tt"]:.2f}버스×시간.')
    w('')
    w('### 시간 단가 셈의 1시간 운행비(비교용)')
    w('')
    w(f'- 낮음과 가운데 {C["lo"]:,.0f}원: 운전직 시급 × 2.0(연장, 야간 가산) × (4대보험 + 퇴직) + 연료와 타이어 ÷ 18시간. 높음 {C["hi"]:,.0f}원: '
      f'휴일 가산과 보유비 ÷ 18시간을 더함. 차 1대 하룻밤 {o["per_vehicle_hours"]:.2f}시간이면 {man(o["per_vehicle_hours"] * C["mid"])}만 원입니다.')
    w('')
    w('### 늘어난 승차로 바꾸는 배율')
    w('')
    w(f'- 전환 모형의 이동은 분담률 산정 시간대({o["window"]})의 N버스 통행(카드 승차 ÷ 통행 1건당 승차 {R.get("bpt", 1.0):.3f}) 하루 평균 {R["use"]:,.0f}건에 레버의 비율을 곱한 값입니다. '
      f'같은 비율이 밤 전체(23~05시) 승차 {R["per_night"]:,.0f}건에 걸린다고 보고 배율 {R["k"]["served"]:.3f}(= {R["per_night"]:,.0f} ÷ {R["use"]:,.0f}, '
      f'곧 통행 → 승차 {R.get("bpt", 1.0):.3f} × 밤 전체 ÷ 분담률 산정 시간대 {R.get("kt", 1.0):.3f})을 곱해 늘어난 승차와 요금 수입을 셉니다(새 노선 R2도 같음). '
      f'이동 1건당 비용은 밤 전체 이동(분담률 산정 시간대 이동 × {R.get("kt", 1.0):.3f})으로 나눕니다.')
    w('')
    w('## 6. 넣지 않은 것과 읽을 때')
    w('')
    w('- 순비용은 서울시 쪽 기준입니다. 준공영제에서 요금은 운송수입금 공동관리로 모이고 시가 모자란 원가를 메우므로, 요금 수입은 시 재정 부담을 줄입니다.')
    w('- 늘어난 승차는 연구 문헌 탄력성으로 바꾼 추정입니다(관측 아님). 새 운행의 수요는 자리 잡는 데 시간이 걸려 첫해 요금 수입은 이보다 작을 수 '
      '있습니다. 시범 운영에서 교통카드 승차로 바로 잴 수 있습니다.')
    w('- 다른 대중교통에서 옮겨 온 승객의 요금은 시 전체로는 새 수입이 아닙니다. 전환 모형은 대중교통 이동 전체의 증가분을 세므로 대체로 빠져 있습니다.')
    w('- N버스 기사의 실제 근무 시간, 임금 협약과 노선별 대당 운행 가능 횟수는 공개 자료로 확인하지 못했습니다(높음은 밤 근무 전체 가산을 넣은 값).')
    w('- 막차계산기와 콘솔의 개발비와 운영비, 거리 추가 요금, 현금 승차는 넣지 않았습니다. 레버끼리 겹치는 효과는 빼지 않았습니다(전환 모형과 같음).')
    w('')
    w('## 7. 출처')
    w('')
    for v in o['sources'].values():
        w(f'- {v}')
    w('')
    with open(OUT_MD, 'w', encoding='utf-8', newline='\r\n') as f:
        f.write('\n'.join(L))


def draw_png(o):
    import logging
    import matplotlib
    matplotlib.use('Agg')
    logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    for fn in ('malgun.ttf', 'malgunbd.ttf'):
        p = os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', fn)
        if os.path.exists(p):
            fm.fontManager.addfont(p)
    plt.rcParams['font.family'] = ['Malgun Gothic', 'Noto Sans KR', 'sans-serif']
    plt.rcParams['axes.unicode_minus'] = False
    C_COST, C_REV, INK, MUTE, OLDC = '#f47230', '#257de0', '#191919', '#666666', '#8c8c8c'
    cc = sorted([r for r in o['curve'] if r['kind'] == 'cc'], key=lambda r: r['bus_hours'])
    x = np.array([r['bus_hours'] for r in cc])
    g = lambda key, lv: np.array([r[key][lv] / 1e4 for r in cc])
    fig, ax = plt.subplots(figsize=(10.5, 5.6), dpi=200)
    ymax = max(g('cost', 'hi').max(), g('rev', 'hi').max()) * 1.1
    ax.fill_between(x, g('cost', 'lo'), g('cost', 'hi'), color=C_COST, alpha=0.13, lw=0)
    ax.fill_between(x, g('rev', 'lo'), g('rev', 'hi'), color=C_REV, alpha=0.13, lw=0)
    ax.plot(x, g('cost_h', 'mid'), color=OLDC, lw=1.4, ls=(0, (1.5, 2.5)), zorder=2)
    ax.plot(x, g('cost', 'mid'), color=C_COST, lw=2, marker='o', ms=8, mec='white', mew=2, zorder=3)
    ax.plot(x, g('rev', 'mid'), color=C_REV, lw=2, marker='o', ms=8, mec='white', mew=2, zorder=3)
    xe = x[-1] + 3
    ax.text(xe, g('cost', 'mid')[-1], '운행비\n(띠 = 낮음~높음)', color=INK, va='center', fontsize=10, fontweight='bold')
    ax.text(xe, g('cost_h', 'mid')[-1], '시간 단가 운행비\n(비교용, 점선)', color=MUTE, va='bottom', fontsize=8.5)
    ax.text(xe, g('rev', 'mid')[-1], '늘어난 요금 수입\n(띠 = 낮음~높음)', color=INK, va='top', fontsize=10, fontweight='bold')
    for r in cc:
        rc = r['recovery']['mid']
        if rc is not None:
            ax.text(r['bus_hours'], r['cost']['hi'] / 1e4 + ymax * 0.02, f'회수 {rc * 100:.0f}%', ha='center', va='bottom', color=INK, fontsize=8.5,
                    bbox={'boxstyle': 'round,pad=0.15', 'fc': 'white', 'ec': 'none', 'alpha': 0.85})
    ax.set_xlim(-6, x[-1] + 46)
    ax.set_ylim(0, ymax)
    ax.set_xlabel('하룻밤 늘린 버스×시간(현행 대비, 공동 탐색 안)', color=INK)
    ax.set_ylabel('만 원 / 밤', color=INK)
    ax.grid(axis='y', color='#e6e6e6', lw=0.6)
    ax.set_axisbelow(True)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'):
        ax.spines[s].set_color('#bdbdbd')
    ax.tick_params(colors=MUTE)
    ax.set_title('운행을 늘린 만큼의 하룻밤 운행비(표준운송원가 정산 방식)와 늘어난 요금 수입', fontsize=12, color=INK, loc='left')
    vn = o['unit_cost']['veh_night']
    fig.text(0.01, 0.01, f'늘어난 승차는 연구 문헌 탄력성 추정(관측 아님), 승차 1건당 요금 수입 {o["fare"]["mid"]:,.0f}원(가운데), 차 1대 하룻밤 운행비 '
             f'{vn["lo"] / 1e4:.0f}~{vn["hi"] / 1e4:.0f}만 원, 생활이동 OD 출처: 서울특별시·KT, 서울시 통신데이터, 만든 시각 {o["made"]}',
             fontsize=7.5, color=MUTE)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT_PNG)
    plt.close(fig)


if __name__ == '__main__':
    main()
