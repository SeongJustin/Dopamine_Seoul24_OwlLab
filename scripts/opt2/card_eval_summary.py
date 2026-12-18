# -*- coding: utf-8 -*-
"""카드 수요 평가 모으기: 시간표, 거점 기다리기 및 나쁜 조건 결과를 한 문서로

무엇:
 1) 시간표 안 × 카드 달별 수요(scen_grid_cm1000_<YYYYMM>[b]_<he|wd>, 달마다 1,000밤), 한 해 평균(scen_grid_cy12_4000_<he|wd>, 4,000밤)
    및 8~10월 카드 맞춤(scen_grid_molit4000_<he|wd>, 4,000밤): 안마다 현행 대비 ΔJ_user %(k 0.25 및 0.5), 최종 안 순위(현행 포함),
    최종 안 − optx(공동 탐색 기여분) 및 최종 1안 − 2안의 같은 밤 대응 차이 ± se(_nights.csv).
 2) 거점 기다리기 × 카드 수요(hold_holdout_hcard_<he|wd>_<cm달|cy12>_n<N>_diff.csv 및 _mean.csv): R1, R2, sel0 및 table_H − 기다림 없음.
 3) 나쁜 조건 겹침 × 카드 수요(stress_worst_final_<cm202512|cy12>_<평일|휴일전날>.csv): 수요 × 결행 칸마다 최종 안 ΔJ 및 승차 실패 차이.
최종 안: 휴일 전날 1안 s16 및 2안 s15(jointgms10p15s<시드>_optx_law), 평일 1안 s16 및 2안 s5(..._optx_law_rb_final_wd): 이름의 시드 번호로 찾음.
출력: <결과 폴더>/card_eval_summary.md, card_eval_summary_plans.csv, card_eval_summary_holds.csv 및 card_eval_summary_worst.csv
사용(프로젝트 맨 위에서, numpy 및 pandas가 있는 Python):
  python scripts/opt2/card_eval_summary.py [--dir 04_실행파일_메모/결과메모/2단계_최적화_운행일]
주의: J_user는 밤 한 번의 합(승객 수에 비례)이라 달끼리 크기를 그대로 견주지 말고 Δ% 및 순위로 봄.
      같은 달 안의 안끼리는 같은 밤(141000~) 대응이라 대응 차이 ± se가 안 차이의 불확실성.
"""
import argparse, os, re, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('PROJ', os.path.dirname(os.path.dirname(HERE)))
DIR_DEF = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
NTK = {'he': '휴일전날', 'wd': '평일'}
FINAL = {'he': ('s16', 's15'), 'wd': ('s16', 's5')}
PAT_G = re.compile(r'^scen_grid_(?:cm1000_(?P<ym>\d{6}b?)|(?P<agg>cy12_4000|molit4000))_(?P<nt>he|wd)_summary\.csv$')
PAT_H = re.compile(r'^hold_holdout_hcard_(?P<nt>he|wd)_(?P<dm>cm\d{6}b?|cy12)_n(?P<n>\d+)_diff\.csv$')
PAT_W = re.compile(r'^stress_worst_final_(?P<dm>cm\d{6}b?|cy12)_(?P<nt>평일|휴일전날)\.csv$')


def seed_of(name):
    m = re.search(r'p15s(\d+)_', name)
    return f's{m.group(1)}' if m else None


def short(name):
    if name in ('tt', 'optx', 'base'):
        return name
    s = seed_of(name)
    return f'최종_{s}' if s else name


def label(key):
    if key == 'cy12_4000':
        return '한 해 평균(cy12, 4,000밤)'
    if key == 'molit4000':
        return '8~10월 카드 맞춤(4,000밤)'
    return f'{key[:4]}-{key[4:6]}{" (다시 만든 판)" if key.endswith("b") else ""}'


def read_csv(p):
    return pd.read_csv(p, encoding='utf-8-sig')


def paired(nights, a, b, k):
    """같은 밤 대응 차이 a − b(J_user) → (평균, se, 밤 수)"""
    d = nights[(nights['k'] == k) & (nights['ds'] == 1.0)]
    p = d.pivot_table(index='seed', columns='name', values='J_user', aggfunc='first')
    if a not in p.columns or b not in p.columns:
        return np.nan, np.nan, 0
    x = (p[a] - p[b]).dropna().to_numpy()
    if len(x) < 2:
        return np.nan, np.nan, len(x)
    return float(x.mean()), float(x.std(ddof=1) / np.sqrt(len(x))), len(x)


def plans_part(dr):
    rows = []
    for f in sorted(os.listdir(dr)):
        m = PAT_G.match(f)
        if not m:
            continue
        key, nt = (m.group('ym') or m.group('agg')), m.group('nt')
        sm = read_csv(os.path.join(dr, f))
        npath = os.path.join(dr, f.replace('_summary.csv', '_nights.csv'))
        ng = read_csv(npath) if os.path.exists(npath) else None
        f1s, f2s = FINAL[nt]
        for k in sorted(sm['k'].unique()):
            s = sm[(sm['k'] == k) & (sm['ds'] == 1.0)]
            if s.empty:
                continue
            names = {short(str(a).replace('pl_', '', 1)): str(a) for a in s['안']}
            f1 = next((v for kk, v in names.items() if kk == f'최종_{f1s}'), None)
            f2 = next((v for kk, v in names.items() if kk == f'최종_{f2s}'), None)
            if f1 is None:
                continue
            jb = float(s['J_base'].iloc[0])
            dj = {short(str(a).replace('pl_', '', 1)): float(v) for a, v in zip(s['안'], s['dJ'])}
            order = sorted([('base', 0.0)] + list(dj.items()), key=lambda t: t[1])
            rank = [n for n, _ in order].index(f'최종_{f1s}') + 1
            r = s.set_index('안')
            row = {'nt': NTK[nt], 'key': key, 'k': k, 'J_base': jb, 'rank_f1': rank, 'n_plans': len(order),
                   'best': order[0][0]}
            for nm, col in (('tt', 'tt'), ('optx', 'optx'), ('f1', f1), ('f2', f2)):
                if col is None or col not in r.index:
                    continue
                row[f'dJ_{nm}'] = float(r.loc[col, 'dJ'])
                row[f'se_{nm}'] = float(r.loc[col, 'se'])
                row[f'pct_{nm}'] = float(r.loc[col, 'dJ_pct'])
                row[f'dwait_{nm}'] = float(r.loc[col, 'd_mean_wait'])
                row[f'dstr_{nm}'] = float(r.loc[col, 'd_stranded'])
            if ng is not None:
                nnm = ng['name'].unique()
                pf1 = next((x for x in nnm if seed_of(str(x)) == f1s), None)
                pf2 = next((x for x in nnm if seed_of(str(x)) == f2s), None)
                if pf1 is not None:
                    row['f1_opt'], row['f1_opt_se'], row['n'] = paired(ng, pf1, 'optx', k)
                    if pf2 is not None:
                        row['f1_f2'], row['f1_f2_se'], _ = paired(ng, pf1, pf2, k)
            rows.append(row)
    return pd.DataFrame(rows)


def holds_part(dr):
    rows = []
    for f in sorted(os.listdir(dr)):
        m = PAT_H.match(f)
        if not m:
            continue
        d = read_csv(os.path.join(dr, f))
        mp = os.path.join(dr, f.replace('_diff.csv', '_mean.csv'))
        jn = np.nan
        if os.path.exists(mp):
            mm = read_csv(mp).set_index('안')
            jn = float(mm.loc['none', 'J_user']) if 'none' in mm.index else np.nan
        row = {'nt': NTK[m.group('nt')], 'key': m.group('dm'), 'n': int(m.group('n')), 'J_none': jn}
        for _, r in d.iterrows():
            if r['기준'] != 'none':
                continue
            a = str(r['안'])
            row[f'dJ_{a}'] = float(r['d_J_user'])
            row[f'se_{a}'] = float(r['se_J_user'])
            row[f'dxw_{a}'] = float(r['d_xfer_mean_wait'])
            row[f'dstr_{a}'] = float(r['d_stranded'])
            row[f'hold_{a}'] = float(r['d_hold_bus_min'])
        rows.append(row)
    return pd.DataFrame(rows)


def worst_part(dr):
    rows = []
    for f in sorted(os.listdir(dr)):
        m = PAT_W.match(f)
        if not m:
            continue
        nt = 'he' if m.group('nt') == '휴일전날' else 'wd'
        d = read_csv(os.path.join(dr, f))
        f1s = FINAL[nt][0]
        for (sc, cn), g in d.groupby(['scale', 'cancel']):
            g = g.set_index('scen')
            if 'base' not in g.index:
                continue
            f1 = next((x for x in g.index if seed_of(str(x)) == f1s), None)
            row = {'nt': m.group('nt'), 'key': m.group('dm'), 'scale': sc, 'cancel': cn,
                   'J_base': float(g.loc['base', 'J_user']), 'str_base': float(g.loc['base', 'stranded'])}
            for nm, col in (('tt', 'tt'), ('optx', 'optx'), ('f1', f1)):
                if col is None or col not in g.index:
                    continue
                row[f'dJ_{nm}'] = float(g.loc[col, 'd_J_user'])
                row[f'se_{nm}'] = float(g.loc[col, 'se_J_user'])
                row[f'dstr_{nm}'] = float(g.loc[col, 'd_stranded'])
            rows.append(row)
    return pd.DataFrame(rows)


def pm(v, se, nd=0):
    if pd.isna(v):
        return '-'
    return f'{v:,.{nd}f} ± {se:,.{nd}f}' if not pd.isna(se) else f'{v:,.{nd}f}'


def sig(v, se):
    return (not pd.isna(v)) and (not pd.isna(se)) and abs(v) > 2 * se


def write_md(dr, P, H, W):
    L = [f'# 카드 수요로 본 최종 안, 거점 기다리기, 나쁜 조건 (card_eval_summary.py), {time.strftime("%Y-%m-%d %H:%M")}', '',
         '- 수요: 국토부 교통카드(경유 정류장 이용량)로 만든 달별 밤 수요 `od_cm<YYYYMM>`(card_month.py): 달마다 1,000밤(141000~, 안끼리 같은 밤), '
         '한 해 평균 `od_cy12`(2025-11~2026-10) 4,000밤, 8~10월 카드 맞춤 `od_molit` 4,000밤. 2024-12는 경유 자료를 다 받은 뒤 다시 만든 판(b)도 있음.',
         '- ΔJ % = 안 − 현행(낮을수록 좋음). 순위 = 현행, tt, optx, 최종 1안, 2안 가운데 최종 1안의 자리. '
         '대응 차이 = 같은 밤 대응의 J_user 차이 평균 ± se. ★ = |차이| > 2 se.',
         '- 최종 1안, 2안: 휴일 전날 s16, s15, 평일 s16, s5(평일은 휴식 규칙, 운행 바꾸기를 거친 `_law_rb_final_wd`).', '']
    for nt in ('휴일전날', '평일'):
        for k in (0.25, 0.5):
            p = P[(P['nt'] == nt) & (P['k'] == k)].copy() if not P.empty else P
            if p is None or p.empty:
                continue
            p['_o'] = p['key'].map(lambda x: (1, x) if x[0].isdigit() else (2 if x == 'cy12_4000' else 3, x))
            p = p.sort_values('_o')
            L += [f'## 시간표 안 × 카드 수요: {nt}, k {k}', '',
                  '| 수요 | 현행 J | tt ΔJ % | optx ΔJ % | 최종 1안 ΔJ % | 최종 2안 ΔJ % | 1안 순위 | 1안 − optx(대응) | 1안 − 2안(대응) | 1안 처음 대기 Δ분 | 1안 승차 실패 Δ |',
                  '|---|---|---|---|---|---|---|---|---|---|---|']
            for _, r in p.iterrows():
                L.append(f'| {label(r["key"])} | {r["J_base"]:,.0f} | {r.get("pct_tt", np.nan):.2f} | {r.get("pct_optx", np.nan):.2f} | '
                         f'{r.get("pct_f1", np.nan):.2f} | {r.get("pct_f2", np.nan):.2f} | {int(r["rank_f1"])}/{int(r["n_plans"])} | '
                         f'{pm(r.get("f1_opt"), r.get("f1_opt_se"))}{" ★" if sig(r.get("f1_opt"), r.get("f1_opt_se")) else ""} | '
                         f'{pm(r.get("f1_f2"), r.get("f1_f2_se"))}{" ★" if sig(r.get("f1_f2"), r.get("f1_f2_se")) else ""} | '
                         f'{r.get("dwait_f1", np.nan):.3f} | {r.get("dstr_f1", np.nan):.1f} |')
            mo = p[p['key'].str[0].str.isdigit() & ~p['key'].str.endswith('b')]
            if not mo.empty:
                n1 = int((mo['rank_f1'] == 1).sum())
                better_opt = int(((mo['f1_opt'] < 0) & (mo['f1_opt'].abs() > 2 * mo['f1_opt_se'])).sum())
                worse_opt = int(((mo['f1_opt'] > 0) & (mo['f1_opt'].abs() > 2 * mo['f1_opt_se'])).sum())
                L += ['', f'- 달별({len(mo)}달, 다시 만든 판 빼고): 최종 1안이 1위인 달 {n1}, optx보다 확실히 좋은 달(★, 음수) {better_opt}, '
                          f'확실히 나쁜 달 {worse_opt}, ΔJ % 범위 {mo["pct_f1"].min():.2f} ~ {mo["pct_f1"].max():.2f}(가운데 {mo["pct_f1"].median():.2f}).']
                if 'f1_f2' in mo:
                    w1 = int(((mo['f1_f2'] < 0) & (mo['f1_f2'].abs() > 2 * mo['f1_f2_se'])).sum())
                    w2 = int(((mo['f1_f2'] > 0) & (mo['f1_f2'].abs() > 2 * mo['f1_f2_se'])).sum())
                    L.append(f'- 1안 − 2안: 1안이 확실히 좋은 달 {w1}, 2안이 확실히 좋은 달 {w2}, 나머지 {len(mo) - w1 - w2}달은 표본 오차 안.')
            L.append('')
    if not H.empty:
        for nt in ('휴일전날', '평일'):
            h = H[H['nt'] == nt].copy()
            if h.empty:
                continue
            h['_o'] = h['key'].map(lambda x: (2, x) if x == 'cy12' else (1, x))
            h = h.sort_values('_o')
            L += [f'## 거점 기다리기 × 카드 수요: {nt} (최종 시간표 위, 새 밤 71000~, k 0.25)', '',
                  '| 수요 | 밤 | 기다림 없음 J | R1 − 없음 | R1 Δ % | R2 − 없음 | sel0 − 없음 | table_H − 없음 | R1 갈아탈 때 대기 Δ분 | R1 기다린 버스 분 |',
                  '|---|---|---|---|---|---|---|---|---|---|']
            for _, r in h.iterrows():
                lab = '한 해 평균(cy12)' if r['key'] == 'cy12' else label(r['key'][2:])
                pct = 100 * r.get('dJ_R1', np.nan) / r['J_none'] if not pd.isna(r['J_none']) else np.nan
                cells = []
                for a in ('R1', 'R2', 'sel0', 'table_H'):
                    v, se = r.get(f'dJ_{a}', np.nan), r.get(f'se_{a}', np.nan)
                    cells.append(f'{pm(v, se, 1)}{" ★" if sig(v, se) else ""}')
                L.append(f'| {lab} | {int(r["n"]):,} | {r["J_none"]:,.0f} | {cells[0]} | {pct:.3f} | {cells[1]} | {cells[2]} | {cells[3]} | '
                         f'{r.get("dxw_R1", np.nan):.3f} | {r.get("hold_R1", np.nan):.1f} |')
            mo = h[h['key'] != 'cy12']
            if not mo.empty and 'dJ_R1' in mo:
                good = int(((mo['dJ_R1'] < 0) & (mo['dJ_R1'].abs() > 2 * mo['se_R1'])).sum())
                bad = int(((mo['dJ_R1'] > 0) & (mo['dJ_R1'].abs() > 2 * mo['se_R1'])).sum())
                L += ['', f'- 달별 {len(mo)}개: R1이 확실히 좋아진 달 {good}, 확실히 나빠진 달 {bad}, 나머지 {len(mo) - good - bad}개는 표본 오차 안.']
            L.append('')
    if not W.empty:
        for nt in ('휴일전날', '평일'):
            w = W[W['nt'] == nt]
            if w.empty:
                continue
            L += [f'## 나쁜 조건 겹침 × 카드 수요: {nt} (800밤, k 0.5)', '',
                  '| 수요 | 수요 배 | 결행 | 현행 J | 현행 승차 실패 | optx ΔJ | 최종 1안 ΔJ | 1안 Δ % | 1안 승차 실패 Δ |',
                  '|---|---|---|---|---|---|---|---|---|']
            for _, r in w.sort_values(['key', 'scale', 'cancel']).iterrows():
                lab = '한 해 평균(cy12)' if r['key'] == 'cy12' else label(r['key'][2:])
                L.append(f'| {lab} | {r["scale"]:.1f} | {100 * r["cancel"]:.0f}% | {r["J_base"]:,.0f} | {r["str_base"]:.1f} | '
                         f'{pm(r.get("dJ_optx"), r.get("se_optx"))} | {pm(r.get("dJ_f1"), r.get("se_f1"))} | '
                         f'{100 * r.get("dJ_f1", np.nan) / r["J_base"]:.2f} | {r.get("dstr_f1", np.nan):.1f} |')
            L.append('')
    out = os.path.join(dr, 'card_eval_summary.md')
    with open(out, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(L) + '\n')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dir', default=DIR_DEF)
    a = ap.parse_args()
    P, H, W = plans_part(a.dir), holds_part(a.dir), worst_part(a.dir)
    for df, nm in ((P, 'plans'), (H, 'holds'), (W, 'worst')):
        if not df.empty:
            df.to_csv(os.path.join(a.dir, f'card_eval_summary_{nm}.csv'), index=False, encoding='utf-8-sig')
    out = write_md(a.dir, P, H, W)
    print(f'시간표 {len(P)}줄, 기다리기 {len(H)}줄, 나쁜 조건 {len(W)}줄 → {out}')


if __name__ == '__main__':
    main()
