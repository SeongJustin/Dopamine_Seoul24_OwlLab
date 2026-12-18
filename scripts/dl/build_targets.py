# -*- coding: utf-8 -*-
"""딥러닝 대상(정답)과 과거값 표 만들기: TOPIS 2022-01 ~ 2026-11
읽는 것: 01_원천데이터의 TOPIS 월별 zip(주 단위 CSV 여러 개가 들어 있음)과 주간 zip
  승차 OA-21219 및 운행횟수 OA-21220 → N버스 정류소(14개 시내 N노선의 정류소 전부)를 지나는 '모든 노선' 줄
      (N버스 자체가 대상이고, 같은 정류소 다른 노선 이용은 그 정류소 주변 활동을 나타내는 변수)
  구간 재차 OA-21218 및 구간 운행시간 OA-21217 → N노선 14개 줄만
같은 주(CSV 이름이 같은 것)가 두 zip에 있으면 한 번만 읽고, 한 CSV 안의 똑같은 줄은 뺌.
쓰는 것: 02_가공데이터/딥러닝/대상/<승차|운행|재차|구간시간>/<주 이름>.parquet (원본 열 이름 그대로, 시간 칸은 float32)
        + 만들기_기록.txt (파일마다 읽은 줄 및 남긴 줄)
최근 30일 API 파일(<OA-ID>_API_최근30일_*_전체.csv.gz)은 받기가 끝난 뒤 add_api_targets.py가 따로 붙임(같은 열 이름으로 바꿔서).
사용: python3 build_targets.py [--only 승차,운행,...]   (1시간 안팎)
"""
import glob, io, json, os, re, sys, time, zipfile
import numpy as np, pandas as pd

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RAW = os.path.join(BASE, '01_원천데이터')
OUT = os.path.join(BASE, '02_가공데이터', '딥러닝', os.environ.get('DL_TG', '대상'))   # DL_TG로 대상표 폴더를 바꿈
LOG = os.path.join(OUT, '만들기_기록.txt')
ROUTES = os.path.join(BASE, '02_가공데이터', '2단계_최적화', 'routes.json')
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30',
        '100100592': 'N16', '100100593': 'N13', '100100610': 'N15', '104000011': 'N31', '111000016': 'N75',
        '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}
SETS = {  # 이름: (폴더, zip 앞부분, 거르는 열, 거르는 방법)
    '승차': ('승차인원_TOPIS', 'OA-21219_tpss_sta_route_hpasngr_', '정류장_ID', 'stops'),
    '운행': ('운행횟수_TOPIS', 'OA-21220_tpss_sta_route_hturn_', '정류장_ID', 'stops'),
    '재차': ('구간승객수_TOPIS', 'OA-21218_tpss_a18route_section_', '노선_ID', 'routes'),
    '구간시간': ('구간운행시간_TOPIS', 'OA-21217_tpss_route_section_speedh_', '노선_ID', 'routes'),
}
ID_COLS = {'기준_날짜', '노선_ID', '정류장_ID', '출발_정류장_ID', '도착_정류장_ID'}


def log(s):
    line = f'{time.strftime("%H:%M:%S")} {s}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def n_stops():
    R = json.load(open(ROUTES, encoding='utf-8'))
    return {s['id'] for r in R.values() for s in r['stops']}


def sibling_header(z, info, col, ncol):
    """같은 zip 안 다른 CSV의 헤더 행 중 col이 있고 열 수가 같은 것(깨진 헤더 행 대신 씀)"""
    for o in z.infolist():
        if o.filename == info.filename or not o.filename.lower().endswith('.csv'):
            continue
        with z.open(o) as fh:
            h = fh.read(4000).decode('cp949', errors='replace').splitlines()[0]
        cols = [c.lstrip('﻿?').strip('"').strip() for c in h.split(',')]
        if col in cols and len(cols) == ncol:
            return cols
    return None


def read_member(z, info, key, col, keep):
    """2022~2023 원자료의 세 가지 꼴을 다룸
      ① 헤더 행 글자가 '?'로 깨짐 → 같은 zip 다른 파일 헤더 행(열 수가 같은 것)으로 바꿈. 다만 파일이 같은 zip 다른 파일 크기 중앙값의 절반보다 작으면
         잘린 내보내기로 보고 건너뜀(운행 2023.01.02-01.08: 9MB, 1월 8일 하루뿐, 보통은 78MB)
      ② 줄 끝에 열이 더 붙음(구간시간 2022-04-05~: 헤더 행 31열, 줄 33열, 뒤 두 칸은 날짜) → 앞 열만 씀(헤더 행 열 수로 자름)
      ③ 두 줄이 붙음(재차 2022-06: 30열 → 59열) → ②와 같이 앞 열만 씀(붙은 뒷줄 하나는 잃음)
    ②③은 C 파서가 멈추면 그 파일만 python 파서로 다시 읽음"""
    try:
        parts, n_in = _scan(z, info, col, keep)
    except pd.errors.ParserError as e:
        ncol = _header_ncol(z, info)
        cnt = {'cut': 0, 'drop': 0}

        def fix(bad):
            if len(bad) > ncol:
                cnt['cut'] += 1
                return bad[:ncol]
            cnt['drop'] += 1
            return None
        try:
            parts, n_in = _scan(z, info, col, keep, engine='python', on_bad_lines=fix)
            how = 'python 파서'
        except Exception:                                              # ④ 따옴표까지 깨진 줄(재차 2022.10.24-10.30: 잘린 첫 내보내기 뒤에 다시 내보낸 내용이 한 줄로 붙음)
            cnt = {'cut': 0, 'drop': 0}
            parts, n_in = _scan(z, info, col, keep, raw_fix=(ncol, cnt))
            how = '줄 거르기(앞 열이 모두 "…" 꼴인 줄만)'
        print(f'  [경고] {info.filename}: {how}로 다시 읽음, 열이 {ncol}개보다 많은 줄 {cnt["cut"]:,}개는 앞 {ncol}열만 씀, 버린 줄 {cnt["drop"]:,}개 (첫 오류: {str(e)[:70].strip()})', flush=True)
    if not parts:
        return None, n_in
    return _finish(parts), n_in


def _header_ncol(z, info):
    with z.open(info) as fh:
        h = fh.read(4000).decode('cp949', errors='replace').splitlines()[0]
    return len(h.split(','))


_QF = re.compile(r'^"[^"]*"$|^$')


def _clean_text(text, ncol, cnt):
    """헤더 행은 그대로, 나머지 줄은 앞 ncol열이 모두 '"…"' 또는 빈칸인 줄만 남김(넘는 열은 자름)"""
    lines = text.split('\n')
    out = [lines[0].rstrip('\r')]
    for ln in lines[1:]:
        ln = ln.rstrip('\r')
        if not ln:
            continue
        f = ln.split(',')
        if len(f) >= ncol and all(_QF.match(x) for x in f[:ncol]):
            if len(f) > ncol:
                cnt['cut'] += 1
            out.append(','.join(f[:ncol]))
        else:
            cnt['drop'] += 1
    return '\n'.join(out) + '\n'


def _scan(z, info, col, keep, raw_fix=None, **kw):
    parts, n_in = [], 0
    with z.open(info) as fh:
        if raw_fix is None:
            tx = io.TextIOWrapper(fh, encoding='cp949', errors='replace', newline='')
        else:
            tx = io.StringIO(_clean_text(fh.read().decode('cp949', errors='replace'), *raw_fix))
        for ch in pd.read_csv(tx, dtype=str, chunksize=400_000, **kw):
            # 2022~2023 일부 CSV는 맨 앞에 깨진 BOM('?')이 있어 첫 열 이름이 '?"기준_날짜"'가 됨 → 열 이름 다듬기
            ch.columns = [c.lstrip('﻿?').strip('"').strip() for c in ch.columns]
            if col not in ch.columns:                                   # ① 헤더 행이 깨짐
                ref = sibling_header(z, info, col, len(ch.columns))
                if ref is None:
                    raise KeyError(f'{info.filename}: {col} 열 없음, 같은 꼴의 다른 머리줄도 없음 ({list(ch.columns)[:4]})')
                sizes = [o.file_size for o in z.infolist() if o.filename != info.filename and o.filename.lower().endswith('.csv')]
                med = float(np.median(sizes)) if sizes else 0.0
                if info.file_size < 0.5 * med:
                    if n_in == 0:
                        print(f'  [경고] {info.filename}({info.file_size / 1e6:.0f}MB, 같은 zip 중앙값 {med / 1e6:.0f}MB): 머리줄이 깨지고 크기도 작음 → 잘린 내보내기로 보고 건너뜀(그 밤은 빈 밤)', flush=True)
                    return None, 0
                if n_in == 0:
                    print(f'  [경고] {info.filename}({info.file_size / 1e6:.0f}MB, 같은 zip 중앙값 {med / 1e6:.0f}MB): 머리줄이 깨짐 → 같은 zip 다른 파일의 열 이름 {len(ref)}개로 바꿈', flush=True)
                ch.columns = ref
            n_in += len(ch)
            ch = ch[ch[col].isin(keep)]
            if len(ch):
                parts.append(ch)
    return parts, n_in


def _finish(parts):
    df = pd.concat(parts, ignore_index=True).drop_duplicates()
    for c in df.columns:
        if c in ID_COLS:
            continue
        v = pd.to_numeric(df[c], errors='coerce')
        df[c] = v.astype('int16') if c == '정류장_순서' and v.notna().all() and v.max() < 32000 else v.astype('float32')
    return df


def main():
    os.makedirs(OUT, exist_ok=True)
    only = None
    if '--only' in sys.argv:
        only = set(sys.argv[sys.argv.index('--only') + 1].split(','))
    stops = n_stops()
    log(f'=== 딥러닝 대상 표 만들기, N버스 정류소 {len(stops):,}곳, N노선 {len(CITY)}개 ===')
    for key, (folder, pre, col, how) in SETS.items():
        if only and key not in only:
            continue
        keep = stops if how == 'stops' else set(CITY)
        od = os.path.join(OUT, key)
        os.makedirs(od, exist_ok=True)
        done = {os.path.splitext(f)[0] for f in os.listdir(od) if f.endswith('.parquet')}
        zips = sorted(glob.glob(os.path.join(RAW, folder, f'{pre}*.zip')))
        t0, rows_in, rows_out, weeks, skipped = time.time(), 0, 0, 0, 0
        for zp in zips:
            try:
                z = zipfile.ZipFile(zp)
            except zipfile.BadZipFile:
                log(f'  [{key}] zip을 열 수 없음(건너뜀): {os.path.basename(zp)}')
                continue
            for info in z.infolist():
                if not info.filename.lower().endswith('.csv'):
                    continue
                stem = os.path.splitext(os.path.basename(info.filename))[0]
                if stem in done:
                    skipped += 1
                    continue
                df, n_in = read_member(z, info, key, col, keep)
                rows_in += n_in
                if df is not None:
                    df.to_parquet(os.path.join(od, stem + '.parquet'), index=False)
                    rows_out += len(df)
                done.add(stem)
                weeks += 1
            log(f'  [{key}] {os.path.basename(zp)} 끝, 지금까지 주 {weeks}개, 읽은 줄 {rows_in:,} → 남긴 줄 {rows_out:,} ({time.time() - t0:.0f}초)')
        log(f'[{key}] 끝: 새로 만든 주 {weeks}개(이미 있던 주 {skipped}개 건너뜀), 남긴 줄 {rows_out:,}, {time.time() - t0:.0f}초')
    log('=== 끝 ===')
    with open(os.path.join(OUT, '_끝.json'), 'w', encoding='utf-8') as f:   # 네 자료를 끝까지 다 만들었다는 표시
        json.dump({'끝': time.strftime('%Y-%m-%d %H:%M:%S'), '주 파일 수': {k: len([x for x in os.listdir(os.path.join(OUT, k)) if x.endswith('.parquet')]) for k in SETS}}, f, ensure_ascii=False)


if __name__ == '__main__':
    main()
