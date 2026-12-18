# -*- coding: utf-8 -*-
"""딥러닝 변수: KT 대도시권 생활인구(OA-22850, 행정동 × 시각 × 거주지) 밤 배열

OA-22850 zip(월별 2023-01~2026-11, 날별 2026-11-01~11-28 및 12-01~12-05, 안은 날마다 CSV)을 모두 읽어 밤 시각(날짜 n의 21~23시, n+1의 00~05시)만 남기고
행정동별 '생활인구 합계'와 그중 서울 밖(경기, 인천 등) 거주자 수를 더한다 → POP[n, 행정동, 9], POPX[n, 행정동, 9]
(밤 및 행정동 순서는 panel_v1과 노드 정적 표의 adm_cd에 맞춤). 출처 표기: 서울특별시·KT(서울 생활인구), 원자료 재배포 금지.
사용: python build_kt.py   출력: 02_가공데이터/딥러닝/패널/kt_v1.npz
"""
import glob, io, os, sys, time, zipfile
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import BASE, PAN

RAW = os.path.join(BASE, '01_원천데이터', '생활인구')
HW = [21, 22, 23, 0, 1, 2, 3, 4, 5]


def _atomic_savez(path, **arrays):
    """다른 작업이 읽는 중에 덮어써도 깨지지 않게: 임시 파일에 쓰고 이름을 바꿈"""
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def _read(txt):
    """날 CSV 읽기: 끝줄이 잘린 파일 등은 C 파서가 실패하므로 python 파서로 나쁜 줄을 건너뛰고 다시 읽음"""
    # 2025-10부터 대부분의 날 파일은 자료 줄의 칸이 머리 줄보다 하나 많음(쉼표 35개 대 34개) →
    # pandas가 첫 칸(일자)을 색인으로 써서 칸이 한 칸씩 밀림(시각 자리에 행정동이 들어가 모두 '빈 파일'이 됨).
    # index_col=False로 첫 칸부터 위치대로 읽음(앞 6칸은 두 형식이 같음)
    try:
        return pd.read_csv(io.StringIO(txt), usecols=[0, 1, 2, 4, 5], dtype=str, index_col=False), 0
    except Exception:
        df = pd.read_csv(io.StringIO(txt), usecols=[0, 1, 2, 4, 5], dtype=str, index_col=False,
                         engine='python', on_bad_lines='skip')
        return df, 1


def _one(args):
    """작업 프로세스: zip 안 날 CSV 하나 → (이름, (날짜, 시각, 행정동)별 합계, 서울 밖 합계, 상태). 실패해도 전체를 멈추지 않음"""
    zp, member, dongs = args
    try:
        with zipfile.ZipFile(zp) as zf:
            raw = zf.open(member).read()
        try:
            txt = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            txt = raw.decode('cp949', errors='replace')
        df, fixed = _read(txt)
        df.columns = ['date', 'hour', 'dong', 'orgn', 'pop']
        hours = {f'{h:02d}' for h in HW}
        df = df[df['hour'].isin(hours) & df['dong'].isin(dongs)]
        if df.empty:
            return member, None, 'empty'
        df['pop'] = pd.to_numeric(df['pop'], errors='coerce').fillna(0)
        df['out'] = np.where(df['orgn'].str.startswith('11'), 0.0, df['pop'])
        g = df.groupby(['date', 'hour', 'dong'])[['pop', 'out']].sum().reset_index()
        return member, g, ('fixed' if fixed else 'ok')
    except Exception as e:
        return member, None, f'error {type(e).__name__}: {str(e)[:120]}'


def main():
    import multiprocessing as mp
    z = dict(np.load(os.path.join(PAN, 'panel_v1.npz')))   # 읽고 바로 파일을 닫음(열어 둔 채면 Windows에서 패널을 다시 만들 때 바꿔 쓰지 못함)
    nights = z['nights']; ND = len(nights)
    d0 = pd.Timestamp(str(nights[0]))
    st = pd.read_parquet(os.path.join(PAN, 'static_nodes.parquet'))
    dongs = sorted(set(st['adm_cd'].astype(str)) - {'nan', 'None'})
    di = {d: i for i, d in enumerate(dongs)}
    POP = np.full((ND, len(dongs), len(HW)), np.nan, np.float32)
    POPX = np.full_like(POP, np.nan)
    files = sorted(glob.glob(os.path.join(RAW, 'OA-22850_*250_ORGN_CT_*.zip')))    # 2023-01~2024-10은 이름에 '대도시권생활인구_'가 없음
    tasks = []
    for zp in files:
        try:
            with zipfile.ZipFile(zp) as zf:
                tasks += [(zp, i.filename, set(dongs)) for i in zf.infolist() if i.filename.lower().endswith('.csv')]
        except zipfile.BadZipFile:
            log(f'  zip 열 수 없음: {os.path.basename(zp)}')
    workers = int(sys.argv[sys.argv.index('--workers') + 1]) if '--workers' in sys.argv else 10
    log(f'날 CSV {len(tasks)}개, 일꾼 {workers}')
    t0 = time.time(); done = 0
    with mp.get_context('spawn').Pool(workers) as P:
        bad = []
        for member, g, stt in P.imap_unordered(_one, tasks, chunksize=1):
            done += 1
            if stt != 'ok':
                bad.append((member, stt))
                log(f'  {stt}: {member}')
            if g is not None:
                dd = ((pd.to_datetime(g['date'], format='%Y%m%d') - d0).dt.days).to_numpy()
                hh = g['hour'].astype(int).to_numpy()
                n = np.where(hh >= 21, dd, dd - 1)
                k = np.array([HW.index(h) for h in hh])
                v = g['dong'].map(di).to_numpy()
                ok = (n >= 0) & (n < ND)
                POP[n[ok], v[ok], k[ok]] = g['pop'].to_numpy(np.float32)[ok]
                POPX[n[ok], v[ok], k[ok]] = g['out'].to_numpy(np.float32)[ok]
            if done % 60 == 0:
                log(f'  {done}/{len(tasks)} ({time.time() - t0:.0f}초)')
    log(f'문제 파일 {len(bad)}개 (고쳐 읽음 {sum(b[1] == "fixed" for b in bad)}, 빈 파일 {sum(b[1] == "empty" for b in bad)}, '
        f'못 읽음 {sum(b[1].startswith("error") for b in bad)})')
    fin = np.isfinite(POP).all(2).mean(1)
    ym = pd.Series([str(x)[:6] for x in nights])
    cov = pd.Series(fin > 0.9).groupby(ym).mean()
    log('달별 자료 있는 밤 비율: ' + ', '.join(f'{k} {v:.0%}' for k, v in cov.items()))
    cov2 = cov[cov.index >= (cov[cov > 0].index.min() if (cov > 0).any() else '999999')]   # 자료가 시작된 달부터
    if (cov2 < 0.5).any():
        log(f'[주의] 자료 있는 밤이 절반 아래인 달: {list(cov2[cov2 < 0.5].index)}. 원자료 형식을 확인할 것')
    log(f'행정동 {len(dongs)}곳, 자료 있는 밤 {int((fin > 0.9).sum())}/{ND}, 첫 밤 {nights[np.argmax(fin > 0.9)]}, '
        f'밤 0~1시 서울 밖 거주자 비율 평균 {np.nanmean(POPX[:, :, 3:5]) / np.nanmean(POP[:, :, 3:5]):.3f}')
    _atomic_savez(os.path.join(PAN, 'kt_v1.npz'), POP=POP, POPX=POPX, dongs=np.array(dongs), hours=np.array(HW))
    log(f'저장 {PAN}/kt_v1.npz')


if __name__ == '__main__':
    import multiprocessing as mp
    mp.freeze_support()
    main()
