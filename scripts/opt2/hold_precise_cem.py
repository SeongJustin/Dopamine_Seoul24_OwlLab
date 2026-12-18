"""거점 기다리기 정책을 정밀 평가기(sim_v1)로 직접 찾기: CEM
빠른 평가기(vec_torch, GPU)로 학습한 정책이 정밀 평가기에서는 나빠질 수 있어, 탐색 자체를 정밀 평가기로 한다.
정책 꼴(변수 4개: a, b, theta, lam), sim_v1 mode='state'(hold_confirm_v1과 같은 규칙):
  꼴 c(기본) 거점(holds_jointg_<시작 안>_<밤>.json의 30곳) 모두에 같은 최대 대기: Ha = 23, 0, 1시, Hb = 2~5시 (0 ~ --hmax 분)
  꼴 t(--table <정책 json>) 그 정책의 거점 × 시간대 H 표에 배율: 23~1시 × a, 2~5시 × b (0 ~ --mmax, 상한 --hmax)
      (CEM 정책의 짧은 H 표만 써도 정밀 평가기에서 개선이 커서, 표의 모양은 두고 크기와 조건만 찾음)
  theta    갈아탈 손님 기댓값 하한(그 차의 그 정류소행 승객 × 갈아탈 확률 = xmass alight)
  lam      차 안 승객 부담 무게: 기댓값 × 아끼는 대기 ≥ lam × 차 안 승객(실제 부하) × 늦음일 때만 기다림
탐색: 공통 난수 밤(--seed-search부터 --n-search벌)에서 '안 − 없음' J_user 평균 차이를 줄이는 CEM(후보 --C개, 상위 --elite 비율, --iters회,
      평균 및 폭을 --alpha로 섞음). 같은 밤을 계속 쓰므로(표본 평균 근사) 고른 안은 새 밤에서 다시 잰다.
확인: 없음, 고정 H(hold_confirm_v1의 fixed와 같음), (꼴 t면 표 그대로 및 λ 없음 = hold_confirm_v1의 learned_H), 가장 좋았던 후보 및 마지막 평균을
      새 밤(--seed0부터 --n벌, hold_confirm_v1과 같은 7000~)에서 공통 난수 대응으로 비교. J_user 및 지표 계산은 hold_confirm_v1._one 그대로(정책만 바꿔 끼움).
사용: python scripts/opt2/hold_precise_cem.py <wd|he> [--start goal] [--table 정책 json] [--iters 12] [--C 16] [--elite 0.25] [--alpha 0.7] [--n-search 100]
      [--seed-search 8000] [--n 800] [--seed0 7000] [--hmax 5] [--mmax 3] [--k 0.25] [--workers 0] [--seed 1] [--tag 이름]
출력: <OPT2_LOGS>/hold_precise_cem_<이름>.md, _iters.csv, _mean.csv, _diff.csv 및 holds_precise_cem_<이름>.json(hold_confirm_v1로 다시 잴 수 있는 꼴)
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
NA = 3                                   # 앞 변수(Ha, a)가 맡는 시간대 수(머리 설명)


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def h_rows(name, T):
    """후보 이름 → {거점: [7]} 최대 대기 표"""
    fam, a, b = name[0], float(name[1]), float(name[2])
    if fam == 'c':
        row = [a] * NA + [b] * (7 - NA)
        return {h: row for h in T['hubs']}
    hm = T['hmax']
    return {h: [min(hm, a * v) for v in r[:NA]] + [min(hm, b * v) for v in r[NA:]] for h, r in T['Htab'].items()}


def _hold_of(name):
    """후보 이름(튜플 (꼴, a, b, theta, lam)) → sim_v1 hold. 글자 이름(none 및 fixed)은 hold_confirm_v1 그대로. lam None = λ 조건 없음"""
    if not isinstance(name, tuple):
        return _ORIG_HOLD_FOR(name)
    T = hc.G['T']
    H = h_rows(name, T)
    out = {'w': 0.0, 'mode': 'state', 'theta': float(name[3]), 'gap_last': hc.X_CAP, 'xmass': 'alight', 'H_by_hour': H}
    if name[4] is not None:
        out['lam_by_hour'] = {h: [float(name[4])] * 7 for h in H}
    return out


def _init_w(nt, start, k, tables):
    hc._init(nt, start, k, tables)
    hc.hold_for = _hold_of                # hc._one이 부르는 정책 함수를 바꿔 끼움(작업 프로세스 안에서만)


def sig3(x):
    return float(f'{x:.3g}')


def decode(x, fam, hmax, mmax):
    """탐색 공간(a, b, log10 theta, log10 lam) → 후보 이름"""
    if fam == 'c':
        a = round(float(np.clip(x[0], 0.0, hmax)), 1); b = round(float(np.clip(x[1], 0.0, hmax)), 1)
    else:
        a = round(float(np.clip(x[0], 0.0, mmax)), 2); b = round(float(np.clip(x[1], 0.0, mmax)), 2)
    return (fam, a, b, sig3(10 ** x[2]), sig3(10 ** x[3]))


def label(nm):
    if not isinstance(nm, tuple):
        return nm
    fam, a, b, th, lam = nm
    ab = f'Ha {a:g}, Hb {b:g}' if fam == 'c' else f'표 H × {a:g}(23~1시), × {b:g}(2~5시)'
    return f'{ab}, theta {th:g}, lam ' + ('없음' if lam is None else f'{lam:g}')


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = arg('--start', 'goal'); iters = arg('--iters', 12, int); C = arg('--C', 16, int); elite = arg('--elite', 0.25, float)
    alpha = arg('--alpha', 0.7, float); ns_s = arg('--n-search', 100, int); s_s = arg('--seed-search', 8000, int)
    ns = arg('--n', 800, int); seed0 = arg('--seed0', 7000, int); hmax = arg('--hmax', 5.0, float); mmax = arg('--mmax', 3.0, float)
    k = arg('--k', 0.25, float); workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1); seed = arg('--seed', 1, int)
    tab = arg('--table', '')
    assert C >= 4 and iters >= 1 and 0 < elite < 1 and 0 < alpha <= 1 and 0 < hmax <= 10 and 0 < mmax <= 10
    assert not (set(range(s_s, s_s + ns_s)) & set(range(seed0, seed0 + ns))), '탐색 밤과 확인 밤이 겹침'
    kp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    key = json.load(open(kp, encoding='utf-8'))
    hubs = [(str(rt), int(ib)) for rt, ib, _ in key['hubs']]
    F = {(str(rt), int(ib)): [min(float(h), hmax)] * 7 for rt, ib, h in key['hubs']}
    Htab, ref, tabn = None, None, ''
    if tab:
        tp = tab if os.path.isfile(tab) else os.path.join(o.D, tab if tab.endswith('.json') else tab + '.json')
        tj = json.load(open(tp, encoding='utf-8'))
        Htab = {(str(rt), int(ib)): [float(v) for v in tj['H_by_hour'][j]] for j, (rt, ib) in enumerate(tj['hubs'])}
        th_tab = float(tj.get('theta', 0.3))
        ref = ('t', 1.0, 1.0, th_tab, None)          # 표 그대로 및 λ 없음 = hold_confirm_v1의 learned_H
        tabn = os.path.splitext(os.path.basename(tp))[0]
    fam = 't' if tab else 'c'
    tables = {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'hubs': hubs, 'Htab': Htab, 'hmax': hmax}
    tag = arg('--tag', f'{start}_{nt}_s{seed}' if not tab else f'{start}_{nt}_t_{tabn.replace("holds_rl2_", "")}_s{seed}')
    L_dir = opt2cfg.LOGS
    os.makedirs(L_dir, exist_ok=True)
    t0 = time.time()
    what = '거점 같은 최대 대기(Ha, Hb)' if fam == 'c' else f'정책 표 {tabn}의 H × 배율(a, b, 0~{mmax:g})'
    print(f'=== 정밀 평가기(sim_v1)로 기다리기 정책 직접 찾기(CEM), {nt}, 시작 안 {start}, {what}, 상한 {hmax:g}분, '
          f'후보 {C} × {iters}회, 탐색 밤 {s_s}~{s_s + ns_s - 1}, 확인 밤 {seed0}~{seed0 + ns - 1}, k {k}, 작업 프로세스 {workers}', flush=True)
    cache = {}
    S_seeds = list(range(s_s, s_s + ns_s))

    def run(pool, names, seeds, what):
        todo = [(nm, sd) for nm in names for sd in seeds if (nm, sd) not in cache]
        t1 = time.time()
        for r in pool.imap_unordered(hc._one, todo, chunksize=1):
            cache[(r['name'], r['seed'])] = r
        if todo:
            print(f'  {what}: {len(todo)}밤 {time.time() - t1:.0f}초 (한 밤 {(time.time() - t1) / len(todo) * workers:.2f}초, 작업 프로세스 하나 기준)', flush=True)

    def diff(nm, seeds, ref_='none', col='J_user'):
        return np.array([cache[(nm, s)][col] - cache[(ref_, s)][col] for s in seeds])

    rng = np.random.default_rng(seed)
    if fam == 'c':
        lo = np.array([0.0, 0.0, -1.5, -2.5]); hi = np.array([hmax, hmax, 1.0, 1.0])
        mu = np.array([min(2.5, hmax), min(2.5, hmax), np.log10(0.5), 0.0]); sd = np.array([2.0, 2.0, 0.5, 0.7])
        sdmin = np.array([0.25, 0.25, 0.05, 0.08])
    else:
        lo = np.array([0.0, 0.0, -1.5, -2.5]); hi = np.array([mmax, mmax, 1.0, 1.0])
        mu = np.array([1.0, 1.0, np.log10(th_tab), -1.0]); sd = np.array([0.6, 0.6, 0.4, 0.8])
        sdmin = np.array([0.05, 0.05, 0.05, 0.08])
    dec = lambda x: decode(x, fam, hmax, mmax)
    ne = max(2, int(round(C * elite)))
    rows, best = [], (np.inf, None)
    with Pool(workers, initializer=_init_w, initargs=(nt, start, k, tables)) as pool:
        run(pool, ['none'], S_seeds, '없음(탐색 밤)')
        for it in range(iters):
            X = np.clip(mu + sd * rng.standard_normal((C, 4)), lo, hi)
            X[0] = np.clip(mu, lo, hi)                        # 현재 평균도 후보로 잼
            names = [dec(x) for x in X]
            run(pool, list(dict.fromkeys(names)), S_seeds, f'{it + 1}/{iters}회')
            f = []
            for nm in names:
                d = diff(nm, S_seeds)
                f.append(d.mean())
                rows.append({'회': it + 1, '꼴': nm[0], 'a': nm[1], 'b': nm[2], 'theta': nm[3], 'lam': nm[4], 'dJ': round(float(d.mean()), 1),
                             'se': round(float(d.std(ddof=1) / np.sqrt(len(d))), 1),
                             'd_xfer_wait': round(float(diff(nm, S_seeds, col='xfer_mean_wait').mean()), 4),
                             'd_first_wait': round(float(diff(nm, S_seeds, col='mean_wait').mean()), 4),
                             'n_hold': round(float(np.mean([cache[(nm, s)]['n_hold'] for s in S_seeds])), 2)})
                if d.mean() < best[0]:
                    best = (float(d.mean()), nm)
            f = np.array(f)
            el = np.argsort(f)[:ne]
            mu = (1 - alpha) * mu + alpha * X[el].mean(0)
            sd = np.maximum((1 - alpha) * sd + alpha * X[el].std(0), sdmin)
            print(f'{time.strftime("%H:%M:%S")} {it + 1}/{iters}회: 이번 최고 ΔJ {f.min():+.1f}, 평균 ΔJ {f.mean():+.1f}, 지금까지 최고 {best[0]:+.1f} '
                  f'({label(best[1])}), 다음 평균 {label(dec(mu))} ({time.time() - t0:.0f}초)', flush=True)
        mean_nm = dec(np.clip(mu, lo, hi))
        names = list(dict.fromkeys(['none', 'fixed'] + ([ref] if ref else []) + [best[1], mean_nm]))
        C_seeds = list(range(seed0, seed0 + ns))
        run(pool, [mean_nm] + ([ref] if ref else []), S_seeds, '마지막 평균, 표 그대로(탐색 밤)')
        run(pool, names, C_seeds, '확인')
    It = pd.DataFrame(rows)
    show = {'none': 'none', 'fixed': 'fixed'}
    if ref:
        show[ref] = 'table_H'
    show[best[1]] = 'best'
    show[mean_nm] = 'best=mean' if best[1] == mean_nm else 'mean'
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
        for ref_ in ('none', 'fixed'):
            if a == ref_ or (ref_ == 'fixed' and a == 'none'):
                continue
            dd = d.loc[a] - d.loc[ref_]
            out.append({'안': a, '기준': ref_, **{f'd_{c}': round(float(dd[c].mean()), 3) for c in cols},
                        'se_J_user': round(float(dd['J_user'].std() / np.sqrt(ns)), 1),
                        'se_xfer_mean_wait': round(float(dd['xfer_mean_wait'].std() / np.sqrt(ns)), 4)})
    O = pd.DataFrame(out)
    pd.set_option('display.width', 250)
    print(M.round(3).to_string()); print(O.to_string(index=False))
    base_nm = f'hold_precise_cem_{tag}'
    It.to_csv(os.path.join(L_dir, base_nm + '_iters.csv'), index=False, encoding='utf-8-sig')
    M.to_csv(os.path.join(L_dir, base_nm + '_mean.csv'), encoding='utf-8-sig')
    O.to_csv(os.path.join(L_dir, base_nm + '_diff.csv'), index=False, encoding='utf-8-sig')
    s_best = diff(best[1], S_seeds); s_mean = diff(mean_nm, S_seeds)
    HB = h_rows(best[1], tables)
    phubs = list(HB)
    pol = {'hubs': [[rt, ib] for rt, ib in phubs], 'hours': HOURS, 'theta': best[1][3], 'hmax': hmax,
           'H_by_hour': [[round(v, 3) for v in HB[h]] for h in phubs], 'lam_by_hour': [[best[1][4]] * 7 for _ in phubs],
           'method': f'hold_precise_cem (정밀 평가기 sim_v1로 직접 CEM, {what}, theta, lam)',
           'settings': {'start': start, 'table': tabn or None, 'iters': iters, 'C': C, 'elite': elite, 'alpha': alpha, 'n_search': ns_s,
                        'seed_search': s_s, 'n_confirm': ns, 'seed0': seed0, 'k': k, 'seed': seed, 'hmax': hmax, 'mmax': mmax},
           'search': {'best': label(best[1]), 'best_dJ': round(float(s_best.mean()), 1), 'mean': label(mean_nm),
                      'mean_dJ': round(float(s_mean.mean()), 1)},
           'confirm': O.to_dict('records'), 'note': '탐색용 결과'}
    json.dump(pol, open(os.path.join(L_dir, f'holds_precise_cem_{tag}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    md = [f'# 정밀 평가기(sim_v1)로 기다리기 정책 직접 찾기(CEM): {nt}, 시작 안 {start}', '',
          f'- 정책 꼴: {what}, theta, lam, 상한 {hmax:g}분, 후보 {C} × {iters}회(상위 {ne}개), '
          f'탐색 밤 {s_s}~{s_s + ns_s - 1}({ns_s}벌), 확인 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), k {k}, '
          f'{time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          f'- 탐색 밤 ΔJ(− 없음): 가장 좋았던 후보 {label(best[1])} → {s_best.mean():+.1f}, 마지막 평균 {label(mean_nm)} → {s_mean.mean():+.1f}'
          + (f', 표 그대로 → {diff(ref, S_seeds).mean():+.1f}' if ref else ''),
          '- 탐색 밤에서 고른 값은 낙관적이므로 아래 확인 밤 값으로 판단. 확인 밤은 hold_confirm_v1(난수 7000~)과 같아 없음과 고정 H 값이 같아야 함.',
          '- 탐색용 결과.', '', '## 안', '']
    md += [f'- {show[nm]}: {label(nm)}' for nm in names]
    md += ['', '## 확인 밤 평균', '', '| 안 | ' + ' | '.join(cols) + ' |', '|---|' + '---|' * len(cols)]
    for a in order:
        md.append(f'| {a} | ' + ' | '.join(f'{M.loc[a, c]:.3f}' for c in cols) + ' |')
    md += ['', '## 공통 난수 대응 차이(음수 = 좋아짐)', '', '| 안 − 기준 | ΔJ_user ± se | Δ처음 대기 | Δ갈아탈 때 대기 ± se | Δ승차 실패 | Δ환승 승차 실패 | Δ기다린 버스 분 |',
           '|---|---|---|---|---|---|---|']
    for _, r in O.iterrows():
        md.append(f"| {r['안']} − {r['기준']} | {r['d_J_user']:.1f} ± {r['se_J_user']:.1f} | {r.get('d_mean_wait', np.nan):.3f} | "
                  f"{r.get('d_xfer_mean_wait', np.nan):.3f} ± {r['se_xfer_mean_wait']:.3f} | {r.get('d_stranded', np.nan):.2f} | "
                  f"{r.get('d_xfer_stranded', np.nan):.2f} | {r.get('d_hold_bus_min', np.nan):.1f} |")
    md += ['', '## 회차별 탐색(탐색 밤, − 없음)', '', '| 회 | 최고 ΔJ | 평균 ΔJ | 최고 후보 |', '|---|---|---|---|']
    for i, g in It.groupby('회'):
        b = g.loc[g['dJ'].idxmin()]
        md.append(f"| {i} | {b['dJ']:+.1f} ± {b['se']:.1f} | {g['dJ'].mean():+.1f} | "
                  f"{label((b['꼴'], b['a'], b['b'], b['theta'], b['lam']))} |")
    open(os.path.join(L_dir, base_nm + '.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', base_nm + '.md', '/ 끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
