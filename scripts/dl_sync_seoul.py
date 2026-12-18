# -*- coding: utf-8 -*-
"""서울 열린데이터광장 파일 맞추기: 00_수집목록.csv에 있는 열린데이터광장 데이터셋마다 사이트 파일 목록을 읽어
로컬에 없는 파일을 받음.

받는 법: datafile.seoul.go.kr nio_download.do(POST infId, seq 및 infSeq), .part로 받아
  zip이면 Content-Length, 목차 및 CRC 검사를 통과해야 이름 확정. 4개씩 동시에.
목록: 데이터셋 페이지(F/1) HTML의 <span title="원래이름" onclick="downloadFile('seq')">, 크기(MB) 칸 및 infSeq 양식 값.
있는지: 폴더에 '원래이름' 또는 '<출처ID>_원래이름'이 있거나 00_수집목록.csv 파일명 칸에 있으면 있음으로 침.
저장 이름: 그 출처의 기존 파일이 '<출처ID>_'로 시작하면 같은 꼴, 아니면 원래 이름.
옵션: --dry(목록만), --only OA-x,OA-y, --skip OA-x, --since YYYYMM(파일 이름의 날짜가 이보다 앞이면 건너뜀)
기록: 04_실행파일_메모/결과메모/2단계_최적화/받기_맞추기_<YYYYMMDD>.txt, 받은 파일은 00_수집목록.csv에 한 줄씩.
이용 조건: 생활인구(KT) 자료는 '출처: 서울특별시·KT, 서울시 통신데이터', 원본 재배포 금지(수집목록 비고 칸을 그대로 이어 씀).
"""
import csv, html, io, os, re, sys, threading, time, urllib.parse, urllib.request, zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(BASE, '01_원천데이터')
LIST = os.path.join(RAW, '00_수집목록.csv')
LOGF = os.path.join(BASE, '04_실행파일_메모', '결과메모', '2단계_최적화', f'받기_맞추기_{date.today():%Y%m%d}.txt')
URL = 'https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false'
UA = {'User-Agent': 'Mozilla/5.0'}
DRY = '--dry' in sys.argv
LOCK = threading.Lock()
INFSEQ_OK = {}   # 데이터셋별로 실제로 받아진 infSeq


def opt(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else default


def log(s):
    line = f'{datetime.now():%H:%M:%S} {s}'
    with LOCK:
        print(line, flush=True)
        os.makedirs(os.path.dirname(LOGF), exist_ok=True)
        with open(LOGF, 'a', encoding='utf-8') as f:
            f.write(line + '\n')


def read_list():
    rows = list(csv.DictReader(io.StringIO(open(LIST, 'rb').read().decode('utf-8-sig'))))
    ds = defaultdict(lambda: {'folders': Counter(), 'names': [], 'meta': None})
    for r in rows:
        u = r.get('출처URL') or ''
        m = re.search(r'data\.seoul\.go\.kr/dataList/(OA-\d+)', u)
        if not m:
            continue
        sid = m.group(1)
        d = ds[sid]
        d['folders'][r['폴더']] += 1
        d['names'].append(r['파일명'])
        if d['meta'] is None:
            d['meta'] = (r.get('데이터명', ''), r.get('비고', ''))
    have_names = {r['파일명'] for r in rows}
    return ds, have_names


def safe_name(name):
    """사이트에서 읽은 파일 이름(페이지 제목)을 저장 이름으로: 폴더 부분은 떼고, '..', ':', 절대 경로 또는 빈 이름이면 None"""
    if not name or ':' in name or '..' in name or os.path.isabs(name):
        return None
    return os.path.basename(name.replace('\\', '/')) or None


def site_files(sid):
    t = urllib.request.urlopen(urllib.request.Request(f'https://data.seoul.go.kr/dataList/{sid}/F/1/datasetView.do', headers=UA),
                               timeout=60).read().decode('utf-8', errors='replace')
    seqs = re.findall(r'name="infSeq"\s+value="(\d+)"', t)
    infseq = seqs[0] if seqs else '1'
    out, seen = [], set()
    for m in re.finditer(r'<tr id="fileTr_\d+">(.*?)</tr>', t, re.S):
        row = m.group(1)
        s = re.search(r'<span title="([^"]+)" onclick="javascript:downloadFile\(\'([^\']+)\'\);', row)
        if not s:
            continue
        name, seq = html.unescape(s.group(1)).strip(), s.group(2)
        safe = safe_name(name)
        if safe is None:
            log(f'[주의] {sid} 파일 이름이 이상해 건너뜀: {name[:80]!r}')
            continue
        name = safe
        if (name, seq) in seen:
            continue
        seen.add((name, seq))
        tds = re.findall(r'<td>([^<]*)</td>', row)
        mb = None
        for x in tds:
            if re.fullmatch(r'[\d.,]+', x.strip() or 'x'):
                try:
                    mb = float(x.replace(',', ''))
                except ValueError:
                    pass
        out.append((name, seq, mb))
    return out, infseq


def date_key(name):
    """파일 이름의 기간 표기(20261130, 202607, 2026.11.23-11.29 및 2017_상반기 등)를 하나의 키로"""
    m = re.search(r'20\d{2}(?:[._-]?\d{2}(?:[._-]?\d{2})?(?:-\d{2}\.\d{2})?|_[상하]반기)?', name)
    return m.group(0) if m else None


def name_date(name):
    m = re.search(r'(20\d{2})[._-]?(\d{2})', name)
    return (m.group(1) + m.group(2)) if m else None


def zip_ok(path, full=False):
    try:
        with zipfile.ZipFile(path) as z:
            return (z.testzip() is None) if full else True
    except Exception:
        return False


MIN_FREE = float(os.environ.get('MIN_FREE_GB', '40')) * 1e9   # 디스크 여유가 이보다 적으면 더 받지 않음


def fetch(job):
    sid, seq, infseq, folder, save, orig, mb = job
    if safe_name(save) != save:                 # 저장 경로가 받을 폴더 밖을 가리키지 않게
        return (job, '저장 이름이 이상해 건너뜀', 0)
    import shutil
    if shutil.disk_usage(RAW).free - (mb or 0) * 1e6 < MIN_FREE:
        return (job, f'디스크 여유 {MIN_FREE / 1e9:.0f}GB 아래라 건너뜀', 0)
    path = os.path.join(RAW, folder, save)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ref = f'https://data.seoul.go.kr/dataList/{sid}/F/1/datasetView.do'
    tmp = path + '.part'
    is_zip = orig.lower().endswith('.zip')
    err = ''
    # 페이지에서 읽은 infSeq가 틀린 데이터셋이 많음(OA-12912, 14991 및 21217~20은 3, 22784, 22850 및 12033은 1): 안내 HTML이 오면 다음 값으로
    cands = [x for x in dict.fromkeys([INFSEQ_OK.get(sid), infseq, '3', '1', '2', '4']) if x]
    ci = 0
    data = urllib.parse.urlencode({'infId': sid, 'seqNo': '', 'seq': seq, 'infSeq': cands[0]}).encode()
    for attempt in range(3 + len(cands)):
        try:
            req = urllib.request.Request(URL, data=data, headers=dict(UA, Referer=ref))
            n = 0
            with urllib.request.urlopen(req, timeout=600) as r, open(tmp, 'wb') as f:
                clen = r.headers.get('Content-Length')
                head = r.read(4)
                f.write(head); n = len(head)
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b); n += len(b)
            if n < 200 or (is_zip and head != b'PK\x03\x04'):
                with open(tmp, 'rb') as fh:
                    peek = fh.read(80)
                os.remove(tmp)
                ci += 1
                if ci < len(cands):
                    data = urllib.parse.urlencode({'infId': sid, 'seqNo': '', 'seq': seq, 'infSeq': cands[ci]}).encode()
                    continue
                return (job, f'받은 것이 파일 아님(크기 {n}, 앞부분 {peek[:60]!r})', n)
            with LOCK:
                INFSEQ_OK[sid] = cands[ci]
            if clen and clen.isdigit() and int(clen) != n:
                raise IOError(f'잘림: {n}/{clen}바이트')
            if is_zip and not zip_ok(tmp, full=True):
                raise IOError(f'zip 검사 실패({n}바이트)')
            os.replace(tmp, path)
            return (job, 'ok', n)
        except Exception as e:
            err = f'{type(e).__name__}: {str(e)[:120]}'
            time.sleep(5 * (attempt + 1))
    if os.path.exists(tmp):
        os.remove(tmp)
    return (job, '실패 ' + err, 0)


def add_to_list(done, metas):
    if not done:
        return 0
    raw = open(LIST, 'rb').read()
    nl = '\r\n' if b'\r\n' in raw[:4000] else '\n'
    have = {r[1] for r in csv.reader(io.StringIO(raw.decode('utf-8-sig'))) if len(r) > 1}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator=nl)
    k = 0
    for (sid, seq, infseq, folder, save, orig, mb), size in done:
        if save in have:
            continue
        nm, note = metas.get(sid) or ('', '')
        nd = name_date(orig) or ''
        w.writerow([folder, save, f'{size / 1e6:.2f}', f'{date.today():%Y-%m-%d}', sid, nm, nd, note,
                    f'https://data.seoul.go.kr/dataList/{sid}/F/1/datasetView.do'])
        k += 1
    if k:
        with open(LIST, 'ab') as f:
            if not raw.endswith(b'\n'):
                f.write(nl.encode())
            f.write(buf.getvalue().encode('utf-8'))
    return k


def main():
    ds, have_names = read_list()
    only = set(opt('--only').split(',')) if opt('--only') else None
    skip = set(opt('--skip').split(',')) if opt('--skip') else set()
    since = opt('--since')
    log(f'=== 열린데이터광장 맞추기{" (목록만)" if DRY else ""}: 데이터셋 {len(ds)}개{f" [{sorted(only)}만]" if only else ""}'
        f'{f", {since}부터" if since else ""} ===')
    J, metas = [], {}
    for sid, d in sorted(ds.items()):
        if (only and sid not in only) or sid in skip:
            continue
        folder = d['folders'].most_common(1)[0][0]
        metas[sid] = d['meta']
        prefixed = sum(1 for n in d['names'] if n.startswith(sid + '_')) * 2 >= len(d['names'])
        try:
            files, infseq = site_files(sid)
        except Exception as e:
            log(f'[주의] {sid} 목록 못 읽음: {type(e).__name__}: {e}')
            continue
        present = set()
        for r_, _, fs in os.walk(os.path.join(RAW, folder)):
            present.update(fs)
        mine = [x for x in present | set(d['names']) if x.startswith(sid + '_') or sid in x]
        keys = {date_key(x) for x in mine} - {None}
        todo = []
        for name, seq, mb in files:
            cands = {name, f'{sid}_{name}'}
            if cands & (present | have_names):
                continue
            k = date_key(name)
            if k and k in keys and not re.search(r'(?i)\.z\d\d$', name):
                continue
            nd = name_date(name)
            if since and nd and nd < since:
                continue
            save = f'{sid}_{name}' if prefixed else name
            todo.append((sid, seq, infseq, folder, save, name, mb))
        tot = sum(j[6] or 0 for j in todo)
        log(f'{sid} → {folder}: 사이트 {len(files)}개, 없는 것 {len(todo)}개, 약 {tot:,.0f}MB (infSeq {infseq})')
        for j in todo[:3]:
            log(f'    예: {j[5]}')
        J += todo
    J.sort(key=lambda j: (name_date(j[5]) or '000000'), reverse=True)   # 최근 것부터(공간이 모자라면 옛것이 빠짐)
    log(f'받을 것 모두 {len(J)}개, 약 {sum(j[6] or 0 for j in J) / 1e3:,.1f}GB')
    if DRY or not J:
        return 0
    t0 = time.time(); done, fails = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for job, st, n in ex.map(fetch, J):
            if st == 'ok':
                log(f'받음 {job[4]} ({n / 1e6:.1f}MB) → {job[3]}')
                done.append((job, n))
                if len(done) % 20 == 0:
                    add_to_list(done[-20:], metas)
            else:
                log(f'[주의] {job[4]}: {st}')
                fails.append(job)
    k = add_to_list(done[len(done) // 20 * 20:], metas)
    log(f'끝: 받음 {len(done)}/{len(J)}개, 실패 {len(fails)}개, 합계 {sum(n for _, n in done) / 1e9:.2f}GB, '
        f'{(time.time() - t0) / 60:.1f}분')
    return 0 if not fails else 1


if __name__ == '__main__':
    sys.exit(main())
