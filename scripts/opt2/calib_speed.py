"""구간 시간 보정 배율: 로거로 재구성한(prep_trips.py) 완주 한 바퀴의 실측 시간 ÷ 계획(구간 중앙값 합): 노선 및 밤 유형별 중앙값
계획 구간 시간이 실제보다 2~6% 짧아 보정함. 결과: data/speed_factor.json"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json
import pandas as pd
import sim
NT = {'20261127': '휴일전날', '20261128': '휴일전날', '20261129': '평일', '20261130': '평일'}   # 재구성한 밤 → 밤 유형(유형마다 두 밤)
rows = []
nets = {nt: sim.Net(nt) for nt in set(NT.values())}
for night, nt in NT.items():
    T = pd.read_csv(f'{opt2cfg.DATA}/trips_{night}.csv', encoding='utf-8-sig')
    T = T[T['complete']]
    for _, x in T.iterrows():
        r = nets[nt].r[x['route']]; N = r['N']
        s0 = int(x['start_seq']) - 1
        t = float(x['t_dep'])
        for k in range(N - 1):
            t += r['med'][(s0 + k) % N, sim.hour_index(t)]
        plan = t - float(x['t_dep']); obs = float(x['t_last']) - float(x['t_dep'])
        if plan > 30 and 0.7 < obs / plan < 1.4:
            rows.append((nt, night, x['route'], obs / plan))
df = pd.DataFrame(rows, columns=['ntype', 'night', 'route', 'ratio'])
f = df.groupby(['ntype', 'route'])['ratio'].agg(['median', 'count', 'std']).round(3)
print(f.to_string())
out = {nt: {rt: float(v) for rt, v in g['median'].droplevel(0).items()} for nt, g in f.groupby(level=0)}
pooled = df.groupby('route')['ratio'].median()
for nt in out:
    allm = float(df[df.ntype == nt]['ratio'].median())
    for rt in sim.R:
        if rt not in out[nt] or f.loc[(nt, rt), 'count'] < 3:
            other = [o for o in out if o != nt][0]
            if (other, rt) in f.index and f.loc[(other, rt), 'count'] >= 3:
                out[nt][rt] = float(f.loc[(other, rt), 'median'])   # 이 밤 유형 표본이 3개 안 되면 다른 밤 유형 값
            else:
                out[nt][rt] = float(pooled.get(rt, allm))
    out[nt]['_all'] = allm
json.dump(out, open(os.path.join(opt2cfg.DATA, 'speed_factor.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print({nt: round(v['_all'], 3) for nt, v in out.items()})
