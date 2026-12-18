# 점검: 토요일 막차 뒤 첫 N버스 공백을 '정류소 첫차 예정 시각'의 출처별로 다시 잰다
# s1_lastbus_data.py는 정류소 첫차 예정 시각을 한 번(11/28 낮) 받은 값으로 계산한다. 이 값은 날마다 달라질 수 있어,
# 밤 로거(버스도착 API)가 그 밤 첫 조회 때 받은 firstTm으로도 같은 계산을 해 범위를 본다.
# 보정: 세 출처가 모두 같은 API 필드라, 공동배차 노선의 다른 쪽 기점 출발 차(N15 남태령, N13 복정)를 함께 빠뜨린다.
#     그래서 출처마다 같은 밤의 로거 위치 기록으로 본 '처음 통과 시각'(firstpass_logger.py)과 비교해 더 이른 쪽을 쓴다.
#     (API 낮 값은 11/28(토) 밤 위치 기록으로 보정. 위치 기록은 약 8분 간격이라 통과 시각을 늦게 잡는 쪽이다.)
# 공백 정의(s1_lastbus_data.py와 같음): 역 400m 안 N버스 정류소 가운데 하나라도 막차 시각에 이미 N버스가 다니기 시작했으면 0,
#     아니면 막차 뒤 가장 이른 첫차까지의 분. 배차 간격만큼의 기다림은 넣지 않는다.
# 입력(프로젝트 폴더): 02_가공데이터/막차계산기/N버스_정류소_시각표.csv, 지하철역_N버스_연계.csv,
#                     01_원천데이터/실시간_N버스로그/<날짜>_밤/도착_<날짜>.csv (첫 조회가 자정 전인 밤만 씀), 위치_<날짜>.csv
# 출력: 02_가공데이터/막차계산기/토요일공백_자료별.csv, 결과메모/1단계_토요일공백_범위_결과.txt (맨 아래에 덧붙임)
# 사용: python check_firsttm_gap.py
import csv, datetime as dt, glob, math, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.environ.get('PROJ') or os.path.dirname(HERE)
OUT = os.path.join(P, '02_가공데이터', '막차계산기')
MEMO = os.path.join(P, '04_실행파일_메모', '결과메모')
NEAR_M = 400
API_NIGHT = '20261128'          # 11/28(토) 낮에 받은 정류소 API 값 → 같은 날 밤 위치 기록으로 보정
sys.path.insert(0, HERE)
from firstpass_logger import first_pass, direction_starts   # noqa: E402


def dist_m(x1, y1, x2, y2):
    k = math.pi / 180
    a = math.sin((y2 - y1) * k / 2) ** 2 + math.cos(y1 * k) * math.cos(y2 * k) * math.sin((x2 - x1) * k / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def hm(s):  # 'HH:MM'(밤은 24 넘김) → 초
    if not s:
        return None
    h, m = s.split(':')[:2]
    return int(h) * 3600 + int(m) * 60


def api_t(s):  # '20261127232900' → 그 밤 기준 초(정오 전은 +24시간)
    if not s or len(s) < 14:
        return None
    h, m = int(s[8:10]), int(s[10:12])
    if h < 12:
        h += 24
    return h * 3600 + m * 60


def gap_after(last, fb, lb):
    if last is None or not fb:
        return None
    if min(fb) <= last <= max(lb or fb):
        return 0
    after = [t for t in fb if t >= last]
    return (min(after) - last) if after else None


stops = list(csv.DictReader(open(os.path.join(OUT, 'N버스_정류소_시각표.csv'), encoding='utf-8-sig')))
link = list(csv.DictReader(open(os.path.join(OUT, '지하철역_N버스_연계.csv'), encoding='utf-8-sig')))

# 밤마다 첫 조회의 firstTm (자정 전에 시작한 밤만)
raw = {'정류소 API(11/28 낮 한 번)': {(s['노선'], s['ARS'], s['순번']): hm(s.get('첫차예정_API', s['첫차예정'])) for s in stops}}
night_of = {'정류소 API(11/28 낮 한 번)': API_NIGHT}
for d in sorted(glob.glob(os.path.join(P, '01_원천데이터', '실시간_N버스로그', '*_밤'))):
    night = os.path.basename(d)[:8]
    fs = glob.glob(os.path.join(d, '도착_*.csv'))
    if not fs:
        continue
    first, start = {}, None
    with open(fs[0], encoding='utf-8-sig', newline='') as fh:
        rd = csv.reader(fh)
        h = next(rd)
        ix = {k: i for i, k in enumerate(h)}
        for r in rd:
            if len(r) < len(h):
                continue
            if start is None:
                start = r[ix['poll_time']]
            k = (r[ix['route']], r[ix['arsId']], r[ix['staOrd']])
            if k not in first:
                first[k] = api_t(r[ix['firstTm']])
    if not start or start[11:13] < '20':      # 자정 뒤에 시작한 밤은 firstTm이 다음 날 값이라 뺌
        print(f'{night}: 첫 조회 {start}: 자정 전에 시작하지 않아 뺌')
        continue
    wd = '월화수목금토일'[dt.date(int(night[:4]), int(night[4:6]), int(night[6:])).weekday()]
    nm = f'로거 {int(night[4:6])}/{int(night[6:])}({wd}) 밤 첫 조회'
    raw[nm] = first
    night_of[nm] = night

# 같은 밤 위치 기록으로 보정: 둘 중 이른 쪽(위치 기록은 통과를 늦게 잡는 쪽이라, 더 이르면 API가 늦은 것)
FP = first_pass(P, starts=direction_starts(stops))
stop_keys = {(s['노선'], s['ARS'], s['순번']) for s in stops}
sources, fixinfo = {}, {}
for name, ft in raw.items():
    obs = FP.get(night_of[name], {}).get('first', {})
    ft2, n1, n20, nnew = {}, 0, 0, 0
    for k in set(ft) | stop_keys:
        v = ft.get(k)
        o = obs.get((k[0], int(k[2]))) if str(k[2]).isdigit() else None
        vals = [x for x in (v, o) if x is not None]
        if vals:
            ft2[k] = min(vals)
        if v is not None and o is not None and o < v:
            n1 += 1
            n20 += (v - o >= 1200)
        elif v is None and o is not None:
            nnew += 1
    nm2 = f'{name}, 위치 보정'
    sources[nm2] = ft2
    fixinfo[nm2] = (name, night_of[name], n1, n20, nnew)

rows = []
res, res0 = {}, {}
for r in link:
    if r.get('서울안') != 'Y' or r.get(f'{NEAR_M}m안_N정류소수') in ('', '0', None):
        continue
    x, y = float(r['경도']), float(r['위도'])
    near = [s for s in stops if abs(float(s['경도']) - x) < 0.006 and abs(float(s['위도']) - y) < 0.005
            and dist_m(float(s['경도']), float(s['위도']), x, y) <= NEAR_M]
    lb = [hm(s['막차예정']) for s in near if s['막차예정']]
    sat, wk = hm(r['토요일막차(마지막출발)']), hm(r['평일막차(마지막출발)'])
    for name, ft in sources.items():
        fb = [v for v in (ft.get((s['노선'], s['ARS'], s['순번'])) for s in near) if v is not None]
        fb0 = [v for v in (raw[fixinfo[name][0]].get((s['노선'], s['ARS'], s['순번'])) for s in near) if v is not None]
        g, gw = gap_after(sat, fb, lb), gap_after(wk, fb, lb)
        g0, gw0 = gap_after(sat, fb0, lb), gap_after(wk, fb0, lb)
        res.setdefault(name, {})[r['역사명']] = (g, gw)
        res0.setdefault(name, {})[r['역사명']] = (g0, gw0)
        m = lambda v: '' if v is None else round(v / 60)
        rows.append([r['역사명'], r['호선'], name, m(g), m(gw), m(g0), m(gw0)])
with open(os.path.join(OUT, '토요일공백_자료별.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['역사명', '호선', '첫차시각_출처', '토요일_막차뒤_첫N버스까지(분)', '평일_막차뒤_첫N버스까지(분)',
                '보정전_토요일(분)', '보정전_평일(분)'])
    w.writerows(rows)
KST = dt.timezone(dt.timedelta(hours=9))
lines = [f'=== 1단계 점검: 토요일 막차 공백을 첫차 시각 출처별로 다시 재기 + 로거 위치로 첫차 보정  {dt.datetime.now(KST):%Y-%m-%d %H:%M} ===',
         f'대상: {NEAR_M}m 안에 N버스 정류소가 있는 서울 역 {len(next(iter(res.values())))}곳. 막차는 서울교통공사 시각표(s1_lastbus_data.py와 같음)',
         '보정: 출처마다 같은 밤 로거 위치 기록의 처음 통과 시각(firstpass_logger.py)이 더 이르면 그 값을 씀']
allsets = []
for name, d in res.items():
    src, night, n1, n20, nnew = fixinfo[name]
    g = [v[0] / 60 for v in d.values() if v[0] is not None and v[0] > 0]
    gw = [v[1] / 60 for v in d.values() if v[1] is not None and v[1] > 0]
    s30 = sorted(((round(v[0] / 60), k) for k, v in d.items() if v[0] is not None and round(v[0] / 60) >= 30), reverse=True)
    d0 = res0[name]
    s30b = sorted(((round(v[0] / 60), k) for k, v in d0.items() if v[0] is not None and round(v[0] / 60) >= 30), reverse=True)
    gone = sorted({k for _, k in s30b} - {k for _, k in s30})
    allsets.append({k for _, k in s30})
    lines.append(f'[{name}] 토요일 공백 역 {len(g)}곳(중앙값 {statistics.median(g) if g else 0:.0f}분), 30분 이상 {len(s30)}곳, 평일 {len(gw)}곳: '
                 + ', '.join(f'{k}({m}분)' for m, k in s30))
    before = dict((k, m) for m, k in s30b)
    gone_txt = ', '.join(f'{k}({before[k]}분→' + ('-' if d[k][0] is None else str(round(d[k][0] / 60))) + '분)' for k in gone) or '없음'
    lines.append(f'   보정({night[4:6]}/{night[6:]} 밤 위치): API보다 이른 통과 {n1}곳(20분 이상 {n20}곳), API에 없던 정류소 {nnew}곳 → '
                 f'보정 전 30분 이상 {len(s30b)}곳에서 빠진 역: {gone_txt}')
common = set.intersection(*allsets) if allsets else set()
lines.append(f'모든 출처에서 30분 이상인 역 {len(common)}곳: ' + ', '.join(sorted(common)))
lines.append('주의: 막차는 서울교통공사 노선만 봄. 공백은 N버스가 다니기 시작했는지만 보고 배차 간격만큼의 기다림은 넣지 않음.')
lines.append('출력: 02_가공데이터\\막차계산기\\토요일공백_자료별.csv (보정 전 값도 함께)')
print('\n'.join(lines))
with open(os.path.join(MEMO, '1단계_토요일공백_범위_결과.txt'), 'a', encoding='utf-8') as fh:
    fh.write('\n'.join(lines) + '\n\n')
