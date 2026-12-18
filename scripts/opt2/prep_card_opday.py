# -*- coding: utf-8 -*-
"""카드 OD(OA-21222 정류장/역사별 OD, 8~10월)의 01~03시 통행을 N노선별 OD 행렬로 다시 묶기: 운행일 규칙판

카드 OD의 '기준_날짜'도 TOPIS처럼 운행일이다:
  버스 정류소(ID 9자리) 01~03시 승차를 기준 날짜 요일별로 보면 금요일 줄이 가장 많고(약 2.5만) 일요일 줄이 가장 적다(약 1.4만).
  같은 줄의 23시 승차 순서(금 > 토 > 목 > 수 > 화 > 월 > 일)와 같다. 달력 규칙이면 토요일 밤이 가장 적은 밤이 되어 맞지 않는다.
달력 규칙 파일(02_가공데이터/2단계_최적화/od_card_aug_oct_<밤유형>.npz, 견주기는 --rule cal --compare)은 밤 n에 기준 날짜 n+1 줄의 01~03시를 붙인다.
  근거: 그 파일 meta의 휴일전날 밤 목록에 7/31이 있는데 읽은 파일은 8~10월 zip뿐이다(7/31 밤 값은 8/1 줄에서만 나올 수 있음).
그래서 달력 규칙이면 휴일전날(금, 토 밤)에 토 및 일 줄이, 평일(일~목 밤)에 월~금 줄이 붙어 휴일전날 카드 합이 평일보다 작게 나온다(R2 보정 배율 0.71 및 1.06).

단계
  extract: 8~10월 zip(+ 7/31)에서 승차 및 하차 정류소가 모두 N노선 정류소인 줄만 골라 00~05시 열과 함께 캐시(parquet)로 남김
  build  : 캐시 → 밤 n에 줄 날짜를 붙이고(--rule cal: n+1 줄, op: n 줄), 노선별 N×N 행렬(정류소 순서 = routes.json)에 쌓아
            밤 유형별 '하룻밤 평균'으로 저장. 같은 정류소 짝을 여러 노선이 지나면 --alloc 규칙으로 나눔.
            --compare 를 주면 달력 규칙 파일과 칸마다 견줌(cal 규칙 재현 확인용).
사용: python prep_card_opday.py extract
      python prep_card_opday.py build --rule cal --alloc all --compare            (달력 규칙 파일 재현 확인, 저장 안 함)
      python prep_card_opday.py build --rule op --alloc <재현된 규칙> --out <폴더>   (운행일판 저장: od_card_aug_oct_<밤유형>.npz 및 _meta.json)
"""
import argparse, datetime as dt, json, os, sys, time, zipfile
import numpy as np, pandas as pd
import pyarrow as pa, pyarrow.csv as pacsv, pyarrow.compute as pc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prep_nov as pn          # BASE, RAW 및 night_type(공휴일 파일)

ZDIR = os.path.join(pn.RAW, 'OD_정류장')
MAIN = os.path.join(pn.BASE, '02_가공데이터', '2단계_최적화')
OPW = os.path.join(pn.BASE, '02_가공데이터', '2단계_최적화_운행일')
CACHE = os.path.join(OPW, 'card_N_rows_20260731_20261031.parquet')
COLS = ['date', 'o', 'd', 'tot'] + [f'h{h:02d}' for h in range(24)]
KEEP_H = ['h00', 'h01', 'h02', 'h03', 'h04', 'h05']


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def ymd(n, add=0):
    return (dt.datetime.strptime(str(n), '%Y%m%d') + dt.timedelta(days=add)).strftime('%Y%m%d')


def route_stops():
    R = json.load(open(os.path.join(MAIN, 'routes.json'), encoding='utf-8'))
    S = {}
    for rt, info in R.items():
        for k, s in enumerate(info['stops']):
            S.setdefault(s['id'], []).append((rt, k))
    return R, S


def extract():
    R, S = route_stops()
    ids = pa.array(sorted(S), type=pa.string())
    days = [ymd(20260731, i) for i in range(93)]          # 7/31 ~ 10/31
    out, t0 = [], time.time()
    for d in days:
        zp = os.path.join(ZDIR, f'OA-21222_kscc_dx_ra_od_{d[:6]}.zip')
        with zipfile.ZipFile(zp) as z:
            nm = f'kscc_dx_ra_od_{d}.csv'
            if nm not in z.namelist():
                log(f'[경고] {nm} 없음'); continue
            with z.open(nm) as f:
                t = pacsv.read_csv(f, read_options=pacsv.ReadOptions(skip_rows=1, column_names=COLS, block_size=1 << 24),
                                   convert_options=pacsv.ConvertOptions(include_columns=['date', 'o', 'd'] + KEEP_H,
                                                                       column_types={c: pa.string() for c in COLS}))
        n_all = t.num_rows
        dates = set(pc.unique(t['date']).to_pylist())
        t = t.filter(pc.and_(pc.is_in(t['o'], value_set=ids), pc.is_in(t['d'], value_set=ids)))
        df = t.to_pandas()
        for c in KEEP_H:
            df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0).astype('int32')
        df = df[df[KEEP_H].sum(1) > 0]
        if dates != {d}:
            log(f'[경고] {nm} 안 기준 날짜 {sorted(dates)[:3]}')
        out.append(df)
        log(f'{d}: 전체 {n_all:,}줄 → N 정류소 짝 00~05시 {len(df):,}줄, 01~03시 합 {int(df[["h01", "h02", "h03"]].sum().sum()):,} ({time.time() - t0:.0f}초)')
    big = pd.concat(out, ignore_index=True)
    big.to_parquet(CACHE, index=False)
    log(f'캐시 저장 {CACHE} ({len(big):,}줄)')


def _cands(R, ro, rd, mode):
    """노선마다 (i, j) 하나: mode 'cyc' = 앞으로 가는 거리 (j - i) mod N 최소, 'dir' = 같은 방향 반쪽([0, turn) 또는 [turn, N)) 안에서 j > i 최소,
    'fwd' = 순서상 j > i(회차 넘어가도 됨) 최소"""
    cand = []
    for rt in ro.keys() & rd.keys():
        N, T = len(R[rt]['stops']), R[rt]['turn']
        best = None
        for i in ro[rt]:
            for j in rd[rt]:
                if mode == 'cyc':
                    g = (j - i) % N
                    if g == 0:
                        continue
                elif mode == 'dir':
                    if j <= i or (i < T) != (j < T):
                        continue
                    g = j - i
                else:
                    if j <= i:
                        continue
                    g = j - i
                if best is None or g < best[0]:
                    best = (g, i, j)
        if best is not None:
            cand.append((rt, best[1], best[2], best[0]))
    return cand


def alloc_pairs(R, S, pairs, rule):
    """정류소 짝(o, d) → [(노선, i, j, 몫)].
    all, split 및 short: 노선 안 자리는 앞으로 가는 거리 (j - i) mod N 최소. all = 지나는 노선마다 다 및 split = 노선 수로 똑같이 나눔 및 short = 가장 짧은 노선만
    dir: 같은 방향 반쪽 안(j > i)에서만 붙이고 노선 수로 나눔 및 dirfb: dir로 붙일 노선이 없으면 split(회차 및 기점을 넘는 짝)
    fwd: 순서상 j > i 인 노선만, 노선 수로 나눔"""
    out = {}
    for o, d in pairs:
        ro = {}
        for rt, i in S.get(o, []):
            ro.setdefault(rt, []).append(i)
        rd = {}
        for rt, j in S.get(d, []):
            rd.setdefault(rt, []).append(j)
        if rule in ('dir', 'dirfb'):
            cand = _cands(R, ro, rd, 'dir')
            if not cand and rule == 'dirfb':
                cand = _cands(R, ro, rd, 'cyc')
            if cand:
                out[(o, d)] = [(rt, i, j, 1.0 / len(cand)) for rt, i, j, g in cand]
            continue
        if rule == 'fwd':
            cand = _cands(R, ro, rd, 'fwd')
            if cand:
                out[(o, d)] = [(rt, i, j, 1.0 / len(cand)) for rt, i, j, g in cand]
            continue
        cand = _cands(R, ro, rd, 'cyc')
        if not cand:
            continue
        if rule == 'all':
            out[(o, d)] = [(rt, i, j, 1.0) for rt, i, j, g in cand]
        elif rule == 'split':
            out[(o, d)] = [(rt, i, j, 1.0 / len(cand)) for rt, i, j, g in cand]
        elif rule == 'short':
            gmin = min(c[3] for c in cand)
            win = [c for c in cand if c[3] == gmin]
            out[(o, d)] = [(rt, i, j, 1.0 / len(win)) for rt, i, j, g in win]
        else:
            raise SystemExit(f'모르는 --alloc {rule}')
    return out


def build(a):
    R, S = route_stops()
    df = pd.read_parquet(CACHE)
    hrs = [f'h{int(h):02d}' for h in a.hours.split(',')]
    df['n'] = df[hrs].sum(1).astype(float)
    df = df[df['n'] > 0]
    old_meta = json.load(open(os.path.join(MAIN, 'od_card_aug_oct_meta.json'), encoding='utf-8'))
    if a.rule == 'cal':
        df['night'] = [ymd(x, -1) for x in df['date']]
    else:
        df['night'] = df['date']
    if a.nights == 'old':
        lists = {nt: list(v) for nt, v in old_meta['nights'].items()}
    else:                                                   # 운행일판: 밤 8/1 ~ 10/31(줄이 있는 밤), 밤 유형은 공휴일 파일로
        n0, n1 = a.nights.split('-')
        alln = sorted(x for x in df['night'].unique() if n0 <= x <= n1)
        lists = {'평일': [], '휴일전날': []}
        for x in alln:
            lists[pn.night_type(x)].append(x)
    # 밤마다 합(뺄 밤 찾기: 같은 유형 가운데 값의 절반 미만)
    tot = df.groupby('night')['n'].sum()
    low = []
    for nt, L in lists.items():
        v = tot.reindex(L).fillna(0)
        med = float(v.median())
        bad = [x for x in L if v[x] < 0.5 * med]
        if bad and a.nights != 'old':
            low += bad
            lists[nt] = [x for x in L if x not in bad]
        log(f'{nt}: {len(lists[nt])}밤, 밤 합 가운데 값 {med:,.0f}, 절반 미만 {bad}')
    pairs = list(df.groupby(['o', 'd']).size().index)
    AL = alloc_pairs(R, S, pairs, a.alloc)
    log(f'정류소 짝 {len(pairs):,}개 중 노선에 붙은 짝 {len(AL):,}개(--alloc {a.alloc})')
    res, info = {}, {}
    for nt, L in lists.items():
        g = df[df['night'].isin(L)].groupby(['o', 'd'])['n'].sum()
        M = {rt: np.zeros((len(R[rt]['stops']), len(R[rt]['stops']))) for rt in R}
        lost = 0.0
        for (o, d), v in g.items():
            if (o, d) not in AL:
                lost += v; continue
            for rt, i, j, w in AL[(o, d)]:
                M[rt][i, j] += v * w
        res[nt] = {rt: m / len(L) for rt, m in M.items()}
        info[nt] = {'nights': len(L), 'per_night_total': round(float(sum(m.sum() for m in res[nt].values())), 1),
                    'unmatched_per_night': round(lost / len(L), 1), 'raw_per_night': round(float(g.sum()) / len(L), 1)}
        log(f'{nt}: 하룻밤 노선 행렬 합 {info[nt]["per_night_total"]:,}, 노선에 못 붙은 몫 {info[nt]["unmatched_per_night"]:,}, 원래 합 {info[nt]["raw_per_night"]:,}')
    if a.compare:
        for nt in res:
            old = np.load(os.path.join(MAIN, f'od_card_aug_oct_{nt}.npz'))
            dif = {rt: float(np.abs(res[nt][rt] - old[rt]).max()) for rt in old.files}
            tots = {rt: (round(float(res[nt][rt].sum()), 1), round(float(old[rt].sum()), 1)) for rt in old.files}
            log(f'[비교 {nt}] 칸 최대 차 {max(dif.values()):.3g} (노선별 {dict((k, round(v, 3)) for k, v in dif.items())})')
            log(f'[비교 {nt}] 노선 합(새, 기준 파일) {tots}')
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        for nt in res:
            np.savez_compressed(os.path.join(a.out, f'od_card_aug_oct{a.tag}_{nt}.npz'), **res[nt])
        meta = {'nights': lists, 'counts': {nt: len(L) for nt, L in lists.items()}, 'hours': '01~03시 승차',
                'files': sorted({f'OA-21222_kscc_dx_ra_od_{x[:6]}.zip' for x in df['date']}),
                'rule': a.rule, 'alloc': a.alloc, 'hours_cols': hrs, 'dropped_low': low, 'info': info,
                'made': time.strftime('%Y-%m-%d %H:%M'), 'by': 'scripts/opt2/prep_card_opday.py',
                'note': '카드 기준_날짜 = 운행일(op: 밤 n = 기준 날짜 n 줄). 하룻밤 평균 통행 수, 노선별 N×N(routes.json 정류소 순서)'}
        json.dump(meta, open(os.path.join(a.out, f'od_card_aug_oct{a.tag}_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        log(f'저장 → {a.out} (od_card_aug_oct{a.tag}_<밤유형>.npz, _meta.json)')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('stage', choices=['extract', 'build'])
    ap.add_argument('--rule', choices=['cal', 'op'], default='op')
    ap.add_argument('--alloc', default='split',
                    help="여러 노선이 지나는 정류소 짝을 나누는 규칙. split(기본, 운행일판에 씀: 노선 수로 똑같이 나눔: 달력 규칙 파일과 가장 가까움), all, short, dir, dirfb, fwd")
    ap.add_argument('--hours', default='1,2,3')
    ap.add_argument('--nights', default='old', help="'old' = 달력 규칙 파일 meta의 밤 목록, 또는 '20260801-20261031'")
    ap.add_argument('--out', default='')
    ap.add_argument('--tag', default='')
    ap.add_argument('--compare', action='store_true')
    a = ap.parse_args()
    if a.out and os.path.abspath(a.out) == os.path.abspath(MAIN):
        raise SystemExit('기본 자료 폴더(02_가공데이터/2단계_최적화)에는 쓰지 않음: 운행일 폴더에 쓸 것')
    extract() if a.stage == 'extract' else build(a)


if __name__ == '__main__':
    main()
