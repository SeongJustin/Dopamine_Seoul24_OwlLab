# -*- coding: utf-8 -*-
"""카드 수요로 다시 찾은 시간표: 교차 평가 조각(card_cross_final_<수요>_<밤>_<A..E>.md)을 한 표로 모음

입력: <OPT2_LOGS 운행일>/card_cross_final_{cy12,cm2512,mol}_{wd,he}_{A..E}.md (card_cross.py 출력: 표 '| 수요 | k | 안 | ΔJ_user − 현행 | ΔJ_user − 최종 안(기준) |')
출력: 같은 폴더 card_cross_종합.md 및 card_cross_종합.csv
- 다시 찾은 안마다 받는 수요 여러 개에서 '그 안 − 최종 안(기준) 첫째'(공통 난수 대응 차이 ± se)를 모으고,
  2 se 넘게 좋음(−) / 나쁨(+) / 그 안 개수, 차이 평균, 현행 대비 이득에서 차지하는 비중(%)을 셈.
"""
import glob, os, re
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
L = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
NUM = re.compile(r'^([+-]?[\d,]+)\s*±\s*([\d,]+)$')


def num(s):
    m = NUM.match(s.strip())
    if not m:
        return None, None
    return float(m.group(1).replace(',', '')), float(m.group(2).replace(',', ''))


rows = []
for f in sorted(glob.glob(os.path.join(L, 'card_cross_final_*_[A-E].md'))):
    b = os.path.basename(f)[:-3]
    m = re.match(r'card_cross_final_(cy12|cm2512|mol)_(wd|he)_([A-E])$', b)
    if not m:
        continue
    src, nt, part = m.groups()
    txt = open(f, encoding='utf-8').read().splitlines()
    ref = None
    for ln in txt:
        if ln.startswith('- 현재 최종 안'):
            ref = re.findall(r'jointg\w+', ln)[0]
        mm = re.match(r'^\| (\S+) \| ([\d.]+) \| (jointg\w+) \| (.+?) \| (.+?) \|$', ln)
        if mm:
            dem, k, plan, d0, d1 = mm.groups()
            v0, s0 = num(d0)
            v1, s1 = num(d1)
            rows.append({'찾은 수요': src, '밤': nt, '조각': part, '받는 수요': dem, 'k': float(k), '안': plan, '기준 안': ref,
                         'dJ_현행': v0, 'se_현행': s0, 'dJ_기준': v1, 'se_기준': s1, '파일': os.path.basename(f)})
R = pd.DataFrame(rows)
assert len(R), 'no rows'
R.to_csv(os.path.join(L, 'card_cross_종합.csv'), index=False, encoding='utf-8-sig')

# 다시 찾은 안(그 찾은 수요의 꼬리표가 붙은 안): 기준 안 및 다른 현재 안은 따로
md = ['# 카드 수요로 다시 찾은 시간표: 교차 평가 모음', '',
      f'- 조각 {R["파일"].nunique()}개(card_cross.py) → `card_cross_종합.csv`. 받는 수요 = 카드 24달(cm2024xx~cm2026xx), 한 해 평균(cy12), '
      '카드 하차로 맞춘 OD(molit), 8~10월(base). 공통 난수 대응(1,000~2,000벌, k 0.25), 정밀 평가기 J_user, 거점 기다리기 없음.',
      '- 차이 = 그 안 − 최종 안(기준) 첫째(평일 jointgms10p15s16, 휴일전날 jointgms10p15s16 계열, 각 조각 머리의 기준). 음수 = 다시 찾은 안이 나음. '
      '비율 = 차이 ÷ 최종 안(기준)의 현행 대비 이득(%).', '',
      '| 찾은 수요, 밤 | 안 | 받는 수요 수 | 2 se 넘게 나음 | 2 se 넘게 나쁨 | 차이 평균(J) | 비율 평균(%) | 차이 범위(J) |',
      '|---|---|---|---|---|---|---|---|']
for (src, nt), g in R.groupby(['찾은 수요', '밤'], sort=False):
    ref_gain = g[g['안'] == g['기준 안']].set_index('받는 수요')['dJ_현행']
    for plan, h in g[g['안'] != g['기준 안']].groupby('안', sort=False):
        h = h.dropna(subset=['dJ_기준']).drop_duplicates('받는 수요')
        if not len(h):
            continue
        better = int((h['dJ_기준'] + 2 * h['se_기준'] < 0).sum())
        worse = int((h['dJ_기준'] - 2 * h['se_기준'] > 0).sum())
        share = (h['dJ_기준'] / h['받는 수요'].map(ref_gain).abs() * 100).mean()
        rec = {'찾은 수요': src, '밤': nt, '안': plan, '받는 수요 수': len(h), '나음': better, '나쁨': worse,
               '차이 평균': h['dJ_기준'].mean(), '비율 평균': share, '최소': h['dJ_기준'].min(), '최대': h['dJ_기준'].max()}
        md.append(f"| {src}, {'평일' if nt == 'wd' else '휴일전날'} | {plan} | {len(h)} | {better} | {worse} | {rec['차이 평균']:+,.0f} | {share:+.2f} | "
                  f"{rec['최소']:+,.0f} ~ {rec['최대']:+,.0f} |")
md += ['', '- 안 이름의 jointg<수요>… = 그 카드 수요로 찾은 안, jointgms10p15s… (수요 꼬리표 없음) = 8~10월 수요로 찾은 안(현재 최종 안과 같은 묶음).', '']
open(os.path.join(L, 'card_cross_종합.md'), 'w', encoding='utf-8').write('\n'.join(md))
print('\n'.join(md))
