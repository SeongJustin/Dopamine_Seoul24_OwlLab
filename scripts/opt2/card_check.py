# -*- coding: utf-8 -*-
"""국토부 교통카드(경유 정류장 이용량 및 재차인원)를 평가기 수요와 견줌: 2026년 8~10월 밤(운행일 규칙)

왜: 시간표, 거점 기다리기는 TOPIS 승차 및 재차에 IPF로 맞춘 수요(운행일 폴더 od_<밤 유형>.npz)로 골랐다.
    내리는 곳(하차)은 재차 차이로만 정해지므로, 국토부 자료의 실측 하차(goff_nope)와 승차 및 재차로 수요를 따로 확인한다.
밤 규칙: 밤 d = 파일 d의 23시, 00~03시(재차는 23, 24~27) + 파일 d+1의 04~06시. prep_opday의 op 규칙(04시에 운행일이 바뀜)과 같다.
    재차 파일이 자정 뒤를 24~27로, 04~06시는 그대로 적는 것이 그 근거다.
밤 목록: 운행일 폴더 stop_hour_meta.json의 nights_list(수요를 만든 밤과 같음).
노선 맞추기: 국토부는 같은 N노선을 기점(차고지)마다 다른 노선 ID로 주고 정류소 순번도 그 기점부터 센다.
    그래서 노선 ID마다 정류소 이름 차례를 routes.json 차례와 돌려 맞춰(맞는 정류소가 가장 많은 회전) 우리 순번으로 바꾼다.
단계: agg    원자료 → 02_가공데이터/카드검증/card_stop_hour.parquet(노선 ID, 순번, 밤 유형, 시, 밤 평균 승차, 하차 및 재차)
      match  순번 맞춤표 → 02_가공데이터/카드검증/card_seq_map.csv
      cmp    평가기 수요(od_*.npz의 B, A)와 TOPIS(stop_hour.parquet)를 견줌 → <OPT2_LOGS>/card_check.md 및 card_check_stops.csv
      build  카드 실측 하차로 내릴 곳을 다시 맞춘 수요 → <OPT2_DATA>/od_molit_<밤 유형>.npz(평가는 OPT2_ODSFX=_molit)
      load   카드 재차인원과 TOPIS 재차를 정류소 및 시마다 비교 → <OPT2_LOGS>/card_load.md
      agg2   재차인원 및 혼잡도 2년(2024-11 ~ 2026-10, 730일)을 달, 노선, 우리 순번, 밤 유형 및 시(23~05)로 묶음 → 02_가공데이터/카드검증/card_load_v2_*
             (둘째 인자 = 프로세스 수, 기본 6. 아래 agg2 머리 주석. 평가기 재차와의 비교는 scripts/opt2/card_load_v2.py)
사용: python scripts/opt2/card_check.py agg|match|cmp|all|build|load|agg2 [프로세스 수, 기본 6]
"""
import ast, datetime as dt, difflib, json, os, re, sys, time
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D_CARD = os.path.join(ROOT, '01_원천데이터', '국토부_교통카드')
OUT = os.path.join(ROOT, '02_가공데이터', '카드검증')
D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = ('평일', '휴일전날')
NIGHT_A = {'23': 23, '00': 0, '01': 1, '02': 2, '03': 3, '24': 0, '25': 1, '26': 2, '27': 3}   # 파일 d → 밤 d
NIGHT_B = {'04': 4, '05': 5, '06': 6}                                                         # 파일 d+1 → 밤 d
KEY = ['rte_id', 'rte_nm', 'route', 'sttn_seq', 'sttn_nm', 'ntype', 'hour']


def nights():
    m = json.load(open(os.path.join(D, 'stop_hour_meta.json'), encoding='utf-8'))
    nl = m['nights_list']
    nl = ast.literal_eval(nl) if isinstance(nl, str) else nl
    return {str(n): t for t in NT for n in nl[t]}


def read(kind, d8, cols):
    f = os.path.join(D_CARD, f'국토부_{kind}_N노선_{d8}.csv')
    if not os.path.exists(f):
        return None
    x = pd.read_csv(f, dtype={'tzon': str, 'sttn_id': str, 'rte_id': str}, usecols=['rte_id', 'rte_nm', 'sttn_seq', 'sttn_nm', 'tzon'] + cols)
    x['route'] = x['rte_nm'].str.extract(r'^(N\d+)')[0]
    return x


def agg():
    nt = nights()
    routes = set(json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8')))
    first = dt.datetime.strptime(min(nt), '%Y%m%d')
    last = dt.datetime.strptime(max(nt), '%Y%m%d') + dt.timedelta(days=1)
    parts, missing = [], []
    for kind, cols in (('경유정류장이용량', ['ride_nope', 'goff_nope']), ('재차인원', ['avg_scdtm_nope'])):
        day = first
        while day <= last:
            d8, prev = day.strftime('%Y%m%d'), (day - dt.timedelta(days=1)).strftime('%Y%m%d')
            if d8 in nt or prev in nt:
                x = read(kind, d8, cols)
                if x is None:
                    missing.append(f'{kind} {d8}')
                else:
                    x = x[x['route'].isin(routes)]
                    for night, hmap in ((d8, NIGHT_A), (prev, NIGHT_B)):
                        if night in nt:
                            y = x[x['tzon'].isin(hmap)].copy()
                            y['hour'] = y['tzon'].map(hmap)
                            y['ntype'] = nt[night]
                            parts.append(y.groupby(KEY, as_index=False)[cols].sum())
            day += dt.timedelta(days=1)
    g = pd.concat(parts).groupby(KEY, as_index=False).sum(min_count=1)
    n = pd.Series(nt).value_counts()
    for c in ('ride_nope', 'goff_nope', 'avg_scdtm_nope'):
        g[c] = g[c] / g['ntype'].map(n)                     # 밤 평균(없는 밤은 0으로 셈)
    os.makedirs(OUT, exist_ok=True)
    g.to_parquet(os.path.join(OUT, 'card_stop_hour.parquet'), index=False)
    print(f'agg: 밤 평일 {n.get("평일", 0)}, 휴일전날 {n.get("휴일전날", 0)}, 줄 {len(g):,}, 없는 파일 {len(missing)} {missing[:6]}')
    return missing


def norm(s):
    s = re.sub(r'\((중|가상)\)', '', str(s))
    return re.sub(r'[\s\.\(\)·,\-]', '', s)


def align(cn, rot, thr=0.7):
    """두 정류소 이름 차례를 순서를 지키며 맞춤(이름이 조금 달라도: 닮음 thr 이상). 돌려줌: [(카드 i, 우리 j)]"""
    n, m = len(cn), len(rot)
    S = [[0.0] * m for _ in range(n)]
    for i in range(n):
        for j in range(m):
            a, b = cn[i], rot[j]
            r = 1.0 if a == b else difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
            S[i][j] = r if r >= thr else 0.0
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        Si, di, dp_ = S[i - 1], dp[i], dp[i - 1]
        for j in range(1, m + 1):
            best = dp_[j] if dp_[j] >= di[j - 1] else di[j - 1]
            if Si[j - 1] > 0 and dp_[j - 1] + Si[j - 1] > best:
                best = dp_[j - 1] + Si[j - 1]
            di[j] = best
    out, i, j = [], n, m
    while i > 0 and j > 0:
        if S[i - 1][j - 1] > 0 and dp[i][j] == dp[i - 1][j - 1] + S[i - 1][j - 1]:
            out.append((i - 1, j - 1)); i -= 1; j -= 1
        elif dp[i][j] == dp[i - 1][j]:
            i -= 1
        else:
            j -= 1
    return out[::-1]


def match():
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    g = pd.read_parquet(os.path.join(OUT, 'card_stop_hour.parquet'))
    st = g[['route', 'rte_id', 'rte_nm', 'sttn_seq', 'sttn_nm']].drop_duplicates().sort_values(['rte_id', 'sttn_seq'])
    rows, rep = [], []
    for (r, rid, rnm), s in st.groupby(['route', 'rte_id', 'rte_nm']):
        ours = R[r]['stops']
        on = [norm(x['nm']) for x in ours]
        cn = [norm(x) for x in s['sttn_nm']]
        best = (-1, 0, None)
        for k in range(len(ours)):
            rot = on[k:] + on[:k]
            bl = difflib.SequenceMatcher(None, cn, rot, autojunk=False).get_matching_blocks()
            hit = sum(b.size for b in bl)
            if hit > best[0]:
                best = (hit, k, bl)
        exact, k, _ = best                                   # 회전은 이름이 똑같은 정류소로 정하고, 맞춤은 닮은 이름까지
        pairs = align(cn, on[k:] + on[:k])
        seqs, cnm = s['sttn_seq'].tolist(), s['sttn_nm'].tolist()
        for i, j in pairs:
            o = ours[(j + k) % len(ours)]
            rows.append({'route': r, 'rte_id': rid, 'sttn_seq': seqs[i], 'card_nm': cnm[i], 'our_seq': o['seq'], 'our_id': o['id'], 'our_nm': o['nm'],
                         'exact': int(cn[i] == on[(j + k) % len(ours)])})
        rep.append({'route': r, 'rte_nm': rnm, 'card_stops': len(cn), 'our_stops': len(on), 'matched': len(pairs), 'exact': exact, 'rot': k})
    mp = pd.DataFrame(rows)
    mp.to_csv(os.path.join(OUT, 'card_seq_map.csv'), index=False, encoding='utf-8-sig')
    rp = pd.DataFrame(rep)
    rp.to_csv(os.path.join(OUT, 'card_seq_map_요약.csv'), index=False, encoding='utf-8-sig')
    w = g.merge(mp[['rte_id', 'sttn_seq']].assign(ok=1), on=['rte_id', 'sttn_seq'], how='left')
    share = w.loc[w['ok'] == 1, 'ride_nope'].sum() / w['ride_nope'].sum()
    print(f'match: 정류소 {rp.matched.sum():,}/{rp.card_stops.sum():,} 맞음, 승차 기준 {share:.1%}')
    return rp, share


def cmp():
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    g = pd.read_parquet(os.path.join(OUT, 'card_stop_hour.parquet'))
    mp = pd.read_csv(os.path.join(OUT, 'card_seq_map.csv'), dtype={'rte_id': str})
    c = g.merge(mp, on=['route', 'rte_id', 'sttn_seq'], how='inner')
    c = c.groupby(['route', 'our_seq', 'ntype', 'hour'], as_index=False)[['ride_nope', 'goff_nope', 'avg_scdtm_nope']].sum()
    c6 = c.copy()
    th = pd.read_parquet(os.path.join(D, 'stop_hour.parquet'))
    c = c[c['hour'].isin(sorted(th['hour'].unique()))]                 # 수요와 같은 시간 창(06시는 시간대 비중 표에만)
    md = [f'# 국토부 교통카드와 평가기 수요 견주기: 2026년 8~10월 밤(운행일 규칙), {time.strftime("%Y-%m-%d %H:%M")}', '',
          '- 카드 = 국토부 경유 정류장 이용량(승차 ride, 하차 goff)과 재차인원, 우리 순번에 맞은 정류소만. 밤 평균(같은 밤 목록).',
          '- TOPIS = 수요를 만든 승차, 재차(stop_hour.parquet). 평가기 = od_<밤 유형>.npz의 정류소별 승차 B, 하차 A(IPF 결과).',
          '- r = 정류소별 값의 상관, 차이 = Σ|카드 − 비교| ÷ Σ카드(정류소 무게).', '']
    out = []
    for ntype in NT:
        z = np.load(os.path.join(D, f'od_{ntype}.npz'))
        md += [f'## {ntype}', '', '| 노선 | 카드 승차 | TOPIS 승차 | 평가기 승차 B | 카드 하차 | 평가기 하차 A | 승차 r(카드, TOPIS) | 하차 r(카드, 평가기) | 하차 차이 |',
               '|---|---|---|---|---|---|---|---|---|']
        tot = np.zeros(5)
        for r, info in R.items():
            n = len(info['stops'])
            cs = c[(c.route == r) & (c.ntype == ntype)].groupby('our_seq')[['ride_nope', 'goff_nope']].sum().reindex(range(1, n + 1), fill_value=0)
            ts = th[(th.route == r) & (th.ntype == ntype)].groupby('seq')['board'].sum().reindex(range(1, n + 1), fill_value=0)
            B, A = z[f'{r}__B'], z[f'{r}__A']
            cb, ca = cs['ride_nope'].to_numpy(), cs['goff_nope'].to_numpy()
            rb = np.corrcoef(cb, ts.to_numpy())[0, 1]
            ra = np.corrcoef(ca, A)[0, 1]
            ea = np.abs(ca - A * ca.sum() / max(A.sum(), 1e-9)).sum() / max(ca.sum(), 1e-9)      # 모양 차이(합을 맞춘 뒤)
            md.append(f'| {r} | {cb.sum():,.0f} | {ts.sum():,.0f} | {B.sum():,.0f} | {ca.sum():,.0f} | {A.sum():,.0f} | {rb:.3f} | {ra:.3f} | {ea:.1%} |')
            tot += [cb.sum(), ts.sum(), B.sum(), ca.sum(), A.sum()]
            for i in range(n):
                out.append({'ntype': ntype, 'route': r, 'seq': i + 1, 'stop': info['stops'][i]['nm'], 'card_board': cb[i], 'topis_board': ts.iloc[i],
                            'model_B': B[i], 'card_alight': ca[i], 'model_A': A[i]})
        md += [f'| 합 | {tot[0]:,.0f} | {tot[1]:,.0f} | {tot[2]:,.0f} | {tot[3]:,.0f} | {tot[4]:,.0f} | | | |', '']
        hc = c6[c6.ntype == ntype].groupby('hour')[['ride_nope', 'goff_nope']].sum()
        hc = hc.reindex([23, 0, 1, 2, 3, 4, 5, 6], fill_value=0)
        tt = th[th.ntype == ntype].groupby('hour')['board'].sum().reindex(hc.index, fill_value=0)
        md += ['| 시 | ' + ' | '.join(f'{h:02d}' for h in hc.index) + ' |', '|---|' + '---|' * len(hc),
               '| 카드 승차 비율 | ' + ' | '.join(f'{v:.1%}' for v in hc.ride_nope / hc.ride_nope.sum()) + ' |',
               '| TOPIS 승차 비율 | ' + ' | '.join(f'{v:.1%}' for v in tt / max(tt.sum(), 1e-9)) + ' |',
               '| 카드 하차 비율 | ' + ' | '.join(f'{v:.1%}' for v in hc.goff_nope / hc.goff_nope.sum()) + ' |', '']
    pd.DataFrame(out).to_csv(os.path.join(L, 'card_check_stops.csv'), index=False, encoding='utf-8-sig')
    open(os.path.join(L, 'card_check.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))


def build(iters=500):
    """카드 실측 하차로 내릴 곳을 다시 맞춘 수요 → <OPT2_DATA>/od_molit_<밤 유형>.npz (평가는 OPT2_ODSFX=_molit).
    승차(줄 합 B)와 정류소별 승차율 lam은 그대로 두고, 칸 합(내리는 수)만 카드 하차 모양으로 IPF. 카드에 안 맞은 정류소는 평가기 하차를 씀."""
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    g = pd.read_parquet(os.path.join(OUT, 'card_stop_hour.parquet'))
    mp = pd.read_csv(os.path.join(OUT, 'card_seq_map.csv'), dtype={'rte_id': str})
    th = pd.read_parquet(os.path.join(D, 'stop_hour.parquet'))
    c = g[g['hour'].isin(sorted(th['hour'].unique()))].merge(mp, on=['route', 'rte_id', 'sttn_seq'], how='inner')
    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'src': '국토부 경유 정류장 이용량 하차(goff_nope), 수요와 같은 밤, 시간 창', 'routes': {}}
    for ntype in NT:
        z = dict(np.load(os.path.join(D, f'od_{ntype}.npz')))
        for r, info in R.items():
            n = len(info['stops'])
            OD, B, A = z[f'{r}__OD'].astype(float), z[f'{r}__B'], z[f'{r}__A']
            ca = c[(c.route == r) & (c.ntype == ntype)].groupby('our_seq')['goff_nope'].sum().reindex(range(1, n + 1), fill_value=0).to_numpy()
            ok = np.zeros(n, bool)
            ok[mp.loc[mp.route == r, 'our_seq'].unique() - 1] = True
            tgt = np.where(ok, ca, A * ca[ok].sum() / max(A[ok].sum(), 1e-9))      # 안 맞은 정류소는 평가기 하차 모양
            rows = OD.sum(1)
            tgt = tgt * rows.sum() / max(tgt.sum(), 1e-9)
            X = OD.copy()
            for _ in range(iters):
                cs = X.sum(0)
                X *= np.where(cs > 0, tgt / np.where(cs > 0, cs, 1), 0)[None, :]
                rs = X.sum(1)
                X *= np.where(rs > 0, rows / np.where(rs > 0, rs, 1), 0)[:, None]
            err_c = float(np.abs(X.sum(0) - tgt).sum() / rows.sum())
            err_r = float(np.abs(X.sum(1) - rows).sum() / rows.sum())
            moved = float(np.abs(X / rows.sum() - OD / rows.sum()).sum() / 2)
            z[f'{r}__OD'] = X
            z[f'{r}__A'] = X.sum(0)
            meta['routes'].setdefault(ntype, {})[r] = {'col_err': round(err_c, 5), 'row_err': round(err_r, 6), 'moved_share': round(moved, 4),
                                                       'stops_unmatched': int((~ok).sum())}
        np.savez(os.path.join(D, f'od_molit_{ntype}.npz'), **z)
        mv = [v['moved_share'] for v in meta['routes'][ntype].values()]
        ce = [v['col_err'] for v in meta['routes'][ntype].values()]
        print(f'build {ntype}: 통행 중 내릴 곳이 바뀐 비율 {min(mv):.1%}~{max(mv):.1%}, 칸 합 오차 최대 {max(ce):.2%}')
    json.dump(meta, open(os.path.join(D, 'od_molit_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def loadcmp():
    """카드 재차인원(한 번 지날 때 평균 차 안 인원)과 TOPIS 재차(재차인원합 ÷ 운행 수)를 정류소 및 시마다 견줌: IPF가 맞춘 재차 자료 확인.
    카드는 밤마다 있는 값만 평균(빈 시간은 뺌), 차고지가 다른 두 노선 ID는 평균. → <OPT2_LOGS>/card_load.md"""
    nt = nights()
    routes = set(json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8')))
    mp = pd.read_csv(os.path.join(OUT, 'card_seq_map.csv'), dtype={'rte_id': str})[['rte_id', 'sttn_seq', 'our_seq']]
    cache, parts = {}, []
    for night, t in nt.items():
        nxt = (dt.datetime.strptime(night, '%Y%m%d') + dt.timedelta(days=1)).strftime('%Y%m%d')
        for d8, hmap in ((night, NIGHT_A), (nxt, NIGHT_B)):
            if d8 not in cache:
                x = read('재차인원', d8, ['avg_scdtm_nope'])
                cache[d8] = None if x is None else x[x['route'].isin(routes)]
            x = cache[d8]
            if x is None:
                continue
            y = x[x['tzon'].isin(hmap)].copy()
            y['hour'] = y['tzon'].map(hmap)
            y['ntype'] = t
            parts.append(y[['route', 'rte_id', 'sttn_seq', 'ntype', 'hour', 'avg_scdtm_nope']])
    g = pd.concat(parts).groupby(['route', 'rte_id', 'sttn_seq', 'ntype', 'hour'], as_index=False)['avg_scdtm_nope'].mean()
    g = g.merge(mp, on=['rte_id', 'sttn_seq'], how='inner').groupby(['route', 'our_seq', 'ntype', 'hour'], as_index=False)['avg_scdtm_nope'].mean()
    th = pd.read_parquet(os.path.join(D, 'stop_hour.parquet'))
    th = th[th['runs'] > 0].assign(topis=lambda d: d['load_sum'] / d['runs'])
    m = g.merge(th.rename(columns={'seq': 'our_seq'})[['route', 'our_seq', 'ntype', 'hour', 'topis', 'runs']], on=['route', 'our_seq', 'ntype', 'hour'])
    md = [f'# 카드 재차인원과 TOPIS 재차 견주기: 2026년 8~10월 밤, {time.strftime("%Y-%m-%d %H:%M")}', '',
          '- 칸 = 노선, 정류소, 시(23~05). 카드 = 국토부 재차인원(avg_scdtm_nope, 밤마다 있는 값의 평균, 두 차고지 노선 ID 평균). TOPIS = 재차인원합 ÷ 버스 운행 수(수요를 맞춘 자료).',
          '- r = 칸끼리 상관(운행 수 무게), 비 = Σ카드×운행 ÷ ΣTOPIS×운행.',
          '- **주의: 결론에 쓰지 말 것.** TOPIS 재차인원합은 04~05시가 0이고(자료 경계) 시간 칸 귀속이 운행 수와 달라, 칸끼리 r이 낮게 나옴'
          '(23~03시 정류소 평균으로 묶어도 r 0.38~0.95). 카드 재차는 같은 날 카드 승하차 누적과 맞음(N30 하루 r 0.95). 평가기 재차와의 비교는 card_load_v2.py.', '',
          '| 밤 유형 | 노선 | 칸 | r | 비 |', '|---|---|---|---|---|']
    for t in NT:
        for r in sorted(m['route'].unique()) + ['전체']:
            x = m[(m.ntype == t) & ((m.route == r) | (r == '전체'))]
            if len(x) < 3:
                continue
            w = x['runs'].to_numpy()
            a, b = x['avg_scdtm_nope'].to_numpy(), x['topis'].to_numpy()
            ma, mb = np.average(a, weights=w), np.average(b, weights=w)
            rr = np.average((a - ma) * (b - mb), weights=w) / np.sqrt(np.average((a - ma) ** 2, weights=w) * np.average((b - mb) ** 2, weights=w))
            md.append(f'| {t} | {r} | {len(x):,} | {rr:.3f} | {(a * w).sum() / (b * w).sum():.3f} |')
    m.to_csv(os.path.join(L, 'card_load_cells.csv'), index=False, encoding='utf-8-sig')
    open(os.path.join(L, 'card_load.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md[-34:]))


# 재차인원 및 혼잡도 2년(2024-11 ~ 2026-10, 730일) 집계: 단계 agg2
# 밤 규칙은 위(NIGHT_A, NIGHT_B)와 같고 평가기 시(23, 00~05시)만 씀. 밤 유형, 뺀 밤 및 달마다 정류소 맞추기는 card_month.py와 같음:
#   밤 유형 = prep_nov.night_type(다음 날이 토, 일 또는 공휴일이면 휴일전날, 공휴일은 딥러닝 패널 달력),
#   뺀 밤 = d+1 파일이 없거나(마지막 밤 20261031) 그 달 같은 유형 밤 승차 합의 가운데 값 절반 미만,
#   맞추기 = card_month.seq_map(그 달 경유 정류장 이용량의 노선 ID, 순번 및 정류소 이름 → 우리 순번).
# 혼잡도 파일에는 노선 이름, 정류소 이름이 없어 같은 날 이용량 및 재차 파일의 (rte_id, sttn_seq, sttn_id)로 이름을 붙인 뒤 같은 맞춤표를 씀.
# 혼잡도는 한 줄 = 한 번 지남(opr_trntm은 0~2로 운행 구별 번호가 아님) → 칸마다 지난 횟수(cg_n)를 셀 수 있음.
# 결과(02_가공데이터/카드검증/, 파일마다 95MB 미만 확인):
#   card_load_v2_cells.parquet  칸 = 달 ym, 노선, 우리 순번, 밤 유형 및 시. 합과 개수만 두고 평균은 합 ÷ 개수
#       ride_sum, goff_sum         그 달 쓴 밤의 승차 및 하차 합(이용량)
#       jae_sum 및 jae_n            재차인원(avg_scdtm_nope, 한 번 지날 때 평균 차 안 인원) 합 및 기록 수(밤 × 노선 ID)
#       jw_sum, jw_n               재차 × 그날 그 칸을 지난 횟수(혼잡도 줄 수)의 합 및 지난 횟수 합 → 지남 무게 평균 = jw_sum ÷ jw_n
#       cg_sum, cg_sq, cg_n       혼잡도(cgst) 합, 제곱합 및 지난 횟수
#       jae_mean, jae_wmean 및 cg_mean  위에서 낸 평균(편의)
#   card_load_v2_cgst_hist.parquet  달, 노선, 밤 유형, 시 및 cgst 값 → 지난 횟수(n)  (50 및 70명 넘는 비율을 내는 데 씀)
#   card_load_v2_nights.csv     밤마다 유형, 승차 합, 재차 기록 수, 혼잡도 지난 횟수, 맞은 비율 및 쓴 것/뺀 까닭
#   card_load_v2_seqmap.parquet 달마다 맞춤표(ym, 노선, 노선 ID, 순번 및 이름 → 우리 순번)
#   card_load_v2_night_route.parquet  밤 × 노선 합(쓴 밤만): ride, goff, jw_sum, jw_n, cg_sum 및 cg_n
#   card_load_v2_night_cgst_hi.parquet 밤 × 노선 × cgst(80 이상) → 지난 횟수(n): 연말 같은 붐비는 밤의 꼬리
#   card_load_v2_meta.json      만든 때, 밤 수, 뺀 밤, 파일 크기 및 달 맞춤표가 8~10월과 다른 곳
H7 = [23, 0, 1, 2, 3, 4, 5]                                   # 평가기 시(sim.HOURS와 같은 차례)
M2 = '202411-202610'
NMCOL = ['rte_id', 'rte_nm', 'sttn_seq', 'sttn_id', 'sttn_nm']
CKEY = ['route', 'our_seq', 'ntype', 'hour']
MKEY = ['route', 'rte_id', 'sttn_seq', 'sttn_nm']


def rd2(kind, d8, cols):
    """원자료 한 파일(없으면 None)"""
    f = os.path.join(D_CARD, f'국토부_{kind}_N노선_{d8}.csv')
    if not os.path.exists(f):
        return None
    return pd.read_csv(f, dtype={'tzon': str, 'sttn_id': str, 'rte_id': str}, usecols=cols)


def _name_cgst(c, u, j):
    """혼잡도 줄에 같은 날 이용량, 재차의 노선 이름 및 정류소 이름을 붙임((rte_id, sttn_seq, sttn_id) → 없으면 (rte_id, sttn_seq))"""
    lk = pd.concat([z[NMCOL] for z in (u, j) if z is not None], ignore_index=True)
    if lk.empty:
        return c.assign(rte_nm=np.nan, sttn_nm=np.nan)
    c = c.merge(lk.drop_duplicates(['rte_id', 'sttn_seq', 'sttn_id']), on=['rte_id', 'sttn_seq', 'sttn_id'], how='left')
    miss = c['sttn_nm'].isna()
    if miss.any():
        lk2 = lk.drop_duplicates(['rte_id', 'sttn_seq'])[['rte_id', 'sttn_seq', 'rte_nm', 'sttn_nm']]
        c2 = c.loc[miss, ['rte_id', 'sttn_seq', 'sttn_id', 'tzon', 'cgst']].merge(lk2, on=['rte_id', 'sttn_seq'], how='left')
        c = pd.concat([c[~miss], c2], ignore_index=True)
    return c


def agg2_month(ym):
    """한 달(저녁 날짜가 그 달인 밤) → dict(cells, hist, nights, smap, hol). 여러 프로세스에서 부름(spawn)"""
    import calendar
    os.environ.setdefault('PREP_NOV_HOL_EXTERNAL', '1')
    import card_month as CM
    import prep_nov as pn
    import prep_month as pm
    hol, h0, h1 = pm.panel_holidays()
    pn.HOL = hol
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    y, m = int(ym[:4]), int(ym[4:])
    days = [f'{y}{m:02d}{d:02d}' for d in range(1, calendar.monthrange(y, m)[1] + 1)]
    nx = lambda s: (dt.datetime.strptime(s, '%Y%m%d') + dt.timedelta(days=1)).strftime('%Y%m%d')
    F = {}
    for f8 in days + [nx(days[-1])]:
        u = rd2('경유정류장이용량', f8, NMCOL + ['tzon', 'ride_nope', 'goff_nope'])
        j = rd2('재차인원', f8, NMCOL + ['tzon', 'avg_scdtm_nope'])
        c = rd2('혼잡도', f8, ['rte_id', 'sttn_seq', 'sttn_id', 'tzon', 'cgst'])
        if c is not None:
            c = _name_cgst(c, u, j)
        for z in (u, j, c):
            if z is not None:
                z['route'] = z['rte_nm'].str.extract(r'^(N\d+)')[0]
        F[f8] = (u, j, c)

    def part(i, n8):
        a, b = F[n8][i], F[nx(n8)][i]
        if a is None or b is None:
            return None
        ps = []
        for x, hmap in ((a, NIGHT_A), (b, NIGHT_B)):
            q = x[x['tzon'].isin(hmap)].copy()
            q['hour'] = q['tzon'].map(hmap)
            ps.append(q[q['hour'].isin(H7)])
        x = pd.concat(ps, ignore_index=True)
        if i == 0:                                           # 이용량은 이용자 유형(일반, 청소년 …)마다 줄이 있음 → card_month.night처럼 합침
            x = x.groupby(['route', 'rte_id', 'rte_nm', 'sttn_seq', 'sttn_nm', 'hour'], as_index=False)[['ride_nope', 'goff_nope']].sum()
        return x

    rows, P = [], {}
    for n8 in days:
        t = pn.night_type(n8)
        P3 = [part(i, n8) for i in range(3)]
        rec = {'night': n8, 'ym': ym, 'ntype': t, 'hol_cal_ok': int(h0 <= dt.datetime.strptime(nx(n8), '%Y%m%d').date() <= h1),
               'missing': ','.join(k for k, p in zip(('이용량', '재차', '혼잡도'), P3) if p is None)}
        if P3[2] is not None:
            rec['cg_noname'] = int(P3[2]['sttn_nm'].isna().sum())
        P3 = [None if p is None else p[p['route'].isin(R)] for p in P3]
        if P3[0] is not None:
            rec['ride'] = float(P3[0]['ride_nope'].sum())
            rec['goff'] = float(P3[0]['goff_nope'].sum())
        if P3[1] is not None:
            rec['jae_rec'] = int(len(P3[1]))
        if P3[2] is not None:
            rec['cg_pass'] = int(len(P3[2]))
        rows.append(rec)
        P[n8] = P3
    nd = pd.DataFrame(rows)
    for col in ('ride', 'jae_rec', 'cg_pass'):
        if col not in nd:
            nd[col] = np.nan
    reason = {n: [] for n in nd['night']}
    for n, ms in zip(nd['night'], nd['missing']):
        if ms:
            reason[n].append('파일 없음(' + ms + ')')
    for t in NT:
        for col, nm in (('ride', '승차 적음'), ('jae_rec', '재차 기록 적음'), ('cg_pass', '혼잡도 줄 적음')):
            v = nd.loc[(nd['ntype'] == t) & nd[col].notna(), col]
            if len(v):
                med = float(v.median())
                for n in nd.loc[(nd['ntype'] == t) & nd[col].notna() & (nd[col] < 0.5 * med), 'night']:
                    reason[n].append(f'{nm}(가운데 값 {med:,.0f}의 절반 미만)')
    nd['excluded'] = nd['night'].map(lambda n: '; '.join(reason[n]))
    keep = [n for n in nd['night'] if not reason[n]]

    mp = CM.seq_map([P[n][0][CM.VAR + ['ride_nope']] for n in keep], R)
    mpk = mp[MKEY + ['our_seq']]

    def cat(i, cols):
        x = pd.concat([P[n][i].assign(night=n, ntype=nd.loc[nd['night'] == n, 'ntype'].iat[0]) for n in keep], ignore_index=True)
        x = x.merge(mpk, on=MKEY, how='left')
        return x

    U = cat(0, None)
    J = cat(1, None)
    C = cat(2, None)
    sh = {}
    for nm_, x, w in (('ride', U, 'ride_nope'), ('jae', J, None), ('cg', C, None)):
        ok = x['our_seq'].notna()
        if w:
            s = x.assign(_w=x[w], _m=x[w].where(ok, 0)).groupby('night')[['_w', '_m']].sum()
        else:
            s = x.assign(_w=1, _m=ok.astype(int)).groupby('night')[['_w', '_m']].sum()
        sh[nm_] = (s['_m'] / s['_w'].where(s['_w'] > 0)).round(5)
    for nm_ in sh:
        nd[f'matched_{nm_}'] = nd['night'].map(sh[nm_])
    U, J, C = U[U['our_seq'].notna()], J[J['our_seq'].notna()], C[C['our_seq'].notna()]
    for x in (U, J, C):
        x['our_seq'] = x['our_seq'].astype(int)
    cu = U.groupby(CKEY)[['ride_nope', 'goff_nope']].sum().rename(columns={'ride_nope': 'ride_sum', 'goff_nope': 'goff_sum'})
    NK = ['night', 'route', 'rte_id', 'our_seq', 'ntype', 'hour']
    jj = J.groupby(NK, as_index=False)['avg_scdtm_nope'].mean()
    cp = C.groupby(NK).size().rename('npass').reset_index()
    jw = jj.merge(cp, on=NK, how='left').fillna({'npass': 0})
    jw['jw'] = jw['avg_scdtm_nope'] * jw['npass']
    cj = jw.groupby(CKEY).agg(jae_sum=('avg_scdtm_nope', 'sum'), jae_n=('avg_scdtm_nope', 'size'), jw_sum=('jw', 'sum'), jw_n=('npass', 'sum'))
    C['cg2'] = C['cgst'].astype(float) ** 2
    cc = C.groupby(CKEY).agg(cg_sum=('cgst', 'sum'), cg_sq=('cg2', 'sum'), cg_n=('cgst', 'size'))
    cells = cu.join(cj, how='outer').join(cc, how='outer').reset_index()
    for k in ('ride_sum', 'goff_sum', 'jae_sum', 'jae_n', 'jw_sum', 'jw_n', 'cg_sum', 'cg_sq', 'cg_n'):
        cells[k] = cells[k].fillna(0)
    cells.insert(0, 'ym', ym)
    hist = C.groupby(['route', 'ntype', 'hour', 'cgst']).size().rename('n').reset_index()
    hist.insert(0, 'ym', ym)
    # 밤 × 노선 합(달 안 밤마다 차이 및 연말 밤을 보려고): 승차 및 하차, 재차 × 지난 횟수, 지난 횟수, cgst 합, cgst 80 이상 막대
    NR = ['night', 'ntype', 'route']
    nr = U.groupby(NR)[['ride_nope', 'goff_nope']].sum().rename(columns={'ride_nope': 'ride', 'goff_nope': 'goff'})
    nr = nr.join(jw.groupby(NR).agg(jw_sum=('jw', 'sum'), jw_n=('npass', 'sum')), how='outer')
    nr = nr.join(C.groupby(NR).agg(cg_sum=('cgst', 'sum'), cg_n=('cgst', 'size')), how='outer').fillna(0).reset_index()
    nhi = C[C['cgst'] >= 80].groupby(NR + ['cgst']).size().rename('n').reset_index()
    mp.insert(0, 'ym', ym)
    return {'ym': ym, 'cells': cells, 'hist': hist, 'nights': nd, 'smap': mp, 'hol': (str(h0), str(h1)), 'nr': nr, 'nhi': nhi}


def agg2(workers=6):
    """2년 재차 및 혼잡도 집계(달마다 한 프로세스, 최대 workers개) → 02_가공데이터/카드검증/card_load_v2_*"""
    import multiprocessing as mpc
    import card_month as CM
    months = CM.months_of(M2)
    t0 = time.time()
    res = []
    with mpc.get_context('spawn').Pool(min(workers, 6)) as pool:
        for r in pool.imap_unordered(agg2_month, months):
            nd = r['nights']
            print(f"{r['ym']}: 밤 {len(nd)}, 뺀 밤 {(nd['excluded'] != '').sum()}, 칸 {len(r['cells']):,}, {time.time() - t0:.0f}초", flush=True)
            res.append(r)
    res.sort(key=lambda r: r['ym'])
    os.makedirs(OUT, exist_ok=True)
    cells = pd.concat([r['cells'] for r in res], ignore_index=True)
    cells['jae_mean'] = cells['jae_sum'] / cells['jae_n'].where(cells['jae_n'] > 0)
    cells['jae_wmean'] = cells['jw_sum'] / cells['jw_n'].where(cells['jw_n'] > 0)
    cells['cg_mean'] = cells['cg_sum'] / cells['cg_n'].where(cells['cg_n'] > 0)
    for k in ('our_seq', 'hour', 'jae_n', 'jw_n', 'cg_n'):
        cells[k] = cells[k].astype('int32')
    for k in ('ride_sum', 'goff_sum', 'jae_sum', 'jw_sum', 'cg_sum', 'cg_sq'):
        cells[k] = cells[k].astype('float64')
    hist = pd.concat([r['hist'] for r in res], ignore_index=True)
    nights = pd.concat([r['nights'] for r in res], ignore_index=True)
    smap = pd.concat([r['smap'] for r in res], ignore_index=True)
    nr = pd.concat([r['nr'] for r in res], ignore_index=True)
    nhi = pd.concat([r['nhi'] for r in res], ignore_index=True)
    fs = {'card_load_v2_cells.parquet': cells, 'card_load_v2_cgst_hist.parquet': hist, 'card_load_v2_seqmap.parquet': smap,
          'card_load_v2_night_route.parquet': nr, 'card_load_v2_night_cgst_hi.parquet': nhi}
    for f, x in fs.items():
        x.to_parquet(os.path.join(OUT, f), index=False, compression='zstd')
    nights.to_csv(os.path.join(OUT, 'card_load_v2_nights.csv'), index=False, encoding='utf-8-sig')
    size = {f: os.path.getsize(os.path.join(OUT, f)) for f in list(fs) + ['card_load_v2_nights.csv']}
    big = {f: s for f, s in size.items() if s >= 95 * 2 ** 20}
    # 달 맞춤표가 8~10월(2026)의 맞춤과 다른 곳: 같은 (노선, 노선 ID, 순번, 이름)이 다른 우리 순번으로 간 달
    ref = smap[smap['ym'].isin(['202608', '202609', '202610'])].drop_duplicates(MKEY)[MKEY + ['our_seq']].rename(columns={'our_seq': 'ref_seq'})
    cmpm = smap.merge(ref, on=MKEY, how='left')
    diff = cmpm[cmpm['ref_seq'].notna() & (cmpm['our_seq'] != cmpm['ref_seq'])]
    new = cmpm[cmpm['ref_seq'].isna()]
    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'src': '01_원천데이터/국토부_교통카드 경유정류장이용량, 재차인원, 혼잡도, ' + M2,
            'step': 'scripts/opt2/card_check.py agg2', 'hours': H7, 'night_rule': '밤 d = 파일 d의 23, 00~03(24~27)시 + 파일 d+1의 04~05시',
            'holiday_calendar': res[0]['hol'],
            'nights_used': nights[nights['excluded'] == ''].groupby('ntype').size().to_dict(),
            'nights_excluded': nights.loc[nights['excluded'] != '', ['night', 'ntype', 'excluded']].values.tolist(),
            'nights_hol_cal_outside': nights.loc[nights['hol_cal_ok'] == 0, 'night'].tolist(),
            'files_bytes': size, 'files_over_95MB': big,
            'seqmap_diff_vs_202608_10': {'rows_other_seq': int(len(diff)), 'by_ym': diff.groupby('ym').size().to_dict(),
                                         'rows_not_in_ref': int(len(new)), 'not_in_ref_by_ym': new.groupby('ym').size().to_dict()},
            'secs': round(time.time() - t0)}
    json.dump(meta, open(os.path.join(OUT, 'card_load_v2_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    print(f"agg2: 달 {len(res)}, 칸 {len(cells):,}, 쓴 밤 {meta['nights_used']}, 뺀 밤 {len(meta['nights_excluded'])}, "
          f"크기 {', '.join(f'{f} {s / 2 ** 20:.1f}MB' for f, s in size.items())}, {time.time() - t0:.0f}초", flush=True)
    if big:
        raise SystemExit(f'[멈춤] 95MB 넘는 파일: {big}')
    return meta


if __name__ == '__main__':
    step = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if step == 'build':
        build()
    if step == 'load':
        loadcmp()
    if step == 'agg2':
        agg2(int(sys.argv[2]) if len(sys.argv) > 2 else 6)
    if step in ('agg', 'all'):
        agg()
    if step in ('match', 'all'):
        match()
    if step in ('cmp', 'all'):
        cmp()
