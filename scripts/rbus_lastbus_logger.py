# -*- coding: utf-8 -*-
"""일반 버스 막차 실측 기록기 (원천데이터 수집용)

- 막차계산기의 일반 버스 603개 노선 밤 시각은 '기점 막차 + 구간 시간'으로 낸 추정(±10분)이다.
  노선마다 마지막 차가 실제로 언제 어디를 지나는지 기록해 검증 및 보정하는 데 쓴다.
- 서울시 버스위치 getBusPosByRtid(노선의 운행 중인 차량 위치 및 막차여부 islastyn)를 노선마다 추정 막차 운행 시간대에만
  3분 간격으로 부른다. 시간대는 첫 방향 막차 출발 30분 전 ~ 마지막 방향 막차 도착 20분 뒤(scripts/rbus_lastbus_routes.csv).
- 하룻밤에 노선의 4분의 1(약 150개)씩(밤 날짜로 정해짐) → 나흘 밤이면 603개 노선 모두. --all 이면 전부(간격이 10분 넘게 벌어지고,
  여러 밤 이어 켜면 하루 한도 때문에 22~23시대에 멈출 수 있음).
- 공공데이터포털 운영계정(버스위치 기능별 하루 10,000회): N버스 로거가 같은 날 쓴 버스위치 호출까지 더해
  하루 9,500회에 닿으면 자정까지 쉬었다가 이어 간다.
- 저장: 01_원천데이터/실시간_일반버스막차/<YYYYMMDD>_밤/ (위치_<날짜>.csv + 원본_위치_<날짜>.jsonl.gz + 기록_로그.txt)
- 낮 아무 때나 켜 두면 첫 노선 시간대(이른 노선은 19:30, 대개 21~22시)까지 기다렸다가 시작하고, 마지막 노선 시간대가 끝나면
  (늦어도 새벽 3시 반) 스스로 끝난다. 새벽 5시 전에 켜면 그 전날 밤으로 셈.
- 실행 중에는 PC가 절전 모드로 들어가지 않게 막는다. 키는 화면 및 파일에 남기지 않는다.
- N버스 로거 및 도시데이터 기록기와 함께 켜도 된다(창은 따로).
옵션: --test  지금 바로 노선 3개를 한 번씩 불러 응답과 막차여부 칸을 확인하고 끝냄
      --all   오늘 밤 모든 노선(호출이 많아 3분 간격을 못 지킬 수 있음)
"""
import csv, gzip, json, os, re, sys, time, traceback, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTROOT = os.path.join(BASE, '01_원천데이터', '실시간_일반버스막차')
KEYFILE = os.path.join(BASE, 'api key.txt')
ROUTEFILE = os.path.join(BASE, 'scripts', 'rbus_lastbus_routes.csv')
HOLIDAYS = os.path.join(BASE, '01_원천데이터', '달력_특일', '특일_공휴일_2024_2027.csv')
COUNTS = os.path.join(OUTROOT, '_호출수.json')
NBUS_COUNTS = os.path.join(BASE, '01_원천데이터', '실시간_N버스로그', '_호출수.json')
DAY_CAP = 9500           # 버스위치 하루 한도 10,000(운영계정) 중 여유: N버스 로거가 같은 날 쓴 버스위치 호출을 더해 셈
POLL = 180               # 노선마다 3분 간격
GAP = 0.25               # 호출 사이 쉬는 시간(초)
GROUPS = 4               # 하룻밤에 노선의 4분의 1씩(하루 호출 합계가 한도에 여유 있게)
URL = 'http://ws.bus.go.kr/api/rest/buspos/getBusPosByRtid?serviceKey={k}&busRouteId={r}&resultType=json'
KEY = None
LOGFILE = None


def mask(s):
    s = str(s)
    if KEY:
        for k in {KEY, urllib.parse.quote(KEY, safe='')}:
            s = re.sub(re.escape(k), '***', s, flags=re.IGNORECASE)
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
    """N버스 로거와 같은 방식: 공공데이터포털 키(64자리 16진수)"""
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
    """창 닫기, 로그오프 및 PC 종료 신호가 오면 로그에 남김 (Windows)"""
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


def load_json(path):
    try:
        return json.load(open(path, encoding='utf-8'))
    except Exception:
        return {}


def add_count(n=1):
    c = load_json(COUNTS)
    d = date.today().isoformat()
    c.setdefault(d, {})
    c[d]['pos'] = c[d].get('pos', 0) + n
    keep = (date.today() - timedelta(days=10)).isoformat()
    tmp = COUNTS + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in c.items() if k >= keep}, f, ensure_ascii=False)
        os.replace(tmp, COUNTS)
    except OSError:
        pass


def used_today():
    """오늘 버스위치 호출 수: 이 기록기 + N버스 로거"""
    d = date.today().isoformat()
    own = load_json(COUNTS).get(d, {}).get('pos', 0)
    nb = load_json(NBUS_COUNTS).get(d, {}).get('pos', 0)
    return own, nb


def append_rows(path, rows, extra):
    """N버스 로거와 같은 방식(머리글은 처음 쓸 때 정하고, 없는 칸은 비움)"""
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


def night_of(now):
    """새벽 5시 전이면 전날 밤으로 셈(가장 늦은 시간대가 03:20 전에 끝남). 낮에 켜면 그날 밤"""
    return (now - timedelta(days=1)).date() if now.hour < 5 else now.date()


def day_type(d):
    hol = set()
    try:
        for r in csv.DictReader(open(HOLIDAYS, encoding='utf-8-sig')):
            if str(r.get('isHoliday', '')).upper() == 'Y':
                hol.add(str(r.get('locdate', '')))
    except Exception as e:
        log(f'[주의] 공휴일 파일을 읽지 못해 공휴일을 평일로 셈({type(e).__name__}): {os.path.relpath(HOLIDAYS, BASE)}')
    if d.weekday() == 6 or d.strftime('%Y%m%d') in hol:
        return '휴일'
    return '토요일' if d.weekday() == 5 else '평일'


def load_routes(nd, everything=False):
    """오늘 밤 부를 노선: [{'line','rid','ws','we'}] (ws 및 we는 datetime). 반환: (노선 목록, 요일, 무리 번호 또는 None)"""
    rows = list(csv.DictReader(open(ROUTEFILE, encoding='utf-8-sig')))
    ids = sorted({r['route_id'] for r in rows})
    idx = {rid: i for i, rid in enumerate(ids)}
    dt = day_type(nd)
    grp = None if everything else nd.toordinal() % GROUPS
    base = datetime.combine(nd, datetime.min.time())
    out = []
    for r in rows:
        if r['요일'] != dt:
            continue
        if grp is not None and idx[r['route_id']] % GROUPS != grp:
            continue
        out.append({'line': r['노선'], 'rid': r['route_id'],
                    'ws': base + timedelta(seconds=int(r['창_시작_초'])), 'we': base + timedelta(seconds=int(r['창_끝_초']))})
    return out, dt, grp


def parse(body):
    hc, hm, items = None, None, []
    try:
        j = json.loads(body)
        h = j.get('msgHeader') or {}
        hc, hm = str(h.get('headerCd')), h.get('headerMsg')
        items = (j.get('msgBody') or {}).get('itemList') or []
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            items = []
        items = [it for it in items if isinstance(it, dict)]     # 이상한 항목(null 및 글자)은 버림
    except Exception:
        hm = (body or '')[:150].replace('\n', ' ')
    return hc, hm, items


class Night:
    def __init__(self, folder, tag):
        self.folder, self.tag = folder, tag
        self.csv = os.path.join(folder, f'위치_{tag}.csv')
        self.raw = os.path.join(folder, f'원본_위치_{tag}.jsonl.gz')
        self.recs, self.calls, self.ok, self.nodata, self.err, self.rows, self.lastveh = [], 0, 0, 0, 0, 0, set()
        self.last_flush = time.time()

    def poll(self, r):
        """한 노선을 한 번 부름. 반환: 'ok' | 'nodata' | 'slow' | 'daycap' | 'auth' | 'err'"""
        ts = datetime.now()
        code, body = call(URL.format(k=KEY, r=r['rid']))
        add_count()
        self.calls += 1
        body = mask(body)
        self.recs.append(json.dumps({'t': ts.isoformat(timespec='seconds'), 'route': r['line'], 'id': r['rid'],
                                     'http': code, 'body': body}, ensure_ascii=False))
        hc, hm, items = parse(body)
        norm = re.sub(r'[\s_]+', '_', f'{hc} {hm} {code} {body[:300] if hc is None else ""}'.upper())
        per_sec = code == 429 or hc == '23' or 'PER_SECOND' in norm or 'REASONCODE>23<' in norm
        per_day = (not per_sec) and (hc == '22' or 'REASONCODE>22<' in norm or ('LIMITED' in norm and 'EXCEEDS' in norm))
        if hc == '0' and items:
            self.ok += 1
            self.rows += len(items)
            for it in items:
                if str(it.get('islastyn', '')).strip() == '1':
                    self.lastveh.add((r['line'], str(it.get('vehId'))))
            try:
                append_rows(self.csv, items, {'poll_time': ts.strftime('%Y-%m-%d %H:%M:%S'), 'route': r['line'], 'route_id': r['rid']})
            except OSError as e:
                log(f'  [저장 실패] {r["line"]}: {type(e).__name__}: 위치 CSV를 연 프로그램이 있으면 닫아 주세요')
            res = 'ok'
        elif hc in ('0', '4'):
            self.nodata += 1
            res = 'nodata'
        elif per_sec:
            self.err += 1
            res = 'slow'
        elif per_day:
            self.err += 1
            res = 'daycap'
        elif 'NOT_REGISTERED' in norm or code in (401, 403):
            self.err += 1
            res = 'auth'
            log(f'  [인증 오류] {mask(hm)} → 키 상태를 확인해 주세요')
        else:
            self.err += 1
            res = 'err'
        if time.time() - self.last_flush > 60:
            self.flush()
        return res

    def flush(self):
        if self.recs:
            try:
                with gzip.open(self.raw, 'at', encoding='utf-8') as g:
                    g.write('\n'.join(self.recs) + '\n')
                self.recs = []
            except OSError as e:
                log(f'  [원문 저장 실패] {e}')
        self.last_flush = time.time()


def sleep_until(t):
    while True:
        left = (t - datetime.now()).total_seconds()
        if left <= 0:
            return
        time.sleep(min(left, 30))


def run(routes, night):
    """노선마다 시간대 안에서 POLL초 간격으로 부름. 하루 한도에 닿으면 자정까지 쉬고 이어 감.
    반환: 'done' | 'auth_stop'(인증 오류가 1시간 이어짐) | 'error_stop'(처리 오류가 계속됨)"""
    nxt = {r['rid']: r['ws'] for r in routes}
    end_all = max(r['we'] for r in routes)
    capped_day, auth_n, exc_n, last_day_lim, last_sum = None, 0, 0, None, datetime.now()
    while datetime.now() <= end_all:
        now = datetime.now()
        if capped_day == now.date():
            midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time())
            night.flush()
            if midnight >= end_all:
                log('하루 호출 한도에 닿았는데 남은 시간대가 다음 자정 전에 모두 끝나 기록을 마칩니다')
                break
            log(f'하루 호출 한도에 닿아 자정까지 쉽니다')
            sleep_until(midnight + timedelta(seconds=30))
            continue
        due = [r for r in routes if r['ws'] <= now <= r['we'] and nxt[r['rid']] <= now]
        if not due:
            waits = [max(nxt[r['rid']], r['ws']) for r in routes if r['we'] >= now]
            if not waits:
                break
            night.flush()
            sleep_until(min(min(waits), now + timedelta(seconds=30)))
        due.sort(key=lambda r: nxt[r['rid']])
        for r in due:
            if datetime.now() > r['we']:
                continue
            own, nb = used_today()
            if own + nb >= DAY_CAP:
                capped_day = date.today()
                break
            try:
                res = night.poll(r)
                exc_n = 0
            except Exception as e:                      # 이상한 응답 하나로 밤 전체가 멈추지 않게
                exc_n += 1
                night.err += 1
                log(f'  [처리 오류] {r["line"]}: {type(e).__name__}: {mask(e)}'[:300])
                if exc_n >= 20:
                    log('처리 오류가 20번 이어져 기록을 멈춥니다')
                    night.flush()
                    return 'error_stop'
                res = 'err'
            nxt[r['rid']] = datetime.now() + timedelta(seconds=POLL)
            if res == 'slow':
                time.sleep(10)
            elif res == 'daycap':
                now2 = datetime.now()
                after_midnight = now2.time() < datetime.strptime('00:30', '%H:%M').time()
                if after_midnight or last_day_lim is None or (now2 - last_day_lim) < timedelta(minutes=1):
                    # 자정 직후(서버 초기화가 늦을 수 있음)거나 첫 번째 한도 응답 → 5분 쉬었다 다시 확인
                    if last_day_lim is None or after_midnight:
                        last_day_lim = now2
                    log('  [버스위치] 하루 호출 한도 초과 응답 → 5분 뒤 다시 확인')
                    night.flush()
                    time.sleep(300)
                    break
                log('  [버스위치] 하루 호출 한도 초과 응답이 다시 옴 → 자정까지 쉼')
                capped_day = (now2 - timedelta(minutes=2)).date()
                last_day_lim = None
                break
            elif res == 'auth':
                auth_n += 1
                if auth_n >= 6:
                    log('인증 오류가 1시간 이어져 기록을 멈춥니다: 키 상태를 확인해 주세요')
                    night.flush()
                    return 'auth_stop'
                night.flush()
                time.sleep(600)
                break
            else:
                if res in ('ok', 'nodata'):
                    auth_n = 0
                    last_day_lim = None
            time.sleep(GAP)
        if datetime.now() - last_sum >= timedelta(minutes=10):
            summary(routes, night)
            last_sum = datetime.now()
    night.flush()
    return 'done'


def summary(routes, night, force=False):
    now = datetime.now()
    active = sum(1 for r in routes if r['ws'] <= now <= r['we'])
    if not force and active == 0 and night.calls == getattr(night, 'calls_at_sum', -1):
        return                                          # 낮에 기다리는 동안은 요약을 찍지 않음
    night.calls_at_sum = night.calls
    own, nb = used_today()
    log(f'  {now:%H:%M} 시간대 안 노선 {active}개, 이번 밤 호출 {night.calls:,}회(정상 {night.ok:,}, 빈 응답 {night.nodata:,}, 오류 {night.err:,})'
        f', 차량 기록 {night.rows:,}행, 막차 표시 차량 {len(night.lastveh):,}대, 오늘 버스위치 {own + nb:,}회(N버스 로거 {nb:,} 포함)')


def main():
    global KEY, LOGFILE
    test = '--test' in sys.argv
    everything = '--all' in sys.argv
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return
    KEY = read_key()
    if not KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return
    if not os.path.exists(ROUTEFILE):
        print('scripts/rbus_lastbus_routes.csv 가 없습니다.')
        return
    os.makedirs(OUTROOT, exist_ok=True)
    now = datetime.now()
    nd = night_of(now)
    folder = os.path.join(OUTROOT, ('test_' + now.strftime('%Y%m%d_%H%M')) if test else nd.strftime('%Y%m%d') + '_밤')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    tag = nd.strftime('%Y%m%d')
    log(f'=== 일반 버스 막차 실측 기록 v1 {"(동작 확인)" if test else ""} 저장: {os.path.relpath(folder, BASE)} ===')
    keep_awake(True)
    watch_console()
    night = Night(folder, tag)
    finished = False
    try:
        routes, dt, grp = load_routes(nd, everything)
        if test:
            picks = sorted(routes, key=lambda r: abs((r['ws'] + (r['we'] - r['ws']) / 2 - now).total_seconds()))[:3]
            for r in picks:
                res = night.poll(r)
                log(f'  [동작 확인] {r["line"]}({r["rid"]}) 시간대 {r["ws"]:%H:%M}~{r["we"]:%H:%M} → {res}')
                time.sleep(1)
            night.flush()
            has_flag = False
            if os.path.exists(night.csv):
                with open(night.csv, encoding='utf-8-sig', newline='') as f:
                    has_flag = 'islastyn' in (next(csv.reader(f), None) or [])
            log(f'동작 확인 끝: 호출 {night.calls}회, 차량 {night.rows}행, 막차여부 칸 {"있음" if has_flag else "확인 못 함(운행 차량이 없으면 정상)"}'
                f', 막차 표시 차량 {len(night.lastveh)}대')
            finished = True
            return
        if not routes:
            log(f'오늘 밤({nd:%m-%d} {dt}) 부를 노선이 없습니다')
            finished = True
            return
        first, last = min(r['ws'] for r in routes), max(r['we'] for r in routes)
        log(f'오늘 밤 {nd:%m-%d}({dt}), ' + (f'노선 무리 {grp + 1}/{GROUPS}, ' if grp is not None else '모든 노선, ')
            + f'노선 {len(routes)}개, 기록 {first:%H:%M} ~ {last:%m-%d %H:%M}, 노선마다 막차 시간대에 {POLL // 60}분 간격'
            + ' (창을 닫지 말고 그대로 두세요)')
        if datetime.now() > last:
            log('오늘 밤 기록 시간이 지났습니다. 밤 9시 전에 다시 켜 주세요.')
            finished = True
            return
        how = run(routes, night)
        summary(routes, night, force=True)
        if how == 'done':
            log('기록 종료.')
            finished = True
        else:
            log('기록이 중간에 멈췄습니다(위 내용 참고).')
            finished = True
    except KeyboardInterrupt:
        night.flush()
        log('사용자가 중단했습니다 (Ctrl+C). 지금까지 받은 자료는 저장되어 있습니다.')
        finished = True
    except Exception:
        night.flush()
        log('[오류로 중단] ' + traceback.format_exc().strip().replace('\n', ' | '))
    finally:
        keep_awake(False)
        if not finished:
            log('기록이 정상 종료되지 않았습니다. 위 오류 내용을 확인하세요.')


if __name__ == '__main__':
    main()
