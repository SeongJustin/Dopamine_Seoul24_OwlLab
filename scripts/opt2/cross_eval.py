# -*- coding: utf-8 -*-
"""수요 예측이 시간표를 좋게 만드는지: 여러 시간표를 '11월 실제 수요'로 공통 난수에서 비교

같은 탐색법 및 같은 시간으로 (a) 8~10월 평균 수요(dlcm)와 (b) 신경망 예측 수요(dlnn)로 각각 시간표를 다듬은 뒤,
정답인 11월 실제 수요(dlact, OPT2_ODSFX=_dlact)로 공통 난수 S벌에서 J를 재어 공통 난수 대응 차이로 비교한다.
사용: python cross_eval.py <평일|휴일전날|he|wd> <안1,안2,...> [S=256]   (안 이름 = scen_v6_<안>_<밤>.json의 <안>)
출력: <OPT2_LOGS>/cross_eval_<밤>.txt
"""
import os, sys
os.environ.setdefault('OPT2_ODSFX', '_dlact')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import time
import numpy as np
import vec_joint as vj
import vec_grad as vg


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    plans = sys.argv[2].split(',')
    S = int(sys.argv[3]) if len(sys.argv) > 3 else 256
    if os.environ.get('OPT2_CPU') != '1':
        vj.use_gpu()
    out = {}
    L = os.path.join(opt2cfg.LOGS, f'cross_eval_{nt}.txt')
    w = open(L, 'a', encoding='utf-8')

    def say(s):
        print(s, flush=True); w.write(s + '\n'); w.flush()
    say(f'=== {time.strftime("%Y-%m-%d %H:%M")} {nt}, 평가 수요 {os.environ["OPT2_ODSFX"]}, 난수 {S}벌, 안 {plans}')
    for p in plans:
        vn = vj.VecNet(nt, p)
        t0 = [R['t0'].copy() for R in vn.R]
        Js = []
        for b in range(0, S, 32):
            nz = vn.make_noise(32, 777_000 + b)
            r = vg.batch_eval(vn, [t0], [np.zeros(len(vn.hubs), dtype=np.int64)], nz, None)
            Js.append(r['Js'][0] + r['Jdet'][0])
        out[p] = np.concatenate(Js)
        say(f'  {p}: J 평균 {out[p].mean():,.1f}')
    base = plans[0]
    for p in plans[1:]:
        d = out[p] - out[base]
        say(f'  {p} − {base}: {d.mean():+,.1f} ± {d.std(ddof=1) / np.sqrt(len(d)):.1f} (음수 = {p}가 11월 실제 수요에서 더 좋음)')
    for i, a in enumerate(plans[1:]):
        for b_ in plans[i + 2:]:
            d = out[b_] - out[a]
            say(f'  {b_} − {a}: {d.mean():+,.1f} ± {d.std(ddof=1) / np.sqrt(len(d)):.1f}')


if __name__ == '__main__':
    main()
