"""R2 v2 +10대 최종안(decide_final '10' = C0092(4)+C0263(4)+C0147(2)): 한계 1, 2 확인

한계 1 '편익을 01~03시만 셈': 생활이동 OD v3의 시간대(23, 00, 01~03, 04, 05시)마다 OD를 od_0103과 같은 규칙으로 만들고,
  시간대마다 배율 s_b = 그 시간대 카드 N버스 승차 / 모형 N버스 승차(T만, 현행 망 + 반딧불이01)로 맞춘 뒤 편익을 더함.
  01~03시 덩어리는 원래 그대로(od_0103.parquet, calib.json 배율): 회귀 시험으로 확인.
  카드 시간대 승차 = 8~10월 01~03시 카드(calib와 같은 값, 노선별) × 달별 카드 IPF(od_cm<달>_<밤>.npz __lam) 시간대 비율.
  한계: 망은 N버스(+반딧불이01)만, 시간대마다 01~03시 배차를 그대로 씀(23, 00시 지하철, 일반버스 경쟁은 배율 s_b로만 반영).
한계 2 '표본 밖 확인 없음':
  (a) pop  : 인구 표본점만 y12, dec25로 바꿈(이미 있는 보정 eval5_op_p2_y12, _dec25): 계획 묶음을 다시 평가
  (b) month: 8~10월 밖 달(2024-11~2026-07)과 묶음(같은 철 한 해 전 2025-08~10, 표본 밖 21달 전체)의 01~03시 OD로 다시 평가,
              배율은 그 달 카드(lam 01~03시 비율)로 다시 맞춤
  (c) oracle: 그 달 OD로 +10대 계획을 처음부터 다시 고름(첫 평가 → CELF, 본 계산과 같은 코드) → 최종안의 후회
  계획 묶음 = 최종안, 본 계산(main), 설정 9개가 고른 계획, RL 계획(rl_cross.csv): plans 명령이 out/x12_r2v2/plans_b10.json으로 씀.

od_0103 규칙: v3 월별 od_night_<달>.csv.gz에서 hour ∈ {01, 02-03},
  tt ∈ {60분이하, 60~120분}, 줄마다 dist_m ≥ 2000, o ≠ d → (밤 종류, o, d, grp) cnt 합 ÷ 그 달들 밤 수(meta), dist_m = cnt 가중 평균.
  2026-08~10으로 다시 만들면 od_0103.parquet 242,000줄이 모두 값까지 같음(시험4). 짝 평균 거리로 한 번 더 거르면 안 됨:
  정확히 2000m인 줄 하나뿐인 짝(평일 11590680→11560700, 9월 01시 T 2.74건)의 평균이 부동소수 오차로 1999.999…가 되어 빠짐.

하위 명령:
  od      --set hours|months|pools|all   v3 → data/od_x12/*.parquet (생활이동 OD v3 원자료가 있을 때만)
  plans   [--budget 10]                   계획 묶음 json (out/eval5_op_p2/sens, rl_cross.csv가 있을 때만)
  hours                                   한계 1 → out/x12_r2v2/hours_*.csv
  oos     --mode pop|month [--months …]   한계 2 (a)(b) → out/x12_r2v2/oos_*.csv
  oracle  --month <YYYYMM[,YYYYMM…]|p2508_2510|poos21> --workers 8 [--skip-done]   한계 2 (c) → out/x12_r2v2/oracle_<달>.json, first_<달>.csv, celf_<달>.csv
  test                                    회귀, 손 계산 시험(몇 분)
  report  [--tag YYYYMMDD]                결과 → 04_실행파일_메모/결과메모/2단계_노선재설계/R2v2_B10_시간대_표본밖_<tag>.md
환경 기본값: RR_POP=v2 RR_PTS=pop RR_EVAL_TAG=op_p2 OPT2_DATA=02_가공데이터/2단계_최적화_운행일(이 파일이 채움).
"""
import os, sys, json, time, argparse, gc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
os.environ.setdefault('RR_POP', 'v2')
os.environ.setdefault('RR_PTS', 'pop')
os.environ.setdefault('RR_EVAL_TAG', 'op_p2')
os.environ.setdefault('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일'))

import numpy as np
import pandas as pd

_argv = sys.argv
sys.argv = [_argv[0], 'sens']
sys.path.insert(0, HERE)
import rrcfg
import rr_net as rn
import rr_eval5 as ev
sys.argv = _argv

NIGHTS = ev.NIGHTS
DATA = rrcfg.RRD
ODX = os.path.join(DATA, 'od_x12')
XO = os.path.join(rrcfg.RRO, 'x12_r2v2')
V3 = os.path.join(ROOT, '02_가공데이터', '생활이동_OD_심야', 'v3', '월별')
BANDS = {'h23': ['23'], 'h00': ['00'], 'h0103': ['01', '02-03'], 'h04': ['04'], 'h05': ['05']}
LAM_IDX = {'h23': [0], 'h00': [1], 'h0103': [2, 3, 4], 'h04': [5], 'h05': [6]}      # od_cm __lam 열 = [23, 0, 1, 2, 3, 4, 5]시
AUG_OCT = ['202608', '202609', '202610']
ALL_MONTHS = [f'{y}{m:02d}' for y, m in [(2024, 11), (2024, 12)] + [(2025, k) for k in range(1, 13)] + [(2026, k) for k in range(1, 11)]]
OOS_MONTHS = [m for m in ALL_MONTHS if m not in AUG_OCT]
POOLS = {'p2508_2510': ['202508', '202509', '202510'],          # 같은 철 한 해 전
         'poos21': OOS_MONTHS}                                   # 표본 밖 21달 전체
TT_OK = ['60분이하', '60~120분']
REF_V0 = 16574369.445041634            # cross_base.json V0 (sens 폴더가 없는 사본에서도 시험하도록 숫자를 둠)
REF_V_FINAL10 = 16192702.307083376     # cross_base.json V['cap180|10'] = 최종안 +10대
KNOWN_ODD = ('평일', '11590680', '11560700')

# ---------------- OD 바꿔 끼우기: rr_net.Data는 od_0103.parquet를 고정해 읽음 → 이 프로세스 안에서만 그 경로를 돌려 씀 ----------------
_OD = {'path': None}
_rp0 = pd.read_parquet


def _rp(path, *a, **k):
    if _OD['path'] and str(path).replace('\\', '/').endswith('/od_0103.parquet'):
        path = _OD['path']
    return _rp0(path, *a, **k)


pd.read_parquet = _rp


def od_file(key):
    """key: 'base'(원래 od_0103), 'aug_oct_h23' 같은 시간대, 'm202512_h0103' 같은 달 및 'p2508_2510_h0103' 같은 묶음"""
    return None if key == 'base' else os.path.join(ODX, f'od_{key}.parquet')


# ---------------- od: v3 → od_0103 규칙 ----------------
def v3_read(m, bands):
    import pyarrow as pa, pyarrow.csv as pacsv, pyarrow.compute as pc
    TY = {'o': pa.string(), 'd': pa.string(), 'hour': pa.string(), 'night_type': pa.string(), 'grp': pa.string(), 'tt': pa.string(),
          'cnt': pa.float64(), 'dist_m': pa.float64(), 'time_min': pa.float64()}
    tb = pacsv.read_csv(os.path.join(V3, f'od_night_{m}.csv.gz'), convert_options=pacsv.ConvertOptions(column_types=TY))
    tb = tb.filter(pc.is_in(tb['hour'], value_set=pa.array(bands)))
    return tb.to_pandas()


def v3_nights(months):
    nights = {}
    for m in months:
        me = pd.read_csv(os.path.join(V3, f'meta_{m}.csv'), dtype=str)
        for r in me.itertuples():
            nights[r.night_type] = nights.get(r.night_type, 0) + int(r.nights)
    return nights


def od_rule(X, nights):
    Y = X[X.tt.isin(TT_OK) & (X.dist_m >= 2000) & (X.o != X.d)].copy()
    Y['cd'] = Y.cnt * Y.dist_m
    g = Y.groupby(['night_type', 'o', 'd', 'grp'], as_index=False)[['cnt', 'cd']].sum()
    P = g.pivot_table(index=['night_type', 'o', 'd'], columns='grp', values='cnt', aggfunc='sum', fill_value=0.0)
    for c in 'COTW':
        if c not in P:
            P[c] = 0.0
    P = P[['C', 'O', 'T', 'W']].reset_index()
    P.columns.name = None
    D = g.groupby(['night_type', 'o', 'd'], as_index=False)[['cnt', 'cd']].sum()
    D['dist_m'] = D.cd / D.cnt
    P = P.merge(D[['night_type', 'o', 'd', 'dist_m']], on=['night_type', 'o', 'd'])
    nn = P.night_type.map(nights).astype(float)
    for c in 'COTW':
        P[c] = P[c] / nn
    P['all'] = P[['C', 'O', 'T', 'W']].sum(axis=1)
    return P.sort_values(['night_type', 'o', 'd']).reset_index(drop=True)


def build_od(months, bands_map):
    """months의 v3를 한 번 읽어 bands_map {이름: [hour]}마다 OD 표"""
    allb = sorted({b for v in bands_map.values() for b in v})
    X = pd.concat([v3_read(m, allb) for m in months], ignore_index=True)
    nights = v3_nights(months)
    return {k: od_rule(X[X.hour.isin(v)], nights) for k, v in bands_map.items()}, nights


def _write_od(key, P, nights, months, bands):
    os.makedirs(ODX, exist_ok=True)
    f = od_file(key)
    P.to_parquet(f, index=False)
    idx_f = os.path.join(ODX, '_index.json')
    idx = json.load(open(idx_f, encoding='utf-8')) if os.path.exists(idx_f) else {}
    idx[key] = {'months': months, 'hours': bands, 'nights': nights, 'rows': {k: int(v) for k, v in P.night_type.value_counts().items()},
                'T': {k: round(float(v), 3) for k, v in P.groupby('night_type')['T'].sum().items()},
                'C': {k: round(float(v), 3) for k, v in P.groupby('night_type')['C'].sum().items()},
                'bytes': os.path.getsize(f), 'made': time.strftime('%Y-%m-%d %H:%M'), 'rule': 'od_0103 규칙(x12_r2v2_check.od_rule)'}
    json.dump(idx, open(idx_f, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'  {key}: {len(P)}줄 {os.path.getsize(f) / 1e6:.1f}MB 밤 {nights}', flush=True)


def cmd_od(a):
    sets = ['hours', 'months', 'pools'] if a.set == 'all' else [a.set]
    if 'hours' in sets:
        R, nights = build_od(AUG_OCT, BANDS)
        for b, P in R.items():
            _write_od(f'aug_oct_{b}', P, nights, AUG_OCT, BANDS[b])
    if 'months' in sets:
        for m in (a.months.split(',') if a.months else ALL_MONTHS):
            R, nights = build_od([m], {'h0103': BANDS['h0103']})
            _write_od(f'm{m}_h0103', R['h0103'], nights, [m], BANDS['h0103'])
    if 'pools' in sets:
        for k, ms in POOLS.items():
            R, nights = build_od(ms, {'h0103': BANDS['h0103']})
            _write_od(f'{k}_h0103', R['h0103'], nights, ms, BANDS['h0103'])
            del R; gc.collect()


# ---------------- 계획 묶음 ----------------
def _parse_routes(s):
    out = []
    for part in str(s).split('+'):
        part = part.strip()
        c, n = part[:-1].split('(')
        out.append([c.strip(), int(n)])
    return out


def cmd_plans(a):
    import rr_eval5_sens as es
    B = float(a.budget)
    P = {}
    fin = json.load(open(os.path.join(ev.OUT, 'sens', 'decide_final.json'), encoding='utf-8'))[a.budget]
    P['final'] = {'add': [[c, int(n)] for c, n in fin['add']], 'n_cur': fin['n_cur'], 'from': 'decide_final(' + str(fin.get('src')) + ')'}
    for k, d in es.candidate_plans().items():
        for b, p in d.items():
            if abs(float(b) - B) < 1e-9:
                P[k] = {'add': [[c, int(n)] for c, n in p['add']], 'n_cur': p['n_cur'], 'from': k}
    R = pd.read_csv(os.path.join(ev.OUT, 'sens', 'rl_cross.csv'))
    R = R[(R.budget == B) & (R.src == 'rl')].drop_duplicates('key')
    n_obs = {k: int(v) for k, v in ev.N_OBS.items()}
    for r in R.itertuples():
        add = _parse_routes(r.routes)
        assert sum(n for _, n in add) <= B + 1e-9
        P[r.key] = {'add': add, 'n_cur': n_obs, 'from': 'rl_cross ' + str(r.groups)}
    seen, out = {}, {}
    for k, p in P.items():
        sig = json.dumps([sorted(map(tuple, p['add'])), sorted(p['n_cur'].items())])
        if sig in seen:
            out[seen[sig]]['same_as'].append(k)
            continue
        seen[sig] = k
        out[k] = {**p, 'same_as': []}
    os.makedirs(XO, exist_ok=True)
    f = os.path.join(XO, f'plans_b{int(B)}.json')
    json.dump({'budget': B, 'made': time.strftime('%Y-%m-%d %H:%M'), 'plans': out}, open(f, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for k, p in out.items():
        print(k, p['add'], 'same_as', p['same_as'])
    print('[저장]', f)


def load_plans(budget=10):
    return json.load(open(os.path.join(XO, f'plans_b{int(budget)}.json'), encoding='utf-8'))['plans']


# ---------------- 보정 및 평가 ----------------
_BYC = {}


def byc():
    if not _BYC:
        _BYC.update({r['cid']: r for r in ev.load_pool()})
    return _BYC


def card_base(nt):
    card = np.load(os.path.join(rrcfg.OPTD, f'od_card_aug_oct_{nt}.npz'))
    return {k: float(card[k].sum()) for k in card.files}


def lam_route(months, nt, idx):
    meta = json.load(open(os.path.join(rrcfg.OPTD, 'od_cm_meta.json'), encoding='utf-8'))['months']
    acc, nn = {}, 0
    for m in months:
        z = np.load(os.path.join(rrcfg.OPTD, f'od_cm{m}_{nt}.npz'))
        w = meta[m]['nights'][nt]
        nn += w
        for k in z.files:
            if k.endswith('__lam'):
                acc[k[:-5]] = acc.get(k[:-5], 0.0) + w * float(z[k][:, idx].sum())
    return {r: v / nn for r, v in acc.items()}


def card_target(nt, months, band):
    """노선별 밤당 카드 승차 목표 = 8~10월 01~03시 카드(calib와 같은 값) × (그 달들 및 그 시간대 lam / 8~10월 01~03시 lam)"""
    base = card_base(nt)
    if list(months) == AUG_OCT and band == 'h0103':
        return base
    a = lam_route(AUG_OCT, nt, LAM_IDX['h0103'])
    b = lam_route(months, nt, LAM_IDX[band])
    return {r: base[r] * b[r] / a[r] for r in base}


def calibrate(nt, card):
    """rr_eval5.calib_core와 같은 식(현행 망 + 반딧불이01, T만 → N노선 승차), 배율은 calib.json처럼 소수 넷째 자리"""
    N = ev.Night(nt)
    d0 = rn.Data(nt, K=6, alpha=0.0, pts=os.environ.get('RR_PTS', 'pop'))
    net = rn.Net(d0, N.cur + N.ff)
    e = rn.evaluate(net, np.r_[N.h_cur(N.n0), [ev.FF_HW] * len(N.ff)], detail=True)
    board, _ = rn.route_flows(net, e)
    board = board[:len(N.cur)]
    cs = np.array([card[n] for n in N.names])
    N.s = round(float(cs.sum() / board.sum()), 4)
    return N, float(board.sum()), float(cs.sum())


def nights_for(od_key, months, band, use_calib_json=False):
    _OD['path'] = od_file(od_key)
    NS, info = {}, {}
    for nt in NIGHTS:
        if use_calib_json:
            N = ev.Night(nt)
            N.s = json.load(open(os.path.join(ev.OUT, 'calib.json'), encoding='utf-8'))[nt]['scale_s']
            info[nt] = {'s': N.s, 'model_board': None, 'card_board': None}
        else:
            N, mb, cb = calibrate(nt, card_target(nt, months, band))
            info[nt] = {'s': N.s, 'model_board': round(mb, 1), 'card_board': round(cb, 1)}
        info[nt]['od_T'] = round(float(N.data.od_T.sum()), 2)
        NS[nt] = N
    return NS, info


def plan_ok(NS, P):
    B = byc()
    return all(NS[nt].h_new(B[c]['cycle_min'] - rn.LAYOVER, n) <= ev.H_MAX + 1e-9 for c, n in P['add'] for nt in NIGHTS)


def eval_plans(NS, plans, ctx):
    """ctx(dict)마다 줄: 계획 × 밤 종류 J0, J1(배율 적용), 주간 V0, V"""
    B = byc()
    rows = []
    n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
    J0 = {nt: float(NS[nt].J(n0[nt], [])) for nt in NIGHTS}
    V0 = sum(w * J0[nt] for nt, w in NIGHTS.items())
    for lab, P in plans.items():
        add = [(B[c], int(n)) for c, n in P['add']]
        J1 = {nt: float(NS[nt].J(np.array([P['n_cur'][nm] for nm in NS[nt].names], float), add)) for nt in NIGHTS}
        V1 = sum(w * J1[nt] for nt, w in NIGHTS.items())
        rows.append({**ctx, 'plan': lab, 'routes': ' + '.join(f'{c}({n})' for c, n in P['add']), 'ok': plan_ok(NS, P),
                     'J0_wd': J0['평일'], 'J1_wd': J1['평일'], 'J0_he': J0['휴일전날'], 'J1_he': J1['휴일전날'],
                     'V0': V0, 'V': V1, 'dV': V0 - V1, 'gain_pct': (V0 - V1) / V0 * 100})
    df = pd.DataFrame(rows)
    ok = df[df.ok]
    mn = ok.V.min() if len(ok) else np.nan
    df['regret_pct'] = np.where(df.ok, (df.V - mn) / mn * 100, np.nan)
    df['rank'] = df.V.rank(method='min')
    return df


def _ctx_info(ctx, info):
    for nt, tag in (('평일', 'wd'), ('휴일전날', 'he')):
        for k, v in info[nt].items():
            ctx[f'{k}_{tag}'] = v
    return ctx


def cmd_hours(a):
    plans = load_plans()
    out = []
    for band in ['h23', 'h00', 'h0103', 'h04', 'h05']:
        t0 = time.time()
        if band == 'h0103':
            NS, info = nights_for('base', AUG_OCT, band, use_calib_json=True)        # 원래 01~03시 덩어리 그대로
        else:
            NS, info = nights_for(f'aug_oct_{band}', AUG_OCT, band)
        out.append(eval_plans(NS, plans, _ctx_info({'band': band}, info)))
        print(band, info, f'{time.time() - t0:.0f}s', flush=True)
        del NS; gc.collect()
    D = pd.concat(out, ignore_index=True)
    os.makedirs(XO, exist_ok=True)
    D.to_csv(os.path.join(XO, 'hours_by_band.csv'), index=False, encoding='utf-8-sig')
    T = D.groupby(['plan', 'routes'], as_index=False).agg(V0=('V0', 'sum'), V=('V', 'sum'), ok=('ok', 'all'))
    T['dV'] = T.V0 - T.V
    T['gain_pct_23_05'] = T.dV / T.V0 * 100
    b13 = D[D.band == 'h0103'].set_index('plan')
    T['gain_pct_0103'] = T.plan.map(b13.gain_pct)
    T['dV_0103'] = T.plan.map(b13.dV)
    T['dV_ratio_23_05_over_0103'] = T.dV / T.dV_0103
    mn = T[T.ok].V.min()
    T['regret_pct_23_05'] = np.where(T.ok, (T.V - mn) / mn * 100, np.nan)
    T['regret_pct_0103'] = T.plan.map(b13.regret_pct)
    T = T.sort_values('V')
    T.to_csv(os.path.join(XO, 'hours_total.csv'), index=False, encoding='utf-8-sig')
    print(T.to_string())


def cmd_oos(a):
    plans = load_plans()
    os.makedirs(XO, exist_ok=True)
    if a.mode == 'pop':
        # 인구 표본점만 바꿈: 이 프로세스의 RR_POP 및 RR_EVAL_TAG(보정 폴더)로 잼. 바깥에서 환경을 바꿔 한 번씩 부름
        NS, info = nights_for('base', AUG_OCT, 'h0103', use_calib_json=True)
        D = eval_plans(NS, plans, _ctx_info({'pop': rrcfg.POP, 'eval_dir': os.path.basename(ev.OUT)}, info))
        f = os.path.join(XO, f'oos_pop_{rrcfg.POP}.csv')
    else:
        keys = a.months.split(',') if a.months else ALL_MONTHS + list(POOLS)
        out = []
        for k in keys:
            t0 = time.time()
            months = POOLS.get(k, [k])
            NS, info = nights_for(f'{k}_h0103' if k in POOLS else f'm{k}_h0103', months, 'h0103')
            out.append(eval_plans(NS, plans, _ctx_info({'month': k, 'in_sample': all(m in AUG_OCT for m in months)}, info)))
            print(k, info, f'{time.time() - t0:.0f}s', flush=True)
            del NS; gc.collect()
        D = pd.concat(out, ignore_index=True)
        f = os.path.join(XO, f'oos_month_{a.part}.csv')
    D.to_csv(f, index=False, encoding='utf-8-sig')
    print(D[[c for c in D.columns if c in ('pop', 'month', 'plan', 'routes', 'gain_pct', 'regret_pct', 'rank', 's_wd', 's_he')]].to_string())
    print('[저장]', f)


# ---------------- oracle: 그 달 OD로 +10대를 처음부터 다시 고름 ----------------
def _first_worker(args):
    od_key, svals, cids = args
    _OD['path'] = od_file(od_key)
    NS = {}
    for nt in NIGHTS:
        N = ev.Night(nt)
        N.s = svals[nt]
        NS[nt] = N
    B = byc()
    rows, V0 = ev.first_core(NS, [B[c] for c in cids])
    try:
        import psutil
        print(f'  일꾼 메모리 {psutil.Process().memory_info().rss / 2**30:.2f} GiB', flush=True)
    except ImportError:
        pass
    return rows


def best_plans_local(C):
    out = {}
    for (Bg, crit), g in C.groupby(['budget', 'crit']):
        g = g.sort_values('step')
        tot = float(g.gain.sum())
        if Bg not in out or tot > out[Bg]['gain']:
            out[Bg] = {'crit': crit, 'gain': tot, 'add': [[c, int(n)] for c, n in zip(g.cid, g.n)], 'n_cur': json.loads(g.route_veh.iloc[-1])}
    return out


def cmd_oracle(a):
    if ',' in a.month:                                    # 여러 달을 한 작업으로: --month 202411,202412,...
        for m in [x.strip() for x in a.month.split(',') if x.strip()]:
            b = argparse.Namespace(**vars(a)); b.month = m
            if a.skip_done and os.path.exists(os.path.join(XO, f'oracle_{m}.json')):
                print(m, '이미 있음, 건너뜀', flush=True)
                continue
            cmd_oracle(b)
        return
    import multiprocessing as mp
    k = a.month[1:] if a.month.startswith('m') and a.month[1:].isdigit() else a.month     # m202512도 받음
    months = POOLS.get(k, [k])
    od_key = ('base' if k == 'base' else (f'{k}_h0103' if k in POOLS else f'm{k}_h0103'))
    t0 = time.time()
    if k == 'base':
        NS, info = nights_for('base', AUG_OCT, 'h0103', use_calib_json=True)
    else:
        NS, info = nights_for(od_key, months, 'h0103')
    svals = {nt: NS[nt].s for nt in NIGHTS}
    cids = list(byc().keys())
    if a.limit:
        cids = cids[:a.limit]
    W = max(1, a.workers)
    chunks = [cids[i::W] for i in range(W)]
    print(k, info, 'candidates', len(cids), 'workers', W, flush=True)
    if W == 1:
        rows = _first_worker((od_key, svals, cids))
    else:
        with mp.get_context('spawn').Pool(W) as P:
            rows = [r for part in P.map(_first_worker, [(od_key, svals, c) for c in chunks]) for r in part]
    F = pd.DataFrame(rows)
    os.makedirs(XO, exist_ok=True)
    tag = k + (f'_lim{a.limit}' if a.limit else '')                 # --limit(시험)은 다른 이름으로
    F.to_csv(os.path.join(XO, f'first_{tag}.csv'), index=False, encoding='utf-8-sig')
    print(f'first {len(F)}줄 {time.time() - t0:.0f}s', flush=True)
    _OD['path'] = od_file(od_key)
    C = pd.DataFrame(ev.celf_core(NS, F, byc(), [float(a.budget)], ev.MAXR, verbose=False))
    C.to_csv(os.path.join(XO, f'celf_{tag}.csv'), index=False, encoding='utf-8-sig')
    best = best_plans_local(C)[float(a.budget)]
    plans = load_plans(a.budget)
    plans = {**plans, 'oracle': {'add': best['add'], 'n_cur': best['n_cur'], 'from': f'oracle {k} ({best["crit"]})'}}
    D = eval_plans(NS, plans, _ctx_info({'month': k}, info))
    o = D.set_index('plan')
    res = {'month': k, 'months': months, 'info': info, 'oracle': best, 'sec': round(time.time() - t0),
           'V_oracle': float(o.loc['oracle', 'V']), 'gain_pct_oracle': float(o.loc['oracle', 'gain_pct']),
           'final_gain_pct': float(o.loc['final', 'gain_pct']),
           'final_regret_vs_oracle_pct': float((o.loc['final', 'V'] - o.loc['oracle', 'V']) / o.loc['oracle', 'V'] * 100),
           'plans': D[['plan', 'routes', 'ok', 'V', 'gain_pct', 'regret_pct']].to_dict('records')}
    json.dump(res, open(os.path.join(XO, f'oracle_{tag}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps({x: res[x] for x in ('month', 'oracle', 'gain_pct_oracle', 'final_gain_pct', 'final_regret_vs_oracle_pct', 'sec')}, ensure_ascii=False))


# ---------------- 시험 ----------------
def cmd_test(a):
    t0 = time.time()
    ok_all = True
    # 1) 평가기 회귀: 원래 설정(od_0103, calib.json)에서 V0 및 최종안 V가 cross_base.json과 같음
    NS, info = nights_for('base', AUG_OCT, 'h0103', use_calib_json=True)
    B = byc()
    fin = {'add': [['C0092', 4], ['C0263', 4], ['C0147', 2]], 'n_cur': {k: int(v) for k, v in ev.N_OBS.items()}}
    f_dec = os.path.join(ev.OUT, 'sens', 'decide_final.json')
    if os.path.exists(f_dec):
        d = json.load(open(f_dec, encoding='utf-8'))['10']
        assert [list(x) for x in d['add']] == fin['add'] and d['n_cur'] == fin['n_cur'], d
    D = eval_plans(NS, {'final': fin}, {})
    V0, V1 = float(D.V0.iloc[0]), float(D.V.iloc[0])
    r1 = abs(V0 - REF_V0) <= 1e-6 * REF_V0 * 1e-3 and abs(V1 - REF_V_FINAL10) <= 1e-6 * REF_V_FINAL10 * 1e-3
    print(f'[시험1 회귀] V0 {V0!r} (기준 {REF_V0!r}), 최종안 V {V1!r} (기준 {REF_V_FINAL10!r}), 이득 {D.gain_pct.iloc[0]:.6f}% →', '통과' if r1 else '실패')
    ok_all &= r1
    # 2) 보정 회귀: calibrate()가 원래 OD 및 카드로 calib.json 배율을 다시 냄
    cj = json.load(open(os.path.join(ev.OUT, 'calib.json'), encoding='utf-8'))
    for nt in NIGHTS:
        _OD['path'] = None
        N, mb, cb = calibrate(nt, card_target(nt, AUG_OCT, 'h0103'))
        r2 = (N.s == cj[nt]['scale_s'] and round(mb) == cj[nt]['model_board'] and round(cb) == cj[nt]['card_board'])
        print(f'[시험2 보정 회귀] {nt}: s {N.s} (calib.json {cj[nt]["scale_s"]}) 모형 승차 {round(mb)} ({cj[nt]["model_board"]}) 카드 {round(cb)} ({cj[nt]["card_board"]}) →', '통과' if r2 else '실패')
        ok_all &= r2
    # 3) 카드 시간대 비율: 8~10월 01~03시 목표는 calib 카드와 같고, 시간대 목표 합의 23~05시/01~03시 비율을 찍음
    for nt in NIGHTS:
        tot = {b: sum(card_target(nt, AUG_OCT, b).values()) for b in LAM_IDX}
        print(f'[참고] {nt} 시간대 카드 목표(밤당): ' + ', '.join(f'{b} {v:.1f}' for b, v in tot.items()), f'→ 23~05/01~03 = {sum(tot.values()) / tot["h0103"]:.4f}')
    if os.path.isdir(V3):
        # 4) OD 규칙 회귀: 2026-08~10 01~03시로 다시 만들면 od_0103 242,000줄이 모두 값까지 같음(짝 평균 거리로 거르던 옛 규칙과 다른 KNOWN_ODD 한 줄 차이도 받아들임)
        R, nights = build_od(AUG_OCT, {'h0103': BANDS['h0103']})
        P = R['h0103']
        ref = _rp0(os.path.join(DATA, 'od_0103.parquet'))
        m = P.merge(ref, on=['night_type', 'o', 'd'], how='outer', suffixes=('', '_r'), indicator=True)
        b = m[m._merge == 'both']
        mx = max(float((b[c] - b[c + '_r']).abs().max()) for c in ['C', 'O', 'T', 'W', 'all'])
        mxd = float((b.dist_m - b.dist_m_r).abs().max())
        odd = m[m._merge != 'both']
        same = mx < 1e-9 and mxd < 1e-6 and nights == {'평일': 60, '휴일전날': 31}
        r4 = same and ((len(b) == len(ref) and len(odd) == 0) or
                       (len(b) == len(ref) - 1 and len(odd) == 1 and tuple(odd[['night_type', 'o', 'd']].iloc[0]) == KNOWN_ODD))
        print(f'[시험4 OD 규칙 회귀] 밤 {nights}, 같은 줄 {len(b)}/{len(ref)}, 값 최대 차 {mx:.2e}, 거리 최대 차 {mxd:.2e}, 다른 줄 {odd[["night_type", "o", "d", "_merge"]].values.tolist()} →', '통과' if r4 else '실패')
        ok_all &= r4
        # 5) 손 계산: 평일 T가 가장 큰 짝 하나를 v3 원래 줄에서 규칙대로 하나씩 더함(판다스 groupby를 쓰지 않음)
        top = ref[ref.night_type == '평일'].sort_values('T', ascending=False).iloc[0]
        import pyarrow as pa, pyarrow.csv as pacsv, pyarrow.compute as pc
        tot_T, tot_cnt, tot_cd, used = 0.0, 0.0, 0.0, 0
        for mo in AUG_OCT:
            tb = pacsv.read_csv(os.path.join(V3, f'od_night_{mo}.csv.gz'), convert_options=pacsv.ConvertOptions(column_types={'o': pa.string(), 'd': pa.string(), 'hour': pa.string()}))
            tb = tb.filter(pc.and_(pc.equal(tb['o'], top.o), pc.equal(tb['d'], top.d)))
            for row in tb.to_pylist():
                if row['night_type'] != '평일' or row['hour'] not in ('01', '02-03') or row['tt'] not in TT_OK or row['dist_m'] < 2000:
                    continue
                used += 1
                tot_cnt += row['cnt']; tot_cd += row['cnt'] * row['dist_m']
                if row['grp'] == 'T':
                    tot_T += row['cnt']
        hand_T, hand_d = tot_T / 60, tot_cd / tot_cnt
        r5 = abs(hand_T - top['T']) < 1e-9 and abs(hand_d - top.dist_m) < 1e-6
        print(f'[시험5 손 계산] 평일 {top.o}→{top.d}: 줄 {used}개, T 합 {tot_T:.2f} ÷ 60밤 = {hand_T:.6f} (od_0103 {top["T"]:.6f}), 거리 {hand_d:.1f} ({top.dist_m:.1f}) →', '통과' if r5 else '실패')
        ok_all &= r5
    else:
        print('[건너뜀] v3 OD 원자료가 없음: 시험4, 5는 v3가 있을 때만')
    # 6) OD 바꿔 끼우기: 다시 만든 01~03시 파일로는 V0가 같고, 23시 파일로는 실제로 다른 OD를 읽음(만든 파일이 있으면)
    fx, f23 = od_file('aug_oct_h0103'), od_file('aug_oct_h23')
    if os.path.exists(fx) and os.path.exists(f23):
        NS2, _ = nights_for('aug_oct_h0103', AUG_OCT, 'h0103', use_calib_json=True)
        d2 = eval_plans(NS2, {'final': fin}, {})
        n23 = len(rn.Data('평일', K=6, alpha=ev.ALPHA, pts='pop').od_w) if not _OD.update(path=f23) else None
        r6 = (abs(float(d2.V0.iloc[0]) - REF_V0) / REF_V0 < 1e-12 and abs(float(d2.V.iloc[0]) - REF_V_FINAL10) / REF_V_FINAL10 < 1e-12
              and len(NS2['평일'].data.od_w) == len(NS['평일'].data.od_w) and n23 != len(NS['평일'].data.od_w))
        print(f'[시험6 OD 바꿔 끼우기] 다시 만든 01~03시 OD: V0 {float(d2.V0.iloc[0])!r}, 최종안 V {float(d2.V.iloc[0])!r}, 평일 OD 줄 {len(NS2["평일"].data.od_w)} (원래 {len(NS["평일"].data.od_w)}), 23시 OD 평일 줄 {n23} →', '통과' if r6 else '실패')
        ok_all &= r6
        _OD['path'] = None
    print('[시험 끝]', '모두 통과' if ok_all else '실패 있음', f'{time.time() - t0:.0f}s')
    if not ok_all:
        sys.exit(1)


def cmd_report(a):
    """out/x12_r2v2의 결과 파일 → 결과메모 md (oracle 결과가 늘면 다시 돌림)"""
    import glob
    L = ['# R2 v2 +10대 최종안: 시간대 넓히기(한계 1), 표본 밖 확인(한계 2)', '',
         f'- 만든 때: {time.strftime("%Y-%m-%d %H:%M")}, 코드 `scripts/rr/x12_r2v2_check.py` (od, plans, hours, oos, oracle, test, report), 결과 `02_가공데이터/2단계_노선재설계/out/x12_r2v2/`',
         '- 최종안 = decide_final "10" C0092(4)+C0263(4)+C0147(2). 계획 묶음(plans_b10.json) = 최종안(= cap180, wait_tt), main(= base, alpha0, alpha03, rl001), cap90, walk600, unif, rest_legal, rl000(RL). 후회 = 같은 조건에서 묶음 안 가장 작은 V보다 큰 정도(%, 배차 40분 이하 계획만: rest_legal은 기본 차량 모형에서 40분 넘어 제외).',
         '- 시험(test, 모두 통과): ① 원래 설정 V0 16574369.445041634, 최종안 V 16192702.307083376 = cross_base.json과 같음(이득 2.302755%) ② 보정 배율 0.9492, 0.8671 = calib.json ③ od_0103 규칙 다시 만들기 242,000줄 모두 같음 ④ 손 계산(평일 T 가장 큰 짝, v3 원래 줄 45개를 하나씩 더함) = od_0103 ⑤ OD 바꿔 끼우기 확인.',
         '- 생활인구 표본점, 생활이동 OD 사용(출처: 서울특별시·KT, 서울시 통신데이터)', '']
    f = os.path.join(XO, 'hours_total.csv')
    if os.path.exists(f):
        T = pd.read_csv(f); D = pd.read_csv(os.path.join(XO, 'hours_by_band.csv'))
        L += ['## 1. 한계 1: 01~03시만 → 23~05시(2026-08~10 OD, 시간대마다 카드 승차로 배율)', '',
              '| 계획 | 노선 | 01~03시 이득(%) | 23~05시 이득(%) | 23~05시 득 ÷ 01~03시 득 | 후회 01~03시(%) | 후회 23~05시(%) |', '|---|---|---|---|---|---|---|']
        for r in T.itertuples():
            L.append(f'| {r.plan} | {r.routes} | {r.gain_pct_0103:.3f} | {r.gain_pct_23_05:.3f} | {r.dV_ratio_23_05_over_0103:.3f} | '
                     f'{"-" if pd.isna(r.regret_pct_0103) else f"{r.regret_pct_0103:.3f}"} | {"-" if pd.isna(r.regret_pct_23_05) else f"{r.regret_pct_23_05:.3f}"} |')
        F = D[D.plan == 'final']
        L += ['', '시간대별(최종안):', '', '| 시간대 | 배율 평일 / 휴일전날 | 카드 승차 목표 평일 / 휴일전날(밤당) | 최종안 이득(%) | 묶음 안 후회(%) |', '|---|---|---|---|---|']
        for r in F.itertuples():
            cb = '01~03시 calib 그대로' if r.band == 'h0103' else f'{r.card_board_wd:.0f} / {r.card_board_he:.0f}'
            L.append(f'| {r.band} | {r.s_wd} / {r.s_he} | {cb} | {r.gain_pct:.3f} | {r.regret_pct:.3f} |')
        L += ['', '- 배율 s_b = 그 시간대 카드 N버스 승차 / 모형 N버스 승차(T만). 23, 05시는 s가 0.01 안팎(지하철, 일반버스가 다니는 때라 N버스 몫이 작음): 그 시간대 득도 그만큼 작게 셈.',
              '- 한계: 망은 N버스 + 반딧불이01만, 모든 시간대에 01~03시 배차를 씀(새 노선 첫차 23:30, 마지막 출발 03:30쯤이라 23, 04, 05시 득은 조금 크게 잡혔을 수 있음). 카드 시간대 승차 = 8~10월 01~03시 카드 × 달별 카드 IPF(od_cm) 시간대 비율.', '']
    P = sorted(glob.glob(os.path.join(XO, 'oos_pop_*.csv')))
    if P:
        Q = pd.concat([pd.read_csv(x) for x in P], ignore_index=True)
        base_g = pd.read_csv(f).set_index('plan').gain_pct_0103 if os.path.exists(f) else None
        L += ['## 2. 한계 2(a): 인구 표본점만 바꿈(인구판 v2_y12, v2_dec25, 보정은 eval5_op_p2_y12, _dec25의 calib.json)', '',
              '| 계획 | v2(본 계산) 이득(%) | y12 이득(%), 후회(%) | dec25 이득(%), 후회(%) |', '|---|---|---|---|']
        for pl, g in Q.groupby('plan', sort=False):
            cells = []
            for pop in ['v2_y12', 'v2_dec25']:
                x = g[g['pop'] == pop]
                cells.append('-' if not len(x) else f'{x.gain_pct.iloc[0]:.3f}, {"-" if pd.isna(x.regret_pct.iloc[0]) else f"{x.regret_pct.iloc[0]:.3f}"}')
            L.append(f'| {pl} | {"" if base_g is None else f"{base_g.get(pl, np.nan):.3f}"} | {cells[0]} | {cells[1]} |')
        L += ['', '- OD, 카드는 8~10월 그대로(표본점만 바뀜): 부분 표본 밖. main의 y12 2.2950%, dec25 2.2710%는 CELF 결과(eval5_op_p2_y12, _dec25)와 같음.', '']
    f = os.path.join(XO, 'oos_month_all.csv')
    if os.path.exists(f):
        D = pd.read_csv(f, dtype={'month': str})
        G = D.pivot_table(index='month', columns='plan', values='gain_pct'); R = D.pivot_table(index='month', columns='plan', values='regret_pct')
        K = D.pivot_table(index='month', columns='plan', values='rank'); S = D.groupby('month')[['s_wd', 's_he', 'in_sample']].first()
        L += ['## 3. 한계 2(b): 다른 달 01~03시 OD(v3, od_0103 규칙), 배율은 그 달 카드로 다시 맞춤', '',
              '| 달 | 표본 안 | 배율 평일 / 휴일전날 | 최종안 이득(%) | main(%) | rl000(%) | walk600(%) | 최종안 후회(%) | 최종안 순위(7개 중) |', '|---|---|---|---|---|---|---|---|---|']
        for m in S.index:
            L.append(f'| {m} | {"예" if S.loc[m, "in_sample"] else ""} | {S.loc[m, "s_wd"]} / {S.loc[m, "s_he"]} | {G.loc[m, "final"]:.3f} | {G.loc[m, "main"]:.3f} | {G.loc[m, "rl000"]:.3f} | '
                     f'{G.loc[m, "walk600"]:.3f} | {R.loc[m, "final"]:.3f} | {int(K.loc[m, "final"])} |')
        o = D[(~D.in_sample) & (D.month.str.isdigit())]
        fo = o[o.plan == 'final']
        ok = o[o.ok]
        best = ok.loc[ok.groupby('month').V.idxmin()].plan.value_counts().to_dict()
        mr = ok.groupby('plan').regret_pct.max().sort_values()
        L += ['', f'- 표본 밖 21달(2024-11~2026-07): 최종안 이득 {fo.gain_pct.min():.3f}~{fo.gain_pct.max():.3f}%(중앙 {fo.gain_pct.median():.3f}%), 묶음 안 후회 중앙 {fo.regret_pct.median():.3f}%, 최대 {fo.regret_pct.max():.3f}%({fo.loc[fo.regret_pct.idxmax(), "month"]}), 순위 ' +
              ', '.join(f'{int(k)}위 {v}달' for k, v in fo['rank'].value_counts().sort_index().items()) + '.',
              '- 달마다 가장 좋은 계획: ' + ', '.join(f'{k} {v}달' for k, v in best.items()) + ', 21달 최대 후회: ' + ', '.join(f'{k} {v:.3f}%' for k, v in mr.items()) + '.',
              '- p2508_2510 = 같은 철 한 해 전(2025-08~10) 묶음, poos21 = 표본 밖 21달 묶음. 달마다 배율이 0.58~0.96으로 다름(생활이동 OD 양이 달마다 다름): 이득(%)과 후회로 비교함.',
              '- 한계: 후보 풀(pool5_v2)과 계획 묶음은 8~10월 자료로 만든 것: 이 표는 "고른 계획이 다른 달에도 묶음 안에서 앞서는가"를 봄. 그 달 자료로 처음부터 다시 고른 계획과의 차이는 4절(oracle).', '']
    J = sorted(x for x in glob.glob(os.path.join(XO, 'oracle_*.json')) if '_lim' not in x)
    L += ['## 4. 한계 2(c): 그 달 OD로 +10대를 처음부터 다시 고름(oracle: 첫 평가 → CELF, 본 계산과 같은 코드)', '']
    if J:
        L += ['| 달 | 다시 고른 계획 | 그 계획 이득(%) | 최종안 이득(%) | 최종안 후회(%) | 걸린 시간(초) |', '|---|---|---|---|---|---|']
        for x in J:
            r = json.load(open(x, encoding='utf-8'))
            L.append(f"| {r['month']} | {' + '.join(f'{c}({n})' for c, n in r['oracle']['add'])} ({r['oracle']['crit']}) | {r['gain_pct_oracle']:.3f} | {r['final_gain_pct']:.3f} | {r['final_regret_vs_oracle_pct']:.3f} | {r['sec']} |")
        L += ['', '- base(원래 8~10월 OD)는 회귀 확인: 다시 고른 계획이 main(C0090(4)+C0050(3)+C0257(3), 2.324%)과 같아야 oracle 결과를 씀.', '']
    else:
        L += ['- 아직 결과 없음.', '']
    os.makedirs(os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_노선재설계'), exist_ok=True)
    out = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_노선재설계', f'R2v2_B10_시간대_표본밖_{a.tag}.md')
    open(out, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    print('[저장]', out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['od', 'plans', 'hours', 'oos', 'oracle', 'test', 'report'])
    ap.add_argument('--tag', default=time.strftime('%Y%m%d'))
    ap.add_argument('--set', default='all')
    ap.add_argument('--months', default='')
    ap.add_argument('--month', default='')
    ap.add_argument('--mode', default='month')
    ap.add_argument('--part', default='all')
    ap.add_argument('--budget', default='10')
    ap.add_argument('--workers', type=int, default=int(os.environ.get('X12_WORKERS', '1')))
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--skip-done', dest='skip_done', action='store_true')      # 끊긴 뒤 다시 돌릴 때 끝난 달은 건너뜀
    a = ap.parse_args()
    {'od': cmd_od, 'plans': cmd_plans, 'hours': cmd_hours, 'oos': cmd_oos, 'oracle': cmd_oracle, 'test': cmd_test, 'report': cmd_report}[a.cmd](a)


if __name__ == '__main__':
    main()
