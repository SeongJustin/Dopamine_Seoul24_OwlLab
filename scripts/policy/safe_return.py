# -*- coding: utf-8 -*-
"""안심 귀갓길 정류소 우선순위

무엇을: N버스 정류소 가운데 01:00~04:59에 내리는 사람이 많은데 둘레 안전시설(CCTV, 보안등 및 안전비상벨)이
적은 곳을 골라 순위를 매긴다. 서울시가 안심귀갓길 지정, CCTV 및 보안등 보강, 안심이 앱 귀가 모니터링 안내를
먼저 할 곳을 고르는 데 쓰려는 것이다.

입력(원천데이터 폴더는 아래 파일만 연다)
  01_원천데이터/시간대별승하차/OA-12913_<YYYY>년_버스노선별_정류장별_시간대별_승하차_인원_정보(<MM>월).csv
      최근 12개월 2025-11 ~ 2026-10, cp949. 노선 × 정류소 × 시간대 월 합계
  02_가공데이터/딥러닝/패널/static_nodes.parquet
      N노선 × 정류소 2,100행(정류소 1,490곳). x, y는 WGS84 경위도(EPSG:5186 아님), 행정동, 안전시설 반경 개수
  01_원천데이터/안전_야간/  LOCALDATA 안전비상벨, 행안부 CCTV 표준데이터 및 보안등_자치구별(24개 파일)
      반경 개수를 다시 세어 static_nodes 값과 같은지 확인하고, 구별 자료 상태를 점검한다
  01_원천데이터/안전_야간/OA-21696_안심귀갓길안전시설물_SHP_20230703.zip
      점 shp(WGS84) 및 dbf(EUC-KR)를 zip 안에서 바로 읽는다(순수 파이썬, 따로 설치 없음)
  01_원천데이터/경계/admdongkor_HangJeongDong_ver20261001.geojson
      서울 행정동 → 구 경계. 반경 원이 자료 부족 구 및 서울 밖에 걸친 넓이를 잰다
출력: 04_실행파일_메모/결과메모/2단계_정책실험/안심귀갓길_정류소_우선순위.md, .csv 및 .png

방법
  1) 정류소(표준버스정류장ID)별 N노선 01~04시 하차를 '운행한 달'의 날짜 수로 나눠 밤 평균을 낸다.
     밤 n의 01~04시는 n+1일에 찍히므로 월 합계 ÷ 그 달 날짜 수 = 밤 평균이다.
     2026-07 N75 종점 이전처럼 중간에 생긴 정류소를 묽히지 않으려고 운행한 달만 평균한다.
  2) 반경 250 m(확인용 500 m) 안 CCTV 카메라 대수, 보안등 설치 개수 및 비상벨 수를 센다(static_nodes와 같은 방법).
  3) 구별 자료 상태: 25개 구의 ㎢당 개수(행 기준)가 중앙값의 20% 미만이면 그 구의 그 층은 '자료 부족'.
     반경 원에서 자료 있는 넓이(서울 안이면서 자료 부족 구 밖)만 세고, 그 넓이 비율로 나눠 원 하나 기준으로 환산한다.
     자료 있는 넓이가 원의 절반 미만이면 그 층은 뺀다.
  4) 안전지수 = 쓸 수 있는 층의 백분위 순위(0~1) 평균. 높을수록 시설이 많다. 층이 2개 미만이면 순위에서 뺀다.
  5) 우선 정류소 = 밤 하차 상위 20% 이면서 안전지수 하위 30%.
     순위 점수 = 하차 백분위 × (1 − 안전지수 백분위). 점수 순 상위 30곳을 표로 낸다.
  6) 민감도: 반경 500 m, 구 안 순위, 전 노선 하차 및 CCTV 설치 장소 수.
  7) 새 정류소 안전 점수(02_가공데이터/2단계_최적화/stop_safety.csv, scripts/dl/static_nodes_v2.py가 만듦:
     CCTV, 비상벨, 편의점, 지구대 거리 및 범죄주의구간 백분위 평균, 보안등(좌표 보충 파일 포함)까지 넣은 점수도)로 같은 순위를 다시 매겨
     본안과 견줌(파일이 없으면 이 부분만 빠짐). 본안(CCTV, 보안등 및 비상벨, 구별 자료 부족 보정)은 그대로 둠.
돌리기(프로젝트 맨 위에서):
  python scripts/policy/safe_return.py   (필요: numpy, pandas, pyarrow, shapely, scipy, pyproj, matplotlib)
한 프로세스로만 돈다(병렬 없음, 1분 안쪽).
"""
import calendar
import json
import time
from datetime import datetime

import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree

from safe_return_data import (FULL, HOURS, MIN_COVER, MONTHS, ROOT, THIN, adjusted, circle_shares, count_within, gu_of_points,
                              load_anshim, load_gu, load_layers, load_stop_safety, night_by_stop, read_hourly, stop_table, tm)
from safe_return_map import draw_map
from safe_return_md import f0, f1, md_table, pc
from safe_return_rank import LAYERS, LOW_SAFE, TOP_OFF, compare, variant, variant_idx

T0 = time.time()
OUTD = ROOT / '04_실행파일_메모' / '결과메모' / '2단계_정책실험'
NAME = '안심귀갓길_정류소_우선순위'
R_MAIN, R_CHECK = 250, 500
KOR = {'cctv': 'CCTV', 'light': '보안등', 'bell': '비상벨', 'cctv_site': 'CCTV 장소'}


def log(*a):
    print(f'[{time.time() - T0:5.1f}s]', *a, flush=True)


def main():
    OUTD.mkdir(parents=True, exist_ok=True)
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    ndays = sum(calendar.monthrange(y, m)[1] for y, m in MONTHS)

    log('시간대별 승하차 12개월 읽기')
    D, minfo = read_hourly()
    log(f'  {len(D):,}행, N행 {int(D["isN"].sum()):,}, 교통수단(051) ≠ N 이름 {int(minfo["type_mismatch"].sum())}행')
    hc = [f'h{h}' for h in HOURS]
    tot = D.groupby('isN')[hc].sum() / ndays            # 서울 전체 밤 평균
    NS = night_by_stop(D)

    log('정류소 표(static_nodes), 안전시설, 경계 읽기')
    st, snmeta = stop_table()
    S = st.merge(NS, left_on='stop_id', right_index=True, how='left')
    if S['n14'].isna().any():
        raise ValueError('static_nodes 정류소 중 OA-12913 N행이 없는 곳이 있음')
    univ = set(S['stop_id'])
    ex = NS.loc[~NS.index.isin(univ)]
    Nrows = D[D['isN']]
    allN14 = Nrows[['h1', 'h2', 'h3', 'h4']].to_numpy().sum() / ndays
    exN14 = Nrows.loc[~Nrows['표준버스정류장ID'].isin(univ), ['h1', 'h2', 'h3', 'h4']].to_numpy().sum() / ndays
    ex_virtual = ex[ex['ars'] == '~']
    ex_real = ex[ex['ars'] != '~']
    at_n = D[D['표준버스정류장ID'].isin(univ)].groupby('isN')[hc].sum() / ndays   # N 정류소 1,490곳에서

    pts, lmeta = load_layers()
    names, polys, n_dong = load_gu()
    area = shapely.area(polys) / 1e6
    P = S[['tx', 'ty']].to_numpy()

    # 정류소 구: static_nodes 행정동 vs 경계 다각형
    gi_stop = gu_of_points(P, polys)
    gu_poly = np.array([names[j] if j >= 0 else '서울 밖' for j in gi_stop])
    in_seoul = np.isin(S['gu'].to_numpy(), names)
    gu_mismatch = int(((gu_poly != S['gu'].to_numpy()) & in_seoul).sum())
    n_outside = int((~in_seoul).sum())

    # 구별 자료 상태(행 기준 ㎢당 개수)
    gidx, dens, thin = {}, {}, {}
    for L in ('cctv', 'light', 'bell'):
        gidx[L] = gu_of_points(pts[L][0], polys)
        cnt = np.bincount(gidx[L][gidx[L] >= 0], minlength=len(names))
        dens[L] = cnt / area
        thin[L] = dens[L] < THIN * np.median(dens[L])
    gidx['cctv_site'] = gidx['cctv']
    thin['cctv_site'] = thin['cctv']
    thin_names = {L: [names[j] for j in np.where(thin[L])[0]] for L in LAYERS}
    log('  자료 부족 구:', {KOR[L]: v for L, v in thin_names.items()})

    # 반경 개수(원자료 전부): static_nodes와 비교
    raw, adj, cover = {}, {}, {}
    for r in (R_MAIN, R_CHECK):
        A = circle_shares(P, r, polys)
        S[f'outside_{r}'] = 1 - A.sum(axis=1)
        for L in ('cctv', 'cctv_site', 'light', 'bell'):
            raw[(L, r)] = count_within(P, pts[L][0], pts[L][1], r)
            adj[(L, r)], cover[(L, r)] = adjusted(P, r, A, pts[L], gidx[L], ~thin[L])
    chk = {f'{L}_{r}': float(np.abs(raw[(L, r)] - S[f'sn_{L}_{r}'].to_numpy()).max())
           for L in LAYERS for r in (R_MAIN, R_CHECK)}
    log('  static_nodes와 차이(최대 절댓값):', chk)

    # 안심귀갓길 시설물(2022 조사, 2023 공개)
    AS = load_anshim()
    okA = AS['lon'].notna().to_numpy()
    axy = tm(AS.loc[okA, 'lon'], AS.loc[okA, 'lat'])
    rid = AS.loc[okA, '안심귀갓길'].to_numpy()
    treeA = cKDTree(axy)
    idxA = treeA.query_ball_point(P, R_MAIN)
    S['anshim_fac'] = [len(i) for i in idxA]
    S['anshim_routes'] = [len(set(rid[i])) for i in idxA]
    S['anshim_near_m'] = treeA.query(P, k=1)[0]
    date_col = next(c for c in AS.columns if c.startswith('데이터'))
    dok = AS[date_col].str.match(r'^20\d{6}$')
    an_d0, an_d1 = AS.loc[dok, date_col].min(), AS.loc[dok, date_col].max()
    an_bad = int((~dok).sum())          # 날짜 칸에 이미지 파일 이름이 잘못 들어간 행

    # 차고지, 환승센터, 종점(이름 기준)은 갈아타기와 종점 하차가 많은 곳. 순위는 그대로 두고 표시만 한다
    S['hub'] = S['name'].str.contains('차고지|환승센터|환승주차장|종점', regex=True)
    seoul_gu = set(names)
    out_names = sorted(set(S.loc[~S['gu'].isin(seoul_gu), 'gu']))
    S['gu_s'] = np.where(S['gu'].isin(seoul_gu), S['gu'], f'서울 밖({", ".join(out_names)})')

    # 안전지수 및 순위
    def adj_set(r, cctv='cctv'):
        return {'cctv': adj[(cctv, r)], 'light': adj[('light', r)], 'bell': adj[('bell', r)]}

    base = variant(S['n14'].to_numpy(), adj_set(R_MAIN))
    vars_ = {
        f'반경 {R_CHECK} m': variant(S['n14'].to_numpy(), adj_set(R_CHECK)),
        '구 안에서 순위(구별 보고 차이 없앰)': variant(S['n14'].to_numpy(), adj_set(R_MAIN), groups=S['gu'].to_numpy()),
        '전 노선 하차(N + 일반)': variant((S['n14'] + S['o14']).to_numpy(), adj_set(R_MAIN)),
        'CCTV 카메라 대신 설치 장소 수': variant(S['n14'].to_numpy(), adj_set(R_MAIN, 'cctv_site')),
    }
    cmp_ = {k: compare(base, v) for k, v in vars_.items()}
    v500 = vars_[f'반경 {R_CHECK} m']

    # 새 정류소 안전 점수(stop_safety.csv)로 다시 매김: 본안 및 네 민감도(core)는 그대로
    SS, ss_meta = load_stop_safety(S['stop_id'])
    vars_new, K_NEW, K_NEW2 = {}, '새 안전 점수(CCTV, 비상벨, 편의점, 지구대 거리, 범죄주의구간)', '새 안전 점수 + 보안등(좌표 보충판)'
    if SS is not None:
        S['ss_u'] = SS['safety_u'].to_numpy(float)
        S['ss_all'] = SS['safety_all'].to_numpy(float)
        S['ss_crime66'] = SS['crime_all_max66'].to_numpy(float) if 'crime_all_max66' in SS else np.nan
        S['ss_police_m'] = SS['police_m'].to_numpy(float)
        S['ss_cvs'] = SS['cvs_250'].to_numpy(float)
        vars_new = {K_NEW: variant_idx(S['n14'].to_numpy(), S['ss_u'].to_numpy()),
                    K_NEW2: variant_idx(S['n14'].to_numpy(), S['ss_all'].to_numpy())}
        log(f'  새 안전 점수 {ss_meta["file"]}({ss_meta["mtime"]}) 붙은 정류소 {ss_meta["matched"]}/{len(S)}')
    cmp_new = {k: compare(base, v) for k, v in vars_new.items()}

    for L in LAYERS:
        S[f'cov_{L}'] = cover[(L, R_MAIN)]
        S[f'adj_{L}'] = adj[(L, R_MAIN)]
        S[f'pct_{L}'] = base['pct'][L]
        S[f'raw_{L}_{R_MAIN}'] = raw[(L, R_MAIN)]
        S[f'raw_{L}_{R_CHECK}'] = raw[(L, R_CHECK)]
    S[f'raw_cctv_site_{R_MAIN}'] = raw[('cctv_site', R_MAIN)]
    S['n_layers'] = base['n']
    S['safety'] = base['idx']
    S['spct'] = base['spct']
    S['opct'] = base['opct']
    S['score'] = base['score']
    S['prio'] = base['prio']
    S['rank'] = base['rank']
    q80 = float(S['n14'].quantile(1 - TOP_OFF))
    q30 = float(S['safety'].quantile(LOW_SAFE))
    top20 = base['opct'] > 1 - TOP_OFF

    def status(L, r=R_MAIN):
        c = cover[(L, r)]
        return np.where(c >= FULL, '있음', np.where(c >= MIN_COVER, '일부(넓이로 환산)', '없음(층 뺌)'))

    # ---------------- CSV
    csv = pd.DataFrame({
        '정류소ID': S['stop_id'], 'ARS': S['ars'], '정류소명': S['name'], '구': S['gu'], '행정동': S['dong'],
        'N노선': S['routes'], '경도': S['lon'].round(6), '위도': S['lat'].round(6),
        '운행개월': S['months'], '첫달': S['first_ym'], '끝달': S['last_ym'],
        **{f'N하차_{h:02d}시': S[f'n{h}'].round(2) for h in HOURS},
        'N하차_01_04시': S['n14'].round(2), '일반노선하차_01_04시': S['o14'].round(2),
        '전노선하차_01_04시': (S['n14'] + S['o14']).round(2), '하차_백분위': S['opct'].round(4),
        'CCTV카메라_250m': S['raw_cctv_250'], '보안등_250m': S['raw_light_250'], '비상벨_250m': S['raw_bell_250'],
        'CCTV장소_250m': S['raw_cctv_site_250'],
        'CCTV카메라_500m': S['raw_cctv_500'], '보안등_500m': S['raw_light_500'], '비상벨_500m': S['raw_bell_500'],
        'CCTV_자료': status('cctv'), '보안등_자료': status('light'), '비상벨_자료': status('bell'),
        '서울밖_비율_250m': S['outside_250'].clip(0, 1).round(3),
        **{f'{KOR[L]}_환산_250m': S[f'adj_{L}'].round(1) for L in LAYERS},
        **{f'{KOR[L]}_백분위': S[f'pct_{L}'].round(4) for L in LAYERS},
        '쓴_층수': S['n_layers'], '안전지수': S['safety'].round(4), '안전지수_백분위': S['spct'].round(4),
        '우선정류소': np.where(S['prio'], 'Y', ''), '순위점수': S['score'].round(4), '순위': S['rank'],
        '차고지_환승_이름': np.where(S['hub'], 'Y', ''),
        '순위_500m': v500['rank'], '우선_500m': np.where(v500['prio'], 'Y', ''),
        '순위_구안': vars_['구 안에서 순위(구별 보고 차이 없앰)']['rank'],
        '순위_전노선': vars_['전 노선 하차(N + 일반)']['rank'],
        '순위_CCTV장소': vars_['CCTV 카메라 대신 설치 장소 수']['rank'],
        **({'새안전점수_u': S['ss_u'].round(4), '새안전점수_u_백분위': vars_new[K_NEW]['spct'].round(4),
            '새안전점수_보안등포함': S['ss_all'].round(4), '범죄주의등급_66m': S['ss_crime66'], '지구대거리_m': S['ss_police_m'].round(0),
            '편의점_250m': S['ss_cvs'], '순위_새점수': vars_new[K_NEW]['rank'], '우선_새점수': np.where(vars_new[K_NEW]['prio'], 'Y', ''),
            '순위_새점수_보안등': vars_new[K_NEW2]['rank']} if vars_new else {}),
        '안심귀갓길_시설_250m': S['anshim_fac'], '안심귀갓길_수_250m': S['anshim_routes'],
        '안심귀갓길_최근접_m': S['anshim_near_m'].round(0),
    }).sort_values(['순위', 'N하차_01_04시'], ascending=[True, False], na_position='last')
    csv.to_csv(OUTD / f'{NAME}.csv', index=False, encoding='utf-8-sig')
    log(f'CSV 저장 {len(csv)}행')

    # ---------------- 지도
    thin_txt = (f'보안등 자료 부족 구({", ".join(thin_names["light"])})와 비상벨 자료 부족 구({", ".join(thin_names["bell"])})는 '
                '그 층을 빼고 계산.')
    draw_map(S, base, names, polys, thin_txt, OUTD / f'{NAME}.png')
    log('지도 저장')

    # ---------------- md
    T = S.loc[base['rank'] <= 30].sort_values('rank')
    nprio = int(base['prio'].sum())
    prio_off = float(S.loc[base['prio'], 'n14'].sum())
    univ_off = float(S['n14'].sum())
    top20_share = float(S.loc[top20, 'n14'].sum() / univ_off)
    few = S[S['n_layers'] < 2].sort_values('n14', ascending=False)
    hub_top30 = T[T['hub']]
    hub_prio = S[base['prio'] & S['hub']]
    pilot = S[S['name'].str.contains('복정|남태령', regex=True)].sort_values('n14', ascending=False)
    pilot_txt = '; '.join(f'{r["name"]}({r["ars"]}) 하룻밤 {f1(r["n14"])}명, {int(r["rank"])}위'
                          + (' (우선)' if r['prio'] else '') for _, r in pilot.iterrows() if pd.notna(r['rank']))

    def cells(row):
        v = []
        for L in LAYERS:
            c = row[f'cov_{L}']
            s = f0(row[f'raw_{L}_250'])
            v.append('자료없음' if c < MIN_COVER else (s + '≈' if c < FULL else s))
        return ' / '.join(v)

    lines = [
        '---',
        'title: "안심 귀갓길 정류소 우선순위: N버스 밤 하차 × 둘레 안전시설"',
        'subtitle: "참고용 분석"',
        f'date: "{now} (마지막 갱신)"',
        '---',
        '',
        '> **참고용 분석입니다.**',
        f'> 만든 때 {now}, 스크립트 `scripts/policy/safe_return.py`, 정류소 전체 표 `{NAME}.csv`, 지도 `{NAME}.png`',
        '',
        '## 1. 목적',
        '- 01:00~04:59에 N버스에서 내리는 사람이 많은데, 정류소 둘레 안전시설(CCTV, 보안등, 안전비상벨)이 적은 정류소를 찾습니다.',
        '- 서울시와 자치구가 안심귀갓길 지정, CCTV와 보안등 보강, 안심이 앱 귀가 모니터링 안내를 먼저 할 곳을 고르는 데 씁니다.',
        '',
        '## 2. 자료',
    ]
    lines += md_table(['자료', '파일, 기간', '출처 기관'], [
        ['버스 시간대별 하차', f'OA-12913 월별 CSV 12개, {MONTHS[0][0]}-{MONTHS[0][1]:02d} ~ {MONTHS[-1][0]}-{MONTHS[-1][1]:02d} '
                       f'({ndays}일)', '서울특별시 (서울 열린데이터광장)'],
        ['N버스 정류소, 좌표, 행정동', f'`02_가공데이터/딥러닝/패널/static_nodes.parquet` (N노선 {snmeta["routes"]}개, '
                                f'노드 {snmeta["nodes"]:,}개 → 정류소 {len(S):,}곳)', '서울시 노선, 정류소 자료를 이 과제에서 가공'],
        ['CCTV', f'CCTV정보 표준데이터 서울분 (2026-11-28 받음, {lmeta["cctv"]["rows"]:,}행, 카메라 {f0(lmeta["cctv"]["cams"])}대)',
         '행정안전부 (공공데이터포털 15013094)'],
        ['안전비상벨', f'LOCALDATA 안전비상벨위치정보 서울 (2026-11-28 받음, {lmeta["bell"]["rows"]:,}행)', '행정안전부 (LOCALDATA)'],
        ['보안등', f'전국보안등정보표준데이터 서울 자치구별 파일 {len(lmeta["light"]["files"])}개 (2026-11-29 받음, 좌표 있는 '
                f'{lmeta["light"]["xy"]:,}행)', '각 자치구 (공공데이터포털 15017320)'],
        ['안심귀갓길 안전시설물', f'OA-21696 SHP (2023-07-03 공개, 시설물 {len(AS):,}개, 안심귀갓길 {AS["안심귀갓길"].nunique()}곳, '
                        f'현장조사 {an_d0[:4]}-{an_d0[4:6]}-{an_d0[6:]} ~ {an_d1[:4]}-{an_d1[4:6]}-{an_d1[6:]}, '
                        f'날짜 칸이 잘못된 {an_bad}건 있음)', '서울특별시'],
        ['행정동 경계', f'admdongkor ver20261001 (서울 행정동 {n_dong}개 → 구 {len(names)}개)', 'vuski/admdongkor (깃허브 공개 자료)'],
    ])
    lines += [
        '',
        '## 3. 방법',
        '1. **밤 하차**: 정류소(표준버스정류장ID)마다 N노선의 01, 02, 03, 04시 하차를 더하고, 그 정류소를 N버스가 지난 달의 날짜 수로 '
        '나눠 밤 평균을 냅니다. 밤 n의 01~04시는 n+1일에 찍히므로 월 합계 ÷ 날짜 수가 곧 밤 평균입니다. 노선 변경으로 중간에 생긴 '
        '정류소(2026-07 N75 종점 이전 등)를 묽히지 않으려고 운행한 달만 평균합니다. 같은 정류소의 여러 N노선과 양방향 계통은 합칩니다. '
        '00시와 05시는 참고로 따로 둡니다.',
        f'2. **대상 정류소**: static_nodes의 N버스 정류소 {len(S):,}곳(지금 노선). 가상 정류소(ARS "~") {len(ex_virtual)}곳과 지금 노선에 '
        f'없는 정류소 {len(ex_real)}곳({", ".join(sorted(set(ex_real["name"])))})은 뺐습니다. 이들은 N버스 01~04시 하차의 '
        f'{pc(exN14 / allN14, 1)}입니다.',
        f'3. **안전시설 수**: 정류소 반경 {R_MAIN} m(확인용 {R_CHECK} m) 안 CCTV 카메라 대수(설치목적 구분 없이, 빈 값은 1대), '
        f'보안등 설치 개수, 안전비상벨 수. static_nodes의 값과 같은 방법으로 원자료에서 다시 세어 같음을 확인했습니다'
        f'(최대 차이 {max(chk.values()):g}).',
        f'4. **자료 상태 점검**: 서울 25개 구마다 ㎢당 개수(행 기준)를 내고, 25개 구 중앙값의 {pc(THIN)} 미만인 구는 그 층을 '
        f'"자료 부족"으로 봅니다. 정류소 반경 원에서 서울 안이면서 자료 부족 구가 아닌 넓이만 세고, 그 넓이 비율로 나눠 원 하나 기준으로 '
        f'환산합니다. 자료 있는 넓이가 원의 절반 미만이면 그 층은 뺍니다(구 경계에 걸친 정류소, 서울 경계 정류소 처리).',
        f'5. **안전지수**: 쓸 수 있는 층(CCTV, 보안등, 비상벨)마다 정류소 {len(S):,}곳 안 백분위 순위(0~1)를 내고 평균합니다. '
        f'높을수록 시설이 많습니다. 쓸 수 있는 층이 2개 미만인 정류소는 순위에서 뺍니다({len(few)}곳).',
        f'6. **우선 정류소**: 밤 하차 상위 {pc(TOP_OFF)}(하룻밤 {f1(q80)}명 넘음) **이면서** 안전지수 하위 {pc(LOW_SAFE)}'
        f'(지수 {q30:.3f} 이하).',
        '7. **순위 점수** = 하차 백분위 × (1 − 안전지수 백분위). 점수 순으로 상위 30곳을 냅니다(같으면 하차 많은 순).',
        f'8. **민감도**: 반경 {R_CHECK} m, 구 안에서 순위(구별 보고 방식 차이를 없앰), 전 노선 하차(N + 일반), CCTV 카메라 대신 '
        f'설치 장소 수로 바꿔 상위 10곳과 30곳이 얼마나 남는지 봅니다.',
        f'9. **안심귀갓길(2023)**: 반경 {R_MAIN} m 안 안심귀갓길 시설물 수와 그 시설물이 속한 안심귀갓길 수를 따로 붙입니다'
        f'(안전지수에는 넣지 않음: CCTV, 보안등, 비상벨과 겹칠 수 있어서).',
        '',
        '## 4. 결과',
        '### 4.1 한눈에',
        f'- N버스 01~04시 하차는 서울 전체 **하룻밤 평균 {f0(allN14)}명**입니다(대상 정류소 {len(S):,}곳 합 {f0(univ_off)}명).',
        f'- 하차는 몰려 있습니다. 하차 상위 {pc(TOP_OFF)} 정류소({int(top20.sum())}곳)가 대상 정류소 하차의 {pc(top20_share)}를 차지합니다.',
        f'- **우선 정류소는 {nprio}곳**입니다. 이들의 01~04시 하차는 하룻밤 {f0(prio_off)}명으로 대상 정류소 하차의 '
        f'{pc(prio_off / univ_off)}입니다.',
        f'- 우선 정류소 {nprio}곳 중 반경 {R_MAIN} m 안에 2023 안심귀갓길 시설물이 하나도 없는 곳은 '
        f'{int((S.loc[base["prio"], "anshim_fac"] == 0).sum())}곳입니다.',
        f'- 보안등 자료 부족 구: {", ".join(thin_names["light"])}. 비상벨 자료 부족 구: {", ".join(thin_names["bell"])}. '
        f'CCTV는 부족 구 없음. 이 구의 정류소는 해당 층을 빼고 지수를 냈습니다(부록 표).',
        f'- 상위 30곳 중 {len(hub_top30)}곳({", ".join(f"{a}({b})" for a, b in zip(hub_top30["name"], hub_top30["ars"]))}), '
        f'우선 정류소 {nprio}곳 중 {len(hub_prio)}곳이 '
        f'차고지나 환승센터(이름 기준)입니다. 갈아타거나 종점에서 내리는 사람이 많은 곳이라, 집까지 걷는 길보다 정류소 대기와 '
        f'환승 안전 대책이 먼저일 수 있습니다.',
        f'- 시범 역(복정, 남태령) 확인: {pilot_txt}.',
        f'- 순위에서 뺀 정류소 {len(few)}곳(쓸 수 있는 층 2개 미만: 반경 원 대부분이 서울 밖): '
        f'{", ".join(f"{a}({b}, {c})" for a, b, c in zip(few["name"], few["ars"], few["gu"]))}.',
        '',
        '### 4.2 시간대별 하차와 일반 노선 몫 (하룻밤 평균, 명)',
    ]
    rows = []
    for h in HOURS:
        n_, o_, on_ = tot.loc[True, f'h{h}'], tot.loc[False, f'h{h}'], at_n.loc[False, f'h{h}']
        rows.append([f'{h:02d}시', f0(n_), f0(o_), f0(on_), pc(n_ / (n_ + o_))])
    n14_, o14_ = tot.loc[True, ['h1', 'h2', 'h3', 'h4']].sum(), tot.loc[False, ['h1', 'h2', 'h3', 'h4']].sum()
    on14_ = at_n.loc[False, ['h1', 'h2', 'h3', 'h4']].sum()
    rows.append(['**01~04시 합**', f'**{f0(n14_)}**', f'**{f0(o14_)}**', f'**{f0(on14_)}**', f'**{pc(n14_ / (n14_ + o14_))}**'])
    lines += md_table(['시간대', 'N버스', '일반 노선(서울 전체)', '일반 노선(N 정류소에서)', 'N버스 몫'], rows)
    lines += [
        '',
        '- 02~03시 하차는 거의 다 N버스입니다. 01시에는 일반 노선 막차, 04시에는 일반 노선 첫차 하차가 큽니다.',
        '- 그래서 본 순위는 N버스 하차만 씁니다. 일반 노선을 더한 순위는 민감도(4.6)와 CSV `순위_전노선`에 있습니다.',
        '',
        f'### 4.3 우선순위 상위 30 (반경 {R_MAIN} m)',
        '',
    ]
    rows = []
    for _, r in T.iterrows():
        rows.append([int(r['rank']), f'{r["name"]} ({r["ars"]})' + (' ※' if r['hub'] else ''), f'{r["gu"]} {r["dong"]}',
                     r['routes'].replace('·', ' '), f1(r['n14']),
                     cells(r), f'{r["safety"]:.2f} ({pc(r["spct"])})', 'Y' if r['prio'] else '',
                     f'{int(r["anshim_routes"])}곳' if r['anshim_routes'] > 0 else '없음'])
    lines += md_table(['순위', '정류소 (ARS)', '구, 행정동', 'N노선', '01~04시 하차 (명/밤)', 'CCTV / 보안등 / 비상벨',
                       '안전지수 (백분위)', '우선', '안심귀갓길'], rows, widths=[4, 14, 10, 9, 9, 11, 12, 6, 7])
    lines += [
        '',
        f'- CCTV는 카메라 대수, 보안등은 설치 개수, 비상벨은 개수(반경 {R_MAIN} m 원 안, 원자료 그대로). "자료없음"은 그 구 자료가 부족해 '
        f'지수에서 뺀 층, "≈"는 원 일부만 자료가 있어 지수 계산 때 넓이로 환산한 층입니다.',
        f'- 안심귀갓길: 반경 {R_MAIN} m 안에 시설물이 있는 2023 안심귀갓길 수. "우선" Y = 하차 상위 {pc(TOP_OFF)}이면서 안전지수 하위 '
        f'{pc(LOW_SAFE)}.',
        '- ※ = 차고지, 환승센터(이름 기준). 길 건너편 정류소는 ID가 달라 따로 셉니다. 같은 이름이 두 번 나오면 같은 곳의 양방향입니다.',
        '',
        '### 4.4 구별 요약',
        '',
    ]
    gsum = S.groupby('gu_s').agg(n=('stop_id', 'size'), off=('n14', 'sum'), top20=('opct', lambda s: int((s > 1 - TOP_OFF).sum())),
                               prio=('prio', 'sum'), top30=('rank', lambda s: int((s <= 30).sum())),
                               med=('safety', 'median')).sort_values(['prio', 'off'], ascending=False)
    rows = []
    for gname, r in gsum.iterrows():
        flags = [KOR[L] for L in LAYERS if gname in thin_names[L]]
        rows.append([gname, int(r['n']), f0(r['off']), int(r['top20']), int(r['prio']), int(r['top30']),
                     f'{r["med"]:.2f}' if pd.notna(r['med']) else '-', ', '.join(flags) if flags else ''])
    lines += md_table(['구', 'N 정류소', '01~04시 하차 합 (명/밤)', '하차 상위 20%', '우선 정류소', '상위 30', '안전지수 중앙값',
                       '자료 부족 층'], rows, widths=[14, 7, 8, 7, 7, 6, 8, 9])
    lines += [
        '',
        '- 안전지수는 서울 전체 순위 기준입니다. 자료 부족 층이 있는 구는 남은 층으로만 계산했으므로 다른 구와 바로 비교하기 어렵습니다.',
        '',
        '### 4.5 행정동별 우선 정류소 (상위 15)',
        '',
    ]
    pr = S[base['prio']]
    dsum = pr.groupby(['gu', 'dong']).agg(n=('stop_id', 'size'), off=('n14', 'sum'),
                                         top=('name', lambda s: ', '.join(pd.unique(s)[:3]))).sort_values(['n', 'off'], ascending=False)
    rows = [[f'{g} {d}', int(r['n']), f1(r['off']), r['top']] for (g, d), r in dsum.head(15).iterrows()]
    lines += md_table(['구, 행정동', '우선 정류소', '01~04시 하차 합 (명/밤)', '정류소'], rows)
    lines += ['', f'- 우선 정류소가 있는 행정동은 {len(dsum)}곳입니다(전체는 CSV).', '', '### 4.6 민감도', '']
    rows = [[k, f'{c["top10"]}/10', f'{c["top30"]}/30', f'{c["prio"]} ({c["prio_common"]})', f'{c["rho"]:.2f}']
            for k, c in {**cmp_, **{k + ' (4.7)': v for k, v in cmp_new.items()}}.items()]
    lines += md_table(['바꾼 것', '상위 10 남음', '상위 30 남음', '우선 정류소 수 (본안과 겹침)', '순위 점수 상관(스피어만)'], rows)
    in_all = base['rank'] <= 30
    for v in vars_.values():
        in_all &= v['rank'] <= 30
    core = S.loc[in_all].sort_values('rank')
    b10 = S.loc[base['rank'] <= 10]
    v10 = S.loc[v500['rank'] <= 10]
    out10 = b10[~b10.index.isin(v10.index)]
    in10 = v10[~v10.index.isin(b10.index)]
    big = None
    if len(out10):
        drop = (v500['rank'][out10.index].fillna(len(S)) - base['rank'][out10.index])
        big = S.loc[drop.idxmax()]
    lines += [
        '',
        f'- 반경을 {R_CHECK} m로 넓히면 상위 10곳 중 {cmp_[f"반경 {R_CHECK} m"]["top10"]}곳이 그대로입니다.'
        + (f' 빠지는 곳: {", ".join(f"{a} ({int(b)}→{int(c) if pd.notna(c) else "-"}위)" for a, b, c in zip(out10["name"], base["rank"][out10.index], v500["rank"][out10.index]))}.'
           if len(out10) else '')
        + (f' 들어오는 곳: {", ".join(f"{a} ({int(c) if pd.notna(c) else "-"}→{int(b)}위)" for a, b, c in zip(in10["name"], v500["rank"][in10.index], base["rank"][in10.index]))}.'
           if len(in10) else '')
        + (f' 가장 크게 빠진 {big["name"]}은 {R_MAIN} m 안 보안등과 비상벨이 {f0(big[f"raw_light_{R_MAIN}"])}개, '
           f'{f0(big[f"raw_bell_{R_MAIN}"])}개지만 {R_CHECK} m 안에는 {f0(big[f"raw_light_{R_CHECK}"])}개, {f0(big[f"raw_bell_{R_CHECK}"])}개입니다'
           f'(정류소 바로 둘레는 큰 건물과 상가, 조금 떨어진 곳은 주택가 골목). 이런 곳은 반경에 따라 순위가 크게 바뀝니다.'
           if big is not None else ''),
        '- 구 안 순위는 구마다 다른 CCTV와 비상벨 보고 방식(아래 한계 3)을 없앤 판입니다. 여기서도 남는 정류소가 더 단단한 후보입니다.',
        f'- 본안과 네 민감도 모두에서 상위 30 안에 드는 정류소 {len(core)}곳: '
        f'{", ".join(f"{a}({b})" for a, b in zip(core["name"], core["ars"]))}.',
        '',
    ]
    if vars_new:
        vn = vars_new[K_NEW]
        cn = cmp_new[K_NEW]
        TN = S.loc[vn['rank'][vn['rank'] <= 20].sort_values().index]
        b30 = set(S.index[base['rank'] <= 30])
        n30 = S.loc[vn['rank'][vn['rank'] <= 30].sort_values().index]
        new_in = n30[~n30.index.isin(b30)]
        crime_in30 = int((n30['ss_crime66'] > 0).sum())
        nprio_new = int(vn['prio'].sum())
        new_in_txt = ', '.join(
            ('{}({}위, 본안 {}위)'.format(r['name'], int(vn['rank'][i]), int(base['rank'][i])) if pd.notna(base['rank'][i])
             else '{}({}위, 본안 순위 없음)'.format(r['name'], int(vn['rank'][i])))
            for i, r in new_in.iterrows())
        rows7 = [[int(vn['rank'][i]), f'{r["name"]} ({r["ars"]})', r['gu'], f1(r['n14']), f'{vn["spct"][i]:.2f}',
                  (f'{int(r["ss_crime66"])}' if pd.notna(r['ss_crime66']) and r['ss_crime66'] > 0 else '-'),
                  (f'{r["ss_police_m"]:,.0f}' if pd.notna(r['ss_police_m']) else '-'),
                  (f'{int(base["rank"][i])}' if pd.notna(base['rank'][i]) else '없음')] for i, r in TN.iterrows()]
        lines += [
            '### 4.7 새 안전 점수로 다시 매긴 순위',
            '',
            f'- 점수: `{ss_meta["file"]}`({ss_meta["mtime"]}, `scripts/dl/static_nodes_v2.py`). 정류소마다 CCTV 카메라, 안전비상벨, '
            f'편의점(250 m 안), 가장 가까운 지구대나 파출소까지 거리, 범죄주의구간 등급(경찰청 생활안전지도, 66 m 안 최고)의 백분위 평균입니다. '
            f'보안등은 강남과 마포 원자료에 좌표가 없어(주소만 있음) 기본 점수에서 빼고, 주소로 근사 좌표를 채운 보충판을 넣은 점수를 따로 봅니다. 붙은 정류소 {ss_meta["matched"]:,}/{len(S):,}곳.',
            f'- 범죄주의구간은 경찰청 밀도분석 상위 구간만 도로에 칠한 지도라, 66 m 안에 칠해진 곳이 있는 정류소는 {ss_meta["n_crime"]}곳뿐입니다. '
            '0은 "안전"이 아니라 "주의구간 아님"으로 읽고, 그런 정류소는 가운데 순위를 받습니다.',
            f'- 본안과 견줌: 상위 10 중 {cn["top10"]}곳, 상위 30 중 {cn["top30"]}곳이 같고, 우선 정류소는 {nprio_new}곳(본안과 겹침 {cn["prio_common"]}곳), '
            f'순위 점수 상관(스피어만) {cn["rho"]:.2f}입니다. 보안등을 넣은 점수는 상위 30 중 {cmp_new[K_NEW2]["top30"]}곳이 본안과 같습니다.',
            f'- 새 점수 상위 30 가운데 범죄주의구간(66 m 안)에 걸린 정류소 {crime_in30}곳. 본안 상위 30 밖에서 새로 들어온 정류소 {len(new_in)}곳'
            + (': ' + new_in_txt + '.' if len(new_in) else '.'),
            '',
        ]
        lines += md_table(['새 순위', '정류소 (ARS)', '구', '01~04시 하차 (명/밤)', '새 점수 백분위', '범죄주의 등급 (66 m)', '지구대 거리 (m)', '본안 순위'], rows7,
                          widths=[5, 19, 9, 9, 8, 9, 8, 6])
        lines += ['']
    lines += [
        '## 5. 한계',
        f'1. **보안등 자료가 빈 구가 많습니다.** 동대문구는 파일이 없고, 강남구와 마포구는 주소만 있고 좌표가 없습니다. '
        f'성동구(37행, 아파트 단위 묶음), 서대문구(463행, 2020년 기준), 도봉구(500행, 2018년 기준)도 거의 비어 있습니다. '
        f'static_nodes는 이 구들을 0(또는 거의 0)으로 셌습니다. 여기서는 {len(thin_names["light"])}개 구의 보안등 층을 뺐습니다.',
        f'2. **비상벨도 {", ".join(thin_names["bell"])}는 행이 아주 적어**(구 중앙값의 {pc(THIN)} 미만) 뺐습니다.',
        '3. **CCTV는 구마다 보고 방식이 다릅니다.** 어떤 구는 한 줄에 카메라 1대, 어떤 구는 한 곳에 여러 대를 적습니다. '
        f'㎢당 설치 장소 수는 구마다 {dens["cctv"].min():.0f} ~ {dens["cctv"].max():.0f}곳으로 차이가 큽니다. 생활방범용은 행의 '
        f'{pc(lmeta["cctv"]["purpose"].get("생활방범", 0) / lmeta["cctv"]["rows"])}이고 교통단속, 쓰레기 단속용 등도 섞여 있습니다. '
        '그래서 구 안 순위와 설치 장소 수로 센 점수를 민감도로 같이 봤습니다.',
        '4. **개수만 봅니다.** 보안등이 켜져 있는지, CCTV가 어디를 비추는지, 길이 얼마나 밝은지는 모릅니다. 보안등은 골목용이라 '
        '큰길 가로등은 들어 있지 않습니다. 반경 원은 실제 걸어서 집에 가는 길이 아닙니다.',
        '5. **월 합계라 밤 유형(평일 밤, 휴일 전날 밤)을 나누지 못합니다.** 12개월 평균이라 계절 차이도 섞입니다. '
        f'N버스 01~04시 하차는 달마다 하룻밤 {f0(minfo["n14"].min())} ~ {f0(minfo["n14"].max())}명입니다.',
        '6. 하차 인원은 교통카드 하차 태그 기준으로 보입니다. 하차 태그를 하지 않은 승객이나 현금 승객은 빠졌을 수 있습니다(자료 설명 확인 필요).',
        f'7. 안심귀갓길 시설물은 {an_d0[:4]}년에 현장조사하고 2023-07에 공개한 자료입니다. 그 뒤 새로 지정되거나 없어진 길은 반영되지 않았습니다.',
        f'8. 노선 변경: N75 종점이 2026-07에 신림2동차고지에서 대학동 쪽으로 옮겨, 대학동고시촌입구 등 {int((S["months"] < 12).sum())}곳은 '
        f'{int(S["months"].min())}개월 자료만 있습니다(운행한 달만 평균).',
        '9. 안전지수는 정류소끼리 견준 상대 순위입니다. "하위 30%"가 곧 위험하다는 뜻은 아닙니다. 본안 안전지수에는 범죄 자료가 없고, 4.7의 새 점수에만 범죄주의구간(경찰청 생활안전지도)을 넣었습니다. 사고 자료는 아직 넣지 않았습니다.',
        '10. **하차에는 갈아타려고 내린 사람도 들어 있습니다.** 또 보안등과 비상벨은 주택가 골목에 많고, 업무지구, 큰 상가, 공원, '
        '차고지 둘레에는 원래 적습니다. 그래서 상위권에 환승센터, 차고지, 업무지구(여의도, 잠실역, 삼성동 등) 정류소가 많이 들어옵니다. '
        '이곳이 정말 걸어서 집에 가는 길인지는 환승 자료와 현장 확인이 필요합니다.',
        '',
        '## 6. 요약',
        f'- 최근 12개월 서울시 버스 승하차 자료로 보면 01~04시에 N버스에서 내리는 시민은 하룻밤 평균 약 {f0(round(allN14, -2))}명이고, '
        f'02~03시 버스 하차의 {pc(min(tot.loc[True, "h2"] / tot[["h2"]].sum().iloc[0], tot.loc[True, "h3"] / tot[["h3"]].sum().iloc[0]))} '
        f'이상을 N버스가 맡는다.',
        f'- N버스 정류소 {len(S):,}곳 가운데 밤 하차는 상위 {pc(TOP_OFF)}인데 반경 {R_MAIN} m 안 CCTV, 보안등, 비상벨은 '
        f'하위 {pc(LOW_SAFE)}인 {nprio}곳을 "안심 귀갓길 우선 정류소"로 골랐다. 이곳에서 하룻밤 {f0(prio_off)}명이 내린다.',
        '- 우선 정류소부터 안심이 앱 귀가 모니터링 안내, 보안등과 CCTV 보강, 안심귀갓길 지정을 자치구 및 경찰과 함께 '
        '검토하도록 정류소 목록과 지도를 넘긴다.',
        '',
        '## 부록. 구별 안전시설 자료 상태 (㎢당 행 수, 좌표 있는 것)',
        '',
    ]
    lf = lmeta['light']['files'].set_index('gu')
    rows = []
    for j, gname in enumerate(names):
        flags = [KOR[L] for L in LAYERS if thin[L][j]]
        ld = lf['date'].get(gname, '파일 없음') if gname in lf.index else '파일 없음'
        rows.append([gname, f'{area[j]:.1f}', f'{dens["cctv"][j]:.0f}', f'{dens["light"][j]:.0f}', f'{dens["bell"][j]:.1f}',
                     ld, ', '.join(flags) + ' 부족' if flags else ''])
    lines += md_table(['구', '넓이 ㎢', 'CCTV 장소', '보안등', '비상벨', '보안등 기준일', '판정'], rows)
    lines += [
        '',
        f'- 중앙값: CCTV {np.median(dens["cctv"]):.0f}, 보안등 {np.median(dens["light"]):.0f}, 비상벨 {np.median(dens["bell"]):.1f}곳/㎢. '
        f'중앙값의 {pc(THIN)} 미만이면 부족으로 봤습니다.',
        f'- 확인: static_nodes의 x, y는 WGS84 경위도입니다(경도 {snmeta["x_range"][0]:.3f}~{snmeta["x_range"][1]:.3f}). '
        f'서울 안 정류소 중 구가 행정동 표와 경계 다각형에서 다른 곳 {gu_mismatch}곳, 서울 밖 정류소 {n_outside}곳'
        f'({", ".join(out_names)}). 같은 정류소 노드끼리 좌표 차이 최대 {S["spread_m"].max():.1f} m.',
        '',
        '## 다시 돌리기',
        '```',
        'python scripts/policy/safe_return.py',
        '```',
    ]
    (OUTD / f'{NAME}.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    log('md 저장')

    # ---------------- 화면 요약
    print('\n== 월별 N 01~04시 하차(밤 평균), 행 수')
    print(minfo.to_string(index=False))
    print('\n== 빠진 N 정류소(가상, 지금 노선 아님)')
    print(ex[['name', 'ars', 'months', 'first_ym', 'last_ym', 'n14']].round(1).to_string())
    print(f'\n대상 {len(S)}곳, 운행개월 분포 {S["months"].value_counts().sort_index().to_dict()}, 층 수 {base["n"].value_counts().sort_index().to_dict()}')
    print(f'상위20% 기준 {q80:.2f}명/밤, 안전지수 하위30% 기준 {q30:.4f}, 우선 {nprio}곳, 우선 하차 {prio_off:.1f}/{univ_off:.1f}')
    print('층 2개 미만(하차 많은 순 10):')
    print(few[['name', 'gu', 'n14', 'cov_cctv', 'cov_light', 'cov_bell', 'outside_250']].head(10).round(2).to_string())
    print('\n== 상위 30')
    cols = ['rank', 'name', 'ars', 'gu', 'dong', 'routes', 'n14', 'raw_cctv_250', 'raw_light_250', 'raw_bell_250',
            'cov_light', 'cov_bell', 'safety', 'spct', 'prio', 'anshim_routes']
    print(T[cols].round(3).to_string(index=False))
    print('\n== 민감도', json.dumps(cmp_, ensure_ascii=False))
    print('== 새 안전 점수', json.dumps(cmp_new, ensure_ascii=False))
    log('끝')


if __name__ == '__main__':
    main()
