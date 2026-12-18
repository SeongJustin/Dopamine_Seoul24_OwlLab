# -*- coding: utf-8 -*-
"""노선 분석 리포트(B2B): 노선 하나의 현황, 최적화 안 효과, 계절 민감도, 운행비와 요금 수입 및 권고 → md + 그림 → docx 및 pdf

사용(아무 폴더에서나):
  python scripts/docs/route_report.py --route N13 [--nt wd|he] [--no-pdf] [--seeds 40] [--workers 3] [--resim]
  python scripts/docs/route_report.py --all [--no-pdf]
결과: 03_결과물/노선리포트/<노선>_노선분석.md, .docx 및 .pdf
  그림: 03_결과물/노선리포트/그림/<노선>_*.png
  계절 간이 평가: 03_결과물/노선리포트/자료/<노선>_달별_간이평가.csv. 있으면 다시 씀(--resim이면 새로 돌림, 노선 하나 1~2분, 작업자 3)
--nt를 주면 그 밤 유형만 씀(기본: 평일 및 휴일전날 둘 다).
노선별 값이 없는 항목은 「없음」으로 씀. 숫자마다 근거 파일은 부록 A.
노선별 md는 scripts/docs/route_report_combine.py가 한 권(03_결과물/노선리포트/노선별_분석_리포트.md, pdf)으로 합침.
  이 스크립트를 다시 실행한 뒤에는 합본도 다시 만듦.
"""
import argparse, ast, datetime as dt, glob, json, os, re, subprocess, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
D = os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일')
L = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
OUT = os.path.join(ROOT, '03_결과물', '노선리포트')
FIG = os.path.join(OUT, '그림')
DAT = os.path.join(OUT, '자료')
RR = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계', 'out')
P_STCIS = os.path.join(ROOT, '03_결과물', '5_노선별_차내혼잡_재차인원_분석.xlsx')
P_CV = os.path.join(ROOT, '02_가공데이터', '1단계_배차간격_11밤', '노선별_CV_요약.csv')
P_LEN = os.path.join(ROOT, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_기본정보_20261128.csv')
P_FARE = os.path.join(ROOT, '03_결과물', '3단계_막차계산기', 'data', 'fare_offset.json')
P_RREVAL = os.path.join(ROOT, 'scripts', 'rr', 'rr_eval5.py')
P_R2 = os.path.join(RR, 'eval5_op_p2', 'sens', 'decide_final.json')
P_ALLOC = os.path.join(RR, 'eval5_op_p2', 'alloc', 'alloc_summary.csv')
P_POOL = os.path.join(RR, 'pool5_v2')
NTS = (('wd', '평일'), ('he', '휴일전날'))
WK = {'평일': 5.0, '휴일전날': 2.0}               # 한 주 가중(fare_offset.py 및 R2 평가와 같음)
HOURS = [23, 0, 1, 2, 3, 4, 5]
ADDS = ['add20', 'add40', 'add80', 'add120', 'add160', 'goal_ext']
FINAL_TAG = {'평일': 'final_wd', '휴일전날': 'final_he_fix'}
ROUTE_CSV = {'평일': 'scen_grid_final_wd_rb_routes.csv', '휴일전날': 'scen_grid_final_he_fix_routes.csv'}
INK, MUTE, GRID, BASEC = '#191919', '#666666', '#e6e6e6', '#8c8c8c'
C1, C2 = '#257de0', '#f47230'                    # 범주 1, 2(평일 및 휴일전날 / 안)
NA = '없음'


def minus(text):
    """본문 음수의 '-'를 '−'(U+2212)로: Word가 부호와 숫자 사이에서 줄을 바꾸지 않게. YAML 머리말 및 코드는 그대로"""
    head, body = text.split('\n---\n', 1) if text.startswith('---\n') else ('', text)
    parts = re.split(r'(`[^`]*`)', body)
    body = ''.join(x if x.startswith('`') else re.sub(r'(?<=[\s(|~·])-(?=\d)', '−', x) for x in parts)
    return (head + '\n---\n' + body) if head else body


def rel(p):
    return os.path.relpath(p, ROOT).replace(os.sep, '/')


def figref(p):
    """md(노선리포트 폴더)에서 본 그림 경로"""
    return os.path.relpath(p, OUT).replace(os.sep, '/')


class Src:
    """부록 A: 항목 → 근거 파일"""
    def __init__(self):
        self.rows = []

    def add(self, what, *paths):
        for p in paths:
            r = (what, rel(p))
            if r not in self.rows:
                self.rows.append(r)


def z0(x, d):
    """반올림하면 0인 값은 +0으로(−0.000 막기)"""
    return 0.0 if abs(x) < 0.5 * 10 ** -d else x


def fx(x, d=2, sign=False):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return NA
    x = z0(x, d)
    return f'{x:+,.{d}f}' if sign else f'{x:,.{d}f}'


def pct(x, d=1, sign=False):
    return NA if x is None or not np.isfinite(x) else (f'{z0(x * 100, d):+.{d}f}%p' if sign else f'{x * 100:.{d}f}%')


def clock(m):
    t = int(round(m))
    return f'{(t // 60) % 24:02d}:{t % 60:02d}'


def ymd_hm(s):
    s = str(s)
    return f'{s[8:10]}:{s[10:12]}' if len(s) >= 12 else NA


# ---------------- 자료 읽기 ----------------
def load_scen(nt, plan):
    p = os.path.join(D, f'scen_v6_{plan}_{nt}.json')
    if not os.path.exists(p):
        return None, p
    return {k: [(int(a), float(b)) for a, b in v] for k, v in json.load(open(p, encoding='utf-8')).items()}, p


def same_tt(a, b):
    return sorted((s, round(t, 3)) for s, t in a) == sorted((s, round(t, 3)) for s, t in b)


def final_plans():
    out, src = {}, {}
    for nt, tag in FINAL_TAG.items():
        p = os.path.join(L, f'final_pick_{tag}.json')
        j = json.load(open(p, encoding='utf-8'))
        out[nt] = j['picks'][0]
        src[nt] = p
    return out, src


def hold_seed(nt):
    """최종 안 확인 결과(final_more_*.md)가 고른 기다리기 표 시드(s1 또는 s2)"""
    p = os.path.join(L, f'final_more_{FINAL_TAG[nt]}.md')
    if os.path.exists(p):
        m = re.search(r'기다리기 표: s(\d+)', open(p, encoding='utf-8').read())
        if m:
            return int(m.group(1)), p
    return 1, None


def n_obs():
    m = re.search(r'^N_OBS\s*=\s*(\{.*?\})', open(P_RREVAL, encoding='utf-8').read(), re.S | re.M)
    return ast.literal_eval(m.group(1))


def sheet(name):
    """STCIS 워크북 시트: 첫 칸이 '노선'인 줄을 머리로"""
    raw = pd.read_excel(P_STCIS, name, header=None)
    h = next(i for i in range(min(10, len(raw))) if str(raw.iloc[i, 0]).strip() == '노선')
    df = raw.iloc[h + 1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[h]]
    return df.reset_index(drop=True)


def r2_pool():
    """rr_eval5.load_pool과 같은 순서로 후보 번호(C0001…)를 다시 붙임"""
    recs = []
    for nt in ('휴일전날', '평일'):
        for r in json.load(open(os.path.join(P_POOL, f'pool_{nt}.json'), encoding='utf-8')):
            recs.append(dict(r))
    seen, uniq = set(), []
    for r in recs:
        k = tuple(r['stops'])
        if k in seen:
            continue
        seen.add(k); uniq.append(r)

    def cov(r):
        v = [x for x in (r.get('cov_A'), r.get('cov_B')) if x is not None and x == x]
        return min(v) if v else 0.0
    keep, by_g = [], {}
    for r in sorted(uniq, key=lambda r: (-round(cov(r), 2), r['cycle_min'], r['id'])):
        S = set(r['stops'])
        if any(len(S & q) / len(S | q) >= 0.85 for q in by_g.get(r['gid'], [])):
            continue
        by_g.setdefault(r['gid'], []).append(S); keep.append(r)
    return {f'C{i + 1:04d}': r for i, r in enumerate(keep)}


def card_months():
    ms = sorted(re.search(r'od_cm(\d{6})_평일', os.path.basename(p)).group(1) for p in glob.glob(os.path.join(D, 'od_cm??????_평일.npz')))
    return [m for m in ms if os.path.exists(os.path.join(D, f'od_cm{m}_휴일전날.npz'))]


def lam_sum(sfx, nt, rts):
    z = np.load(os.path.join(D, f'od{sfx}_{nt}.npz'))
    return {rt: float(z[f'{rt}__lam'].sum()) for rt in rts}


# ---------------- 계절 간이 평가(sim.py, 노선 하나) ----------------
def _sim_init():
    os.environ['OPT2_DATA'] = D
    os.environ['OPT2_LOGS'] = L
    if os.path.join(ROOT, 'scripts', 'opt2') not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, 'scripts', 'opt2'))


_RNET = {}


def rule_veh(nt, rt, plan, rule=None):
    """안(plan)의 이 노선 최소 차량: 휴식 규칙 rule(없으면 rest_fleet_check 기본 = LAW_RT)로, 출발점별(fare_offset.plan과 같은 셈)"""
    _sim_init()
    import sim
    import rest_fleet_check as rfc
    if nt not in _RNET:
        _RNET[nt] = sim.Net(nt, speed=True)
    s, _ = load_scen(nt, plan)
    rs = sorted(s[rt], key=lambda x: x[1]) if s and rt in s else []
    return rfc.need(_RNET[nt].r[rt], rs, rule)


def _sim_task(a):
    rt, nt, sfx, base, plan, seeds, sig, sig_base, k = a
    import sim
    os.environ['OPT2_ODSFX'] = sfx
    net = sim.Net(nt, speed=True)
    same = same_tt(base, plan)
    res = {}
    for nm, sc, sd_ in (('base', base, sig_base), ('plan', plan, sig_base if same else sig)):
        rows = []
        for s in seeds:
            P, B = sim.simulate(net, {rt: sc}, seed=s, noise_k=k, route_rng=True, dep_sd=sig, dwell=(0.0, 0.0, 0.0),
                                win_scen={rt: base}, dep_sd_by_route={rt: sd_}, lead=30.0)
            kk = sim.kpi(P, B)
            rows.append((kk['mean_wait'], kk['p_wait_gt20'], kk['stranded']))
        res[nm] = np.array(rows, float)
    d = res['plan'] - res['base']
    n = len(seeds)
    return {'nt': nt, 'demand': sfx.lstrip('_') or 'base', 'base_mean_wait': res['base'][:, 0].mean(), 'plan_mean_wait': res['plan'][:, 0].mean(),
            'd_mean_wait': d[:, 0].mean(), 'se_d_mean_wait': d[:, 0].std(ddof=1) / np.sqrt(n), 'base_p20': res['base'][:, 1].mean(),
            'd_p20': d[:, 1].mean(), 'base_stranded': res['base'][:, 2].mean(), 'd_stranded': d[:, 2].mean(), 'seeds': n, 'same_tt': same}


def season_sim(rt, plans, months, seeds, workers, resim, nts):
    os.makedirs(DAT, exist_ok=True)
    p = os.path.join(DAT, f'{rt}_달별_간이평가.csv')
    want = {(nt, d) for _, nt in nts for d in ['base'] + [f'cm{m}' for m in months]}
    if os.path.exists(p) and not resim:
        c = pd.read_csv(p, encoding='utf-8-sig', float_precision='round_trip')   # 기본 파서는 끝자리가 흔들려 0.0095000…가 +0.009로 찍힘
        ok = (set(zip(c['nt'], c['demand'])) >= want and int(c['seeds'].min()) >= len(seeds)
              and all((c.loc[c['nt'] == nt, 'plan'] == plans[nt]).all() for _, nt in nts))
        if ok:
            return c, p
    sg = json.load(open(os.path.join(D, 'dep_jitter_v4.json'), encoding='utf-8'))['sigma_one_night']
    _sim_init()
    import opt_v6
    tasks = []
    for _, nt in nts:
        base, _ = load_scen(nt, 'base'); plan, _ = load_scen(nt, plans[nt])
        m = len(opt_v6.NIGHTS[nt])
        sig, sig_base = float(sg), float(sg * (1.0 - 1.0 / m) ** 0.5)       # eval_v6.dep_sigma와 같음
        for sfx in [''] + [f'_cm{mm}' for mm in months]:
            tasks.append((rt, nt, sfx, base[rt], plan[rt], list(seeds), sig, sig_base, 0.25))
    t0 = time.time()
    print(f'[계절 간이 평가] {rt}, 수요 {len(tasks)}벌 × 난수 {len(seeds)}, 작업자 {workers}', flush=True)
    if workers > 1:
        import multiprocessing as mp
        with mp.get_context('spawn').Pool(workers, initializer=_sim_init) as pool:
            rows = pool.map(_sim_task, tasks)
    else:
        rows = [_sim_task(a) for a in tasks]
    c = pd.DataFrame(rows)
    c['plan'] = c['nt'].map(plans)
    c['made'] = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
    c.to_csv(p, index=False, encoding='utf-8-sig')
    print(f'[계절 간이 평가] {time.time() - t0:.0f}초 → {rel(p)}', flush=True)
    return c, p


# ---------------- 그림 ----------------
def plt_setup():
    import logging
    import matplotlib
    matplotlib.use('Agg')
    logging.getLogger('matplotlib.font_manager').setLevel(logging.ERROR)
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    for fn in ('malgun.ttf', 'malgunbd.ttf'):
        p = os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', fn)
        if os.path.exists(p):
            fm.fontManager.addfont(p)
    plt.rcParams['font.family'] = ['Malgun Gothic', 'Noto Sans KR', 'sans-serif']
    plt.rcParams['axes.unicode_minus'] = False
    plt.rcParams['font.size'] = 9
    return plt


def tidy(ax):
    ax.grid(axis='y', color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'):
        ax.spines[s].set_color('#bdbdbd')
    ax.tick_params(colors=MUTE, labelsize=8.5)


def fig_hourly(rt, hb, nts, path):
    plt = plt_setup()
    fig, ax = plt.subplots(figsize=(7.5, 3.0), dpi=200)
    x = np.arange(len(HOURS)); w = 0.38 if len(nts) == 2 else 0.6
    for i, (_, nt) in enumerate(nts):
        v = [hb[nt].get(h, 0.0) for h in HOURS]
        off = (i - (len(nts) - 1) / 2) * w
        ax.bar(x + off, v, w, color=(C1, C2)[i], edgecolor='white', linewidth=1.2, label=f'{nt} 밤', zorder=2)
        j = int(np.argmax(v))
        ax.text(x[j] + off, v[j], f'{v[j]:,.0f}', ha='center', va='bottom', fontsize=8, color=INK)
    ax.set_xticks(x, [f'{h:02d}시' for h in HOURS])
    ax.set_ylabel('밤 평균 승차(명)', color=INK)
    ax.legend(frameon=False, fontsize=8.5, loc='upper right')
    tidy(ax)
    ax.set_title(f'{rt} 시각대별 승차(TOPIS 2026년 8~10월, 밤 평균)', fontsize=10, color=INK, loc='left')
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def fig_load(rt, prof, path):
    plt = plt_setup()
    fig, ax = plt.subplots(figsize=(7.5, 3.4), dpi=200)
    ymax = 1.0
    for i, (d, g) in enumerate(prof.items()):
        g = g.sort_values('STCIS 순번')
        x = np.arange(1, len(g) + 1); y = g['운행 1회당 재차'].astype(float).to_numpy()
        j = int(np.nanargmax(y)); ymax = max(ymax, float(np.nanmax(y)))
        ax.plot(x, y, color=(C1, C2)[i % 2], lw=1.6, label=f'{d}, 최대 {g["정류장명"].iloc[j]} {y[j]:.1f}명(점)', zorder=3)
        ax.plot(x[j], y[j], 'o', ms=5, color=(C1, C2)[i % 2], mec='white', mew=1.2, zorder=4)
    top = max(ymax * 1.15, 10)
    if top >= 20:
        ax.axhline(24, color=MUTE, lw=0.9, ls=(0, (4, 3)), zorder=1)
        ax.text(0.99, 24.6, '좌석 24석', fontsize=7.5, color=MUTE, ha='right', transform=ax.get_yaxis_transform())
        top = max(top, 28)
    ax.set_ylim(0, top)
    ax.set_xlabel('출발 차고지부터 정류장 순서(한 바퀴)', color=INK)
    ax.set_ylabel('운행 1회당 재차(명)', color=INK)
    tidy(ax)
    ax.set_title(f'{rt} 정류장별 차내 인원(STCIS 2026-11-14 토 밤, 하룻밤)', fontsize=10, color=INK, loc='left')
    fig.legend(*ax.get_legend_handles_labels(), frameon=False, fontsize=8, loc='lower center', ncol=2, bbox_to_anchor=(0.5, 0.0))
    fig.tight_layout(rect=(0, 0.07, 1, 1)); fig.savefig(path); plt.close(fig)


def fig_tt(rt, tt, labels, nts, path):
    plt = plt_setup()
    fig, axs = plt.subplots(len(nts), 1, figsize=(7.5, 1.55 * len(nts) + 0.5), dpi=200, sharex=True, squeeze=False)
    allt = [t for _, nt in nts for k in ('base', 'plan') for _, t in tt[nt][k]]
    lo, hi = min(allt) - 10, max(allt) + 10
    for a, (_, nt) in zip(axs[:, 0], nts):
        yl = []
        for si, (st, lab) in enumerate(labels):
            for kj, (k, col, nm) in enumerate((('base', BASEC, '현행'), ('plan', C1, '최종 안'))):
                y = si * 2.4 + (1 - kj)
                ts = [t for s, t in tt[nt][k] if s == st]
                a.scatter(ts, [y] * len(ts), s=26, color=col, edgecolor='white', linewidth=0.8, zorder=3,
                          label=nm if si == 0 else None)
                yl.append((y, f'{lab}, {nm}'))
        a.set_yticks([y for y, _ in yl], [t for _, t in yl], fontsize=7.5)
        a.set_ylim(-0.8, (len(labels) - 1) * 2.4 + 1.8)
        a.set_title(f'{nt} 밤', fontsize=9, color=INK, loc='left')
        a.grid(axis='x', color=GRID, lw=0.6); a.set_axisbelow(True)
        for s in ('top', 'right', 'left'):
            a.spines[s].set_visible(False)
        a.spines['bottom'].set_color('#bdbdbd')
        a.tick_params(colors=MUTE, labelsize=8, length=0)
    tk = np.arange(np.floor(lo / 30) * 30, hi + 1, 30)
    axs[-1, 0].set_xticks(tk, [clock(t) for t in tk])
    axs[-1, 0].set_xlim(lo, hi)
    axs[0, 0].legend(frameon=False, fontsize=8, loc='upper right', ncol=2, bbox_to_anchor=(1.0, 1.32))
    fig.suptitle(f'{rt} 출발 시각: 현행과 최종 안(점 하나 = 한 바퀴 운행의 출발)', fontsize=10, color=INK, x=0.01, ha='left')
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def fig_season(rt, months, dem, sim_c, nts, path):
    plt = plt_setup()
    has_sim = sim_c is not None
    fig, axs = plt.subplots(2 if has_sim else 1, 1, figsize=(7.5, 4.6 if has_sim else 2.6), dpi=200, sharex=True, squeeze=False)
    x = np.arange(len(months))
    a = axs[0, 0]
    for i, (_, nt) in enumerate(nts):
        y = [dem[nt][m] for m in months]
        a.plot(x, y, color=(C1, C2)[i], lw=1.6, marker='o', ms=3.5, mec='white', mew=0.8, label=f'{nt} 밤')
        a.text(x[-1] + 0.4, y[-1], nt, fontsize=8, color=INK, va='center')
    a.set_ylabel('밤 승차(명)', color=INK)
    a.set_title(f'{rt} 달별 밤 승차(국토부 교통카드, {months[0][:4]}-{months[0][4:]} ~ {months[-1][:4]}-{months[-1][4:]})', fontsize=10, color=INK, loc='left')
    a.legend(frameon=False, fontsize=8, loc='lower right', bbox_to_anchor=(1.0, 1.0), ncol=2, borderaxespad=0.2)   # 그림 밖(제목 줄 오른쪽): 아래 칸도 같은 색
    tidy(a)
    if has_sim:
        b = axs[1, 0]
        for i, (_, nt) in enumerate(nts):
            c = sim_c[(sim_c['nt'] == nt)].set_index('demand')
            y = [c.loc[f'cm{m}', 'd_mean_wait'] if f'cm{m}' in c.index else np.nan for m in months]
            e = [c.loc[f'cm{m}', 'se_d_mean_wait'] if f'cm{m}' in c.index else np.nan for m in months]
            b.errorbar(x + (i - 0.5) * 0.18, y, yerr=1.96 * np.array(e), fmt='o', ms=3.5, color=(C1, C2)[i], ecolor=(C1, C2)[i],
                       elinewidth=0.8, capsize=0, label=f'{nt} 밤', mec='white', mew=0.6)
        b.axhline(0, color=MUTE, lw=0.8)
        b.set_ylabel('평균 첫 대기 차이(분)', color=INK)
        b.set_title('최종 안 − 현행(간이 평가 sim.py, 이 노선만, 막대 = 95% 범위, 0보다 아래 = 줄어듦)', fontsize=9, color=INK, loc='left')
        tidy(b)
    axs[-1, 0].set_xticks(x[::2], [f'{m[2:4]}.{m[4:]}' for m in months[::2]])
    axs[-1, 0].set_xlim(-0.6, len(months) - 0.2)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


# ---------------- 한 노선 리포트 ----------------
def build_route(rt, args, nts, share):
    S = Src()
    R, P_routes = share['R'], share['P_routes']
    info = R[rt]; stops = info['stops']; N = len(stops); turn = int(info['turn'])
    plans, plan_src = share['plans'], share['plan_src']
    labels = [(0, f'{info["dirB"]} 쪽 출발'), (turn, f'{info["dirA"]} 쪽 출발')]
    lens = share['lens']; lrow = lens[lens['노선'] == rt]
    S.add('노선 정류소, 회차 위치', P_routes)

    # 시간표
    tt, runs = {}, {}
    for _, nt in nts:
        b, pb = load_scen(nt, 'base'); p, pp = load_scen(nt, plans[nt])
        tt[nt] = {'base': sorted(b[rt], key=lambda x: (x[0], x[1])), 'plan': sorted(p[rt], key=lambda x: (x[0], x[1]))}
        runs[nt] = {'base': len(b[rt])}
        for a in ADDS:
            s, ps = load_scen(nt, a)
            runs[nt][a] = len(s[rt]) if s and rt in s else None
        S.add('운행 수, 출발 시각(현행, 최종 안, 운행 추가 안)', pb, pp)
        S.add('최종 안 고르기', plan_src[nt])

    # 승차(TOPIS 운행일 8~10월)
    sh = share['stop_hour']; g = sh[sh['route'] == rt]
    hb, nights = {}, {}
    for _, nt in nts:
        x = g[g['ntype'] == nt]
        hb[nt] = x.groupby('hour')['board'].sum().to_dict()
        nights[nt] = int(x['nights'].max()) if len(x) else None
    S.add('시각대별 승차(TOPIS, 밤 평균)', os.path.join(D, 'stop_hour.parquet'))

    # STCIS 재차
    st = share['stcis']
    srow = st['노선_요약'][st['노선_요약']['노선'] == rt]
    sdir = st['노선방향_요약'][st['노선방향_요약']['노선'] == rt]
    speak = st['시간대별_피크'][st['시간대별_피크']['노선'] == rt]
    sstop = st['정류장별_재차'][st['정류장별_재차']['노선'] == rt]
    S.add('차내 재차, 혼잡 판정(STCIS 하룻밤)', P_STCIS)

    # 배차 간격
    cv = share['cv']; crow = cv[cv['노선'] == rt]
    cv_med = float(cv['CV_정류소중앙값'].median())
    cv_rank = int((cv['CV_정류소중앙값'] > float(crow['CV_정류소중앙값'].iloc[0])).sum()) + 1 if len(crow) else None
    S.add('배차 간격, 변동계수', P_CV)

    # 정밀 평가(800밤) 노선별
    prec = {}
    for _, nt in nts:
        dfp = share['prec'][nt]
        nm = 'pl_' + plans[nt]
        if nm not in set(dfp['name']):
            prec[nt] = None; continue
        piv = {k: dfp[(dfp['name'] == k) & (dfp['route'] == rt)].set_index('seed') for k in ('base', nm)}
        b, p = piv['base'], piv[nm].reindex(piv['base'].index)
        dd = p[['mean_wait', 'p_gt20', 'stranded', 'passed']] - b[['mean_wait', 'p_gt20', 'stranded', 'passed']]
        n = len(dd)
        allb = dfp[dfp['name'] == 'base'].groupby('route')[['mean_wait', 'p_gt20']].mean()
        prec[nt] = {'b': b[['mean_wait', 'p_gt20', 'stranded', 'passed']].mean(), 'p': p[['mean_wait', 'p_gt20', 'stranded', 'passed']].mean(),
                    'd': dd.mean(), 'se': dd.std(ddof=1) / np.sqrt(n), 'n': n,
                    'rank_w': int((allb['mean_wait'] > allb.loc[rt, 'mean_wait']).sum()) + 1,
                    'rank_p': int((allb['p_gt20'] > allb.loc[rt, 'p_gt20']).sum()) + 1, 'nroutes': len(allb)}
        S.add(f'노선별 기다림, 최종 안 효과(정밀 평가 800밤, {nt})', os.path.join(L, ROUTE_CSV[nt]))

    # 간이 평가(운행 추가 안)
    simp = {}
    for _, nt in nts:
        p = os.path.join(L, f'eval_v6_routes_{nt}_k0.25.csv')
        e = pd.read_csv(p, index_col=0, encoding='utf-8-sig')
        e = e[e['route'] == rt]
        simp[nt] = e
        S.add(f'운행 추가 안 효과(간이 평가 40벌, {nt})', p)

    # 거점 기다리기
    holds = {}
    for _, nt in nts:
        sd, pmore = hold_seed(nt)
        stem = f'goal_{nt}_goal_{nt}_cem_warm_st_base+nov+dlnn_s{sd}_h5_on_{plans[nt]}'
        pz = os.path.join(L, f'holds_cell_refine_{stem}_z1.json')
        ph = os.path.join(L, f'hold_holdout_{stem}_k0.25_n1600_s71000.md')
        ps = os.path.join(L, f'hold_hub_scan_{stem}_scan.csv')
        if not os.path.exists(pz):
            holds[nt] = None; continue
        z = json.load(open(pz, encoding='utf-8'))
        cells = [(i, h) for i, h in enumerate(z['hubs']) if h[0] == rt]
        scan = pd.read_csv(ps, encoding='utf-8-sig') if os.path.exists(ps) else None
        rows = []
        for i, (r_, si) in cells:
            H = z['H_by_hour'][i]
            on = [(hh, v) for hh, v in zip(z['hours'], H) if v > 0.05]
            sc = scan[(scan['노선'] == rt) & (scan['정류소'] == si)] if scan is not None else None
            bands = {'23~1시' if hh in (23, 0, 1) else '2~5시' for hh, _ in on}
            rows.append({'stop': si, 'nm': stops[si]['nm'] if si < N else str(si), 'dir': stops[si]['dir'] if si < N else '', 'on': on,
                         'scan': [(r['묶음'], r['dJ'], r['se']) for _, r in sc.iterrows() if r['묶음'] in bands] if sc is not None else []})
        net = None
        if os.path.exists(ph):
            m = re.search(r'\|\s*R1 − none\s*\|\s*([-\d.]+) ± ([\d.]+)\s*\|\s*([-\d.]+)\s*\|\s*([-\d.]+) ± ([\d.]+)\s*\|\s*([-\d.]+)\s*\|\s*([-\d.]+)\s*\|\s*([-\d.]+)',
                          open(ph, encoding='utf-8').read())
            if m:
                net = {'dJ': float(m.group(1)), 'se': float(m.group(2)), 'dxw': float(m.group(4)), 'dst': float(m.group(6)),
                       'hold_min': float(m.group(8))}
        holds[nt] = {'seed': sd, 'rows': rows, 'net': net, 'n_hubs': len(z['hubs']), 'theta': z.get('theta'), 'hmax': z.get('hmax')}
        S.rows.append((f'거점 기다리기({nt}, 최종 안)',
                       f'{rel(L)}/hold\\*\\_goal\\_{nt}\\_\\*'))      # md에서 * 및 _ 그대로 보이게(긴 안 이름은 줄임)
        if pmore:
            S.add(f'기다리기 표 고르기({nt})', pmore)

    # R2 v2
    r2 = share['r2']; pool = share['pool']; alloc = share['alloc']
    rstops = {str(s['id']) for s in stops}
    r2rows = {}
    for bud in ('10', '20', '40'):
        for cid, nveh in r2[bud]['add']:
            c = pool.get(cid)
            if c is None:
                continue
            ov = len({str(s) for s in c['stops']} & rstops)
            if ov == 0:
                continue
            r = r2rows.setdefault(cid, {'cid': cid, 'nm': f'{c["A_nm"]} ↔ {c["B_nm"]}', 'veh': nveh, 'ns': int(c['n_stops']),
                                        'ov': ov, 'mx': f'{c["n_max_route"]} {c["n_max_share"] * 100:.0f}%', 'b': []})
            r['b'].append('+' + bud)
    S.add('새 노선 R2(v2) 예산별 고른 노선', P_R2)
    S.add('R2 후보 노선 정류소(후보 번호 다시 붙임)', os.path.join(P_POOL, 'pool_휴일전날.json'), os.path.join(P_POOL, 'pool_평일.json'))
    al = {}
    for bud in (10, 20, 40):
        a = alloc[(alloc['setting'] == 'base') & (alloc['budget'] == bud)]
        if len(a):
            a = a.iloc[0]
            al[bud] = {'cur': json.loads(a['cur_added']).get(rt, 0), 'mix': json.loads(a['mix_cur_added']).get(rt, 0) if isinstance(a['mix_cur_added'], str) else 0,
                       'best': a['best'], 'gain_cur': a['cur_gain_pct'], 'gain_mix': a['mix_gain_pct'], 'gain_new': a['new_gain_pct']}
    S.add('R2 차량 나누기(현행 노선 증차 배분)', P_ALLOC)
    n0 = r2['0']['n_cur'].get(rt)

    # 계절
    months = share['months']
    dem = {nt: {m: share['cm'][(m, nt)][rt] for m in months} for _, nt in nts}
    S.add('달별 밤 승차(국토부 교통카드, 노선별 수요 파일)', os.path.join(D, f'od_cm{months[0]}_평일.npz'), os.path.join(D, f'od_cm{months[-1]}_휴일전날.npz'))
    sim_c, psim = (None, None)
    if not args.no_sim:
        sim_c, psim = season_sim(rt, plans, months, range(1000, 1000 + args.seeds), args.workers, args.resim, nts)
        S.add('달별 최종 안 효과(간이 평가, 이 노선만)', psim)
    ce = share['card_eval']
    S.add('달별 최종 안 효과(망 전체, 정밀 평가 1,000밤)', share['p_card_eval'])

    # 운행비 및 요금 수입
    fo = share['fare']; U = fo['unit_cost']; F = fo['fare']; Bn = fo['ride']['per_night']
    obs = share['obs']; veh = obs.get(rt)
    length = float(lrow['length'].iloc[0])
    km = sum(WK[nt] * runs[nt]['base'] * length for _, nt in NTS if nt in runs) / sum(WK[nt] for _, nt in NTS if nt in runs)
    cost = {'lo': veh * U['shift'] + km * U['km_cost']}
    cost['mid'] = cost['lo'] + veh * U['own']; cost['hi'] = cost['mid'] + veh * U['extra']
    shr = share['cy12_share'][rt]
    ride = shr * Bn
    rev = {lv: ride * F[lv] for lv in ('lo', 'mid', 'hi')}
    rec = {'good': rev['hi'] / cost['lo'], 'mid': rev['mid'] / cost['mid'], 'bad': rev['lo'] / cost['hi']}
    net_rec = fo['check_avg']['rec']['mid']
    S.add('운행비 단가, 승차 1건당 요금 수입, 망 전체 회수율', P_FARE)
    S.add('노선 한 바퀴 길이, 첫차, 막차(서울시 노선정보)', P_LEN)
    S.add('운행 대수(관측)', P_RREVAL)
    S.add('노선별 승차 비중(카드 최근 1년)', os.path.join(D, 'od_cy12_평일.npz'), os.path.join(D, 'od_cy12_휴일전날.npz'))

    def add_cost(a):
        """운행 추가 안의 이 노선 늘어난 하룻밤 운행비(가운데, 한 주 가중). fare_offset.change()와 같은 셈:
        운행 대수 × 교대 운전 + 늘어난 차량 × 차량비 + 늘어난 거리 × km 단가.
        늘어난 차량 = 이 안의 법정 휴식 규칙(rest_fleet_check 기본 LAW_RT) 최소 차량 − 현행 10분 쉼 차량(망 전체 fare_offset.json과 같은 셈)."""
        tot, wsum = 0.0, 0.0
        for _, nt in NTS:
            if nt not in runs or runs[nt].get(a) is None:
                continue
            dr = runs[nt][a] - runs[nt]['base']
            op = dr * veh / runs[nt]['base']
            dv = rule_veh(nt, rt, a) - rule_veh(nt, rt, 'base', 'FIXED10')
            tot += WK[nt] * (op * U['shift'] + dv * U['own'] + dr * length * U['km_cost']); wsum += WK[nt]
        return tot / wsum if wsum else None

    # ---------------- 권고(규칙) ----------------
    rec_rows = []
    for _, nt in nts:
        pr = prec.get(nt)
        if pr is None:
            continue
        if same_tt(tt[nt]['base'], tt[nt]['plan']):
            rec_rows.append(('시간표', f'{nt}: 최종 안이 이 노선 시간표를 바꾸지 않음', '현행 시간표 유지'))
        elif pr['d']['mean_wait'] < -2 * pr['se']['mean_wait']:
            rec_rows.append(('시간표', f'{nt}: 평균 첫 대기 {fx(pr["d"]["mean_wait"], 3, True)}분(± {pr["se"]["mean_wait"]:.3f}), '
                                     f'20분 넘는 비율 {pct(pr["d"]["p_gt20"], 2, True)}', '최종 시간표 안 적용(운행 수 같음, 출발 시각만 바꿈)'))
        else:
            rec_rows.append(('시간표', f'{nt}: 평균 첫 대기 {fx(pr["d"]["mean_wait"], 3, True)}분(± {pr["se"]["mean_wait"]:.3f}): 뚜렷한 차이 없음',
                             '현행 유지 또는 망 전체 안과 함께 적용'))
    if len(crow):
        c = float(crow['CV_정류소중앙값'].iloc[0])
        if c > cv_med:
            rec_rows.append(('배차 간격', f'변동계수 {c:.2f}(14개 노선 중앙값 {cv_med:.2f}보다 큼, 불규칙 {cv_rank}위)',
                             '차고지 정시 출발 관리, 거점 기다리기와 함께 운영'))
        else:
            rec_rows.append(('배차 간격', f'변동계수 {c:.2f}(중앙값 {cv_med:.2f} 이하)', '지금 관리 수준 유지'))
    if len(srow):
        jd = str(srow['판정'].iloc[0])
        pk_h = ', '.join(sorted({str(x) for x in sdir['피크 시간대']})) if len(sdir) else '피크'
        rec_rows.append(('혼잡', f'STCIS 하룻밤 판정 「{jd}」, 피크 대당 재차 {float(srow["피크 대당 재차(최대)"].iloc[0]):.0f}명',
                         {'증회·구간 증회 검토': '평일 자료로 다시 확인한 뒤 피크 구간 증회 검토',
                          '피크 배차 조정 검토': f'피크 시각대({pk_h}) 배차를 고르게',
                          '여유 — 재배치 여지': '차량 재배치 여지: 늘리기보다 시각 조정 먼저'}.get(jd, '판정 기준 확인')))
    hrow = [(nt, h) for _, nt in nts for h in ((holds.get(nt) or {}).get('rows') or [])]
    if hrow:
        cnt = ', '.join(f'{nt} {sum(1 for x, _ in hrow if x == nt)}곳' for _, nt in nts if any(x == nt for x, _ in hrow))
        nms = ', '.join(dict.fromkeys(h['nm'] for _, h in hrow))
        rec_rows.append(('거점 기다리기', f'{cnt}: {nms}', '정책 칸에서 갈아탈 손님을 기다림(최대 시간은 3.2절)'))
    else:
        rec_rows.append(('거점 기다리기', '최종 정책에 이 노선 칸 없음', '해당 없음'))
    if 20 in al:
        bw = {'mix': '섞기', 'new': '새 노선만', 'cur': '현행 증차만'}.get(al[20]['best'], al[20]['best'])
        bn = {'mix': al[20]['mix'], 'cur': al[20]['cur']}.get(al[20]['best'], 0)
        rec_rows.append(('증차', f'R2 차량 나누기 +20대: 가장 좋은 방식({bw})에서 이 노선 배분 {bn}대, 현행 노선만 늘릴 때 {al[20]["cur"]}대',
                         '예산이 생기면 증차 후보' if bn else '증차 우선순위 낮음'))
    sea, odd = [], []
    for _, nt in nts:
        m12 = months[-12:]
        v = np.array([dem[nt][m] for m in m12])
        nv = np.array([sum(share['cm'][(m, nt)].values()) for m in m12])
        rdev = (v / v.mean() - 1) - (nv / nv.mean() - 1)          # 망 전체 계절을 뺀 이 노선만의 변화
        sea.append((nt, v.max() / v.mean() - 1, m12[int(v.argmax())], v.min() / v.mean() - 1, m12[int(v.argmin())]))
        odd += [(nt, m12[j], rdev[j]) for j in range(len(m12)) if rdev[j] <= -0.15]
    smax = max(sea, key=lambda x: x[1])
    rec_rows.append(('계절', f'최근 12달 최대 {smax[2][:4]}-{smax[2][4:]}({smax[0]}) 평균보다 {smax[1] * 100:+.0f}%',
                     '수요가 큰 달 임시 증회 검토' if smax[1] >= 0.10 else '계절 조정 필요 작음'))
    if odd:
        rec_rows.append(('계절(이 노선만 낮은 달)', ', '.join(f'{m[:4]}-{m[4:]}({nt}) 망 전체보다 {r * 100:+.0f}%p' for nt, m, r in odd),
                         '우회 운행이나 카드 자료 빠짐을 먼저 확인'))
    big = [r for r in r2rows.values() if '+20' in r['b'] and r['ov'] >= 10]
    if big:
        rec_rows.append(('새 노선 R2', ', '.join(f'{r["cid"]}(겹침 {r["ov"]}곳)' for r in big), '개통 때 겹치는 구간 배차를 함께 조정'))
    rec_rows.append(('운행비', f'요금 회수율(가운데) {rec["mid"] * 100:.0f}%, 망 평균 {net_rec * 100:.0f}%',
                     '망 평균보다 높음: 증회 때 수입 효과 큼' if rec['mid'] > net_rec else '망 평균보다 낮음: 증회보다 시각 조정 먼저'))

    # ---------------- 그림 ----------------
    os.makedirs(FIG, exist_ok=True)
    figs = {'hourly': os.path.join(FIG, f'{rt}_시각대승차.png'), 'load': os.path.join(FIG, f'{rt}_정류장재차.png'),
            'tt': os.path.join(FIG, f'{rt}_출발시각.png'), 'season': os.path.join(FIG, f'{rt}_계절.png')}
    fig_hourly(rt, hb, nts, figs['hourly'])
    prof = {d: gg for d, gg in sstop.groupby('방향(출발 차고지)')} if len(sstop) else {}
    if prof:
        fig_load(rt, prof, figs['load'])
    fig_tt(rt, tt, labels, nts, figs['tt'])
    fig_season(rt, months, dem, sim_c, nts, figs['season'])

    # ---------------- md ----------------
    now = dt.datetime.now().strftime('%Y-%m-%d %H:%M')
    w = []
    a = w.append
    a('---')
    a(f'title: "{rt} 노선 분석 리포트"')
    a(f'subtitle: "올빼미랩, 서울 심야버스(N버스), {lrow["stStationNm"].iloc[0]} ↔ {lrow["edStationNm"].iloc[0]}, 시연본"')
    a(f'date: "{now[:10]}"')
    a('---')
    a('')
    a('## 1. 한눈에 보기')
    a('')
    hd = ' | '.join(f'{nt} 밤' for _, nt in nts)
    a(f'| 항목 | {hd} |'); a('|---|' + '---|' * len(nts))
    a('| 하룻밤 운행(한 바퀴) | ' + ' | '.join(f'{runs[nt]["base"]}회' for _, nt in nts) + ' |')
    a('| 밤 승차(TOPIS 8~10월 평균) | ' + ' | '.join(f'{sum(hb[nt].values()):,.0f}명' for _, nt in nts) + ' |')
    a('| 평균 첫 대기: 현행 → 최종 안 | ' + ' | '.join(
        (f'{prec[nt]["b"]["mean_wait"]:.2f} → {prec[nt]["p"]["mean_wait"]:.2f}분' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('| 20분 넘게 기다리는 비율: 현행 → 최종 안 | ' + ' | '.join(
        (f'{pct(prec[nt]["b"]["p_gt20"])} → {pct(prec[nt]["p"]["p_gt20"])}' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('| 거점 기다리기 칸(최종 정책) | ' + ' | '.join(
        (f'{len(holds[nt]["rows"])}곳' if holds.get(nt) else NA) for _, nt in nts) + ' |')
    a('')
    if len(crow):
        a(f'- 배차 간격 변동계수 {float(crow["CV_정류소중앙값"].iloc[0]):.2f}(14개 노선 중앙값 {cv_med:.2f}), 불규칙한 쪽에서 {cv_rank}위.')
    if len(srow):
        a(f'- 혼잡(STCIS 2026-11-14 토 밤): 「{srow["판정"].iloc[0]}」, 피크 1시간 대당 재차 {float(srow["피크 대당 재차(최대)"].iloc[0]):.0f}명(좌석 24, 정원 50).')
    a(f'- 요금 회수율(요금 수입 ÷ 정산 운행비, 가운데 값) {rec["mid"] * 100:.0f}%(망 평균 {net_rec * 100:.0f}%).')
    a(f'- 권고 {len(rec_rows)}건(6절). 숫자의 근거 파일은 부록 A.')
    a('')

    a('## 2. 현황')
    a('')
    a('### 2.1 노선 기본')
    a('')
    a('| 항목 | 값 |'); a('|---|---|')
    a(f'| 기점 ↔ 종점(서울시 노선정보) | {lrow["stStationNm"].iloc[0]} ↔ {lrow["edStationNm"].iloc[0]} |')
    a(f'| 정류소 수(한 바퀴), 방향이 바뀌는 곳 | {N}곳, {turn}번째 {stops[turn - 1]["nm"]} 다음 |')
    a(f'| 한 바퀴 길이 | {length:.1f} km |')
    a(f'| 첫차, 막차(기점) | {ymd_hm(lrow["firstBusTm"].iloc[0])}, {ymd_hm(lrow["lastBusTm"].iloc[0])}(다음 날) |')
    a(f'| 계획 배차, 관측 평균 배차 | {int(crow["계획배차(분)"].iloc[0])}분, {float(crow["평균배차(분)"].iloc[0]):.1f}분({int(crow["밤수"].iloc[0])}밤) |' if len(crow) else f'| 계획 배차, 관측 평균 배차 | {NA} |')
    a(f'| 운행 대수(관측) | {veh}대 |')
    a('| 하룻밤 운행(모형 시간표, 한 바퀴) | ' + ', '.join(f'{nt} {runs[nt]["base"]}회' for _, nt in nts) + ' |')
    a('')
    a('### 2.2 시각대별 승차와 재차')
    a('')
    a(f'![{rt} 시각대별 승차]({figref(figs["hourly"])}){{width=16cm}}')
    a('')
    a('| 시각 | ' + ' | '.join(f'{nt} 승차' for _, nt in nts) + ' | 가장 붐빈 정류장 대당 재차(STCIS) |')
    a('|---|' + '---|' * len(nts) + '---|')
    for h in HOURS:
        pk = speak[speak['시간대'] == f'{h:02d}시'] if len(speak) else speak
        pv = f'{pk["대당 재차"].astype(float).max():.1f}명' if len(pk) else '-'
        a(f'| {h:02d}시 | ' + ' | '.join(f'{hb[nt].get(h, 0.0):,.0f}' for _, nt in nts) + f' | {pv} |')
    a('| 합 | ' + ' | '.join(f'{sum(hb[nt].values()):,.0f}' for _, nt in nts) + ' | |')
    a('')
    a(f'- 승차: TOPIS 정류소 및 시각별 승하차, 운행일(23~05시) 기준 2026년 8~10월 밤 평균({", ".join(f"{nt} {nights[nt]}밤" for _, nt in nts)}).')
    a('- 재차: STCIS 노선별 차내 재차인원, 2026-11-14(토) 밤 하루치. 04~05시는 STCIS 집계 경계라 비움(-). TOPIS 재차는 02시 뒤 값이 비어 쓰지 않음.')
    a('')
    a('### 2.3 차내 혼잡(STCIS 하룻밤)')
    a('')
    if prof:
        a(f'![{rt} 정류장별 재차]({figref(figs["load"])}){{width=16cm}}')
        a('')
    if len(sdir):
        a('| 방향(출발 차고지) | 운행 | 피크 시각, 정류장 | 피크 대당 재차 | 운행 1회당 최대 재차 | 판정 |')
        a('|---|---|---|---|---|---|')
        for _, r in sdir.iterrows():
            a(f'| {r["방향(출발 차고지)"]} | {int(r["운행(이 방향)"])}회 | {r["피크 시간대"]} {r["피크 정류장"]} | {float(r["피크 대당 재차"]):.1f}명 | '
              f'{float(r["운행 1회당 최대 재차"]):.1f}명({r["그 정류장"]}) | {r["판정"]} |')
        a('')
        a('- 판정 기준(워크북 「가정」): 피크 대당 재차가 정원 50명을 넘으면 증회 검토, 좌석 24석과 정원 사이면 피크 배차 조정 검토, 좌석 안이고 '
          '운행 1회당 최대 재차가 좌석의 75%보다 작으면 여유. 토요일 하루치라 평일 판단은 다시 확인해야 함.')
    else:
        a(f'- STCIS 방향별 값 {NA}.')
    a('')
    a('### 2.4 배차 간격과 기다림(현행 시간표)')
    a('')
    a('| 지표 | ' + ' | '.join(f'{nt} 밤' for _, nt in nts) + ' |'); a('|---|' + '---|' * len(nts))
    a('| 평균 첫 대기(분) | ' + ' | '.join((f'{prec[nt]["b"]["mean_wait"]:.2f}(긴 쪽 {prec[nt]["rank_w"]}위/{prec[nt]["nroutes"]})' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('| 20분 넘게 기다리는 비율 | ' + ' | '.join((f'{pct(prec[nt]["b"]["p_gt20"])}(큰 쪽 {prec[nt]["rank_p"]}위)' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('| 막차 뒤라 못 탄 승객(명/밤) | ' + ' | '.join((f'{prec[nt]["b"]["stranded"]:.2f}' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('| 만차로 지나친 승객(명/밤) | ' + ' | '.join((f'{prec[nt]["b"]["passed"]:.2f}' if prec.get(nt) else NA) for _, nt in nts) + ' |')
    a('')
    if len(crow):
        a(f'- 배차 간격 변동계수(CV, 정류소별 간격 표준편차 ÷ 평균의 중앙값) {float(crow["CV_정류소중앙값"].iloc[0]):.3f}(14개 노선 중앙값 {cv_med:.3f}). '
          f'실측 버스 위치 {int(crow["밤수"].iloc[0])}밤.')
    a('- 기다림: 정밀 평가기(sim_v1, 갈아타기 포함) 800밤 평균, 2026년 8~10월 수요, 구간 흔들림 k 0.25. 순위는 14개 노선 가운데.')
    a('')

    a('## 3. 최적화 안의 효과')
    a('')
    a('### 3.1 시간표(최종 안)')
    a('')
    a('- 최종 안: ' + ' 및 '.join(nt for _, nt in nts) + ' 밤 각각 하나(시간표 파일은 부록 A). 운행 수는 그대로 두고 출발 시각만 바꿈.')
    a('')
    a(f'![{rt} 출발 시각]({figref(figs["tt"])}){{width=16cm}}')
    a('')
    a('| 지표(800밤) | ' + ' | '.join(f'{nt} 현행 → 안 | 차이 ± 표준오차' for _, nt in nts) + ' |')
    a('|---|' + '---|---|' * len(nts))
    for key, lab, fm_ in (('mean_wait', '평균 첫 대기(분)', lambda v: f'{v:.3f}'), ('p_gt20', '20분 넘는 비율', lambda v: pct(v, 2)),
                          ('stranded', '못 탄 승객(명/밤)', lambda v: f'{v:.2f}'), ('passed', '만차 통과(명/밤)', lambda v: f'{v:.3f}')):
        cells = []
        for _, nt in nts:
            pr = prec.get(nt)
            if pr is None:
                cells += [NA, NA]; continue
            d, se = pr['d'][key], pr['se'][key]
            ds = pct(d, 2, True) + f' ± {se * 100:.2f}' if key == 'p_gt20' else f'{z0(d, 3):+.3f} ± {se:.3f}'
            cells += [f'{fm_(pr["b"][key])} → {fm_(pr["p"][key])}', ds]
        a(f'| {lab} | ' + ' | '.join(cells) + ' |')
    a('')
    for _, nt in nts:
        if same_tt(tt[nt]['base'], tt[nt]['plan']):
            a(f'- {nt}: 최종 안에서 이 노선은 현행 시간표 그대로(다른 노선만 바뀜).')
            continue
        a(f'- {nt} 출발 시각(현행 → 안, 분 차이):')
        for st, lab in labels:
            b = [t for s, t in tt[nt]['base'] if s == st]; p = [t for s, t in tt[nt]['plan'] if s == st]
            if not b and not p:
                a(f'    - {lab}: 이 쪽에서 출발하는 회차 없음(모든 회차가 반대쪽 기점에서 출발)')
            elif len(b) == len(p):
                a(f'    - {lab}: ' + ', '.join(f'{clock(x)}→{clock(y)}({int(round(y)) - int(round(x)):+d})' if int(round(y)) != int(round(x)) else clock(x)
                                         for x, y in zip(b, p)))
            else:
                a(f'    - {lab}: 현행 {", ".join(clock(x) for x in b)} / 안 {", ".join(clock(y) for y in p)}')
    a('')
    a('### 3.2 거점 기다리기')
    a('')
    hb_rows = [(nt, h) for _, nt in nts if holds.get(nt) for h in holds[nt]['rows']]
    if hb_rows:
        a('| 밤 | 거점 정류소 | 기다리는 최대 시간(시각별, 분) | 이 칸만 켰을 때 망 전체 J 변화(훑기, 같은 시간대) |')
        a('|---|---|---|---|')
        for nt, h in hb_rows:
            on = ', '.join(f'{hh:02d}시 {v:.1f}' for hh, v in h['on']) or '-'
            sc = ', '.join(f'{b_} {dj:+.0f} ± {se:.0f}' if abs(dj) >= 10 else f'{b_} {dj:+.1f} ± {se:.1f}' for b_, dj, se in h['scan']) or '(훑기 표에 없음)'
            a(f'| {nt} | {h["nm"]}({h["stop"] + 1}번째, {h["dir"]} 방향) | {on} | {sc} |')
        a('')
    else:
        a(f'- 최종 기다리기 정책에 이 노선의 거점: {NA}.')
        a('')
    for _, nt in nts:
        hd_ = holds.get(nt)
        if hd_ and hd_['net']:
            n_ = hd_['net']
            a(f'- {nt} 망 전체(정책 {hd_["n_hubs"]}곳, 표 s{hd_["seed"]}): 기다리기 없음 대비 J {n_["dJ"]:+.1f} ± {n_["se"]:.1f}, '
              f'갈아탈 때 대기 {n_["dxw"]:+.3f}분, 하룻밤 기다린 버스 {n_["hold_min"]:.1f}분(새 밤 1,600벌).')
    a(f'- 노선별 효과: {NA}. 기다리기 효과는 갈아타는 다른 노선 승객에게 나타나 망 전체로만 셈. J는 승객 기다림 비용(첫 대기 + 20분 넘는 벌점 + 못 탄 벌점 + 갈아타기 벌점).')
    a(f'- 규칙: 다른 노선 차가 늦어 갈아탈 손님(기댓값 {holds[nts[0][1]]["theta"] if holds.get(nts[0][1]) else 0.3}명 이상)이 오면 표의 최대 시간까지 기다림.')
    a('')
    a('### 3.3 운행 추가')
    a('')
    a('| 안 | ' + ' | '.join(f'{nt} 운행 | {nt} 평균 대기 차이' for _, nt in nts) + ' | 늘어난 운행비(만 원/밤) |')
    a('|---|' + '---|---|' * len(nts) + '---|')
    a('| 현행(대기는 값) | ' + ' | '.join(f'{runs[nt]["base"]}회 | {simp[nt].loc["base", "mean_wait"]:.2f}분' if 'base' in simp[nt].index else f'{runs[nt]["base"]}회 | {NA}' for _, nt in nts) + ' | 0 |')
    for x in ADDS:
        cells = []
        for _, nt in nts:
            e = simp[nt]
            r_ = runs[nt].get(x)
            dv = (e.loc[x, 'mean_wait'] - e.loc['base', 'mean_wait']) if (x in e.index and 'base' in e.index) else None
            cells += [f'{r_}회' if r_ is not None else NA, fx(dv, 2, True) + '분' if dv is not None else NA]
        c_ = add_cost(x)
        a(f'| {x} | ' + ' | '.join(cells) + f' | {fx(c_ / 1e4, 0) if c_ is not None else NA} |')
    a('')
    a('- 안 이름의 숫자는 망 전체 하룻밤 늘린 버스×시간(goal_ext는 콘솔의 증편 약 +200시간/밤 = 목표 우선 확장안). 대기 차이는 간이 평가(sim.py, 40벌, 8~10월 수요, k 0.25).')
    a('- 운행 수가 같아도 그 안에서 출발 시각을 다시 맞춘 노선은 대기가 달라짐.')
    a('- 운행비: 서울시 표준운송원가 정산 단위의 가운데 값(늘어난 운행 대수 × 교대 운전 + 늘어난 차량 × 차량비 + 늘어난 거리 × km 단가), 평일 5, 휴일전날 2 가중. '
      '늘어난 차량 = 그 안을 법정 휴식(여객자동차 운수사업법 시행규칙 제44조의6 제1항: 한 바퀴 뒤 10분, 2시간 이상 15분, 4시간 이상 30분)으로 돌릴 최소 차량 − 현행 차량(10분 쉼). 망 전체 비용(콘솔)과 같은 셈.')
    try:   # 법정 셈으로 현행 시간표에도 차가 더 드는 노선(N30 등)은 운행 수가 같은 안에도 그 증차분이 붙음: 까닭을 적음
        _bx = [(nt, rule_veh(nt, rt, 'base', 'FIXED10'), rule_veh(nt, rt, 'base')) for _, nt in NTS]
        _bx = [(nt, f, l) for nt, f, l in _bx if l > f]
        if _bx:
            a('- 이 노선은 법정 휴식으로 세면 현행 시간표에도 차가 더 듦(' + ', '.join(f'{nt} {f} → {l}대' for nt, f, l in _bx)
              + '). 운행 수가 같은 안에도 그 차이가 늘어난 차량으로 운행비에 들어감(망 전체 셈과 같음).')
    except Exception as e_:
        print('[경고] 현행 법정 차량 비교 줄 못 씀:', e_)
    a('')
    a('### 3.4 새 노선 R2(v2)와의 관계')
    a('')
    if r2rows:
        a('| 후보 | 구간 | 차량 | 정류소 | 이 노선과 겹치는 정류소 | 가장 많이 겹치는 기존 노선 | 들어간 예산 |')
        a('|---|---|---|---|---|---|---|')
        for r in sorted(r2rows.values(), key=lambda r: -r['ov']):
            a(f'| {r["cid"]} | {r["nm"]} | {r["veh"]}대 | {r["ns"]}곳 | {r["ov"]}곳 | {r["mx"]} | {", ".join(r["b"])} |')
        a('')
    else:
        a(f'- 예산 +10, +20, +40에서 고른 새 노선 가운데 이 노선과 정류소가 겹치는 노선: {NA}.')
        a('')
    if al:
        a('| 예산 | 현행 노선만 늘릴 때 이 노선 배분 | 섞을 때(새 노선 + 증차) 이 노선 배분 | 새 노선만 | 가장 좋은 방식 |')
        a('|---|---|---|---|---|')
        for bud, v in al.items():
            a(f'| +{bud}대 | {v["cur"]}대(망 {v["gain_cur"]:.2f}%) | {v["mix"]}대(망 {v["gain_mix"]:.2f}%) | 0대(망 {v["gain_new"]:.2f}%) | '
              f'{ {"mix": "섞기", "new": "새 노선만", "cur": "현행 증차만"}.get(v["best"], v["best"]) } |')
        a('')
        a('- 차량 나누기(설정 base): 늘린 차량을 현행 노선 증차, 새 노선, 둘 섞기로 나눠 본 결과. 괄호 = 그 방식의 망 전체 승객 기다림 비용 J 개선.')
        a("- '새 노선만' 칸은 이 계산(설정 base 한 가지)에서 고른 노선 조합입니다. 채택한 신설 노선 R2 v2는 계산 가정 8가지에서 최대 후회가 가장 작은 조합이라(`decide_final.json`) 노선이 다를 수 있습니다(+10대: 이 표는 C0090, C0050, C0257, 채택안은 C0092, C0263, C0147).")
    a(f'- 새 노선 R2(v2)는 2026년 8~10월 91밤 생활인구와 민감도 8설정의 최대 후회로 고름. +20 안의 효과는 망 전체 값만 있고 노선별 값: {NA}.')
    if n0 is not None and n0 != veh:
        a(f'- 예산 0(차량 재배치, 권하지 않음) 안에서는 이 노선을 {veh}대 → {n0}대로 줄임.')
    a('')

    a('## 4. 계절 민감도(카드 달별 수요)')
    a('')
    a(f'![{rt} 계절]({figref(figs["season"])}){{width=16cm}}')
    a('')
    a('최근 12달(표), 24달(그림):')
    a('')
    hdr = '| 달 | ' + ' | '.join(f'{nt} 밤 승차' for _, nt in nts) + (' | ' + ' | '.join(f'{nt} 대기 차이(분)' for _, nt in nts) if sim_c is not None else '') + ' |'
    a(hdr); a('|---|' + '---|' * (len(nts) * (2 if sim_c is not None else 1)))
    for m in months[-12:]:
        cells = [f'{dem[nt][m]:,.0f}' for _, nt in nts]
        if sim_c is not None:
            for _, nt in nts:
                q = sim_c[(sim_c['nt'] == nt) & (sim_c['demand'] == f'cm{m}')]
                cells.append(f'{z0(float(q["d_mean_wait"].iloc[0]), 3):+.3f}' if len(q) else NA)
        a(f'| {m[:4]}-{m[4:]} | ' + ' | '.join(cells) + ' |')
    a('')
    for nt, up, mu, dn, md in sea:
        a(f'- {nt}: 최근 12달 평균 대비 가장 많은 달 {mu[:4]}-{mu[4:]} {up * 100:+.0f}%, 가장 적은 달 {md[:4]}-{md[4:]} {dn * 100:+.0f}%.')
    for nt, m, r in odd:
        a(f'- {m[:4]}-{m[4:]} {nt}: 망 전체 계절을 빼도 {r * 100:+.0f}%p 낮음: 이 노선만의 변화(우회 운행이나 카드 자료 누락일 수 있음).')
    if sim_c is not None:
        for _, nt in nts:
            q = sim_c[(sim_c['nt'] == nt) & (sim_c['demand'] != 'base')]
            b0 = sim_c[(sim_c['nt'] == nt) & (sim_c['demand'] == 'base')]
            worse = int((q['d_mean_wait'] > 2 * q['se_d_mean_wait']).sum())
            a(f'- {nt} 간이 평가: 달별 평균 대기 차이 {q["d_mean_wait"].min():+.3f} ~ {q["d_mean_wait"].max():+.3f}분, 현행보다 뚜렷이 나쁜 달 {worse}/{len(q)}'
              + (f'(8~10월 기본 수요 {float(b0["d_mean_wait"].iloc[0]):+.3f}분).' if len(b0) else '.'))
        a('- 간이 평가는 이 노선만 돌린 값(sim.py, 갈아타기 없음, 난수 40벌). 정밀 평가와 크기가 다를 수 있어 방향만 봄.')
    else:
        a(f'- 노선별 달별 효과: {NA}(간이 평가를 끔).')
    for _, nt in nts:
        q = ce[(ce['nt'] == nt) & (ce['k'] == 0.25) & ce['key'].astype(str).str.fullmatch(r'\d{6}')]   # 달별만(202412b, cy12 및 molit 뺌)
        if len(q):
            a(f'- {nt} 망 전체(정밀 평가, 달마다 1,000밤): 최종 안의 승객 기다림 비용 J 차이 {q["pct_f1"].min():+.2f}% ~ {q["pct_f1"].max():+.2f}%({len(q)}달, 모두 줄어듦)'
              if (q['pct_f1'] < 0).all() else f'- {nt} 망 전체(정밀 평가): J 차이 {q["pct_f1"].min():+.2f}% ~ {q["pct_f1"].max():+.2f}%({len(q)}달)')
    a('')

    a('## 5. 운행비와 요금 수입(하룻밤, 한 주 가중)')
    a('')
    a('| 항목 | 낮음 | 가운데 | 높음 |'); a('|---|---|---|---|')
    a(f'| 정산 운행비(만 원) | {cost["lo"] / 1e4:,.0f} | {cost["mid"] / 1e4:,.0f} | {cost["hi"] / 1e4:,.0f} |')
    a(f'| 요금 수입(만 원) | {rev["lo"] / 1e4:,.0f} | {rev["mid"] / 1e4:,.0f} | {rev["hi"] / 1e4:,.0f} |')
    a(f'| 요금 회수율 | {rec["bad"] * 100:.0f}%(나쁜 쪽) | {rec["mid"] * 100:.0f}% | {rec["good"] * 100:.0f}%(좋은 쪽) |')
    a('')
    a(f'- 운행비 = 운행 대수 {veh}대 × 밤 한 교대 {U["shift"]:,.0f}원 + 하룻밤 거리 {km:,.0f} km × {U["km_cost"]:,.1f}원'
      f'(가운데는 차량 {U["own"]:,.0f}원/대, 높음은 밤 및 휴일 가산 {U["extra"]:,.0f}원/대를 더함).')
    a(f'- 요금 수입 = 밤 승차 {ride:,.0f}건 × 승차 1건당 {F["lo"]:,.0f} / {F["mid"]:,.0f} / {F["hi"]:,.0f}원. 밤 승차는 망 전체 {Bn:,.0f}건(카드 최근 1년 하루 평균)에 '
      f'이 노선 비중 {shr * 100:.1f}%(카드 최근 1년, 평일 5, 휴일전날 2 가중)를 곱함.')
    a(f'- 회수율 범위: 좋은 쪽 = 높은 수입 ÷ 낮은 운행비, 나쁜 쪽 = 낮은 수입 ÷ 높은 운행비. 망 전체 가운데 {net_rec * 100:.1f}%.')
    a(f'- 최종 시간표 안은 운행 수가 같아 정산 운행비 변화 없음. 노선별 요금 수입 변화: {NA}(늘어난 승차는 망 전체로만 셈).')
    a('')

    a('## 6. 권고')
    a('')
    a('| 항목 | 근거 | 권고 |'); a('|---|---|---|')
    for r in rec_rows:
        a(f'| {r[0]} | {r[1]} | {r[2]} |')
    a('')
    a('- 권고는 부록 B의 규칙으로 숫자에서 바로 정함. 시범 적용 뒤 카드 승차와 버스 위치로 다시 확인.')
    a('')

    a('## 부록 A. 근거 파일')
    a('')
    alias = [('[가공]', rel(D) + '/'), ('[결과]', rel(L) + '/'), ('[R2]', rel(RR) + '/')]
    a('폴더 줄임: ' + ', '.join(f'{k} = {v}' for k, v in alias))
    a('')
    a('| 항목 | 파일 |'); a('|' + '-' * 20 + '|' + '-' * 40 + '|')   # 칸 너비 1:2로 고정(내용 길이에 따라 첫 칸이 좁아지지 않게)
    grp = {}
    for what, p in S.rows:
        for k, v in alias:
            if p.startswith(v):
                p = f'{k} {p[len(v):]}'
                break
        grp.setdefault(what, []).append(p)
    for what, ps in grp.items():
        a(f'| {what} | ' + '<br>'.join(ps) + ' |')
    a('')
    a('## 부록 B. 셈 방법, 권고 규칙, 한계')
    a('')
    a('- 운행 1회 = 한 바퀴(기점 → 회차 → 기점). 출발 시각은 0 = 자정 기준 분, 시간표 파일의 값을 그대로 씀.')
    a('- 정밀 평가: sim_v1(환승 포함) 같은 난수 800밤 대응 표본 비교. 표준오차 = 대응 표본 차이의 표준편차 ÷ √800.')
    a('- 간이 평가: sim.py(eval_v6와 같은 설정: 출발 흔들림 1.1분, 현행과 같은 노선은 남은 몫 0.78분, 첫차 전 30분). 노선마다 난수를 따로 써 이 노선만 돌려도 값이 같음.')
    a('- 권고 규칙: 시간표 = 평균 대기 차이가 표준오차 2배보다 크게 음수면 적용, 배차 간격 = 변동계수가 14개 노선 중앙값보다 크면 관리 대상, '
      '혼잡 = STCIS 판정 그대로, 증차 = R2 차량 나누기 +20대에서 이 노선 배분이 있으면 후보, 계절 = 최근 12달 최대 달이 평균보다 10% 이상 크면 임시 증회 검토, 이 노선만 낮은 달 = 달별 변화에서 망 전체 변화를 빼고 −15%p 이하, '
      'R2 = +20 안의 새 노선이 이 노선과 정류소 10곳 이상 겹치면 함께 조정, 운행비 = 요금 회수율을 망 평균과 비교.')
    a('- 한계: 재차는 토요일 하루치. 기다리기, R2, 요금 수입 변화는 망 전체 값만 있음. 결과는 모형 값이며 시범 운영으로 확인해야 함.')
    a('- 출처: 생활인구와 생활이동은 서울특별시·KT, 서울시 통신데이터(R2 후보와 평가). 교통카드는 국토교통부(공공데이터포털 15142057), STCIS. 버스 위치와 승하차는 TOPIS.')
    a('')
    md = os.path.join(OUT, f'{rt}_노선분석.md')
    open(md, 'w', encoding='utf-8').write(minus('\n'.join(w)) + '\n')
    print(f'[md] {rel(md)}', flush=True)
    return md


def build_pdf(md, tries=3):
    py = sys.executable
    for k in range(tries):
        r = subprocess.run([py, os.path.join(HERE, 'build_report.py'), md], capture_output=True, text=True, encoding='utf-8', errors='replace',
                           env={**os.environ, 'PYTHONUTF8': '1'})
        print(r.stdout[-1500:], flush=True)
        if r.returncode == 0:
            return True
        print(r.stderr[-1500:], flush=True)
        if k + 1 < tries:
            print(f'[다시] PDF 만들기 실패: 60초 뒤 다시({k + 1}/{tries})', flush=True)
            time.sleep(60)
    return False


def shared(nts):
    R_p = os.path.join(D, 'routes.json')
    plans, plan_src = final_plans()
    sh = {'R': json.load(open(R_p, encoding='utf-8')), 'P_routes': R_p, 'plans': plans, 'plan_src': plan_src}
    sh['lens'] = pd.read_csv(P_LEN, encoding='utf-8-sig', usecols=['노선', 'length', 'stStationNm', 'edStationNm', 'firstBusTm', 'lastBusTm'])
    sh['stop_hour'] = pd.read_parquet(os.path.join(D, 'stop_hour.parquet'))
    sh['stcis'] = {n: sheet(n) for n in ('노선_요약', '노선방향_요약', '시간대별_피크', '정류장별_재차')}
    sh['cv'] = pd.read_csv(P_CV, encoding='utf-8-sig')
    sh['prec'] = {nt: pd.read_csv(os.path.join(L, ROUTE_CSV[nt])) for _, nt in nts}
    sh['r2'] = json.load(open(P_R2, encoding='utf-8'))
    sh['pool'] = r2_pool()
    sh['alloc'] = pd.read_csv(P_ALLOC)
    sh['months'] = card_months()
    rts = sorted(sh['R'])
    sh['cm'] = {(m, nt): lam_sum(f'_cm{m}', nt, rts) for m in sh['months'] for _, nt in nts}
    cy = {nt: lam_sum('_cy12', nt, rts) for nt in WK}
    wk = {rt: sum(WK[nt] * cy[nt][rt] for nt in WK) / sum(WK.values()) for rt in rts}
    tot = sum(wk.values())
    sh['cy12_share'] = {rt: v / tot for rt, v in wk.items()}
    sh['fare'] = json.load(open(P_FARE, encoding='utf-8'))
    sh['obs'] = n_obs()
    sh['p_card_eval'] = os.path.join(L, 'card_eval_summary_plans.csv')
    sh['card_eval'] = pd.read_csv(sh['p_card_eval'], encoding='utf-8-sig')
    return sh


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--route', nargs='*', default=[])
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--nt', choices=['wd', 'he'])
    ap.add_argument('--no-pdf', action='store_true')
    ap.add_argument('--no-sim', action='store_true', help='계절 간이 평가를 하지 않음')
    ap.add_argument('--resim', action='store_true', help='계절 간이 평가를 새로 돌림')
    ap.add_argument('--seeds', type=int, default=40)
    ap.add_argument('--workers', type=int, default=3)
    args = ap.parse_args()
    nts = tuple(x for x in NTS if args.nt in (None, x[0]))
    sh = shared(nts)
    rts = sorted(sh['R']) if args.all else args.route
    if not rts:
        sys.exit('--route N13 또는 --all')
    bad = [r for r in rts if r not in sh['R']]
    if bad:
        sys.exit(f'[ERROR] 없는 노선: {bad} (있는 노선: {", ".join(sorted(sh["R"]))})')
    for rt in rts:
        md = build_route(rt, args, nts, sh)
        if not args.no_pdf:
            build_pdf(md)


if __name__ == '__main__':
    main()
