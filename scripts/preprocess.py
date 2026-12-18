# -*- coding: utf-8 -*-
"""
서울 N버스 운행 최적화 - 월별 원천데이터 점검 및 전처리

실행:  python scripts/preprocess.py "<프로젝트 폴더>"

입력 (01_원천데이터, 하위폴더 포함, 파일명 중복 '(1)' 자동 제외)
  - (OA-1095_)버스노선별정류소정보 xlsx        : 심야노선 목록 및 노선ID (가장 최신 파일 사용)
  - YYYY년_버스노선별_정류장별_시간대별_승하차_인원_정보(MM월).csv : 전 월
  - tpss_route_section_speedh_YYYYMM.zip / _YYYY.MM.DD-MM.DD.zip    : 월별, 주별 전체

출력 (02_가공데이터)
  - night_ridership_monthly.csv  : 심야노선 × 정류장 × 시간대(21~05시) × 월  승차/하차 (월 합계, 일평균)
  - feeder_ridership_monthly.csv : 심야노선 정류장에서 21~01시 일반노선 하차/승차 (막차→N버스 연계 수요)
  - night_section_time_monthly.csv: 심야노선 구간 × 시간대(21~05시) × 월 × 요일유형  운행시간 통계(초)
  - (점검 리포트) 04_실행파일_메모/결과메모/00_데이터점검_리포트.txt
"""
import io
import os
import re
import sys
import time
import zipfile
import calendar
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime

import numpy as np
import pandas as pd

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), '..'))
RAW = os.path.join(ROOT, '01_원천데이터')
OUT = os.path.join(ROOT, '02_가공데이터')
NIGHT_RE = re.compile(r'^(N\d+|심야A\d+)$')
NIGHT_HOURS = [21, 22, 23, 0, 1, 2, 3, 4, 5]
FEEDER_HOURS = [21, 22, 23, 0, 1]
REPORT = []


def log(*a):
    s = ' '.join(str(x) for x in a)
    print(s, flush=True)
    REPORT.append(s)


def sniff(raw):
    for enc in ('utf-8-sig', 'cp949'):
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            pass
    return 'cp949'


def dedupe(paths):
    """'파일명 (1).csv' 같은 중복 다운로드 제거 (이름 정규화 + 크기 동일)."""
    seen, keep, dup = {}, [], []
    for p in sorted(paths, key=lambda x: (len(os.path.basename(x)), x)):
        key = (re.sub(r'\s*\(\d+\)(?=\.[^.]+$)', '', os.path.basename(p)), os.path.getsize(p))
        if key in seen:
            dup.append(p)
        else:
            seen[key] = p
            keep.append(p)
    return keep, dup


# ---- 노선 목록
def load_routes(files):
    files = sorted(files, key=lambda s: re.findall(r'\d{8}', os.path.basename(s)) or [''])
    p = files[-1]
    df = pd.read_excel(p, dtype=str)
    df = df[df['노선명'].astype(str).str.match(NIGHT_RE)]
    log(f'[노선] {os.path.basename(p)} → 심야노선 {df["노선명"].nunique()}개: {sorted(df["노선명"].unique())}')
    stops = df.rename(columns={'ROUTE_ID': 'route_id', '노선명': 'route', '순번': 'seq', 'NODE_ID': 'node_id',
                               'ARS_ID': 'ars', '정류소명': 'stop_name', 'X좌표': 'lon', 'Y좌표': 'lat'})
    stops['ars'] = stops['ars'].astype(str).str.zfill(5)
    return stops


# ---- 승하차
def hour_cols(cols):
    out = {}
    for c in cols:
        m = re.match(r'^\s*(\d{1,2})\s*시\s*(승차|하차)', str(c))
        if m:
            out[c] = (int(m.group(1)), m.group(2))
    return out


def do_ridership(files, n_ars):
    night_rows, feeder_rows = [], []
    for p in files:
        t = time.time()
        with open(p, 'rb') as f:
            enc = sniff(f.read(300000)[:299000])
        df = pd.read_csv(p, encoding=enc, dtype=str, low_memory=False)
        hc = hour_cols(df.columns)
        ym = df['사용년월'].iloc[0]
        days = calendar.monthrange(int(ym[:4]), int(ym[4:6]))[1]
        df['ars'] = df['버스정류장ARS번호'].astype(str).str.zfill(5)
        is_n = df['노선번호'].astype(str).str.match(NIGHT_RE)
        base = ['사용년월', '노선번호', '노선명', '표준버스정류장ID', 'ars', '역명']
        for sub, hours, bucket in ((df[is_n], NIGHT_HOURS, night_rows),
                                   (df[~is_n & df['ars'].isin(n_ars)], FEEDER_HOURS, feeder_rows)):
            cols = [c for c, (h, _) in hc.items() if h in hours]
            long = sub[base + cols].melt(id_vars=base, var_name='col', value_name='cnt')
            long['cnt'] = pd.to_numeric(long['cnt'], errors='coerce').fillna(0)
            long = long[long['cnt'] > 0]
            long['hour'] = long['col'].map(lambda c: hc[c][0])
            long['kind'] = long['col'].map(lambda c: '승차' if hc[c][1] == '승차' else '하차')
            piv = long.pivot_table(index=base + ['hour'], columns='kind', values='cnt', aggfunc='sum', fill_value=0).reset_index()
            for k in ('승차', '하차'):
                if k not in piv:
                    piv[k] = 0
            piv['일수'] = days
            piv['일평균승차'] = (piv['승차'] / days).round(2)
            piv['일평균하차'] = (piv['하차'] / days).round(2)
            bucket.append(piv)
        n_sum = sum(night_rows[-1]['승차']) if night_rows else 0
        log(f'[승하차] {ym}  {os.path.basename(p)}  enc={enc}  행={len(df):,}  심야노선 21~05시 승차 합계={int(n_sum):,} ({time.time()-t:.1f}s)')
    if night_rows:
        a = pd.concat(night_rows, ignore_index=True)
        a.rename(columns={'ars': 'ARS'}).to_csv(os.path.join(OUT, 'night_ridership_monthly.csv'), index=False, encoding='utf-8-sig')
        m = a.groupby(['사용년월', '노선번호'])['승차'].sum().unstack(fill_value=0)
        log('   월별 심야노선 승차(21~05시, 월합계):\n   ' + m.astype(int).to_string().replace('\n', '\n   '))
    if feeder_rows:
        f = pd.concat(feeder_rows, ignore_index=True)
        f = f.groupby(['사용년월', 'ars', 'hour', '일수']).agg(일반노선수=('노선번호', 'nunique'), 승차=('승차', 'sum'), 하차=('하차', 'sum')).reset_index()
        f['일평균승차'] = (f['승차'] / f['일수']).round(2)
        f['일평균하차'] = (f['하차'] / f['일수']).round(2)
        f.rename(columns={'ars': 'ARS'}).to_csv(os.path.join(OUT, 'feeder_ridership_monthly.csv'), index=False, encoding='utf-8-sig')


# ---- 구간 운행시간 (대용량, 병렬)
KEYS = ['기준_날짜', '노선_ID', '출발_정류장_ID', '도착_정류장_ID', '출발_정류장_순서', '도착_정류장_순서']
HCOLS = [f'운행시간_{h:02d}시' for h in NIGHT_HOURS]


def _map_cols(cols):
    """파일마다 다른 열 이름을 표준 이름에 대응시킴 (순서 열은 없을 수 있음)."""
    c2 = {c: str(c).replace(' ', '').replace('"', '') for c in cols}
    def pick(*conds):
        for c, s in c2.items():
            if all(k in s for k in conds):
                return c
        return None
    m = {'기준_날짜': pick('날짜') or pick('일자'), '노선_ID': pick('노선', 'ID') or pick('노선', '아이디'),
         '출발_정류장_ID': pick('출발', 'ID'), '도착_정류장_ID': pick('도착', 'ID'),
         '출발_정류장_순서': pick('출발', '순서') or pick('출발', '순번'), '도착_정류장_순서': pick('도착', '순서') or pick('도착', '순번')}
    hours = {}
    for c, s in c2.items():
        mm = re.search(r'(\d{1,2})시$', s)
        if mm and int(mm.group(1)) in NIGHT_HOURS:
            hours[c] = f'운행시간_{int(mm.group(1)):02d}시'
    return m, hours


def _tpss_one(path, route_ids):
    """zip 1개 → 심야노선 행만 추출. 파일별 열 차이 자동 처리, 실패해도 다른 파일은 계속."""
    t = time.time()
    parts, n_all, note = [], 0, ''
    try:
        z = zipfile.ZipFile(path)
        for m in z.namelist():
            if not m.lower().endswith('.csv'):
                continue
            with z.open(m) as fh:
                head = fh.read(300000)
            enc = sniff(head[:299000])
            cols = list(pd.read_csv(io.BytesIO(head), encoding=enc, dtype=str, nrows=0, encoding_errors='replace').columns)
            cmap, hmap = _map_cols(cols)
            if not cmap['노선_ID'] or not hmap:
                note = f'노선ID/시간대 열 없음: {cols[:12]}'
                continue
            use = [c for c in list(cmap.values()) + list(hmap) if c]
            missing = [k for k, v in cmap.items() if not v]
            if missing:
                note = f'없는 열 {missing} (구간은 정류장ID로 식별)'
            with z.open(m) as fh:
                for ch in pd.read_csv(io.TextIOWrapper(fh, encoding=enc, errors='replace'), dtype=str, usecols=use, chunksize=500_000):
                    n_all += len(ch)
                    ch = ch[ch[cmap['노선_ID']].astype(str).str.strip().isin(route_ids)]
                    if not len(ch):
                        continue
                    ch = ch.rename(columns={v: k for k, v in cmap.items() if v}).rename(columns=hmap)
                    for k in KEYS:
                        if k not in ch:
                            ch[k] = '-1'
                    for c in HCOLS:
                        ch[c] = pd.to_numeric(ch[c], errors='coerce').astype('float32') if c in ch else np.float32('nan')
                    parts.append(ch[KEYS + HCOLS])
    except Exception as e:  # 파일 하나 실패해도 전체는 계속
        note = f'오류: {type(e).__name__}: {e}'
    df = pd.concat(parts, ignore_index=True) if parts else None
    return path, df, n_all, time.time() - t, note


def do_tpss(files, route_ids, workers):
    out = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_tpss_one, p, route_ids): p for p in files}
        for f in as_completed(futs):
            p, df, n_all, sec, note = f.result()
            log(f'[구간운행시간] {os.path.basename(p)}  전체 {n_all:,}행 → 심야노선 {0 if df is None else len(df):,}행 ({sec:.0f}s) {note}')
            if df is not None:
                df['월간파일'] = bool(re.search(r'_\d{6}\.zip$', os.path.basename(p)))
                out.append(df)
    if not out:
        return
    a = pd.concat(out, ignore_index=True)
    n0 = len(a)
    a = a.sort_values('월간파일', ascending=False).drop_duplicates(KEYS)
    log(f'   월간, 주간 파일 중복 관측 제거: {n0:,} → {len(a):,}행')
    long = a[KEYS + HCOLS].melt(id_vars=KEYS, var_name='col', value_name='sec')
    long = long[long['sec'] > 0]
    long['hour'] = long['col'].str.extract(r'_(\d{2})시')[0].astype(int)
    d = pd.to_datetime(long['기준_날짜'], format='%Y%m%d')
    night = d - pd.to_timedelta((long['hour'] < 12).astype(int), unit='D')   # 00~05시는 전날 밤 운행
    dow = night.dt.dayofweek
    long['요일유형'] = dow.map(lambda x: '금요일밤' if x == 4 else ('토요일밤' if x == 5 else '평일밤(일~목)'))
    long['기간'] = night.dt.strftime('%Y%m')
    gk = ['기간', '노선_ID', '출발_정류장_순서', '도착_정류장_순서', '출발_정류장_ID', '도착_정류장_ID', 'hour']
    res = []
    for label, sub in [('전체', long)] + list(long.groupby('요일유형')):
        g = sub.groupby(gk)['sec']
        r = g.agg(관측일수='count', 평균초='mean', 중앙값초='median').reset_index()
        r['p85초'] = g.quantile(0.85).values
        r.insert(1, '요일유형', label)
        res.append(r)
    res = pd.concat(res, ignore_index=True)
    for c in ('평균초', '중앙값초', 'p85초'):
        res[c] = res[c].round(1)
    res.sort_values(['기간', '요일유형', '노선_ID', '출발_정류장_순서', 'hour']).to_csv(
        os.path.join(OUT, 'night_section_time_monthly.csv'), index=False, encoding='utf-8-sig')
    log(f'   저장: night_section_time_monthly.csv  ({len(res):,}행, 기간 {res["기간"].min()}~{res["기간"].max()})')
    cov = long.groupby('기간')['기준_날짜'].nunique()
    log('   기간별 관측 일수: ' + ', '.join(f'{k}:{v}' for k, v in cov.items()))


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    log(f'=== N버스 월별 원천데이터 점검, 전처리  {datetime.now():%Y-%m-%d %H:%M} ===')
    allf = [os.path.join(dp, f) for dp, _, fs in os.walk(RAW) for f in fs if not f.startswith('~$')]
    allf, dup = dedupe(allf)
    for p in dup:
        log(f'  (중복 제외) {os.path.basename(p)}')
    stops_f = [p for p in allf if '노선별정류소정보' in os.path.basename(p).replace(' ', '')]
    ride_f = [p for p in allf if '버스노선별' in os.path.basename(p) and '시간대별_승하차' in os.path.basename(p)]
    tpss_f = [p for p in allf if 'tpss_route_section' in os.path.basename(p) and p.endswith('.zip')]   # 'OA-21217_' 접두 허용
    log(f'파일: 노선정류소 {len(stops_f)} / 승하차 {len(ride_f)} / 구간운행시간 {len(tpss_f)}')
    if not stops_f:
        log('!! 서울시버스노선별정류소정보 xlsx가 필요합니다.')
        return
    stops = load_routes(stops_f)
    do_ridership(sorted(ride_f), set(stops['ars']))
    workers = max(1, min(6, (os.cpu_count() or 4) // 3))
    log(f'구간운행시간 병렬 처리: 프로세스 {workers}개')
    do_tpss(sorted(tpss_f), set(stops['route_id'].astype(str)), workers)
    log(f'=== 완료 ({(time.time()-t0)/60:.1f}분). 결과 폴더: {OUT} ===')
    os.makedirs(os.path.join(ROOT, '04_실행파일_메모', '결과메모'), exist_ok=True)
    with open(os.path.join(ROOT, '04_실행파일_메모', '결과메모', '00_데이터점검_리포트.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(REPORT))


if __name__ == '__main__':
    main()
