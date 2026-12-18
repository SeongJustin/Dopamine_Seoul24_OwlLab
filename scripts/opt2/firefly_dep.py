"""반딧불이01 출발 시각 맞추기: N버스 시간표는 그대로 두고 반딧불이 8회 출발 시각만 옮겨 갈아타기 대기를 줄임

각 회차의 갈아타기 대기는 그 회차 출발 시각에만 달려 있으므로, 회차 사이 간격 제약(20~30분, 서울시 발표 범위) 아래
분 단위 동적 계획법으로 정확한 최솟값을 구함.
  대기 = 반딧불이 도착 + 걷기 → 다음 N버스까지(N버스가 끊겼으면 40분으로 셈, 60분 넘으면 60분으로 자름)
  무게 = 갈아탈 N노선이 그 정류소에서 밤새 태우는 승객 수(8~10월 카드, 그 방향으로 가려는 사람이 많은 곳일수록 중요) / 무게 없음 둘 다.
  안 A: 첫차 23:20 및 막차 02:10은 그대로, 사이 6회만 옮김.  안 B: 첫차 및 막차도 ±10분 안에서 옮김.
실제 운행 재구성(firefly_tt)이 있으면 기준을 그날 밤 실제 출발로, 정류소 도착을 실제 회차들의 출발 뒤 시간 중앙값으로 둠.
N버스 시간표: 현행, 시간표만 안(v6_tt). 반딧불이 정류소 도착은 firefly_xfer와 같은 가정(왕복 200분을 거리 비례).
결과: <OPT2_LOGS>/firefly_dep_요약.txt, <OPT2_LOGS>/firefly_dep.csv
사용: python scripts/opt2/firefly_dep.py [he wd]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg  # 자료 및 기록 폴더 준비
import json
import numpy as np, pandas as pd
import sim
import firefly_xfer as fx

D, L = fx.D, fx.L
NOCONN, CAPW = 40.0, 60.0
GRID = np.arange(-70, 161)                     # 밤 분 22:50 ~ 02:40
SCEN = [('현행', 'v6_base'), ('시간표만', 'v6_tt')]


def pairs_of(ff, routes):
    out = []
    for _, s in ff.iterrows():
        if '가상' in str(s['stationNm']):
            continue
        for rt, info in routes.items():
            best = {}
            for i, st in enumerate(info['stops']):
                d = fx.hav(float(s['gpsX']), float(s['gpsY']), st['x'], st['y'])
                if d <= fx.WALK_MAX:
                    key = st.get('dir', '')
                    if key not in best or d < best[key][1]:
                        best[key] = (i, d)
            for dr, (i, d) in best.items():
                out.append((int(s['seq']), str(s['stationNm']), float(s['frac']), rt, dr, i, d / fx.WALK_V / 60 + fx.WALK_ADD))
    return out


def dp(cost, first_rng, last_rng, n=8, gmin=20, gmax=30):
    """cost: GRID 길이 배열(그 시각 출발 회차의 대기 합). first_rng/last_rng: (밤 분 lo, hi)"""
    G = len(GRID)
    INF = 1e18
    best = np.full((n, G), INF)
    arg = np.full((n, G), -1, dtype=int)
    ok0 = (GRID >= first_rng[0]) & (GRID <= first_rng[1])
    best[0, ok0] = cost[ok0]
    for k in range(1, n):
        for g in range(G):
            lo, hi = g - gmax, g - gmin
            if hi < 0:
                continue
            seg = best[k - 1, max(lo, 0):hi + 1]
            j = int(np.argmin(seg))
            if seg[j] < INF:
                best[k, g] = seg[j] + cost[g]
                arg[k, g] = max(lo, 0) + j
    okL = (GRID >= last_rng[0]) & (GRID <= last_rng[1])
    last = np.where(okL, best[n - 1], INF)
    g = int(np.argmin(last))
    if last[g] >= INF:
        return None, None
    total = float(last[g])
    seq = [g]
    for k in range(n - 1, 0, -1):
        g = arg[k, g]
        seq.append(g)
    seq = seq[::-1]
    return [int(GRID[q]) for q in seq], total


def main(nts):
    ff, ffpath, dsrc, total_m = fx.load_ff()
    routes = json.load(open(f"{D}/routes.json", encoding='utf-8'))
    P = pairs_of(ff, routes)
    sh = pd.read_parquet(f"{D}/stop_hour.parquet")
    lines = [f'반딧불이 정류소 {len(ff)}곳, 갈아탈 수 있는 짝 {len(P)}개, 대기 = 다음 N버스까지(끊김 {NOCONN:g}분, {CAPW:g}분에서 자름)']
    act, actname = fx.load_act()
    if act is not None:
        ann = [act[k][1] for k in sorted(act)]
        seqs = sorted({q for v in act.values() for q in v})
        off = {q: float(np.median([v[q] - v[1] for v in act.values() if q in v])) for q in seqs}
        lines.append(f'기준 = 실제 운행({actname}) 출발 ' + ', '.join(fx.hm(d) for d in ann) + f', 왕복 약 {off.get(63, float("nan")):.0f}분')
    else:
        ann = [fx.FIRST + k * (fx.LAST - fx.FIRST) / (fx.NTRIP - 1) for k in range(fx.NTRIP)]
        off = None
    rows = []
    for nt in nts:
        nt = {'he': '휴일전날', 'wd': '평일'}.get(nt, nt)
        net = sim.Net(nt, speed=True)
        bsum = sh[sh.ntype == nt].groupby(['route', 'seq']).board.sum()
        wts = np.array([float(bsum.get((rt, i + 1), 0.0)) for (_, _, _, rt, _, i, _) in P])
        wts_n = wts / wts.sum() * len(P) if wts.sum() > 0 else np.ones(len(P))
        lines.append(f'\n[{nt}]')
        for lab, stem in SCEN:
            fn = f"{D}/scen_{stem}_{nt}.json"
            if not os.path.exists(fn):
                continue
            sc = json.load(open(fn, encoding='utf-8'))
            times = {}
            for rt, runs in sc.items():
                N = net.r[rt]['N']
                tt = [[] for _ in range(N)]
                for seq, tm in sim.plan_passes(net, rt, [tuple(x) for x in runs]):
                    for q, t in zip(seq[:-1], tm[:-1]):
                        tt[int(q)].append(float(t))
                times[rt] = [np.sort(np.array(v)) for v in tt]
            W = np.zeros((len(P), len(GRID)))               # 짝 × 출발 시각 → 대기
            for a, (fseq, fnm, frac, rt, dr, i, walk) in enumerate(P):
                T = times[rt][i]
                lead = (np.interp(fseq, sorted(off), [off[q] for q in sorted(off)]) if off is not None else fx.ROUND * frac)
                ready = GRID + lead + walk
                idx = np.searchsorted(T, ready)
                w = np.where(idx < len(T), T[np.minimum(idx, len(T) - 1)] - ready, NOCONN)
                W[a] = np.minimum(w, CAPW)
            for wlab, wv in (('무게 없음', np.ones(len(P))), ('승객 무게', wts_n)):
                cost = (wv[:, None] * W).sum(0) / wv.sum()
                gi = lambda d: int(np.argmin(np.abs(GRID - d)))
                c_ann = float(np.mean([cost[gi(d)] for d in ann]))
                f0, f1 = int(round(ann[0])), int(round(ann[-1]))
                A, cA = dp(cost, (f0, f0), (f1, f1), n=len(ann))
                B, cB = dp(cost, (f0 - 10, f0 + 10), (f1 - 10, f1 + 10), n=len(ann))
                fmt = lambda ds: ', '.join(fx.hm(d) for d in ds)
                lines.append(f'  N버스 {lab}, {wlab}: ' + ('실제 출발' if off is not None else '발표(고른 간격)') + f' 평균 {c_ann:.1f}분 → 안 A {cA / len(ann):.1f}분 ({fmt(A)}), '
                             f'안 B {cB / len(ann):.1f}분 ({fmt(B)})')
                for nm, ds in (('기준', ann), ('안A', A), ('안B', B)):
                    for k, d in enumerate(ds):
                        rows.append({'night': nt, 'n_scen': lab, 'weight': wlab, 'plan': nm, 'trip': k + 1, 'dep': fx.hm(d),
                                     'mean_wait': round(float(cost[gi(d)]), 2)})
    pd.DataFrame(rows).to_csv(f"{L}/firefly_dep.csv", index=False, encoding='utf-8-sig')
    txt = '\n'.join(lines)
    open(f"{L}/firefly_dep_요약.txt", 'w', encoding='utf-8').write(txt + '\n')
    print(txt)


if __name__ == '__main__':
    args = sys.argv[1:]
    if '--extra' in args:                              # 더 견줄 N 시간표 안(쉼표로 여럿, 예: v6_jointgff_tt): data/scen_<안>_<밤>.json, 없으면 건너뜀
        i = args.index('--extra')
        SCEN.extend((x, x) for x in args[i + 1].split(',') if x)
        args = args[:i] + args[i + 2:]
    main(args or ['he', 'wd'])
