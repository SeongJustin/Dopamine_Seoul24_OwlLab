"""반딧불이01 실제 운행 시간표: 밤 위치 기록(2분 간격)에서 차량별 정류소 통과 시각을 재구성함

차량마다 (자료 시각 dataTm, 구간 순번 sectOrd)를 시간순으로 놓고, 구간 순번이 처음 q 이상이 된 관측과 그 앞 관측 사이를
직선으로 이어 정류소 q 통과 시각을 어림(관측 간격 약 2분 → 오차 1분 안팎). 강남역(1번) 출발은 1번에 머문 마지막 관측과
2번 이상이 된 첫 관측의 가운데. 같은 차가 두 번 돌면 순번이 크게 줄어드는 곳에서 나눔.
결과: <OPT2_LOGS>/firefly_tt_<밤>.csv(회차, 차량, 정류소 순번 및 통과 시각 밤 분: 0 = 자정), <OPT2_LOGS>/firefly_tt_요약.txt
사용: python scripts/opt2/firefly_tt.py [YYYYMMDD ...]   (없으면 기록 폴더의 모든 밤)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import glob
import numpy as np, pandas as pd

ROOT = opt2cfg.ROOT
L = opt2cfg.LOGS
HUB = {1: '강남역 출발', 6: '고속터미널', 11: '서울역', 13: '명동', 15: 'DDP', 20: '광화문', 31: '홍대입구(회차)',
       42: '광화문(돌아옴)', 49: 'DDP(돌아옴)', 54: '서울역(돌아옴)', 59: '고속터미널(돌아옴)', 63: '강남역 도착'}


def hm(t):
    t = t % 1440
    return f'{int(t // 60):02d}:{int(round(t % 60)) % 60:02d}'


def build(nd):
    f = f"{ROOT}/01_원천데이터/실시간_반딧불이로그/{nd}_밤/반딧불이_위치.csv"
    d = pd.read_csv(f, encoding='utf-8-sig', dtype=str)
    d['so'] = pd.to_numeric(d['sectOrd'], errors='coerce')
    d['dt'] = pd.to_datetime(d['dataTm'], format='%Y%m%d%H%M%S', errors='coerce')
    d = d.dropna(subset=['so', 'dt']).drop_duplicates(['plainNo', 'dataTm'])
    base = pd.Timestamp(nd) + pd.Timedelta(days=1)
    d['m'] = (d['dt'] - base).dt.total_seconds() / 60.0
    trips = []
    for veh, g in d.sort_values('dt').groupby('plainNo'):
        so, m = g['so'].values.astype(float), g['m'].values
        cut = [0] + [i for i in range(1, len(so)) if so[i] < so[i - 1] - 10] + [len(so)]
        for a, b in zip(cut[:-1], cut[1:]):
            s, t = np.maximum.accumulate(so[a:b]), m[a:b]
            if len(s) < 5 or s.max() - s.min() < 20:
                continue
            tt = {}
            if s.min() <= 1:
                k = int(np.argmax(s >= 2))
                if k > 0:
                    tt[1] = (t[k - 1] + t[k]) / 2
            for q in range(max(2, int(s.min()) + 1), int(s.max()) + 1):
                k = int(np.argmax(s >= q))
                if k == 0:
                    continue
                w = (q - s[k - 1]) / max(s[k] - s[k - 1], 1e-9)
                tt[q] = t[k - 1] + w * (t[k] - t[k - 1])
            if 1 in tt:
                trips.append((tt[1], veh, tt))
    trips.sort(key=lambda x: x[0])
    rows = [{'night': nd, 'trip': i + 1, 'vehicle': veh, 'seq': q, 't': round(v, 2)}
            for i, (_, veh, tt) in enumerate(trips) for q, v in sorted(tt.items())]
    return pd.DataFrame(rows), trips


def main(nds):
    if not nds:
        nds = sorted(os.path.basename(p).split('_')[0] for p in glob.glob(f"{ROOT}/01_원천데이터/실시간_반딧불이로그/*_밤"))
    lines = []
    for nd in nds:
        T, trips = build(nd)
        if T.empty:
            lines.append(f'[{nd}] 재구성할 회차 없음')
            continue
        T.to_csv(f"{L}/firefly_tt_{nd}.csv", index=False, encoding='utf-8-sig')
        P = T.pivot(index='trip', columns='seq', values='t')
        dep = P[1]
        lines.append(f'[{nd} 밤] 회차 {len(P)}개, 강남역 출발 ' + ', '.join(hm(x) for x in dep)
                     + ', 출발 간격 ' + ', '.join(f'{x:.0f}' for x in np.diff(dep.values)) + '분')
        rt = (P[63] - P[1]).dropna() if 63 in P else pd.Series(dtype=float)
        if len(rt):
            vs = float(f'{rt.median():.0f}')                 # 찍는 값(반올림)으로 서울시 발표 200분과 견줌
            lines.append(f'  왕복(강남역 → 홍대입구 회차 → 강남역) {rt.median():.0f}분 (가장 짧음 {rt.min():.0f}, 가장 김 {rt.max():.0f})'
                         ': 서울시 발표 200분' + ('보다 짧음' if vs < 200 else '보다 김' if vs > 200 else '과 같음'))
        off = P.sub(dep, axis=0).median()
        lines.append('  거점 도착(출발 뒤 분, 회차 중앙값): ' + ', '.join(f'{nm} {off[q]:.0f}' for q, nm in HUB.items() if q in off and q > 1))
    txt = '\n'.join(lines)
    open(f"{L}/firefly_tt_요약.txt", 'w', encoding='utf-8').write(txt + '\n')
    print(txt)


if __name__ == '__main__':
    main(sys.argv[1:])
