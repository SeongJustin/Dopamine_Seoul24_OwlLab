# -*- coding: utf-8 -*-
"""신경망 예측용(nn_pred) 대 XGBoost 예측용(gbdt_pred), 지금 방법(cm): 밤 단위 대응 부트스트랩.

지표 정의는 dl_data.agg_errors, metrics와 같음(노선-밤 합 t>20, 망-시간 합 t>50). 세 예측이 모두 있는 칸만 씀.
밤을 다시 뽑아(4,000번) 두 예측의 지표 차이의 95% 구간을 냄. 결과: 결과메모/딥러닝/nn_vs_gbdt_밤비교.txt
돌리기: CUDA_VISIBLE_DEVICES=-1 python scripts/dl/compare_nn_gbdt.py   (필요: numpy, pandas, pyarrow, GPU 안 씀)
"""
import contextlib
import io
import os
import sys
import time

import numpy as np

ROOT = os.environ.get('PROJ') or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'dl'))
from dl_data import Panel, metrics, agg_errors  # noqa: E402

EPS = 1e-6
B = 4000


def main():
    P = Panel()
    Y = np.nan_to_num(P.Ym)
    pr = lambda f: np.load(os.path.join(ROOT, '02_가공데이터', '딥러닝', '예측', f + '.npz'))
    nn, gb = pr('nn_pred'), pr('gbdt_pred')
    MU = {'nn': nn['mu'], 'gb': gb['mu'], 'cm': gb['cm']}
    for sp, lab in ((1, '검증 9~10월'), (2, '시험 11월')):
        M = np.isfinite(P.Ym) & (P.split[:, None, None] == sp)
        for k in MU:
            M &= np.isfinite(MU[k])
        nights = np.where((P.split == sp) & M.reshape(P.ND, -1).any(1))[0]
        print(f'== {lab}: 밤 {len(nights)}, 칸 {int(M.sum())}')
        for k, mu in MU.items():
            r = metrics(Y, np.nan_to_num(mu), M)
            r.update(agg_errors(P, Y, np.nan_to_num(mu), M, nights))
            print(f'  {k}: MAE {r["MAE"]:.4f} 이탈도 {r["PoissonDev"]:.4f} 치우침 {r["total_bias%"]:+.2f}% '
                  f'노선-밤 {r["route_night_MAPE%"]:.2f}% 망-시간 {r["net_hour_MAPE%"]:.2f}%')
        per = {k: {'r': [], 'h': [], 'ae': [], 'dev': []} for k in MU}
        route_m = [(P.node_route == ri)[:, None] for ri in range(int(P.node_route.max()) + 1)]
        for n in nights:
            mk = M[n]
            y = Y[n]
            rms = [rm & mk for rm in route_m]
            for k, mu in MU.items():
                m_ = np.nan_to_num(mu[n])
                re_, he_ = [], []
                for m in rms:
                    t = y[m].sum()
                    if t > 20:
                        re_.append(abs(m_[m].sum() - t) / t)
                for h in range(P.H):
                    t = y[:, h][mk[:, h]].sum()
                    if t > 50:
                        he_.append(abs(m_[:, h][mk[:, h]].sum() - t) / t)
                per[k]['r'].append(re_)
                per[k]['h'].append(he_)
                per[k]['ae'].append(np.abs(y - m_)[mk].sum())
                d = 2 * (np.where(y > 0, y * np.log((y + EPS) / (m_ + EPS)), 0) - (y - m_))
                per[k]['dev'].append(d[mk].sum())
        ncell = np.array([M[n].sum() for n in nights])
        idx = np.random.default_rng(0).integers(0, len(nights), (B, len(nights)))
        full = [np.arange(len(nights))]

        def stat(k, key, I):
            if key in ('r', 'h'):
                return np.array([100 * np.mean(np.concatenate([per[k][key][i] for i in ii])) for ii in I])
            v = np.array(per[k][key])
            return np.array([v[ii].sum() / ncell[ii].sum() for ii in I])

        memo = {}   # (예측, 지표) → (부트스트랩 값, 전체 값). 한 예측이 두 짝에 나오므로 한 번만 셈

        def bstat(k, key):
            if (k, key) not in memo:
                memo[(k, key)] = (stat(k, key, idx), stat(k, key, full)[0])
            return memo[(k, key)]

        for a, b in (('nn', 'gb'), ('nn', 'cm'), ('gb', 'cm')):
            out = []
            for key, nm in (('r', '노선-밤'), ('h', '망-시간'), ('ae', 'MAE'), ('dev', '이탈도')):
                (sa, fa), (sb, fb) = bstat(a, key), bstat(b, key)
                d = sa - sb
                base = fa - fb
                lo, hi = np.percentile(d, [2.5, 97.5])
                out.append(f'{nm} {base:+.3f} [{lo:+.3f}, {hi:+.3f}] P(앞<뒤) {np.mean(d < 0):.2f}')
            print(f'  {a}-{b}: ' + ' | '.join(out))
        rn = np.array([np.mean(x) if x else np.nan for x in per['nn']['r']])
        rg = np.array([np.mean(x) if x else np.nan for x in per['gb']['r']])
        print(f'  노선-밤 오차가 nn < gb인 밤 {int(np.nansum(rn < rg))}/{len(nights)}')


if __name__ == '__main__':
    out = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '딥러닝', 'nn_vs_gbdt_밤비교.txt')
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        print(f'=== 신경망 예측용(nn) 대 XGBoost 예측용(gb), 지금 방법(cm): 밤 단위 대응 부트스트랩 {B:,}번 '
              f'({time.strftime("%Y-%m-%d %H:%M")}) ===')
        print('차이 = 앞 - 뒤(작을수록 앞이 나음), [95% 구간], P(앞<뒤). 노선-밤과 망-시간은 %p')
        main()
    print(buf.getvalue(), end='')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(buf.getvalue())
    print('->', out)
