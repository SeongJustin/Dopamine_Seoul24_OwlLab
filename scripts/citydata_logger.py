# -*- coding: utf-8 -*-
"""서울 실시간 도시데이터 밤 기록기 (원천데이터 수집용)

- 서울 열린데이터광장 '실시간 인구데이터'(OA-21778, citydata_ppltn)로 주요 121개 장소의 혼잡도 및 추정 인구를,
  '공공자전거 실시간 대여정보'(OA-15493, bikeList)로 따릉이 대여소별 남은 자전거를 밤 동안 일정 간격으로 저장합니다.
  (실시간 자료라 과거 값을 나중에 받을 수 없어 직접 기록해야 합니다. 인구는 5분마다 갱신되며 약 15분 늦게 나옵니다.)
- 밤 22:30 ~ 다음날 05:30, 기본 20분마다 한 바퀴(장소 121곳 = 121회 + 따릉이 3회). 하루 4,000회를 넘기면 멈춥니다.
- 장소 목록: 01_원천데이터/실시간_도시데이터/ 에 '121장소 목록' 엑셀이 있으면 그 코드를 쓰고, 없으면 처음 한 번
  장소코드 POI001~POI150을 차례로 불러 응답이 오는 곳만 목록(_장소목록.csv)으로 만듭니다(약 150회).
  네트워크 오류가 섞이면 목록을 저장하지 않고 다음 실행 때 다시 찾습니다.
- 네트워크 및 서버 일시 오류(연결 끊김, 시간 초과, HTTP 5xx, ERROR-500/600/601)는 멈추지 않고 다음 회차에 다시 시도하고,
  키, 권한 또는 서비스 오류(INFO-100 등)가 두 회차 연속이면 멈춥니다.
- 저장: 01_원천데이터/실시간_도시데이터/<YYYYMMDD>_밤/ (인구 CSV, 따릉이 CSV, 인구 응답 원문 jsonl.gz, 기록_로그.txt)
- 키는 api key.txt 의 열린데이터광장 키를 읽고 화면 및 파일에 남기지 않습니다. 실행 중에는 PC가 절전 모드로 들어가지 않게 막습니다.
옵션: --test  지금 바로 장소 3곳 + 따릉이 1쪽만 불러 보고 끝냄(장소 목록이 없으면 POI001~005만 확인)
      --every 분  간격 바꾸기(기본 20, 최소 10)   --cap 회수  하루 상한 바꾸기(기본 4000)
"""
import csv, glob, gzip, json, os, re, sys, time, traceback, urllib.parse, urllib.request, urllib.error, zipfile
from collections import Counter
from datetime import date, datetime, timedelta, time as dtime
import xml.etree.ElementTree as ET

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTROOT = os.path.join(BASE, '01_원천데이터', '실시간_도시데이터')
KEYFILE = os.path.join(BASE, 'api key.txt')
PLACES = os.path.join(OUTROOT, '_장소목록.csv')
COUNTS = os.path.join(OUTROOT, '_호출수.json')
URL = 'http://openapi.seoul.go.kr:8088/{key}/json/{svc}/{s}/{e}/{extra}'
START, END = dtime(22, 30), dtime(5, 30)
FIELDS = ['AREA_NM', 'AREA_CD', 'AREA_CONGEST_LVL', 'AREA_PPLTN_MIN', 'AREA_PPLTN_MAX', 'PPLTN_TIME',
          'MALE_PPLTN_RATE', 'FEMALE_PPLTN_RATE', 'PPLTN_RATE_20', 'PPLTN_RATE_30', 'RESNT_PPLTN_RATE', 'NON_RESNT_PPLTN_RATE',
          'REPLACE_YN', 'FCST_YN']
BIKE = ['stationId', 'stationName', 'rackTotCnt', 'parkingBikeTotCnt', 'shared', 'stationLatitude', 'stationLongitude']
KEY = None
LOGFILE = None
DISC_NET = [False]                               # 장소 찾기가 네트워크 오류로 실패했는지


def arg(name, default):
    if name in sys.argv:
        try:
            return int(sys.argv[sys.argv.index(name) + 1])
        except (IndexError, ValueError):
            pass
    return default


EVERY = max(10, arg('--every', 20))
CAP = arg('--cap', 4000)


def mask(s):
    s = str(s)
    if KEY:
        s = s.replace(KEY, '***')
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


def read_seoul_key():
    """api_seoul.py와 같은 방식: 'seoul' 또는 '열린'이 들어간 줄의 마지막 긴 영숫자 토큰"""
    raw = open(KEYFILE, 'rb').read()
    txt = ''
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    for line in txt.splitlines():
        if 'seoul' in line.lower() or '열린' in line:
            toks = re.findall(r'[A-Za-z0-9]{20,}', line)
            if toks:
                return toks[-1]
    return None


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


def counts():
    try:
        return json.load(open(COUNTS, encoding='utf-8'))
    except Exception:
        return {}


def add_count(n=1):
    c = counts()
    d = date.today().isoformat()
    c[d] = c.get(d, 0) + n
    keep = (date.today() - timedelta(days=10)).isoformat()
    try:
        json.dump({k: v for k, v in c.items() if k >= keep}, open(COUNTS, 'w', encoding='utf-8'))
    except OSError:
        pass


def used():
    return counts().get(date.today().isoformat(), 0)


def result_code(j):
    """응답 어디에 있든 RESULT 묶음의 코드 및 메시지를 찾음"""
    stack = [j]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            for k, v in x.items():
                if 'RESULT' in k.upper() and isinstance(v, dict):
                    code = v.get('RESULT.CODE') or v.get('CODE')
                    msg = v.get('RESULT.MESSAGE') or v.get('MESSAGE')
                    if code:
                        return code, msg
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(x, list):
            stack.extend(x)
    return None, None


def find_rows(j, must):
    """must 키를 가진 dict들의 목록을 응답 안에서 찾음"""
    stack = [j]
    while stack:
        x = stack.pop()
        if isinstance(x, list) and x and isinstance(x[0], dict) and must in x[0]:
            return x
        if isinstance(x, dict):
            if must in x:
                return [x]
            stack.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            stack.extend(v for v in x if isinstance(v, (dict, list)))
    return []


def call(svc, s, e, extra=''):
    url = URL.format(key=KEY, svc=svc, s=s, e=e, extra=urllib.parse.quote(extra) if extra else '')
    add_count()
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read().decode('utf-8', 'replace')
            status = r.status
    except urllib.error.HTTPError as ex:
        return ex.code, None, f'HTTP {ex.code}', ''
    except Exception as ex:
        return None, None, f'{type(ex).__name__}', ''
    try:
        j = json.loads(body)
    except Exception:
        return status, None, 'PARSE', body[:200]
    code, msg = result_code(j)
    return status, j, code, msg


def is_net(code):
    """네트워크, 서버 쪽 일시 오류인가(다음 회차에 다시 시도). 키, 권한 및 요청 형식 오류는 아님"""
    c = str(code or '')
    if c.startswith('HTTP '):
        return c[5:].isdigit() and int(c[5:]) >= 500
    if c.startswith(('INFO-', 'ERROR-')):
        return c in ('ERROR-500', 'ERROR-600', 'ERROR-601')
    return c not in ('', 'None', 'NONE')                # 예외 이름(URLError, TimeoutError 등) 및 PARSE


def xlsx_places():
    """폴더에 '121장소' 목록 엑셀이 있으면 (코드, 이름)을 읽음: openpyxl 없이"""
    fs = [f for f in glob.glob(os.path.join(OUTROOT, '*.xlsx')) if '장소' in os.path.basename(f)]
    if not fs:
        return []
    try:
        z = zipfile.ZipFile(sorted(fs)[-1])
        ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        ss = []
        if 'xl/sharedStrings.xml' in z.namelist():
            for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
                ss.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
        sheet = sorted(n for n in z.namelist() if n.startswith('xl/worksheets/sheet'))[0]
        out = []
        for row in ET.fromstring(z.read(sheet)).iter('{%s}row' % ns['m']):
            vals = []
            for c in row.findall('m:c', ns):
                v = c.find('m:v', ns)
                t = c.get('t')
                txt = (ss[int(v.text)] if t == 's' and v is not None else (v.text if v is not None else ''))
                if t == 'inlineStr':
                    txt = ''.join(x.text or '' for x in c.iter('{%s}t' % ns['m']))
                vals.append(txt or '')
            codes = [x for x in vals if re.fullmatch(r'POI\d{3}', x.strip())]
            if codes:
                name = next((x for x in vals if x and x != codes[0] and not re.fullmatch(r'[\d.]+', x)), '')
                out.append((codes[0].strip(), name.strip()))
        return out
    except Exception as ex:
        log(f'장소 목록 엑셀을 읽지 못함({type(ex).__name__}): 장소코드로 찾기로 넘어갑니다')
        return []


def load_places(test):
    if os.path.exists(PLACES):
        rows = list(csv.DictReader(open(PLACES, encoding='utf-8-sig')))
        if rows:
            return [(r['AREA_CD'], r['AREA_NM']) for r in rows]
    xs = xlsx_places()
    if xs:
        log(f'장소 목록 엑셀에서 {len(xs)}곳을 읽음')
        save_places([(c, n, '엑셀') for c, n in xs])
        return xs
    codes = [f'POI{i:03d}' for i in range(1, 6 if test else 151)]
    log(f'장소 목록이 없어 장소코드 {codes[0]}~{codes[-1]}을 차례로 확인합니다 ({len(codes)}회)')
    found, fails = [], Counter()
    for k, cd in enumerate(codes):
        st, j, code, msg = call('citydata_ppltn', 1, 5, cd)
        rows = find_rows(j, 'AREA_NM') if j else []
        if rows and rows[0].get('AREA_NM'):
            found.append((rows[0].get('AREA_CD') or cd, rows[0]['AREA_NM']))
        else:
            fails[str(code)] += 1
        if k == 9 and not found and all(is_net(c) for c in fails):
            log(f'처음 10곳이 모두 네트워크, 서버 오류({dict(fails)}): 인터넷 연결을 확인해 주세요.')
            DISC_NET[0] = True
            return []
        if k == 9 and not found:
            log(f'처음 10곳이 모두 응답 없음({dict(fails)}): 장소코드로는 조회가 안 되는 것 같습니다.')
            log('열린데이터광장 OA-21778 페이지의 "서울시 주요 121장소 목록" 엑셀을 01_원천데이터\\실시간_도시데이터\\ 에 두고 다시 실행해 주세요.')
            return []
        time.sleep(0.2)
    log(f'장소 {len(found)}곳 찾음' + (f' (응답 없는 코드: {dict(fails)})' if fails else ''))
    netfail = sum(v for c, v in fails.items() if is_net(c))
    if found and not test:
        if netfail:
            log(f'[주의] 네트워크, 서버 오류 {netfail}회가 섞여 장소 목록을 저장하지 않습니다(다음 실행 때 다시 찾음). 이번 밤은 찾은 {len(found)}곳으로 기록합니다.')
        else:
            save_places([(c, n, '장소코드 확인') for c, n in found])
        if len(found) != 121:
            log(f'[참고] 서울시 주요 장소는 121곳으로 알려져 있는데 {len(found)}곳을 찾았습니다. 차이가 크면 OA-21778의 장소 목록 엑셀을 01_원천데이터\\실시간_도시데이터\\ 에 두세요.')
    return found


def save_places(rows):
    with open(PLACES, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['AREA_CD', 'AREA_NM', '출처', '확인시각'])
        for c, n, src in rows:
            w.writerow([c, n, src, f'{datetime.now():%Y-%m-%d %H:%M}'])


def append_csv(path, header, rows):
    if not rows:
        return
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, 'a', encoding='utf-8-sig' if new else 'utf-8', newline='') as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(header)
        w.writerows(rows)


def round_once(folder, tag, places, bike_pages=3):
    t0 = datetime.now()
    stamp = f'{t0:%Y-%m-%d %H:%M:%S}'
    prow, codes, raw = [], Counter(), []
    early = False
    for i, (cd, nm) in enumerate(places):
        if used() >= CAP:
            log(f'[멈춤] 오늘 호출이 상한({CAP}회)에 닿았습니다')
            return 'cap'
        st, j, code, msg = call('citydata_ppltn', 1, 5, cd)
        codes[str(code)] += 1
        rows = find_rows(j, 'AREA_NM') if j else []
        if rows:
            r = rows[0]
            prow.append([stamp, cd] + [r.get(k, '') for k in FIELDS] + [code])
            raw.append(json.dumps({'poll_time': stamp, 'AREA_CD': cd, 'resp': r}, ensure_ascii=False))
        else:
            prow.append([stamp, cd] + [nm if k == 'AREA_NM' else '' for k in FIELDS] + [code or 'NONE'])
        time.sleep(0.1)
        if i == 4 and all(is_net(c) for c in codes) and not any(x[-1] == 'INFO-000' for x in prow):
            early = True                       # 처음 5곳이 모두 네트워크 오류면 이 회차는 일찍 끝냄(시간 초과로 다음 회차까지 밀리지 않게)
            break
    append_csv(os.path.join(folder, f'인구_{tag}.csv'), ['poll_time', 'req_cd'] + FIELDS + ['result_code'], prow)
    if raw:
        with gzip.open(os.path.join(folder, f'인구_응답원문_{tag}.jsonl.gz'), 'at', encoding='utf-8') as fh:
            fh.write('\n'.join(raw) + '\n')
    brow, bcodes = [], Counter()
    for p in range(0 if early else bike_pages):
        if used() >= CAP:
            break
        st, j, code, msg = call('bikeList', p * 1000 + 1, p * 1000 + 1000)
        bcodes[str(code)] += 1
        for r in (find_rows(j, 'stationId') if j else []):
            brow.append([stamp] + [r.get(k, '') for k in BIKE])
    append_csv(os.path.join(folder, f'따릉이_{tag}.csv'), ['poll_time'] + BIKE, brow)
    ok = sum(1 for x in prow if x[-1] == 'INFO-000')
    lv = Counter(x[2 + FIELDS.index('AREA_CONGEST_LVL')] for x in prow if x[-1] == 'INFO-000')
    log(f'{t0:%H:%M} 회차: 장소 {ok}/{len(places)} 정상 {dict(lv)}, 따릉이 대여소 {len(brow)}곳, 응답 코드 {dict(codes)} {dict(bcodes)}, 오늘 호출 {used()}회'
        + (': 처음 5곳이 모두 네트워크 오류라 이 회차는 일찍 끝냄' if early else ''))
    bad = [c for c in codes if c not in ('INFO-000', 'INFO-200')]
    if places and not ok and bad:
        if all(is_net(c) for c in bad):
            return 'net:' + ','.join(bad)
        return 'fail:' + ','.join(bad)
    return 'ok'


def night_of(now):
    return now.date() - timedelta(days=1) if now.time() < END else now.date()


def main():
    global KEY, LOGFILE
    test = '--test' in sys.argv
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return
    KEY = read_seoul_key()
    if not KEY:
        print('api key.txt 에서 열린데이터광장 키를 찾지 못했습니다.')
        return
    os.makedirs(OUTROOT, exist_ok=True)
    now = datetime.now()
    nd = night_of(now)
    folder = os.path.join(OUTROOT, ('test_' + now.strftime('%Y%m%d_%H%M')) if test else nd.strftime('%Y%m%d') + '_밤')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    tag = nd.strftime('%Y%m%d')
    log(f'=== 실시간 도시데이터 밤 기록 v1 {"(동작 확인)" if test else ""} 저장: {os.path.relpath(folder, BASE)} ===')
    keep_awake(True)
    watch_console()
    finished = False
    try:
        places = load_places(test)
        tries = 0
        while not places and not test and DISC_NET[0] and tries < 12:
            tries += 1
            log(f'네트워크 문제로 장소 목록을 못 만들었습니다: 5분 뒤 다시 시도합니다({tries}/12)')
            time.sleep(300)
            DISC_NET[0] = False
            places = load_places(test)
        if not places:
            log('장소 목록이 없어 끝냅니다.')
            finished = True
            return
        if test:
            r = round_once(folder, tag, places[:3], bike_pages=1)
            log('동작 확인 끝: ' + ('정상' if r == 'ok' else r) + '. 저장된 CSV를 열어 혼잡도, 인구가 들어 있는지 보세요.')
            finished = True
            return
        start = datetime.combine(nd, START)
        end = datetime.combine(nd + timedelta(days=1), END)
        if datetime.now() >= end:
            log('오늘 밤 기록 시간이 지났습니다. 밤 10시 반 전에 다시 켜 주세요.')
            finished = True
            return
        times, t = [], start
        while t <= end:
            if t >= datetime.now() - timedelta(minutes=2):
                times.append(t)
            t += timedelta(minutes=EVERY)
        log(f'장소 {len(places)}곳, 따릉이, {EVERY}분 간격, 기록 예정 {times[0]:%m-%d %H:%M} ~ {times[-1]:%m-%d %H:%M} ({len(times)}회차, 하루 상한 {CAP}회). 창을 닫지 말고 그대로 두세요.')
        fail_streak = 0
        for t in times:
            while datetime.now() < t:
                time.sleep(min(30, (t - datetime.now()).total_seconds() + 0.5))
            if datetime.now() > t + timedelta(minutes=EVERY):
                log(f'[주의] {t:%H:%M} 회차를 건너뜀: PC 절전, 멈춤이 있었던 것으로 보입니다')
                continue
            r = round_once(folder, tag, places)
            if r == 'cap':
                break
            if r.startswith('net'):
                log(f'[주의] {t:%H:%M} 회차: 네트워크, 서버 오류({r[4:]}): 멈추지 않고 다음 회차에 다시 시도합니다')
                continue
            fail_streak = fail_streak + 1 if r.startswith('fail') else 0
            if fail_streak >= 2:
                log(f'[멈춤] 두 회차 연속 키, 권한, 서비스 오류({r}): 키나 서비스 문제라 멈춥니다. 기록_로그를 확인하세요.')
                break
        log('기록 종료.')
        finished = True
    except KeyboardInterrupt:
        log('사용자가 중단했습니다 (Ctrl+C). 지금까지 받은 자료는 저장되어 있습니다.')
        finished = True
    except Exception:
        log('[오류로 중단] ' + traceback.format_exc().strip().replace('\n', ' | '))
    finally:
        keep_awake(False)
        if not finished:
            log('기록이 정상 종료되지 않았습니다. 위 오류 내용을 확인하세요.')


if __name__ == '__main__':
    main()
