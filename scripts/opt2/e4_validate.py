"""평가기 검증: 실제 N버스 위치 기록(로거, 11/27~12/8 밤)으로 재구성한 통과 시각을
평가기(sim.simulate, 현행안)와 같은 셈으로 견줌.

견주는 것(노선마다 정류소 중앙값 → 노선 중앙값, 드문 일인 몰림 및 큰 틈은 평균):
 (a) 배차 간격 CV: 정류소마다 앞뒤 차 간격의 표준편차 ÷ 평균(4대 이상 지난 정류소)
 (b) 몰림 비율: 간격이 그 정류소 간격 중앙값의 0.3배 미만인 비율(N버스 간격이 20~40분이라 '3분 안' 같은 절대 기준은 거의 0)
 (c) 큰 틈 비율: 간격이 그 정류소 간격 중앙값의 1.5배를 넘는 비율
 (d) 한 바퀴 시간 비율(실측 ÷ 계획) 평균 및 표준편차: 완주 한 바퀴, 계획 = Net(speed=True) 구간 시간,
     분자는 실제 출발(첫 통과)부터
 (e) 출발 변동: 기점 출발 − 현행안 출발(같은 노선, 같은 끝 및 순서대로 짝, |차이| > 20분은 재구성 오류로 뺌) 평균 및 표준편차
실측은 맞춤에 쓴 밤(opt_v6.NIGHTS)과 그 뒤 처음 보는 밤을 나눔. 평가기는 현행안(scen_v6_base) 및 승객 도착 창 현행 고정,
출발 변동 = 평가기가 현행 노선에 주는 잔여 변동분(eval_v6.dep_sigma의 둘째 값), 구간 변동 k(0.25 = 기본 평가, 0.5 = 민감도).
재구성한 실측은 위치를 노선마다 약 8분 간격으로 부른 사이를 선형으로 이은 것이라 몰림 및 짧은 간격은 덜 보일 수 있음(한계에 적음).

쓰기: python scripts/opt2/e4_validate.py [--seeds 40] [--ks 0.25,0.5] [--workers 4]
출력: <OPT2_LOGS>/평가기검증_E4.md, 평가기검증_E4_노선.csv 및 평가기검증_E4_밤.csv
"""
import os, sys, json, glob, time, argparse, datetime as dt
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import sim

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT_ALL = ('휴일전날', '평일')
BUNCH, GAP = 0.3, 1.5


def night_type(n):
    """밤 n(저녁 날짜)의 다음 날이 토 또는 일이면 휴일 전날(12월 공휴일은 25일뿐이라 이 기간엔 없음)"""
    d = dt.date(int(n[:4]), int(n[4:6]), int(n[6:])) + dt.timedelta(days=1)
    return '휴일전날' if d.weekday() >= 5 else '평일'


def stop_metrics(df, stop_col):
    """통과 표(route, stop, t) → 노선별 (CV, 몰림, 큰 틈) 정류소 중앙값"""
    out = {}
    for rt, g in df.groupby('route'):
        cv, bu, gp = [], [], []
        for _, h in g.groupby(stop_col):
            t = np.sort(h['t'].to_numpy(float))
            if len(t) < 4:
                continue
            d = np.diff(t)
            if d.mean() <= 0:
                continue
            cv.append(d.std() / d.mean())
            bu.append(float((d < BUNCH * np.median(d)).mean()))
            gp.append(float((d > GAP * np.median(d)).mean()))
        if cv:
            out[rt] = dict(cv=float(np.median(cv)), bunch=float(np.mean(bu)), gap=float(np.mean(gp)))   # 드문 일(몰림 및 큰 틈)은 평균
    return out


def plan_loop(r, s0, t0):
    t = float(t0)
    for k in range(r['N'] - 1):
        t += r['med'][(s0 + k) % r['N'], sim.hour_index(t)]
    return t - float(t0)


def obs_night(n, net, base):
    P = pd.read_parquet(os.path.join(D, f'pass_{n}.parquet'))
    T = pd.read_csv(os.path.join(D, f'trips_{n}.csv'), encoding='utf-8-sig')
    m = stop_metrics(P, 'seq')
    rows = {}
    for rt, g in T.groupby('route'):
        if rt not in net.r:
            continue
        r = net.r[rt]
        rat = []
        for _, x in g[g['complete']].iterrows():
            pl = plan_loop(r, int(x['start_seq']) - 1, x['t_dep'])
            o = float(x['t_last']) - float(x['t_dep'])
            if pl > 30 and 0.7 < o / pl < 1.4:
                rat.append(o / pl)
        dev = dep_dev(g, base.get(rt, []), r)
        rows[rt] = dict(m.get(rt, {}), loop_mean=float(np.mean(rat)) if len(rat) >= 2 else np.nan,
                        loop_sd=float(np.std(rat, ddof=1)) if len(rat) >= 3 else np.nan,
                        dep_mean=float(np.mean(dev)) if len(dev) >= 2 else np.nan,
                        dep_sd=float(np.std(dev, ddof=1)) if len(dev) >= 3 else np.nan, n_dep=len(dev), n_loop=len(rat),
                        dep_cover=len(dev) / max(len(base.get(rt, [])), 1))
    return rows


def dep_dev(g, base_runs, r):
    """기점 출발(첫 바퀴 및 끝에서 잡힌 것) − 현행안 출발, 끝(A = 순번 1 근처, B = 회차 근처)마다 순서대로 짝"""
    turn = r['T']
    out = []
    obs = {'A': [], 'B': []}
    for _, x in g[(g['cycle'] == 0) & (g['at_terminal'] == 1)].iterrows():
        s = int(x['start_seq'])
        key = 'A' if s <= 9 else ('B' if abs(s - (turn + 1)) <= 8 else None)
        if key:
            obs[key].append(float(x['t_dep']))
    pl = {'A': sorted(t for s, t in base_runs if int(s) == 0), 'B': sorted(t for s, t in base_runs if int(s) != 0)}
    for k in ('A', 'B'):
        o, p = sorted(obs[k]), pl[k]
        if not o or not p:
            continue
        if len(o) == len(p):
            pairs = list(zip(o, p))
        else:                                              # 수가 다르면 가장 가까운 계획 출발과 짝(겹치지 않게)
            used, pairs = set(), []
            for t in o:
                j = min((j for j in range(len(p)) if j not in used), key=lambda j: abs(p[j] - t), default=None)
                if j is not None:
                    used.add(j)
                    pairs.append((t, p[j]))
        out += [a - b for a, b in pairs if abs(a - b) <= 20]
    return out


_G = {}


def plan_headway(net, base):
    """노선별 계획 간격: 현행안 계획 통과 시각으로 정류소마다 간격 중앙값 → 정류소 중앙값"""
    import fastcost5 as fc
    out = {}
    for rt, runs in base.items():
        r = net.r[rt]
        s0s = np.array([s for s, _ in runs], np.int64); t0s = np.array([t for _, t in runs], np.float64)
        S, Tm = fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), int(r['N']), s0s, t0s)
        by = {}
        for kk in range(len(runs)):
            for j in range(r['N']):
                by.setdefault((int(s0s[kk]) + j) % r['N'], []).append(float(Tm[kk, j]))
        meds = [float(np.median(np.diff(np.sort(v)))) for v in by.values() if len(v) >= 3]
        out[rt] = float(np.median(meds)) if meds else 20.0
    return out


def _init(nt, k, dep_b, ctrl=''):
    os.environ.setdefault('CUDA_VISIBLE_DEVICES', '-1')
    net = sim.Net(nt, speed=True)
    base = {rt: [(int(s), float(t)) for s, t in v] for rt, v in json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8')).items()}
    control = None
    if ctrl:                                   # 운전원 간격 맞춤 모사: 정류소마다(간격 every) 앞차와 alpha × 계획 간격보다 가까우면 hold_max분까지 늦춤
        e, al, hm = [float(x) for x in ctrl.split(',')]
        control = dict(every=int(e), alpha=al, hold_max=hm, H_by_route=plan_headway(net, base))
    _G.update(net=net, base=base, k=k, dep_b=dep_b, nt=nt, control=control)


def _one(sd):
    net, base = _G['net'], _G['base']
    P, B, PS = sim.simulate(net, base, seed=sd, noise_k=_G['k'], route_rng=True, dep_sd=_G['dep_b'], dwell=(0.0, 0.0, 0.0),
                            win_scen=base, record_pass=True, control=_G.get('control'))
    m = stop_metrics(PS, 'stop')
    rows = {}
    for rt, g in PS.groupby('route'):
        r = net.r[rt]
        bb = B[B['route'] == rt].reset_index(drop=True)
        first = g.groupby('bus')['t'].min()
        lastp = g.groupby('bus')['t'].max()   # 첫 정류소 → 닫는 구간 앞 마지막 정류소(N−1 구간): 실측 및 계획과 같은 범위
        rat, dev = [], []
        for _, x in bb.iterrows():
            b = int(x['bus'])
            if b not in first.index:
                continue
            t0 = float(first[b])
            pl = plan_loop(r, int(x['start']), t0)
            o = float(lastp[b]) - t0
            if pl > 30 and 0.7 < o / pl < 1.4:
                rat.append(o / pl)
            dev.append(t0 - float(x['dep']))
        rows[rt] = dict(m.get(rt, {}), loop_mean=float(np.mean(rat)) if len(rat) >= 2 else np.nan,
                        loop_sd=float(np.std(rat, ddof=1)) if len(rat) >= 3 else np.nan,
                        dep_mean=float(np.mean(dev)), dep_sd=float(np.std(dev, ddof=1)) if len(dev) >= 3 else np.nan, dep_cover=1.0)
    return sd, rows


METRICS = [('cv', '배차 간격 CV'), ('bunch', f'몰림 비율(간격 < 중앙값 × {BUNCH:g})'), ('gap', f'큰 틈 비율(간격 > 중앙값 × {GAP:g})'),
           ('loop_mean', '한 바퀴 비율 평균(실측 ÷ 계획)'), ('loop_sd', '한 바퀴 비율 표준편차'), ('dep_mean', '출발 − 계획 평균(분)'),
           ('dep_sd', '출발 변동 표준편차(분)'), ('dep_cover', '기점 출발이 잡힌 비율(현행 운행 수 대비)')]


def net_median(rows):
    """{route: {metric: v}} → {metric: 노선 대푯값(몰림, 큰 틈은 노선 평균, 나머지는 노선 중앙값)}"""
    df = pd.DataFrame(rows).T
    return {k: (float(df[k].mean()) if k in ('bunch', 'gap') else float(df[k].median())) if k in df else np.nan for k, _ in METRICS}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seeds', type=int, default=40)
    ap.add_argument('--ks', default='0.25,0.5')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--seed0', type=int, default=31000)
    ap.add_argument('--ctrl', default='', help='every,alpha,hold_max: 운전원 간격 맞춤 모사(비우면 없음)')
    a = ap.parse_args()
    import opt_v6, eval_v6
    t0 = time.time()
    nights = sorted(os.path.basename(p)[5:13] for p in glob.glob(os.path.join(D, 'pass_*.parquet')))
    nights = [n for n in nights if os.path.exists(os.path.join(D, f'trips_{n}.csv'))]
    print('밤', nights, flush=True)
    night_rows, route_rows, summ = [], [], {}
    for nt in NT_ALL:
        net = sim.Net(nt, speed=True)
        base = {rt: [(int(s), float(t)) for s, t in v] for rt, v in json.load(open(os.path.join(D, f'scen_v6_base_{nt}.json'), encoding='utf-8')).items()}
        calib = set(opt_v6.NIGHTS[nt])
        groups = {'맞춤 밤': [], '새 밤': []}
        for n in nights:
            if night_type(n) != nt:
                continue
            rows = obs_night(n, net, base)
            g = '맞춤 밤' if n in calib else '새 밤'
            groups[g].append((n, rows))
            nm = net_median(rows)
            night_rows.append(dict(night=n, ntype=nt, group=g, **nm))
            for rt, v in rows.items():
                route_rows.append(dict(src=f'실측 {n}', ntype=nt, group=g, route=rt, **v))
            print(nt, n, g, {k: round(v, 3) for k, v in nm.items()}, flush=True)
        sig, sig_b = eval_v6.dep_sigma(nt)
        sims = {}
        for k in [float(x) for x in a.ks.split(',') if x]:
            seeds = list(range(a.seed0, a.seed0 + a.seeds))
            with ProcessPoolExecutor(a.workers, initializer=_init, initargs=(nt, k, sig_b, a.ctrl)) as ex:
                res = list(ex.map(_one, seeds))
            per = [net_median(rows) for _, rows in res]
            sims[k] = per
            byr = {}
            for _, rows in res:
                for rt, v in rows.items():
                    byr.setdefault(rt, []).append(v)
            for rt, vs in byr.items():
                route_rows.append(dict(src=f'평가기 k{k:g}', ntype=nt, group='평가기', route=rt,
                                       **{m: float(np.nanmean([v.get(m, np.nan) for v in vs])) for m, _ in METRICS}))
            print(nt, 'k', k, {m: round(float(np.nanmean([p[m] for p in per])), 3) for m, _ in METRICS}, f'{time.time() - t0:.0f}s', flush=True)
        summ[nt] = dict(groups=groups, sims=sims, sig=sig, sig_b=sig_b)
    pd.DataFrame(night_rows).to_csv(os.path.join(L, '평가기검증_E4_밤.csv'), index=False, encoding='utf-8-sig')
    pd.DataFrame(route_rows).to_csv(os.path.join(L, '평가기검증_E4_노선.csv'), index=False, encoding='utf-8-sig')
    write_md(summ, night_rows, route_rows, a, nights)
    print('끝', f'{time.time() - t0:.0f}s')


def fmt(v, m):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return '-'
    return f'{v:.3f}' if m in ('cv', 'bunch', 'gap', 'loop_mean', 'loop_sd', 'dep_cover') else f'{v:+.2f}' if m == 'dep_mean' else f'{v:.2f}'


def write_md(summ, night_rows, route_rows, a, nights):
    NR = pd.DataFrame(night_rows)
    md = ['# 평가기 검증: 실제 N버스 위치 기록과 평가기 견주기', '',
          f'만든 때 {time.strftime("%Y-%m-%d %H:%M")}, `scripts/opt2/e4_validate.py`, 실측 밤 {len(nights)}개({nights[0]}~{nights[-1]}), '
          f'평가기 현행안 {a.seeds}벌씩(난수 {a.seed0}~), CV, 한 바퀴, 출발은 노선별 정류소 중앙값의 노선 중앙값, 몰림과 큰 틈(드문 일)은 정류소 평균의 노선 평균', '']
    for nt, s in summ.items():
        md += [f'## {nt}', '',
               f'맞춤 밤: {", ".join(n for n, _ in s["groups"]["맞춤 밤"]) or "-"}, 새 밤: {", ".join(n for n, _ in s["groups"]["새 밤"]) or "-"}, '
               f'평가기 출발 변동 한 밤 {s["sig"]:.2f}분, 현행 노선에 주는 잔여 변동분 {s["sig_b"]:.2f}분', '']
        head = ['지표', '실측 맞춤 밤', '실측 새 밤(밤마다 범위)'] + [f'평가기 k {k:g}(벌 사이 표준편차)' for k in s['sims']]
        md += ['| ' + ' | '.join(head) + ' |', '|' + '|'.join(['---'] * len(head)) + '|']
        sub = NR[NR.ntype == nt]
        for m, lab in METRICS:
            c = sub[sub.group == '맞춤 밤'][m]
            nn = sub[sub.group == '새 밤'][m]
            cells = [lab, fmt(c.mean() if len(c) else np.nan, m),
                     (fmt(nn.mean(), m) + (f' ({fmt(nn.min(), m)}~{fmt(nn.max(), m)})' if len(nn) > 1 else '')) if len(nn) else '-']
            for k, per in s['sims'].items():
                v = np.array([p[m] for p in per], float)
                cells.append(f'{fmt(np.nanmean(v), m)} (±{np.nanstd(v):.3f})')
            md.append('| ' + ' | '.join(cells) + ' |')
        md.append('')
    RR = pd.DataFrame(route_rows)
    md += ['## 노선별 배차 간격 CV와 몰림 비율 (실측 새 밤 평균 ↔ 평가기 k 0.25)', '']
    for nt in summ:
        md += [f'### {nt}', '', '| 노선 | CV 실측(새 밤) | CV 평가기 | 몰림 실측 | 몰림 평가기 | 한 바퀴 비율 실측 | 평가기 |', '|---|---|---|---|---|---|---|']
        o = RR[(RR.ntype == nt) & (RR.group == '새 밤')].groupby('route')[['cv', 'bunch', 'loop_mean']].mean()
        e = RR[(RR.ntype == nt) & (RR.src == '평가기 k0.25')].set_index('route')
        for rt in sorted(set(o.index) | set(e.index)):
            g = lambda df, c: (df.loc[rt, c] if rt in df.index and c in df.columns else np.nan)
            md.append(f'| {rt} | {fmt(g(o, "cv"), "cv")} | {fmt(g(e, "cv"), "cv")} | {fmt(g(o, "bunch"), "bunch")} | {fmt(g(e, "bunch"), "bunch")} | '
                      f'{fmt(g(o, "loop_mean"), "loop_mean")} | {fmt(g(e, "loop_mean"), "loop_mean")} |')
        md.append('')
    md += ['## 읽는 법과 한계', '',
           '- 실측 통과 시각은 노선마다 약 8분 간격으로 부른 차량 위치 사이를 선형으로 이은 값입니다. 짧은 간격과 몰림은 실제보다 덜 보이고, '
           '간격 CV도 조금 작게 나올 수 있습니다.',
           '- 평가기는 현행안(여러 밤 중앙값 시간표)에 출발 변동과 구간 변동을 줍니다. 실제 밤마다 달라지는 운행 수(빠진 운행)는 평가기에 없습니다.',
           '- 맞춤 밤은 구간 시간 보정(speed_factor), 출발 변동, k를 맞출 때 쓴 밤이라, 새 밤 값이 평가기와 가까운지가 검증입니다.',
           '- 한 바퀴는 실측, 평가기, 계획 모두 첫 정류소부터 닫는 구간 앞 마지막 정류소까지(N−1 구간). 회차 B 바로 앞 구간에는 '
           'N15, N26, N31, N61, N72, N75에서 10~16분(회차지 쉼)이 들어 있어, 닫는 구간을 넣으면 B 출발 바퀴만 3~6% 길어 보임.', '']
    open(os.path.join(L, '평가기검증_E4.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('->', os.path.join(L, '평가기검증_E4.md'))


if __name__ == '__main__':
    main()
