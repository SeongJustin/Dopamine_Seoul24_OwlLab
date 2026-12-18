# -*- coding: utf-8 -*-
"""심야(N)버스 실시간 위치 및 도착정보 밤샘 기록기 (원천데이터 수집용)

- 밤 23:00 ~ 다음날 05:30, 서울 N버스 19개 노선을 일정 간격으로 조회해 그대로 저장합니다.
    - 버스위치 getBusPosByRtid     : 운행 중인 차량별 위치, 구간, 혼잡도 및 막차여부
    - 버스도착 getArrInfoByRouteAll: 노선 전 정류소의 다음 버스 2대 도착예정
- 공공데이터포털 개발계정(기능별 하루 1,000회)을 넘지 않도록 기능별 하루 985회에서 멈춥니다.
  버스도착(getArrInfoByRouteAll)은 하루 1,000회를 넘겨 불러도 되므로 도착만 하루 4,000회까지(CAP_OP).
  실제 한도에 닿으면 'LIMITED' 응답으로 그날은 멈춥니다.
    23시대 7.5분, 0~5시대 8분 간격으로 위치 및 도착을 반씩 엇갈려 호출 → 노선마다 약 4분에 한 번 관측
- 저장 위치: 01_원천데이터/실시간_N버스로그/<YYYYMMDD>_밤/  (표 CSV + 응답 원문 jsonl.gz + 기록_로그.txt)
- 실행 중에는 PC가 절전 모드로 들어가지 않게 막습니다.
- 낮에 켜 두면 23:00까지 기다렸다가 시작하고, 05:30 이후 스스로 끝납니다. 중간에 끄려면 창에서 Ctrl+C.
- 키는 화면 및 파일에 남기지 않습니다.

빈 응답 처리
- 새벽 3시 무렵 서울시 API가 전 노선에 '결과가 없습니다'만 돌려주는 현상 대응
    - 0:30 이후 한 회차가 전 노선 빈 응답이면 '빈 응답 구간'으로 보고, 다음 회차부터 대표 노선 3개로 회복 여부만 확인
      (회복되면 바로 전 노선 조회로 돌아감)
    - 그동안 다른 조회 방식을 점검: 위치 → 차량별 위치(getBusPosByVehId), 도착 → 정류소별 도착(getStationByUid)
      응답이 오면 빈 응답 구간에는 그 방식으로 계속 기록, 안 오면 20분마다 다시 점검
- 프로그램 오류, 창 닫힘, PC 종료 신호 및 절전 후 깨어남을 기록_로그.txt에 남김
옵션: --test  지금 바로 위치 및 도착 한 바퀴와 새 조회 방식 점검만 하고 끝냄
"""
import csv, gzip, json, os, re, sys, time, traceback, urllib.parse, urllib.request, urllib.error
from collections import Counter
from datetime import date, datetime, timedelta, time as dtime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTROOT = os.path.join(BASE, '01_원천데이터', '실시간_N버스로그')
KEYFILE = os.path.join(BASE, 'api key.txt')
PAIRS = os.path.join(BASE, 'scripts', 'nbus_stop_pairs.csv')
COUNTS = os.path.join(OUTROOT, '_호출수.json')
CAP = 985
CAP_OP = {'arr': 4000}                      # 도착은 1,000회를 넘겨 불러도 됨: 기능별 상한
ROUTES = [('N13', '100100593'), ('N15', '100100610'), ('N16', '100100592'), ('N26', '100100586'),
          ('N30', '100100591'), ('N31', '104000011'), ('N37', '100100585'), ('N51', '117000002'),
          ('N61', '100100589'), ('N62', '100100588'), ('N64', '115000010'), ('N72', '111000017'),
          ('N73', '123000013'), ('N75', '111000016'), ('N6000', '124000016'), ('N6002', '115000009'),
          ('N6701', '122000004'), ('N6703', '122000006'), ('심야A21', '101000005')]
SENTINELS = [('N61', '100100589'), ('N15', '100100610'), ('N26', '100100586')]
DAY_ROUTE = ('낮노선(점검용)', '100100118')
BLANK_FROM, BLANK_TO = dtime(0, 30), dtime(5, 40)
PROBE_EVERY = timedelta(minutes=20)
MAX_VEH, MAX_STA = 20, 10
WS = 'http://ws.bus.go.kr/api/rest/'
OPS = {
    'pos': ('위치', WS + 'buspos/getBusPosByRtid?serviceKey={k}&busRouteId={r}&resultType=json'),
    'arr': ('도착', WS + 'arrive/getArrInfoByRouteAll?serviceKey={k}&busRouteId={r}&resultType=json'),
    'veh': ('차량위치', WS + 'buspos/getBusPosByVehId?serviceKey={k}&vehId={r}&resultType=json'),
    'sta': ('정류소도착', WS + 'stationinfo/getStationByUid?serviceKey={k}&arsId={r}&resultType=json'),
}
UNIT = {'pos': '대', 'arr': '정류소', 'veh': '대', 'sta': '건'}
FALLBACK = {'pos': 'veh', 'arr': 'sta'}
KEY = None
LOGFILE = None
BLOCKED = {}                                   # op -> 이 날짜에는 더 호출하지 않음
ST = {'blank': {}, 'blank_log': [], 'last_probe': {}, 'fallback': set(), 'recent': {},
      'skipped': [], 'stats': Counter()}


def mask(s):
    s = str(s)
    if KEY:
        s = s.replace(KEY, '***').replace(urllib.parse.quote(KEY, safe=''), '***')
    return s


def log(s=''):
    s = mask(s)
    line = f'{datetime.now():%H:%M:%S} {s}' if s else ''
    print(line, flush=True)
    if LOGFILE:
        try:
            with open(LOGFILE, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except OSError:
            pass


def read_key():
    raw = open(KEYFILE, 'rb').read()
    txt = ''
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    best = None
    for line in txt.splitlines():
        if 'stcis' in line.lower():
            continue
        toks = re.findall(r'[A-Za-z0-9%+/=_\-]{16,}', line)
        if toks:
            if re.fullmatch(r'[0-9a-fA-F]{64}', toks[-1]):
                return toks[-1]
            best = best or toks[-1]
    return best


def keep_awake(on):
    if os.name != 'nt':
        return
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
    except Exception:
        pass


_HANDLER = None


def watch_console():
    """창 닫기, 로그오프 및 PC 종료 신호가 오면 로그에 남김 (Windows)."""
    global _HANDLER
    if os.name != 'nt':
        return
    try:
        import ctypes
        names = {1: 'Ctrl+Break', 2: '창 닫기', 5: '로그오프', 6: 'PC 종료, 재시작'}
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

        def handler(ev):
            if ev in names:
                log(f'[종료 신호] {names[ev]}: 기록이 여기서 끊깁니다')
            return False
        _HANDLER = proto(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_HANDLER, True)
    except Exception:
        pass


def call(url):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'


def counts():
    try:
        return json.load(open(COUNTS, encoding='utf-8'))
    except Exception:
        return {}


def add_count(op, n=1):
    c = counts()
    d = date.today().isoformat()
    c.setdefault(d, {})
    c[d][op] = c[d].get(op, 0) + n
    keep = (date.today() - timedelta(days=10)).isoformat()
    try:
        json.dump({k: v for k, v in c.items() if k >= keep}, open(COUNTS, 'w', encoding='utf-8'), ensure_ascii=False)
    except OSError:
        pass


def used(op):
    return counts().get(date.today().isoformat(), {}).get(op, 0)


def append_rows(path, rows, extra):
    if not rows:
        return
    exists = os.path.exists(path) and os.path.getsize(path) > 0
    header = None
    if exists:
        with open(path, encoding='utf-8-sig', newline='') as f:
            header = next(csv.reader(f), None)
    if not header:
        keys = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        header = list(extra) + keys
        exists = False
    with open(path, 'a', encoding='utf-8' if exists else 'utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction='ignore')
        if not exists:
            w.writeheader()
        for r in rows:
            d = {k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for k, v in r.items()}
            d.update(extra)
            w.writerow(d)


def run_round(op, folder, tag, targets, save=True, note=''):
    """targets: [(이름, ID)]. 반환: {'ok','nodata','err','items'}"""
    name, tpl = OPS[op]
    res = {'ok': 0, 'nodata': 0, 'err': 0, 'items': 0}
    today = date.today().isoformat()
    if BLOCKED.get(op) == today or not targets:
        return res
    errs, recs = [], []
    t0 = datetime.now()
    for label, tid in targets:
        if used(op) >= CAP_OP.get(op, CAP):
            log(f'  [{name}] 오늘 호출 {CAP_OP.get(op, CAP)}회 도달 → 자정까지 쉼')
            BLOCKED[op] = today
            break
        ts = datetime.now()
        code, body = call(tpl.format(k=KEY, r=tid))
        add_count(op)
        body = mask(body)
        recs.append(json.dumps({'t': ts.isoformat(timespec='seconds'), 'op': op, 'target': label, 'id': tid,
                                'http': code, 'body': body}, ensure_ascii=False))
        hc, hm, items = None, None, []
        try:
            j = json.loads(body)
            h = j.get('msgHeader') or {}
            hc, hm = str(h.get('headerCd')), h.get('headerMsg')
            items = (j.get('msgBody') or {}).get('itemList') or []
            if isinstance(items, dict):
                items = [items]
        except Exception:
            hm = body[:150].replace('\n', ' ')
        if hc == '0' and items:
            res['ok'] += 1
            res['items'] += len(items)
            if op in ('pos', 'veh'):                 # 차량별 위치로 응답이 오는 차는 계속 추적 대상에 둠
                for it in items:
                    if it.get('vehId'):
                        ST['recent'][str(it['vehId'])] = (label, ts)
            if save:
                extra = ({'poll_time': ts.strftime('%Y-%m-%d %H:%M:%S'), 'query_ars': tid, 'query_stop': label}
                         if op == 'sta' else {'poll_time': ts.strftime('%Y-%m-%d %H:%M:%S'), 'route': label})
                append_rows(os.path.join(folder, f'{name}_{tag}.csv'), items, extra)
        elif hc in ('4', '0'):
            res['nodata'] += 1
        else:
            res['err'] += 1
            errs.append(f'{label}:{hc or code}')
            txt = f'{hc} {hm}'.upper()
            if 'LIMITED' in txt or code == 429:
                log(f'  [{name}] 호출 한도 초과 응답 → 오늘은 이 기능 중단 ({mask(hm)})')
                BLOCKED[op] = today
                break
            if 'NOT REGISTERED' in txt or 'NOT_REGISTERED' in txt or code in (401, 403):
                log(f'  [{name}] 인증 오류 ({mask(hm)}) → 키 상태를 확인해 주세요')
                BLOCKED[op] = today
                break
        time.sleep(1.0)
    if recs and save:
        try:
            with gzip.open(os.path.join(folder, f'원본_{name}_{tag}.jsonl.gz'), 'at', encoding='utf-8') as g:
                g.write('\n'.join(recs) + '\n')
        except OSError as e:
            log(f'  [{name}] 원문 저장 실패: {e}')
    ST['stats'][(op, 'ok')] += res['ok']
    ST['stats'][(op, 'nodata')] += res['nodata']
    ST['stats'][(op, 'items')] += res['items']
    log(f'  [{name}{note}] {t0:%H:%M} 정상 {res["ok"]}, 빈 응답 {res["nodata"]}, 오류 {res["err"]}, '
        f'{res["items"]:,}{UNIT[op]} (오늘 {used(op)}회){"  오류 " + ",".join(errs[:6]) if errs else ""}')
    return res


def stop_targets():
    out, seen = [], set()
    try:
        for r in csv.DictReader(open(PAIRS, encoding='utf-8-sig')):
            if r['ars'] not in seen:
                seen.add(r['ars'])
                out.append((r['stop_name'], r['ars']))
            if len(out) >= MAX_STA:
                break
    except Exception:
        pass
    return out


def veh_targets():
    cut = datetime.now() - timedelta(minutes=150)
    rec = [(ts, route, v) for v, (route, ts) in ST['recent'].items() if ts >= cut]
    rec.sort(reverse=True)
    return [(route, v) for ts, route, v in rec[:MAX_VEH]]


def load_recent(folder, tag):
    """다시 켰을 때 오늘 밤 위치 기록에서 최근 차량 목록을 복원."""
    p = os.path.join(folder, f'{OPS["pos"][0]}_{tag}.csv')
    if not os.path.exists(p):
        return
    try:
        for r in csv.DictReader(open(p, encoding='utf-8-sig')):
            ts = datetime.strptime(r['poll_time'], '%Y-%m-%d %H:%M:%S')
            if r.get('vehId'):
                ST['recent'][r['vehId']] = (r.get('route', ''), ts)
    except Exception:
        pass


def in_blank_window():
    return BLANK_FROM <= datetime.now().time() <= BLANK_TO


def fallback(op, folder, tag, force=False):
    fop = FALLBACK[op]
    fname = OPS[fop][0]
    targets = veh_targets() if fop == 'veh' else stop_targets()
    if not targets:
        return
    if fop in ST['fallback']:
        run_round(fop, folder, tag, targets, note=', 대체')
        return
    last = ST['last_probe'].get(fop)
    if force or last is None or datetime.now() - last >= PROBE_EVERY:
        ST['last_probe'][fop] = datetime.now()
        r = run_round(fop, folder, tag, targets[:3], note=', 점검')
        if r['ok'] > 0:
            ST['fallback'].add(fop)
            log(f'  → {fname} 방식은 응답이 옵니다. 빈 응답 구간에는 이 방식으로 계속 기록합니다')
            run_round(fop, folder, tag, targets[3:], note=', 대체')
        else:
            log(f'  → {fname} 방식도 빈 응답: 20분 뒤 다시 점검합니다')


def do_event(op, folder, tag):
    name = OPS[op][0]
    since = ST['blank'].get(op)
    if since and in_blank_window():
        r = run_round(op, folder, tag, SENTINELS, note=', 회복확인')
        if r['ok'] > 0:
            log(f'  → [{name}] 서버 응답 회복 ({since:%H:%M}부터 빈 응답이었음): 전 노선 조회 재개')
            ST['blank_log'].append((op, since, datetime.now()))
            ST['blank'][op] = None
            run_round(op, folder, tag, [x for x in ROUTES if x not in SENTINELS])
        else:
            fallback(op, folder, tag)
        return
    if since:                                       # 빈 응답 감시 시간(0:30~5:40)이 끝남
        ST['blank_log'].append((op, since, datetime.now()))
        ST['blank'][op] = None
    r = run_round(op, folder, tag, ROUTES)
    if r['ok'] == 0 and r['err'] == 0 and r['nodata'] >= len(ROUTES) - 1 and in_blank_window():
        ST['blank'][op] = datetime.now()
        log(f'  [주의] {name}: 전 노선이 빈 응답이라 서버 쪽 공백으로 보고, 다음 회차부터 대표 노선 3개로 회복 여부만 확인합니다')
        fallback(op, folder, tag, force=True)


def night_of(now):
    """지금 시각이 속한(또는 다가올) 밤의 날짜: 00:00~05:30이면 전날 밤."""
    return now.date() - timedelta(days=1) if now.time() < dtime(5, 30) else now.date()


def schedule(nd):
    ev = []
    s = datetime.combine(nd, dtime(23, 0))
    for k in range(8):                                   # 23:00 ~ 23:52:30 (7.5분)
        t = s + timedelta(minutes=7.5 * k)
        ev += [(t, 'pos'), (t + timedelta(minutes=3.75), 'arr')]
    s2 = datetime.combine(nd + timedelta(days=1), dtime(0, 0))
    for k in range(42):                                  # 00:00 ~ 05:28 (8분)
        t = s2 + timedelta(minutes=8 * k)
        ev += [(t, 'pos'), (t + timedelta(minutes=4), 'arr')]
    return sorted(ev)


def sleep_until(t):
    while True:
        left = (t - datetime.now()).total_seconds()
        if left <= 0:
            return
        time.sleep(min(30, left))


def flush_skipped():
    if ST['skipped']:
        a, b = ST['skipped'][0], ST['skipped'][-1]
        log(f'[주의] {a:%H:%M}~{b:%H:%M} 회차 {len(ST["skipped"])}개를 건너뜀: 그동안 PC가 절전, 멈춤 상태였던 것으로 보입니다')
        ST['skipped'].clear()


def self_check(folder, tag):
    """시작 전 점검: N26 위치 및 도착 + 새 조회 방식(차량별 위치, 정류소별 도착) 1회씩."""
    log('시작 전 점검:')
    run_round('pos', folder, tag, [('N26', '100100586')], save=False)
    run_round('arr', folder, tag, [('N26', '100100586')], save=False)
    veh = veh_targets()
    if not veh:
        run_round('pos', folder, tag, [DAY_ROUTE], save=False)
        veh = veh_targets()
    if veh:
        r = run_round('veh', folder, tag, veh[:1], save=False, note=', 점검')
        log('  → 차량별 위치 조회 ' + ('사용 가능' if r['ok'] else '응답 없음(빈 응답 구간 대체 기록이 안 될 수 있음)'))
    sta = stop_targets()
    if sta:
        r = run_round('sta', folder, tag, sta[:1], save=False, note=', 점검')
        log('  → 정류소별 도착 조회 ' + ('사용 가능' if r['ok'] else '응답 없음(빈 응답 구간 대체 기록이 안 될 수 있음)'))
    ST['recent'].clear()


def summary():
    s = ST['stats']
    parts = [f'{OPS[o][0]} 정상 {s[(o, "ok")]}, 빈 응답 {s[(o, "nodata")]}' for o in OPS if s[(o, 'ok')] or s[(o, 'nodata')]]
    log('요약: ' + ' / '.join(parts))
    for op, a, b in ST['blank_log']:
        log(f'  빈 응답 구간 [{OPS[op][0]}] {a:%H:%M} ~ {b:%H:%M}')
    for op, since in ST['blank'].items():
        if since:
            log(f'  빈 응답 구간 [{OPS[op][0]}] {since:%H:%M} ~ 기록 끝까지')


def main():
    global KEY, LOGFILE
    test = '--test' in sys.argv
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return
    KEY = read_key()
    if not KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return
    os.makedirs(OUTROOT, exist_ok=True)
    now = datetime.now()
    nd = night_of(now)
    folder = os.path.join(OUTROOT, ('test_' + now.strftime('%Y%m%d_%H%M')) if test else nd.strftime('%Y%m%d') + '_밤')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    tag = nd.strftime('%Y%m%d')
    log(f'=== N버스 실시간 기록 v2 {"(동작 확인)" if test else ""} 저장: {os.path.relpath(folder, BASE)} ===')
    keep_awake(True)
    watch_console()
    finished = False
    try:
        if test:
            run_round('pos', folder, tag, ROUTES)
            run_round('arr', folder, tag, ROUTES)
            self_check(folder, tag)
            log('동작 확인 끝. 낮에는 N버스가 운행하지 않아 위치가 "빈 응답"으로 나오는 것이 정상입니다.')
            finished = True
            return
        self_check(folder, tag)
        load_recent(folder, tag)
        ev = [(t, op) for t, op in schedule(nd) if t >= datetime.now() - timedelta(minutes=2)]
        if not ev:
            log('오늘 밤 기록 시간이 지났습니다. 밤 11시 전에 다시 켜 주세요.')
            finished = True
            return
        log(f'기록 예정: {ev[0][0]:%m-%d %H:%M} ~ {ev[-1][0]:%m-%d %H:%M}, {len(ev)}회차 × 노선 {len(ROUTES)}개'
            f' (창을 닫지 말고 그대로 두세요)')
        for t, op in ev:
            if datetime.now() > t + timedelta(minutes=3):
                ST['skipped'].append(t)
                continue
            flush_skipped()
            sleep_until(t)
            late = datetime.now() - t
            if late > timedelta(minutes=3):
                log(f'[주의] {t:%H:%M} 회차를 {int(late.total_seconds() // 60)}분 늦게 깨어남: PC 절전, 멈춤이 있었던 것으로 보입니다')
                continue
            do_event(op, folder, tag)
        flush_skipped()
        summary()
        log('기록 종료.')
        finished = True
    except KeyboardInterrupt:
        summary()
        log('사용자가 중단했습니다 (Ctrl+C). 지금까지 받은 자료는 저장되어 있습니다.')
        finished = True
    except Exception:
        log('[오류로 중단] ' + traceback.format_exc().strip().replace('\n', ' | '))
        summary()
    finally:
        keep_awake(False)
        if not finished:
            log('기록이 정상 종료되지 않았습니다. 위 오류 내용을 확인하세요.')


if __name__ == '__main__':
    main()
