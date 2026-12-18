# -*- coding: utf-8 -*-
"""drt_sim.simulate 손 계산 대조 시험 (작은 예: 한 줄 위 점 4개, 차 1~2대, 요청 4개)

점 A=0, B=1, C=2, D=3이 한 줄에 있고 이웃 사이 5분(300초) 및 1km. 시각은 01:00부터 초.
요청(최대 대기 10분, 차내 시간 ≤ 직행 + max(5분, 직행 × 0.5)):
  R1 t=0  B→D (직행 600초, 상한 900)   R2 t=10 C→D (300, 상한 600)
  R3 t=20 A→B (300, 상한 600)          R4 t=1000 D→A (900, 상한 1350)
시험 1: 차 1대(A에서 시작), 자리 2, 승하차 0초:
  R1: 빈 차가 A→B(300) 태움, B→D 900 내림. 계획 끝 900.
  R2: 차는 B로 가는 중(다음 정류소 고정). B(300) 뒤에 C 태움 = 600(기다림 590 ≤ 600), D 내림 900(차내 300).
      R1은 900에 그대로 내림(차내 600 ≤ 900) → 늘어난 시간 0 + 기다림 590 = 비용 590 → 합승 배정.
  R3: B(300) 뒤에 A로 돌아가면 600(기다림 580)이지만 그 뒤 C 태우기가 1200(R2 기다림 1190 > 600) → 어디에도 못 넣음 → 배차 실패.
  R4: 1000에 차는 D에서 쉬는 중(900에 R1 및 R2 내림) → 1000 태움, 1900 내림.
  차-km = A→B 1 + B→C 1 + C→D 1 + D→A 3 = 6km(빈 차 1km), 운행 시간 300+300+300+900 = 1,800초.
시험 2(자리 1): R2 및 R3 둘 다 실패(자리 또는 기다림), R1 및 R4는 같음.
시험 3(승하차 60초): R1 태움 300 및 내림 960, R2(B 출발 360 → C 660, 기다림 650) 및 R3 실패,
  R4: 차는 D로 가는 중(960 도착, 1020 출발) → 1020 태움, 1020+60+900 = 1980 내림. 운행 + 승하차 = 2,040초.
시험 4: 차 2대(A 및 D에서 시작), 요청 t=0 C→D 하나: D의 차가 300에 닿아 고름 → 300 태움, 600 내림.
"""
import os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drt_sim import simulate


def line(n=4, sec=300.0, m=1000.0):
    i = np.arange(n)
    T = np.abs(i[:, None] - i[None, :]) * sec
    D = np.abs(i[:, None] - i[None, :]) * m
    return T[None, :, :].astype(float), D[None, :, :].astype(float)


def run(cap, dwell, V=1, starts=(0,), reqs=None):
    T, D = line()
    reqs = reqs or [(0.0, 1, 3), (10.0, 2, 3), (20.0, 0, 1), (1000.0, 3, 0)]
    rt = np.array([r[0] for r in reqs])
    rp = np.array([r[1] for r in reqs], dtype=np.int64)
    rd = np.array([r[2] for r in reqs], dtype=np.int64)
    direct = T[0, rp, rd]
    maxride = direct + np.maximum(300.0, 0.5 * direct)
    return simulate(T, D, rt, rp, rd, maxride, np.array(starts, dtype=np.int64), V, cap, 600.0, dwell, 12, 48)


def check(name, got, want):
    ok = np.allclose(np.asarray(got, dtype=float), np.asarray(want, dtype=float))
    print(f'{"통과" if ok else "실패"} {name}: 계산 {np.round(np.asarray(got, dtype=float), 3).tolist()} / 손 계산 {want}')
    return ok


def main():
    ok = True
    pt, dt, veh, km, kme, busy = run(cap=2, dwell=0.0)
    ok &= check('시험1 태운 시각', pt, [300, 600, -1, 1000])
    ok &= check('시험1 내린 시각', dt, [900, 900, -1, 1900])
    ok &= check('시험1 배정 차', veh, [0, 0, -1, 0])
    ok &= check('시험1 차-km, 빈 차-km, 운행 초', [km.sum(), kme.sum(), busy.sum()], [6, 1, 1800])
    pt, dt, veh, km, kme, busy = run(cap=1, dwell=0.0)
    ok &= check('시험2 태운 시각(자리 1)', pt, [300, -1, -1, 1000])
    ok &= check('시험2 내린 시각(자리 1)', dt, [900, -1, -1, 1900])
    pt, dt, veh, km, kme, busy = run(cap=2, dwell=60.0)
    ok &= check('시험3 태운 시각(승하차 60초)', pt, [300, -1, -1, 1020])
    ok &= check('시험3 내린 시각(승하차 60초)', dt, [960, -1, -1, 1980])
    ok &= check('시험3 운행+승하차 초', [busy.sum()], [2040])
    pt, dt, veh, km, kme, busy = run(cap=2, dwell=0.0, V=2, starts=(0, 3), reqs=[(0.0, 2, 3)])
    ok &= check('시험4 가까운 차(차 2대)', [pt[0], dt[0], veh[0]], [300, 600, 1])
    print('모두 통과' if ok else '실패 있음')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
