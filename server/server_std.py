# -*- coding: utf-8 -*-
"""올빼미랩 시연 서버: 표준 라이브러리 판(fastapi, uvicorn, duckdb가 없는 컴퓨터에서도 켜짐).
주소와 응답은 server.py(FastAPI 판)와 같음(둘 다 owl_core.Api). 정적 파일은 serve.py Handler를 그대로 물려받음.
분석 질의는 DuckDB 대신 파이썬으로 같은 셈.
사용: python server_std.py [server.py와 같은 옵션, 명령]"""
import http.server, os, sys, threading, time, urllib.parse, webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import owl_core as C  # noqa: E402


class Srv(http.server.ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, addr, app, api, loopback):
        self.app, self.api, self.loopback = app, api, loopback
        super().__init__(addr, Handler)

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, TimeoutError)):
            C.say('[오류] 요청 처리 중 ' + type(e).__name__)            # 접속 주소는 찍지 않음


class Handler(C.APPSERVE.Handler):
    timeout = 15                    # 느리게 보내며 연결을 붙잡는 요청 끊기
    server_version = 'OwlLab'
    sys_version = ''
    _api = False

    def parse_request(self):
        self._api = False
        if not http.server.BaseHTTPRequestHandler.parse_request(self):
            return False
        if (self.headers.get('Host') or '').strip().lower() not in self.server.app.hosts:
            self.send_error(403)                       # DNS 리바인딩 막기(serve.py와 같은 규칙 + --lan 주소)
            return False
        self._api = C.is_api(self.path)
        return True

    def end_headers(self):
        if self._api:
            self.send_header('X-Content-Type-Options', 'nosniff')
            http.server.BaseHTTPRequestHandler.end_headers(self)
        else:
            super().end_headers()

    def log_request(self, code='-', size='-'):
        if self._api:                                  # 주소, 시각, 브라우저 정보, 쿼리 없이 한 줄
            C.say(f'{self.command} {urllib.parse.urlsplit(self.path).path} {getattr(code, "value", code)}')

    def log_error(self, *a):
        pass

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self._api:
            return self._do()
        if C.static_denied(self.path):                 # .py, .pyc, __pycache__, 만들기, 점 이름 등은 내보내지 않음(FastAPI 판과 같음)
            return self.send_error(404)
        return super().do_GET()

    def do_HEAD(self):
        if self._api:
            return self._send(C.J(405, {'error': 'HEAD 안 받음'}))
        if C.static_denied(self.path):
            return self.send_error(404)
        return super().do_HEAD()

    def do_POST(self):
        return self._do() if self._api else self.send_error(405)

    def do_DELETE(self):
        return self._do() if self._api else self.send_error(405)

    def _do(self):
        n = C.toint(self.headers.get('Content-Length') or 0)
        if n is None or n < 0:
            return self._send(C.J(400, {'error': 'Content-Length 오류'}))
        if n > C.MAX_BODY:
            self.close_connection = True
            return self._send(C.J(413, {'error': '본문이 너무 큼'}))
        body = self.rfile.read(n) if n else b''
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        hd = {k.lower(): v for k, v in self.headers.items()}
        self._send(self.server.api.handle(C.Req(self.command, u.path, q, hd, body, self.server.loopback)))

    def _send(self, r):
        self.send_response(r.code)
        if r.code != 204:
            self.send_header('Content-Type', r.ctype)
            self.send_header('Content-Length', str(len(r.body)))
        self.send_header('Cache-Control', 'no-store')
        for c in r.cookies:
            self.send_header('Set-Cookie', c)
        self.end_headers()
        if self.command != 'HEAD' and r.code != 204:
            self.wfile.write(r.body)


def serve(app):
    """127.0.0.1(과 --lan이면 그 주소)에 열고 스레드로 돌림 → 서버 목록"""
    cfg, api, first = app.cfg, C.Api(app), None
    for p in ([0] if cfg.port == 0 else range(cfg.port, cfg.port + 10)):
        try:
            first = Srv(('127.0.0.1', p), app, api, True)
            break
        except OSError:
            continue
    if first is None:
        raise SystemExit(f'빈 포트를 찾지 못함({cfg.port}~{cfg.port + 9})')
    port = first.server_address[1]
    srvs = [first] + ([Srv((cfg.lan, port), app, api, False)] if cfg.lan else [])
    app.hosts = C.hosts_for(port, cfg.lan)
    for s in srvs:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    return srvs


def run(app, cfg, open_browser):
    srvs = serve(app)
    url = C.banner(app, srvs[0].server_address[1], '표준 라이브러리 판')
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    for s in srvs:
        s.shutdown()
        s.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(C.main(sys.argv[1:], run, 'server_std.py', duckdb_default=False))
