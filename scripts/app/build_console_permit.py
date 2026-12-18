# -*- coding: utf-8 -*-
"""올빼미랩 콘솔 '변경 신고 검토' 자료: 03_결과물/3단계_막차계산기/data/console_permit.json 만들기
사용: python scripts/app/build_console_permit.py            (1초 안팎, 표준 라이브러리만)

무엇: 바꾼 시간표가 사업계획 변경 '신고'로 될지 '인가'가 필요할지 가늠하는 참고 표.
  법령 판단이 아니라 추정. 서울시 버스정책과 확인 전에는 결론으로 쓰지 않음.
읽는 것(01_원천데이터는 읽지 않음):
  - 현행 시간표   02_가공데이터/2단계_최적화_운행일/scen_v6_base_<평일|휴일전날>.json
                  (실시간 N버스 기록에서 되짚은 운행을 같은 밤 유형 여러 밤의 중앙값으로 합친 현행안, opt_v6.py. 인가 시간표가 아님)
  - 최종 안       같은 폴더 scen_v6_<FINAL>_<밤>.json(차량 그대로 최종 안, 콘솔 '노선 추가안' 탭 및 build_console_plans.py와 같은 안)
  - 정류소 이름   02_가공데이터/2단계_최적화/routes.json(출발 기점 = 정류소 순번 0 또는 반대쪽 끝)
  - 새 노선 R2    03_결과물/3단계_막차계산기/data/console_plans.json의 r2(예산별 노선, 차량, 배차 간격 및 운행 시간)
  - 현행 차량 수  03_결과물/3단계_막차계산기/data/fare_offset.json n_vehicles, 최종 안 늘린 차량 = console_plans.json compare의 'hold' money.veh
운행 = scen 파일의 [출발 기점, 출발 분] 한 줄(자정 앞은 음수). 시간대 = 출발 분의 정시 칸(-1 = 23시).
적용한 규칙(시행규칙 제33조 제1항 제2호 아목을 읽은 대로, 확인 전):
  - 하룻밤 운행 횟수가 같고 모든 시간대에서 운행 횟수 변화가 30% 이내 → 신고 대상 추정
  - 하룻밤 운행 횟수가 바뀌거나, 한 시간대라도 30%를 넘게 늘거나 줄거나(현행 0회 → 생김 포함), 새 노선이거나, 차량이 늘면 → 인가 대상 가능성
  - 운행 횟수도 출발 시각도 그대로 → 변경 없음
  '시간대'의 뜻은 확인하지 않았으므로 셋으로 냄: hour(1시간 칸, 양쪽 기점 합침), term(1시간 칸, 기점별), night(밤 전체 한 칸)
R2: 시간표가 없고 배차 간격 모형이므로 운행 수는 이렇게 추정함. 1시간 운행 ≈ 60 ÷ 배차 간격, 하룻밤 운행 ≈ 차 1대 하룻밤 운행 시간 × 60 ÷ 배차 간격
  (차 1대 운행 시간 = 예산의 운행 시간 ÷ 차량 수, fare_offset의 현행 1대 평균과 같음). 현행 0회라 변화율은 셀 수 없음.
"""
import datetime as dt, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
APP = os.path.join(PROJ, '03_결과물', '3단계_막차계산기')
SD = os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')
ROUTES = os.path.join(PROJ, '02_가공데이터', '2단계_최적화', 'routes.json')
OUT = os.path.join(APP, 'data', 'console_permit.json')
NT = {'wd': ('평일', '평일 밤', 'jointgms10p15s16_optx_law_rb_final_wd'),   # build_console_plans.py NT와 같은 최종 안
      'he': ('휴일전날', '휴일 전날 밤', 'jointgms10p15s16_optx_law')}
LIMIT = 0.30           # 시간대별 운행 횟수 증감 한도(아목)
TOL = 0.5              # 출발 시각이 '바뀌었다'고 볼 차이(분)
LABEL = '추정, 서울시 버스정책과 확인 필요'
LAW = '여객자동차 운수사업법 제10조, 같은 법 시행규칙 제33조 제1항 제2호(가목, 마목, 아목)'


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def hour_of(t):
    return int(math.floor(float(t) / 60.0))


def count(runs, by_term):
    c = {}
    for s0, t in runs:
        k = (int(s0) if by_term else 0, hour_of(t))
        c[k] = c.get(k, 0) + 1
    return c


def rate(b, f):
    """변화율(현행 0회 → 생김은 None = 셀 수 없음, 둘 다 0은 0)"""
    if b == 0:
        return None if f else 0.0
    return (f - b) / b


def worst(pairs):
    """[(현행, 최종)] → (가장 큰 |변화율|, 생긴 칸 있음)"""
    mx, born = 0.0, False
    for b, f in pairs:
        r = rate(b, f)
        if r is None:
            born = True
        else:
            mx = max(mx, abs(r))
    return mx, born


def moved(ra, rb):
    """기점마다 최종 안 출발 가운데 현행 출발과 TOL분 안에서 짝이 없는 수"""
    n = 0
    for s in set(int(x[0]) for x in ra) | set(int(x[0]) for x in rb):
        a = sorted(float(t) for s0, t in ra if int(s0) == s)
        used = [False] * len(a)
        for t in sorted(float(t) for s0, t in rb if int(s0) == s):
            j = next((i for i, x in enumerate(a) if not used[i] and abs(x - t) <= TOL), None)
            if j is None:
                n += 1
            else:
                used[j] = True
    return n


def flag(daily_same, mx, born, changed):
    if not daily_same or born or mx > LIMIT + 1e-9:
        return 'approve'
    return 'report' if changed else 'none'


def route_rows(a, b, rmeta):
    out = []
    for rt in sorted(set(a) | set(b), key=lambda s: (len(s), s)):
        ra, rb = a.get(rt) or [], b.get(rt) or []
        ha, hb = count(ra, False), count(rb, False)
        hours = [[k[1], ha.get(k, 0), hb.get(k, 0)] for k in sorted(set(ha) | set(hb), key=lambda k: k[1])]
        ta, tb = count(ra, True), count(rb, True)
        stops = (rmeta.get(rt) or {}).get('stops') or []
        terms = []
        for s in sorted(set(k[0] for k in ta) | set(k[0] for k in tb)):
            ks = sorted([k for k in set(ta) | set(tb) if k[0] == s], key=lambda k: k[1])
            nm = stops[s]['nm'] if s < len(stops) else f'정류소 {s + 1}번째'
            terms.append({'s': s, 'nm': nm, 'hours': [[k[1], ta.get(k, 0), tb.get(k, 0)] for k in ks]})
        mv = moved(ra, rb)
        same = len(ra) == len(rb)
        changed = (not same) or mv > 0 or ha != hb or ta != tb
        m_h, b_h = worst([(x[1], x[2]) for x in hours])
        m_t, b_t = worst([(x[1], x[2]) for t in terms for x in t['hours']])
        m_n = abs(rate(len(ra), len(rb)) or 0.0) if ra else 0.0
        ts = lambda rs: [round(min(float(t) for _, t in rs), 1), round(max(float(t) for _, t in rs), 1)] if rs else None
        out.append({
            'id': rt, 'daily': [len(ra), len(rb)], 'moved': mv, 'span': [ts(ra), ts(rb)],
            'hours': hours, 'terms': terms,
            'max': {'hour': round(m_h, 4), 'term': round(m_t, 4), 'night': round(m_n, 4)},
            'born': {'hour': b_h, 'term': b_t, 'night': (not ra) and bool(rb)},
            'flag': {'hour': flag(same, m_h, b_h, changed), 'term': flag(same, m_t, b_t, changed),
                     'night': flag(same, m_n, (not ra) and bool(rb), changed)},
        })
    return out


def main():
    rmeta = load(ROUTES)
    fo = load(os.path.join(APP, 'data', 'fare_offset.json'))
    pl = load(os.path.join(APP, 'data', 'console_plans.json'))
    out = {'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'), 'label': LABEL, 'law': LAW, 'limit': LIMIT, 'tol_min': TOL,
           'src': {'base': 'scen_v6_base_<밤>.json(실시간 기록으로 되짚은 현행 시간표, 인가 시간표 아님)',
                   'final': {k: f'scen_v6_{v[2]}_{v[0]}.json' for k, v in NT.items()},
                   'r2': 'console_plans.json r2(8~10월 91밤 생활인구, R2 v2)'},
           'veh': {'base': fo.get('n_vehicles')}, 'nt': {}}
    add = {}
    for k, (kr, nm, tag) in NT.items():
        a = load(os.path.join(SD, f'scen_v6_base_{kr}.json'))
        b = load(os.path.join(SD, f'scen_v6_{tag}_{kr}.json'))
        rows = route_rows(a, b, rmeta)
        out['nt'][k] = {'name': nm, 'plan': tag, 'routes': rows,
                        'daily': [sum(r['daily'][0] for r in rows), sum(r['daily'][1] for r in rows)]}
        hold = next((r for r in pl['compare'][k]['rows'] if r['id'] == 'hold'), None)
        add[k] = float(hold['money']['veh']) if hold and hold.get('money') else None
    out['veh']['final_add'] = add
    r2 = pl['r2']
    NTK = {'wd': '평일', 'he': '휴일전날'}
    bud = {}
    for bk, B in r2['budgets'].items():
        m = B.get('money') or {}
        pvh = m['bus_h'] / m['veh'] if m.get('veh') else None
        rs = []
        for x in B['routes']:
            R = r2['routes'].get(x['cid'], {})
            hw = {k: x['hw'][kr] for k, kr in NTK.items()}
            rs.append({'cid': x['cid'], 'name': f"{R.get('A', '')} ↔ {R.get('B', '')}", 'n': x['n'], 'hw': hw,
                       'ph': {k: round(60.0 / v, 2) for k, v in hw.items()},
                       'pn': {k: (round(pvh * 60.0 / v, 1) if pvh else None) for k, v in hw.items()}})
        bud[bk] = {'veh': B['veh'], 'bus_h': m.get('bus_h'), 'per_veh_h': round(pvh, 2) if pvh else None, 'routes': rs}
    out['r2'] = {'budgets': bud, 'default': '10', 'pop': r2.get('pop')}
    # 점검: 1시간 칸 합(현행, 최종)과 기점별 1시간 칸 합(현행)이 하룻밤 운행 수와 같음
    for k, v in out['nt'].items():
        for r in v['routes']:
            assert sum(x[1] for x in r['hours']) == r['daily'][0] and sum(x[2] for x in r['hours']) == r['daily'][1], (k, r['id'])
            assert sum(x[1] for t in r['terms'] for x in t['hours']) == r['daily'][0], (k, r['id'])
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    for k, v in out['nt'].items():
        fl = {}
        for r in v['routes']:
            fl.setdefault(r['flag']['hour'], []).append(f"{r['id']} {r['max']['hour'] * 100:.0f}%")
        print(v['name'], '하룻밤', v['daily'], {f: ', '.join(x) for f, x in fl.items()})
    print('R2', {b: [(x['cid'], x['ph']['wd'], x['pn']['wd']) for x in v['routes']] for b, v in bud.items()})
    print('->', OUT, os.path.getsize(OUT), 'bytes')


if __name__ == '__main__':
    sys.exit(main())
