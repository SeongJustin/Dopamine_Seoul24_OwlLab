# -*- coding: utf-8 -*-
"""최종 시간표의 승객 비용 J 감소를 성분으로 나누고, 20분 넘게 기다린 사람 수 감소(하룻밤)도 셈.
읽는 것: 04_실행파일_메모/결과메모/2단계_최적화_운행일/weight_sens_*_n1600_final_*_nights.csv (weight_sens.py가 남긴 밤별 J 성분, 1,600밤, k 0.25)
J_user = c_first + 20×c_n20 + 60×c_st + 갈아타기 벌점(c_x100) + W_ONB×c_holdpax  (joint_validate.py와 같은 식)
나오는 것: 04_실행파일_메모/결과메모/검토반영_20261217/J_성분.json, 화면 출력
"""
import json, os
import numpy as np, pandas as pd
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
D = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
OUT = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '검토반영_20261217')
CASES = {'평일': ('weight_sens_평일_n1600_final_wd_nights.csv', 'jointgms10p15s16_optx_law_rb_final_wd'),
         '휴일전날': ('weight_sens_휴일전날_n1600_final_he_fix_nights.csv', 'jointgms10p15s16_optx_law')}
res = {}
for nt, (fn, plan) in CASES.items():
    d = pd.read_csv(os.path.join(D, fn), encoding='utf-8-sig')
    b = d[d['name'] == 'base'].set_index('seed')
    t = d[d['name'] == 'tt'].set_index('seed'); o = d[d['name'] == 'optx'].set_index('seed'); p = d[d['name'] == 'pl_' + plan].set_index('seed')
    s = b.index.intersection(p.index); b, p = b.loc[s], p.loc[s]
    # 갈아타기 벌점 + 차 안 기다림 = J − (처음 기다림 + 20×n20 + 60×st)
    rest = lambda x: x['J_user'] - x['c_first'] - 20 * x['c_n20'] - 60 * x['c_st']
    dJ = (p['J_user'] - b['J_user']).mean()
    parts = {'처음 기다림 합(분)': (p['c_first'] - b['c_first']).mean(),
             '20분 넘김 벌점(20×명)': 20 * (p['c_n20'] - b['c_n20']).mean(),
             '못 탐 벌점(60×명)': 60 * (p['c_st'] - b['c_st']).mean(),
             '갈아타기 · 차 안 기다림': (rest(p) - rest(b)).mean()}
    se = lambda x: float(x.std(ddof=1) / np.sqrt(len(x)))
    r = {'plan': plan, 'nights': int(len(s)), 'J_base': float(b['J_user'].mean()), 'dJ': float(dJ), 'dJ_pct': float(dJ / b['J_user'].mean() * 100),
         'parts': {k: float(v) for k, v in parts.items()}, 'parts_share': {k: float(v / dJ) for k, v in parts.items()},
         'n_first_base': float(b['c_nfirst'].mean()), 'n20_base': float(b['c_n20'].mean()), 'n20_plan': float(p['c_n20'].mean()),
         'd_n20': float((p['c_n20'] - b['c_n20']).mean()), 'd_n20_se': se(p['c_n20'] - b['c_n20']),
         'p20_base': float((b['c_n20'] / b['c_nfirst']).mean()), 'p20_plan': float((p['c_n20'] / p['c_nfirst']).mean()),
         'mean_wait_base': float((b['c_first'] / b['c_nfirst']).mean()), 'mean_wait_plan': float((p['c_first'] / p['c_nfirst']).mean()),
         'd_st': float((p['c_st'] - b['c_st']).mean())}
    r['dJ_pct_tt'] = float((t['J_user'] - b['J_user']).mean() / b['J_user'].mean() * 100)
    r['dJ_pct_optx'] = float((o['J_user'] - b['J_user']).mean() / b['J_user'].mean() * 100)
    res[nt] = r
    print(f"   (같은 1,600밤) 시간표만 tt {r['dJ_pct_tt']:.2f}%, optx {r['dJ_pct_optx']:.2f}%, 최종 {r['dJ_pct']:.2f}%")
    print(nt, plan, f"{len(s)}밤 J {r['J_base']:,.0f} → ΔJ {dJ:,.0f} ({r['dJ_pct']:.2f}%)")
    for k, v in parts.items():
        print(f'   {k:<16} {v:10,.0f}  ({v / dJ * 100:5.1f}%)')
    print(f"   처음 타는 승객 {r['n_first_base']:,.0f}명/밤, 20분 넘김 {r['n20_base']:,.0f} → {r['n20_plan']:,.0f}명 (Δ {r['d_n20']:+.0f} ± {r['d_n20_se']:.0f}), "
          f"비율 {r['p20_base'] * 100:.2f}% → {r['p20_plan'] * 100:.2f}%, 평균 처음 대기 {r['mean_wait_base']:.2f} → {r['mean_wait_plan']:.2f}분, 못 탐 Δ {r['d_st']:+.1f}")
wk = {'휴일전날': 2.0, '평일': 5.0}
res['한주가중_d_n20'] = sum(wk[n] * res[n]['d_n20'] for n in wk) / 7
print('한 주 가중 20분 넘김 감소', round(res['한주가중_d_n20'], 1), '명/밤')
json.dump(res, open(os.path.join(OUT, 'J_성분.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
