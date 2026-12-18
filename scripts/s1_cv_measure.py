# -*- coding: utf-8 -*-
"""N버스 배차 간격 고르기(변동계수 CV) 실측: 밤 로거 기록으로 잰다.

입력: 01_원천데이터/실시간_N버스로그/<날짜>_밤/위치_<날짜>.csv   (nbus_logger가 몇 분마다 받은 버스 위치)
      01_원천데이터/노선정류소/data.go.kr-15000193_N노선_기본정보_*.csv (계획 배차 간격)
방법:
  1) 버스(vehId)마다 위치를 시각(dataTm) 순으로 놓고, 위치 = 구간순번(sectOrd) + 구간 안 진행 비율(sectDist/fullSectDist)로 본다.
  2) 두 관측 사이에 위치가 k번째 정류소를 넘으면, 그 정류소를 지난 시각을 두 관측 사이에서 직선으로 나눠 추정한다.
     (두 관측 간격이 30분을 넘거나 위치가 줄면(새 운행 시작) 건너뛴다)
  3) 정류소마다 버스가 지난 시각의 간격(배차 간격)을 구해 평균, 표준편차 및 CV(표준편차÷평균)를 낸다(간격 4개 이상).
  4) 노선 및 밤마다 정류소 CV의 중앙값을 노선 CV로 본다. 평균 간격이 계획 간격의 0.75~1.3배를 벗어나면
     (버스를 놓쳐 간격이 길게 잡힌 것) '믿기 어려움'으로 표시하고 요약에서 뺀다. 기록이 5.5시간 안 되는 밤(끊긴 밤)도 뺀다.
출력: 02_가공데이터/1단계_배차간격/
  정류소별_CV.csv, 노선별_CV.csv(밤마다), 노선별_CV_요약.csv(믿을 만한 밤들의 중앙값: s1_optimize_runs.py가 읽음)
결과 메모: 04_실행파일_메모/결과메모/1단계_배차간격_결과.txt
사용: python s1_cv_measure.py
"""
import csv, datetime as dt, glob, os, re, statistics, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.dirname(HERE)
RAW = os.path.join(P, '01_원천데이터')
OUT = os.environ.get('S5_OUT') or os.path.join(P, '02_가공데이터', '1단계_배차간격')
MEMO = os.environ.get('S5_MEMO') or os.path.join(P, '04_실행파일_메모', '결과메모')
CITY = {'100100585': 'N37', '100100586': 'N26', '100100588': 'N62', '100100589': 'N61', '100100591': 'N30',
        '100100592': 'N16', '100100593': 'N13', '100100610': 'N15', '104000011': 'N31', '111000016': 'N75',
        '111000017': 'N72', '115000010': 'N64', '117000002': 'N51', '123000013': 'N73'}
NAME2ID = {v: k for k, v in CITY.items()}
MAX_GAP_MIN = 30
MIN_HW = 4
MIN_HOURS = 5.5   # 밤 기록이 이보다 짧으면(끊긴 밤 및 진행 중인 밤) 요약에서 뺀다


def tparse(s):
    s = (s or '').strip()
    if len(s) >= 14 and s[:14].isdigit():
        return dt.datetime.strptime(s[:14], '%Y%m%d%H%M%S')
    try:
        return dt.datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None


def plan_terms():
    fs = sorted(glob.glob(os.path.join(RAW, '노선정류소', 'data.go.kr-15000193_N노선_기본정보_*.csv')))
    out = {}
    if fs:
        for r in csv.DictReader(open(fs[-1], encoding='utf-8-sig')):
            if r['노선'] in NAME2ID and r['term'].strip().isdigit():
                out[r['노선']] = int(r['term'])
    return out


def passages(path):
    obs = defaultdict(list)
    polls = []
    for r in csv.DictReader(open(path, encoding='utf-8-sig')):
        rt = r.get('route')
        if rt not in NAME2ID:
            continue
        t = tparse(r.get('dataTm')) or tparse(r.get('poll_time'))
        pt = tparse(r.get('poll_time'))
        if pt:
            polls.append(pt)
        try:
            so = int(r['sectOrd'])
            full = float(r['fullSectDist'] or 0)
            part = float(r['sectDist'] or 0)
        except (KeyError, ValueError):
            continue
        if t is None:
            continue
        frac = min(max(part / full, 0.0), 0.999) if full > 0 else 0.0
        obs[(rt, r['vehId'])].append((t, so + frac))
    out = defaultdict(list)
    for (rt, veh), seq in obs.items():
        seq = sorted(set(seq))
        for (t1, p1), (t2, p2) in zip(seq, seq[1:]):
            if t2 <= t1 or p2 <= p1 or (t2 - t1).total_seconds() > MAX_GAP_MIN * 60:
                continue
            for k in range(int(p1) + 1, int(p2) + 1):
                tk = t1 + (t2 - t1) * ((k - p1) / (p2 - p1))
                out[(rt, k)].append((tk, veh))
    span = (min(polls), max(polls)) if polls else (None, None)
    return out, span


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(MEMO, exist_ok=True)
    terms = plan_terms()
    files = sorted(glob.glob(os.path.join(RAW, '실시간_N버스로그', '*_밤', '위치_*.csv')))
    stop_rows, route_rows = [], []
    for f in files:
        night = re.search(r'(\d{8})', os.path.basename(f)).group(1)
        ps, (p0, p1) = passages(f)
        hours = (p1 - p0).total_seconds() / 3600 if p0 else 0
        per_route = defaultdict(list)
        pooled = defaultdict(list)
        means = defaultdict(list)
        for (rt, k), lst in ps.items():
            lst.sort()
            # 같은 버스가 5분 안에 두 번 잡힌 것은 하나로
            clean = []
            for t, v in lst:
                if clean and clean[-1][1] == v and (t - clean[-1][0]).total_seconds() < 300:
                    continue
                clean.append((t, v))
            hw = [(b[0] - a[0]).total_seconds() / 60 for a, b in zip(clean, clean[1:])]
            if len(hw) < MIN_HW:
                continue
            m = statistics.mean(hw)
            sd = statistics.pstdev(hw)
            cv = sd / m if m > 0 else 0
            stop_rows.append([night, rt, NAME2ID[rt], k, len(hw), round(m, 1), round(sd, 1), round(cv, 3)])
            per_route[rt].append(cv)
            pooled[rt].extend(hw)
            means[rt].append(m)
        for rt in sorted(per_route):
            mh = statistics.median(means[rt])
            plan = terms.get(rt)
            ratio = mh / plan if plan else None
            ok = ratio is not None and 0.75 <= ratio <= 1.3 and hours >= MIN_HOURS
            pm = statistics.mean(pooled[rt])
            route_rows.append({'밤': night, '노선': rt, '노선_ID': NAME2ID[rt], '기록시간(시간)': round(hours, 1),
                               '정류소수': len(per_route[rt]), 'CV_정류소중앙값': round(statistics.median(per_route[rt]), 3),
                               'CV_묶음': round(statistics.pstdev(pooled[rt]) / pm, 3) if pm else '',
                               '평균배차(분)': round(mh, 1), '계획배차(분)': plan or '', '실측/계획': round(ratio, 2) if ratio else '',
                               '믿을만함': 'Y' if ok else 'N'})
    with open(os.path.join(OUT, '정류소별_CV.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['밤', '노선', '노선_ID', '정류소순번', '간격수', '평균간격(분)', '표준편차(분)', 'CV'])
        w.writerows(stop_rows)
    cols = ['밤', '노선', '노선_ID', '기록시간(시간)', '정류소수', 'CV_정류소중앙값', 'CV_묶음', '평균배차(분)', '계획배차(분)', '실측/계획', '믿을만함']
    with open(os.path.join(OUT, '노선별_CV.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(route_rows)
    summ = []
    for rt in sorted({r['노선'] for r in route_rows}):
        good = [r for r in route_rows if r['노선'] == rt and r['믿을만함'] == 'Y']
        if not good:
            continue
        summ.append({'노선': rt, '노선_ID': NAME2ID[rt], '밤수': len(good), '밤': ' '.join(r['밤'] for r in good),
                     'CV_정류소중앙값': round(statistics.median(r['CV_정류소중앙값'] for r in good), 3),
                     '평균배차(분)': round(statistics.median(r['평균배차(분)'] for r in good), 1), '계획배차(분)': good[0]['계획배차(분)']})
    with open(os.path.join(OUT, '노선별_CV_요약.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=['노선', '노선_ID', '밤수', '밤', 'CV_정류소중앙값', '평균배차(분)', '계획배차(분)'])
        w.writeheader()
        w.writerows(summ)
    allcv = [s['CV_정류소중앙값'] for s in summ]
    nights = sorted({r['밤'] for r in route_rows})
    bad = sorted({f"{r['밤']} {r['노선']}" for r in route_rows if r['믿을만함'] == 'N'})
    lines = [f'=== 배차 간격 고르기(CV) 실측  {dt.datetime.now():%Y-%m-%d %H:%M} ===',
             f'로거 밤 {len(nights)}개: ' + ', '.join(f"{n}({next((r['기록시간(시간)'] for r in route_rows if r['밤'] == n), 0)}시간)" for n in nights),
             f'믿을 만한 노선과 밤 조합으로 본 노선 CV(정류소 중앙값): 전체 중앙값 {statistics.median(allcv):.2f}' if allcv else '믿을 만한 자료 없음',
             '노선별: ' + ', '.join(f"{s['노선']} {s['CV_정류소중앙값']:.2f}({s['밤수']}밤)" for s in summ),
             f'뺀 노선과 밤 조합(기록이 {MIN_HOURS}시간 미만이거나 평균 간격이 계획의 0.75~1.3배 밖): {len(bad)}개' + (': ' + ', '.join(bad[:12]) if bad else ''),
             '참고: s1_optimize_runs.py는 이 요약의 노선별 값을 쓴다.',
             f'출력: {os.path.relpath(OUT, P)}']
    print('\n'.join(lines), flush=True)
    with open(os.path.join(MEMO, '1단계_배차간격_결과.txt'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n\n')
    if not summ:
        sys.exit(1)


if __name__ == '__main__':
    main()
