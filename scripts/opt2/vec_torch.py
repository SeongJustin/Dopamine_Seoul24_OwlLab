# -*- coding: utf-8 -*-
"""미분 가능한 묶음 평가기: vec_joint.VecNet.evaluate를 PyTorch로 옮김(자동미분)
vec_joint(NumPy/CuPy)와 같은 셈을 torch 연산으로 다시 썼다. 정렬, 색인 및 최대/최소는 그 자리 순서를 고정한 채 미분되므로
(구간마다 매끄러운 함수의 경로 미분), 운행 출발 시각과 거점 기다리기 H에 대한 기울기를 한 번의 역전파로 정확히 잰다.
  vec_grad: 움직이는 운행 D개마다 ±0.5분 옮긴 후보 2D개를 평가하는 중앙 차분 → 이 모듈은 평가 1번 + 역전파 1번
시간대 칸 바꿈(구간 시간 표의 시간대) 같은 계단 부분은 미분이 0이다(그 부분은 같은 평가로 받아들이기를 확인).
검증: python vec_torch.py check <평일|휴일전날>  → NumPy 평가와 J가 같은지, 자동미분 기울기와 차분 기울기가 같은지
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import torch
import vec_joint as vj


class TorchEval:
    def __init__(self, vn, device='cuda', dtype=torch.float32, tau=0.0):
        self.vn, self.dev, self.dt = vn, device, dtype
        self.tau = float(tau)          # >0이면 갈아타기 '다음 차'를 부드럽게(도착 시각 흔들림 τ분 가정): 기울기용 대리 목적식
        f = lambda a: torch.as_tensor(np.asarray(vj.to_np(a), dtype=np.float64), device=device, dtype=dtype)
        i = lambda a: torch.as_tensor(np.asarray(vj.to_np(a)).astype(np.int64), device=device)
        self.R = []
        for R in vn.R:
            d = dict(R)
            for k in ('med', 'sd', 'segA', 'segB', 'dens', 'bfirst', 'blast', 'load', 'P_od') + (('dens_w',) if 'dens_w' in R else ()):   # 정류소 안전 무게(stop_safety_w)
                d[k] = f(R[k])
            for k in ('steps_at', 'stop'):
                d[k] = i(R[k])
            self.R.append(d)
        self.links = {}
        for key, L in vn.links.items():
            self.links[key] = {'ia': i(L['ia']), 'ib': i(L['ib']), 'walk': f(L['walk']), 'F': f(L['F'])}
        self.hubs = list(vn.hubs)
        self.hub_in = [[(ka, i(ias), f(wks), f(Fr)) for ka, ias, wks, Fr in grp] for grp in vn.hub_in]
        self.ext = [{'kb': E['kb'], 'ib': i(E['ib']), 'x': f(E['x']), 'F': f(E['F'])} for E in vn.ext]
        self.ff_total = vn.ff_total
        self._al = {}

    # 작은 도구
    def hidx(self, t):
        return torch.clamp(torch.floor(t / 60.0).long() + 1, 0, 6)

    @staticmethod
    def tal(a, idx, dim):
        return torch.take_along_dim(a, idx, dim=dim)

    def cx(self, w):
        w = torch.clamp(w, max=vj.X_CAP)
        return torch.where(w <= vj.X_FREE, w, vj.X_FREE + vj.TAU_X * (torch.exp((w - vj.X_FREE) / vj.TAU_X) - 1.0))

    def cb(self, d):
        return vj.W_ONB * torch.where(d <= vj.B_FREE, d, vj.B_FREE + vj.TAU_B * (torch.exp((d - vj.B_FREE) / vj.TAU_B) - 1.0))

    def noise(self, nz):
        f = lambda a: torch.as_tensor(np.asarray(vj.to_np(a), dtype=np.float64), device=self.dev, dtype=self.dt)
        return [(f(a), f(b), f(c)) for a, b, c in nz]

    # 계산(vec_joint와 같은 순서)
    def times_at(self, k, Tarr, stops):
        R = self.R[k]
        st = stops if torch.is_tensor(stops) else torch.as_tensor(np.asarray(stops), device=self.dev)
        idx = R['steps_at'][:, st]                                                   # [n, L]
        shp = Tarr.shape[:-1] + (idx.shape[-1],)
        return self.tal(Tarr, idx.reshape((1,) * (Tarr.dim() - 2) + idx.shape).expand(shp), Tarr.dim() - 1)

    def plan(self, k, t0):
        R = self.R[k]; N = R['N']; C, n = t0.shape
        Ts, segs, hrs = [], [], []
        t = t0; stop = R['stop']
        for s in range(N + 1):
            Ts.append(t)
            if s < N:
                h = self.hidx(t); hrs.append(h)
                d = R['med'][stop[:, s][None, :].expand(C, n), h]
                segs.append(d); t = t + d
        return torch.stack(Ts, -1), torch.stack(segs, -1), torch.stack(hrs, -1)

    def plan_terms(self, k, T, segT):
        R = self.R[k]; N = R['N']; C, n, _ = T.shape
        Pp = self.times_at(k, T, torch.arange(N, device=self.dev))
        order = torch.argsort(Pp, dim=1)
        Ps = self.tal(Pp, order, 1)
        prev = torch.cat([torch.full_like(Ps[:, :1], -1e9), Ps[:, :-1]], 1)
        a = R['segA'][None, None]; b = R['segB'][None, None]; dn = R['dens'][None, None]
        t = Ps[..., None]; pv = prev[..., None]
        u = torch.maximum(a, pv); v = torch.minimum(b, t)
        col_s = torch.where((v > u) & (dn > 0), dn * (v - u), torch.zeros((), device=self.dev, dtype=self.dt)).sum(-1)
        col = self.tal(col_s, torch.argsort(order, dim=1), 1)
        al = (col[..., :, None] * R['P_od'][None, None]).sum(-2)
        st = R['stop'][None, :, :N].expand(C, n, N)
        step0 = (torch.arange(N, device=self.dev) > 0).to(self.dt)
        load = torch.cumsum(self.tal(col, st, 2) - self.tal(al, st, 2) * step0, 2)
        crowd = (torch.clamp(load - vj.CAP, min=0.0) * segT).sum((1, 2))
        crush = (torch.clamp(load - vj.CRUSH, min=0.0) * segT).sum((1, 2))
        maxload = load.amax((1, 2))
        if n >= 3:
            h = Ps[:, 1:] - Ps[:, :-1]
            dlt = h[:, 1:] - h[:, :-1]
            tm = Ps[:, 1:-1][..., None]
            dmid = torch.where((tm >= a) & (tm < b), dn, torch.zeros((), device=self.dev, dtype=self.dt)).sum(-1)
            even = (dmid * dlt ** 2 / 4.0).sum((1, 2))
        else:
            even = torch.zeros(C, device=self.dev, dtype=self.dt)
        self._al[k] = al
        return crowd, crush, maxload, even

    def realize(self, k, T, segT, hr, noise):
        R = self.R[k]; vf, Z, eps = noise[k]
        sd = R['sd'][R['stop'][None, :, :-1], hr]
        seg = segT[:, None] * vf[None, :, :, None] * torch.exp(sd[:, None] * Z[None])
        cs = torch.cumsum(seg, -1)
        return torch.cat([torch.zeros_like(cs[..., :1]), cs], -1) + T[:, None, :, :1] + eps[None, :, :, None]

    def stop_waits(self, k, Tr):
        R = self.R[k]; N = R['N']; C, S, n, _ = Tr.shape
        P = self.tal(Tr, R['steps_at'][None, None].expand(C, S, n, N), 3)
        P = torch.sort(torch.movedim(P, 2, 3), dim=-1).values
        prev = torch.cat([torch.full_like(P[..., :1], -1e9), P[..., :-1]], -1)
        last = P[..., -1:]
        P20 = P - 20.0
        z = torch.zeros((), device=self.dev, dtype=self.dt)
        wait = torch.zeros((C, S), device=self.dev, dtype=self.dt); over = torch.zeros_like(wait); strand = torch.zeros_like(wait)
        for q in R['qs']:
            a = R['segA'][:, q][None, None, :, None]; b = R['segB'][:, q][None, None, :, None]; dn = R['dens'][:, q][None, None, :, None]
            dw = R['dens_w'][:, q][None, None, :, None] if 'dens_w' in R else dn       # 안전 무게(stop_safety_w, vec_joint와 같음)
            u = torch.maximum(a, prev); v = torch.minimum(b, P)
            ok = (v > u) & (dn > 0)
            wait = wait + torch.where(ok, dw * (v - u) * (2.0 * P - u - v) * 0.5, z).sum((2, 3))
            v2 = torch.minimum(v, P20)
            over = over + torch.where(ok & (v2 > u), dw * (v2 - u), z).sum((2, 3))
            us = torch.maximum(a, last)
            strand = strand + torch.where((b > us) & (dn > 0), dn * (b - us), z).sum((2, 3))
        return wait, over, strand

    def xmass(self, ka, ias, Fr, plan_a):
        hp = self.hidx(self.times_at(ka, plan_a, ias))                               # [C, n_a, L]
        Fl = Fr[torch.arange(len(ias), device=self.dev)[None, None, :], hp]
        oh = (hp[..., None] == torch.arange(7, device=self.dev)).to(self.dt)
        if vj.XMASS == 'alight' and ka in self._al:
            w = torch.clamp(self._al[ka][:, :, ias], min=0.0)
            den = (w[..., None] * oh).sum(1)
            cnt = oh.sum(1)
            d_run = self.tal(den, torch.movedim(hp, 1, 2), 2).transpose(1, 2)
            c_run = self.tal(cnt, torch.movedim(hp, 1, 2), 2).transpose(1, 2)
            share = torch.where(d_run > 1e-6, w / torch.clamp(d_run, min=1e-6), 1.0 / torch.clamp(c_run, min=1.0))
            return Fl * share
        cnt = oh.sum(1)
        return Fl / torch.clamp(self.tal(cnt, torch.movedim(hp, 1, 2), 2).transpose(1, 2), min=1)

    def evaluate(self, t0s, H, noise, base_ref=None, lam=None):
        dev, dt = self.dev, self.dt
        C = t0s[0].shape[0]
        z = torch.zeros((), device=dev, dtype=dt)
        pen = torch.zeros(C, device=dev, dtype=dt); plans, Trs = [], []
        self._al = {}
        crowd = torch.zeros_like(pen); crush = torch.zeros_like(pen); even = torch.zeros_like(pen); maxload = torch.zeros_like(pen)
        for k, R in enumerate(self.R):
            T, segT, hr = self.plan(k, t0s[k])
            cr_k, cu_k, ml_k, ev_k = self.plan_terms(k, T, segT)
            crowd = crowd + cr_k; crush = crush + cu_k; even = even + ev_k; maxload = torch.maximum(maxload, ml_k)
            Pp = self.times_at(k, T, torch.arange(R['N'], device=dev))
            f = Pp.amin(1); l = Pp.amax(1)
            bf, bl = R['bfirst'], R['blast']; m = ~torch.isnan(bf)
            dev_f = torch.where(m, torch.abs(f - torch.nan_to_num(bf)), z)
            dl = l - torch.nan_to_num(bl)
            dev_l = torch.where(m, torch.clamp(dl - vj.TOL_LAST - 0.01, min=0.0) + torch.clamp(-dl - 0.01, min=0.0), z)
            pen = pen + vj.WSPAN * (torch.clamp(dev_f - 0.01, min=0.0) + dev_l).sum(1)
            plans.append(T)
            Trs.append(self.realize(k, T, segT, hr, noise))
        S = Trs[0].shape[1]
        hold_cost = torch.zeros((C, S), device=dev, dtype=dt); hold_min = torch.zeros_like(hold_cost)
        dep_extra = {}
        if H is not None:
            hour_var = H.dim() == 3                                                # [C, 거점, 7시간] = 시간대마다 다른 기다림(학습한 정책용)
            for h_i, (kb, ib) in enumerate(self.hubs):
                Hh = H[:, h_i].to(dt)
                if float(Hh.max()) <= 0:
                    continue
                d = self.times_at(kb, Trs[kb], torch.as_tensor([ib], device=dev))[..., 0]   # [C, S, n_b]
                if hour_var:
                    Hd = torch.take_along_dim(Hh[:, None, :].expand(-1, d.shape[1], -1), self.hidx(d), dim=2)
                else:
                    Hd = Hh[:, None, None].expand_as(d)
                if lam is not None:
                    # (hold_rl2 --state) 상황 반응형 기다리기. 늦은 앞 차 손님을 기다리는 것은
                    # 갈아탈 손님 x (다음 차까지 남은 시간 - 늦은 시간) >= lam[거점, 시간대] x 차 안 승객 x 늦은 시간 일 때만.
                    # lam=None이면 이 조건 없이 H 및 theta만 봄. lam=0이면 (남은 시간 - 늦은 시간)을 0 아래로 자르므로(clamp) 조건이 늘 참이라 결과가 같음
                    Ld = torch.take_along_dim(lam[:, h_i].to(dt)[:, None, :].expand(-1, d.shape[1], -1), self.hidx(d), dim=2)
                    ds, order = torch.sort(d, dim=-1)
                    gap = torch.empty_like(d).scatter_(-1, order, torch.cat([ds[..., 1:], ds[..., -1:] + vj.X_CAP], -1) - ds)
                    cmul = (Ld * self.R[kb]['load'][ib][self.hidx(d)])[..., None, None]     # [C, S, n_b, 1, 1]
                need = torch.zeros_like(d)
                for ka, ias, wks, Fr in self.hub_in[h_i]:
                    x = self.times_at(ka, Trs[ka], ias) + wks[None, None, None, :]
                    mass = self.xmass(ka, ias, Fr, plans[ka])
                    dl = x[:, :, None] - d[:, :, :, None, None]
                    okh = (dl > 0) & (dl <= Hd[..., None, None]) & (mass[:, None, None] >= vj.THETA)
                    if lam is not None:
                        okh = okh & (mass[:, None, None] * torch.clamp(gap[..., None, None] - dl, min=0.0) >= cmul * dl)
                    need = torch.maximum(need, torch.where(okh, dl + 0.3, z).amax((-1, -2)))
                need = torch.minimum(need, Hd)
                if float(need.max()) <= 0:
                    continue
                Rb = self.R[kb]
                ar = torch.arange(Rb['N'] + 1, device=dev)[None, :]
                after = (ar > Rb['steps_at'][:, ib][:, None]).to(dt)
                at_hub = (ar == Rb['steps_at'][:, ib][:, None]).to(dt)
                Trs[kb] = Trs[kb] + need[..., None] * after[None, None]
                add = need[..., None] * at_hub[None, None]
                dep_extra[kb] = dep_extra[kb] + add if kb in dep_extra else add
                ld = Rb['load'][ib][self.hidx(d)]
                hold_cost = hold_cost + (ld * self.cb(need)).sum(-1)
                hold_min = hold_min + need.sum(-1)
        J = torch.zeros((C, S), device=dev, dtype=dt); per_w = []
        for k, R in enumerate(self.R):
            wait, over, strand = self.stop_waits(k, Trs[k])
            J = J + wait + vj.W20 * over * 20.0 + vj.W_STRAND * strand
            per_w.append((wait / max(R['pax'], 1e-9)).mean(1))
        xcost = torch.zeros((C, S), device=dev, dtype=dt); xw = torch.zeros_like(xcost); xm = torch.zeros(C, device=dev, dtype=dt)
        x10 = torch.zeros_like(xcost)
        for (ka, kb), Lk in self.links.items():
            ia, ib = Lk['ia'], Lk['ib']
            A = self.times_at(ka, Trs[ka], ia)
            Tb = Trs[kb] + dep_extra[kb] if kb in dep_extra else Trs[kb]
            Bs = torch.sort(self.times_at(kb, Tb, ib), dim=2).values
            x = A + Lk['walk'][None, None, None, :]
            mass = self.xmass(ka, ia, Lk['F'], plans[ka])
            if self.tau > 0:
                # 부드러운 '다음 차': 차 k가 손님 뒤에 떠날 확률 s_k = σ((B_k − x)/τ), 첫 차일 확률 p_k = s_k Π_{j<k}(1 − s_j)
                dB = Bs[:, :, None, :, :] - x[:, :, :, None, :]                     # [C,S,n_a,n_b,L]
                sk = torch.sigmoid(dB / self.tau)
                notb = torch.cumprod(torch.cat([torch.ones_like(sk[:, :, :, :1]), 1 - sk[:, :, :, :-1]], 3), 3)
                pk = sk * notb
                pnone = notb[:, :, :, -1] * (1 - sk[:, :, :, -1])
                wk = torch.clamp(dB, min=0.0)
                w = (pk * wk).sum(3) + pnone * vj.X_CAP
                cxw = (pk * self.cx(wk)).sum(3) + pnone * self.cx(torch.full_like(x, vj.X_CAP))
                xcost = xcost + (mass[:, None] * cxw).sum((2, 3))
            else:
                idx = (Bs[:, :, None, :, :] < x[:, :, :, None, :]).sum(3)
                nb = Bs.shape[2]
                nxt = self.tal(Bs, torch.clamp(idx, max=nb - 1), 2)
                w = torch.where(idx < nb, nxt - x, torch.full_like(x, vj.X_CAP))
                xcost = xcost + (mass[:, None] * self.cx(w)).sum((2, 3))
            xw = xw + (mass[:, None] * w).sum((2, 3)); x10 = x10 + (mass[:, None] * (w > 10).to(dt)).sum((2, 3))
            xm = xm + mass.sum((1, 2))
        ffc = torch.zeros((C, S), device=dev, dtype=dt); ffw = torch.zeros_like(ffc)
        for E in self.ext:
            kb = E['kb']
            Tb = Trs[kb] + dep_extra[kb] if kb in dep_extra else Trs[kb]
            Bs = torch.sort(self.times_at(kb, Tb, E['ib']), dim=2).values
            x = E['x'][None, None].expand((C, S) + tuple(E['x'].shape))
            idx = (Bs[:, :, None, :, :] < x[:, :, :, None, :]).sum(3)
            nb = Bs.shape[2]
            nxt = self.tal(Bs, torch.clamp(idx, max=nb - 1), 2)
            w = torch.where(idx < nb, nxt - x, torch.full_like(x, vj.X_CAP))
            ffc = ffc + (E['F'][None, None] * self.cx(w)).sum((2, 3))
            ffw = ffw + (E['F'][None, None] * w).sum((2, 3))
        xcost = xcost + vj.FF_W * ffc
        guard = torch.zeros(C, device=dev, dtype=dt)
        if base_ref is not None:
            for k in range(len(self.R)):
                guard = guard + vj.W_GUARD * torch.clamp(per_w[k] - base_ref[k] - vj.GUARD_TOL, min=0.0)
        Js = J + xcost + hold_cost
        Jdet = pen + guard + vj.WCAP * crowd + vj.WCRUSH * crush + vj.W_EVEN * even
        Jt = Js.mean(1) + Jdet
        return {'J': Jt, 'J_stop': J.mean(1), 'x_cost': xcost.mean(1), 'hold_cost': hold_cost.mean(1), 'hold_min': hold_min.mean(1),
                'pen': pen, 'guard': guard, 'x_wait': xw.mean(1) / torch.clamp(xm, min=1e-9), 'crowd': crowd, 'crush': crush,
                'even': even, 'maxload': maxload, 'Js': Js, 'Jdet': Jdet, 'per_w': per_w}

    def grad(self, t0, H, nz, bref, xs):
        """J의 기울기(움직이는 운행 xs의 출발 시각): 자동미분 한 번. t0: 노선별 numpy [n], H: numpy [hubs]"""
        dev, dt = self.dev, self.dt
        delta = torch.zeros(len(xs), device=dev, dtype=dt, requires_grad=True)
        base = [torch.as_tensor(np.asarray(a, np.float64)[None, :], device=dev, dtype=dt) for a in t0]
        by_k = {}
        for i, (k, j) in enumerate(xs):
            by_k.setdefault(k, []).append((i, j))
        t0s = []
        for k, b in enumerate(base):
            if k in by_k:
                ii = torch.as_tensor([i for i, _ in by_k[k]], device=dev); jj = torch.as_tensor([j for _, j in by_k[k]], device=dev)
                add = torch.zeros_like(b).index_add(1, jj, delta[ii][None, :])
                t0s.append(b + add)
            else:
                t0s.append(b)
        Ht = torch.as_tensor(np.asarray(H, np.float64)[None, :], device=dev, dtype=dt)
        out = self.evaluate(t0s, Ht, nz, bref)
        out['J'][0].backward()
        return float(out['J'][0].detach()), delta.grad.detach().double().cpu().numpy()


def check(nt):
    """NumPy 평가(vec_joint, float64)와 이 모듈(torch float64 CPU)이 같은 J를 내는지, 자동미분 = 차분 기울기인지"""
    import vec_grad as vg
    vn = vj.VecNet(nt, 'tt')
    te = TorchEval(vn, 'cpu', torch.float64)
    nz = vn.make_noise(4, 1)
    t0 = [R['t0'].copy() for R in vn.R]
    t1 = [a.copy() for a in t0]
    xs = vg.free_vars(vn)
    rng = np.random.default_rng(0)
    for (k, j) in [xs[q] for q in rng.choice(len(xs), min(40, len(xs)), replace=False)]:
        t1[k][j] += rng.uniform(-3, 3)
    H = np.zeros(len(vn.hubs)); H1 = np.full(len(vn.hubs), 4.0)
    t_np = time.time()
    out = vn.evaluate([np.stack([a, b]) for a, b in zip(t0, t1)], np.stack([H, H1]), nz, None)
    t_np = time.time() - t_np
    t_t = time.time()
    tout = te.evaluate([torch.as_tensor(np.stack([a, b])) for a, b in zip(t0, t1)], torch.as_tensor(np.stack([H, H1])), te.noise(nz), None)
    t_t = time.time() - t_t
    for key in ('J', 'J_stop', 'x_cost', 'hold_cost', 'crowd', 'even', 'pen'):
        a = np.asarray(out[key], float); b = tout[key].detach().numpy()
        print(f'{key}: numpy {a}, torch {b}, 최대 차 {np.abs(a - b).max():.3e}', flush=True)
    print(f'평가 시간: numpy {t_np:.2f}초, torch {t_t:.2f}초', flush=True)
    # 기울기: 자동미분 vs 중앙 차분(같은 난수, 폭 1e-4분)
    J0, g = te.grad(t1, H1, te.noise(nz), None, xs)
    pick = rng.choice(len(xs), 12, replace=False)
    for q in pick:
        k, j = xs[q]
        res = []
        for s in (+1, -1):
            tt = [a.copy() for a in t1]; tt[k][j] += s * 1e-4
            res.append(float(np.asarray(vn.evaluate([a[None, :] for a in tt], H1[None, :], nz, None)['J'])[0]))
        fd = (res[0] - res[1]) / 2e-4
        print(f'운행 {vn.R[k]["rt"]}#{j}: 자동미분 {g[q]:+.5f}, 차분 {fd:+.5f}, 차 {abs(g[q] - fd):.2e}', flush=True)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'check':
        nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[2] if len(sys.argv) > 2 else 'wd', sys.argv[2] if len(sys.argv) > 2 else '평일')
        check(nt)
