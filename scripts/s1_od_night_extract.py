# -*- coding: utf-8 -*-
"""생활이동 출도착 OD(OA-22657) 밤 시간대 추출 → 월별 요약.

01_원천데이터/생활이동_OD/OA-22657_..._YYYYMMDD.zip (하루 1개, 안의 csv 약 500MB, cp949)에서
출발 시각 21~05시이고 출발이나 도착이 서울(행정동 코드 11로 시작)인 이동만 골라 '밤' 단위로 묶는다.
  - 밤 날짜: 21~23시는 그날, 00~05시는 전날 밤으로 본다 (예: 토 02시 이동 → 금요일 밤)
  - 밤 유형: 다음 날이 토, 일 또는 공휴일이면 '휴일전날', 아니면 '평일'
  - 수단 묶음: 대중교통(4, 5 및 6) / 차량(8) / 도보(7) / 기타(1, 2, 3 및 9)

출력: 02_가공데이터/생활이동_OD_심야/v3/   (01~04시를 01 / 02-03 / 04로 나눔. 01~04시를 한 칸으로 묶은 자료는 v2/: s1_gap_metrics.py가 v3가 없을 때 씀)
  월별/od_night_YYYYMM.csv.gz   night_type,o,d,hour,grp,tt,cnt,dist_m,time_min (cnt는 그 달 같은 유형 밤들의 합)
                                서울 안 이동만, hour는 21-22 / 23 / 00 / 01 / 02-03 / 04 / 05 묶음(01시엔 시내버스가 아직 있고 04시엔 첫차),
                                tt는 이동시간 묶음 60분이하 / 60~120분 / 120분초과 (4시간 넘는 '이동'을 걸러 볼 수 있게)
  월별/meta_YYYYMM.csv           밤 유형별 밤 수(평균 낼 때 나눔), 빠진 날, 뺀 밤
  밤별요약.csv                   밤 날짜, 시각 및 수단(원래 코드)별 합계: 계절 및 요일 변동 보기용
  ※ 달의 마지막 밤은 다음 달 1일 파일(00~05시)이 없으면 통째로 뺀다(반쪽 밤이 평균을 낮추지 않게).
결과 메모: 04_실행파일_메모/결과메모/1단계_생활이동OD_심야추출_결과.txt

한 달씩 처리하며 이미 만든 달은 건너뛴다(중간에 꺼도 다시 실행하면 이어서 함).
사용: python s1_od_night_extract.py [--workers 6] [--months 202411,202412]
수단 코드(move_trans): 1 항공, 2 기차, 3 고속버스, 4~6 버스와 지하철, 7 도보, 8 차량, 9 기타
  ※ 4, 5, 6을 광역버스, 일반버스 및 지하철로 나누지 않고 '대중교통'으로 묶는다.
"""
import argparse, csv, datetime as dt, gzip, io, os, sys, time, zipfile
from array import array
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
SRC = os.path.join(P, '01_원천데이터', '생활이동_OD')
CAL = os.path.join(P, '01_원천데이터', '달력_특일')
OUT = os.environ.get('S1_OUT') or os.path.join(P, '02_가공데이터', '생활이동_OD_심야', 'v3')   # S1_OUT: 시험용 출력 폴더
MON = os.path.join(OUT, '월별')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
EVE, LATE = ('21', '22', '23'), ('00', '01', '02', '03', '04', '05')
GRP = {'4': 'T', '5': 'T', '6': 'T', '8': 'C', '7': 'W'}      # T 대중교통, C 차량, W 도보, 나머지 O
COLS = ('o_admdong_cd', 'd_admdong_cd', 'st_time_cd', 'move_trans', 'move_dist', 'move_time', 'cnt')
FIRST, LAST = dt.date(2024, 11, 1), dt.date(2026, 10, 31)
# 동-동 묶음은 서울 안 이동만, 시간은 7개 묶음으로 (한 달 묶음이 메모리에 들어가도록)
BANDS = ('21-22', '23', '00', '01', '02-03', '04', '05')
BAND = {'21': 0, '22': 0, '23': 1, '00': 2, '01': 3, '02': 4, '03': 4, '04': 5, '05': 6}
NB = len(BANDS)
NTS = ('평일', '휴일전날')
GRPS = ('T', 'C', 'W', 'O')
TTS = ('60분이하', '60~120분', '120분초과')
E8, E16 = 10 ** 8, 10 ** 16


def tt_band(minutes):
    return 0 if minutes <= 60 else (1 if minutes <= 120 else 2)


def holidays():
    hs = set()
    for f in os.listdir(CAL):
        if f.endswith('.csv'):
            with open(os.path.join(CAL, f), encoding='utf-8-sig') as fh:
                for r in csv.DictReader(fh):
                    if r.get('isHoliday') == 'Y':
                        hs.add(r['locdate'])
    return hs


def night_type(night, hs):
    nxt = night + dt.timedelta(days=1)
    return '휴일전날' if nxt.weekday() >= 5 or nxt.strftime('%Y%m%d') in hs else '평일'


def zip_of(day):
    p = os.path.join(SRC, f'OA-22657_수도권생활이동_출도착행정동수단_{day:%Y%m%d}.zip')
    return p if os.path.exists(p) else None


def scan(path, hours, night_of, agg, sums, hs):
    """path 파일에서 hours에 속한 행을 읽어 agg 및 sums에 더한다. night_of(hour)->밤 날짜"""
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith('.csv')][0]
        with z.open(name) as fh:
            rd = csv.reader(io.TextIOWrapper(fh, encoding='cp949', errors='replace', newline=''))
            hdr = next(rd)
            io_, id_, ist, imt, idi, iti, icn = (hdr.index(c) for c in COLS)
            hours = set(hours)
            cache = {}
            for row in rd:
                st = row[ist]
                if st not in hours:
                    continue
                o, d = row[io_], row[id_]
                so, sd = o.startswith('11'), d.startswith('11')
                if not (so or sd):
                    continue
                try:
                    c = float(row[icn])
                except ValueError:
                    continue
                if st not in cache:
                    nd = night_of(st)
                    cache[st] = (nd.strftime('%Y%m%d'), night_type(nd, hs))
                nds, nt = cache[st]
                m = row[imt]
                dist = float(row[idi] or 0)
                tm = float(row[iti] or 0)
                if so and sd:
                    try:
                        k = ((((NTS.index(nt) * NB + BAND[st]) * 4 + GRPS.index(GRP.get(m, 'O'))) * 3 + tt_band(tm)) * E16
                             + int(o) * E8 + int(d))
                    except ValueError:
                        k = None
                    if k is not None:
                        idx, C, CD, CT = agg
                        i = idx.get(k)
                        if i is None:
                            idx[k] = len(C)
                            C.append(c)
                            CD.append(c * dist)
                            CT.append(c * tm)
                        else:
                            C[i] += c
                            CD[i] += c * dist
                            CT[i] += c * tm
                sk = (nds, nt, st, m)
                s = sums.get(sk)
                if s is None:
                    sums[sk] = s = [0.0, 0.0]
                s[1] += c
                if so and sd:
                    s[0] += c


def month_job(ym):
    dst = os.path.join(MON, f'od_night_{ym}.csv.gz')
    if os.path.exists(dst):
        return ym, 'skip', 0, 0.0, []
    t0 = time.time()
    hs = holidays()
    y, m = int(ym[:4]), int(ym[4:])
    d0 = dt.date(y, m, 1)
    d1 = (dt.date(y + (m == 12), m % 12 + 1, 1))
    agg, sums, missing, nights, dropped = ({}, array('d'), array('d'), array('d')), {}, [], {}, []
    maxdays = int(os.environ.get('S1_MAXDAYS', '0'))   # 시험용: 앞 N일만
    if not maxdays and os.environ.get('S1_ALLOW_MISSING') != '1':
        # 받은 날이 다 모인 달만 만든다(덜 모인 달을 만들면 다음 실행 때 '이미 있음'으로 건너뛰게 되므로)
        need = [d0 + dt.timedelta(days=i) for i in range((d1 - d0).days)]
        need = [x for x in need if FIRST <= x <= LAST] + ([d1] if d1 <= LAST else [])
        lack = [x.strftime('%Y%m%d') for x in need if not zip_of(x)]
        if lack:
            return ym, 'incomplete', 0, 0.0, lack
    day = d0
    while day < d1 and not (maxdays and (day - d0).days >= maxdays):
        if FIRST <= day <= LAST:
            p = zip_of(day)
            nd_prev = day - dt.timedelta(days=1)
            # 그날 21~23시 → 그날 밤, 그날 00~05시 → 전날 밤(같은 달일 때만)
            last_cut = (day == d1 - dt.timedelta(days=1)) and not zip_of(d1) and not maxdays
            hours = ([] if last_cut else list(EVE)) + (list(LATE) if nd_prev >= d0 else [])
            if p:
                scan(p, hours, lambda h, D=day: D if h in EVE else D - dt.timedelta(days=1), agg, sums, hs)
                if last_cut:
                    dropped.append(f'{day:%Y%m%d}(다음 날 00~05시 없음)')
                else:
                    nights[night_type(day, hs)] = nights.get(night_type(day, hs), 0) + 1
            else:
                missing.append(day.strftime('%Y%m%d'))
        day += dt.timedelta(days=1)
    # 이 달 마지막 밤의 00~05시는 다음 달 1일 파일에 있다
    last_night = d1 - dt.timedelta(days=1)
    if FIRST <= last_night <= LAST and not maxdays:
        p = zip_of(d1)
        if p:
            scan(p, LATE, lambda h, D=last_night: D, agg, sums, hs)
    os.makedirs(MON, exist_ok=True)
    with gzip.open(dst + '.part', 'wt', encoding='utf-8', newline='') as g:
        w = csv.writer(g)
        w.writerow(['night_type', 'o', 'd', 'hour', 'grp', 'tt', 'cnt', 'dist_m', 'time_min'])
        idx, C, CD, CT = agg
        for k, i in idx.items():
            c = C[i]
            if c > 0:
                base, od = divmod(k, E16)
                o, d = divmod(od, E8)
                rest, ti = divmod(base, 3)
                rest, gi = divmod(rest, 4)
                ni, bi = divmod(rest, NB)
                w.writerow([NTS[ni], f'{o:08d}', f'{d:08d}', BANDS[bi], GRPS[gi], TTS[ti], round(c, 2), round(CD[i] / c), round(CT[i] / c, 1)])
    with open(os.path.join(MON, f'meta_{ym}.csv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['month', 'night_type', 'nights', 'missing', 'dropped'])
        for nt in ('평일', '휴일전날'):
            w.writerow([ym, nt, nights.get(nt, 0), ' '.join(missing), ' '.join(dropped)])
    with open(os.path.join(MON, f'sum_{ym}.csv'), 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['night', 'night_type', 'hour', 'mode', 'cnt_seoul_internal', 'cnt_all'])
        for (nds, nt, st, mo), (si, al) in sorted(sums.items()):
            w.writerow([nds, nt, st, mo, round(si, 1), round(al, 1)])
    os.replace(dst + '.part', dst)
    return ym, 'ok', len(agg[0]), time.time() - t0, missing + dropped


def avail_gb():
    """남은 메모리(GB). 윈도는 GlobalMemoryStatusEx, 리눅스는 /proc/meminfo. 모르면 None"""
    try:
        if os.name == 'nt':
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong), ('ullTotalPhys', ctypes.c_ulonglong),
                            ('ullAvailPhys', ctypes.c_ulonglong), ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong), ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullAvailPhys / 2 ** 30
        for line in open('/proc/meminfo'):
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) / 2 ** 20
    except Exception:
        pass
    return None


def auto_workers():
    """동시 처리 수: CPU 코어 - 2, 남은 메모리 GB(한 작업 약 1GB로 넉넉히), 12 중 가장 작은 값"""
    cpu = (os.cpu_count() or 2) - 2
    gb = avail_gb()
    mem = int(gb) if gb else 4
    return max(1, min(12, cpu, mem))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=auto_workers())
    ap.add_argument('--months', default='', help='예: 202411,202412 (비우면 2024-11~2026-10 전체)')
    ap.add_argument('--allow-missing', action='store_true', help='빠진 날이 있어도 그 달을 만든다')
    a = ap.parse_args()
    if a.allow_missing:
        os.environ['S1_ALLOW_MISSING'] = '1'
    months = [x for x in a.months.split(',') if x] or [f'{y}{m:02d}' for y, m in
              [((FIRST.year * 12 + FIRST.month - 1 + i) // 12, (FIRST.month - 1 + i) % 12 + 1) for i in range(24)]]
    os.makedirs(MON, exist_ok=True)
    os.makedirs(MEMO, exist_ok=True)
    t0 = time.time()
    _gb = avail_gb()
    print(f'생활이동 OD 밤 추출: {len(months)}개월, 동시 처리 {a.workers}개 (CPU {os.cpu_count()}개, 남은 메모리 약 {_gb or 0:.0f}GB: 한 작업에 약 1GB, 한 달 약 10~13분)', flush=True)
    log, errors = [], []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(month_job, ym): ym for ym in months}
        for fu in as_completed(futs):
            ym = futs[fu]
            try:
                ym, st, keys, sec, missing = fu.result()
            except Exception as e:
                errors.append(f'{ym}: {type(e).__name__}: {e}')
                print('  오류', errors[-1], flush=True)
                continue
            if st == 'incomplete':
                line = f'  {ym}: 아직 안 받은 날 {len(missing)}개라 건너뜀 ({" ".join(missing[:5])}{" …" if len(missing) > 5 else ""}) - 다 받은 뒤 다시 실행'
            else:
                line = f'  {ym}: ' + ('이미 있음' if st == 'skip' else f'묶음 {keys:,}행, {sec / 60:.1f}분') + (f', 빠진 날, 뺀 밤: {" ".join(missing)}' if missing else '')
            log.append(line)
            print(line, flush=True)
    # 밤별 요약 합치기
    with open(os.path.join(OUT, '밤별요약.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['night', 'night_type', 'hour', 'mode', 'cnt_seoul_internal', 'cnt_all'])
        for f in sorted(os.listdir(MON)):
            if f.startswith('sum_'):
                with open(os.path.join(MON, f), encoding='utf-8') as s:
                    next(s)
                    w.writerows(csv.reader(s))
    msg = [f'=== 생활이동 OD 밤 추출 (이동시간 묶음, 01 / 02-03 / 04시 나눔)  {dt.datetime.now():%Y-%m-%d %H:%M} ===',
           f'{len(months)}개월 처리, 오류 {len(errors)}개, {(time.time() - t0) / 60:.0f}분'] + sorted(log) + \
          [f'오류: {e}' for e in errors] + [f'출력: {os.path.relpath(OUT, P)}']
    print('\n'.join(msg), flush=True)
    with open(os.path.join(MEMO, '1단계_생활이동OD_심야추출_결과.txt'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(msg) + '\n\n')
    if errors:
        sys.exit(1)


if __name__ == '__main__':
    main()
