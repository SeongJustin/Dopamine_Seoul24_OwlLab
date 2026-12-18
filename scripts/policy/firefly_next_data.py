# -*- coding: utf-8 -*-
"""firefly_next.py 자료 읽기: 경로, 상수, 장소 대표점 표, 도시데이터, 정류소, 반딧불이 및 생활이동 OD 읽기와 접근성 계산"""
import json
import os

import numpy as np
import pandas as pd
from pyproj import Transformer

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
RAW = os.path.join(PROJ, '01_원천데이터')
PRO = os.path.join(PROJ, '02_가공데이터')
OUT = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_정책실험')
PFX = os.path.join(OUT, '반딧불이_다음노선')

CITY_NIGHTS = ['20261129', '20261130', '20261201', '20261202', '20261203', '20261204']
FF_NIGHTS = ['20261201', '20261202', '20261203', '20261204']
CROWD_HOURS = (0, 1, 2)            # 도시데이터 PPLTN_TIME 00:00 ~ 02:40 (20분 간격 9점)
SVC0, SVC1 = 25 * 60, 27 * 60      # 운행 수를 세는 창: 01:00 ~ 03:00 (24시 넘김 표기, 분)
R_MAIN, R_SENS = 500, (300, 800)   # 걸어서 닿는 반경(m)
OD_MONTHS = ['202608', '202609', '202610']
OD_HOURS = ('01', '02-03')
OD_TT = ('60분이하', '60~120분')     # 120분 넘는 '이동'은 머묾일 수 있어 뺌(R2와 같음)
CONGEST_UP = ('보통', '약간 붐빔', '붐빔')
COST_BUS_HOUR = 37893              # 원/대/시간 (2024 표준운송원가 하루 가동비 ÷ 약 19.4시간, 하한)

TO5186 = Transformer.from_crs('EPSG:4326', 'EPSG:5186', always_xy=True)

# 장소 대표점(근사). 도시데이터 장소 영역(폴리곤)이 프로젝트에 없어, 장소마다 가까운 지하철역('역:') 또는
# 버스 정류소('정:', 서울 안 같은 이름 정류소들의 평균) 좌표로 대신한다. '|'로 여럿이면 그 평균점.
# 근사 정도: 높 = 역 이름 장소 및 바로 앞 정류소, 중 = 넓은 구역의 대표점, 낮 = 영역을 잘 모름(수백 m~1 km 어긋날 수 있음)
ANCHOR = {
    'POI001': ('역:삼성', '중'), 'POI002': ('역:동대문역사문화공원|역:동대문', '중'), 'POI003': ('역:명동|역:을지로입구', '중'),
    'POI004': ('역:이태원', '중'), 'POI005': ('역:잠실', '중'), 'POI006': ('역:종로3가', '중'),
    'POI007': ('역:홍대입구|역:상수|역:합정', '중'), 'POI008': ('역:경복궁', '중'), 'POI009': ('역:광화문|역:시청', '중'),
    'POI010': ('역:종각', '높'), 'POI011': ('정:서울암사동유적', '높'), 'POI012': ('역:종로3가|역:안국', '중'),
    'POI013': ('역:가산디지털단지', '높'), 'POI014': ('역:강남', '높'), 'POI015': ('역:건대입구', '높'),
    'POI016': ('역:고덕', '높'), 'POI017': ('역:고속터미널', '높'), 'POI018': ('역:교대', '높'),
    'POI019': ('역:구로디지털단지', '높'), 'POI020': ('역:구로', '높'), 'POI021': ('역:군자', '높'),
    'POI023': ('역:대림', '높'), 'POI024': ('역:동대문', '높'), 'POI025': ('역:뚝섬', '높'),
    'POI026': ('역:미아사거리', '높'), 'POI027': ('역:발산', '높'), 'POI029': ('역:사당', '높'),
    'POI030': ('역:삼각지', '높'), 'POI031': ('역:서울대입구', '높'), 'POI032': ('역:마곡나루', '높'),
    'POI033': ('역:서울역', '높'), 'POI034': ('역:선릉', '높'), 'POI035': ('역:성신여대입구', '높'),
    'POI036': ('역:수유', '높'), 'POI037': ('역:신논현|역:논현', '높'), 'POI038': ('역:신도림', '높'),
    'POI039': ('역:신림', '높'), 'POI040': ('역:신촌|역:이대', '높'), 'POI041': ('역:양재', '높'),
    'POI042': ('역:역삼', '높'), 'POI043': ('역:연신내', '높'), 'POI044': ('역:오목교', '중'),
    'POI045': ('역:왕십리', '높'), 'POI046': ('역:용산', '높'), 'POI047': ('역:이태원', '높'),
    'POI048': ('역:장지', '높'), 'POI049': ('역:장한평', '높'), 'POI050': ('역:천호', '높'),
    'POI051': ('역:총신대입구', '높'), 'POI052': ('역:충정로', '높'), 'POI053': ('역:합정', '높'),
    'POI054': ('역:혜화', '높'), 'POI055': ('역:홍대입구', '높'), 'POI056': ('역:회기', '높'),
    'POI058': ('역:가락시장', '높'), 'POI059': ('정:신사역8번출구.가로수길', '중'), 'POI060': ('역:종로5가', '중'),
    'POI061': ('역:김포공항', '중'), 'POI063': ('역:노량진', '높'), 'POI064': ('역:시청', '중'),
    'POI066': ('정:북촌한옥마을입구.정세권활동터', '중'), 'POI067': ('역:경복궁', '중'), 'POI068': ('역:성수|역:뚝섬', '중'),
    'POI070': ('역:쌍문', '높'), 'POI071': ('정:한양아파트.압구정로데오역', '중'), 'POI072': ('역:여의도', '중'),
    'POI073': ('정:연남동|정:연남동주민센터', '중'), 'POI074': ('역:영등포', '중'), 'POI076': ('역:신용산|역:삼각지', '중'),
    'POI077': ('역:이태원|역:녹사평', '낮'),
    'POI078': ('정:안국역6번출구.인사동문화의거리|정:인사동들머리.3.1독립선언터', '중'),
    'POI079': ('역:창동', '중'), 'POI080': ('정:청담사거리|정:한양아파트.압구정로데오역', '중'), 'POI081': ('역:청량리|역:제기동', '중'),
    'POI082': ('정:해방촌오거리|역:녹사평', '중'), 'POI083': ('역:동대문역사문화공원', '높'),
    'POI084': ('정:DMC첨단산업센터|정:누리꿈스퀘어.MBC', '중'), 'POI085': ('역:개화산', '낮'),
    'POI086': ('정:고척스카이돔.동양미래대.성심병원', '높'), 'POI087': ('역:암사', '낮'), 'POI088': ('역:광화문', '높'),
    'POI089': ('역:이촌', '중'), 'POI090': ('정:난지한강공원', '중'), 'POI091': ('정:남산서울타워', '낮'),
    'POI092': ('정:노들섬', '높'), 'POI093': ('역:자양', '중'), 'POI094': ('역:망원', '낮'),
    'POI095': ('정:반포대교남단.한강시민공원입구', '중'), 'POI096': ('정:북서울꿈의숲', '중'), 'POI098': ('역:서초', '낮'),
    'POI100': ('역:대공원', '중'), 'POI101': ('역:뚝섬|정:서울숲역', '중'), 'POI102': ('역:아차산', '낮'),
    'POI103': ('정:선유도공원', '중'), 'POI104': ('역:어린이대공원', '중'), 'POI105': ('역:여의나루', '중'),
    'POI106': ('역:월드컵경기장', '중'), 'POI107': ('정:응봉역.광희중', '낮'), 'POI108': ('역:이촌', '중'),
    'POI109': ('역:종합운동장', '높'), 'POI110': ('역:잠실새내', '낮'), 'POI111': ('역:잠원', '낮'),
    'POI112': ('정:청계산.원터골', '중'),
    'POI114': ('정:북창동.남대문시장|정:북창동.소공동주민센터건너', '높'), 'POI115': ('역:회현', '높'),
    'POI116': ('역:종로3가', '중'), 'POI117': ('역:신정네거리', '높'), 'POI118': ('역:잠실새내', '높'),
    'POI119': ('역:잠실', '높'), 'POI120': ('역:잠실', '중'), 'POI121': ('역:송파나루', '중'),
    'POI122': ('역:신촌', '중'), 'POI123': ('정:보라매공원', '중'), 'POI124': ('역:독립문', '중'),
    'POI125': ('정:안양천입구', '낮'), 'POI126': ('역:국회의사당', '낮'), 'POI127': ('역:몽촌토성|역:올림픽공원', '중'),
    'POI128': ('정:홍제폭포.동신병원', '높'), 'POI129': ('역:안국', '중'), 'POI130': ('역:시청', '높'),
    'POI131': ('정:숭례문', '높'),
}


def hm(s):
    """'23:28', '27:12' 같은 값 → 분(24시 넘김 그대로). 빈 값은 NaN"""
    if not isinstance(s, str) or ':' not in s:
        return np.nan
    a, b = s.strip().split(':')[:2]
    if not a or not b:
        return np.nan
    return int(a) * 60 + int(b)


def xy(lon, lat):
    x, y = TO5186.transform(np.asarray(lon, float), np.asarray(lat, float))
    return np.asarray(x), np.asarray(y)


def night_type(night):
    """밤 n의 다음 날이 토요일이나 일요일이면 '휴일전날'(이 기간 11/30~12/5에는 공휴일이 없음)"""
    nxt = pd.Timestamp(night) + pd.Timedelta(days=1)
    return '휴일전날' if nxt.weekday() >= 5 else '평일'


def load_city():
    """도시데이터 실측 행(응답의 맨 위 값; 예측 FCST_PPLTN은 원문 jsonl에만 있어 쓰지 않음)"""
    fs = [os.path.join(RAW, '실시간_도시데이터', f'{n}_밤', f'인구_{n}.csv') for n in CITY_NIGHTS]
    d = pd.concat([pd.read_csv(f, encoding='utf-8-sig') for f in fs], ignore_index=True)
    n_all = len(d)
    d = d[d.result_code == 'INFO-000'].copy()
    n_ok = len(d)
    d['pt'] = pd.to_datetime(d.PPLTN_TIME)
    d = d.sort_values('poll_time').drop_duplicates(['AREA_CD', 'pt'])
    d['night'] = (d.pt - pd.to_timedelta((d.pt.dt.hour < 12).astype(int), unit='D')).dt.strftime('%Y%m%d')
    d['ntype'] = d.night.map({n: night_type(n) for n in CITY_NIGHTS})
    d['mid'] = (d.AREA_PPLTN_MIN + d.AREA_PPLTN_MAX) / 2
    d['vis'] = d.mid * d.NON_RESNT_PPLTN_RATE / 100
    d['up'] = d.AREA_CONGEST_LVL.isin(CONGEST_UP)
    meta = {'ok': n_ok, 'parse_fail': n_all - n_ok}
    return d, meta


def place_crowd(d):
    w = d[d.pt.dt.hour.isin(CROWD_HOURS)]
    # 밤마다 평균을 낸 뒤 밤 평균(밤마다 점 수가 조금 달라도 같은 무게)
    pn = w.groupby(['AREA_CD', 'night', 'ntype']).agg(mid=('mid', 'mean'), vis=('vis', 'mean'), up=('up', 'mean'),
                                                     mn=('AREA_PPLTN_MIN', 'mean'), mx=('AREA_PPLTN_MAX', 'mean'),
                                                     n=('mid', 'size')).reset_index()
    g = pn.groupby('AREA_CD').agg(심야인구=('mid', 'mean'), 심야비상주=('vis', 'mean'), 인구_하한=('mn', 'mean'),
                                  인구_상한=('mx', 'mean'), 보통이상_몫=('up', 'mean'), 밤수=('night', 'nunique'),
                                  자료점수=('n', 'sum'))
    wd = pn[pn.ntype == '평일'].groupby('AREA_CD')[['mid', 'vis']].mean().add_suffix('_평일')
    he = pn[pn.ntype == '휴일전날'].groupby('AREA_CD')[['mid', 'vis']].mean().add_suffix('_금')
    g = g.join(wd).join(he).rename(columns={'mid_평일': '심야인구_평일', 'vis_평일': '심야비상주_평일',
                                            'mid_금': '심야인구_금', 'vis_금': '심야비상주_금'})
    g['비상주_비율'] = g.심야비상주 / g.심야인구
    # 밤사이 줄어든 인구(00시대 평균 - 03시대 평균): 밤에 떠난 사람의 하한 근사(참고)
    h0 = d[d.pt.dt.hour == 0].groupby(['AREA_CD', 'night']).mid.mean()
    h3 = d[d.pt.dt.hour == 3].groupby(['AREA_CD', 'night']).mid.mean()
    g['감소_00to03'] = (h0 - h3).groupby('AREA_CD').mean()
    return g


def anchor_points(places):
    st = pd.read_csv(os.path.join(PRO, '막차계산기', '지하철역_N버스_연계.csv'), encoding='utf-8-sig')
    st = st[st.좌표근거 != '못찾음'].drop_duplicates('역사명').set_index('역사명')   # 자양역만 '역이름 정류소 1곳' 좌표
    bs = pd.read_parquet(os.path.join(PRO, '2단계_노선재설계', 'data', 'stops.parquet'))
    bs = bs[bs.seoul]
    rows = []
    for cd, nm in places[['AREA_CD', 'AREA_NM']].itertuples(index=False):
        spec, conf = ANCHOR[cd]
        pts = []
        for tok in spec.split('|'):
            kind, name = tok.split(':', 1)
            if kind == '역':
                r = st.loc[name]
                pts.append((float(r.경도), float(r.위도)))
            else:
                m = bs[bs.name == name]
                if m.empty:
                    raise SystemExit(f'[오류] 정류소 이름 없음: {name} ({cd} {nm})')
                pts.append((m.lon.mean(), m.lat.mean()))
        lon, lat = np.mean([p[0] for p in pts]), np.mean([p[1] for p in pts])
        rows.append((cd, spec.replace('역:', '').replace('정:', '정류소 ').replace('|', ' + '), conf, lon, lat))
    a = pd.DataFrame(rows, columns=['AREA_CD', '대표점', '근사', 'lon', 'lat'])
    a['x'], a['y'] = xy(a.lon, a.lat)
    # 대표점의 행정동 = 가장 가까운 서울 버스 정류소의 행정동(근사)
    bx, by = xy(bs.lon, bs.lat)
    dd = np.hypot(a.x.values[:, None] - bx[None, :], a.y.values[:, None] - by[None, :])
    a['adm_cd'] = bs.dong.values[dd.argmin(1)]
    return a


def load_nstops():
    t = pd.read_csv(os.path.join(PRO, '막차계산기', 'N버스_정류소_시각표.csv'), encoding='utf-8-sig', dtype={'정류소ID': str, 'ARS': str})
    t['f'] = t.첫차예정.map(hm)
    t['l'] = t.막차예정.map(hm)
    t = t.sort_values(['노선', '순번'])
    t['f'] = t.groupby(['노선', '방향']).f.transform(lambda s: s.ffill().bfill())   # 첫차 빈 3곳: 같은 방향 이웃 정류소 값
    t['l'] = t.l.fillna(29 * 60)                                                  # 막차 빈 46곳: 03시 뒤까지 다닌다고 봄
    t['hw'] = t['실측_평균배차(분)'].astype(float)
    t['hw_plan'] = t['배차간격_계획(분)'].astype(float)

    def runs(f, l, h):
        if not (h > 0) or np.isnan(f):
            return 0
        k = np.arange(0, 400)
        tt = f + k * h
        tt = tt[tt <= l]
        return int(((tt >= SVC0) & (tt < SVC1)).sum())
    t['runs'] = [runs(f, l, h) for f, l, h in zip(t.f, t.l, t.hw)]
    t['runs_plan'] = [runs(f, l, h) for f, l, h in zip(t.f, t.l, t.hw_plan)]
    t['x'], t['y'] = xy(t.경도, t.위도)
    return t


def load_firefly():
    """반딧불이01 정류소 + 위치 기록(4밤)으로 정류소별 01~03시 실제 통과 횟수와 노선 운행 사실"""
    base = os.path.join(RAW, '실시간_반딧불이로그')
    s = pd.read_csv(os.path.join(base, '노선정보_20261204', '정류소_113000009.csv'), encoding='utf-8-sig')
    with open(os.path.join(base, '노선정보_20261204', '노선요약.json'), encoding='utf-8') as fh:
        info = json.load(fh)[0]['item']
    s['x'], s['y'] = xy(s.gpsX, s.gpsY)
    seqs = s.seq.values
    per = []
    facts = []
    for n in FF_NIGHTS:
        p = pd.read_csv(os.path.join(base, f'{n}_밤', '반딧불이_위치.csv'), encoding='utf-8-sig', dtype={'vehId': str})
        p['t'] = pd.to_datetime(p.t)
        base_t = pd.Timestamp(n)
        p['m'] = (p.t - base_t).dt.total_seconds() / 60       # 밤 날짜 0시부터 분(24시 넘김)
        cnt = np.zeros(len(seqs))
        trips = []
        for vid, g in p.groupby('vehId'):
            g = g.sort_values('m')
            so = g.sectOrd.values
            mm = g.m.values
            # 정류소 k 통과 시각 ≈ sectOrd가 처음 k 이상이 된 기록 시각(2분 간격 기록)
            pass_t = np.array([mm[np.argmax(so >= k)] if (so >= k).any() else np.nan for k in seqs])
            cnt += (pass_t >= SVC0) & (pass_t < SVC1)
            trips.append((vid, mm.min(), mm.max(), so.min(), so.max()))
        tr = pd.DataFrame(trips, columns=['veh', 'm0', 'm1', 's0', 's1'])
        conc = p.groupby('t').vehId.nunique().max()
        facts.append({'night': n, 'veh': len(tr), 'dep_first': tr.m0.min(), 'dep_last': tr.m0.max(),
                      'end_last': tr.m1.max(), 'loop_med': float((tr.m1 - tr.m0).median()),
                      'full_loops': int(((tr.s0 <= 1) & (tr.s1 >= len(seqs))).sum()), 'max_conc': int(conc)})
        per.append(cnt)
    s['runs'] = np.mean(per, axis=0)
    return s, info, pd.DataFrame(facts)


def load_a21():
    t = pd.read_csv(os.path.join(RAW, '노선정류소', 'data.go.kr-15000193_N노선_경유정류소_20261128.csv'), encoding='utf-8-sig', dtype=str)
    t = t[t.노선 == '심야A21'].copy()
    t['x'], t['y'] = xy(t.gpsX.astype(float), t.gpsY.astype(float))
    return t


def access(a, ns, ff, a21, R):
    """대표점 R m 안 N버스 노선과 01~03시 운행 수(노선, 방향마다 가장 많은 정류소 값의 합, 두 방향 합)"""
    out = []
    nxy = np.c_[ns.x.values, ns.y.values]
    fxy = np.c_[ff.x.values, ff.y.values]
    axy = np.c_[a21.x.values, a21.y.values]
    for r in a.itertuples(index=False):
        dn = np.hypot(nxy[:, 0] - r.x, nxy[:, 1] - r.y)
        df = np.hypot(fxy[:, 0] - r.x, fxy[:, 1] - r.y)
        da = np.hypot(axy[:, 0] - r.x, axy[:, 1] - r.y)
        inn = ns[dn <= R]
        inf = ff[df <= R]
        runs_n = inn.groupby(['노선', '방향']).runs.max().sum() if len(inn) else 0
        runs_np = inn.groupby(['노선', '방향']).runs_plan.max().sum() if len(inn) else 0
        runs_f = inf.groupby('direction').runs.max().sum() if len(inf) else 0
        i = dn.argmin()
        j = df.argmin()
        out.append({'AREA_CD': r.AREA_CD, 'N_최근접_m': dn.min(), 'N_최근접_정류소': f'{ns.정류소명.iloc[i]}({ns.노선.iloc[i]})',
                    'N_노선수': inn.노선.nunique(), 'N_노선': ' '.join(sorted(inn.노선.unique())),
                    'N_운행_0103': float(runs_n), 'N_운행_0103_계획배차': float(runs_np),
                    '반딧_최근접_m': df.min(), '반딧_최근접_정류소': ff.stationNm.iloc[j], '반딧_운행_0103': float(runs_f),
                    'A21_500m안': 'Y' if da.min() <= 500 else ''})
    o = pd.DataFrame(out)
    o['운행합_0103'] = o.N_운행_0103 + o.반딧_운행_0103
    return o


def load_od():
    """생활이동 OD(02_가공데이터/생활이동_OD_심야/v3/월별) 2026년 8~10월, 01시 및 02-03시 묶음, 출발 동 ≠ 도착 동, 이동시간 120분 이하 → 밤 유형별 하룻밤 평균"""
    base = os.path.join(PRO, '생활이동_OD_심야', 'v3', '월별')
    parts, nights = [], {'평일': 0, '휴일전날': 0}
    for m in OD_MONTHS:
        meta = pd.read_csv(os.path.join(base, f'meta_{m}.csv'), encoding='utf-8-sig')
        for r in meta.itertuples(index=False):
            nights[r.night_type] += int(r.nights)
        d = pd.read_csv(os.path.join(base, f'od_night_{m}.csv.gz'), encoding='utf-8-sig',
                        dtype={'night_type': 'category', 'o': 'int32', 'd': 'int32', 'hour': 'category', 'grp': 'category',
                               'tt': 'category', 'cnt': 'float64', 'dist_m': 'float32', 'time_min': 'float32'})
        d = d[d.hour.isin(OD_HOURS) & d.tt.isin(OD_TT) & (d.o != d.d)]
        d['cd'] = d.cnt * d.dist_m
        parts.append(d.groupby(['night_type', 'o', 'd', 'grp'], observed=True)[['cnt', 'cd']].sum().reset_index())
    od = pd.concat(parts).groupby(['night_type', 'o', 'd', 'grp'], observed=True)[['cnt', 'cd']].sum().reset_index()
    od['dist_m'] = od.cd / od.cnt.where(od.cnt > 0)
    od['per_night'] = od.cnt / od.night_type.astype(str).map(nights)
    od['o'] = od.o.astype(str)
    od['d'] = od.d.astype(str)
    return od.drop(columns='cd'), nights


def od_night_check():
    """생활이동 밤별 합계로 9/3 밤 같은 이상값이 01~03시 평일 평균에서 차지하는 비중(필터 전 전체 이동 기준, 참고)"""
    s = pd.read_csv(os.path.join(PRO, '생활이동_OD_심야', 'v3', '밤별요약.csv'), encoding='utf-8-sig', dtype={'night': str, 'hour': str})
    s = s[s.night.str[:6].isin(OD_MONTHS) & s.hour.isin(['01', '02', '03'])]
    t = s.groupby(['night', 'night_type']).cnt_seoul_internal.sum().reset_index()
    out = {}
    for nt, g in t.groupby('night_type'):
        med = g.cnt_seoul_internal.median()
        top = g.sort_values('cnt_seoul_internal', ascending=False).iloc[0]
        out[nt] = {'밤수': len(g), '최대밤': top.night, '최대밤_배수': top.cnt_seoul_internal / med,
                   '최대밤_평균몫': top.cnt_seoul_internal / g.cnt_seoul_internal.sum()}
    return out
