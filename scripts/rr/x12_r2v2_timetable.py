"""R2 v2 +10대 최종안(decide_final '10'): 새 노선 셋의 휴게시간을 지키는 시간표

규칙: 여객자동차 운수사업법 시행규칙 제44조의6에 따라 1회 운행시간 2시간 미만 10분, 2시간 이상 4시간 미만 15분,
4시간 이상 30분 이상 휴게시간 + 운영 규칙: 모든 노선 최소 15분.
새 노선은 차고지 → 회차 → 차고지 순환이 1회 운행(회차지에서 쉬지 않음): 휴게시간은 차고지에서.

달리는 시간(분)은 R2 평가기와 같은 값: rr_net.Net(같은 정류소 순서)의 순환 시간 − LAYOVER(10분).
모형 배차는 rr_eval5.Night.h_new = (달리는 시간 + L_new) / 대수 (L_new = 현행 노선 회차 대기 중앙값, 밤 종류별).
시간표는 분 단위: 계획 운행시간 = 올림(달리는 시간), 배차 h(정수 분), 대수 n → 차마다 휴게시간 = n × h − 계획 운행시간.
  min  : 휴게 규칙을 지키는 가장 짧은 정수 배차 = 올림((계획 운행시간 + 휴게시간) / n). 두 밤 종류 같음(달리는 시간이 같음)
  model: 모형 배차를 정수 분으로 올림(모형보다 자주 다니지 않음)
첫 출발 --first(기본 23:30, 지금 N버스 주 노선 첫차), 마지막 출발 = --end(기본 04:00) − h 이후 첫 자리
  → 모든 정류소 및 두 방향이 --end 전까지 h 안에 한 대씩 지남(R2 평가 창 01~03시를 다 덮음).

사용(몇 초): python scripts/rr/x12_r2v2_timetable.py [--first 23:30 --end 04:00 --tag <YYYYMMDD>]
  시험만: python scripts/rr/x12_r2v2_timetable.py --test
결과: 04_실행파일_메모/결과메모/2단계_노선재설계/R2v2_B10_휴게시간표_<tag>.md, .csv(차례별 시간표), _요약.csv
"""
import os, sys, math, json, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
os.environ.setdefault('RR_POP', 'v2')
os.environ.setdefault('RR_PTS', 'pop')
os.environ.setdefault('RR_EVAL_TAG', 'op_p2')
os.environ.setdefault('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'))

REST_MIN = 15          # 운영 규칙: 모든 노선 최소 15분
NIGHT_TYPES = ['평일', '휴일전날']
RUN_FACTORS = [1.00, 1.05, 1.10, 1.20]   # 달리는 시간 민감도(밤 교통 및 승하차 지체)


def legal_rest(c):
    """시행규칙 제44조의6: 1회 운행시간 c(분)에 대한 최소 휴게시간(분)"""
    return 10 if c < 120 else (15 if c < 240 else 30)


def rest_req(c):
    return max(legal_rest(c), REST_MIN)


def hhmm(t):
    t = int(round(t))
    return f'{(t // 60) % 24:02d}:{t % 60:02d}'


def parse_hhmm(s):
    h, m = map(int, s.split(':'))
    t = h * 60 + m
    return t - 1440 if h >= 12 else t          # 12시 이후는 전날 밤(23:30 → −30)


def min_headway(cs, n):
    """계획 운행시간 cs(정수 분), n대로 휴게 규칙을 지키는 가장 짧은 정수 배차"""
    return math.ceil((cs + rest_req(cs)) / n)


def build(h, n, cs, first, end):
    """배차 h, n대 및 계획 운행시간 cs → 차례(trip) 목록. k번째 출발은 차 (k mod n)+1, 같은 차의 다음 출발은 k+n"""
    deps, k = [], 0
    while True:
        t = first + k * h
        deps.append(t)
        if t >= end - h:
            break
        k += 1
    rows = []
    for k, t in enumerate(deps):
        nxt = deps[k + n] if k + n < len(deps) else None
        rows.append({'trip': k + 1, 'vehicle': k % n + 1, 'dep': t, 'arr': t + cs,
                     'rest_after': (nxt - (t + cs)) if nxt is not None else None})
    return rows


def summarize(rows, n):
    veh = {}
    for r in rows:
        v = veh.setdefault(r['vehicle'], [r['dep'], r['arr']])
        v[0] = min(v[0], r['dep']); v[1] = max(v[1], r['arr'])
    duty = [b - a for a, b in veh.values()]
    rests = [r['rest_after'] for r in rows if r['rest_after'] is not None]
    return {'trips': len(rows), 'first_dep': hhmm(rows[0]['dep']), 'last_dep': hhmm(rows[-1]['dep']), 'last_arr': hhmm(rows[-1]['arr']),
            'last_arr_any': hhmm(max(r['arr'] for r in rows)), 'min_rest': min(rests) if rests else None,
            'veh_hours': round(sum(duty) / 60, 2), 'max_duty_h': round(max(duty) / 60, 2)}


def selftest():
    """손 계산 대조(코드 시험)"""
    assert legal_rest(119.9) == 10 and legal_rest(120) == 15 and legal_rest(239) == 15 and legal_rest(240) == 30
    assert rest_req(58) == 15 and rest_req(130) == 15 and rest_req(250) == 30
    # C0092 손 계산: 달리는 117.639분 → 계획 118분, 휴게 15분, 4대 → (118+15)/4 = 33.25 → 34분, 차마다 휴게 4 × 34 − 118 = 18분
    assert math.ceil(117.639) == 118 and min_headway(118, 4) == 34 and 4 * 34 - 118 == 18
    # C0147 손 계산: 58.054 → 59분, (59+15)/2 = 37 → 37분, 휴게 2 × 37 − 59 = 15분(딱 맞음)
    assert min_headway(59, 2) == 37 and 2 * 37 - 59 == 15
    # 시간표: 23:30부터 35분 배차, 4대, 118분, 04:00 − 35 = 03:25 이후 첫 자리 = 03:35(8번째)
    R = build(35, 4, 118, parse_hhmm('23:30'), parse_hhmm('04:00'))
    assert [hhmm(r['dep']) for r in R] == ['23:30', '00:05', '00:40', '01:15', '01:50', '02:25', '03:00', '03:35']
    assert [r['vehicle'] for r in R] == [1, 2, 3, 4, 1, 2, 3, 4]
    assert R[0]['rest_after'] == 4 * 35 - 118 == 22 and R[-1]['rest_after'] is None
    S = summarize(R, 4)
    assert S['last_arr'] == '05:33' and S['min_rest'] == 22
    # 차 1: 23:30 → 01:50 출발 + 118 = 03:48 도착 → 4.30시간, 차 4: 01:15 → 03:35 + 118 = 05:33 → 4.30시간 → 합 17.2시간
    assert S['veh_hours'] == round(4 * (140 + 118) / 60, 2)
    print('[시험] 손 계산 대조 통과(휴식 규칙, 배차, 시간표, 차 시간)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--first', default='23:30')
    ap.add_argument('--end', default='04:00')
    ap.add_argument('--tag', default='20261216')
    ap.add_argument('--budget', default='10')
    ap.add_argument('--test', action='store_true')
    a = ap.parse_args()
    selftest()
    if a.test:
        return
    _argv = sys.argv
    sys.argv = [_argv[0], 'sens']
    sys.path.insert(0, HERE)
    import rr_eval5 as ev
    import rr_net as rn
    sys.argv = _argv
    import pandas as pd
    fin = json.load(open(os.path.join(ev.OUT, 'sens', 'decide_final.json'), encoding='utf-8'))[a.budget]
    byc = {r['cid']: r for r in ev.load_pool()}
    NT = {nt: ev.Night(nt) for nt in NIGHT_TYPES}
    first, end = parse_hhmm(a.first), parse_hhmm(a.end)
    tt_rows, sum_rows, sens_rows = [], [], []
    for cid, n in fin['add']:
        rec = byc[cid]
        run = {}
        for nt in NIGHT_TYPES:
            net = rn.Net(NT[nt].data, [{'name': cid, 'stops': rec['stops'], 'headway': 30.0}])
            run[nt] = float(net.cycle[0] - rn.LAYOVER)
        assert abs(run['평일'] - run['휴일전날']) < 1e-9, '두 밤 종류의 달리는 시간이 다름: 이 스크립트는 같다고 봄'
        c = run['평일']
        assert abs((rec['cycle_min'] - rn.LAYOVER) - c) < 0.06, (cid, rec['cycle_min'], c)   # 풀 기록(소수 첫째 자리)과 같음
        cs = math.ceil(c)
        hmin = min_headway(cs, n)
        name = f"{rec.get('A_nm', '')}↔{rec.get('B_nm', '')}"
        for nt in NIGHT_TYPES:
            N = NT[nt]
            hm = float(N.h_new(c, n))
            for variant, h in [('min', hmin), ('model', math.ceil(hm - 1e-9))]:
                R = build(h, n, cs, first, end)
                S = summarize(R, n)
                assert S['min_rest'] is None or S['min_rest'] >= rest_req(cs), (cid, nt, variant, S)
                for r in R:
                    tt_rows.append({'cid': cid, 'n_veh': n, 'night_type': nt, 'variant': variant, 'headway_min': h, 'trip': r['trip'], 'vehicle': r['vehicle'],
                                    'dep_garage': hhmm(r['dep']), 'arr_garage': hhmm(r['arr']), 'run_sched_min': cs,
                                    'rest_after_min': r['rest_after'], 'rest_req_min': rest_req(cs)})
                sum_rows.append({'cid': cid, 'name': name, 'garage': rec.get('garage_nm', ''), 'garage_deadhead_km': rec.get('garage_deadhead_km'),
                                 'turn_kind': rec.get('turn_kind', ''), 'n_stops': rec.get('n_stops'), 'n_veh': n, 'night_type': nt,
                                 'run_model_min': round(c, 3), 'run_sched_min': cs, 'legal_rest_min': legal_rest(cs), 'rest_req_min': rest_req(cs),
                                 'L_new_min': round(N.L_new, 3), 'h_model_min': round(hm, 3), 'h_min_exact': round((c + rest_req(c)) / n, 3),
                                 'variant': variant, 'headway_min': h, 'rest_at_headway_min': n * h - cs, **S})
            for f in RUN_FACTORS:
                cf = c * f; csf = math.ceil(cf)
                sens_rows.append({'cid': cid, 'n_veh': n, 'night_type': nt, 'run_factor': f, 'run_min': round(cf, 2), 'rest_req_min': rest_req(csf),
                                  'h_min_int': min_headway(csf, n), 'h_model_min': round(hm, 2),
                                  'model_h_holds': bool(csf + rest_req(csf) <= n * hm + 1e-9),
                                  'veh_needed_for_model_h': math.ceil((csf + rest_req(csf)) / hm - 1e-9),
                                  'run_breakeven_min': round(n * hm - rest_req(cs), 2)})
    od = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_노선재설계')
    os.makedirs(od, exist_ok=True)
    base = os.path.join(od, f'R2v2_B10_휴게시간표_{a.tag}')
    pd.DataFrame(tt_rows).to_csv(base + '.csv', index=False, encoding='utf-8-sig')
    S = pd.DataFrame(sum_rows); S.to_csv(base + '_요약.csv', index=False, encoding='utf-8-sig')
    X = pd.DataFrame(sens_rows); X.to_csv(base + '_민감도.csv', index=False, encoding='utf-8-sig')
    print(S.to_string()); print(X.to_string())
    write_md(base, pd.DataFrame(tt_rows), S, X, a)
    print('[저장]', base + '.csv', base + '_요약.csv', base + '_민감도.csv', base + '.md')


def write_md(base, T, S, X, a):
    import time as _t
    L = ['# R2 v2 +10대 최종안: 새 노선 셋의 휴게시간 지키는 시간표', '',
         f'- 만든 때: {_t.strftime("%Y-%m-%d %H:%M")}, 코드 `scripts/rr/x12_r2v2_timetable.py --first {a.first} --end {a.end}` (손 계산 대조 시험 포함, 몇 초)',
         '- 계획: `02_가공데이터/2단계_노선재설계/out/eval5_op_p2/sens/decide_final.json` "10" = C0092(4대) + C0263(4대) + C0147(2대)',
         '- 휴게 규칙: 시행규칙 제44조의6(1회 운행 2시간 미만 10분, 2~4시간 15분, 4시간 이상 30분) + 모든 노선 최소 15분. 새 노선은 차고지 → 회차 → 차고지 한 바퀴가 1회 운행, 쉼은 차고지에서.',
         '- 달리는 시간 = R2 평가기 망(rr_net.Net, 밤 구간 시간 t_night)의 한 바퀴 − LAYOVER 10분. 두 밤 종류 같음. 모형 배차 = (달리는 시간 + L_new) / 대수, L_new = 현행 노선 쉼 중앙값(평일 21.7분, 휴일전날 18.7분).',
         f'- 시간표: 분 단위(계획 운행시간 = 달리는 시간 올림), 첫 출발 {a.first}(지금 N버스 노선 첫차가 대개 23:30~23:40), 마지막 출발 = {a.end} − 배차 이후 첫 자리(모든 정류소, 두 방향을 {a.end} 전까지 배차 안에 덮음 = 평가 창 01~03시 포함). min = 쉼 규칙을 지키는 가장 짧은 정수 배차, model = 모형 배차를 정수 분으로 올림.',
         '', '## 1. 노선마다: 지킬 수 있는 배차와 모형 배차', '',
         '| 노선 | 대수 | 달리는 시간(분) | 계획 운행(분) | 법정 쉼 → 적용 쉼(분) | 지킬 수 있는 최소 배차(분, 정확 → 정수) | 모형 배차 평일 / 휴일전날(분) | 모형 배차 유지 한계 운행시간 평일 / 휴일전날(분) |',
         '|---|---|---|---|---|---|---|---|']
    for cid, g in S[S.variant == 'min'].groupby('cid', sort=False):
        wd, he = g[g.night_type == '평일'].iloc[0], g[g.night_type == '휴일전날'].iloc[0]
        xb = X[(X.cid == cid) & (X.run_factor == 1.0)].set_index('night_type')
        L.append(f"| {cid} {wd['name']} | {int(wd.n_veh)} | {wd.run_model_min:.1f} | {int(wd.run_sched_min)} | {int(wd.legal_rest_min)} → {int(wd.rest_req_min)} | "
                 f"{wd.h_min_exact:.2f} → {int(wd.headway_min)} | {wd.h_model_min:.1f} / {he.h_model_min:.1f} | {xb.loc['평일', 'run_breakeven_min']:.1f} / {xb.loc['휴일전날', 'run_breakeven_min']:.1f} |")
    L += ['', '→ 세 노선 모두 지킬 수 있는 최소 배차가 모형 배차보다 짧음: 계획 대수로 모형 배차를 휴게 규칙 안에서 낼 수 있음(모형의 쉼 L_new 18.7~21.7분 ≥ 15분).', '',
          '## 2. 시간표 요약(밤 종류, 배차안마다)', '',
          '| 노선 | 밤 | 배차안 | 배차(분) | 차마다 쉼(분) | 출발 횟수 | 첫 출발 | 마지막 출발 | 마지막 도착(차고지) | 차 시간 합(시간) | 차 한 대 최장(시간) |',
          '|---|---|---|---|---|---|---|---|---|---|---|']
    for r in S.itertuples():
        L.append(f'| {r.cid} | {r.night_type} | {r.variant} | {r.headway_min} | {r.rest_at_headway_min} | {r.trips} | {r.first_dep} | {r.last_dep} | {r.last_arr} | {r.veh_hours:.2f} | {r.max_duty_h:.2f} |')
    L += ['', '## 3. 달리는 시간이 늘면(밤 교통, 승하차 지체 민감도)', '',
          '| 노선 | 밤 | 달리는 시간 배수 | 달리는 시간(분) | 최소 정수 배차(분) | 모형 배차(분) | 계획 대수로 모형 배차 유지 | 모형 배차에 필요한 대수 |', '|---|---|---|---|---|---|---|---|']
    for r in X.itertuples():
        L.append(f"| {r.cid} | {r.night_type} | ×{r.run_factor:.2f} | {r.run_min:.1f} | {r.h_min_int} | {r.h_model_min:.1f} | {'예' if r.model_h_holds else '아니오'} | {r.veh_needed_for_model_h} |")
    L += ['', '## 4. 시간표(배차안 model, 평일): 전체는 csv', '']
    for cid, g in T[(T.variant == 'model') & (T.night_type == '평일')].groupby('cid', sort=False):
        L.append(f"- {cid} ({int(g.headway_min.iloc[0])}분, {int(g.n_veh.iloc[0])}대): " + ', '.join(f'{d}(차{v})' for d, v in zip(g.dep_garage, g.vehicle)))
    L += ['', '## 5. 읽을 때 주의', '',
          '- 달리는 시간은 01~03시 밤 구간 시간(t_night) 기준: 23:30~00:30 첫 바퀴는 더 걸릴 수 있음(3절 민감도). ×1.10이면 최소 정수 배차가 C0092 37분, C0263 33분으로 모형 배차(34.1~34.8, 30.6~31.4분)보다 길어지고, 모형 배차를 지키려면 노선마다 1대가 더 필요(×1.05 휴일전날은 정확한 모형 배차보다 1분 안쪽으로 김). C0147은 ×1.10(휴일전날), ×1.20(평일)부터 1대가 더 필요.',
          '- 쉼은 차고지에서만 셈(회차지 쉼 없음). 차고지 ↔ 첫 정류소 빈차 운행(C0147 3.96km)과 출고, 입고 시간은 넣지 않음.',
          '- 마지막 출발 기준(--end)과 첫 출발(--first)은 바꿀 수 있음. 이 시간표의 마지막 도착은 05:14~05:33(C0147은 04:23~04:48).',
          '- 차 한 대 최장 근무(첫 출발~마지막 도착)는 위 2절: 운전자 교대, 하루 근무 한도는 이 계산에 넣지 않음.',
          '- 계획은 생활인구 표본점으로 고름(출처: 서울특별시·KT, 서울시 통신데이터)']
    open(base + '.md', 'w', encoding='utf-8').write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
