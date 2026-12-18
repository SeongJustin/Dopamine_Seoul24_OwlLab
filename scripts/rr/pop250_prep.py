"""서울 생활인구(250m 격자, 내국인) → 격자별 밤 인구(01 및 02시 평균)
입력: 01_원천데이터/생활인구_250m/250_LOCAL_RESD_<날짜>.zip (서울 열린데이터광장 OA-22784; 출처: 서울특별시·KT, 서울시 통신데이터)
  각 파일의 01 및 02시 = 전날 밤. 11/21(토) 및 11/22(일) → 휴일 전날 밤(금 및 토), 11/24~27(화~금) → 평일 밤(월~목)
격자 번호 '다사XXXXYYYY' = 국가지점번호(UTM-K, EPSG:5179) 왼쪽 아래 모서리: X = 900,000 + XXXX×10, Y = 1,900,000 + YYYY×10 → 가운데 +125m
'*'(3명 이하 가림)는 2명으로 둠.
결과: pop/pop250_night.parquet (cell, x, y, lon, lat, adm8, pop_he, pop_wd)
사용: python3 -I pop250_prep.py <zip 폴더> <결과 폴더>
"""
import sys, os, io, zipfile, glob
import pandas as pd
from pyproj import Transformer

src, dst = sys.argv[1], sys.argv[2]
HE, WD = ('20261121', '20261122'), ('20261124', '20261125', '20261126', '20261127')
frames = []
for f in sorted(glob.glob(os.path.join(src, '250_LOCAL_RESD_*.zip'))):
    day = os.path.basename(f)[15:23]
    z = zipfile.ZipFile(f)
    name = [n for n in z.namelist() if n.lower().endswith('.csv')][0]
    raw = z.read(name)
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc); break
        except UnicodeDecodeError:
            continue
    d = pd.read_csv(io.StringIO(txt), dtype=str)
    cols = list(d.columns)
    c_t, c_adm, c_cell, c_pop = cols[1], cols[2], cols[3], cols[4]
    d = d[d[c_t].isin(['01', '02', '1', '2'])]
    pop = pd.to_numeric(d[c_pop].replace('*', '2'), errors='coerce').fillna(0.0)
    frames.append(pd.DataFrame({'day': day, 'cell': d[c_cell].values, 'adm8': d[c_adm].values, 'pop': pop.values}))
    print(day, name, cols[:6], len(d), round(float(pop.sum()) / 2))
P = pd.concat(frames)
P = P.groupby(['day', 'cell', 'adm8'], as_index=False)['pop'].mean()          # 01 및 02시 평균
he = P[P.day.isin(HE)].groupby(['cell', 'adm8'])['pop'].sum() / len(HE)
wd = P[P.day.isin(WD)].groupby(['cell', 'adm8'])['pop'].sum() / len(WD)
C = pd.concat([he.rename('pop_he'), wd.rename('pop_wd')], axis=1).fillna(0.0).reset_index()
ok = C.cell.str.match(r'^다사\d{8}$')
print('격자 번호 형식 맞음', int(ok.sum()), '/', len(C), '예외 예:', C.cell[~ok].head(3).tolist())
C = C[ok].copy()
C['x'] = 900000.0 + C.cell.str[2:6].astype(int) * 10 + 125.0
C['y'] = 1900000.0 + C.cell.str[6:10].astype(int) * 10 + 125.0
tr = Transformer.from_crs('EPSG:5179', 'EPSG:4326', always_xy=True)
C['lon'], C['lat'] = tr.transform(C.x.values, C.y.values)
os.makedirs(dst, exist_ok=True)
C.to_parquet(os.path.join(dst, 'pop250_night.parquet'))
print('격자', len(C), '밤 인구 합(만 명): 휴일 전날', round(C.pop_he.sum() / 1e4, 1), '평일', round(C.pop_wd.sum() / 1e4, 1))
print(C.sort_values('pop_he', ascending=False).head(3)[['cell', 'adm8', 'lon', 'lat', 'pop_he', 'pop_wd']].to_string())
