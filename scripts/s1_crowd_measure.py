# -*- coding: utf-8 -*-
"""N15 혼잡 비율 밤별: 밤마다 혼잡(5) 비율과, 5.5시간 이상 기록한 밤의 범위 및 중앙값
버스 위치 기록(위치_*.csv)의 congetion 3, 4 및 5 가운데 5(혼잡)의 비율을 밤마다 셈. 사용: python s1_crowd_measure.py 01_원천데이터/실시간_N버스로그"""
import glob, os, sys
import pandas as pd
B = sys.argv[1]
rows = []
for f in sorted(glob.glob(os.path.join(B, '*_밤', '위치_*.csv'))):
    d = pd.read_csv(f, usecols=['poll_time', 'route', 'vehId', 'congetion'], encoding='utf-8-sig')
    nt = os.path.basename(os.path.dirname(f))[:8]
    hrs = (pd.to_datetime(d.poll_time).max() - pd.to_datetime(d.poll_time).min()).total_seconds() / 3600
    v = d[d.congetion.isin([3, 4, 5])]
    allc = (v.congetion == 5).mean()
    n15 = v[v.route == 'N15']
    rows.append((nt, round(hrs, 1), round(100 * allc, 1), round(100 * (n15.congetion == 5).mean(), 1), len(n15),
                 round(100 * (d.congetion == 0).mean(), 1)))
r = pd.DataFrame(rows, columns=['night', 'hours', 'all_5pct', 'N15_5pct', 'N15_rows', 'zero_pct'])
r['dow'] = pd.to_datetime(r.night).dt.day_name().str[:3]
print(r.to_string(index=False))
full = r[r.hours >= 5.5]
print('N15 혼잡 비율(5.5시간 이상 밤): 범위', full.N15_5pct.min(), '~', full.N15_5pct.max(), '중앙값', full.N15_5pct.median())
