# -*- coding: utf-8 -*-
"""TOPIS 실측 자료에서 심야 N버스 분석에 필요한 부분만 뽑아 02_가공데이터/실측_TOPIS 에 저장합니다.

 1) OA-21220 노선 및 정류장별 시간대 운행횟수 (월간 zip 안의 주간 CSV + 주간 zip)
    - 운행횟수_N노선_정류장별.csv       : N버스 19개 노선의 모든 날짜, 정류장 및 시간대 운행횟수
    - 운행횟수_전노선_야간요약.csv       : 모든 노선의 날짜별 21~05시 운행횟수(정류장 중 최대값): 막차 연계용
 2) OA-21221 정류장 간 환승 인원 및 평균 환승시간 (월간 zip 안의 일별 CSV + 일별 zip)
    - 환승_야간_N정류장관련.csv          : 21~05시 환승 중 하차 또는 승차 정류장이 N버스 정류장인 것
    - 환승_시간대별_전체합계.csv         : 날짜 및 시간대별 서울 전체 환승 인원 합계(비교 기준)

같은 CSV가 월간 및 주간 zip에 겹쳐 있으면 한 번만 처리합니다. 결과와 진행 기록: 04_실행파일_메모/결과메모/TOPIS추출_로그.txt
실행: python scripts/extract_topis.py  (약 10~20분 걸림)
"""
import io, os, re, sys, time, zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, '01_원천데이터')
OUT = os.path.join(BASE, '02_가공데이터', '실측_TOPIS')
NSTOPS_CSV = os.path.join(BASE, 'scripts', 'n_route_stops.csv')
LOG = os.path.join(BASE, '04_실행파일_메모', '결과메모', 'TOPIS추출_로그.txt')
MEMO = os.path.dirname(LOG)
os.makedirs(MEMO, exist_ok=True)
NROUTES = {'100100593', '100100610', '100100592', '100100586', '100100591', '104000011', '100100585', '117000002',
           '100100589', '100100588', '115000010', '111000017', '123000013', '111000016', '124000016', '115000009',
           '122000004', '122000006', '101000005'}
NIGHT = ['21', '22', '23', '00', '01', '02', '03', '04', '05']


def log(s):
    line = f'{time.strftime("%H:%M:%S")} {s}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def read_member(zpath, member, usecols=None):
    import pandas as pd
    with zipfile.ZipFile(zpath) as z:
        raw = z.read(member)
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return pd.read_csv(io.BytesIO(raw), dtype=str, encoding=enc, usecols=usecols, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f'인코딩을 알 수 없음: {member}')


def job_hturn(zpath, member):
    import pandas as pd
    t0 = time.time()
    df = read_member(zpath, member)
    hcols = [c for c in df.columns if re.fullmatch(r'버스운행횟수_\d\d시', c)]
    for c in hcols + ['버스운행횟수']:
        df[c] = pd.to_numeric(df[c].replace('', '0'), errors='coerce').fillna(0).astype('int32')
    nrows = df[df['노선_ID'].isin(NROUTES)].copy()
    night_cols = [f'버스운행횟수_{h}시' for h in NIGHT if f'버스운행횟수_{h}시' in df.columns]
    summ = df.groupby(['기준_날짜', '노선_ID'])[night_cols + ['버스운행횟수']].max().reset_index()
    return 'hturn', member, nrows, summ, len(df), time.time() - t0


def job_trnsf(zpath, member, nstops):
    import pandas as pd
    t0 = time.time()
    use = ['기준_날짜', '하차_정류장/역사_ID', '승차_정류장/역사_ID', '시간대', '환승_수_합', '환승_시간_평균']
    df = read_member(zpath, member, usecols=use)
    df['환승_수_합'] = pd.to_numeric(df['환승_수_합'], errors='coerce').fillna(0).astype('int32')
    df['환승_시간_평균'] = pd.to_numeric(df['환승_시간_평균'], errors='coerce')
    tot = df.groupby(['기준_날짜', '시간대'])['환승_수_합'].sum().reset_index()
    night = df[df['시간대'].isin(NIGHT)]
    keep = night[night['하차_정류장/역사_ID'].isin(nstops) | night['승차_정류장/역사_ID'].isin(nstops)].copy()
    return 'trnsf', member, keep, tot, len(df), time.time() - t0


def list_members(folder, zpat, mpat):
    """폴더 안 zip들의 CSV 멤버를 (zip, member)로: 같은 멤버 이름은 한 번만 (큰 zip이 먼저: 월간 우선)."""
    seen, out = set(), []
    zips = [os.path.join(folder, f) for f in os.listdir(folder) if re.search(zpat, f) and not re.search(r' \(\d+\)\.zip$', f)]
    zips.sort(key=lambda p: -os.path.getsize(p))
    for zp in zips:
        try:
            names = zipfile.ZipFile(zp).namelist()
        except zipfile.BadZipFile:
            log(f'  [건너뜀] 손상된 zip: {os.path.basename(zp)}')
            continue
        for m in names:
            b = os.path.basename(m)
            if re.search(mpat, b) and b not in seen:
                seen.add(b)
                out.append((zp, m))
    return sorted(out, key=lambda x: os.path.basename(x[1]))


def main():
    import pandas as pd
    os.makedirs(OUT, exist_ok=True)
    open(LOG, 'w', encoding='utf-8').close()
    if os.path.exists(os.path.join(MEMO, 'TOPIS추출_DONE.txt')):
        os.replace(os.path.join(MEMO, 'TOPIS추출_DONE.txt'), os.path.join(MEMO, 'TOPIS추출_DONE_이전.txt'))
    t_all = time.time()
    nstops = set()
    if os.path.exists(NSTOPS_CSV):
        nstops = set(pd.read_csv(NSTOPS_CSV, dtype=str)['node_id'].dropna())
    log(f'시작: N버스 정류장 {len(nstops):,}곳 기준, 작업자 {WORKERS}개')

    hturn = list_members(os.path.join(RAW, '운행횟수_TOPIS'), r'^OA-21220_.*\.zip$', r'^tpss_sta_route_hturn_.*\.csv$')
    trnsf = list_members(os.path.join(RAW, '환승실적_TOPIS'), r'^OA-21221_.*\.zip$', r'^kscc_dx_trnsf_path_sum_\d{8}\.csv$')
    log(f'대상: 운행횟수 CSV {len(hturn)}개, 환승 CSV {len(trnsf)}개')

    parts = {'hn': [], 'hs': [], 'tk': [], 'tt': []}
    done = 0
    total = len(hturn) + len(trnsf)
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futs = [ex.submit(job_hturn, z, m) for z, m in hturn] + [ex.submit(job_trnsf, z, m, nstops) for z, m in trnsf]
        for f in as_completed(futs):
            done += 1
            try:
                kind, member, a, b, n, sec = f.result()
            except Exception as e:
                log(f'  [오류] {type(e).__name__}: {e}')
                continue
            if kind == 'hturn':
                parts['hn'].append(a)
                parts['hs'].append(b)
            else:
                parts['tk'].append(a)
                parts['tt'].append(b)
            if done % 10 == 0 or done == total:
                log(f'  {done}/{total} 처리 ({os.path.basename(member)}, {n:,}행, {sec:.0f}초)')

    def save(key, name, sort):
        if not parts[key]:
            log(f'  {name}: 자료 없음')
            return
        d = pd.concat(parts[key], ignore_index=True)
        d = d.drop_duplicates().sort_values(sort)
        d.to_csv(os.path.join(OUT, name), index=False, encoding='utf-8-sig')
        log(f'  저장 {name}: {len(d):,}행, 날짜 {d["기준_날짜"].min()}~{d["기준_날짜"].max()} ({d["기준_날짜"].nunique()}일)')

    save('hn', '운행횟수_N노선_정류장별.csv', ['기준_날짜', '노선_ID', '정류장_순서'])
    save('hs', '운행횟수_전노선_야간요약.csv', ['기준_날짜', '노선_ID'])
    save('tk', '환승_야간_N정류장관련.csv', ['기준_날짜', '시간대', '하차_정류장/역사_ID'])
    save('tt', '환승_시간대별_전체합계.csv', ['기준_날짜', '시간대'])
    log(f'끝 ({(time.time() - t_all) / 60:.1f}분)')
    with open(os.path.join(MEMO, 'TOPIS추출_DONE.txt'), 'w', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + '\n')


WORKERS = max(2, min(12, (os.cpu_count() or 4) - 2))

if __name__ == '__main__':
    try:
        import pandas  # noqa: F401
    except ImportError:
        print('pandas가 없습니다. 명령 프롬프트에서 "py -m pip install pandas" 후 다시 실행해 주세요.')
        sys.exit(1)
    main()
