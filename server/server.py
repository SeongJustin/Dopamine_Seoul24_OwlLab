# -*- coding: utf-8 -*-
"""올빼미랩 시연 서버: FastAPI + uvicorn 판(FastAPI 서버, 분석 질의용 DuckDB, 익명 검색 기록용 SQLite).
막차계산기와 콘솔(웹 앱 폴더 docs/app/)을 serve.py 규칙(.gz 대체, MIME, Range, CSP, Host 검사) 그대로 같은 주소에서 내보내고
/api/* 를 받음. 꾸러미가 없는 컴퓨터에서는 server_std.py(표준 라이브러리 판: 주소와 응답이 같음).
사용
  python server.py [--port 8800] [--lan [IP]] [--replay 20261205_밤] [--at 01:30] [--speed 1] [--live] [--open]
  python server.py notify [--demo]
  python server.py seed-demo [--n 6000] [--clear]
  python server.py purge
엔드포인트와 저장하는 것은 같은 폴더 읽어보기.md"""
import os, socket, sys, threading, webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import owl_core as C  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import Response, StreamingResponse  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

LOOP = ('127.0.0.1', '::1')


def _send(r):
    h = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
    if r.code != 204:
        h['Content-Type'] = r.ctype
    resp = Response(content=None if r.code == 204 else r.body, status_code=r.code, headers=h)
    for c in r.cookies:
        resp.headers.append('set-cookie', c)
    return resp


def make_app(app):
    """owl_core.App → FastAPI 앱(문서 쪽 /docs, /openapi.json은 끔)"""
    api = C.Api(app)
    fa = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @fa.middleware('http')
    async def host_guard(request: Request, call_next):
        if (request.headers.get('host') or '').strip().lower() not in app.hosts:
            return Response(status_code=403)          # DNS 리바인딩 막기(serve.py와 같은 규칙 + --lan 주소)
        return await call_next(request)

    async def call(request: Request):
        raw = request.headers.get('content-length')
        if raw is not None:
            n = C.toint(raw)
            if n is None or n < 0:
                return _send(C.J(400, {'error': 'Content-Length 오류'}))
            if n > C.MAX_BODY:
                return _send(C.J(413, {'error': '본문이 너무 큼'}))
        buf = bytearray()
        if request.method in ('POST', 'DELETE'):
            async for chunk in request.stream():
                buf += chunk
                if len(buf) > C.MAX_BODY:
                    return _send(C.J(413, {'error': '본문이 너무 큼'}))
        srv = request.scope.get('server') or ('', 0)
        req = C.Req(request.method, request.url.path, dict(request.query_params), {k.lower(): v for k, v in request.headers.items()},
                    bytes(buf), srv[0] in LOOP)
        r = await run_in_threadpool(api.handle, req)
        C.say(f'{request.method} {request.url.path} {r.code}')       # 주소, 시각, 브라우저 정보, 쿼리 없이 한 줄
        return _send(r)

    @fa.api_route('/api/{rest:path}', methods=['GET', 'POST', 'DELETE'])
    async def api_any(request: Request, rest: str):
        return await call(request)

    @fa.get('/data/api.json')
    async def caps(request: Request):
        return await call(request)

    @fa.api_route('/{rest:path}', methods=['GET', 'HEAD'])
    async def static(request: Request, rest: str):
        if C.is_api(request.url.path):
            return _send(C.J(405, {'error': 'HEAD 안 받음'}))
        raw = request.scope.get('raw_path') or request.url.path.encode('utf-8')
        st = await run_in_threadpool(C.static_resolve, raw.decode('utf-8', 'surrogateescape'),
                                     'gzip' in (request.headers.get('accept-encoding') or ''), request.headers.get('range'))
        h = C.static_headers(st)
        if st.code >= 400:
            return Response(status_code=st.code, headers={'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff'})
        if st.file:
            path, start, length = st.file
            h['Content-Length'] = str(length)
            if request.method == 'HEAD':
                return Response(status_code=st.code, headers=h)
            return StreamingResponse(C.file_chunks(path, start, length), status_code=st.code, headers=h)
        return Response(content=b'' if request.method == 'HEAD' else st.body, status_code=st.code, headers=h)

    return fa


def bind(ip, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)   # 다른 프로그램이 같은 포트를 같이 열지 못하게
    try:
        s.bind((ip, port))
        s.listen(128)
    except OSError:
        s.close()
        raise
    return s


def open_sockets(cfg):
    """127.0.0.1(과 --lan이면 그 주소) 같은 포트: port 0이면 아무 빈 포트"""
    for p in ([0] if cfg.port == 0 else range(cfg.port, cfg.port + 10)):
        try:
            first = bind('127.0.0.1', p)
        except OSError:
            continue
        port = first.getsockname()[1]
        socks = [first]
        if cfg.lan:
            try:
                socks.append(bind(cfg.lan, port))
            except OSError:
                first.close()
                continue
        return socks, port
    raise SystemExit(f'빈 포트를 찾지 못함({cfg.port}~{cfg.port + 9})')


def uv_server(fa):
    # 접속 기록(access log)은 끔: 접속 주소(IP)를 남기지 않음. 앞단 프록시 머리(X-Forwarded-For)도 믿지 않음
    return uvicorn.Server(uvicorn.Config(fa, log_level='warning', access_log=False, server_header=False, proxy_headers=False,
                                         lifespan='off', log_config=None))


def run(app, cfg, open_browser):
    socks, port = open_sockets(cfg)
    app.hosts = C.hosts_for(port, cfg.lan)
    srv = uv_server(make_app(app))
    url = C.banner(app, port, 'FastAPI 판')
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    srv.run(sockets=socks)                     # Ctrl+C로 멈춤
    return 0


if __name__ == '__main__':
    sys.exit(C.main(sys.argv[1:], run, 'server.py', duckdb_default=True))
