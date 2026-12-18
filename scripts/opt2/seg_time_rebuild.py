# -*- coding: utf-8 -*-
"""구간 운행시간 표 seg_time.parquet를 날짜 규칙을 골라 다시 만듦

seg_time.parquet(02_가공데이터/2단계_최적화, 달력 규칙)와 같은 셈:
  TOPIS 구간 운행시간(OA-21217, 대상표 `02_가공데이터/딥러닝/대상/구간시간/*.parquet`)의 N노선 구간마다
  (노선, 출발 순서, 도착 순서, 시, 밤 요일 묶음)별로 밤 수, 중앙값, 85% 값 및 평균(초).
  밤 요일 묶음: 금요일밤, 토요일밤, 평일밤(일~목) 및 전체(sim.DAYTYPE: 평일 = 평일밤(일~목), 휴일 전날 = 금 및 토요일밤).
  --rule cal: 00~11시 값은 기준 날짜 하루 앞 밤(달력 규칙: seg_time.parquet와 같음)
  --rule op : 모든 시간이 기준 날짜의 밤(운행일 규칙. 구간 운행시간은 04~05시 경계를 가릴 수 없어 build_panel.CUT['tt']=24와 같음)
  --nights YYYYMMDD-YYYYMMDD: 쓸 밤(기본 20260801-20261031)
  --check <parquet>: 만든 표를 견줄 파일(같은 열 및 같은 칸이면 '같음')
  --out <parquet>: 쓸 곳(없으면 쓰지 않음)
"""
import argparse
import datetime as dt
import glob
import os
import sys

import pandas as pd

ROOT = os.environ.get('PROJ') or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'dl'))
import build_panel as bp  # noqa: E402  (CITY: 노선 ID → 이름, TG: 대상표 폴더)

HOURS = [22, 23, 0, 1, 2, 3, 4, 5]
KEY = ['route', 'seq_from', 'seq_to', 'hour', 'daytype']


def daytype(d):
    w = d.weekday()   # 월 0 … 일 6
    return '금요일밤' if w == 4 else '토요일밤' if w == 5 else '평일밤(일~목)'


def load(rule, n0, n1, q):
    files = sorted(glob.glob(os.path.join(bp.TG, '구간시간', 'tpss_route_section_speedh_*.parquet')))
    parts = []
    lo, hi = n0 - dt.timedelta(days=1), n1 + dt.timedelta(days=1)
    for f in files:
        a, b = os.path.basename(f).split('_')[-1].replace('.parquet', '').split('-')
        y = int(a[:4]); s = dt.date(y, int(a[5:7]), int(a[8:10]))
        if s > hi or s + dt.timedelta(days=8) < lo:
            continue
        df = pd.read_parquet(f)
        df = df[df['노선_ID'].astype(str).isin(bp.CITY)]
        parts.append(df)
    df = pd.concat(parts, ignore_index=True).drop_duplicates()
    df['d'] = pd.to_datetime(df['기준_날짜'].astype(str).str[:8], format='%Y%m%d').dt.date
    df['route'] = df['노선_ID'].astype(str).map(bp.CITY)
    rows = []
    for h in HOURS:
        v = df[f'운행시간_{h:02d}시'].to_numpy(float)
        night = df['d'] - (pd.Timedelta(days=1) if (rule == 'cal' and h < 12) else pd.Timedelta(days=0))
        x = pd.DataFrame({'route': df['route'], 'seq_from': df['출발_정류장_순서'].astype(int), 'seq_to': df['도착_정류장_순서'].astype(int),
                          'hour': h, 'night': night, 'v': v})
        x = x[(x.v > 0) & (x.night >= n0) & (x.night <= n1)]
        rows.append(x)
    X = pd.concat(rows, ignore_index=True)
    X['daytype'] = X['night'].map(daytype)
    g1 = X.groupby(KEY)['v']
    g2 = X.groupby(KEY[:-1])['v']

    def stats(g):
        return pd.DataFrame({'days': g.size(), 'med_s': g.median(), 'p85_s': g.quantile(q), 'mean_s': g.mean()})
    A = stats(g1).reset_index()
    B = stats(g2).reset_index().assign(daytype='전체')
    out = pd.concat([A, B], ignore_index=True)
    return out, X


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rule', choices=['cal', 'op'], required=True)
    ap.add_argument('--nights', default='20260801-20261031')
    ap.add_argument('--q', type=float, default=0.85)
    ap.add_argument('--check')
    ap.add_argument('--out')
    a = ap.parse_args()
    s, e = a.nights.split('-')
    n0 = dt.date(int(s[:4]), int(s[4:6]), int(s[6:])); n1 = dt.date(int(e[:4]), int(e[4:6]), int(e[6:]))
    out, X = load(a.rule, n0, n1, a.q)
    print(f'규칙 {a.rule}, 밤 {n0}~{n1}, 값 {len(X):,}, 칸 {len(out):,}, 묶음별 칸 ' + str(out.daytype.value_counts().to_dict()))
    if a.check:
        ref = pd.read_parquet(a.check)
        ref = ref.astype({'route': str, 'daytype': str})
        m = ref.merge(out, on=KEY, how='outer', suffixes=('_ref', '_new'), indicator=True)
        both = m[m._merge == 'both']
        msg = [f'견줌({os.path.basename(a.check)}): 기준 칸 {len(ref):,}, 기준에만 {int((m._merge == "left_only").sum())}, 새에만 {int((m._merge == "right_only").sum())}']
        for c in ('days', 'med_s', 'p85_s', 'mean_s'):
            d = (both[f'{c}_new'] - both[f'{c}_ref']).abs()
            msg.append(f'{c} |차| 최대 {d.max():.3g}, 다른 칸 {int((d > 1e-6).sum())}')
        print(', '.join(msg))
        if (m._merge != 'both').any():
            print(m[m._merge != 'both'].head(8).to_string())
        else:
            # 밤 유형(시뮬레이터 묶음)별 구간 시간 평균 차이
            for nt, dts in (('평일', ['평일밤(일~목)']), ('휴일전날', ['금요일밤', '토요일밤'])):
                b = both[both.daytype.isin(dts)]
                for h in HOURS:
                    bh = b[b.hour == h]
                    if len(bh):
                        print(f'   {nt} {h:02d}시: 중앙값 평균 {bh.med_s_ref.mean():.2f} → {bh.med_s_new.mean():.2f}초 ({100 * (bh.med_s_new.sum() / bh.med_s_ref.sum() - 1):+.2f}%)')
    if a.out:
        out.to_parquet(a.out, index=False)
        print('->', a.out)


if __name__ == '__main__':
    main()
