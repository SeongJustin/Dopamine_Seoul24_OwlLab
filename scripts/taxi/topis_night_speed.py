# -*- coding: utf-8 -*-
"""택시 주행 시간과 요금 예측용 자료

TOPIS 차량통행속도 월별 엑셀(서비스링크 × 날 × 24시간, 01_원천데이터/도로속도_TOPIS/TOPIS_차량통행속도_YYYYMM.xlsx)을
(링크, 날) 한 줄(24시간 열)의 parquet로 바꿈. 읽는 방식은 scripts/dl/build_road.py와 같음
(시간 열은 끝나는 시각 표기: 2024-03~ '~01시'…'~24시', 2023-11~2024-02 '01시'…'24시' → '01'이 0시대 = h00).

출력: 02_가공데이터/택시_따릉이/topis_speed/
  speed_YYYYMM.parquet  열: date(int32 YYYYMMDD), link(int64), h00…h23(float32 km/h, 없으면 NaN)
  links_YYYYMM.parquet  링크별 고정 속성(도로명, 방향, 거리, 차선수, 기능유형 등, 그 달 처음 나온 값)
  _DONE.txt             파일별 줄 수, 링크 수, 밤 시간 결측 비율, 겹친 (날, 링크) 수
이미 만든 달은 건너뜀(--force면 다시). CPU 한 프로세스만 씀.
사용: python topis_night_speed.py [--months 202609,202610] [--force]
"""
import glob, os, re, sys, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
RAW = os.path.join(BASE, '01_원천데이터', '도로속도_TOPIS')
OUT = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'topis_speed')
NIGHT = [21, 22, 23, 0, 1, 2, 3, 4, 5]


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def hour_cols(head):
    for fmt in ('~{:02d}시', '{:02d}시'):
        cs = [fmt.format(h) for h in range(1, 25)]
        if all(c in head for c in cs):
            return [head.index(c) for c in cs]
    raise ValueError(f'시간 열을 못 찾음: {head[:16]}')


def _write(df, path):
    tmp = path + '.tmp'
    df.to_parquet(tmp, index=False)
    os.replace(tmp, path)


def one(f, force):
    import openpyxl
    ym = re.search(r'(\d{6})\.xlsx$', f).group(1)
    out = os.path.join(OUT, f'speed_{ym}.parquet')
    if os.path.exists(out) and not force:
        log(f'{ym} 이미 있음: 건너뜀')
        return None
    t0 = time.time()
    wb = openpyxl.load_workbook(f, read_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    head = [str(x).strip() if x is not None else '' for x in next(rows)]
    ci_d, ci_l = head.index('일자'), head.index('링크아이디')
    hi = hour_cols(head)
    st_idx = [k for k, c in enumerate(head) if c and k not in hi and c not in ('일자', '요일', '링크아이디')]
    recs, stat = [], {}
    for r in rows:
        if r[ci_l] is None or r[ci_d] is None:
            continue
        lid = int(r[ci_l])
        recs.append((int(r[ci_d]), lid, *[r[k] for k in hi]))
        if lid not in stat:
            stat[lid] = [None if r[k] is None else str(r[k]).strip() for k in st_idx]
    wb.close()
    hc = [f'h{h:02d}' for h in range(24)]
    df = pd.DataFrame(recs, columns=['date', 'link'] + hc)
    for c in hc:
        df[c] = pd.to_numeric(df[c], errors='coerce').astype('float32')
    df['date'] = df['date'].astype('int32')
    df['link'] = df['link'].astype('int64')
    dup = int(df.duplicated(['date', 'link']).sum())
    df = df.sort_values(['link', 'date']).reset_index(drop=True)
    _write(df, out)
    S = pd.DataFrame([[k] + v for k, v in stat.items()], columns=['link'] + [head[k] for k in st_idx])
    S['ym'] = ym
    _write(S, os.path.join(OUT, f'links_{ym}.parquet'))
    miss = float(df[[f'h{h:02d}' for h in NIGHT]].isna().to_numpy().mean())
    line = (f'{ym}: 줄 {len(df):,}, 링크 {df.link.nunique():,}, 날 {df.date.nunique()}, 겹친 (날, 링크) {dup}, '
            f'밤(21~05시) 결측 비율 {miss:.4f}, 0시 속도 중앙값 {np.nanmedian(df.h00):.1f}km/h, {time.time() - t0:.0f}초')
    log(line)
    return line


def main():
    os.makedirs(OUT, exist_ok=True)
    files = sorted(glob.glob(os.path.join(RAW, 'TOPIS_차량통행속도_*.xlsx')))
    if '--months' in sys.argv:
        ms = sys.argv[sys.argv.index('--months') + 1].split(',')
        files = [f for f in files if any(m in os.path.basename(f) for m in ms)]
    force = '--force' in sys.argv
    log(f'파일 {len(files)}개 → {OUT}')
    lines = []
    for f in files:
        try:
            r = one(f, force)
            if r:
                lines.append(r)
        except Exception as e:      # 한 달이 깨져도 나머지는 계속
            lines.append(f'{os.path.basename(f)}: 실패 {e!r}')
            log(lines[-1])
    with open(os.path.join(OUT, '_DONE.txt'), 'a', encoding='utf-8') as fh:
        fh.write(f'=== {time.strftime("%Y-%m-%d %H:%M")} ===\n' + '\n'.join(lines) + '\n')
    log('끝')


if __name__ == '__main__':
    main()
