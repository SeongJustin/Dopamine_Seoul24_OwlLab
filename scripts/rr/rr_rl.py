# -*- coding: utf-8 -*-
"""노선망 설계: 그래프 신경망 정책 + 강화학습

Holliday, El-Geneidy, Dudek(2025)의 'GNN 정책을 강화학습으로 학습해 노선망 설계 탐색에 씀'을 이 문제에 맞춤.
  환경: R2 망 평가기(rr_eval5.V: 01~03시 생활이동 OD의 한 주 가중 일반화 시간, 밤 종류 배율 포함). R2와 같은 셈.
  행동: 후보 풀(rr_r2_pool5.py 풀 합집합: 같은 길 양방향, 정류소 있는 길 및 P턴 회차 규칙으로 만든 노선)에서 [노선, 차량 n] 고르기 또는 멈춤.
        차량 n은 R2와 같은 선택지(2, 3, 4, 6, 8대, 배차 40분 이하). 예산(+10, +20, +40대) 안에서만.
  정책: 후보 노선을 마디로 한 그래프(정류소를 함께 쓰거나 중심이 1.5km 안이면 이음)에서 3층 메시지 전달 →
        후보 점수 + 차량 수 점수 + 멈춤 점수. 마디 변수 = 한 개만 더했을 때 가장 큰 편익(first 단계)과 그 차량당 편익, 순환 시간, 정류소 수, 덮는 비율, 중심 좌표,
        차량 선택지별 편익과 가능 여부, 그리고 동적 변수(선택 여부, 이미 고른 노선과 겹침, 남은 예산 비율, 고른 노선 수 ÷ 10).
  학습: REINFORCE(에피소드 끝 보상 = 한 주 일반화 시간 감소 %) + 묶음 안 기준선 + 엔트로피. 보상 계산(망 평가)은 작업 프로세스 여러 개가 나눠 함.
  탐색: 학습 뒤 Holliday 등의 '신경 진화 알고리즘'처럼 정책을 돌연변이 연산자로 써서 개체군(정책 표본 + CELF 해)을 여러 세대 개선
        (노선 하나 빼고 정책이 새로 고르기, 하나 더하기 및 하나 빼기, 엘리트 보존).
  비교: 같은 예산의 CELF(R2 결과 celf_par.csv)와 V 비교. 정책 표본 최고 및 진화 탐색 최고를 함께 보고.
사용: python rr_rl.py [--budgets 10,20,40] [--iters 60] [--batch 32] [--workers 8] [--samples 128] [--seed 0] [--smoke]
출력: 02_가공데이터/2단계_노선재설계/out/rl<꼬리표>/ (꼬리표 = _<RR_EVAL_TAG>, _seed<K> 등, main의 out_dir 주석): rl_결과.json, rl_학습곡선.csv, rl_비교.txt, rl_기록.txt, policy_B<예산>.pt
인구판: 새 인구(RR_POP=v2 등)는 rr_eval5, rr_net이 그 판의 표본점, 후보 풀 및 결과 폴더(RR_EVAL_TAG, 예: op_p2 → out/rl_op_p2…)를 씀.
      rl_결과.json에 'pop'(인구판), 'pool'(후보 풀 폴더), 'eval_tag'를 남김(시드 요약에서 인구판이 다른 결과를 따로 묶게)
"""
import json, os, sys, time
import multiprocessing as mp
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


# 작업 프로세스: 망 평가
_W = {}


def _init_worker():
    os.environ.setdefault('RR_PTS', 'pop')
    sys.argv = [sys.argv[0], 'none']            # rr_eval5가 STAGE 인자를 읽음
    import rr_eval5 as ev
    _W['ev'] = ev
    _W['NS'] = ev.nights_scaled()
    _W['pool'] = {r['cid']: r for r in ev.load_pool()}
    _W['cache'] = {}


def _value(actions):
    """actions = [(cid, n)] → 한 주 가중 V(작을수록 좋음)"""
    key = tuple(sorted(actions))
    c = _W['cache']
    if key in c:
        return c[key]
    ev, NS, pool = _W['ev'], _W['NS'], _W['pool']
    n0 = {nt: NS[nt].n0.copy() for nt in ev.NIGHTS}
    v = ev.V(NS, n0, [(pool[cid], n) for cid, n in actions])
    if len(c) > 4000:
        c.clear()
    c[key] = v
    return v


def main():
    import torch, torch.nn as nn
    torch.set_num_threads(4)
    os.environ.setdefault('RR_PTS', 'pop')
    sys_argv = list(sys.argv)
    sys.argv = [sys.argv[0], 'none']
    import rr_eval5 as ev
    import rrcfg
    sys.argv = sys_argv
    smoke = '--smoke' in sys.argv
    budgets = [float(x) for x in arg('--budgets', '10,20,40').split(',')]
    iters = arg('--iters', 60, int); batch = arg('--batch', 32, int); workers = arg('--workers', 8, int)
    samples = arg('--samples', 128, int)
    seed_k = arg('--seed', 0, int)                     # 시드 K(시드 = 예산 + 1000 × K). 실행마다 다른 학습이 되게(0이면 시드 = 예산, 폴더 꼬리표 없음)
    if smoke:
        budgets, iters, batch, workers, samples = [10.0], 2, 4, 2, 4
    # 출력 폴더 = rl + _<RR_EVAL_TAG> + _smoke + _it<횟수>(60이 아닐 때) + RR_OUT_SFX + _seed<K>: 설정이 다른 결과가 섞이지 않게
    out_dir = os.path.join(rrcfg.RRO, 'rl' + (f'_{ev.TAG}' if ev.TAG else '') + ('_smoke' if smoke else '') + (f'_it{iters}' if iters != 60 and not smoke else '') + os.environ.get('RR_OUT_SFX', '') + (f'_seed{seed_k}' if seed_k else ''))
    os.makedirs(out_dir, exist_ok=True)
    log_f = open(os.path.join(out_dir, 'rl_기록.txt'), 'a', encoding='utf-8')

    def log(s):
        line = f'{time.strftime("%H:%M:%S")} {s}'
        print(line, flush=True); log_f.write(line + '\n'); log_f.flush()

    pool = ev.load_pool()
    byc = {r['cid']: r for r in pool}
    F = pd.read_csv(os.path.join(ev.OUT, 'first_1of1.csv')) if os.path.exists(os.path.join(ev.OUT, 'first_1of1.csv')) else \
        pd.concat([pd.read_csv(os.path.join(ev.OUT, f)) for f in sorted(os.listdir(ev.OUT)) if f.startswith('first_')])
    F = F[F['cid'].isin(byc)]
    cids = sorted(F['cid'].unique())
    ci = {c: i for i, c in enumerate(cids)}
    NOPT = ev.N_OPTS
    M = len(cids)
    valid_n = np.zeros((M, len(NOPT)), bool)
    gain_n = np.zeros((M, len(NOPT)))
    for r in F.itertuples():
        if r.n in NOPT:
            valid_n[ci[r.cid], NOPT.index(int(r.n))] = True
            gain_n[ci[r.cid], NOPT.index(int(r.n))] = r.gain_pct
    # 마디 변수(고정)
    def cov(r):
        v = [x for x in (r.get('cov_A'), r.get('cov_B')) if x is not None and x == x]
        return min(v) if v else 0.0
    stops = [set(byc[c]['stops']) for c in cids]
    NS0 = ev.nights_scaled()
    data = NS0['평일'].data
    cen = np.array([np.nanmean([data.stop_xy.get(s, (np.nan, np.nan)) for s in byc[c]['stops']], 0) for c in cids])
    feat = np.c_[gain_n.max(1), gain_n.max(1) / np.array([NOPT[int(np.argmax(g))] for g in gain_n]), [byc[c]['cycle_min'] for c in cids],
                 [len(byc[c]['stops']) for c in cids], [cov(byc[c]) for c in cids],
                 (cen - np.nanmean(cen, 0)) / (np.nanstd(cen, 0) + 1e-9), gain_n, valid_n]
    feat = np.nan_to_num((feat - feat.mean(0)) / (feat.std(0) + 1e-9)).astype(np.float32)
    # 그래프: 정류소 공유 또는 중심 1.5km 안. Jac = 정류소 자카드(대칭)
    A = np.zeros((M, M), np.float32)
    Jac = np.zeros((M, M), np.float32)
    for i in range(M):
        for j in range(i + 1, M):
            inter = stops[i] & stops[j]
            d = np.hypot(*(cen[i] - cen[j])) if np.isfinite(cen[i]).all() and np.isfinite(cen[j]).all() else 1e9
            if inter or d < 1500:
                A[i, j] = A[j, i] = 1.0
            if inter:
                Jac[i, j] = Jac[j, i] = len(inter) / len(stops[i] | stops[j])
    A = A / np.maximum(A.sum(1, keepdims=True), 1.0)
    At = torch.as_tensor(A); Ft = torch.as_tensor(feat); Jt = torch.as_tensor(Jac)
    Vn = torch.as_tensor(valid_n); NOPT_t = torch.as_tensor(NOPT, dtype=torch.float32)
    V0 = ev.V(NS0, {nt: NS0[nt].n0.copy() for nt in ev.NIGHTS}, [])
    log(f'=== 노선망 GNN + 강화학습, 후보 {M}개, 예산 {budgets}, 반복 {iters} × 묶음 {batch}, 작업 프로세스 {workers}{f", 시드 {seed_k}" if seed_k else ""}, V0 {V0:,.0f}'
        f', 인구 {rrcfg.POP or "v1"}, 풀 {rrcfg.POOL_DIR}, 평가 폴더 {os.path.basename(ev.OUT)} ===')

    class Policy(nn.Module):
        def __init__(self, fin, d=64):
            super().__init__()
            self.enc = nn.Sequential(nn.Linear(fin + 4, d), nn.GELU(), nn.Linear(d, d))
            self.g = nn.ModuleList([nn.Sequential(nn.Linear(2 * d, d), nn.GELU()) for _ in range(3)])
            self.score = nn.Linear(d, 1); self.fleet = nn.Linear(d, len(NOPT)); self.stop = nn.Linear(d + 2, 1)

        def forward(self, sel, overlap, rem):
            x = torch.cat([Ft, sel[:, None], overlap[:, None], rem.expand(M, 1), (sel.sum() / 10).expand(M, 1)], 1)
            h = self.enc(x)
            for g in self.g:
                h = h + g(torch.cat([h, At @ h], 1))
            return self.score(h)[:, 0], self.fleet(h), self.stop(torch.cat([h.mean(0), rem.view(1), (sel.sum() / 10).view(1)]))[0]

    def rollout(pol, B, greedy=False, init=(), max_new=None, tau=1.0):
        """한 에피소드의 행동 열과 로그확률(평가는 따로). init = 이미 고른 [(cid, n)], max_new = 새로 고를 수 상한"""
        sel = torch.zeros(M); used = 0.0; acts, logps, ents = list(init), [], []
        for c, n in init:
            sel[ci[c]] = 1.0; used += n
        n_new = 0
        while len(acts) < ev.MAXR and (max_new is None or n_new < max_new):
            rem = torch.tensor([(B - used) / B])
            overlap = (Jt * sel[None, :]).max(1).values
            s, fl, st = pol(sel, overlap, rem)
            okn = Vn & (NOPT_t[None, :] <= (B - used)) & (sel[:, None] == 0)
            okc = okn.any(1)
            if not bool(okc.any()):
                break
            logits_c = torch.where(okc, s / tau, torch.full_like(s, -1e9))
            logit_all = torch.cat([logits_c, (st / tau).view(1)]) if acts else logits_c     # 첫 걸음은 멈춤 없음
            dist = torch.distributions.Categorical(logits=logit_all)
            a = int(torch.argmax(logit_all)) if greedy else int(dist.sample())
            lp = dist.log_prob(torch.tensor(a)); en = dist.entropy()
            if a == M:
                logps.append(lp); ents.append(en)
                break
            lf = torch.where(okn[a], fl[a] / tau, torch.full_like(fl[a], -1e9))
            dn = torch.distributions.Categorical(logits=lf)
            b = int(torch.argmax(lf)) if greedy else int(dn.sample())
            logps.append(lp + dn.log_prob(torch.tensor(b))); ents.append(en + dn.entropy())
            acts.append((cids[a], NOPT[b])); sel[a] = 1.0; used += NOPT[b]; n_new += 1
        return acts, torch.stack(logps).sum() if logps else torch.tensor(0.0), torch.stack(ents).mean() if ents else torch.tensor(0.0)

    celf_ref, celf_acts = {}, {}
    cp = os.path.join(ev.OUT, 'celf_par.csv')
    if os.path.exists(cp):
        C = pd.read_csv(cp)
        for B in budgets:
            q = C[C['budget'] == B]
            if len(q):
                crit = q.groupby('crit')['V'].min().idxmin()
                qq = q[q['crit'] == crit].sort_values('step')
                celf_ref[B] = float(qq['V'].min())
                celf_acts[B] = [(c, int(n)) for c, n in zip(qq['cid'], qq['n']) if c in ci]
    gens = arg('--gens', 20, int); gens_pop = arg('--pop', 16, int); gens_kids = arg('--kids', 32, int)
    if smoke:
        gens, gens_pop, gens_kids = 2, 4, 4
    ctx = mp.get_context('spawn')
    with ctx.Pool(workers, initializer=_init_worker) as P:
        results, curve = {}, []
        for B in budgets:
            torch.manual_seed(int(B) + 1000 * seed_k)
            pol = Policy(Ft.shape[1])
            opt = torch.optim.Adam(pol.parameters(), lr=1e-3)
            best = (V0, [])
            t0 = time.time()
            for it in range(iters):
                frac = it / max(iters - 1, 1)
                tau = 2.0 - 1.0 * frac; beta = 0.05 * (1 - frac) + 0.005 * frac       # 탐색: 온도 2 → 1, 엔트로피 0.05 → 0.005
                eps = [rollout(pol, B, tau=tau) for _ in range(batch)]
                vals = P.map(_value, [e[0] for e in eps])
                R = torch.tensor([(V0 - v) / V0 * 100 for v in vals])
                for e, v in zip(eps, vals):
                    if v < best[0]:
                        best = (v, e[0])
                adv = (R - R.mean()) / (R.std() + 1e-6)
                loss = -(adv * torch.stack([e[1] for e in eps])).mean() - beta * torch.stack([e[2] for e in eps]).mean()
                opt.zero_grad(); loss.backward(); opt.step()
                curve.append({'budget': B, 'iter': it + 1, 'mean_gain%': float(R.mean()), 'max_gain%': float(R.max()),
                              'best_gain%': (V0 - best[0]) / V0 * 100, 'sec': round(time.time() - t0)})
                log(f'  +{B:g}대, 반복 {it + 1}/{iters}: 평균 감소 {R.mean():.3f}%, 묶음 최고 {R.max():.3f}%, 지금까지 최고 {(V0 - best[0]) / V0 * 100:.3f}% '
                    f'({time.time() - t0:.0f}초)')
            # 학습 뒤: 탐욕 1개 + 표본 samples개
            g_acts, _, _ = rollout(pol, B, greedy=True)
            smp = [rollout(pol, B)[0] for _ in range(samples)]
            vals = P.map(_value, [g_acts] + smp)
            cand = [(v, a) for v, a in zip(vals, [g_acts] + smp)] + [best]
            v_pol, a_pol = min(cand, key=lambda t: t[0])
            # 신경 진화 탐색(정책 = 돌연변이 연산자), 개체군에 CELF 해를 넣어 CELF보다 나빠지지 않게
            popn = sorted(cand, key=lambda t: t[0])[:gens_pop]
            if B in celf_acts:
                if (not ev.FF_ON) or ev.FF_HW_EVAL != ev.FF_HW:     # 반딧불이 가정을 바꾼 실행은 CELF 해(지금 망에서 계산)를 이 망에서 다시 평가
                    celf_ref[B] = float(P.map(_value, [celf_acts[B]])[0])
                popn.append((celf_ref[B], celf_acts[B]))
            rng = np.random.default_rng(int(B) + 1000 * seed_k)
            with torch.no_grad():
                for gen in range(gens):
                    kids = []
                    for _ in range(gens_kids):
                        v_par, par = popn[rng.integers(len(popn))]
                        op = rng.random()
                        base = list(par)
                        if op < 0.6 and base:                       # 하나 빼고 정책이 새로 고르기
                            base.pop(rng.integers(len(base)))
                            kid = rollout(pol, B, init=base, max_new=1)[0]
                        elif op < 0.85:                             # 하나 더하기(예산 안)
                            kid = rollout(pol, B, init=base, max_new=1)[0]
                        else:                                       # 하나 빼기
                            if len(base) > 1:
                                base.pop(rng.integers(len(base)))
                            kid = base
                        kids.append(kid)
                    kv = P.map(_value, kids)
                    allp = {tuple(sorted(a)): (v, a) for v, a in popn + list(zip(kv, kids))}
                    popn = sorted(allp.values(), key=lambda t: t[0])[:gens_pop]
                    curve.append({'budget': B, 'iter': iters + gen + 1, 'mean_gain%': float(np.mean([(V0 - v) / V0 * 100 for v, _ in popn])),
                                  'max_gain%': (V0 - popn[0][0]) / V0 * 100, 'best_gain%': (V0 - popn[0][0]) / V0 * 100, 'sec': round(time.time() - t0)})
                    log(f'  +{B:g}대, 진화 {gen + 1}/{gens}: 최고 감소 {(V0 - popn[0][0]) / V0 * 100:.3f}%, 개체군 평균 '
                        f'{np.mean([(V0 - v) / V0 * 100 for v, _ in popn]):.3f}%')
            v_best, a_best = popn[0]
            results[B] = {'V': v_best, 'gain%': (V0 - v_best) / V0 * 100, 'policy_V': v_pol, 'policy_gain%': (V0 - v_pol) / V0 * 100,
                          'routes': [{'cid': c, 'id': byc[c]['id'], 'n': n, 'A': byc[c].get('A_nm'), 'B': byc[c].get('B_nm')}
                                     for c, n in a_best],
                          'greedy_V': vals[0], 'celf_V': celf_ref.get(B), 'vehicles': sum(n for _, n in a_best)}
            if B in celf_ref:
                results[B]['vs_celf%'] = (celf_ref[B] - v_best) / V0 * 100
            log(f'+{B:g}대 결과: V {v_best:,.0f} (감소 {(V0 - v_best) / V0 * 100:.3f}%), CELF V {celf_ref.get(B, float("nan")):,.0f}, '
                f'노선 {[(c, n) for c, n in a_best]}')
            torch.save(pol.state_dict(), os.path.join(out_dir, f'policy_B{int(B)}.pt'))
    pd.DataFrame(curve).to_csv(os.path.join(out_dir, 'rl_학습곡선.csv'), index=False, encoding='utf-8-sig')
    json.dump({'V0': V0, 'made': time.strftime('%Y-%m-%d %H:%M'), 'seed': seed_k, 'iters': iters,
               'pop': rrcfg.POP or 'v1', 'pool': rrcfg.POOL_DIR, 'eval_tag': ev.TAG,
               'results': {str(k): v for k, v in results.items()}},
              open(os.path.join(out_dir, 'rl_결과.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    lines = [f'GNN + 강화학습 노선망: V0 {V0:,.0f} (한 주 가중 일반화 시간)']
    for B, r in results.items():
        lines.append(f'+{B:g}대: 정책 표본 최고 감소 {r["policy_gain%"]:.3f}%, 정책+진화 탐색 감소 {r["gain%"]:.3f}%, CELF 감소 ' +
                     (f'{(V0 - r["celf_V"]) / V0 * 100:.3f}%' if r.get('celf_V') else '없음') +
                     (f', 차이 {r["vs_celf%"]:+.3f}%p(양수 = 강화학습이 나음)' if 'vs_celf%' in r else '') + f', 차량 {r["vehicles"]}대')
    open(os.path.join(out_dir, 'rl_비교.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    for l in lines:
        log(l)


if __name__ == '__main__':
    mp.freeze_support()
    main()
