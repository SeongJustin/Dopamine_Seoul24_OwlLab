# -*- coding: utf-8 -*-
"""딥러닝 수요 신경망: 시공간 그래프 신경망 + 시간 축 트랜스포머, 음이항 분포 출력, 여러 번 학습해 평균(앙상블)

한 밤의 N버스 노드 2,100개를 한꺼번에 본다.
  시간 축: 노드마다 지난 같은 유형 8밤 + 바로 앞 7밤(설명용은 전날까지, 예측용은 7일 전까지)의 시간별 승차를 토큰으로 → 트랜스포머
  노드 변수: 고정 변수(공급, 장소 및 안전, static_nodes), 노드 및 노선 임베딩, GBDT와 같은 과거값 묶음, 운행(공급), 같은 정류소 다른 노선 승차 및 운행
  밤 변수: 달력, 날씨(시간별 및 낮 요약)
  그래프: 노선 앞뒤 정류소, 같은 정류소(갈아타기), 가까운 노드(1km 안 8개) 세 관계로 3층 메시지 전달
  출력: 시간(23~05시)별 음이항 분포(평균 μ, 퍼짐 α). μ는 '같은 유형 8밤 평균'에서 출발해 고쳐 가는 꼴(잔차)
학습: 학습은 학습 밤(~8월), 조기 멈춤은 검증 밤(9~10월)의 음이항 음의 로그우도, 시험은 11월(표본 밖)
선택 환경 변수: DL_WNORM=train(날씨 정규화를 학습 밤으로만) 및 DL_NIGHT_W=<배수>(특별한 밤 가중 학습),
  DL_TRAIN_END, DL_VALID_END 및 DL_TEST_END(dl_data.py, 시험 달 바꾸기). 안 주면 기본값
사용: python nn_demand.py --version expl|pred [--seeds 5] [--seed0 0] [--epochs 80] [--ablate] [--smoke] [--target count|tt] [--eval-only] [--extra <꼬리표>]
  --target tt: 운행 신경망. 같은 구조로 구간 운행시간(분, log1p 척도)의 정규분포(평균 및 폭)를 예측(panel_tt_v1.npz)
출력: 결과메모/딥러닝/nn_<판>_지표.json 및 .txt, 02_가공데이터/딥러닝/예측/nn_<판>.npz, 모형 02_가공데이터/딥러닝/모형/
"""
import json, math, os, sys, time
import numpy as np
import torch, torch.nn as nn, torch.nn.functional as Fn
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import Panel, FeatureSet, metrics, agg_errors, RES, BASE, PAN, log1p

PRED = os.path.join(BASE, '02_가공데이터', '딥러닝', '예측')
MODELS = os.path.join(BASE, '02_가공데이터', '딥러닝', '모형')
DEV = 'cuda' if torch.cuda.is_available() else 'cpu'
KST, KCO = 8, 7               # 같은 유형 밤 수, 바로 앞 밤 수
GROUPS = ['hist', 'lags', 'supply', 'other', 'weather', 'calendar', 'static', 'graph']
GROUPS_V2 = GROUPS + ['kt', 'subway']


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def hist_index(P, gap):
    """밤마다 시간 축 토큰이 될 밤 번호(없으면 -1): 같은 유형 8밤 + 바로 앞 7밤"""
    T = np.full((P.ND, KST + KCO), -1, np.int64)
    for t in (0, 1):
        idx = np.where(P.ok & (P.ntype == t))[0]
        for n in np.where(P.ntype == t)[0]:
            p = np.searchsorted(idx, n - gap, side='right')
            sel = idx[max(0, p - KST):p]
            T[n, KST - len(sel):KST] = sel
    for n in range(P.ND):
        for j in range(KCO):
            m = n - gap - (KCO - 1 - j)
            if m >= 0 and P.ok[m]:
                T[n, KST + j] = m
    return T


def adjacency(P):
    V = P.V
    rows, cols, rel = [], [], []
    for ri in range(int(P.node_route.max()) + 1):
        idx = np.where(P.node_route == ri)[0]
        idx = idx[np.argsort(P.node_seq[idx])]
        for k in range(len(idx)):
            for d in (1, 2):
                a, b = idx[k], idx[(k + d) % len(idx)]
                rows += [a, b]; cols += [b, a]; rel += [0, 0]
    for s in np.unique(P.node_stop):
        idx = np.where(P.node_stop == s)[0]
        for a in idx:
            for b in idx:
                if a != b:
                    rows.append(a); cols.append(b); rel.append(1)
    xy = P.node_xy.astype(np.float64)
    xm = (xy[:, 0] - xy[:, 0].mean()) * 88_000; ym = (xy[:, 1] - xy[:, 1].mean()) * 111_000
    D = np.sqrt((xm[:, None] - xm[None]) ** 2 + (ym[:, None] - ym[None]) ** 2)
    np.fill_diagonal(D, np.inf)
    nn_idx = np.argsort(D, 1)[:, :8]
    for a in range(V):
        for b in nn_idx[a]:
            if D[a, b] < 1000:
                rows.append(a); cols.append(int(b)); rel.append(2)
    rows, cols, rel = map(np.array, (rows, cols, rel))
    mats = []
    for r in range(3):
        m = rel == r
        rr, cc = rows[m], cols[m]
        deg = np.bincount(rr, minlength=V).astype(np.float32)
        val = 1.0 / np.maximum(deg[rr], 1)
        A = torch.sparse_coo_tensor(np.vstack([rr, cc]), val.astype(np.float32), (V, V)).coalesce()
        mats.append(A)
    return mats


class Net(nn.Module):
    def __init__(self, V, S_static, n_routes, L_dim, ctx_dim, d=128, dt_=64, drop=0.1, groups=GROUPS, x2_dim=0):
        super().__init__()
        self.groups = set(groups)
        self.tok = nn.Linear(7 + 4, dt_)
        self.pos = nn.Parameter(torch.zeros(KST + KCO, dt_))
        enc = nn.TransformerEncoderLayer(dt_, 4, dt_ * 2, drop, batch_first=True, norm_first=True)
        self.tr = nn.TransformerEncoder(enc, 2, enable_nested_tensor=False)
        self.node_emb = nn.Embedding(V, 16); self.route_emb = nn.Embedding(n_routes, 8)
        self.stat = nn.Linear(S_static, 32)
        self.x2_dim = x2_dim
        self.cov = nn.Sequential(nn.Linear(7 * L_dim + 14 + 25 + x2_dim, 128), nn.GELU(), nn.Linear(128, 64))
        self.ctx = nn.Sequential(nn.Linear(ctx_dim, 64), nn.GELU(), nn.Linear(64, 32))
        self.fuse = nn.Sequential(nn.Linear(dt_ + 16 + 8 + 32 + 64 + 32, d), nn.GELU(), nn.LayerNorm(d))
        self.gnn = nn.ModuleList([nn.Sequential(nn.Linear(4 * d, d), nn.GELU(), nn.Dropout(drop), nn.Linear(d, d)) for _ in range(3)])
        self.gln = nn.ModuleList([nn.LayerNorm(d) for _ in range(3)])
        self.hour_emb = nn.Embedding(7, 8)
        self.head = nn.Sequential(nn.Linear(d + 8 + 16, d), nn.GELU(), nn.Dropout(drop), nn.Linear(d, 2))
        self.bias = nn.Parameter(torch.zeros(7))

    def forward(self, b, A):
        """b: 한 묶음 밤의 입력 사전. 모양 B=밤, V=노드"""
        B, V = b['tokens'].shape[0], b['tokens'].shape[2]
        x = b['tokens']                                      # [B,T,V,11]
        tmask = b['tmask']                                   # [B,T] True=없음
        if 'hist' not in self.groups:
            x = torch.zeros_like(x)
        x = x.permute(0, 2, 1, 3).reshape(B * V, KST + KCO, -1)
        h = self.tok(x) + self.pos
        km = tmask[:, None, :].expand(B, V, -1).reshape(B * V, -1).clone()
        allm = km.all(1)
        km[allm, -1] = False                                 # 모두 비면 마지막 토큰 하나는 보이게(값은 0)
        h = self.tr(h, src_key_padding_mask=km)
        w = (~km).float().unsqueeze(-1)
        ht = (h * w).sum(1) / w.sum(1).clamp(min=1)
        ht = ht.view(B, V, -1)
        nid = torch.arange(V, device=x.device)
        ne = self.node_emb(nid)[None].expand(B, -1, -1); re = self.route_emb(b['route'])[None].expand(B, -1, -1)
        st = self.stat(b['static'])[None].expand(B, -1, -1)
        if 'static' not in self.groups:
            ne = torch.zeros_like(ne); re = torch.zeros_like(re); st = torch.zeros_like(st)
        cv = []
        cv.append(b['L'].flatten(2) if 'lags' in self.groups else torch.zeros_like(b['L'].flatten(2)))
        cv.append(b['R'].flatten(2) if 'supply' in self.groups else torch.zeros_like(b['R'].flatten(2)))
        cv.append(b['O'] if 'other' in self.groups else torch.zeros_like(b['O']))
        if self.x2_dim:
            for nm, grp in (('K', 'kt'), ('SB', 'subway'), ('RD', 'road'), ('EV', 'event')):
                if nm in b:
                    x_ = b[nm].flatten(2)
                    cv.append(x_ if grp in self.groups else torch.zeros_like(x_))
        cv = self.cov(torch.cat(cv, -1))
        c_in = torch.cat([b['CAL'] if 'calendar' in self.groups else torch.zeros_like(b['CAL']),
                          b['W'].flatten(1) if 'weather' in self.groups else torch.zeros_like(b['W'].flatten(1)),
                          b['WD'] if 'weather' in self.groups else torch.zeros_like(b['WD'])], -1)
        cx = self.ctx(c_in)[:, None].expand(-1, V, -1)
        h = self.fuse(torch.cat([ht, ne, re, st, cv, cx], -1))      # [B,V,d]
        if 'graph' in self.groups:
            for layer, ln in zip(self.gnn, self.gln):
                with torch.autocast('cuda', enabled=False):
                    hf = h.float()
                    msgs = [torch.stack([torch.sparse.mm(Ar, hf[i]) for i in range(B)]) for Ar in A]
                h = ln(h + layer(torch.cat([h] + [m.to(h.dtype) for m in msgs], -1)))
        hw = b['Wh'] if 'weather' in self.groups else torch.zeros_like(b['Wh'])   # [B,7,16]
        he = self.hour_emb(torch.arange(7, device=x.device))
        z = torch.cat([h[:, :, None, :].expand(-1, -1, 7, -1), he[None, None].expand(B, V, -1, -1),
                       hw[:, None].expand(-1, V, -1, -1)], -1)
        o = self.head(z).float()                                  # [B,V,7,2]
        log_mu = b['base'] + self.bias + o[..., 0]
        alpha = Fn.softplus(o[..., 1] - 1.0) + 1e-3
        return log_mu.clamp(-8, 8), alpha


def nb_nll(y, log_mu, alpha, mask):
    mu = log_mu.exp()
    r = 1.0 / alpha
    ll = (torch.lgamma(y + r) - torch.lgamma(r) - torch.lgamma(y + 1) + r * torch.log(r / (r + mu)) +
          y * (log_mu - torch.log(r + mu)))
    return -(ll * mask).sum() / mask.sum().clamp(min=1)


def gauss_nll(y, m, s, mask):
    return (((0.5 * ((y - m) / s) ** 2 + torch.log(s)) * mask).sum() / mask.sum().clamp(min=1))


def loss_fn(target, y, lm, al, mask):
    return nb_nll(y, lm, al, mask) if target == 'count' else gauss_nll(y, lm, al, mask)


class Data:
    """밤 단위 입력을 GPU에 올려 두고 묶음을 만든다"""

    def __init__(self, P, F, gap, target='count'):
        t = lambda a, dt=torch.float32: torch.as_tensor(np.ascontiguousarray(a), dtype=dt)
        self.P = P; self.target = target
        Yl = log1p(P.Ym); M = np.isfinite(P.Ym)
        self.Ylog = t(Yl).to(DEV); self.M = t(M).to(DEV)
        self.Y = t(np.nan_to_num(P.Ym) if target == 'count' else Yl).to(DEV)
        self.T = t(hist_index(P, gap), torch.long).to(DEV)
        self.ttype = t(P.ntype, torch.float32).to(DEV)
        self.L = t(F.L)                                    # CPU(크다) → 묶음마다 옮김
        self.R = t(F.R).to(DEV); self.O = t(F.O).to(DEV)
        self.CAL = t(P.CAL).to(DEV)
        W = P.W.copy()
        # DL_WNORM=train이면 날씨 정규화 상수를 학습 밤으로만 구함(기본은 모든 밤: 시험 밤이 섞임)
        wsel = ((P.split == 0) & P.ok) if os.environ.get('DL_WNORM') == 'train' else np.ones(P.ND, bool)
        mu, sd = W[wsel].reshape(-1, W.shape[-1]).mean(0), W[wsel].reshape(-1, W.shape[-1]).std(0) + 1e-6
        W = (W - mu) / sd
        self.W = t(W).to(DEV)
        self.wnorm = {'W_mu': mu.tolist(), 'W_sd': sd.tolist(), 'WD_mu': P.WD[wsel].mean(0).tolist(),
                      'WD_sd': (P.WD[wsel].std(0) + 1e-6).tolist(), 'mode': os.environ.get('DL_WNORM', 'all')}
        WD = (P.WD - P.WD[wsel].mean(0)) / (P.WD[wsel].std(0) + 1e-6)
        self.WD = t(WD).to(DEV)
        self.wi = torch.as_tensor(F.wi, device=DEV); self.wp = torch.as_tensor(F.wp, device=DEV)
        self.static = t(P.static).to(DEV); self.route = t(P.node_route, torch.long).to(DEV)
        self.K = t(F.K).to(DEV) if hasattr(F, 'K') else None          # KT 생활인구: [ND,V,7,4]
        self.SB = t(F.SB).to(DEV) if hasattr(F, 'SB') else None       # 지하철: [ND,V,9]
        self.RD = t(F.RD).to(DEV) if hasattr(F, 'RD') else None       # 도로: [ND,V,7,4]
        self.EV = t(F.EV).to(DEV) if hasattr(F, 'EV') else None       # 근처 행사: [ND,V,E]
        self.stop = t(P.node_stop, torch.long).to(DEV)
        # DL_NIGHT_W=<배수>면 특별한 밤(눈, 큰비, 연말, 명절 앞, 큰 행사)의 손실에 배수를 곱함(학습만, 평가는 그대로)
        nw = np.ones(P.ND, np.float32)
        if os.environ.get('DL_NIGHT_W'):
            from forecast_common import night_weights
            nw, sp_ = night_weights(P, float(os.environ['DL_NIGHT_W']), getattr(F, 'EV', None))
            print(f'특별한 밤 가중 ×{os.environ["DL_NIGHT_W"]}: 학습 밤 중 {int((sp_ & (P.split == 0) & P.ok).sum())}밤', flush=True)
        self.NW = t(nw).to(DEV)
        f_ = (lambda a: np.log(a + 0.1)) if target == 'count' else np.log1p
        base = f_(F.st8_raw)
        # 같은 유형 과거값이 없으면 노선-시간 평균 수준으로
        fallback = f_(np.nanmean(P.Ym[P.split == 0], (0, 1)))
        base = np.where(np.isfinite(base), base, fallback[None, None, :])
        self.base = t(base).to(DEV)

    def batch(self, idx):
        idx_t = torch.as_tensor(idx, device=DEV)
        T = self.T[idx_t]                                   # [B,15]
        tm = T < 0
        Tc = T.clamp(min=0)
        y = self.Ylog[Tc]                                   # [B,15,V,7]
        m = self.M[Tc]
        y = y * (~tm)[:, :, None, None]
        miss = 1 - m.mean(-1, keepdim=True)
        ty = self.ttype[Tc][:, :, None, None].expand(-1, -1, y.shape[2], 1)
        n = idx_t[:, None].float()
        ago = ((n - Tc.float()) / 30.0)[:, :, None, None].expand(-1, -1, y.shape[2], 1)
        valid = (~tm).float()[:, :, None, None].expand(-1, -1, y.shape[2], 1)
        tokens = torch.cat([y, miss, ty, ago, valid], -1)
        W = self.W[idx_t]
        Wh = torch.cat([W[:, self.wi], W[:, self.wp]], -1)  # [B,7,16]
        return {'tokens': tokens, 'tmask': tm, 'L': self.L[idx].to(DEV, non_blocking=True), 'R': self.R[idx_t],
                'O': self.O[idx_t][:, self.stop], 'CAL': self.CAL[idx_t], 'W': W, 'WD': self.WD[idx_t], 'Wh': Wh,
                'static': self.static, 'route': self.route, 'base': self.base[idx_t],
                'y': self.Y[idx_t], 'mask': self.M[idx_t], 'nw': self.NW[idx_t],
                **({'K': self.K[idx_t], 'SB': self.SB[idx_t]} if self.K is not None else {}),
                **({'RD': self.RD[idx_t]} if self.RD is not None else {}),
                **({'EV': self.EV[idx_t]} if self.EV is not None else {})}


def x2_of(D):
    """공변량 덧붙임 차원(KT, 지하철 및 도로 + 행사)"""
    return (((7 * D.K.shape[-1] + D.SB.shape[-1]) if D.K is not None else 0) + (7 * D.RD.shape[-1] if D.RD is not None else 0)
            + (D.EV.shape[-1] if getattr(D, 'EV', None) is not None else 0))


def train_one(D, A, P, train_n, valid_n, seed, epochs, groups, bs=None, lr=None, patience=8):
    bs = bs or arg('--bs', 4, int); lr = lr or arg('--lr', 2e-3, float)
    torch.manual_seed(seed); np.random.seed(seed)
    ctx_dim = D.CAL.shape[-1] + D.W.shape[1] * D.W.shape[2] + D.WD.shape[-1]
    x2 = x2_of(D)
    net = Net(P.V, P.static.shape[1], int(P.node_route.max()) + 1, D.L.shape[-1], ctx_dim, groups=groups, x2_dim=x2).to(DEV)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    steps = epochs * math.ceil(len(train_n) / bs)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=steps, pct_start=0.1)
    best, best_state, bad = 1e9, None, 0
    use_amp = DEV == 'cuda'
    for ep in range(epochs):
        net.train()
        perm = np.random.permutation(train_n)
        tl, tn = 0.0, 0
        t0 = time.time()
        for i in range(0, len(perm), bs):
            b = D.batch(perm[i:i + bs])
            with torch.autocast('cuda', dtype=torch.bfloat16, enabled=use_amp):
                lm, al = net(b, A)
            loss = loss_fn(D.target, b['y'], lm.float(), al.float(), b['mask'] * b['nw'][:, None, None])
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step(); sch.step()
            tl += float(loss) * len(perm[i:i + bs]); tn += len(perm[i:i + bs])
        vl = evaluate_nll(net, D, A, valid_n)
        log(f'    시드 {seed}, {ep + 1}/{epochs}회: 학습 {tl / tn:.4f}, 검증 {vl:.4f} ({time.time() - t0:.0f}초)')
        if vl < best - 1e-4:
            best, bad = vl, 0
            best_state = {k: v.detach().clone() for k, v in net.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    net.load_state_dict(best_state)
    return net, best


@torch.no_grad()
def evaluate_nll(net, D, A, nights, bs=4):
    net.eval()
    tot, cnt = 0.0, 0.0
    for i in range(0, len(nights), bs):
        b = D.batch(nights[i:i + bs])
        with torch.autocast('cuda', dtype=torch.bfloat16, enabled=DEV == 'cuda'):
            lm, al = net(b, A)
        m = b['mask'].sum()
        tot += float(loss_fn(D.target, b['y'], lm.float(), al.float(), b['mask'])) * float(m); cnt += float(m)
    return tot / max(cnt, 1)


@torch.no_grad()
def predict(net, D, A, nights, bs=4):
    net.eval()
    MU = np.full((D.P.ND, D.P.V, 7), np.nan, np.float32); AL = np.full_like(MU, np.nan)
    for i in range(0, len(nights), bs):
        idx = nights[i:i + bs]
        b = D.batch(idx)
        with torch.autocast('cuda', dtype=torch.bfloat16, enabled=DEV == 'cuda'):
            lm, al = net(b, A)
        MU[idx] = (lm.float().exp() if D.target == 'count' else lm.float()).cpu().numpy(); AL[idx] = al.float().cpu().numpy()
    return MU, AL


def evaluate(P, mu, alpha=None):
    out = {}
    Y0, mu0 = np.nan_to_num(P.Ym), np.nan_to_num(mu)
    for sp, nm in ((1, '검증 9~10월'), (2, '시험 11월')):
        M = np.isfinite(P.Ym) & (P.split[:, None, None] == sp) & np.isfinite(mu)
        r = metrics(Y0, mu0, M)
        r.update(agg_errors(P, Y0, mu0, M, np.where(P.split == sp)[0]))
        if alpha is not None:
            y = torch.as_tensor(Y0[M]); m_ = torch.as_tensor(mu[M]).clamp(min=1e-6)
            a_ = torch.as_tensor(alpha[M]).clamp(min=1e-4)
            if len(y) > 300_000:                                   # 구간 포함률은 30만 칸 표본으로
                k = torch.randperm(len(y), generator=torch.Generator().manual_seed(0))[:300_000]
                y, m_, a_ = y[k], m_[k], a_[k]
            r['NB_NLL'] = float(nb_nll(y, m_.log(), a_, torch.ones_like(y)))
            # 80% 예측 구간 포함률(음이항, 표본으로 어림)
            g = torch.distributions.Gamma(1 / a_, (1 / a_) / m_)
            lam = g.sample((200,))
            ys = torch.poisson(lam)
            lo, hi = ys.quantile(0.1, 0), ys.quantile(0.9, 0)
            r['80%구간_포함률'] = float(((y >= lo) & (y <= hi)).float().mean())
        out[nm] = r
    return out


def evaluate_tt(P, m, s=None):
    """운행시간: 중앙값(분) = expm1(m). 칸 MAE, MAPE, 80% 구간 포함률, 노선-시간 합 오차"""
    out = {}
    for sp, nm in ((1, '검증 9~10월'), (2, '시험 11월')):
        M = np.isfinite(P.Ym) & (P.split[:, None, None] == sp) & np.isfinite(m)
        y = P.Ym[M]; med = np.expm1(m[M])
        r = {'cells': int(M.sum()), 'MAE_min': float(np.abs(med - y).mean()), 'MAPE%': float(100 * np.mean(np.abs(med - y) / np.maximum(y, 0.05))),
             'bias%': float(100 * (med.sum() - y.sum()) / y.sum())}
        if s is not None:
            ly = np.log1p(y); lo = m[M] - 1.2816 * s[M]; hi = m[M] + 1.2816 * s[M]
            r['80%구간_포함률'] = float(((ly >= lo) & (ly <= hi)).mean())
        errs = []
        for n in np.where(P.split == sp)[0]:
            for ri in range(int(P.node_route.max()) + 1):
                mm = (P.node_route == ri)
                for k in range(7):
                    c = M[n, mm, k]
                    if c.sum() >= 20:
                        yt = P.Ym[n, mm, k][c].sum(); pt = np.expm1(m[n, mm, k][c]).sum()
                        errs.append(abs(pt - yt) / yt)
        r['노선-시간 합 오차%'] = float(100 * np.mean(errs)) if errs else None
        out[nm] = r
    return out


def load_tt(P):
    z = np.load(os.path.join(PAN, 'panel_tt_v1.npz'))
    P.Y = z['TT'].astype(np.float32)
    P.Ym = np.where(P.ok[:, None, None], P.Y, np.nan).astype(np.float32)
    L = np.log1p(z['length'])
    P.static = np.concatenate([P.static, ((L - L.mean()) / (L.std() + 1e-6))[:, None].astype(np.float32)], 1)
    P.static_names = P.static_names + ['edge_len']
    return P


def main():
    version = arg('--version', 'expl')
    seeds = arg('--seeds', 5, int)
    seed0 = arg('--seed0', 0, int)                     # 시드 시작값. 여러 실행이 시드 범위(seed0 … seed0+seeds-1)를 나눠 맡을 수 있음(0이면 결과 파일 이름에 _s 꼬리표 없음)
    epochs = arg('--epochs', 80, int)
    smoke = '--smoke' in sys.argv
    target = arg('--target', 'count')
    extra = arg('--extra', None)
    tag = f'nn{"" if target == "count" else "_tt"}_{version}{"_" + extra if extra else ""}{os.environ.get("DL_TAG", "")}{"_smoke" if smoke else ""}'   # DL_TAG(예: _v3)
    otag = tag + (f'_s{seed0}' if seed0 else '')       # 결과 파일 이름. 모형 파일은 {tag}_seed{번호}.pt 그대로라 한데 모아 --eval-only로 앙상블할 수 있음
    os.makedirs(PRED, exist_ok=True); os.makedirs(MODELS, exist_ok=True); os.makedirs(RES, exist_ok=True)
    log(f'=== 수요 신경망, 판 {version}, 시드 {seeds}{f"(시작 {seed0})" if seed0 else ""}, 최대 {epochs}회, 장치 {DEV} '
        f'{torch.cuda.get_device_name(0) if DEV == "cuda" else ""} ===')
    P = Panel()
    if target == 'tt':
        P = load_tt(P)
    gap = 1 if version == 'expl' else 7
    F = FeatureSet(P, version, extra)
    D = Data(P, F, gap, target)
    groups_all = GROUPS + [g for g in F.GROUPS if g not in ('lags', 'supply', 'other', 'weather', 'calendar', 'static')]
    A = [a.to(DEV) for a in adjacency(P)]
    tr = np.where((P.split == 0) & P.ok)[0]; va = np.where((P.split == 1) & P.ok)[0]; te = np.where((P.split == 2) & P.ok)[0]
    if smoke:
        tr, va, seeds, epochs = tr[-40:], va[:10], 1, 2
    log(f'학습 밤 {len(tr)}, 검증 {len(va)}, 시험 {len(te)}, 그래프 간선 {[int(a._nnz()) for a in A]}')
    log(f'묶음 {groups_all}, 덧붙임 차원 {x2_of(D)}, 패널 {PAN}, 고정 변수 {P.static.shape[1]}열')
    res = {'version': version, 'made': time.strftime('%Y-%m-%d %H:%M'), 'seeds': seeds, 'seed0': seed0}
    MUs, ALs, vls = [], [], []
    eval_only = '--eval-only' in sys.argv              # 저장한 시드 모형으로 예측과 평가만(패널을 늘린 뒤 같은 시험 밤으로 다시 평가할 때)
    for sd in range(seed0, seed0 + seeds):
        if eval_only:
            ctx_dim = D.CAL.shape[-1] + D.W.shape[1] * D.W.shape[2] + D.WD.shape[-1]
            x2 = x2_of(D)
            net = Net(P.V, P.static.shape[1], int(P.node_route.max()) + 1, D.L.shape[-1], ctx_dim, groups=groups_all, x2_dim=x2).to(DEV)
            net.load_state_dict(torch.load(os.path.join(MODELS, f'{tag}_seed{sd}.pt'), map_location=DEV, weights_only=True))
            vl = evaluate_nll(net, D, A, va)
            mu, al = predict(net, D, A, np.concatenate([va, te]))
            MUs.append(mu); ALs.append(al); vls.append(vl)
            log(f'  시드 {sd} 불러옴, 검증 NLL {vl:.4f}')
            continue
        net, vl = train_one(D, A, P, tr, va, sd, epochs, groups_all)
        vls.append(vl)
        mu, al = predict(net, D, A, np.concatenate([va, te]))
        MUs.append(mu); ALs.append(al)
        torch.save(net.state_dict(), os.path.join(MODELS, f'{tag}_seed{sd}.pt'))
        log(f'  시드 {sd} 끝, 검증 NLL {vl:.4f}, 시험 지표 '
            f'{(evaluate(P, mu) if target == "count" else evaluate_tt(P, mu))["시험 11월"]}')
    mu = np.nanmean(np.stack(MUs), 0)
    if target == 'count':
        # 혼합 분포의 분산을 맞추는 α: Var = E[μ_i + α_i μ_i²] + Var(μ_i)
        m2 = np.nanmean(np.stack([m + a * m * m for m, a in zip(MUs, ALs)]), 0) + np.nanvar(np.stack(MUs), 0)
        al = np.clip((m2 - mu) / np.maximum(mu * mu, 1e-6), 1e-3, 50)
        res['신경망 앙상블'] = evaluate(P, mu, al)
    else:
        al = np.sqrt(np.nanmean(np.stack([a * a for a in ALs]), 0) + np.nanvar(np.stack(MUs), 0))
        res['신경망 앙상블'] = evaluate_tt(P, mu, al)
        cm = P.current_method(); st8 = F.st8_raw
        res['기준0 지금 방법(앞선 3개월 같은 유형 평균)'] = evaluate_tt(P, np.log1p(cm))
        res['기준1 같은 유형 8밤 평균'] = evaluate_tt(P, np.log1p(st8))
    res['씨앗별 검증 NLL'] = vls
    res['날씨 정규화'] = D.wnorm
    res['나누기'] = {k: os.environ.get(k) for k in ('DL_PAN', 'DL_TRAIN_END', 'DL_VALID_END', 'DL_TEST_END', 'DL_WNORM', 'DL_NIGHT_W', 'DL_EVENTS')}
    np.savez_compressed(os.path.join(PRED, f'{otag}.npz'), mu=mu, alpha=al)
    if '--ablate' in sys.argv:
        res['묶음 빼기'] = {}
        for g in groups_all:
            gs = [x for x in groups_all if x != g]
            log(f'묶음 빼기: {g}')
            net, vl = train_one(D, A, P, tr, va, 100 + seed0, epochs, gs)
            mu2, al2 = predict(net, D, A, np.concatenate([va, te]))
            res['묶음 빼기'][g] = evaluate(P, mu2, al2) if target == 'count' else evaluate_tt(P, mu2, al2)
            res['묶음 빼기'][g]['검증NLL'] = vl
    json.dump(res, open(os.path.join(RES, f'{otag}_지표.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    lines = [f'=== {otag} ({res["made"]}) ===']
    for sp in ('검증 9~10월', '시험 11월') if target == 'count' else ():
        r = res['신경망 앙상블'][sp]
        lines.append(f'신경망 앙상블 | {sp}: MAE {r["MAE"]:.3f}, RMSE {r["RMSE"]:.3f}, 포아송 이탈도 {r["PoissonDev"]:.3f}, '
                     f'음이항 NLL {r["NB_NLL"]:.4f}, 80% 구간 포함 {r["80%구간_포함률"]:.3f}, 합 치우침 {r["total_bias%"]:+.1f}%, '
                     f'노선-밤 합 오차 {r["route_night_MAPE%"]:.1f}%, 망-시간 합 오차 {r["net_hour_MAPE%"]:.1f}%')
    if target == 'tt':
        for k in [k for k in res if k.startswith(('신경망', '기준'))]:
            for sp in ('검증 9~10월', '시험 11월'):
                r = res[k][sp]
                lines.append(f'{k} | {sp}: MAE {r["MAE_min"]:.3f}분, MAPE {r["MAPE%"]:.1f}%, 치우침 {r["bias%"]:+.1f}%, '
                             f'노선-시간 합 오차 {r["노선-시간 합 오차%"]:.1f}%' + (f', 80% 구간 포함 {r["80%구간_포함률"]:.3f}' if '80%구간_포함률' in r else ''))
    if '묶음 빼기' in res:
        for g, v in res['묶음 빼기'].items():
            r = v['시험 11월']
            lines.append(f'빼기 {g}: 검증 NLL {v["검증NLL"]:.4f}, 시험 ' + (f'이탈도 {r["PoissonDev"]:.3f}, 노선-밤 {r["route_night_MAPE%"]:.1f}%'
                                                                       if target == 'count' else f'MAPE {r["MAPE%"]:.1f}%'))
    open(os.path.join(RES, f'{otag}_지표.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    for l in lines:
        log(l)


if __name__ == '__main__':
    main()
