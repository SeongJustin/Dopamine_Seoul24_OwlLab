# -*- coding: utf-8 -*-
"""분담률 환산: 최적화 효과(분)를 01~04시 대중교통 분담률(%p)으로
무엇을: 시간표, 거점 기다리기, 운행 늘리기, 새 노선 R2 v2, 막차계산기의 효과를 연구 문헌의 수요 탄력성 범위(낮음, 가운데 및 높음)로
'대중교통으로 옮겨 오는 하룻밤 이동 수'와 '01~04시 대중교통 분담률(%p)'으로 바꾸고, 현재 분담률에서 전환 후 분담률까지의 단계 그림을 그림.
--target을 주면 그 분담률까지 남는 차이(이 스크립트가 계산하지 않은 부분)도 따로 셈(주지 않으면 셈하지 않음).

읽는 것(모두 결과 파일):
  02_가공데이터/심야수요_공백/요약.csv: 수단별 밤 평균 이동(500m, 정상 달, 120분 이하 및 2km 이상)
  04_실행파일_메모/결과메모/2단계_최적화_운행일/joint_validate_*.csv: 시간표 + 거점 기다리기(차량 그대로) 안 가운데 J_user가 가장 작은 것
  04_실행파일_메모/결과메모/2단계_최적화_운행일/eval_v6_<밤>_k0.25.csv: 시간표만, 운행 +40시간 및 목표 우선 확장(약 +200시간)
  02_가공데이터/2단계_노선재설계/out/eval5_op_p2/metrics.csv: 새 노선 R2 v2(기본 설정, final 및 예산별) 일반화 시간 감소율
  01_원천데이터/국토부_교통카드/국토부_경유정류장이용량_N노선_*.csv: N버스 카드 승차(처음 한 번 → 02_가공데이터/비용_운영/N버스_밤승차_시간대.csv)
나오는 것(같은 이름의 앞 결과는 _이전판/몫바꾸기_이전판/으로 옮겨 둠):
  03_결과물/3단계_막차계산기/data/share_bridge.json  (콘솔 '수단분담률' 탭)
  04_실행파일_메모/결과메모/2단계_최적화/몫바꾸기_다리.md 및 몫바꾸기_다리그림.png
돌리기(numpy, pandas 및 matplotlib): PYTHONUTF8=1 python scripts/opt2/share_bridge.py [--target <분담률 %>] [--r2-budget 10] [--window 01~04시]

셈(레버마다 낮음, 가운데 및 높음 세 값, 합의 범위는 레버끼리 같은 쪽으로 움직인다고 보고 그대로 더함: 넓게 잡은 범위):
  기다림이 줄어드는 레버  r = ε × (줄어든 기다림 / 현재 기다림). 기다림은 직결 이동이면 첫 기다림, 환승 1회 이동이면 첫 기다림 + 갈아탈 때 기다림
                          + 시뮬레이터에서 막차 놓침(stranded)이 줄어든 사람 수는 그대로 더함
  새 노선 R2 v2           r = ε_GC × (일반화 시간 감소율)
  막차계산기              r = 실시간 도착 정보 효과(유사 사례)
  옮겨 오는 이동 = r × 현재 N버스 이용(분담률 산정 시간대의 카드 승차 하루 평균: 기다림 레버는 OD의 직결과 환승 1회 비율로 나눔)
  분담률(%p) = 옮겨 오는 이동 / 모든 수단 이동 × 100 (늘어난 만큼 차량 및 택시에서 옮겨 온다고 봄)
  탄력성은 그 서비스를 현재 쓰는 사람에게 곱함: 01~04시 OD 대중교통 이동은 04시대 일반버스 첫차 및 01시 지하철 막차 이용분이 들어 있어
  N버스 승차의 2배가 넘으므로 레버의 바탕으로 쓰지 않음(분담률의 분모 및 현재 분담률에만 씀).
묶음: 레버 및 대안을 합친 세 묶음(BUNDLES)의 전환 후 분담률도 같이 냄. 비용은 fare_offset.py가 같은 묶음으로 셈.
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.environ.get('PROJ') or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
P_SUM = os.path.join(ROOT, '02_가공데이터', '심야수요_공백', '요약.csv')
D_OPR = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
D_SCEN = os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일')
P_R2 = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계', 'out', 'eval5_op_p2', 'metrics.csv')
P_R2DEC = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계', 'out', 'eval5_op_p2', 'sens', 'decide_final.json')
OUT_JSON = os.path.join(ROOT, '03_결과물', '3단계_막차계산기', 'data', 'share_bridge.json')
OUT_DIR = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화')
OUT_MD = os.path.join(OUT_DIR, '몫바꾸기_다리.md')
OUT_PNG = os.path.join(OUT_DIR, '몫바꾸기_다리그림.png')
OLD = os.path.join(ROOT, '_이전판', '몫바꾸기_이전판')
D_CARD = os.path.join(ROOT, '01_원천데이터', '국토부_교통카드')
P_HOUR = os.path.join(ROOT, '02_가공데이터', '비용_운영', 'N버스_밤승차_시간대.csv')
CARD_FROM, CARD_TO = '20251101', '20261031'          # 최근 1년(fare_offset.py와 같게)
# 셈 방식
# (1) 카드 '승차'를 '통행'으로: 갈아타면 승차가 두 번 잡히므로 STCIS 01~04시 환승 통행 비율 x로 승차 ÷ (1 + x) = 통행(fare_offset.py와 같은 파일)
P_STCIS = os.path.join(ROOT, '01_원천데이터', 'STCIS', 'STCIS_시군구_시간대_환승통행·수단통행_20261114.csv')
# (2) 레버 1은 최종 안으로 고정(--auto-best면 joint_validate 안 가운데 J_user가 가장 작은 것을 스스로 고름)
#     변화량 = 최종 안 시간표(scen_grid_final_big2_*_nights.csv, 8,000밤, ds 1.0의 안 − 현행) + 거점 기다리기(hold_holdout R1 − none), k 0.25 및 0.5 평균
FINAL = {
    '평일': {'tag': 'jointgms10p15s16_optx_law_rb_final_wd', 'nights': 'scen_grid_final_big2_wd_nights.csv',
             'hold': {0.25: 'hold_holdout_goal_평일_goal_평일_cem_warm_st_base+nov+dlnn_s2_h5_on_jointgms10p15s16_optx_law_rb_final_wd_k0.25_n3200_s71000_diff.csv',
                      0.5: 'hold_holdout_goal_평일_goal_평일_cem_warm_st_base+nov+dlnn_s2_h5_on_jointgms10p15s16_optx_law_rb_final_wd_k0.5_n1600_s71000_diff.csv'}},
    '휴일전날': {'tag': 'jointgms10p15s16_optx_law', 'nights': 'scen_grid_final_big2_he_nights.csv',
              'hold': {0.25: 'hold_holdout_goal_휴일전날_goal_휴일전날_cem_warm_st_base+nov+dlnn_s1_h5_on_jointgms10p15s16_optx_law_k0.25_n3200_s71000_diff.csv',
                       0.5: 'hold_holdout_goal_휴일전날_goal_휴일전날_cem_warm_st_base+nov+dlnn_s1_h5_on_jointgms10p15s16_optx_law_k0.5_n1600_s71000_diff.csv'}},
}
KS_FINAL = (0.25, 0.5)
# (3) 새 노선 R2: 이득의 대부분이 '현재 N버스로 못 가는 OD'에서 나오므로 대상을 나눠 탄력성을 곱함(scripts/check/r2_retarget.py가 만든 표)
#     현재 이어진 OD의 일반화 시간 변화율 × 현재 N버스 통행 + 새로 이어지는 OD의 변화율 × 그 OD의 대중교통 이동(01~03시 → 분담률 산정 시간대로 늘림)
P_R2T = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계', 'out', 'eval5_op_p2', 'r2_target.json')
NIGHT_H = ('23', '00', '01', '02', '03', '04', '05')

NIGHTS = {'휴일전날': 2.0, '평일': 5.0}            # 한 주 가중(R2 rr_eval5.py와 같게)
LV = ('lo', 'mid', 'hi')

# 연구 문헌 값(바꾸면 여기만)
SRC = {
    'paulley2006': 'Paulley, N., Balcombe, R., Mackett, R. 외 (2006). The demand for public transport: The effects of fares, quality of service, '
                   'income and car ownership. Transport Policy 13(4), 295-306. (TRL593 Balcombe 외 2004의 요약)',
    'brakewood2015': 'Brakewood, C., Macfarlane, G. S., Watkins, K. (2015). The impact of real-time information on bus ridership in New York City. '
                     'Transportation Research Part C 53, 59-75.',
    'tang2012': 'Tang, L., Thakuriah, P. (2012). Ridership effects of real-time bus information system: A case study in the City of Chicago. '
                'Transportation Research Part C 22, 146-161.',
    'wardman2026': 'Wardman, M., Murphy, P., Ojeda-Cabral, M. 외 (2026). Value of time multipliers for walk time, wait time, service headway, '
                   'displacement time, reliability and congested travel time: review and meta-analysis of worldwide evidence. '
                   'Transportation Research Part A 207, 104925.',
}
EPS_W = {'lo': 0.38, 'mid': 0.64, 'hi': 1.0}
EPS_W_NOTE = {'lo': '버스 수요의 운행 km 탄력성(단기) 0.38: Paulley 외 2006, 3.3절 표 4',
              'mid': '버스 수요의 기다림 시간 탄력성 −0.64(평균): Preston과 James 2000, Paulley 외 2006 3.3절에서 다시 인용',
              'hi': '운행 시간(버스×시간) 탄력성 약 +1.0: Pratt 외 2000, Paulley 외 2006 3.3절에서 다시 인용'}
EPS_SVC = {'lo': 0.38, 'mid': 0.66, 'hi': 1.0}           # 교차 확인용 운행량 탄력성: 운행 km 단기 및 장기(Paulley 외 2006 표 4), 운행 시간(Pratt 외 2000)
EPS_GC = {'lo': 0.4, 'mid': 1.05, 'hi': 1.7}
EPS_GC_NOTE = '버스 일반화 비용 탄력성 −0.4 ~ −1.7: Halcrow Fox 외 1993, Paulley 외 2006 3.4절에서 다시 인용(가운데는 두 끝의 가운데)'
RTI = {'lo': 0.0, 'mid': 0.017, 'hi': 0.022}
RTI_NOTE = ('실시간 도착 정보: 뉴욕 평일 노선 승객 +1.7%(중앙값, Brakewood 외 2015), 시카고 +1.8~2.2%(Tang과 Thakuriah 2012, 2차 요약 수치). '
            '낮음 0 = 막차계산기를 쓰는 사람이 거의 없을 때')
WAIT_W_NOTE = ('기다림, 걷기 1분의 무게: 1.5~1.75(Wardman 외 2026), 버스 기다림 1.6(Wardman 2001, Paulley 외 2006 3.3절). '
               'R2 v2의 일반화 시간은 1.5를 써서 이 범위의 낮은 끝')


def backup(p):
    if os.path.exists(p):
        os.makedirs(OLD, exist_ok=True)
        b, e = os.path.splitext(os.path.basename(p))
        shutil.move(p, os.path.join(OLD, f'{b}_{time.strftime("%Y%m%d_%H%M%S", time.localtime(os.path.getmtime(p)))}{e}'))


def wk(d):
    """밤 유형별 값 → 한 주 가중 평균"""
    return sum(NIGHTS[n] * d[n] for n in NIGHTS) / sum(NIGHTS.values())


def nbus_rides(window, remake=False):
    """N버스 카드 승차(최근 1년, 날마다) 시간대별 하루 평균 → 분담률 산정 시간대(예: 01~04시)와 밤 전체(23~05시) 합.
    원자료는 한 번만 읽고 날짜 및 시간대별 합만 남김(P_HOUR)"""
    if remake or not os.path.exists(P_HOUR):
        rows = []
        for f in sorted(glob.glob(os.path.join(D_CARD, '국토부_경유정류장이용량_N노선_*.csv'))):
            d8 = os.path.basename(f)[-12:-4]
            if not (CARD_FROM <= d8 <= CARD_TO):
                continue
            x = pd.read_csv(f, dtype={'tzon': str}, usecols=['tzon', 'ride_nope'])
            rows += [{'date': d8, 'tzon': k, 'ride': int(v)} for k, v in x.groupby('tzon')['ride_nope'].sum().items()]
        if not rows:
            sys.exit(f'[ERROR] {D_CARD}에 {CARD_FROM}~{CARD_TO} 카드 자료가 없음')
        os.makedirs(os.path.dirname(P_HOUR), exist_ok=True)
        pd.DataFrame(rows).to_csv(P_HOUR, index=False, encoding='utf-8-sig')
    d = pd.read_csv(P_HOUR, dtype={'date': str, 'tzon': str})
    d['tzon'] = d['tzon'].str.zfill(2)
    days = d['date'].nunique()
    if days < 300:
        print(f'[경고] 카드 자료 날 수가 {days}일: 1년이 다 차지 않음')
    h0, h1 = (int(x) for x in re.findall(r'\d+', window)[:2])
    per = lambda hs: float(d.loc[d['tzon'].isin(hs), 'ride'].sum()) / days
    return {'days': int(days), 'from': d['date'].min(), 'to': d['date'].max(),
            'window': per({f'{h:02d}' for h in range(h0, h1 + 1)}), 'night': per(set(NIGHT_H)), 'w0103': per({'01', '02', '03'})}


def stcis_xfer():
    """STCIS 01~04시 환승 통행 비율(서울 25개 구 합) → 통행 1건당 승차 수 bpt = 1 + 비율(환승 1번으로 봄)"""
    s = pd.read_csv(P_STCIS, encoding='utf-8-sig')
    s = s[s['시간대'] != '전체'].copy()
    s['h'] = s['시간대'].astype(int)
    q = s[s['h'].between(1, 4)]
    x = float(q['환승통행_발생'].sum() / q['전수단통행_발생'].sum())
    return {'date': str(s['일자'].iloc[0]), 'share': x, 'bpt': 1.0 + x}


def final_joint():
    """레버 1 = 최종 안(FINAL) 고정: 시간표(big2 8,000밤) + 거점 기다리기(hold_holdout R1 − none), k 0.25 및 0.5 평균"""
    out = {}
    for nt, f in FINAL.items():
        n = pd.read_csv(os.path.join(D_OPR, f['nights']))
        n = n[n['ds'] == 1.0]
        rows = []
        for k in KS_FINAL:
            b = n[(n['k'] == k) & (n['name'] == 'base')]
            p = n[(n['k'] == k) & (n['name'] == 'pl_' + f['tag'])]
            if b.empty or p.empty or len(b) != len(p):
                sys.exit(f'[ERROR] {nt} k{k}: big2 nights 행이 없음/다름 ({len(b)} vs {len(p)})')
            h = pd.read_csv(os.path.join(D_OPR, f['hold'][k]))
            h = h[(h['안'] == 'R1') & (h['기준'] == 'none')].iloc[0]
            r = {'W1': b['mean_wait'].mean(), 'Wx': b['xfer_mean_wait'].mean(), 'St0': b['stranded'].mean(),
                 'dJ': p['J_user'].mean() - b['J_user'].mean() + float(h['d_J_user']),
                 'dW1': p['mean_wait'].mean() - b['mean_wait'].mean() + float(h['d_mean_wait']),
                 'dWx': p['xfer_mean_wait'].mean() - b['xfer_mean_wait'].mean() + float(h['d_xfer_mean_wait']),
                 'dSt': p['stranded'].mean() - b['stranded'].mean() + float(h['d_stranded']), 'hold_bus_min': float(h['d_hold_bus_min'])}
            rows.append(r)
        m = lambda c: float(sum(r[c] for r in rows) / len(rows))
        out[nt] = {'tag': f['tag'], 'runs': n_runs(nt, f['tag']), 'runs0': n_runs(nt, 'base'), 'k': list(KS_FINAL),
                   'dJ': m('dJ'), 'dW1': m('dW1'), 'dWx': m('dWx'), 'dSt': m('dSt'), 'W1': m('W1'), 'Wx': m('Wx'), 'St0': m('St0'),
                   'made': '최종 안(8,000밤) + 거점 기다리기 R1', 'hold_bus_min': m('hold_bus_min')}
    return out


def r2_target(budget):
    """r2_target.json의 예산 하나 → 한 주 가중 값(없으면 None: 근사 셈으로)"""
    if not os.path.exists(P_R2T):
        return None
    t = json.load(open(P_R2T, encoding='utf-8'))['budgets'].get(str(int(budget)))
    return None if t is None else t['wk']


def r2_trips(M, r, t, eps):
    """새 노선 레버의 옮겨 오는 이동(낮음, 가운데 및 높음). t = r2_target 값(None이면 근사 셈: 전체 일반화 시간 감소율 × 현재 N버스 통행)"""
    if t is None:
        return {lv: eps[lv] * r['gain_pct'] / 100.0 * M['use'] for lv in LV}, None
    win = M['rides']['window'] / M['rides']['w0103']                      # 01~03시 → 분담률 산정 시간대(01~04시) 카드 승차 비
    a = t['pct_srv_T'] / 100.0 * M['use']                                  # 현재 N버스로 가는 OD: 현재 통행에
    b = t['pct_new_T'] / 100.0 * t['newconn_T'] * win                      # 새로 이어지는 OD: 그 OD의 대중교통 이동에
    return ({lv: eps[lv] * (a + b) for lv in LV},
            {'srv_pct': t['pct_srv_T'], 'srv_base': M['use'], 'new_pct': t['pct_new_T'], 'new_T_0103': t['newconn_T'], 'win': win,
             'new_C_0103': t['newconn_C'], 'cross_shift_0103': t['cross_shift'], 'share_gain_new': t['share_gain_new']})


def base_market(window):
    s = pd.read_csv(P_SUM)
    q = s[(s['정류소기준'] == '500m') & (s['달구분'] == '정상') & (s['이동시간'] == '120분이하') & (s['시간'] == window)].set_index('수단')
    need = ['모든 수단', '대중교통']
    if any(n not in q.index for n in need):
        sys.exit(f'[ERROR] 요약.csv에 {window} 줄이 없음: {q.index.tolist()}')
    allm, tr = q.loc['모든 수단'], q.loc['대중교통']
    T = float(tr['밤평균이동(2km이상)'])
    seg = {k: T * float(tr[c]) / 100.0 for k, c in (('dir', '직결(%)'), ('x1', '환승1회(%)'), ('none', '정류소없음(%)'), ('other', '그밖(%)'))}
    rides = nbus_rides(window)
    xf = stcis_xfer()
    use_b = rides['window']                     # 카드 승차(갈아타면 두 번)
    use = use_b / xf['bpt']                     # 통행: 탄력성은 이 값에 곱함
    served = seg['dir'] + seg['x1']
    return {'window': window, 'all': float(allm['밤평균이동(2km이상)']), 'T': T, 'seg': seg, 'use': use, 'use_b': use_b, 'bpt': xf['bpt'],
            'xfer': xf, 'rides': rides, 'p_x1': seg['x1'] / served,
            'use_seg': {'dir': use * seg['dir'] / served, 'x1': use * seg['x1'] / served},
            'car': float(q.loc['차량(택시 포함)', '밤평균이동(2km이상)']) if '차량(택시 포함)' in q.index else None}


def n_runs(nt, tag):
    """시나리오의 운행 수(차량 그대로인지 가림: 목표 우선 안은 운행이 약 190으로 늚)"""
    p = os.path.join(D_SCEN, f'scen_v6_{tag}_{nt}.json')
    if not os.path.exists(p):
        return None
    return sum(len(v) for v in json.load(open(p, encoding='utf-8')).values())


GOAL_TAGS = {'휴일전날': 'jointgsopwe0t15_goal', '평일': 'jointgsopwe0t15_goal'}   # 대안 '목표 우선 공동 탐색': 고른 안으로 고정


def best_joint(more=False, only=None):
    """밤 유형마다 운행 수가 현행과 같은(차량 그대로, more=True면 운행이 늘어난) 안 가운데 joint_hold − base의 J_user 차이(k 평균)가 가장 작은 joint_validate 결과
    only = {밤: 안 이름}이면 그 안만 봄(고정)"""
    out = {}
    for nt in NIGHTS:
        best = None
        r0 = n_runs(nt, 'base')
        for f in glob.glob(os.path.join(D_OPR, f'joint_validate_diff_*_{nt}.csv')):
            tag = os.path.basename(f)[len('joint_validate_diff_'):-len(f'_{nt}.csv')]
            if only is not None and tag != only[nt]:
                continue
            r1 = n_runs(nt, tag)
            if r0 is None or r1 is None or (r1 <= r0 if more else r1 != r0):
                continue
            d = pd.read_csv(f)
            r = d[(d['scen'] == 'joint_hold') & (d['vs'] == 'base')]
            raw = os.path.join(D_OPR, f'joint_validate_{tag}_{nt}.csv')
            if r.empty or not os.path.exists(raw):
                continue
            b = pd.read_csv(raw)
            b = b[b['name'] == 'base']
            ks = sorted(set(r['k']) & set(b['k']))
            if not ks:
                continue
            r = r[r['k'].isin(ks)]; b = b[b['k'].isin(ks)]
            v = {'tag': tag, 'runs': r1, 'runs0': r0, 'k': ks, 'dJ': float(r['d_J_user'].mean()), 'dW1': float(r['d_mean_wait'].mean()),
                 'dWx': float(r['d_xfer_mean_wait'].mean()), 'dSt': float(r['d_stranded'].mean()),
                 'W1': float(b['mean_wait'].mean()), 'Wx': float(b['xfer_mean_wait'].mean()), 'St0': float(b['stranded'].mean()),
                 'made': time.strftime('%m/%d %H:%M', time.localtime(os.path.getmtime(f)))}
            if best is None or v['dJ'] < best['dJ']:
                best = v
        if best is None:
            sys.exit(f'[ERROR] {nt} joint_validate 결과가 없음')
        out[nt] = best
    return out


def eval_table():
    out = {}
    for nt in NIGHTS:
        f = os.path.join(D_OPR, f'eval_v6_{nt}_k0.25.csv')
        out[nt] = pd.read_csv(f, index_col=0)
    return out


def r2_metrics(budget):
    m = pd.read_csv(P_R2)
    m = m[(m['setting'] == 'base') & (m['plan'] == 'final')].set_index('budget')
    dec = json.load(open(P_R2DEC, encoding='utf-8'))
    rows = {}
    for b in m.index:
        r = m.loc[b]
        rows[float(b)] = {'budget': float(b), 'routes': r['routes'], 'veh': int(r['vehicles_new']), 'gain_pct': float(r['gain_pct']),
                          'newconn': wk({nt: float(r[f'newconn_{nt}']) for nt in NIGHTS}),
                          'lostconn': wk({nt: float(r[f'lostconn_{nt}']) for nt in NIGHTS}),
                          'board': wk({nt: float(r[f'newroute_board_{nt}']) for nt in NIGHTS}),
                          'why': dec.get(str(int(b)), {}).get('why', '')}
    if float(budget) not in rows:
        sys.exit(f'[ERROR] R2 v2 metrics에 예산 {budget}이 없음: {sorted(rows)}')
    return rows


# 묶음(이름 및 부품 id): 부품은 레버(joint, add40, r2, app)와 대안(goal_joint, add120, goal_ext 및 r2_<예산>)
BUNDLES = [('b_add120', '묶음 A: 시간표, 거점 기다리기 + 운행 +120시간 + 막차계산기', ['joint', 'add120', 'app']),
           ('b_goal_r2_10', '묶음 B: 목표 우선 공동 탐색 + 새 노선 R2 +10대 + 막차계산기', ['goal_joint', 'r2', 'app']),
           ('b_goal_r2_40', '묶음 C: 목표 우선 공동 탐색 + 새 노선 R2 +40대 + 막차계산기', ['goal_joint', 'r2_40', 'app'])]


def tt_per(EV, col, JB):
    """시간표만(tt) 안 위에 운행을 늘린 안(col)의 기다림 변화: 갈아탈 때 기다림은 재지 않아 0(작게 잡음)"""
    out = {}
    for nt in NIGHTS:
        e = EV[nt]
        out[nt] = {'dW1': float(e.loc['mean_wait', col] - e.loc['mean_wait', 'tt']), 'dWx': 0.0, 'W1': float(e.loc['mean_wait', 'base']),
                   'Wx': JB[nt]['Wx'], 'dSt': float(e.loc['stranded', col] - e.loc['stranded', 'tt'])}
    return out


def wait_lever(M, per_nt, eps):
    """per_nt[nt] = dict(dW1, dWx, W1, Wx, dSt) → 하룻밤 옮겨 오는 이동(한 주 가중)"""
    out = {}
    for lv in LV:
        t = {}
        for nt, v in per_nt.items():
            r_dir = eps[lv] * (-v['dW1'] / v['W1'])
            r_x1 = eps[lv] * (-(v['dW1'] + v['dWx']) / (v['W1'] + v['Wx']))
            t[nt] = r_dir * M['use_seg']['dir'] + r_x1 * M['use_seg']['x1'] - v['dSt']
        out[lv] = wk(t)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--target', type=float, default=None, help='(선택) 견줄 몫(%%). 주면 그 몫까지 필요한 이동 및 남는 몫을 더 냄')
    ap.add_argument('--r2-budget', type=float, default=10.0)
    ap.add_argument('--window', default='01~04시')
    ap.add_argument('--auto-best', action='store_true', help='레버 1을 최종 안 대신 joint_validate 안 가운데 J_user가 가장 작은 것으로')
    a = ap.parse_args()

    M = base_market(a.window)
    share0 = M['T'] / M['all'] * 100.0
    need = None if a.target is None else a.target / 100.0 * M['all'] - M['T']
    JB = best_joint() if a.auto_best else final_joint()
    EV = eval_table()
    R2 = r2_metrics(a.r2_budget)
    use = M['use']
    W_APPLY = (f'지금 N버스 이용({a.window} 카드 승차 하루 평균 {M["use_b"]:,.0f}건 ÷ 통행 1건당 승차 {M["bpt"]:.3f}(STCIS 환승 몫) = '
               f'{use:,.0f}통행, 직결과 환승 1회 비율로 나눔)')
    stw = lambda per: -wk({n: per[n]['dSt'] for n in NIGHTS})        # 막차 놓침이 준 기여분(탄력성과 상관없이 그대로 더하는 분)

    levers = []
    # 1) 시간표 + 거점 기다리기(차량 그대로)
    per = {nt: {k: JB[nt][k] for k in ('dW1', 'dWx', 'W1', 'Wx', 'dSt')} for nt in NIGHTS}
    if a.auto_best:
        basis1 = ('운행 수가 현행과 같은 공동 탐색 안 가운데 J_user가 가장 작은 것 ' + ', '.join(f'{n} {JB[n]["tag"]}({JB[n]["made"]})' for n in NIGHTS)
                  + ': joint_hold − 현행, 무작위 출발 흔들림 k ' + '/'.join(str(k) for k in JB['평일']['k']) + ' 평균')
    else:
        basis1 = ('최종 안(운행 수는 현행과 같음): ' + ' 및 '.join(f'{n} {JB[n]["tag"]}' for n in NIGHTS)
                  + ' 기준, 시간표(scen_grid_final_big2 8,000밤, 안 − 현행) + 거점 기다리기(hold_holdout R1 − 없음), 무작위 출발 흔들림 k '
                  + '/'.join(str(k) for k in KS_FINAL) + ' 평균')
    levers.append({'id': 'joint', 'name': '시간표, 거점 기다리기(차량 그대로)', 'trips': wait_lever(M, per, EPS_W),
                   'what': {'첫 기다림(분)': wk({n: JB[n]['dW1'] for n in NIGHTS}), '갈아탈 때 기다림(분)': wk({n: JB[n]['dWx'] for n in NIGHTS}),
                            '막차 놓침(명/밤)': wk({n: JB[n]['dSt'] for n in NIGHTS})},
                   'basis': basis1, 'eps': 'EPS_W', 'applies': W_APPLY, 'fixed': {lv: stw(per) for lv in LV}, 'stranded': stw(per)})
    # 2) 운행 +40시간(시간표만 안 위에 더한 증가분)
    per = tt_per(EV, 'add40', JB)
    bh = wk({nt: float(EV[nt].loc['bus_hours', 'add40'] - EV[nt].loc['bus_hours', 'tt']) for nt in NIGHTS})
    bh0 = wk({nt: float(EV[nt].loc['bus_hours', 'tt']) for nt in NIGHTS})
    levers.append({'id': 'add40', 'name': '운행 +40시간(하룻밤)', 'trips': wait_lever(M, per, EPS_W),
                   'what': {'첫 기다림(분)': wk({n: per[n]['dW1'] for n in NIGHTS}), '막차 놓침(명/밤)': wk({n: per[n]['dSt'] for n in NIGHTS}),
                            '버스·시간': bh},
                   'basis': 'eval_v6_(he, wd)_k0.25.csv add40 − tt(시간표만): 갈아탈 때 기다림은 재지 않아 0으로 둠(작게 잡음)',
                   'eps': 'EPS_W', 'applies': W_APPLY, 'fixed': {lv: stw(per) for lv in LV}, 'stranded': stw(per),
                   'check': {lv: EPS_SVC[lv] * bh / bh0 * use for lv in LV}})
    # 3) 새 노선 R2 v2: 현재 이어진 OD와 새로 이어지는 OD를 나눠 셈(r2_target.json)
    r2 = R2[float(a.r2_budget)]
    rt, ri = r2_trips(M, r2, r2_target(a.r2_budget), EPS_GC)
    what = {'일반화 시간 줄어든 몫(%)': r2['gain_pct'], '새 노선 승차(건/밤)': r2['board']}
    if ri:
        what |= {'지금 이어진 OD 일반화 시간(%)': -ri['srv_pct'], '새로 이어지는 OD 일반화 시간(%)': -ri['new_pct'],
                 '새로 이어지는 OD 대중교통 이동(건/밤, 01~03시)': ri['new_T_0103'], '같은 OD 차·택시 이동(건/밤, 01~03시)': ri['new_C_0103']}
        app_r2 = (f'지금 이어진 OD: 지금 N버스 통행 {use:,.0f}건 × 일반화 시간 −{ri["srv_pct"]:.2f}% / 새로 이어지는 OD: 그 OD의 대중교통 이동 '
                  f'(01~03시 {ri["new_T_0103"]:,.0f}건 × {a.window} 비 {ri["win"]:.3f}) × 일반화 시간 −{ri["new_pct"]:.1f}%')
    else:
        what['새로 N버스로 이어지는 이동(건/밤)'] = r2['newconn']
        app_r2 = f'지금 N버스 통행({use:,.0f}건)'
    levers.append({'id': 'r2', 'name': f'새 노선 R2 v2(+{r2["veh"]}대)', 'trips': rt, 'what': what,
                   'basis': f'R2 v2 기본 설정 final 예산 +{int(a.r2_budget)}대({r2["routes"]}): {r2["why"]}',
                   'eps': 'EPS_GC', 'applies': app_r2, 'r2': ri,
                   'fixed': {lv: (EPS_GC[lv] * ri['new_pct'] / 100.0 * ri['new_T_0103'] * ri['win'] if ri else 0.0) for lv in LV}})
    # 4) 막차계산기(가정: 실시간 도착 정보 사례를 빌림)
    levers.append({'id': 'app', 'name': '막차계산기(가정: 실시간 도착 정보 사례를 빌림)', 'trips': {lv: RTI[lv] * use for lv in LV},
                   'what': {}, 'basis': '가정: 실시간 도착 정보 사례(뉴욕 +1.7%, 시카고 +1.8~2.2%)를 빌려 씀. 막차계산기는 시간표와 막차 안내라 '
                                        '실시간 정보가 아님. 자체 효과는 시범 운영에서 잼',
                   'eps': 'RTI', 'applies': f'지금 N버스 통행({use:,.0f}건)', 'fixed': {lv: 0.0 for lv in LV}})
    for L in levers:
        L['pp'] = {lv: L['trips'][lv] / M['all'] * 100.0 for lv in LV}

    tot = {lv: sum(L['trips'][lv] for L in levers) for lv in LV}
    after = {lv: (M['T'] + tot[lv]) / M['all'] * 100.0 for lv in LV}
    gap = None if a.target is None else {lv: max(0.0, a.target - after[lv]) for lv in LV}

    # 민감도: 막차 놓침을 더하지 않음 / 통행 1건당 승차를 생활이동 OD 갈래(1 + 환승 1회 비율)로 / 새 이용이 모두 새로 생긴 이동
    st_all = sum(L.get('stranded', 0.0) for L in levers)
    t_nst = {lv: tot[lv] - st_all for lv in LV}
    bpt_od = 1.0 + M['p_x1']
    t_od = {lv: sum((L['trips'][lv] - L['fixed'][lv]) * M['bpt'] / bpt_od + L['fixed'][lv] for L in levers) for lv in LV}
    sens = {'stranded_added': st_all,
            'no_stranded': {'total': t_nst, 'after': {lv: (M['T'] + t_nst[lv]) / M['all'] * 100.0 for lv in LV}},
            'bpt_od': {'bpt': bpt_od, 'total': t_od, 'after': {lv: (M['T'] + t_od[lv]) / M['all'] * 100.0 for lv in LV}},
            'induced': {'after': {lv: (M['T'] + tot[lv]) / (M['all'] + tot[lv]) * 100.0 for lv in LV}},
            'boardings_no_conversion': {'total': {lv: sum((L['trips'][lv] - L['fixed'][lv]) * M['bpt'] + L['fixed'][lv] for L in levers) for lv in LV}},
            'car_pool': M['car']}
    if ri:
        sens['r2_cross_shift'] = {'trips_0103': ri['cross_shift_0103'], 'trips_window': ri['cross_shift_0103'] * ri['win'],
                                  'note': '새로 이어지는 OD의 대중교통 몫이 지금 이어진 OD만큼 오른다고 볼 때(가로 견줌)'}

    # 대안(단계 그림에는 넣지 않음)
    alts = []
    JG = best_joint(more=True, only=None if a.auto_best else GOAL_TAGS)
    pg = {nt: {k: JG[nt][k] for k in ('dW1', 'dWx', 'W1', 'Wx', 'dSt')} for nt in NIGHTS}
    tg = wait_lever(M, pg, EPS_W)
    alts.append({'id': 'goal_joint', 'name': '목표 우선 공동 탐색(운행 늘림 + 시간표, 거점 기다리기, 레버 1 · 2 대신) — '
                         + ', '.join(f'{n} {JG[n]["tag"]} 운행 {JG[n]["runs0"]}→{JG[n]["runs"]}' for n in NIGHTS),
                 'trips': tg, 'pp': {lv: tg[lv] / M['all'] * 100.0 for lv in LV}})
    for col, nm in (('add120', '운행 +120시간(시간표만 안 위, +40시간 대신)'), ('goal_ext', '운행 약 +200시간(목표 우선 확장, +40시간 대신)')):
        per = tt_per(EV, col, JB)
        t = wait_lever(M, per, EPS_W)
        alts.append({'id': col, 'name': nm, 'bus_hours': wk({nt: float(EV[nt].loc['bus_hours', col] - EV[nt].loc['bus_hours', 'tt']) for nt in NIGHTS}),
                     'dW1': wk({n: per[n]['dW1'] for n in NIGHTS}), 'trips': t, 'pp': {lv: t[lv] / M['all'] * 100.0 for lv in LV}})
    for b, r in sorted(R2.items()):
        if b in (0.0, float(a.r2_budget)):
            continue
        t, _ = r2_trips(M, r, r2_target(b), EPS_GC)
        alts.append({'id': f'r2_{int(b)}', 'name': f'새 노선 R2 v2 +{r["veh"]}대(+{int(a.r2_budget)}대 대신)', 'gain_pct': r['gain_pct'], 'trips': t,
                     'pp': {lv: t[lv] / M['all'] * 100.0 for lv in LV}})

    # 묶음(레버 및 대안을 합침: 겹치는 부분은 빼지 않음)
    part = {L['id']: L for L in levers} | {x['id']: x for x in alts}
    bundles = []
    for bid, nm, ids in BUNDLES:
        if any(i not in part for i in ids):
            print(f'[건너뜀] 묶음 {bid}: 없는 부품 {[i for i in ids if i not in part]}')
            continue
        t = {lv: sum(part[i]['trips'][lv] for i in ids) for lv in LV}
        bundles.append({'id': bid, 'name': nm, 'parts': ids, 'trips': t, 'pp': {lv: t[lv] / M['all'] * 100.0 for lv in LV},
                        'after': {lv: (M['T'] + t[lv]) / M['all'] * 100.0 for lv in LV}})

    made = time.strftime('%Y-%m-%d %H:%M')
    J = {'made': made, 'window': a.window, 'method': 'auto_best' if a.auto_best else '최종 안 고정, 승차→통행, R2 대상 나눔',
         'base': {'all': M['all'], 'T': M['T'], 'share': share0, 'seg': M['seg'], 'car': M['car'], 'use': use, 'use_b': M['use_b'], 'bpt': M['bpt'],
                  'xfer': M['xfer'], 'p_x1': M['p_x1'], 'use_seg': M['use_seg'], 'rides': M['rides']},
         'levers': [{k: L[k] for k in ('id', 'name', 'trips', 'pp', 'what', 'basis', 'applies', 'fixed') if k in L} | ({'r2': L['r2']} if L.get('r2') else {})
                                  for L in levers],
         'total': tot, 'after': after, 'alts': alts, 'bundles': bundles, 'sens': sens,
         'params': {'EPS_W': EPS_W, 'EPS_W_NOTE': EPS_W_NOTE, 'EPS_GC': EPS_GC, 'EPS_GC_NOTE': EPS_GC_NOTE, 'RTI': RTI, 'RTI_NOTE': RTI_NOTE,
                    'WAIT_W_NOTE': WAIT_W_NOTE, 'nights': NIGHTS},
         'sources': SRC,
         'note': ('연구 문헌의 탄력성을 빌려 쓴 추정입니다(관측 아님). 레버끼리 겹치는 몫(예: 운행을 늘린 뒤의 새 노선)은 빼지 않았고, '
                  '범위는 레버마다 같은 쪽 끝을 더한 넓은 범위입니다. 늘어난 대중교통 이동은 차량 및 택시에서 옮겨 온다고 보고 모든 수단 이동 수는 그대로 둡니다. '
                  f'탄력성은 지금 N버스 이용을 통행으로 바꾼 값({a.window} 카드 승차 하루 평균 {M["use_b"]:,.0f}건 ÷ {M["bpt"]:.2f} = {use:,.0f}통행)에 곱했습니다. '
                  '새 노선은 지금 이어진 OD와 새로 이어지는 OD를 나눠 셉니다. '
                  f'몫의 바탕은 {a.window}, 2km 이상, 120분 이하, 정류소 500m, 정상 달 밤 평균(생활이동 OD)입니다.')}
    if a.target is not None:                                     # 비교할 분담률을 준 때만 그 값들을 더함
        J.update(target=a.target, need=need, gap=gap)
    for p in (OUT_JSON, OUT_MD, OUT_PNG):
        backup(p)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(J, f, ensure_ascii=False, indent=1)
    write_md(J, levers)
    draw_png(J)
    print(f'[몫 바꾸기] {a.window} 현재 {share0:.2f}% ({M["T"]:,.0f} / {M["all"]:,.0f})'
          + ('' if need is None else f', {a.target:.0f}%까지 {need:,.0f}건/밤'))
    for L in levers:
        print(f'  {L["name"]:28s} ' + ' / '.join(f'{L["trips"][lv]:7,.0f}건 {L["pp"][lv]:+.2f}%p' for lv in LV))
    print('  다리 끝 ' + ' / '.join(f'{after[lv]:.2f}%' for lv in LV) + ('' if gap is None else ', 남는 몫 ' + ' / '.join(f'{gap[lv]:.2f}%p' for lv in LV)))
    for x in alts:
        print(f'  [대안] {x["name"]}: ' + ' / '.join(f'{x["pp"][lv]:+.2f}%p' for lv in LV))
    for x in bundles:
        print(f'  [묶음] {x["name"]}: 다리 끝 ' + ' / '.join(f'{x["after"][lv]:.2f}%' for lv in LV))
    print(f'  [민감도] 막차 놓침 몫 {st_all:,.1f}건, 빼면 ' + ' / '.join(f'{sens["no_stranded"]["total"][lv]:,.0f}' for lv in LV)
          + f', 통행 1건당 승차 {bpt_od:.3f}(OD 갈래)면 ' + ' / '.join(f'{t_od[lv]:,.0f}' for lv in LV)
          + ', 새로 생긴 이동이면 다리 끝 ' + ' / '.join(f'{sens["induced"]["after"][lv]:.2f}%' for lv in LV))
    print('[나옴]', OUT_JSON); print('[나옴]', OUT_MD); print('[나옴]', OUT_PNG)


def f0(x):
    return f'{x:,.0f}'


def write_md(J, levers):
    B = J['base']
    L = []
    w = L.append
    w('---')
    w('title: "몫 바꾸기: 최적화 효과를 01~04시 대중교통 몫으로"')
    w(f'subtitle: "올빼미랩, 연구 문헌 탄력성 범위로 바꾼 추정(관측 아님), scripts/opt2/share_bridge.py"')
    w(f'date: "만든 시각 {J["made"]}"')
    w('---')
    w('')
    w('## 1. 한눈에')
    w('')
    w(f'- {J["window"]} 대중교통 몫은 지금 **{B["share"]:.1f}%**({f0(B["T"])} / {f0(B["all"])}건, 밤 평균)입니다.'
      + (f' {J["target"]:.0f}%가 되려면 하룻밤 **{f0(J["need"])}건**이 대중교통으로 옮겨 와야 합니다.' if 'target' in J else ''))
    R = B['rides']
    w(f'- 레버의 효과는 지금 N버스를 타는 사람에게 탄력성을 곱해 셉니다: {J["window"]} N버스 카드 승차 하루 평균 {f0(B.get("use_b", B["use"]))}건'
      f'({R["from"]}~{R["to"]}, {R["days"]}일, 밤 전체 23~05시 {f0(R["night"])}건)을, 갈아타면 승차가 두 번 잡히므로 '
      f'STCIS {B["xfer"]["date"] if B.get("xfer") else ""} 01~04시 환승 통행 몫({B.get("xfer", {}).get("share", 0) * 100:.1f}%)으로 나눠 **{f0(B["use"])}통행**으로 바꿔 씁니다. '
      f'같은 시간대 OD 대중교통 이동({f0(B["T"])}건)에는 04시대 일반버스 첫차 및 01시 지하철 막차 몫이 들어 있어 레버의 바탕으로 쓰지 않습니다.')
    w(f'- 네 레버를 모두 하면 가운데 값으로 **{J["after"]["mid"]:.1f}%**(낮음 {J["after"]["lo"]:.1f}% ~ 높음 {J["after"]["hi"]:.1f}%)입니다. '
      f'옮겨 오는 이동은 하룻밤 {f0(J["total"]["mid"])}건(낮음 {f0(J["total"]["lo"])} ~ 높음 {f0(J["total"]["hi"])})입니다.')
    if 'gap' in J:
        w(f'- {J["target"]:.0f}%까지 남는 몫은 가운데 **{J["gap"]["mid"]:.1f}%p**(낮음 쪽 {J["gap"]["lo"]:.1f}%p ~ 높음 쪽 {J["gap"]["hi"]:.1f}%p)입니다. '
          '이 몫은 운행 쪽 레버만으로는 닿지 않아 수요 쪽 대책(요금, 안전, 택시 연계 등)이 맡아야 합니다.')
    w('')
    w('![다리그림](몫바꾸기_다리그림.png)')
    w('')
    w('## 2. 레버별')
    w('')
    w('| 레버 | 바뀐 것(한 주 가중) | 하룻밤 옮겨 오는 이동(낮음 / 가운데 / 높음) | 몫(%p, 가운데) |')
    w('|---|---|---|---|')
    for x in levers:
        what = ', '.join(f'{k} {v:+.2f}' if abs(v) < 100 else f'{k} {v:,.0f}' for k, v in x['what'].items()) or '-'
        w(f'| {x["name"]} | {what} | {f0(x["trips"]["lo"])} / {f0(x["trips"]["mid"])} / {f0(x["trips"]["hi"])} | {x["pp"]["mid"]:+.2f} |')
    w(f'| **합** | | {f0(J["total"]["lo"])} / {f0(J["total"]["mid"])} / {f0(J["total"]["hi"])} | {J["after"]["mid"] - B["share"]:+.2f} |')
    w('')
    w('근거 파일과 적용 대상:')
    w('')
    for x in levers:
        w(f'- **{x["name"]}**: {x["basis"]}. 적용: {x["applies"]}.')
    w('')
    ad = next(x for x in levers if x['id'] == 'add40')
    w(f'교차 확인(운행 +40시간): 버스×시간이 {ad["what"]["버스·시간"]:+.1f}시간 늘 때 운행량 탄력성(운행 km 단기 0.38 / 장기 0.66 / 운행 시간 1.0)으로 바로 셈하면 '
      + ' / '.join(f0(ad['check'][lv]) for lv in LV) + f'건으로, 기다림으로 셈한 {f0(ad["trips"]["lo"])} / {f0(ad["trips"]["mid"])} / {f0(ad["trips"]["hi"])}건과 크기가 같습니다.')
    w('')
    w('## 3. 묶음')
    w('')
    w('| 묶음 | 하룻밤 옮겨 오는 이동(낮음 / 가운데 / 높음) | 다리 끝(낮음 / 가운데 / 높음) |')
    w('|---|---|---|')
    for x in J['bundles']:
        w(f'| {x["name"]} | {f0(x["trips"]["lo"])} / {f0(x["trips"]["mid"])} / {f0(x["trips"]["hi"])} | '
          f'{x["after"]["lo"]:.2f}% / {x["after"]["mid"]:.2f}% / {x["after"]["hi"]:.2f}% |')
    w('')
    if 'target' in J:
        reach = [x['name'].split(':')[0] + f'({lv})' for x in J['bundles'] for lv in LV if x['after'][lv] >= J['target']]
        w(f'- {J["target"]:.0f}%에 닿는 경우: ' + (', '.join(reach) if reach else '없음') + '.')
    w('- 묶음 비용은 `요금수입_순비용.md`(같은 묶음, 차량 수 × 차 1대 하룻밤 운행비).')
    w('')
    w('## 4. 다리에 넣지 않은 대안')
    w('')
    w('| 대안 | 하룻밤 옮겨 오는 이동(낮음 / 가운데 / 높음) | 몫(%p, 낮음 / 가운데 / 높음) |')
    w('|---|---|---|')
    for x in J['alts']:
        w(f'| {x["name"]} | {f0(x["trips"]["lo"])} / {f0(x["trips"]["mid"])} / {f0(x["trips"]["hi"])} | '
          f'{x["pp"]["lo"]:+.2f} / {x["pp"]["mid"]:+.2f} / {x["pp"]["hi"]:+.2f} |')
    w('')
    w('## 5. 쓴 값(연구 문헌)')
    w('')
    for lv in LV:
        w(f'- 기다림 레버 ε {lv}: {J["params"]["EPS_W"][lv]}. {J["params"]["EPS_W_NOTE"][lv]}')
    w(f'- 새 노선 ε_GC: {J["params"]["EPS_GC"]["lo"]} / {J["params"]["EPS_GC"]["mid"]} / {J["params"]["EPS_GC"]["hi"]}. {J["params"]["EPS_GC_NOTE"]}')
    w(f'- 막차계산기: {J["params"]["RTI"]["lo"]:.1%} / {J["params"]["RTI"]["mid"]:.1%} / {J["params"]["RTI"]["hi"]:.1%}. {J["params"]["RTI_NOTE"]}')
    w(f'- 참고: {J["params"]["WAIT_W_NOTE"]}')
    w('- Paulley 외 2006 3.3절: 저녁, 일요일처럼 운행이 적을 때 버스 수요의 운행 탄력성이 더 큼(Preston 1998). 심야는 범위의 높은 쪽일 수 있음.')
    w('')
    w('## 6. 가정과 한계')
    w('')
    w(f'- {J["note"]}')
    w('- 시간표, 거점 기다리기와 운행 늘리기의 효과는 시뮬레이터(23~05시, TOPIS 승차 기반) 값이고, 그 비율을 01~04시 N버스 승차에 곱해 생활이동 OD의 몫으로 옮겼습니다.')
    w(f'- 카드 승차는 STCIS 환승 몫으로 통행으로 바꿨습니다(÷{B.get("bpt", 1.0):.3f}). 생활이동 OD 갈래(환승 1회 몫)로 바꾸면 ÷{1 + B.get("p_x1", 0):.3f}(7절).')
    w('- 막차 놓침이 줄어든 사람 수(시뮬레이터 밤 전체 23~05시)는 탄력성과 따로 그대로 더했습니다. 몫 창(01~04시)보다 넓고, 시뮬레이터 수요가 실제 승차에서 '
      '나와 일부는 모형의 도착 가정 탓일 수 있습니다(뺀 값은 7절).')
    w('- 새 노선 R2 v2의 일반화 시간은 걷기와 기다림 1.5배, 갈아타기 5분, 닿지 못하면 120분으로 셉니다. 이득의 대부분이 지금 N버스로 못 가는 OD에서 나오므로 '
      '지금 이어진 OD의 변화율은 지금 N버스 통행에, 새로 이어지는 OD의 변화율은 그 OD의 대중교통 이동(R2 모형 01~03시 × 몫 창 비)에 곱했습니다.')
    w('- 레버마다 틀이 다릅니다(기다림 탄력성, 일반화 비용 탄력성, 실시간 정보 사례). 범위는 탄력성만 바꾼 것이고 레버끼리 크기를 견주는 근거로는 약합니다.')
    w('- 막차계산기 값은 실시간 도착 정보의 유사 사례입니다. 막차계산기 자체의 효과는 시범 운영에서 앱 사용 기록과 승차로 재야 합니다.')
    w('')
    S = J.get('sens')
    if S:
        w('## 7. 민감도(가운데 값, 낮음 / 높음)')
        w('')
        w('| 바꾼 것 | 하룻밤 옮겨 오는 이동 | 다리 끝 |')
        w('|---|---|---|')
        w(f'| 본 계산 | {f0(J["total"]["mid"])} ({f0(J["total"]["lo"])} / {f0(J["total"]["hi"])}) | {J["after"]["mid"]:.2f}% ({J["after"]["lo"]:.2f} / {J["after"]["hi"]:.2f}) |')
        x = S['no_stranded']
        w(f'| 막차 놓침이 준 몫({S["stranded_added"]:,.1f}건)을 더하지 않음 | {f0(x["total"]["mid"])} ({f0(x["total"]["lo"])} / {f0(x["total"]["hi"])}) | '
          f'{x["after"]["mid"]:.2f}% ({x["after"]["lo"]:.2f} / {x["after"]["hi"]:.2f}) |')
        x = S['bpt_od']
        w(f'| 통행 1건당 승차 {x["bpt"]:.3f}(생활이동 OD 갈래) | {f0(x["total"]["mid"])} ({f0(x["total"]["lo"])} / {f0(x["total"]["hi"])}) | '
          f'{x["after"]["mid"]:.2f}% ({x["after"]["lo"]:.2f} / {x["after"]["hi"]:.2f}) |')
        x = S['induced']
        w(f'| 새 이용이 모두 새로 생긴 이동(차나 택시에서 오지 않음) | 같음 | {x["after"]["mid"]:.2f}% ({x["after"]["lo"]:.2f} / {x["after"]["hi"]:.2f}) |')
        x = S['boardings_no_conversion']
        w(f'| (견줌) 승차를 통행으로 바꾸지 않음(새 노선 대상 나눔은 그대로) | {f0(x["total"]["mid"])} ({f0(x["total"]["lo"])} / {f0(x["total"]["hi"])}) | - |')
        if S.get('r2_cross_shift'):
            c = S['r2_cross_shift']
            w('')
            w(f'- 새 노선 가로 견줌: 새로 이어지는 OD의 대중교통 몫이 지금 이어진 OD만큼 오른다고 보면 01~03시 {c["trips_0103"]:,.0f}건'
              f'({J["window"]}로 늘리면 {c["trips_window"]:,.0f}건)으로, 탄력성 셈의 낮음 쪽에 가깝습니다.')
        if S.get('car_pool'):
            w(f'- 옮겨 올 수 있는 차량(택시 포함) 이동은 {J["window"]} 하룻밤 {f0(S["car_pool"])}건입니다.')
        w('')
    w('## 8. 출처')
    w('')
    for k, v in J['sources'].items():
        w(f'- {v}')
    w('- Preston (1998), Preston과 James (2000), Pratt 외 (2000), Halcrow Fox 외 (1993), Wardman (2001): Paulley 외 (2006)에서 다시 인용.')
    w('- 생활이동 OD 출처: 서울특별시·KT, 서울시 통신데이터(가공 집계만 씀).')
    with open(OUT_MD, 'w', encoding='utf-8', newline='\r\n') as f:
        f.write('\n'.join(L) + '\n')


def draw_png(J):
    import logging
    import matplotlib
    matplotlib.use('Agg')
    logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)   # 굵기 찾기 경고(글꼴은 맑은 고딕으로 바르게 나옴)
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    from matplotlib.patches import Rectangle
    for fn in ('malgun.ttf', 'malgunbd.ttf'):                      # 맑은 고딕 보통 및 굵게를 파일로 직접 등록(굵기 찾기 경고 막음)
        p = os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', fn)
        if os.path.exists(p):
            fm.fontManager.addfont(p)
    plt.rcParams['font.family'] = ['Malgun Gothic', 'Noto Sans KR', 'sans-serif']
    plt.rcParams['axes.unicode_minus'] = False
    C_TOT, C_LEV, C_GAP = '#8c8c8c', '#257de0', '#f47230'
    INK, MUTE = '#191919', '#666666'
    B = J['base']['share']
    HT = 'target' in J                                             # 비교할 분담률을 준 때만 남는 차이 및 비교 분담률 막대를 그림
    names = ['현재'] + [x['name'].replace('(', '\n(') for x in J['levers']] + ['다리 끝'] + (['남는 몫\n(수요 쪽 대책)', f'{J["target"]:.0f}%'] if HT else [])
    fig, ax = plt.subplots(figsize=(11.5, 5.8), dpi=200)
    run = B
    xs = list(range(len(names)))
    w = 0.62
    ax.add_patch(Rectangle((0 - w / 2, 0), w, B, color=C_TOT, lw=0))
    ax.text(0, B + 0.12, f'{B:.1f}%', ha='center', va='bottom', color=INK, fontsize=10, fontweight='bold')
    for i, x in enumerate(J['levers'], start=1):
        m, lo, hi = x['pp']['mid'], x['pp']['lo'], x['pp']['hi']
        ax.add_patch(Rectangle((i - w / 2, run), w, m, color=C_LEV, lw=0))
        ax.plot([i, i], [run + lo, run + hi], color=INK, lw=1.2)
        for yy in (run + lo, run + hi):
            ax.plot([i - 0.08, i + 0.08], [yy, yy], color=INK, lw=1.2)
        ax.text(i, run + hi + 0.08, f'+{m:.2f}%p', ha='center', va='bottom', color=INK, fontsize=9)
        if i > 1:
            ax.plot([i - 1 + w / 2, i - w / 2], [run, run], color=MUTE, lw=0.8, ls=':')
        run += m
    k = len(J['levers']) + 1
    ax.plot([k - 1 + w / 2, k - w / 2], [run, run], color=MUTE, lw=0.8, ls=':')
    ax.add_patch(Rectangle((k - w / 2, 0), w, run, color=C_TOT, lw=0))
    lo_e, hi_e = J['after']['lo'], J['after']['hi']
    ax.plot([k, k], [lo_e, hi_e], color=INK, lw=1.2)
    for yy in (lo_e, hi_e):
        ax.plot([k - 0.08, k + 0.08], [yy, yy], color=INK, lw=1.2)
    ax.text(k, hi_e + 0.12, f'{run:.1f}%\n({lo_e:.1f}~{hi_e:.1f})', ha='center', va='bottom', color=INK, fontsize=9.5, fontweight='bold')
    if HT:
        g = J['gap']['mid']
        ax.add_patch(Rectangle((k + 1 - w / 2, run), w, g, facecolor='white', edgecolor=C_GAP, hatch='///', lw=1.5))
        ax.text(k + 1, run + g + 0.12, f'+{g:.1f}%p\n(범위 {J["gap"]["hi"]:.1f}~{J["gap"]["lo"]:.1f})', ha='center', va='bottom', color=INK,
                fontsize=9.5, fontweight='bold')
        T = J['target']
        ax.add_patch(Rectangle((k + 2 - w / 2, 0), w, T, color=C_TOT, lw=0))
        ax.text(k + 2, T + 0.12, f'{T:.0f}%', ha='center', va='bottom', color=INK, fontsize=10, fontweight='bold')
        ax.axhline(T, color=MUTE, lw=0.8, ls='--')
    top = J['target'] if HT else hi_e
    ax.set_xticks(xs)
    ax.set_xticklabels(names, fontsize=9, color=INK)
    ax.set_xlim(-0.6, len(names) - 0.4)
    lo_y = max(0.0, np.floor(B - 2.0))
    ax.set_ylim(lo_y, top + 1.6)
    ax.set_ylabel(f'{J["window"]} 대중교통 몫(%)', color=INK)
    ax.grid(axis='y', color='#e6e6e6', lw=0.6)
    ax.set_axisbelow(True)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'):
        ax.spines[s].set_color('#bdbdbd')
    ax.tick_params(colors=MUTE)
    ax.set_title(f'{J["window"]} 대중교통 몫: {B:.1f}% → {J["after"]["mid"]:.1f}% (막대 = 가운데 값, 선 = 낮음~높음)', fontsize=12, color=INK, loc='left')
    fig.text(0.01, 0.01, '연구 문헌 탄력성으로 바꾼 추정(관측 아님). y축은 ' + f'{lo_y:.0f}%부터. 생활이동 OD 출처: 서울특별시·KT, 서울시 통신데이터. '
             f'만든 시각 {J["made"]}', fontsize=7.5, color=MUTE)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT_PNG)
    plt.close(fig)


if __name__ == '__main__':
    main()
