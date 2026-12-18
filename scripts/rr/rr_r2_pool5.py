"""노선 후보 여러 벌 만들기 (노선을 망에 더한 효과는 계산하지 않음)

후보 규칙(rr5.py 머리말과 함께 봄):
  - 도로선(rr_geo.py)으로 길이, 방향, 유턴, 고리, 되돌아감 및 같은 길 검사, 도시고속도로 구간 제외(data/expwy_bad.pkl: rr_expwy.py가 만듦:
    한강 다리 아닌 구간은 지상 고속도로 300m 이상, 다리 건너는 구간은 1km 이상이면 뺌)
  - 차고지: 노선기본정보 기점명으로 확인('공식' 차고지 및 공영 / '종점'), 300m 안 하나로, 양방향 드나들기, 둘레 맴돎 ≤ 1.5km
  - 회차 끝: 공식 회차지(경유 정류소 API transYn = Y) + 기존 버스 P턴 및 블록 돌기 구간
  - 같은 길: 150m 안 몫 ≥ 0.8 그리고 갈라진 연속 구간 ≤ 500m
  - 수요: 평가기 표본점을 밤 인구 가중(pop_points.py, RR_PTS=pop), 못 가는 수요 = out/od_gap_pop.csv(rr_gap.py)
  - 거점 대표 정류소 = 동 안 쓸 수 있는 정류소 중 400m 안 밤 인구가 가장 많은 곳, 거점 덮음 = 동 밤 인구 중 노선 정류소 600m 안 몫
  - 묶기는 같은 차고지(묶음 번호) 안에서만
사용: python3 rr_r2_pool5.py <he|wd> [방법=M1,M2,M3,M4,M5,M6] [--workers N]
결과: out/pool5/pool_<밤>.json, csv 및 _log.txt
인구판: RR_POP(예: v2)이 있으면 그 인구판의 od_gap_pop_<판>.csv, pop_cells_dong_<판>.parquet 및 표본점을 읽고 out/pool5_<판>/에 씀
  (RR_POOL_DIR로 폴더를 바꿀 수 있음). 폴더에 pop_version.txt(인구판)를 남겨, 다른 인구판으로 만든 풀 폴더에는 쓰지 않음.
  RR_POP 없이 이미 있는 out/pool5/pool_<밤>.json을 다시 쓰려 하면 멈춤(RR_ALLOW_V1_OVERWRITE=1이면 덮음).
"""
import os, sys, json, time, pickle, math, glob
import numpy as np, pandas as pd
import scipy.sparse as sp
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('RR_PTS', 'pop')
import rrcfg
import rr_net as rn, rr5

nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
_rest = sys.argv[2:]
args = [a for i, a in enumerate(_rest) if not a.startswith('--') and not (i > 0 and _rest[i - 1] == '--workers')]
METHODS = args[0].split(',') if args else ['M1', 'M2', 'M3', 'M4', 'M5', 'M6']
_w = sys.argv[sys.argv.index('--workers') + 1] if '--workers' in sys.argv else '1'
WORKERS = max(2, (os.cpu_count() or 4) // 2 - 1) if _w == 'auto' else int(_w)     # auto: 논리 코어 절반에서 하나 뺌(다른 계산과 나눠 씀)
OUT = os.path.join(rrcfg.RRO, rrcfg.POOL_DIR)                 # 기본 pool5, RR_POP=v2면 pool5_v2(RR_POOL_DIR로 바꿈)
os.makedirs(OUT, exist_ok=True)

_G = {}


def setup():
    """한 프로세스에 한 번: 망, 끝 자리, 인구 및 수요 읽기"""
    if _G:
        return _G
    S0 = pd.read_parquet(os.path.join(rrcfg.RRD, 'stops.parquet'))
    geo = pickle.load(open(os.path.join(rrcfg.RRD, 'edge_geo.pkl'), 'rb'))
    bad = pickle.load(open(os.path.join(rrcfg.RRD, 'expwy_bad.pkl'), 'rb'))
    bp = os.path.join(rrcfg.RRD, 'route_basic.parquet')          # 서울시버스노선기본정보(20261102).xlsx 의 노선번호, 유형, 기점명 및 종점명
    B = pd.read_parquet(bp) if os.path.exists(bp) else pd.read_excel(os.path.join(rrcfg.RAW, '서울시버스노선기본정보(20261102).xlsx'))
    basic = dict(zip(B['노선번호'].astype(str), B['기점명'].astype(str)))
    A = pd.read_csv(os.path.join(rrcfg.RAW, '노선정류소', '노선별경유정류소_20261202', '경유정류소.csv'), dtype={'station': str, 'transYn': str})
    official = {}
    for nm, g in A[A.transYn == 'Y'].groupby('route_nm'):
        official[str(nm)] = {int(s) for s in g.station if str(s).isdigit()}
    net = rr5.Net5(S0, pd.read_parquet(os.path.join(rrcfg.RRD, 'route_seq.parquet')), pd.read_parquet(os.path.join(rrcfg.RRD, 'edges.parquet')),
                   geo, basic=basic, official=official, bad_edges=bad)
    Gar = net.garages()
    T = net.turns(Gar)
    data = rn.Data(nt, K=6, alpha=0.1, pts='pop')
    gap = pd.read_csv(os.path.join(rrcfg.RRO, f'od_gap_pop{rrcfg.POP_SFX}.csv'), dtype={'o': str, 'd': str})   # RR_POP판
    gap = gap[gap.night_type == nt]
    names = dict(zip(gap.o, gap.o_nm)); names.update(dict(zip(gap.d, gap.d_nm)))
    un = gap.groupby('o').un.sum().add(gap.groupby('d').un.sum(), fill_value=0).sort_values(ascending=False)
    ww = gap.groupby('o').w.sum().add(gap.groupby('d').w.sum(), fill_value=0).sort_values(ascending=False)
    PC = pd.read_parquet(os.path.join(rrcfg.RRD, f'pop_cells_dong{rrcfg.POP_SFX}.parquet'))   # RR_POP판
    PC['pop'] = PC['pop_he'] if nt == '휴일전날' else PC['pop_wd']          # 그 밤 종류의 밤 인구
    usable = sorted(n for n in net.xy if n in net.in_e and n in net.out_e)
    R = json.load(open(os.path.join(rrcfg.OPTD, 'routes.json'), encoding='utf-8'))
    NP = {rt: np.array([(s['x'] * rr5.MXY[0], s['y'] * rr5.MXY[1]) for s in info['stops']]) for rt, info in R.items()}
    Rst = {rt: [int(s['id']) for s in info['stops']] for rt, info in R.items()}
    Nst = {int(s['id']) for info in R.values() for s in info['stops']}
    ffp = sorted(glob.glob(os.path.join(rrcfg.RAW, '실시간_반딧불이로그', '노선정보_*', '정류소_113000009.csv')))
    FF = None
    if ffp:
        f = pd.read_csv(ffp[-1], encoding='utf-8-sig').drop_duplicates('seq').sort_values('seq')
        f = f[~f.stationNm.astype(str).str.contains('가상')]
        FF = np.c_[f.gpsX.values * rr5.MXY[0], f.gpsY.values * rr5.MXY[1]]
    expw = pickle.load(open(os.path.join(rrcfg.RRD, 'edge_expwy.pkl'), 'rb'))
    _G.update(dict(net=net, Gar=Gar, T=T, data=data, gap=gap, names=names, un=un, ww=ww, PC=PC, usable=usable, NP=NP, Rst=Rst, Nst=Nst, FF=FF, expw=expw, rep={}, grp={}))
    return _G


def rep_stop(g):
    G = setup()
    if g in G['rep']:
        return G['rep'][g]
    net, PC = G['net'], G['PC']
    cells = PC[PC.dong == g]
    cand = [n for n in G['usable'] if net.dong.get(n, '') == g]
    r = None
    if len(cells) and cand:
        CP = cells[['mx', 'my']].values; w = cells['pop'].values
        sc = [float(w[np.hypot(*(CP - np.array(net.xy[n])).T) <= 400.0].sum()) for n in cand]
        i = int(np.argmax(sc))
        r = cand[i] if sc[i] > 0 else None
    G['rep'][g] = r
    return r


def stop_of(g):
    """거점 → 대표 정류소(동은 rep_stop, '환승거점:<정류소>'는 그 정류소)"""
    if str(g).startswith('환승거점:'):
        return int(str(g).split(':')[1])
    return rep_stop(g)


def nm_of(g):
    G = setup()
    if str(g).startswith('환승거점:'):
        return '환승거점 ' + G['net'].name.get(int(str(g).split(':')[1]), '?')
    return G['names'].get(g, g)


def hubs(maxn=12, sep=1500.0):
    """현행 N노선 환승 거점: 300m 안에 N노선 3개 넘게 서는 정류소, 1.5km 안은 하나(방법 M5의 환승 거점)"""
    from scipy.spatial import cKDTree
    G = setup(); net = G['net']
    route_of = {}
    for rt, st in G['Rst'].items():
        for x in st:
            route_of.setdefault(x, set()).add(rt)
    ns = sorted(set(route_of) & set(G['usable']))
    P = np.array([net.xy[x] for x in ns]); tr = cKDTree(P)
    cnt = np.array([len(set().union(*[route_of[ns[j]] for j in tr.query_ball_point(P[i], 300.0)])) for i in range(len(ns))])
    out, used = [], np.zeros(len(ns), bool)
    for i in np.argsort(-cnt, kind='stable'):
        if cnt[i] < 3 or len(out) >= maxn:
            break
        if used[i]:
            continue
        out.append((ns[i], int(cnt[i])))
        for j in tr.query_ball_point(P[i], sep):
            used[j] = True
    return out


def grp(n, r=400.0):
    G = setup()
    if n not in G['grp']:
        x = np.array(G['net'].xy[n])
        G['grp'][n] = [m for m in G['usable'] if np.hypot(*(np.array(G['net'].xy[m]) - x)) <= r]
    return G['grp'][n]


def dist(a, b):
    net = setup()['net']
    return float(np.hypot(*(np.array(net.xy[a]) - np.array(net.xy[b]))))


def _reach(key, src, rev_sel=None, transpose=False):
    """회전 그래프(뒤집기 없음 + rev_sel 뒤집기)에서 src 구간들에서 갈 수 있는(transpose면 src로 올 수 있는) 구간 표시: 캐시"""
    G = setup(); net = G['net']
    c = G.setdefault('reach', {})
    if key in c:
        return c[key]
    from scipy.sparse.csgraph import dijkstra as dj
    f, t = net.arc_f, net.arc_t
    if rev_sel is not None:
        f, t = np.r_[f, net.rev_f[rev_sel]], np.r_[t, net.rev_t[rev_sel]]
    if transpose:
        f, t = t, f
    M = sp.csr_matrix((np.ones(len(f)), (f, t)), shape=(net.ne, net.ne))
    src = sorted(set(src))
    m = np.isfinite(dj(M, directed=True, indices=src, min_only=True, unweighted=True)) if src else np.zeros(net.ne, bool)
    c[key] = m
    return m


def garage_reach(g):
    """차고지에서 나가서 갈 수 있는 구간, 차고지로 들어올 수 있는 구간(차고지 300m 안 뒤집기 포함)"""
    G = setup(); net = G['net']
    from scipy.spatial import cKDTree
    GZ = np.array([net.xy[s] for s in sorted(set(g['out_stops']) | set(g['in_stops']))])
    sel = cKDTree(GZ).query(net.rev_piv, k=1)[0] <= rr5.GZONE_M
    fw = _reach(('gfw', int(g['gid'])), [e for s in g['out_stops'] for e in net.out_e.get(s, [])], sel)
    bw = _reach(('gbw', int(g['gid'])), [e for s in g['in_stops'] for e in net.in_e.get(s, [])], sel, transpose=True)
    return fw, bw


def grp_in(n):
    net = setup()['net']
    return [e for q in grp(n) for e in net.in_e.get(q, [])]


def garages_near(x, y, r=4000.0, r2=8000.0, k=3):
    """x 둘레 차고지: y 반대쪽(x 뒤 300m까지), 그 차고지에서 나가 x 묶음에 닿을 수 있는 곳만"""
    G = setup(); Gar, net = G['Gar'], G['net']
    X, Y = np.array(net.xy[x]), np.array(net.xy[y])
    u = (Y - X) / max(np.hypot(*(Y - X)), 1.0)
    P = Gar[['x', 'y']].values
    d = np.hypot(*(P - X).T); pr = (P - X) @ u
    ix = grp_in(x)
    for rr in (r, r2):
        m = (d <= rr) & (pr <= 300.0)
        if m.any():
            C = Gar.assign(d=d)[m].sort_values(['d', 'gid'])
            ok = [bool(garage_reach(g)[0][ix].any()) for _, g in C.iterrows()]
            C = C[ok]
            if len(C):
                return C.head(k)
    return Gar.iloc[0:0]


def turns_near(y, x, r=1500.0, r2=3000.0, k=4):
    """y 둘레 회차 끝: x 반대쪽(y 너머). y 묶음에서 뒤집지 않고 회차 도착 구간에 닿을 수 있는 공식 회차 k곳 + P턴 k곳"""
    G = setup(); T, net = G['T'], G['net']
    X, Y = np.array(net.xy[x]), np.array(net.xy[y])
    u = (Y - X) / max(np.hypot(*(Y - X)), 1.0)
    P = T[['x', 'y']].values
    d = np.hypot(*(P - Y).T); pr = (P - Y) @ u
    fy = _reach(('yfw', int(y)), grp_in(y))
    arcs = G.setdefault('arcset', set(zip(net.arc_f.tolist(), net.arc_t.tolist())))
    def ok(t):
        man = [int(v) for v in t['man']]
        e0 = net.eid[(man[0], man[1])]
        def ent(e):
            if (e, e0) in arcs:
                return True
            if (e, e0) in net.rev_set:                    # P턴 구간으로 들어가는 회전(정류소 각 150° 안): build_route와 같음
                hi, ho = net.h_in[e], net.h_out[e0]
                return bool(np.isfinite(hi).all() and np.isfinite(ho).all() and float(hi @ ho) >= math.cos(math.radians(rr5.ANG_REV)))
            return False
        return any(fy[e] and ent(e) for e in net.in_e.get(man[0], []))
    out = []
    for kind in ('공식 회차', 'P턴(기존 버스)'):
        for rr in (r, r2):
            hdot = T.hx.values * u[0] + T.hy.values * u[1]          # 회차로 들어오는 방향이 A→B 쪽(멀어지는 쪽)이어야: 지나쳤다 되돌아오지 않게
            m = (d <= rr) & (pr >= -300.0) & (T.kind.values == kind) & (hdot >= 0.0)
            if m.any():
                C = T.assign(d=d)[m].sort_values(['d', 'arr'])
                C = C[[ok(t) for _, t in C.iterrows()]]
                if len(C):
                    out.append(C.head(k))
                    break
    return pd.concat(out) if out else T.iloc[0:0]


def len_share(P, Q, tol=150.0):
    mids = (P[:-1] + P[1:]) / 2
    L = np.hypot(*np.diff(P, axis=0).T)
    if L.sum() <= 0 or Q is None or len(Q) < 2:
        return 0.0
    return float(L[rr5._seg_dist(mids, Q[:-1], Q[1:]) <= tol].sum() / L.sum())


def cover(g, st):
    G = setup(); PC, net = G['PC'], G['net']
    cells = PC[PC.dong == g]
    if len(cells) == 0 or cells['pop'].sum() <= 0:
        return np.nan
    CP = cells[['mx', 'my']].values
    SP = np.array([net.xy[n] for n in st if n in net.xy])
    dmin = np.sqrt(((CP[:, None, :] - SP[None]) ** 2).sum(-1)).min(1)
    return float(cells['pop'].values[dmin <= 600.0].sum() / cells['pop'].sum())


def make(method, params, A, B, x, y, g, t, cyc_rng, mult=None, vias=None):
    """한 조합 → (기록 dict 또는 None, 버린 까닭)"""
    G = setup(); net, data = G['net'], G['data']
    vias = vias if vias is not None else [grp(x), grp(y)]
    info, bad = rr5.build_route(net, g, t, vias, mult=mult)
    if info is None:
        return None, bad
    st = info['stops']
    if not all(net.dong.get(n, '').startswith('11') for n in st):
        return None, '서울 밖 정류소'
    cyc = sum(data.seg_time(a, b) for a, b in zip(st[:-1], st[1:])) + rn.LAYOVER
    if not (cyc_rng[0] <= cyc <= cyc_rng[1]):
        return None, f'한 바퀴 {cyc_rng[0]:.0f}~{cyc_rng[1]:.0f}분 밖'
    SP = np.array([net.xy[n] for n in st])
    nsh = {rt: len_share(SP, Q) for rt, Q in G['NP'].items() if len(Q) > 1}
    nmax = max(nsh, key=nsh.get) if nsh else ''
    ex = sum(G['expw'].get((a, b), (0.0, 0.0))[0] for a, b in zip(st[:-1], st[1:]))
    rec = {'method': method, 'params': params, 'A': A, 'B': B, 'A_nm': nm_of(A), 'B_nm': nm_of(B),
           'stops': st, 'kb': info['kb'], 'n_man': info['n_man'],
           'gid': int(g['gid']), 'garage_nm': f"{g['gname']} ({g['routes'][:40]})", 'garage_conf': g['conf'],
           'turn': [int(s) for s in t['man']], 'turn_kind': t['kind'], 'turn_nm': ' → '.join(net.name.get(int(s), '?') for s in t['man']) + f" [{t['kind']}: {t['route'][:40]}]",
           'turn_routes': int(t['n_route']), 'turn_uses_garage': any(int(x) != int(g['gid']) for x in t['garage_gids']), 'turn_man_m': round(float(t['man_m'])),
           'turn_apex': [round(float(t['apex_x']) / rr5.MXY[0], 6), round(float(t['apex_y']) / rr5.MXY[1], 6)],
           'garage_deadhead_km': float(g['deadhead_km']), 'n_rev_garage': info['n_rev_garage'],
           'n_stops': len(st), 'cycle_min': round(cyc, 1), 'len_out_km': round(info['len_out_km'], 2), 'len_back_km': round(info['len_back_km'], 2),
           'circ_out': round(info['circ_out'], 3), 'circ_back': round(info['circ_back'], 3), 'circ_straight': round(info['circ_straight'], 2),
           'same150': round(info['same150'], 3), 'max_div_m': round(info['max_div_m']), 'garage_circ_m': round(info['garage_circ_m']),
           'repairs': info['repairs'], 'expwy_ramp_m': round(ex),
           'cov_A': round(cover(A, st), 3) if not str(A).startswith('환승거점') else np.nan,
           'cov_B': round(cover(B, st), 3) if not str(B).startswith('환승거점') else np.nan,
           'n_max_route': nmax, 'n_max_share': round(nsh.get(nmax, 0.0), 3), 'n_stop_share': round(float(np.mean([n in G['Nst'] for n in st])), 3),
           'ff_share': round(len_share(SP, G['FF']), 3) if G['FF'] is not None else np.nan}
    return rec, ''


def pair_jobs(method, params, pairs, cyc_rng, beta=None):
    jobs = []
    for gA, gB in pairs:
        jobs.append((method, params, gA, gB, cyc_rng, beta))
    return jobs


def run_job(job):
    """거점 쌍 하나의 모든 끝 자리 조합(두 방향)"""
    method, params, gA, gB, cyc_rng, beta = job
    G = setup(); net = G['net']
    mult = None
    if beta is not None:
        if 'm4' not in G:                                  # 동마다 못 가는 수요(상위 10% 값으로 나눠 1에서 자름), 구간 양 끝 동 값
            q90 = float(G['un'].quantile(0.9))
            dn = {g: min(1.0, v / q90) for g, v in G['un'].items()}
            G['m4'] = (np.array([dn.get(net.dong.get(int(a), ''), 0.0) for a in net.ea]), np.array([dn.get(net.dong.get(int(b), ''), 0.0) for b in net.eb]))
        na, nb = G['m4']
        mult = 1.0 - beta * (na + nb) / 2.0
    a, b = stop_of(gA), stop_of(gB)
    recs, why = [], {}
    if a is None or b is None:
        return recs, {'대표 정류소 없음': 1}
    for (A, B, x, y) in ((gA, gB, a, b), (gB, gA, b, a)):
        GA = garages_near(x, y); TB = turns_near(y, x)
        if len(GA) == 0 or len(TB) == 0:
            why['끝 자리 없음'] = why.get('끝 자리 없음', 0) + 1
            continue
        for _, g in GA.iterrows():
            bw = garage_reach(g)[1]
            for _, t in TB.iterrows():
                man = [int(v) for v in t['man']]
                if not bw[net.eid[(man[-2], man[-1])]]:
                    why['회차에서 차고지로 못 돌아옴'] = why.get('회차에서 차고지로 못 돌아옴', 0) + 1
                    continue
                rec, bad = make(method, params, A, B, x, y, g, t, cyc_rng, mult=mult)
                if rec is None:
                    why[bad] = why.get(bad, 0) + 1
                else:
                    recs.append(rec)
    return recs, why


def run_m3(base):
    """M3: M1 후보 하나를 바탕으로 앞 길 구간 비용 × 2 벌점을 쌓아 대안 길 2개까지"""
    G = setup(); net, Gar, T = G['net'], G['Gar'], G['T']
    g = Gar[Gar.gid == base['gid']].iloc[0]
    t = T[T.man.apply(lambda m: [int(v) for v in m] == base['turn'])].iloc[0]
    A, B = base['A'], base['B']
    x, y = stop_of(A), stop_of(B)
    mult = np.ones(net.ne); tours = [base['stops']]; out, why = [], {}
    for alt in range(2):
        for u, v in zip(tours[-1][:-1], tours[-1][1:]):
            e = net.eid.get((u, v))
            if e is not None:
                mult[e] *= 2.0
        rec, bad = make('M3', f'대안 {alt + 1}(앞 길 × 2 벌점)', A, B, x, y, g, t, (60.0, 150.0), mult=mult.copy())
        if rec is None:
            why[bad] = why.get(bad, 0) + 1
            break
        SPn = np.array([net.xy[n] for n in rec['stops']])
        if max(len_share(SPn, np.array([net.xy[n] for n in tt])) for tt in tours) >= 0.7:
            why['앞 길과 같은 길'] = why.get('앞 길과 같은 길', 0) + 1
            continue
        out.append(rec); tours.append(rec['stops'])
    return out, why


def anchor_pairs(NA, NB, DMIN, DMAX):
    G = setup()
    anchors = [g for g in dict.fromkeys(list(G['un'].index[:NA]) + list(G['ww'].index[:NB])) if rep_stop(g) is not None]
    return anchors, [(anchors[i], anchors[j]) for i in range(len(anchors)) for j in range(i + 1, len(anchors))
                     if DMIN <= dist(rep_stop(anchors[i]), rep_stop(anchors[j])) <= DMAX]


def pool_guard():
    """풀 폴더와 인구판이 맞는지(다르면 멈춤), v1 풀 덮어쓰기 막기. 새 인구판 폴더에는 pop_version.txt를 남김"""
    want = rrcfg.POP or 'v1'
    stamp = os.path.join(OUT, 'pop_version.txt')
    have = open(stamp, encoding='utf-8').read().strip() if os.path.exists(stamp) else ('v1' if glob.glob(os.path.join(OUT, 'pool_*.json')) else want)
    if have != want:
        sys.exit(f'[멈춤] {OUT}의 풀은 인구 {have}로 만든 것: 지금 인구 {want}. 다른 RR_POOL_DIR을 쓸 것')
    if want == 'v1':
        rrcfg.guard_v1([os.path.join(OUT, f'pool_{nt}.json')], 'rr_r2_pool5')
    elif not os.path.exists(stamp):
        open(stamp, 'w', encoding='utf-8').write(f'{want}\n')


def main():
    pool_guard()
    t0 = time.time()
    LOG = open(os.path.join(OUT, f'pool_{nt}_log.txt'), 'w', encoding='utf-8')

    def log(*a):
        s = ' '.join(str(x) for x in a); print(s, flush=True); LOG.write(s + '\n'); LOG.flush()
    G = setup()
    net, Gar, T = G['net'], G['Gar'], G['T']
    log(nt, f'준비 {time.time() - t0:.0f}s | 구간 {net.ne} 회전 {len(net.arc_f)} 끝 둘레 회전 {len(net.rev_f)} 고리, 유턴 구간 {int(net.uedge.sum())} | 뺀 구간 {net.dropped}')
    log(f'차고지 {len(Gar)}곳(공식 {int((Gar.conf == "공식").sum())}, 종점 {int((Gar.conf == "종점").sum())}) | 회차 끝 {len(T)}(공식 회차 {int((T.kind == "공식 회차").sum())}, P턴(기존 버스) {int((T.kind == "P턴(기존 버스)").sum())})')
    jobs = []
    anchors1, pairs1 = anchor_pairs(20, 10, 3000.0, 15000.0)
    log('거점(M1):', ', '.join(f'{nm_of(g)}[{net.name.get(rep_stop(g), "?")}]' for g in anchors1))
    if 'M1' in METHODS:
        jobs += pair_jobs('M1', 'NA20 NB10 3-15km 60-150분', pairs1, (60.0, 150.0))
    if 'M2' in METHODS:
        anchors2, pairs2 = anchor_pairs(40, 20, 3000.0, 20000.0)
        s1 = set(pairs1) | {(b, a) for a, b in pairs1}
        jobs += pair_jobs('M2', 'NA40 NB20 3-20km 60-180분', [p for p in pairs2 if p not in s1], (60.0, 180.0))
    if 'M4' in METHODS:
        for beta in (0.3, 0.6):
            jobs += pair_jobs('M4', f'β {beta}', pairs1, (60.0, 150.0), beta=beta)
    if 'M5' in METHODS:
        hb = hubs()
        log('M5 환승 거점:', ', '.join(f'{net.name.get(h, h)}({c}개 노선)' for h, c in hb))
        for gA in [g for g in G['un'].index[:30] if rep_stop(g) is not None]:
            for h, c in hb:
                if 2000.0 <= dist(rep_stop(gA), h) <= 12000.0:
                    jobs.append(('M5', '지선형: 못 가는 수요 상위 30동 ↔ N노선 환승 거점 2-12km 40-90분', gA, f'환승거점:{h}', (40.0, 90.0), None))
    if 'M6' in METHODS:
        g2 = G['gap'][G['gap'].o != G['gap'].d].copy()
        g2['k'] = [tuple(sorted((o, d))) for o, d in zip(g2.o, g2.d)]
        top = g2.groupby('k').un.sum().sort_values(ascending=False)
        pairs6 = []
        for (o, d), v in top.items():
            a, b = rep_stop(o), rep_stop(d)
            if a is not None and b is not None and 3000.0 <= dist(a, b) <= 20000.0:
                pairs6.append((o, d))
            if len(pairs6) >= 80:
                break
        jobs += pair_jobs('M6', '못 가는 수요 동 쌍 상위 80 3-20km 60-180분', pairs6, (60.0, 180.0))
    if os.environ.get('RR_MAXJOBS'):                       # 시험용: 방법마다 앞 n개만
        n = int(os.environ['RR_MAXJOBS']); cnt = {}; kept = []
        for j in jobs:
            cnt[j[0]] = cnt.get(j[0], 0) + 1
            if cnt[j[0]] <= n:
                kept.append(j)
        jobs = kept
    log(f'일감 {len(jobs)}개(거점 쌍 × 방법: ' + ', '.join(f'{m} {sum(j[0] == m for j in jobs)}' for m in METHODS) + f'), 일꾼 {WORKERS}')
    pool, why = [], {}

    def collect(fn, items, tag):
        res = []
        if WORKERS > 1:
            with ProcessPoolExecutor(max_workers=WORKERS) as ex:
                it = ex.map(fn, items, chunksize=2)
                for i, r in enumerate(it):
                    res.append(r)
                    if (i + 1) % 50 == 0 or i + 1 == len(items):
                        log(f'  {tag} {i + 1}/{len(items)} 후보 {sum(len(x[0]) for x in res)} ({time.time() - t0:.0f}s)')
        else:
            for i, j in enumerate(items):
                res.append(fn(j))
                if (i + 1) % 50 == 0 or i + 1 == len(items):
                    log(f'  {tag} {i + 1}/{len(items)} 후보 {sum(len(x[0]) for x in res)} ({time.time() - t0:.0f}s)')
        return res
    for j, (recs, w) in zip(jobs, collect(run_job, jobs, '거점 쌍')):
        pool += recs
        for k, v in w.items():
            why[(j[0], k)] = why.get((j[0], k), 0) + v
    # M3 대안 길(M1 쌍마다 첫 후보를 바탕으로 2개까지)
    if 'M3' in METHODS:
        n0 = len(pool)
        base = {}
        for r in pool:
            if r['method'] == 'M1':
                base.setdefault((r['A'], r['B']), r)
        for recs, w in collect(run_m3, list(base.values()), 'M3'):
            pool += recs
            for k, v in w.items():
                why[('M3', k)] = why.get(('M3', k), 0) + v
        log(f'M3 끝: 후보 {len(pool) - n0}개 ({time.time() - t0:.0f}s)')
    for i, r in enumerate(pool):
        r['id'] = f"{r['method']}-{i + 1:05d}"
    # 겹침 묶기(같은 차고지 안)
    n = len(pool); keep = []
    if n:
        nodes = sorted({x for r in pool for x in r['stops']}); ni = {x: i for i, x in enumerate(nodes)}
        rows = np.concatenate([[k] * len(set(r['stops'])) for k, r in enumerate(pool)])
        cols = np.concatenate([[ni[x] for x in set(r['stops'])] for r in pool])
        M = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, len(nodes)))
        inter = (M @ M.T).tocoo(); size = np.asarray(M.sum(1)).ravel()
        par = list(range(n))

        def find(i):
            while par[i] != i:
                par[i] = par[par[i]]; i = par[i]
            return i
        for i, j, v in zip(inter.row, inter.col, inter.data):
            if i < j and pool[i]['gid'] == pool[j]['gid'] and v / (size[i] + size[j] - v) >= 0.85:
                ri, rj = find(i), find(j)
                if ri != rj:
                    par[max(ri, rj)] = min(ri, rj)
        groups = {}
        for k in range(n):
            groups.setdefault(find(k), []).append(k)

        def score(k):
            r = pool[k]
            c = np.nanmin([r['cov_A'], r['cov_B']]) if not (np.isnan(r['cov_A']) and np.isnan(r['cov_B'])) else 0.0
            return (-round(float(c), 2), r['cycle_min'])
        for r0, ks in sorted(groups.items()):
            best = min(ks, key=score)
            rec = dict(pool[best]); rec['members'] = [pool[k]['id'] for k in ks if k != best]
            rec['member_methods'] = sorted({pool[k]['method'] for k in ks})
            keep.append(rec)
    log(f'겹침 묶기(같은 차고지 안): 후보 {n}개 → {len(keep)}개')
    for m in METHODS:
        log(f'  {m}: 만든 {sum(r["method"] == m for r in pool)}, 남은 대표 {sum(r["method"] == m for r in keep)}')
    log('버린 까닭(방법, 까닭): 개수: ', {f'{k[0]} {k[1]}': v for k, v in sorted(why.items())})
    json.dump(keep, open(os.path.join(OUT, f'pool_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    df = pd.DataFrame([{k: v for k, v in r.items() if k not in ('stops', 'members')} for r in keep])
    if len(df):
        df['member_methods'] = df['member_methods'].apply(lambda x: ','.join(x)); df['n_members'] = [len(r['members']) for r in keep]
        df['strict'] = (df.cov_A.fillna(1) >= 0.5) & (df.cov_B.fillna(1) >= 0.5) & (df.garage_conf == '공식') & ~df.turn_uses_garage
        df.to_csv(os.path.join(OUT, f'pool_{nt}.csv'), index=False, encoding='utf-8-sig')
        log(df[['cycle_min', 'len_out_km', 'circ_out', 'circ_back', 'same150', 'max_div_m', 'garage_circ_m', 'cov_A', 'cov_B', 'n_max_share', 'ff_share', 'expwy_ramp_m']].describe().round(2).to_string())
        log('엄격(두 거점 덮음 ≥ 0.5, 공식 차고지, 회차에 남의 차고지 안 씀) 통과:', int(df.strict.sum()), '/', len(df))
    log('done', round(time.time() - t0), 's')


if __name__ == '__main__':
    main()
