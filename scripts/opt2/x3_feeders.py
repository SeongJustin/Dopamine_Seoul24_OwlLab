"""지하철 막차 → N버스 잇기: 갈아타기 사건 만들기

막차계산기 자료(`03_결과물/3단계_막차계산기/data/transit.json.gz`: 지하철 시각표 tripsByDay 및 정류소 사이 걷기 연결 foot)로
N버스 정류소(평가기 노선 sim.R, 좌표로 맞춤)마다 걸어서 닿는 지하철역(걷기 ≤ --walk-m)의 열차 도착(23:00~02:00)을 모으고,
역 및 시간대별 하차(OA-12252 CardSubwayTime, 최근 --months개월 합 ÷ 날 수 ÷ 그 시간 그 역 도착 열차 수)로 열차 한 대에서 내리는 사람을 어림.
N버스로 갈아타는 비율은 자료가 없어 x2_robust.py --feed-share(기본 0.05)로 곱하고, 역마다 가까운 N버스 (노선, 정류소) 쌍에 똑같이 나눔.
상한: 한 정류소 및 시간대의 지하철 연계 흐름이 그 정류소 및 시간대 N버스 승차(stop_hour)의 --cap(기본 0.5)배를 넘지 않게 줄임.
밤 유형: 평일 밤 = 평일 시각표. 휴일 전날 밤 = 금요일(평일 시각표) 및 토요일(토요일 시각표) 반씩(흐름을 0.5배씩).
쓰기: python scripts/opt2/x3_feeders.py [--walk-m 400] [--months 3] [--share 0.05] [--cap 0.5]
출력: <OPT2_DATA>/x3_feed_<밤>.csv (ra='SUB', label, a0(분, 0 = 24:00), rb, ib, walk(분), alight_pt(열차 한 대 하차 인원, 나눈 뒤), flow(share 및 상한 적용, 명/밤))
      <OPT2_LOGS>/x3_feeders_요약.md
참고용: 갈아타는 비율이 가정이라 결과는 민감도(share 0.02, 0.05, 0.1)로만 말함.
"""
import os, sys, gzip, json, glob, time, argparse, calendar
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import opt2cfg, sim

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
D, L = opt2cfg.DATA, opt2cfg.LOGS


def norm_station(s):
    s = str(s).split('(')[0].strip()
    return s[:-1] if s.endswith('역') and len(s) > 2 else s


# 막차계산기 노선 이름 → 카드 자료 노선 이름(철도공사 및 다른 운영사 구간은 이름이 다름)
LINE_MAP = {'1': ['1호선', '경부선', '경원선', '경인선', '장항선'], '2': ['2호선'], '3': ['3호선', '일산선'], '4': ['4호선', '과천선', '안산선'],
            '5': ['5호선'], '6': ['6호선'], '7': ['7호선'], '8': ['8호선'], '9': ['9호선', '9호선2~3단계'], '수인분당': ['분당선', '수인선'],
            '경의중앙': ['경의선', '중앙선'], '경춘': ['경춘선'], '공항': ['공항철도 1호선'], '우이신설': ['우이신설선'], '신림': ['신림선'], '서해': ['서해선'],
            '경강': ['경강선']}


def card_lookup(card, line, station):
    """(막차계산기 노선, 역) → {시: 하루 평균 하차}: 맞는 카드 노선들을 더함, 없으면 None"""
    out, hit = {}, False
    for ln in LINE_MAP.get(str(line), [str(line) + '호선', str(line)]):
        d = card.get((ln, station))
        if d:
            hit = True
            for h, v in d.items():
                out[h] = out.get(h, 0.0) + v
    return out if hit else None


def card_alight(months):
    """(노선, 역) → {시: 하루 평균 하차}, 최근 months개월"""
    fs = sorted(glob.glob(os.path.join(PROJ, '01_원천데이터', '지하철', 'OA-12252_API_CardSubwayTime_*.csv.gz')))[-months:]
    acc = {}
    for f in fs:
        ym = os.path.basename(f).split('_')[-1][:6]
        nd = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
        try:
            X = pd.read_csv(f, encoding='utf-8-sig')
            if X['SBWY_ROUT_LN_NM'].astype(str).str.contains('�').any():
                raise UnicodeDecodeError('utf-8', b'', 0, 1, 'replacement')
        except UnicodeDecodeError:
            X = pd.read_csv(f, encoding='cp949')           # 달마다 인코딩이 다름(UTF-8 및 CP949)
        for _, r in X.iterrows():
            key = (str(r['SBWY_ROUT_LN_NM']).strip(), norm_station(r['STTN']))
            d = acc.setdefault(key, {})
            for h in (22, 23, 0, 1):
                c = f'HR_{h}_GET_OFF_NOPE'
                if c in X.columns and pd.notna(r[c]):
                    d[h] = d.get(h, 0.0) + float(r[c]) / nd / len(fs)
    return acc, [os.path.basename(f) for f in fs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--walk-m', type=float, default=400.0)
    ap.add_argument('--months', type=int, default=3)
    ap.add_argument('--share', type=float, default=0.05)
    ap.add_argument('--cap', type=float, default=0.5)
    ap.add_argument('--speed', type=float, default=70.0, help='걷는 속도 m/분')
    ap.add_argument('--exit-min', type=float, default=2.0, help='승강장에서 출구까지(분)')
    a = ap.parse_args()
    T = json.load(gzip.open(os.path.join(PROJ, '03_결과물', '3단계_막차계산기', 'data', 'transit.json.gz'), 'rt', encoding='utf-8'))
    S = T['stops']
    key_of = {(round(s[1], 6), round(s[2], 6)): i for i, s in enumerate(S) if s[3] == 1}
    nbr = {}
    for i, j, m in T['foot']:
        for p, q in ((i, j), (j, i)):
            if S[p][3] == 1 and S[q][3] == 0 and m <= a.walk_m:
                nbr.setdefault(p, []).append((q, float(m)))
    # 역 노드 → 도착(초) 목록(요일 유형별)
    arr = {}
    for r in T['routes']:
        if r['mode'] != 'subway':
            continue
        for day, trips in r.get('tripsByDay', {}).items():
            for tr in trips:
                for pos, sj in enumerate(r['stops']):
                    if pos >= len(tr) or tr[pos] is None:
                        continue
                    t = tr[pos][0] if isinstance(tr[pos], (list, tuple)) else tr[pos]
                    if t is None:
                        continue
                    t = float(t) + (86400.0 if t < 4 * 3600 else 0.0)
                    if pos == 0:
                        continue                                       # 첫 역(출발)에서는 내리는 사람 없음
                    arr.setdefault((sj, day), []).append((t, r['line'], r['dir']))
    card, files = card_alight(a.months)
    md = [f'# 지하철 막차 → N버스 사건 ({time.strftime("%Y-%m-%d %H:%M")})', '',
          f'걷기 ≤ {a.walk_m:g} m(분속 {a.speed:g} m + 출구 {a.exit_min:g}분), 하차 자료 {", ".join(files)}, 갈아타는 비율 {a.share:g}, 상한 N버스 승차의 {a.cap:g}배', '']
    for nk, nt, days in (('wd', '평일', [('평일', 1.0)]), ('he', '휴일전날', [('평일', 0.5), ('토요일', 0.5)])):
        net = sim.Net(nt, speed=True)
        # N버스 정류소 및 시간대 승차(밤 평균): 상한용
        sh = pd.read_parquet(os.path.join(D, 'stop_hour.parquet')) if os.path.exists(os.path.join(D, 'stop_hour.parquet')) else None
        rows = []
        miss_card = set()
        st_pairs = {}                                                  # 역 노드 → [(rt, i, walk_min)]
        for rt in sim.R:
            if rt not in net.r:
                continue
            for i, s in enumerate(sim.R[rt]['stops']):
                k = key_of.get((round(s['x'], 6), round(s['y'], 6)))
                if k is None:
                    continue
                for q, m in nbr.get(k, []):
                    st_pairs.setdefault(q, []).append((rt, i, a.exit_min + m / a.speed))
        for q, pairs in st_pairs.items():
            sname, sline = norm_station(S[q][0]), str(S[q][4])
            ca = card_lookup(card, sline, sname)
            if ca is None:
                miss_card.add((sline, sname)); continue
            for day, wday in days:
                al = sorted(arr.get((q, day), []))
                if not al:
                    continue
                cnt = {}
                for t, ln, dr in al:
                    h = int(t // 3600) % 24
                    cnt[h] = cnt.get(h, 0) + 1
                for t, ln, dr in al:
                    a0 = (t - 86400.0) / 60.0
                    if not (-30.0 <= a0 <= 90.0):
                        continue
                    h = int(t // 3600) % 24
                    per_train = ca.get(h, 0.0) / max(cnt.get(h, 1), 1)
                    for rt, i, wk in pairs:
                        rows.append(dict(ra='SUB', label=f'{S[q][0]}, {sline}, {dr}', day=day, a0=round(a0, 2), rb=rt, ib=i, walk=round(wk, 2),
                                         alight_pt=per_train * wday / len(pairs), hour=h))
        F = pd.DataFrame(rows, columns=['ra', 'label', 'day', 'a0', 'rb', 'ib', 'walk', 'alight_pt', 'hour'])
        F['flow'] = F['alight_pt'] * a.share
        # 상한: 정류소 및 시간대별 지하철 연계 흐름 ≤ cap × N버스 승차
        capped = 0.0
        if sh is not None and len(F):
            g = sh[sh['ntype'] == nt]
            seq_of = {rt: {i: int(s_['seq']) for i, s_ in enumerate(sim.R[rt]['stops'])} for rt in sim.R}
            bd = {(r_, int(sq), int(h) % 24): float(b) for r_, sq, h, b in zip(g['route'], g['seq'], g['hour'], g['board'])}
            F['nboard'] = [bd.get((rb, seq_of.get(rb, {}).get(int(ib), -1), int(h)), 0.0) for rb, ib, h in zip(F['rb'], F['ib'], F['hour'])]
            # 상한은 N버스가 그 시간대에 실제 지나는 곳만: 승차 0이면 연계도 0
            grp = F.groupby(['rb', 'ib', 'hour'])
            tot = grp['flow'].transform('sum'); lim = a.cap * F['nboard']
            fac = np.where(tot > lim, lim / tot.clip(lower=1e-9), 1.0)
            capped = float((F['flow'] * (1 - fac)).sum())
            F['flow'] = F['flow'] * fac
            F['alight_pt'] = F['alight_pt'] * fac              # x2_robust는 alight_pt × share를 씀 → 상한을 같이 넣음(share가 기본값일 때 같은 흐름)
        F.to_csv(os.path.join(D, f'x3_feed_{nt}.csv'), index=False, encoding='utf-8-sig')
        md += [f'## {nt}', '', f'사건 {len(F)}, 역 {F["label"].nunique() if len(F) else 0}, N버스 (노선, 정류소) {F[["rb", "ib"]].drop_duplicates().shape[0] if len(F) else 0}, '
               f'흐름 합 {F["flow"].sum():.0f}명/밤(share {a.share:g}, 상한으로 뺀 인원 {capped:.0f}명), 하차 자료를 못 찾은 역 {len(miss_card)}개: {sorted(miss_card)[:12]}', '']
        if len(F):
            top = F.groupby('label')['flow'].sum().sort_values(ascending=False).head(15)
            md += ['| 역, 노선, 방향 | 흐름(명/밤) |', '|---|---|'] + [f'| {k} | {v:.1f} |' for k, v in top.items()] + ['']
        print(nt, len(F), round(F['flow'].sum(), 1) if len(F) else 0, flush=True)
    os.makedirs(L, exist_ok=True)
    open(os.path.join(L, 'x3_feeders_요약.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md))


if __name__ == '__main__':
    main()
