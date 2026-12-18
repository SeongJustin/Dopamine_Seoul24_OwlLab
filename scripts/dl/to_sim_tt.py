# -*- coding: utf-8 -*-
"""운행 신경망 → 평가기 구간 시간 파일(seg_time_<이름>.parquet)

평가기(sim.Net)는 노선, 구간, 시간대 및 밤 종류별 구간 시간 중앙값(med_s)과 85% 값(p85_s)으로 구간 흔들림을 만든다.
11월(표본 밖) 밤에 대해 세 가지를 같은 셈으로 만든다.
  dlact: 정답. 11월 실제 TOPIS 구간 시간(시간대 평균)의 밤들 사이 중앙값 및 85% 값
  dlcm : 8~10월 실제(지금 평가기 seg_time과 같은 기간)
  dlnn : 운행 신경망 예측용 판의 11월 밤별 예측 분포(log1p 척도 정규)를 밤들에 걸쳐 섞은 중앙값 및 85% 값
밤 종류: 평일 → '평일밤(일~목)', 휴일 전날 중 토요일 밤 → '토요일밤', 나머지 → '금요일밤'
평가: sim.py가 OPT2_SEGSFX=_<이름>이면 seg_time_<이름>.parquet를 읽음(기본은 그대로)
사용: python to_sim_tt.py [--sources dlact,dlcm,dlnn] [--end YYYYMMDD(기본 20261121)]
"""
import datetime as dt, json, os, shutil, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import Panel, BASE, PAN

DATA = os.environ.get('OPT2_DATA') or os.path.join(BASE, '02_가공데이터', '2단계_최적화')   # OPT2_DATA로 운행일 자료 폴더에 쓸 수 있게
PRED = os.path.join(BASE, '02_가공데이터', '딥러닝', '예측')
HN = [23, 0, 1, 2, 3, 4, 5]


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def daytype(P, n):
    if P.ntype[n] == 0:
        return '평일밤(일~목)'
    d = dt.datetime.strptime(str(P.nights[n]), '%Y%m%d').date()
    return '토요일밤' if d.weekday() == 5 else '금요일밤'


def main():
    srcs = (sys.argv[sys.argv.index('--sources') + 1] if '--sources' in sys.argv else 'dlact,dlcm,dlnn').split(',')
    R = json.load(open(os.path.join(DATA, 'routes.json'), encoding='utf-8'))
    rnames = sorted(R)
    P = Panel()
    TT = np.load(os.path.join(PAN, 'panel_tt_v1.npz'))['TT']           # 분
    TTm = np.where(P.ok[:, None, None], TT, np.nan)
    end = int(sys.argv[sys.argv.index('--end') + 1]) if '--end' in sys.argv else 20261121
    test = np.where((P.split == 2) & P.ok & (P.night_int <= end))[0]
    cmn = np.where(np.isin(P.month, [202608, 202609, 202610]) & P.ok)[0]
    dts = np.array([daytype(P, n) for n in range(P.ND)])
    seq_next = {}
    for ri, rt in enumerate(rnames):
        N = len(R[rt]['stops'])
        for q in range(1, N + 1):
            seq_next[(rt, q)] = q % N + 1
    for s in srcs:
        rows = []
        if s in ('dlact', 'dlcm'):
            nights = test if s == 'dlact' else cmn
            for dtp in ('평일밤(일~목)', '금요일밤', '토요일밤'):
                nn = nights[dts[nights] == dtp]
                if not len(nn):
                    continue
                A = TTm[nn]                                                   # [밤, V, 7]
                med = np.nanmedian(A, 0); p85 = np.nanpercentile(A, 85, axis=0); mean = np.nanmean(A, 0); days = np.isfinite(A).sum(0)
                for v in range(P.V):
                    rt = rnames[P.node_route[v]]; q = int(P.node_seq[v])
                    for k, h in enumerate(HN):
                        if days[v, k] > 0:
                            rows.append((rt, q, seq_next[(rt, q)], h, dtp, int(days[v, k]), med[v, k] * 60, p85[v, k] * 60, mean[v, k] * 60))
        else:
            f = os.path.join(PRED, 'nn_tt_pred.npz')
            if not os.path.exists(f):
                log(f'[건너뜀] {s}: 예측 파일 없음'); continue
            z = np.load(f); m, sg = z['mu'], z['alpha']                    # log1p(분) 척도 평균 및 폭
            rng = np.random.default_rng(0)
            for dtp in ('평일밤(일~목)', '금요일밤', '토요일밤'):
                nn = test[dts[test] == dtp]
                if not len(nn):
                    continue
                M, S = m[nn], sg[nn]                                          # [밤, V, 7]
                smp = np.expm1(M[None] + S[None] * rng.standard_normal((200,) + M.shape))   # [200, 밤, V, 7]
                smp = smp.reshape(-1, P.V, 7)
                med = np.nanmedian(smp, 0); p85 = np.nanpercentile(smp, 85, axis=0); mean = np.nanmean(smp, 0)
                fin = np.isfinite(M).any(0)
                for v in range(P.V):
                    rt = rnames[P.node_route[v]]; q = int(P.node_seq[v])
                    for k, h in enumerate(HN):
                        if fin[v, k]:
                            rows.append((rt, q, seq_next[(rt, q)], h, dtp, int(np.isfinite(M[:, v, k]).sum()), med[v, k] * 60, p85[v, k] * 60, mean[v, k] * 60))
        df = pd.DataFrame(rows, columns=['route', 'seq_from', 'seq_to', 'hour', 'daytype', 'days', 'med_s', 'p85_s', 'mean_s'])
        # 전체(밤 종류 섞음)도 넣음(평가기가 쓰지 않지만 seg_time과 같은 모양)
        allr = df.groupby(['route', 'seq_from', 'seq_to', 'hour'])[['med_s', 'p85_s', 'mean_s']].mean().reset_index()
        allr['daytype'] = '전체'; allr['days'] = 0
        df = pd.concat([df, allr[df.columns]], ignore_index=True)
        fn = os.path.join(DATA, f'seg_time_{s}.parquet')
        df.to_parquet(fn, index=False)
        log(f'{s}: {len(df):,}줄 → {os.path.basename(fn)}, 구간 시간 중앙값(초) 평균 {df[df.daytype != "전체"].med_s.mean():.1f}, '
            f'85% 값/중앙값 평균 {(df.p85_s / df.med_s).mean():.3f}')
        # 수요는 11월 실제(od_dlact)로 고정하고 구간 시간만 바꿔 평가하도록 이름 짝을 만듦: OPT2_ODSFX=_tt<이름>, OPT2_SEGSFX=_<이름>
        for nt in ('평일', '휴일전날'):
            src = os.path.join(DATA, f'od_dlact_{nt}.npz')
            if os.path.exists(src):
                shutil.copyfile(src, os.path.join(DATA, f'od_tt{s}_{nt}.npz'))


if __name__ == '__main__':
    main()
