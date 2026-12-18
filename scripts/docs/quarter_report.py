# -*- coding: utf-8 -*-
"""분기 운영계획 보고서: 월 파이프라인(scripts/dl/monthly_pipeline.py)의 끝에서 부름
최근 3달 수요, 다음 달 예측, 시간표 조정안(수요 표본으로 본 강건 선택), 지표 추이 및 권고 → md + 그림 → docx 및 pdf

사용:
  python scripts/docs/quarter_report.py [--seed0 60] [--K 8] [--name 분기운영계획_시연] [--no-pdf] [--no-final] [--workers 3]
읽는 것: 04_실행파일_메모/결과메모/2단계_F5/(월파이프라인_*.md, eval_v6_*_nb<S>_k* 및 수요표본_nb<S>.json)
  02_가공데이터/딥러닝/예측/nn_pred_s<S>.npz 및 패널/panel_v1.npz, 결과메모/딥러닝/nn_pred_s<S>_지표.json 및 작업기록/*_f5_monthly_s<S>.log
  02_가공데이터/2단계_최적화_운행일/od_cm*.npz 및 scen_v6_*.json, 결과메모/2단계_최적화_운행일/card_eval_summary_plans.csv 및 final_pick_*.json
최종 안(final_pick의 첫 안)은 파이프라인 평가 목록(eval_v6 NAMES)에 없어 같은 수요 표본, 같은 난수 및 같은 설정으로 따로 평가함
  → 03_결과물/노선리포트/자료/분기_최종안평가_nb<S>.csv(있으면 다시 씀, --no-final이면 하지 않음, 일꾼 3으로 3분쯤)
결과: 03_결과물/노선리포트/<이름>.md, .docx 및 .pdf(기본 이름 분기운영계획_<파이프라인 날짜>), 그림은 그림/<이름>_*.png
"""
import argparse, datetime as dt, glob, json, os, re, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route_report as rr   # noqa: E402  (그림, 글꼴 및 경로 도우미를 같이 씀)

ROOT, D, L, OUT, FIG, DAT = rr.ROOT, rr.D, rr.L, rr.OUT, rr.FIG, rr.DAT
LOGS = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_F5')
DL = os.path.join(ROOT, '02_가공데이터', '딥러닝')
RES = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '딥러닝')
JOBLOG = os.path.join(RES, '작업기록')
NTS = ((0, '평일'), (1, '휴일전날'))
INK, MUTE, C1, C2, BASEC = rr.INK, rr.MUTE, rr.C1, rr.C2, rr.BASEC
NA = rr.NA
NAME_KO = {'base': '현행', 'tt': '시간표만(tt)', 'fixed': '고정 간격(fixed)', 'goal': '목표 우선(goal)',
           'goal_nopre': '목표 우선(첫차 전 폭 0분)', 'goal_lead10': '목표 우선(첫차 전 폭 10분)', 'goal_ext': '증편 약 +200시간/밤(목표 우선 확장, goal_ext)',
           'add20': '증편 +20시간/밤', 'add40': '증편 +40시간/밤', 'add80': '증편 +80시간/밤', 'add120': '증편 +120시간/밤', 'add160': '증편 +160시간/밤'}   # 콘솔 이름과 같게


# ---------------- 최종 안 평가(eval_v6와 같은 셈) ----------------
def _f5_init():
    os.environ['OPT2_DATA'] = D
    os.environ['OPT2_LOGS'] = LOGS
    sys.path.insert(0, os.path.join(ROOT, 'scripts', 'opt2'))


def _f5_task(a):
    nt, plan, sfx, seeds = a
    os.environ['OPT2_ODSFX'] = sfx
    import eval_v6, sim
    net = sim.Net(nt, speed=True)
    base = eval_v6.load(f'scen_v6_base_{nt}')
    scen = eval_v6.load(f'scen_v6_{plan}_{nt}')
    sig, sig_base = eval_v6.dep_sigma(nt)
    dm = eval_v6.dep_map(scen, base, sig, sig_base)
    T, Pr = eval_v6.run(net, scen, list(seeds), 0.25, sig, base, dm, 30.0)
    tot = T.mean(numeric_only=True)
    per = Pr.groupby('route')[['mean_wait', 'p_wait_gt20', 'passed_by_full', 'stranded']].mean()
    rows = [{'nt': nt, 'plan': plan, 'sample': sfx, 'route': '망 전체', **{c: float(tot[c]) for c in eval_v6.COLS}}]
    rows += [{'nt': nt, 'plan': plan, 'sample': sfx, 'route': r, **{c: float(v[c]) for c in per.columns}} for r, v in per.iterrows()]
    return rows


def final_eval(S, K, plans, workers, redo):
    os.makedirs(DAT, exist_ok=True)
    p = os.path.join(DAT, f'분기_최종안평가_nb{S}.csv')
    want = {(nt, plans[nt], f'_nb{S}_k{k}') for _, nt in NTS for k in range(K)} | {(NTS[0][1], 'base', f'_nb{S}_k0')}
    if os.path.exists(p) and not redo:
        c = pd.read_csv(p, encoding='utf-8-sig', float_precision='round_trip')
        if set(zip(c['nt'], c['plan'], c['sample'])) >= want:
            return c, p
    _f5_init()
    tasks = sorted((nt, pl, sfx, range(1000, 1040)) for nt, pl, sfx in want)
    t0 = time.time()
    print(f'[최종 안 평가] 수요 표본 {len(tasks)}벌 × 난수 40, 일꾼 {workers}', flush=True)
    if workers > 1:
        import multiprocessing as mp
        with mp.get_context('spawn').Pool(workers, initializer=_f5_init) as pool:
            out = pool.map(_f5_task, tasks)
    else:
        out = [_f5_task(a) for a in tasks]
    c = pd.DataFrame([r for rows in out for r in rows])
    c['made'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
    c.to_csv(p, index=False, encoding='utf-8-sig')
    print(f'[최종 안 평가] {time.time() - t0:.0f}초 → {rr.rel(p)}', flush=True)
    return c, p


# ---------------- 자료 ----------------
def pipeline_runs(S):
    """끝까지 돈(종료 코드 0) 월 파이프라인 실행 기록: 가장 늦은 것"""
    out = None
    tried = sorted(glob.glob(os.path.join(JOBLOG, f'*_f5_monthly_s{S}.log')))
    for f in tried:
        t = open(f, encoding='utf-8', errors='replace').read()
        m0 = re.search(r'^# (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) 시작', t, re.M)
        m1 = re.search(r'^# (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) 끝 · 종료 코드 (\d+) · ([\d.]+)분', t, re.M)
        rec = {'file': f, 'start': m0.group(1) if m0 else None, 'end': m1.group(1) if m1 else None,
               'code': int(m1.group(2)) if m1 else None, 'min': float(m1.group(3)) if m1 else None, 'steps': re.findall(r'\] 실행 (\S+)', t)}
        if rec['code'] == 0:
            out = rec
    return out, tried


def split_ends():
    t = open(os.path.join(ROOT, 'scripts', 'dl', 'dl_data.py'), encoding='utf-8').read()
    # dl_data.py는 환경 변수 기본값으로 적음: TRAIN_END = int(os.environ.get('DL_TRAIN_END', '20260831'))
    a = re.search(r"^TRAIN_END = int\(os\.environ\.get\('DL_TRAIN_END', '(\d{8})'\)\)", t, re.M)
    b = re.search(r"^VALID_END = int\(os\.environ\.get\('DL_VALID_END', '(\d{8})'\)\)", t, re.M)
    return int(os.environ.get('DL_TRAIN_END', a.group(1))), int(os.environ.get('DL_VALID_END', b.group(1)))


def ymd(d):
    d = str(d)
    return f'{d[:4]}-{d[4:6]}-{d[6:]}'


def mshift(m, k):
    y, mm = divmod(m // 100 * 12 + m % 100 - 1 + k, 12)
    return y * 100 + mm + 1


def demand(S):
    """TOPIS 패널: 앞선 3달, 시험 달(검증 끝 다음 첫 달) 실제 및 예측, 지난 두 해 같은 때 변화(시험 달 ÷ 앞선 3달)"""
    z = np.load(os.path.join(DL, '패널', 'panel_v1.npz'))
    meta = json.load(open(os.path.join(DL, '패널', 'panel_v1_meta.json'), encoding='utf-8'))
    Y, ok, nights, ntype, nr = z['Y'], z['ok'], z['nights'].astype(np.int64), z['ntype'], z['node_route']
    mu = np.load(os.path.join(DL, '예측', f'nn_pred_s{S}.npz'))['mu']
    routes = meta['routes']
    month = nights // 100
    te, ve = split_ends()
    test = np.where(ok & (nights > ve) & np.isfinite(mu).any(axis=(1, 2)))[0]
    tm = int(month[test].min())
    test = test[month[test] == tm]
    prev = [mshift(tm, -3), mshift(tm, -2), mshift(tm, -1)]
    yrs = [y for y in (1, 2) if (ok & (month == mshift(tm, -12 * y))).any()]
    allm = slice(None)

    def avg(ms, t, sel):
        idx = np.where(ok & np.isin(month, ms) & (ntype == t))[0]
        return np.nansum(Y[idx][:, sel], axis=(1, 2)).mean() if len(idx) else np.nan

    def season(t, sel):
        return {mshift(tm, -12 * y) // 100: avg([mshift(tm, -12 * y)], t, sel) / avg([mshift(p, -12 * y) for p in prev], t, sel) - 1 for y in yrs}

    rows, netr = [], {}
    for t, nt in NTS:
        pidx = np.where(ok & np.isin(month, prev) & (ntype == t))[0]
        tst = test[ntype[test] == t]
        A_all, F_all = np.zeros(len(tst)), np.zeros(len(tst))
        for ri, rt in enumerate(routes):
            m = nr == ri
            yp = np.nansum(Y[pidx][:, m], axis=(1, 2))
            yt, ft = Y[tst][:, m], mu[tst][:, m]
            msk = np.isfinite(yt) & np.isfinite(ft)
            a = np.where(msk, yt, 0).sum(axis=(1, 2)); f = np.where(msk, ft, 0).sum(axis=(1, 2))
            A_all += a; F_all += f
            sz = season(t, m)
            rows.append({'nt': nt, 'route': rt, 'prev': yp.mean(), 'act': a.mean(), 'fc': f.mean(), 'mape': np.mean(np.abs(f - a) / a),
                         'bias': f.sum() / a.sum() - 1, 'norm': np.mean(list(sz.values())) if sz else np.nan})
        sz = season(t, allm)
        netr[nt] = {'prev': avg(prev, t, allm), 'act': A_all.mean(), 'fc': F_all.mean(), 'n_prev': len(pidx), 'n_test': len(tst),
                    'by_month': {mm: avg([mm], t, allm) for mm in prev}, 'season': sz, 'norm': np.mean(list(sz.values())) if sz else np.nan}
    dm = pd.DataFrame(rows)
    dm['chg'] = dm['fc'] / dm['prev'] - 1
    for _, nt in NTS:
        n = netr[nt]
        n['chg'] = n['fc'] / n['prev'] - 1
        n['adj'] = n['chg'] - n['norm']
        q = dm['nt'] == nt
        dm.loc[q, 'adj'] = dm.loc[q, 'chg'] - dm.loc[q, 'norm']
        dm.loc[q, 'rel'] = dm.loc[q, 'adj'] - n['adj']
    tr = (int(nights[test].min()), int(nights[test].max())) if len(test) else (None, None)
    lab = {'tm': tm, 'prev': prev, 'P': f'{prev[0] % 100}~{prev[-1] % 100}월', 'T': f'{tm % 100}월', 'te': te, 've': ve}
    return dm, netr, tr, meta.get('made'), lab


def f5_tables(S, K, fe, plans):
    """파이프라인 평가(eval_v6 csv)와 최종 안 평가를 표본마다 모음 → {nt: {안: (운행 시간 목록, 평균 대기 목록)}}, 노선별"""
    W, Rt = {}, {}
    for _, nt in NTS:
        W[nt] = {}
        Rt[nt] = {}
        for k in range(K):
            f = os.path.join(LOGS, f'eval_v6_{nt}_k0.25_nb{S}_k{k}.csv')
            fr = os.path.join(LOGS, f'eval_v6_routes_{nt}_k0.25_nb{S}_k{k}.csv')
            if not os.path.exists(f):
                continue
            M = pd.read_csv(f, index_col=0, encoding='utf-8-sig', float_precision='round_trip')
            for nm in M.columns:
                W[nt].setdefault(nm, {'h': [], 'w': [], 'p20': [], 'st': []})
                W[nt][nm]['h'].append(float(M.loc['bus_hours', nm])); W[nt][nm]['w'].append(float(M.loc['mean_wait', nm]))
                W[nt][nm]['p20'].append(float(M.loc['p_wait_gt20', nm])); W[nt][nm]['st'].append(float(M.loc['stranded', nm]))
            if os.path.exists(fr):
                E = pd.read_csv(fr, index_col=0, encoding='utf-8-sig', float_precision='round_trip')
                for nm, g in E.groupby(level=0):
                    Rt[nt].setdefault(nm, []).append(g.set_index('route')['mean_wait'])
            if fe is not None:
                q = fe[(fe['nt'] == nt) & (fe['plan'] == plans[nt]) & (fe['sample'] == f'_nb{S}_k{k}')]
                if len(q):
                    tot = q[q['route'] == '망 전체'].iloc[0]
                    nm = 'final'
                    W[nt].setdefault(nm, {'h': [], 'w': [], 'p20': [], 'st': []})
                    W[nt][nm]['h'].append(float(tot['bus_hours'])); W[nt][nm]['w'].append(float(tot['mean_wait']))
                    W[nt][nm]['p20'].append(float(tot['p_wait_gt20'])); W[nt][nm]['st'].append(float(tot['stranded']))
                    Rt[nt].setdefault(nm, []).append(q[q['route'] != '망 전체'].set_index('route')['mean_wait'].astype(float))
    return W, Rt


def stat(W, nt):
    b = np.array(W[nt]['base']['w'])
    out = {}
    for nm, v in W[nt].items():
        w = np.array(v['w'])
        s = np.sort(w)[::-1]
        cv = s[:max(1, int(np.ceil(len(s) * 0.25)))].mean()
        d = w - b if len(w) == len(b) else np.full_like(w, np.nan)
        out[nm] = {'h': np.mean(v['h']), 'w': w.mean(), 'max': w.max(), 'cvar': cv, 'd': np.nanmean(d), 'worse': int(np.nansum(d > 0)), 'n': len(w),
                   'p20': np.mean(v['p20']), 'st': np.mean(v['st'])}
    return out


def runs_of(nt, plan):
    s, _ = rr.load_scen(nt, plan)
    return {rt: len(v) for rt, v in s.items()} if s else {}


# ---------------- 그림 ----------------
def fig_fc(dm, lb, path):
    plt = rr.plt_setup()
    fig, axs = plt.subplots(1, 2, figsize=(7.5, 4.2), dpi=200, sharey=True)
    for a, (_, nt) in zip(axs, NTS):
        g = dm[dm['nt'] == nt].sort_values('prev')
        y = np.arange(len(g))
        a.hlines(y, g[['prev', 'act', 'fc']].min(axis=1), g[['prev', 'act', 'fc']].max(axis=1), color='#d9d9d9', lw=1.0, zorder=1)
        a.scatter(g['prev'], y, s=26, color=BASEC, edgecolor='white', lw=0.6, zorder=2, label=f'{lb["P"]} 평균')
        a.scatter(g['act'], y, s=30, color=C1, edgecolor='white', lw=0.6, zorder=3, label=f'{lb["T"]} 실제')
        a.scatter(g['fc'], y, s=30, marker='D', color=C2, edgecolor='white', lw=0.6, zorder=4, label=f'{lb["T"]} 예측')
        a.set_yticks(y, g['route'])
        a.set_title(f'{nt} 밤', fontsize=9.5, color=INK, loc='left')
        a.set_xlabel('밤 승차(명)', color=INK)
        rr.tidy(a); a.grid(axis='x', color=rr.GRID, lw=0.6); a.grid(axis='y', visible=False)
    axs[0].legend(frameon=False, fontsize=8, loc='lower right')
    fig.suptitle(f'노선별 밤 승차: {lb["P"]} 평균, {lb["T"]} 실제, {lb["T"]} 예측(TOPIS 패널, 수요 신경망 앙상블)', fontsize=10, color=INK, x=0.01, ha='left')
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def fig_trend(months, net, ce, path):
    plt = rr.plt_setup()
    fig, axs = plt.subplots(2, 1, figsize=(7.5, 4.6), dpi=200, sharex=True)
    x = np.arange(len(months))
    for i, (_, nt) in enumerate(NTS):
        y = [net[(m, nt)] for m in months]
        axs[0].plot(x, y, color=(C1, C2)[i], lw=1.6, marker='o', ms=3.5, mec='white', mew=0.8, label=f'{nt} 밤')
        axs[0].text(x[-1] + 0.4, y[-1], nt, fontsize=8, color=INK, va='center')
        q = ce[(ce['nt'] == nt) & (ce['k'] == 0.25)]
        q = q.set_index(q['key'].astype(str))
        v = [q.loc[m, 'pct_f1'] if m in q.index else np.nan for m in months]
        axs[1].plot(x, v, color=(C1, C2)[i], lw=1.6, marker='o', ms=3.5, mec='white', mew=0.8, label=f'{nt} 밤')
    axs[0].set_ylabel('밤 승차(명)', color=INK)
    axs[0].set_title('망 전체 달별 밤 승차(국토부 교통카드, 14개 노선)', fontsize=10, color=INK, loc='left')
    axs[0].legend(frameon=False, fontsize=8, loc='upper left', ncol=2)
    axs[1].axhline(0, color=MUTE, lw=0.8)
    axs[1].set_ylabel('J 차이(%)', color=INK)
    axs[1].set_title('최종 안의 승객 기다림 비용 J 차이(현행 대비, 정밀 평가 달마다 1,000밤, 아래 = 줄어듦)', fontsize=9, color=INK, loc='left')
    axs[1].legend(frameon=False, fontsize=8, loc='upper left', ncol=2)
    for a in axs:
        rr.tidy(a)
    axs[1].set_xticks(x[::2], [f'{m[2:4]}.{m[4:]}' for m in months[::2]])
    axs[1].set_xlim(-0.6, len(months) - 0.2)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


# ---------------- 보고서 ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed0', type=int, default=60)
    ap.add_argument('--K', type=int, default=8)
    ap.add_argument('--name')
    ap.add_argument('--no-pdf', action='store_true')
    ap.add_argument('--no-final', action='store_true')
    ap.add_argument('--redo', action='store_true', help='최종 안 평가를 새로 돌림')
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--pdf-tries', type=int, default=3, help='PDF 만들기 시도 횟수(파이프라인에서는 1)')
    a_ = ap.parse_args()
    S, K = a_.seed0, a_.K
    src = rr.Src()

    mds = sorted(glob.glob(os.path.join(LOGS, '월파이프라인_*.md')))
    if not mds:
        sys.exit(f'[ERROR] 월 파이프라인 보고가 없음: {rr.rel(LOGS)}/월파이프라인_*.md. monthly_pipeline.py를 먼저 끝까지 돌림')
    pmd = mds[-1]
    ptag = re.search(r'월파이프라인_(\d{8})_(\d{4})', pmd)
    name = a_.name or f'분기운영계획_{ptag.group(1)}'
    src.add('월 파이프라인 보고(강건 선택)', pmd)
    run, tried = pipeline_runs(S)
    if run:
        src.add('월 파이프라인 실행 기록', run['file'])

    plans, plan_src = rr.final_plans()
    fe, pfe = (None, None)
    if not a_.no_final:
        fe, pfe = final_eval(S, K, plans, a_.workers, a_.redo)
        src.add('최종 안을 수요 표본으로 평가(이 보고서가 셈)', pfe)
    for nt in plans:
        src.add('최종 안 고르기', plan_src[nt])
    W, Rt = f5_tables(S, K, fe, plans)
    src.add('안별, 노선별 평가(파이프라인 3단계)', os.path.join(LOGS, f'eval_v6_평일_k0.25_nb{S}_k0.csv'),
            os.path.join(LOGS, f'eval_v6_routes_평일_k0.25_nb{S}_k0.csv'))
    meta = json.load(open(os.path.join(LOGS, f'수요표본_nb{S}.json'), encoding='utf-8'))
    src.add('수요 표본(밤, 승차 합)', os.path.join(LOGS, f'수요표본_nb{S}.json'))
    mt = json.load(open(os.path.join(RES, f'nn_pred_s{S}_지표.json'), encoding='utf-8'))
    src.add('수요 신경망 앙상블 지표', os.path.join(RES, f'nn_pred_s{S}_지표.json'))
    dm, netr, trange, pmade, lb = demand(S)
    P, T = lb['P'], lb['T']
    src.add(f'앞선 3달, {T} 실제, 지난 두 해 같은 때 승차(TOPIS 패널)', os.path.join(DL, '패널', 'panel_v1.npz'))
    src.add(f'{T} 예측 승차(앙상블 평균 μ)', os.path.join(DL, '예측', f'nn_pred_s{S}.npz'))
    src.add('학습 및 검증 기간', os.path.join(ROOT, 'scripts', 'dl', 'dl_data.py'))
    months = rr.card_months()
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    rts = sorted(R)
    net = {(m, nt): sum(rr.lam_sum(f'_cm{m}', nt, rts).values()) for m in months for _, nt in NTS}
    src.add('달별 밤 승차(국토부 교통카드)', os.path.join(D, f'od_cm{months[0]}_평일.npz'), os.path.join(D, f'od_cm{months[-1]}_휴일전날.npz'))
    p_ce = os.path.join(L, 'card_eval_summary_plans.csv')
    ce = pd.read_csv(p_ce, encoding='utf-8-sig', float_precision='round_trip')
    src.add('달별 최종 안 효과(정밀 평가)', p_ce)
    fo = json.load(open(rr.P_FARE, encoding='utf-8'))
    src.add('운행비와 요금 수입(목표 우선 확장 등 레버)', rr.P_FARE)

    st = {nt: stat(W, nt) for _, nt in NTS}
    pick = {}
    for _, nt in NTS:
        s = st[nt]; h0 = s['base']['h']
        same = [nm for nm in s if abs(s[nm]['h'] - h0) <= 0.01 * h0]
        goal = [nm for nm in s if nm.startswith('goal')]
        pick[nt] = {'same': min(same, key=lambda nm: s[nm]['cvar']) if same else None, 'goal': min(goal, key=lambda nm: s[nm]['cvar']) if goal else None,
                    'same_all': same}

    os.makedirs(FIG, exist_ok=True)
    f_fc = os.path.join(FIG, f'{name}_예측.png'); f_tr = os.path.join(FIG, f'{name}_추이.png')
    fig_fc(dm, lb, f_fc)
    fig_trend(months, net, ce, f_tr)

    def lab(nm, nt):
        return f'최종 안({plans[nt]})' if nm == 'final' else NAME_KO.get(nm, nm)

    now = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
    w = []
    a = w.append
    a('---')
    a('title: "분기 운영계획 보고서' + ('(시연)' if '시연' in name else '') + '"')
    a(f'subtitle: "올빼미랩, 월 재학습 파이프라인 결과로 만든 다음 분기 N버스 운영안, 기준 {lb["prev"][0] // 100}년 {P} 실적과 {T} 예측"')
    a(f'date: "{now[:10]}(월 파이프라인 실행 {run["start"][:10] if run else NA})"')
    a('---')
    a('')
    # 1. 한눈에
    e_te = next(v for k, v in mt['신경망 앙상블'].items() if k.startswith('시험'))
    a('## 1. 한눈에 보기')
    a('')
    a('| 항목 | 평일 밤 | 휴일전날 밤 |'); a('|---|---|---|')
    a(f'| 최근 3달({P}) 밤 승차 | ' + ' | '.join(f'{netr[nt]["prev"]:,.0f}명' for _, nt in NTS) + ' |')
    a(f'| {T} 실제 / 예측 | ' + ' | '.join(f'{netr[nt]["act"]:,.0f} / {netr[nt]["fc"]:,.0f}명' for _, nt in NTS) + ' |')
    a(f'| {T} 예측 ÷ {P}(지난 두 해 같은 때) | ' + ' | '.join(f'{rr.z0(netr[nt]["chg"] * 100, 1):+.1f}%({rr.z0(netr[nt]["norm"] * 100, 1):+.1f}%)' for _, nt in NTS) + ' |')
    a('| 권고 시간표(같은 운행 시간 강건 선택) | ' + ' | '.join(lab(pick[nt]['same'], nt).replace(f'({plans[nt]})', '') for _, nt in NTS) + ' |')
    a('| 권고 시간표 평균 대기(표본 8개 평균, 현행 대비) | ' + ' | '.join(
        f'{st[nt][pick[nt]["same"]]["w"]:.2f}분({rr.z0(st[nt][pick[nt]["same"]]["d"], 3):+.3f})' for _, nt in NTS) + ' |')
    a('| 현행보다 나빠진 수요 표본 | ' + ' | '.join(f'{st[nt][pick[nt]["same"]]["worse"]}/{st[nt][pick[nt]["same"]]["n"]}' for _, nt in NTS) + ' |')
    a('')
    a(f'- 수요 예측({T} 시험 밤): 노선-밤 합 오차 {e_te["route_night_MAPE%"]:.1f}%, 망-시간 합 오차 {e_te["net_hour_MAPE%"]:.1f}%, '
      f'합 치우침 {rr.z0(e_te["total_bias%"], 1):+.1f}%, 80% 예측 구간에 든 몫 {e_te["80%구간_포함률"] * 100:.1f}%.')
    a('- 권고: 운행 수는 그대로 두고 최종 시간표 안 적용, 예산이 생기면 증편 약 +200시간/밤(목표 우선 확장)을 단계적으로 검토(5절).')
    a('- 이 보고서는 월 파이프라인(재학습 → 수요 표본 → 평가 → 강건 선택)이 끝나면 함께 만들어짐.')
    a('')
    # 2. 수요
    a(f'## 2. 최근 3달 수요와 {T} 예측')
    a('')
    a('### 2.1 망 전체(TOPIS 패널, 14개 노선 밤 승차)')
    a('')
    a('| 기간 | 평일 밤 | 휴일전날 밤 |'); a('|---|---|---|')
    for mm in lb['prev']:
        a(f'| {str(mm)[:4]}-{str(mm)[4:]} | ' + ' | '.join(f'{netr[nt]["by_month"][mm]:,.0f}' for _, nt in NTS) + ' |')
    a(f'| 3달 평균 | ' + ' | '.join(f'{netr[nt]["prev"]:,.0f}({netr[nt]["n_prev"]}밤)' for _, nt in NTS) + ' |')
    a(f'| {T} 실제 | ' + ' | '.join(f'{netr[nt]["act"]:,.0f}({netr[nt]["n_test"]}밤)' for _, nt in NTS) + ' |')
    a(f'| {T} 예측(실제 대비) | ' + ' | '.join(f'{netr[nt]["fc"]:,.0f}({rr.z0((netr[nt]["fc"] / netr[nt]["act"] - 1) * 100, 1):+.1f}%)' for _, nt in NTS) + ' |')
    a(f'| {T} 예측 ÷ {P} 평균 | ' + ' | '.join(f'{rr.z0(netr[nt]["chg"] * 100, 1):+.1f}%' for _, nt in NTS) + ' |')
    a(f'| 지난 두 해 같은 때({T} ÷ {P}) | ' + ' | '.join(', '.join(f'{y}년 {rr.z0(v * 100, 1):+.1f}%' for y, v in netr[nt]['season'].items()) for _, nt in NTS) + ' |')
    a('')
    a(f'- {T} 시험 밤: {ymd(trange[0])} ~ {ymd(trange[1])}. 예측은 학습과 검증에 쓰지 않은 밤(학습 ~{ymd(lb["te"])}, 검증 ~{ymd(lb["ve"])}). 패널은 {pmade} 만든 자료.')
    a(f'- 지난 두 해 같은 때 = 그해 {T} 밤 평균 ÷ 그해 {P} 밤 평균 − 1(TOPIS 패널). 해마다 되풀이되는 계절 몫을 가늠하는 기준.')
    try:   # 노선별 분석 리포트의 '밤 승차(TOPIS 8~10월 평균)'는 다른 표(stop_hour)로 셈: 값이 조금 다른 까닭을 적음
        _sh = pd.read_parquet(os.path.join(rr.D, 'stop_hour.parquet'))
        _n, _b = _sh.groupby('ntype')['nights'].max().to_dict(), _sh.groupby('ntype')['board'].sum().to_dict()
        a('- 노선별 분석 리포트의 \'밤 승차(TOPIS 8~10월 평균)\'는 정류소 및 시각별 표(stop_hour)로 셈: ' + ', '.join(f'{nt} {_b[nt]:,.0f}명({_n[nt]}밤)' for _, nt in NTS if nt in _b)
          + '. 밤 수와 세는 단위가 이 표(TOPIS 패널)와 달라 값이 조금 다름.')
    except Exception as e_:
        print('[경고] stop_hour 비교 줄 못 씀:', e_)
    a('')
    a('### 2.2 노선별')
    a('')
    a(f'![노선별 예측]({rr.figref(f_fc)}){{width=16cm}}')
    a('')
    for _, nt in NTS:
        g = dm[dm['nt'] == nt].sort_values('route')
        a(f'{nt} 밤:')
        a('')
        a(f'| 노선 | {P} 평균 | {T} 실제 | {T} 예측 | 노선-밤 오차 | 예측 ÷ {P} | 지난 두 해 같은 때 |'); a('|---|---|---|---|---|---|---|')
        for _, r in g.iterrows():
            a(f'| {r["route"]} | {r["prev"]:,.0f} | {r["act"]:,.0f} | {r["fc"]:,.0f} | {r["mape"] * 100:.1f}% | {rr.z0(r["chg"] * 100, 1):+.1f}% | {rr.z0(r["norm"] * 100, 1):+.1f}% |')
        a('')
    a('- 노선-밤 오차 = 밤마다 |예측 합 − 실제 합| ÷ 실제 합의 평균. 실제와 예측 모두 값이 있는 정류소 및 시각만 더함.')
    a('')
    a('### 2.3 수요 신경망 앙상블 지표')
    a('')
    a('| 구간 | 칸 수 | MAE | 노선-밤 합 오차 | 망-시간 합 오차 | 합 치우침 | 80% 구간 포함 | 음이항 NLL |'); a('|---|---|---|---|---|---|---|---|')
    for sp in [k for k in mt['신경망 앙상블'] if k.startswith('검증')] + [k for k in mt['신경망 앙상블'] if k.startswith('시험')]:
        r = mt['신경망 앙상블'][sp]
        a(f'| {sp} | {r["cells"]:,} | {r["MAE"]:.3f} | {r["route_night_MAPE%"]:.1f}% | {r["net_hour_MAPE%"]:.1f}% | {rr.z0(r["total_bias%"], 1):+.1f}% | '
          f'{r["80%구간_포함률"] * 100:.1f}% | {r["NB_NLL"]:.4f} |')
    a('')
    a(f'- 씨앗 {mt["seed0"]}~{mt["seed0"] + mt["seeds"] - 1} 다섯 개 평균(앙상블). 씨앗별 검증 NLL ' + ', '.join(f'{v:.4f}' for v in mt['씨앗별 검증 NLL']) + '.')
    a('')
    # 3. 시간표 조정안
    a('## 3. 시간표 조정안(수요 표본으로 본 강건 선택)')
    a('')
    a(f'- {T} 시험 밤 가운데 밤 유형마다 {K}개를 골라 노드 및 시각별 승차를 음이항(예측 μ, α)에서 뽑은 수요 표본에 각 안을 평가(간이 평가기, 40벌, k 0.25).')
    a('- CVaR = 표본 가운데 나쁜 쪽 25% 평균 대기. 강건 선택 = 같은 묶음 안에서 CVaR이 가장 작은 안.')
    if fe is not None:
        a('- 최종 안은 파이프라인 평가 목록에 없어 이 보고서가 같은 표본, 같은 난수, 같은 설정으로 평가함. 재현 확인: '
          + chk_line(fe, W, S) + '.')
    a('')
    for _, nt in NTS:
        s = st[nt]
        smp = [v for k, v in meta.items() if k.startswith(nt)]
        a(f'### 3.{1 if nt == "평일" else 2} {nt} 밤')
        a('')
        a(f'수요 표본 {len(smp)}개: 승차 합 {min(v["board"] for v in smp):,.0f} ~ {max(v["board"] for v in smp):,.0f}명'
          f'(예측 평균 μ {min(v["board_mu"] for v in smp):,.0f} ~ {max(v["board_mu"] for v in smp):,.0f}명).')
        a('')
        a('| 안 | 운행(버스×시간) | 평균 대기(분) | 가장 나쁨 | CVaR 25% | 현행 대비 | 나빠진 표본 |'); a('|---|---|---|---|---|---|---|')
        order = ['base', 'tt', 'fixed', 'final', 'add20', 'add40', 'add80', 'add120', 'add160', 'goal', 'goal_nopre', 'goal_lead10', 'goal_ext']
        for nm in [x for x in order if x in s] + [x for x in s if x not in order]:
            v = s[nm]
            mark = ' (강건 선택)' if nm in (pick[nt]['same'], pick[nt]['goal']) else ''
            a(f'| {lab(nm, nt).replace(f"({plans[nt]})", "")}{mark} | {v["h"]:.1f} | {v["w"]:.3f} | {v["max"]:.3f} | {v["cvar"]:.3f} | {rr.z0(v["d"], 3):+.3f} | {v["worse"]}/{v["n"]} |')
        a('')
    a('### 3.3 노선별 조정안(권고 시간표)')
    a('')
    for _, nt in NTS:
        pk = pick[nt]['same']
        if pk not in Rt[nt] or 'base' not in Rt[nt]:
            a(f'- {nt}: 노선별 값 {NA}.'); continue
        b = pd.concat(Rt[nt]['base'], axis=1); p = pd.concat(Rt[nt][pk], axis=1).reindex(b.index)
        d = p.values - b.values
        rb, rp = runs_of(nt, 'base'), runs_of(nt, plans[nt] if pk == 'final' else pk)
        a(f'{nt} 밤(권고 {lab(pk, nt).replace(f"({plans[nt]})", "")}):')
        a('')
        a('| 노선 | 운행(현행 → 안) | 평균 대기 현행 → 안(분) | 차이 | 0.1분 넘게 나빠진 표본 |'); a('|---|---|---|---|---|')
        for i, rt in enumerate(b.index):
            a(f'| {rt} | {rb.get(rt, NA)} → {rp.get(rt, NA)} | {b.loc[rt].mean():.2f} → {p.loc[rt].mean():.2f} | {rr.z0(d[i].mean(), 3):+.3f} | {int((d[i] > 0.1).sum())}/{d.shape[1]} |')
        a('')
    # 4. 추이
    a('## 4. 지표 추이(24달)')
    a('')
    a(f'![지표 추이]({rr.figref(f_tr)}){{width=16cm}}')
    a('')
    a('| 3달 묶음 | 평일 밤 승차 | 휴일전날 밤 승차 | 최종 안 J 차이(평일) | 최종 안 J 차이(휴일전날) |'); a('|---|---|---|---|---|')
    blocks = [months[i:i + 3] for i in range(len(months) % 3, len(months), 3)]
    for bl in blocks:
        cells = [f'{np.mean([net[(m, nt)] for m in bl]):,.0f}' for _, nt in NTS]
        for _, nt in NTS:
            q = ce[(ce['nt'] == nt) & (ce['k'] == 0.25) & (ce['key'].astype(str).isin(bl))]
            cells.append(f'{rr.z0(q["pct_f1"].mean(), 2):+.2f}%' if len(q) else '-')
        a(f'| {bl[0][:4]}-{bl[0][4:]} ~ {bl[-1][:4]}-{bl[-1][4:]} | ' + ' | '.join(cells) + ' |')
    a('')
    a('- 밤 승차: 국토부 교통카드, 운행일 규칙의 밤 평균(14개 노선 정류소에 맞춘 승차). J 차이: 최종 안 − 현행, 정밀 평가(갈아타기 포함) 달마다 1,000밤, k 0.25.')
    a('')
    # 5. 권고
    a('## 5. 다음 분기 운영안(권고)')
    a('')
    rows = []
    for _, nt in NTS:
        pk = pick[nt]['same']; v = st[nt][pk]
        rows.append(('시간표', f'{nt}: {lab(pk, nt).replace(f"({plans[nt]})", "")}, 평균 대기 {rr.z0(v["d"], 3):+.3f}분, 나빠진 표본 {v["worse"]}/{v["n"]}',
                     '운행 수 그대로 두고 적용' if v['worse'] == 0 and v['d'] < 0 else '현행 유지, 다음 달 다시 봄'))
    gx = [r for r in fo['rows'] if r['id'] == 'goal_ext']
    for _, nt in NTS:
        pg = pick[nt]['goal']
        if pg:
            v = st[nt][pg]
            rows.append(('증회', f'{nt}: {lab(pg, nt)}, 평균 대기 {rr.z0(v["d"], 3):+.3f}분, 운행 시간 {rr.z0(v["h"] - st[nt]["base"]["h"], 0):+.0f} 버스×시간',
                         '예산이 생기면 단계적으로(운행비는 아래 줄)'))
    if gx:
        g = gx[0]
        rows.append(('증회 비용', f'증편 약 +200시간/밤(목표 우선 확장, 하룻밤 가운데 값, 법정 휴식 반영): 차량 +{g["veh"]:.0f}대, 늘어난 운행비 {g["cost"]["mid"] / 1e4:,.0f}만 원, '
                                  f'늘어난 승차 {g["ride"]["mid"]:,.0f}건, 요금 수입 {g["rev"]["mid"] / 1e4:,.0f}만 원',
                     f'회수율 {g["recovery"]["mid"] * 100:.0f}%, 시 부담 {g["net"]["mid"] / 1e4:,.0f}만 원/밤: 재정 확인 뒤 결정'))
    for _, nt in NTS:
        n = netr[nt]
        txt = f'{T} 예측 ÷ {P} {rr.z0(n["chg"] * 100, 1):+.1f}%, 지난 두 해 같은 때 {rr.z0(n["norm"] * 100, 1):+.1f}% → 차이 {rr.z0(n["adj"] * 100, 1):+.1f}%p'
        if abs(round(n['adj'] * 100, 1)) > 5:
            rows.append((f'수요 계절 비교({nt})', txt, ('평소 계절보다 약함' if n['adj'] < 0 else '평소 계절보다 강함') + ': 다음 달 실적으로 확인 뒤 배차 조정 판단'))
        else:
            rows.append((f'수요 계절 비교({nt})', txt, '평소 계절 범위: 지금 배차 유지'))
    odd = dm[(dm['rel'] * 100).round(1).abs() > 5]
    rows.append(('노선 점검', ', '.join(f'{r["route"]}({r["nt"]} {rr.z0(r["rel"] * 100, 1):+.1f}%p)' for _, r in odd.iterrows()) or '없음',
                 '계절 보정 변화가 망 전체와 5%p 넘게 다름: 크면 혼잡과 만차 통과, 작으면 배차 조정 점검'))
    bad = dm[(dm['mape'] * 100).round(1) > 8]
    rows.append(('예측 점검', ', '.join(f'{r["route"]}({r["nt"]} {r["mape"] * 100:.0f}%)' for _, r in bad.iterrows()) or '없음',
                 '노선-밤 오차 8% 넘음: 다음 재학습 때 원인 확인'))
    a('| 항목 | 근거 | 권고 |'); a('|---|---|---|')
    for r in rows:
        a(f'| {r[0]} | {r[1]} | {r[2]} |')
    a('')
    a('- 권고 규칙: 시간표 = 같은 운행 시간 묶음의 강건 선택이 현행보다 평균이 작고 나빠진 표본이 없으면 적용, 증회 = 목표 우선 묶음의 강건 선택, '
      f'수요 계절 비교 = ({T} 예측 ÷ {P}) − (지난 두 해 같은 때)가 ±5%p를 넘으면 표시, '
      '노선 점검 = 노선의 계절 보정 변화가 망 전체와 5%p 넘게 다른 노선, 예측 점검 = 노선-밤 오차 8% 초과.')
    a('')
    # 6. 파이프라인 상태
    a('## 6. 월 파이프라인 상태')
    a('')
    a('| 단계 | 상태 | 근거 |'); a('|---|---|---|')
    a(f'| 0 새 달 자료(--refresh) | 아직 돌리지 않음(패널은 {pmade} 자료) | 실행 기록(새 달 자료 단계 없음) |'
      if run and not any('build_panel' in x for x in run['steps']) else f'| 0 새 달 자료(--refresh) | 돌림 | 실행 기록 |')
    if run:
        a(f'| 1 재학습 | 끝: 앙상블 {mt["seeds"]}개 | 실행 기록 |')
        a(f'| 2 수요 표본 | 끝: 밤 유형마다 {K}개 | 수요표본_nb{S}.json |')
        a(f'| 3 평가 | 끝: eval_v6 40벌 × {2 * K}번 | eval_v6_*_nb{S}_k*.csv |')
        a(f'| 4 강건 선택 및 보고 | 끝 | {os.path.basename(pmd)} |')
        a(f'| 전체 | {run["start"]} ~ {run["end"][11:]}, 정상 종료, {run["min"]:.0f}분 | 실행 기록 |')      # run = 종료 코드 0인 기록만
    else:
        a(f'| 1~4 | 끝까지 돈 기록 {NA} | 작업 기록 {len(tried)}개 |')
    a(f'| 5 분기 보고서 | 이 문서({now[:10]}) | - |')
    a('')
    a('- 다음 실행: 새 달 TOPIS 자료가 들어오면 `monthly_pipeline.py --from 0 --refresh`(패널부터 다시 만듦). 끝나면 이 보고서가 다시 만들어짐.')
    a('')
    a('## 부록. 근거 파일과 방법')
    a('')
    alias = [('[F5]', rr.rel(LOGS) + '/'), ('[가공]', rr.rel(D) + '/'), ('[결과]', rr.rel(L) + '/'), ('[딥러닝]', rr.rel(DL) + '/')]
    a('폴더 줄임: ' + ', '.join(f'{k} = {v}' for k, v in alias))
    a('')
    a('| 항목 | 파일 |'); a('|---|---|')
    grp = {}
    for what, p in src.rows:
        for k, v in alias:
            if p.startswith(v):
                p = f'{k} {p[len(v):]}'
                break
        grp.setdefault(what, []).append(p)
    for what, ps in grp.items():
        a(f'| {what} | ' + '<br>'.join(ps) + ' |')
    a('')
    a('- 평가는 모두 모형 값(간이 평가기 sim.py는 갈아타기 없음, 정밀 평가기 sim_v1은 갈아타기 포함). 시범 운영의 교통카드와 버스 위치 자료로 다시 확인해야 함.')
    a('- 강건 최적화는 이미 만든 안 가운데 고르기임(시간표를 수요 표본으로 다시 찾지는 않음).')
    a('- 출처: 교통카드는 국토교통부(공공데이터포털 15142057). 버스 위치와 승하차는 TOPIS. 수요 신경망 입력의 생활인구는 서울특별시·KT, 서울시 통신데이터.')
    a('')
    md = os.path.join(OUT, f'{name}.md')
    open(md, 'w', encoding='utf-8').write(rr.minus('\n'.join(w)) + '\n')
    print(f'[md] {rr.rel(md)}', flush=True)
    if not a_.no_pdf:
        ok = rr.build_pdf(md, a_.pdf_tries)
        if not ok:
            print('[경고] PDF를 만들지 못함: md는 남음(파이프라인은 계속)', flush=True)


def chk_line(fe, W, S):
    q = fe[(fe['plan'] == 'base') & (fe['route'] == '망 전체')]
    if not len(q):
        return '현행 재평가 없음'
    r = q.iloc[0]
    nt = r['nt']; k = int(str(r['sample']).rsplit('_k', 1)[1])
    ref = W[nt]['base']['w'][k] if 'base' in W[nt] and len(W[nt]['base']['w']) > k else float('nan')
    return f'{nt} 표본 {k} 현행 평균 대기 {float(r["mean_wait"]):.4f}분 = 파이프라인 값 {ref:.4f}분'


if __name__ == '__main__':
    main()
