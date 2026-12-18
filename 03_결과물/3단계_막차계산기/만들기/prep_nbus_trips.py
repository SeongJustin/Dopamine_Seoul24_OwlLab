# N버스 현행 시각표(막차계산기용)
# 사용: python prep_nbus_trips.py [2단계 자료 폴더] [출력 json] [인가현황 csv]
#   기본: <프로젝트>/02_가공데이터/2단계_최적화_운행일, <프로젝트>/02_가공데이터/막차계산기/N버스_현행안_차편.json,
#         <프로젝트>/01_원천데이터/배차표/2026.10월_인가현황_TOPIS_심야버스.csv   (프로젝트 폴더는 환경 변수 PROJ로 바꿀 수 있음)
#   numpy, pandas 및 pyarrow가 있는 Python 3로 실행(몇 초).
#   환경 변수 NBUS_LAYOVER = neg(기본, 회차 보정은 시각을 앞당기는 쪽만), off(안 함) 또는 all(모두): 아래 '회차 보정'.
#   환경 변수 NBUS_TURN_BOARD = 기본(아래 TURN_ROUTES), 0(안 넣음), all(14노선 모두) 또는 'N13,N16'처럼 노선: 아래 '회차 정류소에서 타기'.
#   환경 변수 NBUS_REST = on(기본, 한결같은 차편만 옮김), pos(늦추는 쪽만) 또는 off(안 함). NBUS_REST_Q = 옮길 값의 % 값(기본 0 = 가장 작은 값): 아래 '차편별 쉬는 시간'.
#
# 무엇을: 2단계 현행안(scen_v6_base_<밤 유형>.json, 노선마다 [출발 정류소 번호, 출발 시각(밤 분)]: 로거 11/27~30 네 밤의 기점 출발 중앙값,
#   운행 수는 TOPIS 운행횟수로 채움 = 2026.10 인가현황 총운행횟수와 같음)을 2단계 계획 모형으로 정류소마다 펼쳐
#   방향마다 '차편 × 정류소 시각(초)'을 만듦. build_transit.py(N버스) 및 patch_transit_nbus.py가 이 파일을 그대로 씀.
# - 계획 모형은 2단계 평가기 scripts/opt2/sim.py를 읽기만 해서 씀: Net(밤 유형, speed=True)의 구간 시간(노선, 구간 및 시간대 TOPIS 중앙값 ×
#   로거 완주 한 바퀴 보정 배율) 및 plan_passes(한 바퀴를 돎, 반대쪽 차고지 출발 차는 회차 뒤 기점 쪽 방향으로 이어짐): 2단계 현행안 평가와 같은 계산.
# - 회차 보정(앞당기는 쪽만): 계획 모형은 한 바퀴를 쉬지 않고 돌아서, 운행의 둘째 방향(반대쪽 끝에서 돌아오는 방향) 시각이 로거와 어긋남
#   (회차 쉬는 시간과 첫 방향 길 시간 차). 자료 폴더의 로거 밤(trips_<밤>.csv 및 pass_<밤>.parquet: 11/27~12/8 12밤)에서 운행마다
#   둘째 방향 2~12번째 정류소의 (로거 − 계획) 중앙값을 내고, 노선 및 출발 끝마다 그 중앙값(운행 6개 이상, −15~+30분으로 자름)을 잼.
#   첫 방향은 그대로(로거와 ±2분).
#   앱에는 값이 음수인 것(계획이 로거보다 늦음: N72 및 N26 기점 출발 차 −7분쯤, N37 및 N51 −4~5분, N61 −3분 등)만 둘째 방향 시각에 더함:
#   앱이 버스를 실제보다 늦게 보여 주면 그 시각에 맞춰 나간 사람이 막차를 놓치기 때문. 양수(계획이 로거보다 이름: N13 및 N73 반대쪽 출발 차
#   +15분, N51 +13분, N37 및 N72 +11분 등)는 여기서 넣지 않고 아래 '차편별 쉬는 시간'에서 차편마다 낮은 쪽 값만 넣음.
#   모두 넣으면(all) 정류소 시각 오차는 가장 작지만(평균 4.0 → 3.0분) 정류소 막차를 놓치는 비율(정류소 × 밤, 앱 시각 1분 앞에 나가도
#   막차가 이미 지남)이 1.2% → 3.3%로 늘어 쓰지 않음: 늦춘 막차가 정류소 시각표의 정류소 막차(lastBoard) 문턱에 걸려 더 이른 차가 막차로 나오거나,
#   밤 끝 운행은 회차 쉼이 짧아 실제보다 늦게 나옴. 앞당기는 쪽만(neg)은 밤을 반으로 나눠(앞 6밤으로 재고 뒤 6밤에, 거꾸로도) 견줘도
#   안 넣은 판보다 놓침이 적음(0.91 → 0.81%, 1.48 → 1.27%; 3분 넘게 놓침 0.18 → 0.06%, 0.30 → 0.08%). 정류소 오차 평균 4.0 → 3.8분.
# - 차편별 쉬는 시간(NBUS_REST): 위 회차 보정은 노선 및 출발 끝마다 한 값이라 차편마다 다른 쉬는 시간(같은 노선에서도 0~20분)을 담지 못함.
#   로거 밤마다 실제 운행을 현행안 운행에 짝짓고(출발 끝마다 출발 시각 순서를 지키는 짝, 짝이 없으면 6분 벌점: build_arrival.py도 이 짝을 씀),
#   둘째 방향 차편마다 밤별 (로거 − 앱) 중앙값(방향 2~12번째 정류소)을 냄. 밤 6개 이상, 모든 밤이 같은 쪽, 10~90% 폭 5분 이하,
#   가운데 값 1분 이상인 차편만 옮기고, 그 밖은 그대로(값만 '차편보정'에 적음). 옮기는 값은 밤별 값의 낮은 쪽(NBUS_REST_Q %, 기본 0 = 가장
#   작은 값: 가운데 값은 절반의 밤에 앱이 실제보다 늦어 그 시각에 나가면 놓침). 늦출 때는 정류소마다 그 정류소의 밤별 값(같은 %)을 넘지 않게
#   (회차지에서 늦게 떠나도 뒤쪽에서 따라잡는 차편), 정류소 막차(lastBoard + 2분: engine.js가 그 뒤 차편은 태우지 않음) 안이던 정류소는
#   그 안에 남게, 정류소 순서대로 시각이 늘어나게 앞쪽을 줄임. 앞당길 때(계획이 늦은 차편)는 차편 전체를 그 값만큼.
#   공식 배차표는 없음(정보공개 18212544 '배차표 부존재': 인가현황에는 기점별 첫차 및 막차 시각만).
#   대조(만들 때 찍는 '대조' 줄 및 출력의 차편보정.대조): 둘째 방향 정류소 × 밤 표본의 (로거 − 앱)과 정류소 막차 놓침(정류소 × 밤: 앱이
#   그 정류소에서 태우는 마지막 차편 시각보다 실제 마지막 통과가 1분 넘게 이름, 끝까지 기록된 밤만). 결과(로거 12밤, 막차는 10밤):
#   옮기기 전 놓침 5.35%(3분 넘게 4.11%), 둘째 방향 |차| 평균 5.67분, 앱이 1분 넘게 늦은 표본 18.0% → 가운데 값 9.34%(5.31%), 2.99분, 25.5%;
#   25% 값 7.25%(4.78%), 3.13분, 20.8%; 10% 값 6.18%(4.41%), 3.37분, 18.4%; 가장 작은 값 5.35%(4.11%, 옮기기 전과 같음), 3.71분, 17.3%.
#   막차를 더 놓치지 않는 가장 작은 값을 씀(노선별로는 N30이 그 노선 정류소 × 밤의 54%로 가장 높고, 옮기기 전후 같음).
# - 회차 정류소에서 타기(NBUS_TURN_BOARD): 방향 1은 routes.json 'turn' 정류소부터라 그 앞 회차 정류소(방향 0 마지막 및 API 회차 정류소
#   trnstnid)에서 방향 1로 타는 길이 없었음. 방향 1 맨 앞에 회차 정류소를 넣음('회차정류소_앞': true). 시각 = 방향 1 첫 정류소 시각 −
#   회차 정류소 → 그 정류소 계획 구간 시간(기점에서 출발해 돌아오는 운행이면 방향 0 끝에 닿은 시각 + 회차 보정 및 쉬는 시간과 같음).
#   방향 1의 앞쪽 차편은 반대쪽 차고지에서 새로 나오는 운행이라, 그 차가 회차 정류소를 지나는 노선에만 넣음(TURN_ROUTES):
#   N13(로거 12밤에서 반대쪽 출발 차 72번 중 42번을 복정역환승센터에서 처음 봄: 떠나기 전 평균 8분 머묾), N16, N37, N51 및 N73(회차 정류소가
#   그 업체 차고지 및 종점: 인가현황 기점 온수동차고지, 진관공영차고지, 하계동차고지(한성여객) 및 구산동(선진운수), 로거에서도 13, 5, 1 및 4번 봄),
#   N30(반대쪽 출발 운행 없음). 다른 8노선은 반대쪽 출발 차가 방향 1 첫 정류소에서 떠나는 것으로 보여(N64 염곡동구룡사 및 N75 신림중이 인가현황
#   기점, 회차 정류소에서 처음 본 적 N15, N26, N61, N62, N64, N72 및 N75 0번, N31 1번) 넣으면 앞쪽 차편 4~8개가 회차 정류소에
#   오지 않는 버스로 나옴: 넣지 않음(회차 정류소에서는 길 건너나 옆의 방향 1 첫 정류소까지 걸어서 타는 길로 나옴, 30~361m).
#   그 정류소의 정류소 막차는 build_transit.py 및 patch_transit_nbus.py가 '방향 1 첫 정류소 막차 − 마지막 차편의 그 구간 시간'으로 넣음.
# - 방향은 routes.json 'turn'에서 나눔: 0 = 정류소 0 ~ turn-1, 1 = (turn-1) 및 turn ~ 끝. 정류소 시각표(N버스_정류소_시각표.csv)의 방향 나눔과 같음
#   (방향 1의 회차 정류소는 정류소 시각표에서 방향 0 마지막 줄. 정류소 ID 확인은 build_transit.py).
# - 평일 및 휴일전날 두 밤 유형의 차편을 방향 첫 정류소 시각 순으로 짝지어 평균(두 유형의 운행 수가 같아야 함). 기점 출발 차는 4분 안,
#   반대쪽 차고지에서 돌아오는 차의 방향 첫 정류소 시각 차는 최대 9분쯤(밤 유형마다 한 바퀴 보정 배율이 다름), 대개 2~6분.
#   앱의 N버스 차편은 요일을 나누지 않으므로 한 벌만 씀(평균이라 어느 밤 유형과도 그 절반 안).
# - 앞지르기 없게: 정류소마다 차편 시각을 작은 순으로 다시 늘어놓음(engine.js가 정류소마다 차편을 이분 탐색함). 차마다 정류소 순서대로
#   늘어나는 시각이었으므로 다시 늘어놓아도 차편 안 시각은 늘어나는 순서를 지킴(순서 통계량).
# - 노선 운행 수가 인가현황 총운행횟수(업체 줄 합)와 다르거나 두 밤 유형의 운행 수가 다르면 멈춤.
# 근거: 로거 12밤(11/27~12/8) 정류소 통과와 대조(위 '회차 보정' 및 '차편별 쉬는 시간'의 숫자).
import csv, datetime, json, os, re, statistics, sys, time, collections
HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))
DATA = sys.argv[1] if len(sys.argv) > 1 else os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(PROJ, '02_가공데이터', '막차계산기', 'N버스_현행안_차편.json')
PERMIT = sys.argv[3] if len(sys.argv) > 3 else os.path.join(PROJ, '01_원천데이터', '배차표', '2026.10월_인가현황_TOPIS_심야버스.csv')
STOPS_CSV = os.path.join(PROJ, '02_가공데이터', '막차계산기', 'N버스_정류소_시각표.csv')
NT = ['평일', '휴일전날']
LAY_MIN_RUNS, LAY_LO, LAY_HI = 6, -15.0, 30.0
LAY_MODE = os.environ.get('NBUS_LAYOVER', 'neg')    # neg = 시각을 앞당기는 회차 보정만(기본), off = 안 함, all = 모두
assert LAY_MODE in ('off', 'neg', 'all'), LAY_MODE
TURN_ROUTES = {'N13', 'N16', 'N30', 'N37', 'N51', 'N73'}   # 방향 1 운행이 모두 회차 정류소를 지나는 노선(위 '회차 정류소에서 타기')
_tb = os.environ.get('NBUS_TURN_BOARD', '').strip()
TURN_SET = set() if _tb == '0' else None if _tb == 'all' else ({x.strip() for x in _tb.split(',') if x.strip()} if _tb else TURN_ROUTES)
REST_MODE = os.environ.get('NBUS_REST', 'on')       # on = 한결같은 차편만 옮김(늦추기, 앞당기기), pos = 늦추는 쪽만, off = 안 함
assert REST_MODE in ('on', 'pos', 'off'), REST_MODE
REST_MIN_N, REST_SPREAD, REST_MIN = 6, 5.0, 1.0     # 밤 수 하한, 10~90% 폭 상한(분) 및 옮길 가운데 값 하한(분)
REST_Q = float(os.environ.get('NBUS_REST_Q', '0'))   # 옮길 값 = 밤별 값의 몇 % 값(0 = 가장 작은 값: 앱이 실제보다 늦지 않게)
SKIP = 6.0                                          # 짝짓기: 짝이 없는 운행 하나의 벌점(분)

os.environ['OPT2_DATA'] = DATA
for k in ('OPT2_SEGSFX', 'OPT2_ODSFX', 'OPT2_BUS_SD'):      # 2단계 변형(딥러닝 구간 시간 및 11월 수요 등)이 끼지 않게: 기본 모형만
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(PROJ, 'scripts', 'opt2'))
import sim   # noqa: E402  (2단계 평가기: 읽기만)
import numpy as np   # noqa: E402
import pandas as pd   # noqa: E402

permit = collections.Counter()
for r in csv.DictReader(open(PERMIT, encoding='utf-8-sig')):
    m = re.match(r'N\d+', r['노선번호'].strip())
    if m:
        permit[m.group(0)] += int(r['총운행횟수'])


def sec(m):                       # 밤 분(0시 = 0, 23:30 = -30) → 앱 초(앞날 0시 기준, 자정 넘으면 86400 넘음: build_transit.tsec와 같음)
    return int(round(86400 + 60.0 * m))


def tsec(s):                      # 정류소 시각표 'HH:MM' → 앱 초(build_transit.py와 같음)
    s = (s or '').strip()
    if ':' not in s:
        return None
    p = s.split(':'); h, m = int(p[0]), int(p[1])
    v = h * 3600 + m * 60
    return v + 86400 if h < 12 else v


def ntype_of(night):              # 금요일과 토요일 밤 = 휴일전날(로거 기간 11/27~12/8에는 공휴일 없음: 다른 기간을 쓰면 공휴일 표로 바꿀 것)
    d = datetime.date(int(night[:4]), int(night[4:6]), int(night[6:8]))
    return '휴일전날' if d.weekday() in (4, 5) else '평일'


def turn_on(rt, di):              # 이 방향 맨 앞에 회차 정류소를 넣는지
    return di == 1 and (TURN_SET is None or rt in TURN_SET)


NET = {nt: sim.Net(nt, speed=True) for nt in NT}

# ── 회차 보정: 로거 밤마다 운행마다 둘째 방향 앞쪽(2~12번째 정류소)의 (로거 − 계획) 중앙값 ──
nights = sorted(f[6:14] for f in os.listdir(DATA)
                if re.fullmatch(r'trips_\d{8}\.csv', f) and os.path.exists(os.path.join(DATA, f'pass_{f[6:14]}.parquet')))
LOGS = {}                                      # 밤 → (운행 표, {(노선, 차, 바퀴): {순번: 밤 분}}): 아래 짝짓기 및 build_arrival.py도 씀
diffs = collections.defaultdict(list)          # (노선, 출발 끝) → [운행마다 분]
for n in nights:
    net = NET[ntype_of(n)]
    T = pd.read_csv(os.path.join(DATA, f'trips_{n}.csv'), encoding='utf-8-sig', dtype={'veh': str})
    T = T[(T['cycle'] == 0) | (T['route'] == 'N30')]          # 현행안(opt_v6.runs_from_trips)과 같음: N30만 두 바퀴
    P = pd.read_parquet(os.path.join(DATA, f'pass_{n}.parquet'))
    P['veh'] = P['veh'].astype(str)
    G = {k: dict(zip(g['seq'].astype(int), g['t'].astype(float))) for k, g in P.groupby(['route', 'veh', 'cycle'])}
    LOGS[n] = (T, G)
    for x in T.itertuples(index=False):
        rt = x.route
        if rt not in net.r:
            continue
        N, K = net.r[rt]['N'], net.r[rt]['T']
        s_ = int(x.start_seq)
        if s_ <= 9:                                              # 출발 끝 가리기: opt_v6.runs_from_trips와 같은 규칙
            s0, t0 = 0, float(x.t_dep) - (s_ - 1)
        elif abs(s_ - (K + 1)) <= 8:
            s0, t0 = K, float(x.t_dep) - max(s_ - (K + 1), 0)
        else:
            continue
        obs = G.get((rt, str(x.veh), int(x.cycle)))
        if not obs:
            continue
        (seq, tm), = sim.plan_passes(net, rt, [(s0, t0)])
        ra = K if s0 == 0 else 0                                 # 둘째 방향의 첫 정류소
        d = [obs[ra + j + 1] - float(tm[(ra + j - s0) % N]) for j in range(1, 12) if (ra + j + 1) in obs]
        if len(d) >= 4:
            diffs[(rt, s0)].append(statistics.median(d))
LAY = {k: min(max(statistics.median(v), LAY_LO), LAY_HI) for k, v in diffs.items() if len(v) >= LAY_MIN_RUNS}
LAY_USE = {k: (0.0 if LAY_MODE == 'off' else min(v, 0.0) if LAY_MODE == 'neg' else v) for k, v in LAY.items()}   # 앱에 넣는 값


# ── 현행안 출발을 정류소마다 펼침(둘째 방향에 회차 보정, 방향 1 맨 앞에 회차 정류소) ──
def dir_stops(rt, di):
    """방향의 정류소 번호(0부터, routes.json 순서). 방향 1은 회차 정류소(turn-1)를 맨 앞에(turn_on)"""
    N, K = len(sim.R[rt]['stops']), sim.R[rt]['turn']
    return list(range(0, K)) if di == 0 else ([K - 1] if turn_on(rt, di) else []) + list(range(K, N))


def run_times(net, rt, s0, seq, tm, di):
    """한 운행(plan_passes 결과)의 방향 di 정류소 시각(밤 분): dir_stops(rt, di) 순서"""
    N, K = net.r[rt]['N'], net.r[rt]['T']
    if s0 not in (0, K):
        sys.exit(f'[ERROR] {rt}: 출발 정류소 {s0}가 기점(0)도 반대쪽 끝({K})도 아님')
    a, b = (0, K - 1) if di == 0 else (K, N - 1)
    st = (a - s0) % N
    if not all(int(seq[st + j]) == a + j for j in range(b - a + 1)):
        sys.exit(f'[ERROR] {net.ntype} {rt}: 정류소 순서가 예상과 다름')
    add = LAY_USE.get((rt, s0), 0.0) if a != s0 else 0.0           # 이 방향이 그 운행의 둘째 방향이면 회차 보정
    L = [float(tm[st + j]) + add for j in range(b - a + 1)]
    if turn_on(rt, di):
        if st > 0:                     # 방향 0을 돌고 온 운행: 회차 정류소에 닿은 시각(계획은 쉬지 않음) = 첫 정류소 시각 − 구간 시간
            if int(seq[st - 1]) != K - 1:
                sys.exit(f'[ERROR] {net.ntype} {rt}: 회차 정류소 순서가 예상과 다름')
            t_turn = float(tm[st - 1]) + add
        else:                          # 방향 1 첫 정류소에서 떠난 운행: 그 시각 − 회차 정류소 → 첫 정류소 구간 시간(그 시각 무렵 시간대)
            t0, med = float(tm[0]), net.r[rt]['med']
            t_turn = t0 - float(med[K - 1, sim.hour_index(t0 - med[K - 1, sim.hour_index(t0)])])
        L = [t_turn] + L
    return L


scen = {nt: json.load(open(os.path.join(DATA, f'scen_v6_base_{nt}.json'), encoding='utf-8')) for nt in NT}
PLAN = {}                                # (밤 유형, 노선) → [운행마다 {방향: [정류소별 밤 분]}]
RANK = {}                                # (밤 유형, 노선, 방향) → {운행 번호: 방향 안 차편 순번}
per = collections.defaultdict(dict)      # (노선, 방향) → {밤 유형: [[정류소별 밤 분] …](방향 첫 정류소 시각 순)}
for nt in NT:
    net = NET[nt]
    for rt, runs in scen[nt].items():
        P = sim.plan_passes(net, rt, runs)
        pr = [dict() for _ in runs]
        for di in (0, 1):
            L = [run_times(net, rt, int(s0), seq, tm, di) for (s0, _), (seq, tm) in zip(runs, P)]
            order = sorted(range(len(runs)), key=lambda ri: L[ri][0])         # 안정 정렬: 방향 첫 정류소 시각 순
            RANK[(nt, rt, di)] = {ri: j for j, ri in enumerate(order)}
            per[(rt, di)][nt] = [L[ri] for ri in order]
            for ri in range(len(runs)):
                pr[ri][di] = L[ri]
        PLAN[(nt, rt)] = pr


# ── 로거 밤: 실제 운행 ↔ 현행안 운행(출발 끝마다 출발 시각 순서를 지키는 짝) ──
def align(A, B, skip):
    """정렬된 시각 A(실제) 및 B(계획)를 순서를 지켜 짝지음: 합(|차|) + 짝 없는 것마다 skip이 가장 작게 → [(A 번호, B 번호)]"""
    n, m = len(A), len(B)
    D = np.zeros((n + 1, m + 1)); D[0, :] = np.arange(m + 1) * skip; D[:, 0] = np.arange(n + 1) * skip
    bk = np.zeros((n + 1, m + 1), np.int8)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            c = (D[i - 1, j - 1] + abs(A[i - 1] - B[j - 1]), D[i - 1, j] + skip, D[i, j - 1] + skip)
            k = min(range(3), key=c.__getitem__)
            D[i, j], bk[i, j] = c[k], k
    i, j, out = n, m, []
    while i > 0 and j > 0:
        k = bk[i, j]
        if k == 0:
            out.append((i - 1, j - 1)); i -= 1; j -= 1
        elif k == 1:
            i -= 1
        else:
            j -= 1
    return out[::-1]


MATCH = {}                               # 밤 → [(노선, 운행 번호, 차, 바퀴, 실제 − 현행안 출발(분))]
MATCH_STAT = collections.Counter()
for n in nights:
    nt = ntype_of(n)
    T, _G = LOGS[n]
    mt = []
    for rt, g in T.groupby('route'):
        if rt not in scen[nt]:
            continue
        K = sim.R[rt]['turn']
        act = collections.defaultdict(list)
        for x in g.itertuples(index=False):
            s_ = int(x.start_seq)
            if s_ <= 9:                                                  # 출발 끝 가리기: 위 회차 보정과 같은 규칙
                act[0].append((float(x.t_dep) - (s_ - 1), str(x.veh), int(x.cycle)))
            elif abs(s_ - (K + 1)) <= 8:
                act[K].append((float(x.t_dep) - max(s_ - (K + 1), 0), str(x.veh), int(x.cycle)))
        runs = scen[nt][rt]
        for s0 in sorted({int(s) for s, _ in runs}):
            idx = sorted((t, ri) for ri, (s, t) in enumerate(runs) if int(s) == s0)
            A = sorted(act.get(s0, []))
            pairs = align([a[0] for a in A], [t for t, _ in idx], SKIP)
            MATCH_STAT['plan_runs'] += len(idx); MATCH_STAT['actual'] += len(A); MATCH_STAT['paired'] += len(pairs)
            for ia, ib in pairs:
                mt.append((rt, idx[ib][1], A[ia][1], A[ia][2], A[ia][0] - idx[ib][0]))
    MATCH[n] = mt

# ── 정류소 막차(lastBoard, 밤 분: 정류소 시각표의 로거 보정 막차) ──
csv_rows = collections.defaultdict(list)
for r in csv.DictReader(open(STOPS_CSV, encoding='utf-8-sig')):
    csv_rows[r['노선']].append(r)
LB = {}                                  # (노선, 방향) → [정류소별 밤 분 또는 None](dir_stops 순서, 방향 1의 회차 정류소는 None)
for rt, rs in csv_rows.items():
    rs.sort(key=lambda r: int(r['순번']))
    if rt not in sim.R:
        continue
    K = sim.R[rt]['turn']
    lb = [None if tsec(r['막차예정']) is None else (tsec(r['막차예정']) - 86400) / 60.0 for r in rs]
    LB[(rt, 0)] = lb[:K]
    LB[(rt, 1)] = ([None] if turn_on(rt, 1) else []) + lb[K:]

# ── 두 밤 유형 평균, 차편별 쉬는 시간 ──
AVG = {}                                 # (노선, 방향) → [[정류소별 밤 분] 차편마다](옮기기 전)
for (rt, di), v in per.items():
    A, B = v['평일'], v['휴일전날']
    AVG[(rt, di)] = [[(x + y) / 2 for x, y in zip(ra, rb)] for ra, rb in zip(A, B)]
REST_OBS = collections.defaultdict(list)  # (노선, 방향, 차편) → [(밤, 분)] 둘째 방향 차편의 밤별 (로거 − 앱) 중앙값(방향 2~12번째 정류소)
REST_STOP = collections.defaultdict(lambda: collections.defaultdict(list))   # (노선, 방향, 차편) → {정류소 칸: [밤마다 로거 − 앱(분)]}
for n in nights:
    nt = ntype_of(n)
    _T, OBS = LOGS[n]
    for rt, ri, veh, cyc, _dd in MATCH[n]:
        obs = OBS.get((rt, veh, cyc))
        if not obs:
            continue
        s0, K = int(scen[nt][rt][ri][0]), sim.R[rt]['turn']
        for di in (0, 1):
            a0 = 0 if di == 0 else K
            if a0 == s0:                                                   # 그 운행의 첫 방향
                continue
            off = 1 if turn_on(rt, di) else 0
            key = (rt, di, RANK[(nt, rt, di)][ri])
            app = AVG[(rt, di)][key[2]]
            d = [obs[a0 + i + 1] - app[i + off] for i in range(1, 12) if (a0 + i + 1) in obs]
            if len(d) >= 4:
                REST_OBS[key].append((n, statistics.median(d)))
                for i in range(len(app) - off):
                    if (a0 + i + 1) in obs:
                        REST_STOP[key][i + off].append(obs[a0 + i + 1] - app[i + off])
REST_TAB = {}                            # (노선, 방향, 차편) → [밤 수, 최소, 10%, 50%, 90%, 최대, 한결같음, REST_Q % 값]
for key, v in REST_OBS.items():
    d = np.array([x[1] for x in v])
    q10, q50, q90 = np.percentile(d, [10, 50, 90])
    same = bool((d > 0).all() or (d < 0).all())
    ok = len(d) >= REST_MIN_N and same and (q90 - q10) <= REST_SPREAD and abs(q50) >= REST_MIN
    if REST_MODE == 'off' or (REST_MODE == 'pos' and q50 < 0):
        ok = False
    REST_TAB[key] = [len(d), float(d.min()), float(q10), float(q50), float(q90), float(d.max()), ok, float(np.percentile(d, REST_Q))]


def back_pass(t, s):
    """옮긴 시각이 정류소 순서대로 늘어나게 앞 정류소 값을 줄임(앞당기는 쪽이라 놓치지 않음)"""
    for i in range(len(s) - 2, -1, -1):
        s[i] = min(s[i], s[i + 1] + (t[i + 1] - t[i]))
    return s


SHIFT = {}                               # (노선, 방향) → [차편마다 [정류소마다 옮긴 분]]
REST_CUT = collections.Counter()
for (rt, di), trips in AVG.items():
    lb, off = LB[(rt, di)], (1 if turn_on(rt, di) else 0)
    out_sh = []
    for j, t in enumerate(trips):
        v = REST_TAB.get((rt, di, j))
        s = [0.0] * len(t)
        if v and v[6]:
            base = v[7]
            st = REST_STOP[(rt, di, j)]
            for i in range(off, len(t)):
                x = st.get(i, [])
                if base < 0:                 # 계획이 늦은 차편: 차편 전체를 그 값만큼 앞당김(놓치지 않는 쪽)
                    s[i] = base
                elif len(x) >= REST_MIN_N:   # 늦추기: 정류소마다 그 정류소 값(같은 %)을 넘지 않게(뒤쪽에서 따라잡는 차편)
                    s[i] = max(0.0, min(base, float(np.percentile(x, REST_Q))))
            if off:
                s[0] = s[1]                  # 회차 정류소 출발 = 방향 첫 정류소와 같은 만큼
            for i, x in enumerate(t):        # 정류소 막차 + 2분 안이던 정류소는 옮긴 뒤에도 그 안에
                if s[i] > 0 and lb[i] is not None and x <= lb[i] + 2.0:
                    s[i] = min(s[i], lb[i] + 2.0 - x)
            s = back_pass(t, [0.0 if abs(y) < 0.1 else y for y in s])   # 6초 안은 옮기지 않음
            if base > 0 and abs(max(s) - base) > 0.05:
                REST_CUT[f'{rt}-{di}'] += 1
        out_sh.append(s)
    SHIFT[(rt, di)] = out_sh

# 대조: 둘째 방향 정류소 × 밤 표본의 (로거 − 앱)에서 앱이 1분 넘게 늦은(그 시각에 나가면 놓치는) 비율 및 |차| 평균, 옮기기 전 → 뒤
_cmp = collections.Counter(); _ab0 = []; _ab1 = []
for key, stv in REST_STOP.items():
    rt, di, j = key
    for i, xs in stv.items():
        for x in xs:
            y = x - SHIFT[(rt, di)][j][i]
            _cmp['n'] += 1; _cmp['late0'] += x < -1.0; _cmp['late1'] += y < -1.0
            _ab0.append(abs(x)); _ab1.append(abs(y))
CMP = {'표본': _cmp['n'], '앱이_1분넘게_늦음_전%': round(100 * _cmp['late0'] / max(1, _cmp['n']), 1),
       '앱이_1분넘게_늦음_뒤%': round(100 * _cmp['late1'] / max(1, _cmp['n']), 1),
       '차_평균분_전': round(float(np.mean(_ab0)), 2) if _ab0 else None, '차_평균분_뒤': round(float(np.mean(_ab1)), 2) if _ab1 else None}
# 정류소 막차 놓침(정류소 × 밤): 앱이 그 정류소에서 태우는 마지막 차편(정류소 막차 + 2분 안: engine.js) 시각보다 실제 마지막 통과(로거 모든 운행)가
#   1분(3분) 넘게 이르면 놓침. 끝까지 기록된 밤(마지막 통과가 04:50 넘음)만, 방향 1의 회차 정류소 칸은 뺌(로거는 그 정류소 도착 시각)
LOBS = {}
for n in nights:
    d = {}
    for (rt, _v, _c), obs in LOGS[n][1].items():
        for s_, t in obs.items():
            if t > d.get((rt, s_), -1e9):
                d[(rt, s_)] = t
    if max(d.values(), default=-1e9) >= 290:
        LOBS[n] = d


def lastbus(shifted):
    tot = m1 = m3 = 0
    for (rt, di), rows in AVG.items():
        a0, off, lb = (0 if di == 0 else sim.R[rt]['turn']), (1 if turn_on(rt, di) else 0), LB[(rt, di)]
        M = np.array([[x + (SHIFT[(rt, di)][j][i] if shifted else 0.0) for i, x in enumerate(r)] for j, r in enumerate(rows)])
        for i in range(off, M.shape[1]):
            if lb[i] is None:
                continue
            ok = M[:, i][M[:, i] <= lb[i] + 2.0]
            if not len(ok):
                continue
            La = float(ok.max())
            for d in LOBS.values():
                Lo = d.get((rt, a0 + i - off + 1))
                if Lo is not None:
                    tot += 1; m1 += Lo < La - 1.0; m3 += Lo < La - 3.0
    return [tot, round(100 * m1 / max(1, tot), 2), round(100 * m3 / max(1, tot), 2)]


CMP['막차놓침_밤'] = sorted(LOBS)
CMP['막차놓침_전[정류소x밤, 1분넘게%, 3분넘게%]'] = lastbus(False)
CMP['막차놓침_뒤[정류소x밤, 1분넘게%, 3분넘게%]'] = lastbus(True)

R = sim.R
out_routes, chk = {}, []
for rt in sorted(R, key=lambda x: int(x[1:])):
    n_wd, n_he = len(scen['평일'][rt]), len(scen['휴일전날'][rt])
    if n_wd != n_he or n_wd != permit.get(rt):
        sys.exit(f'[ERROR] {rt}: 운행 수 평일 {n_wd}, 휴일전날 {n_he}, 인가 {permit.get(rt)}가 같지 않음')
    stops = R[rt]['stops']
    dirs, tab = [], []
    for di in (0, 1):
        A, B = per[(rt, di)]['평일'], per[(rt, di)]['휴일전날']
        sh = SHIFT[(rt, di)]
        avg = [[x + y for x, y in zip(row, sh[j])] for j, row in enumerate(AVG[(rt, di)])]
        diff = max(abs(ra[0] - rb[0]) for ra, rb in zip(A, B))
        cols = [sorted(col) for col in zip(*avg)]                     # 정류소마다 작은 순(앞지르기 없게)
        trips = [[sec(cols[i][j]) for i in range(len(cols))] for j in range(len(avg))]
        swaps = sum(1 for j in range(len(avg)) for i in range(len(cols)) if abs(cols[i][j] - avg[j][i]) > 1e-9)
        assert all(t[i] <= t[i + 1] for t in trips for i in range(len(t) - 1))
        assert all(trips[j][i] <= trips[j + 1][i] for j in range(len(trips) - 1) for i in range(len(cols)))
        ds = dir_stops(rt, di)
        k0 = 1 if turn_on(rt, di) else 0
        dirs.append({'방향': stops[0 if di == 0 else R[rt]['turn']]['dir'], '정류소ID': [stops[s]['id'] for s in ds],
                     '회차정류소_앞': turn_on(rt, di),
                     '쉬는시간_넣은초': [[int(round(60 * y[k0])), int(round(60 * max(y, key=abs)))] for y in sh],
                     '차편': trips})
        chk.append((rt, di, len(trips), round(diff, 1), swaps))
        for j in range(len(trips)):
            v = REST_TAB.get((rt, di, j))
            if v:
                tab.append([di, j] + [v[0]] + [round(x, 1) for x in v[1:6]] + [round(sh[j][k0], 1), round(max(sh[j], key=abs), 1)])
    out_routes[rt] = {'인가_운행': permit[rt],
                      '현행안_출발': {nt: [[int(s), round(t, 2)] for s, t in sorted(scen[nt][rt], key=lambda z: z[1])] for nt in NT},
                      '회차보정_넣은분': {str(s0): round(LAY_USE.get((rt, s0), 0.0), 2) for s0 in sorted({int(s) for s, _ in scen['평일'][rt]})},
                      '차편보정': tab,
                      '방향': dirs}

lay_tab = {f'{k[0]}@{k[1]}': [round(v, 1), len(diffs[k]), round(sorted(diffs[k])[len(diffs[k]) // 4], 1), round(sorted(diffs[k])[(3 * len(diffs[k])) // 4], 1)]
           for k, v in sorted(LAY.items(), key=lambda z: (int(z[0][0][1:]), z[0][1]))}
n_rest = sum(1 for v in SHIFT.values() for x in v if any(x))
turn_list = sorted({rt for rt in R if turn_on(rt, 1)}, key=lambda x: int(x[1:]))
out = {'만든시각': time.strftime('%Y-%m-%d %H:%M'),
       '설명': '2단계 현행안 시각표(로거 11/27~30 기점 출발 중앙값, 운행 수 = 2026.10 인가현황 총운행횟수; 평일 및 휴일전날 평균) × '
               '2단계 계획 구간 시간(TOPIS 노선, 구간, 시간대 중앙값 × 로거 한 바퀴 보정)'
               + {'off': '', 'neg': f' + 회차 보정(로거 {len(nights)}밤, 계획이 늦은 쪽만 앞당김)', 'all': f' + 회차 보정(로거 {len(nights)}밤)'}[LAY_MODE]
               + ('' if REST_MODE == 'off' else f' + 차편별 쉬는 시간(로거 {len(nights)}밤이 한결같은 둘째 방향 차편 {n_rest}개, 밤별 값의 {REST_Q:g}% 값)')
               + (f', 방향 1 맨 앞에 회차 정류소({len(turn_list)}노선)' if turn_list else '')
               + ', 정류소 막차는 정류소 시각표의 로거 보정',
       '자료': {'현행안': [f'scen_v6_base_{nt}.json' for nt in NT], '자료폴더': os.path.relpath(DATA, PROJ),
              '인가현황': os.path.basename(PERMIT), '계획모형': 'scripts/opt2/sim.py Net(speed=True), plan_passes',
              '회차보정_로거밤': nights},
       '시각단위': '초(앞날 0시 기준: 자정 넘으면 86400 넘음)',
       '회차보정': {'방식': LAY_MODE, '설명': '잰값 = 노선@출발 정류소 번호: [로거 − 계획 중앙값(분), 운행 수, 25%, 75%] (운행의 둘째 방향). '
                                         '앱에 넣은 값은 노선마다 회차보정_넣은분(neg = 음수만, off = 0, all = 모두)', '잰값': lay_tab},
       '차편보정': {'방식': REST_MODE, '규칙': {'밤수_하한': REST_MIN_N, '폭_상한분(10~90%)': REST_SPREAD, '옮길값_하한분(가운데 값)': REST_MIN,
                                          '옮길값_%': REST_Q, '짝_벌점분': SKIP},
                '대조': CMP,
                '설명': '노선마다 차편보정 = [방향, 차편 순번, 밤 수, 최소, 10%, 50%, 90%, 최대, 방향 첫 정류소에서 옮긴 분, 가장 크게 옮긴 분]. '
                      '둘째 방향 차편의 밤별 (로거 − 앱) 중앙값(방향 2~12번째 정류소). 모든 밤이 같은 쪽, 10~90% 폭 이하, 가운데 값 하한 이상이면 '
                      '옮길값_% 값만큼 옮김(늦출 때는 정류소마다 그 정류소 값과 정류소 막차 안으로 줄임). '
                      '방향마다 쉬는시간_넣은초 = 차편마다 [방향 첫 정류소, 가장 크게] 옮긴 초. 대조 = 둘째 방향 정류소 × 밤 표본의 (로거 − 앱)'},
       '회차정류소': {'노선': turn_list,
                 '설명': "방향 1의 '회차정류소_앞'이 true면 정류소ID 맨 앞 = 정류소 시각표의 방향 0 마지막 정류소(회차 정류소). "
                       '시각 = 방향 1 첫 정류소 시각 − 그 구간 계획 시간. 방향 1 운행이 모두 회차 정류소를 지나는 노선만'},
       '노선': out_routes}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
tmp = OUT + '.tmp'
json.dump(out, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
os.replace(tmp, OUT)
print('로거 밤', len(nights), nights[0], '~', nights[-1], '| 회차 보정 방식', LAY_MODE, '| 잰값(분, 운행 수, 25~75%):', lay_tab)
print('넣은 회차 보정(분):', {f'{k[0]}@{k[1]}': round(v, 1) for k, v in sorted(LAY_USE.items(), key=lambda z: (int(z[0][0][1:]), z[0][1])) if v})
print('짝짓기: 계획 운행', MATCH_STAT['plan_runs'], '/ 실제 운행(기점 출발)', MATCH_STAT['actual'], '/ 짝', MATCH_STAT['paired'])
moved = sorted(((rt, di, j, round(max(x, key=abs), 1), round(REST_TAB[(rt, di, j)][3], 1)) for (rt, di), v in SHIFT.items() for j, x in enumerate(v) if any(x)),
               key=lambda z: (int(z[0][1:]), z[1], z[2]))
print(f'차편별 쉬는 시간({REST_MODE}, {REST_Q:g}% 값): 둘째 방향 차편 {len(REST_TAB)}개 중 한결같음 {sum(1 for v in REST_TAB.values() if v[6])}, 옮김 {len(moved)}'
      f'(늦춤 {sum(1 for x in moved if x[3] > 0)}, 앞당김 {sum(1 for x in moved if x[3] < 0)}), 정류소 값 및 막차로 줄인 차편 {sum(REST_CUT.values())}')
print('  옮긴 차편(노선, 방향, 순번, 가장 크게 옮긴 분, 잰 가운데 값):', moved)
print('  대조(둘째 방향 정류소 × 밤):', CMP)
print('회차 정류소에서 타기:', turn_list or '없음')
print('노선', len(out_routes), '방향', len(chk), '편도 차편', sum(c[2] for c in chk), '(인가 합 × 2 =', 2 * sum(permit.values()), ')')
print('방향별 [노선, 방향, 차편, 두 밤 유형 첫 정류소 최대 차(분), 앞지르기로 바꾼 칸]:', chk)
print('→', OUT, round(os.path.getsize(OUT) / 1e3), 'KB')
