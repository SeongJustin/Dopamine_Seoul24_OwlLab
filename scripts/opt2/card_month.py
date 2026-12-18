# -*- coding: utf-8 -*-
"""국토부 교통카드(경유 정류장 이용량)로 달별 밤 수요를 만듦: 그 달의 모든 밤(운행일 규칙)

왜: TOPIS 달별 수요(prep_month.py, od_m<YYYYMM>)는 자료가 빠진 밤을 빼서 달마다 1~22밤만 쓴다(2025-12 평일은 2밤).
    카드 자료는 2024-11~2026-10(730일, card_check.py agg2)이고 이 스크립트는 기본으로 2025-01~2026-10(--months 202501-202610)을 만든다. 8~10월 밤 승차가 TOPIS와 사실상 같다(card_check.md: 노선마다 r 0.999 이상).
만드는 것(<OPT2_DATA>):
    od_cm<YYYYMM>_<밤 유형>.npz   그 달 수요: 평가는 OPT2_ODSFX=_cm<YYYYMM>
    od_cy12_<밤 유형>.npz          --y12 달들의 평균(한 해): 평가는 OPT2_ODSFX=_cy12
    od_cm_meta.json                달마다 쓴 밤, 뺀 밤, 맞춘 승차 비율 및 IPF 오차
    승차율 lam(정류소 × 시)과 승차는 카드 승차로, 내릴 곳은 기준 수요(8~10월 od_<밤 유형>)의 OD를 초기 행렬로 카드 승차 및 하차에 IPF로 맞춘다.
    카드에 안 맞은 정류소는 초기 행렬의 비율을 쓴다. L, Lhat 및 runs는 초기 행렬 것을 그대로 둔다(평가기는 쓰지 않음).
밤: 달 안의 저녁 날짜 d = 파일 d의 23 및 00~03시 + 파일 d+1의 04~06시(평가기 시간 23~05시만 씀).
    밤 유형은 prep_nov.night_type(다음 날이 토, 일 또는 공휴일이면 휴일전날), 공휴일은 딥러닝 패널 달력(prep_month.panel_holidays).
    d+1 파일이 없거나, 승차 합이 그 달 같은 유형 밤의 가운데 값의 절반 미만인 밤은 뺀다.
정류소 맞추기: card_check.align(국토부는 차고지마다 노선 ID가 따로이고 순번도 그 차고지부터): 달마다 다시 맞춘다(노선이 바뀐 달 대비).
사용: python scripts/opt2/card_month.py --months 202501-202610 --y12 202511-202610
결과 표: <OPT2_LOGS>/card_month.md
"""
import argparse, calendar, datetime as dt, difflib, json, os, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault('PREP_NOV_HOL_EXTERNAL', '1')          # 공휴일은 아래에서 패널 달력으로 줌
import opt2cfg
import card_check as CC
import prep_nov as pn
import prep_month as pm

D, L = opt2cfg.DATA, opt2cfg.LOGS
HOURS = [23, 0, 1, 2, 3, 4, 5]                               # sim.HOURS와 같은 차례
NT = ('평일', '휴일전날')
VAR = ['route', 'rte_id', 'rte_nm', 'sttn_seq', 'sttn_nm']


def ymd(s):
    return dt.date(int(s[:4]), int(s[4:6]), int(s[6:]))


def months_of(spec):
    a, b = (spec.split('-') + [spec])[:2]
    out, y, m = [], int(a[:4]), int(a[4:])
    while (y, m) <= (int(b[:4]), int(b[4:])):
        out.append(f'{y}{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


class Files:
    """경유 정류장 이용량 파일을 한 번만 읽음(밤 d와 d-1이 같은 파일을 씀)"""
    def __init__(self, routes):
        self.routes, self.c = routes, {}

    def get(self, d8):
        if d8 not in self.c:
            x = CC.read('경유정류장이용량', d8, ['ride_nope', 'goff_nope'])
            self.c[d8] = None if x is None else x[x['route'].isin(self.routes)]
            if len(self.c) > 40:
                self.c.pop(next(iter(self.c)))
        return self.c[d8]


def night(F, n8):
    a, b = F.get(n8), F.get((ymd(n8) + dt.timedelta(days=1)).strftime('%Y%m%d'))
    if a is None or b is None:
        return None
    parts = []
    for x, hmap in ((a, CC.NIGHT_A), (b, CC.NIGHT_B)):
        y = x[x['tzon'].isin(hmap)].copy()
        y['hour'] = y['tzon'].map(hmap)
        parts.append(y[y['hour'].isin(HOURS)])
    return pd.concat(parts).groupby(VAR + ['hour'], as_index=False)[['ride_nope', 'goff_nope']].sum()


def seq_map(frames, R):
    """그 달 노선 ID마다 정류소 차례(순번마다 가장 많이 나온 이름)를 우리 차례에 맞춤 → (rte_id, sttn_seq, sttn_nm) → our_seq"""
    st = pd.concat(f[VAR + ['ride_nope']] for f in frames)
    st = st.groupby(VAR, as_index=False)['ride_nope'].size().rename(columns={'size': 'n'})
    st = st.sort_values('n', ascending=False).drop_duplicates(['rte_id', 'sttn_seq']).sort_values(['rte_id', 'sttn_seq'])
    rows = []
    for (r, rid), s in st.groupby(['route', 'rte_id']):
        ours = R[r]['stops']
        on = [CC.norm(x['nm']) for x in ours]
        cn = [CC.norm(x) for x in s['sttn_nm']]
        best = (-1, 0)
        for k in range(len(ours)):
            bl = difflib.SequenceMatcher(None, cn, on[k:] + on[:k], autojunk=False).get_matching_blocks()
            hit = sum(b.size for b in bl)
            if hit > best[0]:
                best = (hit, k)
        k = best[1]
        seqs, nms = s['sttn_seq'].tolist(), s['sttn_nm'].tolist()
        pairs = CC.align(cn, on[k:] + on[:k])
        fill = []                                            # 이름이 바뀐 정류소: 맞은 두 정류소 사이 빈칸 수가 양쪽 같고 3곳 이하면 차례대로 짝지음
        for (i1, j1), (i2, j2) in zip([(-1, -1)] + pairs, pairs + [(len(cn), len(on))]):
            if 0 < i2 - i1 - 1 == j2 - j1 - 1 <= 3:
                fill += [(i1 + q, j1 + q) for q in range(1, i2 - i1)]
        for i, j in sorted(pairs + fill):
            rows.append({'route': r, 'rte_id': rid, 'sttn_seq': seqs[i], 'sttn_nm': nms[i], 'our_seq': ours[(j + k) % len(ours)]['seq'],
                         'filled': int((i, j) in fill)})
    return pd.DataFrame(rows)


def month_sums(F, R, ym):
    """한 달 → (정류소 × 유형 × 시 합 표, 유형별 밤 수, 기록)"""
    y, m = int(ym[:4]), int(ym[4:])
    days = [f'{y}{m:02d}{d:02d}' for d in range(1, calendar.monthrange(y, m)[1] + 1)]
    fr, miss = {}, []
    for n8 in days:
        f = night(F, n8)
        if f is None:
            miss.append(n8)
        else:
            fr[n8] = f
    nt = {n8: pn.night_type(n8) for n8 in fr}
    tot = {n8: float(f['ride_nope'].sum()) for n8, f in fr.items()}
    low = []
    for t in NT:
        v = [tot[n] for n in fr if nt[n] == t]
        if v:
            med = float(np.median(v))
            low += [n for n in fr if nt[n] == t and tot[n] < 0.5 * med]
    keep = [n for n in fr if n not in low]
    mp = seq_map([fr[n] for n in keep], R)
    parts = []
    for n in keep:
        x = fr[n].merge(mp, on=['route', 'rte_id', 'sttn_seq', 'sttn_nm'], how='left')
        x['ntype'] = nt[n]
        parts.append(x)
    x = pd.concat(parts)
    matched = float(x.loc[x['our_seq'].notna(), 'ride_nope'].sum() / x['ride_nope'].sum())
    s = x[x['our_seq'].notna()].groupby(['route', 'our_seq', 'ntype', 'hour'], as_index=False)[['ride_nope', 'goff_nope']].sum()
    nn = {t: sum(1 for n in keep if nt[n] == t) for t in NT}
    okseq = {r: set(mp.loc[mp.route == r, 'our_seq'].astype(int)) for r in R}
    rec = {'nights': nn, 'missing_next_file': miss, 'low': low, 'matched_board_share': round(matched, 5),
           'board_23_05_per_night': {t: round(sum(tot[n] for n in keep if nt[n] == t) / max(nn[t], 1), 1) for t in NT}}
    return s, nn, okseq, rec


def ipf(seed, rows, cols, iters=500):
    X = seed.copy()
    for _ in range(iters):
        cs = X.sum(0)
        X *= np.where(cs > 0, cols / np.where(cs > 0, cs, 1), 0)[None, :]
        rs = X.sum(1)
        X *= np.where(rs > 0, rows / np.where(rs > 0, rs, 1), 0)[:, None]
    return X


def build(R, s, nn, okseq, sfx):
    """합 표 → od{sfx}_<밤 유형>.npz. 돌려줌: 유형별 기록"""
    out = {}
    for t in NT:
        z = dict(np.load(os.path.join(D, f'od_{t}.npz')))
        rec = {}
        for r, info in R.items():
            n = len(info['stops'])
            g = s[(s.route == r) & (s.ntype == t)]
            lam = np.zeros((n, len(HOURS)))
            alight = np.zeros(n)
            for x in g.itertuples():
                k = int(x.our_seq) - 1
                lam[k, HOURS.index(int(x.hour))] += x.ride_nope
                alight[k] += x.goff_nope
            lam /= max(nn[t], 1)
            alight /= max(nn[t], 1)
            OD0, lam0, A0 = z[f'{r}__OD'], z[f'{r}__lam'], z[f'{r}__A']
            ok = np.zeros(n, bool)
            ok[[q - 1 for q in okseq[r]]] = True
            B0 = lam0.sum(1)
            fb = lam[ok].sum() / max(B0[ok].sum(), 1e-9)
            fa = alight[ok].sum() / max(A0[ok].sum(), 1e-9)
            lam[~ok] = lam0[~ok] * fb                               # 안 맞은 정류소: 초기 행렬 비율
            alight[~ok] = A0[~ok] * fa
            dead = (OD0.sum(1) <= 0) & (lam.sum(1) > 0)              # 초기 행렬에 내릴 곳이 없는 정류소는 태우지 않음
            lost = float(lam[dead].sum() / max(lam.sum(), 1e-9))
            lam[dead] = 0
            B = lam.sum(1)
            A = alight * B.sum() / max(alight.sum(), 1e-9)
            X = ipf(OD0.astype(float), B, A)
            z[f'{r}__OD'], z[f'{r}__lam'], z[f'{r}__B'], z[f'{r}__A'] = X, lam, X.sum(1), X.sum(0)
            rec[r] = {'board': round(float(B.sum()), 1), 'row_err': round(float(np.abs(X.sum(1) - B).sum() / max(B.sum(), 1e-9)), 5),
                      'col_err': round(float(np.abs(X.sum(0) - A).sum() / max(B.sum(), 1e-9)), 5), 'unmatched_stops': int((~ok).sum()),
                      'lost_board_share': round(lost, 5)}
        np.savez(os.path.join(D, f'od{sfx}_{t}.npz'), **z)
        out[t] = rec
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--months', default='202501-202610')
    ap.add_argument('--y12', default='202511-202610', help='한 해 평균을 낼 달들(빈 값이면 안 만듦)')
    a = ap.parse_args()
    t0 = time.time()
    pn.HOL = pm.panel_holidays()[0]
    R = json.load(open(os.path.join(D, 'routes.json'), encoding='utf-8'))
    F = Files(set(R))
    mf = os.path.join(D, 'od_cm_meta.json')
    meta = json.load(open(mf, encoding='utf-8')) if os.path.exists(mf) else {}
    meta['what'] = '국토부 교통카드 달별 밤 수요: scripts/opt2/card_month.py (초기 행렬: 8~10월 od_<밤 유형>, IPF)'
    ys = set(months_of(a.y12)) if a.y12 else set()
    acc, acc_n, acc_ok = [], {t: 0 for t in NT}, {r: set() for r in R}
    for ym in months_of(a.months):
        s, nn, okseq, rec = month_sums(F, R, ym)
        rec['ipf'] = build(R, s, nn, okseq, f'_cm{ym}')
        rec['made'] = time.strftime('%Y-%m-%d %H:%M')
        meta.setdefault('months', {})[ym] = rec
        json.dump(meta, open(mf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f"{ym}: 밤 평일 {nn['평일']}, 휴일전날 {nn['휴일전날']}, 뺀 밤 {len(rec['low'])}, 다음 날 파일 없음 {len(rec['missing_next_file'])}, "
              f"맞춘 승차 {rec['matched_board_share']:.2%}, 밤 승차 평일 {rec['board_23_05_per_night']['평일']:,.0f}, "
              f"휴일전날 {rec['board_23_05_per_night']['휴일전날']:,.0f}, {time.time() - t0:.0f}초", flush=True)
        if ym in ys:
            acc.append(s)
            for t in NT:
                acc_n[t] += nn[t]
            for r in R:
                acc_ok[r] |= okseq[r]
    if ys and acc:
        s = pd.concat(acc).groupby(['route', 'our_seq', 'ntype', 'hour'], as_index=False)[['ride_nope', 'goff_nope']].sum()
        rec = {'months': sorted(ys), 'nights': acc_n, 'ipf': build(R, s, acc_n, acc_ok, '_cy12'), 'made': time.strftime('%Y-%m-%d %H:%M')}
        meta['y12'] = rec
        json.dump(meta, open(mf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print(f"y12: 밤 평일 {acc_n['평일']}, 휴일전날 {acc_n['휴일전날']}", flush=True)
    report(meta)
    print(f'끝 {time.time() - t0:.0f}초')


def report(meta):
    md = [f'# 국토부 교통카드 달별 밤 수요(card_month.py), {time.strftime("%Y-%m-%d %H:%M")}', '',
          '- 카드 = 그 달 모든 밤(운행일 규칙)의 경유 정류장 이용량. TOPIS = prep_month 달별 수요(od_m<YYYYMM>)의 meta. 밤 승차 = 23~05시 한 밤 평균.',
          '- IPF 오차 = 칸 합(내리는 수)과 카드 하차의 차이 ÷ 승차(노선 가운데 가장 큰 값). 승차 비율은 우리 정류소에 맞은 카드 승차의 비율.', '',
          '| 달 | 카드 밤(평일, 휴일전날) | TOPIS 밤 | 카드 밤 승차(평일, 휴일전날) | TOPIS 밤 승차 | 뺀 밤 | 맞춘 승차 비율 | IPF 칸 오차 최대 |', '|---|---|---|---|---|---|---|---|']
    for ym, r in sorted(meta.get('months', {}).items()):
        tp, tb = [], []
        for t in NT:
            f = os.path.join(D, f'od_m{ym}_{t}_meta.json')
            if os.path.exists(f):
                m = json.load(open(f, encoding='utf-8'))
                tp.append(str(m.get('nights')))
                tb.append(f"{m.get('board_23_05_per_night_mean', 0):,.0f}")
        ce = max(v['col_err'] for t in NT for v in r['ipf'][t].values())
        md.append(f"| {ym} | {r['nights']['평일']}, {r['nights']['휴일전날']} | {', '.join(tp) or '-'} | "
                  f"{r['board_23_05_per_night']['평일']:,.0f}, {r['board_23_05_per_night']['휴일전날']:,.0f} | {', '.join(tb) or '-'} | "
                  f"{len(r['low']) + len(r['missing_next_file'])} | {r['matched_board_share']:.2%} | {ce:.1%} |")
    if 'y12' in meta:
        y = meta['y12']
        md += ['', f"- 한 해 평균(od_cy12): {y['months'][0]}~{y['months'][-1]}, 밤 평일 {y['nights']['평일']}, 휴일전날 {y['nights']['휴일전날']}."]
    open(os.path.join(L, 'card_month.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')


if __name__ == '__main__':
    main()
