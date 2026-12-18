# -*- coding: utf-8 -*-
"""평가기 결과로 수요 예측 비교: 11월 '실제' 수요로 돌린 결과와 얼마나 같은 결론을 내는가
eval_v6_<밤유형>_k0.25_<이름>.csv(안별 지표) 및 eval_v6_diff_...(현행 대비 개선)을 읽어
  지표 수준 오차: 안마다 |예측 수요 지표 − 실제 수요 지표| 평균 (평균 대기, 20분 넘음, 승차 실패 승객, 혼잡 인시)
  개선 폭 오차: |예측 수요로 계산한 개선 − 실제 수요로 계산한 개선| (평균 대기, 20분 넘음, 승차 실패 승객)
  순위 일치: 안들의 평균 대기 순서(스피어만)
출력: 결과메모/딥러닝/평가기_수요비교.txt 및 csv
"""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import BASE, RES

LOGS = os.environ.get('OPT2_LOGS') or os.path.join(BASE, '04_실행파일_메모', '결과메모', '2단계_최적화')
# OPT2_LOGS(운행일 결과 폴더)로 읽으면 출력 이름에 꼬리표(_운행일)를 붙여 기본 폴더(달력 규칙) 결과를 덮지 않게
OUT_TAG = os.environ.get('CMP_TAG') or ('_운행일' if os.environ.get('OPT2_LOGS') else '')
SRC = {'dlcm': '지금 방법(8~10월 평균)', 'dlgb': 'GBDT 예측', 'dlnn': '신경망 예측', 'nov': '11월 실제(prep_nov.py)'}


def rd(nt, s, diff=False):
    p = os.path.join(LOGS, f'eval_v6_{"diff_" if diff else ""}{nt}_k0.25_{s}.csv')
    if not os.path.exists(p):
        return None
    return pd.read_csv(p, encoding='utf-8-sig', index_col=None if diff else 0)


def main():
    rows, lines = [], ['=== 평가기로 본 11월 수요 예측 정확도 (정답 = 11월 실제 승차와 하차로 만든 수요 dlact) ===']
    for nt in ('평일', '휴일전날'):
        act, actd = rd(nt, 'dlact'), rd(nt, 'dlact', True)
        if act is None:
            lines.append(f'[{nt}] dlact 결과 없음'); continue
        for s, nm in SRC.items():
            m, d = rd(nt, s), rd(nt, s, True)
            if m is None:
                continue
            plans = [c for c in act.columns if c in m.columns]
            r = {'밤유형': nt, '수요': nm}
            for k in ('mean_wait', 'p_wait_gt20', 'stranded', 'crowd_pax_hours'):
                if k in act.index and k in m.index:
                    r[f'{k} 수준 오차'] = float(np.mean(np.abs(m.loc[k, plans].astype(float) - act.loc[k, plans].astype(float))))
            dd = d.set_index('scenario'); ad = actd.set_index('scenario')
            sc = [x for x in ad.index if x in dd.index]
            for k in ('d_mean', 'd_p20', 'd_stranded'):
                r[f'{k} 개선 오차'] = float(np.mean(np.abs(dd.loc[sc, k] - ad.loc[sc, k])))
            ra = act.loc['mean_wait', plans].astype(float).rank(); rp = m.loc['mean_wait', plans].astype(float).rank()
            r['순위 일치(스피어만)'] = float(np.corrcoef(ra, rp)[0, 1])
            rows.append(r)
            lines.append(f'[{nt}] {nm}: 평균 대기 수준 오차 {r.get("mean_wait 수준 오차", np.nan):.3f}분, 20분 넘음 {100 * r.get("p_wait_gt20 수준 오차", np.nan):.2f}%p, '
                         f'못 탄 승객 {r.get("stranded 수준 오차", np.nan):.1f}명, 개선 오차(평균 대기) {r["d_mean 개선 오차"]:.3f}분, '
                         f'개선 오차(못 탄) {r["d_stranded 개선 오차"]:.1f}명, 순위 일치 {r["순위 일치(스피어만)"]:.3f}')
    pd.DataFrame(rows).to_csv(os.path.join(RES, f'평가기_수요비교{OUT_TAG}.csv'), index=False, encoding='utf-8-sig')
    open(os.path.join(RES, f'평가기_수요비교{OUT_TAG}.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
