# -*- coding: utf-8 -*-
"""반딧불이 다음 노선 및 연장 후보: 공백 분석만

수요: 실시간 도시데이터(121곳, 6밤)의 장소별 00~03시 심야 인구(범위 중간값)와 비상주 인구.
공급: 장소 대표점(근사 좌표)에서 N버스 14개 노선 및 반딧불이01 정류소까지 거리, 500 m 안 01~03시 운행 수.
공백 지수 = 심야 비상주 인구 ÷ (500 m 안 01~03시 N버스 및 반딧불이 운행 수 + 1), 심야 비상주 2,000명 이상인 핫스폿만 순위를 매겨 상위 15곳.
후보 회랑(CORRIDORS 표)은 마디 행정동 사이 01~03시 생활이동 OD를 함께 냄.
새 노선이나 연장의 망 효과(승객, 시간 절감)는 여기서 계산하지 않음(R2 평가기에서 계산).

입력(읽기만)
  01_원천데이터/실시간_도시데이터/<밤>_밤/인구_<밤>.csv (20261129~20261204, 6밤), _장소목록.csv
  01_원천데이터/실시간_반딧불이로그/노선정보_20261204/정류소_113000009.csv 및 노선요약.json, <밤>_밤/반딧불이_위치.csv (4밤)
  01_원천데이터/노선정류소/data.go.kr-15000193_N노선_경유정류소_20261128.csv (심야A21 정류소: 참고 표시만)
  02_가공데이터/막차계산기/N버스_정류소_시각표.csv (N버스 14개 노선 2,100 정류소), 지하철역_N버스_연계.csv (역 좌표)
  02_가공데이터/2단계_노선재설계/data/stops.parquet (버스 정류소 좌표 및 행정동)
  02_가공데이터/심야수요_공백/동별_N노선.csv (행정동 이름)
  02_가공데이터/생활이동_OD_심야/v3/월별/od_night_2026{08,09,10}.csv.gz 및 meta_*.csv (밤 수), v3/밤별요약.csv (이상값 밤 확인)
출력: 04_실행파일_메모/결과메모/2단계_정책실험/반딧불이_다음노선_*.csv, 반딧불이_다음노선_후보.md, 반딧불이_다음노선_지도.png 및 반딧불이_다음노선_산점도.png
사용: python scripts/policy/firefly_next.py   (CPU만)
"""
import os

import pandas as pd

from firefly_next_data import OUT, PFX
from firefly_next_model import TOPN, build, congest_up
from firefly_next_plot import make_map, make_scatter
from firefly_next_report import NOTES, write_md


def save_csv(R):
    t = R['tab'].copy()
    cols = ['순위', 'AREA_CD', 'AREA_NM', '핫스폿', '공백지수', '심야비상주', '심야인구', '인구_하한', '인구_상한', '비상주_비율',
            '심야인구_평일', '심야인구_금', '금_평일_배수', '심야비상주_평일', '심야비상주_금', '감소_00to03', '보통이상_몫', '밤수', '자료점수',
            'N_최근접_m', 'N_최근접_정류소', 'N_노선수', 'N_노선', 'N_운행_0103', 'N_운행_0103_계획배차', '반딧_최근접_m', '반딧_최근접_정류소',
            '반딧_운행_0103', '운행합_0103', 'A21_500m안', '겹침', '상위15_유지', '대표점', '근사', 'lon', 'lat', 'adm_cd', '행정동']
    t[cols].to_csv(PFX + '_장소121.csv', index=False, encoding='utf-8-sig', float_format='%.4f')
    R['sens'].to_csv(PFX + '_민감도.csv', index=False, encoding='utf-8-sig')
    R['csum'].to_csv(PFX + '_회랑요약.csv', index=False, encoding='utf-8-sig', float_format='%.3f')
    cp = R['cpairs'][['회랑', '밤', '마디_i', '마디_j', '이웃', '합', 'T', 'C', 'W', 'O']]
    cp.to_csv(PFX + '_회랑OD.csv', index=False, encoding='utf-8-sig', float_format='%.2f')


def main():
    os.makedirs(OUT, exist_ok=True)
    R = build()
    R['up'] = congest_up(R['d'])
    R['notes'] = NOTES
    save_csv(R)
    png = (PFX + '_지도.png', PFX + '_산점도.png')
    make_map(R, png[0])
    make_scatter(R, png[1])
    write_md(R, PFX + '_후보.md', tuple(os.path.basename(p) for p in png))
    t = R['tab']
    pd.set_option('display.width', 250)
    print(t[t.순위 <= TOPN][['순위', 'AREA_NM', '공백지수', '심야비상주', 'N_최근접_m', 'N_노선', '운행합_0103', '반딧_최근접_m', '상위15_유지']].round(1).to_string())
    print('파일:', PFX + '_*.csv, _후보.md, _지도.png, _산점도.png')


if __name__ == '__main__':
    main()
