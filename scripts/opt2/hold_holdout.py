"""기다리기 정책 마지막 확인(새 밤): 칸별 훑기 및 다듬기에서 고른 안을 고를 때 쓰지 않은 새 밤에서 다시 잼
안: 없음, 고정 H, 표 그대로, sel0(칸별 훑기), R1 및 R2(hold_cell_refine json, sel0과 다를 때만). 정책은 hold_cell_refine과 같은 꼴(같은 코드)로 만듦.
밤: --seed0 9000부터 --n벌(탐색 8000~8799 및 확인 7000~7799와 겹치지 않게). --k(운행 시간 변동, 기본 0.25)를 바꿔 견고성도 봄.
사용: python scripts/opt2/hold_holdout.py <wd|he> [--table 정책 json] [--start goal] [--n 1600] [--seed0 9000] [--k 0.25] [--demand-scale 1] [--hmax 5] [--workers 0] [--out-dir 폴더] [--tag 이름]
출력: <OPT2_LOGS>/hold_holdout_<이름>.md, _mean.csv 및 _diff.csv
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json, time
from multiprocessing import Pool
import numpy as np, pandas as pd
import hold_confirm_v1 as hc
import hold_cell_refine as hcr
import opt2cfg
import opt_v6 as o

arg = hcr.arg
BANDS = hcr.BANDS


def _init_ds(nt, start, k, tables, ds):
    """--demand-scale: 수요를 ds배로 늘리거나 줄여 같은 정책을 잼(sim_v1.simulate의 demand_scale을 작업 프로세스 안에서만 바꿔 끼움)"""
    hcr._init_w(nt, start, k, tables)
    if ds != 1.0:
        import sim_v1
        orig = sim_v1.simulate

        def sim_ds(*a, **kw):
            kw['demand_scale'] = ds
            return orig(*a, **kw)
        sim_v1.simulate = sim_ds


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = arg('--start', 'goal'); ns = arg('--n', 1600, int); seed0 = arg('--seed0', 9000, int); k = arg('--k', 0.25, float)
    ds = arg('--demand-scale', 1.0, float)
    hmax = arg('--hmax', 5.0, float); workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1)
    used = set(range(7000, 7800)) | set(range(8000, 8800))
    assert not (set(range(seed0, seed0 + ns)) & used), '고를 때 쓴 밤(7000~7799, 8000~8799)과 겹침'
    tab = arg('--table', f'holds_rl2_goal_{nt}_cem_warm_st_base+nov+dlnn_s1_h5')
    key = json.load(open(os.path.join(o.D, f'holds_jointg_{start}_{nt}.json'), encoding='utf-8'))
    F = {(str(rt), int(ib)): [min(float(h), 5.0)] * 7 for rt, ib, h in key['hubs']}
    tp = tab if os.path.isfile(tab) else os.path.join(o.D, tab if tab.endswith('.json') else tab + '.json')
    tj = json.load(open(tp, encoding='utf-8'))
    tab_hubs = [(str(rt), int(ib)) for rt, ib in tj['hubs']]
    Htab = {h: [float(v) for v in tj['H_by_hour'][j]] for j, h in enumerate(tab_hubs)}
    th_tab = float(tj.get('theta', 0.3)); tabn = os.path.splitext(os.path.basename(tp))[0]
    tables = {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'Htab': Htab, 'tab_hubs': tab_hubs,
              'theta_tab': th_tab, 'hmax': hmax}
    stem = f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}'
    stem = arg('--policy-from', stem)   # 칸 훑기 및 다듬기 결과를 가져올 이름. 다른 시간표 위에서 새로 고른 정책이면 <기본 이름>_on_<시간표>
    Sc = pd.read_csv(os.path.join(opt2cfg.LOGS, f'hold_hub_scan_{stem}_scan.csv'), encoding='utf-8-sig')
    cells = [j * 2 + b for j, h in enumerate(tab_hubs) for b in (0, 1) if any(Htab[h][i] > 0 for i in BANDS[b])]
    sel0 = hcr.nm_of({int(c): 1.0 for c in Sc.loc[Sc['dJ'] < 0, '칸']})
    allc = hcr.nm_of({c: 1.0 for c in cells})
    show = {'none': 'none', 'fixed': 'fixed', allc: 'table_H', sel0: 'sel0'}
    for lab in ('z1', 'z2'):
        jp = os.path.join(opt2cfg.LOGS, f'holds_cell_refine_{stem}_{lab}.json')
        if os.path.isfile(jp):
            st = json.load(open(jp, encoding='utf-8'))['settings']
            nm = hcr.nm_of({int(c): float(s) for c, s in st['cells_scales']}, float(st['theta_mult']))
            show.setdefault(nm, 'R1' if lab == 'z1' else 'R2')
    names = list(show)
    sfx = hc.scen_suffix()
    tag = arg('--tag', f'{stem}' + ('' if (not sfx or stem.endswith(sfx)) else sfx) + f'_k{k:g}_n{ns}' + (f'_ds{ds:g}' if ds != 1.0 else ''))
    L_dir = arg('--out-dir', opt2cfg.LOGS)
    os.makedirs(L_dir, exist_ok=True)
    t0 = time.time()
    print(f'=== 기다리기 정책 마지막 확인(새 밤), {nt}, 표 {tabn}, 안 {[show[n] for n in names]}, 밤 {seed0}~{seed0 + ns - 1}, k {k}, 수요 × {ds:g}, 작업 프로세스 {workers}', flush=True)
    seeds = list(range(seed0, seed0 + ns))
    cache = {}
    todo = [(nm, sd) for nm in names for sd in seeds]
    with Pool(workers, initializer=_init_ds, initargs=(nt, start, k, tables, ds)) as pool:
        for j, r in enumerate(pool.imap_unordered(hc._one, todo, chunksize=1)):
            cache[(r['name'], r['seed'])] = r
            if (j + 1) % 2000 == 0:
                print(f'    {j + 1}/{len(todo)} ({time.time() - t0:.0f}초)', flush=True)
    print(f'  {time.strftime("%H:%M:%S")} {len(todo)}밤 {time.time() - t0:.0f}초 (한 밤 {(time.time() - t0) / len(todo) * workers:.2f}초, 작업 프로세스 하나 기준)', flush=True)
    df = pd.DataFrame([cache[(nm, s)] for nm in names for s in seeds])
    df['안'] = df['name'].map(lambda v: show[v])
    cols = ['J_user', 'mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'xfer_p_gt20', 'stranded', 'xfer_stranded',
            'passed_by_full', 'hold_bus_min', 'hold_pax_min', 'n_hold']
    cols = [c for c in cols if c in df.columns]
    order = [show[nm] for nm in names]
    M = df.groupby('안')[cols].mean().reindex(order)
    d = df.set_index(['안', 'seed'])[cols]
    out = []
    for a in order:
        for ref in ('none', 'sel0'):
            if a == ref or a == 'none' or (a == 'fixed' and ref != 'none'):
                continue
            dd = d.loc[a] - d.loc[ref]
            out.append({'안': a, '기준': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    pd.set_option('display.width', 250)
    print(M.round(3).to_string()); print(O.to_string(index=False), flush=True)
    base_nm = f'hold_holdout_{tag}'
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    md = [f'# 기다리기 정책 마지막 확인(새 밤, 정밀 평가기 sim_v1): {nt}, 시작 안 {start}{hc.scen_note()}', '',
          f'- 표 {tabn}, theta {th_tab}, λ 없음, 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 고를 때 쓴 7000~7799 및 8000~8799와 겹치지 않음, 안끼리 공통 난수 대응), '
          f'k {k}, 수요 × {ds:g}, {time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          '- sel0 = 칸별 훑기(hold_hub_scan)에서 ΔJ < 0인 칸, R1과 R2 = 칸 다듬기(hold_cell_refine) 결과. 이 밤은 어느 안을 고를 때도 쓰지 않았으므로 치우침 없는 값.', '',
          '## 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for a in order:
        md.append(f'| {a} | ' + ' | '.join(f'{M.loc[a, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 |',
           '|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
