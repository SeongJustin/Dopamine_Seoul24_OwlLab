# -*- coding: utf-8 -*-
"""딥러닝 변수: 밤 및 노드별 근처 문화행사(+ 프로스포츠 경기) 배열

무엇을: 공연 및 축제가 끝나는 밤에는 그 근처 N버스 정류소 승차가 늘 수 있다. 밤 n(날짜 n의 23시 ~ n+1의 05시)에 열리는
  행사를 노드(노선 × 정류소 2,100개) 둘레 반경 안에서 갈래별로 센다. 행사 일정은 미리 알려지므로 예측용(pred)에도 그 밤 값을 쓴다.
입력
  01_원천데이터/문화행사/서울시_문화행사정보_*.csv (서울시 문화행사 정보, 19,848건, 2021~2027, 경위도 LOT, LAT, 시작, 끝 날짜 및 공연 시각 글)
  01_원천데이터/문화행사/스포츠경기_*.csv (있으면: 열 date(YYYY-MM-DD) 및 start(HH:MM), lon, lat 및 league: 받아 두면 씀)
  <DL_PAN 폴더>/panel_v1.npz, _meta.json (밤 목록 및 노드 좌표)
갈래(CODENAME): 공연 = 콘서트, 클래식, 뮤지컬/오페라, 연극, 무용, 국악 및 독주/독창회, 축제 = 축제-*, 기타 = 기타 및 영화, 전시교육 = 전시/미술 및 교육/체험
  저녁 공연: 공연 시각 글(PRO_TIME)에 18~23시가 있음('19:30', '오후 7시' 등). 여러 날 행사는 시작 ~ 끝 날짜의 모든 밤에 있다고 봄(쉬는 날은 모름)
만드는 배열 EV[n, v, k] (log1p):
  반경 500m 및 1km 안 수: 저녁 공연, 공연 전체, 축제, 기타 및 전시교육 (10개)
  거리 무게 합(exp(-거리/400m), 2km 안): 저녁 공연 및 축제 (2개)
  경기(자료가 있으면): 2km 안 그날 경기 수 및 거리 무게 합(저녁 17시 이후 시작만) (2개)
출력: <DL_PAN 폴더>/events_v1.npz (EV, names, nights) + events_v1_meta.json(갈래별 행사 수, 해마다 수 및 좌표 없는 행사 수)
사용: DL_PAN=패널_v3 python build_events.py
"""
import glob, json, os, re, sys, time
import numpy as np, pandas as pd
from scipy.spatial import cKDTree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import BASE, PAN

RAW = os.path.join(BASE, '01_원천데이터', '문화행사')
KX, KY = 111320 * np.cos(np.radians(37.55)), 110540            # 경위도 → m (서울 근처, build_walk.py와 같음)
PERF = {'콘서트', '클래식', '뮤지컬/오페라', '연극', '무용', '국악', '독주/독창회'}
ETC = {'기타', '영화'}
EXHB = {'전시/미술', '교육/체험'}
R1, R2, RK, LAM = 500.0, 1000.0, 2000.0, 400.0


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def evening(txt):
    """공연 시각 글에 18~23시가 있으면 True"""
    if not isinstance(txt, str):
        return False
    for pm, hh in re.findall(r'(오후\s*)?(\d{1,2})\s*(?::|시)', txt):
        h = int(hh)
        if pm and h < 12:
            h += 12
        if 18 <= h <= 23:
            return True
    return False


def main():
    t0 = time.time()
    z = dict(np.load(os.path.join(PAN, 'panel_v1.npz')))   # 읽고 바로 파일을 닫음(열어 둔 채면 Windows에서 패널을 다시 만들 때 바꿔 쓰지 못함)
    nights = z['nights'].astype(np.int64); ND = len(nights); xy = z['node_xy'].astype(np.float64); V = len(xy)
    d0 = pd.Timestamp(str(nights[0]))
    log(f'패널 {PAN}, 밤 {ND} ({nights[0]}~{nights[-1]}), 노드 {V}')
    nxy = np.c_[xy[:, 0] * KX, xy[:, 1] * KY]
    tree = cKDTree(nxy)

    fs = sorted(glob.glob(os.path.join(RAW, '서울시_문화행사정보_*.csv')))
    ev = pd.read_csv(fs[-1], encoding='utf-8-sig', dtype=str)
    n_all = len(ev)
    ev['lon'] = pd.to_numeric(ev['LOT'], errors='coerce'); ev['lat'] = pd.to_numeric(ev['LAT'], errors='coerce')
    # 경도 및 위도가 바뀌어 적힌 줄 바로잡기(위도 칸에 127 근처)
    sw = (ev['lon'] < 90) & (ev['lat'] > 90)
    ev.loc[sw, ['lon', 'lat']] = ev.loc[sw, ['lat', 'lon']].to_numpy()
    inb = ev['lon'].between(126.6, 127.4) & ev['lat'].between(37.3, 37.8)
    ev['s'] = pd.to_datetime(ev['STRTDATE'].str[:10], errors='coerce'); ev['e'] = pd.to_datetime(ev['END_DATE'].str[:10], errors='coerce')
    ok = inb & ev['s'].notna() & ev['e'].notna() & (ev['e'] >= ev['s'])
    ev = ev[ok].copy()
    cn = ev['CODENAME'].fillna('')
    ev['g_perf'] = cn.isin(PERF); ev['g_fest'] = cn.str.startswith('축제'); ev['g_etc'] = cn.isin(ETC); ev['g_exhb'] = cn.isin(EXHB)
    ev['g_eve'] = ev['g_perf'] & ev['PRO_TIME'].map(evening)
    log(f'문화행사 {n_all:,}건 → 좌표, 날짜가 맞는 {len(ev):,}건(서울 밖, 좌표 없음 {int((~inb).sum()):,}건 뺌), '
        f'공연 {int(ev.g_perf.sum()):,}(저녁 {int(ev.g_eve.sum()):,}), 축제 {int(ev.g_fest.sum()):,}, 기타 {int(ev.g_etc.sum()):,}, 전시교육 {int(ev.g_exhb.sum()):,}')

    names = [f'ev_{g}_{r}' for r in ('500', '1k') for g in ('eve', 'perf', 'fest', 'etc', 'exhb')] + ['ev_eve_kern', 'ev_fest_kern']
    gcols = ['g_eve', 'g_perf', 'g_fest', 'g_etc', 'g_exhb']
    sp = sorted(glob.glob(os.path.join(RAW, '스포츠경기_*.csv')))
    if sp:
        names += ['sp_2k', 'sp_kern']
    K = len(names)
    D = np.zeros((ND + 1, V, K), np.float32)                      # 밤 축 차분 배열(시작에 +, 끝 다음 날에 −)

    exy = np.c_[ev['lon'].to_numpy() * KX, ev['lat'].to_numpy() * KY]
    near = tree.query_ball_point(exy, RK)
    si = ((ev['s'] - d0).dt.days).to_numpy(); ei = ((ev['e'] - d0).dt.days).to_numpy()
    G = ev[gcols].to_numpy(bool)
    used = 0
    for i in range(len(ev)):
        a, b = max(si[i], 0), min(ei[i], ND - 1)
        if a > b or not near[i]:
            continue
        vs = np.asarray(near[i]); d = np.hypot(*(nxy[vs] - exy[i]).T)
        add = np.zeros((len(vs), K), np.float32)
        for j, g in enumerate(gcols):
            if G[i, j]:
                add[:, j] = d <= R1
                add[:, 5 + j] = d <= R2
        if G[i, 0]:
            add[:, 10] = np.exp(-d / LAM)
        if G[i, 2]:
            add[:, 11] = np.exp(-d / LAM)
        if add.any():
            D[a, vs] += add; D[b + 1, vs] -= add
            used += 1
    log(f'밤 범위 안, 2km 안에 노드가 있는 행사 {used:,}건')

    meta = {'made': time.strftime('%Y-%m-%d %H:%M'), 'source': os.path.basename(fs[-1]), 'rows': n_all, 'kept': int(len(ev)),
            'used_in_range': used, 'by_year': ev['s'].dt.year.value_counts().sort_index().astype(int).to_dict(),
            'groups': {g: int(ev[g].sum()) for g in gcols}, 'names': names, 'radius_m': [R1, R2, RK], 'kernel_m': LAM}
    if sp:
        s = pd.concat([pd.read_csv(f, encoding='utf-8-sig', dtype=str) for f in sp], ignore_index=True)
        s['lon'] = pd.to_numeric(s['lon'], errors='coerce'); s['lat'] = pd.to_numeric(s['lat'], errors='coerce')
        s['d'] = pd.to_datetime(s['date'], errors='coerce')
        hh = pd.to_numeric(s['start'].astype(str).str.slice(0, 2), errors='coerce')
        s = s[s['lon'].notna() & s['lat'].notna() & s['d'].notna() & (hh >= 17)]
        sxy = np.c_[s['lon'].to_numpy() * KX, s['lat'].to_numpy() * KY]
        di = ((s['d'] - d0).dt.days).to_numpy()
        for i, vs in enumerate(tree.query_ball_point(sxy, RK)):
            if not vs or not (0 <= di[i] < ND):
                continue
            vs = np.asarray(vs); d = np.hypot(*(nxy[vs] - sxy[i]).T)
            D[di[i], vs, K - 2] += 1.0; D[di[i] + 1, vs, K - 2] -= 1.0
            D[di[i], vs, K - 1] += np.exp(-d / LAM); D[di[i] + 1, vs, K - 1] -= np.exp(-d / LAM)
        meta['sports'] = {'files': [os.path.basename(f) for f in sp], 'games_evening': int(len(s))}
        log(f'경기 {len(s):,}건(17시 이후 시작) 더함')

    EV = np.cumsum(D[:ND], 0)
    EV = np.log1p(np.clip(EV, 0, None)).astype(np.float32)
    # 자체 시험: 노드 5개, 밤 5개를 직접 다시 셈(반경 500m 저녁 공연 및 1km 축제)
    rng = np.random.default_rng(0)
    for _ in range(5):
        n, v = int(rng.integers(0, ND)), int(rng.integers(0, V))
        day = d0 + pd.Timedelta(days=n)
        act = (ev['s'] <= day) & (ev['e'] >= day)
        dd = np.hypot(exy[:, 0] - nxy[v, 0], exy[:, 1] - nxy[v, 1])
        c1 = int((act & ev['g_eve'] & (dd <= R1)).sum()); c2 = int((act & ev['g_fest'] & (dd <= R2)).sum())
        assert abs(np.expm1(EV[n, v, 0]) - c1) < 1e-3 and abs(np.expm1(EV[n, v, 7]) - c2) < 1e-3, (n, v, c1, c2, np.expm1(EV[n, v, [0, 7]]))
    log('자체 시험(직접 다시 센 값과 같음) 통과')
    nz = (EV > 0).mean(axis=(0, 1))
    meta['nonzero_share'] = {nm: round(float(x), 4) for nm, x in zip(names, nz)}
    out = os.path.join(PAN, 'events_v1.npz'); tmp = out + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, EV=EV, names=np.array(names), nights=nights)
    os.replace(tmp, out)
    json.dump(meta, open(os.path.join(PAN, 'events_v1_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f'저장 {out}, 모양 {EV.shape}, 0이 아닌 칸 몫 ' + ', '.join(f'{k} {v:.3f}' for k, v in meta['nonzero_share'].items()) +
        f', {time.time() - t0:.0f}초')


if __name__ == '__main__':
    main()
