"""구간 도로선이 고속국도 및 도시고속도로를 달리는 길이 재기와, 노선 후보에서 뺄 도시고속도로 구간 표

- ITS 전국표준노드링크(20261111) 서울 둘레 링크 중 ROAD_RANK 101(고속국도) 및 102(도시고속도로)
- ROAD_TYPE 000(일반) 및 003(교량)만 '지상': 001(고가), 002(지하), 004(터널) 링크 아래 및 위를 지나는 일반 도로를 잘못 잡지 않게 따로 셈
- 구간 도로선을 10m 간격 점으로 찍고, 고속도로 링크 점(10m 간격)에서 15m 안인 점들의 길이를 셈
- 뺄 구간: 지상 고속도로 길이가 300m 이상인 구간. 한강 다리를 건너는 구간(두 정류소가 모두 서울이고 한쪽만 한강 북쪽 구:
  rr5.Net5와 같은 판정)은 1km 이상일 때만 뺌
결과: data/edge_expwy.pkl {(a, b): (지상 고속도로 길이 m, 모든 고속도로 링크 길이 m)}
      data/expwy_bad.pkl {(a, b), …} 뺄 구간(rr_r2_pool5.py가 읽어 rr5.Net5의 bad_edges로 넘김)
사용: python rr_expwy.py [seoul_links.pkl]   길이를 재고 두 파일을 모두 씀
      python rr_expwy.py --bad-only          이미 있는 edge_expwy.pkl로 expwy_bad.pkl만 다시 만듦
"""
import os, sys, pickle, math
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rrcfg
from rr5 import NORTH_GU

CS = math.cos(math.radians(37.55))
MXY = np.array([111320.0 * CS, 110540.0])
GROUND_M, BRIDGE_GROUND_M = 300.0, 1000.0      # 뺄 구간의 지상 고속도로 길이: 보통 구간 및 한강 다리를 건너는 구간


def dens(P, step=10.0):
    seg = np.hypot(*np.diff(P, axis=0).T)
    L = np.r_[0.0, np.cumsum(seg)]
    if L[-1] <= 0:
        return P[:1]
    t = np.r_[np.arange(0.0, L[-1], step), L[-1]]
    return np.c_[np.interp(t, L, P[:, 0]), np.interp(t, L, P[:, 1])]


def measure(links_path):
    """구간마다 (지상 고속도로 길이 m, 모든 고속도로 링크 길이 m)"""
    links = pickle.load(open(links_path, 'rb'))
    gp, ap = [], []
    for rec, ll in links:
        if str(rec.get('ROAD_RANK')) not in ('101', '102'):
            continue
        P = dens(np.asarray(ll) * MXY)
        ap.append(P)
        if str(rec.get('ROAD_TYPE')) in ('000', '003'):
            gp.append(P)
    tg, ta = cKDTree(np.vstack(gp)), cKDTree(np.vstack(ap))
    geo = pickle.load(open(os.path.join(rrcfg.RRD, 'edge_geo.pkl'), 'rb'))
    out = {}
    for k, e in geo.items():
        Q = dens(e['pts'])
        dg, _ = tg.query(Q, distance_upper_bound=15.0)
        da, _ = ta.query(Q, distance_upper_bound=15.0)
        step = e['L'] / max(len(Q) - 1, 1)
        out[k] = (float(np.isfinite(dg).sum() * step), float(np.isfinite(da).sum() * step))
    return out


def bad_edges(ex, stops):
    """뺄 구간 {(a, b)}: 지상 고속도로 길이(ex 값의 [0])가 300m 이상, 한강 다리를 건너는 구간은 1km 이상.
    ex = edge_expwy.pkl 사전, stops = stops.parquet(node_id 및 dong: 행정동 코드 앞 5자리가 구)"""
    gu = dict(zip(stops.node_id.astype(int), stops.dong.astype(str).str[:5]))
    bad = set()
    for (a, b), v in ex.items():
        ga, gb = gu.get(int(a), ''), gu.get(int(b), '')
        cross = ga.startswith('11') and gb.startswith('11') and ((ga in NORTH_GU) != (gb in NORTH_GU))
        if float(v[0]) >= (BRIDGE_GROUND_M if cross else GROUND_M):
            bad.add((int(a), int(b)))
    return bad


def main():
    args = [x for x in sys.argv[1:] if not x.startswith('--')]
    ex_path = os.path.join(rrcfg.RRD, 'edge_expwy.pkl')
    if '--bad-only' in sys.argv:
        out = pickle.load(open(ex_path, 'rb'))
    else:
        out = measure(args[0] if args else os.path.join(rrcfg.RRD, 'seoul_links.pkl'))
        pickle.dump(out, open(ex_path, 'wb'))
        v = np.array(list(out.values()))
        print('구간', len(out), '| 지상 고속도로 300m 이상:', int((v[:, 0] >= 300).sum()), '| 모든 고속도로 링크 300m 이상:', int((v[:, 1] >= 300).sum()),
              '| 지상 100~300m:', int(((v[:, 0] >= 100) & (v[:, 0] < 300)).sum()))
    bad = bad_edges(out, pd.read_parquet(os.path.join(rrcfg.RRD, 'stops.parquet'), columns=['node_id', 'dong']))
    pickle.dump(bad, open(os.path.join(rrcfg.RRD, 'expwy_bad.pkl'), 'wb'))
    print('뺄 구간(expwy_bad.pkl):', len(bad))


if __name__ == '__main__':
    main()
