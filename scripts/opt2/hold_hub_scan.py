"""거점별 기다리기 기여도 훑기: 한 거점 및 한 시간대 묶음에서만 기다릴 때 정밀 평가기(sim_v1) J_user가 어떻게 바뀌나
배경: CEM 정책의 짧은 H 표를 λ 없이 쓰면 정밀 평가기에서도 개선이 큰데, 거점 모두에 같은 규칙(hold_precise_cem 꼴 c)을 쓰면 개선이 작음
      → 어느 거점 및 시간대에서 기다리느냐가 중요해 보임. 그 칸을 정밀 평가기로 하나씩 잰다.
표: --table 정책 json의 거점 × 시간대 H(기본 CEM 시드 1 +nov+dlnn), theta는 표의 값, λ 없음.
1단계(훑기): 거점 × 시간대 묶음 2개(a = 23, 0, 1시, b = 2~5시) 칸 하나씩만 표 H로 기다리는 후보(표 H가 모두 0인 칸은 뺌)를
      탐색 밤(--seed-search부터 --n-search벌)에서 없음과 공통 난수 짝으로 비교.
2단계(고르기): sel = ΔJ < −z × se(개선이 뚜렷한 칸), sel0 = ΔJ < 0인 칸.
3단계(확인): 없음, 고정 H, 표 그대로(table_H = hold_confirm_v1의 learned_H), sel 및 sel0을 확인 밤(--seed0부터 --n벌, hold_confirm_v1과 같은 7000~)에서 비교.
      J_user 및 지표는 hold_confirm_v1._one 그대로(정책만 바꿔 끼움, hold_precise_cem과 같은 방식).
사용: python scripts/opt2/hold_hub_scan.py <wd|he> [--table 정책 json] [--start goal] [--n-search 400] [--seed-search 8000] [--n 800] [--seed0 7000]
      [--z 1.0] [--k 0.25] [--workers 0] [--max-cells 0] [--tag 이름]
출력: <OPT2_LOGS>/hold_hub_scan_<이름>.md, _scan.csv, _mean.csv, _diff.csv 및 holds_hub_scan_<이름>.json(sel 정책, hold_confirm_v1로 다시 잴 수 있는 꼴)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json, time
from multiprocessing import Pool
import numpy as np, pandas as pd
import hold_confirm_v1 as hc
import opt2cfg
import opt_v6 as o

_ORIG_HOLD_FOR = hc.hold_for
HOURS = [23, 0, 1, 2, 3, 4, 5]
BANDS = {0: range(0, 3), 1: range(3, 7)}          # 시간대 묶음 a, b(머리 설명)
BAND_NAME = {0: '23~1시', 1: '2~5시'}


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def h_rows(cells, T):
    """칸 번호 묶음(j * 2 + 묶음) → {거점: [7]} 최대 대기 표(고른 칸만 표 H, 나머지 0)"""
    out = {}
    for c in cells:
        j, b = divmod(int(c), 2)
        h = T['tab_hubs'][j]
        row = out.setdefault(h, [0.0] * 7)
        for i in BANDS[b]:
            row[i] = T['Htab'][h][i]
    return out


def _hold_of(name):
    """후보 이름 ('m', 칸 번호 튜플) → sim_v1 hold(λ 없음). 글자 이름(none 및 fixed)은 hold_confirm_v1 그대로"""
    if not isinstance(name, tuple):
        return _ORIG_HOLD_FOR(name)
    T = hc.G['T']
    return {'w': 0.0, 'mode': 'state', 'theta': T['theta_tab'], 'gap_last': hc.X_CAP, 'xmass': 'alight', 'H_by_hour': h_rows(name[1], T)}


def _init_w(nt, start, k, tables):
    hc._init(nt, start, k, tables)
    hc.hold_for = _hold_of


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = arg('--start', 'goal'); ns_s = arg('--n-search', 400, int); s_s = arg('--seed-search', 8000, int)
    ns = arg('--n', 800, int); seed0 = arg('--seed0', 7000, int); z = arg('--z', 1.0, float); k = arg('--k', 0.25, float)
    workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1); maxc = arg('--max-cells', 0, int)
    tab = arg('--table', f'holds_rl2_goal_{nt}_cem_warm_st_base+nov+dlnn_s1_h5')
    assert not (set(range(s_s, s_s + ns_s)) & set(range(seed0, seed0 + ns))), '탐색 밤과 확인 밤이 겹침'
    kp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    key = json.load(open(kp, encoding='utf-8'))
    F = {(str(rt), int(ib)): [min(float(h), 5.0)] * 7 for rt, ib, h in key['hubs']}
    tp = tab if os.path.isfile(tab) else os.path.join(o.D, tab if tab.endswith('.json') else tab + '.json')
    tj = json.load(open(tp, encoding='utf-8'))
    tab_hubs = [(str(rt), int(ib)) for rt, ib in tj['hubs']]
    Htab = {h: [float(v) for v in tj['H_by_hour'][j]] for j, h in enumerate(tab_hubs)}
    th_tab = float(tj.get('theta', 0.3)); tabn = os.path.splitext(os.path.basename(tp))[0]
    tables = {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'Htab': Htab, 'tab_hubs': tab_hubs, 'theta_tab': th_tab}
    cells = [j * 2 + b for j, h in enumerate(tab_hubs) for b in (0, 1) if any(Htab[h][i] > 0 for i in BANDS[b])]
    if maxc:
        cells = cells[:maxc]
    tag = arg('--tag', f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}' + hc.scen_suffix())
    L_dir = opt2cfg.LOGS
    os.makedirs(L_dir, exist_ok=True)
    t0 = time.time()
    print(f'=== 거점별 기다리기 기여도 훑기(정밀 평가기 sim_v1), {nt}, 시작 안 {start}, 표 {tabn}, theta {th_tab}, λ 없음, 칸 {len(cells)}개, '
          f'탐색 밤 {s_s}~{s_s + ns_s - 1}, 확인 밤 {seed0}~{seed0 + ns - 1}, z {z}, k {k}, 작업 프로세스 {workers}', flush=True)
    cache = {}
    S_seeds = list(range(s_s, s_s + ns_s)); C_seeds = list(range(seed0, seed0 + ns))

    def run(pool, names, seeds, what):
        todo = [(nm, sd) for nm in names for sd in seeds if (nm, sd) not in cache]
        t1 = time.time()
        for j, r in enumerate(pool.imap_unordered(hc._one, todo, chunksize=1)):
            cache[(r['name'], r['seed'])] = r
            if (j + 1) % 2000 == 0:
                print(f'    {what} {j + 1}/{len(todo)} ({time.time() - t0:.0f}초)', flush=True)
        if todo:
            print(f'  {time.strftime("%H:%M:%S")} {what}: {len(todo)}밤 {time.time() - t1:.0f}초 (한 밤 {(time.time() - t1) / len(todo) * workers:.2f}초, 작업 프로세스 하나 기준)', flush=True)

    def diff(nm, seeds, col='J_user', ref='none'):
        return np.array([cache[(nm, s)][col] - cache[(ref, s)][col] for s in seeds])

    single = [('m', (c,)) for c in cells]
    allc = ('m', tuple(cells))
    with Pool(workers, initializer=_init_w, initargs=(nt, start, k, tables)) as pool:
        run(pool, ['none'], S_seeds, '없음(탐색 밤)')
        run(pool, single, S_seeds, f'칸 하나씩 {len(single)}개')
        rows = []
        for nm in single:
            c = nm[1][0]; j, b = divmod(c, 2); h = tab_hubs[j]; d = diff(nm, S_seeds)
            rows.append({'칸': c, '노선': h[0], '정류소': h[1], '묶음': BAND_NAME[b], 'H': '/'.join(f'{Htab[h][i]:.2f}' for i in BANDS[b]),
                         'dJ': round(float(d.mean()), 2), 'se': round(float(d.std(ddof=1) / np.sqrt(len(d))), 2),
                         'd_xfer_wait': round(float(diff(nm, S_seeds, 'xfer_mean_wait').mean()), 5),
                         'd_first_wait': round(float(diff(nm, S_seeds, 'mean_wait').mean()), 5),
                         'd_xfer_stranded': round(float(diff(nm, S_seeds, 'xfer_stranded').mean()), 3),
                         'n_hold': round(float(np.mean([cache[(nm, s)]['n_hold'] for s in S_seeds])), 3),
                         'hold_bus_min': round(float(np.mean([cache[(nm, s)]['hold_bus_min'] for s in S_seeds])), 3)})
        Sc = pd.DataFrame(rows).sort_values('dJ')
        sel = ('m', tuple(sorted(int(c) for c in Sc.loc[Sc['dJ'] < -z * Sc['se'], '칸'])))
        sel0 = ('m', tuple(sorted(int(c) for c in Sc.loc[Sc['dJ'] < 0, '칸'])))
        show = {'none': 'none', 'fixed': 'fixed', allc: 'table_H'}
        for nm, lab in ((sel0, 'sel0'), (sel, 'sel')):
            if nm[1]:
                show[nm] = show.get(nm, lab) if nm != allc else 'table_H'
        names = [nm for nm in dict.fromkeys(['none', 'fixed', allc, sel, sel0]) if nm in show]
        run(pool, [nm for nm in names if isinstance(nm, tuple)], S_seeds, '모은 안(탐색 밤)')
        run(pool, names, C_seeds, '확인')
    df = pd.DataFrame([cache[(nm, s)] for nm in names for s in C_seeds])
    df['안'] = df['name'].map(lambda v: show[v])
    cols = ['J_user', 'mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'xfer_p_gt20', 'stranded', 'xfer_stranded',
            'passed_by_full', 'hold_bus_min', 'hold_pax_min', 'n_hold']
    cols = [c for c in cols if c in df.columns]
    order = [show[nm] for nm in names]
    M = df.groupby('안')[cols].mean().reindex(order)
    d = df.set_index(['안', 'seed'])[cols]
    out = []
    for a in order:
        for ref in ('none', 'fixed'):
            if a == ref or (ref == 'fixed' and a == 'none'):
                continue
            dd = d.loc[a] - d.loc[ref]
            out.append({'안': a, '기준': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    pd.set_option('display.width', 250)
    print(Sc.head(15).to_string(index=False)); print(M.round(3).to_string()); print(O.to_string(index=False))
    base_nm = f'hold_hub_scan_{tag}'
    Sc.to_csv(os.path.join(L_dir, base_nm + '_scan.csv'), index=False, encoding='utf-8-sig')
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    pick = sel if sel[1] else sel0
    HB = h_rows(pick[1], tables) if pick[1] else {}
    pol = {'hubs': [[rt, ib] for rt, ib in HB], 'hours': HOURS, 'theta': th_tab, 'hmax': 5.0,
           'H_by_hour': [HB[h] for h in HB], 'lam_by_hour': None,
           'method': f'hold_hub_scan (정밀 평가기로 거점 × 시간대 칸별 기여를 재고 개선되는 칸만 남김, 표 {tabn}, λ 없음)',
           'settings': {'start': start, 'table': tabn, 'n_search': ns_s, 'seed_search': s_s, 'n_confirm': ns, 'seed0': seed0, 'z': z, 'k': k,
                        'picked': 'sel' if sel[1] else 'sel0', 'cells': list(pick[1])},
           'confirm': O.to_dict('records'), 'note': '탐색 결과: 확인 밤 값으로 판단'}
    json.dump(pol, open(os.path.join(L_dir, f'holds_hub_scan_{tag}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    insum = lambda nm: (f'{diff(nm, S_seeds).mean():+.1f}' if (nm, S_seeds[0]) in cache else '-')
    md = [f'# 거점별 기다리기 기여도 훑기(정밀 평가기 sim_v1): {nt}, 시작 안 {start}{hc.scen_note()}', '',
          f'- 표 {tabn}, theta {th_tab}, λ 없음, 칸 {len(cells)}개(거점 × 23~1시, 2~5시), 탐색 밤 {s_s}~{s_s + ns_s - 1}({ns_s}벌), '
          f'확인 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), z {z}, k {k}, {time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          f'- 고른 칸: sel(ΔJ < −{z:g} se) {len(sel[1])}개, sel0(ΔJ < 0) {len(sel0[1])}개. 탐색 밤 ΔJ: 표 그대로 {insum(allc)}, sel {insum(sel) if sel[1] else "-"}, '
          f'sel0 {insum(sel0) if sel0[1] else "-"}, 칸 하나씩의 합 {Sc["dJ"].sum():+.1f}',
          '- 탐색 밤에서 고른 칸은 낙관적이므로 확인 밤 값으로 판단. 확인 밤은 hold_confirm_v1과 같아 없음과 고정 H 값이 같아야 함.',
          '', '## 확인 밤 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for a in order:
        md.append(f'| {a} | ' + ' | '.join(f'{M.loc[a, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 |',
           '|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} |")
    md += ['', '## 칸별 기여(탐색 밤, 그 칸에서만 기다릴 때 − 없음, 좋은 순)', '',
           '| 노선 | 정류소 순번 | 시간대 | 표 H(분) | ΔJ ± se | Δ갈아탈 때 대기 | Δ처음 대기 | Δ환승 승차 실패 | 기다림 횟수 | 기다린 버스 분 |', '|---|---|---|---|---|---|---|---|---|---|']
    for _, r in Sc.iterrows():
        md.append(f"| {r['노선']} | {r['정류소']} | {r['묶음']} | {r['H']} | {r['dJ']:+.1f} ± {r['se']:.1f} | {r['d_xfer_wait']:+.4f} | {r['d_first_wait']:+.4f} | "
                  f"{r['d_xfer_stranded']:+.3f} | {r['n_hold']:.2f} | {r['hold_bus_min']:.2f} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
