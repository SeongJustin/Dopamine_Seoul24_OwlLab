# -*- coding: utf-8 -*-
"""올빼미랩 시연 서버 공통 부분: server.py(FastAPI + uvicorn)와 server_std.py(표준 라이브러리)가 같이 씀.
HTTP 틀을 모르는 Api.handle(Req) 하나가 /api/* 와 /data/api.json 을 답하고, 정적 파일은 static_resolve()가 serve.py와 같은 규칙으로 고름.
분석 질의(익명 기록 집계, 미리 계산한 결과 CSV)는 DuckDB가 있으면 DuckDB로, 없으면 파이썬으로 같은 셈을 함."""
import argparse, base64, bisect, csv, gzip, hashlib, hmac, http.cookies, importlib.util, ipaddress, json, math, mimetypes, os, posixpath
import random, re, secrets, socket, sqlite3, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
# 폴더 배치 둘: 이 저장소(server/ 옆에 docs/app/, scripts/)와 작업 폴더(03_결과물/3단계_서버 옆에 3단계_막차계산기)
if os.path.isfile(os.path.join(HERE, '..', 'docs', 'app', 'serve.py')):
    PROJ = os.path.abspath(os.path.join(HERE, '..'))
    APP = os.path.join(PROJ, 'docs', 'app')
else:
    PROJ = os.path.abspath(os.path.join(HERE, '..', '..'))
    APP = os.path.join(PROJ, '03_결과물', '3단계_막차계산기')
SCRIPTS = os.path.join(PROJ, 'scripts')
# 밤 기록, 평가 입력, 미리 계산한 결과(원자료와 가공 자료라 저장소에는 없음: 있을 때만 씀)
NIGHTS = os.path.join(PROJ, '01_원천데이터', '실시간_N버스로그')
OPT2_DATA = os.path.join(PROJ, '02_가공데이터', '2단계_최적화_운행일')
OPT2_RES = os.path.join(PROJ, '04_실행파일_메모', '결과메모', '2단계_최적화_운행일')
EVAL_PY = os.environ.get('OWL_EVAL_PY') or sys.executable                  # 재평가(stress_eval.py)를 돌릴 Python
MAX_BODY = 8192


def _load(name, path):
    old = sys.dont_write_bytecode
    sys.dont_write_bytecode = True        # 웹 앱 폴더에 __pycache__를 만들지 않음(.pyc 안에 이 컴퓨터의 절대 경로가 들어감)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    finally:
        sys.dont_write_bytecode = old


APPSERVE = _load('owl_appserve', os.path.join(APP, 'serve.py'))          # 정적 파일 규칙(MIME, .gz, Range, CSP, Host)
NB = _load('owl_nbus_logger', os.path.join(SCRIPTS, 'nbus_logger.py'))   # N버스 노선, 서울시 버스 API 주소, read_key


# ---------------- 공통 ----------------
class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


_SECRETS = set()


def mask(s):
    s = str(s)
    for k in _SECRETS:
        s = s.replace(k, '***').replace(urllib.parse.quote(k, safe=''), '***')
    return s


def say(*a):
    print(mask(' '.join(str(x) for x in a)), flush=True)


def now():
    return datetime.now()          # 이 컴퓨터 시각(KST)


def iso(t):
    return t.isoformat(timespec='seconds') if t else None


def fnum(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float('inf') else None


def toint(v):
    x = fnum(v)
    return int(x) if x is not None else None


def jsafe(o):
    if isinstance(o, float):
        return fnum(o)
    if isinstance(o, dict):
        return {k: jsafe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsafe(v) for v in o]
    return o


def pick(j, *keys):
    for k in keys:
        if k in j:
            return j[k]
    return None


def ptime(s):
    s = (s or '').strip()
    if not s:
        return None
    try:
        if '-' in s:
            return datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S')
        return datetime.strptime(s[:14], '%Y%m%d%H%M%S')
    except ValueError:
        return None


SLOT_RE = re.compile(r'^([01]\d|2[0-3]):([0-5]\d)$')


def slot_of(v):
    """30분 칸 'HH:MM'(분은 00 또는 30). 'HH:MM'은 30분 아래를 버리고, 0~47 정수도 받음"""
    if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 48:
        return f'{v // 2:02d}:{v % 2 * 30:02d}'
    if isinstance(v, str):
        m = SLOT_RE.match(v.strip())
        if m:
            return f'{int(m[1]):02d}:{int(m[2]) // 30 * 30:02d}'
    raise ApiError(400, '30분 칸(t)은 "HH:MM"')


def night_min(hhmm):
    """'HH:MM' → 밤 기준 분(정오 전은 다음 날로 보고 +24시간)"""
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    return h * 60 + m + (1440 if h < 12 else 0)


def hm(m):
    m = int(round(m)) % 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def file_sig(p):
    try:
        s = os.stat(p)
        return s.st_size, s.st_mtime_ns
    except OSError:
        return None


# ---------------- 행정동 ----------------
def _in_ring(x, y, ring):
    inside, j = False, len(ring) - 1
    for i in range(len(ring)):
        xi, yi, xj, yj = ring[i][0], ring[i][1], ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


class Dongs:
    """콘솔 행정동 427곳(data/console.json, 8자리 코드)"""

    def __init__(self, path):
        with open(path, encoding='utf-8') as f:
            j = json.load(f)
        self.name = {d['c']: d['n'] for d in j['dongs']}
        self.pairs = j.get('pairs', [])
        self.poly = []
        for d in j['dongs']:
            for poly in d['g']:
                xs, ys = [p[0] for p in poly[0]], [p[1] for p in poly[0]]
                self.poly.append((min(xs), min(ys), max(xs), max(ys), d['c'], poly))
        self._at = {}

    def at(self, x, y):
        k = (round(x, 6), round(y, 6))
        if k not in self._at:
            self._at[k] = next((c for x0, y0, x1, y1, c, poly in self.poly
                                if x0 <= x <= x1 and y0 <= y <= y1 and _in_ring(x, y, poly[0]) and not any(_in_ring(x, y, h) for h in poly[1:])), None)
        return self._at[k]

    def code(self, v):
        """서울 행정동 8자리(10자리면 앞 8자리)면 그 코드, 아니면 None"""
        if isinstance(v, str):
            v = v.strip()
            if re.fullmatch(r'\d{10}', v):
                v = v[:8]
            if v in self.name:
                return v
        return None


# ---------------- 분석 질의(DuckDB, 없으면 파이썬) ----------------
class Analytics:
    """익명 기록 집계와 미리 계산한 결과 CSV 질의. DuckDB는 확장을 받거나 불러오지 않게 막고 메모리에서만 씀"""

    def __init__(self, use_duckdb=True):
        self.con, self.lock = None, threading.Lock()
        if use_duckdb:
            try:
                import duckdb
                import pandas  # noqa: F401  (기록을 DuckDB에 넘길 때 씀)
                con = duckdb.connect(':memory:')
                con.execute('SET autoinstall_known_extensions=false')
                con.execute('SET autoload_known_extensions=false')
                self.con = con
            except ImportError:
                self.con = None

    @property
    def engine(self):
        return 'duckdb' if self.con is not None else 'python'

    def close(self):
        if self.con is not None:
            self.con.close()

    def count_cells(self, rows, mode):
        """rows [(o, d, t, 수단들 'subway nbus', n)] → (출발 칸 {(o, t): n}, 도착 칸 {(d, t): n}): mode가 든 기록만, 빈 동은 뺌"""
        if self.con is None or not rows:
            co, cd = defaultdict(int), defaultdict(int)
            for o, d, t, ms, n in rows:
                if mode in ms.split():
                    if o:
                        co[(o, t)] += n
                    if d:
                        cd[(d, t)] += n
            return dict(co), dict(cd)
        import pandas as pd
        df = pd.DataFrame(rows, columns=['o', 'd', 't', 'ms', 'n'])
        q = ("SELECT {c}, t, CAST(SUM(n) AS BIGINT) FROM w WHERE {c} <> '' AND list_contains(string_split(ms, ' '), ?) "
             'GROUP BY {c}, t')
        with self.lock:
            self.con.register('w', df)
            try:
                co = {(a, b): int(n) for a, b, n in self.con.execute(q.format(c='o'), [mode]).fetchall()}
                cd = {(a, b): int(n) for a, b, n in self.con.execute(q.format(c='d'), [mode]).fetchall()}
            finally:
                self.con.unregister('w')
        return co, cd

    def stress_rows(self, path, scens):
        """stress_*.csv에서 scen이 scens에 든 줄 → [dict]"""
        if self.con is None:
            with open(path, encoding='utf-8-sig', newline='') as f:
                return [{k: (v if k == 'scen' else fnum(v)) for k, v in r.items()} for r in csv.DictReader(f) if r.get('scen') in scens]
        with self.lock:
            cur = self.con.execute(f"SELECT * FROM read_csv(?, header=true) WHERE scen IN ({','.join('?' * len(scens))}) ORDER BY scale, cancel",
                                   [path] + list(scens))
            cols = [c[0] for c in cur.description]
            return [{k: (v if k == 'scen' else fnum(v)) for k, v in zip(cols, r)} for r in cur.fetchall()]


# ---------------- 익명 검색 기록 ----------------
MODES = ('subway', 'bus', 'nbus', 'taxi', 'bike', 'walk')        # js/anonlog.js ORDER와 같은 순서
NT_KO = {'평일': 'wd', '평일 밤': 'wd', '휴일전날': 'he', '휴일 전날': 'he', '휴일 전날 밤': 'he'}
SLOTS_ALL = sorted((f'{h:02d}:{m:02d}' for h in range(24) for m in (0, 30)), key=night_min)   # 12:00 … 23:30, 00:00 … 11:30


def suppress(cells, k):
    """cells {(동, 30분 칸): n} → 가릴 칸 집합.
    1차: k건 미만. 2차: 출발 표와 도착 표는 시각대 합계가 같을 수 있어(서울 밖 출발이나 도착이 없을 때) 한 표로 다른 표의
    시각대(열) 합계를 알 수 있음 → 합계가 k 이상인 열마다 가린 칸이 0개, 또는 2개 이상이면서 합 k 이상이 되게 작은 칸부터 더 가림.
    합계가 k 미만인 열은 칸이 모두 1차로 가려지고 다른 표의 그 열도 모두 가려져 합계를 알 수 없음."""
    hc = {c for c, n in cells.items() if n < k}
    cols = defaultdict(list)
    for c in cells:
        cols[c[1]].append(c)
    for keys in cols.values():
        if sum(cells[c] for c in keys) < k:
            continue
        keys.sort(key=lambda c: (cells[c], c))
        while True:
            hid = [cells[c] for c in keys if c in hc]
            if not hid or (len(hid) >= 2 and sum(hid) >= k):
                break
            hc.add(next(c for c in keys if c not in hc))     # 다 가리면 합이 열 합계(k 이상)라 여기서 끝남
    return hc


def table_out(cells, slots, k):
    """{동: [칸 값, 가린 칸은 null]}: 보이는 칸이 없는 동은 뺌. 행, 열, 전체 합계는 내보내지 않음"""
    hc = suppress(cells, k)
    out = {}
    for r in sorted({r for r, _ in cells}):
        v = [None if (r, s) in hc else cells.get((r, s), 0) for s in slots]
        if any(v):
            out[r] = v
    return out


class AnonLog:
    """(받은 주 월요일, 출발 동, 도착 동, 30분 칸, 출발/도착, 밤 유형, 수단)별 건수만 더함: 드문 조합은 1건짜리 줄이 되므로
    파일은 서버 컴퓨터 밖으로 내보내지 않고, 집계(agg)는 127.0.0.1에서만 답함(Api._route).
    들어온 순서, 날짜, 시각, 주소는 남지 않음. 출발 동이 '내 위치'(here)나 서울 밖이면 빈 칸."""
    K, KEEP, WIN, PER_MIN = 10, 90, 84, 120
    COLS = ['day', 'o', 'd', 't', 'k', 'nt', 'md', 'ck', 'demo', 'n']

    def __init__(self, path, dongs, an):
        self.dongs, self.an = dongs, an
        self.lock = threading.Lock()
        self.hits = []
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('PRAGMA secure_delete = ON')            # 지운 줄(90일 지남, 시연 기록)을 파일 안에서도 0으로 덮음
        cols = [r[1] for r in self.db.execute('PRAGMA table_info(anon)')]
        if cols and cols != self.COLS:                          # 열이 다른 옛 표는 지우지 않고 이름만 바꿔 둠
            self.db.execute(f'ALTER TABLE anon RENAME TO anon_old_{int(time.time())}')
        self.db.execute('CREATE TABLE IF NOT EXISTS anon (day TEXT NOT NULL, o TEXT NOT NULL, d TEXT NOT NULL, t TEXT NOT NULL, k TEXT NOT NULL, '
                        'nt TEXT NOT NULL, md TEXT NOT NULL, ck TEXT NOT NULL, demo INTEGER NOT NULL, n INTEGER NOT NULL, '
                        'PRIMARY KEY (day, o, d, t, k, nt, md, ck, demo)) WITHOUT ROWID')
        self.db.commit()

    def close(self):
        self.db.close()

    @staticmethod
    def modes(v):
        """정해진 수단만, 정해진 순서, 겹침 없이 'subway nbus'"""
        s = {x for x in v if isinstance(x, str)} if isinstance(v, list) else set()
        return ' '.join(m for m in MODES if m in s)

    def clean(self, j):
        """js/anonlog.js 기록 한 건 {v, o, d, t, k, nt, md, ck} → 남길 칸. 그 밖의 칸은 버림"""
        if not isinstance(j, dict):
            raise ApiError(400, 'JSON 객체가 아님')
        if j.get('v', 1) not in (1, '1'):
            raise ApiError(400, '형식 판(v)이 1이 아님')
        nt = j.get('nt')
        nt = NT_KO.get(nt, nt)
        if nt not in ('wd', 'he'):
            raise ApiError(400, 'nt는 wd(평일 밤) 또는 he(휴일 전날 밤)')
        o = j.get('o')
        return {'o': '' if o == 'here' else self.dongs.code(o) or '', 'd': self.dongs.code(j.get('d')) or '',
                't': slot_of(pick(j, 't', 'slot')), 'k': 'arr' if j.get('k') == 'arr' else 'dep', 'nt': nt,
                'md': self.modes(j.get('md')), 'ck': self.modes(j.get('ck'))}

    def allow(self):
        t = time.monotonic()
        with self.lock:
            self.hits = [x for x in self.hits if t - x < 60]
            if len(self.hits) >= self.PER_MIN:
                return False
            self.hits.append(t)
            return True

    @staticmethod
    def week_of(day):
        """받은 날 → 그 주 월요일. 날짜를 주 단위로만 남김(집계 창도 월요일 경계라 집계 값은 같음, 90일 지우기는 늦지 않고 최대 6일 이르게)"""
        return day - timedelta(days=day.weekday())

    def add(self, rec, day=None, demo=0, n=1):
        day = self.week_of(day or now().date()).isoformat()
        with self.lock:
            self.db.execute('INSERT INTO anon VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day, o, d, t, k, nt, md, ck, demo) DO UPDATE SET n = n + excluded.n',
                            (day, rec['o'], rec['d'], rec['t'], rec['k'], rec['nt'], rec['md'], rec['ck'], int(demo), int(n)))
            self.db.commit()

    def purge(self, day=None):
        """90일 지난 줄을 지움. 열이 바뀌어 이름만 바꿔 둔 옛 표(anon_old_<초>)도 같은 기한으로:
        day 칸이 있으면 기한 지난 줄을 지우고, 비었거나 옮긴 지 90일이 지나면 표를 통째로 지움(secure_delete로 0 덮음)"""
        d0 = day or now().date()
        cut = (d0 - timedelta(days=self.KEEP)).isoformat()
        with self.lock:
            n = self.db.execute('DELETE FROM anon WHERE day < ?', (cut,)).rowcount
            old = [r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'anon_old_%'")]
            for t in old:
                m = re.fullmatch(r'anon_old_(\d{1,12})', t)
                if not m:
                    continue
                if 'day' in [r[1] for r in self.db.execute(f'PRAGMA table_info("{t}")')]:
                    n += self.db.execute(f'DELETE FROM "{t}" WHERE day < ?', (cut,)).rowcount
                left = self.db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                if not left or datetime.fromtimestamp(int(m[1])).date() < d0 - timedelta(days=self.KEEP):
                    self.db.execute(f'DROP TABLE "{t}"')
                    n += left
            self.db.commit()
        return n

    def clear_demo(self):
        with self.lock:
            n = self.db.execute('DELETE FROM anon WHERE demo = 1').rowcount
            self.db.commit()
        return n

    def window(self, day=None):
        """집계 창: 이번 주 월요일 앞까지 12주. 창이 주에 한 번만 움직여 하루나 한 건 차이를 빼 보기 어렵게"""
        day = day or now().date()
        end = day - timedelta(days=day.weekday())
        return end - timedelta(days=self.WIN), end

    def agg(self, mode, nt, by='md', day=None):
        """수단 하나, 밤 유형 하나만(섞은 합을 내면 빼 보기로 가린 칸이 드러남). by: md(고른 경로의 수단) 또는 ck('함께' 체크)"""
        d0, d1 = self.window(day)
        with self.lock:
            rows = self.db.execute(f'SELECT o, d, t, {by}, SUM(n), MAX(demo) FROM anon WHERE day >= ? AND day < ? AND nt = ? GROUP BY o, d, t, {by}',
                                   (d0.isoformat(), d1.isoformat(), nt)).fetchall()
        co, cd = self.an.count_cells([r[:5] for r in rows], mode)
        demo = any(r[5] for r in rows if mode in r[3].split())
        return {'mode': mode, 'nt': nt, 'by': by, 'k': self.K, 'from': d0.isoformat(), 'to': (d1 - timedelta(days=1)).isoformat(),
                'demo': demo, 'engine': self.an.engine, 'slots': SLOTS_ALL,
                'o': table_out(co, SLOTS_ALL, self.K), 'd': table_out(cd, SLOTS_ALL, self.K)}


def seed_demo(anon, dongs, n=6000, seed=None):
    """시연용 기록(demo=1): 콘솔 공백 동쌍(밤 이동이 많을수록 자주)에서 집계 창의 마지막 4주에 흩어 넣음"""
    pairs = [p for p in dongs.pairs if p['o'] in dongs.name and p['d'] in dongs.name]
    if not pairs:
        return 0
    rng = random.Random(seed if seed is not None else secrets.randbits(64))   # 씨앗을 알면 시연 건수를 빼 볼 수 있어 무작위로
    slots = ['23:00', '23:30', '00:00', '00:30', '01:00', '01:30', '02:00', '02:30', '03:00', '03:30', '04:00', '04:30']
    sw = [2, 3, 5, 6, 8, 8, 7, 6, 5, 4, 3, 2]
    mds, mw = ['taxi', 'nbus', 'subway nbus', 'bus nbus', 'bike', 'walk', ''], [45, 22, 8, 7, 8, 4, 6]
    w = [p['trips'] ** 1.5 for p in pairs]
    _, end = anon.window()
    cnt = Counter()
    for _ in range(n):
        p = rng.choices(pairs, w)[0]
        o = '' if rng.random() < 0.3 else p['o']                       # '내 위치' 출발은 출발 동 없음
        ck = 'taxi' if rng.random() < 0.25 else ''
        cnt[(end - timedelta(days=rng.randint(1, 28)), o, p['d'], rng.choices(slots, sw)[0], 'dep',
             'he' if rng.random() < 0.6 else 'wd', rng.choices(mds, mw)[0], ck)] += 1
    for (day, o, d, t, k, nt, md, ck), c in cnt.items():
        anon.add({'o': o, 'd': d, 't': t, 'k': k, 'nt': nt, 'md': md, 'ck': ck}, day=day, demo=1, n=c)
    return n


# ---------------- 계정, 관심 구간, 알림함 ----------------
PBKDF2_N = 200_000
LOGIN_RE = re.compile(r'^[a-z0-9_]{3,20}$')
COOKIE = 'owl_sid'
_PBKDF2_SLOTS = threading.BoundedSemaphore(4)       # 비밀번호 계산은 동시에 4개까지(가입과 로그인을 몰아 보내 CPU를 다 쓰지 못하게)


def _pbkdf2(pw, salt, n):
    with _PBKDF2_SLOTS:
        return hashlib.pbkdf2_hmac('sha256', pw.encode('utf-8'), salt, n)


def hash_pw(pw, salt=None, n=PBKDF2_N):
    salt = salt or secrets.token_bytes(16)
    dk = _pbkdf2(pw, salt, n)
    return f'pbkdf2_sha256${n}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}'


def check_pw(pw, stored):
    try:
        algo, n, s, h = stored.split('$')
        if algo != 'pbkdf2_sha256':
            return False
        dk = _pbkdf2(pw, base64.b64decode(s), int(n))
        return hmac.compare_digest(dk, base64.b64decode(h))
    except (ValueError, TypeError, AttributeError):
        return False


def cookie(tok, age):
    return f'{COOKIE}={tok}; Path=/api/; HttpOnly; SameSite=Strict; Max-Age={age}'


class Users:
    """계정 DB: 아이디, 비밀번호 해시, 가입한 날만. 이메일, 전화 칸 없음. 익명 기록 DB와 잇는 열 없음"""
    SESSION_DAYS, MAX_WATCH = 7, 20

    def __init__(self, path):
        self.lock = threading.Lock()
        self.fails = {}
        self._dummy = None
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.db.execute('PRAGMA secure_delete = ON')            # 계정 지우기, 로그아웃, 세션 끝 뒤 파일에 옛 값이 남지 않게
        self.db.executescript(
            'CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, pw TEXT NOT NULL, made TEXT NOT NULL);'
            'CREATE TABLE IF NOT EXISTS sessions (tok TEXT PRIMARY KEY, uid INTEGER NOT NULL, exp INTEGER NOT NULL);'
            'CREATE TABLE IF NOT EXISTS watch (id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, o TEXT NOT NULL, d TEXT NOT NULL, '
            't0 TEXT NOT NULL, t1 TEXT NOT NULL, made TEXT NOT NULL);'
            'CREATE TABLE IF NOT EXISTS inbox (id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, wid INTEGER, line TEXT, msg TEXT NOT NULL, '
            'demo INTEGER NOT NULL, made TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0);')
        self.db.commit()

    def close(self):
        self.db.close()

    def q(self, sql, a=(), one=False):
        with self.lock:
            cur = self.db.execute(sql, a)
            rows = cur.fetchone() if one else cur.fetchall()
            self.db.commit()
            return rows, cur

    def register(self, login, pw):
        if not isinstance(login, str) or not LOGIN_RE.match(login):
            raise ApiError(400, '아이디는 영문 소문자, 숫자, _ 3~20자')
        if not isinstance(pw, str) or not 8 <= len(pw) <= 64:
            raise ApiError(400, '비밀번호는 8~64자')
        h = hash_pw(pw)
        try:
            _, cur = self.q('INSERT INTO users (login, pw, made) VALUES (?,?,?)', (login, h, now().date().isoformat()))
        except sqlite3.IntegrityError:
            raise ApiError(409, '이미 있는 아이디')
        return cur.lastrowid

    LOCK_N, LOCK_GAP, LOCK_RESET = 5, 30, 300

    def check(self, login, pw):
        """5번 틀린 뒤로는 그 아이디로 30초에 한 번만 시도(딱 막지 않아 남이 계속 잠가도 주인은 곧 들어옴). 5분 동안 틀림이 없으면 풀림.
        잠금 검사와 횟수 올리기를 비밀번호 계산 앞에서 한꺼번에 해, 동시에 몰아 보낸 시도도 하나씩 셈"""
        t = time.monotonic()
        key = login if isinstance(login, str) and len(login) <= 20 else None
        with self.lock:
            if len(self.fails) > 10000:                       # 아이디마다 한 칸: 오래된 것은 비움
                self.fails = {k: v for k, v in self.fails.items() if t - v[1] < self.LOCK_RESET}
            f = self.fails.get(key) if key is not None else None
            if f and t - f[1] >= self.LOCK_RESET:
                f = None
            if f and f[0] >= self.LOCK_N and t - f[1] < self.LOCK_GAP:
                raise ApiError(429, f'여러 번 틀렸어요. {self.LOCK_GAP}초 뒤에 다시 해 주세요')
            if key is not None:
                self.fails[key] = ((f[0] if f else 0) + 1, t)
        row, _ = self.q('SELECT id, pw FROM users WHERE login = ?', (login if isinstance(login, str) else '',), one=True)
        if self._dummy is None:
            self._dummy = hash_pw('x' * 12)
        ok = check_pw(pw if isinstance(pw, str) else '', row[1] if row else self._dummy)   # 없는 아이디도 같은 시간이 걸리게
        if row and ok:
            with self.lock:
                self.fails.pop(key, None)
            return row[0]
        return None

    def new_session(self, uid):
        tok = secrets.token_urlsafe(32)
        t = int(time.time())
        self.q('DELETE FROM sessions WHERE exp < ?', (t,))
        self.q('INSERT INTO sessions VALUES (?,?,?)', (hashlib.sha256(tok.encode()).hexdigest(), uid, t + self.SESSION_DAYS * 86400))
        return tok

    def who(self, tok):
        if not tok or len(tok) > 100:
            return None
        row, _ = self.q('SELECT s.uid, u.login FROM sessions s JOIN users u ON u.id = s.uid WHERE s.tok = ? AND s.exp > ?',
                        (hashlib.sha256(tok.encode()).hexdigest(), int(time.time())), one=True)
        return row

    def logout(self, tok):
        if tok:
            self.q('DELETE FROM sessions WHERE tok = ?', (hashlib.sha256(tok.encode()).hexdigest(),))

    def delete(self, uid):
        for t in ('sessions', 'watch', 'inbox'):
            self.q(f'DELETE FROM {t} WHERE uid = ?', (uid,))
        self.q('DELETE FROM users WHERE id = ?', (uid,))

    def watches(self, uid=None):
        sql = 'SELECT id, uid, o, d, t0, t1, made FROM watch' + (' WHERE uid = ?' if uid is not None else '') + ' ORDER BY id'
        rows, _ = self.q(sql, (uid,) if uid is not None else ())
        return [dict(zip(('id', 'uid', 'o', 'd', 't0', 't1', 'made'), r)) for r in rows]

    def add_watch(self, uid, o, d, t0, t1):
        n, _ = self.q('SELECT COUNT(*) FROM watch WHERE uid = ?', (uid,), one=True)
        if n[0] >= self.MAX_WATCH:
            raise ApiError(400, f'관심 구간은 {self.MAX_WATCH}개까지')
        _, cur = self.q('INSERT INTO watch (uid, o, d, t0, t1, made) VALUES (?,?,?,?,?,?)', (uid, o, d, t0, t1, now().date().isoformat()))
        return cur.lastrowid

    def del_watch(self, uid, wid):
        _, cur = self.q('DELETE FROM watch WHERE id = ? AND uid = ?', (wid, uid))
        return cur.rowcount

    def add_inbox(self, uid, wid, line, msg, demo):
        self.q('INSERT INTO inbox (uid, wid, line, msg, demo, made) VALUES (?,?,?,?,?,?)',
               (uid, wid, line, msg, int(demo), now().strftime('%Y-%m-%d %H:%M')))

    def inbox(self, uid):
        rows, _ = self.q('SELECT id, wid, line, msg, demo, made, seen FROM inbox WHERE uid = ? ORDER BY id DESC LIMIT 100', (uid,))
        return [{'id': r[0], 'watch': r[1], 'line': r[2], 'msg': r[3], 'demo': bool(r[4]), 'made': r[5], 'seen': bool(r[6])} for r in rows]

    def seen(self, uid, ids=None):
        if ids is None:
            self.q('UPDATE inbox SET seen = 1 WHERE uid = ?', (uid,))
        else:
            for i in ids:
                n = toint(i)
                if n is not None:
                    self.q('UPDATE inbox SET seen = 1 WHERE uid = ? AND id = ?', (uid, n))


# ---------------- 시간표 판 바뀜 → 알림 ----------------
def nbus_snapshot(path):
    """막차계산기 transit.json.gz의 N버스 차편 → {노선: {hash, dirs:[{id, dir, stops:[[ars, x, y, 이름]], trips}]}}"""
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        t = json.load(f)
    st = t['stops']
    lines = defaultdict(list)
    for r in t['routes']:
        if r.get('mode') == 'nbus':
            lines[r['line']].append({'id': r['id'], 'dir': r.get('dir', ''), 'trips': r['trips'],
                                     'stops': [[st[i][4], st[i][1], st[i][2], st[i][0]] for i in r['stops']]})
    return {ln: {'hash': hashlib.sha1(json.dumps(dirs, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:16], 'dirs': dirs}
            for ln, dirs in sorted(lines.items())}


def serving(dirs, o, d, t0, t1, dongs):
    """o동에서 타 d동에서 내릴 수 있는 차편의 o동 출발 시각(밤 기준 분): t0~t1 안만"""
    a, b = night_min(t0), night_min(t1)
    if b <= a:
        b += 1440
    out = []
    for dr in dirs:
        z = [dongs.at(x, y) for _, x, y, _ in dr['stops']]
        i = next((k for k, c in enumerate(z) if c == o), None)
        j = next((k for k in range(i + 1, len(z)) if z[k] == d), None) if i is not None else None
        if j is None:
            continue
        for tr in dr['trips']:
            if tr[i] is not None and tr[j] is not None and a <= tr[i] / 60 < b:
                out.append(int(round(tr[i] / 60)))
    return sorted(out)


def watch_changes(old, new, watches, dongs, lines):
    f = lambda xs: ' · '.join(hm(x) for x in xs) or '없음'
    out = []
    for ln in lines:
        od, nd = (old.get(ln) or {}).get('dirs', []), (new.get(ln) or {}).get('dirs', [])
        for w in watches:
            a, b = serving(od, w['o'], w['d'], w['t0'], w['t1'], dongs), serving(nd, w['o'], w['d'], w['t0'], w['t1'], dongs)
            if a == b:
                continue
            msg = (f'{ln} 운행이 바뀌었어요: {dongs.name.get(w["o"], w["o"])} → {dongs.name.get(w["d"], w["d"])}, '
                   f'{w["t0"]}~{w["t1"]}: 탈 수 있는 차 {len(a)}편 → {len(b)}편')
            if len(a) + len(b) <= 8:
                msg += f' ({f(a)} → {f(b)})'
            out.append((w, ln, msg))
    return out


def fake_change(cur, watches, dongs):
    """시연용: 관심 구간에 가장 많이 닿는 노선의 방향마다 첫 차편을 빼고 나머지를 6분 늦춤"""
    best, bn = None, 0
    for ln, v in cur.items():
        n = sum(1 for w in watches if serving(v['dirs'], w['o'], w['d'], w['t0'], w['t1'], dongs))
        if n > bn:
            best, bn = ln, n
    if best is None:
        best = 'N26' if 'N26' in cur else sorted(cur)[0]
    dirs = [dict(dr, trips=[[None if x is None else x + 360 for x in tr] for tr in dr['trips'][1:]]) for dr in cur[best]['dirs']]
    return dict(cur, **{best: {'hash': 'demo', 'dirs': dirs}}), best


def notify(db_dir, transit, users, dongs, demo=False):
    """시간표 판이 바뀌었으면 관심 구간마다 알림. 첫 실행은 기준판만 저장. demo면 기준판은 그대로 두고 가짜 변경 하나로"""
    cur = nbus_snapshot(transit)
    watches = users.watches()
    if demo:
        new, ln = fake_change(cur, watches, dongs)
        ch = watch_changes(cur, new, watches, dongs, [ln])
        for w, line, msg in ch:
            users.add_inbox(w['uid'], w['id'], line, '[시연용] ' + msg, 1)
        say(f'시연용 변경({ln} 첫 차편 빼고 6분 늦춤): 알림 {len(ch)}건, 관심 구간 {len(watches)}개')
        return len(ch)
    path = os.path.join(db_dir, 'nbus_snapshot.json')
    try:
        with open(path, encoding='utf-8') as f:
            old = json.load(f)['lines']
    except (OSError, ValueError, KeyError):
        old = None
    changed = [] if old is None else sorted(ln for ln in set(old) | set(cur) if (old.get(ln) or {}).get('hash') != (cur.get(ln) or {}).get('hash'))
    ch = watch_changes(old, cur, watches, dongs, changed) if changed else []
    for w, line, msg in ch:
        users.add_inbox(w['uid'], w['id'], line, msg, 0)
    if old is None or changed:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'made': iso(now()), 'src': list(file_sig(transit) or ()), 'lines': cur}, f, ensure_ascii=False)
        os.replace(tmp, path)
    if old is None:
        say('N버스 시간표 기준판을 저장했어요(알림 없음)')
    elif changed:
        say(f'N버스 시간표 바뀜: {", ".join(changed)} → 알림 {len(ch)}건')
    return len(ch)


# ---------------- 실시간 위치 중계 ----------------
AF = ('staOrd', 'stId', 'stNm', 'arsId',
      'vehId1', 'plainNo1', 'traTime1', 'arrmsg1', 'isLast1', 'full1', 'rerdie_Div1', 'reride_Num1', 'sectOrd1', 'stationNm1',
      'vehId2', 'plainNo2', 'traTime2', 'arrmsg2', 'isLast2', 'full2', 'rerdie_Div2', 'reride_Num2', 'sectOrd2', 'stationNm2')
PF = ('vehId', 'plainNo', 'gpsX', 'gpsY', 'sectOrd', 'stopFlag', 'lastStnId', 'nextStId', 'dataTm', 'islastyn', 'isFullFlag', 'congetion')
CROWD = {'3': '여유', '4': '보통', '5': '혼잡', '6': '매우혼잡'}
STATUS = ('운행종료', '출발대기', '회차대기')
ROUTE_ID = {n: i for n, i in NB.ROUTES}
ROUTE_NAME = {i: n for n, i in NB.ROUTES}


def route_of(v):
    v = re.sub(r'-\d+$', '', str(v or '').strip())          # 앱 노선 id(N26-0)는 노선 이름으로
    if re.fullmatch(r'[nN]\d+', v):
        v = v.upper()
    if v in ROUTE_ID:
        return v, ROUTE_ID[v]
    if v in ROUTE_NAME:
        return ROUTE_NAME[v], v
    raise ApiError(404, 'N버스 노선이 아님(노선 이름 N26 또는 노선 ID)')


def bus_info(row, k, age, clock):
    b = 4 + 10 * (k - 1)
    veh, plate, tra, msg, last, full, div, num, _sect, stnm = row[b:b + 10]
    if not veh or veh == '0':
        return None
    eta = toint(tra)
    if eta is None:
        return None
    eta -= age
    if eta < -60:
        return None                                       # 관측 뒤 이미 지나간 차
    eta = max(0, eta)
    m = re.search(r'\[(\d+)번째 전\]', msg or '')
    return {'veh': veh, 'plate': plate, 'eta_s': eta, 'at': (clock + timedelta(seconds=eta)).strftime('%H:%M:%S'),
            'msg': '곧 도착' if eta <= 60 else f'{eta // 60}분 후', 'stops_away': int(m[1]) if m else None,
            'last': last == '1', 'full': full == '1', 'crowd': CROWD.get(num) if div == '4' else None, 'now_at': stnm or None}


def merge_obs(obs, clock):
    """obs [(관측 시각, 그 정류소 줄들)] → (차 목록(가까운 차부터 둘), 상태, 대표 줄, 가까운 관측 시각).
    재생은 앞뒤 관측 둘을 쓰고 같은 차는 지금 시각에 가까운 관측으로. 실시간은 관측 하나"""
    obs = [(t, rows) for t, rows in obs if t is not None and rows]
    if not obs:
        return [], None, None, None
    best = {}
    for t_obs, rows in obs:
        age = int((clock - t_obs).total_seconds())            # 뒤 관측이면 음수 → 남은 시간이 그만큼 늘어남
        row = min(rows, key=lambda r: toint(r[0]) or 0)        # 같은 정류소를 두 번 지나면 앞 순번
        for b in (bus_info(row, 1, age, clock), bus_info(row, 2, age, clock)):
            if b and (b['veh'] not in best or abs(age) < best[b['veh']][0]):
                best[b['veh']] = (abs(age), b)
    t_near, rows = min(obs, key=lambda z: abs((clock - z[0]).total_seconds()))
    row = min(rows, key=lambda r: toint(r[0]) or 0)
    buses = sorted((b for _, b in best.values()), key=lambda b: b['eta_s'])[:2]
    status = None if buses else next((m for m in (row[7], row[17]) if m in STATUS), '도착 정보 없음')
    return buses, status, row, t_near


def veh_json(v, est):
    return {'veh': str(v.get('vehId') or ''), 'plate': str(v.get('plainNo') or ''), 'x': fnum(v.get('gpsX')), 'y': fnum(v.get('gpsY')),
            'est': est, 'sect_ord': toint(v.get('sectOrd')), 'at_stop': str(v.get('stopFlag')) == '1',
            'last_stop': str(v.get('lastStnId') or ''), 'next_stop': str(v.get('nextStId') or ''), 'last': str(v.get('islastyn')) == '1',
            'full': str(v.get('isFullFlag')) == '1', 'crowd': CROWD.get(str(v.get('congetion'))), 'data_t': iso(ptime(str(v.get('dataTm') or '')))}


class Replay:
    """기록된 밤(01_원천데이터/실시간_N버스로그/<날짜>_밤/의 도착, 위치 CSV)을 그 밤 시각으로 다시 흘림"""

    def __init__(self, root, night, at='01:30', speed=1.0):
        if not re.fullmatch(r'\d{8}_밤', night or ''):
            raise ValueError('재생할 밤은 20261205_밤 꼴')
        folder, tag = os.path.join(root, night), night[:8]
        self.night, self.speed, self.d0 = night, float(speed), datetime.strptime(tag, '%Y%m%d')
        pool, tc = {}, {}

        def T(s):
            if s not in tc:
                tc[s] = ptime(s)
            return tc[s]

        arr, mk = defaultdict(lambda: defaultdict(list)), {}
        with open(os.path.join(folder, f'도착_{tag}.csv'), encoding='utf-8-sig', newline='') as f:
            r = csv.reader(f)
            h = next(r)
            ix = {k: i for i, k in enumerate(h)}
            gi, ip, ir, im = [ix.get(k) for k in AF], ix['poll_time'], ix['route'], ix.get('mkTm')
            for row in r:
                if len(row) < len(h):
                    continue
                arr[row[ir]][row[ip]].append(tuple(pool.setdefault(row[i], row[i]) if i is not None else '' for i in gi))
                if im is not None:
                    mk.setdefault((row[ir], row[ip]), row[im])
        self.arr, self.stops = {}, {}
        for rt, polls in arr.items():
            L, sts = [], set()
            for pt, rows in polls.items():
                by = defaultdict(list)
                for x in rows:
                    for key in (x[3], x[1]):
                        if key and key.strip() and key != '0':
                            by[key].append(x)
                            sts.add(key)
                tp = T(pt)
                L.append((tp, T(mk.get((rt, pt), '')) or tp, dict(by)))
            L.sort(key=lambda z: z[0])
            self.arr[rt] = ([z[0] for z in L], L)
            self.stops[rt] = sts
        pos, track = defaultdict(lambda: defaultdict(list)), defaultdict(list)
        p = os.path.join(folder, f'위치_{tag}.csv')
        if os.path.exists(p):
            with open(p, encoding='utf-8-sig', newline='') as f:
                for row in csv.DictReader(f):
                    v = {k: row.get(k, '') for k in PF}
                    pos[row['route']][row['poll_time']].append(v)
                    x, y, t = fnum(v['gpsX']), fnum(v['gpsY']), T(v['dataTm']) or T(row['poll_time'])
                    if x and y and t:
                        track[v['vehId']].append((t, x, y))
        self.pos = {}
        for rt, polls in pos.items():
            L = sorted(((T(pt), vs) for pt, vs in polls.items()), key=lambda z: z[0])
            self.pos[rt] = ([z[0] for z in L], L)
        self.track = {}
        for veh, tr in track.items():
            tr = sorted(set(tr))
            self.track[veh] = ([z[0] for z in tr], tr)
        ts = [t for times, _ in self.arr.values() for t in times] + [t for times, _ in self.pos.values() for t in times]
        if not ts:
            raise ValueError('재생할 기록이 없음: ' + night)
        self.t_first, self.t_last = min(ts), max(ts)
        self.at = min(max(self.when(at), self.t_first), self.t_last)
        self.t0 = time.monotonic()

    def when(self, hhmm):
        m = re.fullmatch(r'([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?', str(hhmm or '').strip())
        if not m:
            raise ApiError(400, 'at은 HH:MM 또는 HH:MM:SS')
        h = int(m[1])
        return self.d0 + timedelta(days=1 if h < 12 else 0, hours=h, minutes=int(m[2]), seconds=int(m[3] or 0))

    def clock(self, at=None):
        if at:
            return self.when(at)
        span = (self.t_last - self.at).total_seconds()
        el = (time.monotonic() - self.t0) * self.speed
        return self.at + timedelta(seconds=el % span if span > 0 else 0)   # 끝까지 가면 --at으로 돌아가 다시

    def _polls(self, name, T):
        """T 앞 관측과 뒤 관측(10분 안): [(관측 시각 mkTm, {정류소: 줄들})]"""
        times, L = self.arr[name]
        i = bisect.bisect_right(times, T) - 1
        out = [L[i]] if i >= 0 else []
        if i + 1 < len(L) and (L[i + 1][0] - T).total_seconds() <= 600:
            out.append(L[i + 1])
        return [(tm, by) for _, tm, by in out]

    def arrivals(self, name, stop, T):
        if name not in self.arr:
            return []
        if stop not in self.stops[name]:
            raise ApiError(404, '이 노선에 없는 정류소')
        return [(tm, by.get(stop, [])) for tm, by in self._polls(name, T)]

    def arrivals_all(self, name, T):
        """노선 단위: {ARS: [(관측 시각, 줄들)]}"""
        if name not in self.arr:
            return {}
        ps = self._polls(name, T)
        ars = {x[3] for _, by in ps for rows in by.values() for x in rows if x[3] and x[3] != '0'}
        return {a: [(tm, by.get(a, [])) for tm, by in ps] for a in sorted(ars)}

    def positions(self, name, T):
        times, L = self.pos.get(name, ([], []))
        i = bisect.bisect_right(times, T) - 1
        return (None, []) if i < 0 else L[i]

    def est(self, veh, T):
        """그 차의 앞뒤 관측(GPS 시각) 사이를 곧게 이은 어림 위치: 뒤 관측이 20분 넘게 떨어지면 앞 관측 그대로"""
        times, tr = self.track.get(veh, ([], []))
        j = bisect.bisect_right(times, T)
        if j == 0:
            return None
        a = tr[j - 1]
        if j == len(tr) or (tr[j][0] - a[0]).total_seconds() > 1200:
            return [a[1], a[2]]
        b = tr[j]
        f = (T - a[0]).total_seconds() / max(1.0, (b[0] - a[0]).total_seconds())
        return [round(a[1] + f * (b[1] - a[1]), 6), round(a[2] + f * (b[2] - a[2]), 6)]


class Live:
    """서울시 버스 API(nbus_logger와 같은 주소): 노선 단위로만 부르고 노선별 30초 보관, 하루 상한(넘으면 재생으로)"""
    TTL = 30.0

    def __init__(self, key, db_dir, cap=300, pos_cap=20, fetch=None):
        self.key = key
        if key:
            _SECRETS.add(key)
        self.cap, self.pos_cap = cap, pos_cap
        self.path = os.path.join(db_dir, 'live_calls.json')
        self.lock = threading.Lock()
        self.cache = {}
        self.blocked = None
        self.fetch = fetch or self._http

    def _http(self, op, rid):
        url = NB.OPS[op][1].format(k=self.key, r=rid)        # 주소에 키가 들어 있으므로 어디에도 찍지 않음
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            return e.code, ''
        except Exception as e:
            return None, type(e).__name__

    def counts(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def used(self, day=None):
        return self.counts().get(day or now().date().isoformat(), {})

    def _add(self, day, op):
        c = self.counts()
        c.setdefault(day, {})
        c[day][op] = c[day].get(op, 0) + 1
        keep = (now().date() - timedelta(days=10)).isoformat()
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in c.items() if k >= keep}, f)

    def info(self):
        u = self.used()
        return {'cap': self.cap, 'pos_cap': self.pos_cap, 'ttl_s': self.TTL, 'today': {'arr': u.get('arr', 0), 'pos': u.get('pos', 0)},
                'stopped_today': self.blocked == now().date().isoformat()}

    def get(self, op, rid):
        """(항목들, 오류, 보관본?): 오류가 있으면 부른 쪽이 재생으로 돌아감"""
        day = now().date().isoformat()
        with self.lock:
            c = self.cache.get((op, rid))
            if c and time.monotonic() - c[0] < self.TTL:
                return c[1], c[2], True
            if self.blocked == day:
                return None, '오늘은 실시간 호출을 멈춤(API 오류 또는 한도)', False
            u = self.used(day)
            if u.get('arr', 0) + u.get('pos', 0) >= self.cap:
                return None, f'하루 호출 상한 {self.cap}회', False
            if op == 'pos' and u.get('pos', 0) >= self.pos_cap:
                return None, f'위치 호출 하루 상한 {self.pos_cap}회', False
            self._add(day, op)
            status, body = self.fetch(op, rid)
            body = mask(body or '')
            items, err, hmsg = None, None, ''
            try:
                j = json.loads(body)
                h = j.get('msgHeader') or {}
                cd, hmsg = str(h.get('headerCd')), str(h.get('headerMsg') or '').upper()
                if cd == '0':
                    items = (j.get('msgBody') or {}).get('itemList') or []
                    items = [items] if isinstance(items, dict) else items
                elif cd == '4':
                    items = []                                    # 결과 없음(운행 없는 시간)
                else:
                    err = f'API 오류 {cd}'
            except (ValueError, AttributeError):
                err = f'응답을 읽지 못함(HTTP {status})'
            if err and ('LIMITED' in hmsg or 'REGISTERED' in hmsg or status in (401, 403, 429)):
                self.blocked = day
            self.cache[(op, rid)] = (time.monotonic(), items, err)
            if err:
                say(f'[실시간] {op} {ROUTE_NAME.get(rid, rid)}: {err} → 재생으로')
            return items, err, False


class BikeLive:
    """서울시 공공자전거 실시간 대여정보(OA-15493 bikeList, 서울 열린데이터광장): 대여소 전체를 1,000곳씩 받아 60초 보관.
    키는 api key.txt의 서울 열린데이터 줄(scripts/citydata_logger.py read_seoul_key와 같음), 하루 상한을 넘으면 답하지 않음"""
    TTL, PAGE = 60.0, 1000
    URL = 'http://openapi.seoul.go.kr:8088/{k}/json/bikeList/{s}/{e}/'

    def __init__(self, key, db_dir, cap=400, fetch=None):
        self.key, self.cap = key, cap
        if key:
            _SECRETS.add(key)
        self.path = os.path.join(db_dir, 'bike_calls.json')
        self.lock = threading.Lock()
        self.snap, self.t, self.err = None, 0.0, None
        self.fetch = fetch or self._http

    def _http(self, s, e):
        url = self.URL.format(k=self.key, s=s, e=e)            # 주소에 키가 들어 있으므로 어디에도 찍지 않음
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            return e.code, ''
        except Exception as e:
            return None, type(e).__name__

    def _count(self, day, n):
        try:
            with open(self.path, encoding='utf-8') as f:
                c = json.load(f)
        except (OSError, ValueError):
            c = {}
        c[day] = c.get(day, 0) + n
        keep = (now().date() - timedelta(days=10)).isoformat()
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump({k: v for k, v in c.items() if k >= keep}, f)
        return c[day]

    def _load(self):
        day, out, err, calls = now().date().isoformat(), {}, None, 0
        for p in range(6):                                       # 대여소 약 3,000곳 → 보통 3~4번
            status, body = self.fetch(p * self.PAGE + 1, (p + 1) * self.PAGE)
            calls += 1
            try:
                j = json.loads(mask(body or ''))
                rows = (j.get('rentBikeStatus') or {}).get('row') or []
                code = str(((j.get('rentBikeStatus') or {}).get('RESULT') or j.get('RESULT') or {}).get('CODE') or '')
            except (ValueError, AttributeError):
                rows, code = [], f'HTTP {status}'
            if not rows:
                if p == 0:
                    err = f'따릉이 응답 없음({code or status})'
                break
            for r in rows:
                m = re.match(r'\s*(\d+)\s*\.', str(r.get('stationName') or ''))
                if m:
                    out[m[1]] = {'n': toint(r.get('parkingBikeTotCnt')), 'rack': toint(r.get('rackTotCnt'))}
            if len(rows) < self.PAGE:
                break
        used = self._count(day, calls)
        return out, err, used

    def get(self, nos):
        with self.lock:
            if self.snap is None or time.monotonic() - self.t >= self.TTL:
                c = {}
                try:
                    with open(self.path, encoding='utf-8') as f:
                        c = json.load(f)
                except (OSError, ValueError):
                    pass
                if c.get(now().date().isoformat(), 0) >= self.cap:
                    if self.snap is None:
                        raise ApiError(503, f'따릉이 실시간 하루 호출 상한 {self.cap}회')
                else:
                    snap, err, _ = self._load()
                    if err and not snap:
                        say(f'[실시간] 따릉이: {err}')
                        raise ApiError(502, err)
                    self.snap, self.t, self.err = snap, time.monotonic(), err
            return {'at': int(time.time() * 1000) - int((time.monotonic() - self.t) * 1000), 'mode': 'live',
                    'st': {n: self.snap[n] for n in nos if n in self.snap}}


class GtfsRt:
    """scripts/app/gtfs_rt_replay.py의 build_feed로 재생 시각의 GTFS-Realtime 피드.
    공개 피드가 아님: 이 컴퓨터 안(127.0.0.1) 시연에서만 답하고 --lan 쪽에는 열지 않음"""
    KIND = {'vehicle-positions': 'vehicle_positions', 'trip-updates': 'trip_updates', 'feed': 'feed'}

    def __init__(self):
        self.mod, self.err = None, None
        d = os.path.join(SCRIPTS, 'app')
        if d not in sys.path:
            sys.path.append(d)                   # 뒤에 붙여 다른 꾸러미 이름을 가리지 않게
        try:
            import gtfs_rt_replay as m
            if hasattr(m, 'build_feed') and os.path.exists(m.GTFS):
                self.mod = m
        except Exception as e:
            self.err = type(e).__name__

    def feed(self, night_tag, t_sec, kind, logs, as_json=False, date=None):
        m = self.mod
        try:
            raw = m.build_feed(night_tag, int(t_sec), self.KIND[kind], date, logs=logs)
        except SystemExit:                       # 재생기는 기록이 없으면 SystemExit을 냄
            raise ValueError('위치 기록 없음')
        return m.readable(m.decode_feed(raw)) if as_json else raw


# ---------------- 현장 조건(콘솔 evalScenario를 파이썬으로) ----------------
_UNDEF = object()
_JS_DEC = re.compile(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?Infinity')
_JS_INT = re.compile(r'0[xX][0-9a-fA-F]+|0[oO][0-7]+|0[bB][01]+')


def js_num(v):
    """자바스크립트 +x: 없음(undefined)은 NaN, null, '', []는 0, [x]는 x"""
    nan = float('nan')
    if v is _UNDEF:
        return nan
    if v is None:
        return 0.0
    if isinstance(v, (bool, int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return 0.0
        if _JS_DEC.fullmatch(s):
            return float(s.replace('Infinity', 'inf'))
        return float(int(s, 0)) if _JS_INT.fullmatch(s) else nan
    if isinstance(v, list):
        if not v:
            return 0.0
        if len(v) > 1 or isinstance(v[0], (bool, dict)):
            return nan
        return js_num(v[0])
    return nan


def js_clamp(x, a, b):
    x = js_num(x)
    return min(b, max(a, x if math.isfinite(x) else a))


def js_max0(x):
    return x if x != x else max(0, x)          # Math.max(0, NaN) = NaN


def lin(xs, ys, x):
    i = 0 if x <= xs[1] else len(xs) - 2
    for k in range(len(xs) - 1):
        if xs[k] <= x <= xs[k + 1]:
            i = k
            break
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i])


class Scenario:
    """js/console_metrics.js evalScenario(cond)와 같은 셈: data/console_metrics.json cond 블록과 data/fare_offset.json.
    파일이 바뀌면 다시 읽음"""

    def __init__(self, metrics, fare):
        self.paths, self.sig, self.K, self.FA = (metrics, fare), None, None, None
        self.lock = threading.Lock()

    def ok(self):
        try:
            self._load()
            return True
        except (OSError, ValueError, KeyError):
            return False

    def _load(self):
        sig = tuple(file_sig(p) for p in self.paths)
        with self.lock:
            if sig != self.sig:
                with open(self.paths[0], encoding='utf-8') as f:
                    self.K = json.load(f)['cond']
                try:
                    with open(self.paths[1], encoding='utf-8') as f:
                        self.FA = json.load(f)
                except (OSError, ValueError):
                    self.FA = None
                self.sig = sig
        return self.K, self.FA

    def _at(self, Gd, s, c):
        K = self.K
        return lin(K['C'], [lin(K['S'], [Gd[0][j], Gd[1][j], Gd[2][j]], s) for j in range(3)], c)

    def fare_at(self, kind, a):
        FA = self.FA
        if not FA or not FA.get('curve'):
            return None
        pts = sorted((r for r in FA['curve'] if r.get('kind') == kind), key=lambda r: r['level'])
        if not pts:
            return None
        cp = ([{'level': 0, 'cost': {'lo': 0, 'mid': 0, 'hi': 0}}] + pts) if pts[0]['level'] > 0 else pts
        xc, xp = [p['level'] for p in cp], [p['level'] for p in pts]
        o = {'cost': {k: lin(xc, [p['cost'][k] for p in cp], a) for k in ('lo', 'mid', 'hi')}, 'rev': None}
        if a >= pts[0]['level'] and len(pts) > 1:
            o['rev'] = {k: lin(xp, [p['rev'][k] for p in pts], a) for k in ('lo', 'mid', 'hi')}
        return o

    def cost(self, fam, a):
        self._load()
        f = self.fare_at('tt' if fam == 'tt' else 'cc', a)
        FA = self.FA
        if not (FA and FA.get('unit_cost') and f):
            return None
        B = {k: FA['n_vehicles'] * FA['unit_cost']['veh_night'][k] for k in ('lo', 'mid', 'hi')}
        return {'base': B, 'plan': {k: B[k] + f['cost'][k] for k in B}, 'add': f['cost'], 'rev': f['rev']}

    def eval(self, cond):
        if not isinstance(cond, dict):
            raise ApiError(400, 'cond는 JSON 객체')
        K, _ = self._load()
        g = lambda k: cond.get(k, _UNDEF)
        nt = 'he' if cond.get('nt') == 'he' else 'wd'
        e = K['nt'][nt]
        s, c, a = js_clamp(g('scale'), 1, 1.4), js_clamp(g('cancel'), 0, 0.1), js_clamp(g('add'), 0, 160)
        fam = 'tt' if cond.get('plan') == 'tt' else 'final'
        mk = cond.get('month')
        mkey = str(mk) if isinstance(mk, (str, int)) and not isinstance(mk, bool) else None
        month = mk if mk and mkey and (mkey in e['grid'] or (mkey in e['month'] and mkey != 'molit')) else 'base'
        mkey = str(month)
        direct, Gb, mo, ref = e['grid'].get(mkey), e['grid']['base'], e['month'].get(mkey), e['month']['molit']
        r = 1 if direct else mo['r']
        out = {'cond': {'nt': nt, 'scale': s, 'cancel': c, 'add': a, 'month': month, 'plan': fam}, 'base': {}, 'plan': {}}
        for m in K['M']:
            flat = bool(direct) or m in ('runs', 'bus_hours')
            Gm = direct or Gb
            sx = s if flat else s * r
            if flat:
                b, d0 = self._at(Gm['base'][m], s, c), self._at(Gm[fam][m], s, c)
            else:
                b = self._at(Gb['base'][m], sx, c) - self._at(Gb['base'][m], r, 0) + Gb['base'][m][0][0] + (mo['base'][m] - ref['base'][m])
                d0 = (self._at(Gb[fam][m], sx, c) - self._at(Gb[fam][m], r, 0) + Gb[fam][m][0][0]
                      + ((mo[fam][m] - mo['base'][m]) - (ref[fam][m] - ref['base'][m])))
            si = max(sx, K['S'][0])   # 증편 차이는 격자 안에서만(콘솔 evalScenario와 같음)
            inc = lin(K['A'], [(self._at(e['add'][fam][k - 1][m], si, c) - self._at(Gb[fam][m], si, c)) if k else 0
                               for k in range(len(K['A']))], a)
            pv = b + d0 + inc
            if m == 'p_wait_gt20':
                b, pv = js_clamp(b, 0, 1), js_clamp(pv, 0, 1)
            else:
                b, pv = js_max0(b), js_max0(pv)
            out['base'][m], out['plan'][m] = b, pv
        near = lambda x, xs: any(abs(v - x) < 1e-9 for v in xs)
        exact = near(s, K['S']) and near(c, K['C']) and near(a, K['A'])
        out['kind'] = 'approx' if not direct or (a > 0 and month != 'base') else 'grid' if exact else 'interp'
        out['cost'] = self.cost(fam, a)
        return out


# ---------------- 현장 재평가 ----------------
EVAL_COLS = ('mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'stranded', 'passed_by_full', 'J_user', 'bus_hours', 'runs')
NT_KOR = {'wd': '평일', 'he': '휴일전날'}
LEVELS = (0, 20, 40, 60, 80, 120, 160)                 # 콘솔 운행 추가 격자(K.A)


def final_plans(res_dir, override=None):
    """최종 안: final_pick_final_<밤>_fix.json(없으면 _final_<밤>.json)의 첫 안(콘솔 build_console_metrics.py FINAL1과 같음)"""
    out = {}
    for nt in ('wd', 'he'):
        for nm in (f'final_pick_final_{nt}_fix.json', f'final_pick_final_{nt}.json'):
            try:
                with open(os.path.join(res_dir, nm), encoding='utf-8') as f:
                    out[nt] = json.load(f)['picks'][0]
                break
            except (OSError, ValueError, KeyError, IndexError):
                continue
    out.update(override or {})
    return out


def plan_name(finals, nt, fam, add):
    """콘솔 안 → 평가기 안 이름(build_console_metrics.py와 같은 이름)"""
    if add:
        return f'jointgcc1_add{add}' if fam == 'final' else f'add{add}'
    return finals.get(nt) if fam == 'final' else 'tt'


def month_sfx(month):
    return '' if month == 'base' else '_cy12' if month == 'cy12' else '_cm' + month


def kill_tree(p):
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    else:
        p.kill()


class Evaluator:
    """POST 한 번 = 현행과 고른 안을 같은 밤(난수 6000번대)에서 정밀 평가기로 견줌(콘솔 격자와 같은 k 0.5, 버스 흔들림 0.028).
    한 번에 하나, 일꾼 4 이하, 90초 넘으면 멈추고 콘솔 셈 값으로"""

    def __init__(self, cfg, finals, scen, an):
        self.dir = os.path.join(cfg.db, 'eval')
        os.makedirs(self.dir, exist_ok=True)
        self.data, self.res, self.finals, self.scen, self.an = cfg.opt2_data, cfg.opt2_res, finals, scen, an
        self.py = cfg.eval_py or EVAL_PY
        self.script = cfg.eval_script or os.path.join(SCRIPTS, 'opt2', 'stress_eval.py')
        self.workers, self.budget = max(1, min(4, int(cfg.eval_workers))), float(cfg.eval_budget)
        self.lock = threading.Lock()
        self.jobs, self.seq, self.running = {}, 0, None
        self.tpath, self.cpath = os.path.join(self.dir, 'timing.json'), os.path.join(self.dir, 'cache.json')
        # a: 띄우고 준비하는 초, b: 수요 배율 1에서 평가 한 번(안 1 × 밤 1)이 일꾼 4로 차지하는 초.
        # 처음 값은 잰 값(평일 1.0 80밤 81.5초, 휴일 전날 1.2 63밤 80.2초). 돌 때마다 고쳐 씀
        self.timing = self._read(self.tpath) or {'a': 20.0, 'b': 0.39}
        self.cache = self._read(self.cpath) or {}

    def usable(self):
        """재평가 입력(가공 자료, 최종 안 결과, 평가기)이 있는지: 공개 저장소 배치에는 없음"""
        return {'wd', 'he'} <= set(self.finals) and os.path.isdir(self.data) and os.path.isfile(self.script)

    @staticmethod
    def _read(p):
        try:
            with open(p, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _write(self, p, obj):
        with open(p + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False)
        os.replace(p + '.tmp', p)

    def _per_night(self, scale):
        """밤 하나(현행 + 고른 안)에 드는 초: 수요가 늘면 그만큼 길어짐"""
        return self.timing['b'] * max(1.0, scale) * 2 * 4 / self.workers

    def estimate(self, nights, scale=1.0):
        return self.timing['a'] + self._per_night(scale) * nights

    def auto_nights(self, target=60.0, scale=1.0):
        return max(16, min(200, int((target - self.timing['a']) / self._per_night(scale))))

    def info(self):
        return {'busy': self.running is not None, 'workers': self.workers, 'budget_s': self.budget, 'timing': self.timing,
                'default_nights': self.auto_nights(), 'finals': self.finals}

    def clean(self, j):
        """콘솔 cond {nt, scale, cancel, add, month, plan} (+ nights, k)"""
        if not isinstance(j, dict):
            raise ApiError(400, 'cond는 JSON 객체')
        nt = j.get('nt', 'wd')
        nt = NT_KO.get(nt, nt)
        if nt not in ('wd', 'he'):
            raise ApiError(400, 'nt는 wd 또는 he')
        fam = j.get('plan', 'final')
        if fam not in ('final', 'tt'):
            raise ApiError(400, 'plan은 final(최종 안) 또는 tt(시간표만)')

        def num(key, dflt, lo, hi, what):
            v = j.get(key)
            x = dflt if v in (None, '') else fnum(v)
            if x is None or not lo <= x <= hi:
                raise ApiError(400, f'{what}는 {lo:g}~{hi:g}')
            return x
        scale = num('scale', 1.0, 0.5, 2.0, '수요 배율(scale)')
        cancel = num('cancel', 0.0, 0.0, 0.3, '결행률(cancel, 비율)')
        add = num('add', 0, 0, 160, '운행 추가(add, 버스×시간)')
        if add not in LEVELS:
            raise ApiError(400, '직접 계산의 운행 추가(add)는 0, 20, 40, 60, 80, 120, 160 가운데 하나')
        k = num('k', 0.5, 0.25, 0.5, 'k')
        if k not in (0.25, 0.5):
            raise ApiError(400, 'k는 0.5(콘솔 격자와 같음) 또는 0.25')
        month = str(j.get('month') or 'base')
        if month not in ('base', 'cy12') and not re.fullmatch(r'\d{6}', month):
            raise ApiError(400, "month는 'base', 'cy12', 'YYYYMM'")
        sfx = month_sfx(month)
        if not os.path.exists(os.path.join(self.data, f'od{sfx}_{NT_KOR[nt]}.npz')):
            raise ApiError(400, f'그 달 수요 파일이 없음(od{sfx}_{NT_KOR[nt]}.npz)')
        add = int(add)
        plan = plan_name(self.finals, nt, fam, add)
        if not plan or not os.path.exists(os.path.join(self.data, f'scen_v6_{plan}_{NT_KOR[nt]}.json')):
            raise ApiError(503, f'안 파일이 없음({plan})')
        c = {'nt': nt, 'scale': round(scale, 3), 'cancel': round(cancel, 4), 'add': add, 'month': month, 'plan': fam, 'k': k, 'nights': None}
        v = j.get('nights')
        if v in (None, ''):
            c['nights'] = self.auto_nights(scale=scale)
        else:
            n = toint(v)
            if n is None or not 8 <= n <= 400:
                raise ApiError(400, '밤 수(nights)는 8~400')
            c['nights'] = n
        return c, plan

    @staticmethod
    def key(c):
        return f"{c['nt']}|{c['scale']:g}|{c['cancel']:g}|{c['add']}|{c['month']}|{c['plan']}|{c['k']:g}|{c['nights']}"

    def ref(self, c):
        try:
            return dict(self.scen.eval(c), source='console')
        except (ApiError, OSError, ValueError, KeyError, TypeError):
            return None

    def _new(self, c, state, **kw):
        self.seq += 1
        job = {'id': self.seq, 'state': state, 'cond': c, **kw}
        self.jobs[self.seq] = job
        for old in [i for i in self.jobs if i <= self.seq - 200]:
            self.jobs.pop(old, None)
        return job

    def submit(self, j):
        c, plan = self.clean(j)
        any_n = j.get('nights') in (None, '')
        ref = self.ref(c)
        with self.lock:
            if any_n:                                            # 밤 수를 안 정했으면 같은 조건의 가장 큰 표본
                pre = self.key(dict(c, nights=0))[:-1]
                hits = [v for k, v in self.cache.items() if k.startswith(pre)]
                hit = max(hits, key=lambda v: v['nights']) if hits else None
            else:
                hit = self.cache.get(self.key(c))
            if hit:
                return self._new(dict(c, nights=hit['nights']), 'done', source='cache', result=hit, sec=hit.get('sec'), ref=ref)
            est = self.estimate(c['nights'], c['scale'])
            if est > self.budget - min(5.0, self.budget * 0.1):
                return self._new(c, 'rejected', est_s=round(est), ref=ref,
                                 note=f'예상 {est:.0f}초: {self.budget:.0f}초 안에 못 끝나 콘솔 셈 값(ref)으로 안내. 밤 수를 줄여 다시')
            if self.running is not None:
                return self._new(c, 'busy', ref=ref, note='다른 재평가가 도는 중: 끝나면 다시 눌러 주세요')
            job = self._new(c, 'running', est_s=round(est), ref=ref, plan_name=plan, _t0=time.monotonic())
            self.running = job['id']
        threading.Thread(target=self._run, args=(job, plan), daemon=True).start()
        return job

    def _run(self, job, plan):
        c, t0 = job['cond'], job['_t0']
        run = os.path.join(self.dir, f'run_{now():%Y%m%d_%H%M%S}_{job["id"]}')
        try:
            os.makedirs(run, exist_ok=True)
            tag = f'srv{job["id"]}'
            cmd = [self.py, self.script, c['nt'], '--plans', 'base,' + plan, '--nights', str(c['nights']), '--workers', str(self.workers),
                   '--k', f"{c['k']:g}", '--scales', f"{c['scale']:g}", '--cancel', f"{c['cancel']:g}", '--tag', tag]
            env = {k: v for k, v in os.environ.items() if not k.startswith('OPT2_')}
            env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', OPT2_DATA=self.data, OPT2_LOGS=run, CUDA_VISIBLE_DEVICES='-1',
                       OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
            sfx = month_sfx(c['month'])
            if sfx:
                env['OPT2_ODSFX'] = sfx
            if c['k'] == 0.5:
                env['OPT2_BUS_SD'] = '0.028'                 # 콘솔 격자(stress_worst_final, worst_cc1)와 같은 설정
            p = subprocess.Popen(cmd, cwd=PROJ, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                out, _ = p.communicate(timeout=self.budget)
            except subprocess.TimeoutExpired:
                kill_tree(p)
                p.communicate()
                job.update(state='timeout', sec=round(time.monotonic() - t0, 1), note=f'{self.budget:.0f}초 안에 못 끝나 멈춤: 콘솔 셈 값(ref)으로 안내')
                return
            sec = round(time.monotonic() - t0, 1)
            with open(os.path.join(run, 'eval.log'), 'w', encoding='utf-8') as f:
                f.write(mask(out.decode('utf-8', 'replace')))
            if p.returncode != 0:
                job.update(state='failed', sec=sec, note='평가기 오류', log=mask(out.decode('utf-8', 'replace'))[-800:])
                return
            g = {}
            with open(os.path.join(run, f'stress_{tag}_{NT_KOR[c["nt"]]}.csv'), encoding='utf-8-sig', newline='') as f:
                for r in csv.DictReader(f):
                    g[r['scen']] = r
            b, f = g['base'], g[plan]
            res = {'cond': {k: c[k] for k in ('nt', 'scale', 'cancel', 'add', 'month', 'plan')}, 'kind': 'run',
                   'label': f'직접 계산(밤 {c["nights"]}개)', 'base': {m: fnum(b.get(m)) for m in EVAL_COLS},
                   'plan': {m: fnum(f.get(m)) for m in EVAL_COLS}, 'cost': self.scen.cost(c['plan'], c['add']) if self.scen.ok() else None,
                   'se': {m: fnum(f.get('se_' + m)) for m in ('mean_wait', 'J_user', 'stranded')}, 'k': c['k'],
                   'nights': c['nights'], 'sec': sec, 'plan_name': plan}
            with self.lock:
                bb = max(0.02, (sec - self.timing['a']) / (max(1.0, c['scale']) * 2 * c['nights'] * 4 / self.workers))
                self.timing['b'] = round(0.5 * self.timing['b'] + 0.5 * bb, 4)
                self.cache[self.key(c)] = res
                self._write(self.tpath, self.timing)
                self._write(self.cpath, self.cache)
            job.update(state='done', sec=sec, result=res, source='run')
        except Exception as e:
            job.update(state='failed', note=f'{type(e).__name__}: {mask(str(e))[:200]}')
        finally:
            with self.lock:
                self.running = None

    def view(self, job):
        v = {k: job.get(k) for k in ('id', 'state', 'cond', 'est_s', 'sec', 'note', 'source', 'result', 'ref', 'log') if k in job}
        if job['state'] == 'running':
            v['elapsed_s'] = round(time.monotonic() - job['_t0'], 1)
        return v

    def get(self, i):
        job = self.jobs.get(i)
        if not job:
            raise ApiError(404, '그런 작업 번호 없음')
        return self.view(job)

    def precomputed(self, q):
        """미리 돌린 격자(콘솔이 쓰는 stress_worst_*.csv, 800밤, 400밤)에서 현행과 고른 안 줄: 분석 질의"""
        nt = q.get('nt', 'wd')
        fam = q.get('plan', 'final')
        add, month = toint(q.get('add') or 0), str(q.get('month') or 'base')
        if nt not in ('wd', 'he') or fam not in ('final', 'tt') or add not in LEVELS:
            raise ApiError(400, 'nt, plan, add(0, 20, …, 160) 확인')
        if add:
            if month != 'base':
                raise ApiError(404, '운행 추가 격자는 8~10월 수요(base)만')
            fn = f'stress_worst_cc1_{NT_KOR[nt]}.csv'
        else:
            pre = {'base': '', 'cy12': 'cy12_', '202512': 'cm202512_'}.get(month)
            if pre is None:
                raise ApiError(404, '이 달은 미리 돌린 격자가 없음(콘솔은 달 차이를 더해 어림)')
            fn = f'stress_worst_final_{pre}{NT_KOR[nt]}.csv'
        path, plan = os.path.join(self.res, fn), plan_name(self.finals, nt, fam, add)
        if not os.path.exists(path):
            raise ApiError(404, '결과 파일 없음: ' + fn)
        try:
            with open(path[:-4] + '.txt', encoding='utf-8') as f:
                head = f.readline()
        except OSError:
            head = ''
        rows = self.an.stress_rows(path, ['base', plan])
        by = defaultdict(dict)
        for r in rows:
            by[(r['scale'], r['cancel'])][r['scen']] = r
        out = [{'scale': s, 'cancel': c, 'base': {m: g['base'].get(m) for m in EVAL_COLS}, 'plan': {m: g[plan].get(m) for m in EVAL_COLS},
                'se': {m: g[plan].get('se_' + m) for m in ('mean_wait', 'J_user', 'stranded')}}
               for (s, c), g in sorted(by.items()) if 'base' in g and plan in g]
        mk, mn = re.search(r'\bk ([0-9.]+)', head), re.search(r'(\d+)밤', head)
        return {'nt': nt, 'plan': fam, 'plan_name': plan, 'add': add, 'month': month, 'src': fn, 'engine': self.an.engine,
                'k': fnum(mk[1]) if mk else None, 'nights': int(mn[1]) if mn else None, 'rows': out}


# ---------------- 정적 파일(serve.py와 같은 규칙: FastAPI 판이 씀) ----------------
def translate_path(urlpath, root=APP):
    """http.server.SimpleHTTPRequestHandler.translate_path와 같은 셈(폴더 밖으로 못 나감)"""
    path = urlpath.split('?', 1)[0].split('#', 1)[0]
    trailing = path.rstrip().endswith('/')
    try:
        path = urllib.parse.unquote(path, errors='surrogatepass')
    except UnicodeDecodeError:
        path = urllib.parse.unquote(path)
    path = posixpath.normpath(path)
    out = root
    for w in filter(None, path.split('/')):
        if os.path.dirname(w) or w in (os.curdir, os.pardir):
            continue
        out = os.path.join(out, w)
    return out + ('/' if trailing else '')


STATIC_DENY_DIRS = {'__pycache__', '만들기', 'node_modules'}
STATIC_DENY_EXT = {'.py', '.pyc', '.pyo', '.bat', '.cmd', '.ps1', '.sh', '.sqlite', '.db', '.log'}


def static_denied(urlpath):
    """웹 앱 폴더 안이어도 내보내지 않는 것(두 판 같음): 파이썬 캐시(.pyc에 이 컴퓨터 경로가 들어감), 만들기 스크립트, 실행 파일,
    점으로 시작하는 이름, Windows가 같은 파일로 여는 꼴(':'이 든 이름(::$DATA 스트림), 끝 점, 끝 공백), UTF-8이 아닌 주소"""
    p = urlpath.split('?', 1)[0].split('#', 1)[0]
    try:
        p = urllib.parse.unquote(p, errors='strict')
    except UnicodeDecodeError:
        return True
    segs = [w for w in p.replace('\\', '/').split('/') if w]
    for w in segs:
        if w in STATIC_DENY_DIRS or w.startswith('.') or ':' in w or w != w.rstrip('. ') or '\0' in w:
            return True
    return bool(segs) and posixpath.splitext(segs[-1])[1].lower() in STATIC_DENY_EXT


def guess_type(path):
    em = APPSERVE.Handler.extensions_map
    ext = posixpath.splitext(path)[1]
    if ext in em:
        return em[ext]
    if ext.lower() in em:
        return em[ext.lower()]
    return mimetypes.guess_type(path)[0] or 'application/octet-stream'


class Static:
    """정적 응답 하나: body(바이트) 또는 file=(경로, 시작, 길이)"""

    def __init__(self, code, ctype=None, body=b'', file=None, headers=None):
        self.code, self.ctype, self.body, self.file, self.headers = code, ctype, body, file, dict(headers or {})


def static_resolve(urlpath, accept_gzip, rng):
    """serve.py Handler와 같은 규칙: 폴더 목록 없음('/'만 index.html), 없는 파일은 .gz로(못 받으면 풀어서), Range(지도 pmtiles)"""
    if urlpath.split('?', 1)[0] == '/__owllab':
        return Static(200, 'text/plain; charset=utf-8', APPSERVE.MARK.encode('ascii'))
    if static_denied(urlpath):
        return Static(404)
    path = translate_path(urlpath)
    if os.path.isdir(path):
        if urllib.parse.urlsplit(urlpath).path != '/':
            return Static(404)
        path = next((os.path.join(path, i) for i in ('index.html', 'index.htm') if os.path.isfile(os.path.join(path, i))), None)
        if path is None:
            return Static(404)
    if path.endswith('/'):
        return Static(404)
    if not os.path.exists(path) and os.path.isfile(path + '.gz'):
        with open(path + '.gz', 'rb') as fz:
            raw = fz.read()
        return Static(200, guess_type(path), raw if accept_gzip else gzip.decompress(raw), headers={'Content-Encoding': 'gzip'} if accept_gzip else {})
    if not os.path.isfile(path):
        return Static(404)
    size = os.path.getsize(path)
    if rng:
        m = re.match(r'bytes=(\d{0,15})-(\d{0,15})$', rng.strip())      # 아주 긴 수는 무시(전체로 답함)
        if m:
            a, b = m.group(1), m.group(2)
            if a == '':
                start, end = max(0, size - int(b or 0)), size - 1
            else:
                start, end = int(a), (int(b) if b else size - 1)
            end = min(end, size - 1)
            if start > end:
                return Static(416)
            return Static(206, guess_type(path), file=(path, start, end - start + 1),
                          headers={'Content-Range': f'bytes {start}-{end}/{size}', 'Accept-Ranges': 'bytes'})
    return Static(200, guess_type(path), file=(path, 0, size))


def static_headers(st):
    """serve.py end_headers와 같은 머리(쪽(HTML)에만 CSP)"""
    h = dict(st.headers)
    if st.ctype:
        h['Content-Type'] = st.ctype
    h['Cache-Control'] = 'no-cache'
    h['X-Content-Type-Options'] = 'nosniff'
    if (st.ctype or '').lower().startswith('text/html'):
        h['Content-Security-Policy'] = APPSERVE.CSP
    return h


def file_chunks(path, start, length, size=1 << 16):
    with open(path, 'rb') as f:
        f.seek(start)
        left = length
        while left > 0:
            buf = f.read(min(size, left))
            if not buf:
                break
            left -= len(buf)
            yield buf


# ---------------- 앱과 API ----------------
class Config:
    def __init__(self, **kw):
        self.port, self.lan, self.db = 8800, None, os.path.join(HERE, 'db')
        self.nights, self.replay, self.at, self.speed = NIGHTS, '20261205_밤', '01:30', 1.0
        self.live, self.live_cap, self.live_pos_cap = False, 300, 20
        self.transit = os.path.join(APP, 'data', 'transit.json.gz')
        self.console = os.path.join(APP, 'data', 'console.json')
        self.metrics = os.path.join(APP, 'data', 'console_metrics.json')
        self.fare = os.path.join(APP, 'data', 'fare_offset.json')
        self.opt2_data, self.opt2_res = OPT2_DATA, OPT2_RES
        self.eval_py, self.eval_script, self.eval_workers, self.eval_budget, self.final = None, None, 4, 90.0, {}
        self.duckdb = True
        self.__dict__.update(kw)


class App:
    def __init__(self, cfg, live_key=None, live_fetch=None, bike_key=None, bike_fetch=None):
        os.makedirs(cfg.db, exist_ok=True)
        self.cfg = cfg
        self.an = Analytics(cfg.duckdb)
        self.dongs = Dongs(cfg.console)
        self.anon = AnonLog(os.path.join(cfg.db, 'anon.sqlite'), self.dongs, self.an)
        self.users = Users(os.path.join(cfg.db, 'users.sqlite'))
        try:
            self.replay = Replay(cfg.nights, cfg.replay, cfg.at, cfg.speed)
        except (OSError, ValueError) as e:       # 공개 저장소처럼 밤 기록(원자료)이 없으면 재생만 끄고 나머지는 켬
            self.replay = None
            say(f'[알림] 재생할 밤 기록({cfg.replay})을 읽지 못해({type(e).__name__}) 재생 도착, 위치, GTFS-RT는 끕니다. '
                '밤 기록은 원자료라 공개 저장소에 없습니다. 실시간은 --live(키 필요)로.')
        self.live = Live(live_key, cfg.db, cfg.live_cap, cfg.live_pos_cap, live_fetch) if cfg.live else None
        self.bikes = BikeLive(bike_key, cfg.db, fetch=bike_fetch) if cfg.live and (bike_key or bike_fetch) else None
        self.scen = Scenario(cfg.metrics, cfg.fare)
        self.eval = Evaluator(cfg, final_plans(cfg.opt2_res, cfg.final), self.scen, self.an)
        self.gtfs = GtfsRt()
        self.hosts = set()

    def close(self):
        self.anon.close()
        self.users.close()
        self.an.close()

    def caps(self, loopback):
        """GET /data/api.json: 앱과 콘솔이 쓸 수 있는 기능만"""
        api = ['log'] + (['arrivals', 'positions'] if self.replay or self.live else []) + ['account']
        if self.bikes:
            api.append('bikes')
        if self.scen.ok():
            api.append('scenario')
        if loopback:
            api.append('agg')               # 익명 기록 집계(GET /api/log/agg)는 서버 컴퓨터에서만
            if self.eval.usable():
                api.append('eval')
            if self.gtfs.mod and self.replay:
                api.append('gtfs-rt')
        return {'v': 1, 'api': api}

    def status(self, loopback):
        r = self.replay
        out = {'mode': 'live' if self.live else ('replay' if r else 'none'), 'engine': self.an.engine,
               'replay': {'night': r.night, 'clock': iso(r.clock()), 'speed': r.speed, 'from': iso(r.t_first), 'to': iso(r.t_last)} if r else None,
               'anon': {'k': AnonLog.K, 'keep_days': AnonLog.KEEP, 'window_days': AnonLog.WIN}, 'api': self.caps(loopback)['api']}
        if loopback:
            out['eval'] = self.eval.info()
        if self.live:
            out['live'] = self.live.info()
        return out

    def _clock(self, q, fb=None):
        if self.replay is None:
            raise ApiError(503, '재생할 밤 기록이 없어요(원자료라 공개 저장소에는 없음)' + (f', 실시간도 안 됨: {fb}' if fb else ''))
        return self.replay.clock(q.get('at'))

    def arrivals(self, q):
        """앱 약속(js/arrival.js): {route, stop, at: 잰 시각(epoch ms, 재생도 지금), arr: [남은 초, 가까운 차부터]} + 덧붙인 칸.
        stop이 없으면 노선 단위 {route, at, stops: {ARS: [남은 초]}}"""
        name, rid = route_of(q.get('route'))
        stop = str(q.get('stop') or '').strip()
        if stop and not re.fullmatch(r'\d{1,12}', stop):
            raise ApiError(400, 'stop은 정류소 ARS 번호(16012) 또는 정류소 ID')
        known = self.replay.stops.get(name) if self.replay else None
        if stop and known is not None and stop not in known:
            raise ApiError(404, '이 노선에 없는 정류소')           # 실시간 호출 전에 걸러 하루 상한을 아낌
        out = {'route': name, 'route_id': rid, 'stop': stop or None, 'at': int(time.time() * 1000)}
        fb = None
        if self.live and q.get('mode') != 'replay':
            items, err, cached = self.live.get('arr', rid)
            if err is None:
                clk = now()
                rows = defaultdict(list)
                for it in items:
                    x = tuple(str(it.get(k) if it.get(k) is not None else '') for k in AF)
                    for key in ({x[3], x[1]} if stop else {x[3]}):
                        rows[key].append(x)
                t_obs = ptime(str(items[0].get('mkTm') or '')) if items else None
                t_obs = min(t_obs or clk, clk)
                out.update(mode='live', clock=iso(clk), cached=cached)
                if not stop:
                    return dict(out, stops={a: [b['eta_s'] for b in merge_obs([(t_obs, rs)], clk)[0]] for a, rs in sorted(rows.items()) if a and a != '0'})
                if items and stop not in rows:
                    raise ApiError(404, '이 노선에 없는 정류소')
                return self._one(out, merge_obs([(t_obs, rows.get(stop, []))], clk), clk, '운행 정보 없음')
            fb = err
        clk = self._clock(q, fb)
        out.update(mode='replay', night=self.replay.night, clock=iso(clk))
        if fb:
            out['fallback'] = fb
        if not stop:
            return dict(out, stops={a: [b['eta_s'] for b in merge_obs(obs, clk)[0]] for a, obs in self.replay.arrivals_all(name, clk).items()})
        return self._one(out, merge_obs(self.replay.arrivals(name, stop, clk), clk), clk, '기록 없음')

    @staticmethod
    def _one(out, merged, clk, none_msg):
        buses, status, row, t_near = merged
        out.update(arr=[b['eta_s'] for b in buses], buses=buses, status=status if row else none_msg,
                   obs=iso(t_near), age_s=abs(int((clk - t_near).total_seconds())) if t_near else None,
                   stop_name=row[2] if row else None, st_id=row[1] if row else None, ars=row[3] if row else None)
        return out

    def positions(self, q):
        name, rid = route_of(q.get('route'))
        out = {'route': name, 'route_id': rid, 'at': int(time.time() * 1000)}
        fb = None
        if self.live and q.get('mode') != 'replay':
            items, err, cached = self.live.get('pos', rid)
            if err is None:
                return dict(out, mode='live', clock=iso(now()), cached=cached, status=None if items else '운행 중인 차 없음',
                            vehicles=[veh_json(v, None) for v in items])
            fb = err
        clk = self._clock(q, fb)
        t_obs, vs = self.replay.positions(name, clk)
        age = int((clk - t_obs).total_seconds()) if t_obs else None
        out.update(mode='replay', night=self.replay.night, clock=iso(clk), obs=iso(t_obs), age_s=age, status=None, vehicles=[])
        if t_obs is None or age > 900:
            out['status'] = '기록 없음(이 시각 앞 15분 안에 위치 관측이 없음)'
        else:
            out['vehicles'] = [veh_json(v, self.replay.est(v['vehId'], clk)) for v in vs]
            out['status'] = None if vs else '운행 중인 차 없음'
        if fb:
            out['fallback'] = fb
        return out


class Req:
    """HTTP 틀과 상관없는 요청: headers는 소문자 이름"""

    def __init__(self, method, path, query=None, headers=None, body=b'', loopback=True):
        self.method, self.path, self.query, self.headers, self.body, self.loopback = method, path, query or {}, headers or {}, body, loopback

    def json(self, strict=True):
        if not self.body:
            return {}
        ct = (self.headers.get('content-type') or '').split(';')[0].strip().lower()
        if ct not in (('application/json',) if strict else ('application/json', 'text/plain')):
            raise ApiError(415, 'JSON으로 보내 주세요(Content-Type: application/json)')
        try:
            return json.loads(self.body.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, 'JSON이 아님')

    def token(self):
        c = http.cookies.SimpleCookie()
        try:
            c.load(self.headers.get('cookie') or '')
        except http.cookies.CookieError:
            return None
        return c[COOKIE].value if COOKIE in c else None


class Resp:
    def __init__(self, code, body=b'', ctype='application/json; charset=utf-8', cookies=()):
        self.code, self.body, self.ctype, self.cookies = code, body, ctype, list(cookies)


def J(code, obj, cookies=()):
    return Resp(code, json.dumps(jsafe(obj), ensure_ascii=False, allow_nan=False).encode('utf-8'), cookies=cookies)


class Api:
    """/api/* 와 /data/api.json: server.py와 server_std.py가 같이 씀"""

    def __init__(self, app):
        self.app = app

    def handle(self, req):
        try:
            return self._route(req)
        except ApiError as e:
            return J(e.code, {'error': e.msg})
        except Exception as e:
            say(f'[오류] {req.path} {type(e).__name__}: {mask(str(e))[:200]}')
            return J(500, {'error': '서버 오류'})

    @staticmethod
    def same_origin(req):
        """다른 출처의 POST, DELETE 막기. 앱은 referrerPolicy no-referrer라 같은 출처여도 Origin이 null로 옴 →
        Sec-Fetch-Site가 있으면 그것으로(same-origin만), 없으면(HTTP LAN 주소에서는 안 보냄) Origin이 없거나 null이거나 이 주소일 때만.
        본문은 모두 application/json만 받아 다른 출처는 사전 확인(preflight)에서 막힘"""
        sfs = (req.headers.get('sec-fetch-site') or '').strip().lower()
        if sfs:
            return sfs in ('same-origin', 'none')
        o = (req.headers.get('origin') or '').strip().lower()
        return o in ('', 'null', 'http://' + (req.headers.get('host') or '').strip().lower())

    def _user(self, req):
        u = self.app.users.who(req.token())
        if not u:
            raise ApiError(401, '로그인이 필요해요')
        return u

    def _route(self, req):
        app, m, q = self.app, req.method, req.query
        path = req.path.rstrip('/') or '/'
        if m not in ('GET', 'POST', 'DELETE'):
            raise ApiError(405, 'GET, POST, DELETE만')
        if (m, path) == ('GET', '/data/api.json'):
            return J(200, app.caps(req.loopback))
        if m in ('POST', 'DELETE') and not self.same_origin(req):
            raise ApiError(403, '다른 출처의 요청은 받지 않음')
        if (m, path) == ('GET', '/api/status'):
            return J(200, app.status(req.loopback))
        if (m, path) == ('POST', '/api/log'):
            if not app.anon.allow():
                raise ApiError(429, '잠시 뒤에 다시')
            app.anon.add(app.anon.clean(req.json(strict=True)))
            return Resp(204)
        if (m, path) == ('GET', '/api/log/agg'):
            if not req.loopback:     # 10건 미만 가림은 표 하나를 읽을 때만 지켜 줌: 기록을 넣거나 주마다 견줘 빼 보는 것은 못 막아 집계는 서버 컴퓨터에서만
                raise ApiError(403, '익명 기록 집계는 서버 컴퓨터(127.0.0.1)에서만')
            mode, nt, by = q.get('mode', 'taxi'), q.get('nt'), q.get('by', 'md')
            if mode not in MODES or nt not in ('wd', 'he') or by not in ('md', 'ck'):
                raise ApiError(400, 'mode는 수단 하나(taxi 등), nt는 wd 또는 he, by는 md 또는 ck: 섞은 합은 내보내지 않음')
            return J(200, app.anon.agg(mode, nt, by))
        if path in ('/api/arrivals', '/api/positions', '/api/bikes') and not self.same_origin(req):
            raise ApiError(403, '다른 출처의 요청은 받지 않음')          # 다른 사이트가 실시간 호출 한도를 쓰지 못하게
        if (m, path) == ('GET', '/api/arrivals'):
            return J(200, app.arrivals(q))
        if (m, path) == ('GET', '/api/positions'):
            return J(200, app.positions(q))
        if (m, path) == ('GET', '/api/bikes'):
            if not app.bikes:
                raise ApiError(404, '따릉이 실시간은 서버를 실시간 모드(키 있음)로 켰을 때만')
            nos = [x for x in str(q.get('no') or '').split(',') if re.fullmatch(r'\d{1,6}', x)][:10]
            if not nos:
                raise ApiError(400, 'no는 대여소 번호(2112) 쉼표로 10개까지')
            return J(200, app.bikes.get(nos))
        if (m, path) == ('POST', '/api/scenario'):
            return J(200, app.scen.eval(req.json(strict=True)))
        if path.startswith('/api/eval') or path == '/api/precomputed':
            return self._eval(req, m, path, q)
        if path.startswith('/api/gtfs-rt/'):
            if not req.loopback:
                raise ApiError(403, '실시간 피드(GTFS-Realtime)는 서버 컴퓨터(127.0.0.1)에서만: 공개 피드가 아님')
            return self._gtfs(m, path, q)
        if path.startswith('/api/auth/'):
            return self._auth(req, m, path)
        if path == '/api/watch' or path.startswith('/api/watch/'):
            return self._watch(req, m, path, q)
        if (m, path) == ('GET', '/api/inbox'):
            uid, _ = self._user(req)
            items = app.users.inbox(uid)
            return J(200, {'items': items, 'unseen': sum(1 for x in items if not x['seen'])})
        if (m, path) == ('POST', '/api/inbox/seen'):
            uid, _ = self._user(req)
            ids = req.json(strict=True).get('ids')
            app.users.seen(uid, ids if isinstance(ids, list) else None)
            return J(200, {'ok': True})
        raise ApiError(404, '없는 주소')

    def _eval(self, req, m, path, q):
        ev = self.app.eval
        if (m, path) == ('GET', '/api/precomputed'):
            return J(200, ev.precomputed(q))
        if not req.loopback:
            raise ApiError(403, '재평가는 서버 컴퓨터(127.0.0.1)에서만')
        if (m, path) == ('POST', '/api/eval'):
            if not ev.usable():
                raise ApiError(503, '재평가 입력(가공 자료, 최종 안 결과)이 없어요: 공개 저장소에는 없음')
            job = ev.submit(req.json(strict=True))
            return J({'running': 202, 'busy': 429}.get(job['state'], 200), ev.view(job))
        mm = re.fullmatch(r'/api/eval/(\d{1,9})', path)
        if m == 'GET' and mm:
            return J(200, ev.get(int(mm[1])))
        raise ApiError(404, '없는 주소')

    def _gtfs(self, m, path, q):
        g, r = self.app.gtfs, self.app.replay
        kind = path[len('/api/gtfs-rt/'):]
        if m != 'GET' or kind not in GtfsRt.KIND:
            raise ApiError(404, '없는 주소(vehicle-positions, trip-updates, feed)')
        if not g.mod:
            raise ApiError(503, 'GTFS-Realtime 재생기를 못 읽음')
        if r is None:
            raise ApiError(503, '재생할 밤 기록이 없어 GTFS-Realtime 피드를 만들지 못함')
        t = (r.clock(q.get('at')) - r.d0).total_seconds()
        date = q.get('date')
        if date and date != 'today' and not re.fullmatch(r'\d{8}', date):
            raise ApiError(400, 'date는 today 또는 YYYYMMDD')
        logs = self.app.cfg.nights
        try:
            if q.get('format') == 'json':
                return J(200, g.feed(r.night[:8], t, kind, logs, True, date))
            return Resp(200, g.feed(r.night[:8], t, kind, logs, False, date), 'application/x-protobuf')
        except (OSError, ValueError, KeyError) as e:
            raise ApiError(404, f'피드를 만들지 못함({type(e).__name__})')

    def _auth(self, req, m, path):
        users = self.app.users
        if (m, path) in (('POST', '/api/auth/register'), ('POST', '/api/auth/login')):
            j = req.json(strict=True)
            login, pw = str(pick(j, 'id', 'login') or '').strip().lower(), pick(j, 'pw', 'password')
            if path.endswith('register'):
                if j.get('over14') is not True:
                    raise ApiError(400, '만 14세 이상만 가입할 수 있어요(over14: true)')
                uid, code = users.register(login, pw), 201
            else:
                uid, code = users.check(login, pw), 200
                if not uid:
                    raise ApiError(401, '아이디 또는 비밀번호가 맞지 않아요')
            tok = users.new_session(uid)
            return J(code, {'ok': True, 'id': login}, [cookie(tok, users.SESSION_DAYS * 86400)])
        if (m, path) == ('POST', '/api/auth/logout'):
            users.logout(req.token())
            return J(200, {'ok': True}, [cookie('', 0)])
        if (m, path) == ('GET', '/api/auth/me'):
            return J(200, {'id': self._user(req)[1]})
        if (m, path) == ('DELETE', '/api/auth/me'):
            users.delete(self._user(req)[0])
            return J(200, {'ok': True, 'deleted': True}, [cookie('', 0)])
        raise ApiError(404, '없는 주소')

    def _watch(self, req, m, path, q):
        app = self.app
        uid, _ = self._user(req)
        if (m, path) == ('GET', '/api/watch'):
            ws = app.users.watches(uid)
            for w in ws:
                w.pop('uid', None)
                w['o_name'], w['d_name'] = app.dongs.name.get(w['o']), app.dongs.name.get(w['d'])
            return J(200, {'items': ws})
        if (m, path) == ('POST', '/api/watch'):
            j = req.json(strict=True)
            o, d = app.dongs.code(pick(j, 'o', 'from')), app.dongs.code(pick(j, 'd', 'to'))
            if not o or not d or o == d:
                raise ApiError(400, '출발과 도착은 서로 다른 서울 행정동 코드(8자리)')
            t0, t1 = slot_of(pick(j, 't0', 'from_slot')), slot_of(pick(j, 't1', 'to_slot'))
            if t0 == t1:
                raise ApiError(400, '시각대 t0과 t1이 같음')
            wid = app.users.add_watch(uid, o, d, t0, t1)
            return J(201, {'id': wid, 'o': o, 'd': d, 't0': t0, 't1': t1, 'o_name': app.dongs.name.get(o), 'd_name': app.dongs.name.get(d)})
        mm = re.fullmatch(r'/api/watch/(\d{1,9})', path)
        if m == 'DELETE' and (mm or q.get('id')):
            wid = toint(mm[1] if mm else q.get('id'))
            if not app.users.del_watch(uid, wid):
                raise ApiError(404, '그런 관심 구간 없음')
            return J(200, {'ok': True})
        raise ApiError(404, '없는 주소')


def is_api(path):
    p = path.split('?', 1)[0]
    return p.startswith('/api/') or p == '/data/api.json'


# ---------------- 켜기, 끄기, 명령 ----------------
def lan_ip():
    """같은 와이파이에서 보이는 이 컴퓨터 주소(사설 IPv4): UDP connect는 경로만 고르고 아무것도 보내지 않음"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('192.0.2.1', 9))
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    a = ipaddress.ip_address(ip)
    return ip if a.is_private and not a.is_loopback else None


def hosts_for(port, lan):
    return {h + x for h in ('127.0.0.1', 'localhost', '[::1]') + ((lan,) if lan else ()) for x in ('', f':{port}')}


def chores_once(app, st):
    """날이 바뀌었으면 90일 지난 익명 기록을 지우고, 시간표 파일이 바뀌었으면 알림을 만듦"""
    d = now().date()
    if d != st.get('day'):
        n = app.anon.purge(d)
        st['day'] = d
        if n:
            say(f'90일 지난 익명 기록 {n}줄을 지웠어요')
    sig = file_sig(app.cfg.transit)
    if sig and sig != st.get('sig'):
        notify(app.cfg.db, app.cfg.transit, app.users, app.dongs)
        st['sig'] = sig


def chores(app, every=600):
    """시작할 때 한 번, 그 뒤 10분마다 chores_once"""
    st = {}
    while True:
        try:
            chores_once(app, st)
        except Exception as e:
            say(f'[오류] 정리 작업 {type(e).__name__}: {mask(str(e))[:200]}')
        time.sleep(every)


def banner(app, port, kind):
    cfg = app.cfg
    url = f'http://127.0.0.1:{port}/index.html'
    say(f'[{kind}] 열었어요: {url} (막차계산기), http://127.0.0.1:{port}/console.html (콘솔)')
    if cfg.port and port != cfg.port:
        say(f'  {cfg.port}번은 다른 프로그램이 써서 {port}번으로 열었어요.')
    if cfg.lan:
        say(f'[주의] 같은 와이파이의 폰에서 http://{cfg.lan}:{port}/index.html 로 열 수 있어요.')
        say('       HTTPS가 아니라 오가는 내용이 암호화되지 않습니다(시연 전용). 실제 비밀번호는 쓰지 마세요.')
        say('       처음 켤 때 Windows 방화벽 창이 뜨면 개인 네트워크만 허용해 주세요. 재평가(/api/eval)는 이 컴퓨터에서만 됩니다.')
    r = app.replay
    if app.live:
        say(f'실시간 모드: 서울시 버스 API(노선 단위, 30초 보관, 하루 {cfg.live_cap}회, 위치 {cfg.live_pos_cap}회까지, '
            + (f'넘으면 재생 {r.night})' if r else '넘으면 그날은 도착과 위치 없음, 재생할 밤 기록 없음)'))
    elif r:
        say(f'재생 모드: {r.night} {r.at:%H:%M}부터 {r.speed:g}배로 흐름(기록 {r.t_first:%H:%M}~{r.t_last:%H:%M}, 끝나면 다시)')
    else:
        say('재생할 밤 기록이 없어 도착과 위치는 끕니다(나머지는 됩니다).')
    ev = app.eval
    say(f'분석 질의: {app.an.engine}, 재평가: 현행 vs 최종 안 {ev.finals}, 기본 {ev.auto_nights()}밤, 일꾼 {ev.workers}, {ev.budget:.0f}초 넘으면 콘솔 셈 값')
    say('이 창을 닫으면 멈춥니다.')
    return url


def main(argv, run, kind, duckdb_default):
    """명령줄: run(app, cfg, open_browser)이 서버를 켬(server.py, server_std.py가 줌)"""
    argv = list(argv)
    cmd = argv.pop(0) if argv and argv[0] in ('notify', 'seed-demo', 'purge') else 'serve'
    ap = argparse.ArgumentParser(prog=f'{kind} {cmd}' if cmd != 'serve' else kind)
    ap.add_argument('--db', default=os.path.join(HERE, 'db'))
    if cmd == 'notify':
        ap.add_argument('--demo', action='store_true')
    elif cmd == 'seed-demo':
        ap.add_argument('--n', type=int, default=6000)
        ap.add_argument('--clear', action='store_true')
    elif cmd == 'serve':
        ap.add_argument('--port', type=int, default=8800)
        ap.add_argument('--lan', nargs='?', const='auto', default=None)
        ap.add_argument('--replay', default='20261205_밤')
        ap.add_argument('--at', default='01:30')
        ap.add_argument('--speed', type=float, default=1.0)
        ap.add_argument('--live', action='store_true')
        ap.add_argument('--live-cap', type=int, default=300)
        ap.add_argument('--live-pos-cap', type=int, default=20)
        ap.add_argument('--eval-workers', type=int, default=4)
        ap.add_argument('--final', default='', help='최종 안 바꾸기: wd=<안>,he=<안>')
        ap.add_argument('--open', action='store_true', help='켠 뒤 기본 브라우저로 막차계산기를 엶')
    a = ap.parse_args(argv)
    os.makedirs(a.db, exist_ok=True)
    cfg = Config(db=a.db, duckdb=duckdb_default)
    if cmd in ('notify', 'seed-demo', 'purge'):
        dongs = Dongs(cfg.console)
        if cmd == 'notify':
            users = Users(os.path.join(a.db, 'users.sqlite'))
            notify(a.db, cfg.transit, users, dongs, demo=a.demo)
            return 0
        anon = AnonLog(os.path.join(a.db, 'anon.sqlite'), dongs, Analytics(False))
        if cmd == 'purge':
            say(f'90일 지난 익명 기록 {anon.purge()}줄을 지웠어요')
        elif a.clear:
            say(f'시연용 익명 기록 {anon.clear_demo()}줄을 지웠어요')
        else:
            say(f'시연용 익명 기록 {seed_demo(anon, dongs, a.n)}건을 넣었어요(집계 창의 마지막 4주, 시연용 표시)')
        return 0
    final = dict(x.split('=', 1) for x in a.final.split(',') if '=' in x)
    cfg = Config(db=a.db, port=a.port, replay=a.replay, at=a.at, speed=a.speed, live_cap=a.live_cap, live_pos_cap=a.live_pos_cap,
                 eval_workers=a.eval_workers, final=final, duckdb=duckdb_default)
    if a.lan:
        ip = lan_ip() if a.lan == 'auto' else a.lan
        try:
            ok = ip and ipaddress.ip_address(ip).is_private and not ipaddress.ip_address(ip).is_loopback
        except ValueError:
            ok = False
        if not ok:
            say('같은 와이파이용 사설 주소를 찾지 못했어요. --lan 192.168.x.x 처럼 직접 적어 주세요.')
            return 1
        cfg.lan = ip
    key = bkey = None
    if a.live:
        key = NB.read_key() if os.path.exists(NB.KEYFILE) else None     # 키는 이 프로세스 안에서만 씀(화면이나 파일에 남기지 않음)
        try:
            CD = _load('owl_citydata_logger', os.path.join(SCRIPTS, 'citydata_logger.py'))   # 서울 열린데이터 키(따릉이)
            bkey = CD.read_seoul_key() if os.path.exists(CD.KEYFILE) else None
        except Exception:
            bkey = None
        if not bkey:
            say('서울 열린데이터 키가 없어 따릉이 실시간은 끕니다.')
        if key:
            _SECRETS.add(key)
            cfg.live = True
        else:
            say('api key.txt에서 키를 찾지 못해 재생 모드로 켭니다.')
    say(f'재생 자료({cfg.replay}) 읽는 중 …')
    app = App(cfg, live_key=key, bike_key=bkey)
    threading.Thread(target=chores, args=(app,), daemon=True).start()
    try:
        return run(app, cfg, a.open)
    finally:
        app.close()
