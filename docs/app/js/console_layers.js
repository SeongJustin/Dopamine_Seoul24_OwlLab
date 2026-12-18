// 올빼미랩 콘솔 연계 레이어: 택시 포함 경로(막차계산기에서 택시가 든 경로를 선택한 건수) 집계, 따릉이 대여소 후보, 안전 취약 정류소
// 자료: data/console_layers.json. console.js 뒤에 불러야 함(map, C, D, S, setLegend를 씀).
// 택시 표 가림(공유본): 10건 미만 칸(합계 칸 포함)은 가리고, 합계에서 빼서 역산하지 못하게 칸을 더 가림(2차 가림).
//  - 가로 줄과 세로 줄마다 가린 칸이 하나뿐이면 하나 더 가림(줄의 보이는 칸 가운데 가장 작은 것)
//  - 합계가 보이는 줄에서 가린 칸 합이 10 미만이면 하나 더 가림
//  - 가린 칸을 선, 가로 줄과 세로 줄을 점으로 본 그래프에서 다리(그 선만 끊으면 둘로 갈림)인 칸은 합계 식으로 값이 하나로 정해지므로,
//    고리가 생기게 한 칸 더 가림. 다리가 없으면 어떤 가린 칸도 합계 식만으로는 값이 하나로 정해지지 않음.
//  타는 동 표와 내리는 동 표는 같은 기록이라 시각 합계 줄이 같음(짝 표):
//  - 한쪽에서 가린 시각 합계 칸은 다른 쪽도 가림
//  - 다리는 시각 합계 줄을 뺀 그래프에서 찾음(그 줄을 다른 표로 안다고 쳐도 안쪽 칸이 정해지지 않게)
//  - 가린 시각 합계 칸들은 표마다 그 그래프의 한 덩이에 들게 이음(두 표를 합쳐 풀어도 정해지지 않게)
// 서버 집계(시연 서버가 있을 때만): data/api.json 목록에 'log'가 있으면 택시 층 '자료'에 '서버 집계'를 더해 처음 보기로 둠:
//  GET /api/log/agg?mode=taxi&nt=wd|he(행정동 × 30분 칸, 출발 o, 도착 d). 서버가 10건 미만 칸과 2차 가림 칸을 null로, 합계 없이, 보이는 칸이 없는 동은 빼고 보냄
//  (server/owl_core.py AnonLog.agg, suppress). 콘솔은 받은 표를 다시 가리지 않고 합계도 만들지 않으며, null 칸은 '가림'으로 그림(0으로 그리지 않음).
//  정적 실행(serve.py, 윈도우 앱, 안드로이드: 빈 목록), Capacitor, file://에서는 서버 집계 없이 돎(api.json은 Capacitor와 file://에서 묻지도 않음).
// module.exports 부분은 node 시험용.
'use strict';
(function (root) {
  const K = 10;

  // ---------------- 가림 ----------------
  // 가린 칸 그래프의 다리 하나(점: 가로 줄 0..R, 세로 줄 R+1..R+1+W). 없으면 null. skipR이면 합계 줄(R)의 칸은 뺌
  function bridge(H, R, W, skipR) {
    const nV = R + W + 2, adj = Array.from({ length: nV }, () => []), E = [];
    for (let i = 0; i <= (skipR ? R - 1 : R); i++) for (let j = 0; j <= W; j++) if (H[i][j]) { adj[i].push([R + 1 + j, E.length]); adj[R + 1 + j].push([i, E.length]); E.push([i, j]); }
    const tin = new Int32Array(nV).fill(-1), low = new Int32Array(nV);
    let t = 0;
    for (let s = 0; s < nV; s++) {
      if (tin[s] >= 0 || !adj[s].length) continue;
      tin[s] = low[s] = t++;
      const st = [[s, -1, 0]];
      while (st.length) {
        const f = st[st.length - 1], v = f[0];
        if (f[2] < adj[v].length) {
          const [w, e] = adj[v][f[2]++];
          if (e === f[1]) continue;
          if (tin[w] >= 0) { if (tin[w] < low[v]) low[v] = tin[w]; } else { tin[w] = low[w] = t++; st.push([w, e, 0]); }
        } else {
          st.pop();
          if (st.length) {
            const p = st[st.length - 1][0];
            if (low[v] < low[p]) low[p] = low[v];
            if (low[v] > tin[p]) return { i: E[f[1]][0], j: E[f[1]][1], e: f[1], adj };
          }
        }
      }
    }
    return null;
  }
  // X: 동 × 시각 칸 정수 표. 돌려줌 { A: 합계 줄과 합계 칸까지 붙인 (R+1) × (W+1) 값, H: 가림, P: 1차 가림(10건 미만), R, W }
  // force: 처음부터 가릴 칸 [[i, j], …], pair: 짝 표(시각 합계 줄을 뺀 그래프에서 다리를 찾음)
  function maskTable(X, force, pair) {
    const R = X.length, W = R ? X[0].length : 0;
    const A = Array.from({ length: R + 1 }, () => new Array(W + 1).fill(0));
    for (let i = 0; i < R; i++) for (let j = 0; j < W; j++) { const v = X[i][j]; A[i][j] = v; A[i][W] += v; A[R][j] += v; A[R][W] += v; }
    const P = A.map((row) => row.map((v) => v < K)), H = P.map((row) => row.slice());
    for (const [i, j] of force || []) H[i][j] = true;
    const lines = [];
    for (let i = 0; i <= R; i++) lines.push(Array.from({ length: W + 1 }, (_, j) => [i, j]));
    for (let j = 0; j <= W; j++) lines.push(Array.from({ length: R + 1 }, (_, i) => [i, j]));
    const hide1 = (ln) => {      // 줄에서 보이는 안쪽 칸 가운데 가장 작은 것(없으면 합계 칸)
      let p = null;
      for (let k = 0; k < ln.length - 1; k++) { const [i, j] = ln[k]; if (!H[i][j] && (!p || A[i][j] < A[p[0]][p[1]])) p = ln[k]; }
      p = p || ln[ln.length - 1];
      if (H[p[0]][p[1]]) return false;
      H[p[0]][p[1]] = true; return true;
    };
    for (let round = 0; round < 100000; round++) {
      let changed = true;
      while (changed) {
        changed = false;
        for (const ln of lines) {
          let n = 0, s = 0;
          for (let k = 0; k < ln.length - 1; k++) { const [i, j] = ln[k]; if (H[i][j]) { n++; s += A[i][j]; } }
          const m = ln[ln.length - 1], mh = H[m[0]][m[1]], tot = n + (mh ? 1 : 0);
          if (tot && (tot === 1 || (!mh && s < K)) && hide1(ln)) changed = true;
        }
      }
      const br = bridge(H, R, W, pair);
      if (!br) break;
      // 다리를 끊었을 때 가로 줄 쪽(Pa)과 세로 줄 쪽(Qa): Qa의 가로 줄 × Pa의 세로 줄 칸 하나를 가리면 다리가 고리에 들어감
      const side = (start) => { const seen = new Set([start]), q = [start]; while (q.length) { const v = q.pop(); for (const [w, e] of br.adj[v]) if (e !== br.e && !seen.has(w)) { seen.add(w); q.push(w); } } return seen; };
      const Pa = side(br.i), Qa = side(R + 1 + br.j);
      let pick = null;
      for (const r of Qa) if (r <= R) for (const c of Pa) if (c > R) { const j = c - R - 1; if (!H[r][j] && (!pick || A[r][j] < A[pick[0]][pick[1]])) pick = [r, j]; }
      if (pick) H[pick[0]][pick[1]] = true;
      else if (!hide1(lines[R + 1 + br.j]) && !hide1(lines[br.i])) break;
    }
    return { A, H, P, R, W };
  }
  // 짝 표에서 가린 시각 합계 칸들이 (합계 줄을 뺀) 가린 칸 그래프의 한 덩이에 들도록 더 가릴 칸 하나. 이미 한 덩이면 null
  function joinCols(m) {
    const { A, H, R, W } = m, par = Array.from({ length: R + W + 1 }, (_, k) => k);
    const f = (k) => { while (par[k] !== k) k = par[k] = par[par[k]]; return k; };
    for (let i = 0; i < R; i++) for (let j = 0; j <= W; j++) if (H[i][j]) par[f(i)] = f(R + j);
    const cs = [];
    for (let j = 0; j <= W; j++) if (H[R][j]) cs.push(f(R + j));
    const a = cs[0], b = cs.find((c) => c !== a);
    if (b == null) return null;
    let pick = null;
    for (let i = 0; i < R; i++) for (let j = 0; j <= W; j++) {
      if (H[i][j]) continue;
      const ci = f(i), cj = f(R + j);
      if (((ci === a && cj === b) || (ci === b && cj === a)) && (!pick || A[i][j] < A[pick[0]][pick[1]])) pick = [i, j];
    }
    return pick;
  }
  // 같은 기록으로 만든 두 표(타는 동, 내리는 동)를 함께 가림
  function maskPair(Xa, Xb) {
    const X = [Xa, Xb], f = [[], []];
    for (let it = 0; it < 10000; it++) {
      const m = X.map((x, t) => maskTable(x, f[t], true)), R = m[0].R, W = m[0].W;
      let more = false;
      for (let j = 0; j <= W; j++) if (m[0].H[R][j] !== m[1].H[R][j]) { f[m[0].H[R][j] ? 1 : 0].push([R, j]); more = true; }
      if (!more) for (let t = 0; t < 2; t++) { const c = joinCols(m[t]); if (c) { f[t].push(c); more = true; } }
      if (!more) return m;
    }
    throw new Error('가림이 끝나지 않음');
  }
  // 가린 표 → 내보낼 값(가린 칸은 null)
  function exportTable(m, codes, nameOf) {
    const v = (i, j) => (m.H[i][j] ? null : m.A[i][j]);
    return { rows: codes.map((c, i) => ({ code: c, name: nameOf(c), v: Array.from({ length: m.W }, (_, j) => v(i, j)), total: v(i, m.W) })),
      total: { v: Array.from({ length: m.W }, (_, j) => v(m.R, j)), total: v(m.R, m.W) } };
  }
  function toCSV(t, slots, head) {
    const q = (s) => { s = String(s); return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const cell = (x) => (x == null ? '비공개' : String(x));
    const out = [q(`# ${head}`), ['행정동코드', '행정동', ...slots, '합계'].map(q).join(',')];
    for (const r of t.rows) out.push([r.code, r.name, ...r.v.map(cell), cell(r.total)].map(q).join(','));
    out.push(['', '서울 합계', ...t.total.v.map(cell), cell(t.total.total)].map(q).join(','));
    return '﻿' + out.join('\r\n') + '\r\n';
  }

  // ---------------- 막차계산기 익명 기록(js/anonlog.js) ----------------
  // localStorage mk_log(실제), mk_log_demo(시연용) = 기록 배열. 한 건 { o, d: 행정동 코드, t: 30분 칸 'HH:MM', nt: wd 또는 he, md: 고른 경로의 수단 }
  //   o나 d가 'here'면 '내 위치'에서 찾은 검색(동을 남기지 않음): 그쪽 표에서만 빼고 다른 쪽 표에는 계산
  const ANON_KEYS = [['mk_log', false], ['mk_log_demo', true]];
  const slotOf = (t) => { const m = /^(\d{2}):(\d{2})$/.exec(typeof t === 'string' ? t : ''); return m && +m[1] <= 4 && +m[2] < 60 ? +m[1] * 2 + (+m[2] >= 30 ? 1 : 0) : -1; };
  const codeOf = (v) => (typeof v === 'string' && /^11\d{6}$/.test(v) ? v : '');
  // 한 건 → { o, d(here면 null), slot: 00:00~04:30 칸 번호, nt, taxi: 고른 경로에 택시가 있음 }. 서울 밖, 다른 시각, 모자란 기록은 null
  function normAnon(r) {
    if (!r || typeof r !== 'object') return null;
    const o = codeOf(r.o), d = codeOf(r.d), slot = slotOf(r.t), nt = r.nt === 'wd' || r.nt === 'he' ? r.nt : '';
    if (!(o || r.o === 'here') || !(d || r.d === 'here') || !(o || d) || !nt || slot < 0) return null;
    return { o: o || null, d: d || null, slot, nt, taxi: Array.isArray(r.md) && r.md.includes('taxi') };
  }
  function readAnon(ls) {
    const out = [];
    for (const [key, demo] of ANON_KEYS) {
      let v = null;
      try { v = JSON.parse(ls.getItem(key)); } catch (e) { v = null; }
      if (Array.isArray(v)) for (const r of v) { const x = normAnon(r); if (x) out.push({ ...x, demo }); }
    }
    return out;
  }
  // 서울 행정동(codes 순서) × 시각 칸 표 둘(타는 동, 내리는 동): 시연용 집계(demo.o, demo.d) 또는 이 기기 기록 가운데 택시
  function buildTables(codes, demo, recs, nt, useRecs) {
    const idx = new Map(codes.map((c, i) => [c, i])), W = demo.slots.length;
    const mk = () => codes.map(() => new Array(W).fill(0));
    const O = mk(), Dt = mk();
    let used = 0;
    if (!useRecs) for (const [side, M] of [['o', O], ['d', Dt]]) {
      const t = (demo[side] || {})[nt] || {};
      for (const c in t) { const i = idx.get(c); if (i != null) t[c].forEach((v, s) => { M[i][s] += v; }); }
    } else for (const r of recs) {
      if (!r.taxi || r.nt !== nt || r.slot < 0 || r.slot >= W) continue;
      const a = r.o ? idx.get(r.o) : null, b = r.d ? idx.get(r.d) : null;
      if ((r.o && a == null) || (r.d && b == null)) continue;
      if (a != null) O[a][r.slot]++;
      if (b != null) Dt[b][r.slot]++;
      used++;
    }
    return { O, D: Dt, used };
  }
  const API = { K, maskTable, maskPair, joinCols, bridge, exportTable, toCSV, slotOf, normAnon, readAnon, buildTables, ANON_KEYS };
  if (typeof module === 'object' && module.exports) { module.exports = API; return; }
  root.OwlLayers = API;
  if (typeof map === 'undefined' || typeof L === 'undefined') return;

  // ---------------- 화면 ----------------
  const NTN = { wd: '평일 밤', he: '휴일 전날 밤' }, SIDEN = { o: '출발 행정동', d: '도착 행정동' };   // 검색한 경로의 출발지와 도착지(택시를 타는 곳이 아님)
  const ALLT = '00:00~05:00 전체';
  const slotRange = (slots, j) => (j < 0 ? ALLT : `${slots[j]}~${j + 1 < slots.length ? slots[j + 1] : '05:00'}`);
  const slotS = (slots, j) => slotRange(slots, j).replace(/(^|~)0(\d:)/g, '$1$2');      // '00:30~01:00' → '0:30~1:00'(표 머리와 같게)
  const TAXI_RAMP = ['#fff4cc', '#ffe08a', '#ffc94d', '#f5a623', '#d98200', '#ad5f00', '#7a3e00'], HID = '#c9d0da';   // 밝은 지도: 옅음 → 짙음
  const BIKE_RAMP = ['#e3f5ee', '#bfe8d6', '#8fd5b8', '#5bbd96', '#2f9e76', '#1a7d5b', '#0b5c41'];
  const SAFE_BIN = [0.1, 0.3, 0.5, 0.7], SAFE_COL = ['#d64262', '#e8743b', '#e0a800', '#3f9f7f', '#2f6fb3'];
  const SAFE_LAB = ['하위 10%', '하위 10~30%', '하위 30~50%', '상위 30~50%', '상위 30%'];
  const T = { lay: 'taxi', nt: 'wd', side: 'o', src: 'demo', slot: -1, sslot: -1, showSt: !(root.matchMedia && root.matchMedia('(max-width:820px)').matches), cand: null, safeAll: false, selC: null, safeSel: null, layFit: true };
  const coarse = !!(root.matchMedia && root.matchMedia('(pointer:coarse)').matches);           // 손가락(휴대폰): 점을 조금 비켜 눌러도 잡히게
  const G = L.layerGroup(), rc = L.canvas({ pane: 'lines', tolerance: coarse ? 8 : 0 });
  const q = (s) => document.querySelector(s);
  let LD = null, loading = null, memo = null, polys = null, on = false;
  const ext = (root.CONSOLE_EXT = root.CONSOLE_EXT || {});
  // 택시, 따릉이, 안전을 각각 탭으로(같은 그리기 코드, T.lay = 연 탭)
  const LAYS = new Set(['taxi', 'bike', 'safe']);
  ext.taxi = { show, hide }; ext.bike = { show, hide }; ext.safe = { show, hide };

  // ---------------- 서버 알아보기(한 번, js/anonlog.js OwlApi.caps와 같은 계산, 콘솔은 anonlog.js를 부르지 않음) ----------------
  if (!root.OwlApi) {
    let p = null;
    root.OwlApi = {
      caps() {
        if (p) return p;
        if (!/^https?:$/.test(root.location.protocol) || root.Capacitor) return (p = Promise.resolve(new Set()));
        p = fetch('data/api.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null))
          .then((j) => new Set(j && Array.isArray(j.api) ? j.api.map(String) : []))
          .catch(() => new Set());
        return p;
      },
    };
  }
  const SRV = { log: false, picked: false, agg: {} };      // picked: 이용자가 '자료'를 고름(그 뒤로는 서버를 알아도 바꾸지 않음)
  const AGG_TTL = 60000;                                   // 서버 집계 다시 받기 간격(창은 주에 한 번 움직이지만 시연 중 넣은 기록이 보이게)
  root.OwlApi.caps().then((c) => {
    if (!(c instanceof Set) || !c.has('log') || !c.has('agg')) return;      // 집계는 서버 컴퓨터(127.0.0.1)에서만: 다른 기기는 'agg'가 없어 가상 자료만
    SRV.log = true;
    // 서버 집계에 기록이 있을 때만 서버 집계로 시작(새 DB는 빈 지도라 가상 자료로)
    const e = aggGet(T.nt), go = () => {
      if (e.busy) { setTimeout(go, 250); return; }
      const j = e.d, has = !!j && [j.o, j.d].some((o) => Object.values(o).some((a) => Array.isArray(a) && a.some((v) => v === null || v > 0)));
      if (!SRV.picked && has) T.src = 'srv';
      if (on && LAYS.has(S.tab) && T.lay === 'taxi') draw();
    };
    go();
  }).catch(() => {});

  // 안전 점 그림판(rc, 'lines' 칸)은 안전 레이어에서만 붙임: 다른 레이어에서 위에 남으면 행정동 팝업이 안 뜸.
  // 떼기 전에 그 위 점을 지우면 Leaflet이 걸어 둔 다시 그리기 요청 번호가 남아(취소만 됨) 다시 붙여도 그리지 않음
  function dropRc() {
    if (map.hasLayer(rc)) map.removeLayer(rc);
    rc._redrawRequest = null;
  }
  rc._redraw = function () {                               // 뗀 뒤에 남은 다시 그리기 요청은 그냥 버림(다른 탭으로 옮길 때 오류)
    if (!this._ctx) { this._redrawRequest = null; return; }
    L.Canvas.prototype._redraw.call(this);
  };
  // 휴대폰: 목록이나 표에서 고를 때 펼친 범례를 접음(범례가 팝업과 축소 단추를 덮음). LEG, legend는 console.js
  function foldLegend() {
    if (!narrow() || typeof LEG === 'undefined' || !LEG.open) return;
    LEG.open = false;
    const d = document.querySelector('#map .legend');
    if (d) { d.classList.remove('open'); const b = d.querySelector('.lgt'); if (b) b.setAttribute('aria-expanded', 'false'); }
  }
  const tipOpt = () => (narrow() ? { sticky: true, className: 'lbltip', direction: 'top', offset: [0, -14] } : { sticky: true, className: 'lbltip' });
  const popOpt = () => ({ className: 'laypop', maxWidth: narrow() ? 250 : 300, autoPanPadding: [12, 12], autoPanPaddingTopLeft: narrow() ? [60, 12] : [12, 12] });
  // 지도를 점 묶음에 맞춤: 범례(왼쪽 아래) 높이만큼 아래를 비움
  function slotSteps(sl) {
    const bs = document.querySelectorAll('#layIn .sstep button');
    const upd = () => bs.forEach((b) => { b.disabled = +b.dataset.d < 0 ? +sl.value <= +sl.min : +sl.value >= +sl.max; });
    bs.forEach((b) => b.addEventListener('click', () => {
      const v = Math.min(+sl.max, Math.max(+sl.min, +sl.value + +b.dataset.d));
      if (v !== +sl.value) { sl.value = v; sl.dispatchEvent(new Event('input')); }
    }));
    sl.addEventListener('input', upd); upd();
  }
  function fitPts(pts, e = 0) {
    const b = L.latLngBounds(pts), lg = q('#map .legend'), lh = lg ? Math.min(lg.offsetHeight, map.getSize().y / (narrow() ? 4 : 3)) : 0;
    if (!b.isValid()) return;
    const l = (narrow() ? 56 : 16) + e;
    map.fitBounds(b, { paddingTopLeft: [l, 16 + e], paddingBottomRight: [16 + e, 16 + lh + e], animate: false });
    if (map.getZoom() > map.getMinZoom() + 0.01) return;      // 가장 작게 줄여도 다 안 들어가면 점들을 지도 단추와 출처 띠를 뺀 자리 가운데로(휴대폰)
    const sz = map.getSize(), ps = pts.map((x) => map.latLngToContainerPoint(x));
    const x0 = Math.min(...ps.map((v) => v.x)), x1 = Math.max(...ps.map((v) => v.x)), y0 = Math.min(...ps.map((v) => v.y)), y1 = Math.max(...ps.map((v) => v.y));
    const bot = sz.y - (narrow() ? 48 : Math.max(30, lh + 16 + e)), dx = (x0 + x1) / 2 - (l - e + sz.x - 6) / 2, dy = (y0 + y1) / 2 - (6 + bot) / 2;
    if (Math.abs(dx) > 1 || Math.abs(dy) > 1) map.panBy([dx, dy], { animate: false });
  }
  let popHook = false;
  function hide() {
    if (!on) return;
    on = false; selPop = null; candPop = null; T.cand = null;
    map.closePopup(); G.clearLayers(); dropRc(); polys = null; bikeSel = null; T.selC = null; hov.list = null; hov.r = null; hovOff();
    map.removeLayer(G); map.getContainer().classList.remove('lay-on', 'lay-pop');
    if (legend) { map.removeControl(legend); legend = null; }      // console.js의 범례(다른 탭이 새로 그림)
  }
  async function show() {
    const box = q('#layBody'), sec = q(`#tab-${S.tab}`);
    if (!box || !sec) return;
    if (box.parentNode !== sec) sec.appendChild(box);                 // 본문을 연 탭으로 옮김
    if (T.lay !== S.tab) { T.selC = null; T.cand = null; T.safeSel = null; T.layFit = true; T.lay = S.tab; }
    if (!on) T.layFit = true;                                 // 다른 탭에서 돌아오면 다시 맞춤
    on = true; map.getContainer().classList.add('lay-on');
    if (!popHook) {
      popHook = true;
      map.on('popupopen', () => { if (on && narrow()) { foldLegend(); map.getContainer().classList.add('lay-pop'); } });
      map.on('popupclose', () => map.getContainer().classList.remove('lay-pop'));
      map.getContainer().addEventListener('click', (e) => { if (on && T.lay === 'bike' && e.target.closest && e.target.closest('.legend .lgt')) setTimeout(declutter, 0); }, true);
    }
    if (S.nt === 'wd' || S.nt === 'he') T.nt = S.nt;          // 밤 유형은 탭끼리 같이 씀(console.js S.nt)
    if (!map.hasLayer(G)) G.addTo(map);
    if (!LD) {
      box.innerHTML = '<p class="note">불러오는 중…</p>';
      try {
        LD = await (loading || (loading = fetch('data/console_layers.json', { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })));
      } catch (e) { loading = null; box.innerHTML = `<p class="note err">자료를 불러오지 못했습니다: ${esc(e)}</p>`; return; }
      if (!LAYS.has(S.tab)) return;
    }
    draw();
  }
  function seg(id, label, opts, cur, key) {
    return `<div class="row"><span class="lbl">${label}</span><div class="seg" id="${id}" role="group" aria-label="${label}">`
      + opts.map(([v, t]) => `<button type="button" data-${key}="${v}" aria-pressed="${String(v === cur)}">${t}</button>`).join('') + '</div></div>';
  }
  function bindSegL(id, key, fn) {
    document.querySelectorAll(`#${id} button`).forEach((b) => b.addEventListener('click', () => { fn(b.dataset[key]); draw(); const nb = q(`#${id} button[data-${key}="${b.dataset[key]}"]`); if (nb) nb.focus(); }));
  }
  const kpis = (list) => `<div class="kpis">${list.map(([v, k]) => `<div class="kpi"><div class="v">${v}</div><div class="k">${k}</div></div>`).join('')}</div>`;
  const dname = (c) => (D[c] ? D[c].n : c);
  let dupN = null;                                        // 구를 뗀 동 이름 → 몇 곳(같은 이름이면 '신사동(강남)'처럼)
  const short = (c) => {
    if (!D[c]) return c;
    const cut = (n) => n.replace(/^\S+구 /, '');
    if (!dupN) { dupN = new Map(); for (const k in D) { const n = cut(D[k].n); dupN.set(n, (dupN.get(n) || 0) + 1); } }
    const n = cut(D[c].n);
    return dupN.get(n) > 1 ? `${n}(${D[c].n.split(' ')[0].replace(/구$/, '')})` : n;
  };
  const step = (x, mx, n) => (x <= 0 || !(mx > 0) ? 0 : Math.min(n - 1, Math.floor(Math.log1p(x) / Math.log1p(mx) * n)));
  const stepK = (x, mx, n) => (mx <= K ? n - 1 : Math.max(0, Math.min(n - 1, Math.floor(Math.log(x / K) / Math.log(mx / K) * n))));   // 10건 ~ 가장 큰 값(로그 눈금)
  const midK = (mx) => `${fmt(Math.round(K * Math.sqrt(mx / K)))}건`;      // 로그 눈금 막대 가운데 값
  function rampLegend(title, ramp, lo, hi, extra, mid) {
    return `<b>${title}</b><div class="bar">${ramp.map((c) => `<span style="background:${c}"></span>`).join('')}</div><div class="ends"><span>${lo}</span>${mid ? `<span>${mid}</span>` : ''}<span>${hi}</span></div>${extra || ''}`;
  }
  function draw() {
    if (!LD || !LAYS.has(S.tab)) return;
    selPop = null; candPop = null; map.closePopup(); G.clearLayers(); dropRc(); polys = null; heatArgs = null; hov.list = null; hov.r = null; hovOff();      // safeMap이 다시 붙임(map.getRenderer)
    q('#layBody').innerHTML = '<div id="layIn"></div>';   // 레이어 고르기는 탭으로 나눔
    if (T.lay === 'taxi') drawTaxi(); else if (T.lay === 'bike') drawBike(); else drawSafe();
    T.layFit = false;
  }

  // ---------------- 택시 포함 경로 ----------------
  function taxiMasked() {
    let recs = [];
    try { recs = readAnon(root.localStorage); } catch (e) { recs = []; }
    const key = `${T.nt}|${T.src}|${recs.length}|${JSON.stringify(recs).length}`;
    if (memo && memo.key === key) return memo;
    const codes = C.dongs.map((d) => d.c).sort();
    const tb = buildTables(codes, LD.taxi, recs, T.nt, T.src === 'dev');
    const [mo, md] = maskPair(tb.O, tb.D);
    const tx = recs.filter((r) => r.taxi);
    memo = { key, codes, o: mo, d: md, nTaxi: tx.length, nDemo: tx.filter((r) => r.demo).length, used: tb.used };
    return memo;
  }
  function drawTaxi() {
    if (T.src === 'srv') { if (SRV.log) return drawTaxiSrv(); T.src = 'demo'; }      // 서버 집계(아래): 서버가 없으면 가상 자료
    const X = LD.taxi, R = taxiMasked(), m = R[T.side], slots = X.slots, W = m.W, dev = T.src === 'dev';
    if (dev && !R.used) return drawTaxiNone();
    const per = dev ? '이 기기 전체' : `가상 자료, 4주 ${X.nights[T.nt]}밤 합`;
    q('#layIn').innerHTML = '<div id="layKpi"></div>'
      + seg('layNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'v')
      + seg('laySide', '집계 기준', [['o', '출발'], ['d', '도착']], T.side, 'v')
      + srcSeg()
      + `<div class="row"><span class="lbl">시간대</span><input type="range" id="laySlot" min="-1" max="${W - 1}" step="1" value="${T.slot}" aria-label="지도에 표시할 30분 단위 시간대(맨 왼쪽은 전체)"><span class="sstep"><button type="button" class="btn" data-d="-1" aria-label="앞 시간대">◀</button><button type="button" class="btn" data-d="1" aria-label="다음 시간대">▶</button></span><span id="laySlotT" class="lay-slot"></span></div>`
      + `<h2>상위 15곳(건${dev ? '' : `, ${X.nights[T.nt]}밤 합`}) <small>${HIDE_MARK} = 비공개</small></h2>${HEATBOX}`
      + '<div class="row"><button type="button" class="btn" id="layCsv">CSV 내보내기</button></div>'
      + (dev ? '' : '<p class="note">출처: 서울특별시·KT, 서울시 통신데이터</p>');
    bindSegL('layNt', 'v', (v) => { T.nt = v; S.nt = v; });
    bindSegL('laySide', 'v', (v) => { T.side = v; });
    bindSegL('laySrc', 'v', (v) => { T.src = v; SRV.picked = true; });
    const sl = q('#laySlot');
    slotSteps(sl);
    sl.addEventListener('input', () => { T.slot = +sl.value; taxiMap(m, slots); taxiSlotText(slots); taxiHeat(m, R.codes, slots); taxiKpi(m, R, slots, dev); });
    q('#layCsv').addEventListener('click', () => taxiExport(m, R, 'csv'));
    taxiKpi(m, R, slots, dev); taxiSlotText(slots); taxiHeat(m, R.codes, slots); taxiMap(m, slots);
    if (T.layFit && narrow()) fitPts(Object.values(D).map((d) => [d.cy, d.cx]));      // 휴대폰: 서울 전체가 들어오게
    if (T.selC && D[T.selC]) openSel(T.selC, [D[T.selC].cy, D[T.selC].cx]);      // 운행일이나 기준을 바꿔도 고른 동의 팝업을 새 값으로
  }
  // 카드: 고른 시간대(맨 왼쪽은 00:00~05:00 전체)를 따름
  function taxiKpi(m, R, slots, dev) {
    const W = m.W, j = T.slot < 0 ? W : T.slot, X = LD.taxi;
    const gt = m.H[m.R][j] ? null : m.A[m.R][j];
    let top = -1, tie = 0;
    const tv = (i) => (m.H[i][m.W] ? -1 : m.A[i][m.W]);
    for (let i = 0; i < m.R; i++) if (!m.H[i][j]) { if (top < 0 || m.A[i][j] > m.A[top][j]) { top = i; tie = 0; } else if (m.A[i][j] === m.A[top][j]) { tie++; if (tv(i) > tv(top)) top = i; } }
    q('#layKpi').innerHTML = kpis([
      [gt == null ? '비공개' : dev ? `${fmt(gt)}<small>건</small>` : `${fmt(gt / X.nights[T.nt])}<small>건/밤</small>`, `택시 포함 경로(${T.slot >= 0 ? slotS(slots, T.slot) : dev ? '이 기기' : '가상 자료'})`],
      [top < 0 ? '없음' : esc(short(R.codes[top])) + (tie ? `<small> 외 ${tie}곳</small>` : ''), `최다 ${SIDEN[T.side]}`],
    ]);
  }
  // 이 기기 기록에 이 밤 유형의 택시 포함 경로가 하나도 없을 때: 모든 칸을 '가림'으로 그리지 않고 '기록 없음'으로
  function drawTaxiNone() {
    q('#layIn').innerHTML = kpis([['0<small>건</small>', `택시 포함 경로, 이 기기(${NTN[T.nt]})`]])
      + seg('layNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'v') + srcSeg()
      + '<p class="note">이 기기에 저장된 기록이 없습니다. 막차계산기에서 택시가 포함된 경로를 선택하면 기록됩니다.</p>';
    bindSegL('layNt', 'v', (v) => { T.nt = v; S.nt = v; });
    bindSegL('laySrc', 'v', (v) => { T.src = v; SRV.picked = true; });
    polys = {};
    for (const d of C.dongs) {
      polys[d.c] = L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.6, color: '#b5bdc9', opacity: 0.8, fillColor: NONE, fillOpacity: 0.25 })
        .bindTooltip(`${esc(d.n)}<br>기록 없음`, { sticky: true, className: 'lbltip' }).addTo(G);
    }
    setLegend('<b>택시 포함 경로(이 기기)</b><br>기록 없음');
  }
  function taxiSlotText(slots) {
    const t = q('#laySlotT'), sl = q('#laySlot');
    const s = slotRange(slots, T.slot), s2 = slotS(slots, T.slot);
    if (t) t.textContent = T.slot < 0 ? '전체' : T.src === 'demo' ? `${s2}(추정)` : s2;          // 가상 자료의 30분 칸은 1시간 값을 나눈 추정
    if (sl) sl.setAttribute('aria-valuetext', s);
  }
  const HIDE_MARK = 'X';                                  // 가린 칸 표시(통계표의 비밀보호 표시와 같음)
  // 집계표 틀: 휴대폰에서 오른쪽 칸(4:30, 합계)이 잘리면 오른쪽 가장자리에 그림자(밀어 볼 수 있음), 첫 열(행정동)은 고정(css)
  const HEATBOX = '<div class="heatbox"><div class="heatwrap"><table class="heat" id="layHeat"></table></div><i class="hfade" aria-hidden="true"></i></div>';
  function heatShade() {
    const w = q('.heatwrap'), b = w && w.parentElement;
    if (!b) return;
    b.classList.toggle('tot', !!w.querySelector('table.has-tot'));
    const f = () => {
      b.classList.toggle('more-r', w.scrollLeft + w.clientWidth < w.scrollWidth - 2); b.classList.toggle('more-l', w.scrollLeft > 2);
      const fd = b.querySelector('.hfade'), th = w.querySelector('th');            // 행정동 열 오른쪽에 반쯤 잘린 칸을 흐리게
      if (fd && th) { fd.style.left = `${th.offsetWidth}px`; fd.style.height = `${w.clientHeight}px`; }
    };
    if (!w.dataset.sh) { w.dataset.sh = '1'; w.addEventListener('scroll', f, { passive: true }); }
    f();
  }
  root.addEventListener('resize', heatShade);
  const cellTxt = (m, i, j) => (m.H[i][j] ? HIDE_MARK : fmt(m.A[i][j]));
  function taxiHeat(m, codes, slots) {
    heatArgs = [m, codes, slots];
    const hc = q('#layHeatCol');
    if (hc) hc.textContent = `${T.slot < 0 ? '표 색: 30분 칸 기준' : '색'} 10~${fmt(slotMax(m))}건`;
    const W = m.W, rows = [];
    for (let i = 0; i < m.R; i++) rows.push(i);
    const j0 = T.slot < 0 ? W : T.slot, v = (i, j) => (m.H[i][j] ? -1 : m.A[i][j]);
    rows.sort((a, b) => v(b, j0) - v(a, j0) || v(b, W) - v(a, W) || codes[a].localeCompare(codes[b]));
    const mx = slotMax(m);
    const all = T.slot < 0;
    let mxT = 1;
    if (all) for (let i = 0; i < m.R; i++) if (!m.H[i][m.W] && m.A[i][m.W] > mxT) mxT = m.A[i][m.W];
    const bg = (i, j) => { if (m.H[i][j] || (all ? j !== m.W : j === m.W)) return ''; const k = stepK(m.A[i][j], all ? mxT : mx, TAXI_RAMP.length); return ` style="background:${TAXI_RAMP[k]};color:${k >= 5 ? '#fff' : '#18263e'}"`; };
    const td = (i, j) => `<td class="${m.H[i][j] ? 'h' : ''}" data-j="${j}"${bg(i, j)}${m.H[i][j] ? ' title="비공개"' : ''}>${cellTxt(m, i, j)}</td>`;
    const tb = q('#layHeat');
    tb.classList.add('has-tot');
    tb.innerHTML = `<thead><tr><th scope="col">${SIDEN[T.side]}</th>${slots.map((s, j) => `<th scope="col" data-j="${j}">${s.replace(/^0/, '')}</th>`).join('')}<th scope="col">합계</th></tr></thead><tbody>`
      + rows.slice(0, 15).concat(T.selC && !rows.slice(0, 15).some((i) => codes[i] === T.selC) ? rows.filter((i) => codes[i] === T.selC) : []).map((i) => `<tr data-c="${esc(codes[i])}"${codes[i] === T.selC ? ' class="sel"' : ''}><td title="${esc(dname(codes[i]))}">${rowBtn(codes[i])}</td>${slots.map((_, j) => td(i, j)).join('')}<td class="${m.H[i][W] ? 'h' : ''}"${bg(i, W)}>${cellTxt(m, i, W)}</td></tr>`).join('')
      + `<tr class="sum"><td title="비공개 칸 포함">서울 합계</td>${slots.map((_, j) => `<td class="${m.H[m.R][j] ? 'h' : ''}" data-j="${j}">${cellTxt(m, m.R, j)}</td>`).join('')}<td class="${m.H[m.R][W] ? 'h' : ''}">${cellTxt(m, m.R, W)}</td></tr></tbody>`;
    tb.querySelectorAll('tbody tr[data-c]').forEach((tr) => tr.addEventListener('click', () => pickDong(tr.dataset.c)));
    heatCols(); heatShade();
  }
  const rowBtn = (c) => `<button type="button" class="hrow" aria-pressed="${String(c === T.selC)}">${esc(short(c))}</button>`;
  // 30분 칸 가운데 보이는 가장 큰 값(표와 지도가 같은 색 눈금을 씀)
  function slotMax(m) {
    let mx = 1;
    for (let i = 0; i < m.R; i++) for (let j = 0; j < m.W; j++) if (!m.H[i][j] && m.A[i][j] > mx) mx = m.A[i][j];
    return mx;
  }
  // 집계표 줄과 지도: 고른 행정동 경계를 굵게, 표 줄을 칠함
  function pickDong(c, zoom = true, at = null, pt = null) {
    const d = D[c];
    if (!d) return;
    if (T.selC && T.selC !== c && polys && polys[T.selC]) polys[T.selC].closeTooltip();
    selPop = null; map.closePopup();
    if (T.selC === c || (at && Date.now() - shut.t < 400 && (shut.c === c || nearPt(shut.p, pt)))) c = null;   // 같은 줄이나 같은 동을 다시 누르면 풂(지도는 누를 때 팝업이 먼저 닫힘)
    const extra = !c && T.selC && heatArgs && document.querySelectorAll('#layHeat tbody tr[data-c]').length > 15;
    T.selC = c;
    if (extra) taxiHeat(...heatArgs);
    if (c && heatArgs && !q(`#layHeat tr[data-c="${CSS.escape(c)}"]`)) taxiHeat(...heatArgs);    // 상위 15곳 밖이면 표 끝에 붙임
    markDong(c);
    if (!c) return;
    if (at && !narrow()) { const tr = q(`#layHeat tr[data-c="${CSS.escape(c)}"]`); if (tr) tr.scrollIntoView({ block: 'nearest' }); }
    if (zoom) { foldLegend(); map.setView([d.cy, d.cx], narrow() ? 12.5 : 13, { animate: false }); }
    openSel(c, zoom || !at ? [d.cy, d.cx] : at, zoom ? null : pt);
  }
  const shut = { c: null, t: 0, p: null };                 // 팝업이 닫힌 동, 때, 연 자리(지도 다시 누름 = 풀기)
  const nearPt = (a, b) => !!(a && b && a.distanceTo(b) < 12);   // 같은 자리를 다시 누름(팝업이 지도를 옮겨 이웃 동이 열렸음)
  function openSel(c, at, pt = null) {
    const tt = polys && polys[c] && (polys[c].ftip || (polys[c].getTooltip() && polys[c].getTooltip().getContent()));
    if (!tt) return;
    const pop = L.popup(popOpt()).setLatLng(at).setContent(tt);
    pop.on('remove', () => {
      if (selPop !== pop) return;
      selPop = null; shut.c = c; shut.t = Date.now(); shut.p = pt;
      if (polys && polys[c]) polys[c].closeTooltip();
      if (T.selC !== c) return;
      const extra = heatArgs && document.querySelectorAll('#layHeat tbody tr[data-c]').length > 15;
      T.selC = null; markDong(null);
      if (extra) taxiHeat(...heatArgs);
    });
    selPop = pop; pop.openOn(map);
  }
  function markDong(c) {
    document.querySelectorAll('#layHeat tbody tr[data-c]').forEach((tr) => { const on = tr.dataset.c === c; tr.classList.toggle('sel', on); const b = tr.querySelector('.hrow'); if (b) b.setAttribute('aria-pressed', String(on)); });
    selOutline();
  }
  let selPop = null, heatArgs = null;                      // 고른 동의 팝업: 슬라이더를 옮기면 내용도 따라감(selOutline), 마지막 표 그리기 인자
  function selOutline() {
    if (!polys) return;
    if (selPop && map.hasLayer(selPop) && T.selC && polys[T.selC]) selPop.setContent(polys[T.selC].ftip || polys[T.selC].getTooltip().getContent());
    for (const c in polys) if (polys[c].setStyle) polys[c].setStyle(c === T.selC ? { weight: 3, color: '#165cc9', opacity: 1 } : { weight: 0.6, color: '#b5bdc9', opacity: 0.8 });
    if (T.selC && polys[T.selC] && polys[T.selC].bringToFront) polys[T.selC].bringToFront();
  }
  function heatCols(s = T.slot) {
    document.querySelectorAll('#layHeat [data-j]').forEach((c) => c.classList.toggle('on', +c.dataset.j === s));
    const w = q('.heatwrap'), th = s >= 0 && q(`#layHeat th[data-j="${s}"]`);
    if (w && s < 0) w.scrollLeft = 0;
    if (!w || !th) return;
    const first = q('#layHeat th').offsetWidth, last = q('#layHeat.has-tot th:last-child'), lw = last ? last.offsetWidth : 0;
    const l = th.offsetLeft - first, r = th.offsetLeft + th.offsetWidth - w.clientWidth + lw + (lw ? 30 : 0);
    if (w.scrollLeft > l) w.scrollLeft = Math.max(0, l); else if (w.scrollLeft < r) w.scrollLeft = r;
  }
  function taxiMap(m, slots) {
    const W = m.W, j = T.slot < 0 ? W : T.slot, codes = memo.codes, dev = T.src === 'dev';
    let mx = 1;
    if (T.slot < 0) { for (let i = 0; i < m.R; i++) if (!m.H[i][j] && m.A[i][j] > mx) mx = m.A[i][j]; } else mx = slotMax(m);
    const sk = T.slot < 0 ? '' : slotS(slots, T.slot), tunit = T.src === 'dev' ? (sk ? `(${sk})` : '') : `(${sk ? sk + ', ' : ''}${LD.taxi.nights[T.nt]}밤 합)`;
    const fresh = !polys, when = slotRange(slots, T.slot), per = dev ? '이 기기' : `가상 자료, 4주 ${LD.taxi.nights[T.nt]}밤 합`, nw = narrow();
    if (fresh) polys = {};
    codes.forEach((c, i) => {
      const d = D[c]; if (!d) return;
      const hid = m.H[i][j], k = hid ? -1 : stepK(m.A[i][j], mx, TAXI_RAMP.length);
      const st = { fillColor: hid ? HID : TAXI_RAMP[k], fillOpacity: hid ? 0.55 : 0.8 };
      const tip = `${esc(d.n)}<br>${hid ? '비공개' : `${fmt(m.A[i][j])}건${tunit}`}`, tipS = tip;
      if (fresh) {
        polys[c] = L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.6, color: '#b5bdc9', opacity: 0.8, ...st })
          .bindTooltip(nw ? tipS : tip, tipOpt()).on('click', (e) => pickDong(c, false, e.latlng, e.containerPoint)).addTo(G);
      } else { polys[c].setStyle(st); polys[c].setTooltipContent(nw ? tipS : tip); }
      polys[c].ftip = tip;
    });
    selOutline();
    const hidLine = `<div class="laysw"><span class="sw blk" style="background:${HID}"></span>비공개</div>`;
    const title = dev ? `택시 포함 경로(건${sk ? ', ' + sk : ''})` : `${sk ? sk + ', ' : ''}${LD.taxi.nights[T.nt]}밤 합(건, 가상 자료)`;
    setLegend(mx >= K ? rampLegend(title, TAXI_RAMP, '10건', `${fmt(mx)}건`, hidLine, midK(mx)) : `<b>${title}</b><br>모두 비공개${hidLine}`);
  }
  function taxiExport(m, R, kind) {
    const X = LD.taxi, t = exportTable(m, R.codes, dname), today = ymd(), dev = T.src === 'dev';
    const src = dev ? '막차계산기 익명 기록(이 기기)' : '가상 자료(생활이동 OD 가운데 N버스로 환승 없이 갈 수 없는 택시와 승용차 통행의 2%를 막차계산기 선택으로 가정, 30분 칸은 1시간 값을 나눈 추정)';
    const per = dev ? '이 기기 기록 전체' : `4주(${X.nights[T.nt]}밤) 합`;
    const rule = `${K}건 미만 칸은 비공개. 합계에서 빼서 드러나지 않게 다른 칸도 비공개(2차 가림). 개별 기록은 넣지 않음.`;
    const att = dev ? '' : '출처: 서울특별시·KT, 서울시 통신데이터';
    const name = `택시포함경로_${dev ? '이기기기록' : '가상자료'}_${NTN[T.nt].replace(/ /g, '')}_${T.side === 'o' ? '출발동' : '도착동'}_${today}`;
    let body, type;
    if (kind === 'csv') {
      body = toCSV(t, X.slots, `${src}, ${NTN[T.nt]}, ${SIDEN[T.side]}, ${per}, 00:00~05:00, 단위: 막차계산기에서 택시가 포함된 경로를 선택한 건수(건), ${rule}${att ? ' ' + att : ''}`);
      type = 'text/csv;charset=utf-8';
    } else {
      body = JSON.stringify({ made: new Date().toISOString(), source: src, demo: !dev, night: NTN[T.nt], side: SIDEN[T.side], period: per,
        unit: '막차계산기에서 택시가 포함된 경로를 선택한 건수(건)', rule, slots: X.slots, rows: t.rows, total: t.total, attribution: att }, null, 1);
      type = 'application/json';
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([body], { type })); a.download = `${name}.${kind}`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------------- 택시 포함 경로: 서버 집계(GET /api/log/agg, api.json에 'log'가 있을 때만, 머리 주석) ----------------
  const NONE = '#eef1f5';                                  // 0건이거나 서버 집계에 없는 동(따릉이 층의 '자료 없음'과 같은 빛)
  // '이 기기 기록' 단추는 두지 않음(시 담당자 컴퓨터에는 기록이 없음). 서버가 없으면 가상 자료 하나라 단추도 없음
  const srcSeg = () => (SRV.log ? seg('laySrc', '자료', [['srv', '서버 집계'], ['demo', '가상 자료']], T.src, 'v') : '');
  // 밤 유형마다 한 번 받아 두고 AGG_TTL이 지나면(또는 '다시 받기') 다시 받음. 다시 받는 동안은 앞서 받은 표를 그대로 보임
  function aggGet(nt, force) {
    const c = SRV.agg[nt];
    if (c && (c.busy || (!force && Date.now() - c.t < AGG_TTL))) return c;
    const e = { t: Date.now(), busy: true, d: null, old: c ? c.d || c.old : null, err: '' };
    SRV.agg[nt] = e;
    fetch(`/api/log/agg?mode=taxi&nt=${nt === 'he' ? 'he' : 'wd'}`, { cache: 'no-store', credentials: 'omit' })
      .then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then((j) => {
        if (!j || typeof j !== 'object' || !Array.isArray(j.slots) || !j.o || typeof j.o !== 'object' || !j.d || typeof j.d !== 'object') throw new Error('답 꼴이 다름');
        e.d = j;
      })
      .catch((err) => { e.err = String((err && err.message) || err); })
      .finally(() => {
        e.busy = false; e.t = Date.now();
        if (SRV.agg[nt] === e && on && LAYS.has(S.tab) && T.lay === 'taxi' && T.src === 'srv' && T.nt === nt) draw();
      });
    return e;
  }
  // 서버 표(동 → 서버 칸 48개) → 이 층의 칸(LD.taxi.slots = 00:00~04:30)만. 값: 수(0 = 기록 없음) 또는 null(서버가 가림). 콘솔 행정동에 없는 코드는 뺌
  function srvRows(j, side, slots) {
    const at = slots.map((s) => j.slots.indexOf(s)), src = j[side] && typeof j[side] === 'object' ? j[side] : {}, rows = [], byC = new Map();
    let vis = 0, hid = 0, nd = 0;
    for (const c of Object.keys(src).sort()) {
      const a = src[c];
      if (!D[c] || !Array.isArray(a)) continue;
      const v = at.map((k) => { const x = k < 0 ? null : a[k]; return x == null || !Number.isFinite(+x) ? null : Math.max(0, +x); });
      let any = false;
      for (const x of v) { if (x == null) hid++; else if (x > 0) { vis++; any = true; } }
      const r = { c, v };
      if (any) { nd++; rows.push(r); }                    // 표와 내보내기: 이 칸들에 보이는 값이 있는 동만
      byC.set(c, r);                                      // 지도: 서버가 보낸 동 모두(가린 칸은 회색)
    }
    return { rows, byC, vis, hid, nd };
  }
  function drawTaxiSrv() {
    const slots = LD.taxi.slots, W = slots.length, e = aggGet(T.nt), j = e.d || e.old;
    const ctl = seg('layNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'v') + seg('laySide', '집계 기준', [['o', '출발'], ['d', '도착']], T.side, 'v') + srcSeg();
    const bindCtl = () => {
      bindSegL('layNt', 'v', (v) => { T.nt = v; S.nt = v; });
      bindSegL('laySide', 'v', (v) => { T.side = v; });
      bindSegL('laySrc', 'v', (v) => { T.src = v; SRV.picked = true; });
      const b = q('#layAgg');
      if (b) b.addEventListener('click', () => { aggGet(T.nt, true); draw(); });
    };
    const errLine = e.err ? `<p class="note err">서버 집계를 받지 못했습니다(${esc(e.err)})</p>` : '';
    if (!j) {
      q('#layIn').innerHTML = (errLine || '<p class="note">서버 집계를 불러오는 중…</p>') + ctl
        + (e.err ? '<div class="row"><button type="button" class="btn ghost" id="layAgg">다시 불러오기</button></div>' : '');
      bindCtl();
      setLegend(`<b>택시 포함 경로(서버 집계)</b><br>${e.err ? '수신 실패' : '불러오는 중…'}`);
      return;
    }
    const R = srvRows(j, T.side, slots);
    if (!(T.sslot >= 0 && T.sslot < W)) {                 // 처음: 보이는 값이 가장 많은 칸(합계 칸이 없어 '모든 시각'은 두지 않음)
      let best = 0, bs = -1;
      for (let s = 0; s < W; s++) { let t = 0; for (const r of R.rows) t += r.v[s] || 0; if (t > bs) { bs = t; best = s; } }
      T.sslot = best;
    }
    q('#layIn').innerHTML = errLine + kpis([
      [`${fmt(R.vis)}<small>칸</small>`, `공개 칸(전체 ${fmt(C.dongs.length * W)}칸)`],
      [`${fmt(R.hid)}<small>칸</small>`, '비공개 칸'],
      [`${fmt(R.nd)}<small>곳</small>`, `공개 행정동${j.demo ? ', 가상 자료 포함' : ''}`],
    ]) + ctl
      + `<div class="row"><span class="lbl">시간대</span><input type="range" id="laySlot" min="0" max="${W - 1}" step="1" value="${T.sslot}" aria-label="지도에 표시할 30분 단위 시간대"><span class="sstep"><button type="button" class="btn" data-d="-1" aria-label="앞 시간대">◀</button><button type="button" class="btn" data-d="1" aria-label="다음 시간대">▶</button></span><span id="laySlotT" class="lay-slot"></span></div>`
      + `<h2>상위 15곳(건) <small>${HIDE_MARK} = 비공개</small></h2>${HEATBOX}`
      + '<div class="row"><button type="button" class="btn" id="layCsv">CSV 내보내기</button><button type="button" class="btn ghost" id="layAgg">다시 불러오기</button></div>';
    bindCtl();
    const sl = q('#laySlot');
    slotSteps(sl);
    sl.addEventListener('input', () => { T.sslot = +sl.value; taxiMapSrv(R, slots); srvSlotText(slots); heatCols(T.sslot); });
    q('#layCsv').addEventListener('click', () => taxiExportSrv(R, j, slots, 'csv'));
    srvSlotText(slots); taxiHeatSrv(R, slots); taxiMapSrv(R, slots);
    if (T.selC && D[T.selC]) openSel(T.selC, [D[T.selC].cy, D[T.selC].cx]);
  }
  function srvSlotText(slots) {
    const s = slotRange(slots, T.sslot), t = q('#laySlotT'), sl = q('#laySlot');
    if (t) t.textContent = s;
    if (sl) sl.setAttribute('aria-valuetext', s);
  }
  function taxiHeatSrv(R, slots) {
    const tot = (r) => r.v.reduce((s, x) => s + (x || 0), 0);      // 줄 순서만 정함(화면에 내지 않음)
    const rows = R.rows.slice().sort((a, b) => tot(b) - tot(a) || a.c.localeCompare(b.c));
    let mx = 1;
    for (const r of R.rows) for (const x of r.v) if (x != null && x > mx) mx = x;
    const td = (x, j) => {
      if (x == null) return `<td class="h" data-j="${j}" title="비공개">${HIDE_MARK}</td>`;
      if (!(x > 0)) return `<td data-j="${j}">0</td>`;
      const k = stepK(x, mx, TAXI_RAMP.length);
      return `<td data-j="${j}" style="background:${TAXI_RAMP[k]};color:${k >= 5 ? '#fff' : '#18263e'}">${fmt(x)}</td>`;
    };
    q('#layHeat').innerHTML = `<thead><tr><th scope="col">${SIDEN[T.side]}</th>${slots.map((s, j) => `<th scope="col" data-j="${j}">${s.replace(/^0/, '')}</th>`).join('')}</tr></thead><tbody>`
      + (rows.length ? rows.slice(0, 15).map((r) => `<tr data-c="${esc(r.c)}"${r.c === T.selC ? ' class="sel"' : ''}><td title="${esc(dname(r.c))}">${rowBtn(r.c)}</td>${r.v.map(td).join('')}</tr>`).join('')
        : `<tr><td colspan="${slots.length + 1}">공개 값 없음</td></tr>`) + '</tbody>';
    q('#layHeat').querySelectorAll('tbody tr[data-c]').forEach((tr) => tr.addEventListener('click', () => pickDong(tr.dataset.c)));
    heatCols(T.sslot); heatShade();
  }
  function taxiMapSrv(R, slots) {
    const j = T.sslot;
    let mx = 1;
    for (const r of R.rows) { const x = r.v[j]; if (x != null && x > mx) mx = x; }
    const fresh = !polys;
    if (fresh) polys = {};
    for (const d of C.dongs) {
      const r = R.byC.get(d.c), x = r ? r.v[j] : undefined;
      let st, msg;
      if (x === undefined) { st = { fillColor: NONE, fillOpacity: 0.25 }; msg = '집계 없음'; }
      else if (x === null) { st = { fillColor: HID, fillOpacity: 0.55 }; msg = '비공개(10건 미만 등)'; }
      else if (!(x > 0)) { st = { fillColor: NONE, fillOpacity: 0.25 }; msg = '0건'; }
      else { st = { fillColor: TAXI_RAMP[stepK(x, mx, TAXI_RAMP.length)], fillOpacity: 0.8 }; msg = `택시 포함 경로 선택 ${fmt(x)}건`; }
      const tip = `${esc(d.n)}<br>${NTN[T.nt]}, ${SIDEN[T.side]}, ${slotRange(slots, j)}<br>${msg}`, tipS = `${esc(d.n)}<br>${msg}`;
      if (fresh) {
        polys[d.c] = L.polygon(d.g.map((p) => p.map((rr) => rr.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.6, color: '#b5bdc9', opacity: 0.8, ...st })
          .bindTooltip(narrow() ? tipS : tip, tipOpt()).on('click', (e) => pickDong(d.c, false, e.latlng, e.containerPoint)).addTo(G);
      } else if (polys[d.c]) { polys[d.c].setStyle(st); polys[d.c].setTooltipContent(narrow() ? tipS : tip); }
      if (polys[d.c]) polys[d.c].ftip = tip;
    }
    const extra = `<div class="laysw"><span class="sw blk" style="background:${HID}"></span>비공개</div>`
      + `<div class="laysw"><span class="sw blk" style="background:${NONE};box-shadow:inset 0 0 0 1px #b5bdc9"></span>0건, 집계 없음</div>`;
    selOutline();
    const title = `택시 포함 경로(서버 집계, ${SIDEN[T.side]}, ${slotRange(slots, j)})`;
    setLegend(mx >= K ? rampLegend(title, TAXI_RAMP, `${K}건`, `${fmt(mx)}건`, extra, midK(mx)) : `<b>${title}</b><br>공개 값 없음${extra}`);
  }
  function taxiExportSrv(R, j, slots, kind) {
    const today = ymd(), rows = R.rows;      // 00:00~04:59에 보이는 값이 있는 동만(srvRows)
    const src = `막차계산기 익명 기록(서버 집계${j.demo ? ', 가상 기록 포함' : ''})`, per = `${j.from}~${j.to}(12주)`;
    const rule = `${K}건 미만 칸과 합계로 역산할 수 있는 칸은 서버가 비공개로 보냄(2차 가림). 합계는 내지 않음. 00:00~04:59에 보이는 값이 없는 동은 뺌. 개별 기록은 넣지 않음.`;
    const name = `택시포함경로_서버집계_${NTN[T.nt].replace(/ /g, '')}_${T.side === 'o' ? '출발동' : '도착동'}_${today}`;
    let body, type;
    if (kind === 'csv') {
      const qq = (s) => { s = String(s); return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
      const out = [qq(`# ${src}, ${NTN[T.nt]}, ${SIDEN[T.side]}, ${per}, 00:00~04:59, 단위: 막차계산기에서 택시가 포함된 경로를 선택한 건수(건), ${rule}`), ['행정동코드', '행정동', ...slots].map(qq).join(',')];
      for (const r of rows) out.push([r.c, dname(r.c), ...r.v.map((x) => (x == null ? '비공개' : String(x)))].map(qq).join(','));
      body = '﻿' + out.join('\r\n') + '\r\n';
      type = 'text/csv;charset=utf-8';
    } else {
      body = JSON.stringify({ made: new Date().toISOString(), source: src, demo: !!j.demo, night: NTN[T.nt], side: SIDEN[T.side], period: per, from: j.from, to: j.to,
        unit: '막차계산기에서 택시가 포함된 경로를 선택한 건수(건)', rule, slots, rows: rows.map((r) => ({ code: r.c, name: dname(r.c), v: r.v })) }, null, 1);
      type = 'application/json';
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([body], { type })); a.download = `${name}.${kind}`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ---------------- 공통: 파일 내려받기, CSV 한 줄, 좁은 화면 ----------------
  function saveFile(name, body, type) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([body], { type })); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const ymd = () => { const d = new Date(), z = (x) => String(x).padStart(2, '0'); return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}`; };
  const csvLine = (arr) => arr.map((x) => { const v = x == null ? '' : String(x); return /[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; }).join(',');
  const narrow = () => !!(root.matchMedia && root.matchMedia('(max-width:820px)').matches);
  const bnm = (s) => String(s || '').trim().replace(/^(\d+)\.\s*/, '$1. ');
  const bnoNo = (s) => String(s || '').trim().replace(/^\d+\.\s*/, '');      // 팝업: 대여소 번호는 빼고 이름만(번호는 CSV), 대여소 이름 '2237.서울남부터미널' → '2237. 서울남부터미널'
  const ppl = (n) => fmt(n, n < 10 ? 1 : 0);                              // 사람 수(밤 평균): 10명 이상이면 정수
  const nw1 = (t) => `<span class="nw">${t}</span>`;                     // 팝업에서 '51회/'와 '밤' 사이가 끊기지 않게

  // ---------------- 따릉이 대여소 후보 ----------------
  // 수는 모두 출발 및 도착(통행 하나의 출발지와 도착지를 따로 계산: 만들기/build_console_layers.py ends). '기종점'은 버스 행정에서 노선 기점과 종점이라 쓰지 않음
  function drawBike() {
    const B = LD.bike, st = B.stat, P = B.par;
    q('#layIn').innerHTML = kpis([
      [`${fmt(st.far)}<small>회/밤</small>`, `정류소 ${P.farN}m 초과 <span class="nw">출발 및 도착(${fmt(st.far / st.ends * 100)}%)</span>`],
      [`${fmt(st.farnob)}<small>회/밤</small>`, `대여소도 ${P.nearB}m 초과`],
      [`${fmt(B.cands.length)}<small>곳</small>`, '신설 후보'],
    ])
      + `<div class="row"><label class="chk"><input type="checkbox" id="laySt"${T.showSt ? ' checked' : ''}> 기존 대여소 ${fmt(B.stations.length)}곳</label></div>`
      + `<h2>신설 후보 <small>단축 합계(최대) 순</small></h2><ol class="list" id="layCand"></ol>`
      + '<div class="row"><button type="button" class="btn" id="layBikeCsv">CSV 내보내기</button></div>'
      + '<p class="note">출처: 서울특별시·KT, 서울시 통신데이터, 서울특별시 공공데이터</p>';
    q('#laySt').addEventListener('change', (e) => { T.showSt = e.target.checked; bikeMap(); });
    q('#layCand').innerHTML = B.cands.map((c, i) => `<li tabindex="0" role="button" aria-pressed="${String(T.cand === i)}" data-i="${i}"${T.cand === i ? ' class="sel"' : ''}><span class="t"><b>${i + 1}. ${esc(candNm(i))}</b>`
      + `</span><span class="n">${fmt(c.gain)}분/밤</span></li>`).join('');
    q('#layCand').querySelectorAll('li').forEach((li) => onAct(li, () => pickCand(+li.dataset.i, true)));
    q('#layBikeCsv').addEventListener('click', bikeExport);
    bikeMap();
    if (T.layFit && T.cand == null) { fitPts(B.cands.map((c) => [c.y, c.x]), narrow() ? 14 : 11); declutter(); }
  }
  // 후보 이름: 같은 행정동에 후보가 둘 이상이면 '역삼1동 A'처럼 나눔(목록에 같은 이름 두 줄이 보이지 않게)
  function candNm(i) {
    const cs = LD.bike.cands, d = cs[i].dong, same = cs.map((c, k) => [c.dong, k]).filter(([x]) => x === d).map(([, k]) => k);
    return same.length < 2 ? short(d) : `${short(d)} ${'ABCDE'[same.indexOf(i)] || same.indexOf(i) + 1}`;
  }
  let bikeSel = null;
  const bikeFull = (v, P) => (v ? `출발 및 도착 ${fmt(v[0])}회/밤<br>정류소 ${P.farN}m 초과 ${fmt(v[1])}회/밤<br><b>대여소도 ${P.nearB}m 초과 ${fmt(v[3])}회/밤</b>` : '자료 없음');
  const NORTH = new Set(['종로구', '중구', '용산구', '성동구', '광진구', '동대문구', '중랑구', '성북구', '강북구', '도봉구', '노원구', '은평구', '서대문구', '마포구']);
  let stopGu = null;
  const crossHan = (c) => {                                 // 직선거리로 고른 정류소가 한강 건너(강북 ↔ 강남)인지: 후보 행정동 코드와 정류소 자치구로 가름
    if (!stopGu) { stopGu = {}; const ci = LD.safe.cols.indexOf('ars'), gi = LD.safe.cols.indexOf('gu'); LD.safe.rows.forEach((r) => { stopGu[r[ci]] = r[gi]; }); }
    const sg = stopGu[c.ars];
    return !!sg && !sg.includes('시') && sg.endsWith('구') && (+String(c.dong).slice(0, 5) < 11470) !== NORTH.has(sg);
  };
  const bshut = { c: null, t: 0, p: null };                // 팝업이 닫힌 동, 때, 연 자리(다시 누름 = 닫기)
  function bikeMap() {
    G.clearLayers(); bikeSel = null;
    const B = LD.bike, P = B.par, mx = Math.max(1, ...Object.values(B.dongs).map((v) => v[3]));
    const nw = narrow();
    for (const d of C.dongs) {
      const v = B.dongs[d.c], x = v ? v[3] : 0, k = x > 0 ? step(x, mx, BIKE_RAMP.length) : -1;
      L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.6, color: '#b5bdc9', opacity: 0.8, fillColor: k < 0 ? '#eef1f5' : BIKE_RAMP[k], fillOpacity: k < 0 ? 0.25 : 0.7 })
        .on('add', function () { this.bop = k < 0 ? 0.25 : 0.7; bikeFade(this); })
        .bindTooltip(`${esc(d.n)}<br>${v && nw ? `정류소 ${P.farN}m, 대여소 ${P.nearB}m 초과 ${fmt(v[3])}회/밤` : bikeFull(v, P)}`, tipOpt())
        .on('click', (e) => {
          if (Date.now() - bshut.t < 400 && (bshut.c === d.c || nearPt(bshut.p, e.containerPoint))) return;
          const pt = e.containerPoint;
          L.popup(popOpt()).setLatLng(e.latlng).setContent(`${esc(d.n)}<br>${bikeFull(v, P)}`).on('remove', () => { bshut.c = d.c; bshut.t = Date.now(); bshut.p = pt; }).openOn(map);
        }).addTo(G);
    }
    // 기존 대여소 점도 행정동과 같은 캔버스에(다른 칸 캔버스가 위에 있으면 행정동 팝업이 안 뜸)
    if (T.showSt) B.stations.forEach(([x, y], i) => L.circleMarker([y, x], { renderer: canvas, pane: 'dong', radius: 2, stroke: false, interactive: !coarse, fillColor: '#26364d', fillOpacity: 0.7 }).bindTooltip(`따릉이 ${esc(bnm(B.names[i]))}`, { className: 'lbltip' }).addTo(G));
    const sz = narrow() ? 28 : 22;
    // 순위가 높은 후보가 위에(고른 후보는 맨 위). 그리는 것은 declutter(겹치면 아래 순위는 확대할 때까지 숨김)
    bikeMk = B.cands.map((c, i) => L.marker([c.y, c.x], { icon: L.divIcon({ className: 'laynum' + (T.cand === i ? ' sel' : ''), html: String(i + 1), iconSize: [sz, sz] }), keyboard: false, zIndexOffset: T.cand === i ? 2000 : (B.cands.length - i) * 10 })
      .bindTooltip(`후보 ${i + 1}, ${esc(candNm(i))}<br>단축 ${fmt(c.gain)}분/밤(최대)`, { className: 'lbltip', direction: 'top', offset: [0, -sz / 2] })
      .on('click', (e) => pickCand(i, false, e.containerPoint)));
    mkG = L.layerGroup().addTo(G);
    if (T.cand != null) candLines(T.cand);
    const mid = `${fmt(Math.round(Math.expm1(Math.log1p(mx) / 2)))}회`;
    setLegend(rampLegend(`정류소 ${P.farN}m, 대여소 ${P.nearB}m 초과(회/밤)`, BIKE_RAMP, '0회 초과', `${fmt(mx)}회`,
      '<div class="laysw"><span class="sw blk" style="background:#eef1f5;box-shadow:inset 0 0 0 1px #b5bdc9"></span>0회</div>'
      + `<div class="laysw"><span class="laynum lg">1</span>후보 순위</div>${T.showSt ? '<div class="laysw"><span class="sw dot" style="background:#26364d"></span>기존 대여소</div>' : ''}`
      + '<div class="laysw" id="layMkHid"></div>', mid));
    declutter();
  }
  // 번호 표지가 겹치면(낮은 확대) 순위가 높은 것만 그림: 아래 번호가 가려 '21'이 '2'로 읽히지 않게. 확대하면 다시 계산
  let bikeMk = [], mkG = null;
  function declutter() {
    if (!mkG || !bikeMk.length) return;
    mkG.clearLayers();
    const lim = (narrow() ? 28 : 22) * 0.8, shown = [];
    const order = bikeMk.map((_, i) => i);
    if (T.cand != null) { order.splice(order.indexOf(T.cand), 1); order.unshift(T.cand); }
    let miss = 0;
    const lg = q('#map .legend'), mr = map.getContainer().getBoundingClientRect(), lr = lg ? lg.getBoundingClientRect() : null;
    const sz = map.getSize(), r = lim / 1.6, atMin = map.getZoom() <= map.getMinZoom();   // 더 줄일 수 없을 때만 '지도 밖'을 계산
    for (const i of order) {
      const pt = map.latLngToContainerPoint(bikeMk[i].getLatLng());
      const off = (atMin && (pt.x < r || pt.y < r || pt.x > sz.x - r || pt.y > sz.y - r))
        || (lr && pt.x + mr.left > lr.left - r && pt.x + mr.left < lr.right + r && pt.y + mr.top > lr.top - r && pt.y + mr.top < lr.bottom + r);     // 지도 밖(휴대폰은 최소 줌이라 서울 끝 후보가 잘림)
      if (shown.some((o) => Math.abs(o.x - pt.x) < lim && Math.abs(o.y - pt.y) < lim)) { miss++; continue; }
      shown.push(pt); bikeMk[i].addTo(mkG);
      if (off) miss++;
    }
    const n = q('#layMkHid');
    if (n) { n.textContent = ''; n.hidden = true; }   // '안 보이는 후보 n곳' 줄은 두지 않음(확대하면 보임)
  }
  const bikeFade = (pl) => pl.setStyle({ fillOpacity: map.getZoom() >= 14 ? Math.min(pl.bop, 0.2) : pl.bop });   // 확대 14 이상: 행정동 칠을 옅게

  map.on('zoomend', () => { if (on && T.lay === 'bike') { declutter(); G.eachLayer((l) => { if (l.bop != null) bikeFade(l); }); } });
  function candLines(i) {
    const c = LD.bike.cands[i];
    if (bikeSel) bikeSel.clearLayers(); else bikeSel = L.layerGroup().addTo(G);
    // 정류소까지 점선과 정류소 표지는 그리지 않음: 후보만 보임. 이름은 팝업에(긴 이름표가 후보 번호와 지도 단추를 덮지 않게)
  }
  let stopMk = null;
  let candPop = null;
  function unCand() {
    T.cand = null;
    document.querySelectorAll('#layCand li').forEach((li) => { li.classList.remove('sel'); li.setAttribute('aria-pressed', 'false'); });
    bikeMap();
  }
  function pickCand(i, fromList, pt = null) {
    if (T.cand === i) {                                     // 같은 후보를 다시 누르면 풂(택시 표와 같게)
      candPop = null; map.closePopup(); unCand(); return;
    }
    const c = LD.bike.cands[i], P = LD.bike.par, nw = narrow();
    T.cand = i;
    document.querySelectorAll('#layCand li').forEach((li) => { const on = +li.dataset.i === i; li.classList.toggle('sel', on); li.setAttribute('aria-pressed', String(on)); });
    bikeMap();
    // 움직임 없이 맞춘 뒤 팝업을 열어야 팝업이 지도 안으로 당겨짐(휴대폰에서 팝업 윗부분이 머리 밑에 가리지 않게)
    foldLegend();
    const below = false, dl = 0.004,   // 후보 둘레에 맞춤(below는 늘 false)
      ph = nw ? 110 : 190, sd = nw ? [72, 20] : [40, 40];
    const lgd = q('#map .legend'), lb = nw || !lgd ? 0 : lgd.offsetHeight + 8;
    let padT = below ? 50 : ph, padB = (below ? ph + 10 : (nw ? 58 : 40)) + lb;
    const room = map.getSize().y - 60;
    if (padT + padB > room) { padB -= lb; if (padT + padB > room) { const k = room / (padT + padB); padT *= k; padB *= k; } }
    map.fitBounds(L.latLngBounds([[c.y - dl * 0.6, c.x - dl], [c.y + dl * 0.6, c.x + dl]]), { paddingTopLeft: [sd[0], padT], paddingBottomRight: [sd[1], padB], maxZoom: 16, animate: false });
    const pop = L.popup({ ...popOpt(), className: below ? 'laypop below' : 'laypop', offset: [0, -(nw ? 10 : 6)] }).setLatLng([c.y, c.x]);
    pop.on('remove', () => {
      if (candPop !== pop) return;
      candPop = null; bshut.c = null; bshut.t = Date.now(); bshut.p = pt;
      setTimeout(() => { if (on && T.cand === i) unCand(); }, 0);      // 표지를 다시 그리기 전에 누른 번호가 먼저 열리게
    });
    candPop = pop;
    pop.setContent(`<b>후보 ${i + 1}, ${esc(candNm(i))}</b><br>단축 합계(최대) ${nw1(`${fmt(c.gain)}분/밤`)}<br>`
      + `기존 대여소 ${esc(bnoNo(c.bName))} ${fmt(c.bD)}m`).openOn(map);   // 팝업에는 정류소, 한강 건너, 정류소 쪽 신설 문구를 넣지 않음(CSV에만)
    if (below && pop.getElement()) { pop.options.offset = L.point(0, pop.getElement().offsetHeight + (nw ? 40 : 36)); pop.update(); }   // below가 늘 false라 실행되지 않음. 팝업 아래 여백 20px + 표지 반
    if (stopMk) stopMk.openTooltip();
    const li = q(`#layCand li[data-i="${i}"]`);
    if (li) { if (fromList) li.focus({ preventScroll: true }); else if (!narrow()) li.scrollIntoView({ block: 'nearest' }); }
  }
  function bikeExport() {
    const B = LD.bike, P = B.par, today = ymd();
    const head = `# 따릉이 대여소 신설 후보 ${B.cands.length}곳, 01~04시 2km 이상 통행의 출발 및 도착(8~10월 밤 평균) 중 N버스 정류소 ${P.farN}m, 대여소 ${P.nearB}m 초과, 접근 시간 단축 순(걸어서 정류소까지 대비 새 대여소까지 걷기 + 자전거 + 빌리고 반납 ${P.over}분, 도보 ${P.walk}m/분, 자전거 ${P.bike}m/분, 길 = 직선 × ${P.detour}, 자전거 ${P.maxBike / 1000}km 이내, 후보 주변 ${P.nearB}m의 출발 및 도착 합계: 행정동 경계를 넘음). 거리는 직선. ARS는 5자리(앞자리 0 포함). 출처: 서울특별시·KT, 서울시 통신데이터(생활이동, 생활인구), 따릉이 대여소 = 서울특별시 공공데이터(공공자전거 대여소 정보)`;
    const out = [csvLine([head]), csvLine(['순위', '후보', '행정동코드', '행정동', '위도', '경도', '접근 시간 단축 합계(분/밤)', `후보 주변 ${P.nearB}m 출발 및 도착(회/밤)`, '가장 가까운 기존 대여소', '기존 대여소 거리(m)', 'N버스 정류소', 'ARS', '정류소 거리(m)', `정류소 ${P.pairB}m 안 대여소`, '정류소 쪽 대여소 거리(m)', '정류소 쪽도 신설', '한강 건너 정류소'])];
    B.cands.forEach((c, i) => out.push(csvLine([i + 1, candNm(i), c.dong, dname(c.dong), c.y, c.x, c.gain, c.n, bnm(c.bName), c.bD, c.stop, c.ars, c.stopD, c.pair ? bnm(c.pairName) : '', c.pair ? c.pairD : '', c.pair ? '' : 'Y', crossHan(c) ? 'Y' : ''])));
    saveFile(`따릉이대여소후보_${today}.csv`, '﻿' + out.join('\r\n') + '\r\n', 'text/csv;charset=utf-8');
  }

  // ---------------- 안전 취약 정류소 ----------------
  // 방범시설 지수 = 250m 안 CCTV, 보안등, 비상벨 수의 N버스 정류소 안 백분위 평균(자치구 자료가 없는 시설은 빼고): scripts/policy/safe_return.py
  let safeCache = null;
  function safeRows() {
    if (safeCache) return safeCache;
    const ix = LD.safe.cols.map((c, i) => [c, i]);
    return (safeCache = LD.safe.rows.map((r) => Object.fromEntries(ix.map(([c, i]) => [c, r[i]]))));
  }
  const safeBin = (p) => { if (p == null) return -1; const k = SAFE_BIN.findIndex((b) => p < b); return k < 0 ? SAFE_BIN.length : k; };
  const layTxt = (v, s, u = '') => (s === 0 ? '자료 없음' : `${s === 2 ? '≈' : ''}${fmt(v)}${u}`);
  const lowPct = (p) => (p * 100 < 1 ? '1% 미만' : `${fmt(p * 100)}%`);
  // 백분위 말: 절반 아래는 '하위 n%', 위는 '상위 n%'(하위 85%처럼 읽기 어렵지 않게)
  const pctTxt = (p) => (p <= 0.5 ? `하위 ${lowPct(p)}` : `상위 ${lowPct(1 - p)}`);
  const gap = (r) => r.sL === 0 || r.sB === 0 || r.sC === 0;        // 자치구 자료가 없는 시설이 있음(지수는 남은 시설로)
  // 차고지, 환승 꼬리표(자료의 depot은 이름에 차고지, 환승센터, 환승주차장, 종점이 든 정류소: scripts/policy/safe_return.py). 이름에 든 것만 꼬리표 하나씩
  const depTags = (nm) => { const t = []; if (/차고지/.test(nm)) t.push('차고지'); if (/종점/.test(nm)) t.push('종점'); if (/환승센터|환승주차장/.test(nm)) t.push('환승'); return t.length ? t : ['차고지']; };
  function safeList(rows) {
    const ranked = rows.filter((r) => r.rank != null).sort((a, b) => a.rank - b.rank);
    return T.safeAll ? ranked.slice(0, 20) : rows.filter((r) => r.prio).sort((a, b) => (a.rank == null ? 1e9 : a.rank) - (b.rank == null ? 1e9 : b.rank));
  }
  function drawSafe() {
    const st = LD.safe.stat, rows = safeRows(), top = safeList(rows);
    q('#layIn').innerHTML = kpis([
      [`${fmt(st.prio)}<small>곳</small>`, '취약 정류소'],
      [`${fmt(st.prio_n)}<small>명/밤</small>`, '취약 정류소 하차 인원'],
      [`${fmt(st.prio_noanshim)}<small>곳</small>`, '취약 정류소 중 안심귀갓길 없음'],
    ])
      // 취약 정류소만 보임(T.safeAll은 늘 false)
      + `<h2>${T.safeAll ? '취약 상위 20곳' : '취약 순위'} <small>하차(명/밤)</small></h2><ol class="list" id="laySafeList"></ol>`
      + '<div class="row"><button type="button" class="btn" id="laySafeCsv">CSV 내보내기</button></div>';
    bindSegL('laySafeAll', 'v', (v) => { T.safeAll = v === '1'; T.safeKeep = T.safeSel; T.safeSel = null; T.safeFit = !T.safeKeep; });   // #laySafeAll 단추가 없어 실행되지 않음
    q('#laySafeList').innerHTML = top.map((r, i) => `<li tabindex="0" role="button" aria-pressed="false" data-a="${esc(r.ars)}"><span class="t"><b>${r.rank != null ? r.rank + '. ' : ''}${esc(r.nm)}</b> <small>(${esc(r.ars)})</small>${r.prio && T.safeAll ? '<span class="tag prio">취약</span>' : ''}${r.depot ? depTags(r.nm).map((t) => `<span class="tag depot">${t}</span>`).join('') : ''}${gap(r) ? `<span class="tag gapt">${[['CCTV', r.sC], ['보안등', r.sL], ['비상벨', r.sB]].filter(([, x]) => x === 0).map(([k]) => k).join(', ')} 자료 없음</span>` : ''}`
      + '</span>'   // 아래 줄(구와 동, 지수 하위 n%)은 두지 않음
      + `<span class="n">${ppl(r.n)}명/밤</span></li>`).join('');
    q('#laySafeList').querySelectorAll('li').forEach((li) => onAct(li, () => { const r = rows.find((x) => x.ars === li.dataset.a); if (r) pickSafe(r, true); }));
    q('#laySafeCsv').addEventListener('click', () => safeExport(rows));
    q('#layIn').insertAdjacentHTML('beforeend', '<p class="note">출처: 서울특별시 공공데이터, 행정안전부, LOCALDATA, 자치구</p>');
    safeMap(rows);
    if (T.safeFit || T.layFit) {                            // 레이어를 바꾸면(T.layFit) 취약 정류소가 다 들어오게
      T.safeFit = false;
      fitPts(rows.filter((r) => T.safeAll || r.prio).map((r) => [r.y, r.x]), 6);
    }
    if (T.safeKeep) {                                       // T.safeKeep은 #laySafeAll에서만 정해져 지금은 늘 비어 있음
      const r = rows.find((x) => x.ars === T.safeKeep && (T.safeAll || x.prio));
      T.safeKeep = null;
      if (r) pickSafe(r, true); else fitPts(rows.filter((x) => T.safeAll || x.prio).map((x) => [x.y, x.x]), 6);
    }
  }
  function safeTip(r) {
    const nw = narrow();
    return `<b>${esc(r.nm)}</b> (${esc(r.ars)}), ${esc(r.gu)} ${esc(r.dong)}<br>${nw ? '' : `${esc(r.rt)}, `}하차 ${nw1(`${ppl(r.n)}명/밤`)}<br>`
      + (r.spct == null ? '시설 자료 없음(250m 대부분 서울 밖)<br>' : `공공 CCTV ${layTxt(r.cctv, r.sC, '대')}, 보안등 ${layTxt(r.light, r.sL, '개')}, 비상벨 ${layTxt(r.bell, r.sB, '개')}, 안심귀갓길 ${r.anshim ? r.anshim + '곳' : '없음'}<br>`)
      + `지수 ${r.spct == null ? '없음' : pctTxt(r.spct)}${r.rank == null ? '' : `, 취약 ${r.rank}위`}${r.prio ? ', 취약 정류소' : r.rank == null ? '' : `, 취약 정류소 아님(${r.n < LD.safe.stat.top20 ? '하차 상위 20% 밖' : '지수 하위 30% 밖'})`}${r.depot && !nw ? `, ${depTags(r.nm).join(', ')} 정류소` : ''}`;
  }
  let shownRows = [];
  const hov = { list: null, r: null, tip: null, pt: null, raf: 0, bound: false };
  const hovOff = () => { if (hov.tip) { map.removeLayer(hov.tip); hov.tip = null; } };
  function hovMove(e) {
    if (coarse || !on || !hov.list) return;
    const tg = e.originalEvent && e.originalEvent.target;
    if (tg && tg.closest && (!tg.closest('.leaflet-map-pane') || tg.closest('.leaflet-popup'))) { hovOff(); hov.r = null; return; }   // 지도 위 단추나 범례 아래 점(눌리지 않음)
    hov.pt = e.containerPoint;
    if (hov.raf) return;
    hov.raf = requestAnimationFrame(() => {
      hov.raf = 0;
      const r = hov.list && on ? hitSafe(hov.list, hov.pt) : null;
      if (r === hov.r) return;
      hovOff(); hov.r = r;
      if (!r) return;
      hov.tip = L.tooltip({ className: 'lbltip', direction: 'top', offset: [0, -(2 + Math.sqrt(r.n) * 0.6)] })
        .setLatLng([r.y, r.x]).setContent(`<b>${esc(r.nm)}</b> (${esc(r.ars)}), 하차 ${ppl(r.n)}명/밤`);
      map.openTooltip(hov.tip);
    });
  }
  const hitSafe = (list, pt) => {
    let best = null, bd = Infinity;
    const tol = coarse ? 8 : 0;
    for (const o of list) {
      const d = map.latLngToContainerPoint([o.y, o.x]).distanceTo(pt);
      if (d <= 2 + Math.sqrt(o.n) * 0.6 + tol && d < bd) { bd = d; best = o; }
    }
    return best;
  };
  function safeMap(rows) {
    G.clearLayers(); shownRows = rows;
    const list = rows.filter((r) => T.safeAll || r.prio).sort((a, b) => (a.prio - b.prio) || (b.n - a.n));
    for (const r of list) {
      const k = safeBin(r.spct);
      L.circleMarker([r.y, r.x], { renderer: rc, radius: 2 + Math.sqrt(r.n) * 0.6, color: r.prio ? '#192d60' : '#ffffff', weight: r.prio ? 2.2 : 0.8,
        dashArray: gap(r) ? '3 3' : null, fillColor: k < 0 ? '#8b96bd' : SAFE_COL[k], fillOpacity: 0.85 })
        .on('click', (e) => { const pt = e.originalEvent && e.originalEvent.clientX != null ? map.mouseEventToContainerPoint(e.originalEvent) : e.containerPoint; hovOff(); pickSafe(hitSafe(list, pt) || r, false, pt); }).addTo(G);
    }
    hov.list = list;
    if (!hov.bound) { hov.bound = true; map.on('mousemove', hovMove).on('mouseout', () => { hovOff(); hov.r = null; }); }
    const used = new Set(list.map((r) => safeBin(r.spct)));
    setLegend('<b>방범시설 지수</b><br>' + [...SAFE_COL.map((c, i) => (used.has(i) ? `<span class="sw blk" style="background:${c}"></span>${SAFE_LAB[i]}` : '')), used.has(-1) ? '<span class="sw blk" style="background:#8b96bd"></span>지수 없음' : ''].filter(Boolean).join('<br>') + `<div class="laysw">점 크기 = 하차${T.safeAll ? ', 굵은 테두리 = 취약 정류소' : ''}<br>점선 = 일부 시설 자료 없음(${fmt(list.filter(gap).length)}곳)</div>`);
  }
  const safeMark = (a) => document.querySelectorAll('#laySafeList li').forEach((li) => { const on = li.dataset.a === a; li.classList.toggle('sel', on); li.setAttribute('aria-pressed', String(on)); });
  const sshut = { a: null, t: 0, p: null };
  function pickSafe(r, fromList, pt = null) {
    if (T.safeSel === r.ars || (!fromList && Date.now() - sshut.t < 400 && (sshut.a === r.ars || nearPt(sshut.p, pt)))) { T.safeSel = null; map.closePopup(); safeMark(null); return; }
    foldLegend();
    map.setView([r.y, r.x], Math.max(map.getZoom(), 15), { animate: false });
    T.safeSel = r.ars;
    const ring = L.circleMarker([r.y, r.x], { renderer: rc, radius: 2 + Math.sqrt(r.n) * 0.6 + 4, color: '#f5b700', weight: 3, fill: false, interactive: false }).addTo(G);
    const near = shownRows.filter((o) => o !== r && (T.safeAll || o.prio) && Math.hypot((o.y - r.y) * 111000, (o.x - r.x) * 88300) < 25);   // 점이 겹쳐 누를 수 없는 정류소
    const more = near.length ? `<div class="near">같은 자리: ${near.map((o) => `<button type="button" data-a="${esc(o.ars)}">${esc(o.nm)} (${esc(o.ars)})</button>`).join(', ')}</div>` : '';
    const pop = L.popup(popOpt()).setLatLng([r.y, r.x]).setContent(safeTip(r) + more);
    pop.on('remove', () => { G.removeLayer(ring); sshut.a = r.ars; sshut.t = Date.now(); sshut.p = pt; if (T.safeSel === r.ars) { T.safeSel = null; safeMark(null); } });
    pop.openOn(map);
    const pe = pop.getElement();
    if (pe) pe.querySelectorAll('.near button').forEach((bt) => bt.addEventListener('click', (ev) => { L.DomEvent.stop(ev); const o = shownRows.find((x) => x.ars === bt.dataset.a); if (o) pickSafe(o, true); }));
    safeMark(r.ars);
    const li = q(`#laySafeList li[data-a="${CSS.escape(r.ars)}"]`);
    if (li) { if (fromList) li.focus({ preventScroll: true }); else if (!narrow()) li.scrollIntoView({ block: 'nearest' }); }
  }
  function safeExport(rows) {
    const list = T.safeAll ? rows.slice().sort((a, b) => (a.rank == null ? 1e9 : a.rank) - (b.rank == null ? 1e9 : b.rank)) : safeList(rows), today = ymd();
    const cell = (v, s) => (s === 0 ? '자료 없음' : v);
    const head = `# ${T.safeAll ? '안전 취약 순위, N버스 정류소 전체(순위 순, 지수가 없으면 순위 빈칸)' : '안전 취약 정류소'}, N버스 01~04시 하차(2025.11~2026.10 밤 평균), 시설은 정류소 250m 이내. 방범시설 지수는 CCTV, 보안등, 비상벨 수의 N버스 정류소 안 백분위 평균(자치구 자료 없는 시설은 빼고), 순위 = 하차 백분위 × (1 − 지수 백분위), 우선 = 하차 상위 20%이면서 지수 하위 30%, 일부 구역 시설(화면 ≈) = 250m 안 일부 구역만 자료가 있어 그 구역만 센 수(지수 계산 때는 넓이로 환산). ARS는 5자리(앞자리 0 포함). 출처: 서울특별시 공공데이터(정류장별 시간대별 승하차, 안심귀갓길 안전시설물), 행정안전부 CCTV 표준데이터, LOCALDATA 안전비상벨, 자치구 보안등`;
    const out = [csvLine([head]), csvLine(['순위', '정류소', 'ARS', '시군구', '행정동', 'N버스 노선', '01~04시 하차(명/밤)', '공공 CCTV(대)', '보안등(개)', '비상벨(개)', '안심귀갓길(곳)', '방범시설 지수 백분위(0~100, 낮을수록 적음)', '우선 정류소', '차고지, 종점, 환승 여부', '일부 구역 시설(≈)'])];
    for (const r of list) out.push(csvLine([r.rank, r.nm, r.ars, r.gu, r.dong, r.rt, r.n, cell(r.cctv, r.sC), cell(r.light, r.sL), cell(r.bell, r.sB), r.anshim || 0,
      r.spct == null ? '' : Math.round(r.spct * 1000) / 10, r.prio ? 'Y' : '', r.depot ? depTags(r.nm).join(' ') : '', [['CCTV', r.sC], ['보안등', r.sL], ['비상벨', r.sB]].filter(([, x]) => x === 2).map(([k]) => k).join(' ')]));
    saveFile(`안전취약정류소_${T.safeAll ? '전체정류소' : '취약정류소'}_${today}.csv`, '﻿' + out.join('\r\n') + '\r\n', 'text/csv;charset=utf-8');
  }

  root.addEventListener('storage', (e) => { if (LAYS.has(S.tab) && T.lay === 'taxi' && ANON_KEYS.some(([k]) => k === e.key)) { memo = null; draw(); } });
})(typeof window !== 'undefined' ? window : globalThis);
