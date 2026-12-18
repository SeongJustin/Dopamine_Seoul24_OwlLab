# -*- coding: utf-8 -*-
"""올빼미랩 콘솔 '노선 추가안' 탭 자료: data/console_plans.json 만들기
사용: python build_console_plans.py <프로젝트 폴더> <out.json>   (1분 안쪽)
- 안 비교(밤 유형별): 정밀 평가기 sim_v1의 밤별 값(결과메모/2단계_최적화_운행일)을 수요 × 1, k 0.25로 평균, 차이는 같은 밤 짝 차이.
  현행, 시간표만 및 공동 탐색 최종 안: scen_grid_final_he_fix 및 final_wd_rb(밤 51000~51799, 800벌)
  + 거점 기다리기: hold_holdout ..._k0.25_n1600_s71000(R1 − 없음, 밤 71000~72599). 최종 안 값에 기다리기 차이를 더해 씀(밤 묶음이 다름)
  운행 추가 +20~+160시간: scen_grid_cc1_supply(공동 탐색 곡선 jointgcc1_add*, 밤 91000~91399)
  목표 우선: scen_grid_jointgsopwe0t15_goal_*_n400의 joint(밤 13000~13399)
  운행비, 요금 수입 및 순비용: data/fare_offset.json(분담률 분석 탭과 같은 값, 밤 평균)
- 거점 기다리기 정책: holds_cell_refine ..._z1.json(R1), 정류소는 02_가공데이터/2단계_최적화/routes.json(stops 순번 = 0부터)
- 노선 추가안 R2 v2: out/eval5_op_p2(sens/decide_final.json, metrics.csv, first_1of1.csv 및 calib.json), 후보 out/pool5_v2,
  도로선 data/edge_geo.pkl(없는 구간은 정류소 직선).
  노선별 승차는 R2 평가기(rr_eval5_sens.detail_eval, 기본 설정)로 다시 셈: 합이 metrics.csv newroute_board와 같을 때만 씀.
  v1과 견줌: out/eval5_op(같은 파일들), 후보 out/pool5.
- 반딧불이 연계: 결과메모/2단계_노선재설계/ 아래 반딧불이 연계 결과 표(ff_link.py가 만든 md) + out/rl_op_xg320p64k128_ff12_seed*/rl_결과.json(노선),
  반딧불이 정류소는 data/firefly.json. 연계 = 새 노선 정류소가 반딧불이 정류소 300m 안(scripts/rr/ff_link.py와 같은 뜻).
시연용 계산값.
"""
import glob, json, math, os, pickle, re, sys, time
import numpy as np, pandas as pd

PROJ, OUT = sys.argv[1:3]
HERE = os.path.dirname(os.path.abspath(__file__))
APPD = os.path.normpath(os.path.join(HERE, '..', 'data'))
RES = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
RRM = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_노선재설계')
RRO = os.path.join(PROJ, '02_가공데이터', '2단계_노선재설계', 'out')
RRD = os.path.join(PROJ, '02_가공데이터', '2단계_노선재설계', 'data')
SRC = {}
R1, R5 = (lambda v: round(float(v), 1)), (lambda v: round(float(v), 5))


def rel(p):
    return os.path.relpath(p, PROJ).replace('\\', '/')


def src(key, p):
    if not os.path.exists(p):
        sys.exit(f'[멈춤] 없음: {p}')
    SRC[key] = rel(p)
    return p


# ---------------- 안 비교 ----------------
MET = ['J_user', 'mean_wait', 'p_wait_gt20', 'stranded', 'xfer_mean_wait']


def grid(path, plans, ds=1.0, k=0.25):
    """밤별 값 → 안마다 평균과 현행 대비 같은 밤 짝 차이(± se)"""
    d = pd.read_csv(path)
    d = d[(d.ds == ds) & (d.k == k)]
    seeds = sorted(d.seed.unique())
    out = {}
    for p in ['base'] + plans:
        q = d[d.name == p].set_index('seed').reindex(seeds)
        if q[MET].isna().any().any():
            sys.exit(f'[멈춤] {rel(path)}: {p}의 밤이 모자람')
        out[p] = q
    b = out['base']
    res = {}
    for p, q in out.items():
        r = {m: float(q[m].mean()) for m in MET}
        r['d'] = {m: float((q[m] - b[m]).mean()) for m in MET}
        r['se'] = {m: float((q[m] - b[m]).std(ddof=1) / math.sqrt(len(seeds))) for m in MET}
        res[p] = r
    return res, {'n': len(seeds), 'seed': f'{int(seeds[0])}~{int(seeds[-1])}'}


def holdout(path_diff):
    d = pd.read_csv(path_diff, encoding='utf-8-sig')
    r = d[(d['안'] == 'R1') & (d['기준'] == 'none')]
    if len(r) != 1:
        sys.exit(f'[멈춤] {rel(path_diff)}: R1 − none 줄이 없음')
    return r.iloc[0].to_dict()


FO = json.load(open(src('fare_offset', os.path.join(APPD, 'fare_offset.json')), encoding='utf-8'))
FOR = {r['id']: r for r in FO['rows'] + FO['curve']}


def money(fid):
    r = FOR[fid]
    return {'veh': round(r['veh'], 2), 'bus_h': R1(r['bus_hours']), 'cost': {k: round(v) for k, v in r['cost'].items()},
            'rev': {k: round(v) for k, v in r['rev'].items()}, 'net': {k: round(v) for k, v in r['net'].items()},
            'rec': r['recovery'].get('mid'), 'fo': fid, 'fo_name': r['name']}


ROUTES = json.load(open(src('routes', os.path.join(PROJ, '02_가공데이터', '2단계_최적화', 'routes.json')), encoding='utf-8'))
NT = {'he': ('휴일전날', '휴일 전날 밤', 'he_fix', 'jointgms10p15s16_optx_law', 's1'),
      'wd': ('평일', '평일 밤', 'wd_rb', 'jointgms10p15s16_optx_law_rb_final_wd', 's2')}
CC = [20, 40, 80, 160]
compare = {}
for nt, (kr, label, ftag, fin, hs) in NT.items():
    G1, g1 = grid(src(f'final_{nt}', os.path.join(RES, f'scen_grid_final_{ftag}_nights.csv')), ['tt', 'pl_' + fin])
    G2, g2 = grid(src(f'cc1_{nt}', os.path.join(RES, f'scen_grid_cc1_supply_{nt}_nights.csv')), [f'pl_jointgcc1_add{a}' for a in CC])
    G3, g3 = grid(src(f'goal_{nt}', os.path.join(RES, f'scen_grid_jointgsopwe0t15_goal_{kr}_n400_nights.csv')), ['joint'])
    tag = f'goal_{kr}_goal_{kr}_cem_warm_st_base+nov+dlnn_{hs}_h5_on_{fin}'
    H = holdout(src(f'hold_{nt}', os.path.join(RES, f'hold_holdout_{tag}_k0.25_n1600_s71000_diff.csv')))
    HM = pd.read_csv(src(f'hold_mean_{nt}', os.path.join(RES, f'hold_holdout_{tag}_k0.25_n1600_s71000_mean.csv')), encoding='utf-8-sig').set_index('안')
    # 최종 안 + 기다리기: 시간표 값(800밤) + 기다리기 차이(새 1600밤, 같은 시간표에서 R1 − 없음)
    j = G1['pl_' + fin]
    hd = {'J_user': H['d_J_user'], 'mean_wait': H['d_mean_wait'], 'p_wait_gt20': H['d_p_wait_gt20'], 'stranded': H['d_stranded'],
          'xfer_mean_wait': H['d_xfer_mean_wait']}
    jh = {m: j[m] + hd[m] for m in MET}
    jh['d'] = {m: j['d'][m] + hd[m] for m in MET}
    jh['se'] = {'J_user': math.hypot(j['se']['J_user'], float(H['se_J_user']))}
    # 평일 최종 안에서 현행 시간표로 되돌린 노선(노선 보호)
    sd = os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')
    rb = []
    if nt == 'wd':
        a = json.load(open(src('scen_rb', os.path.join(sd, f'scen_v6_{fin}_{kr}.json')), encoding='utf-8'))
        b = json.load(open(os.path.join(sd, f'scen_v6_jointgms10p15s16_optx_law_{kr}.json'), encoding='utf-8'))
        c = json.load(open(os.path.join(sd, f'scen_v6_base_{kr}.json'), encoding='utf-8'))
        rb = [r for r in a if a[r] != b.get(r) and a[r] == c.get(r)]
    hj = json.load(open(src(f'holds_{nt}', os.path.join(RES, f'holds_cell_refine_{tag}_z1.json')), encoding='utf-8'))
    rows = [
        dict(id='base', name='현행', sub='14노선, 140대', g='final', **G1['base']),
        dict(id='tt', name='시간표만', sub='운행 수 그대로, 출발 시각만', g='final', money={'cost': {'lo': 0, 'mid': 0, 'hi': 0}}, **G1['tt']),
        dict(id='joint', name='공동 탐색 최종 안', sub='시간표 s16' + (f" ({', '.join(rb)}은 현행 시간표로 되돌림)" if rb else ''), g='final',
             plan=fin, money={'cost': {'lo': 0, 'mid': 0, 'hi': 0}}, **j),
        dict(id='hold', name='+ 거점 기다리기', sub=f"최종 안에 거점 {len(hj['hubs'])}곳 기다리기(R1)", g='final+hold', money=money('joint'), **jh),
    ]
    for a in CC:
        rows.append(dict(id=f'cc{a}', name=f'운행 +{a}시간', sub='공동 탐색(시간표 함께)', g='cc1', plan=f'jointgcc1_add{a}', money=money(f'cc{a}'),
                         **G2[f'pl_jointgcc1_add{a}']))
    rows.append(dict(id='goal', name='목표 우선', sub='운행 크게 늘림 + 공동 탐색', g='goal', plan='jointgsopwe0t15_goal', money=money('goal_joint'), **G3['joint']))
    for r in rows:
        for m in MET:
            r[m] = round(r[m], 4)
        r['d'] = {m: round(v, 4) for m, v in r['d'].items()}
        r['se'] = {m: round(v, 4) for m, v in r['se'].items()}
    # 거점 기다리기 정책(R1)
    hubs = []
    for (rt, i), Hh in zip(hj['hubs'], hj['H_by_hour']):
        s = ROUTES[rt]['stops'][int(i)]
        hubs.append({'rt': rt, 'i': int(i), 'nm': s['nm'], 'dir': s.get('dir', ''), 'x': R5(s['x']), 'y': R5(s['y']),
                     'H': [round(h, 1) for h in Hh], 'w1': round(max(Hh[:3]), 1), 'w2': round(max(Hh[3:]), 1)})
    hubs.sort(key=lambda h: -max(h['w1'], h['w2']))
    acc = []
    for a in hj['settings'].get('accepted', []):
        v = a.get('값'); kind = a.get('종류')
        acc.append(f"{a.get('칸 이름')} " + ({'scale': f'×{v:g}', 'add': f'+{v:g}분', 'theta': f'기준 ×{v:g}'}.get(kind, f'{kind} {v}')))
    rm = HM.loc['R1']
    hold = {'hubs': hubs, 'theta': hj['theta'], 'hmax': hj['hmax'], 'hours': hj['hours'], 'refine': acc,
            'eff': {'dJ': R1(H['d_J_user']), 'seJ': R1(H['se_J_user']), 'd_xfer': round(H['d_xfer_mean_wait'], 3), 'se_xfer': round(H['se_xfer_mean_wait'], 4),
                    'd_wait': round(H['d_mean_wait'], 3), 'd_str': round(H['d_stranded'], 2), 'd_xstr': round(H['d_xfer_stranded'], 2),
                    'bus_min': round(rm['hold_bus_min'], 1), 'n_hold': round(rm['n_hold'], 1), 'pax_min': round(rm['hold_pax_min'], 1)},
            'nights': '71000~72599(1600벌)'}
    compare[nt] = {'name': label, 'rows': rows, 'hold': hold,
                   'grids': {'final': g1, 'cc1': g2, 'goal': g3}, 'plan': fin, 'rb': rb}
    print(nt, '최종 안', fin, '| 처음 대기', rows[0]['mean_wait'], '→', rows[2]['mean_wait'], '(+기다리기', rows[3]['mean_wait'], ') | 거점', len(hubs), '| 되돌림', rb)

U = FO['unit_cost']['veh_night']
cost_info = {'unit': {k: round(v) for k, v in U.items()}, 'n_veh': FO['n_vehicles'],
             'base_cost': {k: round(v * FO['n_vehicles']) for k, v in U.items()}, 'base_rev': {k: round(v) for k, v in FO['check_avg']['rev'].items()},
             'base_rec': FO['check_avg']['rec']['mid'], 'made': FO['made'], 'joint_note': FOR['joint']['name']}

# ---------------- 노선 추가안 R2 ----------------
MX, MY = 111320.0 * math.cos(math.radians(37.55)), 110540.0
STOPS = pd.read_parquet(src('stops', os.path.join(RRD, 'stops.parquet'))).set_index('node_id')
GEO = pickle.load(open(src('edge_geo', os.path.join(RRD, 'edge_geo.pkl')), 'rb'))
try:
    import shapely.geometry as sg
except ImportError:
    sg = None
DESC = {'M1': '거점 쌍 최단길', 'M2': '넓은 거점', 'M3': '대안 길', 'M4': '수요 끌어당김', 'M5': '환승 거점 지선', 'M6': '동→동 직결'}


def road_line(st):
    parts = []
    for a, b in zip(st[:-1], st[1:]):
        g = GEO.get((a, b))
        if g is not None:
            Q = np.asarray(g['pts'])
            parts.append(np.c_[Q[:, 0] / MX, Q[:, 1] / MY])
        elif a in STOPS.index and b in STOPS.index:
            parts.append(np.array([[STOPS.loc[a, 'lon'], STOPS.loc[a, 'lat']], [STOPS.loc[b, 'lon'], STOPS.loc[b, 'lat']]], float))
    if not parts:
        return []
    xy = np.vstack(parts)
    if sg is not None:
        xy = np.asarray(sg.LineString(xy).simplify(0.00015).coords)
    return [[R5(y), R5(x)] for x, y in xy]


def load_pool(pdir):
    return {nt: {r['id']: r for r in json.load(open(src(f'{os.path.basename(pdir)}_{nt}', os.path.join(pdir, f'pool_{nt}.json')), encoding='utf-8'))}
            for nt in ('휴일전날', '평일')}


def cid_map(evdir, pool):
    F = pd.read_csv(src(f'first_{os.path.basename(evdir)}', os.path.join(evdir, 'first_1of1.csv')))
    m = {}
    for c, q in F.groupby('cid'):
        r0 = q.iloc[0]
        rec = pool[r0['src'].split(',')[0]].get(r0['id'])
        if rec is None or abs(rec['cycle_min'] - r0['cycle_min']) > 0.05:
            sys.exit(f'[멈춤] {c} → {r0["id"]} 후보가 풀과 다름')
        m[c] = (rec, {int(n): (float(g), float(p)) for n, g, p in zip(q.n, q.gain, q.gain_pct)})
    return m


def route_info(rec, gains, n):
    st = [int(s) for s in rec['stops']]
    stops = [[R5(STOPS.loc[s, 'lat']), R5(STOPS.loc[s, 'lon']), str(STOPS.loc[s, 'name'])] for s in st if s in STOPS.index]
    tn = str(rec.get('turn_nm', '')); m = re.match(r'^(.*?)\s*\[(.*)\]\s*$', tn)
    g = gains.get(int(n))
    return {'id': rec['id'], 'A': rec['A_nm'], 'B': rec['B_nm'], 'n_stops': len(st), 'cycle': rec['cycle_min'], 'out_km': rec['len_out_km'],
            'back_km': rec['len_back_km'], 'garage': rec.get('garage_nm', ''), 'turn': m.group(1) if m else tn, 'turn_kind': m.group(2) if m else '',
            'apex': [R5(rec['turn_apex'][1]), R5(rec['turn_apex'][0])] if rec.get('turn_apex') else None,
            'method': DESC.get(rec.get('method'), rec.get('method')), 'nmax': rec.get('n_max_route'), 'nmax_share': rec.get('n_max_share'),
            'single_ph': R1(g[0] / 60.0) if g else None, 'single_pct': round(g[1], 3) if g else None,
            'path': road_line(st), 'stops': stops}


EV2, EV1 = os.path.join(RRO, 'eval5_op_p2'), os.path.join(RRO, 'eval5_op')
if open(os.path.join(EV2, 'pop_version.txt'), encoding='utf-8').read().strip() != 'pop=v2 pool=pool5_v2':
    sys.exit('[멈춤] eval5_op_p2가 v2 결과가 아님')
P2, P1 = load_pool(os.path.join(RRO, 'pool5_v2')), load_pool(os.path.join(RRO, 'pool5'))
C2, C1 = cid_map(EV2, P2), cid_map(EV1, P1)
DEC2 = json.load(open(src('decide_v2', os.path.join(EV2, 'sens', 'decide_final.json')), encoding='utf-8'))
DEC1 = json.load(open(src('decide_v1', os.path.join(EV1, 'sens', 'decide_final.json')), encoding='utf-8'))
M2 = pd.read_csv(src('metrics_v2', os.path.join(EV2, 'metrics.csv')))
M1 = pd.read_csv(src('metrics_v1', os.path.join(EV1, 'metrics.csv')))
CAL = json.load(open(src('calib_v2', os.path.join(EV2, 'calib.json')), encoding='utf-8'))
NTS = ('평일', '휴일전날')


def mrow(M, B):
    q = M[(M.setting == 'base') & (M.plan == 'final') & (M.budget == float(B))]
    if len(q) != 1:
        sys.exit(f'[멈춤] metrics.csv에 base, final, {B} 줄이 없음')
    return q.iloc[0]


# 노선별 승차: R2 평가기로 다시 셈(기본 설정, 15초쯤). 못 하면 비워 둠
board, Lnew = {}, {nt: CAL[nt]['L_new_median'] for nt in NTS}
try:
    os.environ.update({'RR_POP': 'v2', 'RR_PTS': 'pop', 'RR_EVAL_TAG': 'op_p2',
                       'OPT2_DATA': os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일'),
                       'OPT2_LOGS': os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')})
    argv0, sys.argv = sys.argv, [sys.argv[0]]
    sys.path.insert(0, os.path.join(PROJ, 'scripts', 'rr'))
    import rr_eval5_sens as sens
    sys.argv = argv0
    NS, _ = sens.setup('base')
    _, byc, _ = sens.main_inputs()
    Lnew = {nt: NS[nt].L_new for nt in NTS}
    for B in ('10', '20', '40'):
        P = DEC2[B]; add = [(byc[c], int(n)) for c, n in P['add']]
        mr = mrow(M2, B); bb = {}
        for nt in NTS:
            N = NS[nt]
            _, b1, k0 = sens.detail_eval(N, np.array([P['n_cur'][x] for x in N.names], float), add)
            v = [float(x * N.s) for x in b1[k0:]]
            if abs(sum(v) - mr[f'newroute_board_{nt}']) > 0.2:
                raise RuntimeError(f'+{B} {nt} 승차 합 {sum(v):.1f} ≠ metrics {mr[f"newroute_board_{nt}"]}')
            bb[nt] = [R1(x) for x in v]
        board[B] = bb
    SRC['board'] = 'R2 평가기 scripts/rr/rr_eval5_sens.py detail_eval(기본 설정): 합 = metrics.csv newroute_board'
except Exception as e:                                       # 자료나 모듈이 없는 환경
    print('[경고] 노선별 승차를 셀 수 없어 비워 둠:', e)
    board = {}


def headway(cyc, n, nt):
    return round((cyc - 10.0 + Lnew[nt]) / n, 1)            # rr_eval5 Night.h_new(한 바퀴 − 쉼 10분 + 새 노선 쉼, 평가기와 같음)


routes, budgets = {}, {}
fov = {'10': 'r2', '20': 'r2_20', '40': 'r2_40'}
for B in ('10', '20', '40'):
    P = DEC2[B]; mr = mrow(M2, B); lst = []
    for j, (c, n) in enumerate(P['add']):
        rec, gains = C2[c]
        if c not in routes:
            routes[c] = route_info(rec, gains, n)
        lst.append({'cid': c, 'n': int(n), 'hw': {nt: headway(rec['cycle_min'], n, nt) for nt in NTS},
                    'single_ph': R1(gains[int(n)][0] / 60.0) if int(n) in gains else None,
                    'board': {nt: board[B][nt][j] for nt in NTS} if B in board else None,
                    'cost': {k: round(v * n) for k, v in U.items()}})
    budgets[B] = {'routes': lst, 'veh': int(mr['vehicles_new']), 'pct': round(mr['gain_pct'], 4), 'ph_wk': R1(mr['gain_ph_wk']),
                  'newconn': {nt: R1(mr[f'newconn_{nt}']) for nt in NTS}, 'newboard': {nt: R1(mr[f'newroute_board_{nt}']) for nt in NTS},
                  'ok_hw': bool(mr['ok_headway']), 'src_set': P.get('src'), 'why': P.get('why'), 'max_regret': round(P.get('max_regret', float('nan')), 2),
                  'survivors': P.get('survivors', []), 'money': money(fov[B])}
    print('R2 +%s' % B, ', '.join(f"{routes[x['cid']]['A'].split()[-1]}↔{routes[x['cid']]['B'].split()[-1]}({x['n']})" for x in lst),
          budgets[B]['pct'], '%', '승차' if B in board else '')

# v1과 견줌(동 쌍 기준)
pair = lambda rec: tuple(sorted((rec['A_nm'], rec['B_nm'])))
v1cmp = {}
for B in ('10', '20', '40'):
    p1 = [(pair(C1[c][0]), int(n)) for c, n in DEC1[B]['add']]
    p2 = [(pair(C2[c][0]), int(n)) for c, n in DEC2[B]['add']]
    s1, s2 = {p for p, _ in p1}, {p for p, _ in p2}
    m1 = mrow(M1, B)
    pool2 = {pair(rec) for rec, _ in C2.values()}
    v1cmp[B] = {'v1_routes': len(p1), 'v1_veh': int(sum(n for _, n in p1)), 'v1_pct': round(m1['gain_pct'], 4), 'v1_ph_wk': R1(m1['gain_ph_wk']),
                'same': [' ↔ '.join(x) for x in sorted(s1 & s2)], 'gone': [' ↔ '.join(x) for x in sorted(s1 - s2)],
                'gone_in_v2pool': [x in pool2 for x in sorted(s1 - s2)], 'new': [' ↔ '.join(x) for x in sorted(s2 - s1)]}

# ---------------- 반딧불이 연계 ----------------
FF = json.load(open(src('firefly', os.path.join(APPD, 'firefly.json')), encoding='utf-8'))
ffs = np.array([[s['y'], s['x']] for s in FF['stops']])


def hav(a, b):
    la1, lo1, la2, lo2 = map(np.radians, (a[:, None, 0], a[:, None, 1], b[None, :, 0], b[None, :, 1]))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 6371000.0 * 2 * np.arcsin(np.sqrt(h))


def f6_table(path):
    out = {}
    for line in open(path, encoding='utf-8'):
        m = re.match(r'^\| (ff\d+) \| (\d+) \| (\d+) \| ([\d,]+) \| ([\d,]+) ± ([\d,]+) \| ([\d.]+) \| [^|]* \| (\d+) / (\d+) \|', line)
        if m:
            v, B = m.group(1), m.group(2)
            out.setdefault(v, {})[B] = {'seeds': int(m.group(3)), 'V0': int(m.group(4).replace(',', '')), 'V': int(m.group(5).replace(',', '')),
                                        'sd': int(m.group(6).replace(',', '')), 'pct': float(m.group(7)), 'linked': int(m.group(8)), 'routes': int(m.group(9))}
    return out


f6md = sorted(glob.glob(os.path.join(RRM, 'F6_반딧불이연계_*.md')))
f6, ffinfo = {}, {}
for p in f6md:
    for v, d in f6_table(p).items():
        f6[v] = d; SRC[f'f6_{v}'] = rel(p)
    for line in open(p, encoding='utf-8'):                 # "정류소 62곳, 한 바퀴(쉼 포함) 139분 → 필요한 차: 배차 24분 6대 · 12분 12대"
        m = re.search(r'정류소 (\d+)곳, 한 바퀴\(쉼 포함\) (\d+)분 → 필요한 차: 배차 24분 (\d+)대 · 12분 (\d+)대', line)
        if m:
            ffinfo = {'stops': int(m.group(1)), 'cycle': int(m.group(2)), 'veh24': int(m.group(3)), 'veh12': int(m.group(4))}
if not f6 or not ffinfo:
    sys.exit('[멈춤] 반딧불이 연계 결과 표를 읽지 못함')
seeds = sorted(glob.glob(os.path.join(RRO, 'rl_op_xg320p64k128_ff12_seed*', 'rl_결과.json')))
sets = set()
for p in seeds:
    R = json.load(open(p, encoding='utf-8'))
    sets.add(tuple(sorted((r['cid'], r['n']) for r in R['results']['20.0']['routes'])))
if len(sets) != 1:
    sys.exit(f'[멈춤] ff12 +20 씨앗마다 노선이 다름: {sets}')
SRC['f6_routes'] = rel(os.path.dirname(os.path.dirname(seeds[0]))) + '/rl_op_xg320p64k128_ff12_seed1~%d/rl_결과.json' % len(seeds)
f6r = []
for c, n in sorted(sets.pop(), key=lambda x: -x[1]):
    rec, gains = C1[c]
    info = route_info(rec, gains, n)
    st = np.array([[s[0], s[1]] for s in info['stops']])
    D = hav(st, ffs)
    xs = []
    for j in range(len(ffs)):                              # 반딧불이 정류소마다 300m 안 가장 가까운 새 노선 정류소
        i = int(np.argmin(D[:, j]))
        if D[i, j] <= 300.0:
            xs.append({'ff': FF['stops'][j]['nm'], 'fy': R5(ffs[j][0]), 'fx': R5(ffs[j][1]), 'st': info['stops'][i][2], 'm': int(round(D[i, j]))})
    info.update({'cid': c, 'n': int(n), 'linked': bool(xs), 'xfer': xs})
    f6r.append(info)
nl = sum(r['linked'] for r in f6r)
if f6.get('ff12', {}).get('20') and f6['ff12']['20']['linked'] != nl * f6['ff12']['20']['seeds']:
    print(f"[경고] 연계 노선 수가 반딧불이 연계 표와 다름: 지도 {nl} × 씨앗 {f6['ff12']['20']['seeds']} ≠ {f6['ff12']['20']['linked']}")
print('반딧불이 연계 ff12 +20', ', '.join(f"{r['cid']}({r['n']}){'*' if r['linked'] else ''}" for r in f6r), '| 갈아타는 곳', sum(len(r['xfer']) for r in f6r))

out = {'made': time.strftime('%Y-%m-%d %H:%M'), 'label': '시연용 계산값',
       'compare': compare, 'cost': cost_info,
       'r2': {'budgets': budgets, 'routes': routes, 'v1': v1cmp, 'Lnew': {nt: round(v, 2) for nt, v in Lnew.items()},
              'V0_wk': R1(mrow(M2, '20')['V0_wk']), 'pop': '8~10월 91밤 생활인구(휴일 전날 31, 평일 60)'},
       'f6': {'table': f6, 'routes': f6r, 'ff': ffinfo, 'ff_line': [[R5(s['y']), R5(s['x'])] for s in FF['stops']], 'walk': 300}}   # ff_line은 뒤에 road_geom.py firefly가 도로선으로 바꿈(다시 빌드하면 그것도 다시)
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
print('저장', OUT, round(os.path.getsize(OUT) / 1e6, 2), 'MB')
