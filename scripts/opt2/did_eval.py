# -*- coding: utf-8 -*-
"""시범 운영 이중차분(DiD): 시범 노선과 대조 노선의 시행 전후 차이

무엇을: 밤마다 (시범 무리 평균 − 대조 무리 평균)을 내고, 시행 뒤 평균에서 시행 전 평균을 뺀 값을 효과로 봄.
  평일 밤과 휴일 전날 밤을 따로 셈하고, '전체'는 한 주 가중(평일 5 : 휴일 전날 2)으로 합침.
  표준오차는 밤 단위(밤 하나를 한 표본으로: 같은 밤 노선끼리의 상관을 묶음), 95% 구간은 ±1.96 × 표준오차.
  부트스트랩은 시행 전과 뒤 밤을 따로 복원 추출(mulberry32 난수: 콘솔 js/console_metrics.js와 같은 씨앗이면 같은 값).
  보기 '비율(로그)'은 ln(시범 평균) − ln(대조 평균)으로 셈해 효과를 %로 냄(승차처럼 계절에 따라 같은 비율로 움직이는 값).
  시행 전 추세: 시행 전 밤의 (시범 − 대조)를 날짜에 회귀한 기울기(주당): 0에서 멀면 '평행 추세' 가정을 의심.

입력 CSV(UTF-8 또는 CP949, 머리줄 필수):
  밤      시행 날짜(그날 23시 ~ 다음 날 05시의 밤): 2027-03-05, 20270305 또는 2027/03/05
  노선    단위(노선 또는 정류소 묶음 이름)
  구분    시범 | 대조   (그 밖의 값은 뺌)
  값      지표 값(숫자)
  시기    전 | 후      (없으면 --start 날짜부터 '후')
  밤유형  평일 | 휴일전날 (없으면 날짜로: 다음 날이 토, 일 또는 공휴일이면 휴일전날, 공휴일은 data/holidays.json)
  지표    여러 지표를 한 파일에 넣을 때 이름(없으면 한 지표)
  같은 밤 및 같은 노선이 여러 줄이면 그 평균을 그 노선의 값으로 씀. 무리 평균은 노선 평균의 평균.

사용(프로젝트 맨 위에서):
  python scripts/opt2/did_eval.py <입력.csv> [--start 2026-10-03] [--metric 이름] [--scale level|log] [--boot 2000] [--seed 20261218]
                                [--drop N31,N37] [--json 결과.json]
"""
import argparse, csv, datetime as dt, io, json, math, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('PROJ', os.path.dirname(os.path.dirname(HERE)))
HOL_DEF = os.path.join(ROOT, '03_결과물', '3단계_막차계산기', 'data', 'holidays.json')
W_NT = {'wd': 5.0, 'he': 2.0}                 # 한 주 가중(share_bridge 및 R2와 같게)
Z95 = 1.96
COLS = {'night': ('밤', 'night', 'date', '날짜'), 'unit': ('노선', 'unit', 'route', '단위'), 'group': ('구분', 'group', '무리'),
        'value': ('값', 'value', '지표값'), 'period': ('시기', 'period'), 'nt': ('밤유형', '밤 유형', 'nt', 'daytype'), 'metric': ('지표', 'metric')}
GROUP = {'시범': 'T', '처치': 'T', 'treat': 'T', 'treatment': 'T', 't': 'T', '1': 'T', '대조': 'C', 'control': 'C', 'c': 'C', '0': 'C'}
PERIOD = {'전': 'pre', 'pre': 'pre', 'before': 'pre', '0': 'pre', '후': 'post', 'post': 'post', 'after': 'post', '1': 'post'}
NTV = {'평일': 'wd', 'wd': 'wd', 'weekday': 'wd', '휴일전날': 'he', '휴일 전날': 'he', 'he': 'he'}


def mulberry32(seed):
    """js와 같은 32비트 난수(0 이상 1 미만)"""
    a = seed & 0xFFFFFFFF

    def nxt():
        nonlocal a
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = ((a ^ (a >> 15)) * (1 | a)) & 0xFFFFFFFF
        t = ((t + (((t ^ (t >> 7)) * (61 | t)) & 0xFFFFFFFF)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296.0
    return nxt


def norm_date(s):
    d = re.sub(r'\D', '', str(s or ''))
    if len(d) != 8:
        return None
    try:
        return dt.date(int(d[:4]), int(d[4:6]), int(d[6:])).isoformat()
    except ValueError:
        return None


def load_holidays(path=HOL_DEF):
    try:
        return set(json.load(open(path, encoding='utf-8'))['days'])
    except (OSError, ValueError, KeyError):
        return set()


def night_type(night, hol):
    nx = dt.date.fromisoformat(night) + dt.timedelta(days=1)
    return 'he' if nx.weekday() >= 5 or nx.isoformat() in hol else 'wd'


def read_text(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode('utf-8', 'replace')


def parse_rows(text):
    """CSV 글 → 줄 목록(dict). 알 수 없는 구분, 숫자가 아닌 값 및 날짜가 틀린 줄은 셈만 하고 뺌"""
    rd = list(csv.reader(io.StringIO(text)))
    if not rd:
        return [], {'error': '빈 파일'}
    head = [h.strip().lower() for h in rd[0]]
    col = {}
    for k, names in COLS.items():
        for i, h in enumerate(head):
            if h in [n.lower() for n in names]:
                col[k] = i
                break
    miss = [COLS[k][0] for k in ('night', 'unit', 'group', 'value') if k not in col]
    if miss:
        return [], {'error': '필요한 칸이 없음: ' + ', '.join(miss)}
    rows, skip = [], 0
    for r in rd[1:]:
        if not r or all(not x.strip() for x in r):
            continue
        get = lambda k: r[col[k]].strip() if k in col and col[k] < len(r) else ''
        n, g = norm_date(get('night')), GROUP.get(get('group').lower())
        try:
            v = float(get('value').replace(',', ''))
        except ValueError:
            v = float('nan')
        if n is None or g is None or not math.isfinite(v):
            skip += 1
            continue
        rows.append({'night': n, 'unit': get('unit'), 'group': g, 'value': v, 'period': PERIOD.get(get('period').lower()),
                     'nt': NTV.get(get('nt').lower().replace(' ', '') if get('nt') else ''), 'metric': get('metric')})
    return rows, {'skip': skip, 'metrics': list(dict.fromkeys(r['metric'] for r in rows))}


def _sum(xs):
    """앞에서부터 차례로 더함(Python 3.12부터 sum()은 보정 합이라 js와 끝자리가 달라짐)"""
    t = 0.0
    for v in xs:
        t += v
    return t


def _mean(x):
    return _sum(x) / len(x)


def _var(x):
    m = _mean(x)
    return _sum((v - m) * (v - m) for v in x) / (len(x) - 1)


def _quant(s, q):
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _slope(xs, ys):
    """최소제곱 기울기와 표준오차(점 3개 이상)"""
    if len(xs) < 3:
        return None, None
    mx, my = _mean(xs), _mean(ys)
    sxx = _sum((x - mx) * (x - mx) for x in xs)
    if sxx <= 0:
        return None, None
    b = _sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    a = my - b * mx
    rss = _sum((y - a - b * x) * (y - a - b * x) for x, y in zip(xs, ys))
    return b, math.sqrt(rss / (len(xs) - 2) / sxx)


def did(rows, start=None, metric=None, scale='level', boot=2000, seed=20261218, hol=None, drop=()):
    """이중차분: 결과 dict(js의 didEval과 같은 꼴)"""
    hol = load_holidays() if hol is None else hol
    mets = list(dict.fromkeys(r['metric'] for r in rows))
    metric = metric if metric is not None else (mets[0] if mets else '')
    drop = set(drop or ())
    rows = [r for r in rows if r['metric'] == metric and r['unit'] not in drop]
    warn = []
    # 밤 → 시기 및 밤 유형(줄에 있으면 그 값, 없으면 시행일 및 달력으로), 노선 → 값 목록
    nights = {}
    for r in rows:
        p = r['period'] or (None if not start else ('post' if r['night'] >= start else 'pre'))
        if p is None:
            return {'error': "'시기' 칸이 없으면 시행일을 넣어야 함"}
        nt = r['nt'] or night_type(r['night'], hol)
        e = nights.setdefault(r['night'], {'period': p, 'nt': nt, 'T': {}, 'C': {}})
        if e['period'] != p or e['nt'] != nt:
            warn.append(f"{r['night']}: 같은 밤에 시기나 밤 유형이 다른 줄(첫 줄 값을 씀)")
        e[r['group']].setdefault(r['unit'], []).append(r['value'])
    series, drop = [], 0
    for n in sorted(nights):
        e = nights[n]
        if not e['T'] or not e['C']:
            drop += 1
            continue
        gm = {g: _mean([_mean(e[g][u]) for u in sorted(e[g])]) for g in ('T', 'C')}
        if scale == 'log':
            if gm['T'] <= 0 or gm['C'] <= 0:
                drop += 1
                continue
            d = math.log(gm['T']) - math.log(gm['C'])
        else:
            d = gm['T'] - gm['C']
        series.append({'night': n, 'period': e['period'], 'nt': e['nt'], 'T': gm['T'], 'C': gm['C'], 'd': d,
                       'nT': len(e['T']), 'nC': len(e['C'])})
    res = {'metric': metric, 'metrics': mets, 'scale': scale, 'start': start, 'boot': boot, 'seed': seed, 'drop': drop,
           'series': series, 'by': {}, 'warn': warn[:5]}
    reps = {}
    for i, nt in enumerate(('wd', 'he')):
        P = [x for x in series if x['nt'] == nt and x['period'] == 'pre']
        Q = [x for x in series if x['nt'] == nt and x['period'] == 'post']
        if len(P) < 2 or len(Q) < 2:
            res['by'][nt] = {'n_pre': len(P), 'n_post': len(Q), 'error': '시행 전과 뒤 밤이 2개 이상씩 있어야 함'}
            continue
        dP, dQ = [x['d'] for x in P], [x['d'] for x in Q]
        est = _mean(dQ) - _mean(dP)
        se = math.sqrt(_var(dP) / len(dP) + _var(dQ) / len(dQ))
        rnd, bs = mulberry32(seed + i), []
        for _ in range(boot):
            sp = _sum(dP[int(math.floor(rnd() * len(dP)))] for _ in range(len(dP))) / len(dP)
            sq = _sum(dQ[int(math.floor(rnd() * len(dQ)))] for _ in range(len(dQ))) / len(dQ)
            bs.append(sq - sp)
        reps[nt] = bs
        bsrt = sorted(bs)
        d0 = dt.date.fromisoformat(P[0]['night'])
        b, bse = _slope([(dt.date.fromisoformat(x['night']) - d0).days / 7.0 for x in P], dP)
        res['by'][nt] = {'n_pre': len(P), 'n_post': len(Q), 'est': est, 'se': se, 'ci': [est - Z95 * se, est + Z95 * se],
                         'bci': [_quant(bsrt, 0.025), _quant(bsrt, 0.975)],
                         'T_pre': _mean([x['T'] for x in P]), 'T_post': _mean([x['T'] for x in Q]),
                         'C_pre': _mean([x['C'] for x in P]), 'C_post': _mean([x['C'] for x in Q]),
                         'trend': b, 'trend_se': bse}
    ok = [nt for nt in ('wd', 'he') if 'est' in res['by'].get(nt, {})]
    if ok:
        wsum = _sum(W_NT[nt] for nt in ok)
        w = {nt: W_NT[nt] / wsum for nt in ok}
        est = _sum(w[nt] * res['by'][nt]['est'] for nt in ok)
        se = math.sqrt(_sum((w[nt] * res['by'][nt]['se']) * (w[nt] * res['by'][nt]['se']) for nt in ok))
        bs = sorted(_sum(w[nt] * reps[nt][j] for nt in ok) for j in range(boot))
        res['by']['all'] = {'w': w, 'est': est, 'se': se, 'ci': [est - Z95 * se, est + Z95 * se], 'bci': [_quant(bs, 0.025), _quant(bs, 0.975)],
                            'T_pre': _sum(w[nt] * res['by'][nt]['T_pre'] for nt in ok),
                            'n_pre': sum(res['by'][nt]['n_pre'] for nt in ok), 'n_post': sum(res['by'][nt]['n_post'] for nt in ok)}
    for k, v in res['by'].items():                       # 효과를 %로: 차이 = 시행 전 시범 평균 대비, 로그 = exp − 1
        if 'est' not in v:
            continue
        if scale == 'log':
            f = lambda x: (math.exp(x) - 1.0) * 100.0
        else:
            f = lambda x, t=v['T_pre']: x / t * 100.0 if t else float('nan')
        v['pct'], v['pct_ci'], v['pct_bci'] = f(v['est']), [f(v['ci'][0]), f(v['ci'][1])], [f(v['bci'][0]), f(v['bci'][1])]
    return res


def show(res):
    if 'error' in res:
        return f"[오류] {res['error']}"
    out = [f"지표 {res['metric'] or '(이름 없음)'}, 보기 {'비율(로그)' if res['scale'] == 'log' else '차이'}, 시행일 {res['start'] or '(시기 칸)'}"
           f", 부트스트랩 {res['boot']}번(씨앗 {res['seed']}), 뺀 밤 {res['drop']}"]
    for k in ('wd', 'he', 'all'):
        v = res['by'].get(k)
        if not v:
            continue
        name = {'wd': '평일', 'he': '휴일전날', 'all': '전체(5:2)'}[k]
        if 'est' not in v:
            out.append(f"  {name}: {v.get('error')} (전 {v['n_pre']}, 뒤 {v['n_post']}밤)")
            continue
        out.append(f"  {name}: 효과 {v['est']:+.6f} ± {v['se']:.6f}, 95% [{v['ci'][0]:+.6f}, {v['ci'][1]:+.6f}], 부트스트랩 [{v['bci'][0]:+.6f}, {v['bci'][1]:+.6f}]"
                   f", {v['pct']:+.2f}% [{v['pct_ci'][0]:+.2f}, {v['pct_ci'][1]:+.2f}], 밤 {v['n_pre']}/{v['n_post']}"
                   + (f", 시행 전 추세 {v['trend']:+.6f}/주(± {v['trend_se']:.6f})" if v.get('trend') is not None else ''))
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('csv')
    ap.add_argument('--start', default=None, help='시행일(밤 날짜): 시기 칸이 없을 때')
    ap.add_argument('--metric', default=None)
    ap.add_argument('--scale', default='level', choices=('level', 'log'))
    ap.add_argument('--boot', type=int, default=2000)
    ap.add_argument('--seed', type=int, default=20261218)
    ap.add_argument('--holidays', default=HOL_DEF)
    ap.add_argument('--drop', default='', help='뺄 단위(쉼표로). 예: 시범 구간을 지나는 대조 노선 N31,N37,N73,N75')
    ap.add_argument('--json', default=None)
    a = ap.parse_args()
    rows, info = parse_rows(read_text(a.csv))
    if 'error' in info:
        sys.exit('[오류] ' + info['error'])
    start = norm_date(a.start) if a.start else None
    res = did(rows, start=start, metric=a.metric, scale=a.scale, boot=a.boot, seed=a.seed, hol=load_holidays(a.holidays),
              drop=[x.strip() for x in a.drop.split(',') if x.strip()])
    res['skip'] = info['skip']
    print(show(res))
    if a.json:
        json.dump(res, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
