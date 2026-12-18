# -*- coding: utf-8 -*-
"""철도산업정보센터(KRIC) 도시철도 역사별 열차시각표(subwayTimetable)를 한 번에 받아 01_원천데이터 아래에 저장합니다.
키는 화면 및 파일에 남기지 않습니다. (기관 이용 안내에 따라 배치로만 부름)

  대상: scripts/kric_targets.csv: 막차계산기(서울교통공사 시각표 1~9호선)에 아직 없는 도시 및 광역철도 240역
        수인분당 63, 경의중앙 58, 경춘 25, 신분당 16, 공항철도 14, 우이신설 13, 서해선 21, 신림선 11, 김포골드라인 10 및 GTX-A 9
        역 코드: 철도 데이터 포털 자료실 '운영기관_역사_코드정보_2026.11.01.xlsx' (01_원천데이터/지하철/KRIC_역코드)
  요일: dayCd 8 평일, 7 토요일, 9 휴일. 평일, 휴일은 모든 역(480번). 토요일은 노선마다 시험 역 둘(맨 앞 및 가운데)만 먼저 묻고,
        행이 있는 노선만 나머지 역을 부름: 시험에서 코레일 수인분당 복정의 토요일은 '데이터가 없습니다'(토요일 시각표가 따로 없음).
        → 모두 500~720번(토요일 시각표가 있는 노선 수에 따라)
  기관 이용 안내: 1일 1회 GET 또는 배치 작업으로 호출.
     → 한 번 도는 배치로만 씀: 호출 사이 1.5초 쉼, 이미 받은 역 및 요일은 다시 부르지 않음, 하루 호출 상한 900번(DAILY_MAX),
       키 및 권한 오류는 첫 번에 멈춤, 오류가 3번 이어지면 멈춤, 다시 시도는 한 번만(10초 뒤),
       처음 10번이 모두 0건이면 요청 모양이 틀린 것으로 보고 멈춤(그 0건 응답은 '받은 것'으로 치지 않게 이름을 바꿔 둠).
  저장: 01_원천데이터/지하철/KRIC_시각표/원본/<기관>_<선>_<역>_<요일코드>.json (응답 그대로: 키가 들어 있으면 ***로 가림)
        01_원천데이터/지하철/KRIC_시각표/KRIC_역별열차시각표.csv (받은 원본 전부를 한 표로: 실행할 때마다 다시 만듦)
  결과 요약: 04_실행파일_메모/결과메모/kric_collect_결과.txt

사용: python scripts\\kric_collect.py: 전부(이미 받은 것은 건너뜀)
      python scripts\\kric_collect.py --pilot: 시험: 복정(수인분당) 한 역 × 3요일 = 3번만 부르고 응답 모양을 적음
"""
import csv, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import Counter, defaultdict
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYFILE = os.path.join(BASE, 'api key.txt')
TARGETS = os.path.join(BASE, 'scripts', 'kric_targets.csv')
STATE = os.path.join(BASE, 'scripts', 'kric_collect_호출수.json')
OUTDIR = os.path.join(BASE, '01_원천데이터', '지하철', 'KRIC_시각표')
RAWDIR = os.path.join(OUTDIR, '원본')
TABLE = os.path.join(OUTDIR, 'KRIC_역별열차시각표.csv')
MEMO = os.path.join(BASE, '04_실행파일_메모', '결과메모', 'kric_collect_결과.txt')
URL = 'https://openapi.kric.go.kr/openapi/trainUseInfo/subwayTimetable'
DAYS = [('8', '평일'), ('7', '토요일'), ('9', '휴일')]
SAT = '7'
PAUSE = 1.5            # 호출 사이 쉬는 초
DAILY_MAX = 900        # 하루 호출 상한(전부 720번 + 시험 및 다시 시도 여유)
FAIL_STOP = 3          # 오류가 이만큼 이어지면 멈춤
EMPTY_STOP = 10        # 처음 이만큼이 모두 0건이면 멈춤
RETRY_WAIT = 10
FIRST_COLS = ['railOprIsttCd', 'lnCd', 'stinCd', 'dayCd', 'dayNm', 'trnNo', 'arvTm', 'dptTm']
AUTH_WORDS = ('KEY', 'AUTH', 'SERVICE_ACCESS', 'NOT_REGISTERED', 'UNREGISTERED', '인증', '등록되지', '승인', '권한', '키')
KEY = None
LOG = []


def mask(s):
    s = str(s)
    if KEY:
        for v in {KEY, urllib.parse.quote(KEY, safe=''), urllib.parse.quote(KEY, safe='$/'), urllib.parse.quote_plus(KEY)}:
            if v:
                s = s.replace(v, '***')
    return s


def log(s=''):
    s = mask(s)
    print(s, flush=True)
    LOG.append(s)


def write_memo(progress=None):
    os.makedirs(os.path.dirname(MEMO), exist_ok=True)
    lines = LOG + ([progress] if progress else [])
    tmp = MEMO + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(mask('\n'.join(lines)) + '\n')
    os.replace(tmp, MEMO)


def read_key():
    raw = open(KEYFILE, 'rb').read()
    txt = None
    for enc in ('utf-8-sig', 'cp949'):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    for line in (txt or '').splitlines():
        low = line.lower()
        if 'train' in low and 'use' in low and ':' in line:
            k = line.split(':', 1)[1].strip()
            if len(k) >= 16 and not re.search(r'\s', k):
                return k
    return None


def load_state():
    try:
        return json.load(open(STATE, encoding='utf-8'))
    except Exception:
        return {}


def save_state(st):
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def get(params):
    kq = KEY if '%' in KEY else urllib.parse.quote(KEY, safe='$/')     # 이미 %로 바꿔 둔 키면 그대로
    q = 'serviceKey=' + kq + ''.join(f'&{k}={urllib.parse.quote(str(v), safe="")}' for k, v in params.items())
    try:
        req = urllib.request.Request(URL + '?' + q, headers={'User-Agent': 'Mozilla/5.0 (owl-lab one-time batch)'})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode('utf-8', 'replace')
        except Exception:
            body = ''
        return e.code, body
    except Exception as e:
        return None, f'{type(e).__name__}: {e}'


def find_key(o, key):
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def records(o, out):
    """응답 어디에 있든 trnNo가 있는 행 목록을 모음(껍데기 모양이 문서와 달라도 읽게)."""
    if isinstance(o, list):
        if o and all(isinstance(x, dict) for x in o) and any('trnNo' in x for x in o):
            out.extend(o)
            return out
        for x in o:
            records(x, out)
    elif isinstance(o, dict):
        if 'trnNo' in o and not any(isinstance(v, (dict, list)) for v in o.values()):
            out.append(o)
            return out
        for v in o.values():
            records(v, out)
    return out


def parse(status, body):
    """→ (종류, 코드, 글, 행들). 종류: 'ok'(행 있음), 'empty'(정상 응답인데 0건), 'auth'(키, 권한) 및 'error'."""
    body = body or ''
    try:
        j = json.loads(body)
    except Exception:
        j = None
    if j is None:
        code = re.search(r'<(?:returnReasonCode|resultCode|errCd|code)>\s*([^<]*?)\s*<', body)
        msg = re.search(r'<(?:returnAuthMsg|resultMsg|errMsg|message)>\s*([^<]*?)\s*<', body)
        code = code.group(1) if code else (str(status) if status else None)
        msg = msg.group(1) if msg else re.sub(r'\s+', ' ', body)[:150]
        kind = 'auth' if any(w in f'{code} {msg}'.upper() for w in AUTH_WORDS) or status in (401, 403) else 'error'
        return kind, code, msg, []
    recs = records(j, [])
    code = find_key(j, 'resultCode')
    msg = find_key(j, 'resultMsg')
    if code is None and isinstance(j, dict):
        code = j.get('code') or j.get('errCd')
        msg = msg or j.get('message') or j.get('errMsg')
    if recs:
        return 'ok', code, msg, recs
    cm = f'{code} {msg}'.upper()
    if status in (401, 403) or any(w in cm for w in AUTH_WORDS):
        return 'auth', code, msg, []
    if status != 200 or (code is not None and str(code).strip() not in ('00', '0', '000', '0000', '200', 'INFO-000', '03', 'INFO-200')
                         and '없' not in str(msg) and 'NODATA' not in cm and 'NO_DATA' not in cm):
        return 'error', code, msg, []
    return 'empty', code, msg, []


def raw_name(t, day):
    safe = lambda s: re.sub(r'[^0-9A-Za-z_\-]', '_', s)
    return os.path.join(RAWDIR, f"{safe(t['railOprIsttCd'])}_{safe(t['lnCd'])}_{safe(t['stinCd'])}_{day}.json")


def have(path):
    if not os.path.exists(path):
        return False
    try:
        kind = parse(200, open(path, encoding='utf-8').read())[0]
    except Exception:
        return False
    return kind in ('ok', 'empty')


def line_groups(targets):
    g = defaultdict(list)
    for t in targets:
        g[(t['railOprIsttCd'], t['lnCd'])].append(t)
    return g


def probes(lst):
    """노선마다 토요일을 먼저 물어볼 역: 맨 앞 역과 가운데 역(1역 노선은 그 역)."""
    ps = [lst[0]]
    if len(lst) > 1:
        ps.append(lst[len(lst) // 2] if len(lst) > 2 else lst[1])
    return ps


def sat_state(lst):
    """'yes' 시험 역 중 토요일 행이 있음, 'no' 시험 역이 모두 0건(그 노선은 토요일 시각표가 따로 없음) 및 None 아직 모름."""
    ks = []
    for t in probes(lst):
        p = raw_name(t, SAT)
        k = None
        if os.path.exists(p):
            try:
                k = parse(200, open(p, encoding='utf-8').read())[0]
            except Exception:
                k = None
        if k == 'ok':
            return 'yes'
        ks.append(k)
    return 'no' if ks and all(k == 'empty' for k in ks) else None


def build_table(targets):
    rows, cols, per = [], Counter(), defaultdict(Counter)
    miss, no_sat = [], []
    groups = line_groups(targets)
    for key, lst in groups.items():
        if sat_state(lst) == 'no':
            no_sat.append(f"{lst[0]['선명']}({key[0]})")
    probe_ids = {id(t) for lst in groups.values() for t in probes(lst)}
    sat_no = {id(t) for lst in groups.values() if sat_state(lst) == 'no' for t in lst}
    for t in targets:
        for day, dn in DAYS:
            p = raw_name(t, day)
            if day == SAT and id(t) in sat_no and id(t) not in probe_ids:
                continue                         # 토요일 시각표가 없는 노선: 부르지 않은 것이 맞음
            if not os.path.exists(p):
                miss.append((t, dn))
                continue
            kind, _, _, recs = parse(200, open(p, encoding='utf-8').read())
            if kind not in ('ok', 'empty'):
                miss.append((t, dn))
                continue
            per[(t['railOprIsttCd'], t['선명'])][dn + ('_역' if recs else '_0건역')] += 1
            per[(t['railOprIsttCd'], t['선명'])][dn + '_행'] += len(recs)
            if recs and len(recs) % 100 == 0:
                per[(t['railOprIsttCd'], t['선명'])]['_100배수'] += 1      # 쪽 나눔으로 잘렸을 수 있는 응답(행 수가 100의 배수)
            for r in recs:
                cols.update(r.keys())
                rows.append(({'요청_기관': t['railOprIsttCd'], '요청_선': t['lnCd'], '요청_역': t['stinCd'], '요청_요일': day,
                              '선명': t['선명'], '역명': t['역명']}, r))
    rest = sorted(c for c in cols if c not in FIRST_COLS)
    head = ['요청_기관', '요청_선', '요청_역', '요청_요일', '선명', '역명'] + [c for c in FIRST_COLS if c in cols] + rest
    os.makedirs(OUTDIR, exist_ok=True)
    tmp = TABLE + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(head)
        for a, r in rows:
            w.writerow([a.get(c, '') if c in a else ('' if r.get(c) is None else mask(r.get(c))) for c in head])
    os.replace(tmp, TABLE)
    return len(rows), per, miss, head, no_sat


def main():
    global KEY
    pilot = '--pilot' in sys.argv
    t0 = datetime.now()
    log(f"=== 철도 시각표(KRIC subwayTimetable) {'시험 ' if pilot else ''}수집  {t0:%Y-%m-%d %H:%M} ===")
    targets = list(csv.DictReader(open(TARGETS, encoding='utf-8-sig')))
    if pilot:
        targets = [t for t in targets if t.get('시험') == '1'][:1]
    KEY = read_key()
    if not KEY:
        log("[멈춤] api key.txt에서 'train use info api key' 줄을 찾지 못했습니다.")
        write_memo()
        return 2
    log(f'철도 시각표 키 확인 ({len(KEY)}자), 대상 {len(targets)}역 × {len(DAYS)}요일, 호출 사이 {PAUSE}초, 하루 상한 {DAILY_MAX}번')
    os.makedirs(RAWDIR, exist_ok=True)
    groups = line_groups(targets)
    probe_ids = {id(t) for lst in groups.values() for t in probes(lst)}
    # 1단계: 모든 역의 평일, 휴일 + 노선마다 시험 역(맨 앞 및 가운데)의 토요일. 2단계: 시험 역에 토요일 행이 있는 노선만 나머지 역 토요일.
    todo = [(t, d, dn) for t in targets for d, dn in DAYS if (d != SAT or id(t) in probe_ids) and not have(raw_name(t, d))]
    n_have = sum(1 for t in targets for d, _ in DAYS if have(raw_name(t, d)))
    log(f'이미 받은 것 {n_have}건 → 이번에 부를 것 {len(todo)}건(평일, 휴일 전부 + 노선마다 시험 역 토요일) + 토요일 시각표가 있는 노선의 나머지 역 토요일')
    st = load_state()
    today = t0.strftime('%Y-%m-%d')
    n_ok = n_empty = n_err = streak = 0
    stop = None
    first_kinds, empties = [], []
    last_write = time.time()
    i, phase2 = 0, False
    while True:
        if i >= len(todo):
            if phase2:
                break
            phase2 = True
            more = [(t, SAT, '토요일') for lst in groups.values() if sat_state(lst) == 'yes'
                    for t in lst if id(t) not in probe_ids and not have(raw_name(t, SAT))]
            nos = [f"{lst[0]['선명']}({k[0]})" for k, lst in groups.items() if sat_state(lst) == 'no']
            unk = [f"{lst[0]['선명']}({k[0]})" for k, lst in groups.items() if sat_state(lst) is None]
            log(f"  토요일: 시험 역에 행이 있는 노선의 나머지 역 {len(more)}건을 이어서 부름"
                + (f", 토요일 시각표가 따로 없는 노선(시험 역 모두 0건: 나머지 역은 부르지 않음) {nos}" if nos else '')
                + (f", 시험 역을 못 받아 토요일을 아직 정하지 못한 노선 {unk}" if unk else ''))
            todo += more
            continue
        t, day, dn = todo[i]
        if st.get(today, 0) >= DAILY_MAX:
            stop = f'오늘 호출 상한 {DAILY_MAX}번에 닿음: 내일 다시 실행하면 이어서 받습니다'
            break
        params = {'format': 'json', 'railOprIsttCd': t['railOprIsttCd'], 'dayCd': day, 'lnCd': t['lnCd'], 'stinCd': t['stinCd']}
        tries = 0
        while True:
            if i or tries:
                time.sleep(PAUSE if not tries else RETRY_WAIT)
            status, body = get(params)
            tries += 1
            st[today] = st.get(today, 0) + 1
            save_state(st)
            kind, code, msg, recs = parse(status, body)
            if kind == 'error' and tries == 1 and (status is None or status in (429, 500, 502, 503, 504)):
                continue
            break
        name = f"{t['선명']} {t['역명']}({t['stinCd']}) {dn}"
        if kind in ('ok', 'empty'):
            p = raw_name(t, day)
            with open(p + '.tmp', 'w', encoding='utf-8') as f:
                f.write(mask(body))
            os.replace(p + '.tmp', p)
            streak = 0
            if kind == 'ok':
                n_ok += 1
            else:
                n_empty += 1
                empties.append(p)
                log(f'  0건: {name} (코드 {code}, {msg})')
        else:
            n_err += 1
            streak += 1
            with open(raw_name(t, day)[:-5] + '_오류.txt', 'w', encoding='utf-8') as f:
                f.write(mask(f'HTTP {status}\n{body}'))
            log(f'  [오류] {name}: HTTP {status}, 코드 {code}, {mask(msg)}')
        if pilot:
            try:
                j = json.loads(body)
                top = list(j.keys()) if isinstance(j, dict) else type(j).__name__
            except Exception:
                top = '(JSON 아님)'
            log(f'  시험 응답 모양 [{dn}]: HTTP {status}, 위 칸 {mask(top)}, 코드 {code}, 글 {mask(msg)}, 행 {len(recs)}')
            try:
                hd = find_key(json.loads(body), 'header')
                if isinstance(hd, dict):
                    log(f'     header: {mask(json.dumps(hd, ensure_ascii=False))[:300]}')
            except Exception:
                pass
            if recs:
                log(f'     행의 칸: {sorted(recs[0].keys())}')
                log(f'     첫 행: {mask(json.dumps(recs[0], ensure_ascii=False))}')
                log(f'     마지막 행: {mask(json.dumps(recs[-1], ensure_ascii=False))}')
                log(f"     dayNm 값: {dict(Counter(str(r.get('dayNm')) for r in recs))}")
        if kind == 'auth':
            stop = '키, 권한 오류: 키 줄 또는 승인 상태를 확인해 주세요(더 부르지 않음)'
            break
        if streak >= FAIL_STOP:
            stop = f'오류가 {FAIL_STOP}번 이어짐: 잠시 뒤(또는 내일) 다시 실행하면 이어서 받습니다'
            break
        first_kinds.append(kind)
        if len(first_kinds) == EMPTY_STOP and all(k == 'empty' for k in first_kinds):
            stop = f'처음 {EMPTY_STOP}번이 모두 0건: 요청 모양(요일 코드, 역 코드)을 확인해야 합니다'
            break
        if time.time() - last_write > 30 or i == len(todo) - 1:
            last_write = time.time()
            write_memo(f'(진행 {datetime.now():%H:%M}) {i + 1}/{len(todo)}' + ('' if phase2 else '(+토요일 나머지)')
                       + f', 행 있음 {n_ok}, 0건 {n_empty}, 오류 {n_err}, 오늘 호출 {st[today]}번')
            print(f'  ... {i + 1}/{len(todo)}  {name}', flush=True)
        i += 1
    if empties and (n_ok == 0 or (stop or '').startswith('처음')):
        # 행이 있는 응답이 하나도 없이 0건만 왔으면 요청이 틀렸을 수 있음: 다음 실행에서 다시 부르게 '받은 것'에서 뺌
        for p in empties:
            if os.path.exists(p):
                os.replace(p, p[:-5] + '_0건멈춤.txt')
        log(f'  0건 응답 {len(empties)}개는 받은 것으로 치지 않음(이름 끝 _0건멈춤.txt): 요청을 고친 뒤 다시 부름')
    log(f'이번 실행: 행 있음 {n_ok}, 0건 {n_empty}, 오류 {n_err}, 오늘 호출 {st.get(today, 0)}번, {(datetime.now() - t0).seconds // 60}분')
    if stop:
        log(f'[멈춤] {stop}')
    all_targets = list(csv.DictReader(open(TARGETS, encoding='utf-8-sig')))
    n, per, miss, head, no_sat = build_table(all_targets)
    log(f'한 표: {os.path.relpath(TABLE, BASE)}: {n:,}행, 칸 {head}')
    if no_sat:
        log(f'  토요일 시각표가 따로 없는 노선(시험 역 모두 0건): {no_sat}: 그 노선의 토요일은 휴일 시각표를 확인해 쓸 것')
    for (opr, ln), c in sorted(per.items()):
        log(f"  {ln}({opr}): " + ', '.join(f"{dn} {c[dn + '_역']}역 {c[dn + '_행']:,}행" + (f"(0건 {c[dn + '_0건역']}역)" if c[dn + '_0건역'] else '')
                                             for _, dn in DAYS))
    n100 = sum(c['_100배수'] for c in per.values())
    if n100:
        log(f'  [확인] 행 수가 100의 배수인 역, 요일 {n100}건: 응답이 쪽으로 잘렸는지 원본을 확인하세요')
    log(f'아직 못 받은 역, 요일 {len(miss)}건' + (': 다시 실행하면 그것만 부릅니다' if miss else ': 다 받았습니다'))
    write_memo()
    return 1 if stop else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        log(f'[멈춤] 뜻밖의 오류: {type(e).__name__}: {e}')
        write_memo()
        sys.exit(3)
