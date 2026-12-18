# -*- coding: utf-8 -*-
"""구간 운행시간 표의 '운행일 규칙 비율 보정판' seg_time_opr.parquet 만들기
기본 seg_time.parquet(달력 규칙)는 칸마다 '밤마다 원자료 여러 줄의 중앙값, 85% 값 및 평균'을 밤 평균한 것으로 보임
(모든 칸에서 med_s × days가 0.5 단위, p85_s × days가 0.1 단위). 대상표(구간시간 parquet)는 밤마다 한 값(평균)뿐이라
중앙값 및 85% 값은 재구성할 수 없음 → 같은 계산법(seg_time_rebuild.load)으로 달력 규칙(cal) 및 운행일 규칙(op)의 '밤 평균'을 만들고
칸마다 비율 r = op 평균 / cal 평균을 기본 파일의 med_s, p85_s 및 mean_s에 똑같이 곱함(밤이 바뀌는 효과만 옮김), days ← op 밤 수.
한쪽에만 있는 칸은 기본 값 그대로(r = 1).
쓰기: <OPT2_DATA>/seg_time_opr.parquet (seg_time.parquet와 같은 열 및 같은 칸). 시뮬레이터는 env OPT2_SEGSFX=_opr로 읽음.
  주의: eval_v6.py 결과 이름에는 OPT2_SEGSFX가 붙지 않으므로 OPT2_LOGS를 다른 폴더로 둘 것(기존 결과를 덮어쓰지 않게).
사용: python seg_time_ratio.py [--nights 20260801-20261031] [--out 이름(기본 seg_time_opr.parquet)]
"""
import argparse
import datetime as dt
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import opt2cfg  # noqa: E402
import seg_time_rebuild as sr  # noqa: E402

STATS = ['med_s', 'p85_s', 'mean_s']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--nights', default='20260801-20261031')
    ap.add_argument('--out', default='seg_time_opr.parquet')
    a = ap.parse_args()
    s, e = a.nights.split('-')
    n0 = dt.date(int(s[:4]), int(s[4:6]), int(s[6:])); n1 = dt.date(int(e[:4]), int(e[4:6]), int(e[6:]))
    old_p = os.path.join(opt2cfg.DATA, 'seg_time.parquet')
    old = pd.read_parquet(old_p)
    cal, _ = sr.load('cal', n0, n1, 0.85)
    op, _ = sr.load('op', n0, n1, 0.85)
    o = old.astype({'route': str, 'daytype': str})
    m = o.merge(cal[sr.KEY + ['days'] + STATS], on=sr.KEY, how='left', suffixes=('', '_cal')) \
         .merge(op[sr.KEY + ['days'] + STATS], on=sr.KEY, how='left', suffixes=('', '_op'))
    new = old.copy()
    r = (m['mean_s_op'] / m['mean_s_cal']).to_numpy(float)
    r = np.where(np.isfinite(r) & (r > 0), r, 1.0)
    for c in STATS:
        new[c] = old[c].to_numpy(float) * r
    print(f'비율 r: 중앙 {np.median(r):.4f}, 5~95% {np.percentile(r, 5):.3f}~{np.percentile(r, 95):.3f}, 1이 아닌 칸 {(np.abs(r - 1) > 1e-9).mean():.3f}')
    d_op = m['days_op'].to_numpy(float)
    new['days'] = np.where(np.isfinite(d_op), d_op, old['days'].to_numpy(float)).astype(old['days'].dtype)
    nmiss = int(m['med_s_op'].isna().sum() + m['med_s_cal'].isna().sum())
    print(f'기본 칸 {len(old):,}, cal/op 어느 한쪽이 없는 칸 {nmiss}(비율 1), cal 칸 {len(cal):,}, op 칸 {len(op):,}')
    for nt, dts in (('평일', ['평일밤(일~목)']), ('휴일전날', ['금요일밤', '토요일밤'])):
        b = old.daytype.astype(str).isin(dts)
        for h in sr.HOURS:
            bh = b & (old.hour == h)
            if bh.any():
                print(f'   {nt} {h:02d}시: 중앙값 합 {old.loc[bh, "med_s"].sum():,.0f} → {new.loc[bh, "med_s"].sum():,.0f}초 '
                      f'({100 * (new.loc[bh, "med_s"].sum() / old.loc[bh, "med_s"].sum() - 1):+.2f}%), 85% 값 '
                      f'({100 * (new.loc[bh, "p85_s"].sum() / old.loc[bh, "p85_s"].sum() - 1):+.2f}%)')
    p = os.path.join(opt2cfg.DATA, a.out)
    assert os.path.abspath(p) != os.path.abspath(old_p)
    new.to_parquet(p, index=False)
    print('->', p)


if __name__ == '__main__':
    main()
