"""R2 새 노선용 길 그래프(회전 단위 + 실제 도로선)와 새 노선 만들기

규칙:
  실제 도로선: 구간 길이, 방향 및 검사를 노선경로.csv 도로선으로(rr_geo.py → data/edge_geo.pkl). 구간 안 유턴 및 고리(uedge)는
        뒤집는 회전처럼 고른 끝 둘레에서만. 정류소에서 꺾는 각도는 도로선 방향(들어올 때 끝 40m, 나갈 때 처음 40m)으로 잼.
        되돌아감 검사도 도로선(25m 간격 점)으로: 길 따라 350m 넘게 간 뒤 80m 안으로 돌아오면(차고지 드나드는 정류소 300m 안 및 회차 도로선 100m 안은 빼고).
  차고지: 차고지 = 둘레 300m 안 정류소 묶음. 어느 방향으로든 드나듦(차고지 안에서 쉬고 돌아 나옴). 차고지 둘레 맴돎 ≤ 1.5km.
  차고지 확인: 노선기본정보 기점명에 차고지나 공영이 있으면 '공식', 종점이나 기점이면 '종점', 아니면 차고지로 안 씀. 300m 안은 한 차고지로 합침.
  회차 끝: ① 공식 회차지(노선별 경유 정류소 API의 transYn = Y)와 그 노선이 되돌아 나오는 정류소까지 ② 기존 버스가 실제로
        P턴 및 블록 돌기 하는 구간(도로선 uedge, 공식 회차지에서 300m 넘게 떨어진 곳). 교차로 유턴은 쓰지 않음(서울은 P턴).
  같은 길: 차고지 드나드는 정류소 300m 안 및 회차 도로선 100m 안을 뺀 도로선 길이 중 상대 방향 도로선 150m 안 몫 ≥ 0.8, 그리고 150m 넘게 갈라진 연속 구간 ≤ 500m(두 방향 모두).
        어기면 갈라진 가는 길 구간에 벌점을 주고 한 번 더 찾음.
  굴곡도: 도로 길이로, 분모 = 같은 회전 그래프(끝 둘레 뒤집기 포함)의 최단 도로 거리.
"""
import re, math, pickle, os
import numpy as np, pandas as pd
import scipy.sparse as sp
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

CS = math.cos(math.radians(37.55))
MXY = np.array([111320.0 * CS, 110540.0])
REG_TYPES = ('간선', '지선', 'N')
SPECIAL = re.compile(r'새벽|출근|퇴근|[가-힣]A\d|^N\d{4}')
NOT_GARAGE = re.compile(r'^8\d{3}')
NORTH_GU = {'11110', '11140', '11170', '11200', '11215', '11230', '11260', '11290', '11305', '11320', '11350', '11380', '11410', '11440'}
LONG_M, BRIDGE_M = 1200.0, 3500.0
ANG_REV = 150.0
ZONE_M, CHECK_ZONE_M = 500.0, 700.0
GARAGE_R, CIRCLE_MAX = 300.0, 1500.0
PT_MAX, PT_NEAR = 1500.0, 80.0          # 새 P턴: 블록 돌기 길이 1.5km 안, 반대 방향 구간이 들어온 정류소 80m 안
TURN_ANG, PTURN_LAT = 135.0, 40.0       # 회차 끝: 135° 넘게 뒤집힘, P턴은 옆으로 40m 넘게
GARAGE_IO = 100.0                      # 차고지에서 나가는 정류소와 들어오는 정류소: 묶음 노선 첫 정류소와 끝 정류소 100m 안
BT_GAP, BT_NEAR = 350.0, 80.0
GZONE_M, TZONE_M = 300.0, 100.0        # 검사 제외: 차고지 드나드는 정류소 300m, 회차 도로선 100m
LOOP_M = 300.0                         # 같은 방향으로 300m 넘게 겹치면 고리
SAME_M, SAME_SHARE, DIV_MAX = 150.0, 0.8, 500.0
CIRC_MAX = 1.25
STEP = 25.0
TWIN_M = 80.0                          # 반대 방향 도로선 80m 안 몫(참고 지표)
REV_PEN = 10.0                         # 같은 길로 되돌아올 수 없는 구간: 가는 길 비용 × 10


def regular(nm, rtype):
    return (str(rtype) in REG_TYPES) and not SPECIAL.search(str(nm))


def _seg_dist(Q, A, B):
    if len(A) == 0:
        return np.full(len(Q), np.inf)
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-9)
    best = np.full(len(Q), np.inf)
    for k in range(0, len(A), 64):
        a, ab, l2 = A[k:k + 64], AB[k:k + 64], L2[k:k + 64]
        t = np.clip(((Q[:, None, :] - a[None]) * ab[None]).sum(2) / l2[None], 0, 1)
        pr = a[None] + t[..., None] * ab[None]
        best = np.minimum(best, np.sqrt(((Q[:, None, :] - pr) ** 2).sum(2)).min(1))
    return best


def _pt_dist(Q, Pd):
    """Q 점들에서 촘촘한 점 줄 Pd(25m 간격 다시 뽑은 도로선)까지 가장 가까운 거리: 선분 거리 근사(오차 ≤ 12.5m)"""
    if len(Pd) == 0:
        return np.full(len(Q), np.inf)
    return cKDTree(Pd).query(Q, k=1)[0]


def resample(P, step=STEP):
    """꺾은선을 step 간격 점으로(누적 길이 함께)"""
    seg = np.hypot(*np.diff(P, axis=0).T)
    L = np.r_[0.0, np.cumsum(seg)]
    if L[-1] <= 0:
        return P[:1], np.zeros(1)
    t = np.r_[np.arange(0.0, L[-1], step), L[-1]]
    return np.c_[np.interp(t, L, P[:, 0]), np.interp(t, L, P[:, 1])], t


class Net5:
    def __init__(self, stops, route_seq, edges, geo, basic=None, official=None, bad_edges=None):
        S = stops
        self.name = dict(zip(S.node_id.astype(int), S.name.astype(str)))
        self.dong = dict(zip(S.node_id.astype(int), S.dong.astype(str)))
        self.xy = {int(n): (float(x) * MXY[0], float(y) * MXY[1]) for n, x, y in zip(S.node_id, S.lon, S.lat)}
        Q = route_seq.sort_values(['route_id', 'seq'])
        self.seqs = {(int(r), str(n), str(t)): [int(s) for s in g.node_id.values] for (r, n, t), g in Q.groupby(['route_id', 'route_nm', 'rtype'], sort=False)}
        self.reg = {k: v for k, v in self.seqs.items() if regular(k[1], k[2]) and len(v) >= 4}
        regnames = {k[1] for k in self.reg}
        E = edges.copy()
        isreg = E.routes.astype(str).str.split(',').apply(lambda xs: any(x in regnames for x in xs)).values
        virt = np.array([('가상' in self.name.get(int(a), '')) or ('가상' in self.name.get(int(b), '')) for a, b in zip(E.a, E.b)])
        ga = np.array([self.dong.get(int(a), '')[:5] for a in E.a]); gb = np.array([self.dong.get(int(b), '')[:5] for b in E.b])
        seoul2 = np.char.startswith(ga.astype(str), '11') & np.char.startswith(gb.astype(str), '11')
        cross = seoul2 & (np.isin(ga, list(NORTH_GU)) != np.isin(gb, list(NORTH_GU)))
        d = E.dist_m.values.astype(float)
        keep = isreg & ~virt & ((d <= LONG_M) | (cross & (d <= BRIDGE_M)))
        bad = np.array([(int(a), int(b)) in (bad_edges or set()) for a, b in zip(E.a, E.b)])
        self.dropped = {'정규 노선 안 다님': int((~isreg).sum()), '가상 정류소': int((isreg & virt).sum()),
                        '1.2km 넘음(서울 안 3.5km 이하 다리 빼고)': int((isreg & ~virt & ~((d <= LONG_M) | (cross & (d <= BRIDGE_M)))).sum()),
                        '도시고속도로 300m 넘게 달림': int((keep & bad).sum())}
        E = E[keep & ~bad].reset_index(drop=True)
        self.ea = E.a.values.astype(np.int64); self.eb = E.b.values.astype(np.int64)
        self.ew = E.t_night.values.astype(float) / 60.0
        self.ne = len(E)
        self.eid = {(int(a), int(b)): k for k, (a, b) in enumerate(zip(self.ea, self.eb))}
        # ---- 도로선 ----
        self.geo, self.ed = [], np.zeros(self.ne)
        self.h_in = np.full((self.ne, 2), np.nan); self.h_out = np.full((self.ne, 2), np.nan)
        self.uedge = np.zeros(self.ne, bool)
        for k, (a, b) in enumerate(zip(self.ea, self.eb)):
            g = geo.get((int(a), int(b)))
            pa, pb = np.array(self.xy.get(int(a), (np.nan, np.nan))), np.array(self.xy.get(int(b), (np.nan, np.nan)))
            if g is not None:
                P = g['pts']; self.ed[k] = max(g['L'], 1.0)
                self.h_in[k] = g['h_in']; self.h_out[k] = g['h_out']; self.uedge[k] = g['uedge']
            else:
                P = np.vstack([pa, pb]); self.ed[k] = max(1.3 * float(np.hypot(*(pb - pa))), 1.0)
                v = pb - pa; n = np.hypot(*v)
                if n > 0:
                    self.h_in[k] = self.h_out[k] = v / n
            self.geo.append(P)
        self.twin = self._twin()
        self.pa = np.array([self.xy.get(int(a), (np.nan, np.nan)) for a in self.ea])
        self.pb = np.array([self.xy.get(int(b), (np.nan, np.nan)) for b in self.eb])
        self.out_e, self.in_e = {}, {}
        for k, (a, b) in enumerate(zip(self.ea, self.eb)):
            self.out_e.setdefault(int(a), []).append(k); self.in_e.setdefault(int(b), []).append(k)
        obs = set()
        for seq in self.reg.values():
            for a, b, c in zip(seq[:-2], seq[1:-1], seq[2:]):
                obs.add((a, b, c))
        fr, to, rf, rt = [], [], [], []
        crev = math.cos(math.radians(ANG_REV))
        for b, ins in self.in_e.items():
            for e1 in ins:
                a = int(self.ea[e1])
                for e2 in self.out_e.get(b, []):
                    c = int(self.eb[e2])
                    ob = (a, b, c) in obs
                    if c == a and not ob:
                        continue
                    hi, ho = self.h_in[e1], self.h_out[e2]
                    cosang = float(hi @ ho) if np.isfinite(hi).all() and np.isfinite(ho).all() else 1.0
                    rev = cosang < crev or self.uedge[e2]
                    if rev:
                        if ob:
                            rf.append(e1); rt.append(e2)          # 기존 노선이 하는 뒤집기, 유턴 및 고리 → 끝 둘레에서만
                    elif ob or cosang >= crev:
                        fr.append(e1); to.append(e2)
        self.arc_f, self.arc_t = np.array(fr, np.int64), np.array(to, np.int64)
        self.rev_f, self.rev_t = np.array(rf, np.int64), np.array(rt, np.int64)
        self.rev_piv = np.array([self.xy.get(int(self.eb[e]), (np.nan, np.nan)) for e in self.rev_f]).reshape(-1, 2)
        self.rev_set = set(zip(self.rev_f.tolist(), self.rev_t.tolist()))
        self.basic = basic if basic is not None else {}
        self.official = official if official is not None else {}
        self.rev_ok, self.rev_info = self._reversible()
        self.use_new_pturn = False                      # 새 P턴(정류소 사이 버스 구간만으로 블록 돌기)은 찾기 어려워(표본 10%만) 쓰지 않음

    def _twin(self, r=TWIN_M):
        """구간 도로선 길이 중 반대 방향(방향 차 > 135°) 다른 구간 도로선이 r 안에 있는 몫: 양방향 버스길인지"""
        pts, hd, own = [], [], []
        for k, P in enumerate(self.geo):
            if len(P) < 2:
                continue
            Q, _ = resample(P, STEP)
            if len(Q) < 2:
                Q = P
            v = np.diff(Q, axis=0); n = np.hypot(*v.T); ok = n > 0
            pts.append(((Q[:-1] + Q[1:]) / 2)[ok]); hd.append(np.arctan2(v[ok, 1], v[ok, 0])); own.append(np.full(int(ok.sum()), k))
        X = np.vstack(pts); H = np.concatenate(hd); O = np.concatenate(own)
        nb = 8; bins = ((H + np.pi) / (2 * np.pi) * nb).astype(int) % nb
        trees = {b: (cKDTree(X[bins == b]), O[bins == b], H[bins == b]) for b in range(nb) if (bins == b).any()}
        hit = np.zeros(len(X), bool)
        for b in range(nb):
            m = np.nonzero(bins == b)[0]
            for ob in ((b + nb // 2 - 1) % nb, (b + nb // 2) % nb, (b + nb // 2 + 1) % nb):
                if ob not in trees:
                    continue
                tr, oo, hh = trees[ob]
                d, j = tr.query(X[m], k=4, distance_upper_bound=r)
                for c in range(d.shape[1]):
                    ok = np.isfinite(d[:, c])
                    jj = np.where(ok, j[:, c], 0)
                    diff = np.abs(((hh[jj] - H[m] + np.pi) % (2 * np.pi)) - np.pi)
                    hit[m] |= ok & (diff > np.radians(135.0)) & (oo[jj] != O[m])
        share = np.zeros(self.ne)
        cnt = np.bincount(O, minlength=self.ne); hs = np.bincount(O, weights=hit.astype(float), minlength=self.ne)
        share[cnt > 0] = hs[cnt > 0] / cnt[cnt > 0]
        return share

    def _reversible(self, R=250.0, corr=SAME_M):
        """구간마다 '같은 길 반대 방향으로 되돌아올 수 있나': b 둘레 R 안 정류소에서 a 둘레 R 안 정류소까지 회전 그래프(뒤집기 없음)
        최단 도로 길이 길을 찾고, 그 길 도로선의 80% 넘게가 이 구간 도로선 150m 안이고 이 구간 도로선의 80% 넘게를 덮으면 OK.
        결과는 data/edge_rev.pkl 에 저장(구간, 도로선 및 회전이 같으면 다시 씀)."""
        import hashlib
        key = hashlib.md5(np.r_[self.ea, self.eb, self.arc_f, self.arc_t, np.round(self.ed)].astype(np.int64).tobytes()).hexdigest()
        cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'edge_rev.pkl')
        try:
            import rrcfg
            cache = os.path.join(rrcfg.RRD, 'edge_rev.pkl')
        except Exception:
            pass
        if os.path.exists(cache):
            c = pickle.load(open(cache, 'rb'))
            if c.get('key') == key:
                return c['ok'], c['info']
        ne = self.ne
        M = sp.csr_matrix((self.ed[self.arc_t], (self.arc_f, self.arc_t)), shape=(ne, ne))
        ids = [n for n in self.xy if n in self.in_e]
        tr = cKDTree(np.array([self.xy[n] for n in ids]))
        ok = np.zeros(ne, bool); info = np.zeros((ne, 3))
        for k in range(ne):
            a, b = int(self.ea[k]), int(self.eb[k])
            if a not in self.xy or b not in self.xy:
                continue
            S = sorted({e for j in tr.query_ball_point(self.xy[b], R) for e in self.in_e[ids[j]]})
            Tg = np.array(sorted({e for j in tr.query_ball_point(self.xy[a], R) for e in self.in_e[ids[j]]}), np.int64)
            if not S or not len(Tg):
                continue
            lim = 1.6 * self.ed[k] + 2 * R + 300.0
            D, Pr, _ = dijkstra(M, directed=True, indices=S, min_only=True, limit=lim, return_predecessors=True)
            Dt = D[Tg]
            if not np.isfinite(Dt).any():
                info[k] = (np.inf, 0, 0)
                continue
            t = int(Tg[int(np.argmin(Dt))])
            path = [t]
            while Pr[path[-1]] >= 0:
                path.append(int(Pr[path[-1]]))
            path = path[::-1][1:]                        # 처음(출발) 구간 빼고
            if not path:
                ok[k] = True; info[k] = (0.0, 1.0, 1.0)
                continue
            Lp, _ = self.line(path)
            Qp, _ = resample(Lp); Qe, _ = resample(self.geo[k])
            s1 = float((_seg_dist(Qp, Qe[:-1], Qe[1:]) <= corr).mean()) if len(Qe) > 1 else 1.0
            s2 = float((_seg_dist(Qe, Qp[:-1], Qp[1:]) <= corr).mean()) if len(Qp) > 1 else 0.0
            info[k] = (float(D[t]), s1, s2)
            ok[k] = (s1 >= SAME_SHARE) and (s2 >= SAME_SHARE)
        pickle.dump({'key': key, 'ok': ok, 'info': info}, open(cache, 'wb'))
        return ok, info

    # ---------------- 끝 자리 ----------------
    def garages(self):
        """차고지 묶음: 정규 간선, 지선, N(맞춤, 순환 및 특수 뺌) 노선의 첫 정류소(마지막 정류소가 600m 안), 서울 안.
        확실도: 노선기본정보 기점명에 차고지나 공영, 또는 첫 정류소 300m 안 정류소 이름에 '차고지' → '공식'(차고지),
        기점명이나 300m 안 정류소 이름에 종점이나 기점 → '종점'. 그 밖(학교 및 역 앞 등)은 차고지로 안 씀. 300m 안은 하나로.
        차고지 묶음 정류소는 서울 안 정류소만."""
        allids = [n for n in self.xy if n in self.name]
        alltr = cKDTree(np.array([self.xy[n] for n in allids]))
        rows = []
        for (rid, nm, rt), seq in self.reg.items():
            if NOT_GARAGE.search(nm):
                continue
            a, b = seq[-1], seq[0]
            if a not in self.xy or b not in self.xy or not self.dong.get(b, '').startswith('11'):
                continue
            if np.hypot(*(np.array(self.xy[a]) - np.array(self.xy[b]))) > 600.0:
                continue
            gn = str(self.basic.get(nm, ''))
            near = ' '.join(self.name[allids[j]] for j in alltr.query_ball_point(self.xy[b], GARAGE_R))
            if re.search('차고지|공영', gn):
                conf, ev = '공식', '기점명'
            elif '차고지' in near:
                conf, ev = '공식', '정류소 이름'
            elif re.search('종점|기점', gn):
                conf, ev = '종점', '기점명'
            elif re.search('종점|기점', near):
                conf, ev = '종점', '정류소 이름'
            else:
                continue
            nm_g = gn if ev == '기점명' else next((x for x in near.split(' ') if re.search('차고지|종점|기점', x)), gn)
            rows.append({'stop': b, 'last': a, 'x': self.xy[b][0], 'y': self.xy[b][1], 'route': nm, 'gname': nm_g, 'conf': conf, 'ev': ev})
        R = pd.DataFrame(rows)
        P = R[['x', 'y']].values
        lab = -np.ones(len(R), int); c = 0
        order = np.argsort([0 if k == '공식' else 1 for k in R.conf], kind='stable')
        for i in order:
            if lab[i] >= 0:
                continue
            m = (np.hypot(*(P - P[i]).T) <= GARAGE_R) & (lab < 0)
            lab[m] = c; c += 1
        # 이름이 같은 묶음이 1.5km 안이면 한 차고지(상암, 대진여객, 영인운수 및 신월동기점 두 줄)
        par = list(range(c))
        def find(i):
            while par[i] != i:
                par[i] = par[par[i]]; i = par[i]
            return i
        cen = {g: P[lab == g].mean(0) for g in range(c)}
        gnm = {g: sorted(set(R.gname[lab == g]))[0] for g in range(c)}
        for g1 in range(c):
            for g2 in range(g1 + 1, c):
                if gnm[g1] == gnm[g2] and np.hypot(*(cen[g1] - cen[g2])) <= 1500.0:
                    r1, r2 = find(g1), find(g2)
                    if r1 != r2:
                        par[max(r1, r2)] = min(r1, r2)
        roots = sorted({find(g) for g in range(c)})
        R['gid'] = [roots.index(find(g)) for g in lab]
        G = R.groupby('gid').agg(x=('x', 'mean'), y=('y', 'mean'), routes=('route', lambda s: ','.join(sorted(set(s)))),
                                 ends=('stop', lambda s: sorted(set(s))), lasts=('last', lambda s: sorted(set(s))),
                                 gname=('gname', lambda s: sorted(set(s))[0]), conf=('conf', lambda s: '공식' if '공식' in set(s) else '종점'),
                                 n_route=('route', 'nunique'), ev=('ev', lambda s: '기점명' if '기점명' in set(s) else '정류소 이름')).reset_index()
        usable = [n for n in self.xy if (n in self.in_e or n in self.out_e) and self.dong.get(n, '').startswith('11')]
        U = np.array([self.xy[n] for n in usable]); tr = cKDTree(U)
        # 나가는 정류소 = 묶음 노선 첫 정류소 100m 안, 들어오는 정류소 = 묶음 노선 끝 정류소 100m 안(기존 노선이 실제로 드나드는 곳)
        G['out_stops'] = [sorted({usable[j] for s in e if s in self.xy for j in tr.query_ball_point(self.xy[s], GARAGE_IO)} & set(self.out_e)) for e in G.ends]
        G['in_stops'] = [sorted({usable[j] for s in l if s in self.xy for j in tr.query_ball_point(self.xy[s], GARAGE_IO)} & set(self.in_e)) for l in G.lasts]
        G['stops'] = [sorted(set(a) | set(b)) for a, b in zip(G.out_stops, G.in_stops)]
        G['n_out'] = [sum(len(self.out_e.get(s, [])) for s in st) for st in G.out_stops]
        G['n_in'] = [sum(len(self.in_e.get(s, [])) for s in st) for st in G.in_stops]
        # '종점' 차고지: 가장 가까운 '공식' 차고지까지 직선 거리(밤샘 주차를 공식 차고지에서 한다면 빈 차로 오는 거리, 참고)
        PO = G[G.conf == '공식'][['x', 'y']].values
        G['deadhead_km'] = [0.0 if cf == '공식' or len(PO) == 0 else round(float(np.hypot(*(PO - np.array([x, y])).T).min()) / 1000, 2)
                            for cf, x, y in zip(G.conf, G.x, G.y)]
        return G[(G.n_out > 0) & (G.n_in > 0)].reset_index(drop=True)

    def pturn_shape(self, e):
        """uedge 모양: 처음 60m 방향 축에서 옆으로 벗어난 최대 거리(lat_max), 처음 60m 방향 대비 끝 60m 방향 각(end_ang)"""
        R, _ = resample(self.geo[e], 5.0)
        if len(R) < 3:
            return 0.0, 0.0
        k = min(len(R) - 1, 12)
        u = R[k] - R[0]; u = u / max(np.hypot(*u), 1e-9)
        rel = R - R[0]
        lat = np.abs(rel[:, 0] * u[1] - rel[:, 1] * u[0])
        ve = R[-1] - R[max(0, len(R) - 13)]; ve = ve / max(np.hypot(*ve), 1e-9)
        return float(lat.max()), float(np.degrees(np.arccos(np.clip(u @ ve, -1, 1))))

    def new_pturns(self, max_len=PT_MAX, near=PT_NEAR):
        """새 P턴(서울은 모두 P턴, 필요하면 회차지를 새로 만듦): 구간 e(a→b)로 온 버스가 일반 회전만(150° 넘는 뒤집기,
        고리 및 유턴 구간 없이) 버스 구간을 따라 블록을 돌아, b 둘레 PT_NEAR(80m) 안을 반대 방향(-0.7)으로 지나는 구간 f로 돌아오는
        가장 짧은 길(e 다음부터 f까지 PT_MAX 1.5km 안). 옆으로 40m 넘게 벗어나야(길 폭 안 유턴이 아님). 결과는 data/pturn_new.pkl에 저장."""
        import hashlib
        key = hashlib.md5(np.r_[self.ea, self.eb, self.arc_f, self.arc_t, np.round(self.ed), [max_len, near]].astype(np.int64).tobytes()).hexdigest()
        cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'pturn_new.pkl')
        try:
            import rrcfg
            cache = os.path.join(rrcfg.RRD, 'pturn_new.pkl')
        except Exception:
            pass
        if os.path.exists(cache):
            c = pickle.load(open(cache, 'rb'))
            if c.get('key') == key:
                return c['rows']
        pts, hd, own = [], [], []
        for k, P in enumerate(self.geo):
            Q, _ = resample(P, STEP)
            if len(Q) < 2:
                continue
            v = np.diff(Q, axis=0); n = np.hypot(*v.T); ok = n > 0
            pts.append(((Q[:-1] + Q[1:]) / 2)[ok]); hd.append(v[ok] / n[ok][:, None]); own.append(np.full(int(ok.sum()), k))
        X = np.vstack(pts); H = np.vstack(hd); O = np.concatenate(own)
        tr = cKDTree(X)
        M = sp.csr_matrix((self.ed[self.arc_t], (self.arc_f, self.arc_t)), shape=(self.ne, self.ne))
        has_out = np.bincount(self.arc_f, minlength=self.ne) > 0
        rows = []
        for e in range(self.ne):
            a, b = int(self.ea[e]), int(self.eb[e])
            if self.uedge[e] or not has_out[e] or not np.isfinite(self.h_in[e]).all():
                continue
            if not (self.dong.get(a, '').startswith('11') and self.dong.get(b, '').startswith('11')):
                continue
            js = tr.query_ball_point(self.pb[e], near)
            cf = {int(O[j]) for j in js if float(H[j] @ self.h_in[e]) <= -0.7 and O[j] != e}
            if not cf:
                continue
            D, Pr = dijkstra(M, directed=True, indices=e, limit=max_len + 1e-6, return_predecessors=True)
            cand = [(float(D[f]), f) for f in cf if np.isfinite(D[f]) and f != e]
            if not cand:
                continue
            L, f = min(cand)
            path = [f]
            while Pr[path[-1]] >= 0 and path[-1] != e:
                path.append(int(Pr[path[-1]]))
            path = path[::-1]
            if path[0] != e or len(path) < 3:
                continue
            nodes = [a] + [int(self.eb[x]) for x in path]
            if len(set(nodes)) < len(nodes) or not all(self.dong.get(x, '').startswith('11') for x in nodes):
                continue
            Lp, _ = self.line(path[1:])
            Qp, _ = resample(Lp, 5.0)
            u = self.h_in[e]
            rel = Qp - self.pb[e]
            lat = float(np.abs(rel[:, 0] * u[1] - rel[:, 1] * u[0]).max())
            if lat <= PTURN_LAT:
                continue
            rows.append({'kind': '새 P턴(블록 돌기)', 'man': tuple(nodes), 'route': '', 'hx': float(u[0]), 'hy': float(u[1]), 'loop_m': L})
        pickle.dump({'key': key, 'rows': rows}, open(cache, 'wb'))
        return rows

    def turns(self, Gar):
        """회차 끝: 실제로 방향이 뒤집히는 곳만.
        ① 공식 회차(경유 정류소 API transYn = Y): 회차 정류소로 들어오는 방향 대비, 그 노선 다음 구간들의 끝 방향이 TURN_ANG(135°) 넘게
           바뀌는 첫 구간까지(그 구간 포함, 6구간 및 2.5km 안). 못 찾으면 쓰지 않음.
        ② 기존 버스 P턴(그 노선 공식 회차 300m 밖 고리 및 유턴 구간): 블록을 도는 P턴만 씀. 처음 60m 방향 대비 끝 방향 ≥ 135°(뒤집힘)이고
           옆으로 40m 넘게 벗어남(길 폭 안 교차로 및 분리대 유턴은 뺌, 서울은 모두 P턴).
        회차 자리(apex) = 회차 도로선에서 회차 정류소로부터 가장 먼 점. apex 200m 안에 차고지(나가는 정류소나 들어오는 정류소)가 있으면 uses_garage."""
        rows = []
        cth = math.cos(math.radians(TURN_ANG))
        for (rid, nm, rt), seq in self.reg.items():
            offs = [i for i, s in enumerate(seq) if s in self.official.get(nm, set())]
            for k in offs:
                if k == 0 or k >= len(seq) - 1:
                    continue
                e0 = self.eid.get((seq[k - 1], seq[k]))
                if e0 is None or not np.isfinite(self.h_in[e0]).all():
                    continue
                hin = self.h_in[e0]
                found, L = None, 0.0
                for j in range(k, min(len(seq) - 1, k + 6)):
                    e = self.eid.get((seq[j], seq[j + 1]))
                    if e is None:
                        break
                    L += self.ed[e]
                    if L > 2500.0:
                        break
                    if np.isfinite(self.h_in[e]).all() and float(hin @ self.h_in[e]) <= cth:
                        found = j
                        break
                if found is None:
                    continue
                man = seq[k:found + 2]
                rows.append({'kind': '공식 회차', 'man': tuple(man), 'route': nm, 'hx': float(hin[0]), 'hy': float(hin[1])})
            for i, (u, v) in enumerate(zip(seq[:-1], seq[1:])):
                e = self.eid.get((u, v))
                if e is None or not self.uedge[e] or i < 1 or i > len(seq) - 3:
                    continue
                p = np.array(self.xy[u])
                if any(np.hypot(*(p - np.array(self.xy[s]))) <= 300.0 for s in self.official.get(nm, set()) if s in self.xy):
                    continue
                lat, ang = self.pturn_shape(e)
                if ang < TURN_ANG or lat <= PTURN_LAT:
                    continue
                rows.append({'kind': 'P턴(기존 버스)', 'man': (u, v), 'route': nm, 'hx': float(self.h_out[e][0]), 'hy': float(self.h_out[e][1])})
        if self.use_new_pturn:
            rows += [dict(r) for r in self.new_pturns()]
        T = pd.DataFrame(rows)
        T = T.groupby(['kind', 'man'], as_index=False).agg(route=('route', lambda s: ','.join(sorted(set(s)))), n_route=('route', 'nunique'),
                                                         hx=('hx', 'first'), hy=('hy', 'first'))     # hx, hy: 회차로 들어오는 방향(단위)
        T['arr'] = [m[0] for m in T.man]; T['dep'] = [m[-1] for m in T.man]
        T['x'] = [self.xy[a][0] for a in T.arr]; T['y'] = [self.xy[a][1] for a in T.arr]
        T['man_m'] = [sum(self.ed[self.eid[(u, v)]] for u, v in zip(m[:-1], m[1:])) for m in T.man]
        T = T[(T.man_m <= 2500.0).values & np.array([self.dong.get(int(a), '').startswith('11') for a in T.arr])].reset_index(drop=True)
        apex = []
        for m in T.man:
            Lm, _ = self.line([self.eid[(u, v)] for u, v in zip(m[:-1], m[1:])])
            d = np.hypot(*(Lm - np.array(self.xy[m[0]])).T)
            apex.append(Lm[int(np.argmax(d))])
        T['apex_x'] = [float(a[0]) for a in apex]; T['apex_y'] = [float(a[1]) for a in apex]
        GS = np.array([self.xy[s] for st in Gar.stops for s in st]); GI = np.array([g for g, st in zip(Gar.gid, Gar.stops) for s in st])
        ug = []
        for ax, ay in zip(T.apex_x, T.apex_y):
            d = np.hypot(*(GS - np.array([ax, ay])).T)
            ug.append(sorted({int(x) for x in GI[d <= 200.0]}))
        T['garage_gids'] = ug
        T['uses_garage'] = [len(x) > 0 for x in ug]
        T['ok'] = [(int(a) in self.in_e) and (int(d) in self.out_e) for a, d in zip(T.arr, T.dep)]
        return T[T.ok].drop(columns='ok').reset_index(drop=True)

    # ---------------- 길찾기 ----------------
    def zone(self, pts_xy, mult=None):
        w = self.ew if mult is None else self.ew * mult
        sel = np.zeros(len(self.rev_f), bool)
        if len(pts_xy) and len(self.rev_f):
            C = np.asarray(pts_xy)
            sel = np.sqrt(((self.rev_piv[:, None, :] - C[None]) ** 2).sum(-1)).min(1) <= ZONE_M
        return {'f': np.r_[self.arc_f, self.rev_f[sel]], 't': np.r_[self.arc_t, self.rev_t[sel]], 'w': w}

    def mat(self, Z, w=None):
        w = Z['w'] if w is None else w
        return sp.csr_matrix((w[Z['f']], (Z['f'], Z['t'])), shape=(self.ne, self.ne))

    def walk(self, M, w, start_states, points, end_targets):
        """경유점(정류소 묶음)을 차례로 지나는 가장 싼 길(층 그래프). 반환 구간 순서 또는 None"""
        nl, ne = len(points) + 1, self.ne
        src, tgt = list(start_states), list(end_targets)
        if not src or not tgt:
            return None
        if nl == 1:
            BIG = M
        else:
            Mc = M.tocoo()
            rows = [Mc.row + k * ne for k in range(nl)]; cols = [Mc.col + k * ne for k in range(nl)]; vals = [Mc.data] * nl
            for k, p in enumerate(points):
                es = np.array(sorted({e for q in p for e in self.in_e.get(int(q), [])}), np.int64)
                if len(es) == 0:
                    return None
                rows.append(es + k * ne); cols.append(es + (k + 1) * ne); vals.append(np.full(len(es), 1e-9))
            BIG = sp.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(nl * ne, nl * ne))
        D, P, _ = dijkstra(BIG, directed=True, indices=src, return_predecessors=True, min_only=True)
        tg = np.array(tgt, np.int64) + (nl - 1) * ne
        tot = D[tg] + w[tg - (nl - 1) * ne]
        k = int(np.argmin(tot))
        if not np.isfinite(tot[k]):
            return None
        path = [int(tg[k])]
        while P[path[-1]] >= 0:
            path.append(int(P[path[-1]]))
        out = []
        for e in (x % ne for x in path[::-1]):
            if not out or e != out[-1]:
                out.append(e)
        return out

    def shortest(self, M, w, src, tgt):
        if not src or not tgt:
            return np.inf
        D = dijkstra(M, directed=True, indices=list(src), min_only=True)
        tg = np.array(list(tgt), np.int64)
        return float(np.min(D[tg] + w[tg]))

    def nodes_of(self, es):
        return [int(self.ea[es[0]])] + [int(self.eb[e]) for e in es]

    def line(self, es):
        """구간 순서의 도로선(이어 붙임)과 구간별 시작 누적 길이"""
        parts, starts, acc = [], [], 0.0
        for e in es:
            P = self.geo[e]
            starts.append(acc)
            parts.append(P if not parts else P[1:])
            acc += float(np.hypot(*np.diff(P, axis=0).T).sum())
        return np.vstack(parts), np.array(starts)


def backtrack(Q, t, skip, seg_id=None):
    """길 따라 BT_GAP 넘게 간 뒤 BT_NEAR 안으로 '반대 방향(120° 넘게)'으로 돌아온 점 쌍 = 왔던 길을 되짚음.
    고리 램프처럼 제 길을 엇갈려 지나는 것(방향 차 ~90°)과 한 구간 안(seg_id 같음)은 뺌"""
    if len(Q) < 2:
        return []
    pr = cKDTree(Q).query_pairs(BT_NEAR, output_type='ndarray')
    if len(pr) == 0:
        return []
    ii, jj = pr[:, 0], pr[:, 1]
    sw = t[ii] > t[jj]; ii, jj = np.where(sw, jj, ii), np.where(sw, ii, jj)
    v = np.diff(Q, axis=0); v = np.vstack([v, v[-1:]])
    v = v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]
    ok = (t[jj] - t[ii] >= BT_GAP) & ((v[ii] * v[jj]).sum(1) < math.cos(math.radians(120.0))) & ~skip[ii] & ~skip[jj]
    if seg_id is not None:
        ok &= seg_id[ii] != seg_id[jj]
    o = np.lexsort((jj[ok], ii[ok]))
    return list(zip(ii[ok][o].tolist(), jj[ok][o].tolist()))


def _heads(Q):
    v = np.diff(Q, axis=0)
    v = np.vstack([v, v[-1:]]) if len(v) else np.zeros((len(Q), 2))
    return v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]


def loops(Q, t, skip, near=40.0, gap=BT_GAP):
    """같은 곳을 같은 방향(방향 차 < 45°)으로 다시 지남 = 고리를 돎. 끝 둘레(skip)는 뺌"""
    if len(Q) < 2:
        return []
    pr = cKDTree(Q).query_pairs(near, output_type='ndarray')
    if len(pr) == 0:
        return []
    ii, jj = pr[:, 0], pr[:, 1]
    sw = t[ii] > t[jj]; ii, jj = np.where(sw, jj, ii), np.where(sw, ii, jj)
    h = _heads(Q)
    ok = (t[jj] - t[ii] >= gap) & ((h[ii] * h[jj]).sum(1) > math.cos(math.radians(45.0))) & ~skip[ii] & ~skip[jj]
    o = np.lexsort((jj[ok], ii[ok]))
    return list(zip(ii[ok][o].tolist(), jj[ok][o].tolist()))


def same_road(Qa, ta, Qb, tb, skip):
    """Qa 점 중 제외(skip) 밖 길이에서 'Qb 중 반대 방향(90° 넘게) 점이 SAME_M 안에 있는' 몫,
    그리고 그렇지 않은 연속 길이의 최댓값. 같은 방향으로 겹치는 것(고리를 한 방향으로 두 번)은 같은 길로 치지 않음."""
    m = ~np.asarray(skip, bool)
    if m.sum() < 2:
        return 1.0, 0.0
    ha, hb = _heads(Qa), _heads(Qb)
    nb = cKDTree(Qb).query_ball_point(Qa, SAME_M)
    okp = np.array([any(float(ha[i] @ hb[j]) < 0.0 for j in js) for i, js in enumerate(nb)], bool)
    d = np.where(okp, 0.0, np.inf)
    seg = np.r_[np.diff(ta), 0.0]
    far = (d > SAME_M) & m
    share = float(seg[m & ~far].sum() / max(seg[m].sum(), 1e-9))
    run, best = 0.0, 0.0
    for f, s in zip(far, seg):
        run = run + s if f else 0.0
        best = max(best, run)
    return share, best


def tour_checks(net, out_es, man_es, back_main, GZ, Qm):
    """완성된 길 검사: build_route가 씀.
    제외 범위: 차고지 드나드는 정류소 GZONE_M(300m) 안 + 회차 도로선 TZONE_M(100m) 안(같은 길 및 되돌아감).
    같은 방향 두 번(300m 넘게 겹침), 같은 정류소 두 번은 제외 없이. 뒤집는 회전 및 고리 구간은 회차 안, 그리고 차고지 300m 안에서 길마다 한 번까지."""
    Lo, so = net.line(out_es); Qo, to_ = resample(Lo)
    Lb, sb = net.line(back_main); Qb, tb_ = resample(Lb)
    def skipmask(Q):
        m = np.zeros(len(Q), bool)
        if len(GZ):
            m |= cKDTree(GZ).query(Q, k=1)[0] <= GZONE_M
        if len(Qm):
            m |= cKDTree(Qm).query(Q, k=1)[0] <= TZONE_M
        return m
    sko, skb = skipmask(Qo), skipmask(Qb)
    bad = []
    for Q, t, es, starts, sk in ((Qo, to_, out_es, so, sko), (Qb, tb_, back_main, sb, skb)):
        sid = np.searchsorted(starts, t, side='right') - 1
        for i, j in backtrack(Q, t, sk, sid)[:30]:
            k1 = int(np.searchsorted(starts, t[i], side='right')) - 1; k2 = int(np.searchsorted(starts, t[j], side='right')) - 1
            bad.append([es[k] for k in range(max(0, k1), min(len(es), k2 + 1))])
    Qt = np.vstack([Qo, Qb]); tt = np.r_[to_, to_[-1] + 1e6 + tb_]
    lp = loops(Qt, tt, np.zeros(len(Qt), bool))
    lp_m = len({i for i, j in lp}) * STEP
    sh1, dv1 = same_road(Qo, to_, Qb, tb_, sko)
    sh2, dv2 = same_road(Qb, tb_, Qo, to_, skb)
    # 뒤집는 회전 및 고리 구간 수(회차 밖)
    rev_set = net.rev_set
    nrev = []
    for es in (out_es, [man_es[-1]] + list(back_main)):
        c = 0
        for e1, e2 in zip(es[:-1], es[1:]):
            if (e1, e2) in rev_set or net.uedge[e2]:
                c += 1
        nrev.append(c)
    # 같은 정류소를 같은 방향(들어오는 방향 차 < 60°)으로 두 번 지나면 고리: 맞은편 방향으로 지나는 것(두 방향이 함께 쓰는 정류소)은 됨
    seq_e = list(out_es) + list(man_es) + list(back_main)
    seen, dup = {}, 0
    for k, e in enumerate(seq_e):
        n_ = int(net.eb[e]); h = net.h_in[e]
        if n_ in seen and k < len(seq_e) - 1:
            if any(np.isfinite(h).all() and np.isfinite(h0).all() and float(h @ h0) > 0.5 for h0 in seen[n_]):
                dup += 1
        seen.setdefault(n_, []).append(h)
    nodes = net.nodes_of(out_es) + [int(net.eb[e]) for e in man_es] + [int(net.eb[e]) for e in back_main]
    return {'Qo': Qo, 'to': to_, 'so': so, 'Qb': Qb, 'tb': tb_, 'sb': sb, 'bad': bad, 'lp': lp, 'lp_m': lp_m,
            'same': (sh1, dv1, sh2, dv2), 'nrev': nrev, 'dup': dup}


def build_route(net, G, T, vias, mult=None, pen=20.0, near_m=120.0, max_repair=3, dbg=None):
    """차고지 G(나가는 정류소 out_stops)에서 나가 vias를 차례로 지나 회차 T(man, 실제로 뒤집히는 곳)에서 돌아
    같은 길로 G(들어오는 정류소 in_stops)로 들어옴. 뒤집는 회전은 회차 안과 차고지 드나드는 정류소 300m 안에서만."""
    out_st = [int(s) for s in G['out_stops']]; in_st = [int(s) for s in G['in_stops']]
    man = [int(x) for x in T['man']]
    b_arr, b_dep = man[0], man[-1]
    man_es = [net.eid[(u, v)] for u, v in zip(man[:-1], man[1:])]
    gxy = np.array([G['x'], G['y']])
    GZ = np.array([net.xy[s] for s in sorted(set(out_st) | set(in_st))])
    Lm, _ = net.line(man_es); Qm, _ = resample(Lm)
    rep = np.ones(net.ne) if mult is None else np.asarray(mult, float).copy()
    start = sorted({e for s in out_st for e in net.out_e.get(s, [])})
    tA = sorted({e for s in in_st for e in net.in_e.get(s, [])})
    selg = np.zeros(len(net.rev_f), bool)
    if len(net.rev_f) and len(GZ):
        selg = cKDTree(GZ).query(net.rev_piv, k=1)[0] <= GZONE_M
    man_arcs = set(zip(man_es[:-1], man_es[1:]))
    # 회차 들어가기: man 첫 구간이 고리 및 유턴 구간(P턴)이면 그리로 들어가는 회전은 '뒤집는 회전'으로 분류되지만 실제 뒤집기는 그 구간 안:
    # 정류소에서 꺾는 각이 150° 안이면 회차 안 회전으로 봄(이것이 없으면 P턴 회차 후보가 0이 됨)
    entry = set()
    cang = math.cos(math.radians(ANG_REV))
    for e_in in net.in_e.get(b_arr, []):
        if (e_in, man_es[0]) in net.rev_set:
            hi, ho = net.h_in[e_in], net.h_out[man_es[0]]
            if np.isfinite(hi).all() and np.isfinite(ho).all() and float(hi @ ho) >= cang:
                entry.add((e_in, man_es[0]))
    selm = np.array([(int(f), int(t)) in (man_arcs | entry) for f, t in zip(net.rev_f, net.rev_t)], bool) if len(net.rev_f) else selg
    sel = selg | selm
    Zf, Zt = np.r_[net.arc_f, net.rev_f[sel]], np.r_[net.arc_t, net.rev_t[sel]]
    arcs = set(zip(Zf.tolist(), Zt.tolist()))
    if any((x, y) not in arcs for x, y in man_arcs):
        return None, '회차 회전 없음'
    tB = [e for e in net.in_e.get(b_arr, []) if (e, man_es[0]) in arcs]
    why_last = ''
    for attempt in range(max_repair + 1):
        w = net.ew * rep
        Z = {'f': Zf, 't': Zt, 'w': w}
        wt = w * np.where(net.rev_ok, 1.0, REV_PEN)
        out_es = net.walk(net.mat(Z, wt), wt, start, vias, tB)
        if out_es is None:
            return None, '길 없음'
        Lo, so = net.line(out_es)
        Qo, to_ = resample(Lo)
        tro = cKDTree(Qo)
        near = (tro.query(net.pa, k=1, distance_upper_bound=near_m + STEP / 2)[0] <= near_m + STEP / 2) & \
               (tro.query(net.pb, k=1, distance_upper_bound=near_m + STEP / 2)[0] <= near_m + STEP / 2)
        wb = w * np.where(near, 1.0, pen)
        back_es = net.walk(net.mat(Z, wb), wb, [man_es[-1]], [], tA)      # 경유점 없이: 가는 길 120m 밖 구간 × pen 으로 같은 길을 따라 옴
        if back_es is None:
            return None, '돌아올 길 없음'
        back_main = back_es[1:]
        if not back_main:
            return None, '돌아올 길 없음'
        C = tour_checks(net, out_es, man_es, back_main, GZ, Qm)
        Qb, tb_ = C['Qb'], C['tb']
        bad, lp_m = C['bad'], C['lp_m']
        sh1, dv1, sh2, dv2 = C['same']
        loop_bad = []
        if lp_m >= LOOP_M:
            Qt = np.vstack([Qo, Qb])
            for q in sorted({q for pr in C['lp'] for q in pr})[::4]:
                near_o = np.nonzero(np.hypot(*(Qo - Qt[q]).T) <= 150.0)[0]
                ks = {int(np.searchsorted(so, to_[x], side='right')) - 1 for x in near_o}
                loop_bad.append([out_es[max(0, k)] for k in ks])
        dgo = np.hypot(*(Qo - gxy).T); dgb = np.hypot(*(Qb - gxy).T)
        circ_o = float(to_[np.nonzero(dgo <= 500.0)[0].max()]) if (dgo <= 500.0).any() else 0.0
        circ_b = float(tb_[-1] - tb_[np.nonzero(dgb <= 500.0)[0].min()]) if (dgb <= 500.0).any() else 0.0
        if dbg is not None:
            dbg.append({'attempt': attempt, 'bad': [(net.name.get(int(net.ea[sg[0]])), net.name.get(int(net.eb[sg[-1]])), len(sg)) for sg in bad[:5]],
                        'circ': (round(circ_o), round(circ_b)), 'loop_m': lp_m, 'same': (round(sh1, 3), round(dv1), round(sh2, 3), round(dv2)),
                        'nrev': C['nrev'], 'dup': C['dup'],
                        'out': [net.name.get(n) for n in net.nodes_of(out_es)], 'back': [net.name.get(int(net.eb[e])) for e in back_main]})
        if bad:
            why_last = '되돌아감(유턴, 고리)'
        elif loop_bad:
            why_last = '같은 방향 두 번(고리)'
        elif C['dup'] > 0:
            why_last = '같은 정류소 두 번'
        elif max(C['nrev']) > 1:
            why_last = '차고지 둘레 뒤집기 여러 번'
        elif max(circ_o, circ_b) > CIRCLE_MAX:
            why_last = '차고지 둘레 맴돎'
        elif min(sh1, sh2) < SAME_SHARE or max(dv1, dv2) > DIV_MAX:
            why_last = '같은 길 아님'
        else:
            why_last = ''
            break
        if attempt == max_repair:
            return None, why_last
        if bad or loop_bad:
            for e in sorted({e for seg in bad + loop_bad for e in seg}):
                rep[e] = min(rep[e] * 10.0, 1e6)          # 한 번 시도에 구간마다 한 번만, 상한 100만 배(넘침 막기)
        elif why_last == '같은 길 아님':
            hitk = set()
            dfar = (_pt_dist(Qo, Qb) > SAME_M) & ~(cKDTree(GZ).query(Qo, k=1)[0] <= GZONE_M) & ~(cKDTree(Qm).query(Qo, k=1)[0] <= TZONE_M)
            hitk |= set(int(np.searchsorted(so, to_[i], side='right')) - 1 for i in np.nonzero(dfar)[0])
            bfar = (_pt_dist(Qb, Qo) > SAME_M) & ~(cKDTree(GZ).query(Qb, k=1)[0] <= GZONE_M) & ~(cKDTree(Qm).query(Qb, k=1)[0] <= TZONE_M)
            idx = np.nonzero(bfar)[0]
            if len(idx):
                runs = np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)
                for r in runs:
                    for q in (Qb[max(r[0] - 1, 0)], Qb[min(r[-1] + 1, len(Qb) - 1)]):
                        near_o = np.nonzero(np.hypot(*(Qo - q).T) <= 300.0)[0]
                        hitk |= set(int(np.searchsorted(so, to_[i], side='right')) - 1 for i in near_o)
            for e in sorted({out_es[max(0, k)] for k in hitk}):
                rep[e] = min(rep[e] * 5.0, 1e6)
        elif why_last == '같은 정류소 두 번':
            nodes = net.nodes_of(out_es)
            back_nodes = [int(net.eb[e]) for e in back_main]
            dupset = {x for x in nodes if nodes.count(x) > 1} | (set(nodes) & set(back_nodes)) | {x for x in back_nodes if back_nodes.count(x) > 1}
            for e in out_es:
                if int(net.eb[e]) in dupset:
                    rep[e] = min(rep[e] * 10.0, 1e6)
        else:
            return None, why_last                     # 차고지 둘레 뒤집기 여러 번 및 맴돎: 고칠 방법 없음 → 버림
    Md = net.mat({'f': Zf, 't': Zt, 'w': net.ed}, net.ed)
    sp1 = net.shortest(Md, net.ed, start, tB)
    sp2 = net.shortest(Md, net.ed, [man_es[-1]], tA) - net.ed[man_es[-1]]
    L1, L2 = float(net.ed[out_es].sum()), float(net.ed[back_main].sum())
    c1, c2 = L1 / sp1 if sp1 > 0 else np.nan, L2 / sp2 if sp2 > 0 else np.nan
    if not (c1 <= CIRC_MAX and c2 <= CIRC_MAX):
        return None, '굴곡도'
    out_nodes = net.nodes_of(out_es)
    back_nodes = [b_dep] + [int(net.eb[e]) for e in back_main]
    tour = out_nodes + man[1:] + back_nodes[1:]
    if tour[-1] != out_nodes[0]:
        tour = tour + [out_nodes[0]]                 # 차고지 안에서 쉬고 다시 나감(들어온 정류소 → 나가는 정류소, 둘 다 차고지 노선 첫 정류소나 끝 정류소 100m 안)
    st = float(np.hypot(*(np.array(net.xy[out_nodes[0]]) - np.array(net.xy[b_arr]))))
    return {'stops': tour, 'kb': len(out_nodes) - 1, 'n_man': len(man), 'same150': min(sh1, sh2), 'max_div_m': max(dv1, dv2),
            'len_out_km': L1 / 1000, 'len_back_km': L2 / 1000, 'circ_out': c1, 'circ_back': c2, 'circ_straight': (L1 / st if st > 0 else np.nan),
            'garage_circ_m': max(circ_o, circ_b), 'repairs': attempt, 'g_out': out_nodes[0], 'g_in': tour[-1] if tour[-1] != out_nodes[0] else back_nodes[-1],
            'n_rev_garage': int(sum(C['nrev'])), 'loop_m': lp_m}, ''
