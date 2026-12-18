"""목적식 무게 민감도: 고른 안이 J_user의 무게를 바꿔도 같은 순서 및 비슷한 개선 비율인지 봄
정밀 평가기(sim_v1, joint_validate._one 그대로)로 현행(base)과 안들을 같은 밤 및 같은 난수로 돌려 J_user의 성분을 밤마다 남기고,
무게 격자에서 J를 다시 셈(밤을 다시 돌리지 않음).
  J_user(기본) = Σ처음 대기 + 20 × W20 × (20분 넘은 처음 대기 수) + W_ST × (승차 실패한 승객, 갈아타기 아님)
               + Σ갈아타기 대기 벌점 c(w)(40분에서 자름) + c(40) × (승차 실패한 갈아타기 승객) + W_ONB × (거점 기다림 승객×분)
  기본 무게: W20 1, W_ST 60, c = 10분까지 그대로이고 넘으면 지수(τ 10), W_ONB 0.2
격자: W20 {0, 0.5, 1, 2, 3} × W_ST {30, 60, 120} × 갈아타기 벌점 {직선, τ 7.5, τ 10, τ 15} × W_ONB {0, 0.2, 0.5} = 180가지
사용: python weight_sens.py <wd|he> --plans a,b,c [--n 1600] [--seed0 15000] [--k 0.25] [--workers 5] [--tag 이름]
  안 이름은 scen_v6_<이름>_<밤 유형>.json의 <이름>(예: tt, goal 및 jointgsopwe0t10_tt).
  밤: 15000부터(탐색, 확인, 마지막 확인 및 격자에서 쓴 밤과 겹치지 않게).
출력: <OPT2_LOGS>/weight_sens_<이름>.md, _nights.csv 및 _grid.csv
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import itertools, time
from multiprocessing import Pool
import numpy as np, pandas as pd
import opt2cfg
import scen_grid_eval as sge

W20S, WSTS, XPENS, WONBS = (0.0, 0.5, 1.0, 2.0, 3.0), (30.0, 60.0, 120.0), ('xlin', 'x75', 'x100', 'x150'), (0.0, 0.2, 0.5)
DEF = (1.0, 60.0, 'x100', 0.2)
XNAME = {'xlin': '직선', 'x75': 'τ 7.5', 'x100': 'τ 10', 'x150': 'τ 15'}


SAFE_COLS = ('c_nfirst', 'c_first_s05', 'c_n20_s05', 'c_wsum_s05', 'c_first_s10', 'c_n20_s10', 'c_wsum_s10')


def jsafe(df, key):
    """처음 대기 및 20분 넘김에 정류소 안전 무게(β 0.5 = s05, 1.0 = s10)를 준 J_user. 무게는 이 밤 처음 탄 승객 평균 1로 나눔"""
    sc = df['c_nfirst'] / df[f'c_wsum_{key}']
    return df['J_user'] - df['c_first'] - 20.0 * df['c_n20'] + (df[f'c_first_{key}'] + 20.0 * df[f'c_n20_{key}']) * sc


def jw(df, w20, wst, xp, wonb):
    return df['c_first'] + 20.0 * w20 * df['c_n20'] + wst * df['c_st'] + df['c_' + xp] + wonb * df['c_holdpax']


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    plans = [x for x in sge.arg('--plans', '').split(',') if x]
    assert plans, '--plans가 필요함'
    ns = sge.arg('--n', 1600, int); seed0 = sge.arg('--seed0', 15000, int); k = sge.arg('--k', 0.25, float)
    workers = sge.arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1)
    otag = sge.arg('--tag', f'{nt}_n{ns}')
    names = ('base',) + tuple(sge._key(p_) for p_ in plans)
    show = {'base': '현행'} | {sge._key(p_): p_ for p_ in plans}
    t0 = time.time()
    sge._init(nt, 'tt', k, 'jointgsop', 1.0, tuple(plans))      # 작업 프로세스 띄우기 전에 한 번(입력 파일이 없으면 여기서 멈춤)
    rows = []
    with Pool(workers, initializer=sge._init, initargs=(nt, 'tt', k, 'jointgsop', 1.0, tuple(plans))) as pool:
        for i, r in enumerate(pool.imap_unordered(sge._one, [(nm, sd) for nm in names for sd in range(seed0, seed0 + ns)], chunksize=1)):
            rows.append({c: r[c] for c in ('name', 'seed', 'J_user', 'c_first', 'c_n20', 'c_st', 'c_xst', 'c_xlin', 'c_x75', 'c_x100', 'c_x150', 'c_holdpax')
                         + SAFE_COLS if c in r})                      # 안전 점수 파일(stop_safety_w)이 있으면 안전 무게 성분도
            if (i + 1) % 400 == 0:
                print(f'{i + 1}/{len(names) * ns} 밤, {time.time() - t0:.0f}s', flush=True)
    df = pd.DataFrame(rows).sort_values(['name', 'seed']).reset_index(drop=True)
    gap = float((jw(df, *DEF) - df['J_user']).abs().max() / df['J_user'].abs().max())
    assert gap < 1e-9, f'기본 무게로 다시 센 J가 J_user와 다름({gap})'
    L = opt2cfg.LOGS
    df.to_csv(os.path.join(L, f'weight_sens_{otag}_nights.csv'), index=False, encoding='utf-8-sig')
    piv = {nm: df[df['name'] == nm].set_index('seed') for nm in names}
    grid = []
    for w20, wst, xp, wonb in itertools.product(W20S, WSTS, XPENS, WONBS):
        jb = jw(piv['base'], w20, wst, xp, wonb)
        rec = {'W20': w20, 'W_ST': wst, '갈아타기': XNAME[xp], 'W_ONB': wonb}
        means = {}
        for nm in names[1:]:
            jp = jw(piv[nm], w20, wst, xp, wonb); d = jp - jb
            means[nm] = float(jp.mean())
            rec[f'{show[nm]}_%'] = round(float(d.mean() / jb.mean() * 100), 3)
            rec[f'{show[nm]}_se%'] = round(float(d.std(ddof=1) / np.sqrt(len(d)) / jb.mean() * 100), 3)
        rec['순서'] = ' < '.join(show[nm] for nm in sorted(means, key=means.get))
        grid.append(rec)
    G = pd.DataFrame(grid)
    G.to_csv(os.path.join(L, f'weight_sens_{otag}_grid.csv'), index=False, encoding='utf-8-sig')
    d0 = G[(G['W20'] == DEF[0]) & (G['W_ST'] == DEF[1]) & (G['갈아타기'] == XNAME[DEF[2]]) & (G['W_ONB'] == DEF[3])].iloc[0]
    md = [f'# 목적식 무게 민감도(정밀 평가기 sim_v1): {nt}', '',
          f'- 밤 {ns}벌(시드 {seed0}~{seed0 + ns - 1}), 운행 변동 k {k}, 수요 1배, 안: ' + ', '.join(plans) + f', 작업 프로세스 {workers}, {time.time() - t0:.0f}초',
          f'- 무게 격자 {len(G)}가지: W20 {list(W20S)} × W_ST {list(WSTS)} × 갈아타기 벌점 {[XNAME[x] for x in XPENS]} × W_ONB {list(WONBS)}. 기본은 W20 1, W_ST 60, τ 10, W_ONB 0.2.',
          f'- 기본 무게로 다시 센 J와 J_user의 차이 {gap:.1e}(같음 확인).', '',
          '| 안 | 기본 무게 현행 대비 | 격자 최소 | 격자 최대 | 개선이 2 × se보다 큰 격자 수 | 가장 나쁜 무게 |', '|---|---|---|---|---|---|']
    for nm in names[1:]:
        c = f'{show[nm]}_%'; cs = f'{show[nm]}_se%'
        w = G.loc[G[c].idxmax()]
        md.append(f"| {show[nm]} | {d0[c]:+.2f}% ± {d0[cs]:.2f} | {G[c].min():+.2f}% | {G[c].max():+.2f}% | {int((G[c] < -2 * G[cs]).sum())}/{len(G)} | "
                  f"W20 {w['W20']:g}, W_ST {w['W_ST']:g}, {w['갈아타기']}, W_ONB {w['W_ONB']:g} |")
    if all(c in df.columns for c in SAFE_COLS):                      # 안전 무게 J로 본 현행 대비
        md += ['', '| 안 | 안전 무게 β 0.5 현행 대비 | 안전 무게 β 1.0 현행 대비 | (무게 없음) |', '|---|---|---|---|']
        for nm in names[1:]:
            cells = []
            for key in ('s05', 's10'):
                jb, jp = jsafe(piv['base'], key), jsafe(piv[nm], key); d = jp - jb
                cells.append(f"{d.mean() / jb.mean() * 100:+.2f}% ± {d.std(ddof=1) / np.sqrt(len(d)) / jb.mean() * 100:.2f}")
            md.append(f"| {show[nm]} | {cells[0]} | {cells[1]} | {d0[f'{show[nm]}_%']:+.2f}% |")
        md.append('- 안전 무게: 처음 대기와 20분 넘김에 1 + β(1 − 정류소 안전 점수 safety_u)를 곱하고 밤마다 처음 탄 승객 평균 무게를 1로 나눔(`stop_safety_w.py`).')
    md += ['', f"- 기본 무게의 안 순서(J 작은 것부터): {d0['순서']}",
           f"- 격자에서 순서가 기본과 같은 곳: {int((G['순서'] == d0['순서']).sum())}/{len(G)}"]
    oth = G.loc[G['순서'] != d0['순서'], '순서'].value_counts()
    for o_, c_ in oth.head(5).items():
        md.append(f'  - 다른 순서 {c_}곳: {o_}')
    open(os.path.join(L, f'weight_sens_{otag}.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))
    print(f'저장: weight_sens_{otag}.md, 끝 {time.time() - t0:.0f} s')


if __name__ == '__main__':
    main()
