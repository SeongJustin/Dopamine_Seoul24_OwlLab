# -*- coding: utf-8 -*-
"""막차계산기 열기: 이 폴더를 이 컴퓨터 안에서만 보이는 주소(http://127.0.0.1:포트/)로 열고 브라우저를 띄움.
인터넷 없이 동작함(지도, 시각표, 보행 경로 자료가 모두 이 폴더에 있음). 창을 닫으면 종료.
사용: python serve.py [포트] [열 쪽]   (열 쪽을 console.html로 주면 콘솔이 열림)
같은 폴더를 이미 연 창이 있으면 새로 열지 않고 그 주소로 브라우저만 띄움(막차계산기에서 남긴 요청이 콘솔에 보이게).
"""
import gzip, hashlib, http.server, io, os, re, socketserver, sys, threading, urllib.parse, urllib.request, webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
# 같은 폴더를 이미 연 창이 있는지 알아보는 표지(막차계산기와 콘솔은 같은 주소여야 미충족 수요 요청을 함께 봄. 브라우저 저장소는 포트까지 같은 주소끼리만)
MARK = hashlib.sha1(ROOT.encode('utf-8', 'surrogatepass')).hexdigest()[:16]
# 쪽(HTML)에 붙이는 콘텐츠 보안 정책: 윈도우 앱(Electron)과 같은 문자열
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
       "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
                      '.json': 'application/json; charset=utf-8', '.pmtiles': 'application/octet-stream', '.bin': 'application/octet-stream',
                      '.mvt': 'application/x-protobuf', '.png': 'image/png', '.svg': 'image/svg+xml', '.woff2': 'font/woff2'}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass

    def parse_request(self):
        # 이 컴퓨터 주소로 온 요청에만 답함: Host가 127.0.0.1, localhost, [::1](포트는 이 서버 포트이거나 없음)이 아니면 403
        # (다른 이름을 127.0.0.1로 돌리는 DNS 리바인딩으로 바깥 웹 쪽이 이 서버의 자료를 읽지 못하게)
        if not super().parse_request():
            return False
        port = self.server.server_address[1]
        host = (self.headers.get('Host') or '').strip().lower()
        if host not in {h + p for h in ('127.0.0.1', 'localhost', '[::1]') for p in ('', f':{port}')}:
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if self.path == '/__owllab':
            body = MARK.encode('ascii')
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()

    def send_header(self, keyword, value):
        if keyword.lower() == 'content-type':
            self._html = str(value).lower().startswith('text/html')
        super().send_header(keyword, value)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if getattr(self, '_html', False):
            self.send_header('Content-Security-Policy', CSP)     # text/html 응답에만(앱과 같게)
        self._html = False
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)                                     # 폴더 목록은 보이지 않음
        return None

    def send_head(self):
        # 지도 파일(seoul.pmtiles)은 필요한 부분만 읽음(HTTP Range)
        self._left = None
        rng = self.headers.get('Range')
        path = self.translate_path(self.path)
        if os.path.isdir(path) and urllib.parse.urlsplit(self.path).path != '/':
            self.send_error(404)                                 # 폴더 주소는 404('/'만 index.html)
            return None
        if not os.path.exists(path) and os.path.isfile(path + '.gz'):
            # 큰 자료(걷는 길, 검색, 시각표)는 .gz로 들어 있음 → 브라우저가 풀어서 받음(gzip을 못 받는 브라우저엔 여기서 풀어 줌)
            with open(path + '.gz', 'rb') as fz:
                raw = fz.read()
            gz_ok = 'gzip' in (self.headers.get('Accept-Encoding') or '')
            body = raw if gz_ok else gzip.decompress(raw)
            self.send_response(200)
            self.send_header('Content-Type', self.guess_type(path))
            if gz_ok:
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            return io.BytesIO(body)
        if rng and os.path.isfile(path):
            m = re.match(r'bytes=(\d*)-(\d*)$', rng.strip())
            if m:
                size = os.path.getsize(path)
                a, b = m.group(1), m.group(2)
                if a == '':
                    start, end = max(0, size - int(b or 0)), size - 1
                else:
                    start, end = int(a), (int(b) if b else size - 1)
                end = min(end, size - 1)
                if start > end:
                    self.send_error(416)
                    return None
                f = open(path, 'rb')
                f.seek(start)
                self.send_response(206)
                self.send_header('Content-Type', self.guess_type(path))
                self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                self.send_header('Content-Length', str(end - start + 1))
                self.send_header('Accept-Ranges', 'bytes')
                self.end_headers()
                self._left = end - start + 1
                return f
        return super().send_head()

    def copyfile(self, src, dst):
        if self._left is None:
            return super().copyfile(src, dst)
        left = self._left
        while left > 0:
            buf = src.read(min(1 << 16, left))
            if not buf:
                break
            dst.write(buf)
            left -= len(buf)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def running(want):
    """이 폴더를 이미 열어 둔 창(막차계산기, 콘솔)의 포트. 없으면 None"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in range(want, want + 20):
        try:
            with opener.open(f'http://127.0.0.1:{port}/__owllab', timeout=0.4) as r:
                if r.read(64).decode('ascii', 'replace').strip() == MARK:
                    return port
        except Exception:
            continue
    return None


def main():
    want = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    page = sys.argv[2] if len(sys.argv) > 2 and re.fullmatch(r'[A-Za-z0-9_\-]+\.html', sys.argv[2]) else 'index.html'
    old = running(want)
    if old is not None:
        # 막차계산기 창이 이미 열려 있으면 같은 주소로 엶. 다른 포트로 열면 그 창에서 남긴 요청이 보이지 않음
        url = f'http://127.0.0.1:{old}/{page}'
        print('이미 열린 창(같은 폴더)의 주소로 열어요:', url)
        print('그 창(검은 창)을 닫으면 여기도 멈춥니다. 이 창은 3초 뒤 닫혀요.')
        if os.environ.get('MAKCHA_NO_BROWSER') != '1':
            webbrowser.open(url)
        threading.Event().wait(3)
        return 0
    srv = None
    for port in range(want, want + 20):
        try:
            srv = Server(('127.0.0.1', port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        print(f'빈 포트를 찾지 못했어요({want}~{want + 19}). 다른 프로그램을 닫고 다시 실행해 주세요.')
        return 1
    url = f'http://127.0.0.1:{srv.server_address[1]}/{page}'
    print('열었어요:', url, '(막차계산기 index.html, 올빼미랩 콘솔 console.html: 같은 주소에서 오가야 요청이 이어짐)')
    if srv.server_address[1] != want:
        print(f'  {want}번은 다른 프로그램이 쓰고 있어 {srv.server_address[1]}번으로 열었어요. 전에 {want}번 주소에서 남긴 요청은 여기서 보이지 않아요.')
    print('이 창을 닫으면 멈춥니다. (이 컴퓨터 안에서만 열리는 주소예요)')
    if os.environ.get('MAKCHA_NO_BROWSER') != '1':
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
