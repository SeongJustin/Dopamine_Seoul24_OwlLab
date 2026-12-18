# -*- coding: utf-8 -*-
"""R2(인구 v2): RL 및 진화 계획도 민감도 설정(cross와 같은 방법)으로 다시 평가해, 최대 후회 결정에 넣으면 최종안이 바뀌는지
- RL 계획: out/rl_op_p2*/rl_결과.json의 예산별 'routes'(정책+진화 최고). 현행 노선 배차는 그대로(n0): rr_rl._value와 같음
- 같은 노선 집합은 하나로 묶음(찾은 시드 수, 설정 묶음을 적음)
- 설정마다 rr_eval5_sens.setup(설정, 보정 파일)로 V와 '모든 설정에서 새 노선 배차 40분 이하'(plan_ok)를 평가: cross 단계와 같은 계산
- 기존 cross_<설정>.json의 계획(main 및 설정별 계획)과 합쳐 후회 = (V − 그 설정 및 예산에서 쓸 수 있는 계획의 최소 V) / 최소 V × 100
  → 예산마다 최대 후회 순위. decide_final.json의 최종안과 견줌(결정 규칙은 그대로: 이 표는 '넣었다면'을 보는 확인)
- 결과: <outdir>/rl_cross<tag>.csv(설정 × 계획) 및 rl_decide<tag>.md
사용: RR_POP=v2 RR_PTS=pop RR_EVAL_TAG=op_p2 python scripts/rr/rr_rl_cross.py [--workers 2] [--settings base,cap90] [--limit 2] [--outdir 폴더] [--tag _x]
"""
import argparse
import glob
import json
import multiprocessing as mp
import os
import re
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def log(*x):
    print(time.strftime('%H:%M:%S'), *x, flush=True)


def load_rl(rro, pat):
    rows, skipped = [], []
    for d in sorted(glob.glob(os.path.join(rro, pat))):
        f = os.path.join(d, 'rl_결과.json')
        if not os.path.isdir(d):
            continue
        if not os.path.exists(f):
            skipped.append(os.path.basename(d))
            continue
        r = json.load(open(f, encoding='utf-8'))
        name = os.path.basename(d)
        grp = re.sub(r'_seed[0-9]+$', '', name)
        for B, v in r['results'].items():
            add = tuple(sorted((x['cid'], int(x['n'])) for x in v['routes']))
            rows.append({'grp': grp, 'run': name, 'budget': int(float(B)), 'gain_rl': float(v['gain%']), 'add': add, 'pop': r.get('pop', 'v1')})
    return rows, skipped


def _work(job):
    nm, plans = job
    import rr_eval5_sens as S
    ev = S.ev
    pool, byc, F = S.main_inputs()
    t0 = time.time()
    NS, _ = S.setup(nm, S.calib_path(nm))
    n0 = {nt: NS[nt].n0.copy() for nt in S.NIGHTS}
    V0 = ev.V(NS, n0, [])
    out = []
    for key, B, add in plans:
        v = ev.V(NS, n0, [(byc[c], n) for c, n in add])
        out.append({'eval_setting': nm, 'key': key, 'budget': int(B), 'V': float(v), 'V0': float(V0),
                    'ok': bool(S.plan_ok(NS, byc, {'add': list(add)}))})
    log(f'  {nm}: 계획 {len(plans)}개, {time.time() - t0:.0f}초')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pat', default='rl_op_p2*', help='out/ 아래 RL 폴더 이름 틀')
    ap.add_argument('--settings', default='', help='쉼표(비우면 결정 규칙의 설정 모두)')
    ap.add_argument('--limit', type=int, default=0, help='시험용: 예산마다 RL 편익이 큰 계획 몇 개만')
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--outdir', default='')
    ap.add_argument('--tag', default='')
    a = ap.parse_args()
    import rr_eval5_sens as S          # 인자를 읽은 뒤에(그 모듈이 sys.argv를 바꿈)
    ev = S.ev
    rro = os.path.dirname(ev.OUT)
    outdir = a.outdir or S.D['sens']
    os.makedirs(outdir, exist_ok=True)
    log(f'평가 폴더 {ev.OUT}, RL 폴더 {rro}{os.sep}{a.pat}')
    rows, skipped = load_rl(rro, a.pat)
    pops = sorted({r['pop'] for r in rows})
    if any(p != 'v2' for p in pops) and 'p2' in a.pat:
        log(f'[경고] 인구판이 v2가 아닌 결과가 섞임: {pops}')
    U = {}
    for r in rows:
        u = U.setdefault((r['budget'], r['add']), {'budget': r['budget'], 'add': r['add'], 'runs': [], 'grps': set(), 'gain_rl': r['gain_rl']})
        u['runs'].append(r['run'])
        u['grps'].add(r['grp'])
        u['gain_rl'] = max(u['gain_rl'], r['gain_rl'])
    plans = sorted(U.values(), key=lambda u: (u['budget'], -u['gain_rl']))
    if a.limit:
        plans = [p for B in sorted({p['budget'] for p in plans}) for p in [q for q in plans if q['budget'] == B][:a.limit]]
    for i, p in enumerate(plans):
        p['key'] = f'rl{i:03d}'
    log(f'RL 결과 {len(rows)}줄(폴더 {len({r["run"] for r in rows})}개, 결과 없는 폴더 {len(skipped)}개) → 서로 다른 계획 {len(plans)}개')
    names = [n for n in S.SETTINGS if os.path.exists(os.path.join(S.D['sens'], f'cross_{n}.json'))]
    sets = [s for s in a.settings.split(',') if s] if a.settings else names
    jobs = [(nm, [(p['key'], p['budget'], p['add']) for p in plans]) for nm in sets]
    with mp.Pool(max(1, min(a.workers, len(jobs)))) as P:
        res = [x for part in P.map(_work, jobs, chunksize=1) for x in part]
    R = pd.DataFrame(res)
    R['src'] = 'rl'
    ex = []
    for nm in sets:
        f = os.path.join(S.D['sens'], f'cross_{nm}.json')
        if not os.path.exists(f):
            log(f'[알림] {nm}: cross 파일 없음, 기존 계획 없이 RL끼리만')
            continue
        X = json.load(open(f, encoding='utf-8'))
        v0r = R.loc[R.eval_setting == nm, 'V0']
        if len(v0r) and abs(float(v0r.iloc[0]) - X['V0']) > 1e-6 * abs(X['V0']):
            log(f'[경고] {nm}: V0가 cross 때와 다름 {float(v0r.iloc[0]):,.1f} 대 {X["V0"]:,.1f}: 입력(보정, 인구판)을 확인할 것')
        for key, v in X['V'].items():
            src, B = key.split('|')
            ex.append({'eval_setting': nm, 'key': src, 'budget': int(B), 'V': float(v), 'V0': float(X['V0']), 'ok': bool(X['ok'][key]), 'src': 'cross'})
    M = pd.concat([R, pd.DataFrame(ex)], ignore_index=True)
    M = M[M.budget.isin(sorted(R.budget.unique()))]
    M['gain_pct'] = (M.V0 - M.V) / M.V0 * 100
    okall = M.groupby(['key', 'budget']).ok.all().rename('ok_all').reset_index()
    M = M.merge(okall, on=['key', 'budget'])
    M['regret_pct'] = np.nan
    for (k, B), g in M[M.ok_all].groupby(['eval_setting', 'budget']):
        mn = g.V.min()
        M.loc[g.index, 'regret_pct'] = (g.V - mn) / mn * 100
    info = {p['key']: p for p in plans}
    M['seeds'] = M.key.map(lambda k: len(info[k]['runs']) if k in info else np.nan)
    M['groups'] = M.key.map(lambda k: ', '.join(sorted(info[k]['grps'])) if k in info else '')
    M['routes'] = M.key.map(lambda k: ' + '.join(f'{c}({n})' for c, n in info[k]['add']) if k in info else '')
    csvp = os.path.join(outdir, f'rl_cross{a.tag}.csv')
    M.to_csv(csvp, index=False, encoding='utf-8-sig')
    pool, byc, F = S.main_inputs()
    nm_of = lambda c: f"{byc[c]['A_nm']}↔{byc[c]['B_nm']}"
    finf = os.path.join(S.D['sens'], 'decide_final.json')
    fin = json.load(open(finf, encoding='utf-8')) if os.path.exists(finf) else {}
    L = [f'# R2 v2: RL 및 진화 계획을 민감도 설정으로 다시 평가({time.strftime("%Y-%m-%d %H:%M")})', '',
         f'- 설정 {len(sets)}개: {", ".join(sets)}. RL 폴더 `{a.pat}` 결과 {len(rows)}줄 → 서로 다른 계획 {len(plans)}개'
         + (f'(결과 없는 폴더 {len(skipped)}개: {", ".join(skipped[:8])}{" …" if len(skipped) > 8 else ""})' if skipped else '') + '.',
         '- 후회 = 그 설정과 예산에서 모든 설정 배차 40분 이하인 계획(기존 cross 계획 + RL 계획) 가운데 가장 작은 V보다 큰 정도(%). '
         '결정 규칙(decide)은 바꾸지 않음: 이 표는 RL 계획을 넣었다면 최대 후회 순위가 어떻게 되는지 보는 확인.',
         '- RL 편익은 기본 설정, 같은 인구 표본점에서 찾은 값(표본 안)이라 기본 설정 편익은 위로 치우칠 수 있음.', '']
    for B in sorted(R.budget.unique()):
        mb = M[(M.budget == B) & M.ok_all]
        mx = mb.groupby(['key', 'src']).regret_pct.max().rename('max_regret').reset_index()
        gb = M[(M.budget == B) & (M.eval_setting == 'base')].set_index('key').gain_pct
        mx['gain_base'] = mx.key.map(gb)
        mx = mx.sort_values('max_regret')
        fsrc = (fin.get(str(int(B))) or {}).get('src', '')
        L += [f'## +{int(B)}대, 결정 규칙의 최종안: {fsrc or "?"}', '',
              '| 순위 | 계획 | 출처 | 최대 후회(%) | 기본 설정 편익(%) | 찾은 시드 | 노선 |', '|---|---|---|---|---|---|---|']
        for i, r in enumerate(mx.head(12).itertuples(), 1):
            if r.src == 'rl':
                p = info[r.key]
                rt = ' + '.join(f'{nm_of(c)}({n})' for c, n in p['add'])
                who = f'RL({", ".join(sorted(p["grps"]))})'
                ns = len(p['runs'])
            else:
                rt, who, ns = '', ('기존 ' + r.key + (' (최종)' if r.key == fsrc else '')), ''
            gb_ = '' if pd.isna(r.gain_base) else f'{r.gain_base:.3f}'
            L.append(f'| {i} | {r.key} | {who} | {r.max_regret:.2f} | {gb_} | {ns} | {rt} |')
        nok = M[(M.budget == B) & ~M.ok_all & (M.src == 'rl')].key.nunique()
        best_rl = mx[mx.src == 'rl'].head(1)
        fin_row = mx[(mx.src == 'cross') & (mx.key == fsrc)]
        if len(best_rl) and len(fin_row):
            d = float(best_rl.max_regret.iloc[0]) - float(fin_row.max_regret.iloc[0])
            L += ['', f'- 가장 좋은 RL 계획 {best_rl.key.iloc[0]}의 최대 후회 {float(best_rl.max_regret.iloc[0]):.2f}% 대 최종안({fsrc}) '
                      f'{float(fin_row.max_regret.iloc[0]):.2f}% → ' + ('RL 계획이 더 작음(결정 규칙에 넣었다면 바뀜)' if d < 0 else '최종안이 그대로 가장 작거나 같음')]
        L += [f'- 어느 설정에서 새 노선 배차가 40분을 넘어 \'못 씀\'인 RL 계획: {nok}개', '']
    L += ['```', 'RR_POP=v2 RR_PTS=pop RR_EVAL_TAG=op_p2 python scripts/rr/rr_rl_cross.py ' + ' '.join(sys.argv[1:]), '```', '']
    mdp = os.path.join(outdir, f'rl_decide{a.tag}.md')
    open(mdp, 'w', encoding='utf-8').write('\n'.join(L))
    log(f'끝: {csvp}, {mdp}')
    return 0


if __name__ == '__main__':
    mp.freeze_support()
    sys.exit(main())
