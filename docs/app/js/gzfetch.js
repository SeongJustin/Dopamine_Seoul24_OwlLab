// 정적 호스팅(GitHub Pages 등)용 자료 풀기.
// serve.py는 data/<이름> 요청에 <이름>.gz를 풀어 보내지만 정적 호스팅은 그러지 못함.
// .gz로만 있는 자료(GZ 목록, 빌드 때 채움)는 처음부터 .gz를 받아 풀고,
// 다른 data/ 아래 .json 및 .bin도 404면 같은 이름의 .gz를 찾아 봄(창과 Web Worker 모두).
(function (g) {
  'use strict';
  if (!g.fetch || g.__owlGzFetch) return;
  g.__owlGzFetch = true;
  const ORIG = g.fetch.bind(g);
  const WANT = /(^|\/)data\/(v7\/)?[^/?#]+\.(json|bin)$/;
  const GZ = ["data/live_replay.json", "data/live_replay_rbus.json", "data/req_demo.json", "data/search.json", "data/taxi_sim.json", "data/transit.json", "data/v7/bike.bin", "data/v7/car.bin", "data/walk.bin", "data/walk_safe_cb.bin"];
  const isGz = (p) => GZ.some((s) => p.endsWith('/' + s));
  function urlOf(input) {
    try { return new URL(typeof input === 'string' ? input : (input && input.url) || String(input), g.location.href); }
    catch (e) { return null; }
  }
  async function unzip(res, json) {
    const buf = new Uint8Array(await res.arrayBuffer());
    let out = buf;
    if (buf.length > 2 && buf[0] === 0x1f && buf[1] === 0x8b) {
      if (typeof g.DecompressionStream !== 'function') throw new Error('이 브라우저는 압축 자료를 풀 수 없어요(최신 브라우저에서 열어 주세요).');
      const ds = new g.DecompressionStream('gzip');
      out = new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(ds)).arrayBuffer());
    }
    return new Response(out, { status: 200, statusText: 'OK',
      headers: { 'Content-Type': json ? 'application/json; charset=utf-8' : 'application/octet-stream' } });
  }
  function gzUrl(u) { const z = new URL(u.href); z.pathname += '.gz'; z.hash = ''; return z.href; }
  g.fetch = async function (input, init) {
    const method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    const u = method === 'GET' ? urlOf(input) : null;
    const opt = { cache: (init && init.cache) || 'default', credentials: 'same-origin' };
    if (u && WANT.test(u.pathname) && isGz(u.pathname)) {
      const rz = await ORIG(gzUrl(u), opt);
      if (rz.ok) return unzip(rz, /\.json$/.test(u.pathname));
    }
    const res = await ORIG(input, init);
    if (res.status !== 404 || !u || !WANT.test(u.pathname)) return res;
    const r2 = await ORIG(gzUrl(u), opt);
    if (!r2.ok) return res;
    return unzip(r2, /\.json$/.test(u.pathname));
  };
})(typeof self !== 'undefined' ? self : window);
