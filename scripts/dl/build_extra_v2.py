# -*- coding: utf-8 -*-
"""딥러닝 추가 변수(extra_v2.npz): KT 생활인구 및 지하철 역 시간대 승하차를 노드 × 밤 배열로

  KT[n, v, 9, 2]: 노드가 속한 행정동의 밤 시각(21~05시) 생활인구(log1p)와 서울 밖 거주자 비율 (kt_v1.npz, OA-22850)
  SUB[n, v, 8]: 노드에서 가장 가까운 지하철역(1km 안)의 그 달 22, 23, 0, 1시 승차 및 하차(log1p, 한 달 합) (OA-12252)
  SUBP[n, v, 8]: 같은 값의 지난달(예측용: 그 달 값은 다음 달에 나옴)
사용: python build_extra_v2.py   출력: 02_가공데이터/딥러닝/패널/extra_v2.npz
"""
import glob, os, re, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import BASE, PAN

RAW = os.path.join(BASE, '01_원천데이터')


def _atomic_savez(path, **arrays):
    """다른 작업이 읽는 중에 덮어써도 깨지지 않게: 임시 파일에 쓰고 이름을 바꿈"""
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def norm(s):
    s = re.sub(r'\(.*?\)', '', str(s)).strip()
    return s[:-1] if s.endswith('역') and len(s) > 2 else s


def main():
    z = dict(np.load(os.path.join(PAN, 'panel_v1.npz')))   # 읽고 바로 파일을 닫음(열어 둔 채면 Windows에서 패널을 다시 만들 때 바꿔 쓰지 못함)
    nights = z['nights']; ND = len(nights); V = len(z['node_route'])
    st = pd.read_parquet(os.path.join(PAN, 'static_nodes.parquet'))
    # KT 생활인구
    k = np.load(os.path.join(PAN, 'kt_v1.npz'))
    POP, POPX, dongs = k['POP'], k['POPX'], [str(d) for d in k['dongs']]
    di = {d: i for i, d in enumerate(dongs)}
    vi = np.array([di.get(str(a), -1) for a in st['adm_cd']])
    KT = np.full((ND, V, 9, 2), np.nan, np.float32)
    ok = vi >= 0
    # KT[:, ok, :, 0]처럼 배열 색인(ok)과 정수 색인(0) 사이에 슬라이스가 끼면 numpy가 색인 축을 맨 앞으로 옮겨
    # 모양이 (V, ND, 9)가 되어 맞지 않음 → 마지막 축을 먼저 떼어 낸 view(기본 색인)에 넣는다(view에 쓰면 KT에 들어감)
    assert POP.shape[0] == ND, f'kt_v1 밤 수 {POP.shape[0]} != panel_v1 밤 수 {ND} -> build_kt를 다시 돌릴 것'
    KT0, KT1 = KT[..., 0], KT[..., 1]
    KT0[:, ok, :] = np.log1p(POP[:, vi[ok], :])
    KT1[:, ok, :] = POPX[:, vi[ok], :] / np.maximum(POP[:, vi[ok], :], 1.0)
    log(f'KT: 노드 {ok.sum()}/{V}에 행정동 붙음, 값 있는 밤 {int(np.isfinite(KT[:, :, 3, 0]).any(1).sum())}')
    # 지하철
    sm = pd.read_csv(os.path.join(RAW, '마스터_TOPIS', 'OA-21232_역사마스터.csv'), encoding='cp949', dtype=str)
    sm['k'] = sm['역사명'].map(norm)
    sm['lat'] = pd.to_numeric(sm['위도'], errors='coerce'); sm['lon'] = pd.to_numeric(sm['경도'], errors='coerce')
    sm = sm.dropna(subset=['lat', 'lon']).drop_duplicates('k')
    rows = []
    for p in sorted(glob.glob(os.path.join(RAW, '지하철', 'OA-12252_API_CardSubwayTime_*.csv.gz'))):
        d = pd.read_csv(p)
        g = pd.DataFrame({'ym': d['USE_MM'].astype(int), 'k': d['STTN'].map(norm)})
        for h in (22, 23, 0, 1):
            g[f'on{h}'] = pd.to_numeric(d[f'HR_{h}_GET_ON_NOPE'], errors='coerce'); g[f'off{h}'] = pd.to_numeric(d[f'HR_{h}_GET_OFF_NOPE'], errors='coerce')
        rows.append(g)
    for p in sorted(glob.glob(os.path.join(RAW, '지하철', 'OA-12252_지하철역_시간대_승하차인원_*.csv'))):
        d = pd.read_csv(p, encoding='cp949')
        g = pd.DataFrame({'ym': d['사용월'].astype(int), 'k': d['지하철역'].map(norm)})
        lab = {22: '22시-23시', 23: '23시-24시', 0: '00시-01시', 1: '01시-02시'}
        for h, l in lab.items():
            g[f'on{h}'] = pd.to_numeric(d.get(f'{l} 승차인원'), errors='coerce'); g[f'off{h}'] = pd.to_numeric(d.get(f'{l} 하차인원'), errors='coerce')
        rows.append(g)
    S = pd.concat(rows).groupby(['ym', 'k']).sum(min_count=1).reset_index()
    S = S[S['k'].isin(set(sm['k']))]
    yms = sorted(S['ym'].unique())
    log(f'지하철: 달 {len(yms)}개({yms[0]}~{yms[-1]}), 역 {S["k"].nunique()}곳')
    # 노드 → 가까운 역(1km 안)
    xy = st[['x', 'y']].to_numpy(float)
    sx = sm[['lon', 'lat']].to_numpy(float)
    dx = (xy[:, None, 0] - sx[None, :, 0]) * 88_000; dy = (xy[:, None, 1] - sx[None, :, 1]) * 111_000
    D = np.sqrt(dx * dx + dy * dy)
    near = np.argmin(D, 1); dmin = D[np.arange(V), near]
    node_k = np.where(dmin < 1000, sm['k'].to_numpy()[near], None)
    cols = [f'on{h}' for h in (22, 23, 0, 1)] + [f'off{h}' for h in (22, 23, 0, 1)]
    tab = {(int(r.ym), r.k): np.log1p(np.array([getattr(r, c) for c in cols], float)) for r in S.itertuples()}
    month = nights // 100
    def prev(m):
        y, mm = divmod(int(m), 100)
        return (y - 1) * 100 + 12 if mm == 1 else y * 100 + mm - 1
    SUB = np.full((ND, V, 8), np.nan, np.float32); SUBP = np.full_like(SUB, np.nan)
    for m in np.unique(month):
        idx = np.where(month == m)[0]
        cur = np.array([tab.get((int(m), kk), np.full(8, np.nan)) if kk else np.full(8, np.nan) for kk in node_k])
        pv = np.array([tab.get((prev(m), kk), np.full(8, np.nan)) if kk else np.full(8, np.nan) for kk in node_k])
        SUB[idx] = cur[None]; SUBP[idx] = pv[None]
    log(f'지하철: 1km 안 역 있는 노드 {int((dmin < 1000).sum())}/{V}, 값 있는 밤-노드 비율 {np.isfinite(SUB[..., 0]).mean():.3f}')
    _atomic_savez(os.path.join(PAN, 'extra_v2.npz'), KT=KT, SUB=SUB, SUBP=SUBP)
    log(f'저장 {PAN}/extra_v2.npz')


if __name__ == '__main__':
    main()
