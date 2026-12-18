# -*- coding: utf-8 -*-
"""카드(국토부 재차인원 및 혼잡도)와 정밀 평가기(sim.py) 차 안 인원 견주기 v2 + 2년 달별 보기

왜: card_check.loadcmp(card_load.md)는 TOPIS 재차와만 견줌. 여기서는 평가기가 최종 시간표에서 내는
    정류소 및 시별 차 안 인원과 카드를 2026-08~10 밤(수요를 맞춘 때)에서 견준다.
카드 쪽: 02_가공데이터/카드검증/card_load_v2_cells.parquet(card_check.py agg2: 2년 730일, 달, 노선, 우리 순번, 밤 유형 및 시)
평가기 쪽: sim.simulate를 고치지 않고 부름(eval_v6와 같은 설정: Net(speed=True), 노선별 난수, 정차 0, 승객 창 = 현행,
    출발 변동 dep_jitter_v4(현행은 잔여 변동분), lead 30분, k = 0.25). 차 안 인원은 cap 자리에 Rec(아래)를 넣어 받음:
    simulate는 정류소를 떠날 때마다 max(int(load) - cap, 0)을 세므로 int - Rec가 Rec.__rsub__(load)를 부름. 50을 빼 돌려주므로
    평가 결과(crowd_pax_min 등)는 cap=50과 같고(시험: rec_check), record_pass=True의 통과 표와 한 줄씩 짝이 맞음(길이 확인).
    떠날 때 인원 = 그 정류소에서 내리고 탄 뒤, 닿을 때 인원 = 같은 차 앞 정류소에서 떠날 때 인원(첫 정류소 0).
단계: check 기록기를 넣은 평가가 cap=50 평가와 똑같은지(승객, 버스 표) 및 한 번 걸리는 시간
      sim   평가기 돌림 → 02_가공데이터/카드검증/sim_load_<안><수요>_<밤 유형>.parquet(칸 합), sim_load_hist_*.parquet 및 sim_load_kpi_*.csv
            (--odsfx _cm202412,... = card_month 달 수요로: 12월 붐빔 보기)
      cgst  (원자료가 있어야 함) cgst의 뜻 및 카드 자체 점검 → <OPT2_LOGS>/card_load_v2_cgst.json 및 card_load_v2_selfcheck.csv
      cmp   견주기 → <OPT2_LOGS>/card_load_v2.md 및 card_load_v2_*.csv
사용: python scripts/opt2/card_load_v2.py sim [--n 40] [--seed0 1000] [--k 0.25] [--workers 6] [--plans base,final] [--odsfx _cm202412,_cm202512]
      python scripts/opt2/card_load_v2.py cgst
      python scripts/opt2/card_load_v2.py verify   (기록기 시험 + 원자료 손 계산 → card_load_v2_verify.json)
      python scripts/opt2/card_load_v2.py cmp
      결과를 낸 설정: sim --n 100(기준 수요) 및 sim --n 50 --odsfx _cm202412,_cm202512,_cm202608,_cm202609,_cm202610, cgst, verify 및 cmp
      (OPT2_DATA=02_가공데이터/2단계_최적화_운행일 및 OPT2_LOGS=04_실행파일_메모/결과메모/2단계_최적화_운행일)
"""
import argparse, json, math, os, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('CUDA_VISIBLE_DEVICES', '-1')
import opt2cfg

ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, '02_가공데이터', '카드검증')
D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = ('평일', '휴일전날')
H7 = [23, 0, 1, 2, 3, 4, 5]
FINAL = {'평일': 'jointgms10p15s16_optx_law_rb_final_wd', '휴일전날': 'jointgms10p15s16_optx_law'}   # 최종 선정 1위 안


class Rec:
    """sim.simulate의 cap 자리: 떠날 때 차 안 인원을 차례대로 적고 load - cap을 돌려줌(평가 결과는 cap과 같음)"""
    def __init__(self, cap=50):
        self.cap, self.v = cap, []

    def __rsub__(self, x):
        self.v.append(int(x))
        return x - self.cap


def plan_name(plan, ntype):
    """'base' = 현행, 'final' = 최종 안(FINAL), 그 밖은 시나리오 이름 그대로(scen_v6_<이름>_<밤 유형>.json, 예 jointgcc1_add40)"""
    return 'base' if plan == 'base' else FINAL[ntype] if plan == 'final' else plan


def plan_tag(plan):
    return plan if plan in ('base', 'final') else 'sc-' + plan


def _work(args):
    """(밤 유형, 안 목록, 난수 목록, k) → 칸 합, 인원 막대 및 지표(한 프로세스)"""
    ntype, plans, seeds, k, odsfx = args
    if odsfx:
        os.environ['OPT2_ODSFX'] = odsfx                     # 수요만 바꿈(예 _cm202512 = 카드 2025-12 달 수요, card_month.py)
    else:
        os.environ.pop('OPT2_ODSFX', None)
    import sim
    import eval_v6 as ev
    net = sim.Net(ntype, speed=True)
    base = ev.load(f'scen_v6_base_{ntype}')
    sig, sig_base = ev.dep_sigma(ntype, None)
    out = {}
    for plan in plans:
        scen = base if plan == 'base' else ev.load(f'scen_v6_{plan_name(plan, ntype)}_{ntype}')
        dm = ev.dep_map(scen, base, sig, sig_base)
        cells, hist, kp = [], [], []
        for sd in seeds:
            rec = Rec(50)
            P, B, PS = sim.simulate(net, scen, seed=sd, cap=rec, noise_k=k, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0),
                                    win_scen=base, dep_sd_by_route=dm, lead=30.0, record_pass=True)
            if len(rec.v) != len(PS):
                raise SystemExit(f'[멈춤] 기록 {len(rec.v)}과 통과 표 {len(PS)}의 길이가 다름')
            PS = PS.reset_index(drop=True)
            PS['dep'] = np.array(rec.v, dtype=np.int32)
            PS['arr'] = PS.groupby(['route', 'bus'])['dep'].shift(1).fillna(0).astype(np.int32)
            hh = np.floor(PS['t'].to_numpy() / 60.0).astype(int) % 24
            PS['hour'] = hh
            PS['our_seq'] = PS['stop'].astype(int) + 1
            PS['gt50'] = (PS['dep'] > 50).astype(np.int32)
            PS['ge70'] = (PS['dep'] >= 70).astype(np.int32)
            PS['dep2'] = PS['dep'].astype(float) ** 2
            g = PS.groupby(['route', 'our_seq', 'hour']).agg(passes=('dep', 'size'), dep_sum=('dep', 'sum'), dep_sq=('dep2', 'sum'),
                                                              arr_sum=('arr', 'sum'), gt50=('gt50', 'sum'), ge70=('ge70', 'sum'))
            cells.append(g)
            hist.append(PS.groupby(['route', 'hour', 'dep']).size().rename('n'))
            kk = sim.kpi(P, B)
            kk.update({'seed': sd, 'plan': plan, 'passes': int(len(PS)), 'pass_gt50': int(PS['gt50'].sum()), 'pass_ge70': int(PS['ge70'].sum()),
                       'max_load': int(PS['dep'].max())})
            kp.append(kk)
        c = pd.concat(cells).groupby(level=[0, 1, 2]).sum()
        h = pd.concat(hist).groupby(level=[0, 1, 2]).sum()
        out[plan] = (c, h, pd.DataFrame(kp))
    return ntype, odsfx, out


def rec_check(ntype='평일', seed=1000, k=0.25):
    """Rec를 넣은 평가가 cap=50 평가와 같은지(지표, 승객 표 및 버스 표)"""
    import sim
    import eval_v6 as ev
    net = sim.Net(ntype, speed=True)
    base = ev.load(f'scen_v6_base_{ntype}')
    sig, sig_base = ev.dep_sigma(ntype, None)
    dm = ev.dep_map(base, base, sig, sig_base)
    kw = dict(seed=seed, noise_k=k, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0), win_scen=base, dep_sd_by_route=dm, lead=30.0)
    t0 = time.time()
    P1, B1 = sim.simulate(net, base, cap=50, **kw)
    t1 = time.time()
    rec = Rec(50)
    P2, B2, PS = sim.simulate(net, base, cap=rec, record_pass=True, **kw)
    same = P1.equals(P2) and B1.equals(B2)
    print(f'rec_check {ntype} 난수 {seed}: 같음 {same}, 지표 {sim.kpi(P1, B1)}, 기록 {len(rec.v)} = 통과 {len(PS)}, 한 번 {t1 - t0:.1f}초', flush=True)
    return same


def verify():
    """시험 셋 → <OPT2_LOGS>/card_load_v2_verify.json
    1) 기록기를 넣은 평가 = cap=50 평가(승객 및 버스 표가 똑같음, 두 밤 유형) 2) 기록한 떠날 때 인원의 차마다 최댓값 = 버스 표 maxload(짝 맞춤)
    3) 손 계산(원자료): 2026-09 평일 N26 01시에서 지난 횟수가 가장 많은 우리 순번 칸을 원자료에서 따로 셈 → agg2 칸과 견줌"""
    import sim
    import eval_v6 as ev
    out = {'made': time.strftime('%Y-%m-%d %H:%M')}
    for nt in NT:
        net = sim.Net(nt, speed=True)
        base = ev.load(f'scen_v6_base_{nt}')
        sig, sb = ev.dep_sigma(nt, None)
        dm = ev.dep_map(base, base, sig, sb)
        kw = dict(seed=1001, noise_k=0.25, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0), win_scen=base, dep_sd_by_route=dm, lead=30.0)
        P1, B1 = sim.simulate(net, base, cap=50, **kw)
        rec = Rec(50)
        P2, B2, PS = sim.simulate(net, base, cap=rec, record_pass=True, **kw)
        PS = PS.reset_index(drop=True)
        PS['dep'] = rec.v
        j = pd.concat([PS.groupby(['route', 'bus'])['dep'].max().rename('rec'), B2.set_index(['route', 'bus'])['maxload'].rename('B')], axis=1)
        out[nt] = {'same_as_cap50': bool(P1.equals(P2) and B1.equals(B2)), 'buses': int(len(j)), 'maxload_equal': int((j['rec'] == j['B']).sum()),
                   'records': len(rec.v), 'passes': int(len(PS)), 'negative_loads': int((PS['dep'] < 0).sum())}
    D_CARD = os.path.join(ROOT, '01_원천데이터', '국토부_교통카드')
    if os.path.isdir(D_CARD):
        c = pd.read_parquet(os.path.join(OUT, 'card_load_v2_cells.parquet'))
        x = c[(c.ym == '202609') & (c.route == 'N26') & (c.ntype == '평일') & (c.hour == 1)].sort_values('cg_n', ascending=False).iloc[0]
        s_ = int(x.our_seq)
        mp = pd.read_parquet(os.path.join(OUT, 'card_load_v2_seqmap.parquet'))
        mp = mp[(mp.ym == '202609') & (mp.route == 'N26') & (mp.our_seq == s_)]
        nights = pd.read_csv(os.path.join(OUT, 'card_load_v2_nights.csv'), dtype={'night': str, 'ym': str})
        nights['excluded'] = nights['excluded'].fillna('')
        ns = nights[(nights.ym == '202609') & (nights.ntype == '평일') & (nights.excluded == '')].night.tolist()
        T = {'tzon': str, 'sttn_id': str, 'rte_id': str}
        jw = jn = cgs = cgn = 0
        for n8 in ns:                                        # 01시 = 밤 d의 파일 d, tzon '25'(재차 및 혼잡도) 또는 '01'
            z = pd.read_csv(os.path.join(D_CARD, f'국토부_재차인원_N노선_{n8}.csv'), dtype=T)
            cc = pd.read_csv(os.path.join(D_CARD, f'국토부_혼잡도_N노선_{n8}.csv'), dtype=T)
            for _, m in mp.iterrows():
                zz = z[(z.rte_id == m.rte_id) & (z.sttn_seq == m.sttn_seq) & (z.sttn_nm == m.sttn_nm) & z.tzon.isin(['25', '01'])]
                sid = set(zz.sttn_id) if len(zz) else set(z[(z.rte_id == m.rte_id) & (z.sttn_seq == m.sttn_seq)].sttn_id)
                q = cc[(cc.rte_id == m.rte_id) & (cc.sttn_seq == m.sttn_seq) & cc.tzon.isin(['25', '01']) & cc.sttn_id.isin(sid)]
                cgs += float(q.cgst.sum()); cgn += len(q)
                if len(zz):
                    jw += float(zz.avg_scdtm_nope.mean()) * len(q); jn += len(q)
        out['hand_check'] = {'cell': f'2026-09 평일 N26 우리 순번 {s_} 01시', 'nights': len(ns),
                             'hand': {'passes': cgn, 'cg_sum': cgs, 'jae_wmean': round(jw / max(jn, 1), 4)},
                             'agg2': {'passes': int(x.cg_n), 'cg_sum': float(x.cg_sum), 'jae_wmean': round(float(x.jw_sum / max(x.jw_n, 1)), 4)}}
    json.dump(out, open(os.path.join(L, 'card_load_v2_verify.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False))


def verify_lines():
    f = os.path.join(L, 'card_load_v2_verify.json')
    if not os.path.exists(f):
        return []
    v = json.load(open(f, encoding='utf-8'))
    L_ = ['- 시험(card_load_v2.py verify): ' + ', '.join(f"{nt} 기록기 평가 = cap 50 평가 {v[nt]['same_as_cap50']}, 차마다 최대 인원 = maxload {v[nt]['maxload_equal']}/{v[nt]['buses']}, "
                                                    f"기록 {v[nt]['records']:,} = 통과 {v[nt]['passes']:,}" for nt in NT if nt in v) + '.']
    if 'hand_check' in v:
        h = v['hand_check']
        L_.append(f"- 손 계산(원자료에서 따로): {h['cell']}, {h['nights']}밤: 지난 횟수 {h['hand']['passes']}, cgst 합 {h['hand']['cg_sum']:,.0f}, 재차 지남 무게 평균 {h['hand']['jae_wmean']} "
                  f"vs agg2 {h['agg2']['passes']}, {h['agg2']['cg_sum']:,.0f}, {h['agg2']['jae_wmean']}.")
    return L_


def run_sim(a):
    import multiprocessing as mpc
    plans = a.plans.split(',')
    seeds = list(range(a.seed0, a.seed0 + a.n))
    w = max(1, min(a.workers, 6))
    jobs = []
    sfxs = [('' if x in ('', 'base') else x) for x in a.odsfx.split(',')] if a.odsfx else ['']   # 'base' = 기준 수요
    nts = [x for x in a.nt.split(',') if x] if a.nt else NT
    for nt in nts:
        assert nt in NT, nt
    for sfx in sfxs:
        for nt in nts:
            per = max(1, math.ceil(len(seeds) / max(1, w // len(nts))))
            for i in range(0, len(seeds), per):
                jobs.append((nt, plans, seeds[i:i + per], a.k, sfx))
    t0 = time.time()
    acc = {}
    with mpc.get_context('spawn').Pool(w) as pool:
        for nt, sfx, out in pool.imap_unordered(_work, jobs):
            for plan, (c, h, kp) in out.items():
                acc.setdefault((nt, plan, sfx), []).append((c, h, kp))
            print(f'{nt}{sfx}: 묶음 끝, {time.time() - t0:.0f}초', flush=True)
    os.makedirs(OUT, exist_ok=True)
    for (nt, plan, sfx), parts in acc.items():
        c = pd.concat([p[0] for p in parts]).groupby(level=[0, 1, 2]).sum().reset_index()
        h = pd.concat([p[1] for p in parts]).groupby(level=[0, 1, 2]).sum().reset_index()
        kp = pd.concat([p[2] for p in parts], ignore_index=True).sort_values('seed')
        c['nseeds'] = len(kp)
        nm = plan_name(plan, nt)
        tag = plan_tag(plan) + sfx
        px = a.prefix
        c.to_parquet(os.path.join(OUT, f'{px}_{tag}_{nt}.parquet'), index=False)
        h.to_parquet(os.path.join(OUT, f'{px}_hist_{tag}_{nt}.parquet'), index=False)
        kp.assign(scen=nm, k=a.k, odsfx=sfx).to_csv(os.path.join(OUT, f'{px}_kpi_{tag}_{nt}.csv'), index=False, encoding='utf-8-sig')
        print(f'{nt} {tag}({nm}): 난수 {len(kp)}, 통과/밤 {kp.passes.mean():,.0f}, 50명 넘음 {kp.pass_gt50.mean():.1f}, 70명 {kp.pass_ge70.mean():.1f}', flush=True)
    if a.odsfx or a.nt or a.prefix != 'sim_load':
        return
    json.dump({'made': time.strftime('%Y-%m-%d %H:%M'), 'n': a.n, 'seed0': a.seed0, 'k': a.k, 'plans': {nt: {p: plan_name(p, nt) for p in plans} for nt in NT},
               'sim': 'sim.simulate, eval_v6 설정(Net speed=True, route_rng, dwell 0, win_scen=현행, dep_jitter_v4, lead 30)',
               'secs': round(time.time() - t0)}, open(os.path.join(OUT, 'sim_load_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


# 견주기
SUMS = ['ride_sum', 'goff_sum', 'jae_sum', 'jae_n', 'jw_sum', 'jw_n', 'cg_sum', 'cg_sq', 'cg_n']
REF = ['202608', '202609', '202610']                      # 수요를 맞춘 때(8~10월)


def wr(a, b, w):
    a, b, w = (np.asarray(x, float) for x in (a, b, w))
    if len(a) < 3 or w.sum() <= 0:
        return np.nan
    ma, mb = np.average(a, weights=w), np.average(b, weights=w)
    va, vb = np.average((a - ma) ** 2, weights=w), np.average((b - mb) ** 2, weights=w)
    return float(np.average((a - ma) * (b - mb), weights=w) / math.sqrt(va * vb)) if va > 0 and vb > 0 else np.nan


def card_in():
    c = pd.read_parquet(os.path.join(OUT, 'card_load_v2_cells.parquet'))
    n = pd.read_csv(os.path.join(OUT, 'card_load_v2_nights.csv'), dtype={'night': str, 'ym': str})
    n['excluded'] = n['excluded'].fillna('')
    used = n[n['excluded'] == '']
    h = pd.read_parquet(os.path.join(OUT, 'card_load_v2_cgst_hist.parquet'))
    return c, n, used, h


def cap_by_route(c):
    """노선마다 cgst 100에 해당하는 사람 수 C = 100 × Σ(재차 × 지난 횟수) ÷ Σ(cgst 평균 × 지난 횟수): 2년 전체(재차가 있는 칸)"""
    x = c[c['jw_n'] > 0]
    g = x.assign(cgw=x['cg_mean'] * x['jw_n']).groupby('route')[['jw_sum', 'cgw']].sum()
    return (100 * g['jw_sum'] / g['cgw']).to_dict()


def persons(h, cap):
    return h['cgst'] * h['route'].map(cap) / 100.0


def cmp_all():
    t0 = time.time()
    c, nights, used, h = card_in()
    cap = cap_by_route(c)
    nn = used[used['ym'].isin(REF)].groupby('ntype').size().to_dict()
    cr = c[c['ym'].isin(REF)].groupby(['route', 'our_seq', 'ntype', 'hour'])[SUMS].sum().reset_index()
    cr['card_pp'] = cr['jw_sum'] / cr['jw_n'].where(cr['jw_n'] > 0)
    cr['card_pp_cg'] = cr['cg_sum'] / cr['cg_n'].where(cr['cg_n'] > 0) * cr['route'].map(cap) / 100
    cr['card_pass_n'] = cr['cg_n'] / cr['ntype'].map(nn)
    cr['card_ride_n'] = cr['ride_sum'] / cr['ntype'].map(nn)
    smeta = json.load(open(os.path.join(OUT, 'sim_load_meta.json'), encoding='utf-8'))
    S, K, HS = {}, {}, {}
    for tag in ('base', 'final'):
        for nt in NT:
            f = os.path.join(OUT, f'sim_load_{tag}_{nt}.parquet')
            if os.path.exists(f):
                x = pd.read_parquet(f)
                x['ntype'] = nt
                S[(tag, nt)] = x
                K[(tag, nt)] = pd.read_csv(os.path.join(OUT, f'sim_load_kpi_{tag}_{nt}.csv'))
                HS[(tag, nt)] = pd.read_parquet(os.path.join(OUT, f'sim_load_hist_{tag}_{nt}.parquet'))
    sb = pd.concat([S[('base', nt)] for nt in NT], ignore_index=True)
    ns = int(sb['nseeds'].iloc[0])
    sb['sim_dep'] = sb['dep_sum'] / sb['passes']
    sb['sim_arr'] = sb['arr_sum'] / sb['passes']
    sb['sim_pass_n'] = sb['passes'] / sb['nseeds']
    m = cr.merge(sb[['route', 'our_seq', 'ntype', 'hour', 'sim_dep', 'sim_arr', 'sim_pass_n', 'dep_sum', 'passes', 'nseeds']],
                 on=['route', 'our_seq', 'ntype', 'hour'], how='outer')
    both = m[(m['jw_n'] > 0) & (m['passes'] > 0)].copy()
    both['w'] = both['card_pass_n']
    out_cells = m.copy()
    out_cells.to_csv(os.path.join(L, 'card_load_v2_cells.csv'), index=False, encoding='utf-8-sig')

    def stat(x):
        w = x['w']
        return {'칸': len(x), 'r_떠날때': wr(x['card_pp'], x['sim_dep'], w), '비_떠날때': (w * x['card_pp']).sum() / (w * x['sim_dep']).sum(),
                'r_닿을때': wr(x['card_pp'], x['sim_arr'], w), '비_닿을때': (w * x['card_pp']).sum() / (w * x['sim_arr']).sum(),
                '카드_인원': np.average(x['card_pp'], weights=w), '평가기_인원': np.average(x['sim_dep'], weights=w),
                '카드_통과/밤': x['card_pass_n'].sum(), '평가기_통과/밤': x['sim_pass_n'].sum(),
                '인원×통과 비': (x['jw_sum'].sum() / nn[x['ntype'].iat[0]]) / (x['dep_sum'].sum() / ns)}
    rows_r, rows_h, rows_o, rows_p = [], [], [], []
    for nt in NT:
        x = both[both['ntype'] == nt]
        rows_o.append({'밤 유형': nt, **stat(x)})
        for r, y in x.groupby('route'):
            rows_r.append({'밤 유형': nt, '노선': r, **stat(y)})
        for hh in H7:
            y = x[x['hour'] == hh]
            if len(y):
                rows_h.append({'밤 유형': nt, '시': hh, **stat(y)})
        # 정류소 모양(시를 합침): 지남 무게 평균끼리
        g = x.groupby(['route', 'our_seq']).agg(jw=('jw_sum', 'sum'), jn=('jw_n', 'sum'), ds=('dep_sum', 'sum'), ps=('passes', 'sum'), w=('w', 'sum'))
        g = g[(g['jn'] > 0) & (g['ps'] > 0)]
        rows_p.append({'밤 유형': nt, '정류소': len(g), 'r': wr(g['jw'] / g['jn'], g['ds'] / g['ps'], g['w']),
                       'r_노선마다_가운데': float(np.nanmedian([wr(q['jw'] / q['jn'], q['ds'] / q['ps'], q['w']) for _, q in g.groupby(level=0)]))})
    R_o, R_r, R_h, R_p = (pd.DataFrame(z) for z in (rows_o, rows_r, rows_h, rows_p))
    R_r.to_csv(os.path.join(L, 'card_load_v2_routes.csv'), index=False, encoding='utf-8-sig')
    R_h.to_csv(os.path.join(L, 'card_load_v2_hours.csv'), index=False, encoding='utf-8-sig')

    # 붐빔: 카드(혼잡도 → 사람 수 = cgst × C/100) vs 평가기(떠날 때 인원)
    hr = h[h['ym'].isin(REF)].copy()
    hr['p'] = persons(hr, cap)
    crowd = []
    for nt in NT:
        x = hr[hr['ntype'] == nt]
        tot = x['n'].sum()
        rec = {'밤 유형': nt, '카드 통과/밤': tot / nn[nt], '카드 >50명': x.loc[x['p'] > 50, 'n'].sum() / tot,
               '카드 >70명': x.loc[x['p'] > 70, 'n'].sum() / tot, '카드 cgst>100': x.loc[x['cgst'] > 100, 'n'].sum() / tot,
               '카드 최대 cgst': int(x.loc[x['n'] > 0, 'cgst'].max())}
        for tag in ('base', 'final'):
            if (tag, nt) in HS:
                y = HS[(tag, nt)]
                y = y[y['hour'].isin(H7)]
                t2 = y['n'].sum()
                rec[f'{tag} 통과/밤'] = t2 / ns
                rec[f'{tag} >50명'] = y.loc[y['dep'] > 50, 'n'].sum() / t2
                rec[f'{tag} 70명(꽉 참)'] = y.loc[y['dep'] >= 70, 'n'].sum() / t2
                rec[f'{tag} 평균 인원'] = (y['dep'] * y['n']).sum() / t2
        crowd.append(rec)
    CR = pd.DataFrame(crowd)
    CR.to_csv(os.path.join(L, 'card_load_v2_crowd.csv'), index=False, encoding='utf-8-sig')
    crr = []
    for nt in NT:
        x = hr[hr['ntype'] == nt]
        for r, y in x.groupby('route'):
            tot = y['n'].sum()
            rec = {'밤 유형': nt, '노선': r, 'C(cgst 100 = 사람)': cap[r], '카드 >50명': y.loc[y['p'] > 50, 'n'].sum() / tot,
                   '카드 >70명': y.loc[y['p'] > 70, 'n'].sum() / tot}
            for tag in ('base', 'final'):
                if (tag, nt) in HS:
                    z = HS[(tag, nt)]
                    z = z[(z['route'] == r) & z['hour'].isin(H7)]
                    rec[f'{tag} >50명'] = z.loc[z['dep'] > 50, 'n'].sum() / z['n'].sum()
                    rec[f'{tag} 70명'] = z.loc[z['dep'] >= 70, 'n'].sum() / z['n'].sum()
            crr.append(rec)
    CRR = pd.DataFrame(crr)
    CRR.to_csv(os.path.join(L, 'card_load_v2_crowd_routes.csv'), index=False, encoding='utf-8-sig')
    # 최종 안 vs 현행(평가기 지표, 공통 난수)
    KP = []
    for nt in NT:
        for tag in ('base', 'final'):
            if (tag, nt) in K:
                k_ = K[(tag, nt)]
                KP.append({'밤 유형': nt, '안': tag, '이름': str(k_['scen'].iloc[0]), '난수': len(k_), **{c_: k_[c_].mean() for c_ in
                           ('mean_wait', 'p_wait_gt20', 'stranded', 'passed_by_full', 'buses_over_cap', 'crowd_pax_hours', 'pass_gt50', 'pass_ge70', 'max_load', 'runs', 'bus_hours')}})
    KP = pd.DataFrame(KP)
    KP.to_csv(os.path.join(L, 'card_load_v2_final_vs_base.csv'), index=False, encoding='utf-8-sig')
    MO = month_view(c, nights, used, h, cap)
    DEC = dec_view(MO[0])
    SUP = supply_view()
    write_md(R_o, R_r, R_h, R_p, CR, CRR, KP, MO, cap, nn, ns, smeta, nights, DEC, SUP)
    print(f'cmp 끝 {time.time() - t0:.0f}초')


def month_view(c, nights, used, h, cap):
    """달 × 밤 유형: 밤 승차, 차 안 인원, 지난 횟수 및 50명 넘는 비율(2026-08~10 대비)"""
    g = c.groupby(['ym', 'ntype'])[SUMS].sum()
    n = used.groupby(['ym', 'ntype']).size().rename('nights')
    g = g.join(n)
    hh = h.copy()
    hh['p'] = persons(hh, cap)
    hg = hh.groupby(['ym', 'ntype']).apply(lambda x: pd.Series({'p50': x.loc[x['p'] > 50, 'n'].sum() / x['n'].sum(),
                                                                'c100': x.loc[x['cgst'] > 100, 'n'].sum() / x['n'].sum()}))
    g = g.join(hg)
    g['승차/밤'] = g['ride_sum'] / g['nights']
    g['인원/통과'] = g['jw_sum'] / g['jw_n']
    g['인원×통과/밤'] = g['jw_sum'] / g['nights']
    g['통과/밤'] = g['cg_n'] / g['nights']
    g = g.reset_index()
    ref = c[c['ym'].isin(REF)].groupby('ntype')[SUMS].sum().join(used[used['ym'].isin(REF)].groupby('ntype').size().rename('nights'))
    rr = {'승차/밤': ref['ride_sum'] / ref['nights'], '인원/통과': ref['jw_sum'] / ref['jw_n'], '인원×통과/밤': ref['jw_sum'] / ref['nights'],
          '통과/밤': ref['cg_n'] / ref['nights']}
    hr = hh[hh['ym'].isin(REF)].groupby('ntype').apply(lambda x: x.loc[x['p'] > 50, 'n'].sum() / x['n'].sum())
    for k_, v in rr.items():
        g[k_ + ' 비'] = g[k_] / g['ntype'].map(v)
    g['p50 비'] = g['p50'] / g['ntype'].map(hr)
    mr = used.assign(mr=used['matched_ride'] * used['ride']).groupby(['ym', 'ntype'])[['mr', 'ride']].sum()
    g['맞은 승차 비율'] = [mr.loc[(y, t), 'mr'] / mr.loc[(y, t), 'ride'] for y, t in zip(g['ym'], g['ntype'])]
    mf = os.path.join(D, 'od_cm_meta.json')
    if os.path.exists(mf):
        cm = json.load(open(mf, encoding='utf-8')).get('months', {})
        g['card_month 승차/밤'] = [cm.get(y, {}).get('board_23_05_per_night', {}).get(t, np.nan) for y, t in zip(g['ym'], g['ntype'])]
    g.to_csv(os.path.join(L, 'card_load_v2_month.csv'), index=False, encoding='utf-8-sig')
    # 밤마다(밤 × 노선 합이 있으면): 12월 붐비는 밤
    f = os.path.join(OUT, 'card_load_v2_night_route.parquet')
    top = None
    if os.path.exists(f):
        nr = pd.read_parquet(f)
        nr['ym'] = nr['night'].str[:6]
        hi = pd.read_parquet(os.path.join(OUT, 'card_load_v2_night_cgst_hi.parquet'))
        hi['p'] = persons(hi, cap)
        p50 = hi[hi['p'] > 50].groupby('night')['n'].sum()
        nt_ = nr.groupby(['night', 'ntype', 'ym'])[['ride', 'jw_sum', 'jw_n', 'cg_n']].sum().reset_index()
        nt_['p50_n'] = nt_['night'].map(p50).fillna(0)
        nt_['인원/통과'] = nt_['jw_sum'] / nt_['jw_n']
        nt_['p50'] = nt_['p50_n'] / nt_['cg_n']
        nt_.to_csv(os.path.join(L, 'card_load_v2_nights_net.csv'), index=False, encoding='utf-8-sig')
        top = nt_
    return g, top


def dec_view(g):
    """카드 달 수요(card_month od_cm<YYYYMM>)로 돌린 평가기: 12월(2024 및 2025) vs 8~10월(현행 및 최종 안)"""
    rows = []
    for sfx in ('_cm202412', '_cm202512', '_cm202608', '_cm202609', '_cm202610'):
        for nt in NT:
            for tag in ('base', 'final'):
                fk = os.path.join(OUT, f'sim_load_kpi_{tag}{sfx}_{nt}.csv')
                fh = os.path.join(OUT, f'sim_load_hist_{tag}{sfx}_{nt}.parquet')
                if not (os.path.exists(fk) and os.path.exists(fh)):
                    continue
                k_ = pd.read_csv(fk)
                y = pd.read_parquet(fh)
                y = y[y['hour'].isin(H7)]
                t2 = y['n'].sum()
                cm = g[(g['ym'] == sfx[3:]) & (g['ntype'] == nt)]
                rows.append({'수요': sfx[3:], '밤 유형': nt, '안': tag, '난수': len(k_), '평가기 >50명 비율': y.loc[y['dep'] > 50, 'n'].sum() / t2,
                             '평가기 70명 비율': y.loc[y['dep'] >= 70, 'n'].sum() / t2, '평가기 평균 인원': (y['dep'] * y['n']).sum() / t2,
                             '>50명 통과/밤': k_['pass_gt50'].mean(), '붐빔 사람×시간': k_['crowd_pax_hours'].mean(), '꽉 차 지나침': k_['passed_by_full'].mean(),
                             '승차 실패': k_['stranded'].mean(), '평균 대기': k_['mean_wait'].mean(), '승객': k_['pax'].mean(),
                             '카드 >50명 비율': float(cm['p50'].iat[0]) if len(cm) else np.nan, '카드 승차/밤': float(cm['승차/밤'].iat[0]) if len(cm) else np.nan})
    d = pd.DataFrame(rows)
    if len(d):
        d.to_csv(os.path.join(L, 'card_load_v2_dec_eval.csv'), index=False, encoding='utf-8-sig')
    return d


# 연말 휴일전날 공급 안(차를 더 넣으면)
SUP_ADDS = [20, 40, 60, 80, 120, 160]
YE_ADDS = [60, 80, 120, 160]   # 연말(2025-12 카드) 수요로 다시 짠 안(cc1과 같은 vec_grad 설정 + OPT2_ODSFX=_cm202512)
SUP_FAM = [('평소 수요로 짠 안', ['final'] + [f'jointgcc1_add{x}' for x in SUP_ADDS]),
           ('연말 수요로 다시 짠 안', [f'jointgye25_add{x}' for x in YE_ADDS])]
SUP_PLANS = ['base', 'final'] + [f'jointgcc1_add{x}' for x in SUP_ADDS] + [f'jointgye25_add{x}' for x in YE_ADDS]
SUP_DEM = [('', '기준 수요'), ('_cm202412', '2024-12 카드 수요'), ('_cm202512', '2025-12 카드 수요')]
SUP_M = [('pass_gt50', '50명 넘는 통과/밤'), ('passed_by_full', '꽉 차 지나침'), ('stranded', '승차 실패'), ('crowd_pax_hours', '붐빔 사람×시간')]


def supply_fleet(names, nt='휴일전날'):
    """안마다 운행 수, 차량 시간 및 최소 필요 차량 수(block_min_fleet.py의 바퀴 잇기를 읽기만 해서 씀: 그 파일의 출력은 건드리지 않음)"""
    fp = os.path.join(L, 'card_load_v2_supply_fleet.csv')
    if os.path.exists(fp):
        f = pd.read_csv(fp)
        if set(names) <= set(f['scen']):
            return f
    import block_min_fleet as bm
    import sim
    term = bm.terminals()
    site_of, txy, tkeys = bm.sites(term)
    net = sim.Net(nt, speed=True)
    rows = []
    for nm in names:
        plan = json.load(open(os.path.join(D, f'scen_v6_{nm}_{nt}.json'), encoding='utf-8'))
        lp = bm.loops(net, plan)
        rec = {'scen': nm, 'runs': sum(len(v) for v in plan.values()), 'loops': len(lp), 'veh_h': round(sum(r[3] - r[2] for r in lp) / 60.0, 1)}
        for mode in ('own', 'site'):
            rec[mode] = int(bm.min_fleet(lp, mode, site_of, txy, tkeys, 2.0)[0])
        rows.append(rec)
    f = pd.DataFrame(rows)
    f.to_csv(fp, index=False, encoding='utf-8-sig')
    return f


def supply_view():
    """휴일전날: 현행, 최종 안, 운행 늘린 안(jointgcc1_add*) × 수요(기준, 카드 2024-12 및 2025-12): sim_supply_* (공통 난수 짝)
    → <OPT2_LOGS>/card_load_v2_supply_he.csv 및 card_load_v2_supply_pick.csv, md 7절 줄 및 0절 한 줄"""
    nt = '휴일전날'
    K = {}
    for p_ in SUP_PLANS:
        for sfx, _ in SUP_DEM:
            fk = os.path.join(OUT, f'sim_supply_kpi_{plan_tag(p_)}{sfx}_{nt}.csv')
            if os.path.exists(fk):
                K[(p_, sfx)] = pd.read_csv(fk).sort_values('seed').reset_index(drop=True)
    if ('base', '') not in K:
        return None, None
    ref = K[('base', '')]
    seeds = ref['seed'].tolist()
    n = len(seeds)
    have = [p_ for p_ in SUP_PLANS if any((p_, s_) in K for s_, _ in SUP_DEM)]
    fl = supply_fleet([plan_name(p_, nt) for p_ in have], nt).set_index('scen')
    f0 = fl.loc['base']
    rows = []
    for p_ in have:
        nm = plan_name(p_, nt)
        fr = fl.loc[nm]
        for sfx, dn in SUP_DEM:
            if (p_, sfx) not in K:
                continue
            k_ = K[(p_, sfx)]
            assert k_['seed'].tolist() == seeds, (p_, sfx)              # 공통 난수 짝
            rec = {'안': p_, '시나리오': nm, '수요': dn, 'odsfx': sfx, '난수': len(k_), '운행 수': int(fr['runs']), '더한 운행': int(fr['runs'] - f0['runs']),
                   '차량 시간': float(fr['veh_h']), '더한 차량 시간': round(float(fr['veh_h'] - f0['veh_h']), 1),
                   '최소 차량(제 기점)': int(fr['own']), '더한 차량(제 기점)': int(fr['own'] - f0['own']),
                   '최소 차량(같은 곳 돌려씀)': int(fr['site']), '승객': k_['pax'].mean(), '평균 대기': k_['mean_wait'].mean()}
            for c_, lab in SUP_M:
                v = k_[c_].to_numpy(float)
                dl = v - ref[c_].to_numpy(float)
                rec[lab] = v.mean()
                rec[lab + ' se'] = v.std(ddof=1) / np.sqrt(n)
                rec[lab + ' − 평소'] = dl.mean()
                rec[lab + ' − 평소 se'] = dl.std(ddof=1) / np.sqrt(n)
            rows.append(rec)
    S = pd.DataFrame(rows)
    S.to_csv(os.path.join(L, 'card_load_v2_supply_he.csv'), index=False, encoding='utf-8-sig')
    R0 = {lab: float(ref[c_].mean()) for c_, lab in SUP_M}
    f100 = os.path.join(OUT, f'sim_load_kpi_base_{nt}.csv')
    R100 = None
    if os.path.exists(f100):
        k1 = pd.read_csv(f100)
        R100 = (len(k1), {lab: float(k1[c_].mean()) for c_, lab in SUP_M})
    fams = [(fam, [p_ for p_ in famp if p_ in have]) for fam, famp in SUP_FAM]
    fams = [(fam, c_) for fam, c_ in fams if c_]
    has_ye = any(p_.startswith('jointgye25_') for p_ in have)
    sets = [('50명 넘는 통과/밤', [SUP_M[0][1]]), ('꽉 차 지나침', [SUP_M[1][1]]), ('승차 실패', [SUP_M[2][1]]),
            ('셋 다(50명, 지나침, 승차 실패)', [x[1] for x in SUP_M[:3]]), ('넷 다(+ 붐빔 사람×시간)', [x[1] for x in SUP_M])]
    short = lambda p_: '최종 안(s16)' if p_ == 'final' else ('현행' if p_ == 'base' else
                                                          ('연말 ' + p_.replace('jointgye25_', '')) if p_.startswith('jointgye25_') else p_.replace('jointgcc1_', ''))
    pick = []
    for fam, cands in fams:
      for sfx, dn in SUP_DEM[1:]:
        for rule in ('점 추정', '점 추정(위 절 100벌 평소)', '95% 위쪽 끝'):
            if rule.endswith('100벌 평소)') and R100 is None:
                continue
            rec = {'묶음': fam, '수요': dn, '판정': rule}
            for sn, labs in sets:
                got = f'없음({short(cands[-1])}까지)'
                for p_ in cands:
                    x = S[(S['안'] == p_) & (S['odsfx'] == sfx)]
                    if not len(x):
                        continue
                    x = x.iloc[0]
                    if rule == '점 추정':
                        ok = all(x[l_] <= R0[l_] for l_ in labs)
                    elif rule.endswith('100벌 평소)'):
                        ok = all(x[l_] <= R100[1][l_] for l_ in labs)
                    else:
                        ok = all(x[l_ + ' − 평소'] + 1.96 * x[l_ + ' − 평소 se'] <= 0 for l_ in labs)
                    if ok:
                        got = p_
                        break
                rec[sn] = got
            pick.append(rec)
    P = pd.DataFrame(pick)
    P.to_csv(os.path.join(L, 'card_load_v2_supply_pick.csv'), index=False, encoding='utf-8-sig')
    pm = lambda v, e: f'{v:,.1f} ± {e:.1f}'
    md = ['## 7. 연말 휴일전날: 차를 몇 대 더 넣으면 붐빔이 평소 수준으로 내려가나(평가기)', '',
          f"- 안: 현행(scen_v6_base), 최종 안 {FINAL[nt]}, 운행 늘린 안 jointgcc1_add{', '.join(str(x) for x in SUP_ADDS)}"
          "(scen_grid_cc1_supply_he_cm202512.md의 pl_jointgcc1_add* = scen_v6_jointgcc1_add<N>_휴일전날.json, add N = 현행 차량 시간 + N시간 예산: v6_scen.py)"
          + (f", 연말 수요로 다시 짠 안 jointgye25_add{', '.join(str(x) for x in YE_ADDS)}(표에서 '연말 addN': cc1과 같은 vec_grad 설정에 "
             "2025-12 카드 수요 OPT2_ODSFX=_cm202512로 다시 짬)" if has_ye else '') + '. 모두 시간표만(거점 기다리기 없음).',
          f'- 수요: 기준(od_휴일전날), 카드 2024-12, 2025-12 달 수요(OPT2_ODSFX=_cm202412, _cm202512, card_month.py). 평가기 설정은 위 절과 같음(eval_v6, k 0.25). '
          f'난수 {seeds[0]}~{seeds[-1]}({n}벌): 모든 안과 수요가 같은 짝(sim_supply_*).',
          '- 평소 = 기준 수요, 현행(같은 ' + str(n) + '벌): ' + ', '.join(f'{l_} {R0[l_]:,.1f}' for l_ in R0)
          + ('' if R100 is None else f' (위 절의 {R100[0]}벌: ' + ', '.join(f'{R100[1][l_]:,.1f}' for l_ in R0) + ')') + '.',
          '- 차량: 운행 수, 차량 시간, 최소 필요 차량 수(바퀴 잇기, 규정 휴식, 제 노선 및 제 기점 = own / 같은 곳 공용 차고지 돌려씀 = site)는 '
          'block_min_fleet.py 함수를 불러 이 절에서 따로 계산(card_load_v2_supply_fleet.csv). 괄호 안 = 현행보다 더한 것.',
          f'- ± = 표준오차({n}벌). "평소 이하" 판정: 점 추정 = 평균 ≤ 평소, 95% 위쪽 끝 = 공통 난수 대응 차이((안, 그 수요) − (현행, 기준 수요)) + 1.96 se ≤ 0.', '',
          '| 수요 | 안 | 운행 수(+) | 차량 시간(+) | 최소 차량 own(+), site | 50명 넘는 통과/밤 | 꽉 차 지나침 | 승차 실패 | 붐빔 사람×시간 | 평균 대기(분) |',
          '|---|---|---|---|---|---|---|---|---|---|']
    for sfx, dn in SUP_DEM:
        for p_ in have:
            x = S[(S['안'] == p_) & (S['odsfx'] == sfx)]
            if not len(x):
                continue
            x = x.iloc[0]
            md.append(f"| {dn} | {short(p_)} | {x['운행 수']} ({int(x['더한 운행']):+d}) | {x['차량 시간']:.1f} ({x['더한 차량 시간']:+.1f}) | "
                      f"{x['최소 차량(제 기점)']} ({int(x['더한 차량(제 기점)']):+d}), {x['최소 차량(같은 곳 돌려씀)']} | "
                      + ' | '.join(('**' if (sfx and x[l_] <= R0[l_]) else '') + pm(x[l_], x[l_ + ' se']) + ('**' if (sfx and x[l_] <= R0[l_]) else '') for _, l_ in SUP_M)
                      + f" | {x['평균 대기']:.3f} |")
    md += ['', '- 굵은 글씨 = 그 수요에서 평소(기준 수요, 현행) 이하(점 추정).', '',
           '### 평소 수준 이하가 되는 가장 작은 안(묶음마다 작은 안부터 차례로 봄: 평소 수요로 짠 안 = 최종 안 → add20 → … → add160'
           + (', 연말 수요로 다시 짠 안 = 연말 add60 → … → 연말 add160' if has_ye else '') + ')', '',
           '| 묶음 | 수요 | 판정 | ' + ' | '.join(sn for sn, _ in sets) + ' |', '|---|---|---|' + '---|' * len(sets)]
    for _, r_ in P.iterrows():
        md.append(f"| {r_['묶음']} | {r_['수요']} | {r_['판정']} | " + ' | '.join(short(r_[sn]) if r_[sn] in SUP_PLANS else r_[sn] for sn, _ in sets) + ' |')
    md.append('')
    # 늘린 안끼리 거꾸로 간 곳(다음 안이 더 나쁨): 공통 난수 대응 차이, 묶음마다
    inv = []
    for fam, cands in fams:
        for sfx, dn in SUP_DEM:
            seq = [p_ for p_ in cands if (p_, sfx) in K]
            for a_, b_ in zip(seq, seq[1:]):
                for c_, lab in SUP_M:
                    d_ = K[(b_, sfx)][c_].to_numpy(float) - K[(a_, sfx)][c_].to_numpy(float)
                    if d_.mean() > 0:
                        inv.append(f"{dn} {lab} {short(a_)} → {short(b_)} {d_.mean():+.1f} ± {d_.std(ddof=1) / np.sqrt(n):.1f}")
    # 같은 예산에서 연말 안 − 평소 안(2025-12 수요, 공통 난수 대응 차이)
    vs = []
    if has_ye:
        for x_ in YE_ADDS:
            a_, b_ = f'jointgcc1_add{x_}', f'jointgye25_add{x_}'
            if (a_, '_cm202512') in K and (b_, '_cm202512') in K:
                vs.append(f'add{x_} ' + ', '.join(
                    f"{lab} {(K[(b_, '_cm202512')][c_].to_numpy(float) - K[(a_, '_cm202512')][c_].to_numpy(float)).mean():+.1f} ± "
                    f"{(K[(b_, '_cm202512')][c_].to_numpy(float) - K[(a_, '_cm202512')][c_].to_numpy(float)).std(ddof=1) / np.sqrt(n):.1f}"
                    for c_, lab in SUP_M[:3]))
    md += ['- 늘린 안끼리 거꾸로 간 곳(같은 묶음에서 다음 안이 더 큼, 공통 난수 대응 차이 ± se): ' + ('; '.join(inv) if inv else '없음') + '.']
    if vs:
        md += ['- 같은 예산에서 연말 안 − 평소 안(2025-12 카드 수요, 공통 난수 대응 차이 ± se, 음수 = 연말 안이 덜 붐빔): ' + '; '.join(vs) + '.']
    md += ['- 평소 수요로 짠 안(jointgcc1_add*)은 기준 수요로 만든 안(vec_grad 공동 탐색, OPT2_ODSFX 없음)'
           + ('이고, 연말 안(jointgye25_add*)은 같은 설정, 같은 예산에 2025-12 카드 수요로 다시 짠 안. ' if has_ye else '이고 연말 수요에 맞춰 다시 짠 안이 아님. ')
           + '차량 수는 늘린 운행에 필요한 최소 차량(규정 휴식, 제 기점)이며 예비차와 운수회사 배정은 넣지 않음.', '']
    # 0절 한 줄(2025-12, 셋 다 및 점 추정): 묶음마다
    parts = []
    for fam, cands in fams:
        q = P[(P['묶음'] == fam) & (P['수요'] == '2025-12 카드 수요') & (P['판정'] == '점 추정')]
        if not len(q):
            continue
        g3 = q.iloc[0]['셋 다(50명, 지나침, 승차 실패)']
        if g3 in SUP_PLANS:
            x = S[(S['안'] == g3) & (S['odsfx'] == '_cm202512')].iloc[0]
            parts.append(f"{fam} **{short(g3)}**(운행 +{x['더한 운행']}, 차량 시간 +{x['더한 차량 시간']:.1f}, 최소 차량 +{x['더한 차량(제 기점)']}대: "
                         + ', '.join(f"{l_} {x[l_]:,.1f}" for _, l_ in SUP_M[:3]) + ')')
        else:
            parts.append(f"{fam}은 가장 큰 {short(cands[-1])}로도 셋 다 아래로 내려가지 않음")
    one = None
    if parts:
        one = ('- 연말 휴일전날(2025-12 카드 수요)에 평소(기준 수요, 현행 기준 ' + ', '.join(f"{l_} {R0[l_]:,.1f}" for _, l_ in SUP_M[:3])
               + ') 수준 이하(50명 넘는 통과, 꽉 차 지나침, 승차 실패 셋 다)가 되는 가장 작은 안: ' + '; '.join(parts) + ' (7절).')
    return md, one


def write_md(R_o, R_r, R_h, R_p, CR, CRR, KP, MO, cap, nn, ns, smeta, nights, DEC=None, SUP=None):
    f2 = lambda v: '-' if pd.isna(v) else f'{v:.2f}'
    f3 = lambda v: '-' if pd.isna(v) else f'{v:.3f}'
    pc = lambda v: '-' if pd.isna(v) else f'{v:.2%}'
    meta = json.load(open(os.path.join(OUT, 'card_load_v2_meta.json'), encoding='utf-8'))
    md = [f'# 카드 재차 및 혼잡도와 정밀 평가기 차 안 인원 견주기 v2, 2년 달별 보기: {time.strftime("%Y-%m-%d %H:%M")}', '',
          '- 카드 = 국토부 재차인원(avg_scdtm_nope)과 혼잡도(cgst), 2024-11 ~ 2026-10 730일을 `card_check.py agg2`로 묶음(02_가공데이터/카드검증/card_load_v2_*). '
          '밤 규칙, 밤 유형, 뺀 밤, 달마다 정류소 맞추기는 card_month.py와 같음.',
          f"- 쓴 밤: 평일 {meta['nights_used'].get('평일')}, 휴일전날 {meta['nights_used'].get('휴일전날')}, 뺀 밤 {len(meta['nights_excluded'])}: "
          + '; '.join(f'{a}({b}) {c_}' for a, b, c_ in meta['nights_excluded']) + '.',
          f"- 평가기 = sim.simulate(고치지 않음: cap 자리에 기록기를 넣어 떠날 때 인원을 받음, cap=50과 같은 결과 확인), eval_v6 설정, k = {smeta['k']}, "
          f"기준 수요(od_<밤 유형>.npz), 난수 {smeta['seed0']}~{smeta['seed0'] + smeta['n'] - 1}({smeta['n']}벌). 현행 = scen_v6_base, "
          f"최종 안 = 평일 {FINAL['평일']}, 휴일전날 {FINAL['휴일전날']}(시간표만, 거점 기다리기 및 갈아타기 없음).",
          f"- 견준 카드 밤: 2026-08~10(수요를 맞춘 때) 평일 {nn.get('평일')}, 휴일전날 {nn.get('휴일전날')}밤. 칸 = 노선, 우리 순번, 밤 유형, 시(23~05).",
          '- r = 칸끼리 상관(카드 지난 횟수/밤 무게), 비 = Σ무게×카드 ÷ Σ무게×평가기(한 번 지날 때 평균 인원). 카드 인원 = 재차 × 그날 지난 횟수의 합 ÷ 지난 횟수(두 차고지 노선 ID를 지남 무게로 합침).']
    md += verify_lines() + ['']
    md += summary_lines(R_o, R_h, R_p, CR, KP, MO, DEC)
    if SUP is not None and SUP[1]:
        md.append(SUP[1])
    md += ['', '## 1. cgst(혼잡도)가 뜻하는 것: 자료에서', '']
    md += cgst_lines(cap)
    md += ['', '## 2. 평가기(현행 시간표) vs 카드: 2026-08~10 밤', '',
           '| 밤 유형 | 칸 | r(떠날 때) | 비(떠날 때) | r(닿을 때) | 비(닿을 때) | 카드 인원/통과 | 평가기 인원/통과 | 카드 통과/밤 | 평가기 통과/밤 | 인원×통과/밤 비 |', '|---|---|---|---|---|---|---|---|---|---|---|']
    for _, x in R_o.iterrows():
        md.append(f"| {x['밤 유형']} | {x['칸']:,} | {f3(x['r_떠날때'])} | {f3(x['비_떠날때'])} | {f3(x['r_닿을때'])} | {f3(x['비_닿을때'])} | {f2(x['카드_인원'])} | {f2(x['평가기_인원'])} | {x['카드_통과/밤']:,.0f} | {x['평가기_통과/밤']:,.0f} | {f3(x['인원×통과 비'])} |")
    md += ['', '정류소 모양(시를 합쳐 정류소마다 한 값): ' + ', '.join(f"{x['밤 유형']} r {f3(x['r'])}(정류소 {x['정류소']:,}, 노선마다 r 가운데 {f3(x['r_노선마다_가운데'])})" for _, x in R_p.iterrows()), '',
           '### 노선마다', '', '| 밤 유형 | 노선 | 칸 | r | 비 | 카드 인원 | 평가기 인원 | 카드 통과/밤 | 평가기 통과/밤 |', '|---|---|---|---|---|---|---|---|---|']
    for _, x in R_r.iterrows():
        md.append(f"| {x['밤 유형']} | {x['노선']} | {x['칸']:,} | {f3(x['r_떠날때'])} | {f3(x['비_떠날때'])} | {f2(x['카드_인원'])} | {f2(x['평가기_인원'])} | {x['카드_통과/밤']:,.0f} | {x['평가기_통과/밤']:,.0f} |")
    md += ['', '### 시마다', '', '| 밤 유형 | 시 | 칸 | r | 비 | 카드 인원 | 평가기 인원 | 카드 통과/밤 | 평가기 통과/밤 |', '|---|---|---|---|---|---|---|---|---|']
    for _, x in R_h.iterrows():
        md.append(f"| {x['밤 유형']} | {int(x['시']):02d} | {x['칸']:,} | {f3(x['r_떠날때'])} | {f3(x['비_떠날때'])} | {f2(x['카드_인원'])} | {f2(x['평가기_인원'])} | {x['카드_통과/밤']:,.0f} | {x['평가기_통과/밤']:,.0f} |")
    md += ['', '## 3. 붐빔: 50명, 70명 넘는 통과의 비율(23~05시 통과)', '',
           '- 카드 사람 수 = cgst × C(노선) ÷ 100(1절). 평가기는 떠날 때 인원, 꽉 찬 정원 70명이라 70명을 넘을 수 없어 "70명(꽉 참)" = 70명인 통과.', '',
           '| 밤 유형 | 카드 >50명 | 카드 >70명 | 카드 cgst>100 | 카드 최대 cgst | 평가기 현행 >50명 | 현행 70명 | 최종 안 >50명 | 최종 안 70명 | 현행 평균 인원 | 최종 안 평균 인원 |', '|---|---|---|---|---|---|---|---|---|---|---|']
    for _, x in CR.iterrows():
        md.append(f"| {x['밤 유형']} | {pc(x['카드 >50명'])} | {pc(x['카드 >70명'])} | {pc(x['카드 cgst>100'])} | {x['카드 최대 cgst']} | {pc(x.get('base >50명'))} | {pc(x.get('base 70명(꽉 참)'))} | "
                  f"{pc(x.get('final >50명'))} | {pc(x.get('final 70명(꽉 참)'))} | {f2(x.get('base 평균 인원'))} | {f2(x.get('final 평균 인원'))} |")
    md += ['', '노선마다(>50명 비율): 표 card_load_v2_crowd_routes.csv', '', '| 밤 유형 | 노선 | C | 카드 >50명 | 현행 >50명 | 최종 안 >50명 | 현행 70명 | 최종 안 70명 |', '|---|---|---|---|---|---|---|---|']
    for _, x in CRR.iterrows():
        md.append(f"| {x['밤 유형']} | {x['노선']} | {x['C(cgst 100 = 사람)']:.1f} | {pc(x['카드 >50명'])} | {pc(x.get('base >50명'))} | {pc(x.get('final >50명'))} | {pc(x.get('base 70명'))} | {pc(x.get('final 70명'))} |")
    md += ['', '## 4. 최종 안 vs 현행: 평가기 지표(공통 난수, 시간표만)', '',
           '| 밤 유형 | 안 | 평균 대기(분) | 20분 넘김 | 승차 실패 | 꽉 차 지나침 | 편한 정원 넘은 차 | 붐빔 사람×시간 | >50명 통과 | 70명 통과 | 최대 인원 | 운행 | 차량 시간 |', '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for _, x in KP.iterrows():
        md.append(f"| {x['밤 유형']} | {x['안']}({x['이름']}) | {x['mean_wait']:.3f} | {x['p_wait_gt20']:.4f} | {x['stranded']:.1f} | {x['passed_by_full']:.1f} | {x['buses_over_cap']:.1f} | "
                  f"{x['crowd_pax_hours']:.1f} | {x['pass_gt50']:.1f} | {x['pass_ge70']:.1f} | {x['max_load']:.1f} | {x['runs']:.0f} | {x['bus_hours']:.1f} |")
    g, top = MO
    md += ['', '## 5. 2년 달별: 2026-08~10 대비(카드)', '',
           '- 승차/밤 = 맞은 정류소 23~05시 승차(card_month의 밤 승차와 같은 규칙, 오른쪽 끝 열이 card_month 값). 인원/통과 = 재차 지남 무게 평균. >50명 = 혼잡도로 낸 사람 수 50명 넘는 통과 비율.', '']
    for nt in NT:
        x = g[g['ntype'] == nt]
        md += [f'### {nt}', '', '| 달 | 밤 | 승차/밤 | 비 | 인원/통과 | 비 | 인원×통과/밤 | 비 | 통과/밤 | >50명 | 비 | 맞은 승차 비율 | card_month 승차/밤 |', '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
        for _, y in x.iterrows():
            flag = ' **12월**' if y['ym'].endswith('12') else ''
            md.append(f"| {y['ym']}{flag} | {y['nights']:.0f} | {y['승차/밤']:,.0f} | {y['승차/밤 비']:.3f} | {y['인원/통과']:.2f} | {y['인원/통과 비']:.3f} | {y['인원×통과/밤']:,.0f} | {y['인원×통과/밤 비']:.3f} | "
                      f"{y['통과/밤']:,.0f} | {pc(y['p50'])} | {y['p50 비']:.2f} | {y['맞은 승차 비율']:.1%} | {y.get('card_month 승차/밤', float('nan')):,.0f} |")
        md.append('')
    if top is not None:
        md += ['### 12월 붐비는 밤(밤마다, 승차 위 5밤) vs 2026-08~10 같은 유형', '', '| 밤 | 유형 | 승차 | 인원/통과 | >50명 비율 |', '|---|---|---|---|---|']
        for ym in ('202412', '202512'):
            x = top[top['ym'] == ym].sort_values('ride', ascending=False).head(5)
            for _, y in x.iterrows():
                md.append(f"| {y['night']} | {y['ntype']} | {y['ride']:,.0f} | {y['인원/통과']:.2f} | {pc(y['p50'])} |")
        for nt in NT:
            r_ = top[(top['ym'].isin(REF)) & (top['ntype'] == nt)]
            md.append(f"| 2026-08~10 {nt} 가운데, 90%, 최대 | | {r_['ride'].median():,.0f}, {r_['ride'].quantile(0.9):,.0f}, {r_['ride'].max():,.0f} | "
                      f"{r_['인원/통과'].median():.2f}, {r_['인원/통과'].quantile(0.9):.2f}, {r_['인원/통과'].max():.2f} | {pc(r_['p50'].median())}, {pc(r_['p50'].quantile(0.9))}, {pc(r_['p50'].max())} |")
        md.append('')
    if DEC is not None and len(DEC):
        md += ['## 6. 12월 수요로 돌린 평가기(card_month 달 수요 od_cm<YYYYMM>, 같은 시간표, 공통 난수)', '',
               '- 수요만 그 달 카드 수요로 바꿈(OPT2_ODSFX=_cm<YYYYMM>). 8~10월 줄은 같은 방법으로 만든 카드 달 수요(기준 수요 od_<밤 유형>과 다름).', '',
               '| 수요 | 밤 유형 | 안 | 승객/밤 | 평균 대기 | 승차 실패 | 꽉 차 지나침 | 붐빔 사람×시간 | >50명 통과/밤 | 평가기 >50명 비율 | 70명 몫 | 평균 인원 | 카드 >50명 비율(그 달) | 카드 승차/밤 |',
               '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
        for _, x in DEC.sort_values(['밤 유형', '안', '수요']).iterrows():
            md.append(f"| {x['수요']} | {x['밤 유형']} | {x['안']} | {x['승객']:,.0f} | {x['평균 대기']:.3f} | {x['승차 실패']:.1f} | {x['꽉 차 지나침']:.1f} | {x['붐빔 사람×시간']:.1f} | "
                      f"{x['>50명 통과/밤']:.1f} | {pc(x['평가기 >50명 비율'])} | {pc(x['평가기 70명 비율'])} | {x['평가기 평균 인원']:.2f} | {pc(x['카드 >50명 비율'])} | {x['카드 승차/밤']:,.0f} |")
        md.append('')
    if SUP is not None and SUP[0]:
        md += SUP[0]
    open(os.path.join(L, 'card_load_v2.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))


def cgst_study():
    """(원자료가 있어야 함) cgst의 뜻을 자료로 봄(매달 1일과 15일 파일, 48일):
    1) 재차는 정수인가 2) 한 번만 지난 칸(혼잡도 1줄)에서 C = 100 × 재차 ÷ cgst(그 통과의 사람 수 그대로)의 분포 및 47과 맞는 비율(반올림 폭 안)
    3) 달마다 100 × Σ재차×통과 ÷ Σcgst 4) 자체 점검: Σ재차×통과 ÷ Σ(승차 - 하차 누적)(노선 ID 및 날마다, 순번 1에서 빈 차)"""
    import datetime as dt
    D_CARD = os.path.join(ROOT, '01_원천데이터', '국토부_교통카드')
    T = {'tzon': str, 'sttn_id': str, 'rte_id': str}
    days, d = [], dt.date(2024, 11, 1)
    while d <= dt.date(2026, 10, 31):
        if d.day in (1, 15):
            days.append(d.strftime('%Y%m%d'))
        d += dt.timedelta(days=1)
    rows, chk = [], []
    for d8 in days:
        c = pd.read_csv(os.path.join(D_CARD, f'국토부_혼잡도_N노선_{d8}.csv'), dtype=T, usecols=['rte_id', 'sttn_seq', 'tzon', 'cgst'])
        z = pd.read_csv(os.path.join(D_CARD, f'국토부_재차인원_N노선_{d8}.csv'), dtype=T, usecols=['rte_id', 'rte_nm', 'sttn_seq', 'tzon', 'avg_scdtm_nope'])
        u = pd.read_csv(os.path.join(D_CARD, f'국토부_경유정류장이용량_N노선_{d8}.csv'), dtype=T, usecols=['rte_id', 'sttn_seq', 'ride_nope', 'goff_nope'])
        g = c.groupby(['rte_id', 'sttn_seq', 'tzon']).agg(n=('cgst', 'size'), cg1=('cgst', 'first'), cgs=('cgst', 'sum')).reset_index()
        m = g.merge(z, on=['rte_id', 'sttn_seq', 'tzon'])
        m['d8'] = d8
        rows.append(m)
        j = z.merge(g, on=['rte_id', 'sttn_seq', 'tzon'], how='left').fillna({'n': 0})
        j['pp'] = j['avg_scdtm_nope'] * j['n']
        a = j.groupby(['rte_id', 'sttn_seq'])['pp'].sum().reset_index()
        uu = u.groupby(['rte_id', 'sttn_seq'])[['ride_nope', 'goff_nope']].sum().reset_index()
        q = uu.merge(a, on=['rte_id', 'sttn_seq'], how='outer').fillna(0).sort_values(['rte_id', 'sttn_seq'])
        q['cum'] = (q['ride_nope'] - q['goff_nope']).groupby(q['rte_id']).cumsum()
        chk.append(q.groupby('rte_id')[['pp', 'cum']].sum().assign(d8=d8).reset_index())
    m = pd.concat(rows, ignore_index=True)
    m['route'] = m['rte_nm'].str.extract(r'^(N\d+)')[0]
    integer = float((m['avg_scdtm_nope'] == m['avg_scdtm_nope'].round()).mean())
    one = m[(m['n'] == 1) & (m['cg1'] > 0) & (m['avg_scdtm_nope'] >= 5)].copy()
    one['C'] = 100 * one['avg_scdtm_nope'] / one['cg1']
    lo, hi = 100 * one['avg_scdtm_nope'] / (one['cg1'] + 0.5), 100 * one['avg_scdtm_nope'] / (one['cg1'] - 0.5)
    fit = {C: float(((lo <= C) & (C <= hi)).mean()) for C in range(42, 61)}
    q = one['C'].quantile([0.05, 0.25, 0.5, 0.75, 0.95]).round(1).to_dict()
    byr = one.groupby('route')['C'].median().round(1).to_dict()
    mm = m[m['avg_scdtm_nope'] > 0]
    bym = mm.assign(ym=mm['d8'].str[:6]).groupby('ym').apply(lambda x: 100 * (x['avg_scdtm_nope'] * x['n']).sum() / x['cgs'].sum())
    ck = pd.concat(chk, ignore_index=True)
    ratio = ck['pp'].sum() / ck['cum'].sum()
    rid = (ck['pp'] / ck['cum'].where(ck['cum'] > 0)).describe()
    h = pd.read_parquet(os.path.join(OUT, 'card_load_v2_cgst_hist.parquet'))
    v = h.groupby('cgst')['n'].sum()
    lines = [f'- 자료: 매달 1, 15일 파일 {len(days)}일(원자료) + 2년 혼잡도 막대(card_load_v2_cgst_hist, 통과 {int(v.sum()):,}).',
             f'- 혼잡도 한 줄 = 한 차가 그 정류소를 한 번 지남(같은 날, 노선 ID, 순번, 시의 줄 수 = 지난 횟수, opr_trntm은 0~2로 운행 번호가 아님). '
             f'재차(avg_scdtm_nope)는 같은 칸 통과들의 평균 인원이고 늘 정수({integer:.1%}).',
             f'- 한 번만 지난 칸(줄 1개, 재차 5명 이상, cgst > 0, {len(one):,}칸)에서 C = 100 × 재차 ÷ cgst: 5, 25, 50, 75, 95% = '
             + ', '.join(f'{v_:.1f}' for v_ in q.values()) + '. 반올림 폭 안에 47이 드는 비율 ' + f"{fit[47]:.1%}" + '(46 ' + f"{fit[46]:.1%}" + ', 48 ' + f"{fit[48]:.1%}"
             + ', 55 ' + f"{fit[55]:.1%}" + '). 노선마다 가운데 값: ' + ', '.join(f'{k} {v_}' for k, v_ in byr.items()) + '.',
             f'- 달마다 100 × Σ재차×통과 ÷ Σcgst = {bym.min():.1f}~{bym.max():.1f}(달 {len(bym)}개): 2년 내내 같은 잣대.',
             f'- **뜻: cgst = 그 통과의 차 안 인원 ÷ 차 기준 인원 × 100(%), 기준 인원은 거의 47명(차마다 44~48명, N30은 약 55명)**. '
             f'cgst 100 = 기준 인원만큼, 2년 최대 cgst {int(v.index.max())}(≈ {v.index.max() * 0.47:.0f}명, C 47로). '
             '평가기의 편한 정원 50명은 cgst 약 106, 꽉 찬 정원 70명은 cgst 약 149에 해당.',
             f'- **자체 점검(주의)**: 같은 날, 같은 노선 ID에서 Σ(재차 × 지난 횟수) ÷ Σ(승차 − 하차를 순번대로 누적한 값) = {ratio:.3f} '
             f'(노선 ID-날 가운데 {rid["50%"]:.3f}, 사분위 {rid["25%"]:.3f}~{rid["75%"]:.3f}). 카드 승하차로 낸 사람×정류소의 약 3분의 1만 재차 × 지난 횟수에 잡힘: '
             '지나간 통과 일부만 혼잡도 줄로 남거나(카드 통과/밤이 평가기 통과/밤보다 적음, 2절) 재차가 낮게 잡힘. 그래서 카드 재차의 크기(비)는 참고로만, 모양(r)과 달별 변화(비)를 씀.']
    json.dump({'made': time.strftime('%Y-%m-%d %H:%M'), 'days': days, 'integer_share': integer, 'single_pass_cells': int(len(one)), 'C_quantiles': q,
               'fit_share_by_C': fit, 'C_median_by_route': byr, 'C_by_month': bym.round(2).to_dict(), 'selfcheck_ratio': ratio,
               'selfcheck_rteid_day': rid.round(4).to_dict(), 'max_cgst': int(v.index.max()), 'lines': lines},
              open(os.path.join(L, 'card_load_v2_cgst.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ck.to_csv(os.path.join(L, 'card_load_v2_selfcheck.csv'), index=False, encoding='utf-8-sig')
    print('\n'.join(lines))


def summary_lines(R_o, R_h, R_p, CR, KP, MO, DEC):
    """요약 줄(아래 표 값에서 만듦)"""
    j = json.load(open(os.path.join(L, 'card_load_v2_cgst.json'), encoding='utf-8'))
    o = R_o.set_index('밤 유형')
    p = R_p.set_index('밤 유형')
    h = R_h.set_index(['밤 유형', '시'])
    cr = CR.set_index('밤 유형')
    kp = KP.set_index(['밤 유형', '안'])
    g, top = MO
    gi = g.set_index(['ym', 'ntype'])
    L_ = ['## 0. 요약', '',
          f"- cgst = 그 통과의 차 안 인원 ÷ 차 기준 인원 × 100(%): 기준 인원은 거의 47명(한 번만 지난 칸 가운데 값 {j['C_quantiles'].get('0.5', float('nan')):.1f}명, N30은 약 55명). 1절.",
          f"- 카드 재차 × 지난 횟수는 같은 카드의 승하차 누적(사람×정류소)의 {j['selfcheck_ratio']:.2f}배뿐(48일 자체 점검) → 카드 재차의 크기는 낮게 잡힌 값이라 모양과 달별 변화로만 씀.",
          f"- 평가기(현행, 기준 수요 k 0.25) vs 카드(2026-08~10): 칸 r 평일 {o.loc['평일', 'r_떠날때']:.3f}, 휴일전날 {o.loc['휴일전날', 'r_떠날때']:.3f}, "
          f"정류소 모양 r {p.loc['평일', 'r']:.3f}, {p.loc['휴일전날', 'r']:.3f}(노선마다 가운데 {p.loc['평일', 'r_노선마다_가운데']:.3f}, {p.loc['휴일전날', 'r_노선마다_가운데']:.3f}). "
          f"한 번 지날 때 인원 비(카드 ÷ 평가기) {o.loc['평일', '비_떠날때']:.3f}, {o.loc['휴일전날', '비_떠날때']:.3f}, 통과/밤 비 "
          f"{o.loc['평일', '카드_통과/밤'] / o.loc['평일', '평가기_통과/밤']:.3f}, {o.loc['휴일전날', '카드_통과/밤'] / o.loc['휴일전날', '평가기_통과/밤']:.3f}, "
          f"인원×통과/밤 비 {o.loc['평일', '인원×통과 비']:.3f}, {o.loc['휴일전날', '인원×통과 비']:.3f}: 자체 점검 {j['selfcheck_ratio']:.2f}와 비슷해 평가기 크기는 카드 승하차와 맞고 카드 재차가 낮은 쪽.",
          f"- 시마다 비: 23시 {h.loc[('평일', 23), '비_떠날때']:.2f}, {h.loc[('휴일전날', 23), '비_떠날때']:.2f} → 03시 {h.loc[('평일', 3), '비_떠날때']:.2f}, {h.loc[('휴일전날', 3), '비_떠날때']:.2f}, "
          f"04시 {h.loc[('평일', 4), '비_떠날때']:.2f}, {h.loc[('휴일전날', 4), '비_떠날때']:.2f}: 평가기는 03~04시 차 안 인원을 카드보다 상대적으로 많이 둠.",
          f"- 50명 넘는 통과 비율: 카드 {cr.loc['평일', '카드 >50명']:.2%}, {cr.loc['휴일전날', '카드 >50명']:.2%} vs 평가기 현행 {cr.loc['평일', 'base >50명']:.2%}, {cr.loc['휴일전날', 'base >50명']:.2%} → "
          f"최종 안 {cr.loc['평일', 'final >50명']:.2%}, {cr.loc['휴일전날', 'final >50명']:.2%}. 70명 넘음: 카드 {cr.loc['평일', '카드 >70명']:.2%}, {cr.loc['휴일전날', '카드 >70명']:.2%}, "
          f"평가기 70명(꽉 참) 현행 {cr.loc['평일', 'base 70명(꽉 참)']:.2%}, {cr.loc['휴일전날', 'base 70명(꽉 참)']:.2%} → 최종 안 {cr.loc['평일', 'final 70명(꽉 참)']:.2%}, {cr.loc['휴일전날', 'final 70명(꽉 참)']:.2%}.",
          f"- 최종 안 vs 현행(기준 수요, 공통 난수): 50명 넘는 통과/밤 평일 {kp.loc[('평일', 'base'), 'pass_gt50']:.1f} → {kp.loc[('평일', 'final'), 'pass_gt50']:.1f}, "
          f"휴일전날 {kp.loc[('휴일전날', 'base'), 'pass_gt50']:.1f} → {kp.loc[('휴일전날', 'final'), 'pass_gt50']:.1f}; 꽉 차 지나침 {kp.loc[('평일', 'base'), 'passed_by_full']:.1f} → {kp.loc[('평일', 'final'), 'passed_by_full']:.1f}, "
          f"{kp.loc[('휴일전날', 'base'), 'passed_by_full']:.1f} → {kp.loc[('휴일전날', 'final'), 'passed_by_full']:.1f}; 붐빔 사람×시간 {kp.loc[('평일', 'base'), 'crowd_pax_hours']:.1f} → {kp.loc[('평일', 'final'), 'crowd_pax_hours']:.1f}, "
          f"{kp.loc[('휴일전날', 'base'), 'crowd_pax_hours']:.1f} → {kp.loc[('휴일전날', 'final'), 'crowd_pax_hours']:.1f}.",
          f"- 12월 밤 승차(2026-08~10 대비): 2024-12 평일 {gi.loc[('202412', '평일'), '승차/밤 비']:.3f}, 휴일전날 {gi.loc[('202412', '휴일전날'), '승차/밤 비']:.3f}, "
          f"2025-12 평일 {gi.loc[('202512', '평일'), '승차/밤 비']:.3f}, 휴일전날 {gi.loc[('202512', '휴일전날'), '승차/밤 비']:.3f}. 한 번 지날 때 카드 인원 비는 "
          f"{gi.loc[('202412', '휴일전날'), '인원/통과 비']:.3f}, {gi.loc[('202512', '휴일전날'), '인원/통과 비']:.3f}(휴일전날)."]
    if top is not None:
        d = top[top['ym'].isin(['202412', '202512'])].sort_values('ride', ascending=False).iloc[0]
        r_ = top[top['ym'].isin(REF) & (top['ntype'] == '휴일전날')]['ride']
        L_.append(f"- 가장 붐빈 12월 밤: {d['night']}({d['ntype']}) 승차 {d['ride']:,.0f}: 2026-08~10 휴일전날 가장 많은 밤 {r_.max():,.0f}, 가운데 {r_.median():,.0f}.")
    if DEC is not None and len(DEC):
        x = DEC.set_index(['수요', '밤 유형', '안'])
        a = DEC[(DEC['밤 유형'] == '휴일전날') & (DEC['안'] == 'base') & DEC['수요'].isin(REF)]
        k0 = kp.loc[('휴일전날', 'base')]
        L_.append(f"- **12월 수요로 돌린 평가기(6절)**: 휴일전날 현행 50명 넘는 통과/밤 2024-12 {x.loc[('202412', '휴일전날', 'base'), '>50명 통과/밤']:.1f}, "
                  f"2025-12 {x.loc[('202512', '휴일전날', 'base'), '>50명 통과/밤']:.1f}(8~10월 카드 수요 {a['>50명 통과/밤'].min():.1f}~{a['>50명 통과/밤'].max():.1f}, 기준 수요 {k0['pass_gt50']:.1f}), "
                  f"꽉 차 지나침 {x.loc[('202412', '휴일전날', 'base'), '꽉 차 지나침']:.1f}, {x.loc[('202512', '휴일전날', 'base'), '꽉 차 지나침']:.1f}"
                  f"({a['꽉 차 지나침'].min():.1f}~{a['꽉 차 지나침'].max():.1f}, 기준 {k0['passed_by_full']:.1f}), 승차 실패 {x.loc[('202412', '휴일전날', 'base'), '승차 실패']:.1f}, "
                  f"{x.loc[('202512', '휴일전날', 'base'), '승차 실패']:.1f}({a['승차 실패'].min():.1f}~{a['승차 실패'].max():.1f}, 기준 {k0['stranded']:.1f}). "
                  f"최종 안은 2025-12에서 {x.loc[('202512', '휴일전날', 'final'), '>50명 통과/밤']:.1f}, {x.loc[('202512', '휴일전날', 'final'), '꽉 차 지나침']:.1f}, "
                  f"{x.loc[('202512', '휴일전날', 'final'), '승차 실패']:.1f}.")
        for nt in NT:
            b = DEC[(DEC['밤 유형'] == nt) & (DEC['안'] == 'base')]
            dm, am = b[b['수요'].isin(['202412', '202512'])]['>50명 통과/밤'].max(), b[b['수요'].isin(REF)]['>50명 통과/밤'].max()
            kb = kp.loc[(nt, 'base'), 'pass_gt50']
            L_.append(f"  - {nt}: 12월 수요 현행 50명 넘는 통과/밤 최대 {dm:.1f} vs 8~10월 카드 수요 최대 {am:.1f}, 기준 수요 {kb:.1f} → "
                      + ('**연말이 평가기가 본 것보다 붐빔**' if dm > max(am, kb) else '연말도 8~10월 범위 안'))
    return L_


def cgst_lines(cap):
    f = os.path.join(L, 'card_load_v2_cgst.json')
    if not os.path.exists(f):
        return ['- (card_load_v2_cgst.json 없음)']
    j = json.load(open(f, encoding='utf-8'))
    return j['lines'] + ['', '- 노선마다 C(2년, 100 × Σ재차×통과 ÷ Σcgst×통과): ' + ', '.join(f'{r} {v:.1f}' for r, v in sorted(cap.items()))]


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('step', choices=['sim', 'cmp', 'check', 'cgst', 'verify'])
    ap.add_argument('--n', type=int, default=40)
    ap.add_argument('--seed0', type=int, default=1000)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--plans', default='base,final')
    ap.add_argument('--odsfx', default='', help="수요 꼬리표 목록(예 _cm202412,_cm202512): 기본 수요는 빈 값 또는 base")
    ap.add_argument('--nt', default='', help='밤 유형만(예 휴일전날): 기본은 둘 다')
    ap.add_argument('--prefix', default='sim_load', help='출력 이름 앞(공급 안 비교는 sim_supply: 기존 sim_load 파일을 덮지 않게)')
    a = ap.parse_args()
    if a.step == 'check':
        rec_check()
    if a.step == 'sim':
        run_sim(a)
    if a.step == 'cgst':
        cgst_study()
    if a.step == 'verify':
        verify()
    if a.step == 'cmp':
        cmp_all()
