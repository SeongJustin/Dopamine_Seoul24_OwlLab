# -*- coding: utf-8 -*-
"""1단계 환승 진단 숫자를 결과 파일과 가공 자료로 다시 셈 (읽기만 함, 원래 파일은 고치지 않음).

1단계 환승 모형(v2)의 숫자를 세 갈래로 다시 셈:
  A. 환승 대기 요약(33,218, 24.1, 18.2, 21.4%/21.3%, 242곳): 1단계 결과 표 `03_결과물/2_환승대기시간표_전체.csv`에서 다시 셈
     + 표 안 논리 점검: 정류장시간표 시트의 통과 시각으로 '다음 버스'와 '대기(분)'를 다시 구해 맞춰 봄
     + 노드 정의(반경 150m, 같은 이름 400m, 지름 450m) 점검과 단순 재구현(묶음 수)
  B. τ 0.73, 19.4%: STCIS 원자료(`01_원천데이터/STCIS/STCIS_시군구_시간대_환승통행·수단통행_20261114.csv`, 12KB 한 파일)와
     `3_정류장별_야간_환승대기인원.xlsx`의 노드×시간대 시트로 보정식을 다시 풂
  C. 1,743 대 1,143(상관 0.94, 환승시간 13.4분): 모형 값은 3번 xlsx에서, 실측 값은 가공 자료
     `02_가공데이터/실측_TOPIS/환승_N_월별_정류장쌍_22-05시.csv`(OA-21221을 scripts/extract_topis.py와 agg_trnsf.py로 줄인 것)에서 다시 셈
사용: python scripts/review1217/c2_stage1_transfer.py
출력: 04_실행파일_메모/결과메모/검토반영_20261217/C2_1단계환승_재현.md, .json
"""
import os, json, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(HERE, '..', '..'))
R1 = os.path.join(PROJ, '03_결과물')
OUT = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '검토반영_20261217')
F_WAIT_CSV = os.path.join(R1, '2_환승대기시간표_전체.csv')
F_WAIT_X = os.path.join(R1, '2_환승노드_다음버스_대기시간표.xlsx')
F_VOL_X = os.path.join(R1, '3_정류장별_야간_환승대기인원.xlsx')
F_TOPIS_X = os.path.join(R1, '6_실측검증_TOPIS.xlsx')
F_STCIS = os.path.join(PROJ, '01_원천데이터', 'STCIS', 'STCIS_시군구_시간대_환승통행·수단통행_20261114.csv')
F_PAIRS = os.path.join(PROJ, '02_가공데이터', '실측_TOPIS', '환승_N_월별_정류장쌍_22-05시.csv')
F_NIGHTS = os.path.join(PROJ, '02_가공데이터', '실측_TOPIS', '환승_N_밤별_시간대합계.csv')
F_STOPS = os.path.join(PROJ, 'scripts', 'n_route_stops.csv')


def nmin(s):
    """'HH:MM' → 밤 분(12시 전이면 +24시간)."""
    if not isinstance(s, str) or ':' not in s:
        return np.nan
    h, m = s.strip().split(':')[:2]
    h, m = int(h), int(m)
    return (h + 24 if h < 12 else h) * 60 + m


def hav(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2) - np.radians(lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * r * np.arcsin(np.sqrt(a))


def part_a(res):
    d = pd.read_csv(F_WAIT_CSV, encoding='utf-8-sig', dtype=str, keep_default_na=False)
    d['w'] = pd.to_numeric(d['대기(분)'], errors='coerce')
    par = d['병행구간'].str.strip() != ''
    npar = d[~par]
    x = npar['w'].dropna()
    a = dict(rows_all=len(d), rows_parallel=int(par.sum()), rows_nonparallel=len(npar),
             nonpar_with_next_bus=int(len(x)), nonpar_no_next_bus=int(npar['w'].isna().sum()),
             mean=round(float(x.mean()), 3), median=round(float(x.median()), 3),
             share_ge30=round(float((x >= 30).mean()), 5), share_gt30=round(float((x > 30).mean()), 5),
             n_ge30=int((x >= 30).sum()), n_eq30=int((x == 30).sum()),
             share_ge30_without_eq30=round(float(((x >= 30).sum() - (x == 30).sum()) / len(x)), 5),
             nodes_in_table=int(d['노드ID'].nunique()), nodes_nonparallel=int(npar['노드ID'].nunique()))
    xa = d['w'].dropna()
    a['all_rows_mean'] = round(float(xa.mean()), 3); a['all_rows_median'] = round(float(xa.median()), 3)
    a['all_rows_share_ge30'] = round(float((xa >= 30).mean()), 5)
    # 하차 시각대별(병행 제외)
    hh = npar['하차시각'].str.slice(0, 2)
    by = npar.assign(h=hh).groupby('h')['w'].agg(['size', 'count', 'mean', 'median', lambda s: (s >= 30).mean()])
    by.columns = ['rows', 'with_bus', 'mean', 'median', 'ge30']
    order = sorted(by.index, key=lambda h: (int(h) + 24) if int(h) < 12 else int(h))
    a['by_alight_hour'] = {h: {k: (round(float(v), 3) if isinstance(v, (float, np.floating)) else int(v)) for k, v in by.loc[h].items()} for h in order}
    # 노선쌍요약 시트(병행 제외)로 다시 셈: 쌍마다 반올림 전 횟수
    ps = pd.read_excel(F_WAIT_X, sheet_name='노선쌍요약', dtype={'병행구간': str})
    pn = ps[ps['병행구간'].isna() | (ps['병행구간'].astype(str).str.strip().isin(['', 'nan']))]
    a['pairsheet'] = dict(pairs=int(len(pn)), conn=int(pn['연결횟수'].sum()), alight=int(pn['하차횟수'].sum()),
                          ge30=int(pn['대기30분이상(회)'].sum()),
                          share_ge30=round(float(pn['대기30분이상(회)'].sum() / pn['연결횟수'].sum()), 5),
                          mean_w=round(float((pn['평균대기(분)'] * pn['연결횟수']).sum() / pn['연결횟수'].sum()), 3))
    # 표 안 논리 점검: 정류장시간표의 통과 시각으로 다음 버스와 대기를 다시 구함
    st = pd.read_excel(F_WAIT_X, sheet_name='정류장시간표', dtype=str)
    tab = {}
    for _, r in st.iterrows():
        ts = sorted(nmin(t) for t in str(r['통과 시각(모델)']).split(',') if ':' in t)
        tab[(r['노드ID'], r['노선'], r['방향'], r['정류장'])] = np.array(ts, float)
    t_al = d['하차시각'].map(nmin).to_numpy(float)
    walk = pd.to_numeric(d['도보(분)'], errors='coerce').fillna(0).to_numpy(float)
    nb = d['다음버스'].map(nmin).to_numpy(float)
    keys = list(zip(d['노드ID'], d['환승노선'], d['환승방향'], d['승차정류장']))
    miss = 0; ok_exact = 0; ok_loose = 0; chk = 0; none_ok = 0; none_chk = 0; wbad = 0; wchk = 0
    for i, k in enumerate(keys):
        arr = tab.get(k)
        if arr is None:
            miss += 1; continue
        e = t_al[i] + walk[i] + 1.0
        nxt = arr[arr >= e - 1e-9]; nxt2 = arr[arr >= e - 1.0 - 1e-9]   # 1분 너그럽게(시각이 분 단위로 반올림돼 있음)
        if np.isnan(nb[i]):
            none_chk += 1; none_ok += int(len(nxt2) == 0 or len(nxt) == 0)
            continue
        chk += 1
        ok_exact += int(len(nxt) > 0 and abs(nxt[0] - nb[i]) < 0.5)
        ok_loose += int((len(nxt) > 0 and abs(nxt[0] - nb[i]) < 0.5) or (len(nxt2) > 0 and abs(nxt2[0] - nb[i]) < 0.5))
        if not np.isnan(d['w'].iat[i]):
            wchk += 1; wbad += int(abs(d['w'].iat[i] - (nb[i] - t_al[i])) > 1.0)
    a['logic_check'] = dict(rows_checked=chk, key_missing=miss, next_bus_exact=ok_exact, next_bus_within_1min_rule=ok_loose,
                            next_bus_match_rate=round(ok_loose / max(chk, 1), 5),
                            no_bus_rows=none_chk, no_bus_consistent=none_ok,
                            wait_eq_next_minus_alight_within_1min=wchk - wbad, wait_checked=wchk)
    # 전체 행 수 교차 확인: 정류장시간표 통과 횟수 × 같은 노드의 다른 노선 방향 수
    st['n'] = pd.to_numeric(st['통과 횟수'], errors='coerce').fillna(0)
    tot = 0
    for nid, g in st.groupby('노드ID'):
        rd = g[['노선', '방향']].drop_duplicates()
        for _, r in g.iterrows():
            tot += r['n'] * int((rd['노선'] != r['노선']).sum())
    a['rows_from_stop_timetable'] = int(tot)
    res['A'] = a


def part_nodes(res):
    nd = pd.read_excel(F_WAIT_X, sheet_name='환승노드', dtype=str)
    s = pd.read_csv(F_STOPS, dtype=str, encoding='utf-8-sig')
    s['lat'] = s['lat'].astype(float); s['lon'] = s['lon'].astype(float)
    ars_xy = s.groupby('ars')[['lat', 'lon']].first()
    ars_rt = s.groupby('ars')['route'].agg(lambda v: set(v))
    ars_nm = s.groupby('ars')['stop_name'].first()
    over450 = []; lt2 = []; unk = 0
    for _, r in nd.iterrows():
        arss = [p.split(':')[0].strip() for p in str(r['포함 정류장(ARS:정류장명)']).split(' / ') if ':' in p]
        arss_k = [x for x in arss if x in ars_xy.index]
        unk += len(arss) - len(arss_k)
        if len(arss_k) >= 2:
            la, lo = ars_xy.loc[arss_k, 'lat'].to_numpy(), ars_xy.loc[arss_k, 'lon'].to_numpy()
            dm = hav(la[:, None], lo[:, None], la[None, :], lo[None, :]).max()
            if dm > 450.5:
                over450.append((r['노드ID'], round(float(dm), 1)))
        if int(r['노선수']) < 2:
            lt2.append(r['노드ID'])
    # 단순 재구현: 정류장 사이 150m 이내 또는 같은 이름 400m 이내를 잇고(합집합) 묶음마다 노선 2개 이상이면 노드
    A = list(ars_xy.index)
    la, lo = ars_xy['lat'].to_numpy(), ars_xy['lon'].to_numpy()
    D = hav(la[:, None], lo[:, None], la[None, :], lo[None, :])
    nm = ars_nm.reindex(A).to_numpy()
    same = nm[:, None] == nm[None, :]
    link = (D <= 150.0) | (same & (D <= 400.0))
    par = list(range(len(A)))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    ii, jj = np.where(np.triu(link, 1))
    for i, j in zip(ii, jj):
        a_, b_ = f(i), f(j)
        if a_ != b_:
            par[a_] = b_
    comp = {}
    for i in range(len(A)):
        comp.setdefault(f(i), []).append(i)
    sheet_of = {}
    for _, r in nd.iterrows():
        for p in str(r['포함 정류장(ARS:정류장명)']).split(' / '):
            if ':' in p:
                sheet_of[p.split(':')[0].strip()] = r['노드ID']
    n_nodes = 0; n_big = 0; unmatched = []; multi = []
    for c in comp.values():
        rts = set().union(*[ars_rt[A[i]] for i in c])
        if len(rts) >= 2:
            n_nodes += 1
            if len(c) >= 2 and D[np.ix_(c, c)].max() > 450:
                n_big += 1
            tn = {sheet_of[A[i]] for i in c if A[i] in sheet_of}
            if not tn:
                unmatched.append(f'{nm[c[0]]}({",".join(sorted(rts))})')
            elif len(tn) > 1:
                multi.append(sorted(tn))
    # '(가상)' 정류장(공항버스 고속도로 지점, 심야A21 가상 정류장)을 빼고 다시 센 묶음 수, 지름 450m 넘는 묶음을 시트 노드 수만큼 나눈 것으로 본 값
    real = [k for k in range(len(A)) if '(가상)' not in str(nm[k])]
    rs = set(real)
    n_real = 0; split_extra = 0; big_real = []
    for c in comp.values():
        c2 = [i for i in c if i in rs]
        if not c2:
            continue
        # 가상 정류장을 빼면 묶음이 끊길 수 있으므로 c2 안에서 다시 이어 붙임
        sub = {i: i for i in c2}

        def g(i):
            while sub[i] != i:
                sub[i] = sub[sub[i]]; i = sub[i]
            return i
        for x_ in range(len(c2)):
            for y_ in range(x_ + 1, len(c2)):
                if link[c2[x_], c2[y_]]:
                    p_, q_ = g(c2[x_]), g(c2[y_])
                    if p_ != q_:
                        sub[p_] = q_
        parts = {}
        for i in c2:
            parts.setdefault(g(i), []).append(i)
        for pc in parts.values():
            if len(set().union(*[ars_rt[A[i]] for i in pc])) >= 2:
                n_real += 1
                if len(pc) >= 2 and D[np.ix_(pc, pc)].max() > 450:
                    tn = {sheet_of[A[i]] for i in pc if A[i] in sheet_of}
                    big_real.append((sorted(tn), round(float(D[np.ix_(pc, pc)].max()), 1)))
                    split_extra += max(len(tn) - 1, 0)
    res['NODES'] = dict(nodes_in_sheet=int(len(nd)), stops_not_in_n_route_stops=int(unk), nodes_diameter_over_450m=over450,
                        nodes_with_lt2_routes=lt2, simple_reimpl_components_ge2_routes=n_nodes,
                        simple_reimpl_components_over_450m=n_big, n_stops=len(A),
                        simple_reimpl_unmatched=unmatched, simple_reimpl_spanning_several_sheet_nodes=multi,
                        nonvirtual_components_ge2_routes=n_real, nonvirtual_over_450m=big_real,
                        nonvirtual_plus_450m_splits=n_real + split_extra)


def part_b(res):
    s = pd.read_csv(F_STCIS, encoding='utf-8-sig', dtype=str)
    for c in ('전수단통행_발생', '환승통행_발생', '시내버스통행_발생'):
        s[c] = pd.to_numeric(s[c], errors='coerce')
    g = s[s['시간대'].isin(['02', '03'])]
    by = g.groupby('시간대')[['환승통행_발생', '전수단통행_발생', '시내버스통행_발생']].sum()
    share = float(g['환승통행_발생'].sum() / g['전수단통행_발생'].sum())
    nh = pd.read_excel(F_VOL_X, sheet_name='노드×시간대')
    h = nh[nh['시간대'].isin(['02시', '03시'])]
    base = float(h['환승기준량'].sum()); board_node = float(h['N승차_일평균'].sum()); est = float(h['N↔N 환승 추정(명/일)'].sum())
    # 분모 = 심야노선이 서는 모든 정류장의 02~03시 N승차(정류장별_심야승하차 시트): 시트의 0.2213은 이것으로 나옴
    sa = pd.read_excel(F_VOL_X, sheet_name='정류장별_심야승하차', dtype={'ARS': str})
    sa = sa[sa['노선'].notna() & sa['ARS'].notna()]
    board = float(sa['02시 승차'].sum() + sa['03시 승차'].sum())
    ratio = base / board
    t_over_b = share / (1 + share)                  # 환승통행 ÷ (승차 − 환승) = share → 환승 ÷ 승차
    tau = t_over_b / ratio
    ratio_node = base / board_node
    tau02 = t_over_b / ratio_node                   # (대조) 분모를 노드 정류장 승차만으로 했을 때
    # τ 20%일 때 모형 비율(시트: 4.7%, v1 비율 0.2245 기준)
    t20 = 0.2 * ratio
    t20v1 = 0.2 * 0.2245
    # 시트의 추정치가 τ × 기준량인지
    chk = float((nh['N↔N 환승 추정(명/일)'] - 0.73 * nh['환승기준량']).abs().max())
    gs = pd.read_excel(F_VOL_X, sheet_name='가정', header=None)
    tau_cell = gs.iloc[2, 1]
    res['B'] = dict(stcis_02={k: int(v) for k, v in by.loc['02'].items()}, stcis_03={k: int(v) for k, v in by.loc['03'].items()},
                    stcis_gu=int(g['시군구'].nunique()), share_02_03=round(share, 5),
                    node_base_02_03=round(base, 2), all_stop_board_02_03=round(board, 2), base_over_board=round(ratio, 5),
                    tau_from_share_over_linked_trips=round(tau, 4), tau_if_share_is_per_boarding=round(share / ratio, 4),
                    node_stop_board_02_03=round(board_node, 2), base_over_node_board=round(ratio_node, 5), tau_if_node_stops_only=round(tau02, 4),
                    model_share_at_tau20=round(t20 / (1 - t20), 4), model_share_at_tau20_v1ratio=round(t20v1 / (1 - t20v1), 4),
                    tau_cell_in_sheet=float(tau_cell),
                    est_minus_073xbase_maxabs=round(chk, 6), model_est_02_03_from_node_hour=round(est, 3))


def part_c(res):
    nd = pd.read_excel(F_WAIT_X, sheet_name='환승노드', dtype=str)
    s = pd.read_csv(F_STOPS, dtype=str, encoding='utf-8-sig')
    a2id = dict(zip(s['ars'], s['node_id']))
    id2node = {}
    for _, r in nd.iterrows():
        for p in str(r['포함 정류장(ARS:정류장명)']).split(' / '):
            ar = p.split(':')[0].strip()
            if ar in a2id:
                id2node[a2id[ar]] = r['노드ID']
    t0 = time.time()
    P = pd.read_csv(F_PAIRS, encoding='utf-8-sig', dtype={'월': str, '시간대': str, '하차_정류장/역사_ID': str, '승차_정류장/역사_ID': str})
    P = P[P['월'].isin(['2026-08', '2026-09', '2026-10']) & P['시간대'].isin(['02', '03'])]
    P['na'] = P['하차_정류장/역사_ID'].map(id2node); P['nb'] = P['승차_정류장/역사_ID'].map(id2node)
    same = P[P['na'].notna() & (P['na'] == P['nb'])]
    nstop = set(s['node_id'])                                    # N노선이 서는 모든 정류장(9자리 ID)
    both_n = P[P['하차_정류장/역사_ID'].isin(nstop) & P['승차_정류장/역사_ID'].isin(nstop) & ~(P['na'].notna() & (P['na'] == P['nb']))]
    nights_tbl = pd.read_csv(F_NIGHTS, encoding='utf-8-sig', dtype=str)
    nn = nights_tbl[(nights_tbl['밤'] >= '2026-08-01') & (nights_tbl['밤'] <= '2026-10-31')]['밤'].nunique()
    NN = 92
    meas = float(same['환승수'].sum()) / NN
    meas_time = float(same['가중시간합'].sum() / same['환승수'].sum()) / 60.0
    by_h = (same.groupby('시간대')['환승수'].sum() / NN).round(2).to_dict()
    per_node = same.groupby('na')['환승수'].sum() / NN
    # 모형(3번 xlsx 노드×시간대, 02시 + 03시)
    nh = pd.read_excel(F_VOL_X, sheet_name='노드×시간대')
    mod = nh[nh['시간대'].isin(['02시', '03시'])].groupby('노드ID')['N↔N 환승 추정(명/일)'].sum()
    j = pd.concat([mod.rename('model'), per_node.rename('meas')], axis=1).fillna(0.0)
    r_all = float(np.corrcoef(j['model'], j['meas'])[0, 1])
    j2 = j[(j['model'] > 0) | (j['meas'] > 0)]
    r_nz = float(np.corrcoef(j2['model'], j2['meas'])[0, 1])
    # 6번 xlsx 노드 시트(원래 결과)
    tx = pd.read_excel(F_TOPIS_X, sheet_name='환승_노드별_02-03시', dtype={'노드ID': str})
    tx = tx[tx['노드ID'].fillna('').str.startswith('T')]          # 합계, 상관, 설명 줄 빼기
    r_sheet = float(np.corrcoef(tx['모형 하룻밤(보정 73%)'], tx['실측 하룻밤'])[0, 1])
    m_sheet = tx.set_index('노드ID')['실측 하룻밤']
    cmp = pd.concat([m_sheet.rename('sheet'), per_node.rename('mine')], axis=1).fillna(0.0)
    in_sheet = set(tx['노드ID'])
    js = j[j.index.isin(in_sheet)]
    r_mine_sheetnodes = float(np.corrcoef(js['model'], js['meas'])[0, 1])
    sheet_nodes_model, sheet_nodes_meas = float(js['model'].sum()), float(js['meas'].sum())
    out_nodes = j[~j.index.isin(in_sheet) & ((j['model'] > 0) | (j['meas'] > 0))]
    res['C'] = dict(nights_in_night_table=int(nn), nights_used=NN, pairs_rows_same_node=int(len(same)),
                    measured_same_node_per_night=round(meas, 3), measured_by_hour=by_h,
                    measured_mean_transfer_time_min=round(meas_time, 3),
                    measured_other_location_N_to_N_per_night=round(float(both_n['환승수'].sum()) / NN, 3),
                    model_02_03_from_node_hour=round(float(mod.sum()), 3),
                    model_sheet_sum=round(float(tx['모형 하룻밤(보정 73%)'].sum()), 3),
                    measured_sheet_sum=round(float(tx['실측 하룻밤'].sum()), 3), sheet_nodes=int(len(tx)),
                    corr_mine_all_nodes=round(r_all, 4), corr_mine_nonzero_nodes=round(r_nz, 4), n_nodes_nonzero=int(len(j2)),
                    corr_sheet=round(r_sheet, 4),
                    mine_on_sheet_nodes=dict(model=round(sheet_nodes_model, 3), meas=round(sheet_nodes_meas, 3), corr=round(r_mine_sheetnodes, 4)),
                    nodes_not_in_sheet=dict(n=int(len(out_nodes)), model=round(float(out_nodes['model'].sum()), 3), meas=round(float(out_nodes['meas'].sum()), 3),
                                            max_node_total=round(float((out_nodes['model'] + out_nodes['meas']).max()), 3) if len(out_nodes) else 0.0),
                    node_level_max_abs_diff_vs_sheet=round(float((cmp.loc[cmp.index.isin(in_sheet), 'sheet'] - cmp.loc[cmp.index.isin(in_sheet), 'mine']).abs().max()), 6),
                    secs=round(time.time() - t0, 1))


def write_md(res):
    A, B, C, N = res['A'], res['B'], res['C'], res['NODES']
    L = ['# 1단계 환승 진단 숫자 다시 셈', '',
         f'스크립트 `scripts/review1217/c2_stage1_transfer.py`, {time.strftime("%Y-%m-%d %H:%M")}, 읽기만 함.', '',
         '## A. 환승 대기 요약 (출처 표 `03_결과물/2_환승대기시간표_전체.csv`)', '',
         '| 항목 | 다시 셈 | 앞서 적은 값 |', '|---|---|---|',
         f'| 전체 행(하차 회차 × 다른 노선 방향) | {A["rows_all"]:,} | 46,769 (README) |',
         f'| 병행 제외 행(= 환승 기회) | {A["rows_nonparallel"]:,} | 33,218 |',
         f'| 그 가운데 다음 버스가 있는 행 | {A["nonpar_with_next_bus"]:,} (없음 {A["nonpar_no_next_bus"]:,}) | (적혀 있지 않음) |',
         f'| 평균 대기 | {A["mean"]:.3f}분 | 24.1분 |', f'| 중앙값 | {A["median"]:.3f}분 | 18.2분 |',
         f'| 30분 이상(≥30) | {A["share_ge30"]:.4%} ({A["n_ge30"]:,}행) | 21.4%, 21.3%(적은 곳마다 다름) |',
         f'| 30분 초과(>30) | {A["share_gt30"]:.4%} | - |',
         f'| ≥30에서 표의 30.0(반올림 경계) {A["n_eq30"]}행을 뺀 값 | {A["share_ge30_without_eq30"]:.4%} | - |',
         f'| 노선쌍요약 시트(병행 제외 {A["pairsheet"]["pairs"]:,}쌍)로: 30분 이상 ÷ 연결 | {A["pairsheet"]["share_ge30"]:.4%} ({A["pairsheet"]["ge30"]:,}/{A["pairsheet"]["conn"]:,}) | - |',
         f'| 노선쌍요약 시트로: 평균 대기(연결 무게) | {A["pairsheet"]["mean_w"]:.3f}분 | - |',
         f'| 노드 수(표, 병행 제외) | {A["nodes_in_table"]}, {A["nodes_nonparallel"]} | 242곳 |',
         f'| 병행 포함 전체 평균, 중앙값, ≥30 | {A["all_rows_mean"]:.3f}, {A["all_rows_median"]:.3f}, {A["all_rows_share_ge30"]:.4%} | - |', '',
         '하차 시각대별(병행 제외, 승객 무게 없음):', '', '| 하차 시 | 행 | 버스 있음 | 평균 | 중앙값 | ≥30 |', '|---|---|---|---|---|---|']
    for h, v in A['by_alight_hour'].items():
        L.append(f'| {h} | {v["rows"]:,} | {v["with_bus"]:,} | {v["mean"]:.2f} | {v["median"]:.2f} | {v["ge30"]:.3f} |')
    lc = A['logic_check']
    L += ['', f'표 안 논리 점검(정류장시간표 시트의 통과 시각으로 다시 구함, 시각이 분 단위로 반올림돼 1분 너그럽게): 다음 버스 일치 {lc["next_bus_within_1min_rule"]:,}/{lc["rows_checked"]:,} ({lc["next_bus_match_rate"]:.2%}, 딱 맞음 {lc["next_bus_exact"]:,}), '
          f'열쇠 못 찾음 {lc["key_missing"]}, 대기 = 다음 버스 − 하차 시각(1분 안) {lc["wait_eq_next_minus_alight_within_1min"]:,}/{lc["wait_checked"]:,}, 다음 버스 없는 행 {lc["no_bus_consistent"]:,}/{lc["no_bus_rows"]:,}이 시간표와 맞음. '
          f'정류장시간표로 센 전체 행 수 {A["rows_from_stop_timetable"]:,}.', '',
         '노드 정의 점검(`scripts/n_route_stops.csv` 좌표): '
         f'시트 노드 {N["nodes_in_sheet"]}곳, 지름 450m 넘는 노드 {len(N["nodes_diameter_over_450m"])}곳 {N["nodes_diameter_over_450m"][:5]}, 노선 2개 미만 {len(N["nodes_with_lt2_routes"])}곳, 좌표 없는 ARS {N["stops_not_in_n_route_stops"]}개. '
         f'단순 재구현(150m 또는 같은 이름 400m로 이어 붙인 묶음 중 노선 2개 이상): {N["simple_reimpl_components_ge2_routes"]}곳(그 가운데 지름 450m 넘는 묶음 {N["simple_reimpl_components_over_450m"]}곳: 시트는 이것을 더 나눈 것으로 보이며, 나누는 규칙은 이 재구현에 넣지 않음). '
         f'시트 노드와 겹치지 않는 묶음 {len(N["simple_reimpl_unmatched"])}곳: {", ".join(N["simple_reimpl_unmatched"][:15])}; 시트 노드 여럿에 걸친 묶음 {len(N["simple_reimpl_spanning_several_sheet_nodes"])}곳: {N["simple_reimpl_spanning_several_sheet_nodes"][:8]}. '
         f'**\'(가상)\' 정류장을 빼면 {N["nonvirtual_components_ge2_routes"]}곳, 지름 450m 넘는 묶음 {N["nonvirtual_over_450m"]}을 시트처럼 나누면 {N["nonvirtual_plus_450m_splits"]}곳**(시트 242곳).', '',
         '## B. τ 0.73, 19.4% (STCIS 원자료, 3번 xlsx)', '',
         '| 항목 | 다시 셈 | 시트 값 |', '|---|---|---|',
         f'| 02시 환승통행_발생 / 전수단통행_발생(25개 구 합) | {B["stcis_02"]["환승통행_발생"]:,} / {B["stcis_02"]["전수단통행_발생"]:,} | 1,335 / 6,861 |',
         f'| 03시 | {B["stcis_03"]["환승통행_발생"]:,} / {B["stcis_03"]["전수단통행_발생"]:,} | 1,055 / 5,482 |',
         f'| 02~03시 환승통행 비율 | {B["share_02_03"]:.4%} | 19.4% |',
         f'| 02~03시 Σ환승기준량(노드) ÷ ΣN승차(심야노선 모든 정류장) | {B["node_base_02_03"]:.2f} ÷ {B["all_stop_board_02_03"]:.2f} = {B["base_over_board"]:.4f} | 0.2213 (가정 시트) |',
         f'| τ = [s/(1+s)] ÷ 비율 (모형 환승통행 비율 = 환승 ÷ (승차 − 환승)을 s에 맞춤) | {B["tau_from_share_over_linked_trips"]:.4f} | 0.733 → 73% |',
         f'| (대조) τ = s ÷ 비율 (환승 ÷ 승차 = s로 볼 때) | {B["tau_if_share_is_per_boarding"]:.4f} | - |',
         f'| (대조) 분모를 노드 정류장 승차({B["node_stop_board_02_03"]:.2f})로만 하면 비율, τ | {B["base_over_node_board"]:.4f}, {B["tau_if_node_stops_only"]:.4f} | - |',
         f'| τ 20%일 때 모형 비율(v2 비율, v1 비율 0.2245) | {B["model_share_at_tau20"]:.4%}, {B["model_share_at_tau20_v1ratio"]:.4%} | 4.7% |',
         f'| 시트 추정치 = 0.73 × 기준량 (최대 차) | {B["est_minus_073xbase_maxabs"]} | - |', '',
         '## C. 02~03시 같은 노드 안 N↔N 환승: 모형 1,743 대 실측 1,143', '',
         '| 항목 | 다시 셈 | 6번 xlsx |', '|---|---|---|',
         f'| 실측(OA-21221 가공 `환승_N_월별_정류장쌍_22-05시.csv`, 밤 2026-08~10, ÷{C["nights_used"]}밤) | {C["measured_same_node_per_night"]:.2f}명/밤 | 1,143.23(노드 시트), 1,146.64(시간대 시트) |',
         f'| 시간대별 실측 | {C["measured_by_hour"]} | 579.52, 567.12(시간대 시트) |',
         f'| 모형(3번 xlsx 노드×시간대 02시+03시 N↔N 환승 추정) | {C["model_02_03_from_node_hour"]:.2f} | 1,743.22(노드 시트), 1,747.07(시간대 시트) |',
         f'| 노드 시트에 있는 {C["sheet_nodes"]}곳만 합: 모형, 실측 | {C["mine_on_sheet_nodes"]["model"]:.2f}, {C["mine_on_sheet_nodes"]["meas"]:.2f} | 1,743.22, 1,143.23 |',
         f'| 노드 시트에 없는 노드(값이 0 아닌 것) | {C["nodes_not_in_sheet"]["n"]}곳, 모형 {C["nodes_not_in_sheet"]["model"]:.2f}, 실측 {C["nodes_not_in_sheet"]["meas"]:.2f}, 노드당 최대 {C["nodes_not_in_sheet"]["max_node_total"]:.2f} | - |',
         f'| 노드 상관(모형 vs 실측) | 시트 노드 {C["mine_on_sheet_nodes"]["corr"]:.4f}, 0 아닌 노드 {C["n_nodes_nonzero"]}곳 {C["corr_mine_nonzero_nodes"]:.4f} | 0.9420(노드 시트) |',
         f'| 실측 평균 환승시간(가중시간합 ÷ 환승수) | {C["measured_mean_transfer_time_min"]:.2f}분 | 13.4분 |',
         f'| 노드 밖(N정류장끼리, 같은 노드 아님) N↔N 실측 | {C["measured_other_location_N_to_N_per_night"]:.2f}명/밤 | 1,046.76(시간대 시트), 약 1,047 |',
         f'| 시트 노드별 실측: 시트 값과 가장 큰 차 | {C["node_level_max_abs_diff_vs_sheet"]} | - |',
         f'| 밤 표에 있는 2026-08-01~10-31 밤 수 | {C["nights_in_night_table"]} | 92 |', '']
    open(os.path.join(OUT, 'C2_1단계환승_재현.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n')


def main():
    os.makedirs(OUT, exist_ok=True)
    res = {}
    t0 = time.time()
    part_a(res); print(f'A {time.time() - t0:.0f}s', flush=True)
    part_nodes(res); print(f'N {time.time() - t0:.0f}s', flush=True)
    part_b(res); print(f'B {time.time() - t0:.0f}s', flush=True)
    part_c(res); print(f'C {time.time() - t0:.0f}s', flush=True)
    json.dump(res, open(os.path.join(OUT, 'C2_1단계환승_재현.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    write_md(res)
    print(json.dumps(res, ensure_ascii=False, indent=1, default=str)[:6000])


if __name__ == '__main__':
    main()
