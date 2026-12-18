# -*- coding: utf-8 -*-
"""따릉이 '빌릴 자전거가 있을 확률' 기준 모형: 대여소 × 20분 칸 × 밤 유형 베타-이항(경험적 베이즈)

자료: 01_원천데이터/실시간_도시데이터/<밤>_밤*/따릉이_<날짜>.csv(citydata_logger.py, OA-15493 bikeList, 22:30~05:30 20분 간격)
  밤 n = 날짜 n 22:30 ~ n+1 05:30. 밤 유형: n+1이 토, 일 또는 공휴일이면 he(휴일 전날 밤), 아니면 wd(speed_b0.py와 같은 공휴일 표).
  칸 = 22:30부터 20분씩 0~21(05:30이 21).
사건: A1 = 자전거 1대 이상(parkingBikeTotCnt ≥ 1), A2 = 2대 이상(고장 난 자전거를 생각한 보수 기준).
모형(층 셋, 칸마다 그 밤의 관측 = 베르누이)
  r_s = (Σ_밤 f_sj + κ0 g) / (J_s + κ0)  대여소 수준: 밤마다의 비율 f_sj를 밤 하나 = 1표로 평균하고 전체 평균 g 쪽으로 당김
        (같은 밤 안의 칸은 서로 닮아 칸 수로 세면 너무 자신함: 보정 표의 낮은 구간이 나빠지는 까닭)
  p1_sk = (x_sk + κ1 r_s) / (n_sk + κ1)                 대여소 × 칸(밤 유형 무시)
  p2_skτ = (x_skτ + κ2 p1_sk) / (n_skτ + κ2)            대여소 × 칸 × 밤 유형
  κ0, κ1, κ2는 '밤 하나 빼고 맞히기'(leave-one-night-out) 로그 손실이 가장 작은 값(격자, ∞ = 위 층 그대로).
비교: 대여소 전체 비율(r_s), 칸과 유형별 라플라스((x+1)/(n+2)), 층 모형. 지표: 로그 손실, 브라이어, 보정 표(10구간), '0대였던 적이 있는 대여소'만 따로.
출력: 02_가공데이터/택시_따릉이/bike_avail/p_station_slot.parquet(stationId, slot, ntype, p_ge1, p_ge2, n_obs)
      04_실행파일_메모/결과메모/3단계_앱/따릉이_확률_B0_평가.txt(뒤에 이어 씀)
"""
import datetime as dt, glob, os, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(BASE, '01_원천데이터', '실시간_도시데이터')
OUTD = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'bike_avail')
OUTTXT = os.path.join(BASE, '04_실행파일_메모', '결과메모', '3단계_앱', '따릉이_확률_B0_평가.txt')
NSLOT = 22
KGRID = [0.5, 1, 2, 4, 8, 16, 32, 64, np.inf]
K0GRID = [0.25, 0.5, 1, 2, 4, 8]
EPS = 1e-4


def holidays():
    h = pd.read_csv(os.path.join(BASE, '01_원천데이터', '달력_특일', '특일_공휴일_2024_2027.csv'), dtype=str, encoding='utf-8-sig')
    return set(h.loc[h['isHoliday'] == 'Y', 'locdate'].str[:8]) | {'20231225'}


def load():
    fs = sorted(glob.glob(os.path.join(SRC, '*_밤*', '따릉이_*.csv')))
    df = pd.concat([pd.read_csv(f, encoding='utf-8-sig', usecols=['poll_time', 'stationId', 'parkingBikeTotCnt', 'rackTotCnt']) for f in fs], ignore_index=True)
    df = df.drop_duplicates(['poll_time', 'stationId'])
    t = pd.to_datetime(df['poll_time'])
    night = (t - pd.to_timedelta((t.dt.hour < 12).astype(int), unit='D')).dt.date
    mins = (t.dt.hour * 60 + t.dt.minute)
    mins = np.where(mins < 12 * 60, mins + 24 * 60, mins) - (22 * 60 + 30)
    df['night'] = night
    df['slot'] = (mins // 20).astype(int)
    df = df[(df['slot'] >= 0) & (df['slot'] < NSLOT) & (mins % 20 == 0)]
    return df, fs


def ll(p, y):
    p = np.clip(p, EPS, 1 - EPS)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def main():
    t0 = time.time()
    HOL = holidays()
    df, fs = load()
    nights = sorted(df['night'].unique())
    st = np.sort(df['stationId'].unique())
    si = {s: i for i, s in enumerate(st)}
    ni = {d: k for k, d in enumerate(nights)}
    he = np.array([((d + dt.timedelta(days=1)).weekday() >= 5) or ((d + dt.timedelta(days=1)).strftime('%Y%m%d') in HOL) for d in nights])
    S, Nn = len(st), len(nights)
    bikes = np.full((S, Nn, NSLOT), np.nan, np.float32)
    bikes[df['stationId'].map(si).values, df['night'].map(ni).values, df['slot'].values] = df['parkingBikeTotCnt'].values
    obs = ~np.isnan(bikes)
    lines = [f'=== 따릉이 빌릴 확률 B0 {dt.datetime.now(dt.timezone(dt.timedelta(hours=9))):%Y-%m-%d %H:%M} ===',
             f'자료: 밤 {Nn}개({", ".join(f"{d:%m/%d}{"he" if h else "wd"}" for d, h in zip(nights, he))}), 대여소 {S:,}, 관측 칸 {int(obs.sum()):,}(빈 칸 {1 - obs.mean():.1%}), 파일 {len(fs)}']
    res_all = {}
    for thr in (1, 2):
        Y = np.where(obs, (bikes >= thr).astype(np.float32), np.nan)

        def fit(mask_n):
            """mask_n: 쓸 밤(bool[Nn]) → (f_sj 합, J_s, g, x_sk, n_sk, x_skτ, n_skτ)"""
            Yn = np.where(mask_n[None, :, None], Y, np.nan)
            o = ~np.isnan(Yn)
            x = np.nansum(Yn, axis=1); n = o.sum(axis=1)                         # [S, K]
            with np.errstate(invalid='ignore'):
                f = np.nanmean(Yn, axis=2)                                         # [S, 밤] 밤마다의 비율
            fs, J = np.nansum(f, axis=1), (~np.isnan(f)).sum(axis=1)
            g = np.nansum(f) / max((~np.isnan(f)).sum(), 1)
            xt = np.stack([np.nansum(np.where((he == t)[None, :, None], Yn, np.nan), axis=1) for t in (False, True)], -1)
            nt = np.stack([(o & (he == t)[None, :, None]).sum(axis=1) for t in (False, True)], -1)
            return fs, J, g, x, n, xt, nt

        def shrink(x, n, prior, k):
            return prior if np.isinf(k) else (x + k * prior) / (n + k)

        def predict(fitres, k0, k1, k2):
            fs, J, g, x, n, xt, nt = fitres
            r = (fs + k0 * g) / (J + k0)
            p1 = shrink(x, n, r[:, None], k1)
            p1 = np.broadcast_to(p1, x.shape)
            return shrink(xt, nt, p1[..., None], k2)                               # [S, K, 2]
        # 밤 하나 빼고 맞히기
        folds = []
        for k in range(Nn):
            m = np.ones(Nn, bool); m[k] = False
            folds.append((k, fit(m)))
        grid = []
        for k0 in K0GRID:
            for k1 in KGRID:
                for k2 in KGRID:
                    L = C = 0.0
                    for k, fr in folds:
                        p = np.broadcast_to(predict(fr, k0, k1, k2), (S, NSLOT, 2))[:, :, int(he[k])]
                        y = Y[:, k, :]
                        ok = ~np.isnan(y)
                        L += ll(p[ok], y[ok]).sum(); C += ok.sum()
                    grid.append((L / C, k0, k1, k2))
        grid.sort(key=lambda z: z[0])
        _, k0, k1, k2 = grid[0]
        MOD = f'층 모형 κ0={k0}, κ1={k1}, κ2={k2}'
        # 비교 지표
        rows = {}
        zero_ever = (np.nanmin(np.where(obs, bikes, np.inf), axis=(1, 2)) < thr)
        for name in ('대여소 전체 비율', '칸과 유형별 라플라스', MOD):
            Ls = Bs = Cs = Lz = Cz = 0.0
            cal = np.zeros((10, 3))
            for k, fr in folds:
                fs, J, g, x, n, xt, nt = fr
                t = int(he[k])
                if name.startswith('대여소'):
                    p = np.repeat((x.sum(1) / np.maximum(n.sum(1), 1))[:, None], NSLOT, 1)   # 칸 수로 센 대여소 비율(단순 기준)
                elif name.startswith('칸'):
                    p = (xt[..., t] + 1) / (nt[..., t] + 2)
                else:
                    p = np.broadcast_to(predict(fr, k0, k1, k2), (S, NSLOT, 2))[..., t]
                y = Y[:, k, :]
                ok = ~np.isnan(y)
                Ls += ll(p[ok], y[ok]).sum(); Bs += ((p[ok] - y[ok]) ** 2).sum(); Cs += ok.sum()
                okz = ok & zero_ever[:, None]
                Lz += ll(p[okz], y[okz]).sum(); Cz += okz.sum()
                b = np.minimum((p[ok] * 10).astype(int), 9)
                np.add.at(cal, b, np.c_[np.ones(ok.sum()), p[ok], y[ok]])
            rows[name] = (Ls / Cs, Bs / Cs, Lz / max(Cz, 1), cal)
        lines.append(f'-- 사건 A{thr}: 자전거 {thr}대 이상 (밤 하나 빼고 맞히기, 칸 {int(obs.sum()):,})  실제 비율 {np.nanmean(Y):.3f}')
        for name, (Lm, Bm, Lz, cal) in rows.items():
            lines.append(f'   {name:24s} 로그 손실 {Lm:.4f}, 브라이어 {Bm:.4f}, 0대였던 적 있는 대여소({int(zero_ever.sum()):,}곳) 로그 손실 {Lz:.4f}')
        cal = rows[MOD][3]
        lines.append('   층 모형 보정(예측 구간: 칸 수, 평균 예측, 실제): ' + ' | '.join(
            f'{i / 10:.1f}~ {int(c):,} {pp / max(c, 1):.2f}/{yy / max(c, 1):.2f}' for i, (c, pp, yy) in enumerate(cal) if c > 0))
        res_all[thr] = (fit(np.ones(Nn, bool)), k0, k1, k2, predict)
    # 앱용 표(모든 밤으로 맞춤)
    out = []
    for thr in (1, 2):
        fr, k0, k1, k2, predict = res_all[thr]
        out.append(np.broadcast_to(predict(fr, k0, k1, k2), (S, NSLOT, 2)))
    n_obs = obs.sum(axis=1)
    sidx, kidx, tidx = np.meshgrid(np.arange(S), np.arange(NSLOT), np.arange(2), indexing='ij')
    P = pd.DataFrame({'stationId': st[sidx.ravel()], 'slot': kidx.ravel().astype(np.int8),
                      'ntype': np.where(tidx.ravel() == 1, 'he', 'wd'),
                      'p_ge1': out[0].ravel().astype(np.float32), 'p_ge2': out[1].ravel().astype(np.float32),
                      'n_obs': np.repeat(n_obs[:, :, None], 2, 2).ravel().astype(np.int16)})
    os.makedirs(OUTD, exist_ok=True)
    p = os.path.join(OUTD, 'p_station_slot.parquet')
    P.to_parquet(p + '.tmp', index=False)
    os.replace(p + '.tmp', p)
    for thr, col in ((1, 'p_ge1'), (2, 'p_ge2')):
        v = P[col]
        lines.append(f'앱용 표 {col}: ≥0.9 {(v >= 0.9).mean():.1%}, 0.8~0.9 {((v >= 0.8) & (v < 0.9)).mean():.1%}, <0.8 {(v < 0.8).mean():.1%} (대여소 × 칸 × 유형 {len(P):,})')
    lines.append(f'→ {os.path.relpath(p, BASE)} ({time.time() - t0:.0f}초)')
    print('\n'.join(lines))
    os.makedirs(os.path.dirname(OUTTXT), exist_ok=True)
    with open(OUTTXT, 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')


if __name__ == '__main__':
    main()
