# -*- coding: utf-8 -*-
"""도착 가정 시험: '승객은 시간표와 상관없이 무작위로 정류소에 나온다'는 가정을 최종 시간표 쪽에서 시험.

현행(base)과 최종 시간표(평일 jointgms10p15s16_optx_law_rb_final_wd, 휴일 전날 jointgms10p15s16_optx_law)를
weight_sens.py와 같은 정밀 평가기(sim_v1 및 joint_validate._one, 안 묶음 모드, 거점 기다리기 없음, k 0.25)로
같은 밤, 같은 난수로 돌리되, 승객 가운데 share(0, 0.3, 0.6)는 '계획 통과 시각 2~4분 전'에 나온다고 둠
(sim_v1 app_share: 시간표를 보고 나오는 승객. 버스가 흔들려 일찍 오면 놓칠 수 있음).
J_user는 joint_validate._one과 같은 식(처음 대기 + 20×20분 넘김 + 60×못 탐 + 갈아타기 벌점 + 0.2×거점 기다림).
밤: 17000부터 n벌(탐색, 확인, 무게 격자(15000~16599)에 쓴 밤과 겹치지 않게).

사용: python scripts/review1217/arrival_sens.py [--n 400] [--workers 8]
나오는 것: 04_실행파일_메모/결과메모/검토반영_20261217/도착가정_시험.json, .md, _nights.csv
"""
import os, sys, json, time
from multiprocessing import Pool
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
# 최종 안은 운행일 자료(weight_sens와 같은 곳): 일꾼도 같은 값을 물려받음
os.environ.setdefault('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'))
os.environ.setdefault('OPT2_LOGS', os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일'))
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'opt2'))
import scen_grid_eval as sge   # noqa: E402

OUT = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '검토반영_20261217')
PLANS = {'평일': 'jointgms10p15s16_optx_law_rb_final_wd', '휴일전날': 'jointgms10p15s16_optx_law'}
SHARES = (0.0, 0.3, 0.6)
K = 0.25
KEEP = ('name', 'seed', 'J_user', 'c_first', 'c_n20', 'c_st', 'c_nfirst')
_SHARE = [0.0]


def _init_w(nt, plans):
    sge._init(nt, 'tt', K, 'jointgsop', 1.0, plans)
    import sim_v1
    orig = sim_v1.simulate

    def sim_app(*a, **kw):
        kw['app_share'] = _SHARE[0]
        return orig(*a, **kw)
    sim_v1.simulate = sim_app


def _one(a):
    name, sd, share = a
    _SHARE[0] = share
    r = sge._one((name, sd))
    out = {c: r[c] for c in KEEP if c in r}
    out['share'] = share
    return out


def arg(name, default, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    ns = arg('--n', 400, int); seed0 = arg('--seed0', 17000, int); workers = arg('--workers', 8, int)
    res, md = {}, ['# 도착 가정 시험: 시간표를 보고 나오는 승객 비율에 따른 최종 시간표의 효과', '',
                   f'- 평가기: sim_v1 및 joint_validate._one(weight_sens.py와 같음, 거점 기다리기 없음), k {K}, 밤 {ns}벌(씨앗 {seed0}~{seed0 + ns - 1}), 일꾼 {workers}',
                   '- share = 계획 통과 시각 2~4분 전에 나오는 승객 비율(나머지는 무작위). 0 = 기본 가정.', '',
                   '| 밤 | share | 현행 J | 최종 J | ΔJ(%) ± se | 20분 넘게 기다린 사람(현행 → 최종, 명/밤) | 평균 처음 대기(분) |', '|---|---|---|---|---|---|---|']
    allrows = []
    t0 = time.time()
    for nt, plan in PLANS.items():
        names = ('base', sge._key(plan))
        sge._init(nt, 'tt', K, 'jointgsop', 1.0, (plan,))          # 입력 파일 점검(없으면 여기서 멈춤)
        rows = []
        tasks = [(nm, sd, sh) for sh in SHARES for nm in names for sd in range(seed0, seed0 + ns)]
        with Pool(workers, initializer=_init_w, initargs=(nt, (plan,))) as pool:
            for i, r in enumerate(pool.imap_unordered(_one, tasks, chunksize=2)):
                rows.append(r)
                if (i + 1) % 400 == 0:
                    print(f'{nt} {i + 1}/{len(tasks)}, {time.time() - t0:.0f}s', flush=True)
        df = pd.DataFrame(rows)
        df['nt'] = nt
        allrows.append(df)
        res[nt] = {'plan': plan, 'nights': ns}
        for sh in SHARES:
            b = df[(df['name'] == 'base') & (df['share'] == sh)].set_index('seed').sort_index()
            p = df[(df['name'] == names[1]) & (df['share'] == sh)].set_index('seed').sort_index()
            d = p['J_user'] - b['J_user']
            dn = p['c_n20'] - b['c_n20']
            r = {'J_base': float(b['J_user'].mean()), 'J_plan': float(p['J_user'].mean()),
                 'dJ_pct': float(d.mean() / b['J_user'].mean() * 100), 'dJ_pct_se': float(d.std(ddof=1) / np.sqrt(len(d)) / b['J_user'].mean() * 100),
                 'n20_base': float(b['c_n20'].mean()), 'n20_plan': float(p['c_n20'].mean()), 'd_n20': float(dn.mean()),
                 'd_n20_se': float(dn.std(ddof=1) / np.sqrt(len(dn))),
                 'wait_base': float((b['c_first'] / b['c_nfirst']).mean()) if 'c_nfirst' in b else None,
                 'wait_plan': float((p['c_first'] / p['c_nfirst']).mean()) if 'c_nfirst' in p else None}
            res[nt][f'share_{sh:g}'] = r
            wb = '' if r['wait_base'] is None else f"{r['wait_base']:.2f} → {r['wait_plan']:.2f}"
            md.append(f"| {nt} | {sh:g} | {r['J_base']:,.0f} | {r['J_plan']:,.0f} | {r['dJ_pct']:+.2f} ± {r['dJ_pct_se']:.2f} | "
                      f"{r['n20_base']:,.0f} → {r['n20_plan']:,.0f} ({r['d_n20']:+.0f} ± {r['d_n20_se']:.0f}) | {wb} |")
            print(nt, f'share {sh:g}', f"ΔJ {r['dJ_pct']:+.2f}% ± {r['dJ_pct_se']:.2f}, 20분 넘김 {r['d_n20']:+.0f}명, 대기 {wb}", flush=True)
    res['seconds'] = round(time.time() - t0)
    md += ['', f'- 걸린 시간 {res["seconds"]}초. 만든 코드 `scripts/review1217/arrival_sens.py`.']
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, '도착가정_시험.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, '도착가정_시험.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    pd.concat(allrows).to_csv(os.path.join(OUT, '도착가정_시험_nights.csv'), index=False, encoding='utf-8-sig')
    print('saved', os.path.join(OUT, '도착가정_시험.md'))


if __name__ == '__main__':
    main()
