# -*- coding: utf-8 -*-
"""택시 주행 시간용 밤 링크 속도 기준선 B0

B0 = 같은 링크, 같은 시각, 같은 밤 유형의 직전 W주 중앙값(관측 링크).
  밤 n = 날짜 n의 21~23시 + n+1의 0~5시. 밤 유형: n+1이 토, 일 또는 공휴일이면 he(휴일 전날 밤), 아니면 wd.
  공휴일 = 01_원천데이터/달력_특일/특일_공휴일_2024_2027.csv(isHoliday Y) + 2023-12-25(scripts/dl/build_panel.py와 같음).
하는 일
  1) 평가: 2026-09-01~10-30 밤마다 B0(직전 4, 8, 12주, 같은 유형 / 유형 무시)로 예측 → 실측과 MAPE(시각별, 유형별).
  2) 앱용 표: 마지막 밤까지 직전 8주 같은 유형 중앙값 → b0_latest_8w.parquet(link, hour, ntype, v_kmh, n).
입력: 02_가공데이터/택시_따릉이/topis_speed/speed_YYYYMM.parquet(topis_night_speed.py가 만듦)
출력: 같은 폴더 b0_latest_8w.parquet, 04_실행파일_메모/결과메모/3단계_앱/택시속도_B0_평가.txt(뒤에 이어 씀)
"""
import datetime as dt, os, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
SP = os.path.join(BASE, '02_가공데이터', '택시_따릉이', 'topis_speed')
OUTTXT = os.path.join(BASE, '04_실행파일_메모', '결과메모', '3단계_앱', '택시속도_B0_평가.txt')
HOURS = [21, 22, 23, 0, 1, 2, 3, 4, 5]
EVAL0, EVAL1 = dt.date(2026, 9, 1), dt.date(2026, 10, 30)
MONTHS = ['202606', '202607', '202608', '202609', '202610']     # 평가 첫 밤 12주 전(6/9)부터


def holidays():
    h = pd.read_csv(os.path.join(BASE, '01_원천데이터', '달력_특일', '특일_공휴일_2024_2027.csv'), dtype=str, encoding='utf-8-sig')
    return set(h.loc[h['isHoliday'] == 'Y', 'locdate'].str[:8]) | {'20231225'}


def main():
    t0 = time.time()
    HOL = holidays()
    off = lambda d: d.weekday() >= 5 or d.strftime('%Y%m%d') in HOL
    df = pd.concat([pd.read_parquet(os.path.join(SP, f'speed_{m}.parquet')) for m in MONTHS], ignore_index=True)
    df['d'] = pd.to_datetime(df['date'].astype(str), format='%Y%m%d').dt.date
    links = np.sort(df['link'].unique())
    li = {l: i for i, l in enumerate(links)}
    d0, d1 = df['d'].min(), df['d'].max()
    nights = [d0 + dt.timedelta(days=k) for k in range((d1 - d0).days + 1)]
    A = np.full((len(nights), len(links), len(HOURS)), np.nan, dtype=np.float32)   # [밤, 링크, 시각]
    L = df['link'].map(li).to_numpy()
    didx = np.array([(d - d0).days for d in df['d']], dtype=np.int64)          # 날짜 → 밤 번호(같은 날 21~23시)
    for j, hh in enumerate(HOURS):
        col = df[f'h{hh:02d}'].to_numpy(np.float32)
        k = didx if hh >= 21 else didx - 1                                       # 0~5시는 전날 밤
        ok = k >= 0
        A[k[ok], L[ok], j] = col[ok]
    A[A <= 0] = np.nan
    ntype = np.array([off(d + dt.timedelta(days=1)) for d in nights])            # True = he
    print(f'자료 {d0}~{d1}: 밤 {len(nights)}, 링크 {len(links):,}, 결측 {np.isnan(A).mean():.4f}, {time.time() - t0:.0f}초', flush=True)

    # 1) 평가
    ev = [k for k, d in enumerate(nights) if EVAL0 <= d <= EVAL1]
    res = {}
    for W in (4, 8, 12):
        for same in (True, False):
            err, cnt = np.zeros((2, len(HOURS))), np.zeros((2, len(HOURS)))
            for k in ev:
                past = [m for m in range(max(0, k - 7 * W), k) if (ntype[m] == ntype[k] or not same)]
                if not past:
                    continue
                pred = np.nanmedian(A[past], axis=0)
                act = A[k]
                ok = ~np.isnan(pred) & ~np.isnan(act)
                e = np.where(ok, np.abs(pred - act) / act, 0.0)
                t = int(ntype[k])
                err[t] += e.sum(axis=0)
                cnt[t] += ok.sum(axis=0)
            res[(W, same)] = (err, cnt)
    lines = [f'=== 택시 속도 B0 평가 {dt.datetime.now(dt.timezone(dt.timedelta(hours=9))):%Y-%m-%d %H:%M} (밤 {EVAL0}~{EVAL1}, TOPIS 관측 링크 {len(links):,}개) ===',
             '링크 × 시각 칸 MAPE(%): 직전 W주 중앙값. 같은 유형 = 같은 밤 유형(he 휴일 전날 / wd 평일)만',
             '방법           ' + ' '.join(f'{h:02d}시'.rjust(6) for h in HOURS) + '   전체(he / wd)']
    for (W, same), (err, cnt) in res.items():
        tot = err.sum(axis=0) / np.maximum(cnt.sum(axis=0), 1) * 100
        he = err[1].sum() / max(cnt[1].sum(), 1) * 100
        wd = err[0].sum() / max(cnt[0].sum(), 1) * 100
        allm = err.sum() / max(cnt.sum(), 1) * 100
        lines.append(f'{W:2d}주 {"같은 유형" if same else "유형 무시"}  ' + ' '.join(f'{x:6.2f}' for x in tot)
                     + f'   {allm:.2f} ({he:.2f} / {wd:.2f}) 칸 {int(cnt.sum()):,}')
    # 2) 앱용 표: 마지막 밤까지 직전 8주 같은 유형
    last = max(k for k in range(len(nights)) if not np.isnan(A[k][:, -1]).all())   # 05시까지 있는 마지막 밤
    rows = []
    for t in (0, 1):
        past = [m for m in range(max(0, last + 1 - 56), last + 1) if int(ntype[m]) == t]
        med = np.nanmedian(A[past], axis=0)
        n = (~np.isnan(A[past])).sum(axis=0)
        for j, hh in enumerate(HOURS):
            rows.append(pd.DataFrame({'link': links, 'hour': np.int8(hh), 'ntype': 'he' if t else 'wd',
                                      'v_kmh': med[:, j].astype(np.float32), 'n': n[:, j].astype(np.int16)}))
    B = pd.concat(rows, ignore_index=True)
    out = os.path.join(SP, 'b0_latest_8w.parquet')
    B.to_parquet(out + '.tmp', index=False)
    os.replace(out + '.tmp', out)
    lines.append(f'앱용 표: {nights[max(0, last + 1 - 56)]}~{nights[last]} 밤(직전 8주) 같은 유형 중앙값 → {os.path.relpath(out, BASE)} '
                 f'({len(B):,}줄, 값 없음 {B.v_kmh.isna().mean():.4f}, 0시 중앙값 he {B[(B.hour == 0) & (B.ntype == "he")].v_kmh.median():.1f}, '
                 f'wd {B[(B.hour == 0) & (B.ntype == "wd")].v_kmh.median():.1f}km/h)')
    lines.append(f'({time.time() - t0:.0f}초)')
    print('\n'.join(lines))
    os.makedirs(os.path.dirname(OUTTXT), exist_ok=True)
    with open(OUTTXT, 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')


if __name__ == '__main__':
    main()
