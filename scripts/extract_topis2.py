# -*- coding: utf-8 -*-
"""TOPIS 승차 인원(OA-21219) 및 구간별 승객 수(OA-21218)에서 심야 N버스 분석에 필요한 부분만 뽑습니다.
결과: 02_가공데이터/실측_TOPIS
 - 승차인원_N노선_정류장별.csv          : N버스 19개 노선의 날짜 및 정류장별 시간대 승차 인원
 - 구간재차_N노선_구간별.csv            : N버스 19개 노선의 날짜 및 구간별 시간대 재차인원합(그 구간을 지나간 승객 수)
 - 승차인원_N정류장_일반노선_야간.csv   : N버스 정류장에서 일반 노선 승차 인원 합(21~05시): 막차 전후 수요 비교용
같은 CSV가 월간 및 주간 zip에 겹쳐 있으면 한 번만 처리합니다. 진행 기록: 04_실행파일_메모/결과메모/TOPIS추출2_로그.txt
실행: python scripts/extract_topis2.py  (약 10~20분 걸림)
"""
import os, re, sys, time
from concurrent.futures import ProcessPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_topis as et   # 경로, N노선 목록, zip 읽기 및 멤버 중복 제거는 기존 추출과 같은 방식

OUT = et.OUT
LOG = os.path.join(et.BASE, '04_실행파일_메모', '결과메모', 'TOPIS추출2_로그.txt')
os.makedirs(os.path.dirname(LOG), exist_ok=True)
NIGHT = et.NIGHT


def log(s):
    line = f'{time.strftime("%H:%M:%S")} {s}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def job_board(zpath, member, nstops):
    import pandas as pd
    t0 = time.time()
    df = et.read_member(zpath, member)
    hcols = [c for c in df.columns if re.fullmatch(r'승차_승객_수_\d\d시', c)]
    for c in hcols + ['승차_승객_수']:
        df[c] = pd.to_numeric(df[c].replace('', '0'), errors='coerce').fillna(0).astype('int32')
    nrows = df[df['노선_ID'].isin(et.NROUTES)].copy()
    ncols = [f'승차_승객_수_{h}시' for h in NIGHT if f'승차_승객_수_{h}시' in df.columns]
    day = df[~df['노선_ID'].isin(et.NROUTES) & df['정류장_ID'].isin(nstops)]
    summ = day.groupby(['기준_날짜', '정류장_ID'])[ncols].sum().reset_index()
    summ = summ[summ[ncols].sum(axis=1) > 0]
    return 'board', member, nrows, summ, len(df), time.time() - t0


def job_load(zpath, member):
    import pandas as pd
    t0 = time.time()
    df = et.read_member(zpath, member)
    n_all = len(df)
    df = df[df['노선_ID'].isin(et.NROUTES)].copy()
    hcols = [c for c in df.columns if re.fullmatch(r'재차인원합_\d+시', c)]
    for c in hcols + ['재차인원합_일']:
        df[c] = pd.to_numeric(df[c].replace('', '0'), errors='coerce').fillna(0).astype('int32')
    return 'load', member, df, None, n_all, time.time() - t0


def main():
    import pandas as pd
    os.makedirs(OUT, exist_ok=True)
    open(LOG, 'w', encoding='utf-8').close()
    t_all = time.time()
    nstops = set(pd.read_csv(et.NSTOPS_CSV, dtype=str)['node_id'].dropna()) if os.path.exists(et.NSTOPS_CSV) else set()
    log(f'시작: N버스 정류장 {len(nstops):,}곳 기준, 작업자 {et.WORKERS}개')
    board = et.list_members(os.path.join(et.RAW, '승차인원_TOPIS'), r'^OA-21219_.*\.zip$', r'^tpss_sta_route_hpasngr_.*\.csv$')
    load = et.list_members(os.path.join(et.RAW, '구간승객수_TOPIS'), r'^OA-21218_.*\.zip$', r'^tpss_a18route_section_.*\.csv$')
    log(f'대상: 승차 인원 CSV {len(board)}개, 구간 승객 수 CSV {len(load)}개')
    parts = {'bn': [], 'bs': [], 'ln': []}
    done, total, errors = 0, len(board) + len(load), 0
    with ProcessPoolExecutor(max_workers=et.WORKERS) as ex:
        futs = [ex.submit(job_board, z, m, nstops) for z, m in board] + [ex.submit(job_load, z, m) for z, m in load]
        for f in as_completed(futs):
            done += 1
            try:
                kind, member, a, b, n, sec = f.result()
            except Exception as e:
                errors += 1
                log(f'  [오류] {type(e).__name__}: {e}')
                continue
            if kind == 'board':
                parts['bn'].append(a)
                parts['bs'].append(b)
            else:
                parts['ln'].append(a)
            if done % 10 == 0 or done == total:
                log(f'  {done}/{total} 처리 ({member}, {n:,}행, {sec:.0f}초)')

    def save(key, name, sort):
        if not parts[key]:
            log(f'  {name}: 자료 없음')
            return
        d = pd.concat(parts[key], ignore_index=True).drop_duplicates()
        if '정류장_순서' in d.columns:
            d['정류장_순서'] = pd.to_numeric(d['정류장_순서'], errors='coerce').astype('Int64')
        d = d.sort_values(sort)
        d.to_csv(os.path.join(OUT, name), index=False, encoding='utf-8-sig')
        log(f'  저장 {name}: {len(d):,}행, 날짜 {d["기준_날짜"].min()}~{d["기준_날짜"].max()} ({d["기준_날짜"].nunique()}일)')

    save('bn', '승차인원_N노선_정류장별.csv', ['기준_날짜', '노선_ID', '정류장_순서'])
    save('ln', '구간재차_N노선_구간별.csv', ['기준_날짜', '노선_ID', '정류장_순서'])
    save('bs', '승차인원_N정류장_일반노선_야간.csv', ['기준_날짜', '정류장_ID'])
    log(f'끝 ({(time.time() - t_all) / 60:.1f}분, 오류 {errors}개)')
    with open(os.path.join(os.path.dirname(LOG), 'TOPIS추출2_DONE.txt'), 'w', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + f' 오류 {errors}\n')


if __name__ == '__main__':
    try:
        import pandas  # noqa: F401
    except ImportError:
        print('pandas가 없습니다. 명령 프롬프트에서 "py -m pip install pandas" 후 다시 실행해 주세요.')
        sys.exit(1)
    main()
