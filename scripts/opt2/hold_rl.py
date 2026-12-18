# -*- coding: utf-8 -*-
"""거점 기다리기 정책: 신경망 정책 + 강화학습(정책 경사) + 실측 궤적 재현

Shen 등(2026)은 통제 없이 달린 과거 궤적으로 오프라인 강화학습을 했다. N버스 기록이 4밤뿐이라 두 단계로 나눈다.
 ① 학습: 평가기(vec_joint와 같은 셈의 PyTorch판 vec_torch)에서 거점 30곳 × 시간대 7개(23~05시)의 최대 기다림 H(0~10분)를 내는
    신경망 정책을 정책 경사(REINFORCE, 공통 난수 C개 후보 묶음, 기준선 = 묶음 평균)로 학습. 보상 = −J(바깥 대기, 20분 넘음,
    승차 실패, 갈아타기 대기(10분부터 지수 벌점), 기다려서 생긴 차 안 지연 벌점 및 혼잡 …, 시간표 목적식과 같은 J)
 ② 확인 1: 따로 뽑은 난수 128벌에서 '기다리기 없음', '고정 H(공동 탐색 결과)' 및 '학습한 정책'을 공통 난수 짝으로 비교
 ③ 확인 2(오프라인, 실측): N버스 기록기의 실제 통과 시각(11/27~30 4밤)에 정책을 재현해 적용. 앞 차에서 내려 걸어온 손님이
    받는 차가 떠난 뒤 H 안에 닿았으면 그 차가 기다렸다고 보고, 갈아타기 대기 비용과 기다림 비용(차 안 승객 × 지연 벌점)을 셈
사용: python scripts/opt2/hold_rl.py <평일|휴일전날|he|wd> [시작 안=goal] [반복=300] [후보 C=48] [난수 S=8]
      [--seed K] [--confirm 128] [--confirm-base 9000000] [--load holds_rl_….json] [--tag 이름]   (모두 선택)
      --seed: 학습 난수 및 초기값을 바꿈(시드마다 다른 학습) / --confirm: 확인 1 난수 수(16벌 단위로 올림)
      --confirm-base: 확인 난수 번호 시작(고른 정책을 새 난수로 다시 잴 때) / --load: 학습 없이 저장한 정책을 확인만
      [--hmax 10] 거점 기다림 상한(분). 기본 10. 정차 상한 5분에 맞추려면 --hmax 5. 10이 아니면
      이름 끝에 _h<상한>이 붙고, 견주는 고정 H와 불러온 정책도 같은 상한으로 자름. 안 주면 10(꼬리표 없음)
출력: <OPT2_LOGS>/hold_rl_<시작 안>_<밤>.txt 및 holds_rl_<시작 안>_<밤>.json(거점 × 시간대 H)
      시드 K면 이름 끝에 _sK, --load면 _재확인이 붙음. json에 확인 1 결과(confirm)도 적음
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, math, time, glob
import numpy as np, pandas as pd
import torch, torch.nn as nn
import vec_joint as vj
import opt_v6 as o
from vec_torch import TorchEval

DEV = 'cuda' if torch.cuda.is_available() else 'cpu'
H_MAX = 10.0


def log_to(path):
    f = open(path, 'a', encoding='utf-8')

    def w(s):
        line = f'{time.strftime("%H:%M:%S")} {s}'
        print(line, flush=True); f.write(line + '\n'); f.flush()
    return w


class HoldPolicy(nn.Module):
    def __init__(self, feat):
        super().__init__()
        nh = feat.shape[0]
        self.feat = feat                                   # [거점, 7, f]
        self.hub = nn.Embedding(nh, 8); self.hour = nn.Embedding(7, 4)
        self.net = nn.Sequential(nn.Linear(feat.shape[-1] + 12, 64), nn.GELU(), nn.Linear(64, 64), nn.GELU(), nn.Linear(64, 1))
        self.log_std = nn.Parameter(torch.tensor(math.log(1.5)))
        with torch.no_grad():
            self.net[-1].bias.fill_(-1.5)                  # 처음 평균 H ≈ 10 × sigmoid(−1.5) ≈ 1.8분

    def forward(self):
        nh = self.feat.shape[0]
        he = self.hub.weight[:, None, :].expand(nh, 7, -1); ho = self.hour.weight[None].expand(nh, -1, -1)
        z = self.net(torch.cat([self.feat, he, ho], -1))[..., 0]
        return H_MAX * torch.sigmoid(z), self.log_std.exp().clamp(0.2, 4.0)


def hub_features(vn, te):
    """거점 × 시간대 변수: 들어오는 갈아타기 흐름(명/밤), 받는 노선 차 안 승객, 그 시간 받는 차 운행 수(계획)"""
    feats = []
    for h_i, (kb, ib) in enumerate(vn.hubs):
        Fin = np.zeros(7)
        for ka, ias, wks, Fr in vn.hub_in[h_i]:
            Fin += np.asarray(vj.to_np(Fr)).sum(0)
        load = np.asarray(vj.to_np(vn.R[kb]['load']))[ib]
        T, segT, hr = vn.plan(kb, vj.fa(vn.R[kb]['t0'][None, :]))
        d = np.asarray(vj.to_np(vn.times_at(kb, T, np.array([ib]))))[0, :, 0]
        runs = np.bincount(np.clip(np.floor(d / 60).astype(int) + 1, 0, 6), minlength=7)[:7]
        feats.append(np.c_[np.log1p(Fin), np.log1p(load), runs / 4.0, np.full(7, np.log1p(vn.hub_flow[h_i]))])
    F = np.asarray(feats, np.float32)
    F = (F - F.reshape(-1, F.shape[-1]).mean(0)) / (F.reshape(-1, F.shape[-1]).std(0) + 1e-6)
    return torch.as_tensor(F, device=te.dev)


def evaluate_J(te, t0s, H, nz):
    C = H.shape[0]
    with torch.no_grad():
        out = te.evaluate([t.expand(C, -1) for t in t0s], H, nz, None)
    return out


def replay(vn, policy_H, fixed_H, nt):
    """실측 궤적(기록기 통과 시각)에 기다리기 규칙을 재현해 적용: 거점별 갈아타기 비용과 기다림 비용(밤 평균)"""
    D = o.D
    nights = sorted(glob.glob(os.path.join(D, 'pass_*.parquet')))
    rows = []
    for f in nights:
        p = pd.read_parquet(f)
        night = os.path.basename(f)[5:13]
        res = {'night': night}
        for tag, Hm in (('없음', np.zeros((len(vn.hubs), 7))), ('고정', fixed_H), ('정책', policy_H)):
            xc, hc, holds = 0.0, 0.0, 0
            for h_i, (kb, ib) in enumerate(vn.hubs):
                rb = vn.rts[kb]
                dep = np.sort(p[(p.route == rb) & (p.seq == ib + 1)]['t'].to_numpy())
                if len(dep) == 0:
                    continue
                need = np.zeros(len(dep))
                arrivals = []
                for ka, ias, wks, Fr in vn.hub_in[h_i]:
                    ra = vn.rts[ka]; Fr = np.asarray(vj.to_np(Fr)); wks = np.asarray(vj.to_np(wks))
                    for l, ia in enumerate(np.asarray(vj.to_np(ias))):
                        xa = np.sort(p[(p.route == ra) & (p.seq == int(ia) + 1)]['t'].to_numpy()) + wks[l]
                        if len(xa) == 0:
                            continue
                        hr = np.clip(np.floor((xa - wks[l]) / 60).astype(int) + 1, 0, 6)
                        cnt = np.bincount(hr, minlength=7)
                        mass = Fr[l][hr] / np.maximum(cnt[hr], 1)
                        arrivals.append((xa, mass))
                        # 앞 차가 떠난 뒤 H 안에 닿으면 그 차가 기다림
                        j = np.searchsorted(dep, xa, side='left') - 1
                        okj = j >= 0
                        dl = np.where(okj, xa - dep[np.maximum(j, 0)], np.inf)
                        Hd = Hm[h_i][np.clip(np.floor(dep[np.maximum(j, 0)] / 60).astype(int) + 1, 0, 6)]
                        hit = okj & (dl > 0) & (dl <= Hd) & (mass >= vj.THETA)
                        for jj, d_ in zip(j[hit], dl[hit]):
                            need[jj] = max(need[jj], min(d_ + 0.3, H_MAX))
                need = np.minimum(need, Hm[h_i][np.clip(np.floor(dep / 60).astype(int) + 1, 0, 6)])
                dep2 = dep + need
                holds += int((need > 0).sum())
                load = np.asarray(vj.to_np(vn.R[kb]['load']))[ib][np.clip(np.floor(dep / 60).astype(int) + 1, 0, 6)]
                hc += float((load * np.where(need <= vj.B_FREE, need, vj.B_FREE + vj.TAU_B * (np.exp((need - vj.B_FREE) / vj.TAU_B) - 1)) * vj.W_ONB).sum())
                for xa, mass in arrivals:
                    k = np.searchsorted(dep2, xa, side='left')
                    w = np.where(k < len(dep2), dep2[np.minimum(k, len(dep2) - 1)] - xa, vj.X_CAP)
                    w = np.minimum(w, vj.X_CAP)
                    c = np.where(w <= vj.X_FREE, w, vj.X_FREE + vj.TAU_X * (np.exp((w - vj.X_FREE) / vj.TAU_X) - 1))
                    xc += float((mass * c).sum())
            res[f'{tag}_갈아타기비용'] = xc; res[f'{tag}_기다림비용'] = hc; res[f'{tag}_기다린횟수'] = holds
        rows.append(res)
    return pd.DataFrame(rows)


def pop_opt(name, default, cast):
    """sys.argv에서 '--이름 값'을 떼어 내 돌려줌(없으면 기본값). 자리 인자보다 먼저 부름"""
    if name in sys.argv:
        i = sys.argv.index(name)
        v = cast(sys.argv[i + 1]); del sys.argv[i:i + 2]
        return v
    return default


def main():
    global H_MAX
    H_MAX = pop_opt('--hmax', 10.0, float)                 # 기다림 상한(분). 10이면 꼬리표 없이 자르지 않음
    assert 0.0 < H_MAX <= 10.0, f'--hmax는 0보다 크고 10 이하: {H_MAX}'
    capped = H_MAX < 10.0
    seed_k = pop_opt('--seed', 0, int)                     # 시드 K(0 = 기본: torch 난수 그대로, 꼬리표 없음)
    n_conf = pop_opt('--confirm', 128, int)                # 확인 1에 쓸 따로 뽑은 난수 수
    conf_base = pop_opt('--confirm-base', 9_000_000, int)  # 확인 난수 번호 시작
    load_p = pop_opt('--load', None, str)                  # 학습 없이 저장한 정책을 불러 확인만(이름만 주면 02_가공데이터/2단계_최적화/에서 찾음)
    out_tag = pop_opt('--tag', '', str)                        # 결과 이름 끝에 붙일 말(같은 정책을 여러 번 다시 잴 때 구분)
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1]) if len(sys.argv) > 1 else '평일'
    start = sys.argv[2] if len(sys.argv) > 2 else 'goal'
    iters = int(sys.argv[3]) if len(sys.argv) > 3 else 300
    C = int(sys.argv[4]) if len(sys.argv) > 4 else 48
    S = int(sys.argv[5]) if len(sys.argv) > 5 else 8
    L = opt2cfg.LOGS
    if load_p and not os.path.isabs(load_p) and not os.path.exists(load_p):
        load_p = os.path.join(o.D, load_p)
    sfx = ('_재확인' if load_p else '') + (f'_s{seed_k}' if seed_k else '') + (f'_{out_tag}' if out_tag else '')   # 기본값이면 꼬리표 없음
    if capped:
        sfx += f'_h{H_MAX:g}'                        # 상한이 다르면 결과 이름을 나눔(예: _s1_h5)
    w = log_to(os.path.join(L, f'hold_rl_{start}_{nt}{sfx}.txt'))
    if seed_k:
        torch.manual_seed(seed_k)                    # 신경망 초기값 및 후보 난수(eps)를 바꿈. 0이면 torch 기본 난수 그대로
    vn = vj.VecNet(nt, start)
    te = TorchEval(vn, DEV, torch.float32)
    t0s = [torch.as_tensor(R['t0'][None, :], device=DEV, dtype=torch.float32) for R in vn.R]
    nh = len(vn.hubs)
    if load_p:
        hj = json.load(open(load_p, encoding='utf-8'))
        assert hj['hubs'] == [[vn.rts[kb], int(ib)] for kb, ib in vn.hubs], '불러온 정책의 거점이 이 밤 유형과 시작 안의 거점과 다름'
        Hpol = torch.as_tensor(np.asarray(hj['H_by_hour'], np.float32), device=DEV)
        if capped:
            Hpol = torch.clamp(Hpol, 0.0, H_MAX)
        w(f'=== 거점 기다리기 정책 다시 확인, {nt}, 시작 안 {start}, 거점 {nh} × 시간대 7, 불러옴 {os.path.basename(load_p)}'
          f'{f", 상한 {H_MAX:g}분" if capped else ""}, {DEV} ===')
    else:
        feat = hub_features(vn, te)
        pol = HoldPolicy(feat).to(DEV)
        opt = torch.optim.Adam(pol.parameters(), lr=0.02)
        w(f'=== 거점 기다리기 정책, {nt}, 시작 안 {start}, 거점 {nh} × 시간대 7, 반복 {iters}, 후보 {C}, 난수 {S}'
          f'{f", 시드 {seed_k}" if seed_k else ""}{f", 상한 {H_MAX:g}분" if capped else ""}, {DEV} ===')
        t_start = time.time()
        for it in range(iters):
            nz = te.noise(vn.make_noise(S, 50_000 + 100_000 * seed_k + it))   # 시드마다 다른 학습 난수(시드 0은 50,000 + 반복 번호)
            mu, sd = pol()
            eps = torch.randn(C, nh, 7, device=DEV)
            H = torch.clamp(mu[None] + sd * eps, 0.0, H_MAX)
            out = evaluate_J(te, t0s, H.detach(), nz)
            J = out['J']
            adv = (J - J.mean()) / (J.std() + 1e-6)
            logp = torch.distributions.Normal(mu[None], sd).log_prob(H.detach()).sum((1, 2))
            loss = (adv.detach() * logp).mean()
            opt.zero_grad(); loss.backward(); opt.step()
            if (it + 1) % 25 == 0 or it == 0:
                w(f'  반복 {it + 1}: J 평균 {float(J.mean()):.1f}, 최소 {float(J.min()):.1f}, 평균 H {float(mu.mean()):.2f}분 '
                  f'(최대 {float(mu.max()):.2f}), 퍼짐 {float(sd):.2f}, 기다린 분 {float(out["hold_min"].mean()):.1f} ({time.time() - t_start:.0f}초)')
        with torch.no_grad():
            mu, sd = pol()
        Hpol = mu.detach()
    fixed = np.zeros((nh, 7))
    fp = os.path.join(o.D, f'holds_jointg_{start}_{nt}.json')
    if os.path.exists(fp):
        hj = json.load(open(fp, encoding='utf-8'))['hubs']
        key = {(rt, int(ib)): float(h) for rt, ib, h in hj}
        for h_i, (kb, ib) in enumerate(vn.hubs):
            fixed[h_i, :] = key.get((vn.rts[kb], int(ib)), 0.0)
    if capped:
        fixed = np.minimum(fixed, H_MAX)             # 견주는 고정 H도 같은 상한 안에서
    # 확인 1: 따로 뽑은 난수(기본 128벌, 16벌씩), 공통 난수 대응. 시드가 달라도 공통 난수 번호(conf_base부터)라 정책끼리 비교할 수 있음
    cands = torch.stack([torch.zeros(nh, 7, device=DEV), torch.as_tensor(fixed, device=DEV, dtype=torch.float32), Hpol])
    Js = []
    for b in range(max(1, -(-n_conf // 16))):
        nz = te.noise(vn.make_noise(16, conf_base + b))
        out = evaluate_J(te, t0s, cands, nz)
        Js.append(out['Js'] + out['Jdet'][:, None])
    Js = torch.cat(Js, 1).double().cpu().numpy()          # [3, 16 × 묶음 수]
    n_js = Js.shape[1]
    names = ['기다리기 없음', '고정 H(공동 탐색 결과)', '학습한 정책']
    conf = {}
    for i, j in ((1, 0), (2, 0), (2, 1)):
        d = Js[i] - Js[j]
        m, se = float(d.mean()), float(d.std(ddof=1) / np.sqrt(len(d)))
        conf[f'{names[i]} − {names[j]}'] = [round(m, 2), round(se, 2)]
        if j == 0:
            w(f'확인(난수 {n_js}벌) {names[i]} − 없음: {m:+.1f} ± {se:.1f} (J, 음수 = 좋아짐)')
        else:
            w(f'확인(난수 {n_js}벌) 학습한 정책 − 고정 H: {m:+.1f} ± {se:.1f}')
    # 확인 2: 실측 궤적 재현
    try:
        rp = replay(vn, Hpol.cpu().numpy(), fixed, nt)
        if len(rp):
            for tag in ('없음', '고정', '정책'):
                w(f'실측 궤적 재현 [{tag}] 밤 평균: 갈아타기 비용 {rp[f"{tag}_갈아타기비용"].mean():.1f}, 기다림 비용 {rp[f"{tag}_기다림비용"].mean():.1f}, '
                  f'기다린 횟수 {rp[f"{tag}_기다린횟수"].mean():.1f} (밤 {len(rp)}개: {", ".join(rp["night"])})')
            rp.to_csv(os.path.join(L, f'hold_rl_replay_{start}_{nt}{sfx}.csv'), index=False, encoding='utf-8-sig')
    except Exception as e:
        w(f'[주의] 실측 재현 실패: {type(e).__name__}: {e}')
    json.dump({'hubs': [[vn.rts[kb], int(ib)] for kb, ib in vn.hubs], 'H_by_hour': Hpol.cpu().numpy().round(2).tolist(),
               'hours': [23, 0, 1, 2, 3, 4, 5], 'theta': vj.THETA, 'method': 'REINFORCE 신경망 정책',
               'seed': seed_k, 'source': os.path.basename(load_p) if load_p else None, 'hmax': H_MAX,
               'confirm': {'nights': n_js, 'base': conf_base, 'dJ_mean_se': conf}},
              open(os.path.join(o.D, f'holds_rl_{start}_{nt}{sfx}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    w('저장: holds_rl_%s_%s%s.json' % (start, nt, sfx))


if __name__ == '__main__':
    main()
