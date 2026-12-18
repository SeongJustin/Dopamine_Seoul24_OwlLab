"""환승 대기 승객별 평균 및 표준편차(현행 시간표 기다리기 없음 vs 최종 시간표 + R1 기다리기), hold_holdout와 같은 설정, 같은 밤
사용: python calc_xfer_sd.py <scen> <안: none | R1> <n> <seed0> [밤: 평일 | 휴일전날] [최종 안 시간표(기다리기 표 이름용)] [기다리기 씨앗 s1 | s2]
환승 대기 20분 초과 비율(xfer_p20)도 냄(개선안 비교 탭의 표준편차 및 20분 초과 칸)
환경 변수: OPT2_DATA, OPT2_LOGS(운행일). OPT2_HOLD_SCEN은 이 스크립트가 넣음
"""
import os, sys, json, time
P = os.environ.get('PROJ') or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(P, 'scripts', 'opt2'))
SC = sys.argv[1]
os.environ['OPT2_HOLD_SCEN'] = SC
from multiprocessing import Pool
import numpy as np
import hold_confirm_v1 as hc
import hold_cell_refine as hcr
import opt2cfg
import opt_v6 as o
import sim_v1, eval_v6

NT = sys.argv[5] if len(sys.argv) > 5 else '평일'; START = 'goal'; K = 0.25
FIN = sys.argv[6] if len(sys.argv) > 6 else 'jointgms10p15s16_optx_law_rb_final_wd'
HS = sys.argv[7] if len(sys.argv) > 7 else 's2'
TAB = f'holds_rl2_goal_{NT}_cem_warm_st_base+nov+dlnn_{HS}_h5'
STEM = f'goal_{NT}_goal_{NT}_cem_warm_st_base+nov+dlnn_{HS}_h5_on_{FIN}'


def tables():
    key = json.load(open(os.path.join(o.D, f'holds_jointg_{START}_{NT}.json'), encoding='utf-8'))
    F = {(str(rt), int(ib)): [min(float(h), 5.0)] * 7 for rt, ib, h in key['hubs']}
    tj = json.load(open(os.path.join(o.D, TAB + '.json'), encoding='utf-8'))
    hubs = [(str(rt), int(ib)) for rt, ib in tj['hubs']]
    Ht = {h: [float(v) for v in tj['H_by_hour'][j]] for j, h in enumerate(hubs)}
    return {'H': None, 'L': None, 'F': F, 'theta': 0.3, 'PL': None, 'xmass': 'alight', 'Htab': Ht, 'tab_hubs': hubs,
            'theta_tab': float(tj.get('theta', 0.3)), 'hmax': 5.0}


def one(a):
    name, sd = a
    G = hc.G; sc = G['scen']
    dm = eval_v6.dep_map(sc, G['base'], G['sig'], G['sig_b'])
    Pp, B = sim_v1.simulate(G['net'], sc, seed=sd, noise_k=G['k'], xfer=G['X'], hold=hc.hold_for(name), route_rng=True, dep_sd=G['sig'],
                            dep_sd_by_route=dm, dwell=(0.0, 0.0, 0.0), win_scen=G['base'])
    ok = ~Pp['stranded']
    xw = Pp.loc[ok & Pp['xfer'], 'wait'].to_numpy(dtype=float)
    fw = Pp.loc[ok & ~Pp['xfer'], 'wait'].to_numpy(dtype=float)
    return sd, len(xw), float(xw.sum()), float((xw ** 2).sum()), len(fw), float(fw.sum()), float((fw ** 2).sum()), int((xw > 20).sum())


if __name__ == '__main__':
    an = sys.argv[2]; n = int(sys.argv[3]); s0 = int(sys.argv[4])
    T = tables()
    if an == 'R1':
        st = json.load(open(os.path.join(opt2cfg.LOGS, f'holds_cell_refine_{STEM}_z1.json'), encoding='utf-8'))['settings']
        name = hcr.nm_of({int(c): float(s) for c, s in st['cells_scales']}, float(st['theta_mult']))
    else:
        name = an
    t0 = time.time()
    with Pool(6, initializer=hcr._init_w, initargs=(NT, START, K, T)) as pool:
        R = pool.map(one, [(name, s) for s in range(s0, s0 + n)], chunksize=1)
    A = np.array([r[1:] for r in R])
    def st_(c, s, ss):
        N = A[:, c].sum(); m = A[:, s].sum() / N; v = A[:, ss].sum() / N - m * m
        return N, m, v ** 0.5
    nx, mx, sx = st_(0, 1, 2); nf, mf, sf = st_(3, 4, 5)
    pm = A[:, 1] / A[:, 0]
    out = {'scen': SC, 'an': an, 'n': n, 'seed0': s0, 'xfer_n_per_night': nx / n, 'xfer_mean': mx, 'xfer_sd': sx,
           'xfer_mean_night_se': float(pm.std(ddof=1) / n ** 0.5), 'xfer_p20': float(A[:, 6].sum() / nx), 'nt': NT, 'first_mean': mf, 'first_sd': sf, 'sec': round(time.time() - t0)}
    print(json.dumps(out, ensure_ascii=False))
    open(os.path.join(opt2cfg.LOGS, f'xsd_{NT}_{an}_{SC}_{n}_{s0}.json'), 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False))
