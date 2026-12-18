# -*- coding: utf-8 -*-
"""11월 수요로 다시 평가하기 위한 자료 만들기: 표본 밖 확인

시간표 안들은 8~10월 TOPIS 밤 평균(stop_hour.parquet → od_<밤유형>.npz)으로 만들고 평가했다.
여기서는 같은 셈(이 파일의 stop_hour 및 build: 정류소 및 시간대 표, IPF OD)으로 11월 밤 자료를 만든다.
  입력: TOPIS 주간 파일(10.26-11.01 ~ 11.16-11.22: 승차 OA-21219, 운행 OA-21220 및 구간 재차 OA-21218)
        + 최근 30일 API 파일(11/23~27). 같은 날짜는 주간 파일을 씀. 똑같은 줄은 한 번만 셈.
  밤: 23시는 그날 밤, 00~05시는 전날 밤. 11월 밤 = 11/01~11/26 밤(11/26 밤 = 11/26 23시 + 11/27 00~05시).
      반쪽 밤(23, 0~3시 중 빠진 시간)과 승차 및 운행 합이 가운데 값의 절반도 안 되는 밤은 뺌(8~10월과 같은 규칙).
  출력(02_가공데이터/2단계_최적화/): board_2611, runs_2611 및 load_2611.parquet, stop_hour_2611.parquet(+meta),
        od_nov_<평일|휴일전날>.npz(노선별 OD 행렬과 정류소 및 시간대 승차율: 평가기가 OPT2_ODSFX=_nov로 읽음)
  확인: 노선별로 TOPIS 정류장 순서의 정류소 ID가 routes.json과 같은지, 노선 및 밤유형별 밤 승차 합(8~10월 대비)
사용: python3 prep_nov.py   (numpy, pandas 및 pyarrow 필요)
"""
import datetime as dt, glob, io, json, math, os, zipfile
import numpy as np, pandas as pd

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW = os.path.join(BASE, '01_원천데이터')
DATA = os.path.join(BASE, '02_가공데이터', '2단계_최적화')
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30',
        '100100592': 'N16', '100100593': 'N13', '100100610': 'N15', '104000011': 'N31', '111000016': 'N75',
        '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}
HOURS_NIGHT = [21, 22, 23, 0, 1, 2, 3, 4, 5]
HOURS = [23, 0, 1, 2, 3, 4, 5]
WEEKS = ['2026.10.26-11.01', '2026.11.02-11.08', '2026.11.09-11.15', '2026.11.16-11.22']
D0, D1 = 20261101, 20261127                      # 기준 날짜 범위(밤 11/01 ~ 11/26)
N0, N1 = 20261101, 20261126
SETS = {  # 이름: (폴더, 주간 파일 앞부분, API 파일 패턴, API→주간 열 이름 바꾸기)
    'board': ('승차인원_TOPIS', 'OA-21219_tpss_sta_route_hpasngr_', 'OA-21219_API_최근30일_20261203_*.csv.gz',
              lambda c: {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'STOPS_ID': '정류장_ID', 'RDS_PSNG': '승차_승객_수',
                         'STOPS_SEQ': '정류장_순서', **{f'RDS_PSNG_{h:02d}': f'승차_승객_수_{h:02d}시' for h in range(24)}}),
    'runs': ('운행횟수_TOPIS', 'OA-21220_tpss_sta_route_hturn_', 'OA-21220_API_최근30일_20261203_*.csv.gz',
             lambda c: {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'STOPS_ID': '정류장_ID', 'BUS_OPR': '버스운행횟수',
                        'STOPS_SEQ': '정류장_순서', **{f'BUS_OPR_{h:02d}': f'버스운행횟수_{h:02d}시' for h in range(24)}}),
    'load': ('구간승객수_TOPIS', 'OA-21218_tpss_a18route_section_', 'OA-21218_API_최근30일_20261203_*.csv.gz',
             lambda c: {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'DPTRE_STOPS_ID': '출발_정류장_ID',
                        'ARVL_STOPS_ID': '도착_정류장_ID', 'STOPS_SEQ': '정류장_순서', 'RDS_TNOPE_DAY': '재차인원합_일',
                        **{f'RDS_TNOPE_{h:02d}': f'재차인원합_{h}시' for h in range(24)}}),
}


def log(s):
    print(s, flush=True)


def holidays():
    p = os.path.join(RAW, '달력_특일', '특일_공휴일_2024_2027.csv')
    h = pd.read_csv(p, dtype=str)
    col = [c for c in h.columns if 'locdate' in c.lower() or '날짜' in c]
    if 'isHoliday' in h.columns:
        return set(h.loc[h['isHoliday'] == 'Y', col[0]].str.replace('-', '').str[:8])
    return set(h[col[0]].str.replace('-', '').str[:8])


HOL = set() if os.environ.get('PREP_NOV_HOL_EXTERNAL') else holidays()   # prep_month.py가 공휴일을 따로 줄 때만 켬(원천데이터 없이 불러오기)


def night_type(n):
    d = dt.datetime.strptime(str(n), '%Y%m%d').date() + dt.timedelta(days=1)
    return '휴일전날' if d.weekday() >= 5 or d.strftime('%Y%m%d') in HOL else '평일'


def to_num(df, skip):
    for c in df.columns:
        if c not in skip:
            df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0)
    return df


def load_set(key):
    folder, wpre, apat, ren = SETS[key]
    parts, used = [], []
    for wk in WEEKS:
        p = os.path.join(RAW, folder, f'{wpre}{wk}.zip')
        if not os.path.exists(p):
            log(f'  [주의] 주간 파일 없음: {os.path.basename(p)}')
            continue
        with zipfile.ZipFile(p) as z:
            info = [i for i in z.infolist() if i.filename.lower().endswith('.csv')][0]
            df = pd.read_csv(io.TextIOWrapper(z.open(info), encoding='cp949', errors='replace'), dtype=str)
        df = df[df['노선_ID'].isin(CITY)]
        parts.append(df)
        used.append(f'{wk}({len(df):,}줄)')
    wk_dates = set(pd.concat(parts)['기준_날짜'].unique()) if parts else set()
    for p in sorted(glob.glob(os.path.join(RAW, folder, apat))):
        df = pd.read_csv(p, dtype=str, encoding='utf-8-sig')
        df = df.rename(columns=ren(df.columns))
        df = df[df['노선_ID'].isin(CITY) & ~df['기준_날짜'].isin(wk_dates)]
        parts.append(df)
        used.append(f'{os.path.basename(p)}({len(df):,}줄, 주간에 없는 날짜만)')
    df = pd.concat(parts, ignore_index=True)
    idc = ['기준_날짜', '노선_ID', '정류장_ID', '출발_정류장_ID', '도착_정류장_ID']
    df = to_num(df, set(idc))
    n0 = len(df)
    df = df.drop_duplicates()
    ndup = n0 - len(df)
    df['기준_날짜'] = df['기준_날짜'].astype(str).str[:8]
    df = df[(df['기준_날짜'].astype(int) >= D0) & (df['기준_날짜'].astype(int) <= D1)]
    df['정류장_순서'] = df['정류장_순서'].astype(int)
    log(f'  {key}: {" + ".join(used)} → 똑같은 줄 {ndup}줄 빼고, 기준 날짜 {D0}~{D1} 안 {len(df):,}줄')
    return df


def melt(df, idcols, hourfmt):
    cols = {h: hourfmt.format(h) for h in range(24)}
    d = df[idcols + list(cols.values())].melt(id_vars=idcols, var_name='col', value_name='v')
    inv = {v: k for k, v in cols.items()}
    d['hour'] = d['col'].map(inv)
    return d.drop(columns='col')


def stop_hour(runs, board, load):
    rm = melt(runs, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '버스운행횟수_{:02d}시').rename(columns={'v': 'runs'})
    bm = melt(board, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '승차_승객_수_{:02d}시').rename(columns={'v': 'board'})
    lm = melt(load, ['기준_날짜', '노선_ID', '출발_정류장_ID', '정류장_순서'], '재차인원합_{}시').rename(
        columns={'v': 'load_sum', '출발_정류장_ID': '정류장_ID'})
    key = ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서', 'hour']
    m = rm.merge(bm, on=key, how='outer').merge(lm, on=key, how='left')
    m = m[m['hour'].isin(HOURS_NIGHT)]
    d = pd.to_datetime(m['기준_날짜'].astype(str), format='%Y%m%d')
    m['night'] = np.where(m['hour'] >= 21, d, d - pd.Timedelta(days=1))
    m['night'] = pd.to_datetime(m['night']).dt.strftime('%Y%m%d').astype(int)
    m = m[(m['night'] >= N0) & (m['night'] <= N1)]
    nights = sorted(m['night'].unique())
    m['ntype'] = m['night'].map({n: night_type(n) for n in nights})
    have = m.groupby('night')['hour'].agg(lambda s: set(s))
    full = [n for n, hs in have.items() if {23, 0, 1, 2, 3}.issubset(hs)]
    half = sorted(set(nights) - set(full))
    tot = m.groupby('night')[['board', 'runs']].sum()
    bad = sorted(int(n) for n in tot.index[(tot['board'] < 0.5 * tot['board'].median()) | (tot['runs'] < 0.5 * tot['runs'].median())])
    drop = sorted(set(half) | set(bad))
    m = m[m['night'].isin(full) & ~m['night'].isin(bad)]
    cnt = m.groupby('ntype')['night'].nunique().to_dict()
    g = m.groupby(['노선_ID', '정류장_순서', '정류장_ID', 'ntype', 'hour'])[['runs', 'board', 'load_sum']].sum().reset_index()
    g['nights'] = g['ntype'].map(cnt)
    for c in ('runs', 'board', 'load_sum'):
        g[c] = g[c] / g['nights']
    g['route'] = g['노선_ID'].map(CITY)
    g = g.rename(columns={'정류장_순서': 'seq', '정류장_ID': 'stop'}).drop(columns=['노선_ID'])
    meta = {'nights': {k: int(v) for k, v in cnt.items()}, 'nights_list': {k: sorted(int(n) for n in m.loc[m['ntype'] == k, 'night'].unique()) for k in cnt},
            'dropped': [int(x) for x in drop], 'period': f'{N0}~{N1} 밤', 'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M')}
    return g, meta


def hav(x1, y1, x2, y2):
    r = 6371.0
    p1, p2 = math.radians(y1), math.radians(y2)
    dp, dl = p2 - p1, math.radians(x2 - x1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def half_ranges(N, T):
    return [(list(range(0, T)), lambda i: list(range(i + 1, T + 1))),
            (list(range(T, N)), lambda i: list(range(i + 1, N)) + [0])]


def build(R, H, ntype, decay_km=5.0, iters=200):
    """IPF로 노선별 OD 행렬(8~10월 od_<밤유형>.npz와 같은 셈): H만 11월 자료"""
    out, report = {}, []
    for rt, info in R.items():
        N, T = len(info['stops']), info['turn']
        xs = np.array([s['x'] for s in info['stops']]); ys = np.array([s['y'] for s in info['stops']])
        g = H[(H['route'] == rt) & (H['ntype'] == ntype)]
        g = g[g['seq'] <= N]
        B = g.groupby('seq')['board'].sum().reindex(range(1, N + 1), fill_value=0).to_numpy()
        L = g.groupby('seq')['load_sum'].sum().reindex(range(1, N + 1), fill_value=0).to_numpy()
        runs = g.groupby('seq')['runs'].sum().reindex(range(1, N + 1), fill_value=0).to_numpy()
        Lprev = np.roll(L, 1); Lprev[0] = 0.0
        A = np.clip(Lprev + B - L, 0, None)
        OD = np.zeros((N, N))
        for board_idx, dests in half_ranges(N, T):
            rows = [i for i in board_idx if B[i] > 0]
            if not rows:
                continue
            seed = {}
            for i in rows:
                for j in dests(i):
                    seed[(i, j)] = math.exp(-hav(xs[i], ys[i], xs[j], ys[j]) / decay_km)
            cols = sorted({j for (_, j) in seed})
            a = np.array([A[j] for j in cols], float)
            if a.sum() <= 0:
                a = np.ones(len(cols))
            b = np.array([B[i] for i in rows], float)
            a = a * b.sum() / a.sum()
            ri = {i: k for k, i in enumerate(rows)}; ci = {j: k for k, j in enumerate(cols)}
            M = np.zeros((len(rows), len(cols)))
            for (i, j), v in seed.items():
                M[ri[i], ci[j]] = v
            for _ in range(iters):
                rs = M.sum(1); M *= (b / np.where(rs > 0, rs, 1))[:, None]
                cs = M.sum(0); M *= (a / np.where(cs > 0, cs, 1))[None, :]
            rs = M.sum(1); M *= (b / np.where(rs > 0, rs, 1))[:, None]
            for i in rows:
                for j in cols:
                    OD[i, j] += M[ri[i], ci[j]]
        Lhat = np.zeros(N)
        for i in range(N):
            for j in np.nonzero(OD[i])[0]:
                k = i
                while k != j:
                    Lhat[k] += OD[i, j]
                    k = (k + 1) % N
        mask = L > 0
        err = float(np.abs(Lhat[mask] - L[mask]).sum() / max(L[mask].sum(), 1))
        lam = np.zeros((N, len(HOURS)))
        for hi, h in enumerate(HOURS):
            lam[:, hi] = g[g['hour'] == h].groupby('seq')['board'].sum().reindex(range(1, N + 1), fill_value=0).to_numpy()
        out[rt] = {'OD': OD, 'lam': lam, 'B': B, 'A': A, 'L': L, 'Lhat': Lhat, 'runs': runs}
        report.append((rt, round(B.sum()), round(A.sum()), round(err, 3)))
    np.savez_compressed(os.path.join(DATA, f'od_nov_{ntype}.npz'), **{f'{rt}__{k}': v for rt, d in out.items() for k, v in d.items()})
    return report


def main():
    R = json.load(open(os.path.join(DATA, 'routes.json'), encoding='utf-8'))
    log('=== 11월 수요 자료 만들기 (표본 밖 확인용) ===')
    board, runs, load = load_set('board'), load_set('runs'), load_set('load')
    for k, df in (('board', board), ('runs', runs), ('load', load)):
        df.to_parquet(os.path.join(DATA, f'{k}_2611.parquet'))
    # 정류장 순서 맞는지: TOPIS 순서별 정류소 ID vs routes.json
    bad = []
    for rid, rt in CITY.items():
        ids = {s['seq']: s['id'] for s in R[rt]['stops']}
        sub = board[board['노선_ID'] == rid][['정류장_순서', '정류장_ID']].drop_duplicates()
        mism = [(int(q), sid, ids.get(int(q))) for q, sid in zip(sub['정류장_순서'], sub['정류장_ID']) if ids.get(int(q)) != sid]
        if mism:
            bad.append((rt, len(mism), mism[:3]))
    log('정류장 순서 확인: ' + ('모든 노선 같음' if not bad else ' / '.join(f'{rt} 어긋남 {n}곳 예 {ex}' for rt, n, ex in bad)))
    H, meta = stop_hour(runs, board, load)
    H.to_parquet(os.path.join(DATA, 'stop_hour_2611.parquet'))
    json.dump(meta, open(os.path.join(DATA, 'stop_hour_2611_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f"11월 밤: 평일 {meta['nights'].get('평일', 0)}밤, 휴일전날 {meta['nights'].get('휴일전날', 0)}밤, 뺀 밤 {meta['dropped']}")
    old = pd.read_parquet(os.path.join(DATA, 'stop_hour.parquet'))
    for nt in ('평일', '휴일전날'):
        rep = build(R, H, nt)
        a = old[(old['ntype'] == nt) & old['hour'].isin(HOURS)].groupby('route')['board'].sum()
        b = H[(H['ntype'] == nt) & H['hour'].isin(HOURS)].groupby('route')['board'].sum()
        tab = pd.DataFrame({'8~10월': a.round(0), '11월': b.round(0)})
        tab['비'] = (tab['11월'] / tab['8~10월']).round(3)
        log(f'[{nt}] 밤 승차 합(23~05시, 밤 평균): 전체 8~10월 {a.sum():,.0f} → 11월 {b.sum():,.0f} (비 {b.sum() / a.sum():.3f})')
        log(tab.to_string())
        log('IPF 맞춤(노선, 승차, 하차, 재차 오차): ' + ' '.join(f'{r[0]}:{r[3]}' for r in rep))
    log(f'저장 → {DATA}: board/runs/load_2611.parquet, stop_hour_2611.parquet(+meta), od_nov_<평일|휴일전날>.npz')


if __name__ == '__main__':
    main()
