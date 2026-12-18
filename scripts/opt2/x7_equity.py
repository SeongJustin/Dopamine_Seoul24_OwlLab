"""형평: 안이 자치구 및 행정동마다 누구에게 이롭고 누구에게 불리한지
정밀 평가기(joint_validate와 같은 설정: sim_v1, 걷기 15분 이하 다른 노선 갈아타기, 출발 변동, k)로 안마다 공통 난수 대응 N밤을 돌려
처음 타는 승객(갈아타기 아님)을 타는 정류소 → 자치구(`02_가공데이터/2단계_최적화/stop_safety.csv`의 gu) 및 행정동(`심야수요_공백/정류소_행정동.csv`)으로 모음.
  자치구마다: 승객(밤 평균), 평균 대기(탄 사람), 20분 넘게 기다린 비율, 승차 실패한 사람(밤 평균): 현행 대비 차이.
  안마다 형평 지표: 자치구 평균 대기의 승객 무게 지니계수, 가장 나쁜 자치구 평균 대기, 나빠진 자치구 수(+0.2분 넘게) 및 아래 20% 동(평균 대기가 긴 동)의 평균 대기.
  갈아타는 승객은 갈아타는 정류소 자치구로 따로(평균 대기).
쓰기: python scripts/opt2/x7_equity.py <wd|he> --plans base,tt,... [--n 200] [--k 0.25] [--workers 4] [--seed0 19000] [--tag x7]
출력: <OPT2_LOGS>/x7_equity_<tag>_<밤>.md, _gu.csv 및 _dong.csv
"""
import os, sys, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import numpy as np, pandas as pd
import opt2cfg, sim, sim_v1, eval_v6
import joint_validate as jvm

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
NT = {'he': '휴일전날', 'wd': '평일'}


def _init(nt, k, plans):
    jvm._init(nt, 'tt', k, 'jointgsopwe0t10')        # 현행, 갈아타기 표, 변동 크기(시작 안 및 꼬리표는 쓰지 않음: holds 파일 읽기용)
    for p_ in plans:
        jvm.G['scen']['P:' + p_] = jvm.G['base'] if p_ == 'base' else eval_v6.load(f'scen_v6_{p_}_{nt}')


def _one(a):
    p_, sd = a
    G = jvm.G
    sc = G['scen']['P:' + p_]
    dm = eval_v6.dep_map(sc, G['base'], G['sig'], G['sig_b'])
    P, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=None, route_rng=True, dep_sd=G['sig'],
                           dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'])
    P = P.assign(ok=~P['stranded'], w=P['wait'].fillna(0.0))
    P['g20'] = P['ok'] & (P['w'] > 20)
    P['wok'] = np.where(P['ok'], P['w'], 0.0)
    g = P.groupby(['xfer', 'route', 'stop']).agg(n=('ok', 'size'), nok=('ok', 'sum'), wsum=('wok', 'sum'), n20=('g20', 'sum'))
    return p_, sd, g.reset_index().to_numpy()


def gini(x, w):
    x, w = np.asarray(x, float), np.asarray(w, float)
    m = np.isfinite(x) & (w > 0)
    x, w = x[m], w[m]
    if len(x) < 2:
        return np.nan
    o = np.argsort(x); x, w = x[o], w[o]
    cw = np.cumsum(w) / w.sum(); cx = np.cumsum(x * w) / (x * w).sum()
    return float(1.0 - np.sum((cx[1:] + cx[:-1]) * np.diff(cw)) - cx[0] * cw[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--plans', default='base,tt')
    ap.add_argument('--n', type=int, default=200)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--seed0', type=int, default=19000)
    ap.add_argument('--tag', default='x7')
    a = ap.parse_args()
    nt = NT[a.night]
    want = [p for p in a.plans.split(',') if p and p != 'base']
    plans = ['base'] + [p for p in want if os.path.exists(os.path.join(opt2cfg.DATA, f'scen_v6_{p}_{nt}.json'))]
    if len(plans) - 1 < len(want):
        print(f'[경고] 파일이 없어 뺀 안: {sorted(set(want) - set(plans))}', flush=True)
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    t0 = time.time()
    # 정류소 → 자치구 및 행정동
    S = pd.read_csv(os.path.join(PROJ, '02_가공데이터', '2단계_최적화', 'stop_safety.csv'), encoding='utf-8-sig', dtype={'stop': str})
    gu_of = dict(zip(S['stop'], S['gu']))
    Dg = pd.read_csv(os.path.join(PROJ, '02_가공데이터', '심야수요_공백', '정류소_행정동.csv'), encoding='utf-8-sig', dtype={'정류소ID': str})
    dong_of = dict(zip(Dg['정류소ID'], Dg['행정동']))
    sid = {rt: [str(s['id']) for s in sim.R[rt]['stops']] for rt in sim.R}
    jobs = [(p_, a.seed0 + i) for i in range(a.n) for p_ in plans]
    acc = {}
    with Pool(a.workers, initializer=_init, initargs=(nt, a.k, plans)) as pool:
        for j, (p_, sd, arr) in enumerate(pool.imap_unordered(_one, jobs, chunksize=2)):
            for xf, rt, st, n, nok, ws, n20 in arr:
                key = (p_, bool(xf), rt, int(st))
                v = acc.setdefault(key, np.zeros(4))
                v += (n, nok, ws, n20)
            if (j + 1) % max(1, len(jobs) // 10) == 0:
                print(f'[{time.time() - t0:.0f}s] {j + 1}/{len(jobs)}', flush=True)
    rows = []
    for (p_, xf, rt, st), (n, nok, ws, n20) in acc.items():
        s_id = sid[rt][st] if rt in sid and st < len(sid[rt]) else ''
        rows.append(dict(plan=p_, xfer=xf, route=rt, stop=st, stop_id=s_id, gu=gu_of.get(s_id, '(모름)'), dong=dong_of.get(s_id, '(모름)'),
                         n=n / a.n, nok=nok / a.n, wsum=ws / a.n, n20=n20 / a.n))
    R = pd.DataFrame(rows)
    unk = R.loc[(R.plan == 'base') & ~R.xfer & (R.gu == '(모름)'), 'n'].sum() / max(R.loc[(R.plan == 'base') & ~R.xfer, 'n'].sum(), 1e-9)

    def agg(df, by):
        g = df.groupby(['plan', by])[['n', 'nok', 'wsum', 'n20']].sum().reset_index()
        g['mean_wait'] = g['wsum'] / g['nok'].clip(lower=1e-9)
        g['p_gt20'] = g['n20'] / g['nok'].clip(lower=1e-9)
        g['stranded'] = g['n'] - g['nok']
        return g
    first = R[~R.xfer]
    GU = agg(first, 'gu'); DG = agg(first, 'dong'); XG = agg(R[R.xfer], 'gu')
    b = GU[GU.plan == 'base'].set_index('gu')
    for c in ('mean_wait', 'p_gt20', 'stranded'):
        GU[f'd_{c}'] = GU.apply(lambda r: r[c] - b.loc[r['gu'], c] if r['gu'] in b.index else np.nan, axis=1)
    stem = os.path.join(L, f'x7_equity_{a.tag}_{nt}')
    GU.round(4).to_csv(stem + '_gu.csv', index=False, encoding='utf-8-sig')
    DG.round(4).to_csv(stem + '_dong.csv', index=False, encoding='utf-8-sig')
    # 안마다 형평 지표
    db = DG[DG.plan == 'base'].set_index('dong')
    low = db[db['n'] >= 1.0].sort_values('mean_wait', ascending=False)
    low20 = list(low.index[:max(1, int(round(len(low) * 0.2)))])           # 현행에서 평균 대기가 긴 위 20% 동(밤 1명 이상 타는 동)
    md = [f'# X7 형평: 자치구 및 행정동별 ({nt}, {time.strftime("%Y-%m-%d %H:%M")})', '',
          f'정밀 평가기(sim_v1, joint_validate와 같은 설정), {a.n}밤(난수 {a.seed0}~, 안끼리 공통 난수 대응), k {a.k}, 처음 타는 승객을 타는 정류소의 자치구 및 행정동으로 모음. '
          f'자치구를 못 찾은 승객 비율 {unk:.1%}. {time.time() - t0:.0f}초.', '',
          '| 안 | 평균 대기(분) | 20분 넘김 | 승차 실패/밤 | 자치구 지니(평균 대기, 승객 무게) | 가장 나쁜 자치구 | 나빠진 자치구(+0.2분 넘게) | 대기 긴 동 20%의 평균 대기 | 갈아타기 평균 대기 |',
          '|---|---|---|---|---|---|---|---|---|']
    for p_ in plans:
        g = GU[GU.plan == p_]
        tot_ok = g['nok'].sum()
        mw = g['wsum'].sum() / max(tot_ok, 1e-9); p20 = g['n20'].sum() / max(tot_ok, 1e-9); st = g['stranded'].sum()
        gi = gini(g['mean_wait'], g['nok'])
        wg = g.sort_values('mean_wait', ascending=False).iloc[0]
        worse = int((g['d_mean_wait'] > 0.2).sum()) if p_ != 'base' else 0
        d = DG[(DG.plan == p_) & DG['dong'].isin(low20)]
        lw = d['wsum'].sum() / max(d['nok'].sum(), 1e-9)
        x = XG[XG.plan == p_]; xw = x['wsum'].sum() / max(x['nok'].sum(), 1e-9)
        md.append(f'| {p_} | {mw:.2f} | {p20:.3f} | {st:.1f} | {gi:.4f} | {wg["gu"]} {wg["mean_wait"]:.2f} | {worse} | {lw:.2f} | {xw:.2f} |')
    md += ['', '## 자치구별 평균 대기(분): 현행과 차이', '']
    piv = GU.pivot(index='gu', columns='plan', values='mean_wait')
    nb = GU[GU.plan == 'base'].set_index('gu')['n']
    piv = piv.loc[nb.sort_values(ascending=False).index.intersection(piv.index)]
    md.append('| 자치구 | 승객/밤 | ' + ' | '.join(plans) + ' |')
    md.append('|---|---|' + '---|' * len(plans))
    for gu, r in piv.iterrows():
        cells = [f'{r["base"]:.2f}'] + [f'{r[p_] - r["base"]:+.2f}' for p_ in plans[1:]]
        md.append(f'| {gu} | {nb.get(gu, 0):.0f} | ' + ' | '.join(cells) + ' |')
    md += ['', '읽는 법: 현행 칸은 평균 대기(분), 다른 안 칸은 현행과 차이(분, −가 나아짐). 공통 난수 대응이라 차이의 변동은 작음. 자치구는 정류소 위치 기준(사는 곳 아님).', '']
    open(stem + '.md', 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md[:12 + len(plans)]))
    print('->', stem + '.md')


if __name__ == '__main__':
    main()
