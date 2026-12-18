# -*- coding: utf-8 -*-
"""서울 중형택시 요금 추정: 막차계산기 택시 연계의 파이썬 판

앱 쪽 `js/taxi_fare.js`(막차계산기)와 같은 규칙, 같은 결과여야 함.
요금표(서울시 고시, 2023.2.1 04시 시행):
  주간 04~22시     기본 4,800원(1.6km까지), 거리 131m당 100원, 시간 30초당 100원
  22~23시, 02~04시 기본 5,800원, 단위 120원
  23~02시         기본 6,700원, 단위 140원
  시속 15.72km 미만으로 달리는 동안 시간과 거리 동시병산. 최종 요금은 십원 단위에서 반올림.
가정: 기본요금은 탄 시각, 단위요금은 단위가 다 찬 시각의 시간대. time_in_base=True면 기본거리 안의 느린 시간도 셈.
호출료, 통행료, 시계외 할증은 넣지 않음.
"""
import math

BASE_M, DIST_M, TIME_S = 1600, 131, 30
SLOW_MPS = 15.72 / 3.6
BANDS = {'day': (4800, 100), 'n20': (5800, 120), 'n40': (6700, 140)}
H, DAYS = 3600, 86400


def band_at(t):
    s = t % DAYS
    if s >= 23 * H or s < 2 * H:
        return BANDS['n40']
    if s >= 22 * H or s < 4 * H:
        return BANDS['n20']
    return BANDS['day']


def _boundaries(t0, t1):
    out = []
    d = math.floor(t0 / DAYS) * DAYS
    while d <= t1:
        for m in (2 * H, 4 * H, 22 * H, 23 * H):
            b = d + m
            if t0 < b < t1:
                out.append(b)
        d += DAYS
    return out


def fare(board_sec, pieces, time_in_base=True):
    """board_sec: 탄 시각(그날 0시부터 초, 86400 넘어도 됨), pieces: [(len_m, dur_s), ...] 또는 [{'len':, 'dur':}]"""
    base = band_at(board_sec)[0]
    t, dist, slow = float(board_sec), 0.0, 0.0
    d_units = t_units = 0
    won = base
    len_m = dur_s = 0.0
    for p in pieces:
        L, T = (p['len'], p['dur']) if isinstance(p, dict) else p
        L, T = max(0.0, float(L or 0)), max(0.0, float(T or 0))
        if T <= 0 and L <= 0:
            continue
        len_m += L
        dur_s += T
        v = L / T if T > 0 else math.inf
        is_slow = v < SLOW_MPS
        cuts = [t, *_boundaries(t, t + T), t + T] if T > 0 else [t, t]
        for a, b in zip(cuts[:-1], cuts[1:]):
            frac = (b - a) / T if T > 0 else 1.0
            unit = band_at((a + b) / 2 if T > 0 else a)[1]
            d0, d1 = dist, dist + L * frac
            u0 = max(0, math.floor((d0 - BASE_M) / DIST_M + 1e-9))
            u1 = max(0, math.floor((d1 - BASE_M) / DIST_M + 1e-9))
            du = u1 - u0
            d_units += du
            won += du * unit
            if is_slow:
                span = b - a
                if not time_in_base and d0 < BASE_M:
                    span = 0.0 if d1 <= BASE_M else (b - a) * (d1 - BASE_M) / (d1 - d0)
                s0, s1 = slow, slow + span
                tu = math.floor(s1 / TIME_S + 1e-9) - math.floor(s0 / TIME_S + 1e-9)
                t_units += tu
                won += tu * unit
                slow = s1
            dist = d1
        t += T
    # 십원 단위에서 반올림(half up): JS Math.round와 같게
    fare_won = int(math.floor(won / 100 + 0.5)) * 100
    return {'fare': fare_won, 'raw': won, 'base': base, 'distUnits': d_units, 'timeUnits': t_units,
            'lenM': len_m, 'durS': dur_s}
