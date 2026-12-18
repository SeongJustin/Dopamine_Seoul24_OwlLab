"""회차(방향 바꾸기) 자리 찾기: 되돌아오는 길이 유턴이 안 되는 곳에서 방향을 바꾸지 않게 확인

정류소는 방향마다 따로 있음(길 건너 정류소는 다른 점). 그래서 버스가 방향을 뒤집는 것은
지금 다니는 노선이 실제로 뒤집는 자리에서만 가능하다고 봄:
  ① 기점 및 종점(차고지): 기존 노선 정류소 순서의 마지막 정류소에 들어와서 첫 정류소로 나감
  ② 회차 구간: 기존 노선 순서 안에서 앞 구간과 뒤 구간의 방향이 135도 넘게 꺾이는 구간(유턴, 블록 돌기, 회차지 포함)
새 노선은 ①②를 두 끝에서만 쓰고, 중간에서는 방향을 뒤집지 않게 함(rr_design.Graph에서 ② 구간을 빼고 길을 찾음).
"""
import numpy as np, pandas as pd

CITY = ('간선', '지선', 'N', '순환')
REV_DEG = 135.0       # 앞뒤 구간 방향 차이가 이보다 크면 '뒤집음'
REV_MAX_M = 800.0     # 뒤집는 구간 길이 상한(이보다 길면 다른 길로 가는 구간으로 봄)
MIN_SEG_M = 25.0      # 방향을 재는 구간의 최소 길이(같은 자리 정류소는 건너뜀)
TERM_MAX_M = 600.0    # 기점 및 종점: 마지막 정류소 ~ 첫 정류소 거리 상한
CS = np.cos(np.radians(37.55))


def to_m(lon, lat):
    return np.asarray(lon, float) * 111320.0 * CS, np.asarray(lat, float) * 110540.0


def _heading(P, i, step):
    """i번 점에서 step(+1 뒤 / -1 앞) 쪽으로 MIN_SEG_M 넘게 떨어진 첫 점까지의 방향(단위벡터). 없으면 None"""
    j = i + step
    while 0 <= j < len(P):
        v = (P[j] - P[i]) * step
        d = float(np.hypot(*v))
        if d >= MIN_SEG_M:
            return v / d
        j += step
    return None


def reversals(seq, xy):
    """정류소 순서 seq에서 방향을 뒤집는 구간 (i, i+1) 목록: 앞 구간(i-1→i)과 뒤 구간(i+1→i+2) 방향 차이 > REV_DEG, 구간 길이 ≤ REV_MAX_M.
    같은 정류소가 두 번 이어져도(i, i+1이 같은 점) 따로 처리하지 않고 같은 방향 조건(REV_DEG)으로 판정."""
    P = np.array([xy.get(int(s), (np.nan, np.nan)) for s in seq], float)
    out = []
    cth = np.cos(np.radians(REV_DEG))
    for i in range(0, len(seq) - 1):
        if np.isnan(P[i]).any() or np.isnan(P[i + 1]).any():
            continue
        if float(np.hypot(*(P[i + 1] - P[i]))) > REV_MAX_M:
            continue
        hin = _heading(P, i, -1)       # i로 들어오는 방향
        hout = _heading(P, i + 1, +1)  # i+1에서 나가는 방향
        if hin is None or hout is None:
            continue
        if float(hin @ hout) < cth:
            out.append(i)
    return out


def load(stops, route_seq):
    """반환: dict(xy=정류소 좌표(m), turnback=뒤집는 구간 집합{(a,b)}, opts=회차 가능 자리 표(arr, dep, kind, route, x, y))"""
    xs, ys = to_m(stops.lon.values, stops.lat.values)
    xy = {int(n): (float(x), float(y)) for n, x, y in zip(stops.node_id, xs, ys)}
    Q = route_seq[route_seq.rtype.astype(str).isin(CITY) & ~route_seq.route_nm.astype(str).str.contains('출근|퇴근')].sort_values(['route_id', 'seq'])  # 한 방향만 도는 출퇴근 노선 뺌
    turnback, rows = set(), []
    for (rid, nm), g in Q.groupby(['route_id', 'route_nm'], sort=False):
        seq = [int(s) for s in g.node_id.values]
        if len(seq) < 4:
            continue
        # ① 기점 및 종점: 마지막 정류소 → 첫 정류소(차고지에서 쉬고 다시 나감)
        rows.append({'arr': seq[-1], 'dep': seq[0], 'kind': '기점, 종점', 'route': nm})
        # ② 회차 구간
        for i in reversals(seq, xy):
            a, b = seq[i], seq[i + 1]
            if a != b:
                turnback.add((a, b))
            rows.append({'arr': a, 'dep': b, 'kind': '회차', 'route': nm})
    O = pd.DataFrame(rows)
    O['x'] = [xy.get(a, (np.nan, np.nan))[0] for a in O.arr]
    O['y'] = [xy.get(a, (np.nan, np.nan))[1] for a in O.arr]
    O = O.dropna(subset=['x'])
    # 기점 및 종점: 마지막 정류소와 첫 정류소가 TERM_MAX_M 안일 때만(차고지 한 곳에서 쉬고 나감): 멀면 한 방향 노선이나 자료 끝이 잘린 것
    da = np.array([np.hypot(xy[a][0] - xy[b][0], xy[a][1] - xy[b][1]) if (a in xy and b in xy) else np.inf for a, b in zip(O.arr, O.dep)])
    O = O[(O.kind != '기점, 종점') | (da <= TERM_MAX_M)]
    # 같은 (arr, dep)는 하나로(쓰는 노선 이름은 모음)
    O = O.groupby(['arr', 'dep', 'kind'], as_index=False).agg(route=('route', lambda s: ','.join(sorted(set(map(str, s)))[:6])), x=('x', 'first'), y=('y', 'first'))
    return {'xy': xy, 'turnback': turnback, 'opts': O}


def near_opts(O, x, y, r_m=1500.0, k=3, sep_m=300.0):
    """회차 가능 자리 표 O에서 (x, y) r_m 안의 것을 가까운 순으로 k개(서로 sep_m 넘게 떨어진 것만)"""
    d = np.hypot(O.x.values - x, O.y.values - y)
    o = np.argsort(d)
    pick = []
    for i in o:
        if d[i] > r_m or len(pick) >= k:
            break
        if all(np.hypot(O.x.values[i] - O.x.values[j], O.y.values[i] - O.y.values[j]) > sep_m for j in pick):
            pick.append(i)
    return O.iloc[pick].assign(d_m=d[pick]).reset_index(drop=True)


def check_tour(T, tour, allowed):
    """새 노선 순환 경로(tour)에서 방향을 뒤집는 자리 중 allowed(정류소 순번 i: i→i+1 구간) 밖에 있는 것을 돌려줌"""
    bad = []
    for i in reversals(tour, T['xy']):
        if i not in allowed:
            bad.append(i)
    for i, (a, b) in enumerate(zip(tour[:-1], tour[1:])):
        if (a, b) in T['turnback'] and i not in allowed and i not in bad:
            bad.append(i)
    return sorted(bad)
