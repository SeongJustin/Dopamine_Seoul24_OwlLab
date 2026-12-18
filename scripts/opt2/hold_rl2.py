# -*- coding: utf-8 -*-
"""거점 기다리기 정책 학습(hold_rl.py 다음 단계): 웜 스타트, 교차 엔트로피(CEM), 상황 반응형 규칙 및 여러 수요로 학습

hold_rl.py의 정책 경사 학습은 작은 H에서 비용만 들고 큰 H에서만 이득이 나는 모양(평평한 곳 + 떨어진 골짜기)이라
'기다리지 않기'(H≈0) 쪽으로 미끄러지기 쉽다. 그래서 여기서는
 ① 웜 스타트(--init fixed, 기본): 공동 탐색의 고정 H(상한으로 자름)에서 시작. zero = 0에서, 또는 json 경로(앞 결과 이어 학습)
 ② 교차 엔트로피(--algo cem, 기본): 거점 × 시간대 표 H를 정규분포로 뽑아 나은 상위 표본(엘리트)으로 평균 및 퍼짐을 고침. 대칭 표본(ε, −ε).
    정책 경사(--algo pg)는 hold_rl과 같은 신경망 정책 + 웜 스타트(먼저 H 표에 지도 학습으로 맞춤) + 대칭 표본
 ③ 상황 반응형(--state): 최대 기다림 H에 더해, 늦은 앞 차 손님을 기다릴지를
      갈아탈 손님 × (다음 차까지 남은 시간 − 늦은 시간) ≥ λ × 차 안 승객 × 늦은 시간
    일 때만 기다림(λ도 거점 × 시간대로 학습, 로그 눈금). vec_torch.evaluate(lam=…)
 ④ 여러 수요(--demands base,nov,dlnn,…): 수요 파일(od<접미>_<밤>.npz)마다 평가기를 따로 만들어 공통 난수에서
    J 평균(--dmode mean) 또는 반복마다 돌아가며(cycle) 학습. 접미: base='', nov, dlnn, dlgb, dlcm, dlact, ttdlnn, ttdlcm, ttdlact
확인: 기다리기 없음, 고정 H 및 학습한 정책을 공통 난수 짝으로 견줌. 학습 수요마다 확인 난수 9,000,000부터(hold_rl과 같은 번호라 견줄 수 있음)와
      따로 둔 9,500,000부터 각 --confirm벌, 다른 수요(--rdemands)는 9,500,000부터 --rconfirm벌. 실측 궤적 재구성(상황 반응형 조건 포함)
사용: python scripts/opt2/hold_rl2.py <wd|he> [시작 안=goal] [--algo cem|pg] [--iters 400] [--C 64] [--S 8] [--seed 1] [--hmax 5]
      [--init fixed|zero|<json>] [--sd0 1.5] [--state] [--lam0 1.0] [--lsd0 1.0] [--demands base] [--dmode mean|cycle]
      [--elite 0.2] [--alpha 0.3] [--sdmin 0.15] [--lr 0.02] [--confirm 1600] [--confirm-base 9000000] [--holdout-base 9500000]
      [--rdemands nov,dlnn,dlgb,dlcm,dlact] [--rconfirm 400] [--tag 이름] [--outdir 폴더]
출력: <OPT2_LOGS>/hold_rl2_<시작 안>_<밤>_<이름>.txt 및 <OPT2_DATA>/holds_rl2_<시작 안>_<밤>_<이름>.json(--outdir로 바꿈)
      이름을 안 주면 <algo>_<warm|cold|load>[_st]_<수요>_s<씨앗>_h<상한>
"""
import os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, math, time, glob
import numpy as np, pandas as pd
import torch
import vec_joint as vj
import opt_v6 as o
from vec_torch import TorchEval
import hold_rl as hr

DEV = 'cuda' if torch.cuda.is_available() else 'cpu'
DEM = {'base': '', 'nov': '_nov', 'dlnn': '_dlnn', 'dlgb': '_dlgb', 'dlcm': '_dlcm', 'dlact': '_dlact',
       'ttdlnn': '_ttdlnn', 'ttdlcm': '_ttdlcm', 'ttdlact': '_ttdlact'}


def pop(name, default, cast=str):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = cast(sys.argv[i + 1]); del sys.argv[i:i + 2]
        return v
    return default


def popflag(name):
    if name in sys.argv:
        sys.argv.remove(name)
        return True
    return False


def build(nt, start, dem):
    """수요 접미 dem으로 평가기 하나(VecNet → TorchEval). OPT2_ODSFX는 잠깐 바꿨다가 되돌림"""
    old = os.environ.get('OPT2_ODSFX')
    os.environ['OPT2_ODSFX'] = DEM[dem]
    try:
        vn = vj.VecNet(nt, start)
    finally:
        if old is None:
            os.environ.pop('OPT2_ODSFX', None)
        else:
            os.environ['OPT2_ODSFX'] = old
    te = TorchEval(vn, DEV, torch.float32)
    t0s = [torch.as_tensor(R['t0'][None, :], device=DEV, dtype=torch.float32) for R in vn.R]
    return vn, te, t0s


def hub_list(vn):
    return [[vn.rts[kb], int(ib)] for kb, ib in vn.hubs]


def fixed_table(vn, start, nt, hmax):
    fixed = np.zeros((len(vn.hubs), 7))
    fp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    if os.path.exists(fp):
        key = {(rt, int(ib)): float(h) for rt, ib, h in json.load(open(fp, encoding='utf-8'))['hubs']}
        for h_i, (kb, ib) in enumerate(vn.hubs):
            fixed[h_i, :] = key.get((vn.rts[kb], int(ib)), 0.0)
    return np.minimum(fixed, hmax)


def run_eval(env, H, lam, nz):
    vn, te, t0s = env
    C = H.shape[0]
    with torch.no_grad():
        return te.evaluate([t.expand(C, -1) for t in t0s], H, nz, None, lam=lam)


def replay2(vn, tables, hmax):
    """실측 궤적(기록기 통과 시각) 재구성: hold_rl.replay와 같은 셈 + 상황 반응형 조건(λ가 있으면).
    tables: {이름: (H [거점, 7], λ [거점, 7] 또는 None)}"""
    rows = []
    for f in sorted(glob.glob(os.path.join(o.D, 'pass_*.parquet'))):
        p = pd.read_parquet(f)
        res = {'night': os.path.basename(f)[5:13]}
        for tag, (Hm, Lm) in tables.items():
            xc, hc, holds = 0.0, 0.0, 0
            for h_i, (kb, ib) in enumerate(vn.hubs):
                dep = np.sort(p[(p.route == vn.rts[kb]) & (p.seq == ib + 1)]['t'].to_numpy())
                if len(dep) == 0:
                    continue
                hd = np.clip(np.floor(dep / 60).astype(int) + 1, 0, 6)
                load = np.asarray(vj.to_np(vn.R[kb]['load']))[ib][hd]
                gap = np.r_[np.diff(dep), vj.X_CAP]
                need = np.zeros(len(dep))
                arrivals = []
                for ka, ias, wks, Fr in vn.hub_in[h_i]:
                    Fr = np.asarray(vj.to_np(Fr)); wks = np.asarray(vj.to_np(wks))
                    for l, ia in enumerate(np.asarray(vj.to_np(ias))):
                        xa = np.sort(p[(p.route == vn.rts[ka]) & (p.seq == int(ia) + 1)]['t'].to_numpy()) + wks[l]
                        if len(xa) == 0:
                            continue
                        hrs = np.clip(np.floor((xa - wks[l]) / 60).astype(int) + 1, 0, 6)
                        cnt = np.bincount(hrs, minlength=7)
                        mass = Fr[l][hrs] / np.maximum(cnt[hrs], 1)
                        arrivals.append((xa, mass))
                        j = np.searchsorted(dep, xa, side='left') - 1
                        jj = np.maximum(j, 0)
                        with np.errstate(invalid='ignore'):
                            dl = np.where(j >= 0, xa - dep[jj], np.inf)
                            hit = (j >= 0) & (dl > 0) & (dl <= Hm[h_i][hd[jj]]) & (mass >= vj.THETA)
                            if Lm is not None:
                                hit &= mass * np.maximum(gap[jj] - dl, 0.0) >= Lm[h_i][hd[jj]] * load[jj] * dl
                        for a_, d_ in zip(jj[hit], dl[hit]):
                            need[a_] = max(need[a_], min(d_ + 0.3, hmax))
                need = np.minimum(need, Hm[h_i][hd])
                dep2 = dep + need
                holds += int((need > 0).sum())
                hc += float((load * np.where(need <= vj.B_FREE, need, vj.B_FREE + vj.TAU_B * (np.exp((need - vj.B_FREE) / vj.TAU_B) - 1)) * vj.W_ONB).sum())
                for xa, mass in arrivals:
                    k = np.searchsorted(dep2, xa, side='left')
                    wv = np.minimum(np.where(k < len(dep2), dep2[np.minimum(k, len(dep2) - 1)] - xa, vj.X_CAP), vj.X_CAP)
                    c = np.where(wv <= vj.X_FREE, wv, vj.X_FREE + vj.TAU_X * (np.exp((wv - vj.X_FREE) / vj.TAU_X) - 1))
                    xc += float((mass * c).sum())
            res[f'{tag}_갈아타기비용'] = xc; res[f'{tag}_기다림비용'] = hc; res[f'{tag}_기다린횟수'] = holds
            res[f'{tag}_합'] = xc + hc
        rows.append(res)
    return pd.DataFrame(rows)


def confirm(env, cH, cL, base, n):
    """공통 난수 짝으로 후보들의 J(난수마다), 기다린 분 및 갈아타기 대기 평균"""
    vn, te, _ = env
    Js, hm, xw = [], [], []
    for b in range(max(1, -(-n // 16))):
        nz = te.noise(vn.make_noise(16, base + b))
        out = run_eval(env, cH, cL, nz)
        Js.append(out['Js'] + out['Jdet'][:, None]); hm.append(out['hold_min']); xw.append(out['x_wait'])
    Js = torch.cat(Js, 1).double().cpu().numpy()
    return Js, torch.stack(hm).mean(0).cpu().numpy(), torch.stack(xw).mean(0).cpu().numpy()


def pair(Js, i, j):
    d = Js[i] - Js[j]
    return [round(float(d.mean()), 2), round(float(d.std(ddof=1) / np.sqrt(len(d))), 2)]


def main():
    algo = pop('--algo', 'cem'); iters = pop('--iters', 400, int); C = pop('--C', 64, int); S = pop('--S', 8, int)
    seed = pop('--seed', 1, int); hmax = pop('--hmax', 5.0, float); init = pop('--init', 'fixed')
    sd0 = pop('--sd0', 1.5, float); state = popflag('--state'); lam0 = pop('--lam0', 1.0, float); lsd0 = pop('--lsd0', 1.0, float)
    demands = [d for d in pop('--demands', 'base').split(',') if d]; dmode = pop('--dmode', 'mean')
    elite = pop('--elite', 0.2, float); alpha = pop('--alpha', 0.3, float); sdmin = pop('--sdmin', 0.15, float); lr = pop('--lr', 0.02, float)
    n_conf = pop('--confirm', 1600, int); cbase = pop('--confirm-base', 9_000_000, int); hbase = pop('--holdout-base', 9_500_000, int)
    rdem = [d for d in pop('--rdemands', 'nov,dlnn,dlgb,dlcm,dlact').split(',') if d]; rconf = pop('--rconfirm', 400, int)
    tag = pop('--tag', ''); outdir = pop('--outdir', o.D)
    assert algo in ('cem', 'pg') and dmode in ('mean', 'cycle'), (algo, dmode)
    assert 0.0 < hmax <= 10.0 and C >= 4 and C % 2 == 0 and S >= 1 and iters >= 0
    for d in demands + rdem:
        assert d in DEM, f'모르는 수요 이름: {d} (쓸 수 있는 것: {", ".join(DEM)})'
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1]) if len(sys.argv) > 1 else '평일'
    start = sys.argv[2] if len(sys.argv) > 2 else 'goal'
    ini = 'warm' if init == 'fixed' else ('cold' if init == 'zero' else 'load')
    if not tag:
        tag = f"{algo}_{ini}{'_st' if state else ''}_{'+'.join(demands)}_s{seed}_h{hmax:g}"
    assert re.fullmatch(r'[0-9A-Za-z_+.\-]{1,90}', tag), tag
    w = hr.log_to(os.path.join(opt2cfg.LOGS, f'hold_rl2_{start}_{nt}_{tag}.txt'))
    torch.manual_seed(seed); np.random.seed(seed)
    hr.H_MAX = hmax                                        # hold_rl.HoldPolicy가 쓰는 상한
    T0 = time.time()
    envs = {d: build(nt, start, d) for d in demands}
    vn0, te0, _ = envs[demands[0]]
    hubs = hub_list(vn0); nh = len(hubs)
    for d in demands[1:]:
        assert hub_list(envs[d][0]) == hubs and [R['n'] for R in envs[d][0].R] == [R['n'] for R in vn0.R], f'수요 {d}의 거점이나 운행이 다름'
    fixed = fixed_table(vn0, start, nt, hmax)
    lam_init = None
    if init == 'fixed':
        H0 = fixed.copy()
    elif init == 'zero':
        H0 = np.zeros((nh, 7))
    else:
        p = init if os.path.isabs(init) or os.path.exists(init) else os.path.join(o.D, init)
        hj = json.load(open(p, encoding='utf-8'))
        assert hj['hubs'] == hubs, '불러온 정책의 거점이 다름'
        H0 = np.clip(np.asarray(hj['H_by_hour'], float), 0.0, hmax)
        if hj.get('lam_by_hour') is not None:
            lam_init = np.asarray(hj['lam_by_hour'], float)
    w(f'=== 거점 기다리기 정책 학습(hold_rl2), {nt}, 시작 안 {start}, 거점 {nh} × 시간대 7, {algo}, 시작 {ini}'
      f'{", 상황 반응형(λ)" if state else ""}, 수요 {"+".join(demands)}({dmode}), 반복 {iters}, 후보 {C}, 난수 {S}, 씨앗 {seed}'
      f', 상한 {hmax:g}분, {DEV}, 준비 {time.time() - T0:.0f}초 ===')
    w(f'  시작 H: 평균 {H0.mean():.2f}분, 0보다 큰 칸 {(H0 > 0).sum()}/{H0.size}, 고정 H 평균 {fixed.mean():.2f}분')
    Ht0 = torch.as_tensor(H0, device=DEV, dtype=torch.float32)
    lm0 = torch.as_tensor(np.log(lam_init) if lam_init is not None else np.full((nh, 7), math.log(lam0)), device=DEV, dtype=torch.float32)
    curve = []
    half = C // 2

    def J_of(Hall, Lall, nz, it):
        ds = demands if dmode == 'mean' else [demands[it % len(demands)]]
        Jt, hm = 0.0, 0.0
        for d in ds:
            out = run_eval(envs[d], Hall, Lall, nz)
            Jt = Jt + out['J'] / len(ds); hm = hm + out['hold_min'] / len(ds)
        return Jt, hm

    t_start = time.time()
    if algo == 'cem':
        m, s = Ht0.clone(), torch.full_like(Ht0, sd0)
        lm, ls = lm0.clone(), torch.full_like(lm0, lsd0)
        k_el = max(2, int(round(elite * C)))
        for it in range(iters):
            nz = te0.noise(vn0.make_noise(S, 70_000 + 100_000 * seed + it))
            e = torch.randn(half, nh, 7, device=DEV); e = torch.cat([e, -e])
            Hc = torch.clamp(m + s * e, 0.0, hmax)
            Hall = torch.cat([torch.clamp(m, 0.0, hmax)[None], Hc])
            if state:
                el = torch.randn(half, nh, 7, device=DEV); el = torch.cat([el, -el])
                Lc_log = lm + ls * el
                Lall = torch.exp(torch.cat([lm[None], Lc_log]))
            else:
                Lall = None
            J, hm = J_of(Hall, Lall, nz, it)
            idx = torch.argsort(J[1:])[:k_el]
            m = (1 - alpha) * m + alpha * Hc[idx].mean(0)
            s = torch.clamp((1 - alpha) * s + alpha * Hc[idx].std(0), min=sdmin)
            if state:
                lm = (1 - alpha) * lm + alpha * Lc_log[idx].mean(0)
                ls = torch.clamp((1 - alpha) * ls + alpha * Lc_log[idx].std(0), min=sdmin)
            if (it + 1) % 25 == 0 or it == 0:
                curve.append([it + 1, round(float(J[0]), 2), round(float(J[1:].mean()), 2)])
                w(f'  반복 {it + 1}: 평균 안 J {float(J[0]):.1f}, 후보 J 평균 {float(J[1:].mean()):.1f}, 최소 {float(J[1:].min()):.1f}, '
                  f'평균 H {float(m.mean()):.2f}분(최대 {float(m.max()):.2f}), 퍼짐 {float(s.mean()):.2f}'
                  + (f', λ 중앙 {float(torch.exp(lm).median()):.2f}' if state else '')
                  + f', 기다린 분 {float(hm[0]):.1f} ({time.time() - t_start:.0f}초)')
        Hpol = torch.clamp(m, 0.0, hmax)
        Lpol = torch.exp(lm) if state else None
    else:
        feat = hr.hub_features(vn0, te0)
        pol = hr.HoldPolicy(feat).to(DEV)
        with torch.no_grad():
            pol.log_std.fill_(math.log(max(sd0, 0.25)))
        if init != 'zero':
            tgt = torch.clamp(Ht0, 0.02 * hmax, 0.98 * hmax)
            o2 = torch.optim.Adam([p for n_, p in pol.named_parameters() if n_ != 'log_std'], lr=0.01)
            for _ in range(800):
                mu, _ = pol()
                loss = ((mu - tgt) ** 2).mean()
                o2.zero_grad(); loss.backward(); o2.step()
            w(f'  따뜻한 시작 맞춤: 평균 제곱 오차 {float(loss):.4f} (H 평균 {float(mu.mean()):.2f}분)')
        params = list(pol.parameters())
        if state:
            lm_p = torch.nn.Parameter(lm0.clone()); ls_p = torch.nn.Parameter(torch.tensor(math.log(lsd0), device=DEV))
            params += [lm_p, ls_p]
        opt = torch.optim.Adam(params, lr=lr)
        for it in range(iters):
            nz = te0.noise(vn0.make_noise(S, 70_000 + 100_000 * seed + it))
            mu, sd = pol()
            e = torch.randn(half, nh, 7, device=DEV); e = torch.cat([e, -e])
            Hs = torch.clamp(mu.detach()[None] + sd.detach() * e, 0.0, hmax)
            logp = torch.distributions.Normal(mu[None], sd).log_prob(Hs).sum((1, 2))
            Lall = None
            if state:
                lsd = ls_p.exp().clamp(0.05, 3.0)
                el = torch.randn(half, nh, 7, device=DEV); el = torch.cat([el, -el])
                Ls = lm_p.detach()[None] + lsd.detach() * el
                logp = logp + torch.distributions.Normal(lm_p[None], lsd).log_prob(Ls).sum((1, 2))
                Lall = torch.exp(Ls)
            J, hm = J_of(Hs, Lall, nz, it)
            adv = (J - J.mean()) / (J.std() + 1e-6)
            loss = (adv.detach() * logp).mean()
            opt.zero_grad(); loss.backward(); opt.step()
            if (it + 1) % 25 == 0 or it == 0:
                curve.append([it + 1, None, round(float(J.mean()), 2)])
                w(f'  반복 {it + 1}: 후보 J 평균 {float(J.mean()):.1f}, 최소 {float(J.min()):.1f}, 평균 H {float(mu.mean()):.2f}분 '
                  f'(최대 {float(mu.max()):.2f}), 퍼짐 {float(sd):.2f}' + (f', λ 중앙 {float(lm_p.exp().median()):.2f}' if state else '')
                  + f', 기다린 분 {float(hm.mean()):.1f} ({time.time() - t_start:.0f}초)')
        with torch.no_grad():
            mu, _ = pol()
        Hpol = mu.detach()
        Lpol = lm_p.detach().exp() if state else None
    t_train = time.time() - t_start
    w(f'학습 끝 {t_train / 60:.1f}분: 평균 H {float(Hpol.mean()):.2f}분, 0.1분 넘는 칸 {int((Hpol > 0.1).sum())}/{nh * 7}'
      + (f', λ 중앙 {float(Lpol.median()):.2f}' if state else ''))
    # 확인: 없음, 고정 H 및 학습한 정책
    z = torch.zeros(nh, 7, device=DEV)
    cH = torch.stack([z, torch.as_tensor(fixed, device=DEV, dtype=torch.float32), Hpol])
    cL = torch.stack([z, z, Lpol]) if state else None
    conf = {}
    plan = [(d, cbase, n_conf) for d in demands] + [(d, hbase, n_conf) for d in demands]
    plan += [(d, hbase, rconf) for d in rdem if d not in demands]
    for d, base, n in plan:
        if d not in envs:
            envs[d] = build(nt, start, d)
            assert hub_list(envs[d][0]) == hubs, f'수요 {d}의 거점이 다름'
        Js, hm, xw = confirm(envs[d], cH, cL, base, n)
        r = {'demand': d, 'base': base, 'nights': int(Js.shape[1]),
             'fixed-none': pair(Js, 1, 0), 'learned-none': pair(Js, 2, 0), 'learned-fixed': pair(Js, 2, 1),
             'hold_min': [round(float(x), 2) for x in hm], 'x_wait': [round(float(x), 3) for x in xw]}
        conf[f'{d}@{base}'] = r
        w(f'확인 [{d}, 난수 {base}부터 {r["nights"]}벌] 고정H−없음 {r["fixed-none"][0]:+.1f} ± {r["fixed-none"][1]:.1f}, '
          f'학습−없음 {r["learned-none"][0]:+.1f} ± {r["learned-none"][1]:.1f}, 학습−고정H {r["learned-fixed"][0]:+.1f} ± {r["learned-fixed"][1]:.1f}'
          f' (J, 음수 = 좋아짐), 기다린 분 {r["hold_min"][1]:.1f}/{r["hold_min"][2]:.1f}, 갈아타기 대기 {r["x_wait"][0]:.2f}/{r["x_wait"][1]:.2f}/{r["x_wait"][2]:.2f}분')
    rp_sum = None
    try:
        tables = {'없음': (np.zeros((nh, 7)), None), '고정': (fixed, None),
                  '정책': (Hpol.cpu().numpy(), Lpol.cpu().numpy() if state else None)}
        rp = replay2(vn0, tables, hmax)
        if len(rp):
            rp_sum = {}
            for t in tables:
                rp_sum[t] = {k: round(float(rp[f'{t}_{k}'].mean()), 2) for k in ('갈아타기비용', '기다림비용', '기다린횟수', '합')}
                w(f'실측 궤적 되짚기 [{t}] 밤 평균: 갈아타기 비용 {rp_sum[t]["갈아타기비용"]:.1f}, 기다림 비용 {rp_sum[t]["기다림비용"]:.1f}, '
                  f'합 {rp_sum[t]["합"]:.1f}, 기다린 횟수 {rp_sum[t]["기다린횟수"]:.1f} (밤 {len(rp)}개)')
            rp.to_csv(os.path.join(opt2cfg.LOGS, f'hold_rl2_replay_{start}_{nt}_{tag}.csv'), index=False, encoding='utf-8-sig')
    except Exception as ex:
        w(f'[주의] 실측 되짚기 실패: {type(ex).__name__}: {ex}')
    os.makedirs(outdir, exist_ok=True)
    out_p = os.path.join(outdir, f'holds_rl2_{start}_{nt}_{tag}.json')
    json.dump({'hubs': hubs, 'H_by_hour': Hpol.cpu().numpy().round(3).tolist(),
               'lam_by_hour': (Lpol.cpu().numpy().round(4).tolist() if state else None),
               'hours': [23, 0, 1, 2, 3, 4, 5], 'theta': vj.THETA, 'hmax': hmax,
               'method': f'hold_rl2 {algo} (init {ini}{", 상황 반응형 λ" if state else ""}, 수요 {"+".join(demands)} {dmode})',
               'settings': {'algo': algo, 'init': init, 'state': state, 'demands': demands, 'dmode': dmode, 'iters': iters, 'C': C, 'S': S,
                            'seed': seed, 'sd0': sd0, 'lam0': lam0, 'lsd0': lsd0, 'elite': elite, 'alpha': alpha, 'sdmin': sdmin, 'lr': lr},
               'curve': curve, 'train_min': round(t_train / 60, 2), 'confirm': conf, 'replay': rp_sum,
               'note': '탐색용 결과'},
              open(out_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    w(f'저장: {os.path.basename(out_p)}, 모두 {(time.time() - T0) / 60:.1f}분')


if __name__ == '__main__':
    main()
