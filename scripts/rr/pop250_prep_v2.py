"""서울 생활인구(250m 격자, 내국인) → 격자별 밤 인구 v2(01 및 02시 평균, 기간 안 모든 밤)

하는 일
  v1(pop250_prep.py: 11월 6일만)과 같은 셈을 기간 안 모든 밤으로 넓힘. 결과 열 및 형식은 v1과 같음
  (cell, adm8, pop_he, pop_wd, x, y, lon, lat: x 및 y = UTM-K(EPSG:5179) 격자 가운데, lon 및 lat = WGS84).
  - 밤 n = 날짜 n의 23시 ~ n+1의 05시. 그 밤 값 = 날짜 n+1 파일의 01 및 02시 인구 평균(v1과 같음).
  - 격자 및 행정동 짝마다 그 밤 종류 밤들의 평균. 어떤 밤 자료에 없는 짝은 그 밤 0명으로 셈(v1과 같음). '*'(3명 이하 가림)는 2명.
  - 밤 종류: 다음 날(n+1)이 토, 일 또는 공휴일(특일 표 isHoliday == 'Y')이면 휴일 전날(pop_he), 아니면 평일(pop_wd).
    생활이동 OD(od_0103: 8/1~10/30 91밤)와 같은 규칙인지 02_가공데이터/생활이동_OD_심야/v3/밤별요약.csv와 대조해 찍음.
  - 자료 파일이 없는 밤은 빼고(목록을 찍음), 밤 수는 자료가 있는 밤만 셈.
판(--variant, 쉼표로 여럿)
  v2      : 2026-08-01 ~ 10-30 밤(R2가 쓰는 생활이동 OD와 같은 기간) → pop250_night_v2.parquet
  v2_y12  : 2025-12-01 ~ 2026-11-30 밤(1년, 견고성)              → pop250_night_v2_y12.parquet
  v2_dec25: 2025-12-01 ~ 12-31 밤(2025년 12월, 견고성)           → pop250_night_v2_dec25.parquet
  v1chk   : v1의 6일(자료 11/21 및 22 = 휴일 전날, 11/24~27 = 평일)을 v1처럼 하루 zip에서 다시 셈 → 파일은 쓰지 않고 v1 파일과 견줌(회귀 시험)
  v1chk_m : 같은 6일을 달 묶음(202611.zip)에서 셈. 자료가 v1 파일의 자료와 같은지 봄(따로 돌림)
입력
  01_원천데이터/생활인구_250m/250_LOCAL_RESD_<YYYYMM>.zip(달 묶음, 안에 날짜별 csv), 없으면 250_LOCAL_RESD_<YYYYMMDD>.zip(하루)
  01_원천데이터/달력_특일/특일_공휴일_2024_2027.csv(+ 2022_2023)
출력(02_가공데이터/2단계_노선재설계/data/, 이미 있으면 멈춤: --overwrite일 때만 덮음)
  pop250_night_<판>.parquet         : 격자별 밤 인구(가공 집계). 파일 메타데이터에 출처 및 밤 수를 적음
  pop250_night_<판>_밤목록.csv       : 밤, 종류, 자료 날짜 및 그 밤 서울 합(만 명). 격자 값은 없음
  원자료(zip 및 csv)는 어디에도 복사하지 않음(메모리에서만 읽음).
출처: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m 격자, 열린데이터광장 OA-22784)
사용: python scripts/rr/pop250_prep_v2.py [--variant v2,v2_y12,v2_dec25 | all | v1chk | v1chk_m] [--workers 4] [--overwrite]
"""
import argparse, datetime as dt, io, json, os, sys, time, zipfile
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(ROOT, '01_원천데이터', '생활인구_250m')
HOLS = [os.path.join(ROOT, '01_원천데이터', '달력_특일', f) for f in ('특일_공휴일_2022_2023.csv', '특일_공휴일_2024_2027.csv')]
DST = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계', 'data')
OD_NIGHTS = os.path.join(ROOT, '02_가공데이터', '생활이동_OD_심야', 'v3', '밤별요약.csv')
SOURCE = '출처: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m 격자, OA-22784)'
VARIANTS = {
    'v2': ('2026-08-01', '2026-10-30', 'R2 생활이동 OD와 같은 기간(8/1~10/30 밤)'),
    'v2_y12': ('2025-12-01', '2026-11-30', '1년(2025-12-01~2026-11-30 밤)'),
    'v2_dec25': ('2025-12-01', '2025-12-31', '2025년 12월 밤'),
}
V1_DAYS = {'he': ['20261121', '20261122'], 'wd': ['20261124', '20261125', '20261126', '20261127']}   # v1(pop250_prep.py)의 자료 날짜
HOURS_LOOSE = {'01', '02', '1', '2'}


def holidays():
    hol = set()
    for f in HOLS:
        if os.path.exists(f):
            h = pd.read_csv(f, dtype=str, encoding='utf-8-sig')
            hol |= set(h.loc[h.isHoliday.str.strip() == 'Y', 'locdate'].str.strip())
    return hol


def night_type(night, hol):
    """밤 n의 종류: 다음 날이 토, 일 또는 공휴일이면 휴일 전날(he)"""
    nxt = night + dt.timedelta(days=1)
    return 'he' if (nxt.weekday() >= 5 or nxt.strftime('%Y%m%d') in hol) else 'wd'


def locate(day, daily_first=False):
    """날짜(YYYYMMDD) 자료가 든 (zip, 안 파일 이름). 달 묶음 먼저(daily_first면 하루 zip 먼저), 없으면 다른 쪽. 둘 다 없으면 None"""
    member = f'250_LOCAL_RESD_{day}.csv'

    def monthly():
        zm = os.path.join(SRC, f'250_LOCAL_RESD_{day[:6]}.zip')
        if os.path.exists(zm):
            with zipfile.ZipFile(zm) as z:
                hit = [n for n in z.namelist() if n.rsplit('/', 1)[-1] == member]   # 202601 및 202607처럼 안에 폴더가 있는 묶음도(zip 안 경로는 /)
                if hit:
                    return zm, hit[0]
        return None

    def daily():
        zd = os.path.join(SRC, f'250_LOCAL_RESD_{day}.zip')
        if os.path.exists(zd):
            with zipfile.ZipFile(zd) as z:
                cs = [n for n in z.namelist() if n.lower().endswith('.csv')]
                if cs:
                    return zd, cs[0]
        return None
    order = (daily, monthly) if daily_first else (monthly, daily)
    for f in order:
        r = f()
        if r:
            return r
    return None


def read_day(job):
    """하루 파일의 01 및 02시만 → (격자, 행정동)별 두 시각 평균. v1과 같은 해석(열 위치 1, 2, 3 및 4, '*' → 2)"""
    day, zpath, member = job
    with zipfile.ZipFile(zpath) as z:
        raw = z.read(member)
    txt = None
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc); break
        except UnicodeDecodeError:
            continue
    del raw
    lines = txt.splitlines()
    head = lines[0]
    keep = [ln for ln in lines[1:] if ln.count(',') >= 4 and ln.split(',', 2)[1].strip().strip('"').strip() in HOURS_LOOSE]   # 넉넉히 거른 뒤 v1 조건으로 다시 거름
    del lines, txt
    d = pd.read_csv(io.StringIO(head + '\n' + '\n'.join(keep)), dtype=str)
    cols = list(d.columns)
    c_t, c_adm, c_cell, c_pop = cols[1], cols[2], cols[3], cols[4]
    d = d[d[c_t].isin(['01', '02', '1', '2'])]
    pop = pd.to_numeric(d[c_pop].replace('*', '2'), errors='coerce').fillna(0.0)
    P = pd.DataFrame({'cell': d[c_cell].values, 'adm8': d[c_adm].values, 'hour': d[c_t].values, 'pop': pop.values})
    n_hours = P.hour.nunique()
    P = P.groupby(['cell', 'adm8'], as_index=False)['pop'].mean()       # 01 및 02시 평균
    return day, P, {'rows': int(len(d)), 'hours': int(n_hours), 'pop': float(P['pop'].sum())}


def build(days_by_type, per_day):
    """종류별 밤 평균(없는 짝 = 0) → v1과 같은 열의 표"""
    parts = {}
    for t, days in days_by_type.items():
        if days:
            parts[t] = pd.concat([per_day[d] for d in days]).groupby(['cell', 'adm8'])['pop'].sum() / len(days)
        else:
            parts[t] = pd.Series(dtype=float)
    C = pd.concat([parts['he'].rename('pop_he'), parts['wd'].rename('pop_wd')], axis=1).fillna(0.0).reset_index()
    # 행 순서는 v1과 같은 방식(휴일 전날 짝 정렬 + 평일에만 있는 짝을 뒤에): pop_points의 같은 격자 짝 순서가 v1과 같은 규칙이 되게
    ok = C.cell.str.match(r'^다사\d{8}$')
    print('  격자 번호 형식 맞음', int(ok.sum()), '/', len(C), '예외 예:', C.cell[~ok].head(3).tolist(), flush=True)
    C = C[ok].reset_index(drop=True)
    C['x'] = 900000.0 + C.cell.str[2:6].astype(int) * 10 + 125.0
    C['y'] = 1900000.0 + C.cell.str[6:10].astype(int) * 10 + 125.0
    from pyproj import Transformer
    tr = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)
    C['lon'], C['lat'] = tr.transform(C.x.values, C.y.values)
    return C[['cell', 'adm8', 'pop_he', 'pop_wd', 'x', 'y', 'lon', 'lat']]


def write_parquet(C, path, meta):
    import pyarrow as pa, pyarrow.parquet as pq
    t = pa.Table.from_pandas(C, preserve_index=None)
    md = dict(t.schema.metadata or {})
    md[b'olbaemi'] = json.dumps(meta, ensure_ascii=False).encode('utf-8')
    pq.write_table(t.replace_schema_metadata(md), path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--variant', default='all')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--overwrite', action='store_true')
    a = ap.parse_args()
    t0 = time.time()
    names = list(VARIANTS) if a.variant == 'all' else a.variant.split(',')
    hol = holidays()
    plan = {}                                                            # 판 → {'he': [자료 날짜], 'wd': [...]} + 밤 목록
    chk = [n for n in names if n.startswith('v1chk')]
    if chk and len(names) > 1:
        sys.exit('[멈춤] v1chk, v1chk_m 은 따로 돌림')
    if chk:                                                              # v1chk = v1처럼 하루 zip, v1chk_m = 같은 날을 달 묶음에서(자료가 바뀌었는지)
        plan[chk[0]] = {'he': list(V1_DAYS['he']), 'wd': list(V1_DAYS['wd']), 'nights': []}
    for v in [n for n in names if not n.startswith('v1chk')]:
        s, e, _ = VARIANTS[v]
        out = os.path.join(DST, f'pop250_night_{v}.parquet')
        if os.path.exists(out) and not a.overwrite:
            sys.exit(f'[멈춤] {out} 이 이미 있음(덮으려면 --overwrite)')
        nights = pd.date_range(s, e, freq='D')
        rows = [(n.date(), night_type(n.date(), hol), (n + pd.Timedelta(days=1)).strftime('%Y%m%d')) for n in nights]
        plan[v] = {'he': [r[2] for r in rows if r[1] == 'he'], 'wd': [r[2] for r in rows if r[1] == 'wd'], 'nights': rows}
    need = sorted({d for p in plan.values() for t in ('he', 'wd') for d in p[t]})
    jobs, missing = [], []
    for d in need:
        loc = locate(d, daily_first=(names == ['v1chk']))
        (jobs.append((d,) + loc) if loc else missing.append(d))
    print(f'판 {names}, 필요한 자료 날짜 {len(need)}개, 찾음 {len(jobs)}, 없음 {len(missing)} {missing[:10]}, 일꾼 {a.workers}', flush=True)
    per_day, info = {}, {}
    with ProcessPoolExecutor(max_workers=max(1, min(4, a.workers))) as ex:
        for k, (day, P, inf) in enumerate(ex.map(read_day, jobs, chunksize=1)):
            per_day[day] = P; info[day] = inf
            if (k + 1) % 20 == 0 or k + 1 == len(jobs):
                print(f'  읽음 {k + 1}/{len(jobs)} ({time.time() - t0:.0f}s) {day} 줄 {inf["rows"]} 시각 {inf["hours"]} 합 {inf["pop"] / 1e4:.1f}만', flush=True)
    bad = [d for d, i in info.items() if i['hours'] < 2]
    if bad:
        print('  [주의] 01, 02시 중 한 시각만 있는 날:', bad, flush=True)
    for v, p in plan.items():
        days = {t: [d for d in p[t] if d in per_day] for t in ('he', 'wd')}
        print(f'== {v}: 휴일 전날 {len(days["he"])}밤, 평일 {len(days["wd"])}밤 (빠진 자료 {len(p["he"]) + len(p["wd"]) - len(days["he"]) - len(days["wd"])})', flush=True)
        C = build(days, per_day)
        print(f'  격자 행 {len(C)}, 격자 {C.cell.nunique()}, 밤 인구 합(만 명): 휴일 전날 {C.pop_he.sum() / 1e4:.1f}, 평일 {C.pop_wd.sum() / 1e4:.1f}', flush=True)
        if v.startswith('v1chk'):
            V1 = pd.read_parquet(os.path.join(DST, 'pop250_night.parquet'))
            k = ['cell', 'adm8']
            M = V1.merge(C, on=k, how='outer', suffixes=('_v1', '_re'), indicator=True)
            both = M[M._merge == 'both']
            print('  v1 회귀: 행 v1', len(V1), '| 다시 셈', len(C), '| 짝 같음', len(both), '| v1에만', int((M._merge == 'left_only').sum()),
                  '| 다시 셈에만', int((M._merge == 'right_only').sum()), flush=True)
            for c in ('pop_he', 'pop_wd', 'x', 'y', 'lon', 'lat'):
                print(f'    {c}: 최대 차 {float((both[c + "_v1"] - both[c + "_re"]).abs().max()):.3g}', flush=True)
            print('    행 순서까지 v1과 같음:', bool(len(V1) == len(C) and (V1[k].values == C[k].values).all()), '| 열 이름, 형식 같음:', list(V1.dtypes.astype(str).items()) == list(C.dtypes.astype(str).items()), flush=True)
            continue
        if v == 'v2' and os.path.exists(OD_NIGHTS):                     # 밤 종류를 생활이동 OD와 대조
            od = pd.read_csv(OD_NIGHTS, dtype=str, encoding='utf-8-sig', usecols=['night', 'night_type']).drop_duplicates()
            od = od[(od.night >= '20260801') & (od.night <= '20261030')]
            mine = {n.strftime('%Y%m%d'): ('휴일전날' if t == 'he' else '평일') for n, t, _ in p['nights']}
            diff = [(n, t, mine.get(n)) for n, t in zip(od.night, od.night_type) if mine.get(n) != t]
            print(f'  생활이동 OD 밤 종류와 대조: OD 밤 {len(od)} (평일 {int((od.night_type == "평일").sum())}, 휴일전날 {int((od.night_type == "휴일전날").sum())}), 다른 밤 {len(diff)} {diff[:5]}', flush=True)
        out = os.path.join(DST, f'pop250_night_{v}.parquet')
        meta = {'source': SOURCE, 'made': time.strftime('%Y-%m-%d %H:%M'), 'by': 'scripts/rr/pop250_prep_v2.py', 'variant': v,
                'period': VARIANTS[v][2], 'nights_he': len(days['he']), 'nights_wd': len(days['wd']),
                'rule': '밤 n 값 = 날짜 n+1의 01, 02시 평균, 다음 날이 토, 일 또는 공휴일이면 휴일 전날, * = 2명, 자료에 없는 짝 = 0'}
        write_parquet(C, out, meta)
        L = pd.DataFrame([{'night': n.strftime('%Y-%m-%d'), 'type': '휴일전날' if t == 'he' else '평일', 'data_day': d,
                           'has_data': d in per_day, 'pop_sum_10k': round(info[d]['pop'] / 1e4, 2) if d in info else None} for n, t, d in p['nights']])
        L.to_csv(out.replace('.parquet', '_밤목록.csv'), index=False, encoding='utf-8-sig')
        print('  저장', out, '|', os.path.getsize(out) // 1024, 'KB', flush=True)
    print(f'끝 {time.time() - t0:.0f}s, {SOURCE}', flush=True)


if __name__ == '__main__':
    main()
