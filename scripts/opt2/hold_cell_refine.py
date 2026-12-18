"""거점 칸별 기다리기 다듬기: 칸별 훑기(hold_hub_scan)의 sel0을 바탕으로 칸 하나씩 바꿔 정밀 평가기(sim_v1)로 재고 개선이 뚜렷한 바꿈만 모음
배경: sel0(칸 하나씩 잴 때 ΔJ < 0인 칸)만 기다려도 표 전체를 쓸 때만큼 또는 그보다 개선이 큼: 칸 고르기가 도움이 됨.
      그래서 고른 칸의 기다림 길이, 빠진 칸 및 theta를 더 다듬어 봄.
1단계: 바탕 B = sel0(칸마다 표 H × 1). 바꿈 후보(하나씩): B의 칸마다 배율 --scales(기본 0 = 빼기, 0.5, 2, 상한 --hmax),
       B 밖 칸 중 칸별 ΔJ < +--z-add × se인 칸 더하기(배율 --add-scales, 기본 0.5, 1), theta × --theta-mult(기본 0.5, 2).
       새 탐색 밤(--seed-search 8400부터 --n-search 400벌: 칸별 훑기의 8000~8399 및 확인 7000~7799와 겹치지 않음)에서 B와 공통 난수 짝으로 비교.
2단계: 칸마다(theta는 따로) 가장 좋은 바꿈이 ΔJ < −z × se이면 받아들임. R1 = z 1, R2 = z 2. 받아들인 바꿈을 한꺼번에 적용하고, 맞물림은 탐색 밤 값으로 봄.
3단계(확인): 없음, 고정 H, 표 그대로, sel0, R1 및 R2를 확인 밤(--seed0부터 --n벌, 7000~)에서 비교.
       없음, 고정, 표 그대로 및 sel0은 칸별 훑기 확인 값과 같아야 함(_mean.csv와 자동 대조, 같은 밤 및 같은 정책이면 결과가 같음).
사용: python scripts/opt2/hold_cell_refine.py <wd|he> [--table 정책 json] [--scan-tag 칸별 훑기 이름] [--start goal] [--n-search 400] [--seed-search 8400]
      [--n 800] [--seed0 7000] [--scales 0,0.5,2] [--add-scales 0.5,1] [--theta-mult 0.5,2] [--z-add 1.0] [--hmax 5] [--k 0.25]
      [--workers 0] [--max-moves 0] [--out-dir 폴더] [--tag 이름]
출력: <OPT2_LOGS>/hold_cell_refine_<이름>.md, _moves.csv, _mean.csv, _diff.csv, holds_cell_refine_<이름>_z1.json 및 _z2.json(hold_confirm_v1로 다시 잴 수 있는 꼴)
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
BANDS = {0: range(0, 3), 1: range(3, 7)}          # a = 23, 0, 1시, b = 2~5시
BAND_NAME = {0: '23~1시', 1: '2~5시'}


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def floats(s):
    return [float(v) for v in str(s).split(',') if v.strip() != '']


def h_rows(cs, T):
    """((칸, 배율), ...) → {거점: [7]} 최대 대기 표(칸의 시간대 묶음만 표 H × 배율, 상한 hmax)"""
    out = {}
    for c, s in cs:
        if s <= 0:
            continue
        j, b = divmod(int(c), 2)
        h = T['tab_hubs'][j]
        row = out.setdefault(h, [0.0] * 7)
        for i in BANDS[b]:
            row[i] = min(T['hmax'], T['Htab'][h][i] * s)
    return out


def _hold_of(name):
    """후보 이름 ('r', ((칸, 배율), ...), theta 배율) → sim_v1 hold(λ 없음). 글자 이름(none 및 fixed)은 hold_confirm_v1 그대로"""
    if not isinstance(name, tuple):
        return _ORIG_HOLD_FOR(name)
    T = hc.G['T']
    return {'w': 0.0, 'mode': 'state', 'theta': T['theta_tab'] * name[2], 'gap_last': hc.X_CAP, 'xmass': 'alight', 'H_by_hour': h_rows(name[1], T)}


def _init_w(nt, start, k, tables):
    hc._init(nt, start, k, tables)
    hc.hold_for = _hold_of


def nm_of(d, tm=1.0):
    """{칸: 배율} → 정해진 꼴의 이름(배율 0인 칸은 뺌: 같은 정책은 같은 이름)"""
    return ('r', tuple(sorted((int(c), float(s)) for c, s in d.items() if s > 0)), float(tm))


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = arg('--start', 'goal'); ns_s = arg('--n-search', 400, int); s_s = arg('--seed-search', 8400, int)
    ns = arg('--n', 800, int); seed0 = arg('--seed0', 7000, int); k = arg('--k', 0.25, float); hmax = arg('--hmax', 5.0, float)
    workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1); maxm = arg('--max-moves', 0, int)
    scales = floats(arg('--scales', '0,0.5,2')); adds = floats(arg('--add-scales', '0.5,1')); tms = floats(arg('--theta-mult', '0.5,2'))
    z_add = arg('--z-add', 1.0, float)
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
    tables = {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'Htab': Htab, 'tab_hubs': tab_hubs,
              'theta_tab': th_tab, 'hmax': hmax}
    scan_tag = arg('--scan-tag', f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}' + hc.scen_suffix())
    sc_base = os.path.join(opt2cfg.LOGS, f'hold_hub_scan_{scan_tag}')
    Sc = pd.read_csv(sc_base + '_scan.csv', encoding='utf-8-sig')
    cells = [j * 2 + b for j, h in enumerate(tab_hubs) for b in (0, 1) if any(Htab[h][i] > 0 for i in BANDS[b])]
    B = sorted(int(c) for c in Sc.loc[Sc['dJ'] < 0, '칸'])
    add_c = sorted(int(c) for c in Sc.loc[(Sc['dJ'] >= 0) & (Sc['dJ'] < z_add * Sc['se']), '칸'] if int(c) in cells)
    assert B, '칸별 훑기에 ΔJ < 0인 칸이 없음'
    tag = arg('--tag', f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}' + hc.scen_suffix())
    L_dir = arg('--out-dir', opt2cfg.LOGS)
    os.makedirs(L_dir, exist_ok=True)
    base_d = {c: 1.0 for c in B}
    base = nm_of(base_d)
    allc = nm_of({c: 1.0 for c in cells})
    moves = []                                       # (이름, 종류, 칸, 값)
    for c in B:
        for s in scales:
            if s != 1.0:
                d = dict(base_d); d[c] = s
                moves.append((nm_of(d), 'scale', c, s))
    for c in add_c:
        for s in adds:
            if s > 0:
                d = dict(base_d); d[c] = s
                moves.append((nm_of(d), 'add', c, s))
    for tm in tms:
        if tm != 1.0:
            moves.append((nm_of(base_d, tm), 'theta', -1, tm))
    if maxm:
        moves = moves[:maxm]
    t0 = time.time()
    print(f'=== 거점 칸별 기다리기 다듬기(정밀 평가기 sim_v1), {nt}, 시작 안 {start}, 표 {tabn}, theta {th_tab}, λ 없음, 바탕 sel0 {len(B)}칸, '
          f'바꿈 {len(moves)}개(배율 {scales}, 더하기 {len(add_c)}칸 × {adds}, theta × {tms}), 탐색 밤 {s_s}~{s_s + ns_s - 1}, '
          f'확인 밤 {seed0}~{seed0 + ns - 1}, k {k}, 작업 프로세스 {workers}', flush=True)
    cache = {}
    S_seeds = list(range(s_s, s_s + ns_s)); C_seeds = list(range(seed0, seed0 + ns))

    def run(pool, names, seeds, what):
        todo = [(nm, sd) for nm in dict.fromkeys(names) for sd in seeds if (nm, sd) not in cache]
        t1 = time.time()
        for j, r in enumerate(pool.imap_unordered(hc._one, todo, chunksize=1)):
            cache[(r['name'], r['seed'])] = r
            if (j + 1) % 2000 == 0:
                print(f'    {what} {j + 1}/{len(todo)} ({time.time() - t0:.0f}초)', flush=True)
        if todo:
            print(f'  {time.strftime("%H:%M:%S")} {what}: {len(todo)}밤 {time.time() - t1:.0f}초 (한 밤 {(time.time() - t1) / len(todo) * workers:.2f}초, 작업 프로세스 하나 기준)', flush=True)

    def diff(nm, seeds, col='J_user', ref=None):
        ref = base if ref is None else ref
        return np.array([cache[(nm, s)][col] - cache[(ref, s)][col] for s in seeds])

    def cell_txt(c):
        j, b = divmod(int(c), 2); h = tab_hubs[j]
        return f'{h[0]} {h[1]} {BAND_NAME[b]}'

    with Pool(workers, initializer=_init_w, initargs=(nt, start, k, tables)) as pool:
        run(pool, [base], S_seeds, '바탕 sel0(탐색 밤)')
        run(pool, [m[0] for m in moves], S_seeds, f'바꿈 {len(moves)}개')
        rows = []
        for nm, kind, c, v in moves:
            d = diff(nm, S_seeds)
            rows.append({'종류': kind, '칸': c, '칸 이름': ('theta' if c < 0 else cell_txt(c)), '값': v,
                         'dJ': round(float(d.mean()), 2), 'se': round(float(d.std(ddof=1) / np.sqrt(len(d))), 2),
                         'd_xfer_wait': round(float(diff(nm, S_seeds, 'xfer_mean_wait').mean()), 5),
                         'd_first_wait': round(float(diff(nm, S_seeds, 'mean_wait').mean()), 5),
                         'd_xfer_stranded': round(float(diff(nm, S_seeds, 'xfer_stranded').mean()), 3),
                         'd_hold_bus_min': round(float(diff(nm, S_seeds, 'hold_bus_min').mean()), 3)})
        Mv = pd.DataFrame(rows)
        Mv['묶음'] = Mv['칸']
        best = Mv.sort_values('dJ').groupby('묶음', sort=False).head(1)

        def build(z):
            acc = best[best['dJ'] < -z * best['se']]
            d = dict(base_d); tm = 1.0
            for _, r in acc.iterrows():
                if r['종류'] == 'theta':
                    tm = float(r['값'])
                else:
                    d[int(r['칸'])] = float(r['값'])
            return nm_of(d, tm), acc
        R1, acc1 = build(1.0)
        R2, acc2 = build(2.0)
        Mv['받음_z1'] = Mv.index.isin(acc1.index); Mv['받음_z2'] = Mv.index.isin(acc2.index)
        show = {'none': 'none', 'fixed': 'fixed', allc: 'table_H', base: 'sel0'}
        for nm, lab in ((R2, 'R2'), (R1, 'R1')):
            show.setdefault(nm, lab)
        run(pool, [nm for nm in (R1, R2) if nm != base], S_seeds, 'R1, R2(탐색 밤)')
        names = list(dict.fromkeys(['none', 'fixed', allc, base, R1, R2]))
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
        for ref in ('none', 'fixed', 'sel0'):
            if a == ref or a == 'none' or (a == 'fixed' and ref != 'none'):
                continue
            dd = d.loc[a] - d.loc[ref]
            out.append({'안': a, '기준': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    chk = []                                          # 칸별 훑기 확인 값과 대조
    if os.path.isfile(sc_base + '_mean.csv'):
        P = pd.read_csv(sc_base + '_mean.csv', encoding='utf-8-sig').set_index('안')
        for a in ('none', 'fixed', 'table_H', 'sel0'):
            if a in P.index and a in M.index:
                chk.append(f'{a} {M.loc[a, "J_user"]:.3f} / 칸별 훑기 {P.loc[a, "J_user"]:.3f} → '
                           f'{"같음" if abs(M.loc[a, "J_user"] - P.loc[a, "J_user"]) < 1e-6 else "다름(밤 수나 시작 밤이 다르면 다를 수 있음)"}')
    pd.set_option('display.width', 250)
    print(Mv.sort_values('dJ').head(20).to_string(index=False)); print(M.round(3).to_string()); print(O.to_string(index=False))
    print('대조:', ' | '.join(chk) if chk else '칸별 훑기 _mean.csv 없음', flush=True)
    base_nm = f'hold_cell_refine_{tag}'
    Mv.drop(columns=['묶음']).sort_values('dJ').to_csv(os.path.join(L_dir, base_nm + '_moves.csv'), index=False, encoding='utf-8-sig')
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    insum = lambda nm: (f'{diff(nm, S_seeds).mean():+.1f} ± {diff(nm, S_seeds).std(ddof=1) / np.sqrt(ns_s):.1f}' if (nm, S_seeds[0]) in cache else '-')
    for nm, lab, acc in ((R1, 'z1', acc1), (R2, 'z2', acc2)):
        HB = h_rows(nm[1], tables)
        pol = {'hubs': [[rt, ib] for rt, ib in HB], 'hours': HOURS, 'theta': th_tab * nm[2], 'hmax': hmax,
               'H_by_hour': [HB[h] for h in HB], 'lam_by_hour': None,
               'method': f'hold_cell_refine (칸별 훑기 sel0을 바탕으로 칸마다 배율, 더하기, theta를 정밀 평가기로 재어 ΔJ < −{lab[1]} se인 바꿈만 모음, 표 {tabn}, λ 없음)',
               'settings': {'start': start, 'table': tabn, 'scan_tag': scan_tag, 'n_search': ns_s, 'seed_search': s_s, 'n_confirm': ns, 'seed0': seed0,
                            'k': k, 'hmax': hmax, 'base_cells': B, 'cells_scales': [list(x) for x in nm[1]], 'theta_mult': nm[2],
                            'accepted': acc[['종류', '칸', '칸 이름', '값', 'dJ', 'se']].to_dict('records')},
               'confirm': O.to_dict('records'), 'note': '탐색 결과: 확인 밤 값으로 판단'}
        json.dump(pol, open(os.path.join(L_dir, f'holds_cell_refine_{tag}_{lab}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    acc_txt = lambda acc: (', '.join(f"{r['칸 이름']} {'theta ×' if r['종류'] == 'theta' else ('+' if r['종류'] == 'add' else '×')}{r['값']:g}"
                                     for _, r in acc.iterrows()) or '없음')
    md = [f'# 거점 칸별 기다리기 다듬기(정밀 평가기 sim_v1): {nt}, 시작 안 {start}{hc.scen_note()}', '',
          f'- 표 {tabn}, theta {th_tab}, λ 없음, 바탕 sel0 {len(B)}칸(칸별 훑기 {scan_tag}), 바꿈 {len(moves)}개(배율 {scales}, 더하기 {len(add_c)}칸 × {adds}, '
          f'theta × {tms}), 탐색 밤 {s_s}~{s_s + ns_s - 1}({ns_s}벌, 칸별 훑기와 다른 밤), 확인 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), k {k}, '
          f'{time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          f'- 받은 바꿈 R1(z 1) {len(acc1)}개: {acc_txt(acc1)}',
          f'- 받은 바꿈 R2(z 2) {len(acc2)}개: {acc_txt(acc2)}',
          f'- 탐색 밤 ΔJ(바탕 sel0 대비): R1 {insum(R1) if R1 != base else "바탕과 같음"}, R2 {insum(R2) if R2 != base else "바탕과 같음"}, 받은 바꿈 하나씩의 합 '
          f'R1 {acc1["dJ"].sum():+.1f}, R2 {acc2["dJ"].sum():+.1f}',
          f'- 대조(확인 밤 J_user, 칸별 훑기와 같은 밤, 같은 정책이면 같아야 함): {" | ".join(chk) if chk else "칸별 훑기 _mean.csv 없음"}',
          '- 바꿈은 탐색 밤에서 골랐으므로 낙관적: 확인 밤 값으로 판단.', '',
          '## 확인 밤 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for a in order:
        md.append(f'| {a} | ' + ' | '.join(f'{M.loc[a, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 |',
           '|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} |")
    md += ['', '## 바꿈 하나씩(탐색 밤, 바꾼 안 − 바탕 sel0, 좋은 순)', '',
           '| 종류 | 칸 | 값 | ΔJ ± se | Δ갈아탈 때 대기 | Δ처음 대기 | Δ환승 승차 실패 | Δ기다린 버스 분 | R1 | R2 |', '|---|---|---|---|---|---|---|---|---|---|']
    kind_txt = {'scale': '배율', 'add': '더하기', 'theta': 'theta 배율'}
    for _, r in Mv.sort_values('dJ').iterrows():
        md.append(f"| {kind_txt[r['종류']]} | {r['칸 이름']} | {r['값']:g} | {r['dJ']:+.1f} ± {r['se']:.1f} | {r['d_xfer_wait']:+.4f} | {r['d_first_wait']:+.4f} | "
                  f"{r['d_xfer_stranded']:+.3f} | {r['d_hold_bus_min']:+.2f} | {'○' if r['받음_z1'] else ''} | {'○' if r['받음_z2'] else ''} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
