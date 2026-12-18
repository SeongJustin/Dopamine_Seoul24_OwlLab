# -*- coding: utf-8 -*-
"""TOPIS 기준 날짜를 운행일로 보고 시간표 평가용 수요 자료를 다시 만들기
TOPIS 정류장별 승차(OA-21219), 운행(OA-21220) 및 구간 재차(OA-21218)의 '기준_날짜'는 운행일이다.
운행일 하루가 바뀌는 시각은 자료마다 다르다: 승차 및 재차는 04:00, 운행은 03:00.
  그래서 밤 d = 기준 날짜 d 줄의 21~03시(운행은 21~02시) + 기준 날짜 d+1 줄의 04~05시(운행은 03~05시).
  기준 날짜 d 줄의 04~05시(운행 03~05시)는 d일 새벽, 곧 밤 d-1의 끝이다.
  근거: 반딧불이01은 11/27(금) 밤에 처음 다녔는데 기준 날짜 11/27 줄의 0~2시에 운행과 승차가 있다.
  N버스 01시 승차는 기준 날짜가 금요일인 줄에서 가장 많고 일요일인 줄에서 가장 적다.
  근거(원자료로 확인): 반딧불이01 첫 밤(11/27)의 03, 04시 운행이 11/27 줄에는 0과 0, 11/28 줄에는 80과 9.
  같은 노선 승차는 11/27 줄 03시에 있음(승차 경계는 04시). 공휴일 앞뒤 줄과 일반 노선 04시 승차 및 카드 04시도 04시가 그 날짜 아침임을 보임.
달력 규칙(cal: 8~10월 stop_hour.parquet와 prep_nov.py의 11월 자료)은 00~05시 줄을 전날 밤으로 센다. 그래서 밤 d에 d일 23시와 d+2일 새벽이 섞인다.

  --rule op : 위의 자료별 경계(바른 규칙, 기본). 밤 d에는 기준 날짜 d와 d+1 줄이 다 있어야 함(나쁜 줄 규칙은 stop_hour 참조)
  --rule op0: 기준 날짜 d 줄의 21~05시를 모두 밤 d로(자료별 경계 없음). _op 및 _novop 파일과 견주는 확인용(--out을 따로)
  --rule cal: 달력 규칙(00~11시는 밤 d-1). 달력 규칙 파일(stop_hour.parquet 및 stop_hour_2611.parquet)을 그대로 되살리는지 확인할 때만 씀(--out을 따로 주어야 함)
  --period aug_oct: 8~10월. 밤 8/1~10/30(달력 규칙 stop_hour.parquet와 같은 창: 달력 규칙으로 돌리면 칸마다 똑같음).
                     입력: 02_가공데이터/실측_TOPIS의 날짜별 N노선 CSV(extract_topis*.py가 월간 및 주간 zip에서 뽑은 것)
  --period nov    : 11월. 밤 11/01~11/26. 입력은 prep_nov.py와 같다(주간 zip + API 파일).
                     API 파일 이름은 고정한다(같은 날 받은 다른 '_전체' 파일과 섞이지 않게).
반쪽 밤(23, 0~3시 중 빠진 시간)과 승차 및 운행 합이 가운데 값의 절반도 안 되는 밤은 뺀다(prep_nov.py와 같은 규칙).
OD는 prep_nov.build(IPF)를 그대로 부른다.
출력(--out, 기본 02_가공데이터/2단계_최적화):
  stop_hour{tag}.parquet, stop_hour{tag}_meta.json 및 od{tag}_<평일|휴일전날>.npz
  tag 기본: aug_oct + op → _op, nov + op → _novop, cal → _calchk 또는 _novcalchk
평가기(sim.py 및 eval_v6.py 등)는 OPT2_ODSFX=_op(8~10월) 또는 _novop(11월)으로 읽는다.
사용: python prep_opday.py --period aug_oct [--rule op] [--out 폴더] [--tag _op]
"""
import argparse, datetime as dt, json, os, shutil, sys, tempfile, time
import numpy as np, pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prep_nov as pn          # CITY, HOURS, night_type(공휴일 파일), to_num, melt, load_set 및 build(IPF)

TOP = os.path.join(pn.BASE, '02_가공데이터', '실측_TOPIS')
API_FIXED = {'board': 'OA-21219_API_최근30일_20261203_1115-1127.csv.gz',
             'runs': 'OA-21220_API_최근30일_20261203_1117-1128.csv.gz',
             'load': 'OA-21218_API_최근30일_20261203_1103-1127.csv.gz'}
PERIODS = {'aug_oct': (20260801, 20261030), 'nov': (20261101, 20261126)}   # 8~10월: 달력 규칙 stop_hour.parquet와 같은 밤 창(8/1~10/30: 7/31 및 10/31은 달력 규칙에서 반쪽 밤이라 빠짐)


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def ymd(n, add=0):
    return (dt.datetime.strptime(str(n), '%Y%m%d') + dt.timedelta(days=add)).strftime('%Y%m%d')


def load_extracted(n0, n1):
    """8~10월: 실측_TOPIS 날짜별 N노선 CSV에서 기준 날짜 n0-1 ~ n1+1 줄만"""
    spec = {'board': ('승차인원_N노선_정류장별.csv', ['정류장_ID']),
            'runs': ('운행횟수_N노선_정류장별.csv', ['정류장_ID']),
            'load': ('구간재차_N노선_구간별.csv', ['출발_정류장_ID', '도착_정류장_ID'])}
    d0, d1 = ymd(n0, -1), ymd(n1, 1)
    out = {}
    for key, (fn, ids) in spec.items():
        parts = []
        for ch in pd.read_csv(os.path.join(TOP, fn), dtype=str, encoding='utf-8-sig', chunksize=400_000):   # 약 300만 줄 → 조각으로 읽고 바로 거름
            ch['기준_날짜'] = ch['기준_날짜'].astype(str).str[:8]
            parts.append(ch[ch['노선_ID'].isin(pn.CITY) & (ch['기준_날짜'] >= d0) & (ch['기준_날짜'] <= d1)])
        df = pd.concat(parts, ignore_index=True)
        df = pn.to_num(df, set(['기준_날짜', '노선_ID'] + ids))
        n_all = len(df)
        df = df.drop_duplicates()
        df['정류장_순서'] = df['정류장_순서'].astype(int)
        kc = ['기준_날짜', '노선_ID', ids[0], '정류장_순서']
        dupk = int(df.duplicated(kc).sum())
        log(f'  {key}: {fn} 기준 날짜 {d0}~{d1} N노선 14개 {len(df):,}줄 (똑같은 줄 {n_all - len(df)} 뺌, 열쇠만 같은 줄 {dupk})')
        out[key] = df
    return out['board'], out['runs'], out['load']


def load_nov():
    """11월: prep_nov.load_set과 같되 API 파일 이름 고정"""
    for k, fn in API_FIXED.items():
        folder, wpre, _, ren = pn.SETS[k]
        pn.SETS[k] = (folder, wpre, fn, ren)
    return pn.load_set('board'), pn.load_set('runs'), pn.load_set('load')


CUT = {'board': 4, 'load': 4, 'runs': 3}   # 기준 날짜 하루가 바뀌는 시각: 승차 및 재차 04:00, 운행 03:00


def assign_night(df, rule, kind):
    """기준 날짜 d 줄의 h시 값이 속한 밤(YYYYMMDD 정수). kind: board, load 또는 runs
    op: h가 CUT[kind]~11시면 밤 d-1(d일 새벽 = 전날 밤의 끝), 아니면 밤 d
    op0: 모든 시간이 밤 d(확인용). cal: 00~11시는 밤 d-1(달력 규칙, 되살리기 확인용)"""
    d = pd.to_datetime(df['기준_날짜'].astype(str).str[:8], format='%Y%m%d')
    h = df['hour']
    if rule == 'op':
        early = (h >= CUT[kind]) & (h < 12)
    elif rule == 'cal':
        early = h < 12
    else:
        early = pd.Series(False, index=df.index)
    return d.where(~early, d - pd.Timedelta(days=1)).dt.strftime('%Y%m%d').astype(int)


def bad_rows(runs, board, n0, n1):
    """나쁜 기준 날짜 줄(YYYYMMDD 문자열): 21~05시 승차 합이나 운행 합이 모든 줄 가운데 값의 절반 미만, 또는 창(n0-1 ~ n1+1)에 줄이 없음"""
    hb = [f'승차_승객_수_{h:02d}시' for h in pn.HOURS_NIGHT]
    hr = [f'버스운행횟수_{h:02d}시' for h in pn.HOURS_NIGHT]
    tb = board.assign(_d=board['기준_날짜'].astype(str).str[:8]).groupby('_d')[hb].sum().sum(axis=1)
    tr = runs.assign(_d=runs['기준_날짜'].astype(str).str[:8]).groupby('_d')[hr].sum().sum(axis=1)
    alld = sorted(set(tb.index) | set(tr.index))
    tb = tb.reindex(alld, fill_value=0)
    tr = tr.reindex(alld, fill_value=0)
    bad = {x for x in alld if tb[x] < 0.5 * tb.median() or tr[x] < 0.5 * tr.median()}
    span = pd.date_range(pd.Timestamp(ymd(n0, -1)), pd.Timestamp(ymd(n1, 1))).strftime('%Y%m%d')
    return bad | {x for x in span if x not in set(alld)}


def stop_hour(runs, board, load, rule, n0, n1, exclude=()):
    """prep_nov.stop_hour와 같은 셈. 밤 규칙만 rule로 고름. exclude: 따로 뺄 밤(달력 규칙 파일 되살리기 확인용)
    자료마다 경계가 달라(op) 자료마다 밤을 먼저 붙인 뒤 (밤, 노선, 정류소, 순서, 시간)으로 합친다(운행 및 승차 outer, 재차 left: prep_nov.stop_hour와 같은 짝짓기).
    뺄 밤: 반쪽 밤(23 및 0~3시 중 빠진 시간), 승차 및 운행 합이 가운데 값의 절반 미만인 밤(prep_nov.stop_hour와 같음).
           op이면 더해서, 기준 날짜 d 줄이나 d+1 줄이 나쁘거나 없는 밤 d(04~05시가 d+1 줄에 있으므로. 예: 9/29 및 10/1 줄이 비어 9/28~10/1 밤)."""
    rm = pn.melt(runs, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '버스운행횟수_{:02d}시').rename(columns={'v': 'runs'})
    bm = pn.melt(board, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '승차_승객_수_{:02d}시').rename(columns={'v': 'board'})
    lm = pn.melt(load, ['기준_날짜', '노선_ID', '출발_정류장_ID', '정류장_순서'], '재차인원합_{}시').rename(
        columns={'v': 'load_sum', '출발_정류장_ID': '정류장_ID'})
    key = ['night', '노선_ID', '정류장_ID', '정류장_순서', 'hour']
    parts = []
    for df, kind in ((rm, 'runs'), (bm, 'board'), (lm, 'load')):
        df = df[df['hour'].isin(pn.HOURS_NIGHT)].copy()
        df['night'] = assign_night(df, rule, kind)
        df = df.drop(columns=['기준_날짜'])
        ndup = int(df.duplicated(key).sum())
        if ndup:
            raise SystemExit(f'[멈춤] {kind}: 밤을 붙인 뒤 열쇠가 같은 줄 {ndup}개(기준 날짜 줄이 겹침)')
        parts.append(df)
    m = parts[0].merge(parts[1], on=key, how='outer').merge(parts[2], on=key, how='left')
    m = m[(m['night'] >= n0) & (m['night'] <= n1) & ~m['night'].isin(list(exclude))]
    nights = sorted(m['night'].unique())
    m['ntype'] = m['night'].map({n: pn.night_type(n) for n in nights})
    have = m.groupby('night')['hour'].agg(lambda s: set(s))
    full = [n for n, hs in have.items() if {23, 0, 1, 2, 3}.issubset(hs)]
    half = sorted(set(nights) - set(full))
    tot = m.groupby('night')[['board', 'runs']].sum()
    bad = sorted(int(n) for n in tot.index[(tot['board'] < 0.5 * tot['board'].median()) | (tot['runs'] < 0.5 * tot['runs'].median())])
    rows_bad = bad_rows(runs, board, n0, n1) if rule == 'op' else set()
    row_drop = sorted(int(n) for n in nights if ymd(n) in rows_bad or ymd(n, 1) in rows_bad)
    drop = sorted(set(int(x) for x in half) | set(bad) | set(row_drop))
    m = m[m['night'].isin(full) & ~m['night'].isin(bad) & ~m['night'].isin(row_drop)]
    cnt = m.groupby('ntype')['night'].nunique().to_dict()
    g = m.groupby(['노선_ID', '정류장_순서', '정류장_ID', 'ntype', 'hour'])[['runs', 'board', 'load_sum']].sum().reset_index()
    g['nights'] = g['ntype'].map(cnt)
    for c in ('runs', 'board', 'load_sum'):
        g[c] = g[c] / g['nights']
    g['route'] = g['노선_ID'].map(pn.CITY)
    g = g.rename(columns={'정류장_순서': 'seq', '정류장_ID': 'stop'}).drop(columns=['노선_ID'])
    per_night = m[m['hour'].isin(pn.HOURS)].groupby(['night', 'ntype'])['board'].sum().reset_index()
    meta = {'rule': rule, 'cut_hour': CUT if rule == 'op' else None, 'excluded_by_option': sorted(int(x) for x in exclude),
            'nights': {k: int(v) for k, v in cnt.items()},
            'nights_list': {k: sorted(int(n) for n in m.loc[m['ntype'] == k, 'night'].unique()) for k in cnt},
            'dropped': drop, 'dropped_half': [int(x) for x in half], 'dropped_low': bad,
            'dropped_rows': row_drop, 'bad_rows': sorted(rows_bad),
            'period': f'{n0}~{n1} 밤', 'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
            'board_23_05_per_night_mean': {k: round(float(per_night.loc[per_night['ntype'] == k, 'board'].mean()), 1) for k in cnt}}
    return g, meta


def build_od(R, H, ntype, out_dir, tag):
    """prep_nov.build를 그대로 부르고(같은 IPF) 파일 이름만 od{tag}_<밤유형>.npz로"""
    tmp = tempfile.mkdtemp(prefix='opday_')
    old = pn.DATA
    try:
        pn.DATA = tmp
        rep = pn.build(R, H, ntype)
    finally:
        pn.DATA = old
    shutil.move(os.path.join(tmp, f'od_nov_{ntype}.npz'), os.path.join(out_dir, f'od{tag}_{ntype}.npz'))
    os.rmdir(tmp)
    return rep


def compare(H, meta, ref_sh, ref_od_tag, out_dir, tag):
    """--rule cal 및 op0 확인: 기준 파일과 칸마다 견줌"""
    old = pd.read_parquet(ref_sh)
    k = ['route', 'seq', 'stop', 'ntype', 'hour']
    m = old.merge(H, on=k, how='outer', suffixes=('_old', '_new'), indicator=True)
    log(f'[확인] stop_hour 칸: 기준 {len(old):,}, 새 {len(H):,}, 짝 {m["_merge"].value_counts().to_dict()}')
    for c in ('runs', 'board', 'load_sum', 'nights'):
        dd = (m[f'{c}_old'] - m[f'{c}_new']).abs()
        log(f'[확인]   {c}: 가장 큰 차이 {dd.max():.6g}, 합 기준 {m[f"{c}_old"].sum():,.3f}, 새 {m[f"{c}_new"].sum():,.3f}')
    for nt in ('평일', '휴일전날'):
        a = np.load(os.path.join(pn.DATA, f'od{ref_od_tag}_{nt}.npz'))
        b = np.load(os.path.join(out_dir, f'od{tag}_{nt}.npz'))
        worst = max((float(np.max(np.abs(a[x] - b[x]))), x) for x in a.files)
        log(f'[확인] od{ref_od_tag}_{nt} 대 새 파일: 열쇠 같음 {sorted(a.files) == sorted(b.files)}, 가장 큰 차이 {worst[0]:.3g} ({worst[1]})')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--period', choices=list(PERIODS), required=True)
    ap.add_argument('--rule', choices=['op', 'op0', 'cal'], default='op')
    ap.add_argument('--out', default=None)
    ap.add_argument('--tag', default=None)
    ap.add_argument('--exclude', default='', help='따로 뺄 밤(쉼표, 확인용)')
    a = ap.parse_args()
    excl = [int(x) for x in a.exclude.split(',') if x.strip()]
    out_dir = a.out or pn.DATA
    if a.rule in ('cal', 'op0') and os.path.abspath(out_dir) == os.path.abspath(pn.DATA):
        sys.exit(f'[멈춤] --rule {a.rule}은 확인용이라 --out으로 다른 폴더를 주어야 함(기본 폴더의 파일을 덮지 않게)')
    tag = a.tag or {('aug_oct', 'op'): '_op', ('nov', 'op'): '_novop', ('aug_oct', 'cal'): '_calchk', ('nov', 'cal'): '_novcalchk',
                    ('aug_oct', 'op0'): '_op0chk', ('nov', 'op0'): '_novop0chk'}[(a.period, a.rule)]
    os.makedirs(out_dir, exist_ok=True)
    n0, n1 = PERIODS[a.period]
    log(f'=== 수요 자료 다시 만들기: {a.period}, 밤 규칙 {a.rule}, 밤 {n0}~{n1}, 출력 {out_dir} (꼬리표 {tag}) ===')
    if a.period == 'aug_oct':
        board, runs, load = load_extracted(n0, n1)
    else:
        board, runs, load = load_nov()
    R = json.load(open(os.path.join(pn.DATA, 'routes.json'), encoding='utf-8'))
    bad = []
    for rid, rt in pn.CITY.items():
        ids = {s['seq']: s['id'] for s in R[rt]['stops']}
        sub = board[board['노선_ID'] == rid][['정류장_순서', '정류장_ID']].drop_duplicates()
        mism = [(int(q), sid, ids.get(int(q))) for q, sid in zip(sub['정류장_순서'], sub['정류장_ID']) if ids.get(int(q)) != sid]
        if mism:
            bad.append((rt, len(mism), mism[:3]))
    log('정류장 순서 확인: ' + ('모든 노선 같음' if not bad else ' / '.join(f'{rt} 어긋남 {n}곳 예 {ex}' for rt, n, ex in bad)))
    H, meta = stop_hour(runs, board, load, a.rule, n0, n1, excl)
    meta['tag'] = tag
    H.to_parquet(os.path.join(out_dir, f'stop_hour{tag}.parquet'))
    json.dump(meta, open(os.path.join(out_dir, f'stop_hour{tag}_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f"밤: 평일 {meta['nights'].get('평일', 0)}, 휴일전날 {meta['nights'].get('휴일전날', 0)}, 뺀 밤 {meta['dropped']}"
        f" (반쪽 {meta['dropped_half']}, 승차 및 운행 낮음 {meta['dropped_low']}, d나 d+1 줄 나쁨 {meta['dropped_rows']}), 밤 승차(23~05시) 평균 {meta['board_23_05_per_night_mean']}")
    for nt in ('평일', '휴일전날'):
        rep = build_od(R, H, nt, out_dir, tag)
        log(f'[{nt}] IPF 맞춤(노선:재차 오차) ' + ' '.join(f'{r[0]}:{r[3]}' for r in rep) + f', 승차 합 {sum(r[1] for r in rep):,}')
    if a.rule == 'cal':
        if a.period == 'aug_oct':
            compare(H, meta, os.path.join(pn.DATA, 'stop_hour.parquet'), '', out_dir, tag)
        else:
            compare(H, meta, os.path.join(pn.DATA, 'stop_hour_2611.parquet'), '_nov', out_dir, tag)
    elif a.rule == 'op0':   # op0: 꼬리표 _op 및 _novop 파일과 칸마다 견줌(그 파일이 있을 때만)
        ref = '_op' if a.period == 'aug_oct' else '_novop'
        if os.path.exists(os.path.join(pn.DATA, f'stop_hour{ref}.parquet')):
            compare(H, meta, os.path.join(pn.DATA, f'stop_hour{ref}.parquet'), ref, out_dir, tag)
    log(f'저장 → {out_dir}: stop_hour{tag}.parquet(+meta), od{tag}_<평일|휴일전날>.npz')


if __name__ == '__main__':
    main()
