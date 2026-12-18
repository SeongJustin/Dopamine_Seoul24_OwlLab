"""앱 환승 알림 기반 기다리기: 막차계산기로 갈아탈 뜻을 알린 손님이 오는 때만 거점에서 기다리면 어떤가
배경: 기존 기다리기 규칙은 앞 차에서 내릴 갈아탈 손님을 기댓값(차 안 승객 × 갈아탈 확률, xmass='alight')으로 어림함.
      그래서 아무도 안 갈아타는데 기다리거나(불필요한 대기), 갈아탈 사람이 있는데 안 기다림. 앱으로 알리면 실제 수를 앎.
방법: sim_v1 xmass='app': 알린 손님(비율 q)은 실제로 갈아탈 사람 수, 안 알린 손님은 기댓값. theta = 그만큼 사람이 있어야 기다림.
      정해 둔 안 묶음을 확인 밤(--seed0부터 --n벌, hold_confirm_v1 및 칸별 훑기와 같은 7000~)에서 공통 난수 짝으로 비교(탐색 없음: 모든 안을 그대로 보고).
      없음, 고정, 표 그대로 및 sel0은 칸별 훑기 확인 값과 같아야 함(자동 대조: sim_v1의 xmass='app' 갈래가 다른 안의 결과를 바꾸지 않는지 확인).
안: 표 그대로(기댓값), sel0(기댓값) 및 거점 모두 3분(기댓값) / 앱 q 100, 50, 20%로 sel0 및 표 그대로, 앱 100, 50%로 표 H × 2 및 거점 모두 3분,
    앱 100%로 거점 모두 5분 및 표 그대로 theta 2명.
사용: python scripts/opt2/hold_app_scan.py <wd|he> [--table 정책 json] [--scan-tag 칸별 훑기 이름] [--start goal] [--n 800] [--seed0 7000] [--hmax 5] [--k 0.25]
      [--workers 0] [--max-names 0] [--out-dir 폴더] [--tag 이름]
출력: <OPT2_LOGS>/hold_app_scan_<이름>.md, _mean.csv 및 _diff.csv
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
BANDS = {0: range(0, 3), 1: range(3, 7)}          # a = 23, 0, 1시, b = 2~5시
KEY_TXT = {'all': '표 그대로', 'sel0': 'sel0', 'uni3': '거점 모두 3분', 'uni5': '거점 모두 5분'}


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def rows_of(key, Hm, T):
    """'all'(표의 칸 모두) 및 'sel0'(칸별 훑기에서 개선된 칸) → 표 H × Hm, 'uniX' → 거점 모두 X분 × Hm (상한 hmax)"""
    if key.startswith('uni'):
        v = min(T['hmax'], float(key[3:]) * Hm)
        return {h: [v] * 7 for h in T['tab_hubs']}
    out = {}
    for c in (T['sel0'] if key == 'sel0' else T['cells']):
        j, b = divmod(int(c), 2)
        h = T['tab_hubs'][j]
        row = out.setdefault(h, [0.0] * 7)
        for i in BANDS[b]:
            row[i] = min(T['hmax'], T['Htab'][h][i] * Hm)
    return out


def _hold_of(name):
    """('L', 칸 묶음, H 배율, theta) = 기댓값 규칙 및 ('A', 칸 묶음, H 배율, 앱 비율 q, theta 사람) = 앱 알림 규칙. 글자 이름은 hold_confirm_v1 그대로"""
    if not isinstance(name, tuple):
        return _ORIG_HOLD_FOR(name)
    T = hc.G['T']
    if name[0] == 'L':
        _, key, Hm, th = name
        return {'w': 0.0, 'mode': 'state', 'theta': th, 'gap_last': hc.X_CAP, 'xmass': 'alight', 'H_by_hour': rows_of(key, Hm, T)}
    _, key, Hm, q, th = name
    return {'w': 0.0, 'mode': 'state', 'theta': th, 'gap_last': hc.X_CAP, 'xmass': 'app', 'app_q': q, 'H_by_hour': rows_of(key, Hm, T)}


def _init_w(nt, start, k, tables):
    hc._init(nt, start, k, tables)
    hc.hold_for = _hold_of


def label(nm, th_tab):
    if not isinstance(nm, tuple):
        return nm
    if nm[0] == 'L':
        _, key, Hm, th = nm
        base = {'all': 'table_H', 'sel0': 'sel0'}.get(key, KEY_TXT.get(key, key) + '(기댓값)')
        return base + (f' ×{Hm:g}' if Hm != 1 else '') + (f' θ{th:g}' if th != th_tab else '')
    _, key, Hm, q, th = nm
    return f'앱{q * 100:.0f}% {KEY_TXT.get(key, key)}' + (f' ×{Hm:g}' if Hm != 1 else '') + (f' θ{th:g}명' if th != 1 else '')


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = arg('--start', 'goal'); ns = arg('--n', 800, int); seed0 = arg('--seed0', 7000, int); k = arg('--k', 0.25, float)
    hmax = arg('--hmax', 5.0, float); maxn = arg('--max-names', 0, int)
    workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1)
    tab = arg('--table', f'holds_rl2_goal_{nt}_cem_warm_st_base+nov+dlnn_s1_h5')
    kp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    key = json.load(open(kp, encoding='utf-8'))
    F = {(str(rt), int(ib)): [min(float(h), 5.0)] * 7 for rt, ib, h in key['hubs']}
    tp = tab if os.path.isfile(tab) else os.path.join(o.D, tab if tab.endswith('.json') else tab + '.json')
    tj = json.load(open(tp, encoding='utf-8'))
    tab_hubs = [(str(rt), int(ib)) for rt, ib in tj['hubs']]
    Htab = {h: [float(v) for v in tj['H_by_hour'][j]] for j, h in enumerate(tab_hubs)}
    th_tab = float(tj.get('theta', 0.3)); tabn = os.path.splitext(os.path.basename(tp))[0]
    cells = [j * 2 + b for j, h in enumerate(tab_hubs) for b in (0, 1) if any(Htab[h][i] > 0 for i in BANDS[b])]
    scan_tag = arg('--scan-tag', f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}')
    sc_base = os.path.join(opt2cfg.LOGS, f'hold_hub_scan_{scan_tag}')
    Sc = pd.read_csv(sc_base + '_scan.csv', encoding='utf-8-sig')
    sel0 = sorted(int(c) for c in Sc.loc[Sc['dJ'] < 0, '칸'])
    tables = {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'Htab': Htab, 'tab_hubs': tab_hubs,
              'theta_tab': th_tab, 'hmax': hmax, 'cells': cells, 'sel0': sel0}
    grid = [('L', 'all', 1.0, th_tab), ('L', 'sel0', 1.0, th_tab), ('L', 'uni3', 1.0, th_tab)]
    grid += [('A', 'sel0', 1.0, q, 1.0) for q in (1.0, 0.5, 0.2)]
    grid += [('A', 'all', 1.0, q, 1.0) for q in (1.0, 0.5, 0.2)]
    grid += [('A', 'all', 2.0, q, 1.0) for q in (1.0, 0.5)]
    grid += [('A', 'uni3', 1.0, q, 1.0) for q in (1.0, 0.5)]
    grid += [('A', 'uni5', 1.0, 1.0, 1.0), ('A', 'all', 1.0, 1.0, 2.0)]
    names = ['none', 'fixed'] + grid
    if maxn:
        names = names[:maxn]
    show = {nm: label(nm, th_tab) for nm in names}
    tag = arg('--tag', f'{start}_{nt}_{tabn.replace("holds_rl2_", "")}')
    L_dir = arg('--out-dir', opt2cfg.LOGS)
    os.makedirs(L_dir, exist_ok=True)
    t0 = time.time()
    print(f'=== 앱 환승 알림 기반 기다리기(정밀 평가기 sim_v1), {nt}, 시작 안 {start}, 표 {tabn}, sel0 {len(sel0)}칸(칸별 훑기 {scan_tag}), '
          f'안 {len(names)}개, 확인 밤 {seed0}~{seed0 + ns - 1}, k {k}, 작업 프로세스 {workers}', flush=True)
    C_seeds = list(range(seed0, seed0 + ns))
    cache = {}
    todo = [(nm, sd) for nm in names for sd in C_seeds]
    with Pool(workers, initializer=_init_w, initargs=(nt, start, k, tables)) as pool:
        for j, r in enumerate(pool.imap_unordered(hc._one, todo, chunksize=1)):
            cache[(r['name'], r['seed'])] = r
            if (j + 1) % 2000 == 0:
                print(f'    {j + 1}/{len(todo)} ({time.time() - t0:.0f}초)', flush=True)
    print(f'  {time.strftime("%H:%M:%S")} 확인: {len(todo)}밤 {time.time() - t0:.0f}초 (한 밤 {(time.time() - t0) / len(todo) * workers:.2f}초, 작업 프로세스 하나 기준)', flush=True)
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
        for ref in ('none', 'sel0'):
            if a == ref or a == 'none' or ref not in M.index or (a == 'fixed' and ref != 'none'):
                continue
            dd = d.loc[a] - d.loc[ref]
            out.append({'안': a, '기준': ref, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    chk = []
    if os.path.isfile(sc_base + '_mean.csv'):
        P = pd.read_csv(sc_base + '_mean.csv', encoding='utf-8-sig').set_index('안')
        for a in ('none', 'fixed', 'table_H', 'sel0'):
            if a in P.index and a in M.index:
                chk.append(f'{a} {M.loc[a, "J_user"]:.3f} / 칸별 훑기 {P.loc[a, "J_user"]:.3f} → '
                           f'{"같음" if abs(M.loc[a, "J_user"] - P.loc[a, "J_user"]) < 1e-6 else "다름(밤 수나 시작 밤이 다르면 다를 수 있음)"}')
    pd.set_option('display.width', 250)
    print(M.round(3).to_string()); print(O.to_string(index=False)); print('대조:', ' | '.join(chk) if chk else '칸별 훑기 _mean.csv 없음', flush=True)
    base_nm = f'hold_app_scan_{tag}'
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    md = [f'# 앱 환승 알림 기반 기다리기(정밀 평가기 sim_v1): {nt}, 시작 안 {start}', '',
          f'- 표 {tabn}, theta(기댓값 규칙) {th_tab}, sel0 {len(sel0)}칸(칸별 훑기 {scan_tag}), 상한 {hmax:g}분, 확인 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), '
          f'k {k}, {time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          '- 앱 q% = 갈아탈 손님 가운데 앱으로 알리는 비율(알린 손님은 실제 수, 나머지는 기댓값). 앱 규칙의 theta는 사람 수(기본 1명 이상).',
          f'- 대조(확인 밤 J_user, 칸별 훑기와 같은 밤, 같은 정책이면 같아야 함): {" | ".join(chk) if chk else "칸별 훑기 _mean.csv 없음"}',
          '- 탐색 없이 정해 둔 안을 모두 보고(가장 좋은 안을 고르면 조금 낙관적). 탐색용 결과.', '',
          '## 확인 밤 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for a in order:
        md.append(f'| {a} | ' + ' | '.join(f'{M.loc[a, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 | Δ기다림 횟수 |',
           '|---|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} | {r.get('d_n_hold', np.nan):.2f} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
