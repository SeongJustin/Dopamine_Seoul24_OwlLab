# -*- coding: utf-8 -*-
"""거점 기다리기 정책 겨루기: 모은 정책들을 따로 둔 공통 난수 및 여러 수요에서 한꺼번에 견줌

후보: 기다리기 없음, 고정 H(공동 탐색, 상한으로 자름), hold_rl 결과(holds_rl_<안>_<밤>*_h<상한>.json, H만),
      hold_rl2 결과(holds_rl2_<안>_<밤>_*.json, 상한이 같은 것, 상황 반응형이면 λ까지) 및 묶음(씨앗 평균):
      스스로 확인에서 '없음'보다 2 표준오차 넘게 나았던 정책들의 H 평균(H만인 것과 상황 반응형을 따로, λ는 기하 평균)
평가: 수요(--demands)마다 난수 --base부터 --n벌(16벌씩)을 모든 후보에 같게 → 없음 및 고정 H와의 차이(공통 난수 짝, 표준오차),
      수요 평균 및 가장 나쁜 수요, 기다린 분 및 갈아타기 대기. 수요 평균 차이로 순위
사용: python scripts/opt2/hold_tour.py <wd|he> [시작 안=goal] [--hmax 5] [--n 1600] [--base 9500000]
      [--demands base,nov,dlnn,dlgb,dlcm,dlact] [--max-c 24] [--tag 이름]
출력: <OPT2_LOGS>/hold_tour_<안>_<밤>_<이름>.md 및 .json
"""
import os, sys, re, json, glob, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import numpy as np, torch
import opt_v6 as o
import hold_rl2 as h2

pop, DEV = h2.pop, h2.DEV


def useful_rl(j):
    c = (j.get('confirm') or {}).get('dJ_mean_se') or {}
    v = next((v for k, v in c.items() if k.startswith('학습한 정책') and k.endswith('없음')), None)
    return v is not None and v[0] < -2 * max(v[1], 1e-9)


def useful_rl2(j):
    c = j.get('confirm') or {}
    v = next((r['learned-none'] for k, r in c.items() if k.startswith('base@')), None)
    return v is not None and v[0] < -2 * max(v[1], 1e-9)


def main():
    hmax = pop('--hmax', 5.0, float); n = pop('--n', 1600, int); base = pop('--base', 9_500_000, int)
    demands = [d for d in pop('--demands', 'base,nov,dlnn,dlgb,dlcm,dlact').split(',') if d]
    maxc = pop('--max-c', 24, int); tag = pop('--tag', '')
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1]) if len(sys.argv) > 1 else '평일'
    start = sys.argv[2] if len(sys.argv) > 2 else 'goal'
    tag = tag or f'h{hmax:g}_n{n}'
    assert re.fullmatch(r'[0-9A-Za-z_+.\-]{1,60}', tag) and all(d in h2.DEM for d in demands)
    L = opt2cfg.LOGS
    w = h2.hr.log_to(os.path.join(L, f'hold_tour_{start}_{nt}_{tag}.txt'))
    T0 = time.time()
    env0 = h2.build(nt, start, demands[0])
    vn0 = env0[0]; hubs = h2.hub_list(vn0); nh = len(hubs)
    cands = [('없음', np.zeros((nh, 7)), None, ''), ('고정H', h2.fixed_table(vn0, start, nt, hmax), None, 'holds_jointg')]
    useH, useS = [], []
    pats = [os.path.join(o.D, f'holds_rl_{start}_{nt}*_h{hmax:g}.json'), os.path.join(o.D, f'holds_rl2_{start}_{nt}_*.json')]
    for pat in pats:
        for p in sorted(glob.glob(pat)):
            b = os.path.basename(p)
            if '_재확인' in b or 'zz_test' in b:
                continue
            try:
                j = json.load(open(p, encoding='utf-8'))
            except Exception as ex:
                w(f'[건너뜀] {b}: {type(ex).__name__}'); continue
            if j.get('hubs') != hubs or abs(float(j.get('hmax') or 10.0) - hmax) > 1e-9:
                w(f'[건너뜀] {b}: 거점 또는 상한이 다름'); continue
            H = np.clip(np.asarray(j['H_by_hour'], float), 0.0, hmax)
            lam = np.asarray(j['lam_by_hour'], float) if j.get('lam_by_hour') is not None else None
            name = b[len('holds_'):-5].replace(f'_{start}_{nt}', '')
            cands.append((name, H, lam, b))
            if b.startswith('holds_rl2_'):
                if useful_rl2(j):
                    (useS if lam is not None else useH).append((H, lam))
            elif useful_rl(j):
                useH.append((H, None))
    if len(useH) >= 2:
        cands.append((f'묶음_H평균({len(useH)})', np.mean([h for h, _ in useH], 0), None, 'ensemble'))
        cands.append((f'묶음_H중앙({len(useH)})', np.median([h for h, _ in useH], 0), None, 'ensemble'))
    if len(useS) >= 2:
        cands.append((f'묶음_상황평균({len(useS)})', np.mean([h for h, _ in useS], 0),
                      np.exp(np.mean([np.log(np.maximum(l, 1e-6)) for _, l in useS], 0)), 'ensemble'))
        cands.append((f'묶음_상황중앙({len(useS)})', np.median([h for h, _ in useS], 0),
                      np.median([l for _, l in useS], 0), 'ensemble'))           # 씨앗을 더 섞음(중앙값)
    nc = len(cands)
    w(f'=== 거점 기다리기 정책 겨루기, {nt}, 시작 안 {start}, 상한 {hmax:g}분, 후보 {nc}개, 수요 {"+".join(demands)}, '
      f'난수 {base}부터 {n}벌, {DEV} ===')
    for k, (nm, H, lam, src) in enumerate(cands):
        w(f'  후보 {k}: {nm}, 평균 H {H.mean():.2f}분' + (f', λ 중앙 {np.median(lam):.2f}' if lam is not None else ''))
    Hall = torch.as_tensor(np.stack([c[1] for c in cands]), device=DEV, dtype=torch.float32)
    anyS = any(c[2] is not None for c in cands)
    Lall = torch.as_tensor(np.stack([c[2] if c[2] is not None else np.zeros((nh, 7)) for c in cands]), device=DEV, dtype=torch.float32) if anyS else None
    res = {nm: {} for nm, *_ in cands}
    for d in demands:
        env = env0 if d == demands[0] else h2.build(nt, start, d)
        assert h2.hub_list(env[0]) == hubs
        Js, hm, xw = [], [], []
        for a in range(0, nc, maxc):
            sl = slice(a, min(nc, a + maxc))
            J_, hm_, xw_ = h2.confirm(env, Hall[sl], Lall[sl] if anyS else None, base, n)
            Js.append(J_); hm.append(hm_); xw.append(xw_)
        Js = np.concatenate(Js, 0); hm = np.concatenate(hm); xw = np.concatenate(xw)
        for k, (nm, *_) in enumerate(cands):
            res[nm][d] = {'vs_none': h2.pair(Js, k, 0), 'vs_fixed': h2.pair(Js, k, 1), 'hold_min': round(float(hm[k]), 2),
                          'x_wait': round(float(xw[k]), 3), 'J': round(float(Js[k].mean()), 1)}
        w(f'  수요 {d} 끝 ({(time.time() - T0) / 60:.1f}분)')
    rows = []
    for nm, H, lam, src in cands:
        v = [res[nm][d]['vs_none'][0] for d in demands]
        rows.append((float(np.mean(v)), float(np.max(v)), nm, src))
    rows.sort()
    md = [f'# 거점 기다리기 정책 겨루기: {nt}, 시작 안 {start}, 상한 {hmax:g}분', '',
          f'- 만든 때: {time.strftime("%Y-%m-%d %H:%M")}, 난수 {base}부터 {n}벌(모든 후보 공통 난수), 수요 {", ".join(demands)}',
          '- J 차이는 음수가 좋아짐(없음 및 고정 H와 공통 난수 대응, ± 표준오차). 탐색용 결과.', '',
          '| 순위 | 후보 | 수요 평균 Δ(없음) | 가장 나쁜 수요 Δ | ' + ' | '.join(f'{d} Δ(없음)' for d in demands) + ' | base Δ(고정H) | 기다린 분 | 갈아타기 대기(분) |',
          '|' + '---|' * (7 + len(demands))]
    for r_, (mean_v, worst, nm, src) in enumerate(rows, 1):
        b = res[nm][demands[0]]
        md.append(f'| {r_} | {nm} | {mean_v:+.1f} | {worst:+.1f} | ' + ' | '.join(f'{res[nm][d]["vs_none"][0]:+.1f} ± {res[nm][d]["vs_none"][1]:.1f}' for d in demands)
                  + f' | {b["vs_fixed"][0]:+.1f} ± {b["vs_fixed"][1]:.1f} | {b["hold_min"]:.1f} | {b["x_wait"]:.2f} |')
    md += ['', f'후보 파일: ' + ', '.join(f'{nm} = `{src}`' for nm, H, lam, src in cands if src.startswith('holds_')), '']
    open(os.path.join(L, f'hold_tour_{start}_{nt}_{tag}.md'), 'w', encoding='utf-8').write('\n'.join(md))
    json.dump({'nt': nt, 'start': start, 'hmax': hmax, 'base': base, 'n': n, 'demands': demands,
               'rank': [[nm, round(m, 2), round(wv, 2)] for m, wv, nm, src in rows], 'detail': res,
               'sources': {nm: src for nm, H, lam, src in cands}},
              open(os.path.join(L, f'hold_tour_{start}_{nt}_{tag}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for r_, (mean_v, worst, nm, src) in enumerate(rows[:8], 1):
        w(f'  {r_}위 {nm}: 수요 평균 {mean_v:+.1f}, 가장 나쁜 수요 {worst:+.1f}')
    w(f'저장: hold_tour_{start}_{nt}_{tag}.md, 모두 {(time.time() - T0) / 60:.1f}분')


if __name__ == '__main__':
    main()
