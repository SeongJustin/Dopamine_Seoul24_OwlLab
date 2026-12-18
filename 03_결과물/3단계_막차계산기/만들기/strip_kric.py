# -*- coding: utf-8 -*-
"""transit.json.gz에서 철도산업정보센터(KRIC) 역별 열차시각표로 만든 운행을 뺌.

KRIC 이용약관 제17조 2항은 KRIC에서 얻은 정보를 사전 승낙 없이 제3자가 이용하게 하는 것을 막음.
앱은 공개 사이트와 앱 묶음으로 나가므로 KRIC 시각표(도시 및 광역철도 10개 노선)를 넣지 않음.
- 노선 항목(id가 'K'로 시작하는 subway)을 통째로 뺌: 운행뿐 아니라 KRIC 열차를 이어 만든 정차역 순서(stops)도
  KRIC에서 얻은 정보임. 노선 번호는 앱이 읽을 때 새로 매기므로 다른 자료와 어긋나지 않음.
- 정류소(stops) 및 역(stations)은 그대로 둠: 정류소 수가 바뀌지 않게(multimodal.js는 정류소 수로 택시 표를 맞춰 봄).
  역 이름과 위치는 서울 열린데이터광장 역사 마스터 및 OpenStreetMap에서 온 것이라 남겨도 됨(경로에는 걸어서만 이어짐).
- src.rail은 비움.

사용: python strip_kric.py <transit.json.gz> <새 transit.json.gz>
"""
import gzip
import json
import sys

src, dst = sys.argv[1], sys.argv[2]
with gzip.open(src, 'rt', encoding='utf-8') as f:
    d = json.load(f)
isK = lambda r: r['id'].startswith('K') and r.get('mode') == 'subway'
K = [r for r in d['routes'] if isK(r)]
n_r, n_t = len(K), sum(len(v) for r in K for v in r.get('tripsByDay', {}).values())
d['routes'] = [r for r in d['routes'] if not isK(r)]
d['src']['rail'] = None
with gzip.open(dst, 'wt', encoding='utf-8', compresslevel=9) as f:
    json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
print(f'KRIC 노선 {n_r}개(운행 {n_t}개)를 뺌, 남은 노선 {len(d["routes"])}개, 정류소 {len(d["stops"])}개 -> {dst}')
