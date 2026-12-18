# -*- coding: utf-8 -*-
"""딥러닝 → 평가기 연결: 수요 예측을 평가기 수요 파일(od_<이름>_<밤유형>.npz)로 바꾼다

같은 셈(노선별 승차 B, 하차 A로 거리 감쇠 시드 행렬 IPF, prep_nov.build와 같음)으로 네 가지 11월 수요를 만든다.
  dlact: 정답. 11월 시험 밤 실제 승차, 하차(패널 Y, ALI)
  dlcm : 지금 방법(앞선 3개월 같은 유형 평균, 패널로 셈). 지금 평가기 수요와 같은 셈
  dlgb : GBDT 예측용 판의 11월 예측
  dlnn : 신경망 예측용 판의 11월 예측(앙상블 평균)
예측 수요의 하차는 지금 방법의 노선-시간별 하차 모양을 예측 승차 합에 맞춰 늘리고 줄여 씀(하차는 따로 예측하지 않음).
평가: eval_v6.py를 OPT2_ODSFX=_<이름>으로 돌려 같은 안, 공통 난수로 지표를 내고 compare_sim.py로 '실제' 대비 오차를 계산한다.
사용: python to_sim.py [--sources dlact,dlcm,dlgb,dlnn] [--end YYYYMMDD(기본 20261121)]
"""
import json, math, os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import Panel, BASE

DATA = os.environ.get('OPT2_DATA') or os.path.join(BASE, '02_가공데이터', '2단계_최적화')   # OPT2_DATA로 운행일 자료 폴더에 쓸 수 있게
PRED = os.path.join(BASE, '02_가공데이터', '딥러닝', '예측')
HOURS = [23, 0, 1, 2, 3, 4, 5]


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def hav(x1, y1, x2, y2):
    r = 6371.0
    p1, p2 = math.radians(y1), math.radians(y2)
    dp, dl = p2 - p1, math.radians(x2 - x1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def half_ranges(N, T):
    return [(list(range(0, T)), lambda i: list(range(i + 1, T + 1))),
            (list(range(T, N)), lambda i: list(range(i + 1, N)) + [0])]


def ipf_route(info, B, A, decay_km=5.0, iters=200):
    N, T = len(info['stops']), info['turn']
    xs = np.array([s['x'] for s in info['stops']]); ys = np.array([s['y'] for s in info['stops']])
    OD = np.zeros((N, N))
    for board_idx, dests in half_ranges(N, T):
        rows = [i for i in board_idx if B[i] > 0]
        if not rows:
            continue
        seed = {}
        for i in rows:
            for j in dests(i):
                seed[(i, j)] = math.exp(-hav(xs[i], ys[i], xs[j], ys[j]) / decay_km)
        cols = sorted({j for (_, j) in seed})
        a = np.array([A[j] for j in cols], float)
        if a.sum() <= 0:
            a = np.ones(len(cols))
        b = np.array([B[i] for i in rows], float)
        a = a * b.sum() / a.sum()
        ri = {i: k for k, i in enumerate(rows)}; ci = {j: k for k, j in enumerate(cols)}
        M = np.zeros((len(rows), len(cols)))
        for (i, j), v in seed.items():
            M[ri[i], ci[j]] = v
        for _ in range(iters):
            rs = M.sum(1); M *= (b / np.where(rs > 0, rs, 1))[:, None]
            cs = M.sum(0); M *= (a / np.where(cs > 0, cs, 1))[None, :]
        rs = M.sum(1); M *= (b / np.where(rs > 0, rs, 1))[:, None]
        for i in rows:
            for j in cols:
                OD[i, j] += M[ri[i], ci[j]]
    return OD


def night_means(P, arr, nights):
    """밤 평균(노드 × 시간): 빈 칸은 빼고 평균, 모두 비면 0"""
    with np.errstate(all='ignore'):
        return np.nan_to_num(np.nanmean(arr[nights], 0))


def main():
    srcs = (sys.argv[sys.argv.index('--sources') + 1] if '--sources' in sys.argv else 'dlact,dlcm,dlgb,dlnn').split(',')
    R = json.load(open(os.path.join(DATA, 'routes.json'), encoding='utf-8'))
    rnames = sorted(R)
    P = Panel()
    end = int(sys.argv[sys.argv.index('--end') + 1]) if '--end' in sys.argv else 20261121   # 평가기 비교는 11/1~21 밤으로 고정(여러 실행의 비교 결과가 같은 밤을 쓰게)
    test = np.where((P.split == 2) & P.ok & (P.night_int <= end))[0]
    # 지금 방법 하차(8~10월 같은 유형 평균)
    def cm_of(arr):
        out = np.full_like(arr, np.nan)
        prev = [202608, 202609, 202610]
        for t in (0, 1):
            src = np.where(np.isin(P.month, prev) & P.ok & (P.ntype == t))[0]
            out[(P.ntype == t)] = np.nanmean(np.where(P.ok[src, None, None], arr[src], np.nan), 0)
        return out
    Bcm, Acm = cm_of(P.Ym), cm_of(P.ALI)
    preds = {}
    for s in srcs:
        if s == 'dlact':
            preds[s] = (np.where(P.ok[:, None, None], P.Y, np.nan), np.where(P.ok[:, None, None], P.ALI, np.nan))
        elif s == 'dlcm':
            preds[s] = (Bcm, Acm)
        else:
            f = os.path.join(PRED, {'dlgb': 'gbdt_pred.npz', 'dlnn': 'nn_pred.npz'}[s])
            if not os.path.exists(f):
                log(f'[건너뜀] {s}: 예측 파일 없음 {f}')
                continue
            mu = np.load(f)['mu']
            preds[s] = (mu, None)
    summary = {}
    for s, (Bp, Ap) in preds.items():
        for t, nt in ((0, '평일'), (1, '휴일전날')):
            nts = test[P.ntype[test] == t]
            Bm = night_means(P, Bp, nts)                       # [V,7]
            if Ap is None:
                # 하차: 지금 방법 하차 모양 × (예측 승차 합 / 지금 방법 승차 합), 노선-시간별
                Bc = night_means(P, Bcm, nts); Ac = night_means(P, Acm, nts)
                Am = np.zeros_like(Ac)
                for ri in range(len(rnames)):
                    m = P.node_route == ri
                    sc = Bm[m].sum(0) / np.maximum(Bc[m].sum(0), 1e-6)
                    Am[m] = Ac[m] * sc[None, :]
            else:
                Am = night_means(P, Ap, nts)
            out, rep = {}, []
            for ri, rt in enumerate(rnames):
                info = R[rt]; N = len(info['stops'])
                idx = np.where(P.node_route == ri)[0]; idx = idx[np.argsort(P.node_seq[idx])]
                assert len(idx) == N
                lam = Bm[idx]; B = lam.sum(1); A = Am[idx].sum(1)
                OD = ipf_route(info, B, A)
                out[rt] = {'OD': OD, 'lam': lam, 'B': B, 'A': A, 'L': np.zeros(N), 'Lhat': np.zeros(N), 'runs': np.zeros(N)}
                rep.append((rt, round(float(B.sum())), round(float(A.sum()))))
            fn = os.path.join(DATA, f'od_{s}_{nt}.npz')
            np.savez_compressed(fn, **{f'{rt}__{k}': v for rt, d in out.items() for k, v in d.items()})
            tot = sum(r[1] for r in rep)
            summary[f'{s}_{nt}'] = {'nights': len(nts), 'board_total': tot, 'by_route': {r[0]: r[1] for r in rep}}
            log(f'{s}, {nt}: 밤 {len(nts)}개 평균, 밤 승차 합 {tot:,} → {os.path.basename(fn)}')
    json.dump(summary, open(os.path.join(DATA, 'od_dl_요약.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if 'dlact_평일' in summary:
        for k, v in summary.items():
            a = summary[f'dlact_{k.split("_")[-1]}']['board_total']
            log(f'  {k}: 승차 합 {v["board_total"]:,} (실제 대비 {100 * (v["board_total"] - a) / a:+.1f}%)')


if __name__ == '__main__':
    main()
