# -*- coding: utf-8 -*-
"""노선을 그대로 둔 운행 재배분 (하룻밤 총 운행 횟수 고정).

처리 기준
  - 21~23시나 00~05시 운행 기록이 없는 '반쪽 밤'은 뺀다(가공 자료에 빠진 날이 있으면 재차만 남아 혼잡이 부풀기 때문).
  - 배차 변동계수(CV)는 s1_cv_measure.py(로거 실측) 결과가 있으면 노선별 값을 쓰고, 없을 때만 가정값 0.69를 쓴다.
    '배차 고르게(C 및 D)'는 실측 CV가 0.40보다 클 때만 0.40으로 낮춘다.
  - 정원 50, 55 및 60명 민감도를 함께 낸다.
  - 평균 대기는 승객이 아무 때나 정류소에 온다고 본 모형값이다(앱을 보고 맞춰 나오면 실제 대기는 더 짧다).

입력(02_가공데이터/실측_TOPIS, 0단계에서 만든 것):
  운행횟수_N노선_정류장별.csv, 승차인원_N노선_정류장별.csv, 구간재차_N노선_구간별.csv
  + 01_원천데이터/노선정류소/data.go.kr-15000193_N노선_기본정보_*.csv (첫차 및 막차 시각)
기간: 밤 날짜 2026-08-01 ~ 2026-10-31 (평일 밤 / 휴일 전날 밤을 나눠 계산)

모형 (모든 값은 파일 위쪽 상수로 바꿀 수 있음):
  노선 r의 운행 횟수 f(편도 통과 횟수)에 대해
    대기 비용 = W_WAIT × 승차 B × (운행 시간 S / f) / 2 × (1 + CV²)        ← 무작위 도착, 배차 불규칙(CV) 반영
    혼잡 비용 = K_OVER × max(0, L × n − CAP × f)                                 ← 가장 붐비는 구간의 정원 초과 인원(밤 전체 기준)
  (L: 가장 붐비는 구간의 운행 1회당 재차 = 밤 전체 재차 합 ÷ 그 구간 통과 횟수, n: 현재 운행)
  두 비용의 합을 최소로 하는 f를 탐욕 배분으로 찾는다(노선별로 볼록이라 탐욕 배분이 최적해).
  시나리오 A(점진): 노선마다 현행 ±2회 / 시나리오 B(자유): 하한 '1시간에 1대 이상'(최소 2회), 상한 현행의 2배.

출력: 02_가공데이터/1단계_최적화/노선별_운행재배분.csv, 요약.csv, 정원_민감도.csv
      04_실행파일_메모/결과메모/1단계_운행재배분_결과.txt
사용: python s1_optimize_runs.py
"""
import csv, datetime as dt, glob, math, os
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
TOP = os.path.join(P, '02_가공데이터', '실측_TOPIS')
OUT = os.path.join(P, '02_가공데이터', '1단계_최적화')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
CAL = os.path.join(P, '01_원천데이터', '달력_특일')

NIGHT_FROM, NIGHT_TO = dt.date(2026, 8, 1), dt.date(2026, 10, 31)
EVE = [21, 22, 23]
LATE = [0, 1, 2, 3, 4, 5]
W_WAIT = 2.0      # 대기 1분을 차내 1분의 몇 배로 느끼는지
CV = 0.69         # 배차 간격 변동계수 가정값: s1_cv_measure.py 실측 파일(CVF)이 없거나 그 노선 값이 없을 때만 씀. 평균 대기 = 간격/2 × (1+CV²)
CV_GOOD = 0.40    # 출발 시각을 맞춰 배차 간격을 고르게 했을 때의 목표 변동계수
CAP = 50          # 차량 정원(명): 민감도는 CAPS로 따로 계산
CAPS = (50, 55, 60)
CVF = os.path.join(P, '02_가공데이터', '1단계_배차간격', '노선별_CV_요약.csv')
K_OVER = 60.0     # 정원 초과 1명당 벌점(분): 못 타고 다음 버스를 기다리는 대기(약 30분 × 대기 가중 2)
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30',
        '100100592': 'N16', '100100593': 'N13', '100100610': 'N15', '104000011': 'N31', '111000016': 'N75',
        '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}   # 시내 N버스 14개


def holidays():
    hs = set()
    for f in glob.glob(os.path.join(CAL, '*.csv')):
        for r in csv.DictReader(open(f, encoding='utf-8-sig')):
            if r.get('isHoliday') == 'Y':
                hs.add(r['locdate'])
    return hs


def ntype(night, hs):
    nxt = night + dt.timedelta(days=1)
    return '휴일전날' if nxt.weekday() >= 5 or nxt.strftime('%Y%m%d') in hs else '평일'


def load_hourly(fname, idcols, prefix, hour_fmt):
    """일별 및 시간대별 파일 → (밤, 밤유형, idcols..., 값) 긴 표. 밤 기간에 걸친 날짜만 읽는다."""
    keep = []
    lo, hi = int(NIGHT_FROM.strftime('%Y%m%d')), int((NIGHT_TO + dt.timedelta(days=1)).strftime('%Y%m%d'))
    hcols = [prefix + hour_fmt(h) for h in EVE + LATE]
    for ch in pd.read_csv(os.path.join(TOP, fname), dtype=str, chunksize=400000, encoding='utf-8-sig'):
        ch = ch[ch['노선_ID'].isin(CITY)]
        dnum = ch['기준_날짜'].astype(int)
        ch = ch[(dnum >= lo) & (dnum <= hi)]
        if len(ch):
            keep.append(ch[['기준_날짜'] + idcols + hcols])
    df = pd.concat(keep, ignore_index=True)
    long = df.melt(id_vars=['기준_날짜'] + idcols, value_vars=hcols, var_name='h', value_name='v')
    long['h'] = long['h'].str.replace(prefix, '', regex=False).str.replace('시', '', regex=False).astype(int)
    long['v'] = pd.to_numeric(long['v'], errors='coerce').fillna(0.0)
    day = pd.to_datetime(long['기준_날짜'], format='%Y%m%d')
    long['night'] = (day - pd.to_timedelta((long['h'] <= 5).astype(int), unit='D')).dt.date
    long = long[(long['night'] >= NIGHT_FROM) & (long['night'] <= NIGHT_TO)]
    return long


def greedy(routes, total, lb, ub, cost):
    f = {r: lb[r] for r in routes}
    left = total - sum(f.values())
    if left < 0:
        return None
    for _ in range(int(left)):
        best, gain = None, -1e18
        for r in routes:
            if f[r] < ub[r]:
                g = cost(r, f[r]) - cost(r, f[r] + 1)
                if g > gain:
                    best, gain = r, g
        if best is None:
            break
        f[best] += 1
    return f


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(MEMO, exist_ok=True)
    hs = holidays()
    print('읽는 중: 운행횟수, 승차, 구간재차 (2026-08~10 밤)', flush=True)
    runs = load_hourly('운행횟수_N노선_정류장별.csv', ['노선_ID', '정류장_ID'], '버스운행횟수_', lambda h: f'{h:02d}시')
    boards = load_hourly('승차인원_N노선_정류장별.csv', ['노선_ID', '정류장_ID'], '승차_승객_수_', lambda h: f'{h:02d}시')
    loads = load_hourly('구간재차_N노선_구간별.csv', ['노선_ID', '출발_정류장_ID'], '재차인원합_', lambda h: f'{h}시')
    # 반쪽 밤 빼기: 모든 노선 합으로 21~23시와 00~05시 운행이 둘 다 있는 밤만 남긴다
    eve = runs[runs['h'].isin(EVE)].groupby('night')['v'].sum()
    late = runs[runs['h'].isin(LATE)].groupby('night')['v'].sum()
    good = sorted(set(eve[eve > 0].index) & set(late[late > 0].index))
    all_n = sorted(set(runs['night']) | set(loads['night']) | set(boards['night']))
    dropped = [n for n in all_n if n not in set(good)]
    runs, boards, loads = (df[df['night'].isin(good)].copy() for df in (runs, boards, loads))
    print(f'반쪽 밤, 운행 없는 밤 {len(dropped)}개 뺌: ' + ', '.join(str(n) for n in dropped[:20]), flush=True)
    for df in (runs, boards, loads):
        df['type'] = [ntype(n, hs) for n in df['night']]
    cv_now = {}
    if os.path.exists(CVF):
        for r in csv.DictReader(open(CVF, encoding='utf-8-sig')):
            try:
                cv_now[r['노선_ID']] = float(r['CV_정류소중앙값'])
            except (KeyError, ValueError):
                pass
    cv_src = f'로거 실측(s1_cv_measure.py, {len(cv_now)}개 노선)' if cv_now else f'가정값 {CV}'
    # 운행 시간(분): 기본정보의 첫차~막차
    base = sorted(glob.glob(os.path.join(P, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_기본정보_*.csv')))[-1]
    span = {}
    for r in csv.DictReader(open(base, encoding='utf-8-sig')):
        if r['노선ID'] in CITY:
            a = dt.datetime.strptime(r['firstBusTm'][:12], '%Y%m%d%H%M')
            b = dt.datetime.strptime(r['lastBusTm'][:12], '%Y%m%d%H%M')
            span[r['노선ID']] = (b - a).total_seconds() / 60
    rows, summary, sens = [], [], []
    for typ in ('평일', '휴일전날', '전체'):
        R = runs if typ == '전체' else runs[runs['type'] == typ]
        B = boards if typ == '전체' else boards[boards['type'] == typ]
        L = loads if typ == '전체' else loads[loads['type'] == typ]
        nights = R['night'].nunique()
        # 노선별 하룻밤 운행: 정류장별 밤 합계의 중앙값 → 밤 평균
        per_stop = R.groupby(['노선_ID', 'night', '정류장_ID'])['v'].sum()
        n_r = per_stop.groupby(level=[0, 1]).median().groupby(level=0).mean()
        b_r = B.groupby(['노선_ID', 'night'])['v'].sum().groupby(level=0).mean()
        # 구간별 '운행 1회당 재차' = 밤 전체 재차합 / 그 구간 출발 정류장의 밤 전체 통과 횟수
        # (시간대별로 나누면 재차와 통과의 시간 귀속이 달라 과대 추정되므로 밤 전체로 본다)
        lsum = L.groupby(['노선_ID', '출발_정류장_ID'])['v'].sum()
        rsum = R.groupby(['노선_ID', '정류장_ID'])['v'].sum()
        rsum.index = rsum.index.set_names(['노선_ID', '출발_정류장_ID'])
        j = pd.concat([lsum.rename('load'), rsum.rename('runs')], axis=1).dropna()
        j = j[j['runs'] >= nights]
        j['per_run'] = j['load'] / j['runs']
        pk = j.reset_index().sort_values('per_run').groupby('노선_ID').tail(1).set_index('노선_ID')
        routes = [r for r in CITY if r in n_r.index and r in b_r.index and r in span]
        n0 = {r: max(1, int(round(n_r[r]))) for r in routes}
        Lp = {r: float(pk.loc[r, 'per_run']) if r in pk.index else 0.0 for r in routes}
        total = sum(n0.values())

        cvr = {r: cv_now.get(r, CV) for r in routes}

        def wait_min(r, f):
            return span[r] / f / 2 * (1 + cvr[r] ** 2)

        def cost(r, f):
            return W_WAIT * b_r[r] * wait_min(r, f) + K_OVER * max(0.0, Lp[r] * n0[r] - CAP * f)

        scen = {'현행': n0}
        scen['A_점진(±2회)'] = greedy(routes, total, {r: max(1, n0[r] - 2) for r in routes}, {r: n0[r] + 2 for r in routes}, cost)
        scen['B_자유(1시간 1대 이상)'] = greedy(routes, total, {r: max(2, math.ceil(span[r] / 60)) for r in routes}, {r: 2 * n0[r] for r in routes}, cost)
        scen['C_배차간격 고르게(CV 0.4)'] = dict(n0)
        for cap in CAPS:
            for nm in ('현행', 'A_점진(±2회)'):
                ff = scen[nm]
                if ff:
                    sens.append({'밤유형': typ, '정원': cap, '시나리오': nm,
                                 '정원초과노선': ' '.join(CITY[r] for r in routes if Lp[r] * n0[r] / ff[r] > cap),
                                 '정원초과인원(밤)': round(sum(max(0.0, Lp[r] * n0[r] - cap * ff[r]) for r in routes))})
        scen['D_A+배차간격 고르게'] = scen['A_점진(±2회)']
        for name, f in scen.items():
            if f is None:
                continue
            bt = sum(b_r[r] for r in routes)
            good = name.startswith(('C_', 'D_'))
            avg_wait = sum(b_r[r] * span[r] / f[r] / 2 * (1 + (min(cvr[r], CV_GOOD) if good else cvr[r]) ** 2) for r in routes) / bt
            over_routes = [CITY[r] for r in routes if Lp[r] * n0[r] / f[r] > CAP]
            over_pax = sum(max(0.0, Lp[r] * n0[r] - CAP * f[r]) for r in routes)
            summary.append({'밤유형': typ, '밤수': nights, '시나리오': name, '총운행': sum(f.values()),
                            '승차(밤평균)': round(bt), '평균대기(분)': round(avg_wait, 1),
                            '정원초과노선수': len(over_routes), '정원초과노선': ' '.join(over_routes),
                            '정원초과인원(밤)': round(over_pax), '목적함수(인·분)': round(sum(cost(r, f[r]) for r in routes))})
        for r in routes:
            rows.append({'밤유형': typ, '노선': CITY[r], '노선_ID': r, '운행시간(분)': round(span[r]), '승차(밤평균)': round(b_r[r]),
                         '배차CV(사용값)': round(cvr[r], 2),
                         '최대구간_운행1회당재차(현행)': round(Lp[r], 1), '현행운행': n0[r],
                         '현행배차(분)': round(span[r] / n0[r], 1),
                         **{f'{k}_운행': (v[r] if v else '') for k, v in scen.items() if k not in ('현행', 'C_배차간격 고르게(CV 0.4)', 'D_A+배차간격 고르게')},
                         **{f'{k}_배차(분)': (round(span[r] / v[r], 1) if v else '') for k, v in scen.items() if k not in ('현행', 'C_배차간격 고르게(CV 0.4)', 'D_A+배차간격 고르게')},
                         **{f'{k}_최대구간_운행1회당재차': (round(Lp[r] * n0[r] / v[r], 1) if v else '') for k, v in scen.items() if k not in ('현행', 'C_배차간격 고르게(CV 0.4)', 'D_A+배차간격 고르게')}})
    pd.DataFrame(rows).to_csv(os.path.join(OUT, '노선별_운행재배분.csv'), index=False, encoding='utf-8-sig')
    sm = pd.DataFrame(summary)
    sm.to_csv(os.path.join(OUT, '요약.csv'), index=False, encoding='utf-8-sig')
    sn = pd.DataFrame(sens)
    sn.to_csv(os.path.join(OUT, '정원_민감도.csv'), index=False, encoding='utf-8-sig')
    lines = [f'=== 운행 재배분 (총 운행 고정)  {dt.datetime.now():%Y-%m-%d %H:%M} ===',
             f'기간: 밤 {NIGHT_FROM}~{NIGHT_TO} 중 반쪽 밤 {len(dropped)}개 뺌({", ".join(str(n) for n in dropped[:8])}{" …" if len(dropped) > 8 else ""}), '
             f'가정: 대기가중 {W_WAIT}, 배차 변동계수 {cv_src}, 정원 {CAP}명(민감도 {"/".join(map(str, CAPS))}), 초과 벌점 {K_OVER}분',
             '평균 대기는 승객이 아무 때나 온다고 본 모형값']
    for _, s in sm.iterrows():
        lines.append(f"[{s['밤유형']}, {s['시나리오']}] 총운행 {s['총운행']}회, 평균대기 {s['평균대기(분)']}분, "
                     f"정원초과 {s['정원초과노선수']}개 노선({s['정원초과노선']}), 초과인원 {s['정원초과인원(밤)']}명/밤")
    for _, s in sn.iterrows():
        if s['밤유형'] == '휴일전날':
            lines.append(f"[정원 {s['정원']}명, 휴일전날, {s['시나리오']}] 정원초과 {s['정원초과인원(밤)']}명/밤 ({s['정원초과노선'] or '없음'})")
    lines.append(f'출력: {os.path.relpath(OUT, P)}')
    print('\n'.join(lines), flush=True)
    with open(os.path.join(MEMO, '1단계_운행재배분_결과.txt'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')


if __name__ == '__main__':
    main()
