"""생활인구 밤 인구 v1(11월 중 6일), v2(8/1~10/30 밤 전부), 견고성 판(v2_y12, v2_dec25)을 견줌

하는 일
  1) 격자 인구 상관: 격자(cell)마다 행정동별 값을 더한 밤 인구(휴일 전날, 평일, 두 밤 평균)로 피어슨(그대로, log1p) 및 스피어만 상관.
     한쪽에만 있는 격자는 0명으로 둠.
  2) 동 사이로 옮겨 간 인구 비율: 동마다 인구 비율 s_d(동 합 ÷ 서울 합)를 두 판에서 구해 ½ Σ|s_d(가) − s_d(나)| (= 분포를 맞추려면 옮겨야
     하는 인구 비율, 상이 지수). 동은 R2가 쓰는 것과 같은 공간 동(격자 가운데가 든 행정동, pop_cells_dong[_<판>].parquet)과,
     자료 안 행정동 코드(adm8) 두 가지로 셈. 비율이 가장 많이 는 동과 준 동도 찍음.
  3) 평가기 표본점(dong_pts_pop[_<판>]): 동마다 앞 6점(평가기 K = 6)이 옮겨 간 거리.
입력: 02_가공데이터/2단계_노선재설계/data/pop250_night[_<판>].parquet, pop_cells_dong[_<판>].parquet, dong_pts_pop[_<판>].parquet
출력: 화면(마크다운 표). 파일은 쓰지 않음.
출처: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m 격자)
사용: python scripts/rr/pop_v2_compare.py [판 짝 …]   (기본: v1:v2 v2:v2_y12 v2:v2_dec25 v1:v2_y12)
"""
import os, sys
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RRD = os.path.join(os.path.dirname(os.path.dirname(HERE)), '02_가공데이터', '2단계_노선재설계', 'data')


def sfx(v):
    return '' if v == 'v1' else f'_{v}'


def load(v):
    P = pd.read_parquet(os.path.join(RRD, f'pop250_night{sfx(v)}.parquet'))
    P['adm8'] = P.adm8.astype(str).str.strip()
    P['pop'] = (P.pop_he + P.pop_wd) / 2.0
    cells = P.groupby('cell')[['pop_he', 'pop_wd', 'pop']].sum()
    adm = P.groupby('adm8')[['pop_he', 'pop_wd', 'pop']].sum()
    pc_f = os.path.join(RRD, f'pop_cells_dong{sfx(v)}.parquet')
    dong = pd.read_parquet(pc_f).groupby('dong')[['pop_he', 'pop_wd', 'pop']].sum() if os.path.exists(pc_f) else None
    pt_f = os.path.join(RRD, f'dong_pts_pop{sfx(v)}.parquet')
    pts = pd.read_parquet(pt_f) if os.path.exists(pt_f) else None
    return {'cells': cells, 'adm': adm, 'dong': dong, 'pts': pts, 'tot': P[['pop_he', 'pop_wd']].sum()}


def dissim(a, b, col):
    s = pd.concat([a[col], b[col]], axis=1, keys=['a', 'b']).fillna(0.0)
    s = s / s.sum()
    d = s.b - s.a
    return 0.5 * float(d.abs().sum()), d


def compare(va, vb, names):
    A, B = load(va), load(vb)
    L = [f'### {va} 대 {vb}', '',
         f"- 서울 밤 인구 합(만 명): 휴일 전날 {A['tot'].pop_he / 1e4:.1f} → {B['tot'].pop_he / 1e4:.1f}, 평일 {A['tot'].pop_wd / 1e4:.1f} → {B['tot'].pop_wd / 1e4:.1f}",
         f"- 격자 수: {len(A['cells'])} → {len(B['cells'])} (한쪽에만 있는 격자 {len(A['cells'].index.symmetric_difference(B['cells'].index))}개, 그 인구 비율 "
         f"{(A['cells'].reindex(A['cells'].index.difference(B['cells'].index))['pop'].sum() / A['cells']['pop'].sum() * 100):.2f}%, "
         f"{(B['cells'].reindex(B['cells'].index.difference(A['cells'].index))['pop'].sum() / B['cells']['pop'].sum() * 100):.2f}%)", '',
         '| 밤 | 격자 피어슨 | 격자 피어슨(log1p) | 격자 스피어만 | 동 사이 옮겨 간 비율(공간 동) | 동 사이 옮겨 간 비율(자료 행정동 코드) | 격자 사이 옮겨 간 비율 |',
         '|---|---|---|---|---|---|---|']
    big = None
    for col, nm in (('pop_he', '휴일 전날'), ('pop_wd', '평일'), ('pop', '두 밤 평균')):
        C = pd.concat([A['cells'][col], B['cells'][col]], axis=1, keys=['a', 'b']).fillna(0.0)
        pr = float(np.corrcoef(C.a, C.b)[0, 1]); pl = float(np.corrcoef(np.log1p(C.a), np.log1p(C.b))[0, 1])
        sp = float(C.a.rank().corr(C.b.rank()))
        dd = dissim(A['dong'], B['dong'], col)[0] if A['dong'] is not None and B['dong'] is not None else float('nan')
        da, _ = dissim(A['adm'], B['adm'], col)
        dc, _ = dissim(A['cells'], B['cells'], col)
        L.append(f'| {nm} | {pr:.4f} | {pl:.4f} | {sp:.4f} | {dd * 100:.2f}% | {da * 100:.2f}% | {dc * 100:.2f}% |')
        if col == 'pop' and A['dong'] is not None and B['dong'] is not None:
            big = dissim(A['dong'], B['dong'], col)[1]
    if big is not None:
        up = big.sort_values(ascending=False).head(5); dn = big.sort_values().head(5)
        L += ['', '- 비율이 가장 늘어난 동(두 밤 평균, %p): ' + ', '.join(f"{names.get(k, k)} {v * 100:+.3f}" for k, v in up.items()),
              '- 비율이 가장 줄어든 동: ' + ', '.join(f"{names.get(k, k)} {v * 100:+.3f}" for k, v in dn.items())]
    if A['pts'] is not None and B['pts'] is not None:
        M = A['pts'].merge(B['pts'], on=['dong', 'k'], suffixes=('_a', '_b'))
        M = M[M.k < 6]
        dist = np.hypot(M.x_a - M.x_b, M.y_a - M.y_b)
        L += [f'- 평가기 표본점(동마다 앞 6점, {len(M)}점): 그대로 {float((dist < 1).mean()) * 100:.1f}%, 옮긴 거리 중앙값 {float(np.median(dist)):.0f}m, '
              f'평균 {float(dist.mean()):.0f}m, 250m 넘게 {float((dist > 250).mean()) * 100:.1f}%, 1km 넘게 {float((dist > 1000).mean()) * 100:.1f}%']
    return L + ['']


def main():
    pairs = [p.split(':') for p in sys.argv[1:]] or [['v1', 'v2'], ['v2', 'v2_y12'], ['v2', 'v2_dec25'], ['v1', 'v2_y12']]
    names = {}
    gp = os.path.join(os.path.dirname(RRD), 'out', 'od_gap_pop.csv')
    if os.path.exists(gp):
        g = pd.read_csv(gp, dtype={'o': str, 'd': str}, usecols=['o', 'o_nm', 'd', 'd_nm'])
        names = dict(zip(g.o, g.o_nm)); names.update(dict(zip(g.d, g.d_nm)))
    out = ['출처: 서울특별시·KT, 서울시 통신데이터(서울 생활인구 250m 격자)', '']
    for a, b in pairs:
        out += compare(a, b, names)
    print('\n'.join(out))


if __name__ == '__main__':
    main()
