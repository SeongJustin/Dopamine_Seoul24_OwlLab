# -*- coding: utf-8 -*-
"""딥러닝 밤 패널(정답 + 동적 변수) 만들기
대상표(02_가공데이터/딥러닝/대상, build_targets.py)를 밤 × 노드 × 시간 배열로 바꾼다.
  노드 = 14개 N노선의 정류소 자리(routes.json 순서, 2,100개). 정류소 = 노드가 지나는 정류소(같은 정류소 여러 노선 공유)
  밤 n = 날짜 n의 23시 + 날짜 n+1의 00~05시(달력 시각)
  TOPIS 대상표의 '기준_날짜'는 운행일이다. 운행일 하루가 바뀌는 시각은 자료마다 다르다:
  승차 및 재차는 04:00, 운행은 03:00. 그래서 밤 n = 기준 날짜 n 줄의 23~03시(운행은 23~02시) + 기준 날짜 n+1 줄의 04~05시(운행은 03~05시).
  근거: 반딧불이01 첫 운행(11/27 밤)이 기준 날짜 11/27 줄의 0~2시에 있고, 그 밤의 03, 04시 운행은 11/28 줄에 있음(11/27 줄은 0 및 0).
  N버스 01시 승차는 기준 날짜 금요일 줄이 가장 많고 일요일 줄이 가장 적음. 일반 노선 04시 승차는 토 및 일 줄이 낮음(04시는 그 날짜 아침).
  PANEL_NIGHT_RULE=op0 은 기준 날짜 n 줄의 23~05시를 모두 밤 n으로, cal 은 달력 규칙(00~05시 = 밤 n-1)으로 셈(비교 확인용).
  날씨(ASOS), KT 생활인구 및 도로 속도는 달력 시각 자료라 늘 달력 규칙(00~05시 = 전날 밤).
만드는 배열(패널/panel_v1.npz):
  Y[n,v,7]    N노선 승차(23,0,1,2,3,4,5시). 그 밤 그 노드를 N버스가 다녔으면(운행표에 줄이 있으면) 0부터, 아니면 NaN
  RUNS[n,v,7] N노선 운행 횟수, LOAD[n,v,7] 구간 재차 합(그 시간 운행들의 합), ALI[n,v,7] 하차 추정(앞 구간 재차 + 승차 − 재차)
  OTHB[n,s,12] 같은 정류소 다른(일반) 노선 승차: 밤 n의 18~05시(달력 n일 18시 ~ n+1일 05시. 기준 날짜 n 줄의 18~03시 + n+1 줄의 04~05시, 운행은 03~05시가 n+1 줄)
  OTHR[n,s,12] 같은 정류소 다른 노선 운행 횟수(같은 시간), DAYB[n,s] 날짜 n 하루 다른 노선 승차 합
  W[n,9,F]    서울(108) ASOS: 21~05시 기온, 강수, 풍속, 습도, 적설, 전운량 및 시정, WD[n,Fd] 낮(06~20시) 요약
  CAL[n,Fc]   달력: 요일, 다음 날 쉬는 날(휴일 전날), 그날 쉬는 날, 연휴 길이, 다음 및 지난 휴일까지 날 수, 달 및 계절, 특별한 밤, 추세
  ok[n]       쓸 수 있는 밤(23, 0~3시 자료가 다 있고 승차, 운행 합이 가운데 값의 절반 이상. 다만 주말, 공휴일, 명절, 연휴, 12/24 및 12/31 밤과 그 앞뒤 밤은 승차가 가운데 값의 0.2~0.5배여도 남김)
사용: python build_panel.py [--max-weeks K]   (CPU만 씀)
환경 변수: PANEL_D0 및 PANEL_D1(YYYY-MM-DD)로 기간을, DL_PAN(또는 PANEL_OUT)으로 쓸 폴더를 고름(안 주면 2023-10-31 ~ 2026-12-02, 02_가공데이터/딥러닝/패널).
  특일 및 ASOS는 폴더의 모든 파일을 합쳐 읽고, 기간 안에 특일 자료가 없는 해가 있거나 ASOS가 빈 밤이 1%를 넘으면 멈춤
  (앞뒤 값으로 몇 달을 메우면 틀린 날씨 및 틀린 밤 유형이 들어가므로. 일부러 넘기려면 PANEL_ALLOW_GAPS=1)
"""
import datetime as dt, glob, json, os, sys, time
import numpy as np, pandas as pd

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW = os.path.join(BASE, '01_원천데이터')
TG = os.path.join(BASE, '02_가공데이터', '딥러닝', os.environ.get('DL_TG', '대상'))   # DL_TG로 대상표 폴더를 바꿈
OUT = os.environ.get('PANEL_OUT') or os.path.join(BASE, '02_가공데이터', '딥러닝', os.environ.get('DL_PAN', '패널'))
ROUTES = os.path.join(BASE, '02_가공데이터', '2단계_최적화', 'routes.json')
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30',
        '100100592': 'N16', '100100593': 'N13', '100100610': 'N15', '104000011': 'N31', '111000016': 'N75',
        '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}
HN = [23, 0, 1, 2, 3, 4, 5]                 # 밤 시간(정답)
HO = [18, 19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5]   # 다른 노선 시간
HW = [21, 22, 23, 0, 1, 2, 3, 4, 5]           # 날씨 시간
D0 = dt.date.fromisoformat(os.environ.get('PANEL_D0', '2023-10-31'))
D1 = dt.date.fromisoformat(os.environ.get('PANEL_D1', '2026-12-02'))
ALLOW_GAPS = os.environ.get('PANEL_ALLOW_GAPS', '0') == '1'
ND = (D1 - D0).days + 1
EXTRA_HOL = {'20231225'}                     # 특일 파일(2024~2027) 앞 공휴일
NIGHT_RULE = os.environ.get('PANEL_NIGHT_RULE', 'op')   # op = 자료별 운행일 경계(기본) 및 op0 = 기준 날짜 줄 그대로 및 cal = 달력 규칙
# 기준 날짜 하루가 바뀌는 시각. tt(구간 운행시간 OA-21217)는 04~05시에 요일 차이가 없어 경계를 가릴 수 없고
# 영향도 거의 없어 경계를 두지 않음(모든 시간 = 밤 di): 24는 '경계 없음'이라는 뜻
CUT = {'board': 4, 'load': 4, 'runs': 3, 'tt': 24}


def night_of(di, h, kind):
    """TOPIS 기준 날짜 줄 di의 h시 값이 속한 밤. kind: board(승차), load(재차), runs(운행) 및 tt(구간 운행시간)
    op: h가 CUT[kind]~11시면 밤 di-1(di일 새벽 = 전날 밤의 끝), 아니면 밤 di
    op0: 모든 시간이 밤 di 및 cal(달력 규칙): 00~11시는 밤 di-1"""
    if NIGHT_RULE == 'cal':
        return di if h >= 12 else di - 1
    if NIGHT_RULE == 'op0':
        return di
    return di - 1 if CUT[kind] <= h < 12 else di


def _atomic_savez(path, **arrays):
    """다른 작업이 읽는 중에 덮어써도 깨지지 않게: 임시 파일에 쓰고 이름을 바꿈"""
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def target_files(kind, maxw=None):
    """같은 날짜가 주간 파일(tpss_*)과 API_* 파일에 함께 있으면 API 쪽 그 날짜 줄은 뺀다.
    11/23~11/28(구간시간은 11/23~11/26)이 두 파일에 다 있어, 빼지 않으면 더해 가는 배열(승차, 운행, 재차 및 구간시간 CNT)이 그 밤을 두 번 셈.
    돌려줌: [(파일, 뺄 날짜 집합 또는 None)]"""
    files = sorted(glob.glob(os.path.join(TG, kind, '*.parquet')))[:maxw]
    api = {f for f in files if os.path.basename(f).startswith('API_')}
    if not api:
        return [(f, None) for f in files]
    cov = set()
    for f in files:
        if f not in api:
            cov.update(pd.read_parquet(f, columns=['기준_날짜'])['기준_날짜'].astype(str).str[:8].unique())
    return [(f, cov if f in api else None) for f in files]


def read_target(f, drop):
    df = pd.read_parquet(f)
    if drop:
        m = df['기준_날짜'].astype(str).str[:8].isin(drop).to_numpy()
        if m.any():
            log(f'  {os.path.basename(f)}: 주간 파일과 겹치는 날짜 줄 {int(m.sum())}개는 뺌(두 번 세지 않게)')
            df = df[~m].reset_index(drop=True)
    return df


def day_idx(col):
    # 기준 날짜가 날짜가 아닌 줄(되살린 깨진 줄, 예 "11600001")은 밤 -1000000으로 돌려 뒤에서 빠지게 함
    d = pd.to_datetime(col.astype(str).str[:8], format='%Y%m%d', errors='coerce')
    bad = d.isna().to_numpy()
    if bad.any():
        log(f'  [경고] 기준 날짜가 날짜가 아닌 줄 {int(bad.sum())}개는 뺌(예: {str(col[bad].iloc[0])[:12]})')
    return (d - pd.Timestamp(D0)).dt.days.fillna(-1000000).astype(np.int64).to_numpy()


def nodes_from_routes():
    R = json.load(open(ROUTES, encoding='utf-8'))
    rnames = sorted(R)
    nodes = []
    for ri, rn in enumerate(rnames):
        for s in R[rn]['stops']:
            nodes.append((ri, int(s['seq']), str(s['id']), float(s['x']), float(s['y'])))
    stops = sorted({n[2] for n in nodes})
    sidx = {s: i for i, s in enumerate(stops)}
    rid_of = {v: k for k, v in CITY.items()}
    by_rs = {}
    for v, (ri, seq, sid, x, y) in enumerate(nodes):
        by_rs.setdefault((rid_of[rnames[ri]], sid), []).append((seq, v))
    turn = np.array([R[rn]['turn'] for rn in rnames])
    return R, rnames, nodes, stops, sidx, by_rs, turn


def map_nodes(df, by_rs, sid_col, seq_col):
    """(노선_ID, 정류소, 순서) → 노드 번호(없으면 -1). 같은 노선에 같은 정류소가 두 번이면 순서가 가까운 쪽"""
    key = df[['노선_ID', sid_col, seq_col]].drop_duplicates()
    m = {}
    for rid, sid, seq in key.itertuples(index=False):
        c = by_rs.get((rid, str(sid)))
        if not c:
            m[(rid, sid, seq)] = -1
        elif len(c) == 1:
            m[(rid, sid, seq)] = c[0][1]
        else:
            q = int(seq) if pd.notna(seq) else 0
            m[(rid, sid, seq)] = min(c, key=lambda t: abs(t[0] - q))[1]
    # 순서가 NaN인 줄은 dict 키로 다시 찾지 못함(nan != nan) → 못 찾으면 -1(뒤에서 빠짐)
    return np.array([m.get(t, -1) for t in zip(df['노선_ID'], df[sid_col], df[seq_col])], dtype=np.int64)


def holidays():
    fs = sorted(glob.glob(os.path.join(RAW, '달력_특일', '특일_공휴일_*.csv')))      # 모든 특일 파일(2022_2023 및 2024_2027 …)
    h = pd.concat([pd.read_csv(f, dtype=str, encoding='utf-8-sig') for f in fs], ignore_index=True).drop_duplicates()
    s = set(h.loc[h['isHoliday'] == 'Y', 'locdate'].str[:8]) | EXTRA_HOL
    names = dict(zip(h['locdate'].str[:8], h['dateName']))
    yrs = {x[:4] for x in s}
    need = {str(y) for y in range(D0.year, D1.year + 2)}
    if need - yrs:
        msg = f'특일 자료가 없는 해: {sorted(need - yrs)} (파일 {[os.path.basename(f) for f in fs]})'
        if not ALLOW_GAPS:
            raise SystemExit('[멈춤] ' + msg + ': 달력_특일에 그 해 파일을 넣거나 PANEL_ALLOW_GAPS=1')
        log('[경고] ' + msg)
    return s, names


def calendar(HOL, HNAME):
    days = [D0 + dt.timedelta(days=i) for i in range(ND + 40)]
    off = np.array([d.weekday() >= 5 or d.strftime('%Y%m%d') in HOL for d in days])
    feats = []
    for i in range(ND):
        d = days[i]
        nxt = off[i + 1]
        # 연휴 길이: 다음 날부터 이어지는 쉬는 날 수
        L = 0
        while off[i + 1 + L] and L < 10:
            L += 1
        to_h = next((k for k in range(1, 40) if off[i + k] and not days[i + k].weekday() >= 5), 40)   # 다음 평일 공휴일까지
        back = next((k for k in range(0, 40) if i - k >= 0 and days[i - k].strftime('%Y%m%d') in HOL), 40)
        dn = days[i + 1].strftime('%Y%m%d')
        nm = HNAME.get(dn, '') + HNAME.get(d.strftime('%Y%m%d'), '')
        doy = d.timetuple().tm_yday
        f = [*(d.weekday() == k for k in range(7)), nxt, off[i], L, min(to_h, 40) / 40, min(back, 40) / 40,
             *(d.month == k for k in range(1, 13)), np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25),
             (d.month == 12 and d.day == 24), (d.month == 12 and d.day == 31), ('설' in nm), ('추석' in nm),
             (d.month in (7, 8)) or (d.month == 12 and d.day >= 22) or d.month in (1, 2),   # 방학 무렵
             d.day >= 25, (i - 1) / 365.0]
        feats.append(f)
    names = [f'dow{k}' for k in range(7)] + ['next_off', 'today_off', 'off_len', 'to_hol', 'since_hol'] + \
            [f'm{k}' for k in range(1, 13)] + ['doy_sin', 'doy_cos', 'xmas_eve', 'nye', 'seol', 'chuseok', 'vacation',
                                                'month_end', 'trend']
    return np.array(feats, dtype=np.float32), names, off


def weather():
    fs = sorted(glob.glob(os.path.join(RAW, '기상_ASOS', 'ASOS_서울108_시간자료_*.csv')))   # 모든 파일을 합침(같은 시각은 한 번)
    w = pd.concat([pd.read_csv(p, encoding='utf-8-sig', dtype=str) for p in fs], ignore_index=True)
    w = w.drop_duplicates('tm', keep='last')
    t = pd.to_datetime(w['tm'], format='%Y-%m-%d %H:%M')
    have = set(((t.dt.normalize() - pd.Timestamp(D0)).dt.days).tolist())
    gap = [i for i in range(ND) if i not in have]
    if len(gap) > 0.01 * ND:
        msg = f'ASOS가 빈 날 {len(gap)}/{ND} (처음 {D0 + dt.timedelta(days=gap[0])}, 끝 {D0 + dt.timedelta(days=gap[-1])}), 파일 {[os.path.basename(f) for f in fs]}'
        if not ALLOW_GAPS:
            raise SystemExit('[멈춤] ' + msg + ': 기상_ASOS에 빈 기간 파일을 넣거나 PANEL_ALLOW_GAPS=1')
        log('[경고] ' + msg)
    di = ((t.dt.normalize() - pd.Timestamp(D0)).dt.days).to_numpy()
    hr = t.dt.hour.to_numpy()
    cols = ['ta', 'rn', 'ws', 'hm', 'dsnw', 'dc10Tca', 'vs']
    A = np.full((ND, 24, len(cols)), np.nan, np.float32)
    ok = (di >= 0) & (di < ND)
    for k, c in enumerate(cols):
        v = pd.to_numeric(w[c], errors='coerce').to_numpy(np.float32)
        if c in ('rn', 'dsnw'):
            v = np.nan_to_num(v, nan=0.0)
        A[di[ok], hr[ok], k] = v[ok]
    # 빈 시간은 앞뒤 값으로 메움(기온 및 습도 등), 강수 및 적설은 0
    flat = A.reshape(ND * 24, len(cols))
    for k in range(len(cols)):
        s = pd.Series(flat[:, k])
        flat[:, k] = s.interpolate(limit_direction='both').to_numpy(np.float32)
    A = flat.reshape(ND, 24, len(cols))
    W = np.zeros((ND, len(HW), len(cols) + 1), np.float32)
    for j, h in enumerate(HW):
        if h >= 21:
            W[:, j, :len(cols)] = A[:, h]
        else:
            W[:-1, j, :len(cols)] = A[1:, h]
            W[-1, j, :len(cols)] = A[-1, h]
    W[:, :, -1] = np.cumsum(W[:, :, 1], axis=1)              # 밤 누적 강수
    day = A[:, 6:21]
    WD = np.stack([day[:, :, 0].mean(1), day[:, :, 0].max(1), day[:, :, 1].sum(1), day[:, :, 2].max(1),
                   day[:, :, 3].mean(1), day[:, :, 4].max(1)], 1).astype(np.float32)
    names = cols + ['rn_cum']
    return W, WD, names, ['ta_day_mean', 'ta_day_max', 'rn_day', 'ws_day_max', 'hm_day', 'snow_day']


def main():
    maxw = int(sys.argv[sys.argv.index('--max-weeks') + 1]) if '--max-weeks' in sys.argv else 10 ** 9
    os.makedirs(OUT, exist_ok=True)
    R, rnames, nodes, stops, sidx, by_rs, turn = nodes_from_routes()
    V, S = len(nodes), len(stops)
    node_route = np.array([n[0] for n in nodes]); node_seq = np.array([n[1] for n in nodes])
    node_stop = np.array([sidx[n[2]] for n in nodes]); node_xy = np.array([[n[3], n[4]] for n in nodes], np.float32)
    log(f'노드 {V:,}개(노선 {len(rnames)}), 정류소 {S:,}곳, 날짜 {D0}~{D1} ({ND}일), TOPIS 밤 규칙 {NIGHT_RULE}')
    sidx_ser = pd.Series(sidx)
    Y = np.full((ND, V, 7), np.nan, np.float32)
    RUNS = np.full((ND, V, 7), np.nan, np.float32)
    LOAD = np.full((ND, V, 7), np.nan, np.float32)
    OTHB = np.zeros((ND, S, 12), np.float32); OTHR = np.zeros((ND, S, 12), np.float32)
    DAYB = np.zeros((ND, S), np.float32)
    seen_b = np.zeros(ND, bool); seen_r = np.zeros(ND, bool); seen_l = np.zeros(ND, bool)
    unmapped = {}

    def put_night(arr, di, v, df, fmt, kind, hours=HN):
        """기준 날짜 di 줄의 h시 → 밤 night_of(di, h, kind)"""
        for k, h in enumerate(hours):
            col = fmt.format(h)
            if col not in df:
                continue
            val = df[col].fillna(0).to_numpy(np.float32)
            n = night_of(di, h, kind)
            ok = (n >= 0) & (n < ND) & (v >= 0)
            cur = arr[n[ok], v[ok], k]
            arr[n[ok], v[ok], k] = np.where(np.isnan(cur), val[ok], cur + val[ok])

    def put_other(arr, di, s, df, fmt, kind, day_arr=None, day_col=None):
        """정류소 및 날짜별로 먼저 더한 뒤(겹치는 칸 없음) 밤 배열에 더함"""
        cols = [fmt.format(h) for h in HO if fmt.format(h) in df]
        hs = [h for h in HO if fmt.format(h) in df]
        extra = [day_col] if day_col else []
        g = df[cols + extra].fillna(0).reset_index(drop=True)
        g['di'] = di; g['s'] = s
        g = g[g['s'] >= 0].groupby(['di', 's'], sort=False)[cols + extra].sum().reset_index()
        gdi = g['di'].to_numpy(); gs = g['s'].to_numpy()
        for col, h in zip(cols, hs):
            k = HO.index(h)
            n = night_of(gdi, h, kind)
            ok = (n >= 0) & (n < ND)
            arr[n[ok], gs[ok], k] += g[col].to_numpy(np.float32)[ok]
        if day_arr is not None:
            ok = (gdi >= 0) & (gdi < ND)
            day_arr[gdi[ok], gs[ok]] += g[day_col].to_numpy(np.float32)[ok]

    # ---- 운행(먼저: N버스가 다녔는지 → 승차 0 채우기 기준)
    files = target_files('운행', maxw)
    t0 = time.time()
    for i, (f, drop) in enumerate(files):
        df = read_target(f, drop)
        di = day_idx(df['기준_날짜'])
        isn = df['노선_ID'].isin(CITY).to_numpy()
        dn = df[isn]
        v = map_nodes(dn, by_rs, '정류장_ID', '정류장_순서')
        for k, cnt in pd.Series(dn['노선_ID'][v < 0]).value_counts().items():
            unmapped[('운행', k)] = unmapped.get(('운행', k), 0) + int(cnt)
        put_night(RUNS, di[isn], v, dn, '버스운행횟수_{:02d}시', 'runs')
        do = df[~isn]
        s = sidx_ser.reindex(do['정류장_ID'].astype(str)).fillna(-1).to_numpy(np.int64)
        put_other(OTHR, di[~isn], s, do, '버스운행횟수_{:02d}시', 'runs')
        seen_r[np.unique(di[(di >= 0) & (di < ND)])] = True   # 자료가 D1 뒤까지 있어도(최근 30일 API) 넘치지 않게
        if i % 20 == 0:
            log(f'  운행 {i + 1}/{len(files)} {os.path.basename(f)} ({time.time() - t0:.0f}초)')
    # 다닌 노드-시간의 승차는 0부터
    served = ~np.isnan(RUNS)
    Y[served] = 0.0
    # ---- 승차
    files = target_files('승차', maxw)
    for i, (f, drop) in enumerate(files):
        df = read_target(f, drop)
        di = day_idx(df['기준_날짜'])
        isn = df['노선_ID'].isin(CITY).to_numpy()
        dn = df[isn]
        v = map_nodes(dn, by_rs, '정류장_ID', '정류장_순서')
        for k, cnt in pd.Series(dn['노선_ID'][v < 0]).value_counts().items():
            unmapped[('승차', k)] = unmapped.get(('승차', k), 0) + int(cnt)
        # 운행표에 없던 노드-시간이라도 승차가 있으면 그 값으로(NaN → 값)
        for k, h in enumerate(HN):
            col = f'승차_승객_수_{h:02d}시'
            val = dn[col].fillna(0).to_numpy(np.float32)
            n = night_of(di[isn], h, 'board')
            ok = (n >= 0) & (n < ND) & (v >= 0)
            cur = Y[n[ok], v[ok], k]
            Y[n[ok], v[ok], k] = np.where(np.isnan(cur), val[ok], cur + val[ok])
        do = df[~isn]
        s = sidx_ser.reindex(do['정류장_ID'].astype(str)).fillna(-1).to_numpy(np.int64)
        put_other(OTHB, di[~isn], s, do, '승차_승객_수_{:02d}시', 'board', DAYB, '승차_승객_수')
        seen_b[np.unique(di[(di >= 0) & (di < ND)])] = True   # 자료가 D1 뒤까지 있어도(최근 30일 API) 넘치지 않게
        if i % 20 == 0:
            log(f'  승차 {i + 1}/{len(files)} {os.path.basename(f)} ({time.time() - t0:.0f}초)')
    # ---- 재차(N노선 구간)
    files = target_files('재차', maxw)
    for i, (f, drop) in enumerate(files):
        df = read_target(f, drop)
        di = day_idx(df['기준_날짜'])
        v = map_nodes(df, by_rs, '출발_정류장_ID', '정류장_순서')
        put_night(LOAD, di, v, df, '재차인원합_{}시', 'load')
        ud = np.unique(di)
        seen_l[ud[(ud >= 0) & (ud < len(seen_l))]] = True
    log(f'읽기 끝 ({time.time() - t0:.0f}초), 노드에 못 붙인 줄(노선별): {dict(sorted(unmapped.items()))}')
    # ---- 하차 추정
    ALI = np.full_like(Y, np.nan)
    for ri in range(len(rnames)):
        idx = np.where(node_route == ri)[0]
        idx = idx[np.argsort(node_seq[idx])]
        Lc = LOAD[:, idx]
        Lp = np.concatenate([np.zeros_like(Lc[:, :1]), Lc[:, :-1]], 1)
        A = np.clip(np.nan_to_num(Lp) + Y[:, idx] - np.nan_to_num(Lc), 0, None)
        A[np.isnan(Lc) | np.isnan(Y[:, idx])] = np.nan
        ALI[:, idx] = A
    # ---- 날씨 및 달력
    HOL, HNAME = holidays()
    CAL, cal_names, off = calendar(HOL, HNAME)
    W, WD, w_names, wd_names = weather()
    # ---- 쓸 수 있는 밤
    totb = np.nansum(Y[:, :, :5], axis=(1, 2)); totr = np.nansum(RUNS[:, :, :5], axis=(1, 2))
    have = np.array([np.isfinite(Y[n, :, :5]).any(0).all() for n in range(ND)])
    # 밤 n에 필요한 기준 날짜 줄: op0면 n 하나, op(04~05시가 n+1 줄) 및 cal(달력 규칙)이면 n과 n+1. 마지막 날은 n+1 줄이 없으므로 뺌(돌려 붙이지 않음)
    nxt_b = np.append(seen_b[1:], False); nxt_r = np.append(seen_r[1:], False)
    seen = (seen_b & seen_r) if NIGHT_RULE == 'op0' else (seen_b & nxt_b & seen_r & nxt_r)
    medb = np.median(totb[have & seen]) if (have & seen).any() else 1
    medr = np.median(totr[have & seen]) if (have & seen).any() else 1
    # 운행이 절반도 안 되면 자료 빠짐으로 뺌. 승차만 낮은 밤은 명절 및 연휴 앞뒤면 실제로 적은 밤이라 남기고, 아니면 자료 빠짐으로 봄
    ci = {c: i for i, c in enumerate(cal_names)}
    holi = (CAL[:, ci['seol']] > 0) | (CAL[:, ci['chuseok']] > 0) | (CAL[:, ci['off_len']] >= 3) | (CAL[:, ci['today_off']] > 0) \
        | (CAL[:, ci['xmas_eve']] > 0) | (CAL[:, ci['nye']] > 0)
    holi = holi | np.roll(holi, 1) | np.roll(holi, -1)
    low_b = totb < 0.5 * medb
    ok = have & seen & (totr >= 0.5 * medr) & (~low_b | holi) & (totb >= 0.2 * medb)   # 0.2배 미만은 명절이어도 자료 빠짐(예: 2026-09-28 거의 0)
    kept_low = np.where(have & seen & low_b & holi & (totr >= 0.5 * medr) & (totb >= 0.2 * medb))[0]
    nights = np.array([int((D0 + dt.timedelta(days=i)).strftime('%Y%m%d')) for i in range(ND)])
    ntype = off[1:ND + 1].astype(np.int8)     # 1 = 휴일 전날
    log(f'승차가 낮지만 명절, 연휴 무렵이라 남긴 밤 {[int(nights[i]) for i in kept_low]}')
    log(f'밤 {ND}개 중 쓸 수 있는 밤 {ok.sum()}개 (휴일 전날 {int((ok & (ntype == 1)).sum())}), '
        f'밤 승차 가운데 {medb:,.0f}명, 운행 {medr:,.0f}회, 뺀 밤 예 {nights[(have & seen) & ~ok][:10].tolist()}')
    for yr in (2023, 2024, 2025, 2026):
        m = ok & (nights // 10000 == yr)
        if m.any():
            log(f'  {yr}: 밤 {m.sum()}개, 밤 승차 평균 {totb[m].mean():,.0f}, 운행 {totr[m].mean():,.0f}')
    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'D0': str(D0), 'ND': ND, 'routes': rnames,
            'hours_night': HN, 'hours_other': HO, 'hours_weather': HW, 'stops': stops,
            'cal_names': cal_names, 'w_names': w_names, 'wd_names': wd_names,
            'turn': turn.tolist(), 'unmapped': {f'{a}|{b}': c for (a, b), c in unmapped.items()}, 'night_rule': NIGHT_RULE, 'cut_hour': CUT if NIGHT_RULE == 'op' else None}
    _atomic_savez(os.path.join(OUT, 'panel_v1.npz'), Y=Y, RUNS=RUNS, LOAD=LOAD, ALI=ALI, OTHB=OTHB, OTHR=OTHR,
                        DAYB=DAYB, W=W, WD=WD, CAL=CAL, ok=ok, nights=nights, ntype=ntype, node_route=node_route,
                        node_seq=node_seq, node_stop=node_stop, node_xy=node_xy)
    json.dump(meta, open(os.path.join(OUT, 'panel_v1_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f'저장: {OUT}/panel_v1.npz, 크기 {os.path.getsize(os.path.join(OUT, "panel_v1.npz")) / 2**20:.0f} MB')


if __name__ == '__main__':
    main()
