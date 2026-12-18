"""달별 수요 평가 모으기

무엇: 고른 시간표 안들을 달마다 다른 수요(prep_month.py가 만든 od_m<YYYYMM>_<밤 유형>.npz)로 잰 결과를 한 표로 모음.
  평가는 scen_grid_eval.py 안 묶음 모드(--plans, 거점 기다리기 없음, 같은 밤 짝)를 달 및 밤 유형마다 한 번씩 돌린 것.
  달 및 밤 유형마다: 현행 J_user(밤 평균), 안마다 ΔJ_user ± se(같은 밤 짝), Δ%, 처음 대기, 20분 넘김, 못 탐 차이 및 순위(현행 포함, 낮을수록 좋음),
  1위와 2위의 차이 ± se(같은 밤 짝, 1위가 확실한지), 8~10월 기준(ref_augoct)에서 1위였던 안이 그 달에도 1위인지.
입력: <결과 폴더>/scen_grid_<꼬리표>_summary.csv 및 _nights.csv
        꼬리표 = m<YYYYMM>[b]_<wd|he>_n<N>(달별 수요, b = prep_month --rule opb 판) 또는 ref_augoct_<wd|he>_n<N>(8~10월 수요 그대로)
        (wd = 평일, he = 휴일전날. 평일 및 휴일전날로 써도 읽음)
      <운행일 폴더>/od_m<YYYYMM>[b]_<밤 유형>_meta.json(그 달 수요의 밤 수 및 밤 승차 평균: 수요가 몇 밤에 기대는지)
      <운행일 폴더>/stop_hour_meta.json(8~10월 기준의 밤 수 및 밤 승차 평균)
출력: <결과 폴더>/월별수요_평가_모음_n<N>.md 및 .csv(긴 표: 달 × 밤 유형 × 안) 및 _짝.csv(--pairs: 공동 탐색 안 − 그 시작 안, 같은 밤 짝)
사용(프로젝트 맨 위에서, numpy 및 pandas가 있는 Python):
  python scripts/opt2/month_eval_summary.py [--dir 04_실행파일_메모/결과메모/2단계_최적화_운행일_월별] [--n 400] [--ds 1] [--k 0.25]
  [--data 02_가공데이터/2단계_최적화_운행일] [--out-name 이름]
주의: J_user는 밤 한 번의 합(승객 수에 비례)이라 달끼리 크기를 그대로 견주지 말고 Δ% 및 순위로 봄. 갈아타기 흐름은 모든 달이 8~10월 표(xfer_*.csv)를 씀.
"""
import argparse, glob, json, os, re, sys
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('PROJ', os.path.dirname(os.path.dirname(HERE)))
DIR_DEF = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일_월별')
DATA_DEF = os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일')
TYPES = ('평일', '휴일전날')
PAT = re.compile(r'^scen_grid_(?P<tag>(?:m(?P<ym>\d{6})(?P<b>b?))|ref_augoct)_(?P<nt>평일|휴일전날|wd|he)_n(?P<n>\d+)_summary\.csv$')
NT = {'wd': '평일', 'he': '휴일전날', '평일': '평일', '휴일전날': '휴일전날'}


def plan_name(nm):
    return nm[3:] if nm.startswith('pl_') else nm


def month_meta(data, tag, nt):
    """(밤 수, 밤 승차(23~05시) 평균): 달별은 od_<꼬리표>_meta.json, 8~10월은 stop_hour_meta.json"""
    if tag == 'ref_augoct':
        p = os.path.join(data, 'stop_hour_meta.json')
        if not os.path.exists(p):
            return np.nan, np.nan
        m = json.load(open(p, encoding='utf-8'))
        return m['nights'].get(nt, np.nan), m['board_23_05_per_night_mean'].get(nt, np.nan)
    p = os.path.join(data, f'od_{tag}_{nt}_meta.json')
    if not os.path.exists(p):
        return np.nan, np.nan
    m = json.load(open(p, encoding='utf-8'))
    return m['nights'], m['board_23_05_per_night_mean']


def one(path, data, ds, k, pairs=()):
    mt = PAT.match(os.path.basename(path))
    tag, nt, n = mt['tag'], NT[mt['nt']], int(mt['n'])
    label = '8~10월(기준)' if tag == 'ref_augoct' else f"{mt['ym'][:4]}-{mt['ym'][4:]}" + (' opb' if mt['b'] else '')
    S = pd.read_csv(path, encoding='utf-8-sig')
    S = S[np.isclose(S['ds'], ds) & np.isclose(S['k'], k)]
    if S.empty:
        print(f'[건너뜀] {os.path.basename(path)}: 수요 × {ds:g}, k {k:g} 줄 없음')
        return [], []
    nights, board = month_meta(data, tag, nt)
    J0 = float(S['J_base'].iloc[0])
    rows = [{'달': label, '꼬리표': tag, '밤 유형': nt, '평가 밤 수': n, '수요 밤 수': nights, '밤 승차 평균': board, '안': 'base',
             'J_user': J0, 'dJ': 0.0, 'se': 0.0, 'dJ_pct': 0.0, 'd_mean_wait': 0.0, 'd_p_wait_gt20_pp': 0.0, 'd_stranded': 0.0,
             'cvar10': float(S['cvar10_base'].iloc[0])}]
    for r in S.itertuples(index=False):
        rows.append({'달': label, '꼬리표': tag, '밤 유형': nt, '평가 밤 수': n, '수요 밤 수': nights, '밤 승차 평균': board,
                     '안': plan_name(r.안), 'J_user': J0 + r.dJ, 'dJ': r.dJ, 'se': r.se, 'dJ_pct': r.dJ_pct, 'd_mean_wait': r.d_mean_wait,
                     'd_p_wait_gt20_pp': r.d_p_wait_gt20_pp, 'd_stranded': r.d_stranded, 'cvar10': r.cvar10})
    T = pd.DataFrame(rows)
    T['순위'] = T['J_user'].rank(method='min').astype(int)
    T['top2_gap'], T['top2_se'] = np.nan, np.nan
    pr = []
    nf = path[:-len('_summary.csv')] + '_nights.csv'
    if os.path.exists(nf):                                      # 1위 − 2위, 같은 밤 짝
        N = pd.read_csv(nf, encoding='utf-8-sig')
        N = N[np.isclose(N['ds'], ds) & np.isclose(N['k'], k)]
        P = N.pivot_table(index='seed', columns='name', values='J_user')
        P.columns = [plan_name(c) for c in P.columns]
        order = P.mean().sort_values().index.tolist()
        if len(order) >= 2:
            d = P[order[0]] - P[order[1]]
            T.loc[T['안'] == order[0], 'top2_gap'] = float(d.mean())
            T.loc[T['안'] == order[0], 'top2_se'] = float(d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else np.nan
        for a_, b_ in pairs:                                    # 같은 시작 안 대비 공동 탐색 효과(같은 밤 짝)
            if a_ in P.columns and b_ in P.columns:
                d = P[a_] - P[b_]
                pr.append({'달': label, '꼬리표': tag, '밤 유형': nt, '짝': f'{a_} − {b_}', 'dJ': float(d.mean()),
                           'se': float(d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else np.nan,
                           'dJ_pct': float(d.mean() / P[b_].mean() * 100)})
    return T.to_dict('records'), pr


def ym_key(label):
    return ('0' if label.startswith('8~10월') else '1') + label


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default=DIR_DEF)
    ap.add_argument('--data', default=DATA_DEF)
    ap.add_argument('--n', type=int, default=400)
    ap.add_argument('--ds', type=float, default=1.0)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--out-name', default='')
    ap.add_argument('--pairs', default='jointgsopwe0t10_tt-tt,jointgsopwe0t15_goal-goal',
                    help='안A-안B 쉼표 목록: 같은 밤 짝 차이 A − B(공동 탐색이 시작 안보다 나은지, 달마다)')
    a = ap.parse_args()
    pairs = [tuple(x.split('-', 1)) for x in a.pairs.split(',') if '-' in x]
    files = sorted(p for p in glob.glob(os.path.join(a.dir, 'scen_grid_*_summary.csv'))
                   if PAT.match(os.path.basename(p)) and int(PAT.match(os.path.basename(p))['n']) == a.n)
    if not files:
        sys.exit(f'모을 결과가 없음: {a.dir}/scen_grid_(m<YYYYMM>|ref_augoct)_<wd|he>_n{a.n}_summary.csv')
    rows, prs = [], []
    for p in files:
        r_, p_ = one(p, a.data, a.ds, a.k, pairs)
        rows += r_
        prs += p_
    T = pd.DataFrame(rows)
    T['_o'] = T['달'].map(ym_key)
    T = T.sort_values(['밤 유형', '_o', '순위']).drop(columns='_o')
    name = a.out_name or f'월별수요_평가_모음_n{a.n}'
    T.to_csv(os.path.join(a.dir, name + '.csv'), index=False, encoding='utf-8-sig')
    plans = [x for x in dict.fromkeys(r_['안'] for r_ in rows) if x != 'base']   # --plans 순서(정렬 전)
    md = [f'# 달별 수요로 잰 시간표 안: 현행 대비 J_user (수요 × {a.ds:g}, k {a.k:g}, 같은 밤 {a.n}벌)', '',
          '- 평가: scen_grid_eval.py 안 묶음 모드(정밀 평가기 sim_v1, 거점 기다리기 없음), 수요 = prep_month.py 달별 od_m<YYYYMM>, 갈아타기 흐름은 8~10월 표.',
          '- 칸 값 = ΔJ_user %(현행 대비, 음수가 좋음) (순위, 현행 포함, 1이 가장 좋음). J_user는 밤 한 번 합이라 달끼리는 %, 순위로 견줌.',
          '- "1위 − 2위" = 1위 안과 2위의 J_user 차이 ± se(같은 밤 짝). |차이| < 2 se면 1위가 확실하지 않음.',
          '- 수요 밤 수가 적은 달(예: 2025-12 op판 평일 2, 휴일 전날 1밤)은 그 몇 밤의 수요 모양만 반영함.', '']
    for nt in TYPES:
        S = T[T['밤 유형'] == nt]
        if S.empty:
            continue
        md += [f'## {nt}', '',
               '| 달 | 수요 밤 수 | 밤 승차 평균 | 현행 J_user | ' + ' | '.join(plans) + ' | 1위 | 1위 − 2위 ± se |',
               '|---|---|---|---|' + '---|' * len(plans) + '---|---|']
        ref_best = None
        for lab, g in sorted(S.groupby('달'), key=lambda x: ym_key(x[0])):
            g = g.set_index('안')
            best = g['순위'].idxmin()
            if lab.startswith('8~10월'):
                ref_best = best
            cells = []
            for p in plans:
                cells.append(f"{g.loc[p, 'dJ_pct']:+.2f}% ({int(g.loc[p, '순위'])})" if p in g.index else '-')
            gap = g.loc[best, 'top2_gap']
            gs = g.loc[best, 'top2_se']
            mark = '' if ref_best is None or best == ref_best or lab.startswith('8~10월') else ' *'
            nn = g['수요 밤 수'].iloc[0]
            bb = g['밤 승차 평균'].iloc[0]
            md.append(f"| {lab} | {'-' if pd.isna(nn) else int(nn)} | {'-' if pd.isna(bb) else f'{bb:,.0f}'} | {g.loc['base', 'J_user']:,.0f} | "
                      + ' | '.join(cells) + f" | {best}{mark} | " + ('-' if pd.isna(gap) else f'{gap:+.0f} ± {gs:.0f}') + ' |')
        md += ['', '(* = 8~10월 기준과 1위가 다름)', '']
    md += ['## 안마다 자세히(ΔJ ± se, KPI 차이)', '',
           '| 밤 유형 | 달 | 안 | ΔJ_user ± se | Δ% | Δ처음 대기(분) | Δ20분 넘김(%p) | Δ못 탄(명) | CVaR10 | 순위 |',
           '|---|---|---|---|---|---|---|---|---|---|']
    for d in T[T['안'] != 'base'].to_dict('records'):
        md.append(f"| {d['밤 유형']} | {d['달']} | {d['안']} | {d['dJ']:+.0f} ± {d['se']:.0f} | {d['dJ_pct']:+.2f}% | {d['d_mean_wait']:+.3f} | "
                  f"{d['d_p_wait_gt20_pp']:+.2f} | {d['d_stranded']:+.2f} | {d['cvar10']:,.0f} | {d['순위']} |")
    if prs:
        Q = pd.DataFrame(prs)
        Q['_o'] = Q['달'].map(ym_key)
        Q = Q.sort_values(['짝', '밤 유형', '_o']).drop(columns='_o')
        Q.to_csv(os.path.join(a.dir, name + '_짝.csv'), index=False, encoding='utf-8-sig')
        md += ['', '## 같은 시작 안 대비 공동 탐색 효과(같은 밤 짝, 음수 = 공동 탐색 안이 나음)', '',
               '| 짝 | 밤 유형 | 달 | ΔJ_user ± se | Δ%(B 대비) |', '|---|---|---|---|---|']
        for d in Q.to_dict('records'):
            md.append(f"| {d['짝']} | {d['밤 유형']} | {d['달']} | {d['dJ']:+.0f} ± {d['se']:.0f} | {d['dJ_pct']:+.2f}% |")
    open(os.path.join(a.dir, name + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))
    print('저장:', os.path.join(a.dir, name + '.md'), ', .csv')


if __name__ == '__main__':
    main()
