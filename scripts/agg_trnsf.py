# -*- coding: utf-8 -*-
"""환승_야간_N정류장관련.csv(큰 파일)를 22~05시, 밤(전날 밤 기준) 및 월별 정류장쌍 합계로 줄입니다.
결과: 02_가공데이터/실측_TOPIS/환승_N_월별_정류장쌍_22-05시.csv, 환승_N_밤별_시간대합계.csv"""
import os, time
import pandas as pd

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(BASE, '02_가공데이터', '실측_TOPIS')
t0 = time.time()
H = {'22', '23', '00', '01', '02', '03', '04', '05'}
parts = []
for ch in pd.read_csv(os.path.join(D, '환승_야간_N정류장관련.csv'), dtype=str, chunksize=3_000_000, encoding='utf-8-sig'):
    ch = ch[ch['시간대'].isin(H)].copy()
    ch['n'] = pd.to_numeric(ch['환승_수_합'], errors='coerce').fillna(0)
    ch['t'] = pd.to_numeric(ch['환승_시간_평균'], errors='coerce').fillna(0) * ch['n']
    d = pd.to_datetime(ch['기준_날짜'], format='%Y%m%d')
    ch['밤'] = (d - pd.to_timedelta(ch['시간대'].astype(int).le(5).astype(int), unit='D')).dt.strftime('%Y-%m-%d')
    parts.append(ch.groupby(['밤', '시간대', '하차_정류장/역사_ID', '승차_정류장/역사_ID'])[['n', 't']].sum())
    print(f'{time.time() - t0:.0f}초 …', flush=True)
g = pd.concat(parts).groupby(level=[0, 1, 2, 3]).sum().reset_index()
g = g[g['n'] > 0]
g['월'] = g['밤'].str[:7]
mon = g.groupby(['월', '시간대', '하차_정류장/역사_ID', '승차_정류장/역사_ID']).agg(
    환승수=('n', 'sum'), 가중시간합=('t', 'sum'), 관측밤=('밤', 'nunique')).reset_index()
mon.to_csv(os.path.join(D, '환승_N_월별_정류장쌍_22-05시.csv'), index=False, encoding='utf-8-sig')
g.groupby(['밤', '시간대'])['n'].sum().reset_index().to_csv(os.path.join(D, '환승_N_밤별_시간대합계.csv'), index=False, encoding='utf-8-sig')
print(f'완료: {len(mon):,}행, {time.time() - t0:.0f}초')
with open(os.path.join(BASE, '04_실행파일_메모', '결과메모', '환승집계_DONE.txt'), 'w', encoding='utf-8') as f:
    f.write(time.strftime('%Y-%m-%d %H:%M:%S') + '\n')
