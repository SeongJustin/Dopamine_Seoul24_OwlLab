"""근무 간격 점검: 시간표에서 차량 블록(= 운전자 한 명의 그날 근무)을 만들고, 근무와 다음 근무 사이 간격을 법정 최소와 견줌

무엇을 봄:
  (1) 근무 안 쉼: 블록 안에서 이어지는 두 운행 사이(앞 운행 도착 → 다음 출발)가 휴식 규칙(REST_RULE, rest_fleet_check와 같은 셈)의 쉼 이상인지
  (2) 근무 사이 간격: 앞 근무 끝(마지막 도착 + 마무리 --post-min분) → 다음 근무 시작(첫 출발 − 준비 --pre-min분)이 --min-gap-h시간 이상인지.
      근거로 든 조항: 여객자동차 운수사업법 시행규칙 제44조의6 제4항: 조문 문구와 적용 범위(시내버스,
      근무 사이 휴식 시간의 정의)는 확정하지 않음 → 기본 8시간, --min-gap-h로 바꿈.
근무표(누가 어느 날 어느 블록을 모는지)가 없으면 근무 사이 간격은 '확인 불가'이므로 두 경우를 셈:
  same  = 같은 운전자가 밤마다 같은 블록(같은 노선 및 같은 순번)을 몲 → 간격 = 24시간 − 근무 길이
  worst = 같은 노선(차고지)의 아무 운전자나 다음 밤 아무 블록을 몲 → 간격 = 다음 밤 가장 이른 시작 + 24시간 − 오늘 가장 늦은 끝(노선마다)
  밤 종류가 둘이면(평일 및 휴일전날) 평일→평일, 평일→휴일전날, 휴일전날→평일(휴일 밤은 모형에 없어 평일로 대신)을 모두 셈.
근무표 CSV를 주면(--roster, 열: driver,start,end[,route], 시각 'YYYY-MM-DD HH:MM') 운전자마다 이어지는 근무 사이 간격을 그대로 점검.

블록 만들기: 노선 및 출발 끝(기점)마다 운행을 출발 순으로 놓고, 쉼이 끝난 차(도착 + 규칙 쉼 ≤ 출발, 같은 시각이면 다시 씀) 가운데 가장 먼저 빈 차에
붙임(없으면 새 차). 이 방식의 차량 수 = rest_fleet_check.need(기점별)와 같음(구간 그래프의 최소 색칠): 회귀 시험이 확인.
시각: 시나리오 json의 분(0 = 그날 밤 0시, 음수 = 23시대), 운행 시각은 fastcost5.plan_matrix(rest_fleet_check.run_times)와 같음.

쓰기: python scripts/opt2/duty_gap_check.py [--wd <안>] [--he <안>] [--rule LAW_RT] [--min-gap-h 8] [--pre-min 0] [--post-min 0]
                                           [--roster 근무표.csv] [--out <폴더>] [--test]
      안 기본값 = 최종 무증차 안(평일 jointgms10p15s16_optx_law_rb_final_wd 및 휴일전날 jointgms10p15s16_optx_law)
      환경 변수 OPT2_DATA(운행일 자료 폴더)는 다른 opt2 도구와 같음.
출력: <out>/duty_gap_<규칙>_blocks.csv(블록마다), _gaps.csv(근무 사이) 및 _요약.md, 근무표가 있으면 _roster.csv. 위반이 있으면 종료 코드 3.
"""
import os, sys, json, heapq, argparse, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

NT = {'wd': '평일', 'he': '휴일전날'}
DEF_PLAN = {'wd': 'jointgms10p15s16_optx_law_rb_final_wd', 'he': 'jointgms10p15s16_optx_law'}
DAY = 1440.0


def hhmm(t):
    """밤 기준 분 → 'HH:MM'(0 = 0시, 음수 = 전날 23시대, 1440 넘으면 다음 날)"""
    m = int(round(float(t))) % 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def chain(items):
    """items = [(출발, 도착, 쉼, 이름)] 한 기점 → 블록 목록 [[item, ...]]. 가장 먼저 빈 차에 붙임(같은 시각이면 다시 씀)"""
    blocks, heap = [], []
    for it in sorted(items, key=lambda x: (x[0], x[1])):
        s, e, rest = it[0], it[1], it[2]
        if heap and heap[0][0] <= s:
            _, b = heapq.heappop(heap)
        else:
            b = len(blocks)
            blocks.append([])
        blocks[b].append(it)
        heapq.heappush(heap, (e + rest, b))
    return blocks


def plan_blocks(net, sc, rule, pre=0.0, post=0.0):
    """시나리오 → 블록 줄 목록(dict). 노선 및 기점별 chain"""
    import rest_fleet_check as rf
    rows = []
    for rt in sorted(sc):
        runs = sc[rt]
        if rt not in net.r or not runs:
            continue
        r = net.r[rt]
        s0s, st, en, h1 = rf.run_times(r, runs)
        rs = rf.rests(r, runs, rule)
        for s0 in np.unique(s0s):
            m = np.where(s0s == s0)[0]
            items = [(float(st[i]), float(en[i]), float(rs[i]), int(i)) for i in m]
            for k, b in enumerate(sorted(chain(items), key=lambda b: b[0][0])):
                gaps = [b[j + 1][0] - b[j][1] for j in range(len(b) - 1)]
                need = [b[j][2] for j in range(len(b) - 1)]
                rows.append({'route': rt, 'depot': int(s0), 'block': k, 'trips': len(b),
                             'start': b[0][0] - pre, 'end': b[-1][1] + post,
                             'span_min': b[-1][1] - b[0][0] + pre + post,
                             'drive_max_min': max(x[1] - x[0] for x in b),
                             'inner_gaps': [round(g, 2) for g in gaps], 'inner_need': need,
                             'inner_ok': all(g >= q - 1e-9 for g, q in zip(gaps, need))})
    return rows


def gaps_between(A, B, nA, nB, min_gap):
    """A 밤 블록 → B 밤(다음 날) 블록 사이 간격. same(노선, 기점 및 순번이 같은 블록)과 worst(노선마다 늦은 끝 → 이른 시작)"""
    out = []
    keyB = {(x['route'], x['depot'], x['block']): x for x in B}
    for x in A:
        y = keyB.get((x['route'], x['depot'], x['block']))
        if y is None:
            continue
        g = y['start'] + DAY - x['end']
        out.append({'case': 'same', 'from': nA, 'to': nB, 'route': x['route'], 'depot': x['depot'], 'block': x['block'],
                    'end': hhmm(x['end']), 'next_start': hhmm(y['start']), 'gap_h': round(g / 60, 3), 'ok': g >= min_gap * 60 - 1e-9})
    for rt in sorted({x['route'] for x in A} & {x['route'] for x in B}):
        e = max(x['end'] for x in A if x['route'] == rt)
        s = min(x['start'] for x in B if x['route'] == rt)
        g = s + DAY - e
        out.append({'case': 'worst', 'from': nA, 'to': nB, 'route': rt, 'depot': -1, 'block': -1,
                    'end': hhmm(e), 'next_start': hhmm(s), 'gap_h': round(g / 60, 3), 'ok': g >= min_gap * 60 - 1e-9})
    return out


def roster_check(path, min_gap):
    """근무표 CSV(driver,start,end[,route]) → 운전자마다 이어지는 근무 사이 간격"""
    import pandas as pd
    R = pd.read_csv(path)
    need = {'driver', 'start', 'end'}
    if not need <= set(R.columns):
        raise SystemExit(f'[ERROR] 근무표 열이 모자람: {sorted(need - set(R.columns))}')
    R['start'] = pd.to_datetime(R['start'])
    R['end'] = pd.to_datetime(R['end'])
    bad_dur = R[R.end <= R.start]
    if len(bad_dur):
        raise SystemExit(f'[ERROR] 끝이 시작보다 이르거나 같은 근무 {len(bad_dur)}줄(첫 줄 {bad_dur.index[0]})')
    rows = []
    for d, g in R.sort_values(['driver', 'start']).groupby('driver', sort=True):
        g = g.reset_index(drop=True)
        for i in range(len(g) - 1):
            gap = (g.start[i + 1] - g.end[i]).total_seconds() / 3600.0
            rows.append({'driver': d, 'end': str(g.end[i]), 'next_start': str(g.start[i + 1]),
                         'gap_h': round(gap, 3), 'ok': gap >= min_gap - 1e-9, 'overlap': gap < 0})
    return rows


def self_test():
    """손 계산 대조(자료 없이 돎)"""
    ok = True

    def check(name, got, want):
        nonlocal ok
        good = got == want
        ok &= good
        print(f'  [{"통과" if good else "실패"}] {name}: {got!r} (손 계산 {want!r})')

    print('[시험] 근무 간격 점검 duty_gap_check')
    # 1) 블록 만들기: 한 기점, 운행 (출발, 도착, 쉼): A 23:00~01:00 쉼15, B 23:30~01:20 쉼10, C 01:15~03:00 쉼15, D 01:30~03:10 쉼15
    #    C 출발 01:15: A는 01:15에 빔(01:00+15, 같은 시각 → 다시 씀) → A 및 C 한 블록 / D 01:30: B는 01:30에 빔 → B 및 D. 차 2대
    it = [(-60.0, 60.0, 15.0, 'A'), (-30.0, 80.0, 10.0, 'B'), (75.0, 180.0, 15.0, 'C'), (90.0, 190.0, 15.0, 'D')]
    bl = chain(it)
    check('블록 수', len(bl), 2)
    check('블록 구성', sorted([[x[3] for x in b] for b in bl]), [['A', 'C'], ['B', 'D']])
    # 쉼이 1분 모자라면(C 출발 01:14) 새 차 → 3대
    it2 = [(-60.0, 60.0, 15.0, 'A'), (-30.0, 80.0, 10.0, 'B'), (74.0, 180.0, 15.0, 'C'), (90.0, 190.0, 15.0, 'D')]
    check('쉼 1분 모자라면 블록 수', len(chain(it2)), 3)
    # 2) 근무 사이 간격: 같은 블록을 밤마다: 23:00 시작(−60) 및 03:00 끝(180) → 24h − 4h = 20h
    A = [{'route': 'X', 'depot': 0, 'block': 0, 'start': -60.0, 'end': 180.0}]
    g = gaps_between(A, A, '평일', '평일', 8.0)
    check('같은 블록 간격(시간)', [x['gap_h'] for x in g if x['case'] == 'same'], [20.0])
    # worst: 오늘 늦은 끝 05:10(310) 및 다음 밤 이른 시작 23:30(−30) → −30 + 1440 − 310 = 1100분 = 18.333h
    A2 = [{'route': 'X', 'depot': 0, 'block': 0, 'start': -30.0, 'end': 200.0}, {'route': 'X', 'depot': 0, 'block': 1, 'start': 10.0, 'end': 310.0}]
    g2 = gaps_between(A2, A2, '평일', '평일', 8.0)
    check('worst 간격(시간)', [x['gap_h'] for x in g2 if x['case'] == 'worst'], [round(1100 / 60, 3)])
    # 3) 근무표: 05:10 끝 → 같은 날 13:00 시작 = 470분 < 480분 → 위반 / 05:10 끝 → 23:30 시작 = 1100분 → 통과
    import tempfile
    fd, p = tempfile.mkstemp(suffix='.csv')
    os.close(fd)
    with open(p, 'w', encoding='utf-8') as f:
        f.write('driver,start,end\n'
                'd1,2026-12-18 23:30,2026-12-19 05:10\n'
                'd1,2026-12-19 13:00,2026-12-19 17:00\n'
                'd2,2026-12-18 23:30,2026-12-19 05:10\n'
                'd2,2026-12-19 23:30,2026-12-20 05:10\n')
    rr = roster_check(p, 8.0)
    os.remove(p)
    check('근무표 간격(시간)', [(x['driver'], x['gap_h'], x['ok']) for x in rr], [('d1', round(470 / 60, 3), False), ('d2', round(1100 / 60, 3), True)])
    # 4) 경계: 정확히 8시간이면 통과
    check('정확히 8시간', gaps_between([{'route': 'X', 'depot': 0, 'block': 0, 'start': 0.0, 'end': 960.0}],
                                         [{'route': 'X', 'depot': 0, 'block': 0, 'start': 0.0, 'end': 960.0}], 'a', 'b', 8.0)[0]['ok'], True)
    return ok


def regress(net, sc, rule):
    """블록 수 = rest_fleet_check.need(기점별)인지"""
    import rest_fleet_check as rf
    bad = []
    rows = plan_blocks(net, sc, rule)
    for rt, runs in sc.items():
        if rt not in net.r or not runs:
            continue
        a = sum(1 for x in rows if x['route'] == rt)
        b = rf.need(net.r[rt], runs, rule)
        if a != b:
            bad.append((rt, a, b))
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--wd', default=DEF_PLAN['wd'], help='평일 안 이름(scen_v6_<안>_평일.json), 빈 문자열이면 뺌')
    ap.add_argument('--he', default=DEF_PLAN['he'], help='휴일전날 안 이름, 빈 문자열이면 뺌')
    ap.add_argument('--rule', default=None)
    ap.add_argument('--min-gap-h', type=float, default=8.0)
    ap.add_argument('--pre-min', type=float, default=0.0, help='근무 시작 전 준비(분): 첫 출발에서 뺌')
    ap.add_argument('--post-min', type=float, default=0.0, help='근무 끝난 뒤 마무리(분): 마지막 도착에 더함')
    ap.add_argument('--roster', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--test', action='store_true')
    a = ap.parse_args()
    if a.test:
        ok = self_test()
        print('[시험]', '모두 통과' if ok else '실패 있음')
        return 0 if ok else 1
    import rest_fleet_check as rf
    import opt2cfg
    rule = rf.rest_rule(a.rule)
    out_dir = a.out or os.path.join(opt2cfg.LOGS, '근무간격')
    os.makedirs(out_dir, exist_ok=True)
    import pandas as pd
    blocks, nights = {}, []
    reg = []
    for k in ('wd', 'he'):
        p = getattr(a, k)
        if not p:
            continue
        nt = NT[k]
        f = os.path.join(opt2cfg.DATA, f'scen_v6_{p}_{nt}.json')
        if not os.path.exists(f):
            raise SystemExit(f'[ERROR] 없음: {f}')
        sc = json.load(open(f, encoding='utf-8'))
        import sim
        net = sim.Net(nt, speed=True)                        # rest_fleet_check 및 final_rank와 같은 망
        blocks[nt] = plan_blocks(net, sc, rule, a.pre_min, a.post_min)
        reg += [(nt,) + x for x in regress(net, sc, rule)]
        nights.append((nt, p))
    B = []
    for nt, x in blocks.items():
        for y in x:
            B.append({'night': nt, **{k: v for k, v in y.items() if k not in ('inner_gaps', 'inner_need')},
                      'start_hhmm': hhmm(y['start']), 'end_hhmm': hhmm(y['end']),
                      'inner_gaps': ' '.join(f'{g:.1f}' for g in y['inner_gaps']), 'inner_need': ' '.join(f'{g:.0f}' for g in y['inner_need'])})
    pairs = []
    ns = list(blocks)
    for i in ns:
        for j in ns:
            if i == '휴일전날' and j == '휴일전날':
                continue                                     # 휴일전날 다음 밤은 휴일 밤(휴일전날이 이틀 이어지는 경우는 드묾)
            pairs.append((i, j))
    G = []
    for i, j in pairs:
        G += gaps_between(blocks[i], blocks[j], i, j, a.min_gap_h)
    pre = f'duty_gap_{rule}'
    pd.DataFrame(B).to_csv(os.path.join(out_dir, pre + '_blocks.csv'), index=False, encoding='utf-8-sig')
    pd.DataFrame(G).to_csv(os.path.join(out_dir, pre + '_gaps.csv'), index=False, encoding='utf-8-sig')
    RR = roster_check(a.roster, a.min_gap_h) if a.roster else None
    if RR is not None:
        pd.DataFrame(RR).to_csv(os.path.join(out_dir, pre + '_roster.csv'), index=False, encoding='utf-8-sig')
    inner_bad = [x for x in B if not x['inner_ok']]
    gdf = pd.DataFrame(G)
    md = [f'# 근무 간격 점검: 휴식 규칙 {rule}, 최소 간격 {a.min_gap_h:g}시간, 준비 {a.pre_min:g}분, 마무리 {a.post_min:g}분',
          '', f'- 만든 때: {time.strftime("%Y-%m-%d %H:%M")}, 안: ' + ', '.join(f'{nt} `{p}`' for nt, p in nights),
          f'- 블록(차량) 수: ' + ', '.join(f'{nt} {len(x)}' for nt, x in blocks.items()) + ': rest_fleet_check.need(기점별)와 ' +
          ('같음' if not reg else f'**다름 {reg}**'),
          f'- 근무 안 쉼(규칙 쉼 이상): ' + ('모두 지킴' if not inner_bad else f'**{len(inner_bad)}블록 못 지킴**'),
          f'- 근무 길이: 최대 {max(x["span_min"] for x in B) / 60:.2f}시간, 운행 하나 최대 {max(x["drive_max_min"] for x in B):.1f}분', '',
          '| 경우 | 앞 밤 → 다음 밤 | 가장 짧은 간격(시간) | 그 노선, 끝 → 다음 시작 | 위반 수 |', '|---|---|---|---|---|']
    for (c, f_, t_), g in gdf.groupby(['case', 'from', 'to'], sort=False):
        w = g.sort_values('gap_h').iloc[0]
        md.append(f"| {c} | {f_} → {t_} | {w.gap_h:.2f} | {w.route}, {w.end} → {w.next_start} | {int((~g.ok).sum())} |")
    md += ['', '- same: 같은 운전자가 밤마다 같은 블록을 모는 경우, worst: 같은 노선의 아무 운전자나 다음 밤 가장 이른 블록을 모는 경우(가장 나쁜 경우).',
           '- 근무표가 없으므로 실제 간격은 확인 불가: 낮 근무와 겸하는지, 휴일 밤 근무는 모형 밖. 근무표 CSV를 받으면 `--roster`로 점검.',
           '- 최소 간격 근거: 여객자동차 운수사업법 시행규칙 제44조의6 제4항: 조문 문구, 적용 범위 확인 필요.']
    if RR is not None:
        bad = [x for x in RR if not x['ok']]
        md += ['', f'## 근무표 `{os.path.basename(a.roster)}`', '', f'- 간격 {len(RR)}개 가운데 위반 {len(bad)}개(겹침 {sum(x["overlap"] for x in RR)})']
    open(os.path.join(out_dir, pre + '_요약.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))
    print('->', out_dir)
    viol = bool(inner_bad) or bool(reg) or (RR is not None and any(not x['ok'] for x in RR))
    return 3 if viol else 0


if __name__ == '__main__':
    sys.exit(main())
