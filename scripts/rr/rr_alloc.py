"""R2 차량 나누기

더 넣는 차를 새 노선에 쓸지, 현행 N노선의 배차를 늘릴지 정함. 잣대는 rr_eval5의 한 주 V 하나로 같음
(생활이동 OD 가중 일반화 시간의 합이고, 카드 승차로 맞춘 배율을 씀). 예산(+10~+160대)과 가정(설정)마다 계산함.

(설정, 예산)마다 계획 셋을 같은 평가기와 같은 차량 모형으로 견줌:
  new: 새 노선만. CELF로 고르고 기준은 '편익'과 '편익÷차량' 둘 다 씀  -> rr_eval5.celf_core (새 노선 수 상한 RR_MAXR, 기본 30)
  cur: 현행 노선만. 한 대씩 편익이 가장 큰 노선에 더한 뒤 재배분을 최대 20번  -> rr_eval5_sens.boost 및 rebalance
  mix: 섞기. 새 노선(후보, n대)의 한 대당 편익과 현행 +1대 편익 중 큰 쪽을 고름  -> rr_eval5_sens.mix_greedy
  +옮기기(rb): cur에는 옮기기가 들어 있으므로, 맞대기 위해 new(두 기준 중 나은 쪽) 및 mix 계획 뒤에도 현행 노선끼리 옮기기를
               최대 20번 함(planrebal과 같은 방식). 요약에는 옮기기 전과 뒤를 둘 다 남김
설정은 rr_eval5_sens.ALL_SET 12가지(기본, 상한 60/90/180분, α 0/0.3, 시간표형 기다림, 걷기 600m, 고른 점,
  법정 휴게, 걷기 대안, 걷기 대안+시간표형) + alpha1(택시 및 차 이동도 모두 잠재 수요로 봄, α 1) = 13가지.
  기본(base)은 본 계산의 보정과 첫 평가(out/eval5_<태그>/calib.json 및 first_*.csv)를 그대로 씀.
  다른 설정은 그 설정으로 다시 보정하고, 후보 전체를 첫 평가(4조각)한 뒤 고름.
결과는 out/eval5_<태그>/alloc/에 작업마다 파일 하나로 남음(있으면 건너뛰므로 끊겨도 이어 돎).
  로그는 alloc/tasklog/, 요약은 alloc/alloc_summary.csv.
사용: python rr_alloc.py run --settings base,alpha1 [--budgets 10,20,40,60,80,120,160] [--workers 4]
      python rr_alloc.py merge        (나눠 돌린 결과를 모은 뒤 alloc_summary.csv: run은 맡은 설정분만 alloc_summary_<설정>.csv)
환경 변수는 본 계산과 같게 줌: RR_POP=v2 RR_PTS=pop RR_EVAL_TAG=op_p2 OPT2_DATA=02_가공데이터/2단계_최적화_운행일
시험용 환경 변수: RR_ALLOC_DIR(결과 폴더), RR_ALLOC_POOLMAX(첫 평가 후보 수를 줄임), RR_ALLOC_MOVES(옮기기 횟수, 기본 20)
"""
import os, sys, json, time, re, traceback, contextlib
ARGV = list(sys.argv)                       # rr_eval5_sens가 import될 때 sys.argv를 바꾸므로 먼저 받아 둠
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pandas as pd
import rr_eval5_sens as es

ev, rn = es.ev, es.rn
NIGHTS = ev.NIGHTS
es.ALL_SET.setdefault('alpha1', ('택시, 차 이동을 모두 잠재 수요로(α 1)', {'alpha': 1.0}))   # 작업자(spawn)도 이 줄을 다시 읽음
SET_ORDER = ['base', 'alpha1', 'alpha0', 'alpha03', 'cap60', 'cap90', 'cap180', 'wait_tt', 'walk600', 'unif', 'rest_legal',
             'walkalt', 'walkalt_tt']
OUTA = os.environ.get('RR_ALLOC_DIR') or os.path.join(ev.OUT, 'alloc')
LOGD = os.path.join(OUTA, 'tasklog')
os.makedirs(LOGD, exist_ok=True)
SHARDS = 4
CRITS = ('gain', 'gain_per_veh')
POOLMAX = int(os.environ.get('RR_ALLOC_POOLMAX', '0') or 0)
MOVES = int(os.environ.get('RR_ALLOC_MOVES', '20'))
CODE = 'alloc-1'
FIRST_COLS = ['cid', 'id', 'src', 'method', 'n', 'gain', 'gain_per_veh', 'gain_pct', 'cycle_min', 'code']
MIX_COLS = ['budget', 'step', 'kind', 'what', 'n', 'gain', 'gain_per_veh', 'V', 'used', 'n_cur_end', 'new_end', 'V0']


def opt(name, default):
    return ARGV[ARGV.index(name) + 1] if name in ARGV else default


def path(task):
    k, S = task[0], task[1]
    if k == 'acalib':
        return os.path.join(OUTA, f'{S}_calib.json')
    if k == 'afirst':
        return os.path.join(OUTA, f'{S}_first_{task[2]}of{task[3]}.csv')
    if k == 'anew':
        return os.path.join(OUTA, f'{S}_new_B{int(task[2])}_{task[3]}.csv')
    if k == 'acur':
        return os.path.join(OUTA, f'{S}_cur_B{int(task[2])}.json')
    if k == 'amix':
        return os.path.join(OUTA, f'{S}_mix_B{int(task[2])}.csv')
    if k == 'arb':
        return os.path.join(OUTA, f'{S}_rb{task[3]}_B{int(task[2])}.json')
    raise ValueError(task)


def save_csv(df, p):
    df.to_csv(p + '.tmp', index=False, encoding='utf-8-sig')
    os.replace(p + '.tmp', p)                    # 반쯤 쓴 파일이 '끝'으로 보이지 않게


def save_json(obj, p):
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(p + '.tmp', p)


def night_set(S):
    if S == 'base':
        return es.setup('base')[0]
    return es.setup(S, path(('acalib', S)))[0]


def first_of(S):
    if S == 'base':
        return es.main_inputs()[2]
    fs = [path(('afirst', S, i, SHARDS)) for i in range(1, SHARDS + 1)]
    return pd.concat([pd.read_csv(f) for f in fs], ignore_index=True)


def _run(task):
    k, S = task[0], task[1]
    print(f'작업 {task}, 설정 {S}: {es.ALL_SET[S][0]}, 결과 {OUTA}, 코드 {CODE}/{ev.CODE_VER}, 규칙 {ev.RUN_RULE}', flush=True)
    if k == 'acalib':
        NS, info = es.setup(S)
        save_json({**{nt: info[nt] for nt in NIGHTS}, '_setting': S, '_code': ev.CODE_VER}, path(task))
        return
    pool = ev.load_pool()
    byc = {r['cid']: r for r in pool}
    NS = night_set(S)
    if k == 'afirst':
        i, n = task[2], task[3]
        if POOLMAX:
            pool = pool[:POOLMAX]
        rows, V0 = ev.first_core(NS, [r for j, r in enumerate(pool) if j % n == i - 1])
        save_csv(pd.DataFrame(rows, columns=FIRST_COLS), path(task))
        return
    B = float(task[2])
    n0 = {nt: NS[nt].n0.copy() for nt in NIGHTS}
    V0 = ev.V(NS, n0, [])
    if k == 'anew':
        out = ev.celf_core(NS, first_of(S), byc, [B], ev.MAXR, crits=(task[3],))
        d = pd.DataFrame(out, columns=es.CELF_COLS)
        d['V0'] = V0
        save_csv(d, path(task))
    elif k == 'acur':
        nB, VB, seq = es.boost(NS, n0, [], B)
        nB2, VB2, mv = es.rebalance(NS, nB, [], max_moves=MOVES)
        save_json({'setting': S, 'budget': B, 'V0': V0, 'V_boost': VB, 'V': VB2, 'added': {x: seq.count(x) for x in dict.fromkeys(seq)},
                   'moves': mv, 'n_cur': es.nm_dict(NS, nB2), 'code': CODE}, path(task))
    elif k == 'amix':
        rows = es.mix_greedy(NS, first_of(S), byc, B)
        for r in rows:
            r['V0'] = V0
        save_csv(pd.DataFrame(rows, columns=MIX_COLS), path(task))
    elif k == 'arb':
        which = task[3]
        if which == 'new':
            best = None
            for crit in CRITS:
                d = pd.read_csv(path(('anew', S, B, crit)))
                g = float(d.gain.sum()) if len(d) else 0.0
                if best is None or g > best[0]:
                    best = (g, crit, d)
            crit, d = best[1], best[2]
            add = [(byc[c], int(n)) for c, n in zip(d.cid, d.n)]
            nc = es.ncur_from(NS, json.loads(d.route_veh.iloc[-1])) if len(d) else n0
            V_ref = float(d.V.iloc[-1]) if len(d) else V0
        else:
            crit = ''
            m = pd.read_csv(path(('amix', S, B)))
            nw = m[m.kind == '새 노선']
            add = [(byc[c], int(n)) for c, n in zip(nw.what, nw.n)]
            nc = es.ncur_from(NS, json.loads(m.n_cur_end.iloc[-1])) if len(m) else n0
            V_ref = float(m.V.iloc[-1]) if len(m) else V0
        Vp = ev.V(NS, nc, add)
        print(f'계획 재평가 V {Vp:,.1f}, 고를 때 V {V_ref:,.1f} (차 {Vp - V_ref:+.3f})', flush=True)
        n2, Vb, mv = es.rebalance(NS, nc, add, max_moves=MOVES)
        save_json({'setting': S, 'budget': B, 'which': which, 'crit': crit, 'V0': V0, 'V_plan': Vp, 'V_plan_ref': V_ref, 'V': Vb,
                   'plan': ' + '.join(f"{a[0]['cid']}({a[1]})" for a in add), 'moves': mv, 'n_cur': es.nm_dict(NS, n2), 'code': CODE},
                  path(task))
    else:
        raise ValueError(task)


def run_task(task):
    t0 = time.time()
    name = '_'.join(str(x) for x in task)
    with open(os.path.join(LOGD, name + '.txt'), 'w', encoding='utf-8') as lf, contextlib.redirect_stdout(lf):
        try:
            _run(task)
            ok = True
        except Exception:
            traceback.print_exc(file=lf)
            ok = False
    return task, ok, round(time.time() - t0)


def deps(t):
    k, S = t[0], t[1]
    if k == 'arb':
        return [('anew', S, t[2], c) for c in CRITS] if t[3] == 'new' else [('amix', S, t[2])]
    if S == 'base' or k == 'acalib':
        return []
    if k in ('afirst', 'acur'):
        return [('acalib', S)]
    return [('afirst', S, i, SHARDS) for i in range(1, SHARDS + 1)]


def est(t):
    """예상 소요 시간(초): 긴 작업을 먼저 넣어 꼬리를 줄임. 앞 작업(보정 및 첫 평가)은 맨 먼저"""
    k = t[0]
    if k in ('acalib', 'afirst'):
        return 1e9 if k == 'acalib' else 1e8
    B = t[2]
    if k == 'amix':
        return 12.0 * B
    if k == 'acur':
        return 800.0 + 5.0 * B
    if k == 'arb':
        return 800.0 + 2.0 * B
    return (8.0 if t[3] == 'gain' else 15.0) * min(B, 150.0)


def run():
    from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
    import multiprocessing as mp
    sets = [s for s in opt('--settings', 'base').split(',') if s]
    bad = [s for s in sets if s not in es.ALL_SET]
    if bad:
        sys.exit(f'[멈춤] 모르는 설정: {bad}. 쓸 수 있는 것: {SET_ORDER}')
    budgets = sorted({float(x) for x in opt('--budgets', '10,20,40,60,80,120,160').split(',')}, reverse=True)
    W = int(opt('--workers', 4))
    print(f'설정 {sets}, 예산 {budgets}, 작업자 {W} (CPU {os.cpu_count()}), 결과 {OUTA}, 규칙 {ev.RUN_RULE}, 코드 {CODE}', flush=True)
    tasks = []
    for S in sets:
        if S != 'base':
            tasks += [('acalib', S)] + [('afirst', S, i, SHARDS) for i in range(1, SHARDS + 1)]
        tasks += [('acur', S, B) for B in budgets] + [('amix', S, B) for B in budgets] + [('anew', S, B, c) for B in budgets for c in CRITS]
        tasks += [('arb', S, B, w) for B in budgets for w in ('new', 'mix')]
    done = {t for t in tasks if os.path.exists(path(t))}
    pending = [t for t in tasks if t not in done]
    print(f'작업 {len(tasks)}개 중 이미 있음 {len(done)}, 남음 {len(pending)}', flush=True)
    futs, failed, t0 = {}, set(), time.time()
    with ProcessPoolExecutor(W, mp_context=mp.get_context('spawn')) as ex:
        while True:
            ready = sorted([t for t in pending if all(d in done for d in deps(t))], key=est, reverse=True)
            while ready and len(futs) < W:
                t = ready.pop(0)
                pending.remove(t)
                futs[ex.submit(run_task, t)] = t
            if not futs:
                break
            fin, _ = wait(list(futs), return_when=FIRST_COMPLETED)
            for f in fin:
                t = futs.pop(f)
                try:
                    _, ok, sec = f.result()
                except Exception as e:
                    ok, sec = False, -1
                    print('작업 오류', t, repr(e), flush=True)
                (done if ok else failed).add(t)
                print(f"[{time.time() - t0:.0f}s] {'끝' if ok else '실패(기록: tasklog)'} {t} {sec}s (남음 {len(pending)}, 도는 중 {len(futs)})", flush=True)
    if pending:
        print(f'[알림] 앞 작업이 실패해 못 한 작업 {len(pending)}개: {pending[:6]}', flush=True)
    merge('alloc_summary_' + '-'.join(sets) + '.csv')     # 나눠 돌리므로 이 실행이 맡은 설정분(sets)만의 이름(모두 합친 요약은 merge 단계)
    if failed or pending:
        sys.exit(1)


def _pct(v0, v):
    return (v0 - v) / v0 * 100.0


def merge(out_name='alloc_summary.csv'):
    keys = set()
    for f in os.listdir(OUTA):
        m = re.match(r'(.+)_(new|cur|mix)_B(\d+)', f)
        if m and not f.endswith('.tmp'):
            keys.add((m.group(1), int(m.group(3))))
    rows = []
    for S, B in sorted(keys, key=lambda x: (SET_ORDER.index(x[0]) if x[0] in SET_ORDER else 99, x[0], x[1])):
        r = {'setting': S, 'label': es.ALL_SET.get(S, ('',))[0], 'budget': B}
        fc = path(('acur', S, B))
        if os.path.exists(fc):
            c = json.load(open(fc, encoding='utf-8'))
            r['V0'] = c['V0']
            r.update(cur_gain_pct=_pct(c['V0'], c['V']), cur_gain_pct_boost_only=_pct(c['V0'], c['V_boost']),
                     cur_added=json.dumps(c['added'], ensure_ascii=False), cur_moves=len(c['moves']))
        fm = path(('amix', S, B))
        if os.path.exists(fm):
            m = pd.read_csv(fm)
            if len(m):
                nw, cu = m[m.kind == '새 노선'], m[m.kind == '현행 +1']
                r['V0'] = float(m.V0.iloc[0])
                r.update(mix_gain_pct=_pct(float(m.V0.iloc[0]), float(m.V.iloc[-1])), mix_used=int(m.used.iloc[-1]),
                         mix_veh_new=int(nw.n.sum()), mix_veh_cur=int(cu.n.sum()), mix_routes=len(nw),
                         mix_new_share=float(nw.n.sum()) / max(1, int(m.used.iloc[-1])), mix_plan=str(m.new_end.iloc[-1]),
                         mix_cur_added=json.dumps({k: int(v) for k, v in cu.groupby('what').n.sum().items()}, ensure_ascii=False))
        best = None
        for crit in CRITS:
            fn = path(('anew', S, B, crit))
            if os.path.exists(fn):
                d = pd.read_csv(fn)
                if len(d):
                    g = _pct(float(d.V0.iloc[0]), float(d.V.iloc[-1]))
                    if best is None or g > best[0]:
                        best = (g, crit, int(d.n.sum()), len(d), ' + '.join(f'{c}({int(n)})' for c, n in zip(d.cid, d.n)))
        if best:
            r.update(new_gain_pct=best[0], new_crit=best[1], new_veh=best[2], new_routes=best[3], new_plan=best[4])
        for w in ('new', 'mix'):                         # 계획 뒤 옮기기(현행 노선끼리)
            fr = path(('arb', S, B, w))
            if os.path.exists(fr):
                o = json.load(open(fr, encoding='utf-8'))
                r[f'{w}_rb_gain_pct'] = _pct(o['V0'], o['V'])
                r[f'{w}_rb_moves'] = len(o['moves'])
                r[f'{w}_plan_drift'] = o['V_plan'] - o['V_plan_ref']      # 재평가한 계획 V − 고를 때 V(0이어야 함)
        g = {'new': r.get('new_rb_gain_pct'), 'cur': r.get('cur_gain_pct'), 'mix': r.get('mix_rb_gain_pct')}
        g = {k: v for k, v in g.items() if v is not None}
        r['best'] = max(g, key=g.get) if g else ''      # 셋 다 옮기기까지 한 값으로 견줌
        g = {'new': r.get('new_gain_pct'), 'cur': r.get('cur_gain_pct_boost_only'), 'mix': r.get('mix_gain_pct')}
        g = {k: v for k, v in g.items() if v is not None}
        r['best_plain'] = max(g, key=g.get) if g else ''   # 옮기기 전
        if S == 'base':                                  # 본 계산 결과(+10/+20/+40)와 같은 값이 나오는지(재현 확인, 그 파일이 있을 때만)
            fo = os.path.join(es.D['mix'], f'mix_B{B}.csv')
            if os.path.exists(fo) and 'mix_gain_pct' in r:
                o = pd.read_csv(fo)
                r['repro_mix_old_pct'] = _pct(float(o.V.iloc[0]) + float(o.gain.iloc[0]), float(o.V.iloc[-1]))
            fb = os.path.join(es.D['base'], f'boost_B{B}.json')
            if os.path.exists(fb) and 'cur_gain_pct' in r:
                o = json.load(open(fb, encoding='utf-8'))
                r['repro_cur_old_pct'] = _pct(o['V0'], o['V'])
            fp = os.path.join(es.D['base'], f'planrebal_B{B}.json')
            if os.path.exists(fp) and 'new_rb_gain_pct' in r:
                o = json.load(open(fp, encoding='utf-8'))
                r['repro_newrb_old_pct'] = _pct(o['V0'], o['V'])
        rows.append(r)
    D = pd.DataFrame(rows)
    save_csv(D, os.path.join(OUTA, out_name))
    if len(D):
        cols = [c for c in ('setting', 'budget', 'new_gain_pct', 'new_rb_gain_pct', 'cur_gain_pct_boost_only', 'cur_gain_pct', 'mix_gain_pct',
                            'mix_rb_gain_pct', 'mix_veh_new', 'mix_veh_cur', 'best', 'best_plain', 'new_plan_drift', 'mix_plan_drift') if c in D]
        print(D[cols].round(3).to_string(index=False), flush=True)
    return D


if __name__ == '__main__':
    stage = ARGV[1] if len(ARGV) > 1 else 'run'
    {'run': run, 'merge': merge}[stage]()
