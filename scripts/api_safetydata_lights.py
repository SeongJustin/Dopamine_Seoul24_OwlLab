# -*- coding: utf-8 -*-
"""행정안전부 공통POI_보안등(재난안전데이터 공유플랫폼 오픈API DSSP-IF-00083): 전국 자료를 쪽마다 받아 서울(시도 코드 11) 행만 저장
 서울 자치구별 보안등 표준데이터는 동대문구 파일이 없고, 강남, 마포는 좌표가 없고, 성동, 서대문, 도봉은 행이 적어서 정책 2(안심 귀갓길 정류소)의 보안등 층을 이 자료로 채움.
 키: 프로젝트 맨 위 'safetydata key.txt'(키 한 줄)가 있으면 그것을, 없으면 'api key.txt'에서 재난안전, safetydata, 보안등, 공통POI, 행정안전부 또는 safe map이 든 줄의 마지막 긴 토큰.
     키는 화면, 로그 및 파일에 남기지 않음(출력하는 글은 모두 키를 *** 로 가린 뒤 찍음). 시스템 Python 표준 라이브러리만 씀(설치 없음).
 사용:
   python scripts/api_safetydata_lights.py --test                 # 1쪽 10행: 전체 행 수, 응답 모양, 열 이름 및 첫 행 하나(공공 자료)만 보여 줌
   python scripts/api_safetydata_lights.py --rows 1000 [--sleep 0.3] [--max-pages N] [--start-page K]
 출력: 01_원천데이터/안전_야간/보안등_공통POI/공통POI_보안등_서울_<시작일>.csv(서울 행, 받은 열 그대로) 및 _진행.json(이어받기용: 다 받은 쪽, 전체 수, 서울 행 수)
 끊긴 뒤 같은 명령을 다시 실행하면 _진행.json의 다음 쪽부터 이어 받음. 오류 코드(트래픽 한도 등)를 받으면 멈추고 진행을 저장함.
"""
import argparse, csv, json, math, os, re, sys, time
import urllib.error, urllib.parse, urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYFILE = os.path.join(BASE, 'api key.txt')
KEYFILE2 = os.path.join(BASE, 'safetydata key.txt')
URL = 'https://www.safetydata.go.kr/V2/api/DSSP-IF-00083'
OUT = os.path.join(BASE, '01_원천데이터', '안전_야간', '보안등_공통POI')
LABELS_SAFEMAP = ('safe map', 'safemap', 'safe_map', 'safe-map')   # 생활안전지도(safemap) 키 줄: safetydata에는 등록 안 된 키(결과 코드 30)
LABELS_MAIN = ('security light', 'security_light', 'securitylight', 'safetydata', 'safety', '재난안전', '재난', '보안등', '공통poi', 'poi', 'dssp', '안전데이터', '행정안전부', '행안부')
LABELS = LABELS_MAIN + LABELS_SAFEMAP     # 이름 낱말 전부: 이름 줄 다음 줄에서 키를 찾을 때 이름이 든 줄은 건너뜀
# read_key: LABELS_MAIN 낱말이 든 줄을 파일 앞에서부터 보고 처음 키가 나온 줄을 씀(낱말 순서는 상관없음).
# LABELS_MAIN 줄에서 키를 못 찾을 때만 safe map 줄을 같은 방법으로 봄
KEY = None


def say(s):
    s = str(s)
    if KEY:
        s = s.replace(KEY, '***').replace(urllib.parse.quote(KEY, safe=''), '***')
    print(s, flush=True)


def read_key():
    if os.path.exists(KEYFILE2):
        raw = open(KEYFILE2, 'rb').read()
        for enc in ('utf-8-sig', 'cp949'):
            try:
                t = raw.decode(enc).strip()
                break
            except UnicodeDecodeError:
                continue
        toks = re.findall(r'[A-Za-z0-9%+/=_\-]{12,}', t)
        return (toks[-1] if toks else None), 'safetydata key.txt'
    if not os.path.exists(KEYFILE):
        return None, None
    raw = open(KEYFILE, 'rb').read()
    txt = ''
    encs = ('utf-16',) if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else ('utf-8-sig', 'cp949')
    for enc in encs:
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    lines = txt.splitlines()
    tok_re = r'[A-Za-z0-9%+/=_\-.]{8,}'
    hits = []
    for group, note in ((LABELS_MAIN, ''), (LABELS_SAFEMAP, ': safe map 줄(safetydata 등록 키가 아닐 수 있음)')):
        for i, line in enumerate(lines):
            low = line.lower()
            if any(w in low for w in group):
                toks = re.findall(tok_re, line)
                hits.append((i + 1, len(toks[-1]) if toks else 0))
                if toks:
                    return toks[-1], f'api key.txt({i + 1}번째 줄{note})'
                for k in range(i + 1, min(i + 3, len(lines))):          # 이름 줄 다음 줄에 키만 있는 경우
                    toks = re.findall(tok_re, lines[k])
                    if toks and not any(w in lines[k].lower() for w in LABELS):
                        return toks[-1], f'api key.txt({k + 1}번째 줄, {i + 1}번째 줄 이름 다음{note})'
    # 진단(내용은 찍지 않음): 줄 수, 인코딩 및 이름이 든 줄 번호와 그 줄 토큰 길이만
    say(f'[진단] api key.txt: {len(raw)}바이트, 인코딩 {encs}, 줄 {len(lines)}개, 이름(재난안전, safetydata, 보안등 …)이 든 줄 {hits or "없음"}')
    return None, 'api key.txt'


def call(page, rows, timeout=60):
    k = KEY if '%' in KEY else urllib.parse.quote(KEY, safe='')
    q = f'serviceKey={k}&pageNo={page}&numOfRows={rows}&returnType=json'
    req = urllib.request.Request(URL + '?' + q, headers={'User-Agent': 'Mozilla/5.0 (data collection script)'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        b = r.read()
    t = b.decode('utf-8', errors='replace')
    try:
        return json.loads(t), t
    except json.JSONDecodeError:
        return None, t


def find_items(j):
    """응답 모양을 몰라도 행 목록(dict의 list)과 전체 수를 찾음"""
    items, total, code, msg = None, None, None, None

    def walk(x):
        nonlocal items, total, code, msg
        if isinstance(x, dict):
            for kk, v in x.items():
                kl = kk.lower()
                if kl in ('totalcount', 'total_count', 'totcnt') and total is None:
                    try:
                        total = int(v)
                    except (TypeError, ValueError):
                        pass
                if kl in ('resultcode', 'result_code', 'code') and code is None and isinstance(v, (str, int)):
                    code = str(v)
                if kl in ('resultmsg', 'result_msg', 'message', 'msg') and msg is None and isinstance(v, str):
                    msg = v
                if isinstance(v, list) and v and isinstance(v[0], dict) and items is None:
                    items = v
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(j)
    return items, total, code, msg


def shape(x, d=0):
    if d > 3:
        return '…'
    if isinstance(x, dict):
        return '{' + ', '.join(f'{k}: {shape(v, d + 1)}' for k, v in list(x.items())[:12]) + '}'
    if isinstance(x, list):
        return f'[{len(x)}개 ' + (shape(x[0], d + 1) if x else '') + ']'
    return type(x).__name__


def main():
    global KEY
    ap = argparse.ArgumentParser()
    ap.add_argument('--test', action='store_true')
    ap.add_argument('--rows', type=int, default=1000)
    ap.add_argument('--sleep', type=float, default=0.3)
    ap.add_argument('--max-pages', type=int, default=0)
    ap.add_argument('--start-page', type=int, default=0)
    a = ap.parse_args()
    KEY, src = read_key()
    if not KEY:
        say(f'키를 찾지 못했습니다({src or "키 파일 없음"}). 프로젝트 맨 위에 "safetydata key.txt"(키 한 줄)를 두거나, '
            '"api key.txt"에 "재난안전데이터: <키>" 줄을 넣어 주세요.')
        return 2
    say(f'키: {src}에서 읽음(길이 {len(KEY)}자, 값은 찍지 않음)')
    if a.test:
        try:
            j, t = call(1, 10)
        except urllib.error.HTTPError as e:
            say(f'HTTP 오류 {e.code} {e.reason}'); return 1
        except Exception as e:
            say(f'연결 오류 {type(e).__name__}: {e}'); return 1
        if j is None:
            say('JSON이 아님. 앞 300자: ' + t[:300]); return 1
        items, total, code, msg = find_items(j)
        say(f'응답 모양: {shape(j)}')
        say(f'결과 코드 {code}, 메시지 {msg}, 전체 행 {total}, 이번 행 {len(items) if items else 0}')
        if items:
            say('열: ' + ', '.join(items[0].keys()))
            say('첫 행: ' + json.dumps(items[0], ensure_ascii=False)[:600])
        return 0
    os.makedirs(OUT, exist_ok=True)
    prog_p = os.path.join(OUT, '_진행.json')
    prog = json.load(open(prog_p, encoding='utf-8')) if os.path.exists(prog_p) else {}
    if prog and prog.get('rows') != a.rows:
        say(f'이어받기 쪽 크기가 다름(전에 {prog.get("rows")}, 지금 {a.rows}): 같은 --rows로 다시 실행해 주세요'); return 2
    start_day = prog.get('start_day') or time.strftime('%Y%m%d')
    out_p = os.path.join(OUT, f'공통POI_보안등_서울_{start_day}.csv')
    page = a.start_page or (int(prog.get('done_page', 0)) + 1)
    total = prog.get('total'); n_seoul = int(prog.get('seoul_rows', 0)); n_all = int(prog.get('all_rows', 0))
    fields = prog.get('fields')
    by_ctpv = prog.get('by_ctpv', {})
    t0 = time.time(); calls = 0; fails = 0
    say(f'시작 {time.strftime("%H:%M:%S")}, {page}쪽부터, 쪽마다 {a.rows}행, 저장 {out_p}')
    while True:
        if total is not None and (page - 1) * a.rows >= total:
            break
        if a.max_pages and calls >= a.max_pages:
            say(f'--max-pages {a.max_pages}쪽 받고 멈춤'); break
        try:
            j, t = call(page, a.rows)
        except urllib.error.HTTPError as e:
            fails += 1; say(f'{page}쪽 HTTP 오류 {e.code} {e.reason} (연속 {fails})')
            if fails >= 5:
                break
            time.sleep(10 * fails); continue
        except Exception as e:
            fails += 1; say(f'{page}쪽 연결 오류 {type(e).__name__}: {e} (연속 {fails})')
            if fails >= 5:
                break
            time.sleep(10 * fails); continue
        calls += 1
        if j is None:
            fails += 1; say(f'{page}쪽 JSON 아님(연속 {fails}): ' + t[:200])
            if fails >= 5:
                break
            time.sleep(10 * fails); continue
        items, tot, code, msg = find_items(j)
        if total is None and tot is not None:
            total = tot
            say(f'전체 행 {total:,} → {math.ceil(total / a.rows):,}쪽')
        if not items:
            if code and code not in ('00', '0', '200', 'INFO-000', 'NORMAL_SERVICE'):
                say(f'{page}쪽 결과 코드 {code}, {msg}: 멈추고 진행 저장(트래픽 한도면 내일 같은 명령으로 이어 받음)')
                break
            say(f'{page}쪽 행 없음(코드 {code}, {msg}): 끝으로 봄'); break
        fails = 0
        if fields is None:
            fields = list(items[0].keys())
        seoul = []
        for it in items:
            c = str(it.get('STDG_CTPV_CD', '') or '')
            by_ctpv[c] = by_ctpv.get(c, 0) + 1
            if c == '11' or str(it.get('ADDR', '') or '').startswith('서울') or str(it.get('ROAD_NM_ADDR', '') or '').startswith('서울'):
                seoul.append(it)
        new_file = not os.path.exists(out_p)
        with open(out_p, 'a', encoding='utf-8-sig' if new_file else 'utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
            if new_file:
                w.writeheader()
            for it in seoul:
                w.writerow({k: it.get(k, '') for k in fields})
        n_seoul += len(seoul); n_all += len(items)
        prog = {'rows': a.rows, 'done_page': page, 'total': total, 'all_rows': n_all, 'seoul_rows': n_seoul, 'fields': fields,
                'by_ctpv': by_ctpv, 'start_day': start_day, 'updated': time.strftime('%Y-%m-%d %H:%M:%S'), 'out': os.path.basename(out_p)}
        open(prog_p + '.tmp', 'w', encoding='utf-8').write(json.dumps(prog, ensure_ascii=False, indent=1))
        os.replace(prog_p + '.tmp', prog_p)
        if page % 50 == 0 or len(items) < a.rows:
            say(f'{time.strftime("%H:%M:%S")} {page}쪽, 받은 행 {n_all:,}/{total if total is not None else "?"}, 서울 {n_seoul:,}, {time.time() - t0:.0f}s')
        if len(items) < a.rows:
            break
        page += 1
        time.sleep(a.sleep)
    say(f'끝 {time.strftime("%H:%M:%S")}, 받은 행 {n_all:,}, 서울 {n_seoul:,}, 시도 코드별 {dict(sorted(by_ctpv.items()))}, 진행 {prog_p}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
