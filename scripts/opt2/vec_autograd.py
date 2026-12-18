# -*- coding: utf-8 -*-
"""자동미분 기울기로 시간표 다듬기 ('미분 가능한 정밀 시뮬레이터')

vec_grad.py와 같은 탐색 및 받아들이기 규칙을 쓰되 ① 기울기를 자동미분으로 잼:
  vec_grad: 움직이는 운행 D개를 ±0.5분씩 옮긴 2D개 후보를 평가하는 중앙 차분(어림, 폭 0.5분)
  여기   : PyTorch 평가기(vec_torch.TorchEval)로 J를 한 번 계산하고 역전파 → 모든 운행의 정확한 경로 기울기
② 선 탐색과 ③ 받아들이기(따로 뽑은 확인용 난수에서 공통 난수 대응 차이가 표준오차 × 2보다 크게 좋아야 받음)는 vec_joint 평가기(CuPy)
   그대로라서, 기울기 계산이 달라져도 받아들인 안이 정말 좋은지는 vec_grad와 같은 잣대로 판단한다.
수요 및 운행시간: OPT2_ODSFX(예: _dlnn 신경망 수요), 평가기 설정은 vec_joint와 같음.
사용: python vec_autograd.py <평일|휴일전날|he|wd> [시작 안=tt] [시간(시)=1] [난수 S=32]
결과: scen_v6_jointad<꼬리표>_<시작 안>_<밤>.json 및 holds_..., 기록 joint_ad<꼬리표>_<시작 안>_<밤>.txt
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time
import numpy as np
import torch
import vec_joint as vj
import vec_grad as vg
import opt_v6 as o
from vec_torch import TorchEval

TAU = float(os.environ.get('OPT2_TAU', '0'))      # >0이면 부드러운 갈아타기로 기울기(대리 목적식), 받아들이기는 그대로 정확한 J
TAG = os.environ.get('OPT2_TAG', '') + os.environ.get('OPT2_ODSFX', '') + (f'_tau{TAU:g}' if TAU > 0 else '')


def search_ad(vn, te, hours, S, seed=7, log=None, save=None):
    t0 = [R['t0'].copy() for R in vn.R]
    H = np.zeros(len(vn.hubs), dtype=np.int64)
    xs = vg.free_vars(vn); D = len(xs)
    m = np.zeros(D); v = np.zeros(D); tstep = 0

    def base_reference(noise):
        bt0 = [np.array(R['t0']) if (vj.GUARD_REF == 'start' or R['base_t0'] is None) else R['base_t0'] for R in vn.R]
        out = vg.batch_eval(vn, [bt0], [np.zeros_like(H)], noise, None, full=True)
        return [vj.to_np(x)[0] for x in out['per_w']]

    def new_noise(sn):
        nz = vn.make_noise(S, sn); vz = vn.make_noise(S, 10_000_000 + sn)
        return nz, [vj.fa(np.array([x])) for x in base_reference(nz)], vz, [vj.fa(np.array([x])) for x in base_reference(vz)]

    def shifted(base, delta):
        c = [a.copy() for a in base]
        for i, (k, j) in enumerate(xs):
            if delta[i] != 0.0:
                c[k][j] = round(c[k][j] + float(delta[i]), 2)
        return c

    def write(msg):
        print(msg, flush=True)
        if log:
            open(log, 'a', encoding='utf-8').write(msg + '\n')

    t_start = time.time(); it = 0; sn = seed * 1000; n_acc = n_rej = 0; last_acc = 0; t_grad = 0.0
    noise, bref, vnoise, vbref = new_noise(sn)
    write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} {vn.nt} 시작 안 {vn.start} | 자동미분 기울기(Adam)+선 탐색 | 움직이는 운행 {D}개, "
          f"난수 S {S}(+확인 {S}), {hours}시간, 수요 {os.environ.get('OPT2_ODSFX', '') or '8~10월(기본)'}, 부드럽게 τ {TAU:g}분")

    def report(tag):
        cur = vg.batch_eval(vn, [t0], [H], noise, bref, full=True)
        f = lambda key: float(vj.to_np(cur[key])[0])
        el = max(time.time() - t_start, 1e-9)
        write(f"{tag} it {it} {el:.0f}s J {f('J'):.1f} stop {f('J_stop'):.1f} xfer {f('x_cost'):.1f} hold {f('hold_cost'):.1f} "
              f"crowd {f('crowd'):.1f} even {f('even'):.1f} pen {f('pen'):.1f} guard {f('guard'):.1f} xwait {f('x_wait'):.2f} "
              f"받음 {n_acc} 확인탈락 {n_rej}, 기울기 계산 누적 {t_grad:.0f}s")
    report('start')
    last_save = time.time()
    while time.time() - t_start < hours * 3600:
        it += 1
        tg = time.time()
        nz_t = te.noise(noise)
        bref_t = [torch.as_tensor(vj.to_np(b), device=te.dev, dtype=te.dt) for b in bref]
        J0, g = te.grad(t0, H, nz_t, bref_t, xs)
        t_grad += time.time() - tg
        tstep += 1
        m = vg.B1 * m + (1 - vg.B1) * g; v = vg.B2 * v + (1 - vg.B2) * g * g
        d = (m / (1 - vg.B1 ** tstep)) / (np.sqrt(v / (1 - vg.B2 ** tstep)) + vg.EPS)
        dirs = [x / max(np.abs(x).max(), 1e-12) for x in (d, g) if np.abs(x).max() > 0]
        lc = [shifted(t0, -st * dr) for dr in dirs for st in vg.STEPS]
        lo = vg.batch_eval(vn, lc, [H] * len(lc), noise, bref)
        J0c = float(vg.batch_eval(vn, [t0], [H], noise, bref)['J'][0])
        thr = max(1e-6, vj.MIN_GAIN * abs(J0c))
        order = [int(b) for b in np.argsort(lo['J'])[:vg.TOPK] if lo['J'][b] < J0c - thr]
        if order:
            vo = vg.batch_eval(vn, [t0] + [lc[b] for b in order], [H] * (len(order) + 1), vnoise, vbref)
            best, best_m = None, 0.0
            for q, b in enumerate(order):
                mm, se = vg.paired(vo, q + 1, 0)
                if mm < -max(vj.Z_VAL * se, thr) and mm < best_m:
                    best, best_m = b, mm
            if best is not None:
                t0 = lc[best]; n_acc += 1; last_acc = it
            else:
                n_rej += 1
        else:
            n_rej += 1
        sn += 1; noise, bref, vnoise, vbref = new_noise(sn)
        if it % vg.REFRESH == 0:
            report('re')
        if save and time.time() - last_save > 600:
            save(t0, H); last_save = time.time()
        if it - last_acc >= vg.STALL:
            write(f'자동미분 경사하강 {vg.STALL}걸음 동안 받은 것이 없어 끝냄')
            break
    report('end')
    if save:
        save(t0, H)
    nb = max(S * 4, 64)
    big = vn.make_noise(nb, 999)
    st0 = [R['t0'].copy() for R in vn.R]
    fin = vg.batch_eval(vn, [st0, t0], [np.zeros_like(H), H], big, None)
    m1, s1 = vg.paired(fin, 1, 0)
    write(f"final(난수 {nb}벌, 보호 벌점 뺌) J 시작 {fin['J'][0]:.1f} / 결과 {fin['J'][1]:.1f} | 시작 대비(공통 난수 대응) {m1:+.1f}±{s1:.1f}")
    return t0, H


if __name__ == '__main__':
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = sys.argv[2] if len(sys.argv) > 2 else 'tt'
    hours = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    S = int(sys.argv[4]) if len(sys.argv) > 4 else 32
    cp = vj.use_gpu()
    print('GPU', torch.cuda.get_device_name(0), flush=True)
    vn = vj.VecNet(nt, start)
    te = TorchEval(vn, 'cuda', torch.float32, tau=TAU)
    L = opt2cfg.LOGS
    log = os.path.join(L, f'joint_ad{TAG}_{start}_{nt}.txt')

    def save(t0, H):
        scen = {}
        for k, R in enumerate(vn.R):
            scen[R['rt']] = [[int(s), float(t)] for s, t in sorted(zip(R['s0'], t0[k]), key=lambda x: x[1])]
        json.dump(scen, open(os.path.join(o.D, f'scen_v6_jointad{TAG}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        json.dump({'hubs': [[vn.rts[kb], ib, int(h)] for (kb, ib), h in zip(vn.hubs, H)], 'theta': vj.THETA, 'method': 'autograd'},
                  open(os.path.join(o.D, f'holds_jointad{TAG}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    search_ad(vn, te, hours, S, log=log, save=save)
