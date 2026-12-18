# 막차계산기용 일반(주간) 버스 밤 운행표 추정
# 사용: python build_rbus.py <노선기본정보 xlsx> <노선별정류소정보 xlsx> <holidays.json> <out.json> <검산 csv>
#        --sect <OA-21217 주간 zip ...> --cnt <OA-21220 주간 zip ...> [--sh <버스 승하차 인원 월 csv>] [--nowin]
# 방법
# - 노선 및 정류소 순서: 서울시 버스노선별정류소정보(OA-1095), 기점 첫차 및 막차: 서울시 버스노선기본정보(OA-15066).
#   간선, 지선, 순환, 광역, 마을만(N, 공항, 한강 및 관광 제외), 기점 막차가 18시 전인 노선(출퇴근 전용 등)과 새벽 전용 노선(새벽A148 등,
#   첫차 및 막차가 3시간 안)은 뺌.
# - 정류소 사이 걸리는 시간: TOPIS 노선 구간 시간대별 운행시간(OA-21217, 주간 파일)의 요일 유형(평일, 토요일 및 휴일)별 중앙값.
#   차가 그 구간에 있는 시각의 시간 칸 값을 쓰고, 없으면 밤(22, 23 및 00시) 중앙값 → 하루 값×0.9 → 다른 요일 유형 → OA-1095에 빠진
#   정류소를 거치는 TOPIS 구간을 이어 붙임 → 거리(시속 22km+20초).
# - 기점 출발: 마지막 출발 = 노선 기본정보의 막차 시각. 그 요일 유형의 마지막 운행 칸(TOPIS 정류장별 운행횟수 OA-21220)이 막차 시각의
#   시간 칸보다 이르면 그 칸 안으로 당김(늦추지는 않음: 칸 끝에서 배차 절반 앞, 앞 칸 배차로 그 칸 대수가 이어 지나는 때보다 늦지 않게).
#   앞 출발은 시간 칸마다 그 칸 평균 운행횟수로 배차를 잡아 거꾸로 채움. 막차가 있는 칸은 그 칸 대수만큼만(막차에서 '칸 처음 앞 앞 칸 배차
#   절반'까지를 대수로 나눈 간격, 앞 칸보다 잦게는 하지 않음). 대수와 마지막 칸은 기점이 아니라 다음 정류소들(2~8번째)의 중앙값:
#   TOPIS는 기점에서 들어오는 차까지 세어 2~3배로 나오거나(광진01, 성북14-2) 적게 세는(7613 및 8774) 노선이 많음.
#   기점 운행이 없는 요일 유형(출퇴근 노선의 주말 등)은 만들지 않음.
# - 정류소별 막차 보정: 날짜마다 그 정류소에 마지막으로 차가 지난 시간 칸(운행일 기준, 00 및 01시 칸은 자정 넘은 운행)의 중앙값 끝을
#   lastBoard로 둠: 그보다 늦은 차편은 그 정류소에서 타지 않는 것으로(막차를 늦게 안내하지 않게).
#   마지막 칸이 날짜 80% 넘게 같은 보통 정류소는 그 칸 대수와 앞 칸 배차로 막차가 칸 안 어디쯤인지 봐서(칸 처음 + 대수×배차 + 5분)
#   lastBoard를 그만큼 앞당김(칸 끝(59분)까지 태우지 않게). 날짜가 10일 넘는 요일(평일)에 중앙값 칸보다 일찍 끝난 날이 25% 넘는
#   정류소는 하위 25% 칸 끝까지만(날짜마다 마지막 칸이 흩어진 곳: 750B 상도터널.상도동 및 5516 대학동고시촌입구).
# - 차편째 앞당기기: 같은 방향의 밤 운행이 보통인 정류소 어디서든 lastBoard(칸 끝 기준) - 1분을 넘는 차편은 그만큼 차편 전체를 당김.
#   30분 넘게 당겨야 하는 차편은 뺌. 칸 안 막차 위치를 넘는 만큼은 10분까지 더 당김. 당긴 차편이 앞 차편과 어느 정류소에서든 3분 안으로
#   붙으면 뺌(당기지 않은 차편은 1분: 순서 지키기).
# - 밤 운행 없음: 날짜 절반 넘게 밤 운행이 없거나, 그 요일 TOPIS에 없거나, 20~24시 운행횟수가 방향 중앙값의 30% 미만인 정류소.
#   다만 앞뒤 정류소는 보통이고 날마다 늦게까지 세며 밤 승하차도 있는 정류소(순천향대학병원.한남오거리 등)와, 밤 승하차가
#   보통 정류소보다 많은 노선 기점(종로03 낙산공원 등)은 막지 않고 'fewByDay'로 표시: 앱이 '손을 들어 주세요' 안내.
# - 방향: 노선 기본정보의 종점명과 같은 정류소(가운데에 가까운 것)에서 나눔. 못 찾으면 기점에서 가장 먼 정류소.
# - 검산: 보정 전 추정 시각이 날짜별 마지막 칸 안에 드는지, 몇 분 어긋나는지(정류소마다)를 <검산 csv>와 화면에 냄.

import datetime as dt, json, math, sys, zipfile, collections
import numpy as np, pandas as pd, openpyxl

args = sys.argv[1:]
def opt(name):
    if name not in args:
        return []
    i = args.index(name); out = []
    for a in args[i + 1:]:
        if a.startswith('--'):
            break
        out.append(a)
    return out
pos = [a for a in args[:min([args.index(x) for x in ('--sect', '--cnt', '--sh') if x in args] or [len(args)])]]
BASIC, SEQ, HOL, OUT, CHK = pos[:5]
SECT_ZIPS, CNT_ZIPS, SH_CSV = opt('--sect'), opt('--cnt'), opt('--sh')
TYPES = {'간선', '지선', '순환', '광역', '마을'}
DAYS = ('평일', '토요일', '휴일')
START_H = 17                                # 이 시각(시) 뒤 기점 출발만 만듦(밤 계산에 필요한 만큼)

hol = set(json.load(open(HOL, encoding='utf-8'))['days'])
def daytype(s):
    d = dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    if d.isoformat() in hol or d.weekday() == 6:
        return '휴일'
    return '토요일' if d.weekday() == 5 else '평일'
SVC = lambda h: h if h >= 4 else h + 24      # 운행일 기준 시간 칸(00시 → 24)

# ---------- 노선 ----------
def xrows(p):
    ws = openpyxl.load_workbook(p, read_only=True).worksheets[0]
    it = ws.iter_rows(values_only=True); hdr = next(it)
    return [dict(zip(hdr, r)) for r in it]
basic = {}
for b in xrows(BASIC):
    if b.get('노선번호') and b.get('막차시간'):
        basic.setdefault(str(b['노선번호']), b)
seqs = collections.defaultdict(list)
for r in xrows(SEQ):
    if r.get('ROUTE_ID'):
        seqs[str(r['ROUTE_ID'])].append(r)
def hm(s):
    h, m = map(int, str(s).split(':')[:2]); t = h * 60 + m
    return t + 1440 if t < 240 else t
sel, skip = {}, collections.Counter()
for rid, rs in seqs.items():
    rs.sort(key=lambda r: int(r['순번'])); nm = str(rs[0]['노선명']); b = basic.get(nm)
    if not b:
        skip['기본정보 없음'] += 1; continue
    if b['유형'] not in TYPES:
        skip[f"유형 {b['유형'] or '없음(N)'}"] += 1; continue
    if hm(b['막차시간']) < 18 * 60:
        skip['막차가 18시 전'] += 1; continue
    f0 = (lambda t: int(t.split(':')[0]) * 60 + int(t.split(':')[1]))(str(b['첫차시간'])) if b.get('첫차시간') else None   # 첫차는 그날 새벽(+24시간 하지 않음)
    if nm.startswith('새벽') or (f0 is not None and hm(b['막차시간']) - f0 <= 180):
        skip['새벽 또는 짧은 시간 전용(첫차와 막차 3시간 안)'] += 1; continue      # 새벽A148 등: 밤 운행표로 만들면 안 됨
    sel[rid] = (nm, b, rs)
print('노선', len(sel), dict(skip), flush=True)

# ---------- TOPIS 구간 운행시간 ----------
HS = ['17', '18', '19', '20', '21', '22', '23', '00', '01']
parts = []
for zp in SECT_ZIPS:
    z = zipfile.ZipFile(zp)
    cols = ['기준_날짜', '노선_ID', '운행시간', '출발_정류장_ID', '도착_정류장_ID', '출발_정류장_순서', '도착_정류장_순서'] + [f'운행시간_{h}시' for h in HS]
    df = pd.read_csv(z.open(z.infolist()[0]), encoding='cp949', usecols=cols,
                     dtype={'기준_날짜': str, '노선_ID': str, '출발_정류장_ID': str, '도착_정류장_ID': str})
    parts.append(df[df['노선_ID'].isin(sel.keys())])
sec = pd.concat(parts, ignore_index=True)
sec['dt'] = sec['기준_날짜'].map(daytype)
for c in ['운행시간'] + [f'운행시간_{h}시' for h in HS]:
    sec[c] = sec[c].replace(0, np.nan)
# 정류소 ID 쌍으로 모음(노선의 정류소 순서가 주마다 조금씩 바뀌어도 맞게). 같은 쌍이 두 번 나오는 노선은 함께 셈
g = sec.groupby(['노선_ID', '출발_정류장_ID', '도착_정류장_ID', 'dt'])
agg = g.agg(**{'all': ('운행시간', 'median'), **{f'h{h}': (f'운행시간_{h}시', 'median') for h in HS}}).reset_index()
SEC = {}
for r in agg.itertuples(index=False):
    hv = {SVC(int(h)): getattr(r, f'h{h}') for h in HS}
    hv = {k: v for k, v in hv.items() if v == v}
    night = [hv[k] for k in (22, 23, 24) if k in hv]
    SEC[(r.노선_ID, r.출발_정류장_ID, r.도착_정류장_ID, r.dt)] = (hv, float(np.median(night)) if night else None, r.all if r.all == r.all else None)
# 정류소 정보(OA-1095)에 빠진 정류소가 있어 두 정류소가 TOPIS에서 바로 이어지지 않는 구간(9401 판교역 → 서초IC: OA-1095 순번 23 → 26,
# TOPIS는 23 → 24 → 25 → 26)은 TOPIS 구간을 이어 붙여 셈(거리로 내면 시속 22km라 고속도로 구간이 45분으로 나와 막차가 1시간 가까이 이르게 되므로)
ADJ = collections.defaultdict(set)
for (rid_, a_, b_, d_) in SEC:
    ADJ[(rid_, a_, d_)].add(b_)
print('구간 시간', len(SEC), '주간 파일', len(SECT_ZIPS), flush=True)

# ---------- TOPIS 정류장별 시간대별 운행횟수 ----------
HC = ['17', '18', '19', '20', '21', '22', '23', '00', '01', '02']
parts = []
for zp in CNT_ZIPS:
    z = zipfile.ZipFile(zp)
    cols = ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'] + [f'버스운행횟수_{h}시' for h in HC]
    df = pd.read_csv(z.open(z.infolist()[0]), encoding='cp949', usecols=cols, dtype={'기준_날짜': str, '노선_ID': str, '정류장_ID': str})
    parts.append(df[df['노선_ID'].isin(sel.keys())])
cnt = pd.concat(parts, ignore_index=True).fillna(0)
cnt['dt'] = cnt['기준_날짜'].map(daytype)
A = cnt[[f'버스운행횟수_{h}시' for h in HC]].to_numpy()
lastb = np.full(len(cnt), -1)
for j, h in enumerate(HC):
    lastb = np.where(A[:, j] > 0, np.maximum(lastb, SVC(int(h))), lastb)
cnt['lastb'] = lastb
# (노선, 정류소 ID, TOPIS 순서)별: 날짜마다 마지막 칸의 중앙값, 시간 칸별 평균 운행횟수
def _agg(x):
    x = np.asarray(x)
    served = x[x >= 0]
    return float(np.median(served)) if len(served) * 2 > len(x) else -1.0   # 날짜 절반 넘게 밤 운행이 없으면 -1(밤 운행 없음)
OBS = cnt.groupby(['노선_ID', '정류장_ID', '정류장_순서', 'dt'])['lastb'].agg(_agg).to_dict()
LBD = cnt.groupby(['노선_ID', '정류장_ID', '정류장_순서', 'dt'])['lastb'].agg(lambda x: [int(v) for v in x]).to_dict()   # 날짜별 마지막 칸(밤 운행 없는 날 -1)
NDATE = cnt.groupby('dt')['기준_날짜'].nunique().to_dict()
SEQS = collections.defaultdict(set)           # (노선, 정류소 ID) → TOPIS 순서들
for k in OBS:
    SEQS[(k[0], k[1])].add(int(k[2]))
HM = {}
hsum = cnt.groupby(['노선_ID', '정류장_ID', '정류장_순서', 'dt'])[[f'버스운행횟수_{h}시' for h in HC]].sum()
for (rid, sid, sq, d), row in zip(hsum.index, hsum.to_numpy()):
    nd = max(NDATE.get(d, 1), 1)
    HM[(rid, sid, int(sq), d)] = {SVC(int(h)): v / nd for h, v in zip(HC, row)}
    SEQS[(rid, sid)].add(int(sq))
def tseq(rid, sid, s_oa):
    """OA-1095의 (정류소 ID, 순번)에 맞는 TOPIS 순서: 같은 정류소가 두 번 나오는 노선(기점=종점 등)은 순번이 가까운 쪽"""
    c = SEQS.get((rid, sid))
    return min(c, key=lambda q: abs(q - s_oa)) if c else None
def obs(rid, sid, s_oa, d):
    q = tseq(rid, sid, s_oa)
    return None if q is None else OBS.get((rid, sid, q, d))
print('운행횟수 날짜', NDATE, flush=True)

# ---------- 서울시 버스 노선별 정류장별 시간대별 승하차 인원(월): 21~23시 승차+하차 ----------
# TOPIS 운행횟수가 적게 잡히는 정류소가 실제로는 밤에 붐비는지(차가 서는지) 가리는 데 씀
NT = {}
for f_ in SH_CSV:
    sh = pd.read_csv(f_, encoding='cp949', dtype={'표준버스정류장ID': str, '노선번호': str}, low_memory=False)
    v_ = sum(sh[f'{h}시승차총승객수'] + sh[f'{h}시하차총승객수'] for h in (21, 22, 23))
    for nm_, sid_, x_ in zip(sh['노선번호'], sh['표준버스정류장ID'], v_):
        NT[(str(nm_), str(sid_))] = NT.get((str(nm_), str(sid_)), 0) + float(x_)
print('승하차(21~23시) 노선 및 정류소', len(NT), '파일', len(SH_CSV), flush=True)

# ---------- 운행 만들기 ----------
def vmed_of(rid, d, xs, ys, ids):
    """그 노선 및 요일의 밤 구간 속도 중앙값(m/s, 3~15로 묶음): 이상값 거르기용"""
    vs = []
    for i in range(1, len(ids)):
        v = SEC.get((rid, ids[i - 1], ids[i], d))
        if not v: continue
        t = v[1] if v[1] is not None else v[2]
        dm = math.hypot((xs[i] - xs[i - 1]) * 88200, (ys[i] - ys[i - 1]) * 111000) * 1.3
        if t and t > 20 and dm > 50: vs.append(dm / t)
    return min(max(float(np.median(vs)), 3.0), 15.0) if vs else 6.0
def sec_at(rid, i, d, tmin, xs, ys, ids, vmed=None):
    s, how = _sec_at(rid, i, d, tmin, xs, ys, ids)
    if vmed:
        dm = math.hypot((xs[i] - xs[i - 1]) * 88200, (ys[i] - ys[i - 1]) * 111000) * 1.3
        exp = dm / vmed + 30
        if s > max(600.0, 4 * exp):          # 대기 및 차고지 시간이 섞인 구간(성북02 2,890초 등) → 보통 속도로 낸 시간
            return exp, 'outlier'
    return s, how
def _one(v, tmin):
    hv, night, al = v
    h = int(tmin // 60)
    if h in hv:
        return hv[h]
    if night is not None:
        return night
    if al is not None:
        return al * 0.9
    return None
CHAIN = {}
def chain(rid, a, b, dd, on_route):
    """TOPIS 구간을 이어 a → b로 가는 정류소 ID 줄(노선의 다른 정류소는 거치지 않음, 구간 6개까지). 없으면 None"""
    key = (rid, a, b, dd)
    if key in CHAIN:
        return CHAIN[key]
    out, frontier, seen = None, [[a]], {a}
    for _ in range(6):
        nxt = []
        for p in frontier:
            for v in sorted(ADJ.get((rid, p[-1], dd), ())):
                if v == b:
                    out = p + [b]; break
                if v in seen or v in on_route:
                    continue
                seen.add(v); nxt.append(p + [v])
            if out:
                break
        if out or not nxt:
            break
        frontier = nxt
    CHAIN[key] = out
    return out
def _sec_at(rid, i, d, tmin, xs, ys, ids):
    """i-1 → i번째(0부터) 정류소 구간을 tmin(운행일 기준 분)에 지날 때 걸리는 초"""
    order = (d,) + tuple(x for x in DAYS if x != d)
    for dd in order:
        v = SEC.get((rid, ids[i - 1], ids[i], dd))
        if v:
            s = _one(v, tmin)
            if s is not None:
                return s, 'topis'
    on_route = set(ids)
    for dd in order:
        p = chain(rid, ids[i - 1], ids[i], dd, on_route)
        if p and len(p) > 2:
            tot, t, ok = 0.0, tmin, True
            for u, w in zip(p, p[1:]):
                s = _one(SEC[(rid, u, w, dd)], t)
                if s is None:
                    ok = False; break
                tot += s; t += s / 60
            if ok:
                return tot, 'chain'
    dm = math.hypot((xs[i] - xs[i - 1]) * 88200, (ys[i] - ys[i - 1]) * 111000) * 1.3
    return dm / (22 / 3.6) + 20, 'dist'

routes, stops, chk = [], {}, []
src_n = collections.Counter()
NOSVC = START_H * 3600                      # '밤 운행 없음' 정류소의 lastBoard(17시: 밤에는 못 탐)
n_nosvc, n_shift, n_drop = collections.Counter(), collections.Counter(), collections.Counter()
n_nolb, n_rare, n_bigshift = collections.Counter(), collections.Counter(), collections.Counter()
n_dip, n_win, n_win10, n_org = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
RARE, NORMAL, NIGHT_H = 0.3, 0.5, (20, 21, 22, 23, 24)   # 드물게 서는 정류소: 20~24시 운행횟수가 방향 중앙값의 30% 미만 → 밤 운행 없음, 앞당기기 기준은 50% 넘는 정류소만
MAX_SHIFT = 30 * 60                                        # 차편째 앞당기기는 30분까지: 더 당겨야 하는 차편은 뺌
MERGE = 3                                                  # 당긴 차편이 앞 차편과 3분 안으로 붙으면 뺌(분)
n_merge, n_q25, n_tail = collections.Counter(), collections.Counter(), collections.Counter()
WIN = '--nowin' not in sys.argv
WIN_SHIFT = 10 * 60
CONS_DAYS, WIN_TOL = 0.8, 5                                # 날짜 80% 넘게 같은 칸이면 꾸준한 마지막 칸, 칸 안 막차 위치에는 5분 여유
K_NEXT = 7
def origin_hm(rid, ids, sq, d, n):
    """기점 출발 간격 및 막차 칸에 쓸 칸별 대수와 마지막 칸: 기점 다음 정류소들(2~8번째, 노선 끝 빼고)의 칸별 중앙값.
    TOPIS는 기점에서 들어오는 차까지 세어 다음 정류소의 2~3배로 나오는 노선이 많고(광진01 정보도서관 22시 8.9대인데 다음 정류소는 5.1대,
    성북14-2는 15.3대와 5.7대), 기점 마지막 칸도 마지막으로 들어온 차의 칸이 됨(동작05-1 기점은 24시, 다음 정류소는 23시). 3곳이 안 되면 None"""
    hs, obv = [], []
    for i in range(1, min(n - 1, K_NEXT + 1)):
        q_ = tseq(rid, ids[i], sq[i]); h_ = HM.get((rid, ids[i], q_, d)) if q_ is not None else None
        if h_ and sum(v for k, v in h_.items() if k >= START_H) > 0:
            hs.append(h_)
            o_ = OBS.get((rid, ids[i], q_, d))
            if o_ is not None and o_ >= 0:
                obv.append(o_)
    if len(hs) < 3:
        return None, None
    return ({k: float(np.median([h_.get(k, 0) for h_ in hs])) for k in set().union(*hs)},
            float(np.median(obv)) if len(obv) >= 3 else None)
n_ohm = collections.Counter()
def window_up(rid, sid, s_oa, d, lbv):
    """마지막 칸이 꾸준한 정류소의 '막차가 지났을 늦은 끝'(초): 칸 처음 + (그 칸 평균 대수 × 앞 칸 배차) + 5분. 알 수 없으면 None"""
    q_ = tseq(rid, sid, s_oa)
    if q_ is None:
        return None
    ob_ = lbv // 3600 - 1
    days = LBD.get((rid, sid, q_, d)) or []
    if not days or sum(1 for v in days if v == ob_) < CONS_DAYS * max(NDATE.get(d, 1), len(days)):
        return None
    h_ = HM.get((rid, sid, q_, d)) or {}
    c_, p_ = h_.get(ob_, 0), h_.get(ob_ - 1, 0)
    if c_ <= 0 or p_ < 1:
        return None
    return int((ob_ * 60 + min(59, c_ * 60 / p_ + WIN_TOL)) * 60)
DIP_MIN, DIP_DAYS = 0.1, 0.8                               # 앞뒤가 보통인데 혼자 적게 세는 정류소: 중앙값의 10% 넘고, 날짜 80% 넘게 마지막 칸이 앞뒤 정류소와 1시간 안
def dip_ok(rid, ids, sq, idx, i, cn, med, d, nm=None, ntm=None):
    """드물게 서는 정류소 중 '앞뒤 정류소는 밤 운행이 보통이고 이 정류소만 적게 세는' 곳: 차가 그 앞뒤를 지나며 이 정류소도 지난다고 보고
    막지 않음(순천향대학병원.한남오거리: 140, 470, 472 및 741이 모두 23~29%, 앞뒤 남산1호터널 및 신사역은 보통, 날마다 23시 칸까지 셈)"""
    p = idx.index(i)
    if p == 0 or p == len(idx) - 1 or cn[i] is None or cn[i] < DIP_MIN * med:
        return False
    a_, c_ = idx[p - 1], idx[p + 1]
    if any(cn[j] is None or cn[j] < NORMAL * med for j in (a_, c_)):
        return False
    oa, oc = obs(rid, ids[a_], sq[a_], d), obs(rid, ids[c_], sq[c_], d)
    if oa is None or oc is None or oa < 0 or oc < 0:
        return False
    q_ = tseq(rid, ids[i], sq[i])
    days = LBD.get((rid, ids[i], q_, d)) or []
    thr = max(22, min(oa, oc) - 1)
    if sum(1 for v in days if v >= thr) < DIP_DAYS * max(NDATE.get(d, 1), len(days)):
        return False
    # 승하차 자료가 있으면 그 정류소의 밤(21~23시) 승하차가 같은 방향 보통 정류소 중앙값의 절반은 넘어야(차가 실제로 서는지)
    if ntm:
        return NT.get((nm, ids[i]), 0) >= 0.5 * ntm
    return True
for rid, (nm, b, rs) in sel.items():
    n = len(rs)
    xs = [float(r['X좌표']) for r in rs]; ys = [float(r['Y좌표']) for r in rs]
    ids = [str(r['NODE_ID']) for r in rs]; sq = [int(r['순번']) for r in rs]
    # 방향 나눔
    end_nm = str(b['종점명'] or '').replace(' ', '')
    cand = [i for i, r in enumerate(rs) if 0 < i < n - 1 and str(r['정류소명']).replace(' ', '') == end_nm]
    if cand:
        t_i = min(cand, key=lambda i: abs(i - n / 2))
    else:
        d0 = [math.hypot((x - xs[0]) * 88200, (y - ys[0]) * 111000) for x, y in zip(xs, ys)]
        t_i = int(np.argmax(d0[1:-1])) + 1 if n > 2 else n - 1
    L0b = hm(b['막차시간'])
    per_day = {}
    for d in DAYS:
        q1 = tseq(rid, ids[0], sq[0])
        hmean = HM.get((rid, ids[0], q1, d)) if q1 is not None else None
        if not hmean or sum(v for k, v in hmean.items() if k >= START_H) <= 0:
            continue                          # 이 요일 유형에 밤 운행 없음
        L0 = L0b
        ob1 = obs(rid, ids[0], sq[0], d)
        if ob1 is not None and ob1 < 0:
            continue                          # 기점에 밤 운행이 드문 요일(날짜 절반 넘게 없음) → 그 요일엔 차편을 만들지 않음
        hm2, ob2 = origin_hm(rid, ids, sq, d, n)
        if hm2 is not None:
            hmean = hm2; n_ohm[d] += 1        # 기점 출발은 기점 평균 대신 다음 정류소들의 대수로 셈
            if ob2 is not None:
                ob1 = ob2
        if ob1 is not None and ob1 < L0 // 60:
            nlast = max(hmean.get(int(ob1), 1), 1)
            off = 60 - 30 / nlast               # 마지막 칸 안, 칸 끝에서 배차 절반 앞
            kp_ = hmean.get(int(ob1) - 1, 0)
            if ob1 == int(ob1) and kp_ >= 0.5 and hmean.get(int(ob1), 0) > 0:
                off = min(off, hmean.get(int(ob1), 0) * 60 / kp_)   # 앞 칸 배차로 c대가 이어 지나면 막차는 칸 처음 + c×배차 무렵(정류소의 칸 안 막차 위치와
                                                                    # 같은 셈. 예: 영등포02 휴일 22시 칸 1대, 21시 5대 → 막차 22:30 대신 22:12)
            L0 = min(ob1 * 60 + off, L0b)       # 기본정보 막차보다 늦게는 하지 않음(ob1이 소수(짝수 개 중앙값)일 때를 막음)
        # 막차가 있는 칸은 칸 중간에 운행이 끝나 대수(c)가 적음. 그 칸에는 c대만: 막차 L0부터 '칸 처음 앞 앞 칸 배차의 절반'까지를 c로 나눈 간격으로 거슬러
        # 올라가고(앞 칸보다 잦게는 하지 않음), 그 앞은 칸마다 그 칸 대수로(막차 칸 대수 1로 간격을 60분 잡으면 4433 휴일처럼 막차 앞 차가 1시간 앞서고,
        # 앞 칸 배차를 그대로 쓰면 광진01 및 종로08 등 막차 칸에 TOPIS보다 많이 몰리므로)
        s_l = int(L0 // 60) * 60; c_l = hmean.get(int(L0 // 60), 0); k_p = hmean.get(int(L0 // 60) - 1, 0)
        hw_p = 60 / k_p if k_p >= 0.5 else (60 / c_l if c_l >= 1 else float(b['배차간격'] or 15))
        hw_l = max((L0 - s_l + hw_p / 2) / max(c_l, 1), hw_p)
        deps, t = [], L0
        while t >= START_H * 60 and len(deps) < 200:
            deps.append(t)
            if int(t // 60) == int(L0 // 60):
                hw = hw_l
            else:
                k = hmean.get(int(t // 60), 0)
                hw = 60 / k if k >= 0.5 else float(b['배차간격'] or 15)
            t -= max(3, min(hw, 60))
        deps.sort()
        if not deps:
            continue
        trips = []
        vm = vmed_of(rid, d, xs, ys, ids)
        for t0 in deps:
            tt = [t0]
            for i in range(1, n):
                s, how = sec_at(rid, i, d, tt[-1], xs, ys, ids, vm)
                tt.append(tt[-1] + s / 60)
                if t0 == L0:
                    src_n[how] += 1
            trips.append(tt)
        # 검산(마지막 운행) + 정류소 막차 보정
        lastt = trips[-1]; lb = []; lbq = {}
        for i in range(n):
            ob = obs(rid, ids[i], sq[i], d)
            if ob is None:
                if i < n - 1 and any(obs(rid, ids[i], sq[i], dd) is not None for dd in DAYS):
                    lb.append(NOSVC); n_nolb[d] += 1; continue      # 다른 요일엔 TOPIS에 있는데 이 요일엔 없음 → 이 요일 밤 운행 없음(서초05 토요일 등)
                lb.append(None); continue
            if ob < 0:
                lb.append(NOSVC); n_nosvc[d] += 1; continue      # 이 정류소엔 밤 차가 안 섬(1162번 508단지 고리 등)
            lo, hi = ob * 60, ob * 60 + 60; est = lastt[i]
            err = 0 if lo <= est < hi else (est - hi if est >= hi else est - lo)
            chk.append((nm, rid, d, i + 1, rs[i]['정류소명'], round(est, 1), int(ob), round(err, 1)))
            lb.append(int(hi * 60))
            # 날짜가 넉넉한(10일 넘는) 요일에, 중앙값 칸보다 일찍 끝난 날이 25% 넘는 정류소는 타기 및 내리기를 하위 25% 칸 끝까지만
            # (5516 대학동고시촌입구 및 750B 상도터널.상도동처럼 날짜마다 마지막 칸이 흩어진 곳에서 며칠은 이미 끊긴 차를 안내하지 않게). 차편째 앞당기기에는 쓰지 않음
            days = LBD.get((rid, ids[i], tseq(rid, ids[i], sq[i]), d)) or []
            nd_ = max(NDATE.get(d, 1), len(days))
            if nd_ >= 10 and sum(1 for v in days if v < ob) >= 0.25 * nd_:
                sv = sorted(v for v in days if v >= 0)
                q25 = sv[max(0, int(round(0.25 * (len(sv) - 1))))]
                if q25 < ob:
                    lbq[i] = int((q25 * 60 + 60) * 60)
        per_day[d] = (trips, lb, L0, lbq)
    if not per_day:
        continue
    dirs = {}
    for k in (0, 1):
        a, z_ = (0, t_i + 1) if k == 0 else (t_i, n)
        if z_ - a < 2:
            continue
        idx = list(range(a, z_))
        sids = []
        for i in idx:
            r = rs[i]; key = str(r['NODE_ID'])
            stops.setdefault(key, [str(r['정류소명']), round(float(r['X좌표']), 6), round(float(r['Y좌표']), 6), str(r['ARS_ID'] or ''),
                                   1 if '(가상)' in str(r['정류소명']) else 0])     # 가상 정류소는 타고 내리지 못함
            sids.append(key)
        dname = str(rs[z_ - 1]['정류소명'])
        rt = {'id': f'{nm}-{k}', 'mode': 'bus', 'line': nm, 'name': nm, 'type': b['유형'], 'dir': dname, 'stops': sids,
              'tripsByDay': {}, 'lastBoardByDay': {}, 'endFinal': z_ == n, 'fewByDay': {}}     # endFinal: 이 방향의 마지막 정류소가 노선 끝(회차 정류소가 아님)
        dirs[k] = (idx, z_, rt)
    for d, (trips, lb0, L0, lbq) in per_day.items():
        info = {}
        for k, (idx, z_, rt) in dirs.items():
            # 이 방향 정류소의 20~24시 평균 운행횟수(날짜당): 방향 마지막 정류소는 TOPIS가 세지 않는 일이 있어 중앙값에서 뺌
            cn = {}
            for i in idx:
                q_ = tseq(rid, ids[i], sq[i]); hv_ = HM.get((rid, ids[i], q_, d)) if q_ is not None else None
                cn[i] = sum(hv_.get(h, 0) for h in NIGHT_H) if hv_ else None
            # 노선 끝 정류소는 TOPIS가 세지 않는 일이 있어 빼지만, 방향0의 회차 정류소는 TOPIS가 제대로 세므로 넣음
            cidx = idx if (k == 0 and z_ < n) else idx[:-1]
            vals = [cn[i] for i in cidx if cn[i] is not None]
            med = float(np.median(vals)) if vals else 0.0
            lb = list(lb0); few = []
            ntv = [NT[(nm, ids[i])] for i in cidx if med > 0 and cn[i] is not None and cn[i] >= NORMAL * med and (nm, ids[i]) in NT]
            ntm = float(np.median(ntv)) if len(ntv) >= 3 else None      # 같은 방향 보통 정류소의 밤 승하차 중앙값
            if med > 0:
                for i in cidx:
                    if lb[i] not in (None, NOSVC) and (cn[i] is None or cn[i] < RARE * med):
                        if dip_ok(rid, ids, sq, idx, i, cn, med, d, nm, ntm):
                            few.append(i - idx[0]); n_dip[d] += 1; continue   # 앞뒤 정류소는 보통인데 이 정류소만 적게 세는 곳
                        if k == 0 and i == 0 and ntm and NT.get((nm, ids[i]), 0) >= ntm:
                            few.append(0); n_org[d] += 1; continue   # 노선 기점인데 TOPIS가 적게 세는 곳: 밤 승하차가 보통 정류소보다 많으면 차가 섬(종로03 낙산공원 등)
                        lb[i] = NOSVC; n_rare[d] += 1      # 드물게 서는 정류소(성북02 한국가구박물관입구 12% 등): 밤에 오지 않는 차를 안내하지 않게
            normal = {i: med > 0 and cn[i] is not None and cn[i] >= NORMAL * med for i in idx}
            info[k] = (idx, lb, normal, few)
        for k, (idx, lb, normal, few) in info.items():
            rt = dirs[k][2]
            # 마지막 칸이 날짜마다 같은 정류소는 그 칸의 운행횟수로 막차가 칸 안 어디쯤인지 봄: 앞 칸 배차(60/앞 칸 대수)로 c대가 이어 지나면
            # 막차는 칸 처음 + c×배차 무렵(5분 여유). 그보다 늦은 차편은 그 정류소에서 타지 못함(막차를 칸 끝(59분)으로 늦게 안내하지 않게.
            # 예: 관악02-1 휴일 방향0 끝 무렵은 23시 칸 2대, 22시 칸 8대 → 막차 23:14 무렵, 칸 끝 기준이면 23:58)
            lb_hi = list(lb)                  # 차편째 앞당기기는 칸 끝 기준 그대로(아래 칸 안 막차 위치와 들쭉날쭉한 정류소는 정류소별 타기 및 내리기 막기에만 씀.
                                              # 회차 전에 들어가는 차 때문에 뒤 정류소가 일찍 끝나는 노선에서 앞 정류소 막차까지 당겨지지 않게. 예: 관악02-1 휴일 기점은 23시 칸 8대)
            if WIN:
                for i in idx:
                    if lb[i] in (None, NOSVC) or not normal[i]:
                        continue                  # 밤 운행이 보통인 정류소만(적게 세는 정류소는 대수를 믿기 어려움)
                    w = window_up(rid, ids[i], sq[i], d, lb[i])
                    if w is not None and w < lb[i]:
                        n_win[d] += 1; n_win10[d] += lb[i] - w > 600
                        lb[i] = w
            lb_win = list(lb)                 # 칸 안 막차 위치까지(10분까지 차편째 앞당기기에 씀)
            for i in idx:
                if i in lbq and lb[i] not in (None, NOSVC) and lbq[i] < lb[i] and (i - idx[0]) not in few:
                    lb[i] = lbq[i]; n_q25[d] += 1     # 날짜마다 마지막 칸이 들쭉날쭉한 정류소는 하위 25% 칸 끝까지만 태움.
                                                      # 적게 세는 정류소 및 기점 예외(few)는 빼고: 그 날짜별 칸이 바로 '적게 센' 값이라(9401 순천향대학병원,
                                                      # 5516 대학동고시촌입구 평일 자정 뒤 차를 다시 막지 않게)
            enc, prevq, keptq, mtail = [], None, [], None
            for tt in trips:
                if tt[idx[-1]] < 20 * 60:
                    continue                  # 20시 전에 이 방향을 다 지나는 차편은 밤 계산에 필요 없음
                # 같은 차는 뒤 정류소에서 TOPIS 마지막 칸 끝(1분 앞)을 넘으면 앞 정류소들에서도 그만큼 늦게 잡힌 것 → 차편째 앞당김.
                # 기준은 밤 운행이 보통인 정류소만(드물게 서는 정류소 하나가 차편 전체를 몇 시간 당기지 않게: 571 및 441 등)
                ex = max([tt[i] * 60 - (lb_hi[i] - 60) for i in idx if lb_hi[i] is not None and lb_hi[i] != NOSVC and normal[i]] or [0.0])
                # 칸 안 막차 위치를 조금(10분까지) 넘는 차편은 그만큼 당김: 2분 넘었다고 그 정류소 막차가 한 시간 앞 차가 되지 않게(4433 휴일 등)
                exw = max([tt[i] * 60 - lb_win[i] for i in idx if lb_win[i] is not None and lb_win[i] != NOSVC and normal[i]] or [0.0])
                ex = max(ex, min(exw, WIN_SHIFT))
                tq = [tt[i] for i in idx]
                if ex > MAX_SHIFT:
                    n_bigshift[d] += 1          # 30분 넘게 당겨야 하는 차편은 뺌(TOPIS에 없는 밤 차: 30분만 당겨 남기면
                    continue                    # 앞 정류소에서는 막히고 뒤 정류소에서 다시 타져, 강서03 등에 TOPIS에 없는 막차 무렵 차가 나옴)
                if ex > 0:
                    tq = [x - ex / 60 for x in tq]; n_shift[d] += 1
                close = MERGE if ex > 0 else 1
                if prevq is not None and any(x <= p_ + close for x, p_ in zip(tq, prevq)):
                    n_drop[d] += 1; n_merge[d] += int(ex > 0)
                    if ex > 0:
                        mtail = tq            # 합쳐 뺀 차편: 뒤에 남는 차편이 없으면 막차는 이것(아래)
                    continue          # 앞 차편과 어느 정류소에서든 1분 안으로 붙거나 앞지르면 뺌(순서 지키기). 당긴 차편은 3분 안으로 붙으면
                                      # 앞 차와 하나로 봄(당긴 만큼 앞 차에 몰려 막차 칸에 TOPIS보다 많이 태우지 않게)
                prevq = tq; keptq.append(tq); mtail = None
                q = [int(round(x * 6)) for x in tq]          # 10초 단위
                enc.append([q[0] * 10] + [max(0, b_ - a_) for a_, b_ in zip(q, q[1:])])
            # 그날 그 방향의 마지막 차편이 앞 차와 3분 안이라 합쳐졌으면, 앞 차편 대신 그것을 막차로 남김(합침이 막차를 2~3분씩
            # 앞당기지 않게: 7016-1 휴일 덕은교 등). 앞 차편보다 모든 정류소에서 늦거나 같고, 그 앞 차편과는 같은 3분 기준을 지킬 때만
            lbv = [lb[i] for i in idx]
            sec10 = lambda x: int(round(x * 6)) * 10
            if (mtail is not None and keptq and all(x >= p_ for x, p_ in zip(mtail, keptq[-1]))      # 앞 차편을 어디서도 앞지르지 않고,
                    and all(L_ in (None, NOSVC) or sec10(o) > L_ or sec10(x) <= L_ for o, x, L_ in zip(keptq[-1], mtail, lbv))   # 앞 차편을 탈 수 있던 정류소에서는 이것도 탈 수 있을 때만
                    and (len(keptq) < 2 or not any(x <= p_ + MERGE for x, p_ in zip(mtail, keptq[-2])))):      # (막차가 일러지는 정류소가 없게)
                keptq[-1] = mtail; n_tail[d] += 1
                q = [int(round(x * 6)) for x in mtail]
                enc[-1] = [q[0] * 10] + [max(0, b_ - a_) for a_, b_ in zip(q, q[1:])]
            rt['tripsByDay'][d] = enc        # [첫 정류소 시각(초), 다음 정류소까지 10초 단위 …]
            rt['lastBoardByDay'][d] = [lb[i] for i in idx]
            if few:
                rt['fewByDay'][d] = few      # 밤에 적게 세는 정류소(방향 안 순서): 앱이 '손을 들어 알려 주세요' 안내
    for k, (idx, z_, rt) in dirs.items():
        if not rt['fewByDay']:
            del rt['fewByDay']
        if any(rt['tripsByDay'].values()):
            routes.append(rt)
json.dump({'routes': routes, 'stops': stops,
           'src': {'노선': len({r['line'] for r in routes}), '방향': len(routes), '정류소': len(stops), '구간시간_출처(막차 운행)': dict(src_n),
                   '밤 운행 없는 정류소(요일별)': dict(n_nosvc), '그 요일 TOPIS에 없는 정류소(요일별)': dict(n_nolb), '드물게 서는 정류소(요일별, 방향별 셈)': dict(n_rare),
                   '앞당긴 차편(요일별)': dict(n_shift), '30분 넘게 당겨야 해 뺀 차편(요일별)': dict(n_bigshift), '당긴 뒤 앞 차와 3분 안이라 뺀 차편(요일별)': dict(n_merge), '그중 그날 마지막이라 앞 차편 대신 남긴 차편(요일별)': dict(n_tail), '칸 안 막차 위치를 쓴 정류소(요일별, 방향별 셈)': dict(n_win), '그중 칸 끝보다 10분 넘게 이른 곳': dict(n_win10),
                   '앞뒤는 보통인데 적게 세는 정류소(요일별, 방향별 셈, 막지 않음)': dict(n_dip), '적게 세지만 밤 승하차가 많은 기점(요일별, 막지 않음)': dict(n_org), '날짜마다 들쭉날쭉해 하위 25% 칸으로 줄인 정류소(요일별, 방향별 셈)': dict(n_q25), '승하차_파일': len(SH_CSV), '뺀 차편(요일별)': dict(n_drop), '기점 출발을 다음 정류소 대수로 잡은 노선(요일별)': dict(n_ohm),
                   '운행횟수_날짜수': NDATE, '구간시간_주간파일': len(SECT_ZIPS)}},
          open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
cdf = pd.DataFrame(chk, columns=['노선', 'route_id', '요일', '순서', '정류소', '추정_막차(분)', '마지막_칸(시)', '어긋남(분)'])
cdf.to_csv(CHK, index=False, encoding='utf-8-sig')
for d in DAYS:
    e = cdf[cdf['요일'] == d]['어긋남(분)'].to_numpy()
    if len(e):
        print(d, '정류소', len(e), '/ 칸 안', f'{(e == 0).mean() * 100:.1f}%', '/ 10분 안', f'{(np.abs(e) <= 10).mean() * 100:.1f}%',
              '/ 10분 넘게 늦음', f'{(e > 10).mean() * 100:.1f}%', '/ 10분 넘게 이름', f'{(e < -10).mean() * 100:.1f}%')
print('노선', len({r['line'] for r in routes}), '방향', len(routes), '정류소', len(stops), '운행', sum(len(v) for r in routes for v in r['tripsByDay'].values()),
      '/ 가상 정류소', sum(1 for v in stops.values() if v[4]), '/ 밤 운행 없음', dict(n_nosvc), '/ TOPIS 없음', dict(n_nolb), '/ 드묾', dict(n_rare), '/ 앞당김', dict(n_shift), '/ 30분 넘어 뺌', dict(n_bigshift), '/ 3분 안 합침', dict(n_merge), '/ 그중 막차라 대신 남김', dict(n_tail), '/ 하위 25% 칸', dict(n_q25), '/ 칸 안 막차 위치', dict(n_win), '/ 적게 세는 정류소(안 막음)', dict(n_dip), '/ 적게 세는 기점(안 막음)', dict(n_org), '/ 뺌', dict(n_drop), '/ 이상 구간(막차)', src_n.get('outlier', 0))
