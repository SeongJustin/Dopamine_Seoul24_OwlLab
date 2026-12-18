"""반딧불이01 → N버스 갈아타기 연결 파일 만들기: 공동 탐색(vec_joint, 환경 변수 OPT2_FF)용

반딧불이 시각은 실제 운행 재구성(firefly_tt, 가장 최근 밤)을 고정으로 쓰고, N버스 출발을 그에 맞춰 옮길 수 있게 함.
연결 = 반딧불이 정류소(가상 정류소 제외)에서 직선 300m 안 N버스 정류소(노선 및 방향별 가장 가까운 곳).
도착 = 반딧불이 회차 k가 그 정류소를 지난 실제 시각 + 걷기(직선 ÷ 1.2m/s + 1분).
흐름(가정: 반딧불이에서 N버스로 갈아타는 사람 수 자료가 없음): 반딧불이 1회에 N버스로 갈아타는 사람을 X명(기본 10명)으로 두고,
  연결마다 그 N노선이 그 정류소에서 밤새 태우는 승객 수(8~10월 카드) 비례로 나눔.
결과: data/firefly_links_<he|wd>.json (노선별 묶음: N 정류소 번호, 회차 × 연결 도착 시각, 흐름)
사용: python scripts/opt2/firefly_links.py <he|wd> [X=10]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg  # 자료 및 기록 폴더 준비
import json
import numpy as np, pandas as pd
import firefly_xfer as fx

D = fx.D


def main():
    key = sys.argv[1]
    nt = {'he': '휴일전날', 'wd': '평일'}[key]
    X = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    ff, ffpath, dsrc, total_m = fx.load_ff()
    act, actname = fx.load_act()
    if act is None:
        raise SystemExit('반딧불이 실제 운행 재구성(firefly_tt)이 없습니다.')
    trips = sorted(act)
    routes = json.load(open(f"{D}/routes.json", encoding='utf-8'))
    sh = pd.read_parquet(f"{D}/stop_hour.parquet")
    bsum = sh[sh.ntype == nt].groupby(['route', 'seq']).board.sum()
    pairs = []
    for _, s in ff.iterrows():
        if '가상' in str(s['stationNm']):
            continue
        for rt, info in routes.items():
            best = {}
            for i, st in enumerate(info['stops']):
                d = fx.hav(float(s['gpsX']), float(s['gpsY']), st['x'], st['y'])
                if d <= fx.WALK_MAX:
                    kk = st.get('dir', '')
                    if kk not in best or d < best[kk][1]:
                        best[kk] = (i, d)
            for dr, (i, d) in best.items():
                pairs.append((int(s['seq']), float(s['frac']), rt, i, d / fx.WALK_V / 60 + fx.WALK_ADD, float(bsum.get((rt, i + 1), 0.0))))
    w = np.array([p[5] for p in pairs])
    w = w / w.sum() if w.sum() > 0 else np.full(len(pairs), 1.0 / len(pairs))
    groups = {}
    for (fseq, frac, rt, i, walk, _), wi in zip(pairs, w):
        g = groups.setdefault(rt, {'route': rt, 'ib': [], 'arr': [[] for _ in trips], 'F': [[] for _ in trips]})
        g['ib'].append(int(i))
        for kk, k in enumerate(trips):
            g['arr'][kk].append(round(fx.arr_of(act, kk, fseq, act[k][1], frac) + walk, 3))
            g['F'][kk].append(round(X * float(wi), 6))
    out = {'meta': {'night': nt, 'firefly': actname, 'stations': os.path.basename(ffpath), 'pax_per_trip': X,
                    'pairs': len(pairs), 'trips': len(trips), 'walk_max_m': fx.WALK_MAX,
                    'note': '반딧불이 시각 고정(실제 운행), 흐름은 가정(1회 X명을 N노선 승차 비례로 나눔)'},
            'groups': list(groups.values())}
    fn = f"{D}/firefly_links_{key}.json"
    json.dump(out, open(fn, 'w', encoding='utf-8'), ensure_ascii=False)
    print(f'{nt}: 연결 {len(pairs)}개, N노선 {len(groups)}개, 회차 {len(trips)}, 1회 {X:g}명(밤 {X * len(trips):g}명) → {os.path.basename(fn)}')


if __name__ == '__main__':
    main()
