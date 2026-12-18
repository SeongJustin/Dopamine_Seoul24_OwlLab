# -*- coding: utf-8 -*-
"""일반(주간) 버스 노선의 정류소별 첫차 및 막차 예정 시각과 노선 경로 받기
왜: 막차 뒤 '공백'을 N버스만 보고 재면 틀린다. 막차계산기와 N버스 노선 최적화에는
    일반 버스가 정류소마다 몇 시까지 오는지(막차 예정 시각)가 필요하다. TOPIS 운행횟수는 1시간 단위라 분 단위로는 모른다.
- 서울시 버스도착정보 getArrInfoByRouteAll(노선 1개 = 1회): 노선의 모든 정류소 firstTm, lastTm 및 배차(term).
  이 시각은 그날 운행표(평일, 토요일 및 휴일) 기준이라 날 유형마다 따로 받는다.
- 서울시 노선정보 getRoutePath(노선 1개 = 1회): 노선 경로 좌표(처음 한 번만 받고, 있으면 건너뜀). 도착정보와 한도가 따로다.
- 대상: TOPIS 노선마스터(OA-21230)의 서울 노선 중 간선, 지선, 순환, 광역, 마을, 공항 (N, 심야, 경기, 인천 및 관광 제외, 736개).
- 공공데이터포털 개발계정은 기능별 하루 1,000회: N버스 로거와 같은 호출수 파일(01_원천데이터/실시간_N버스로그/_호출수.json)에
  더해 세고, 도착정보는 하루 780회까지만 쓴다(밤 22:30~24:00 로거 몫을 남김).
  주의: 로거를 돌린 밤의 다음 날은 로거가 자정~새벽에 도착정보를 800회 가까이 써서 낮에 남는 몫이 없다.
  이때는 첫차, 막차를 건너뛰고 경로만 받는다. 전체 첫차 및 막차는 로거를 쉰 밤의 다음 날 낮에 받고,
  역 주변 정류소만 필요하면 정류소 API로 받는 api_stoptimes.py를 쓴다(한도가 따로).
- 같은 날 다시 실행하면 이어받는다. 다른 날 실행하면 그날 운행표로 새 폴더에 처음부터 받는다.
- 밤 22:00~06:00에는 실행하지 않는다(N버스 로거와 겹치지 않게). --test는 언제든 노선 3개만.
- 저장: 01_원천데이터/노선정류소/일반노선_첫막차/<YYYYMMDD>_<평일|토요일|휴일>/정류소별_첫막차.csv, 응답원문.jsonl.gz
        01_원천데이터/노선정류소/일반노선_경로/노선경로.csv, 경로_응답원문.jsonl.gz
        실행 기록: 01_원천데이터/노선정류소/일반노선_받기_기록.txt (--test는 test_ 폴더 안 기록_로그.txt)
- 키는 api key.txt의 공공데이터포털 키(N버스 로거와 같은 방식으로 읽음)이며 화면 및 파일에 남기지 않는다.
옵션: --test 노선 3개만(동작 확인)   --nopath 경로 받지 않기   --cap N 오늘 도착정보 상한(기본 780)
"""
import csv, gzip, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, '01_원천데이터')
KEYFILE = os.path.join(BASE, 'api key.txt')
COUNTS = os.path.join(RAW, '실시간_N버스로그', '_호출수.json')     # N버스 로거와 같이 씀
OUT_T = os.path.join(RAW, '노선정류소', '일반노선_첫막차')
OUT_P = os.path.join(RAW, '노선정류소', '일반노선_경로')
RUNLOG = os.path.join(RAW, '노선정류소', '일반노선_받기_기록.txt')
WS = 'http://ws.bus.go.kr/api/rest/'
TYPES = {'간선', '지선', '순환', '광역', '마을', '공항'}
COLS = ['route_id', 'route_nm', 'route_type', 'staOrd', 'stId', 'arsId', 'stNm', 'firstTm', 'lastTm', 'term', 'routeType', 'nextBus', 'busRouteAbrv']
KEY = None
LOGFILE = None


def arg(name, default):
    if name in sys.argv:
        try:
            return int(sys.argv[sys.argv.index(name) + 1])
        except (IndexError, ValueError):
            pass
    return default


CAP_ARR = arg('--cap', 780)
CAP_PATH = 950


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
    """nbus_logger.py와 같은 방식(공공데이터포털 키)"""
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


def counts():
    try:
        return json.load(open(COUNTS, encoding='utf-8'))
    except Exception:
        return {}


def add_count(op):
    c = counts()
    d = date.today().isoformat()
    c.setdefault(d, {})
    c[d][op] = c[d].get(op, 0) + 1
    keep = (date.today() - timedelta(days=10)).isoformat()
    try:
        os.makedirs(os.path.dirname(COUNTS), exist_ok=True)
        json.dump({k: v for k, v in c.items() if k >= keep}, open(COUNTS, 'w', encoding='utf-8'), ensure_ascii=False)
    except OSError:
        pass


def used(op):
    return counts().get(date.today().isoformat(), {}).get(op, 0)


def call(url):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:
        return None, f'{type(e).__name__}'


def parse(body):
    try:
        j = json.loads(body)
    except Exception:
        return None, 'PARSE', []
    h = j.get('msgHeader') or {}
    items = (j.get('msgBody') or {}).get('itemList') or []
    if isinstance(items, dict):
        items = [items]
    return j, str(h.get('headerCd')), items


def day_type(d):
    """서울 시내버스 운행표 구분: '평일' / '토요일' / '휴일'(일요일 및 공휴일). 공휴일은 01_원천데이터/달력_특일"""
    hol = d.weekday() == 6
    folder = os.path.join(RAW, '달력_특일')
    for f in (sorted(os.listdir(folder)) if os.path.isdir(folder) and not hol else []):
        try:
            for r in csv.DictReader(open(os.path.join(folder, f), encoding='utf-8-sig')):
                if r.get('locdate') == d.strftime('%Y%m%d') and r.get('isHoliday') == 'Y':
                    hol = True
        except Exception:
            continue
    return '휴일' if hol else ('토요일' if d.weekday() == 5 else '평일')


def routes():
    path = os.path.join(RAW, '마스터_TOPIS', 'OA-21230_노선마스터.csv')
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    out = []
    for r in csv.DictReader(txt.splitlines()):
        nm, ty = r['노선_명칭'], r['노선_유형']
        if ty in TYPES and not nm.startswith('N') and '심야' not in nm:
            out.append((r['노선_ID'], nm, ty))
    return out


def done_ids(path):
    if not os.path.exists(path):
        return set()
    return {r['route_id'] for r in csv.DictReader(open(path, encoding='utf-8-sig'))}


def bad_reason(st, hc, body):
    """'key' = 키 문제(모든 기능 멈춤), 'limit' = 이 기능 한도 초과, '' = 그 밖의 오류(건너뛰고 계속)"""
    txt = mask(f'HTTP {st} / {hc} / {(body or "")[:120]}').upper()
    if 'NOT REGISTERED' in txt or 'NOT_REGISTERED' in txt or st in (401, 403):
        return 'key'
    if 'LIMITED' in txt:
        return 'limit'
    return ''


def main():
    global KEY, LOGFILE
    test = '--test' in sys.argv
    now = datetime.now()
    if not test and (now.hour >= 22 or now.hour < 6):
        print('밤 22시~06시에는 실행하지 않습니다(N버스 로거와 겹치지 않게). 낮에 다시 실행해 주세요.')
        return
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return
    KEY = read_key()
    if not KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return
    dt_ = day_type(now.date())
    cap_arr = 985 if test else CAP_ARR                   # 동작 확인은 3회뿐이라 로거와 같은 상한(985)
    rs = routes()
    if test:
        rs = [r for r in rs if r[1] in ('643', '4318', '0017')] or rs[:3]
        folder = os.path.join(OUT_T, 'test_' + now.strftime('%Y%m%d_%H%M'))
        pdir = folder                                    # 동작 확인은 경로도 test 폴더에만 씀
        os.makedirs(folder, exist_ok=True)
        LOGFILE = os.path.join(folder, '기록_로그.txt')
    else:
        folder = os.path.join(OUT_T, f'{now:%Y%m%d}_{dt_}')
        pdir = OUT_P
        os.makedirs(os.path.dirname(RUNLOG), exist_ok=True)
        LOGFILE = RUNLOG
    log(f'=== 일반 노선 첫차, 막차, 경로 받기 {"(동작 확인)" if test else ""}: {now:%Y-%m-%d}({"월화수목금토일"[now.weekday()]}, {dt_} 운행표) 노선 {len(rs)}개 ===')
    tfile = os.path.join(folder, '정류소별_첫막차.csv')
    pfile = os.path.join(pdir, '노선경로.csv')
    done_t = done_ids(tfile)                             # 노선마다 파일을 다시 읽으면(736번, 경로 41MB) 15분 넘게 걸려 한 번만 읽음
    todo_t = [r for r in rs if r[0] not in done_t]
    done_p = set() if '--nopath' in sys.argv else done_ids(pfile)
    todo_p = [] if '--nopath' in sys.argv else [r for r in rs if r[0] not in done_p]
    log(f'첫차, 막차: 남은 노선 {len(todo_t)}개(오늘 도착정보 호출 {used("arr")}/{cap_arr}), 경로: 남은 노선 {len(todo_p)}개(오늘 {used("path")}/{CAP_PATH})')
    stats = {'t_ok': 0, 't_none': 0, 't_err': 0, 'p_ok': 0, 'p_none': 0, 'p_err': 0}
    notes, keybad = [], False
    room = cap_arr - used('arr')
    if todo_t and room <= 0:
        notes.append(f'첫차, 막차 건너뜀: 오늘 도착정보 호출이 이미 {used("arr")}회(상한 {cap_arr}회)입니다. '
                     '지난밤 N버스 로거가 자정 뒤에 쓴 몫이면 로거를 쉰 밤의 다음 날 낮에 다시 실행하세요. '
                     '역 주변 정류소만 필요하면 api_stoptimes(정류소 API, 한도 따로)를 쓰세요.')
    elif todo_t:
        if room < len(todo_t):
            log(f'  오늘 남은 도착정보 몫 {room}회 < 남은 노선 {len(todo_t)}개 → {room}개까지만 받습니다(같은 날 다시 실행하면 이어받음).')
        os.makedirs(folder, exist_ok=True)
        new_t = not os.path.exists(tfile)
        with open(tfile, 'a', encoding='utf-8-sig' if new_t else 'utf-8', newline='') as ft, \
                gzip.open(os.path.join(folder, '응답원문.jsonl.gz'), 'at', encoding='utf-8') as fr:
            w = csv.writer(ft)
            if new_t:
                w.writerow(['조회시각', '운행표'] + COLS)
            for k, (rid, nm, ty) in enumerate(todo_t):
                if used('arr') >= cap_arr:
                    notes.append(f'첫차, 막차: 오늘 도착정보 호출이 상한({cap_arr}회)에 닿아 멈춤. 같은 날 다시 실행하면 이어받고, 다른 날은 그날 운행표로 새 폴더에 받습니다.')
                    break
                st, body = call(f'{WS}arrive/getArrInfoByRouteAll?serviceKey={KEY}&busRouteId={rid}&resultType=json')
                add_count('arr')
                j, hc, items = parse(body)
                stamp = f'{datetime.now():%Y-%m-%d %H:%M:%S}'
                if hc == '0' and items:
                    for it in items:
                        w.writerow([stamp, dt_, rid, nm, ty] + [it.get(c, '') for c in COLS[3:]])
                    fr.write(json.dumps({'t': stamp, 'route_id': rid, 'op': 'arr', 'resp': j}, ensure_ascii=False) + '\n')
                    stats['t_ok'] += 1
                elif hc == '4' or (hc == '0' and not items):
                    w.writerow([stamp, dt_, rid, nm, ty] + [''] * (len(COLS) - 3))
                    stats['t_none'] += 1
                else:
                    stats['t_err'] += 1
                    why = bad_reason(st, hc, body)
                    if why:
                        notes.append(('키 문제로 모두 멈춤: ' if why == 'key' else '첫차, 막차: 도착정보 한도 초과 응답으로 멈춤: ') + mask(f'HTTP {st} / {hc}'))
                        keybad = why == 'key'
                        break
                if k % 50 == 49:
                    ft.flush()
                    log(f'  첫차, 막차 {k + 1}/{len(todo_t)} …')
                time.sleep(0.15)
    if todo_p and not keybad:
        os.makedirs(pdir, exist_ok=True)
        new_p = not os.path.exists(pfile)
        with open(pfile, 'a', encoding='utf-8-sig' if new_p else 'utf-8', newline='') as fp, \
                gzip.open(os.path.join(pdir, '경로_응답원문.jsonl.gz'), 'at', encoding='utf-8') as fr:
            w = csv.writer(fp)
            if new_p:
                w.writerow(['조회일', 'route_id', 'route_nm', 'route_type', 'no', 'gpsX', 'gpsY'])
            for k, (rid, nm, ty) in enumerate(todo_p):
                if used('path') >= CAP_PATH:
                    notes.append(f'경로: 오늘 경로 호출이 상한({CAP_PATH}회)에 닿아 멈춤. 다음 날 다시 실행하면 이어받습니다.')
                    break
                st, body = call(f'{WS}busRouteInfo/getRoutePath?serviceKey={KEY}&busRouteId={rid}&resultType=json')
                add_count('path')
                j, hc, items = parse(body)
                if hc == '0' and items:
                    for it in items:
                        w.writerow([f'{date.today():%Y-%m-%d}', rid, nm, ty, it.get('no', ''), it.get('gpsX', ''), it.get('gpsY', '')])
                    fr.write(json.dumps({'route_id': rid, 'op': 'path', 'resp': j}, ensure_ascii=False) + '\n')
                    stats['p_ok'] += 1
                elif hc == '4' or (hc == '0' and not items):
                    w.writerow([f'{date.today():%Y-%m-%d}', rid, nm, ty, '', '', ''])
                    stats['p_none'] += 1
                else:
                    stats['p_err'] += 1
                    why = bad_reason(st, hc, body)
                    if why:
                        notes.append(('키 문제로 모두 멈춤: ' if why == 'key' else '경로: 한도 초과 응답으로 멈춤: ') + mask(f'HTTP {st} / {hc}'))
                        break
                if k % 50 == 49:
                    fp.flush()
                    log(f'  경로 {k + 1}/{len(todo_p)} …')
                time.sleep(0.15)
    log(f"첫차, 막차: 정상 {stats['t_ok']}, 결과없음 {stats['t_none']}, 오류 {stats['t_err']} / 경로: 정상 {stats['p_ok']}, 결과없음 {stats['p_none']}, 오류 {stats['p_err']}"
        f": 오늘 호출 도착정보 {used('arr')}회, 경로 {used('path')}회")
    for s in notes:
        log(s)
    done_t, done_p = done_ids(tfile), done_ids(pfile)   # 한 번만 읽음(위와 같은 이유)
    left_t = len([r for r in rs if r[0] not in done_t])
    left_p = len([r for r in rs if r[0] not in done_p])
    log('첫차, 막차 ' + ('모두 받음' if not left_t else f'남은 노선 {left_t}개') + (f' → {os.path.relpath(tfile, BASE)}' if os.path.exists(tfile) else ' (오늘은 받은 것 없음)'))
    log('경로 ' + ('모두 받음' if not left_p else f'남은 노선 {left_p}개') + f' → {os.path.relpath(pfile, BASE)}')
    if test:
        log('동작 확인 끝. CSV에 정류소마다 firstTm, lastTm이 들어 있는지, 경로에 좌표가 들어 있는지 보세요.')


if __name__ == '__main__':
    main()
