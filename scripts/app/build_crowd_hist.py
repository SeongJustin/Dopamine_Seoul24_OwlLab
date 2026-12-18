"""막차계산기 '지난 밤 이 시간 혼잡도' 자료(data/crowd_hist.json)

입력: 버스 위치 기록(서울시 버스위치정보 API를 밤마다 기록한 것)의 혼잡도 칸
  - N버스: 01_원천데이터/실시간_N버스로그/<날짜>_밤/위치_<날짜>.csv (노선마다 약 7.5분 간격, 밤 전체)
  - 일반 버스: 01_원천데이터/실시간_일반버스막차/<날짜>_밤/위치_<날짜>.csv (노선마다 막차 시간대만 3분 간격)
  congetion 3 여유, 4 보통, 5 혼잡, 6 매우혼잡(0은 정보 없음이라 뺌), isFullFlag 1 = 만차
묶음: 노선 × 밤 유형(he = 다음 날이 토, 일 또는 공휴일인 밤, wd = 그 밖의 밤. 앱 nightType과 같음) × 30분 칸(21:00부터 18칸)
출력 칸: [여유, 보통, 혼잡, 매우혼잡, 만차, 본 밤 수], 값은 위치 관측 수(같은 차를 여러 번 볼 수 있음)
쓰는 법: python scripts/app/build_crowd_hist.py [--out 03_결과물/3단계_막차계산기/data/crowd_hist.json]
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
APP = os.path.join(ROOT, '03_결과물', '3단계_막차계산기')
SRC = {'n': os.path.join(ROOT, '01_원천데이터', '실시간_N버스로그'), 'r': os.path.join(ROOT, '01_원천데이터', '실시간_일반버스막차')}
SLOT0, SLOTS = 21 * 60, 18


def night_type(day, holi):
    n = day + dt.timedelta(days=1)
    return 'he' if n.weekday() >= 5 or n.isoformat() in holi else 'wd'


def slot_of(ts):
    m = re.search(r' (\d\d):(\d\d)', ts)
    if not m:
        return -1
    t = int(m[1]) * 60 + int(m[2])
    if t < 12 * 60:
        t += 1440
    k = (t - SLOT0) // 30
    return k if 0 <= k < SLOTS else -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(APP, 'data', 'crowd_hist.json'))
    a = ap.parse_args()
    holi = set(json.load(open(os.path.join(APP, 'data', 'holidays.json'), encoding='utf-8'))['days'])
    acc, seen, nights, days = {}, {}, {'he': set(), 'wd': set()}, []
    for kind, base in SRC.items():
        for f in sorted(glob.glob(os.path.join(base, '*_밤', '위치_*.csv'))):
            day = dt.datetime.strptime(os.path.basename(os.path.dirname(f))[:8], '%Y%m%d').date()
            nt = night_type(day, holi)
            nights[nt].add(day)
            days.append(day)
            with open(f, encoding='utf-8-sig', newline='') as fh:
                for r in csv.DictReader(fh):
                    c = (r.get('congetion') or '').strip()
                    if c not in ('3', '4', '5', '6'):
                        continue
                    k = slot_of(r.get('poll_time') or '')
                    route = (r.get('route') or '').strip()
                    if k < 0 or not route:
                        continue
                    v = acc.setdefault(route, {}).setdefault(nt, {}).setdefault(k, [0, 0, 0, 0, 0, 0])
                    v[int(c) - 3] += 1
                    if (r.get('isFullFlag') or '').strip() == '1':
                        v[4] += 1
                    seen.setdefault((route, nt, k), set()).add(day)
    for (route, nt, k), ds in seen.items():
        acc[route][nt][k][5] = len(ds)
    out = {'about': '서울시 버스위치정보 API 기록의 혼잡도(여유, 보통, 혼잡, 매우혼잡)와 만차 표시를 노선 × 밤 유형 × 30분 칸으로 센 것',
           'from': min(days).isoformat(), 'to': max(days).isoformat(),
           'nights': {k: len(v) for k, v in nights.items()}, 'slot0': '21:00', 'slot_min': 30,
           'cols': ['여유', '보통', '혼잡', '매우혼잡', '만차', '본 밤 수'],
           'r': {rt: {nt: {str(k): v for k, v in sorted(s.items())} for nt, s in d.items()} for rt, d in sorted(acc.items())}}
    with open(a.out, 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(',', ':'))
    print(f"노선 {len(acc)}개, 밤 he {out['nights']['he']}, wd {out['nights']['wd']}, {out['from']}~{out['to']} → {a.out} ({os.path.getsize(a.out):,} B)")


if __name__ == '__main__':
    main()
