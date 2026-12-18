# -*- coding: utf-8 -*-
"""반딧불이버스(반딧불이01) 노선 정보 및 밤 위치 기록기 (2단계 반딧불이 연계용)

- 켜자마자: 노선 검색(getBusRouteList) → 노선 정보(getRouteInfo) → 정류소 목록(getStaionByRoute)을 받아 저장
- 그다음 밤 23:00 ~ 다음 날 05:40, 2분마다 노선 위치(getBusPosByRouteSt)를 기록하고 05:40 이후 스스로 끝남
  - N버스 기록기(nbus_logger)가 쓰는 getBusPosByRtid 및 getArrInfoByRouteAll과 다른 기능이라
    하루 호출 한도(기능별 1,000회)가 겹치지 않음. 이 기록기는 기능별 하루 400회에서 멈춤
- 저장: 01_원천데이터/실시간_반딧불이로그/노선정보_<YYYYMMDD>/ (노선 및 정류소)
        01_원천데이터/실시간_반딧불이로그/<YYYYMMDD>_밤/ (위치 CSV + 응답 원문 jsonl.gz + 기록_로그.txt)
- 키는 화면 및 파일에 남기지 않음
옵션: --lookup  노선 정보만 받고 끝냄
"""
import csv, gzip, json, os, re, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timedelta, time as dtime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTROOT = os.path.join(BASE, '01_원천데이터', '실시간_반딧불이로그')
KEYFILE = os.path.join(BASE, 'api key.txt')
COUNTS = os.path.join(OUTROOT, '_호출수.json')
CAP = 400
QUERIES = ['반딧불이01', '반딧불이', '반딧불']
WS = 'http://ws.bus.go.kr/api/rest/'
U_LIST = WS + 'busRouteInfo/getBusRouteList?serviceKey={k}&strSrch={q}&resultType=json'
U_INFO = WS + 'busRouteInfo/getRouteInfo?serviceKey={k}&busRouteId={r}&resultType=json'
U_STA = WS + 'busRouteInfo/getStaionByRoute?serviceKey={k}&busRouteId={r}&resultType=json'
U_POS = WS + 'buspos/getBusPosByRouteSt?serviceKey={k}&busRouteId={r}&startOrd={a}&endOrd={b}&resultType=json'
STEP = timedelta(minutes=2)
START_T, END_T = dtime(23, 0), dtime(5, 40)
POS_COLS = ['t', 'route', 'busRouteId', 'vehId', 'plainNo', 'sectOrd', 'sectDist', 'fullSectDist', 'stopFlag',
            'sectionId', 'lastStnId', 'nextStId', 'dataTm', 'gpsX', 'gpsY', 'isrunyn', 'islastyn', 'isFullFlag',
            'congetion', 'busType', 'rtDist', 'trnstnid', 'lastStTm', 'nextStTm']
KEY = None
LOGFILE = None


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
    d = c.setdefault(date.today().isoformat(), {})
    d[op] = d.get(op, 0) + n
    try:
        json.dump(c, open(COUNTS, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    except OSError:
        pass


def used(op):
    return counts().get(date.today().isoformat(), {}).get(op, 0)


def api(op, url):
    """(headerCd, headerMsg, items, raw): raw는 키를 가린 응답 원문"""
    if used(op) >= CAP:
        return 'CAP', f'오늘 {op} {CAP}회에 닿아 더 부르지 않음', [], ''
    code, body = call(url)
    add_count(op)
    raw = mask(body)
    try:
        j = json.loads(body)
    except Exception:
        return f'HTTP{code}', raw[:160].replace('\n', ' '), [], raw
    h = j.get('msgHeader') or {}
    items = (j.get('msgBody') or {}).get('itemList') or []
    if isinstance(items, dict):
        items = [items]
    return str(h.get('headerCd')), str(h.get('headerMsg')), items, raw


def save_rows(path, rows, cols=None):
    if not rows:
        return
    cols = cols or list(dict.fromkeys(k for r in rows for k in r))
    new = not os.path.exists(path)
    with open(path, 'a', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        if new:
            w.writeheader()
        w.writerows(rows)


def lookup():
    global LOGFILE
    folder = os.path.join(OUTROOT, f'노선정보_{date.today():%Y%m%d}')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    log('=== 반딧불이 노선 정보 받기 ===')
    found, raws = {}, []
    for q in QUERIES:
        hc, hm, items, raw = api('list', U_LIST.format(k=KEY, q=urllib.parse.quote(q)))
        raws.append(raw)
        log(f'노선 검색 "{q}": 결과 {hc} {hm}, {len(items)}건')
        for it in items:
            if '반딧불' in str(it.get('busRouteNm', '')):
                found[str(it.get('busRouteId'))] = it
        if found:
            break
    with open(os.path.join(folder, '노선검색_원문.json'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(raws))
    if not found:
        log('[주의] 반딧불이 노선을 찾지 못함 → 노선검색_원문.json 확인 필요')
        return []
    routes = []
    for rid, it in found.items():
        hc, hm, info, raw = api('info', U_INFO.format(k=KEY, r=rid))
        with open(os.path.join(folder, f'노선정보_{rid}.json'), 'w', encoding='utf-8') as f:
            f.write(raw)
        hc2, hm2, sta, raw2 = api('sta', U_STA.format(k=KEY, r=rid))
        with open(os.path.join(folder, f'정류소_{rid}.json'), 'w', encoding='utf-8') as f:
            f.write(raw2)
        sp = os.path.join(folder, f'정류소_{rid}.csv')
        if os.path.exists(sp):
            os.replace(sp, sp + '.old')                   # 같은 날 다시 켜면 덧붙지 않고 새로 씀(앞 목록은 .old로 남김)
        save_rows(sp, sta)
        nm = it.get('busRouteNm')
        log(f'노선 {nm} ({rid}): 정류소 {len(sta)}곳 [{hc2} {hm2}], 첫차 {it.get("firstBusTm")}, 막차 {it.get("lastBusTm")}'
            f', 배차 {it.get("term")}분, {it.get("stStationNm")} ↔ {it.get("edStationNm")}, {it.get("corpNm")}')
        if sta:
            names = [f'{s.get("seq")}:{s.get("stationNm")}' for s in sta]
            log('  처음 ' + ', '.join(names[:3]) + ' … 끝 ' + ', '.join(names[-2:]))
        routes.append({'name': nm, 'id': rid, 'n_sta': len(sta), 'item': it})
    json.dump(routes, open(os.path.join(folder, '노선요약.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f'저장: {os.path.relpath(folder, BASE)}')
    return routes


def night_of(now):
    return now.date() - timedelta(days=1) if now.time() < END_T else now.date()


def sleep_until(t):
    while True:
        left = (t - datetime.now()).total_seconds()
        if left <= 0:
            return
        time.sleep(min(30, left))


def night(routes):
    global LOGFILE
    nd = night_of(datetime.now())
    t0, t1 = datetime.combine(nd, START_T), datetime.combine(nd + timedelta(days=1), END_T)
    folder = os.path.join(OUTROOT, f'{nd:%Y%m%d}_밤')
    os.makedirs(folder, exist_ok=True)
    LOGFILE = os.path.join(folder, '기록_로그.txt')
    ticks, t = [], t0
    while t <= t1:
        if t >= datetime.now() - STEP:
            ticks.append(t)
        t += STEP
    log(f'=== 반딧불이 밤 위치 기록: {t0:%m/%d %H:%M} ~ {t1:%m/%d %H:%M}, 2분 간격 {len(ticks)}회, 노선 '
        + ', '.join(f'{r["name"]}({r["n_sta"]}곳)' for r in routes) + ' ===')
    if datetime.now() < t0:
        log(f'{t0:%H:%M}까지 기다립니다. 이 창은 그대로 두세요.')
    keep_awake(True)
    stat = {'ok': 0, 'nodata': 0, 'err': 0, 'veh': 0}
    raw_path = os.path.join(folder, '위치_원문.jsonl.gz')
    try:
        for i, tk in enumerate(ticks):
            sleep_until(tk)
            for r in routes:
                b = max(int(r['n_sta']), 1)
                hc, hm, items, raw = api('pos', U_POS.format(k=KEY, r=r['id'], a=1, b=b))
                if hc == 'CAP':
                    log(hm)
                    return stat
                ts = datetime.now().isoformat(timespec='seconds')
                with gzip.open(raw_path, 'at', encoding='utf-8') as f:
                    f.write(json.dumps({'t': ts, 'route': r['name'], 'id': r['id'], 'hc': hc, 'body': raw},
                                       ensure_ascii=False) + '\n')
                if hc == '0':
                    stat['ok'] += 1
                    stat['veh'] += len(items)
                    rows = [dict({'t': ts, 'route': r['name'], 'busRouteId': r['id']}, **it) for it in items]
                    save_rows(os.path.join(folder, '반딧불이_위치.csv'), rows, POS_COLS)
                elif hc == '4':
                    stat['nodata'] += 1
                else:
                    stat['err'] += 1
                    log(f'[응답 {hc}] {hm}')
                    if 'LIMITED' in str(hm) or 'LIMITED' in raw:
                        log('하루 호출 한도에 닿아 멈춥니다.')
                        return stat
            if i % 15 == 0 or i == len(ticks) - 1:
                log(f'{i + 1}/{len(ticks)}회, 정상 {stat["ok"]}, 운행 없음 {stat["nodata"]}, 오류 {stat["err"]}'
                    f', 누적 차량 관측 {stat["veh"]}')
    finally:
        keep_awake(False)
    return stat


def main():
    global KEY
    os.makedirs(OUTROOT, exist_ok=True)
    if not os.path.exists(KEYFILE):
        print('api key.txt 파일이 없습니다.')
        return 1
    KEY = read_key()
    if not KEY:
        print('api key.txt 에서 공공데이터포털 키를 찾지 못했습니다.')
        return 1
    routes = lookup()
    if not routes:
        return 2
    if '--lookup' in sys.argv:
        log('노선 정보만 받고 끝냅니다(--lookup).')
        return 0
    stat = night(routes)
    log(f'끝: {stat}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log('Ctrl+C로 멈춤(그때까지 기록은 저장됨).')
        sys.exit(0)
