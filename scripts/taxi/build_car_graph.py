# -*- coding: utf-8 -*-
"""택시 주행용 차도 그래프

자료: 02_가공데이터/지도_도로망/서울_도로망.gpkg(표준노드링크, 링크 65,900, 노드 47,672, 방향마다 따로 된 링크)
  - 표준노드링크는 한 방향씩 링크가 따로 있고 분리 차도는 노드도 따로라, 같은 노드 쌍을 거꾸로 가진 링크가 0.1%뿐임.
    그대로 방향 그래프로 씀(일방통행이 저절로 반영). 서로 오갈 수 있는 가장 큰 강연결 요소(노드 약 94%)와, 거기서 갈 수 있거나 거기로 올 수 있는
    링크(서울 경계에서 밖으로 나가거나 밖에서 들어오는 한 방향 링크)를 남김.
  - REST_VEH 5는 대부분 자동차전용도로(올림픽대로, 강변북로 등, 이륜차와 보행 금지로 봄) → 택시는 다님. 막지 않음.
속도: B0 앱용 표(b0_latest_8w.parquet, TOPIS 서비스링크 × 시각 × 밤 유형)를 OA-15061 매핑으로 표준링크에 붙임.
  관측 없는 링크 = 관측 링크의 (도로 등급, 차로 수) 시각별, 유형별 중앙값 → 없으면 도로 등급 → 전체 중앙값.
  링크 시간 = 길이 ÷ 속도. 정차 시간은 따로 두지 않음(평균 속도에 이미 신호 대기가 들어 있음; 요금의 시간 단위는 적게 셀 수 있음: 한계).
출력: 02_가공데이터/택시_따릉이/car_graph/
  nodes.parquet  idx, node_id, lon, lat
  edges.parquet  u, v(노드 idx), link_id, len_m, rank, lanes, vmax, observed(0/1), v_<he|wd>_<hh>(km/h, 21~05시)
  _README.txt    만든 때, 개수, 관측 비율
"""
import os, struct, time
import numpy as np, pandas as pd, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
GPKG = os.path.join(BASE, '02_가공데이터', '지도_도로망', '서울_도로망.gpkg')
MAP = os.path.join(BASE, '01_원천데이터', '도로속도_TOPIS', 'OA-15061_교통소통표준링크매핑정보_20250306.xlsx')
B0 = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'topis_speed', 'b0_latest_8w.parquet')
OUT = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'car_graph')
HOURS = [21, 22, 23, 0, 1, 2, 3, 4, 5]


def gpkg_point(blob):
    """GeoPackage 점 → (x, y). 머리(8바이트 + 봉투) 뒤 WKB 점"""
    flags = blob[3]
    env = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}[(flags >> 1) & 7]
    wkb = blob[8 + env:]
    bo = '<' if wkb[0] == 1 else '>'
    return struct.unpack(bo + 'dd', wkb[5:21])


def main():
    t0 = time.time()
    c = sqlite3.connect(GPKG)
    L = pd.read_sql('select LINK_ID, F_NODE, T_NODE, ROAD_RANK, "차로수(한방향)" as lanes, "제한속도" as vmax, "길이_m" as len_m from "링크_전체"', c)
    N = pd.read_sql('select NODE_ID, geom from "노드"', c)
    xy = np.array([gpkg_point(g) for g in N['geom']])
    N = pd.DataFrame({'node_id': N['NODE_ID'], 'lon': xy[:, 0], 'lat': xy[:, 1]})
    # 가장 큰 강연결 요소 + 그 요소에서 갈 수 있는 곳(나가는 쪽) + 그 요소로 갈 수 있는 곳(들어오는 쪽)
    # 강연결만 남기면 서울 경계의 한 방향 링크(남태령역 앞 과천대로처럼 서울 밖으로 나가거나 밖에서 들어오는 링크)가 빠져
    #   시범 역 남태령역 700m 안에 택시 승하차점이 하나도 없게 됨. 나가는 쪽 링크는 내리기만, 들어오는 쪽 링크는 타기만 쓸모가 있고
    #   그렇지 않은 쓰임(나가는 쪽에서 타기 등)은 길 찾기에서 닿지 못해 저절로 빠짐.
    import networkx as nx
    G = nx.DiGraph()
    G.add_edges_from(zip(L.F_NODE, L.T_NODE))
    scc = max(nx.strongly_connected_components(G), key=len)
    s0 = next(iter(scc))
    reach = nx.descendants(G, s0) | nx.ancestors(G, s0) | {s0}
    print(f'강연결 노드 {len(scc):,} → 나가는 쪽과 들어오는 쪽까지 {len(reach):,}', flush=True)
    keep = L.F_NODE.isin(reach) & L.T_NODE.isin(reach)
    L = L[keep].reset_index(drop=True)
    nodes = N[N.node_id.isin(reach)].reset_index(drop=True)
    miss = len(reach) - len(nodes)
    nscc = int(nodes.node_id.isin(scc).sum())
    nodes['idx'] = np.arange(len(nodes), dtype=np.int32)
    ni = dict(zip(nodes.node_id, nodes.idx))
    L = L[L.F_NODE.isin(ni) & L.T_NODE.isin(ni)].reset_index(drop=True)
    L['u'] = L.F_NODE.map(ni).astype(np.int32)
    L['v'] = L.T_NODE.map(ni).astype(np.int32)
    L['rank'] = L.ROAD_RANK.astype(int)
    L['lanes'] = pd.to_numeric(L.lanes, errors='coerce').fillna(1).clip(1, 6).astype(np.int8)
    L['vmax'] = pd.to_numeric(L.vmax, errors='coerce').fillna(30).astype(np.int16)
    # 속도
    M = pd.read_excel(MAP, dtype={'서비스링크': str, '표준링크아이디': str})
    M = M.rename(columns={'서비스링크': 'svc', '표준링크아이디': 'link'})[['svc', 'link']].drop_duplicates('link')
    B = pd.read_parquet(B0)
    B['svc'] = B['link'].astype(str)
    W = B.pivot_table(index='svc', columns=['ntype', 'hour'], values='v_kmh')
    W.columns = [f'v_{t}_{h:02d}' for t, h in W.columns]
    vcols = [f'v_{t}_{h:02d}' for t in ('he', 'wd') for h in HOURS]
    W = W.reindex(columns=vcols)
    S = M.merge(W, left_on='svc', right_index=True, how='inner').drop(columns='svc').set_index('link')
    L = L.merge(S, left_on='LINK_ID', right_index=True, how='left')
    L['observed'] = L[vcols].notna().any(axis=1).astype(np.int8)
    obs = L[L.observed == 1]
    for col in vcols:
        g1 = obs.groupby(['rank', 'lanes'])[col].median()
        g2 = obs.groupby('rank')[col].median()
        allm = obs[col].median()
        f = L[col].isna()
        v1 = pd.Series([g1.get((r, n), np.nan) for r, n in zip(L.loc[f, 'rank'], L.loc[f, 'lanes'])], index=L.index[f])
        v2 = L.loc[f, 'rank'].map(g2)
        L.loc[f, col] = v1.fillna(v2).fillna(allm)
        L[col] = L[col].clip(lower=5.0).astype(np.float32)
    E = L[['u', 'v', 'LINK_ID', 'len_m', 'rank', 'lanes', 'vmax', 'observed'] + vcols].rename(columns={'LINK_ID': 'link_id'})
    E['len_m'] = E['len_m'].astype(np.float32)
    os.makedirs(OUT, exist_ok=True)
    for df, name in ((nodes[['idx', 'node_id', 'lon', 'lat']], 'nodes'), (E, 'edges')):
        p = os.path.join(OUT, f'{name}.parquet')
        df.to_parquet(p + '.tmp', index=False)
        os.replace(p + '.tmp', p)
    km = E.len_m.sum() / 1000
    lines = [f'만든 때 {time.strftime("%Y-%m-%d %H:%M")}, scripts/taxi/build_car_graph.py',
             f'노드 {len(nodes):,}(강연결 요소 {nscc:,} + 거기서 나가는 쪽과 거기로 들어오는 쪽, 노드 표에 없는 {miss}개 뺌), 링크 {len(E):,}, {km:,.0f}km',
             f'TOPIS 관측 링크 {int(E.observed.sum()):,}개({E.observed.mean():.1%}), 길이 비율 {E.len_m[E.observed == 1].sum() / E.len_m.sum():.1%}',
             f'0시 속도 중앙값(길이 가중 아님): he {E.v_he_00.median():.1f}, wd {E.v_wd_00.median():.1f}km/h, 관측 링크만 he {E[E.observed == 1].v_he_00.median():.1f}km/h',
             f'{time.time() - t0:.0f}초']
    open(os.path.join(OUT, '_README.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
