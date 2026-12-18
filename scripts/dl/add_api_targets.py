# -*- coding: utf-8 -*-
"""딥러닝 대상표에 TOPIS 최근 30일 API 파일(<OA-ID>_API_최근30일_20261203_전체.csv.gz)의 주간 파일 뒤 날짜를 붙임

주간 파일은 11/22까지라서, API에만 있는 11/23~11/28(구간시간은 11/26까지)을 같은 열 이름으로 바꿔 대상표 폴더에
'API_<첫날>-<끝날>.parquet'로 더한다(build_targets.py와 같은 거르기: 승차 및 운행 = N버스 정류소의 모든 노선, 재차 및 구간시간 = N노선).
같은 날짜가 이미 대상표에 있으면 그 날짜는 넣지 않는다. 그 뒤 build_panel.py 및 build_tt_panel.py를 다시 돌리면 시험 밤이 늘어남.
"""
import glob, os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_targets as bt

API = {
    '승차': ('승차인원_TOPIS', 'OA-21219', {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'STOPS_ID': '정류장_ID', 'RDS_PSNG': '승차_승객_수',
                                         'STOPS_SEQ': '정류장_순서', **{f'RDS_PSNG_{h:02d}': f'승차_승객_수_{h:02d}시' for h in range(24)}}),
    '운행': ('운행횟수_TOPIS', 'OA-21220', {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'STOPS_ID': '정류장_ID', 'BUS_OPR': '버스운행횟수',
                                         'STOPS_SEQ': '정류장_순서', **{f'BUS_OPR_{h:02d}': f'버스운행횟수_{h:02d}시' for h in range(24)}}),
    '재차': ('구간승객수_TOPIS', 'OA-21218', {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'DPTRE_STOPS_ID': '출발_정류장_ID',
                                          'ARVL_STOPS_ID': '도착_정류장_ID', 'STOPS_SEQ': '정류장_순서', 'RDS_TNOPE_DAY': '재차인원합_일',
                                          **{f'RDS_TNOPE_{h:02d}': f'재차인원합_{h}시' for h in range(24)}}),
    '구간시간': ('구간운행시간_TOPIS', 'OA-21217', {'CRTR_DD': '기준_날짜', 'RTE_ID': '노선_ID', 'DPTRE_STOPS_ID': '출발_정류장_ID',
                                             'ARVL_STOPS_ID': '도착_정류장_ID', 'OPR_HR': '운행시간', 'DPTRE_STOPS_SEQ': '출발_정류장_순서',
                                             'ARVL_STOPS_SEQ': '도착_정류장_순서', **{f'OPR_HR_{h:02d}': f'운행시간_{h:02d}시' for h in range(24)}}),
}


def main():
    stops = bt.n_stops()
    for key, (folder, sid, ren) in API.items():
        p = os.path.join(bt.RAW, folder, f'{sid}_API_최근30일_{os.environ.get("API_DATE", "20261203")}_전체.csv.gz')   # API_DATE로 받은 날을 고름
        if not os.path.exists(p):
            bt.log(f'[add_api] {key}: 파일 없음'); continue
        od = os.path.join(bt.OUT, key)
        have = set()
        for f in glob.glob(os.path.join(od, '*.parquet')):
            if os.path.basename(f).startswith('API_'):
                continue
            have |= set(pd.read_parquet(f, columns=['기준_날짜'])['기준_날짜'].astype(str).str[:8].unique())
        df = pd.read_csv(p, dtype=str, encoding='utf-8-sig').rename(columns=ren)
        df['기준_날짜'] = df['기준_날짜'].str[:8]
        col, how = bt.SETS[key][2], bt.SETS[key][3]
        keep = stops if how == 'stops' else set(bt.CITY)
        df = df[df[col].isin(keep) & ~df['기준_날짜'].isin(have)].drop_duplicates()
        if df.empty:
            bt.log(f'[add_api] {key}: 새 날짜 없음'); continue
        for c in df.columns:
            if c in bt.ID_COLS:
                continue
            v = pd.to_numeric(df[c], errors='coerce')
            df[c] = v.astype('int16') if c == '정류장_순서' and v.notna().all() and v.max() < 32000 else v.astype('float32')
        # 0인 시간 칸은 주간 파일처럼 빈 칸(NaN)으로(구간시간은 0 = 운행 없음이라 그대로 둠: build_tt_panel이 0을 뺌)
        if key in ('승차', '운행', '재차'):
            hc = [c for c in df.columns if c.endswith('시')]
            df[hc] = df[hc].where(df[hc] != 0)
        d0, d1 = df['기준_날짜'].min(), df['기준_날짜'].max()
        fn = os.path.join(od, f'API_{d0[:4]}.{d0[4:6]}.{d0[6:]}-{d1[4:6]}.{d1[6:]}.parquet')
        for old in glob.glob(os.path.join(od, 'API_*.parquet')):
            os.replace(old, old + '.이전')
        df.to_parquet(fn, index=False)
        bt.log(f'[add_api] {key}: {d0}~{d1} {len(df):,}줄 → {os.path.basename(fn)} (대상표에 이미 있던 날짜 {len(have)}일은 뺌)')


if __name__ == '__main__':
    main()
