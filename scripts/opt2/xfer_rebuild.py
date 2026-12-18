# -*- coding: utf-8 -*-
"""갈아타기 흐름 xfer_<밤유형>.csv를 다른 수요 자료(od_<밤유형>.npz)로 다시 나눔

노선 쌍 나누기(기준 xfer 파일을 만든 셈과 같음):
  정류소 쌍 및 시간대 흐름 F(sa → sb, h)(TOPIS 환승, 2026년 8~10월 밤 평균, 01~03시, 밤 유형을 나누지 않음)를
  sa를 지나는 (ra, ia) × sb를 지나는 (rb, ib)(ra ≠ rb) 후보에 A_ra[ia] × lam_rb[ib, h] 비율로 나눔
  (A = 그 노선 그 정류소의 하룻밤 하차, lam = 그 노선 그 정류소의 그 시간 승차, od_<밤유형>.npz).
  달력 규칙 자료로 돌리면 기준 xfer 파일과 칸마다 같음(아래 --check).
F는 월 단위 환승 자료의 밤 평균이라 하루 경계 및 운행일 규칙과 상관없으므로 기준 xfer 파일에서 그대로 가져옴(두 밤 유형 파일의 합집합,
겹치는 묶음은 값이 같아야 함). 걷는 거리(walk)도 정류소 쌍마다 그대로.

  --ref-dir  기준 xfer 파일이 있는 폴더(F 및 walk를 가져옴)
  --od-dir   무게를 셀 수요 자료(od_<밤유형>.npz 및 routes.json) 폴더
  --out-dir  새 xfer_<밤유형>.csv를 쓸 폴더(없으면 만듦). --check면 쓰지 않고 ref 파일과 견줌
사용: python scripts/opt2/xfer_rebuild.py --ref-dir <기준 폴더> --od-dir <운행일 폴더> --out-dir <새 폴더>
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sim  # noqa: E402

H = list(sim.HOURS)
NT = ('평일', '휴일전날')
KEY = ['ra', 'ia', 'rb', 'ib', 'hour']


def read_ref(ref_dir):
    X = {nt: pd.read_csv(os.path.join(ref_dir, f'xfer_{nt}.csv'), dtype={'sa': str, 'sb': str}) for nt in NT}
    F = {}
    for nt in NT:
        g = X[nt].groupby(['sa', 'sb', 'hour'])['flow'].sum()
        for k, v in g.items():
            if k in F:
                assert abs(F[k] - v) < 1e-9, ('두 밤 유형의 정류소 쌍 흐름이 다름', k, F[k], v)
            F[k] = float(v)
    W = {}
    for nt in NT:
        for (sa, sb), w in X[nt].groupby(['sa', 'sb'])['walk'].first().items():
            if (sa, sb) in W:
                assert abs(W[(sa, sb)] - w) < 1e-9, ('걷기 값이 다름', sa, sb)
            W[(sa, sb)] = float(w)
    return X, F, W


def build(F, W, od_dir, nt):
    routes = json.load(open(os.path.join(od_dir, 'routes.json'), encoding='utf-8'))
    od = np.load(os.path.join(od_dir, f'od_{nt}.npz'))
    at = {}
    for r, v in routes.items():
        for i, s in enumerate(v['stops']):
            at.setdefault(str(s['id']), []).append((r, i))
    rows, dropped = [], 0.0
    for (sa, sb, h), f in F.items():
        hi = H.index(int(h))
        cand = [(ra, ia, rb, ib) for ra, ia in at.get(sa, []) for rb, ib in at.get(sb, []) if ra != rb]
        w = np.array([od[f'{ra}__A'][ia] * od[f'{rb}__lam'][ib, hi] for ra, ia, rb, ib in cand], float)
        if not len(w) or w.sum() <= 0:
            dropped += f
            continue
        for (ra, ia, rb, ib), x in zip(cand, w):
            if x > 0:
                rows.append((ra, ia, rb, ib, int(h), sa, sb, f * x / w.sum(), W[(sa, sb)]))
    out = pd.DataFrame(rows, columns=KEY + ['sa', 'sb', 'flow', 'walk'])
    return out, dropped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ref-dir', required=True)
    ap.add_argument('--od-dir', required=True)
    ap.add_argument('--out-dir')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    X, F, W = read_ref(a.ref_dir)
    print(f'정류소 쌍 × 시간 묶음 {len(F):,}, 하룻밤 흐름 {sum(F.values()):,.1f}명, 정류소 쌍 {len(W):,}')
    for nt in NT:
        out, dropped = build(F, W, a.od_dir, nt)
        ref = X[nt]
        m = ref.merge(out, on=KEY, how='outer', suffixes=('_ref', '_new'), indicator=True)
        both = m[m._merge == 'both']
        d = (both.flow_new - both.flow_ref).abs()
        rr = ref.groupby(['ra', 'rb']).flow.sum()
        nn = out.groupby(['ra', 'rb']).flow.sum()
        rp = pd.concat([rr, nn], axis=1, keys=['ref', 'new']).fillna(0)
        print(f'[{nt}] 새 칸 {len(out):,}(기준 {len(ref):,}), 흐름 {out.flow.sum():,.1f}(기준 {ref.flow.sum():,.1f}), 무게 0으로 뺀 흐름 {dropped:.1f}, '
              f'기준에만 {int((m._merge == "left_only").sum())}, 새에만 {int((m._merge == "right_only").sum())}, 겹친 칸 |차| 최대 {d.max():.2e}, '
              f'노선 쌍 흐름 |차| 합 {(rp.new - rp.ref).abs().sum():.1f}명({100 * (rp.new - rp.ref).abs().sum() / max(rp.ref.sum(), 1e-9):.1f}%)')
        top = (rp.new - rp.ref).abs().sort_values(ascending=False).head(5)
        print('   노선 쌍 차이 큰 것: ' + ', '.join(f'{ra}→{rb} {rp.loc[(ra, rb), "ref"]:.1f}→{rp.loc[(ra, rb), "new"]:.1f}' for ra, rb in top.index))
        if a.check:
            ok = (m._merge == 'both').all() and d.max() < 1e-9
            print(f'   검산(기준 파일 되살리기): {"같음" if ok else "다름"}')
        elif a.out_dir:
            os.makedirs(a.out_dir, exist_ok=True)
            p = os.path.join(a.out_dir, f'xfer_{nt}.csv')
            out.to_csv(p, index=False, encoding='utf-8-sig')
            print('   ->', p)


if __name__ == '__main__':
    main()
