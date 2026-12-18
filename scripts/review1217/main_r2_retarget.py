# -*- coding: utf-8 -*-
"""새 노선 R2 v2(+10대 최종 안)의 효과를 '누구에게 생기는가'로 나눔.

R2 이득(주간 일반화 시간 −2.30%)의 86%는 지금 N버스로 갈 수 없는 이동(갈 수 없으면 120분 상한)에서 나오므로,
효과를 대상별(지금 N버스 승객, 새로 이어지는 이동)로 나눠 셈.

여기서 재는 것(기본 설정 = 본 계산과 같음, 평가기 rr_net, 배율 calib.json, 안 decide_final.json "10"):
  - 지금도 N버스로 가는 OD(현행 망 BS1 ≥ 0)의 일반화 시간 변화율(대중교통 몫 T 무게)        → 지금 승객에 탄력성
  - 새로 이어지는 OD(현행 ×, 계획 ○)의 대중교통 이동(T)과 차 및 택시 이동(C)의 수와 일반화 시간 변화율 → 그 OD의 대중교통 이동에 탄력성
  - 견줌: 새로 이어지는 OD의 대중교통 몫이 지금 N버스로 가는 OD의 몫만큼 오른다고 볼 때 옮겨 오는 이동
  - metrics.csv의 newconn(T + 0.1×C, 배율)과 같은 값이 나오는지 맞춰 봄
나오는 것: 04_실행파일_메모/결과메모/검토반영_20261217/R2_대상맞춤.json, 02_가공데이터/2단계_노선재설계/out/eval5_op_p2/r2_target.json(share_bridge.py가 읽음)
예산 +10, +20, +40대(decide_final.json)
사용: python scripts/review1217/main_r2_retarget.py   (몇 분)
"""
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
os.environ.update({'RR_POP': 'v2', 'RR_PTS': 'pop', 'RR_EVAL_TAG': 'op_p2',
                   'OPT2_DATA': os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'),
                   'OPT2_LOGS': os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')})
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'rr'))
sys.argv = [sys.argv[0], 'none']
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import rr_eval5_sens as S  # noqa: E402

OUT = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '검토반영_20261217')
os.makedirs(OUT, exist_ok=True)


def one(NS, byc, P):
    add = [(byc[c], int(n)) for c, n in P['add']]
    res = {}
    for nt in S.NIGHTS:
        N = NS[nt]; d = N.data; K = d.K
        e0, _, _ = S.detail_eval(N, N.n0, [])
        nc = np.array([P['n_cur'][x] for x in N.names], float)
        e1, b1, k0 = S.detail_eval(N, nc, add)
        sc = N.s / (K * K)
        wT = (d.od_T * sc)[:, None, None]
        wC = (d.od_C * sc)[:, None, None]
        wW = (d.od_w * sc)[:, None, None]
        bus0 = e0['BS1'] >= 0; bus1 = e1['BS1'] >= 0
        PC0 = e0['PC'].astype(np.float64); PC1 = e1['PC'].astype(np.float64)
        srv = bus0 & bus1; new = ~bus0 & bus1; lost = bus0 & ~bus1
        one_ = np.ones_like(bus0)
        S_ = lambda w, m: float((w * m).sum())
        G_ = lambda w, m: float((w * (PC0 - PC1) * m).sum())
        V_ = lambda w, m: float((w * PC0 * m).sum())
        r = {'scale_s': N.s, 'alpha': d.alpha,
             'newconn_W': S_(wW, new), 'newconn_T': S_(wT, new), 'newconn_C': S_(wC, new), 'lostconn_W': S_(wW, lost),
             'served_T': S_(wT, bus0), 'served_C': S_(wC, bus0), 'all_T': S_(wT, one_), 'all_C': S_(wC, one_),
             'gain_W': G_(wW, one_), 'gain_W_new': G_(wW, new), 'gain_W_srv': G_(wW, srv), 'V0_W': V_(wW, one_),
             'gain_T_srv': G_(wT, srv), 'V0_T_srv': V_(wT, srv), 'gain_T_new': G_(wT, new), 'V0_T_new': V_(wT, new),
             'PC0_new_T': V_(wT, new) / max(S_(wT, new), 1e-9), 'PC1_new_T': float((wT * PC1 * new).sum()) / max(S_(wT, new), 1e-9),
             'newroute_board': float(b1[k0:].sum() * N.s) if add else 0.0}
        r['pct_srv_T'] = r['gain_T_srv'] / r['V0_T_srv'] * 100
        r['pct_new_T'] = r['gain_T_new'] / r['V0_T_new'] * 100 if r['V0_T_new'] else 0.0
        r['share_gain_new'] = r['gain_W_new'] / r['gain_W'] if r['gain_W'] else 0.0
        r['gain_pct_W'] = r['gain_W'] / r['V0_W'] * 100
        r['tshare_served'] = r['served_T'] / (r['served_T'] + r['served_C'])
        r['tshare_new_now'] = r['newconn_T'] / (r['newconn_T'] + r['newconn_C']) if r['newconn_T'] + r['newconn_C'] else 0.0
        r['cross_shift'] = (r['tshare_served'] - r['tshare_new_now']) * (r['newconn_T'] + r['newconn_C'])
        res[nt] = r
    wk = lambda k: sum(w * res[nt][k] for nt, w in S.NIGHTS.items()) / sum(S.NIGHTS.values())
    res['wk'] = {k: wk(k) for k in res['평일'] if isinstance(res['평일'][k], float)}
    res['plan'] = P['add']
    return res


def main():
    t0 = time.time()
    NS, info = S.setup('base')
    pool, byc, F = S.main_inputs()
    dec = json.load(open(os.path.join(S.D['sens'], 'decide_final.json'), encoding='utf-8'))
    m = pd.read_csv(os.path.join(S.ev.OUT, 'metrics.csv'), encoding='utf-8-sig')
    out = {'made': time.strftime('%Y-%m-%d %H:%M'), 'code': 'scripts/review1217/main_r2_retarget.py',
           'note': '기본 설정(본 계산), decide_final.json 안, T = 대중교통 이동, C = 차 및 택시 이동(실제 수, α 무게 없음), 배율 calib.json, 01~03시 하룻밤',
           'budgets': {}}
    for B in ('10', '20', '40'):
        res = one(NS, byc, dec[B])
        mm = m[(m.setting == 'base') & (m.plan == 'final') & (m.budget == float(B))].iloc[0]
        res['check_metrics'] = {'newconn_평일': float(mm['newconn_평일']), 'newconn_휴일전날': float(mm['newconn_휴일전날']),
                                'gain_pct': float(mm['gain_pct']), 'share_newconn': float(mm['share_newconn'])}
        out['budgets'][B] = res
        w = res['wk']
        print(f"+{B}대 {res['plan']}: newconn W {w['newconn_W']:.1f}(metrics 평일 {mm['newconn_평일']}, 휴일전날 {mm['newconn_휴일전날']}) "
              f"T {res['평일']['newconn_T']:.1f}/{res['휴일전날']['newconn_T']:.1f}, C {w['newconn_C']:.0f}, 지금 이어진 OD 일반화 시간 −{w['pct_srv_T']:.3f}%, "
              f"새로 이어지는 OD −{w['pct_new_T']:.1f}%(120 → {w['PC1_new_T']:.1f}분), 이득 중 새 연결 {w['share_gain_new']:.3f}(metrics {mm['share_newconn']:.3f}), "
              f"gain {w['gain_pct_W']:.3f}%(metrics {mm['gain_pct']:.3f}), 견줌(몫 맞춤) {w['cross_shift']:.0f}", flush=True)
    out['sec'] = round(time.time() - t0)
    for p in (os.path.join(OUT, 'R2_대상맞춤.json'), os.path.join(S.ev.OUT, 'r2_target.json')):
        json.dump(out, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=float)
        print('[나옴]', p)
    print(out['sec'], '초')


if __name__ == '__main__':
    main()
