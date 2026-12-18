# -*- coding: utf-8 -*-
"""심야 DRT 배치 시뮬레이션: 결과 모으기, 보고서 및 콘솔 자료

읽는 것: 결과메모/2단계_최적화_운행일/drt_grid_<구역>.csv 및 drt_sens_Z1.csv (drt_sim.py), 02_가공데이터/심야DRT/ (drt_prep.py),
         03_결과물/3단계_막차계산기/data/fare_offset.json (운행비 단가: 요금수입_순비용.md와 같은 셈), console.json (공백 동쌍 및 정류소 없는 동)
쓰는 것(결과메모/2단계_최적화_운행일/):
  drt_grid_summary.csv  구역, 밤 유형, 전환율 및 차량 수마다 밤 30개를 모은 지표와 1인당 비용
  drt_recommend.csv     구역, 밤 유형 및 전환율마다 권장 차량 수(처리율 95% 이상, 나쁜 밤 10%도 90% 이상인 가장 적은 수)
  drt_sens_summary.csv  시범 구역 민감도 / drt_hubs.csv 갈아타는 N정류소별 연계 요청 / drt_zone_demand.csv 구역 후보 수요
  drt_보고서.md, drt_그림1_처리율.png 및 drt_그림2_비용서비스.png (pdf는 scripts/docs/build_report.py)
  03_결과물/3단계_막차계산기/data/console_drt.json  콘솔용(구역 = 행정동 코드, 차량 수별 지표)
비용(차 1대 하룻밤 고정비 + 차-km × km 단가, 2024 서울 표준운송원가. 버스 값을 승합차에 쓴 곳은 크게 잡힘):
  낮음   근무 5시간 × 시간 단가(시급 × 2.0 연장 및 야간 가산 × (1 + 4대보험 + 퇴직 1/12))
  가운데 운전직 밤 한 교대(표11 운전직 ÷ 2), 차량 보유비 뺌
  높음   가운데 + 밤 가산(휴일전날은 휴일근로 가산도) + 보유비(버스 값)
사용: PYTHONUTF8=1 python scripts/opt2/drt_report.py
"""
import glob, json, os, shutil, subprocess, sys, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drt_sim as S      # noqa: E402
import drt_prep as PR    # noqa: E402

PROJ, DATA, LOGS = S.PROJ, S.DATA, S.LOGS
APPDATA = os.path.join(PROJ, '03_결과물', '3단계_막차계산기', 'data')
OUT_JSON = os.path.join(APPDATA, 'console_drt.json')
FO = os.path.join(APPDATA, 'fare_offset.json')
OLD = os.path.join(PROJ, '_이전판', 'DRT_이전판')
MD = os.path.join(LOGS, 'drt_보고서.md')
FIG1 = os.path.join(LOGS, 'drt_그림1_처리율.png')
FIG2 = os.path.join(LOGS, 'drt_그림2_비용서비스.png')

WORK_H = 5.0                 # 낮음: 근무 시간(01~05시 운행 + 나가기 및 들어오기)
FARE = 2500.0                # 가정: DRT 요금 = N버스 교통카드 일반 요금
P_BASE = 0.10
NTN = {'he': '휴일전날', 'wd': '평일'}
INK, MUTE, GRID = '#191919', '#666666', '#d9d9d9'
C_NT = {'he': '#257de0', 'wd': '#f47230'}
C_P = {0.05: '#84b9f3', 0.10: '#257de0', 0.20: '#0f4a96'}
VN = {'base': '기본', 'wmax10': '최대 대기 10분', 'wmax20': '최대 대기 20분', 'detour03': '우회 30%', 'detour10': '우회 100%', 'cap4': '자리 4석',
      'cap12': '자리 12석', 'dwell60': '승하차 60초', 'kcand12': '가까운 차 12대만 봄', 'inonly': '구역 안 이동만', 'feederonly': '연계 이동만'}


def backup(p):
    if os.path.exists(p):
        os.makedirs(OLD, exist_ok=True)
        b, e = os.path.splitext(os.path.basename(p))
        shutil.copy2(p, os.path.join(OLD, f'{b}_{time.strftime("%Y%m%d_%H%M%S", time.localtime(os.path.getmtime(p)))}{e}'))


def costs():
    J = json.load(open(FO, encoding='utf-8'))
    u = J['unit_cost']
    hour = u['wage'] * 2.0 * (1 + u['ins'] + 1 / 12)
    fix = {}
    for nt in S.NTS:
        add = u['night_x'] + (u['hol_x'] if nt == 'he' else 0.0)
        fix[nt] = {'lo': WORK_H * hour, 'mid': u['shift'], 'hi': u['shift'] + add + u['own'], 'add': add}
    return {'fix': fix, 'km': u['km_cost'], 'fuel_km': u['fuel_km'], 'hour': hour, 'wage': u['wage'], 'ins': u['ins'], 'drv_day': u['drv_day'],
            'shift': u['shift'], 'own': u['own'], 'night_x': u['night_x'], 'hol_x': u['hol_x'], 'nbus_night': u['veh_night']['mid'],
            'nbus_veh': J['n_vehicles'], 'nbus_ride': J['ride']['per_night'],
            'nbus_board': u['veh_night']['mid'] * J['n_vehicles'] / J['ride']['per_night'], 'made': J['made']}


def agg_one(g, V, nt, K):
    s = g.served.sum()
    fk = g.srv_k1 + g.srv_k2
    srv, vkm = g.served.mean(), g.vkm.mean()
    r = {'nights': len(g), 'req': g.req.mean(), 'served': srv, 'rate': s / max(1, g.req.sum()),
         'rate10': float(np.percentile(g.served / g.req.clip(lower=1), 10)),
         'wait': (g.wait_mean * g.served).sum() / s, 'wait90': g.wait_p90.mean(), 'ride': (g.ride_mean * g.served).sum() / s,
         'direct': (g.direct_mean * g.served).sum() / s, 'detour': (g.detour_mean * g.served).sum() / s,
         'util': g.util.mean(), 'span': g.span_h.mean(), 'vkm': vkm, 'empty': g.vkm_empty.sum() / g.vkm.sum(),
         'occ': g.pax_km.sum() / g.vkm.sum(), 'pax_veh': srv / V, 'pax_vh': (g.served / (V * g.span_h)).mean(),
         'taxi': g.taxi_sum.sum() / s, 'feeder': fk.sum() / s,
         'bus_wait': (g.bus_wait_mean.fillna(0) * fk).sum() / fk.sum() if fk.sum() else np.nan,
         'srv_in': g.srv_k0.mean(), 'srv_out': g.srv_k1.mean(), 'srv_into': g.srv_k2.mean()}
    for k in ('lo', 'mid', 'hi'):
        r[f'night_{k}'] = V * K['fix'][nt][k] + vkm * K['km']
        r[f'cost_{k}'] = r[f'night_{k}'] / srv if srv else np.nan
    r['net_mid'] = r['cost_mid'] - FARE
    return r


def summarize(G, keys, K):
    rows = []
    for k, g in G.groupby(keys):
        d = dict(zip(keys, k))
        d.update(agg_one(g, d['V'], d['nt'], K))
        rows.append(d)
    return pd.DataFrame(rows)


def recommend(A, keys):
    ok = A[(A.rate >= 0.95) & (A.rate10 >= 0.90)]
    return ok.sort_values('V').groupby(keys, as_index=False).head(1).sort_values(keys).reset_index(drop=True)


def evidence():
    """구역 후보마다 콘솔 공백 동쌍 중 닿는 수와 안에 있는 수, 정류소 없는 동 순위"""
    J = json.load(open(S.CONSOLE, encoding='utf-8'))
    pairs = sorted(J['pairs'], key=lambda r: -r['trips'])
    nost = sorted(J['nostop'], key=lambda r: -r['trips'])
    code = {d['n']: d['c'] for d in J['dongs']}
    nm = {d['c']: d['n'] for d in J['dongs']}
    out = {}
    for zid, zname, parts in PR.CANDIDATES:
        cs = {code[f'{gu} {d}'] for gu, ds in parts for d in ds if f'{gu} {d}' in code}
        out[zid] = {'touch': sum(1 for r in pairs if r['o'] in cs or r['d'] in cs), 'inside': sum(1 for r in pairs if r['o'] in cs and r['d'] in cs),
                    'nostop': [(i + 1, nm[r['c']].split()[-1]) for i, r in enumerate(nost) if r['c'] in cs],
                    'top': [(i + 1, nm[r['o']].split()[-1], nm[r['d']].split()[-1]) for i, r in enumerate(pairs[:20]) if r['o'] in cs and r['d'] in cs]}
    return out, len(pairs)


def hub_usage(zones, nights=30, p=P_BASE):
    """갈아타는 N정류소별 연계 요청(전환율 p, 밤 평균): 배차 전 요청 기준, 격자와 같은 난수"""
    import taxi_fare
    hw = S.headways()
    rows = []
    for z in zones:
        Z = S.load_zone(z['id'])
        M = np.load(os.path.join(DATA, f'mat_{z["id"]}.npz'))
        for nt in S.NTS:
            mults = S.night_mults(nt, nights)
            cnt, used = {}, {}
            for ni in range(nights):
                q = S.gen_night(Z, nt, ni, mults[ni], hw, taxi_fare.fare)
                sel = (q['u'] < p / S.PMAX - 1e-12) & ~q['walk'] & (q['kind'] > 0)
                hp = np.where(q['kind'] == 1, q['D'], q['P'])[sel]
                for h, r in zip(hp, q['route'][sel]):
                    cnt[int(h)] = cnt.get(int(h), 0) + 1
                    used.setdefault(int(h), {})
                    used[int(h)][r] = used[int(h)].get(r, 0) + 1
            tot = sum(cnt.values())
            for h in np.nonzero(M['kind'] == 1)[0]:
                c = cnt.get(int(h), 0)
                rows.append({'zone': z['id'], 'nt': nt, 'pt': int(h), 'hub': str(M['hub_name'][h]), 'sid': str(M['hub_sid'][h]),
                             'x': float(M['hub_lon'][h]), 'y': float(M['hub_lat'][h]), 'routes': str(M['hub_routes'][h]),
                             'used': ' '.join(r for r, _ in sorted(used.get(int(h), {}).items(), key=lambda x: -x[1])),
                             'per_night': c / nights, 'share': c / tot if tot else 0.0})
    return pd.DataFrame(rows)


def zone_geo(zid):
    M = np.load(os.path.join(DATA, f'mat_{zid}.npz'))
    m = M['straight'] > 500
    D, T = M['D'].astype(np.float64), M['T'].astype(np.float64)
    circ = float(np.median(D[0, 1][m] / M['straight'][m]))
    spd = {nt: float(D[a, 0:4][:, m].sum() / T[a, 0:4][:, m].sum() * 3.6) for a, nt in enumerate(S.NTS)}
    return circ, spd


def demand_bands(zid, nt):
    d = pd.read_csv(os.path.join(DATA, f'dem_{zid}.csv'), dtype={'hour': str}, keep_default_na=False)
    d = d[(d.nt == nt) & d.kind.isin([0, 1, 2])]
    s = d.groupby('hour').per_night.sum()
    return (s / s.sum()).to_dict()


def run_test():
    r = subprocess.run([sys.executable, os.path.join(HERE, 'test_drt_sim.py')], capture_output=True, text=True, encoding='utf-8')
    return r.returncode, [x for x in r.stdout.splitlines() if x.strip()]


# 그림
def fonts():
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
    return plt


def style(ax):
    for s in ('top', 'right'):
        ax.spines[s].set_visible(False)
    for s in ('left', 'bottom'):
        ax.spines[s].set_color(MUTE)
        ax.spines[s].set_linewidth(0.8)
    ax.tick_params(colors=MUTE, labelsize=7.5)
    ax.grid(True, color=GRID, lw=0.6)
    ax.set_axisbelow(True)


def fig_rate(A, R, zones):
    plt = fonts()
    fig, axs = plt.subplots(3, 2, figsize=(6.5, 7.0), dpi=220)
    for k, (ax, z) in enumerate(zip(axs.flat, zones)):
        style(ax)
        ax.axhline(95, color='#8c8c8c', lw=0.9, ls=(0, (4, 3)))
        top = 0
        for nt in ('he', 'wd'):
            d = A[(A.zone == z['id']) & (A.nt == nt) & np.isclose(A.p, P_BASE)].sort_values('V')
            ax.plot(d.V, d.rate * 100, color=C_NT[nt], lw=1.8, marker='o', ms=3, label=NTN[nt])
            top = max(top, d.V.max())
        for nt in ('he', 'wd'):
            r = R[(R.zone == z['id']) & (R.nt == nt) & np.isclose(R.p, P_BASE)]
            if len(r):
                v, y = int(r.V.iloc[0]), float(r.rate.iloc[0]) * 100
                ax.plot([v], [y], marker='o', ms=7, mfc=C_NT[nt], mec='white', mew=1.6, zorder=5)
                ax.annotate(f'{NTN[nt]} {v}대', (v, y), xytext=(6, -13 if nt == 'he' else -24), textcoords='offset points', fontsize=7.5, color=INK)
        ax.set_xlim(0, top * 1.08)
        ax.set_ylim(0, 104)
        ax.set_title(f'{z["id"]} {z["name"]}', fontsize=9, color=INK, loc='left')
        if k >= 4:
            ax.set_xlabel('차량 수(대)', fontsize=8, color=MUTE)
        if k % 2 == 0:
            ax.set_ylabel('처리율(%)', fontsize=8, color=MUTE)
    from matplotlib.lines import Line2D
    h, l = axs.flat[0].get_legend_handles_labels()
    h += [Line2D([], [], color='#8c8c8c', lw=0.9, ls=(0, (4, 3))), Line2D([], [], ls='none', marker='o', ms=7, mfc='#8c8c8c', mec='white', mew=1.6)]
    l += ['처리율 95%', '권장 차량 수']
    fig.legend(h, l, loc='upper left', bbox_to_anchor=(0.0, 0.962), ncol=4, frameon=False, fontsize=7.5, handlelength=2.2)
    fig.suptitle(f'차량 수에 따른 처리율(전환율 {P_BASE:.0%} 가정, 밤 30개)', x=0.01, y=0.995, ha='left', fontsize=9.5, color=INK)
    fig.text(0.01, 0.004, '처리율 = 배차된 요청 ÷ 요청. 출처: 서울특별시·KT, 서울시 통신데이터(생활이동 OD), 서울시 TOPIS 도로 속도', fontsize=6.5, color=MUTE)
    fig.tight_layout(rect=(0, 0.015, 1, 0.94), h_pad=1.0, w_pad=1.0)
    fig.savefig(FIG1)
    plt.close(fig)


def fig_cost(A, R, zones, K):
    plt = fonts()
    fig, axs = plt.subplots(3, 2, figsize=(6.5, 7.0), dpi=220, sharey=True)
    ytop = 0
    for k, (ax, z) in enumerate(zip(axs.flat, zones)):
        style(ax)
        d0 = A[(A.zone == z['id']) & (A.nt == 'he')]
        taxi = (d0.taxi * d0.served).sum() / d0.served.sum() / 1000
        ymax = 0
        for p in S.P_LEVELS:
            d = d0[np.isclose(d0.p, p)].sort_values('V')
            ax.plot(d.rate * 100, d.cost_mid / 1000, color=C_P[p], lw=1.8, marker='o', ms=3, label=f'전환율 {p:.0%}')
            r = R[(R.zone == z['id']) & (R.nt == 'he') & np.isclose(R.p, p)]
            if len(r):
                x, y = r.rate.iloc[0] * 100, r.cost_mid.iloc[0] / 1000
                ax.plot([x], [y], marker='o', ms=7, mfc=C_P[p], mec='white', mew=1.6, zorder=5)
            ymax = max(ymax, d.cost_mid.max() / 1000)
        ax.axhline(taxi, color='#8c8c8c', lw=0.9, ls=(0, (4, 3)))
        ax.annotate(f'같은 구간 택시 {taxi:.1f}', (2, taxi), xytext=(0, -3), textcoords='offset points', fontsize=7, color=MUTE, va='top')
        ax.set_xlim(0, 103)
        ytop = max(ytop, ymax, taxi)
        ax.set_title(f'{z["id"]} {z["name"]}', fontsize=9, color=INK, loc='left')
        if k >= 4:
            ax.set_xlabel('처리율(%)', fontsize=8, color=MUTE)
        if k % 2 == 0:
            ax.set_ylabel('1인당 비용(천 원)', fontsize=8, color=MUTE)
    axs.flat[0].set_ylim(0, ytop * 1.08)
    from matplotlib.lines import Line2D
    h, l = axs.flat[0].get_legend_handles_labels()
    h += [Line2D([], [], ls='none', marker='o', ms=7, mfc='#8c8c8c', mec='white', mew=1.6), Line2D([], [], color='#8c8c8c', lw=0.9, ls=(0, (4, 3)))]
    l += ['권장 차량 수', '같은 구간 택시 요금']
    fig.legend(h, l, loc='upper left', bbox_to_anchor=(0.0, 0.962), ncol=5, frameon=False, fontsize=7.5, handlelength=2.0, columnspacing=1.2)
    fig.suptitle('비용-서비스 곡선(휴일전날, 1인당 비용 가운데 값, 점 하나 = 차량 수 하나)', x=0.01, y=0.995, ha='left', fontsize=9.5, color=INK)
    fig.text(0.01, 0.004, f'1인당 비용 = (차량 수 × 운전직 밤 한 교대 {K["shift"]:,.0f}원 + 차-km × {K["km"]:.0f}원) ÷ 태운 사람. 왼쪽 점이 차가 적은 안',
             fontsize=6.5, color=MUTE)
    fig.tight_layout(rect=(0, 0.015, 1, 0.94), h_pad=1.0, w_pad=1.0)
    fig.savefig(FIG2)
    plt.close(fig)


# 글
def won(x):
    return f'{x:,.0f}'


def man(x):
    return f'{x / 1e4:,.0f}만'


def table(cols, rows, align, w=None, cap=None):
    """pandoc 파이프 표. w = 칸마다 대시 수(긴 표는 이 비율로 칸 너비가 정해짐), cap = 표 위 설명(다음 표와 같은 쪽에 붙음)"""
    w = w or [3] * len(cols)
    sep = ['-' * (n - 1) + ':' if a.endswith(':') else '-' * n for a, n in zip(align, w)]
    out = (['Table: ' + cap, ''] if cap else []) + ['| ' + ' | '.join(cols) + ' |', '| ' + ' | '.join(sep) + ' |']
    return out + ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows] + ['']


def main():
    t0 = time.time()
    K = costs()
    zones = json.load(open(os.path.join(DATA, 'zones.json'), encoding='utf-8'))
    G = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(os.path.join(LOGS, 'drt_grid_Z*.csv')))], ignore_index=True)
    A = summarize(G, ['zone', 'nt', 'p', 'V'], K)
    R = recommend(A, ['zone', 'nt', 'p'])
    SA = summarize(pd.read_csv(os.path.join(LOGS, 'drt_sens_Z1.csv')), ['variant', 'nt', 'p', 'V'], K)
    SR = recommend(SA, ['variant', 'nt', 'p'])
    C = pd.read_csv(os.path.join(DATA, 'zone_candidates.csv'))
    EV, npairs = evidence()
    nights = json.load(open(os.path.join(DATA, 'nights.json'), encoding='utf-8'))
    NM = pd.read_csv(os.path.join(DATA, 'night_mult.csv'))
    ny = len(nights['months'])
    per_year = {'he': nights['nights']['휴일전날'] / ny * 12, 'wd': nights['nights']['평일'] / ny * 12}
    H = hub_usage(zones)
    geo = {z['id']: zone_geo(z['id']) for z in zones}
    bands = demand_bands('Z1', 'he')
    rc, test_lines = run_test()
    for f, df in (('drt_grid_summary.csv', A), ('drt_recommend.csv', R), ('drt_sens_summary.csv', SA), ('drt_hubs.csv', H), ('drt_zone_demand.csv', C)):
        df.round(4).to_csv(os.path.join(LOGS, f), index=False, encoding='utf-8-sig')
    fig_rate(A, R, zones)
    fig_cost(A, R, zones, K)

    def rec(z, nt, p=P_BASE, T=R, col='zone'):
        r = T[(T[col] == z) & (T.nt == nt) & np.isclose(T.p, p)]
        return r.iloc[0] if len(r) else None

    def at(z, nt, V, p=P_BASE):
        r = A[(A.zone == z) & (A.nt == nt) & np.isclose(A.p, p) & (A.V == V)]
        return r.iloc[0] if len(r) else None

    h1, w1 = rec('Z1', 'he'), rec('Z1', 'wd')
    c1 = C[C.zone == 'Z1'].set_index('nt')
    oth = R[np.isclose(R.p, P_BASE) & (R.nt == 'he') & (R.zone != 'Z1')]
    sv = {v: (rec(v, 'he', T=SR, col='variant'), rec(v, 'wd', T=SR, col='variant')) for v in VN}
    year_all = h1.night_mid * per_year['he'] + w1.night_mid * per_year['wd']
    made = time.strftime('%Y-%m-%d %H:%M')
    Lh = [f'- 질문: 01~04시에 N버스로 한 번에 못 가는 2km 넘는 이동이 몰린 구역에 수요응답형(DRT) 승합차를 몇 대 두면, 얼마나 태우고 1인당 얼마가 드는가. '
          '검색 수요 자료가 아직 없어 생활이동 OD로 대신했습니다.',
          f'- 수요: 시범 구역 Z1(강남과 서초 축, 8개 동)의 DRT 대상 이동은 휴일전날 밤 평균 {c1.loc["he", "eligible"]:,.0f}건, 평일 {c1.loc["wd", "eligible"]:,.0f}건입니다. '
          f'구역 안 이동은 {c1.loc["he", "k0_in"]:,.0f}건({c1.loc["he", "k0_in"] / c1.loc["he", "eligible"]:.0%})이고 나머지는 구역 밖으로 나가거나 들어오는 이동이라 '
          'DRT와 N버스를 갈아탑니다. 이 중 몇 %가 DRT를 탈지(전환율)는 자료가 없어 5, 10, 20%로 두었습니다.',
          f'- 권장(전환율 10% 가정, 처리율 95% 이상이고 나쁜 밤 10%도 90% 이상인 가장 적은 차량 수): Z1 휴일전날 **{int(h1.V)}대**, 평일 **{int(w1.V)}대**. '
          f'하룻밤 {h1.served:,.0f}명, {w1.served:,.0f}명을 태우고 평균 기다림 {h1.wait:.1f}분, {w1.wait:.1f}분, 차내 {h1.ride:.1f}분, {w1.ride:.1f}분입니다.',
          f'- 비용: 승객 1인당 {won(h1.cost_mid)}원, {won(w1.cost_mid)}원(가운데: 운전직 밤 한 교대 + 거리비, 차량 보유비 뺌)입니다. 같은 DRT 구간 택시 요금 '
          f'{won(h1.taxi)}원의 {h1.cost_mid / h1.taxi:.1f}배, N버스 승차 1건 운행비 {won(K["nbus_board"])}원(보유비 포함)의 {h1.cost_mid / K["nbus_board"]:.1f}배입니다. '
          f'운전직을 근무 시간 단가로 셈하면(낮음) {won(h1.cost_lo)}원으로 택시 요금보다 {"낮습니다" if h1.cost_lo < h1.taxi else "높습니다"}.',
          f'- 하룻밤 운행비(가운데)는 휴일전날 {man(h1.night_mid)} 원, 평일 {man(w1.night_mid)} 원입니다. 1년(휴일전날 {per_year["he"]:.0f}밤, 평일 {per_year["wd"]:.0f}밤)이면 '
          f'{year_all / 1e8:.1f}억 원, 휴일전날만 돌리면 {h1.night_mid * per_year["he"] / 1e8:.1f}억 원입니다(요금 수입 빼기 전).',
          f'- N버스 연계: 태운 사람의 {h1.feeder:.0%}가 DRT와 N버스를 갈아타는 이동입니다. 갈아탈 때 N버스 기다림 기대값(배차 간격의 절반)이 {h1.bus_wait:.0f}분이라 '
          'DRT 내림을 N버스 도착에 맞추는 것이 다음 과제입니다.',
          f'- 합승은 적습니다. 평균 재차(직행 거리 기준)가 {h1.occ:.1f}명이고, 자리를 4석이나 12석으로 바꿔도 권장 차량 수가 '
          f'{"같습니다" if sv["cap4"][0].V == h1.V and sv["cap12"][0].V == h1.V else "조금 바뀝니다"}. '
          f'승하차가 60초(기본 30초)면 휴일전날 {int(sv["dwell60"][0].V - h1.V)}대, 최대 대기가 10분(기본 15분)이면 {int(sv["wmax10"][0].V - h1.V)}대가 더 필요합니다.',
          f'- 다른 공백 구역 5곳(Z2~Z6)은 휴일전날 {int(oth.V.min())}~{int(oth.V.max())}대면 되지만 1인당 비용(가운데)이 {won(oth.cost_mid.min())}~{won(oth.cost_mid.max())}원으로 '
          'Z1보다 큽니다. 1인당 비용은 시범 구역 Z1이 가장 낮습니다.', '']
    L = ['---', 'title: "심야 DRT 배치 시뮬레이션"',
         'subtitle: "N버스로 한 번에 못 가는 밤 이동에 수요응답형 차를 두면"',
         f'date: "만든 시각 {made}, 생활이동 OD 01~04시, TOPIS 밤 속도, scripts/opt2/drt_sim.py"', '---', '', '## 1. 한눈에', ''] + Lh

    # 2. 방법
    nm_he, nm_wd = NM[NM.nt == 'he'].mult, NM[NM.nt == 'wd'].mult
    circs = [g[0] for g in geo.values()]
    spds = [g[1][nt] for g in geo.values() for nt in S.NTS]
    allm = sorted(os.path.basename(f)[9:15] for f in glob.glob(os.path.join(PR.OD_DIR, 'od_night_*.csv.gz')))
    ym = lambda m: f'{m[:4]}.{int(m[4:])}'
    L += ['## 2. 무엇을 어떻게', '', '### 수요(대신 쓴 자료)', '',
          f'- 생활이동 OD(서울특별시·KT, 서울시 통신데이터) v3. {ym(allm[0])}~{ym(allm[-1])} {len(allm)}개월 중 처리 방식이 다른 {len(PR.ANOMALY)}개월'
          f'({", ".join(ym(m) for m in sorted(PR.ANOMALY))})을 뺀 {ny}개월(콘솔 공백 지표와 같음), 휴일전날 밤 {nights["nights"]["휴일전날"]}개, 평일 밤 {nights["nights"]["평일"]}개.',
          '- 01, 02~03, 04시 출발, 이동 120분 이하, 서울 안 다른 동 사이, 2km 이상(칸 평균 거리)인 이동을 모든 수단(차량, 대중교통, 도보, 기타)으로 셉니다. '
          '콘솔 공백 지표(`scripts/s1_gap_metrics.py`)와 같은 기준입니다.',
          '- N버스 분류도 같습니다. 동 경계 500m 안을 지나는 N노선으로 직결, 환승1회, 정류소없음, 그밖을 나누고, 직결이 아닌 이동만 DRT 대상으로 봅니다.',
          '- 대상은 세 가지입니다. ① 구역 안: 출발과 도착 모두 구역 → 문 앞에서 문 앞까지. ② 밖으로 연계: 출발만 구역이고, 도착 동을 지나는 N노선이 구역 안에 정류소를 가짐 '
          '→ DRT로 그 정류소까지 가서 N버스로 갈아탐. ③ 안으로 연계: 그 반대. 갈아탈 노선이 구역 안에 없는 구역 밖 이동(연계 노선 없음)은 뺐습니다.',
          f'- 밤마다 수요 배수(그 밤 01~04시 서울 안 이동 합 ÷ 유형 평균)를 실제 밤들에서 뽑아 곱합니다. 배수 10~90% 범위는 휴일전날 {nm_he.quantile(.1):.2f}~{nm_he.quantile(.9):.2f}, '
          f'평일 {nm_wd.quantile(.1):.2f}~{nm_wd.quantile(.9):.2f}입니다.', '',
          '### 시뮬레이터(`scripts/opt2/drt_sim.py`)', '',
          '- 요청: 시간 칸마다 요청 수를 포아송으로 뽑고, 시각은 칸 안에서 고르게, 출발 동과 도착 동은 수요 비율대로 고릅니다. 점은 그 동의 차도 승하차점 12개 중 하나입니다. '
          '연계 요청의 정류소는 갈아탈 노선 정류소 중 DRT로 가장 빨리 닿는 곳입니다. DRT 구간이 400m 미만이면 걸어간다고 보고 요청에서 뺍니다.',
          '- 같은 난수 짝: 밤마다 전환율 20% 요청을 먼저 뽑고 요청마다 뽑은 수로 5, 10%를 골라 냅니다. 차량 수만 다른 안끼리는 같은 요청을 씁니다. 밤 유형마다 밤 30개.',
          '- 배차: 요청이 오는 즉시, 모든 차의 계획(태우기, 내리기 순서)에 새 승객을 끼울 수 있는 자리를 모두 봅니다. 모든 승객의 기다림 15분 이하, 차내 시간 '
          '직행 + max(5분, 직행의 50%) 이하, 자리 8석을 지키는 자리 중 (늘어난 계획 끝 시각 + 새 승객 기다림)이 가장 작은 차를 고릅니다. 끼울 차가 없으면 배차 실패입니다.',
          '- 가는 중인 다음 정류소는 바꾸지 않고, 빈 차는 마지막에 내린 곳에서 기다립니다(되돌아가기 없음). 둘 다 처리율을 낮게 잡는 쪽입니다. 차는 01:00에 구역 동마다 고르게 흩어져 시작합니다.',
          f'- 이동 시간: 차도 그래프(표준노드링크, 링크 {len(pd.read_parquet(os.path.join(PR.CAR, "edges.parquet"), columns=["u"])):,}개)의 최단 시간 경로. '
          f'링크 속도는 TOPIS 밤 시각대 속도(최근 8주, 휴일전날과 평일, 01~05시)입니다. 01~04시 구역 평균 속도 {min(spds):.0f}~{max(spds):.0f}km/h, '
          f'망 거리 ÷ 직선 거리 중앙값 {min(circs):.2f}~{max(circs):.2f}입니다.', '',
          '### 가정과 비용 단가', '']
    fx = K['fix']
    L += table(['항목', '기본값', '근거, 메모'], [
        ['운행 시간', '01:00~05:00 요청 받음', '일반 버스가 끊긴 01시부터(콘솔 공백 기준과 같음)'],
        ['자리, 승하차', '8석, 한 번 30초', '가정(승합차). 민감도 4석과 12석, 60초'],
        ['최대 대기, 우회', '15분, 직행 + max(5분, 50%)', '가정. 민감도 10분과 20분, 30%와 100%'],
        ['전환율', '5, 10, 20%', '대상 이동 중 DRT를 탈 몫. 자료 없음, 가정'],
        ['운전직(차 1대 하룻밤)', f'낮음 {won(fx["he"]["lo"])}, 가운데 {won(K["shift"])}원',
         f'낮음 = {WORK_H:.0f}시간 × {won(K["hour"])}원(시급 {won(K["wage"])}원 × 2.0 × (1 + 4대보험 {K["ins"]:.2%} + 퇴직 1/12)), '
         f'가운데 = 표준운송원가 운전직 {won(K["drv_day"])}원 ÷ 2(밤 한 교대)'],
        ['높음에 더함', f'휴일전날 {won(fx["he"]["add"] + K["own"])}, 평일 {won(fx["wd"]["add"] + K["own"])}원',
         f'밤 가산 {won(K["night_x"])}원(휴일전날은 휴일근로 가산 {won(K["hol_x"])}원 더함) + 보유비 {won(K["own"])}원(버스 값, 승합차는 이보다 작음)'],
        ['거리비', f'km당 {K["km"]:.1f}원', f'버스 연료 {K["fuel_km"]:.1f} + 타이어 9.967 + 정비 35.852원(승합차는 이보다 작음)'],
        ['요금', f'{won(FARE)}원', '가정: N버스 교통카드 일반 요금과 같음. 순비용 셈에만 씀'],
        ['비교: N버스 승차 1건', f'{won(K["nbus_board"])}원', f'N버스 차 1대 하룻밤 {won(K["nbus_night"])}원(가운데, 보유비 포함) × {K["nbus_veh"]}대 ÷ '
         f'23~05시 카드 승차 하루 평균 {won(K["nbus_ride"])}건'],
    ], ['---', '---', '---'], [8, 14, 30])
    L += ['- 단가는 `03_결과물/3단계_막차계산기/data/fare_offset.json`(요금수입_순비용.md와 같은 셈, 2024 서울 표준운송원가)에서 읽었습니다. 가운데에는 차량 보유비가 없습니다(승합차 값 자료 없음).', '']

    # 3. 구역
    pr = {zid: (nm, parts) for zid, nm, parts in PR.CANDIDATES}
    L += ['## 3. 구역과 수요', '',
          '- Z1은 시범 축(01~04시 비직결 OD 집중 축, 압구정, 청담 ↔ 역삼, 논현, 잠원)입니다. 콘솔의 정류소 없는 동 '
          + ', '.join(f'{i}위 {n}' for i, n in EV['Z1']['nostop']) + '과 공백 동쌍 '
          + ', '.join(f'{i}위({o}→{d})' for i, o, d in EV['Z1']['top'][:3]) + '가 모두 이 안에 있습니다.',
          f'- Z2~Z6은 콘솔 공백 동쌍(상위 {npairs}개)과 정류소 없는 동이 모인 곳입니다. 용산, 마포 번화가(C7, C8)는 N버스 직결 이동이 많고 정류소 없는 동이 없으며 '
          '구역 안 대상 이동이 0건이라 넣지 않았습니다. C9, C10은 Z2, Z4를 줄여 본 안입니다.', '']
    rows = []
    for zid in pr:
        a = C[(C.zone == zid) & (C.nt == 'he')].iloc[0]
        e = EV[zid]
        rows.append([f'{zid} {pr[zid][0]}', f'{int(a.dongs)}, {a.km2:.1f}', f'{e["touch"]} / {e["inside"]}',
                     ', '.join(f'{n}({i}위)' for i, n in e['nostop']) or '-', f'{a.direct:,.0f}', '고름' if zid in [z['id'] for z in zones] else '-'])
    L += table(['구역', '동 수, km²', '공백 동쌍', '정류소 없는 동(콘솔 순위)', 'N버스 직결', '고름'], rows,
               ['---', '---:', '---:', '---', '---:', '---'], [18, 8, 7, 18, 7, 5],
               '구역 후보 고르기 근거. 공백 동쌍 = 콘솔 목록(01~04시 비직결 동쌍 상위 300) 중 구역에 한쪽이라도 닿는 수 / 두 끝이 모두 구역 안인 수. '
               'N버스 직결 = 휴일전날 밤 평균 건.')
    rows = []
    for zid in [x for x in pr if x not in ('C9', 'C10')]:
        a, b = C[(C.zone == zid) & (C.nt == 'he')].iloc[0], C[(C.zone == zid) & (C.nt == 'wd')].iloc[0]
        rows.append([zid, f'{a.k0_in:,.0f}', f'{a.k1_out:,.0f}', f'{a.k2_into:,.0f}', f'**{a.eligible:,.0f}**', f'{b.eligible:,.0f}', f'{a.k9_none:,.0f}',
                     f'{a.eligible_car_share:.0%}'])
    L += table(['구역', '구역 안', '밖으로 연계', '안으로 연계', '대상 합', '평일 대상', '연계 노선 없음', '차량 몫'], rows,
               ['---', '---:', '---:', '---:', '---:', '---:', '---:', '---:'], [5, 6, 7, 7, 6, 6, 8, 6],
               'DRT 대상 이동(휴일전날 밤 평균 건, 2km 이상, 직결 아님). 평일 대상은 평일 밤 평균, 차량 몫은 대상 이동 중 차량(택시 포함)으로 간 몫. '
               'C9, C10은 drt_zone_demand.csv.')
    L += ['- 고른 구역의 동 목록은 부록에 있습니다.',
          f'- Z1 휴일전날 대상 이동의 시간 칸 몫: 01시 {bands.get("01", 0):.0%}, 02~03시 {bands.get("02-03", 0):.0%}, 04시 {bands.get("04", 0):.0%}. '
          f'전환율 10%면 요청은 밤 평균 {at("Z1", "he", int(h1.V)).req:,.0f}건(400m 미만 뺌)입니다.', '']

    # 4. 차량 수별
    L += ['## 4. 차량 수별 결과', '']
    rows = []
    for _, r in A[(A.zone == 'Z1') & np.isclose(A.p, P_BASE)].sort_values(['nt', 'V']).iterrows():
        if r.V in (4, 8, 12, 15, 20, 25, 30, 40):
            rows.append([NTN[r.nt], int(r.V), f'{r.rate:.1%}', f'{r.rate10:.1%}', f'{r.wait:.1f} / {r.wait90:.1f}', f'{r.ride:.1f} ({r.detour:.2f})',
                         f'{r.util:.0%}', f'{r.pax_vh:.1f}', won(r.cost_mid), won(r.cost_lo)])
    L += table(['밤', '차량', '처리율', '나쁜 밤', '기다림', '차내', '가동률', '시간당', '1인당 가운데', '1인당 낮음'], rows,
               ['---', '---:', '---:', '---:', '---:', '---:', '---:', '---:', '---:', '---:'], [14, 9, 11, 11, 16, 16, 11, 11, 12, 12],
               f'Z1 강남과 서초 축, 전환율 {P_BASE:.0%}. 나쁜 밤 = 밤 30개 중 아래 10% 밤의 처리율, 기다림 = 평균 / 90%(분), 차내 = 평균 분(차내 ÷ 직행), '
               '시간당 = 차 1대 1시간에 태운 사람, 1인당 = 원.')
    a10, a40 = at('Z1', 'he', 10), at('Z1', 'he', 40)
    L += [f'- 차가 모자라면 차는 쉬지 않고 돌아 1인당 비용은 낮지만 요청 대부분이 15분 안에 배차되지 못합니다(Z1 휴일전날 10대: 가동률 {a10.util:.0%}, 처리율 {a10.rate:.0%}, '
          f'1인당 {won(a10.cost_mid)}원). 처리율 95%를 넘으면 차가 놀기 시작해 1인당 비용이 오릅니다(40대: 가동률 {a40.util:.0%}, 1인당 {won(a40.cost_mid)}원).',
          f'- 권장안(휴일전날 {int(h1.V)}대)의 차-km 중 빈 차 몫은 {h1["empty"]:.0%}입니다. 마지막 승객은 평균 05:{int(round((h1.span - 4) * 60)):02d}쯤 내립니다.', '']
    L += ['![차량 수에 따른 처리율(Z1~Z6, 전환율 10%)](drt_그림1_처리율.png)', '']

    # 5. 비용-서비스
    a15, a25 = at('Z1', 'he', 15), at('Z1', 'he', 25)
    L += ['## 5. 비용-서비스 곡선', '', '![비용-서비스 곡선](drt_그림2_비용서비스.png)', '',
          f'- 처리율 95% 근처까지는 1인당 비용이 천천히 오르다가 그 뒤로 가파르게 오릅니다(Z1 휴일전날, 전환율 10%: 15대 {won(a15.cost_mid)}원 → 25대 {won(a25.cost_mid)}원 '
          f'→ 40대 {won(a40.cost_mid)}원).',
          '- 전환율이 높을수록(요청이 많을수록) 같은 처리율에서 1인당 비용이 낮습니다. 합승이 늘고 빈 차로 가는 거리가 줄기 때문입니다(Z1 휴일전날 권장안: '
          + ', '.join(f'{p:.0%} {won(rec("Z1", "he", p).cost_mid)}원' for p in S.P_LEVELS) + ').', '']

    # 6. 권장
    L += ['## 6. 권장 배치안', '',
          '처리율 95% 이상이고 나쁜 밤(밤 30개 중 아래 10%)도 90% 이상인 가장 적은 차량 수입니다. 차량 수는 2, 4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60 … 중에서 골랐습니다.', '']
    rows = []
    for _, r in R[np.isclose(R.p, P_BASE)].sort_values(['zone', 'nt']).iterrows():
        rows.append([r.zone, NTN[r.nt], f'{r.req:,.0f}', f'**{int(r.V)}**', f'{r.rate:.1%}', f'{r.wait:.1f} / {r.wait90:.1f}', f'{r.ride:.1f}', man(r.night_mid),
                     f'{won(r.cost_lo)}, **{won(r.cost_mid)}**, {won(r.cost_hi)}', won(r.taxi)])
    L += table(['구역', '밤', '요청/밤', '차량', '처리율', '기다림', '차내', '하룻밤', '1인당', '택시'], rows,
               ['---', '---', '---:', '---:', '---:', '---:', '---:', '---:', '---:', '---:'], [9, 14, 9, 9, 11, 16, 9, 11, 31, 10],
               f'전환율 {P_BASE:.0%}. 기다림 = 평균 / 90%(분), 하룻밤 = 운행비 가운데 값(원), 1인당 = 낮음, 가운데, 높음(원), 택시 = 같은 DRT 구간 택시 요금 평균(원).')
    rows = []
    for zid in [z['id'] for z in zones]:
        for nt in S.NTS:
            cell = []
            for p in S.P_LEVELS:
                r = rec(zid, nt, p)
                cell.append(f'{int(r.V)}대, {won(r.cost_mid)}원' if r is not None else '-')
            rows.append([zid, NTN[nt]] + cell)
    L += table(['구역', '밤', '전환율 5%', '전환율 10%', '전환율 20%'], rows, ['---', '---', '---:', '---:', '---:'], [4, 7, 12, 12, 12],
               '전환율별 권장 차량 수와 1인당 비용(가운데).')
    best = R[np.isclose(R.p, P_BASE) & (R.nt == 'he')].sort_values('cost_mid')
    z2 = rec('Z2', 'he')
    L += ['- 전환율 10%, 휴일전날 1인당 비용(가운데)은 ' + ' < '.join(f'{r.zone} {won(r.cost_mid)}' for _, r in best.iterrows()) + '원입니다. '
          f'Z2는 요청이 Z1의 {z2.req / h1.req:.0%}인데 차가 {int(z2.V)}대 필요해 차 1대가 하룻밤 태우는 사람이 적습니다({z2.pax_veh:.0f}명, Z1 {h1.pax_veh:.0f}명).',
          f'- 1단계: Z1 휴일전날 {int(h1.V)}대(01~05시)로 시작해 실제 호출로 전환율을 잽니다. 평일은 {int(w1.V)}대입니다. 전환율이 5%면 휴일전날 {int(rec("Z1", "he", .05).V)}대, '
          f'20%면 {int(rec("Z1", "he", .2).V)}대가 필요합니다.',
          '- 2단계: 연계 몫이 크므로 DRT 내림을 N버스 도착 시각에 맞추고(실시간 도착 정보), 빈 차를 수요가 많은 곳으로 미리 보내는 규칙을 시험합니다.',
          f'- 요금 {won(FARE)}원을 받으면 1인당 순비용(가운데)은 Z1 휴일전날 {won(h1.net_mid)}원, 평일 {won(w1.net_mid)}원입니다.',
          f'- Z1 1인당 비용은 가운데 값({won(h1.cost_mid)}원)으로는 같은 구간 택시 요금({won(h1.taxi)}원)보다 {"비싸고" if h1.cost_mid > h1.taxi else "싸고"}, '
          f'낮음 값({won(h1.cost_lo)}원)으로는 {"싸습니다" if h1.cost_lo < h1.taxi else "비쌉니다"}. 운전직을 밤 몇 시간만 쓰는 근무로 짤 수 있는지가 택시 요금 지원보다 나은지를 가릅니다.', '']

    # 7. 민감도
    rows = []
    for v in VN:
        for i, nt in enumerate(S.NTS):
            r = sv[v][i]
            if r is None:
                continue
            Vb = int(h1.V) if nt == 'he' else int(w1.V)
            b = SA[(SA.variant == v) & (SA.nt == nt) & (SA.V == Vb)]
            rows.append([VN[v], NTN[nt], f'{r.req:,.0f}', f'**{int(r.V)}**', f'{r.wait:.1f}', f'{r.ride:.1f}', won(r.cost_mid), f'{b.rate.iloc[0]:.1%}' if len(b) else '-'])
    L += ['## 7. 민감도(Z1, 전환율 10%)', '']
    L += table(['바꾼 것', '밤', '요청/밤', '권장 차량', '기다림', '차내', '1인당 가운데', '기본 차량일 때 처리율'], rows,
               ['---', '---', '---:', '---:', '---:', '---:', '---:', '---:'], [14, 7, 6, 6, 6, 6, 7, 9],
               f'같은 요청으로 가정을 하나씩만 바꿨습니다. 기다림과 차내는 평균 분. 마지막 칸은 기본 권장 차량 수(휴일전날 {int(h1.V)}, 평일 {int(w1.V)}대)일 때의 처리율, '
               '(-)는 요청이 적어 그 차량 수까지 돌리지 않은 것.')
    L += [f'- 자리 수는 거의 상관없습니다. 한 차에 같이 타는 사람이 적어(평균 재차 {h1.occ:.1f}명) 8석이 다 차는 일이 드뭅니다.',
          f'- 승하차 시간과 최대 대기가 차량 수를 가장 크게 바꿉니다. 승하차 60초면 휴일전날 {int(sv["dwell60"][0].V)}대, 최대 대기 10분이면 {int(sv["wmax10"][0].V)}대가 필요합니다. '
          '호출 앱과 미리 결제로 승하차를 짧게 하는 것이 중요합니다.',
          f'- 구역 안 이동만 받으면 요청이 적어(밤 {sv["inonly"][0].req:,.0f}건) 1인당 비용이 {won(sv["inonly"][0].cost_mid)}원으로 오릅니다. 이 구역에서 DRT는 N버스 연계 수단입니다.', '']

    # 8. 연계
    fe = R[np.isclose(R.p, P_BASE) & (R.nt == 'he')]
    L += ['## 8. N버스 갈아타기 연계', '',
          '- 휴일전날, 전환율 10%, 권장 차량에서 태운 사람 중 연계 몫: ' + ', '.join(f'{r.zone} {r.feeder:.0%}' for _, r in fe.iterrows()) + '.',
          f'- N버스 기다림 기대값은 갈아타는 정류소에서 그 이동에 맞는 노선 중 가장 자주 오는 노선의 평균 배차 간격 ÷ 2입니다(console.json 첫차, 막차 및 운행 수, 고르게 다닌다고 가정).',
          f'- Z1 휴일전날 권장안의 평균을 더하면 DRT 기다림 {h1.wait:.0f}분 + 차내 {h1.ride:.0f}분 + N버스 기다림 {h1.bus_wait:.0f}분 = 약 {h1.wait + h1.ride + h1.bus_wait:.0f}분입니다'
          '(밖으로 연계할 때 요청에서 N버스 탑승까지의 어림값, 기다림과 차내는 태운 사람 전체 평균).', '']
    hz = H[(H.zone == 'Z1') & (H.nt == 'he') & (H.per_night > 0)].sort_values('per_night', ascending=False).head(8)
    L += table(['정류소', '정류소 ID', '갈아탈 노선', '연계 요청/밤', '몫'], [[r.hub, r.sid, r.used, f'{r.per_night:.0f}', f'{r.share:.0%}'] for _, r in hz.iterrows()],
               ['---', '---', '---', '---:', '---:'], [18, 9, 10, 7, 4],
               'Z1 휴일전날, 전환율 10%에서 연계 요청이 많이 쓰는 정류소(배차 전 요청 기준 밤 평균, 노선은 많이 쓰인 순, 몫 = Z1 연계 요청 중).')

    # 9. 시험
    L += ['## 9. 시험(손 계산 대조)', '',
          '- `scripts/opt2/test_drt_sim.py`: 한 줄 위 점 4개(이웃 사이 5분, 1km), 차 1~2대, 요청 4개. 태운 시각과 내린 시각, 배정 차, 차-km, 운행 시간을 손 계산과 맞춥니다. '
          '시험 1은 합승 끼워 넣기, 기다림 초과 배차 실패, 빈 차-km, 시험 2는 자리 1석, 시험 3은 승하차 60초, 시험 4는 차 2대 중 가까운 차 고르기입니다.', '']
    L += ['```'] + test_lines + ['```', '', f'- 결과: {"모두 통과" if rc == 0 else "실패 있음, 확인 필요"}.', '']

    # 10. 한계
    L += ['## 10. 한계', '',
          '- 수요는 휴대전화 신호로 잡은 생활이동이라 실제 DRT 호출이 아닙니다. 전환율은 가정이고, 필요한 차량 수는 전환율에 따라 크게 바뀝니다. 시범 운행 호출과 막차계산기 검색 기록으로 바꿔야 합니다.',
          '- 동 안 출발 점과 도착 점은 차도 승하차점에서 고르게 뽑았습니다(인구 가중 아님). 2km 미만 이동은 넣지 않았습니다.',
          '- 연계 요청 시각은 N버스 시각표와 맞추지 않았습니다(칸 안에서 고르게). N버스 자리와 혼잡은 보지 않았습니다.',
          '- 이동 시간은 시각대 평균 속도입니다. 신호 대기는 평균 속도에 들어 있다고 보고, 골목 승하차는 승하차 30초에만 넣었습니다.',
          '- 비용은 버스 표준운송원가 항목을 승합차에 쓴 것이라 거리비와 보유비는 크게 잡혔습니다. 호출 앱과 관제 비용은 넣지 않았습니다.',
          '- 택시 요금은 같은 DRT 구간을 택시로 갈 때(시각대 할증 포함, 호출료 뺌)입니다. 연계 이동 전체를 택시로 가면 이보다 비쌉니다.', '']

    # 11. 파일
    L += ['## 11. 파일과 다시 돌리기', '',
          '- 입력: `python scripts/opt2/drt_prep.py od mult cand zones matrix` → `02_가공데이터/심야DRT/`(동 단위 집계, 행렬만)',
          '- 격자: `python scripts/opt2/drt_sim.py grid --zones Z1,Z2,Z3,Z4,Z5,Z6 --nights 30 --workers 4` (1분 남짓, CPU 4) → `drt_grid_<구역>.csv`(밤마다 한 줄)',
          '- 민감도: `python scripts/opt2/drt_sim.py sens --zones Z1 --nights 30 --workers 4` (1분 남짓) → `drt_sens_Z1.csv`',
          '- 모으기: `python scripts/opt2/drt_report.py` → 이 문서와 그림, `drt_grid_summary.csv`, `drt_recommend.csv`, `drt_sens_summary.csv`, `drt_hubs.csv`, '
          '`drt_zone_demand.csv`, `03_결과물/3단계_막차계산기/data/console_drt.json`',
          '- 시험: `python scripts/opt2/test_drt_sim.py`', '']
    L += ['## 12. 출처', '',
          '- 생활이동 OD: 서울특별시·KT, 서울시 통신데이터(서울 생활이동 출도착, OA-22657). 동 단위 집계만 쓰고 원자료는 넣지 않았습니다.',
          '- 도로 속도: 서울시 TOPIS 차량 통행 속도(서비스링크, 표준링크 매핑 OA-15061), 표준노드링크 도로망. `02_가공데이터/택시_따릉이/car_graph/`',
          '- N버스 노선, 정류소, 첫차, 막차: 콘솔 자료 `03_결과물/3단계_막차계산기/data/console.json`, `02_가공데이터/심야수요_공백/`',
          '- 비용: 서울시 2024년도 표준운송원가에 따른 운송비용 정산지침(표11, 표16). https://news.seoul.go.kr/traffic/archives/30896',
          '- 택시 요금: 서울시 중형택시 요금(2023.2.1 시행, `scripts/taxi/taxi_fare.py`).', '']
    L += ['## 부록. 구역 동 목록', ''] + [f'- {z["id"]} {z["name"]}: ' + ', '.join(n.split()[-1] for n in z['dong_names']) + '.' for z in zones] + ['']
    text = '\n'.join(L) + '\n'
    backup(MD)
    with open(MD, 'w', encoding='utf-8') as f:
        f.write(text)

    # 콘솔 자료
    cols = ['z', 'nt', 'p', 'V', 'req', 'served', 'rate', 'rate10', 'wait', 'wait90', 'ride', 'detour', 'util', 'pax_vh', 'vkm', 'empty', 'occ',
            'cost_lo', 'cost_mid', 'cost_hi', 'night_mid', 'taxi', 'feeder', 'bus_wait']
    rnd = {'p': 2, 'req': 1, 'served': 1, 'rate': 4, 'rate10': 4, 'wait': 2, 'wait90': 2, 'ride': 2, 'detour': 3, 'util': 3, 'pax_vh': 2, 'vkm': 0,
           'empty': 3, 'occ': 3, 'cost_lo': 0, 'cost_mid': 0, 'cost_hi': 0, 'night_mid': 0, 'taxi': 0, 'feeder': 3, 'bus_wait': 1}
    grid = []
    for _, r in A.sort_values(['zone', 'nt', 'p', 'V']).iterrows():
        row = [r.zone, r.nt]
        for c in cols[2:]:
            if c == 'V':
                row.append(int(r.V))
                continue
            v = r[c]
            x = round(float(v), rnd[c]) if pd.notna(v) else None
            row.append(int(x) if x is not None and rnd[c] == 0 else x)
        grid.append(row)
    zj = []
    for z in zones:
        dem = {}
        for nt in S.NTS:
            a = C[(C.zone == z['id']) & (C.nt == nt)].iloc[0]
            dem[nt] = {'in': round(float(a.k0_in), 1), 'out': round(float(a.k1_out), 1), 'into': round(float(a.k2_into), 1),
                       'none': round(float(a.k9_none), 1), 'direct': round(float(a.direct), 1), 'car': round(float(a.eligible_car_share), 3)}
        recs = {}
        for nt in S.NTS:
            recs[nt] = {}
            for p in S.P_LEVELS:
                r = rec(z['id'], nt, p)
                if r is not None:
                    recs[nt][f'{p:.2f}'] = {'V': int(r.V), 'rate': round(float(r.rate), 4), 'wait': round(float(r.wait), 2), 'ride': round(float(r.ride), 2),
                                            'served': round(float(r.served), 1), 'night_mid': int(round(r.night_mid)), 'cost_lo': int(round(r.cost_lo)),
                                            'cost_mid': int(round(r.cost_mid)), 'cost_hi': int(round(r.cost_hi)), 'taxi': int(round(r.taxi))}
        hubs = []
        hz = H[H.zone == z['id']]
        for pt, g in hz.groupby('pt', sort=False):
            g = g.set_index('nt')
            hubs.append({'name': g.hub.iloc[0], 'sid': g.sid.iloc[0], 'x': round(float(g.x.iloc[0]), 6), 'y': round(float(g.y.iloc[0]), 6),
                         'routes': g.routes.iloc[0].split(), 'req_p10': {nt: round(float(g.loc[nt, 'per_night']), 1) for nt in S.NTS if nt in g.index}})
        hubs.sort(key=lambda h: -sum(h['req_p10'].values()))
        cz = C[C.zone == z['id']].iloc[0]
        zj.append({'id': z['id'], 'name': z['name'], 'pilot': z['id'] == 'Z1', 'dongs': z['dongs'], 'dong_names': z['dong_names'], 'km2': float(cz.km2),
                   'routes': z['routes'], 'hubs': hubs, 'demand': dem, 'rec': recs})
    J = {'made': made, 'title': '심야 DRT 배치 시뮬레이션',
         'src': '생활이동 OD(서울특별시·KT, 서울시 통신데이터) 01~04시, 2km 이상, 120분 이하, N버스 직결 아닌 이동, 정상 달 20개월 / 이동 시간: TOPIS 밤 속도 차도 그래프 / '
                '비용: 2024 서울 표준운송원가(fare_offset.json)',
         'note': '수요는 생활이동 OD로 대신한 값(검색 수요 아님). 전환율(대상 이동 중 DRT를 탈 몫)은 가정. 지표는 밤 유형마다 밤 30개를 모은 값.',
         'assume': {'hours': '01:00~05:00', 'cap': 8, 'wmax_min': 15, 'detour': 0.5, 'detour_min_min': 5, 'dwell_s': 30, 'walk_m': 400,
                    'p_levels': list(S.P_LEVELS), 'nights': 30, 'rec_rule': '처리율 95% 이상이고 밤 30개 중 아래 10% 밤도 90% 이상인 가장 적은 차량 수'},
         'cost_unit': {'lo': int(round(K['fix']['he']['lo'])), 'mid': int(round(K['shift'])), 'hi': {nt: int(round(K['fix'][nt]['hi'])) for nt in S.NTS},
                       'km': round(K['km'], 1), 'fare': int(FARE), 'nbus_per_boarding': int(round(K['nbus_board'])),
                       'note': '차 1대 하룻밤 고정비(원) + 차-km × km 단가. lo = 근무 5시간 × 시간 단가, mid = 운전직 밤 한 교대(보유비 뺌), '
                               'hi = mid + 밤 및 휴일 가산 + 보유비(버스 값)'},
         'nt_names': NTN,
         'kinds': {'in': '구역 안', 'out': '밖으로 연계(DRT → N버스)', 'into': '안으로 연계(N버스 → DRT)', 'none': '연계 노선 없음(대상 아님)',
                   'direct': 'N버스 직결(대상 아님)', 'car': '대상 이동 중 차량 몫'},
         'zones': zj,
         'fields': {'z': '구역 id', 'nt': '밤 유형(he 휴일전날, wd 평일)', 'p': '전환율', 'V': '차량 수', 'req': '요청/밤', 'served': '태운 사람/밤',
                    'rate': '처리율(배차된 요청 ÷ 요청)', 'rate10': '밤 30개 중 아래 10% 밤의 처리율', 'wait': '평균 기다림(분)', 'wait90': '기다림 90%(분)',
                    'ride': '평균 차내 시간(분)', 'detour': '차내 ÷ 직행', 'util': '가동률(운행 및 승하차 시간 ÷ 차량 수 × 근무 시간)',
                    'pax_vh': '차 1대 1시간에 태운 사람', 'vkm': '하룻밤 차-km', 'empty': '빈 차-km 몫', 'occ': '평균 재차(직행 거리 기준)',
                    'cost_lo': '1인당 비용 낮음(원)', 'cost_mid': '1인당 비용 가운데(원)', 'cost_hi': '1인당 비용 높음(원)', 'night_mid': '하룻밤 운행비 가운데(원)',
                    'taxi': '같은 구간 택시 요금 평균(원)', 'feeder': '태운 사람 중 N버스 연계 몫', 'bus_wait': '연계 승객의 N버스 기다림 기대값(분)',
                    'req_p10': '전환율 10%일 때 이 정류소를 쓰는 연계 요청/밤(밤 유형별)'},
         'grid': {'cols': cols, 'rows': grid}}
    backup(OUT_JSON)
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(J, f, ensure_ascii=False, separators=(',', ':'))
    print(f'보고서 {MD}\n콘솔 {OUT_JSON} ({os.path.getsize(OUT_JSON):,} B, 격자 {len(grid)}줄), 시험 {"통과" if rc == 0 else "실패"}, {time.time() - t0:.0f}초')
    print(R[np.isclose(R.p, P_BASE)][['zone', 'nt', 'V', 'req', 'served', 'rate', 'wait', 'ride', 'cost_lo', 'cost_mid', 'cost_hi', 'taxi', 'feeder',
                                      'night_mid']].round(2).to_string())


if __name__ == '__main__':
    main()
