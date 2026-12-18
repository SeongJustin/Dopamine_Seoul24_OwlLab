"""출발 흔들림 다시 재기: 같은 밤 유형 두 밤(11/27, 11/28)의 같은 끝 및 같은 순서 출발 짝 차이
짝 짓기: 같은 수일 때 순서대로 짝, |차이| > 20분은 되짚기 오류로 뺌. 한 밤 흔들림 σ = 짝 차이 표준편차 ÷ √2.
날마다 같은 치우침(늘 늦는 기사 등)은 이 값에 안 잡힘 → 평가는 σ와 2.4분(보수적인 큰 값, 민감도용) 두 가지로.
사용: python3 measure_dep_jitter.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json
import numpy as np, pandas as pd
import sim
R = sim.R


def deps(night):
    T = pd.read_csv(f'{opt2cfg.DATA}/trips_{night}.csv', encoding='utf-8-sig')
    T = T[(T.cycle == 0) & (T.at_terminal == 1)]
    out = {}
    for rt, g in T.groupby('route'):
        turn = R[rt]['turn'] + 1
        for _, x in g.iterrows():
            s = int(x.start_seq)
            key = 'A' if s <= 9 else ('B' if abs(s - turn) <= 8 else None)
            if key:
                out.setdefault((rt, key), []).append(float(x.t_dep))
    return {k: sorted(v) for k, v in out.items()}


a, b = deps('20261127'), deps('20261128')
dd, big = [], []
for k in sorted(set(a) & set(b)):
    if len(a[k]) != len(b[k]):
        continue
    for u, v in zip(a[k], b[k]):
        (big if abs(v - u) > 20 else dd).append(v - u)
dd = np.array(dd)
sd = float(dd.std()); mad = float(np.median(np.abs(dd - np.median(dd))) * 1.4826)
res = {'pairs': int(len(dd)), 'median_abs': round(float(np.median(np.abs(dd))), 2), 'sd_diff': round(sd, 2), 'sigma_one_night': round(sd / 2 ** 0.5, 2),
       'robust_sigma': round(mad / 2 ** 0.5, 2), 'share_abs_gt5': round(float((np.abs(dd) > 5).mean()), 3), 'excluded_gt20': [round(z, 1) for z in big]}
print(json.dumps(res, ensure_ascii=False))
json.dump(res, open(os.path.join(opt2cfg.DATA, 'dep_jitter_v4.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
