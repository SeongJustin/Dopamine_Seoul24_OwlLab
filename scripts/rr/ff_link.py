# -*- coding: utf-8 -*-
"""반딧불이 연계 노선: 반딧불이 배차를 바꾼 R2 진화 결과를 모아 견주기

R2 평가기(rr_eval5)는 반딧불이01을 차량 예산 밖 고정 노선(배차 FF_HW 24분)으로 넣는다.
비교 실행은 같은 R2 진화(rr_rl.py, 진화 길게)를 반딧불이 가정만 바꿔 돌린다:
  ff24: 지금 배차 24분(rl_op_xg320p64k128_seed*)
  ff12: RR_FF_HW=12(반딧불이 배차 절반 = 차를 더 넣음, 출력 꼬리표 _ff12)
  ff0 : RR_FF=0(반딧불이 없음, 꼬리표 _ff0). 반딧불이가 있어서 고르는 N 새 노선이 달라지는지 봄
ff12 및 ff0 결과가 있으면 ff24는 같은 씨앗만 씀(같은 씨앗끼리 견주기).
인구판: RR_EVAL_TAG(예: op_p2 = 인구 v2)를 주면 rl_<꼬리표>_xg320p64k128… 폴더를 모음(RR_POP도 같은 판으로).
보정(calib)은 셋 다 지금 망(반딧불이 24분) 그대로이므로 V(한 주 가중 일반화 시간)는 같은 잣대로 견줄 수 있다.
결과만 읽어 표를 만든다(망 평가는 다시 하지 않음):
  - 변형 × 예산마다 씨앗별 V 및 자기 V0 대비 감소 %, 씨앗 평균 ± 표준편차
  - 고른 새 노선 가운데 반딧불이 정류소에서 걸어서 갈 수 있는(300m 안 정류소가 하나라도 있는) '연계 노선' 몫
  - 반딧불이에 드는 차(한 바퀴 ÷ 배차, 올림): ff12의 V를 ff24 + 그만큼 더 큰 예산과 견줄 수 있게
결과: 04_실행파일_메모/결과메모/2단계_노선재설계/F6_반딧불이연계_<시각>.md
사용: python ff_link.py
결과는 참고용.
"""
import os, sys, json, glob, math, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('RR_PTS', 'pop')
sys.argv = [sys.argv[0], 'none']
import numpy as np
import rrcfg
import rr_net as rn
import rr_eval5 as ev

BASE = os.path.dirname(os.path.dirname(HERE))
OUTD = os.path.join(BASE, '04_실행파일_메모', '결과메모', '2단계_노선재설계')
os.makedirs(OUTD, exist_ok=True)
VARS = [('ff24', ''), ('ff12', '_ff12'), ('ff0', '_ff0')]
TAGP = os.environ.get('RR_EVAL_TAG', 'op')
WALK = 300.0

pool = {r['cid']: r for r in ev.load_pool()}
data = rn.Data('평일', K=6, alpha=ev.ALPHA, pts='pop')
ff = ev.ff_route(data)
ffxy = np.array([data.stop_xy[s] for s in ff[0]['stops']]) if ff else np.zeros((0, 2))
ff_cycle = float(rn.Net(data, ff).cycle[0]) if ff else float('nan')


def linked(cid):
    xy = np.array([data.stop_xy.get(s, (np.nan, np.nan)) for s in pool[cid]['stops']])
    if not len(ffxy) or not len(xy):
        return False
    d = np.sqrt(((xy[:, None, :] - ffxy[None, :, :]) ** 2).sum(-1))
    return bool(np.nanmin(d) <= WALK)


rows = []
for name, sfx in VARS:
    for d in sorted(glob.glob(os.path.join(rrcfg.RRO, f'rl_{TAGP}_xg320p64k128{sfx}_seed*'))):
        if sfx == '' and ('_ff' in os.path.basename(d)):
            continue
        f = os.path.join(d, 'rl_결과.json')
        if not os.path.exists(f):
            continue
        R = json.load(open(f, encoding='utf-8'))
        for B, x in R['results'].items():
            rts = x.get('routes', [])
            lk = [linked(r['cid']) for r in rts]
            rows.append({'var': name, 'seed': R.get('seed'), 'B': float(B), 'V0': R['V0'], 'V': x['V'], 'gain': x['gain%'],
                         'n_routes': len(rts), 'n_linked': sum(lk),
                         'routes': ', '.join(f"{r['cid']}({r['n']}){'*' if k else ''}" for r, k in zip(rts, lk))})

seeds_alt = {r['seed'] for r in rows if r['var'] != 'ff24'}
if seeds_alt:
    rows = [r for r in rows if r['var'] != 'ff24' or r['seed'] in seeds_alt]
ts = time.strftime('%Y%m%d_%H%M')
L = [f'# 반딧불이 연계 노선: R2 진화(길게) 반딧불이 가정 셋 견주기{"" if TAGP == "op" else ", " + TAGP} ({time.strftime("%Y-%m-%d %H:%M")})', '',
     f'- 반딧불이01 정류소 {len(ff[0]["stops"]) if ff else 0}곳, 한 바퀴(쉼 포함) {ff_cycle:.0f}분 → 필요한 차: 배차 24분 {math.ceil(ff_cycle / 24)}대 · 12분 {math.ceil(ff_cycle / 12)}대',
     '- V = 한 주 가중 일반화 시간(R2 평가기, 작을수록 좋음). 보정은 셋 다 지금 망 그대로라 같은 잣대. 감소 %는 그 변형의 새 노선 0개 망(V0) 대비.',
     f'- 연계 노선 = 고른 새 노선 가운데 반딧불이 정류소 {WALK:.0f}m 안 정류소가 있는 노선(아래 노선 목록의 *).',
     '- 참고용 분석입니다.', '']
if not rows:
    L.append('결과 폴더가 아직 없습니다.')
else:
    L += ['| 변형 | 예산(대) | 씨앗 수 | V0 | V 평균 ± 표준편차 | 자기 V0 대비 감소 % | ff24 V0 대비 감소 % | 연계 노선 / 새 노선 |', '|---|---|---|---|---|---|---|---|']
    v0_24 = np.mean([r['V0'] for r in rows if r['var'] == 'ff24']) if any(r['var'] == 'ff24' for r in rows) else float('nan')
    for name, _ in VARS:
        for B in sorted({r['B'] for r in rows if r['var'] == name}):
            q = [r for r in rows if r['var'] == name and r['B'] == B]
            V = np.array([r['V'] for r in q]); G = np.array([r['gain'] for r in q])
            L.append(f"| {name} | {B:g} | {len(q)} | {np.mean([r['V0'] for r in q]):,.0f} | {V.mean():,.0f} ± {V.std(ddof=1) if len(V) > 1 else 0:,.0f} | "
                     f"{G.mean():.3f} | {(v0_24 - V.mean()) / v0_24 * 100:.3f} | {sum(r['n_linked'] for r in q)} / {sum(r['n_routes'] for r in q)} |")
    L += ['', '## 씨앗별 고른 노선', '', '| 변형 | 씨앗 | 예산 | V | 감소 % | 노선(차 수, *=연계) |', '|---|---|---|---|---|---|']
    for r in sorted(rows, key=lambda r: (r['var'], r['B'], r['seed'] or 0)):
        L.append(f"| {r['var']} | {r['seed']} | {r['B']:g} | {r['V']:,.0f} | {r['gain']:.3f} | {r['routes']} |")
p = os.path.join(OUTD, f'F6_반딧불이연계{"" if TAGP == "op" else "_" + TAGP}_{ts}.md')
open(p, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
print('\n'.join(L[:30]))
print('저장', p)
