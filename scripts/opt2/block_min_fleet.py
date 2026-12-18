"""차량 돌려쓰기(블록): 시간표 안마다 '최소 필요 차량 수'를 바퀴 잇기(경로 덮개)로 정확히 셈.

한 바퀴(기점 → 회차 → 기점)를 마친 차는 규정 휴식(시행규칙 제44조의6: 바퀴 2시간 미만 10분, 2~4시간 15분 및 4시간 이상 30분)
뒤에 다음 바퀴를 탈 수 있음. 바퀴 i 다음에 바퀴 j를 같은 차가 탈 수 있으면 i → j 화살표를 긋고, 화살표 그래프(DAG)의
최소 경로 덮개 = 바퀴 수 − 최대 짝짓기(이분 그래프) = 최소 차량 수.

바꿔 보는 규칙(가정):
  own  : 제 노선 및 제 기점에서만 다음 바퀴(지금 셈과 같음 = rest_fleet_check의 conclaw_dep: 맞는지 확인용)
  site : 같은 곳(기점 좌표 300 m 안)이면 다른 노선 바퀴도 탐(공영차고지 및 환승센터를 함께 쓰는 노선끼리 차를 돌려씀),
          옮기는 시간 0분(같은 차고지)
  near : 기점끼리 2 km 안이면 빈 차로 옮겨 탐(옮기는 시간 = 직선거리 × 1.4 ÷ 시속 25 km + 3분)
현실 제약: 노선마다 운수회사가 다르면 차를 돌려쓰려면 회사 사이 협약(공동 배차)이 필요함: 'site' 및 'near'는
'공영차고지 공동 배차'를 했을 때의 상한으로 읽음. 노선별 운수회사 자료가 없어 회사 제약은 넣지 못함.

쓰기: python scripts/opt2/block_min_fleet.py [he wd] [--plans a,b,...] [--near-km 2]
출력: <OPT2_LOGS>/block_fleet_<밤>.csv(안 × 규칙), block_fleet_요약.md
"""
import os, sys, json, glob, time, argparse
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import sim
import fastcost5 as fc
from rest_fleet_check import law_rest

D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}
SITE_KM = 0.3


def terminals():
    """노선 및 출발 끝(0 = A 기점, T = 회차 B) → (이름, x km, y km)"""
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    out = {}
    for rt, v in R.items():
        st, t = v['stops'], int(v['turn'])
        for key, s in (('A', st[0]), ('B', st[t])):
            out[(rt, key)] = (s['nm'], s['x'] * 88.0, s['y'] * 111.0)
    return out


def sites(term):
    """300 m 안 기점을 한 곳으로 묶음(단순 연결)"""
    keys = list(term)
    xy = np.array([[term[k][1], term[k][2]] for k in keys])
    lab = list(range(len(keys)))

    def find(i):
        while lab[i] != i:
            lab[i] = lab[lab[i]]
            i = lab[i]
        return i
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            if np.hypot(*(xy[i] - xy[j])) <= SITE_KM:
                lab[find(i)] = find(j)
    roots = {}
    return {k: roots.setdefault(find(i), len(roots)) for i, k in enumerate(keys)}, xy, keys


def loops(net, plan):
    """안 → 바퀴 표: route, end(A/B), start, end_t, rest"""
    rows = []
    for rt, runs in plan.items():
        if rt not in net.r or not runs:
            continue
        r = net.r[rt]
        s0s = np.array([int(x[0]) for x in runs], np.int64)
        t0s = np.array([float(x[1]) for x in runs], np.float64)
        S, Tm = fc.plan_matrix(np.ascontiguousarray(r['med'], np.float64), int(r['N']), s0s, t0s)
        for k in range(len(runs)):
            st, en = float(Tm[k, 0]), float(Tm[k, -1])
            rows.append((rt, 'A' if s0s[k] == 0 else 'B', st, en, law_rest(en - st)))
    return rows


def min_fleet(rows, mode, site_of, txy, tkeys, near_km):
    n = len(rows)
    if n == 0:
        return 0, 0.0, {}
    tidx = {k: i for i, k in enumerate(tkeys)}
    st = np.array([r[2] for r in rows]); ready = np.array([r[3] + r[4] for r in rows])
    loc = [(r[0], r[1]) for r in rows]
    li = np.array([tidx[l] for l in loc])
    dist = np.hypot(txy[li][:, None, 0] - txy[li][None, :, 0], txy[li][:, None, 1] - txy[li][None, :, 1])   # i 끝 → j 시작(km)
    if mode == 'own':
        ok_loc = np.array([[loc[i] == loc[j] for j in range(n)] for i in range(n)])
        dh = np.zeros((n, n))
    elif mode == 'site':
        sid = np.array([site_of[l] for l in loc])
        ok_loc = sid[:, None] == sid[None, :]
        dh = np.zeros((n, n))
    else:
        sid = np.array([site_of[l] for l in loc])
        same = sid[:, None] == sid[None, :]
        ok_loc = same | (dist <= near_km)
        dh = np.where(same, 0.0, dist * 1.4 / 25.0 * 60.0 + 3.0)
    A = ok_loc & (ready[:, None] + dh <= st[None, :])
    np.fill_diagonal(A, False)
    m = maximum_bipartite_matching(csr_matrix(A.astype(np.int8)), perm_type='column')   # m[i] = 짝 j(-1 없음)
    used = m >= 0
    fleet = n - int(used.sum())
    dh_km = float(sum(dist[i, m[i]] * 1.4 for i in np.where(used)[0] if dh[i, m[i]] > 0))
    # 차량별 출발 곳(사슬 머리) 세기
    has_pred = np.zeros(n, bool)
    has_pred[m[used]] = True
    heads = {}
    for i in np.where(~has_pred)[0]:
        heads[loc[i]] = heads.get(loc[i], 0) + 1
    return fleet, dh_km, heads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('nights', nargs='*', default=['he', 'wd'])
    ap.add_argument('--plans', default='')
    ap.add_argument('--near-km', type=float, default=2.0)
    a = ap.parse_args()
    import pandas as pd
    term = terminals()
    site_of, txy, tkeys = sites(term)
    shared = {}
    for k, s in site_of.items():
        shared.setdefault(s, []).append(k)
    md = [f'# 차량 돌려쓰기: 최소 필요 차량 수 ({time.strftime("%Y-%m-%d %H:%M")})', '',
          '바퀴 잇기(경로 덮개)로 센 최소 차량 수. 쉼은 규정(바퀴 2시간 미만 10분, 2~4시간 15분, 4시간 이상 30분). '
          'own = 제 노선 및 제 기점만, site = 같은 곳(300 m 안) 노선끼리 돌려씀, '
          f'near = {a.near_km:g} km 안 기점까지 빈 차로 옮김(직선 × 1.4 ÷ 시속 25 km + 3분). '
          'site, near는 노선별 운수회사가 달라도 공동 배차를 한다고 본 상한.', '',
          '함께 쓰는 곳: ' + ', '.join('/'.join(f'{k[0]}{k[1]}' for k in v) + f' ({term[v[0]][0][:12]})' for v in shared.values() if len(v) > 1), '']
    allrows = []
    for nk in a.nights:
        nt = NT[nk]
        net = sim.Net(nt, speed=True)
        files = sorted(glob.glob(os.path.join(D, f'scen_v6_*_{nt}.json')))
        names = [os.path.basename(f)[len('scen_v6_'):-len(f'_{nt}.json')] for f in files]
        want = [p for p in a.plans.split(',') if p] or names
        res = []
        for pn in want:
            if pn not in names:
                continue
            plan = json.load(open(os.path.join(D, f'scen_v6_{pn}_{nt}.json'), encoding='utf-8'))
            rows = loops(net, plan)
            rec = dict(plan=pn, loops=len(rows), veh_h=round(sum(r[3] - r[2] for r in rows) / 60.0, 1))
            for mode in ('own', 'site', 'near'):
                f, dk, heads = min_fleet(rows, mode, site_of, txy, tkeys, a.near_km)
                rec[mode] = f
                if mode == 'near':
                    rec['near_dh_km'] = round(dk, 1)
            res.append(rec)
            print(nt, rec, flush=True)
        df = pd.DataFrame(res)
        df.to_csv(os.path.join(L, f'block_fleet_{nt}.csv'), index=False, encoding='utf-8-sig')
        allrows.append((nt, df))
        b = df[df.plan == 'base'].iloc[0] if (df.plan == 'base').any() else None
        md += [f'## {nt}', '', '| 안 | 바퀴 수 | 차량 시간 | own(제 기점) | site(같은 곳 돌려씀) | near(옮겨 탐) | 빈 차 옮김 km |', '|---|---|---|---|---|---|---|']
        for _, r in df.iterrows():
            dd = (lambda c: f'{int(r[c])}' + (f' ({int(r[c] - b[c]):+d})' if b is not None else ''))
            md.append(f'| {r.plan} | {int(r.loops)} | {r.veh_h:.1f} | {dd("own")} | {dd("site")} | {dd("near")} | {r.near_dh_km:.1f} |')
        md.append('')
    p = os.path.join(L, 'block_fleet_요약.md')
    open(p, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('->', p)


if __name__ == '__main__':
    main()
