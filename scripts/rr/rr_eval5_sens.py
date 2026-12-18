"""R2 새 노선: 보정 및 첫 평가 뒤의 고르기와 확인 계산을 여러 CPU로 한 번에

작업마다 결과 파일을 남기고, 다시 돌리면 이미 있는 결과는 건너뜀(규칙이 바뀌면 run_rule.txt가 달라 멈춤).
  celf     : 예산(+0/+10/+20/+40) × 기준(편익, 편익÷차량) 고르기(rr_eval5.celf_core) → celf_par.csv
  비교(base): 같은 차량을 '현행 노선에만' 쓰는 계획. rebal0(+0 옮기기), boost B(더하기 + 옮기기), planrebal B(고른 계획 + 옮기기)
  mix B    : 새 노선과 현행 +1대를 한 대당 편익으로 섞어 고르기(비교용)
  sens     : 미리 정한 민감도 8가지와 결정 규칙. 마지막 후보 묶음만 설정마다 보정 → 첫 평가 → 고르기
  cross    : 설정마다 모든 계획을 다시 평가(후회 표). 그 설정의 차량 모형에서 새 노선 배차가 40분을 넘는 계획은 '못 씀'으로 표시
  decide   : 예산마다 최종 계획 하나(기본 계획의 노선이 모두 2/3 이상 설정에서 남으면 기본 계획, 아니면 모든 설정에서 쓸 수 있는 계획 중 최대 후회가 가장 작은 것)
  alt      : 가정을 바꾸면 '새 노선 대 같은 차를 현행에만'이 어떻게 되는지. 가정마다 후보 전체 첫 평가 → 고르기(+10/+20/+40)
              와 현행만 더하기를 그 가정에서 다시 함. 가정: 걷기 대안, 상한 90분, 시간표형 기다림, 걷기 대안 + 시간표형
  metrics  : 계획마다(최종, 기본, 현행만, 가정별 다시 고른 것) 가정 7가지에서 한 주 편익, 하룻밤 새로 N버스로 연결되는 통행 수, 이미 타던 통행의
              시간 단축, 거리대별 편익 비율 → metrics.csv
사용: python rr_eval5_sens.py all [--workers 14]   (작업자에게 넘길 값은 환경변수로: RR_MAXR, RR_PAX, RR_BUDGETS, RR_EVAL_TAG …)
"""
import os, sys, json, time, math, heapq, traceback, contextlib, hashlib
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
STAGE = sys.argv[1] if len(sys.argv) > 1 else 'all'
ARGS = sys.argv[2:]
sys.argv = [sys.argv[0], 'sens']                      # rr_eval5가 자기 인자로 읽지 않게(작업자는 이 값을 물려받으므로 옵션은 환경변수로)
import rr_eval5 as ev
import rr_net as rn

ORIG_EVAL = rn.evaluate
NIGHTS = ev.NIGHTS
BUDGETS = [float(x) for x in os.environ.get('RR_BUDGETS', '0,10,20,40').split(',')]   # 민감도 폴더에서 예산 일부만(예: RR_BUDGETS=0)
CRITS = ('gain', 'gain_per_veh')


def opt(name, default):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else default


MAXR = ev.MAXR
D = {k: os.path.join(ev.OUT, k) for k in ('celf_par', 'base', 'mix', 'sens', 'alt', 'metrics', 'tasklog')}
for v in D.values():
    os.makedirs(v, exist_ok=True)

SETTINGS = {                                      # 미리 정한 민감도 설정(결정 규칙은 이것만 씀)
    'base':       ('기본(본 계산과 같음)', {}),
    'cap90':      ('갈 수 없는 OD 상한 90분', {'cap': 90.0}),
    'cap180':     ('갈 수 없는 OD 상한 180분', {'cap': 180.0}),
    'alpha0':     ('대중교통 수요만(α 0)', {'alpha': 0.0}),
    'alpha03':    ('택시, 차 수요 더 넣음(α 0.3)', {'alpha': 0.3}),
    'wait_tt':    ('시간표형 기다림 min(간격/2, 5 + 간격/10)', {'wait_tt': True}),
    'walk600':    ('걷기 600m까지만(기본 800m)', {'walk': 600.0}),
    'unif':       ('동 안 고르게 뿌린 점', {'pts': 'unif'}),
    'rest_legal': ('새 노선 회차 대기 = 법정 휴게시간(순환 시간 2시간 미만 10분, 2~4시간 15분, 4시간 이상 30분)', {'legal': True}),
}
ADDED = {                                         # 추가 가정(결정 규칙에는 안 씀, 비교 및 범위에만)
    'walkalt':    ('걷기 대안: 못 가면 min(상한, 걸어서만 가기)', {'walkalt': True}),
    'walkalt_tt': ('걷기 대안 + 시간표형 기다림', {'walkalt': True, 'wait_tt': True}),
    'cap60':      ('갈 수 없는 OD 상한 60분', {'cap': 60.0}),
}
ALL_SET = {**SETTINGS, **ADDED}
ALT_SET = ['walkalt', 'cap90', 'wait_tt', 'walkalt_tt']                      # 가정별로 후보 전체에서 다시 고르는 것
METRIC_SET = ['base', 'cap60', 'cap90', 'cap180', 'wait_tt', 'walkalt', 'walkalt_tt']
ALT_SHARDS = 4

SMALL = bool(os.environ.get('RR_SENS_SMALL'))                  # 코드 시험용(작게): 예산 하나, 설정 셋 및 옮기기 2번
if SMALL:
    BUDGETS = [10.0]
    SETTINGS = {k: SETTINGS[k] for k in ('base', 'cap90', 'wait_tt')}
    ALT_SET = ['walkalt']
    METRIC_SET = ['base', 'walkalt']
    ALT_SHARDS = 2


def _eval_tt(net, headways, detail=False):
    """시간표형 기다림: 기다림 = min(간격/2, 5 + 간격/10)분 → '실효 간격' min(h, 10 + h/5)로 evaluate(J에는 차량 수를 안 씀)"""
    h = np.asarray(headways, np.float64)
    return ORIG_EVAL(net, np.minimum(h, 10.0 + h / 5.0), detail)


def _legal(cyc):
    return 10.0 if cyc < 120.0 else (15.0 if cyc < 240.0 else 30.0)


def calib_path(name):
    return os.path.join(D['sens'] if name in SETTINGS else D['alt'], f'{name}_calib.json')


def setup(name, calib_file=None):
    """이 프로세스의 평가기를 설정에 맞추고 밤 묶음(NS)을 만듦. calib_file이 있으면 그 배율을 씀, 없으면 보정함"""
    ch = ALL_SET[name][1]
    rn.CAP = ch.get('cap', 120.0)
    rn.WALK_ALT = bool(ch.get('walkalt', False))
    rn.evaluate = _eval_tt if ch.get('wait_tt') else ORIG_EVAL
    if name == 'base' and calib_file is None:
        return ev.nights_scaled(), json.load(open(os.path.join(ev.OUT, 'calib.json'), encoding='utf-8'))
    pts = ch.get('pts', 'pop'); walk = ch.get('walk')
    alpha = ch.get('alpha', ev.ALPHA)
    lfn = _legal if ch.get('legal') else None
    mk = lambda nt: ev.Night(nt, alpha=alpha, pts=pts, walk_max=walk, lnew_fn=lfn)
    if calib_file and os.path.exists(calib_file):
        info = json.load(open(calib_file, encoding='utf-8'))
    else:
        info = ev.calib_core(mk, pts=pts, walk_max=walk)[1]
    NS = {}
    for nt in NIGHTS:
        N = mk(nt); N.s = info[nt]['scale_s']; NS[nt] = N
    return NS, info


_CACHE = {}


def main_inputs():
    if 'main' not in _CACHE:
        pool = ev.load_pool(); byc = {r['cid']: r for r in pool}
        F = pd.concat([pd.read_csv(os.path.join(ev.OUT, f)) for f in sorted(os.listdir(ev.OUT)) if f.startswith('first_')], ignore_index=True)
        bad = [(c, i) for c, i in zip(F.cid, F.id) if c not in byc or byc[c]['id'] != i]
        if bad:                                                 # 후보 번호(cid)가 첫 평가 때와 같은 노선을 가리키는지
            raise RuntimeError(f'첫 평가의 후보 번호가 지금 풀과 다름: {bad[:3]}')
        _CACHE['main'] = (pool, byc, F)
    return _CACHE['main']


def best_plans(C):
    """예산마다 총 편익이 큰 기준의 계획 → {B: {'crit', 'gain', 'add': [(cid, n)], 'n_cur': {노선: n}}}"""
    out = {}
    if C is None or not len(C):
        return out
    for (B, crit), g in C.groupby(['budget', 'crit']):
        g = g.sort_values('step'); tot = float(g.gain.sum())
        if B not in out or tot > out[B]['gain']:
            out[B] = {'crit': crit, 'gain': tot, 'add': [(c, int(n)) for c, n in zip(g.cid, g.n)], 'n_cur': json.loads(g.route_veh.iloc[-1])}
    return out


def ncur_from(NS, d):
    return {nt: np.array([d[nm] for nm in NS[nt].names], float) for nt in NIGHTS}


def nm_dict(NS, n):
    return {k: int(v) for k, v in zip(NS['평일'].names, n['평일'])}


# ---------------- 현행 노선만 쓰는 비교 ----------------
def rebalance(NS, n_cur, add, max_moves=20):
    max_moves = 2 if SMALL else max_moves
    n = {nt: n_cur[nt].copy() for nt in NIGHTS}
    Vb = ev.V(NS, n, add); moves = []
    m = len(NS['평일'].names)
    for _ in range(max_moves):
        best = None
        for i in range(m):
            for j in range(m):
                if i == j:
                    continue
                nn = {nt: n[nt].copy() for nt in NIGHTS}; ok = True
                for nt in NIGHTS:
                    nn[nt][i] -= 1; nn[nt][j] += 1
                    if nn[nt][i] < NS[nt].n_min[i] or NS[nt].h_cur(nn[nt])[i] > ev.H_MAX + 5.0:   # 감차 이관 한도(정원)는 '+0'과 같게
                        ok = False
                if not ok:
                    continue
                v = ev.V(NS, nn, add)
                if v < Vb - 1e-6 and (best is None or v < best[0]):
                    best = (v, i, j, nn)
        if best is None or (Vb - best[0]) < 1e-4 * Vb:
            break
        Vb, n = best[0], best[3]
        moves.append(f"{NS['평일'].names[best[1]]}→{NS['평일'].names[best[2]]}")
        print(f'  옮김 {moves[-1]} V {Vb:,.0f}', flush=True)
    return n, Vb, moves


def boost(NS, n_cur, add, B):
    n = {nt: n_cur[nt].copy() for nt in NIGHTS}
    Vb = ev.V(NS, n, add); seq = []
    for _ in range(int(B)):
        best = None
        for j in range(len(NS['평일'].names)):
            nn = {nt: n[nt].copy() for nt in NIGHTS}
            for nt in NIGHTS:
                nn[nt][j] += 1
            v = ev.V(NS, nn, add)
            if best is None or v < best[0]:
                best = (v, j, nn)
        Vb, n = best[0], best[2]; seq.append(NS['평일'].names[best[1]])
        print(f'  +1 {seq[-1]} V {Vb:,.0f}', flush=True)
    return n, Vb, seq


def mix_greedy(NS, F, byc, B, topk=30):
    """새 노선(후보, n대)의 한 대당 편익과 현행 노선 +1대 편익을 견주어 큰 쪽을 B대까지(탐욕법, 새 노선은 CELF처럼 위 topk 다시 평가)"""
    n_cur = {nt: NS[nt].n0.copy() for nt in NIGHTS}
    add, used, rows = [], 0, []
    Vs = ev.V(NS, n_cur, add)
    heap = [(-row.gain_per_veh, row.cid, int(row.n), 0) for row in F.itertuples() if row.gain > 0]
    heapq.heapify(heap); step = 0
    while used < B:
        step += 1
        bestA = None
        for j in range(len(NS['평일'].names)):
            nn = {nt: n_cur[nt].copy() for nt in NIGHTS}
            for nt in NIGHTS:
                nn[nt][j] += 1
            g = Vs - ev.V(NS, nn, add)
            if bestA is None or g > bestA[0]:
                bestA = (g, j, nn)

        def fresh(cid, nv):
            if any(a[0]['cid'] == cid for a in add) or used + nv > B:
                return None
            g = Vs - ev.V(NS, n_cur, add + [(byc[cid], nv)])
            return g / nv, g
        cache = {}
        top = [heapq.heappop(heap) for _ in range(min(topk, len(heap)))]
        for _, cid, nv, _ in top:
            f = fresh(cid, nv)
            if f is not None:
                cache[(cid, nv)] = f; heapq.heappush(heap, (-f[0], cid, nv, step))
        bestB = None
        while heap:
            negsc, cid, nv, stamp = heapq.heappop(heap)
            if stamp == step:
                f = cache.get((cid, nv))
                heapq.heappush(heap, (negsc, cid, nv, stamp))
                if f is not None:
                    bestB = (f[0], cid, nv, f[1])
                break
            f = fresh(cid, nv)
            if f is None:
                continue
            cache[(cid, nv)] = f; heapq.heappush(heap, (-f[0], cid, nv, step))
        if bestB is not None and bestB[0] > bestA[0] and bestB[3] > 0:
            _, cid, nv, g = bestB
            add.append((byc[cid], nv)); used += nv; Vs -= g
            heap = [h for h in heap if h[1] != cid]; heapq.heapify(heap)
            rows.append({'budget': B, 'step': step, 'kind': '새 노선', 'what': cid, 'n': nv, 'gain': g, 'gain_per_veh': g / nv, 'V': Vs, 'used': used})
        else:
            g, j, nn = bestA
            if g <= 0:
                break
            n_cur = nn; used += 1; Vs -= g
            rows.append({'budget': B, 'step': step, 'kind': '현행 +1', 'what': NS['평일'].names[j], 'n': 1, 'gain': g, 'gain_per_veh': g, 'V': Vs, 'used': used})
        print(f"  {rows[-1]['kind']} {rows[-1]['what']} ({rows[-1]['n']}) 편익 {rows[-1]['gain']:,.0f} 쓴 차 {used}", flush=True)
    for r in rows:
        r['n_cur_end'] = json.dumps(nm_dict(NS, n_cur), ensure_ascii=False)
        r['new_end'] = ' + '.join(f"{a[0]['cid']}({a[1]})" for a in add)
    return rows


# ---------------- 작업 ----------------
def bundle(byc, F, C, top=30):
    sel = list(dict.fromkeys(C.cid)) if C is not None and len(C) else []
    bg = F.sort_values('gain', ascending=False).drop_duplicates('cid').cid.head(top).tolist()
    bp = F.sort_values('gain_per_veh', ascending=False).drop_duplicates('cid').cid.head(top).tolist()
    return [c for c in dict.fromkeys(sel + bg + bp) if c in byc]


ALT_B = [b for b in BUDGETS if b > 0]
CELF_COLS = ['budget', 'crit', 'step', 'cid', 'id', 'n', 'gain', 'V', 'route_veh']


def out_of(task):
    k = task[0]
    if k == 'first':
        return os.path.join(ev.OUT, f'first_{task[1]}of{task[2]}.csv')
    if k == 'celf':
        return os.path.join(D['celf_par'], f'B{int(task[1])}_{task[2]}.csv')
    if k in ('rebal0', 'boost', 'planrebal'):
        return os.path.join(D['base'], f"{k}{'' if k == 'rebal0' else '_B' + str(int(task[1]))}.json")
    if k == 'mix':
        return os.path.join(D['mix'], f'mix_B{int(task[1])}.csv')
    if k == 'sensA':
        return os.path.join(D['sens'], f'{task[1]}_first.csv')
    if k == 'sensB':
        return os.path.join(D['sens'], f'{task[1]}_B{int(task[2])}_{task[3]}.csv')
    if k == 'cross':
        return os.path.join(D['sens'], f'cross_{task[1]}.json')
    if k == 'altcalib':
        return os.path.join(D['alt'], f'{task[1]}_calib.json')
    if k == 'altfirst':
        return os.path.join(D['alt'], f'{task[1]}_first_{task[2]}of{task[3]}.csv')
    if k == 'altcelf':
        return os.path.join(D['alt'], f'{task[1]}_B{int(task[2])}_{task[3]}.csv')
    if k == 'altboost':
        return os.path.join(D['alt'], f'{task[1]}_boost_B{int(task[2])}.json')
    if k == 'metrics':
        return os.path.join(D['metrics'], f'{task[1]}.csv')
    raise ValueError(task)


def run_task(task):
    t0 = time.time()
    name = '_'.join(str(x) for x in task)
    logf = os.path.join(D['tasklog'], name + '.txt')
    with open(logf, 'w', encoding='utf-8') as lf, contextlib.redirect_stdout(lf):
        try:
            _run(task)
            ok = True
        except Exception:
            traceback.print_exc(file=lf); ok = False
    return task, ok, round(time.time() - t0)


def read_csv0(f):
    return pd.read_csv(f) if os.path.exists(f) and os.path.getsize(f) > 3 else pd.DataFrame(columns=CELF_COLS)


def alt_first(A):
    fs = [out_of(('altfirst', A, i, ALT_SHARDS)) for i in range(1, ALT_SHARDS + 1)]
    return pd.concat([pd.read_csv(f) for f in fs], ignore_index=True)


def plan_ok(NS, byc, P):
    """새 노선 배차가 이 설정의 차량 모형에서도 40분 이하인지(두 밤 모두)"""
    for c, n in P['add']:
        cyc = byc[c]['cycle_min'] - rn.LAYOVER
        if max(NS[nt].h_new(cyc, n) for nt in NIGHTS) > ev.H_MAX + 1e-9:
            return False
    return True


def _run(task):
    k = task[0]
    if k == 'first':
        i, n = task[1], task[2]
        pool = ev.load_pool()
        NS, _ = setup('base')
        rows, V0 = ev.first_core(NS, [r for j, r in enumerate(pool) if j % n == i - 1])
        pd.DataFrame(rows).to_csv(out_of(task), index=False, encoding='utf-8-sig')
        return
    if k == 'altcalib':
        NS, info = setup(task[1])
        json.dump({nt: info[nt] for nt in NIGHTS}, open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        return
    if k == 'altfirst':
        A, i, n = task[1], task[2], task[3]
        pool = ev.load_pool()
        NS, _ = setup(A, out_of(('altcalib', A)))
        rows, V0 = ev.first_core(NS, [r for j, r in enumerate(pool) if j % n == i - 1])
        pd.DataFrame(rows).to_csv(out_of(task), index=False, encoding='utf-8-sig')
        return
    pool, byc, F = main_inputs()
    if k == 'celf':
        NS, _ = setup('base')
        out = ev.celf_core(NS, F, byc, [task[1]], MAXR, crits=(task[2],))
        pd.DataFrame(out, columns=CELF_COLS).to_csv(out_of(task), index=False, encoding='utf-8-sig')
    elif k == 'rebal0':
        NS, _ = setup('base')
        n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
        V0 = ev.V(NS, n0, [])
        n, Vb, mv = rebalance(NS, n0, [])
        json.dump({'budget': 0, 'what': '현행만: 옮기기', 'V0': V0, 'V': Vb, 'detail': '; '.join(mv), 'n_cur': nm_dict(NS, n)},
                  open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    elif k == 'boost':
        NS, _ = setup('base'); B = task[1]
        n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
        V0 = ev.V(NS, n0, [])
        nB, VB, seq = boost(NS, n0, [], B)
        nB2, VB2, mv = rebalance(NS, nB, [])
        json.dump({'budget': B, 'what': '현행만: 더하기 + 옮기기', 'V0': V0, 'V_boost': VB, 'V': VB2,
                   'detail': f"더함 {', '.join(f'{x}×{seq.count(x)}' for x in dict.fromkeys(seq))}; 옮김 {'; '.join(mv)}", 'n_cur': nm_dict(NS, nB2)},
                  open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    elif k == 'planrebal':
        NS, _ = setup('base'); B = task[1]
        P = best_plans(pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv'))).get(B)
        n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
        V0 = ev.V(NS, n0, [])
        add = [(byc[c], n) for c, n in P['add']] if P else []
        nc = ncur_from(NS, P['n_cur']) if P else n0
        Vp = ev.V(NS, nc, add)
        n, Vb, mv = rebalance(NS, nc, add)
        json.dump({'budget': B, 'what': '새 노선 계획 + 옮기기', 'crit': P['crit'] if P else '', 'plan': ' + '.join(f'{c}({n})' for c, n in P['add']) if P else '',
                   'V0': V0, 'V_plan': Vp, 'V': Vb, 'detail': '; '.join(mv), 'n_cur': nm_dict(NS, n)},
                  open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    elif k == 'mix':
        NS, _ = setup('base')
        rows = mix_greedy(NS, F, byc, task[1])
        pd.DataFrame(rows).to_csv(out_of(task), index=False, encoding='utf-8-sig')
    elif k == 'sensA':
        nm = task[1]
        C = pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv'))
        cids = bundle(byc, F, C)
        NS, info = setup(nm)
        rows, V0 = ev.first_core(NS, [byc[c] for c in cids])
        json.dump({**{nt: info[nt] for nt in NIGHTS}, 'bundle': cids, 'V0': V0}, open(calib_path(nm), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        pd.DataFrame(rows).to_csv(out_of(task), index=False, encoding='utf-8-sig')
    elif k == 'sensB':
        nm, B, crit = task[1], task[2], task[3]
        NS, _ = setup(nm, calib_path(nm))
        Fk = pd.read_csv(os.path.join(D['sens'], f'{nm}_first.csv'))
        out = ev.celf_core(NS, Fk, byc, [B], MAXR, crits=(crit,))
        pd.DataFrame(out, columns=CELF_COLS).to_csv(out_of(task), index=False, encoding='utf-8-sig')
    elif k == 'cross':
        nm = task[1]
        NS, _ = setup(nm, calib_path(nm))
        n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
        res = {'V0': ev.V(NS, n0, []), 'V': {}, 'ok': {}}
        for src, plans in candidate_plans().items():
            for B, P in plans.items():
                key = f'{src}|{int(B)}'
                res['V'][key] = ev.V(NS, ncur_from(NS, P['n_cur']), [(byc[c], n) for c, n in P['add']])
                res['ok'][key] = plan_ok(NS, byc, P)
        json.dump(res, open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    elif k == 'altcelf':
        A, B, crit = task[1], task[2], task[3]
        NS, _ = setup(A, out_of(('altcalib', A)))
        out = ev.celf_core(NS, alt_first(A), byc, [B], MAXR, crits=(crit,))
        pd.DataFrame(out, columns=CELF_COLS).to_csv(out_of(task), index=False, encoding='utf-8-sig')
    elif k == 'altboost':
        A, B = task[1], task[2]
        NS, _ = setup(A, out_of(('altcalib', A)))
        n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
        V0 = ev.V(NS, n0, [])
        nB, VB, seq = boost(NS, n0, [], B)
        nB2, VB2, mv = rebalance(NS, nB, [])
        json.dump({'setting': A, 'budget': B, 'V0': V0, 'V_boost': VB, 'V': VB2,
                   'detail': f"더함 {', '.join(f'{x}×{seq.count(x)}' for x in dict.fromkeys(seq))}; 옮김 {'; '.join(mv)}", 'n_cur': nm_dict(NS, nB2)},
                  open(out_of(task), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    elif k == 'metrics':
        A = task[1]
        had = A == 'base' or os.path.exists(calib_path(A))
        NS, info = setup(A) if A == 'base' else setup(A, calib_path(A))
        if not had:                                                # 다시 맞춘 배율을 파일로 남김(예: 상한 60분)
            json.dump({nt: info[nt] for nt in NIGHTS}, open(calib_path(A), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        rows = []
        cache0 = {}
        for label, B, P in metric_plans():
            rows.append(plan_metrics(NS, byc, P, label, B, A, cache0))
        pd.DataFrame(rows).to_csv(out_of(task), index=False, encoding='utf-8-sig')


def sens_celf(nm):
    C = [read_csv0(os.path.join(D['sens'], f'{nm}_B{int(B)}_{c}.csv')) for B in BUDGETS for c in CRITS]
    C = [c for c in C if len(c)]
    return pd.concat(C, ignore_index=True) if C else None


def candidate_plans():
    """{설정 또는 'main': {B: plan}}: 'main' = 본 계산(후보 전체) 계획, 설정 = 마지막 묶음 안에서 그 설정으로 고른 계획"""
    out = {'main': best_plans(pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv')))}
    for nm in SETTINGS:
        if os.path.exists(os.path.join(D['sens'], f'{nm}_first.csv')):
            out[nm] = best_plans(sens_celf(nm))
    return out


def alt_plans(A):
    C = [read_csv0(out_of(('altcelf', A, B, c))) for B in ALT_B for c in CRITS]
    C = [c for c in C if len(c)]
    return best_plans(pd.concat(C, ignore_index=True)) if C else {}


def metric_plans():
    """(이름, 예산, 계획): 최종, 본 계산, 현행만(기본에서 고른 배분), 가정별 다시 고른 새 노선 및 가정별 현행만"""
    L = []
    fin = json.load(open(os.path.join(D['sens'], 'decide_final.json'), encoding='utf-8'))
    for B, P in fin.items():
        L.append(('final', float(B), P))
    for B, P in best_plans(pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv'))).items():
        L.append(('main', B, P))
    j = json.load(open(out_of(('rebal0',)), encoding='utf-8'))
    L.append(('current_only', 0.0, {'add': [], 'n_cur': j['n_cur']}))
    for B in ALT_B:
        j = json.load(open(out_of(('boost', B)), encoding='utf-8'))
        L.append(('current_only', B, {'add': [], 'n_cur': j['n_cur']}))
    for A in ALT_SET:
        for B, P in alt_plans(A).items():
            L.append((f'alt:{A}', B, P))
        for B in ALT_B:
            j = json.load(open(out_of(('altboost', A, B)), encoding='utf-8'))
            L.append((f'alt_current:{A}', B, {'add': [], 'n_cur': j['n_cur']}))
    return L


def base_scale():
    """본 계산(기본 가정) 보정 배율 {밤: s}"""
    if 'sb' not in _CACHE:
        info = json.load(open(os.path.join(ev.OUT, 'calib.json'), encoding='utf-8'))
        _CACHE['sb'] = {nt: info[nt]['scale_s'] for nt in NIGHTS}
    return _CACHE['sb']


def detail_eval(N, n_cur, add):
    net = rn.Net(N.data, N.cur + N.ff + [{'name': a[0]['cid'], 'stops': a[0]['stops'], 'headway': 30.0} for a in add])
    k0 = len(N.cur) + len(N.ff)
    h = np.r_[N.h_cur(n_cur), [ev.FF_HW] * len(N.ff), [N.h_new(net.cycle[k0 + i] - rn.LAYOVER, a[1]) for i, a in enumerate(add)]]
    e = rn.evaluate(net, h, detail=True)
    board, _ = rn.route_flows(net, e)
    return e, board, k0


def plan_metrics(NS, byc, P, label, B, A, cache0):
    """한 계획을 한 가정에서: 한 주 편익(인 × 분, 배율 적용), 하룻밤 새로 N버스로 연결되는 통행, 이미 버스로 가던 통행의 단축, 거리대별 편익 비율"""
    add = [(byc[c], int(n)) for c, n in P['add']]
    r = {'setting': A, 'plan': label, 'budget': B, 'routes': ' + '.join(f'{c}({n})' for c, n in P['add']),
         'vehicles_new': int(sum(n for _, n in P['add']))}
    tot = {'V0': 0.0, 'gain': 0.0, 'gain_newconn': 0.0, 'gain_existing': 0.0, 'lt2': 0.0, 'k2_5': 0.0, 'k5_10': 0.0, 'ge10': 0.0, 'V0_bs': 0.0, 'gain_bs': 0.0}
    sb = base_scale()
    for nt, wt in NIGHTS.items():
        N = NS[nt]; d = N.data; K = d.K
        fb = sb[nt] / N.s                                   # 이 가정의 배율 대신 기본 배율로 쟀을 때(가정 사이 절대량은 이것으로)
        if nt not in cache0:
            e0, b0, _ = detail_eval(N, N.n0, [])
            P_ = d.pt_xy; DP = d.dong_pts
            po = P_[DP[d.od_o]]; pdd = P_[DP[d.od_d]]
            dist = np.sqrt(((po[:, :, None, :] - pdd[:, None, :, :]) ** 2).sum(-1)) / 1000.0
            cache0[nt] = (e0, dist)
        e0, dist = cache0[nt]
        nc = np.array([P['n_cur'][x] for x in N.names], float)
        e1, b1, k0 = detail_eval(N, nc, add)
        wp = (d.od_w * N.s / (K * K))[:, None, None]
        bus0 = e0['BS1'] >= 0; bus1 = e1['BS1'] >= 0
        g = (e0['PC'].astype(np.float64) - e1['PC'].astype(np.float64)) * wp
        tot['V0'] += wt * float((e0['PC'].astype(np.float64) * wp).sum())
        tot['gain'] += wt * float(g.sum())
        tot['gain_newconn'] += wt * float(g[~bus0 & bus1].sum())
        tot['gain_existing'] += wt * float(g[bus0 & bus1].sum())
        tot['lt2'] += wt * float(g[dist < 2].sum()); tot['k2_5'] += wt * float(g[(dist >= 2) & (dist < 5)].sum())
        tot['k5_10'] += wt * float(g[(dist >= 5) & (dist < 10)].sum()); tot['ge10'] += wt * float(g[dist >= 10].sum())
        gsum = float(g.sum()); v0n = float((e0['PC'].astype(np.float64) * wp).sum())
        tot['V0_bs'] += wt * v0n * fb; tot['gain_bs'] += wt * gsum * fb
        r[f'gain_{nt}'] = gsum                                                      # 하룻밤 편익(인 × 분, 이 가정의 배율)
        r[f'newconn_{nt}'] = round(float((wp * (~bus0 & bus1)).sum()), 1)          # 하룻밤 새로 N버스로 연결되는 통행(배율 적용)
        r[f'lostconn_{nt}'] = round(float((wp * (bus0 & ~bus1)).sum()), 1)
        r[f'newroute_board_{nt}'] = round(float(b1[k0:].sum() * N.s), 1) if add else 0.0     # 새 노선 승차(하룻밤, k0 = 현행 + 반딧불이 수)
        r[f'newconn_{nt}_bs'] = round(r[f'newconn_{nt}'] * fb, 1)               # 같은 것을 기본 배율로
        r[f'lostconn_{nt}_bs'] = round(r[f'lostconn_{nt}'] * fb, 1)
        r[f'newroute_board_{nt}_bs'] = round(r[f'newroute_board_{nt}'] * fb, 1)
        r[f'bus_share0_{nt}'] = round(float((wp * bus0).sum() / (wp.sum() * K * K)), 4)          # 현행 망에서 버스로 닿는 점 쌍 비율(수요 가중)
        r[f'bus_shareT0_{nt}'] = round(float(((d.od_T / (K * K))[:, None, None] * bus0).sum() / d.od_T.sum()), 4)   # 같은 것을 대중교통 수요(T)만으로
        r[f'bus_shareT1_{nt}'] = round(float(((d.od_T / (K * K))[:, None, None] * bus1).sum() / d.od_T.sum()), 4)   # 계획 뒤
        r[f's_{nt}'] = N.s; r[f's_ratio_{nt}'] = round(N.s / sb[nt], 4)
        r[f'demand_{nt}'] = round(float(d.od_w.sum() * N.s), 1)                  # 이 배율이 뜻하는 하룻밤 01~03시 수요(T + αC)
        r[f'demand_T_{nt}'] = round(float(d.od_T.sum() * N.s), 1)                # 그중 대중교통 수요
    r.update({'V0_wk_bs': tot['V0_bs'], 'gain_wk_bs': tot['gain_bs'], 'gain_ph_wk_bs': tot['gain_bs'] / 60.0})
    r.update({'V0_wk': tot['V0'], 'gain_wk': tot['gain'], 'gain_pct': tot['gain'] / tot['V0'] * 100 if tot['V0'] else 0.0,
              'gain_ph_wk': tot['gain'] / 60.0, 'share_newconn': tot['gain_newconn'] / tot['gain'] if tot['gain'] else 0.0,
              'share_existing': tot['gain_existing'] / tot['gain'] if tot['gain'] else 0.0,
              'share_lt2': tot['lt2'] / tot['gain'] if tot['gain'] else 0.0, 'share_2_5': tot['k2_5'] / tot['gain'] if tot['gain'] else 0.0,
              'share_5_10': tot['k5_10'] / tot['gain'] if tot['gain'] else 0.0, 'share_ge10': tot['ge10'] / tot['gain'] if tot['gain'] else 0.0,
              'ok_headway': plan_ok(NS, byc, P) if P['add'] else True})
    return r


# ---------------- 합치기 ----------------
def merge_celf():
    fs = [out_of(('celf', B, c)) for B in BUDGETS for c in CRITS]
    C = pd.concat([read_csv0(f) for f in fs], ignore_index=True)
    C.to_csv(os.path.join(ev.OUT, 'celf_par.csv'), index=False, encoding='utf-8-sig')
    return C


def merge_base():
    rows = []
    for f in sorted(os.listdir(D['base'])):
        d = json.load(open(os.path.join(D['base'], f), encoding='utf-8'))
        if 'V_plan' in d:
            rows.append({'budget': d['budget'], 'what': f"새 노선 계획({d['crit']})", 'V0': d['V0'], 'V': d['V_plan'], 'gain': d['V0'] - d['V_plan'],
                         'gain_pct': (d['V0'] - d['V_plan']) / d['V0'] * 100, 'detail': d['plan'], 'n_cur': ''})
        rows.append({'budget': d['budget'], 'what': d['what'], 'V0': d['V0'], 'V': d['V'], 'gain': d['V0'] - d['V'], 'gain_pct': (d['V0'] - d['V']) / d['V0'] * 100,
                     'detail': d.get('detail', ''), 'n_cur': json.dumps(d['n_cur'], ensure_ascii=False)})
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values(['budget', 'what'])
    df.to_csv(os.path.join(ev.OUT, 'base_compare.csv'), index=False, encoding='utf-8-sig')
    return df


def merge_mix():
    fs = [os.path.join(D['mix'], f) for f in sorted(os.listdir(D['mix'])) if f.endswith('.csv')]
    M = [m for m in (pd.read_csv(f) for f in fs if os.path.getsize(f) > 3) if len(m)]
    M = pd.concat(M, ignore_index=True) if M else pd.DataFrame()
    M.to_csv(os.path.join(ev.OUT, 'mix.csv'), index=False, encoding='utf-8-sig')
    return M


def merge_metrics():
    fs = [out_of(('metrics', A)) for A in METRIC_SET if os.path.exists(out_of(('metrics', A)))]
    M = pd.concat([pd.read_csv(f) for f in fs], ignore_index=True) if fs else pd.DataFrame()
    M.to_csv(os.path.join(ev.OUT, 'metrics.csv'), index=False, encoding='utf-8-sig')
    return M


def merge_alt():
    """가정마다(그 가정에서 다시 고른) 새 노선 계획 대 현행만 더하기: 예산별 한 주 편익과 비"""
    rows = []
    for A in ['base'] + ALT_SET:
        plans = best_plans(pd.read_csv(os.path.join(ev.OUT, 'celf_par.csv'))) if A == 'base' else alt_plans(A)
        for B in ALT_B:
            j = json.load(open(out_of(('boost', B)) if A == 'base' else out_of(('altboost', A, B)), encoding='utf-8'))
            P = plans.get(B)
            gnew = P['gain'] if P else 0.0
            gcur = j['V0'] - j['V']
            rows.append({'setting': A, 'budget': B, 'V0': j['V0'], 'new_routes': ' + '.join(f'{c}({n})' for c, n in P['add']) if P else '',
                         'new_vehicles': sum(n for _, n in P['add']) if P else 0, 'crit': P['crit'] if P else '',
                         'gain_new': gnew, 'gain_current_only': gcur, 'pct_new': gnew / j['V0'] * 100, 'pct_current_only': gcur / j['V0'] * 100,
                         'ratio': gnew / gcur if gcur > 0 else float('nan'), 'current_only_detail': j.get('detail', '')})
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(ev.OUT, 'alt_compare.csv'), index=False, encoding='utf-8-sig')
    return df


def decide():
    pool, byc, F = main_inputs()
    names = [n for n in SETTINGS if os.path.exists(out_of(('cross', n)))]
    plans = candidate_plans()
    rows = []
    for k in names:
        X = json.load(open(out_of(('cross', k)), encoding='utf-8'))
        for key, v in X['V'].items():
            src, B = key.split('|')
            rows.append({'eval_setting': k, 'plan_setting': src, 'budget': int(B), 'V': v, 'V0': X['V0'], 'gain_pct': (X['V0'] - v) / X['V0'] * 100,
                         'ok': bool(X['ok'][key])})
    M = pd.DataFrame(rows)
    okall = M.groupby(['plan_setting', 'budget']).ok.all().rename('ok_all').reset_index()
    M = M.merge(okall, on=['plan_setting', 'budget'])
    M['regret_pct'] = np.nan
    for (k, B), g in M[M.ok_all].groupby(['eval_setting', 'budget']):
        mn = g.V.min()
        M.loc[g.index, 'regret_pct'] = (g.V - mn) / mn * 100
    M.to_csv(os.path.join(D['sens'], 'decide.csv'), index=False, encoding='utf-8-sig')
    alts = [n for n in names if n != 'base']
    need = math.ceil(2 / 3 * len(alts))
    pair = lambda c: frozenset((byc[c]['A_nm'], byc[c]['B_nm']))
    L = ['# 민감도, 결정 규칙 결과', '',
         f'설정 {len(names)}개(기본 + 바꾼 설정 {len(alts)}개). 남는 노선 = 기본 계획에 들고 바꾼 설정 {need}개 이상에서도 뽑힌 노선.',
         '최종 계획: 기본 계획의 노선이 모두 남으면 기본 계획, 아니면 모든 설정에서 새 노선 배차 40분 이하를 지키는 계획 가운데 최대 후회가 가장 작은 계획.',
         f'후회 = 그 설정에서 평가한 V가 그 설정에서 가장 좋은(쓸 수 있는) 계획보다 큰 정도(%). main = 본 계산(후보 전체)에서 고른 계획. 노선 수 상한 {MAXR}.', '']
    final = {}
    for B in BUDGETS:
        base = plans.get('main', {}).get(B) or plans.get('base', {}).get(B)
        L.append(f"## 예산 {'+0대(현행 140대 안에서 옮김)' if B == 0 else f'+{int(B)}대'}")
        mb = M[M.budget == int(B)]
        keep = []
        if base:
            L.append('| 노선(본 계산 계획) | 이어 주는 곳 | n | 같은 노선이 남은 설정 | 같은 거점 쌍이 남은 설정 | 남은 설정 |')
            L.append('|---|---|---|---|---|---|')
            for c, n in base['add']:
                hit = [a for a in alts if any(c == x[0] for x in plans.get(a, {}).get(B, {}).get('add', []))]
                hitp = [a for a in alts if any(pair(c) == pair(x[0]) for x in plans.get(a, {}).get(B, {}).get('add', []))]
                L.append(f"| {c} | {byc[c]['A_nm']} ↔ {byc[c]['B_nm']} | {n} | {len(hit)} / {len(alts)} | {len(hitp)} / {len(alts)} | {', '.join(hit)} |")
                if len(hit) >= need:
                    keep.append(c)
            L += ['', f"남는 노선: {', '.join(keep) if keep else '없음'}.", '']
        mx = mb[mb.ok_all].groupby('plan_setting').regret_pct.max().sort_values()
        bad = sorted(set(mb[~mb.ok_all].plan_setting))
        if len(mx):
            L += ['계획별 최대 후회(%, 쓸 수 있는 계획만): ' + ', '.join(f'{k} {v:.2f}' for k, v in mx.items()), '']
        if bad:
            L += [f"배차 40분을 넘는 설정이 있어 뺀 계획: {', '.join(bad)}", '']
        if base and len(keep) == len(base['add']) and 'main' in set(mb[mb.ok_all].plan_setting):
            src, why = 'main', '본 계산 계획의 노선이 모두 남음'
        elif len(mx):
            order = ['main', 'base'] + [a for a in SETTINGS if a != 'base']
            best = mx.min()
            src = sorted([k for k, v in mx.items() if v <= best + 1e-9], key=lambda k: order.index(k) if k in order else 99)[0]
            why = f'최대 후회가 가장 작음({best:.2f}%)'
        else:
            src, why = None, '쓸 수 있는 계획 없음'
        if src:
            P = plans[src][B]
            final[B] = {'src': src, 'why': why, 'add': P['add'], 'n_cur': P['n_cur'], 'crit': P.get('crit', ''), 'survivors': keep,
                        'max_regret': float(mx.get(src, np.nan))}
            L += [f"**최종 계획({why}): {src} 계획, {' + '.join(f'{c}({n})' for c, n in P['add'])}**", '']
        L.append('| 설정 | 그 설정이 고른 노선(n대) | 그 설정에서 평가한 편익(V0 대비) | 모든 설정에서 배차 40분 이하 |')
        L.append('|---|---|---|---|')
        for a in plans:
            P = plans[a].get(B)
            g = mb[(mb.plan_setting == a) & (mb.eval_setting == (a if a != 'main' else 'base'))]
            desc = SETTINGS[a][0] if a in SETTINGS else '본 계산, 후보 전체'
            L.append(f"| {a} ({desc}) | {' + '.join(f'{c}({n})' for c, n in P['add']) if P else '-'} | "
                     f"{f'{g.gain_pct.iloc[0]:.2f}%' if len(g) else '-'} | {('예' if g.ok_all.iloc[0] else '아니오') if len(g) else '-'} |")
        L.append('')
    open(os.path.join(D['sens'], 'decide.md'), 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    json.dump({str(int(B)): v for B, v in final.items()}, open(os.path.join(D['sens'], 'decide_final.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\n'.join(L), flush=True)


# ---------------- 단계 실행(병렬) ----------------
def code_hash():
    h = []
    for f in ('rr_eval5.py', 'rr_net.py', 'rr_eval5_sens.py'):
        h.append(f"{f} {hashlib.md5(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f), 'rb').read()).hexdigest()[:12]}")
    return ', '.join(h)


def stage_all():
    from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
    import multiprocessing as mp
    W = int(opt('--workers', max(1, min(14, ((os.cpu_count() or 2) - 4)))))
    print(f'작업자 {W} (CPU {os.cpu_count()}), 결과 폴더 {ev.OUT}, 코드판 {ev.CODE_VER}, 규칙 {ev.RUN_RULE}', flush=True)
    print(f'코드 해시: {code_hash()}', flush=True)
    rule_f = os.path.join(ev.OUT, 'run_rule.txt')
    if os.path.exists(rule_f) and open(rule_f, encoding='utf-8').read().strip() != ev.RUN_RULE:
        print(f'[오류] 이 폴더의 결과는 규칙 {open(rule_f, encoding="utf-8").read().strip()}로 계산됨: 다른 규칙 결과를 옮기거나 다른 폴더(RR_EVAL_TAG)를 쓸 것', flush=True)
        sys.exit(1)
    open(rule_f, 'w', encoding='utf-8').write(ev.RUN_RULE)
    celf_only = '--celf-only' in ARGS
    t0 = time.time()
    first_tasks = []
    if ev._stale():
        cj = os.path.join(ev.OUT, 'calib.json')
        ok_calib = os.path.exists(cj) and json.load(open(cj, encoding='utf-8')).get('_code') == ev.CODE_VER
        if not ok_calib:
            print('보정(calib)부터: 이 폴더에 지금 코드판 보정이 없음', flush=True)
            ev.calib()
        for f in [f for f in os.listdir(ev.OUT) if f.startswith('first_')]:
            os.replace(os.path.join(ev.OUT, f), os.path.join(ev.OUT, 'old' + time.strftime('%H%M%S') + '_' + f))
        first_tasks = [('first', i, W) for i in range(1, W + 1)]
        print(f'첫 평가를 {W}개로 나눔', flush=True)
    futs = {}
    done = set()
    st = {}
    celf_tasks = [('celf', B, c) for B in BUDGETS for c in CRITS]
    base_tasks = [('rebal0',)] + [('boost', B) for B in ALT_B] + [('mix', B) for B in ALT_B]
    sensB = lambda nm: [('sensB', nm, B, c) for B in BUDGETS for c in CRITS]
    allB = [t for nm in SETTINGS for t in sensB(nm)]
    altf = lambda A: [('altfirst', A, i, ALT_SHARDS) for i in range(1, ALT_SHARDS + 1)]
    altrest = lambda A: [('altcelf', A, B, c) for B in ALT_B for c in CRITS] + [('altboost', A, B) for B in ALT_B]
    all_alt = [t for A in ALT_SET for t in altrest(A)]

    def submit(ex, task):
        if task in done or task in futs.values():
            return
        if os.path.exists(out_of(task)):
            done.add(task); return
        futs[ex.submit(run_task, task)] = task

    def alldone(ts):
        return all(t in done for t in ts)

    def advance(ex):
        if not alldone(first_tasks):
            return
        if not st.get('w1'):
            st['w1'] = True
            for t in celf_tasks:
                submit(ex, t)
            if celf_only:
                return
            for t in base_tasks + [('altcalib', A) for A in ALT_SET]:
                submit(ex, t)
        if celf_only:
            if not st.get('s2') and alldone(celf_tasks):
                merge_celf(); st['s2'] = True
                print(f'[{time.time() - t0:.0f}s] 고르기 끝 → celf_par.csv', flush=True)
            return
        for A in ALT_SET:
            if ('altcalib', A) in done:
                for t in altf(A):
                    submit(ex, t)
            if alldone(altf(A)):
                for t in altrest(A):
                    submit(ex, t)
        if not st.get('s2') and alldone(celf_tasks):
            merge_celf(); st['s2'] = True
            print(f'[{time.time() - t0:.0f}s] 고르기 끝 → celf_par.csv', flush=True)
            for B in BUDGETS:
                submit(ex, ('planrebal', B))
            for nm in SETTINGS:
                submit(ex, ('sensA', nm))
        if st.get('s2'):
            for nm in SETTINGS:
                if ('sensA', nm) in done:
                    for t in sensB(nm):
                        submit(ex, t)
        if st.get('s2') and not st.get('cross') and alldone(allB):
            st['cross'] = True
            print(f'[{time.time() - t0:.0f}s] 설정별 고르기 끝 → 후회 표', flush=True)
            for nm in SETTINGS:
                submit(ex, ('cross', nm))
        if st.get('cross') and not st.get('decided') and alldone([('cross', nm) for nm in SETTINGS]):
            decide(); st['decided'] = True
        if st.get('decided') and not st.get('metrics') and alldone(all_alt + base_tasks):
            st['metrics'] = True
            print(f'[{time.time() - t0:.0f}s] 최종 계획, 가정별 계산 끝 → 지표', flush=True)
            for A in METRIC_SET:
                submit(ex, ('metrics', A))

    with ProcessPoolExecutor(W, mp_context=mp.get_context('spawn')) as ex:
        for t in first_tasks:
            submit(ex, t)
        advance(ex)
        while futs:
            fin, _ = wait(list(futs), return_when=FIRST_COMPLETED)
            for f in fin:
                task = futs.pop(f)
                try:
                    task, ok, sec = f.result()
                except Exception as e:
                    ok, sec = False, -1
                    print('작업 오류', task, repr(e), flush=True)
                print(f"[{time.time() - t0:.0f}s] {'끝' if ok else '실패(기록: tasklog)'} {task} {sec}s (남은 작업 {len(futs)})", flush=True)
                if ok:
                    done.add(task)
            advance(ex)
    print(f'모든 작업 끝 {time.time() - t0:.0f}s', flush=True)
    if celf_only:
        return
    merge_base(); merge_mix()
    if alldone(all_alt):
        print(merge_alt().drop(columns=['current_only_detail']).round(3).to_string(index=False), flush=True)
    if st.get('metrics'):
        M = merge_metrics()
        print(M[['setting', 'plan', 'budget', 'gain_pct', 'gain_ph_wk', 'newconn_평일', 'share_newconn', 'share_2_5']].round(3).to_string(index=False), flush=True)


if __name__ == '__main__':
    {'all': stage_all, 'decide': decide}[STAGE]()
