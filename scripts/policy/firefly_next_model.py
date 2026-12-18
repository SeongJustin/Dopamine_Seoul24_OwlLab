# -*- coding: utf-8 -*-
"""firefly_next.py 계산: 공백 순위, 후보 회랑 및 전체 결과 표(build)"""
import math
import os

import numpy as np
import pandas as pd

from firefly_next_data import (ANCHOR, CROWD_HOURS, PRO, R_MAIN, R_SENS, RAW, access, anchor_points, load_a21,
                               load_city, load_firefly, load_nstops, load_od, od_night_check, place_crowd, xy)

# 공백 순위
HOT_MIN = 2000      # 심야 비상주 인구가 이 값 이상인 곳 = 심야 핫스폿(공백 순위를 매기는 대상)
TOPN = 15


def gap_rank(tab, demand='심야비상주', supply='운행합_0103', hot_min=HOT_MIN, hot_k=None):
    """핫스폿만 공백 지수 = 수요 ÷ (500 m 안 01~03시 운행 + 1) 큰 순서로 순위. hot_k를 주면 수요 상위 k곳을 핫스폿으로"""
    t = tab.copy()
    if hot_k:
        hot = t[demand].rank(ascending=False, method='first') <= hot_k
    else:
        hot = t[demand] >= hot_min
    t['핫스폿'] = hot
    t['공백지수'] = t[demand] / (t[supply] + 1)
    t = t.sort_values(['핫스폿', '공백지수'], ascending=[False, False]).reset_index(drop=True)
    t['순위'] = np.where(t.핫스폿, np.arange(1, len(t) + 1), np.nan)
    return t


def overlap_flag(t, R=300):
    """대표점 R m 안에 심야 비상주 인구가 더 큰 장소가 있으면 '겹침: 그 장소'(영역이 겹칠 가능성)"""
    out = []
    for r in t.itertuples(index=False):
        dd = np.hypot(t.x - r.x, t.y - r.y)
        m = t[(dd <= R) & (t.심야비상주 > r.심야비상주)]
        out.append('겹침: ' + m.sort_values('심야비상주', ascending=False).AREA_NM.iloc[0] if len(m) else '')
    return out


# 후보 회랑(마디 = 장소 코드 또는 '역:', '정:' 대표점). 결과 표의 공백 상위 장소 위치, 반딧불이01 끝(강남역, 홍대입구역)과
# 지나는 곳(삼각지)을 보고 수작업으로 정함(묶는 판단은 결과 문서 반딧불이_다음노선_후보.md 4-4절).
CORRIDORS = [
    {'id': '1', 'name': '강남역-신사-압구정로데오-청담', 'kind': '반딧불이01 강남 끝 연장',
     'nodes': [('강남역(반딧불이01 끝)', '역:강남'), ('신논현, 논현', 'POI037'), ('신사, 가로수길', 'POI059'),
               ('압구정로데오', 'POI071'), ('청담 명품거리', 'POI080')]},
    {'id': '1+', 'name': '회랑 1 + 성수, 건대(영동대교 건너)', 'kind': '회랑 1을 더 늘릴 때 확인용',
     'nodes': [('강남역(반딧불이01 끝)', '역:강남'), ('신논현, 논현', 'POI037'), ('신사, 가로수길', 'POI059'),
               ('압구정로데오', 'POI071'), ('청담 명품거리', 'POI080'), ('성수카페거리', 'POI068'), ('건대입구', 'POI015')]},
    {'id': '2', 'name': '삼각지-이태원-한남-신사', 'kind': '반딧불이01 삼각지에서 갈라져 회랑 1과 신사에서 만남',
     'nodes': [('삼각지(반딧불이01)', '역:삼각지'), ('해방촌, 경리단길', 'POI082'), ('이태원', 'POI004'),
               ('한강진, 한남', '역:한강진'), ('신사, 가로수길', 'POI059')]},
    {'id': '3', 'name': '가산-구로디지털-대림-신도림-영등포-여의도', 'kind': '새 노선(서남 업무지구)',
     'nodes': [('가산디지털단지', 'POI013'), ('구로디지털단지', 'POI019'), ('대림', 'POI023'), ('신도림', 'POI038'),
               ('영등포', 'POI074'), ('여의도', 'POI072')]},
    {'id': '보류', 'name': '강남역-역삼-선릉-삼성-잠실새내-잠실', 'kind': '고르지 않음(비교용): 잠실 공백(7, 10위)을 강남과 이을 때',
     'nodes': [('강남역', '역:강남'), ('역삼', 'POI042'), ('선릉', 'POI034'), ('삼성(코엑스)', 'POI001'), ('잠실새내', 'POI118'),
               ('잠실', 'POI005')]},
    {'id': '참고', 'name': '반딧불이01 축(지금 노선)', 'kind': '비교용: 지금 반딧불이01이 잇는 곳',
     'nodes': [('강남역', '역:강남'), ('고속터미널', 'POI017'), ('서울역', 'POI033'), ('명동', 'POI003'), ('동대문(DDP)', 'POI083'),
               ('광화문', 'POI088'), ('신촌, 이대', 'POI040'), ('홍대입구', 'POI055')]},
]
LINK = ('1', '2')            # 회랑 1, 2 마디 사이(같은 마디 신사 빼고) 이동도 따로 셈
NODE_R = 300                 # 마디 대표점 300 m 안 정류소가 속한 행정동 = 마디 행정동
FF_ON = 400                  # 마디 대표점 400 m 안에 반딧불이01 정류소가 있으면 '지금 반딧불이01이 닿는 마디'


class Geo:
    def __init__(self):
        st = pd.read_csv(os.path.join(PRO, '막차계산기', '지하철역_N버스_연계.csv'), encoding='utf-8-sig')
        self.st = st[st.좌표근거 != '못찾음'].drop_duplicates('역사명').set_index('역사명')
        bs = pd.read_parquet(os.path.join(PRO, '2단계_노선재설계', 'data', 'stops.parquet'))
        self.bs = bs[bs.seoul].reset_index(drop=True)
        self.bx, self.by = xy(self.bs.lon, self.bs.lat)
        nm = pd.read_csv(os.path.join(PRO, '심야수요_공백', '동별_N노선.csv'), encoding='utf-8-sig', dtype=str)
        self.dname = nm.set_index('행정동코드').행정동.to_dict()

    def point(self, spec):
        if spec.startswith('POI'):
            spec = ANCHOR[spec][0]
        ps = []
        for tok in spec.split('|'):
            k, n = tok.split(':', 1)
            if k == '역':
                ps.append((float(self.st.loc[n].경도), float(self.st.loc[n].위도)))
            else:
                m = self.bs[self.bs.name == n]
                ps.append((m.lon.mean(), m.lat.mean()))
        lon, lat = np.mean([p[0] for p in ps]), np.mean([p[1] for p in ps])
        x, y = xy([lon], [lat])
        return lon, lat, float(x[0]), float(y[0])

    def node_dongs(self, P):
        """마디마다 대표점 300 m 안 정류소의 행정동. 가장 가까운 정류소의 동(핵심 동)은 그 마디에 고정,
        나머지 겹치는 동은 그 동 정류소 중심에 더 가까운 마디로(한 회랑 안에서 동이 두 마디에 들지 않게)"""
        core, near = [], []
        for _, _, x, y in P:
            dd = np.hypot(self.bx - x, self.by - y)
            core.append(self.bs.dong.values[dd.argmin()])
            near.append(set(self.bs.dong.values[dd <= NODE_R]))
        assign = {}
        for i, c in enumerate(core):
            assign.setdefault(c, i)
        for dg in set().union(*near):
            if dg in assign:
                continue
            cand = [i for i, s in enumerate(near) if dg in s]
            m = (self.bs.dong == dg).values
            cx, cy = self.bx[m].mean(), self.by[m].mean()
            assign[dg] = min(cand, key=lambda i: math.hypot(P[i][2] - cx, P[i][3] - cy))
        return [sorted(dg for dg, i in assign.items() if i == j) for j in range(len(P))]


def line_cover(P, ns, ff, step=100):
    """마디를 잇는 직선(도로 아님)을 100 m마다 나눈 점에서 N버스 및 반딧불이 정류소 500 m 안 비율"""
    pts = []
    for (_, _, x0, y0), (_, _, x1, y1) in zip(P[:-1], P[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        n = max(1, int(L // step))
        for k in range(n):
            pts.append((x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n))
    pts.append(P[-1][2:])
    pts = np.array(pts)
    dn = np.hypot(pts[:, None, 0] - ns.x.values[None, :], pts[:, None, 1] - ns.y.values[None, :])
    df = np.hypot(pts[:, None, 0] - ff.x.values[None, :], pts[:, None, 1] - ff.y.values[None, :])
    no_n = float((dn.min(1) > R_MAIN).mean())
    ff_in = float((df.min(1) <= R_MAIN).mean())
    par = {}
    for rt in sorted(ns.노선.unique()):
        m = (ns.노선 == rt).values
        share = float((dn[:, m].min(1) <= R_MAIN).mean())
        if share >= 0.3:
            par[rt] = share
    return {'점수': len(pts), 'N_500m밖_몫': no_n, '반딧_500m안_몫': ff_in, '나란한_N': par}


def corridor_od(od, S, on):
    """마디 행정동 사이 01~03시 이동(하룻밤 평균, 출발 ≠ 도착 마디). 두 방향 합.
    on[i] = 마디 i가 지금 반딧불이01 정류소 근처(400 m 안)인가 → '반딧불이01이 잇지 않는 마디가 낀 이동'을 따로 셈"""
    node_of = {dg: i for i, s in enumerate(S) for dg in s}
    on = np.asarray(on, bool)
    res, pairs = {}, []
    for nt in ('평일', '휴일전날'):
        o = od[od.night_type == nt]
        x = o[o.o.isin(node_of) & o.d.isin(node_of)].copy()
        x['i'] = x.o.map(node_of)
        x['j'] = x.d.map(node_of)
        x = x[x.i != x.j]
        out_all = o[o.o.isin(node_of)].per_night.sum()
        bym = x.groupby('grp', observed=True).per_night.sum()
        newx = x[~(on[x.i.values] & on[x.j.values])]
        res[nt] = {'안쪽': x.per_night.sum(), 'T': bym.get('T', 0.0), 'C': bym.get('C', 0.0), 'W': bym.get('W', 0.0),
                   'O': bym.get('O', 0.0), '2km이상': x[x.dist_m >= 2000].per_night.sum(), '새마디낀': newx.per_night.sum(),
                   '마디출발': out_all}
        x['a'] = x[['i', 'j']].min(axis=1)
        x['b'] = x[['i', 'j']].max(axis=1)
        g = x.groupby(['a', 'b', 'grp'], observed=True).per_night.sum().unstack(fill_value=0.0)
        for (a, b), r in g.iterrows():
            pairs.append({'밤': nt, 'i': a, 'j': b, '합': float(r.sum()), 'T': float(r.get('T', 0)), 'C': float(r.get('C', 0)),
                          'W': float(r.get('W', 0)), 'O': float(r.get('O', 0))})
    return res, pd.DataFrame(pairs)


def link_od(od, S1, S2):
    """두 회랑 마디 사이(겹치는 동 빼고) 01~03시 이동, 두 방향 합"""
    a, b = set().union(*S1), set().union(*S2)
    both = a & b
    a, b = a - both, b - both
    res = {}
    for nt in ('평일', '휴일전날'):
        o = od[od.night_type == nt]
        x = o[(o.o.isin(a) & o.d.isin(b)) | (o.o.isin(b) & o.d.isin(a))]
        bym = x.groupby('grp', observed=True).per_night.sum()
        res[nt] = {'합': x.per_night.sum(), 'T': bym.get('T', 0.0), 'C': bym.get('C', 0.0), 'W': bym.get('W', 0.0), 'O': bym.get('O', 0.0)}
    return res


def build():
    d, cmeta = load_city()
    places = pd.read_csv(os.path.join(RAW, '실시간_도시데이터', '_장소목록.csv'), encoding='utf-8-sig')
    crowd = place_crowd(d)
    a = anchor_points(places)
    ns = load_nstops()
    ff, finfo, ffacts = load_firefly()
    a21 = load_a21()
    geo = Geo()
    base = places[['AREA_CD', 'AREA_NM']].merge(crowd.reset_index(), on='AREA_CD').merge(a, on='AREA_CD')
    base['행정동'] = base.adm_cd.map(geo.dname)
    base['금_평일_배수'] = base.심야인구_금 / base.심야인구_평일
    accs = {R: access(a, ns, ff, a21, R) for R in (R_MAIN,) + R_SENS}
    tab = base.merge(accs[R_MAIN], on='AREA_CD')
    main_t = gap_rank(tab)
    main_t['겹침'] = overlap_flag(main_t)
    top = main_t[main_t.순위 <= TOPN]
    nhot = int(main_t.핫스폿.sum())

    # 민감도: 같은 규칙에서 한 가지만 바꿈
    var = []
    for R in R_SENS:
        t2 = base.merge(accs[R], on='AREA_CD')
        var.append((f'반경 {R} m', gap_rank(t2)))
    t2 = tab.copy()
    t2['운행합_계획'] = t2.N_운행_0103_계획배차 + t2.반딧_운행_0103
    var.append(('계획 배차로 운행 수', gap_rank(t2, supply='운행합_계획')))
    var.append(('수요 = 전체 심야 인구(상위 같은 수)', gap_rank(tab, demand='심야인구', hot_k=nhot)))
    var.append(('수요 = 금요일 밤 비상주(1밤, 상위 같은 수)', gap_rank(tab, demand='심야비상주_금', hot_k=nhot)))
    var.append(('수요 = 밤사이 감소 00→03시(상위 같은 수)', gap_rank(tab, demand='감소_00to03', hot_k=nhot)))
    var.append(('핫스폿 기준 1,000명', gap_rank(tab, hot_min=1000)))
    var.append(('핫스폿 기준 3,000명', gap_rank(tab, hot_min=3000)))
    main_set = set(top.AREA_NM)
    sens, keep = [], {n: 0 for n in main_set}
    for nm, t2 in var:
        s2 = set(t2[t2.순위 <= TOPN].AREA_NM)
        for n in main_set & s2:
            keep[n] += 1
        sens.append({'바꾼 것': nm, '상위15 겹침': len(main_set & s2), '새로 든 곳': ' · '.join(t2[(t2.순위 <= TOPN) & ~t2.AREA_NM.isin(main_set)].AREA_NM),
                     '빠진 곳': ' · '.join(sorted(main_set - s2, key=lambda n: float(top.set_index('AREA_NM').순위[n])))})
    sens = pd.DataFrame(sens)
    main_t['상위15_유지'] = main_t.AREA_NM.map(lambda n: f'{keep[n]}/{len(var)}' if n in keep else '')
    top = main_t[main_t.순위 <= TOPN].copy()
    vrank = {nm: t2.set_index('AREA_NM').순위.to_dict() for nm, t2 in var}
    vruns = {rr: accs[rr].set_index('AREA_CD').운행합_0103.to_dict() for rr in (R_MAIN,) + R_SENS}

    # 회랑
    od, nights = load_od()
    odchk = od_night_check()
    crows, prow, cinfo = [], [], {}
    for c in CORRIDORS:
        P = [geo.point(spec) for _, spec in c['nodes']]
        S = geo.node_dongs(P)
        L = sum(math.hypot(P[i + 1][2] - P[i][2], P[i + 1][3] - P[i][3]) for i in range(len(P) - 1))
        cov = line_cover(P, ns, ff)
        fd = [float(np.hypot(ff.x.values - p[2], ff.y.values - p[3]).min()) for p in P]
        nd = [float(np.hypot(ns.x.values - p[2], ns.y.values - p[3]).min()) for p in P]
        on = [v <= FF_ON for v in fd]
        res, pairs = corridor_od(od, S, on)
        nodes = []
        for (lab, spec), p, s in zip(c['nodes'], P, S):
            r = main_t[main_t.AREA_CD == spec].iloc[0] if spec.startswith('POI') else None
            nodes.append({'마디': lab, '대표점': spec if not spec.startswith('POI') else r.AREA_NM, 'lon': p[0], 'lat': p[1],
                          '행정동': ', '.join(geo.dname.get(x, x) for x in s),
                          '심야비상주': None if r is None else r.심야비상주, '공백순위': None if r is None else r.순위,
                          'N_운행_0103': None if r is None else r.N_운행_0103})
        nodes = pd.DataFrame(nodes)
        nodes['N_최근접_m'] = nd
        nodes['반딧_최근접_m'] = fd
        nodes['반딧불이01위'] = on
        cinfo[c['id']] = {'c': c, 'P': P, 'S': S, 'L': L, 'cov': cov, 'res': res, 'nodes': nodes}
        row = {'회랑': c['id'], '이름': c['name'], '성격': c['kind'], '마디수': len(P), '직선길이_km': L / 1000,
               'N버스_500m밖_몫': cov['N_500m밖_몫'], '반딧불이_500m안_몫': cov['반딧_500m안_몫'],
               '나란한_N노선(30%이상)': ' '.join(f'{k}({v:.0%})' for k, v in cov['나란한_N'].items())}
        for nt in ('평일', '휴일전날'):
            for k, v in res[nt].items():
                row[f'{nt}_{k}'] = v
        crows.append(row)
        if not pairs.empty:
            pairs['회랑'] = c['id']
            pairs['마디_i'] = pairs.i.map(lambda i: c['nodes'][int(i)][0])
            pairs['마디_j'] = pairs.j.map(lambda j: c['nodes'][int(j)][0])
            pairs['이웃'] = (pairs.j - pairs.i) == 1
            prow.append(pairs)
    lk = link_od(od, cinfo[LINK[0]]['S'], cinfo[LINK[1]]['S'])
    csum = pd.DataFrame(crows)
    cpairs = pd.concat(prow, ignore_index=True)
    return dict(d=d, cmeta=cmeta, tab=main_t, top=top, nhot=nhot, sens=sens, nvar=len(var), ns=ns, ff=ff, finfo=finfo,
                ffacts=ffacts, a21=a21, od_nights=nights, odchk=odchk, csum=csum, cpairs=cpairs, cinfo=cinfo, link=lk,
                vrank=vrank, vruns=vruns)


def congest_up(d):
    w = d[d.pt.dt.hour.isin(CROWD_HOURS)]
    u = w[w.up]
    by = u.groupby('AREA_NM').size().sort_values(ascending=False)
    where = ', '.join(f'{k} {v}개' for k, v in by.items()) if len(by) else '없음'
    return {'n': len(w), 'k': len(u), 'where': where}
