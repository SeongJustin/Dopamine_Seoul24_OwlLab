# -*- coding: utf-8 -*-
"""밤길 노출용 안전 조각 배열 walk_safe_cb.bin

walk.bin의 '안심'(64) 비트는 CCTV나 비상벨 40m 안 또는 보안등 25m 안 80% 이상인데, 6개 구는 보안등 자료가 없어 구마다 기준이 다름.
밤길 노출은 모든 구에서 같은 기준인 CCTV와 비상벨만 씀 → 조각(edge)마다 1바이트:
  비트 1 = 안전(조각 위 20m 간격 점의 절반 이상이 CCTV나 비상벨 40m 안: 걷는 길 빌드의 안심 비트와 같은 규칙, 보안등 뺌)
  비트 2 = 서울 밖(안전시설 자료 없음 → 앱은 노출 비교를 숨기고 '자료 부족')
안전 점: walk.bin 안심 비트와 같은 파일과 거르기
  CCTV(data.go.kr-15013094, 2026-11-28) 설치목적구분 = 생활방범, 어린이보호, 다목적, 차량방범
  안전비상벨(LOCALDATA, 2026-11-28) 설치장소유형 ≠ 화장실, 건물, 주차장
서울 경계: 01_원천데이터/경계/admdongkor_HangJeongDong_ver20261001.geojson의 서울 행정동 합집합(조각 가운데 점으로 판정).
출력: 03_결과물/3단계_막차계산기/data/walk_safe_cb.bin.gz(조각 순서는 walk.bin과 같음, walk.bin은 안 바꿈) + 같은 폴더 walk_safe_cb_meta.json
자체 시험: CCTV와 비상벨 기준 안전 ⊂ walk.bin 안심(64)이어야 함(walk.bin 안심 = CCTV와 비상벨 기준 ∪ 보안등 기준). 좌표 반올림 몫으로 0.1%까지는 허용.
"""
import csv, gzip, json, os, time
import numpy as np
from scipy.spatial import cKDTree

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
APPD = os.path.join(BASE, '03_결과물', '3단계_막차계산기', 'data')
SAFE_DIR = os.path.join(BASE, '01_원천데이터', '안전_야간')
SPECS = [('data.go.kr-15013094_CCTV정보_서울_20261128.csv', '설치목적구분', '=', {'생활방범', '어린이보호', '다목적', '차량방범'}),
         ('LOCALDATA_안전비상벨위치정보_서울_20261128.csv', '설치장소유형', '!=', {'화장실', '건물', '주차장'})]
GEO = os.path.join(BASE, '01_원천데이터', '경계', 'admdongkor_HangJeongDong_ver20261001.geojson')
KX, KY = 111320 * np.cos(np.radians(37.55)), 110540     # 걷는 길 빌드와 같음
RADIUS, STEP, SHARE = 40, 20, 0.5


def safe_points():
    pts, notes = [], []
    for fn, col, op, vals in SPECS:
        n0 = len(pts)
        for r in csv.DictReader(open(os.path.join(SAFE_DIR, fn), encoding='cp949', errors='replace')):
            v = (r.get(col) or '').strip()
            if (op == '=' and v not in vals) or (op == '!=' and v in vals):
                continue
            try:
                x, y = float(r['WGS84경도']), float(r['WGS84위도'])
            except (KeyError, ValueError, TypeError):
                continue
            if 126.7 < x < 127.3 and 37.4 < y < 37.75:
                pts.append((x * KX, y * KY))
        notes.append(f'{fn} {len(pts) - n0:,}곳 ({col}{op}{",".join(sorted(vals))})')
    return np.array(pts), notes


def seoul_mask(lon, lat):
    import shapely
    from shapely.geometry import shape
    gj = json.load(open(GEO, encoding='utf-8'))
    polys = [shape(f['geometry']) for f in gj['features']
             if str(f['properties'].get('adm_cd2', f['properties'].get('adm_cd', ''))).startswith('11')
             or f['properties'].get('sidonm') == '서울특별시']
    assert len(polys) > 400, f'서울 행정동 수가 이상함: {len(polys)}'
    u = shapely.union_all(polys).buffer(0.0005)          # 경계 위 길이 빠지지 않게 약 50m 넓힘
    shapely.prepare(u)
    return shapely.contains_xy(u, lon, lat), len(polys)


def sample_points(A, E):
    """조각마다 20m 간격 점(조각 길이 / 20을 내림, 최소 1개, 가운데에 놓음: build_walk.py의 mark_safe와 같음)과 조각 가운데 점"""
    nx, ny = A['nx'] / 1e6, A['ny'] / 1e6
    eu, ev, goff, gxy = A['eu'], A['ev'], A['goff'], A['gxy'].reshape(-1, 2) / 1e6
    P, owner, mid = [], [], np.zeros((E, 2))
    for e in range(E):
        cs = np.vstack([[nx[eu[e]], ny[eu[e]]], gxy[goff[e]:goff[e + 1]], [nx[ev[e]], ny[ev[e]]]])
        xs, ys = cs[:, 0] * KX, cs[:, 1] * KY
        seg = np.hypot(np.diff(xs), np.diff(ys)); cum = np.concatenate([[0], np.cumsum(seg)]); tot = cum[-1]
        k = max(1, int(tot // STEP))
        q = (np.arange(k) + 0.5) / k * tot
        i = np.minimum(np.searchsorted(cum, q, side='right') - 1, len(seg) - 1)
        t = np.where(seg[i] > 0, (q - cum[i]) / np.where(seg[i] > 0, seg[i], 1), 0)
        P.append(np.c_[xs[i] + (xs[i + 1] - xs[i]) * t, ys[i] + (ys[i + 1] - ys[i]) * t]); owner.append(np.full(k, e))
        h = len(cs) // 2
        mid[e] = cs[h] if len(cs) % 2 else (cs[h - 1] + cs[h]) / 2
    return np.vstack(P), np.concatenate(owner), mid


def main():
    t0 = time.time()
    meta = json.load(open(os.path.join(APPD, 'walk_meta.json'), encoding='utf-8'))
    raw = gzip.open(os.path.join(APPD, 'walk.bin.gz')).read()
    A = {nm: np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder('<'), count=n, offset=o) for nm, dt, o, n in meta['arrays']}
    ef = A['eflag']
    E = meta['E']
    P, owner, mid = sample_points(A, E)
    print(f'점 {len(P):,}, {time.time() - t0:.0f}초', flush=True)
    sp, notes = safe_points()
    d, _ = cKDTree(sp).query(P, k=1, distance_upper_bound=RADIUS)
    total = np.bincount(owner, minlength=E)
    inside = np.bincount(owner, weights=(d <= RADIUS).astype(float), minlength=E)
    safe = inside >= SHARE * np.maximum(total, 1)
    inseoul, npoly = seoul_mask(mid[:, 0], mid[:, 1])
    out = (safe.astype(np.uint8) * 1) | ((~inseoul).astype(np.uint8) * 2)
    v6safe = (ef & 64) > 0
    bad = int((safe & ~v6safe).sum())
    lens = A['elen']
    rep = {'made': time.strftime('%Y-%m-%d %H:%M'), 'script': 'scripts/taxi/build_walk_safe_cb.py', 'E': int(E),
           'bits': {'1': '안전(CCTV 및 비상벨 40m 안이 조각의 절반 이상)', '2': '서울 밖(안전시설 자료 없음)'},
           'safeSource': notes, 'seoulPolygons': npoly,
           'safe_edges': int(safe.sum()), 'v6_safe_edges': int(v6safe.sum()), 'safe_not_in_v6': bad,
           'outside_edges': int((~inseoul).sum()),
           'safe_len_share_in_seoul': round(float(lens[safe & inseoul].sum() / lens[inseoul].sum()), 4),
           'v6_safe_len_share_in_seoul': round(float(lens[v6safe & inseoul].sum() / lens[inseoul].sum()), 4)}
    with gzip.open(os.path.join(APPD, 'walk_safe_cb.bin.gz.tmp'), 'wb', compresslevel=9) as fh:
        fh.write(out.tobytes())
    os.replace(os.path.join(APPD, 'walk_safe_cb.bin.gz.tmp'), os.path.join(APPD, 'walk_safe_cb.bin.gz'))
    json.dump(rep, open(os.path.join(APPD, 'walk_safe_cb_meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    print(f'{time.time() - t0:.0f}초')
    # walk.bin 좌표는 1e-6도로 반올림돼 있어 40m 및 절반 경계에 걸친 조각 몇 개는 walk.bin 빌드와 다르게 나올 수 있음(27개 = 0.02% 안팎)
    assert bad <= 0.001 * max(int(safe.sum()), 1), f'CCTV와 비상벨 기준 안전인데 walk.bin 안심이 아닌 조각 {bad}개: 규칙이나 자료가 walk.bin과 다름'


if __name__ == '__main__':
    main()
