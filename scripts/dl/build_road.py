# -*- coding: utf-8 -*-
"""딥러닝 변수: TOPIS 도로 링크 속도를 N노선 구간(정류소 → 다음 정류소)에 붙임

1) 서비스 링크 모양(OA-15060 보간점, GRS80 TM)과 N노선 경로 좌표(data.go.kr 15000193, 같은 좌표계)로 구간마다 지나는 링크와 길이를 찾음
   (경로 점 사이 선분마다 25m 안 및 방향 차 45° 안 링크에 그 선분 길이를 줌)
2) 월별 링크 속도(TOPIS 차량통행속도, 날 × 링크 × 24시간)로 구간 도로 시간 = Σ 링크 길이 ÷ 링크 속도(분)를 날 × 시간마다 계산
3) 밤 배열 ROAD[n, v, 9](21~05시, 분; 그 시간 자료 없으면 NaN)과 구간별 링크 덮은 비율로 저장
사용: python build_road.py [--months 202311,...]   출력: 02_가공데이터/딥러닝/패널/road_v1.npz
"""
import glob, json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import BASE, PAN
from scipy.spatial import cKDTree

RAW = os.path.join(BASE, '01_원천데이터')
HW = [21, 22, 23, 0, 1, 2, 3, 4, 5]


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def _atomic_savez(path, **arrays):
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)


def section_links():
    from pyproj import Transformer
    to5181 = Transformer.from_crs('EPSG:4326', 'EPSG:5181', always_xy=True)
    R = json.load(open(os.path.join(BASE, '02_가공데이터', '2단계_최적화', 'routes.json'), encoding='utf-8'))
    rn = sorted(R)
    vx = pd.read_excel(os.path.join(RAW, '도로속도_TOPIS', 'OA-15060_서비스링크보간점정보_LINK_VERTEX_20250306.xlsx'))
    vx = vx.sort_values(['LINK_ID', 'VER_SEQ'])
    segs, seg_link, seg_dir = [], [], []
    for lid, g in vx.groupby('LINK_ID'):
        xy = g[['GRS80TM_X', 'GRS80TM_Y']].to_numpy(float)
        for a, b in zip(xy[:-1], xy[1:]):
            if np.hypot(*(b - a)) > 0.5:
                segs.append((a + b) / 2); seg_link.append(lid); seg_dir.append(np.arctan2(*(b - a)[::-1]))
    segs = np.array(segs); seg_link = np.array(seg_link); seg_dir = np.array(seg_dir)
    tree = cKDTree(segs)
    path = pd.read_csv(os.path.join(RAW, '노선정류소', 'data.go.kr-15000193_N노선_경로좌표_20261128.csv'), encoding='utf-8-sig')
    out = []                      # (노드 v, 링크, 길이 m)
    cover = []
    v0 = 0
    for r in rn:
        st = R[r]['stops']; N = len(st)
        P = path[path['노선'] == r].sort_values('no')[['posX', 'posY']].to_numpy(float)
        sx, sy = to5181.transform(np.array([s['x'] for s in st]), np.array([s['y'] for s in st]))
        S = np.c_[sx, sy]
        if len(P) < 2:
            v0 += N; cover += [0.0] * N; continue
        pt = cKDTree(P)
        # 정류소 → 경로 점: 순서가 줄지 않게(앞뒤 방향이 같은 길을 쓰므로 가장 가까운 점만 쓰면 반대 방향 점이 잡힘) 동적계획으로 맞춤.
        # 경로는 첫 정류소에서 시작하므로 첫 정류소는 경로 앞 5% 안에서만 고름.
        K = min(40, len(P))
        cands = []
        for i in range(N):
            d, j = pt.query(S[i], k=K)
            d = np.atleast_1d(d); j = np.atleast_1d(j)
            if i == 0:
                m = j <= max(5, int(0.05 * len(P)))
                if m.any():
                    d, j = d[m], j[m]
            o = np.argsort(j)
            cands.append((j[o], d[o] + np.where(d[o] > 150, 1000.0, 0.0)))
        INF = 1e18
        prev_j, prev_c = cands[0][0], cands[0][1].copy()
        back = [None]
        for i in range(1, N):
            cj, cd = cands[i]
            # 앞 정류소 후보 중 index <= 지금 후보 index 인 것의 최소 비용(앞 후보는 index 순으로 정렬됨)
            pm = np.minimum.accumulate(prev_c); pa = np.zeros(len(prev_c), int)
            best_k = 0
            for k in range(len(prev_c)):
                if prev_c[k] <= prev_c[best_k]:
                    best_k = k
                pa[k] = best_k
            pos = np.searchsorted(prev_j, cj, side='right') - 1
            cost = np.where(pos >= 0, pm[np.maximum(pos, 0)] + cd, INF)
            back.append(np.where(pos >= 0, pa[np.maximum(pos, 0)], -1))
            prev_j, prev_c = cj, cost
        idx = [0] * N
        k = int(np.argmin(prev_c))
        for i in range(N - 1, -1, -1):
            idx[i] = int(cands[i][0][k])
            if i > 0:
                k = int(back[i][k]) if back[i][k] >= 0 else int(np.argmin(cands[i - 1][1]))
        for i in range(N):
            a, b = idx[i], idx[(i + 1) % N]
            pts = P[a:b + 1] if b > a else np.vstack([P[a:], P[:b + 1]])
            tot = 0.0; got = 0.0; acc = {}
            for p, q in zip(pts[:-1], pts[1:]):
                L = float(np.hypot(*(q - p)))
                if L < 0.5:
                    continue
                tot += L
                mid = (p + q) / 2; ang = np.arctan2(*(q - p)[::-1])
                cand = tree.query_ball_point(mid, 25.0)
                best = None
                for c in cand:
                    dd = abs((seg_dir[c] - ang + np.pi) % (2 * np.pi) - np.pi)
                    if dd < np.pi / 4:
                        dist = np.hypot(*(segs[c] - mid))
                        if best is None or dist < best[0]:
                            best = (dist, seg_link[c])
                if best:
                    acc[best[1]] = acc.get(best[1], 0.0) + L; got += L
            for lid, L in acc.items():
                out.append((v0 + i, int(lid), L))
            cover.append(got / tot if tot > 0 else 0.0)
        v0 += N
    log(f'구간 {v0}개, 링크 이어 붙인 쌍 {len(out):,}, 링크로 덮은 길이 비율 평균 {np.mean(cover):.3f} (0.5 미만 구간 {np.mean(np.array(cover) < 0.5):.3f})')
    return pd.DataFrame(out, columns=['v', 'link', 'len_m']), np.array(cover, np.float32), v0


def main():
    z = dict(np.load(os.path.join(PAN, 'panel_v1.npz')))   # 읽고 바로 파일을 닫음(열어 둔 채면 Windows에서 패널을 다시 만들 때 바꿔 쓰지 못함)
    nights = z['nights']; ND = len(nights); V = len(z['node_route'])
    d0 = pd.Timestamp(str(nights[0]))
    SL, cover, V2 = section_links()
    assert V2 == V, (V2, V)
    links = set(SL['link'])
    ROAD = np.full((ND, V, len(HW)), np.nan, np.float32)
    files = sorted(glob.glob(os.path.join(RAW, '도로속도_TOPIS', 'TOPIS_차량통행속도_*.xlsx')))
    if '--months' in sys.argv:
        ms = sys.argv[sys.argv.index('--months') + 1].split(',')
        files = [f for f in files if any(m in f for m in ms)]
    import openpyxl
    t0 = time.time()
    def hour_cols(head):
        # 2024-03~ 파일은 '~01시'…'~24시', 2023-11~2024-02 파일은 '01시'…'24시'. 둘 다 끝나는 시각 표기('01' = 0시대).
        # 2024-02와 2024-03 평일 속도 모양이 같은 열에서 겹침(가장 빠름 04 및 저녁 가장 느림 19)으로 확인
        for fmt in ('~{:02d}시', '{:02d}시'):
            cs = [fmt.format(h) for h in range(1, 25)]
            if all(c in head for c in cs):
                return [head.index(c) for c in cs]
        raise ValueError(f'시간 열을 못 찾음: {head[:16]}')
    for f in files:
        wb = openpyxl.load_workbook(f, read_only=True)
        ws = wb[wb.sheetnames[0]]
        rows = ws.iter_rows(values_only=True)
        head = list(next(rows))
        ci_d = head.index('일자'); ci_l = head.index('링크아이디'); hi = hour_cols(head)
        recs = []
        for r in rows:
            if r[ci_l] is None:
                continue
            lid = int(r[ci_l])
            if lid in links:
                recs.append((int(r[ci_d]), lid, *[r[k] for k in hi]))
        wb.close()
        df = pd.DataFrame(recs, columns=['date', 'link'] + list(range(24)))
        for h in range(24):
            df[h] = pd.to_numeric(df[h], errors='coerce')
        m = SL.merge(df, on='link')
        for h in range(24):
            m[f't{h}'] = m['len_m'] / 1000 / np.maximum(m[h], 1.0) * 60      # 분
        g = m.groupby(['date', 'v'])[[f't{h}' for h in range(24)]].sum(min_count=1).reset_index()
        dd = ((pd.to_datetime(g['date'].astype(str), format='%Y%m%d') - d0).dt.days).to_numpy()
        vv = g['v'].to_numpy()
        for k, h in enumerate(HW):
            n = dd if h >= 12 else dd - 1
            ok = (n >= 0) & (n < ND)
            ROAD[n[ok], vv[ok], k] = g[f't{h}'].to_numpy(np.float32)[ok]
        log(f'  {os.path.basename(f)}, 링크 줄 {len(df):,}, 구간-날 {len(g):,} ({time.time() - t0:.0f}초)')
    fin = np.isfinite(ROAD[:, :, 3])
    log(f'값 있는 밤-구간 비율(0시) {fin.mean():.3f}, 0시 구간 도로 시간 중앙값 {np.nanmedian(ROAD[:, :, 3]):.2f}분')
    _atomic_savez(os.path.join(PAN, 'road_v1.npz'), ROAD=ROAD, cover=cover, hours=np.array(HW))
    log(f'저장 {PAN}/road_v1.npz')


if __name__ == '__main__':
    main()
