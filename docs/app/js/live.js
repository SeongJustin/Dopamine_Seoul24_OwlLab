// 올빼미랩: 기록한 밤 버스 위치 재생(live.html). 서버나 API 키 없이 정적 호스팅에서 돎(같은 폴더 자료만 읽고 위치 권한은 안 씀)
// 자료: data/live_replay.json.gz(첫 로딩: 밤 정보, N버스, 반딧불이) → data/live_replay_rbus.json.gz(뒤이어: 일반 버스)
//   만드는 곳: scripts/app/build_live_replay.py. 차 위치는 노선마다 '바퀴 좌표' g(m)를 30초마다 적은 값이고, 그 사이는 g로 이어
//   노선 모양을 따라 그림(앞으로 900m 넘게 또는 뒤로 30m 넘게 뛰면 잇지 않음). 노선 모양의 거리는 1e-5 좌표에서 하버사인으로 다시 잼(만드는 쪽과 같음).
// 정류소 '다음 도착': 시각표(막차계산기 N버스 시각표), 실시간 보정(그 차의 지금 지연을 남은 정류소에 더함: gtfs_rt_replay.py의 TripUpdate와
//   같은 규칙, 기점 출발 전이면 시각표대로), 기록 도착 범위(data/arrival_range.json과 같은 값, 위치 기록 12밤의 10~90%),
//   기록상 통과(재생 위치가 정류소를 지난 시각: 재생이라 미리 알 수 있는 값).
// 주소 뒤 #(바로 가기 링크): t=HHMM(재생 시각, 12시 전은 다음 날 새벽), p=0|1(멈춤, 재생), x=30|120|300(배속), r=N16(노선 거르기),
//   k=nrf(보일 종류), z=15&c=위도,경도(지도), s=<정류소 번호(ARS)>(정류소 고르기), v=<노선>-<순번>(차 고르기, 예 N16-3)
//   예: live.html#t=0050&s=14061&z=15&c=37.5581,126.9285 (동교동삼거리 00:50), live.html#t=0130&r=N16
'use strict';
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const pad = (n) => String(n).padStart(2, '0');
  const hm = (sec) => { const m = Math.floor(sec / 60); return `${pad(Math.floor(m / 60) % 24)}:${pad(((m % 60) + 60) % 60)}`; };
  const hmR = (sec) => hm(Math.round(sec / 60) * 60);
  const hmC = (sec) => hm(Math.ceil(sec / 60) * 60);
  const D2R = Math.PI / 180, R_EARTH = 6371008.8;
  const KIND = { n: { name: 'N버스', c: '#1264df' }, r: { name: '일반 버스', c: '#8999af' }, f: { name: '반딧불이', c: '#e07b00' } };
  const WEEK = '일월화수목금토';
  const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------------- 자료 읽기(.json.gz를 브라우저에서 풂, 서버가 풀어 주면 그대로) ----------------
  async function fetchJSON(name) {
    let r = null;
    try { r = await fetch(`data/${name}.json.gz`); } catch (e) { r = null; }
    if (r && r.ok) {
      const buf = await r.arrayBuffer();
      const u8 = new Uint8Array(buf);
      if (u8[0] === 0x1f && u8[1] === 0x8b) {
        if (typeof DecompressionStream === 'undefined') throw new Error('이 브라우저는 압축 자료를 풀지 못해요(최신 Chrome, Edge, Safari, Firefox 필요)');
        const txt = await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
        return JSON.parse(txt);
      }
      return JSON.parse(new TextDecoder().decode(u8));
    }
    const r2 = await fetch(`data/${name}.json`);
    if (!r2.ok) throw new Error(`data/${name}.json.gz를 읽지 못했어요(${r ? r.status : '연결 안 됨'})`);
    return r2.json();
  }

  // ---------------- 노선 모양과 바퀴 좌표 ----------------
  function plDecode(s) {
    const out = [];
    let i = 0, lat = 0, lon = 0;
    while (i < s.length) {
      for (let k = 0; k < 2; k++) {
        let sh = 0, res = 0, b;
        do { b = s.charCodeAt(i++) - 63; res |= (b & 0x1f) << sh; sh += 5; } while (b >= 0x20);
        const d = (res & 1) ? ~(res >> 1) : (res >> 1);
        if (k === 0) lat += d; else lon += d;
      }
      out.push(lat / 1e5, lon / 1e5);
    }
    return Float64Array.from(out);
  }
  function hav(la1, lo1, la2, lo2) {
    const p1 = la1 * D2R, p2 = la2 * D2R;
    const a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(((lo2 - lo1) * D2R) / 2) ** 2;
    return 2 * R_EARTH * Math.asin(Math.sqrt(Math.min(1, a)));
  }
  function cumOf(p) {
    const n = p.length / 2, c = new Float64Array(n);
    for (let i = 1; i < n; i++) c[i] = c[i - 1] + hav(p[2 * i - 2], p[2 * i - 1], p[2 * i], p[2 * i + 1]);
    return c;
  }
  function interpT(ds, ts, s) {        // 정류소 거리 ds, 시각 ts 사이 선형(build_live_replay.interp_t와 같음)
    const n = ds.length;
    if (s <= ds[0]) return ts[0];
    if (s >= ds[n - 1]) return ts[n - 1];
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (ds[m] <= s) lo = m; else hi = m; }
    while (lo + 1 < n && ds[lo + 1] === ds[lo]) lo++;
    return ts[lo] + ((ts[lo + 1] - ts[lo]) * (s - ds[lo])) / (ds[lo + 1] - ds[lo]);
  }

  class Route {
    constructor(raw, kind, idx) {
      this.kind = kind; this.idx = idx; this.name = raw.name; this.type = raw.type || ''; this.tcolor = raw.color || '';
      this.gap = raw.gap || 0; this.o1 = raw.o1 == null ? Infinity : raw.o1; this.ta = raw.ta || null;
      this.veh = [];
      this.dirs = raw.dirs.map((d) => {
        const p = plDecode(d.sh), cum = cumOf(p);
        const D = { head: d.head, p, cum, d0: d.d0, d1: d.d1, stops: d.stops };
        if (kind === 'n') {
          D.ds = Float64Array.from(d.stops.map((s) => s[4]));
          D.T = d.trips.map((x) => { let s = 0; return Int32Array.from(x, (v) => (s += v)); });
          D.q = d.q;
        } else if (kind === 'f') {
          D.ds = Float64Array.from(d.stops.map((s) => s[4]));
        } else {
          D.ds = Float64Array.from(d.stops.map((s) => cum[Math.min(Math.max(s[2], 0), cum.length - 1)]));
        }
        D.virt = d.stops.map((s) => /\(가상\)/.test(s[0]));
        return D;
      });
    }
    // g → 위도, 경도(o에 넣음). gtfs_rt_replay.Static.point와 같은 규칙
    at(g, o) {
      const ds = this.dirs;
      if (ds.length > 1 && g > ds[0].d1 && g < this.o1 && this.ta) {
        const f = (g - ds[0].d1) / Math.max(1e-9, this.gap), t = this.ta;
        o.lat = t[0] + (t[2] - t[0]) * f; o.lon = t[1] + (t[3] - t[1]) * f; o.di = 0; o.s = ds[0].d1; o.turn = true;
        return o;
      }
      const di = ds.length > 1 && g >= this.o1 ? 1 : 0, D = ds[di];
      const s = Math.min(Math.max(g - (di ? this.o1 : 0), D.d0), D.d1);
      const c = D.cum, n = c.length;
      let lo = 0, hi = n - 1;
      while (hi - lo > 1) { const m = (lo + hi) >> 1; if (c[m] <= s) lo = m; else hi = m; }
      if (lo > n - 2) lo = n - 2;
      const f = c[lo + 1] === c[lo] ? 0 : (s - c[lo]) / (c[lo + 1] - c[lo]), p = D.p;
      o.lat = p[2 * lo] + (p[2 * lo + 2] - p[2 * lo]) * f; o.lon = p[2 * lo + 1] + (p[2 * lo + 3] - p[2 * lo + 1]) * f;
      o.di = di; o.s = s; o.turn = false;
      return o;
    }
    latlngs(di) { const p = this.dirs[di].p, out = []; for (let i = 0; i < p.length; i += 2) out.push([p[i], p[i + 1]]); return out; }
  }

  // ---------------- 차(노선 + 순번) ----------------
  let G0 = 0, STEP = 30, SEG = 5, MIN_NIGHTS = 4;
  function prepVeh(raw, routeOff) {
    return raw.map((v) => {
      const segs = v.s.map(([k0, gd, h, m]) => {
        const n = gd.length, g = new Float64Array(n), ri = new Uint16Array(n), hf = new Uint8Array(n);
        let acc = 0;
        for (let i = 0; i < n; i++) { acc += gd[i]; g[i] = acc; }
        let cur = m[1], mi = 0;
        for (let i = 0; i < n; i++) { while (mi < m.length && m[mi] <= i) { cur = m[mi + 1]; mi += 2; } ri[i] = cur; }
        for (let j = 0; j + 1 < h.length; j += 2) for (let i = h[j]; i < h[j + 1]; i++) hf[i] = 1;
        return { k0, n, t0: G0 + k0 * STEP, t1: G0 + (k0 + n - 1) * STEP, g, ri, hf };
      });
      return { r: v.r + routeOff, n: v.n, runs: v.runs, segs, route: null, kind: '' };
    });
  }
  // 재생 시각 t의 상태(o에 넣음). 없으면 false
  function stateOf(v, t, o) {
    for (const sg of v.segs) {
      if (t < sg.t0 || t > sg.t1) continue;
      const x = (t - sg.t0) / STEP;
      let i = Math.floor(x);
      if (i > sg.n - 1) i = sg.n - 1;
      const f = x - i;
      let g = sg.g[i];
      if (f > 0 && i + 1 < sg.n) { const dg = sg.g[i + 1] - g; if (dg >= -30 && dg <= 900) g += f * dg; }
      o.g = g; o.ri = sg.ri[i]; o.hold = sg.hf[i] === 1; o.seg = sg; o.i = i;
      return true;
    }
    return false;
  }
  // 같은 운행에서 g가 gT를 넘는 첫 시각(tFrom 뒤). 없으면 null
  function passTime(v, ri, gT, tFrom) {
    let seen = false;
    for (const sg of v.segs) {
      if (sg.t1 < tFrom) continue;
      let i = Math.max(0, Math.floor((tFrom - sg.t0) / STEP));
      for (; i < sg.n - 1; i++) {
        if (sg.ri[i] !== ri) { if (seen) return null; continue; }
        seen = true;
        const g1 = sg.g[i], g2 = sg.g[i + 1];
        if (g1 < gT && gT <= g2 && g2 - g1 <= 900) return sg.t0 + i * STEP + (STEP * (gT - g1)) / (g2 - g1);
      }
    }
    return null;
  }

  // ---------------- 지도(앱과 같은 지도) ----------------
  const FL = {"background": "#ffffff", "earth": "#f1f2f4", "park_a": "#c4eace", "park_b": "#ccefd5", "hospital": "#f9e6e5", "industrial": "#e7e9ee", "school": "#f9efdc", "wood_a": "#badfbc", "wood_b": "#badfbc", "pedestrian": "#f7f6f2", "scrub_a": "#d5ecd2", "scrub_b": "#d5ecd2", "glacier": "#eeeef2", "sand": "#faf1cd", "beach": "#faf1cd", "aerodrome": "#e7e9ee", "runway": "#d5dadd", "water": "#a5d7fc", "zoo": "#d5ecd2", "military": "#e8ede4", "tunnel_other_casing": "#dfe3ea", "tunnel_minor_casing": "#dfe3ea", "tunnel_link_casing": "#dfe3ea", "tunnel_major_casing": "#dfe3ea", "tunnel_highway_casing": "#dfe3ea", "tunnel_other": "#fafafa", "tunnel_minor": "#fafafa", "tunnel_link": "#fafafa", "tunnel_major": "#fafafa", "tunnel_highway": "#fafafa", "pier": "#d5dadd", "buildings": "#e1e4eb", "minor_service_casing": "#f1f2f4", "minor_casing": "#f1f2f4", "link_casing": "#f1f2f4", "major_casing_late": "#f1f2f4", "highway_casing_late": "#f1f2f4", "other": "#fff", "minor_service": "#fff", "minor_a": "#fff", "minor_b": "#fff", "link": "#fff", "major_casing_early": "#f1f2f4", "major": "#fff", "highway": "#ffda88", "railway": "#b5bdc9", "boundaries": "#a5b1c1", "bridges_other_casing": "#f1f2f4", "bridges_minor_casing": "#f1f2f4", "bridges_link_casing": "#f1f2f4", "bridges_major_casing": "#f1f2f4", "bridges_highway_casing": "#f1f2f4", "bridges_other": "#fff", "bridges_minor": "#fff", "bridges_link": "#fff", "bridges_major": "#fff", "bridges_highway": "#ffda88", "roads_label_minor": "#717785", "roads_label_minor_halo": "#ffffff", "roads_label_major": "#505d71", "roads_label_major_halo": "#ffffff", "ocean_label": "#428aba", "subplace_label": "#536278", "subplace_label_halo": "#ffffff", "city_label": "#354157", "city_label_halo": "#ffffff", "state_label": "#3d3d3d", "state_label_halo": "#fff", "country_label": "#5c5c5c", "address_label": "#525252", "address_label_halo": "#fff", "pois": {"blue": "#4299BB", "green": "#30C573", "lapis": "#2B5CEA", "pink": "#EF56BA", "red": "#F2567A", "slategray": "#93939F", "tangerine": "#F19B6E", "turquoise": "#00C3D4"}, "landcover": {"grassland":"#d3edcf","forest":"#c5e6c5","urban_area":"#f1f2f4","barren":"#eee","farmland":"#e2f2dc","glacier":"#fff","scrub":"#def1db"}};
  const mobile = window.matchMedia('(max-width: 860px)').matches;
  // 지도 조각은 한 단계 아래 자료(z−1)로 그려지고 seoul.pmtiles는 z10부터라 10.5(11 조각을 줄여 씀)보다 멀리 갈 수 없음
  const map = L.map('lv-map', { minZoom: 10.5, maxZoom: 18, zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, zoomControl: true,
    attributionControl: false, preferCanvas: true })
    .setView(mobile ? [37.552, 126.988] : [37.552, 126.99], mobile ? 10.5 : 11);
  map.setMaxBounds([[37.2, 126.5], [37.9, 127.5]]);
  L.control.attribution({ position: 'topright', prefix: false }).addTo(map);
  {
    const P = window.protomapsL;
    const labels = P.labelRules(FL, 'ko');
    labels.push({ dataLayer: 'places', minzoom: 12, symbolizer: new P.CenteredTextSymbolizer({ labelProps: ['name'], fill: '#526176', stroke: '#ffffff', width: 2, font: '500 12px sans-serif' }),
      filter: (z, f) => f.props.kind === 'neighbourhood' && (z >= 14 || f.props.kind_detail !== 'neighbourhood') });
    P.leafletLayer({ url: 'data/seoul.pmtiles', maxDataZoom: 14, paintRules: P.paintRules(FL), labelRules: labels, backgroundColor: FL.background,
      attribution: '지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자 및 Protomaps, 자료: 서울특별시 공공데이터' }).addTo(map);   // 열린데이터광장 약관 제10조③
  }
  map.createPane('lvline').style.zIndex = 410;
  map.createPane('lvstop').style.zIndex = 440;
  map.createPane('lvveh').style.zIndex = 450;
  const lineRenderer = L.canvas({ pane: 'lvline', padding: 0.4 });
  const stopRenderer = L.canvas({ pane: 'lvstop', padding: 0.4, tolerance: 4 });

  // ---------------- 상태 ----------------
  const S = {
    head: null, routes: [], veh: [], byKind: { n: [], r: [], f: [] }, rLoaded: false,
    T: 0, TS: 0, TE: 1, playing: false, speed: 120, kinds: { n: true, r: true, f: true }, route: -1,
    sel: null, follow: false, dirty: true, lastDetail: 0, lastDetailT: -1, stopGroups: [],
  };
  const tmp = { g: 0, ri: 0, hold: false, seg: null, i: 0 }, tp = { lat: 0, lon: 0, di: 0, s: 0, turn: false }, tq = { lat: 0, lon: 0, di: 0, s: 0, turn: false };

  // ---------------- 차 그리기(캔버스 한 장) ----------------
  const VehLayer = L.Layer.extend({
    onAdd(m) {
      this._c = L.DomUtil.create('canvas', 'lv-canvas');
      m.getPane('lvveh').appendChild(this._c);
      m.on('resize', this._size, this);
      m.on('zoomstart', () => { this._c.style.visibility = 'hidden'; }, this);
      m.on('zoomend', () => { this._c.style.visibility = ''; S.dirty = true; }, this);
      m.on('move', () => { S.dirty = true; }, this);
      this._size();
    },
    onRemove(m) { L.DomUtil.remove(this._c); m.off('resize', this._size, this); },
    _size() {
      const sz = map.getSize(), r = window.devicePixelRatio || 1;
      this._c.width = Math.round(sz.x * r); this._c.height = Math.round(sz.y * r);
      this._c.style.width = `${sz.x}px`; this._c.style.height = `${sz.y}px`;
      this._r = r; S.dirty = true;
    },
  });
  const vehLayer = new VehLayer();
  vehLayer.addTo(map);
  const drawn = [];                        // 이번에 그린 차(누르기, 가리키기)
  let pulse = 0;

  function radiusFor(z) { return z <= 10 ? 2.6 : z <= 11 ? 3.1 : z <= 12 ? 3.8 : z <= 13 ? 4.6 : z <= 14 ? 5.6 : 6.6; }
  function draw() {
    const c = vehLayer._c, r = vehLayer._r || 1;
    if (!c) return;
    L.DomUtil.setPosition(c, map.containerPointToLayerPoint([0, 0]));
    const ctx = c.getContext('2d');
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, c.width / r, c.height / r);
    drawn.length = 0;
    if (!S.head) return;
    const z = map.getZoom(), rad = radiusFor(z), T = S.T, sz = map.getSize();
    const selV = S.sel && S.sel.type === 'veh' ? S.sel.v : null;
    let selPt = null;
    for (const k of ['r', 'f', 'n']) {
      if (!S.kinds[k]) continue;
      const list = S.byKind[k], col = KIND[k].c;
      const dimOthers = S.route >= 0 && k !== 'n';
      const rr = k === 'r' ? rad * 0.78 : k === 'f' ? rad * 1.05 : rad;
      const tails = k !== 'r' || z >= 13;
      ctx.lineCap = 'round';
      for (const v of list) {
        if (k === 'n' && S.route >= 0 && v.r !== S.route) continue;
        if (!stateOf(v, T, tmp)) continue;
        const R = v.route;
        R.at(tmp.g, tp);
        const p = map.latLngToContainerPoint([tp.lat, tp.lon]);
        if (p.x < -20 || p.y < -20 || p.x > sz.x + 20 || p.y > sz.y + 20) { if (v === selV) selPt = p; continue; }
        const hold = tmp.hold, last = v.runs[tmp.ri] && v.runs[tmp.ri][2] === 1 && (k !== 'r' || z >= 13);
        let ang = null;
        if (tails && !hold && stateOf(v, T - 75, tq) && tq.seg === tmp.seg && Math.abs(tmp.g - tq.g) > 15) {
          R.at(tq.g, tq);
          const q = map.latLngToContainerPoint([tq.lat, tq.lon]);
          const dx = p.x - q.x, dy = p.y - q.y, len = Math.hypot(dx, dy);
          if (len > 1.5) {
            ang = Math.atan2(dy, dx);
            const gr = ctx.createLinearGradient(q.x, q.y, p.x, p.y);
            gr.addColorStop(0, k === 'n' ? 'rgba(18,100,223,0)' : k === 'f' ? 'rgba(224,123,0,0)' : 'rgba(137,153,175,0)');
            gr.addColorStop(1, k === 'n' ? 'rgba(18,100,223,.75)' : k === 'f' ? 'rgba(224,123,0,.75)' : 'rgba(137,153,175,.6)');
            ctx.strokeStyle = gr; ctx.lineWidth = Math.max(1.5, rr * 0.75);
            ctx.globalAlpha = dimOthers ? 0.25 : 1;
            ctx.beginPath(); ctx.moveTo(q.x, q.y); ctx.lineTo(p.x, p.y); ctx.stroke();
          }
        }
        ctx.globalAlpha = (hold ? 0.38 : k === 'r' ? 0.88 : 1) * (dimOthers ? 0.28 : 1);
        if (k === 'f' && !hold) { ctx.shadowColor = 'rgba(224,123,0,.55)'; ctx.shadowBlur = 9; }
        ctx.beginPath(); ctx.arc(p.x, p.y, rr, 0, Math.PI * 2);
        ctx.fillStyle = col; ctx.fill();
        ctx.shadowBlur = 0;
        ctx.lineWidth = last ? 1.8 : 1.1; ctx.strokeStyle = last ? '#192d60' : '#ffffff'; ctx.stroke();
        if (ang != null && z >= 13 && k !== 'r') {          // 가는 쪽 표시
          const ax = p.x + Math.cos(ang) * (rr + 4.5), ay = p.y + Math.sin(ang) * (rr + 4.5);
          ctx.beginPath();
          ctx.moveTo(ax, ay);
          ctx.lineTo(p.x + Math.cos(ang + 2.4) * (rr + 0.5), p.y + Math.sin(ang + 2.4) * (rr + 0.5));
          ctx.lineTo(p.x + Math.cos(ang - 2.4) * (rr + 0.5), p.y + Math.sin(ang - 2.4) * (rr + 0.5));
          ctx.closePath(); ctx.fillStyle = col; ctx.fill(); ctx.strokeStyle = '#fff'; ctx.lineWidth = 1; ctx.stroke();
        }
        ctx.globalAlpha = 1;
        if (k === 'n' && z >= 14) {
          ctx.font = '700 11px "Malgun Gothic","Apple SD Gothic Neo","Noto Sans KR",sans-serif';
          ctx.lineWidth = 3; ctx.strokeStyle = '#fff'; ctx.strokeText(R.name, p.x + rr + 3, p.y - rr - 1);
          ctx.fillStyle = '#192d60'; ctx.fillText(R.name, p.x + rr + 3, p.y - rr - 1);
        }
        drawn.push({ x: p.x, y: p.y, v, k, r: rr });
        if (v === selV) selPt = p;
      }
    }
    if (selV && selPt) {                                   // 고른 차: 고리 + 퍼지는 원
      const rr = radiusFor(z) + 5, ph = (pulse % 1600) / 1600;
      ctx.beginPath(); ctx.arc(selPt.x, selPt.y, rr, 0, Math.PI * 2); ctx.lineWidth = 2.5; ctx.strokeStyle = '#192d60'; ctx.stroke();
      ctx.beginPath(); ctx.arc(selPt.x, selPt.y, rr + 4 + ph * 16, 0, Math.PI * 2); ctx.lineWidth = 2; ctx.strokeStyle = `rgba(25,45,96,${0.5 * (1 - ph)})`; ctx.stroke();
    }
    if (S.sel && S.sel.type === 'stop') {
      const gS = S.sel.g, p = map.latLngToContainerPoint([gS.lat, gS.lon]), ph = (pulse % 1600) / 1600;
      ctx.beginPath(); ctx.arc(p.x, p.y, 9, 0, Math.PI * 2); ctx.lineWidth = 2.5; ctx.strokeStyle = '#192d60'; ctx.stroke();
      ctx.beginPath(); ctx.arc(p.x, p.y, 12 + ph * 14, 0, Math.PI * 2); ctx.lineWidth = 2; ctx.strokeStyle = `rgba(18,100,223,${0.6 * (1 - ph)})`; ctx.stroke();
    }
  }
  function hitVehicle(pt, extra = 6) {
    let best = null, bs = Infinity;
    for (let i = drawn.length - 1; i >= 0; i--) {         // 위에 그린 것(N버스, 반딧불이)을 조금 먼저
      const d = drawn[i], dd = Math.hypot(d.x - pt.x, d.y - pt.y);
      if (dd > d.r + extra) continue;
      const sc = dd - (d.k === 'n' ? 4 : d.k === 'f' ? 3 : 0);
      if (sc < bs) { best = d; bs = sc; }
    }
    return best;
  }

  // ---------------- 노선 선과 정류소 ----------------
  const lines = { n: L.layerGroup().addTo(map), f: L.layerGroup().addTo(map), sel: L.layerGroup().addTo(map) };
  const stopLayer = L.layerGroup();
  const routeLines = new Map();            // N버스 노선 번호 → [polyline]
  function drawLines() {
    lines.n.clearLayers(); lines.f.clearLayers(); routeLines.clear();
    for (const R of S.routes) {
      if (R.kind === 'r') continue;
      const arr = [];
      R.dirs.forEach((d, di) => {
        const pl = L.polyline(R.latlngs(di), { renderer: lineRenderer, interactive: false, color: KIND[R.kind].c, weight: 2, opacity: R.kind === 'n' ? 0.2 : 0.3, lineJoin: 'round' });
        pl.addTo(R.kind === 'n' ? lines.n : lines.f);
        arr.push(pl);
      });
      routeLines.set(R.idx, arr);
    }
    styleLines();
  }
  function styleLines() {
    for (const [ri, arr] of routeLines) {
      const R = S.routes[ri];
      const on = S.route === ri;
      const op = R.kind === 'f' ? (S.kinds.f ? 0.3 : 0) : !S.kinds.n ? 0 : S.route < 0 ? 0.2 : on ? 0.95 : 0.06;
      for (const pl of arr) { pl.setStyle({ opacity: op, weight: on ? 4 : 2 }); if (on) pl.bringToFront(); }
    }
  }
  function buildStops() {
    const groups = new Map();
    for (const R of S.routes) {
      if (R.kind !== 'n') continue;
      R.dirs.forEach((D, di) => D.stops.forEach((s, i) => {
        if (D.virt[i]) return;
        const key = s[1] || `${s[0]}@${s[2].toFixed(4)},${s[3].toFixed(4)}`;
        let g = groups.get(key);
        if (!g) { g = { key, name: s[0], ars: s[1], lat: s[2], lon: s[3], members: [], marker: null }; groups.set(key, g); }
        g.members.push({ ri: R.idx, di, i });
      }));
    }
    S.stopGroups = [...groups.values()];
    for (const g of S.stopGroups) {
      g.marker = L.circleMarker([g.lat, g.lon], { renderer: stopRenderer, radius: 3.4, weight: 1.6, color: '#1264df', fillColor: '#ffffff', fillOpacity: 1, opacity: 0.8 });
      g.marker.bindTooltip(`${esc(g.name)}${g.ars ? ` <span class="s">(${esc(g.ars)})</span>` : ''}<br><span class="s">${esc([...new Set(g.members.map((m) => S.routes[m.ri].name))].join(', '))}</span>`,
        { className: 'lbltip', direction: 'top', offset: [0, -6] });
      g.marker.on('click', (e) => {
        L.DomEvent.stop(e);
        const hit = hitVehicle(map.mouseEventToContainerPoint(e.originalEvent), 2);
        if (hit) select({ type: 'veh', v: hit.v }); else select({ type: 'stop', g });
      });
    }
    syncStops();
  }
  function syncStops() {
    const z = map.getZoom();
    const want = new Set();
    if (S.kinds.n) {
      for (const g of S.stopGroups) {
        const onRoute = S.route >= 0 && g.members.some((m) => m.ri === S.route);
        if ((S.route < 0 && z >= 14) || (onRoute && z >= 11) || (S.sel && S.sel.type === 'stop' && S.sel.g === g)) want.add(g);
      }
    }
    for (const g of S.stopGroups) {
      const has = stopLayer.hasLayer(g.marker);
      if (want.has(g) && !has) stopLayer.addLayer(g.marker);
      else if (!want.has(g) && has) stopLayer.removeLayer(g.marker);
    }
    if (!map.hasLayer(stopLayer)) stopLayer.addTo(map);
  }
  map.on('zoomend', syncStops);

  // ---------------- 고르기 ----------------
  function select(sel) {
    S.sel = sel; S.follow = false;
    lines.sel.clearLayers();
    if (sel && sel.type === 'veh' && sel.v.kind === 'r') {      // 일반 버스: 그 노선을 지도에
      const R = sel.v.route;
      R.dirs.forEach((d, di) => L.polyline(R.latlngs(di), { renderer: lineRenderer, interactive: false, color: KIND.r.c, weight: 3, opacity: 0.85, dashArray: di ? '6 6' : null }).addTo(lines.sel));
    }
    if (sel && sel.type === 'veh' && sel.v.kind === 'n' && S.route < 0) {
      const arr = routeLines.get(sel.v.r) || [];
      for (const pl of arr) L.polyline(pl.getLatLngs(), { renderer: lineRenderer, interactive: false, color: KIND.n.c, weight: 3.5, opacity: 0.8 }).addTo(lines.sel);
    }
    syncStops();
    S.dirty = true;
    renderDetail(true);
  }
  map.on('click', (e) => {
    const hit = hitVehicle(e.containerPoint);
    if (hit) select({ type: 'veh', v: hit.v });
    else if (S.sel) select(null);
  });
  // 가리키면 이름(컴퓨터)
  const hoverEl = $('#lv-hover');
  let hoverAt = 0;
  map.on('mousemove', (e) => {
    const now = performance.now();
    if (now - hoverAt < 40) return;
    hoverAt = now;
    const hit = hitVehicle(e.containerPoint);
    map.getContainer().style.cursor = hit ? 'pointer' : '';
    if (!hit) { hoverEl.hidden = true; return; }
    hoverEl.textContent = vehName(hit.v);
    hoverEl.style.left = `${e.containerPoint.x + 12}px`; hoverEl.style.top = `${e.containerPoint.y - 26}px`;
    hoverEl.hidden = false;
  });
  map.on('mouseout', () => { hoverEl.hidden = true; });

  function vehName(v) { return `${v.route.name} ${v.n}호차${v.kind === 'r' && v.route.type ? `(${v.route.type})` : ''}`; }

  // ---------------- 자세히(차, 정류소) ----------------
  const fmtDelay = (sec) => {
    const m = Math.round(sec / 60);
    if (m === 0) return ['정시', 'ontime'];
    return m > 0 ? [`${m}분 늦음`, 'late'] : [`${-m}분 빠름`, 'early'];
  };
  const km = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)}km` : `${Math.max(0, Math.round(m / 10) * 10)}m`);
  function nextStop(D, s) {
    let best = -1, bd = Infinity;
    for (let i = 0; i < D.ds.length; i++) {
      if (D.virt[i]) continue;
      const d = D.ds[i] - s;
      if (d > 8 && d < bd) { bd = d; best = i; }
    }
    return best;
  }
  function nearestTrip(D, s, t) {
    let best = -1, bd = Infinity;
    for (let j = 0; j < D.T.length; j++) { const d = Math.abs(t - interpT(D.ds, D.T[j], s)); if (d < bd) { bd = d; best = j; } }
    return best;
  }
  function speedOf(v, T) {
    if (!stateOf(v, T, tmp)) return null;
    const g1 = tmp.g, seg = tmp.seg, hold = tmp.hold;
    if (hold) return 0;
    if (!stateOf(v, T - 90, tq) || tq.seg !== seg) return null;
    const sp = ((g1 - tq.g) / 90) * 3.6;
    return sp >= 0 && sp < 120 ? sp : null;
  }
  function holdSince(st) {                   // 멈춤 표시가 시작된 때(마지막 위치 기록 즈음)
    const sg = st.seg; let i = st.i;
    while (i > 0 && sg.hf[i - 1]) i--;
    return sg.t0 + i * STEP;
  }

  function vehDetail(v) {
    const T = S.T, k = v.kind, R = v.route;
    const box = [];
    if (!stateOf(v, T, tmp)) {
      return `<div class="lv-card ${k}"><div class="hd"><span class="lv-badge">${esc(R.name)}</span><h3>${v.n}호차</h3><button type="button" class="x" data-x aria-label="닫기">✕</button></div>
        <p class="lv-meth">${hm(T)} 위치 기록 없음</p></div>`;
    }
    const st = { ...tmp }, run = v.runs[st.ri] || [0, -1, 0];
    R.at(st.g, tp);
    const di = tp.turn ? 0 : tp.di, D = R.dirs[Math.min(di, R.dirs.length - 1)], s = tp.s;
    const last = run[2] === 1;
    const sp = speedOf(v, T);
    let head = D.head;
    const ns = nextStop(D, s);
    if (k === 'f' && ns >= 0) head = `${D.stops[ns][5]} 방면`; else head = `${head} 방면`;
    const typeTag = k === 'r' && R.type ? `<span class="lv-tag type" style="background:${esc(R.tcolor || '#888')}">${esc(R.type)}</span>` : '';
    box.push(`<div class="lv-card ${k}"><div class="hd"><span class="lv-badge">${esc(R.name)}</span><h3>${v.n}호차</h3>${typeTag}${last ? '<span class="lv-tag last">막차</span>' : ''}<button type="button" class="x" data-x aria-label="닫기">✕</button></div>`);
    box.push('<dl class="lv-rows">');
    box.push(`<dt>가는 곳</dt><dd>${esc(head)}${tp.turn ? ' <small>(회차 중)</small>' : ''}</dd>`);
    if (st.hold) box.push(`<dt>지금</dt><dd>마지막 기록 위치 <small>(${Math.max(1, Math.round((T - holdSince(st)) / 60))}분째)</small></dd>`);
    else box.push(`<dt>지금</dt><dd>달리는 중${sp != null ? `, 시속 <b>${Math.round(sp)}</b>km` : ''}</dd>`);
    if (ns >= 0) {
      const idxs = D.stops.filter((_, i) => !D.virt[i]).length, ord = D.stops.slice(0, ns + 1).filter((_, i) => !D.virt[i]).length;
      box.push(`<dt>다음 정류소</dt><dd>${esc(D.stops[ns][0])} <small>(${km(D.ds[ns] - s)} 앞, ${ord}/${idxs}번째)</small></dd>`);
    }
    if (k === 'n') {
      let j = run[1], guessed = false;
      if (j < 0) { j = nearestTrip(D, s, T); guessed = true; }
      if (j >= 0) {
        const Tt = D.T[j];
        if (s <= D.ds[0] + 1) {
          const dl = Math.max(0, T - Tt[0]);
          box.push(`<dt>시각표 대비</dt><dd><span class="lv-big ${dl >= 60 ? 'late' : 'ontime'}">${dl >= 60 ? `${Math.round(dl / 60)}분 늦게 출발 전` : '기점 출발 전'}</span> <small>(시각표 ${hm(Tt[0])} 출발편)</small></dd>`);
        } else {
          const [txt, cls] = fmtDelay(T - interpT(D.ds, Tt, s));
          box.push(`<dt>시각표 대비</dt><dd><span class="lv-big ${cls}">${txt}</span> <small>(${hm(Tt[0])} 기점 출발편${guessed ? ', 가까운 차편으로 추정' : ''})</small></dd>`);
        }
        if (ns >= 0) box.push(`<dt>예정 시각</dt><dd>${hm(Tt[ns])} <small>(시각표)</small></dd>`);
      }
    } else if (k === 'r') {
      box.push('<dt>시각표 대비</dt><dd><small>비교 안 함(시각표 어림 ±10분)</small></dd>');
    }
    box.push('</dl>');
    box.push(`<div class="lv-acts"><button type="button" data-follow aria-pressed="${S.follow}">${S.follow ? '따라가는 중' : '따라가기'}</button>${k === 'n' ? `<button type="button" data-only="${v.r}">${esc(R.name)} 노선만 보기</button>` : ''}</div>`);
    box.push(`<p class="lv-meth">위치 기록 간격: ${k === 'n' ? '약 7.5분' : k === 'r' ? '3분' : '2분'}${k === 'r' ? '(막차 시간대만)' : ''}</p></div>`);
    return box.join('');
  }

  function arrivalsFor(m, T) {
    const R = S.routes[m.ri], D = R.dirs[m.di], i = m.i, dS = D.ds[i], off = m.di ? R.o1 : 0, gT = off + dS;
    const live = [], liveTrips = new Set();
    for (const v of R.veh) {
      if (!stateOf(v, T, tmp)) continue;
      const run = v.runs[tmp.ri];
      if (!run || run[0] !== m.di) continue;
      R.at(tmp.g, tp);
      if (tp.turn || tp.di !== m.di) continue;
      const s = tp.s;
      if (s >= dS - 15) continue;
      let j = run[1], guessed = false;
      if (j < 0) { j = nearestTrip(D, s, T); guessed = true; }
      if (j < 0) continue;
      const Tt = D.T[j], before = s <= D.ds[0] + 1;
      const eta = before ? Math.max(T, Tt[0]) + (Tt[i] - Tt[0]) : T + (Tt[i] - interpT(D.ds, Tt, s));
      const act = passTime(v, tmp.ri, gT, T);
      let nst = 0;
      for (let x = 0; x < i; x++) if (!D.virt[x] && D.ds[x] > s + 8) nst++;
      const q = D.q && D.q[j] ? D.q[j][Math.floor(i / SEG)] : null;
      live.push({ v, j, guessed, sched: Tt[i], eta, act, q, hold: tmp.hold, before, dist: dS - s, nst, last: run[2] === 1, dep: Tt[0] });
      if (!guessed) liveTrips.add(j);
    }
    live.sort((a, b) => a.eta - b.eta);
    const out = live.slice(0, 3);
    if (out.length < 3) {                      // 아직 다니는 차가 없는 시각표 차편(출발 전 등)
      const passed = new Set();
      for (const v of R.veh) {
        v.runs.forEach((run, ri) => {
          if (run[0] !== m.di || run[1] < 0 || passed.has(run[1])) return;
          const pt = passTime(v, ri, gT, -Infinity);
          if (pt != null && pt <= T) passed.add(run[1]);
        });
      }
      const cand = [];
      for (let j = 0; j < D.T.length; j++) {
        const t = D.T[j][i];
        if (t < T - 60 || liveTrips.has(j) || passed.has(j)) continue;
        cand.push({ j, sched: t, dep: D.T[j][0], q: D.q && D.q[j] ? D.q[j][Math.floor(i / SEG)] : null, sch: true });
      }
      cand.sort((a, b) => a.sched - b.sched);
      for (const c of cand) { if (out.length >= 3) break; out.push(c); }
    }
    return out;
  }
  function actTxt(act, eta) {               // 기록상 통과 ↔ 실시간 보정(분 단위로 둥글린 표시끼리 견줌)
    const dm = Math.abs(Math.round(act / 60) - Math.round(eta / 60));
    return `<em class="${dm <= 2 ? 'good' : 'bad'}">${dm === 0 ? '보정과 같음' : `보정과 ${dm}분 차`}</em>`;
  }
  function rangeTxt(sched, q) {
    if (!q || !(q[3] >= MIN_NIGHTS)) return null;
    return `${hm(Math.floor((sched + q[0] * 60) / 60) * 60)}~${hmC(sched + q[2] * 60)}`;
  }
  function stopDetail(g) {
    const T = S.T, h = [];
    h.push(`<div class="lv-card stop"><div class="hd"><h3>${esc(g.name)}</h3>${g.ars ? `<span class="lv-tag">${esc(g.ars)}</span>` : ''}<button type="button" class="x" data-x aria-label="닫기">✕</button></div>`);
    h.push(`<p class="lv-meth">재생 시각 <b>${hm(T)}</b> 기준 다음 도착</p>`);
    const members = [...g.members].sort((a, b) => S.routes[a.ri].name.localeCompare(S.routes[b.ri].name, 'ko', { numeric: true }) || a.di - b.di);
    for (const m of members) {
      if (S.route >= 0 && m.ri !== S.route) continue;
      const R = S.routes[m.ri], D = R.dirs[m.di];
      h.push(`<div class="lv-line"><div class="lh"><span class="lv-badge">${esc(R.name)}</span><span>${esc(D.head)} 방면</span></div><ul class="lv-arr">`);
      const arr = arrivalsFor(m, T).slice(0, members.length >= 4 ? 2 : 3);
      if (!arr.length) h.push('<li class="sched"><div class="who">남은 차편 없음</div></li>');
      for (const a of arr) {
        const rg = rangeTxt(a.sched, a.q);
        if (a.sch) {
          const why = a.dep > T ? `기점 ${hm(a.dep)} 출발 예정` : '위치 기록 없음';
          h.push(`<li class="sched"><div class="who"><b>시각표 차편</b> ${esc(why)}</div><div class="g4">
            <div><small>시각표</small><b>${hmR(a.sched)}</b></div>
            <div class="live na"><small>실시간 보정</small><b>차 위치 없음</b></div>
            <div${rg ? '' : ' class="na"'}><small>기록 도착 범위</small><b>${rg || '기록 부족'}</b></div>
            <div class="na"><small>기록상 통과</small><b>없음</b></div></div></li>`);
          continue;
        }
        const [dTxt, dCls] = fmtDelay((Math.round(a.eta / 60) - Math.round(a.sched / 60)) * 60);
        const where = a.before ? '기점 출발 전' : `${km(a.dist)} 앞${a.nst > 0 ? `, 정류소 ${a.nst}곳 전` : ', 곧 도착'}`;
        h.push(`<li><div class="who"><b>${a.v.n}호차</b> ${esc(where)}${a.last ? ' <span class="lv-tag last">막차</span>' : ''}${a.hold ? ' <span class="lv-tag">위치 기록 대기</span>' : ''}</div><div class="g4">
          <div><small>시각표${a.guessed ? '(가까운 차편)' : ''}</small><b>${hmR(a.sched)}</b></div>
          <div class="live"><small>실시간 보정</small><b>${hmR(a.eta)}</b><em class="${dCls}">${dTxt}</em></div>
          <div${rg ? '' : ' class="na"'}><small>기록 도착 범위</small><b>${rg || '기록 부족'}</b></div>
          <div${a.act == null ? ' class="na"' : ''}><small>기록상 통과</small><b>${a.act == null ? '기록 없음' : hmR(a.act)}</b>${a.act != null ? actTxt(a.act, a.eta) : ''}</div>
          </div></li>`);
      }
      h.push('</ul></div>');
    }
    const ev = S.head.eval && S.head.eval.m;
    if (ev && ev.sched && ev.delay && ev.sched.a && ev.delay.a) {
      h.push(`<p class="lv-meth">10분 안 도착 평균 오차: 시각표 <b>${ev.sched.a[0].toFixed(1)}분</b>, 실시간 보정 <b>${ev.delay.a[0].toFixed(1)}분</b>(2분 안 ${Math.round(ev.delay.a[1] * 100)}%)<br>기록 도착 범위: 위치 기록 12밤의 10~90%</p>`);
    }
    h.push('</div>');
    return h.join('');
  }

  const detailEl = $('#lv-detail'), pickEl = $('#lv-pick');
  function renderDetail(force) {
    const now = performance.now();
    if (!force && (now - S.lastDetail < 450 || Math.abs(S.T - S.lastDetailT) < 1)) return;
    S.lastDetail = now; S.lastDetailT = S.T;
    if (!S.sel) {
      if (force) {
        detailEl.innerHTML = '<p class="lv-empty">지도에서 <b>버스</b>나 <b>N버스 정류소</b>를 눌러 보세요.</p>';
        pickEl.hidden = true;
      }
      return;
    }
    const html = S.sel.type === 'veh' ? vehDetail(S.sel.v) : stopDetail(S.sel.g);
    detailEl.innerHTML = html;
    let pk = '';
    if (S.sel.type === 'veh') {
      const v = S.sel.v;
      pk = vehName(v);
      if (v.kind === 'n' && stateOf(v, S.T, tmp)) {
        const run = v.runs[tmp.ri], R = v.route;
        R.at(tmp.g, tp);
        const D = R.dirs[Math.min(tp.di, R.dirs.length - 1)];
        let j = run[1]; if (j < 0) j = nearestTrip(D, tp.s, S.T);
        if (j >= 0 && tp.s > D.ds[0] + 1 && !tp.turn) pk += `, ${fmtDelay(S.T - interpT(D.ds, D.T[j], tp.s))[0]}`;
      }
    } else pk = `${S.sel.g.name} 정류소`;
    pickEl.innerHTML = `<span>${esc(pk)}</span><button type="button" aria-label="고른 것 지우기">✕</button>`;
    pickEl.hidden = false;
  }
  detailEl.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.hasAttribute('data-x')) { select(null); return; }
    if (b.hasAttribute('data-follow')) { S.follow = !S.follow; if (S.follow) followNow(true); renderDetail(true); return; }
    if (b.dataset.only != null) { setRoute(+b.dataset.only); }
  });
  pickEl.addEventListener('click', (e) => { if (e.target.closest('button')) select(null); });
  function followNow(force) {
    if (!S.sel || S.sel.type !== 'veh' || !stateOf(S.sel.v, S.T, tmp)) return;
    S.sel.v.route.at(tmp.g, tp);
    const p = map.latLngToContainerPoint([tp.lat, tp.lon]), sz = map.getSize();
    if (force || Math.abs(p.x - sz.x / 2) > sz.x * 0.18 || Math.abs(p.y - sz.y / 2) > sz.y * 0.18) map.panTo([tp.lat, tp.lon], { animate: !force, duration: 0.5 });
  }

  // ---------------- 거르기 ----------------
  function setRoute(ri) {
    S.route = ri;
    document.querySelectorAll('#lv-routes button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.r === ri)));
    styleLines();
    syncStops();
    if (ri >= 0) {
      const R = S.routes[ri];
      const b = L.latLngBounds(R.latlngs(0).concat(R.dirs.length > 1 ? R.latlngs(1) : []));
      map.fitBounds(b, { paddingTopLeft: mobile ? [16, 16] : [40, 40], paddingBottomRight: mobile ? [16, 120] : [40, 100] });
      if (S.sel && S.sel.type === 'veh' && S.sel.v.kind === 'n' && S.sel.v.r !== ri) select(null);
    }
    lines.sel.clearLayers();
    if (S.sel) select(S.sel);
    S.dirty = true;
  }
  $('#lv-kinds').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-kind]');
    if (!b) return;
    const k = b.dataset.kind;
    S.kinds[k] = !S.kinds[k];
    b.setAttribute('aria-pressed', String(S.kinds[k]));
    if (S.sel && S.sel.type === 'veh' && S.sel.v.kind === k && !S.kinds[k]) select(null);
    styleLines(); syncStops();
    S.dirty = true;
  });
  $('#lv-routes').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-r]');
    if (!b) return;
    const ri = +b.dataset.r;
    setRoute(S.route === ri && ri >= 0 ? -1 : ri);
  });

  // ---------------- 재생 막대 ----------------
  const slider = $('#lv-slider'), ppBtn = $('#lv-pp'), timeEl = $('#lv-time'), dayEl = $('#lv-day');
  let nowMark = null;
  function setPlaying(p) {
    S.playing = p;
    ppBtn.innerHTML = `<span class="${p ? 'ic-pause' : 'ic-play'}" aria-hidden="true"></span>`;
    ppBtn.setAttribute('aria-label', p ? '멈춤' : '재생');
    lastFrame = performance.now();
  }
  ppBtn.addEventListener('click', () => { if (!S.head) return; if (!S.playing && S.T >= S.TE) S.T = S.TS; setPlaying(!S.playing); });
  $('#lv-speed').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-x]');
    if (!b) return;
    S.speed = +b.dataset.x;
    document.querySelectorAll('#lv-speed button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
  });
  slider.addEventListener('input', () => { S.T = +slider.value; S.dirty = true; updateClock(true); renderDetail(true); });
  document.addEventListener('keydown', (e) => {
    if (e.target.closest('input, textarea, select') && e.target !== slider) return;
    if (e.key === ' ' && !e.target.closest('button') && e.target !== slider) { e.preventDefault(); ppBtn.click(); }
    else if (e.key === 'Escape' && S.sel) select(null);
  });
  function dayLabel(T) {
    const b = S.head.night, d = new Date(+b.slice(0, 4), +b.slice(4, 6) - 1, +b.slice(6, 8) + (T >= 86400 ? 1 : 0));
    return `${d.getMonth() + 1}/${d.getDate()}(${WEEK[d.getDay()]}) ${T >= 86400 ? '새벽' : '밤'}`;
  }
  let lastClock = -1;
  function updateClock(force) {
    const t = Math.floor(S.T / 60);
    if (!force && t === lastClock) return;
    lastClock = t;
    timeEl.textContent = hm(S.T);
    dayEl.textContent = dayLabel(S.T);
    slider.value = String(Math.round(S.T / STEP) * STEP);
    slider.setAttribute('aria-valuetext', `${dayLabel(S.T)} ${hm(S.T)}`);
    if (nowMark) nowMark.style.left = `calc(8px + (100% - 16px) * ${((S.T - S.TS) / (S.TE - S.TS)).toFixed(5)})`;
    updateCounts();
  }
  function updateCounts() {
    const c = { n: 0, r: 0, f: 0 };
    for (const k of ['n', 'r', 'f']) for (const v of S.byKind[k]) if (stateOf(v, S.T, tmp)) c[k]++;
    $('#lv-cn').textContent = c.n.toLocaleString('ko-KR');
    $('#lv-cf').textContent = c.f.toLocaleString('ko-KR');
    if (S.rLoaded) $('#lv-cr').textContent = c.r.toLocaleString('ko-KR');
  }
  function drawSpark() {
    const cv = $('#lv-spark'), h = S.head, cnt = h.cnt;
    const w = cv.clientWidth, ht = cv.clientHeight, r = window.devicePixelRatio || 1;
    if (!w) return;
    cv.width = Math.round(w * r); cv.height = Math.round(ht * r);
    const ctx = cv.getContext('2d');
    ctx.setTransform(r, 0, 0, r, 0, 0);
    ctx.clearRect(0, 0, w, ht);
    const n = cnt.n.length, tAt = (i) => G0 + (cnt.k0 + i * cnt.every) * STEP, x = (t) => ((t - S.TS) / (S.TE - S.TS)) * w;
    let mx = 1;
    for (let i = 0; i < n; i++) mx = Math.max(mx, (cnt.r[i] || 0) + (cnt.n[i] || 0) + (cnt.f[i] || 0));
    const yv = (v) => ht - 1 - (Math.sqrt(v) / Math.sqrt(mx)) * (ht - 3);   // 제곱근 눈금: N버스(140대)도 일반 버스(1,300대) 옆에서 보이게
    // 종류마다 바닥부터 겹쳐 그림(쌓지 않음): 일반 버스 막차가 줄며 N버스가 이어받는 모습
    for (const [k, fill, line] of [['r', 'rgba(137,153,175,.35)', 'rgba(137,153,175,.95)'], ['n', 'rgba(18,100,223,.25)', 'rgba(18,100,223,1)'], ['f', 'rgba(224,123,0,.3)', 'rgba(224,123,0,1)']]) {
      ctx.beginPath();
      for (let i = 0; i < n; i++) { const X = x(tAt(i)), Y = yv(cnt[k][i] || 0); if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y); }
      ctx.lineWidth = 1.5; ctx.strokeStyle = line; ctx.stroke();
      ctx.lineTo(x(tAt(n - 1)), ht); ctx.lineTo(x(tAt(0)), ht); ctx.closePath(); ctx.fillStyle = fill; ctx.fill();
    }
    const tk = $('#lv-ticks');
    tk.innerHTML = '';
    for (let t = Math.ceil(S.TS / 3600) * 3600; t <= S.TE; t += 3600) {
      const sp = document.createElement('span');
      sp.style.left = `${(((t - S.TS) / (S.TE - S.TS)) * 100).toFixed(3)}%`;
      sp.textContent = `${pad(Math.floor(t / 3600) % 24)}시`;
      tk.appendChild(sp);
    }
    if (!nowMark) { nowMark = document.createElement('div'); nowMark.className = 'lv-now'; $('.lv-bar').appendChild(nowMark); }
    updateClock(true);
  }
  window.addEventListener('resize', () => { if (S.head) drawSpark(); });

  // ---------------- 고리(재생) ----------------
  let lastFrame = performance.now();
  function frame(now) {
    const dt = Math.min(0.25, (now - lastFrame) / 1000);
    lastFrame = now;
    pulse = now;
    if (S.head) {
      if (S.playing) {
        S.T += dt * S.speed;
        if (S.T >= S.TE) { S.T = S.TE; setPlaying(false); }
        S.dirty = true;
      }
      if (S.dirty || S.sel) { draw(); S.dirty = false; }
      if (S.playing) { updateClock(false); renderDetail(false); if (S.follow) followNow(false); }
    }
    requestAnimationFrame(frame);
  }

  // ---------------- 자료, 방법, 출처 ----------------
  function aboutHtml() {
    const h = S.head, sc = h.scan || {}, ev = h.eval, nm = { n: 'N버스 위치 및 도착', r: '일반 버스 막차', f: '반딧불이' };
    const row = (k) => {
      const x = sc[k];
      if (!x) return '';
      return `<tr><td>${nm[k]}</td><td>${hm(x.calls[0])}~${hm(x.calls[1])}</td><td>${x.data[0] != null ? `${hm(x.data[0])}~${hm(x.data[1])}` : '-'}</td><td><b>${x.gaps}</b> (최장 ${Math.round(x.maxgap / 60)}분)</td></tr>`;
    };
    const evRow = (key, label) => {
      const m = ev && ev.m && ev.m[key];
      if (!m) return '';
      const c = (b) => (m[b] ? `${m[b][0].toFixed(1)}분<br><small>${Math.round(m[b][1] * 100)}%</small>` : '-');
      return `<tr><td>${label}</td><td>${c('a')}</td><td>${c('b')}</td><td>${c('c')}</td></tr>`;
    };
    const cov = ev && ev.cover && ev.cover[1] ? Math.round((ev.cover[0] / ev.cover[1]) * 100) : null;
    return `
      <h3>기록한 밤</h3>
      <p><b>${esc(h.label)}</b>(${h.nt === 'he' ? '휴일 전날 밤' : '평일 밤'})</p>
      <table class="lv-tbl"><thead><tr><th>기록기</th><th>호출</th><th>차 기록</th><th>빈 구간</th></tr></thead><tbody>${row('n')}${row('r')}${row('f')}</tbody></table>
      <h3>재생 자료</h3>
      <ul>
        <li>N버스 ${S.byKind.n.length}대(14개 노선), 반딧불이 ${S.byKind.f.length}대, 일반 버스 ${S.rLoaded ? `${S.byKind.r.length.toLocaleString('ko-KR')}대(${h.rbusRoutes}개 노선)` : '(불러오는 중)'}</li>
        <li>차 번호 대신 노선 및 순번 표시</li>
        <li>위치 기록 간격: N버스 약 7.5분, 일반 버스 3분, 반딧불이 2분</li>
        <li>일반 버스: 전체 603개 노선을 하룻밤에 4분의 1씩 교대 기록</li>
        <li>N버스 시각표 짝: 운행 ${h.nbus.runs}개 중 ${h.nbus.matched}개, 공항 심야버스(N6000번대) 제외</li>
      </ul>
      <h3>도착 예상 정확도(이 밤 기록 기준)</h3>
      <p>기록상 통과와의 차이(${ev ? ev.pairs.toLocaleString('ko-KR') : '-'}쌍, 도착까지 남은 시간별). 위: 평균, 아래: 2분 안 비율</p>
      <table class="lv-tbl"><thead><tr><th>방법</th><th>10분 안</th><th>10~20분</th><th>20~40분</th></tr></thead><tbody>
        ${evRow('sched', '시각표 그대로')}${evRow('delay', '<b>실시간 보정</b><br><small>지금 지연을 이어 붙임</small>')}${evRow('speed', '(참고) 남은 거리<br><small>÷ 최근 10분 속도</small>')}</tbody></table>
      ${cov != null ? `<p>기록 도착 범위(10~90%) 안 통과: ${cov}%(이 밤 포함 12밤 기준)</p>` : ''}
      <h3>출처</h3>
      <ul>
        <li>차 위치: 서울특별시 버스위치정보조회 서비스(공공데이터포털 15000332): getBusPosByRtid(N버스, 일반 버스 막차 기록기), getBusPosByRouteSt(반딧불이 기록기). 올빼미랩 기록기 응답 가공(원자료 미포함)</li>
        <li>노선 모양 및 정류소: 서울특별시 노선정보조회 서비스(공공데이터포털 15000193), 서울 열린데이터광장 버스노선별 정류소 정보(OA-1095)</li>
        <li>N버스 시각표: 막차계산기(현행안 시각표), 도착 범위: 위치 기록 12밤(10~90%)</li>
        <li>지도: © OpenStreetMap 기여자 및 Protomaps</li>
      </ul>
      <h3>한계</h3>
      <ul>
        <li>기록 사이를 다음 기록까지 이어 그려 실제 실시간 화면보다 매끄러움</li>
        <li>기록상 통과: 약 7.5분 간격 기록을 이은 값, 1~2분 오차 가능</li>
      </ul>
      <p>자료 생성: ${esc(h.made)}<br><a href="index.html">막차계산기</a>, <a href="console.html">올빼미랩 콘솔</a></p>`;
  }

  // ---------------- 시작 ----------------
  function parseHash() {
    const o = {};
    for (const part of location.hash.replace(/^#/, '').split('&')) {
      const [k, v] = part.split('=');
      if (k) try { o[decodeURIComponent(k)] = decodeURIComponent(v || ''); } catch (e) { /* 잘못된 % 인코딩은 건너뜀 */ }
    }
    return o;
  }
  function hashTime(v) {
    const m = /^(\d{1,2}):?(\d{2})$/.exec(v || '');
    if (!m) return null;
    const h = +m[1];
    return (h < 12 ? h + 24 : h) * 3600 + +m[2] * 60;
  }
  function addRoutes(rawRoutes, kindOf) {
    const out = [];
    for (const raw of rawRoutes) {
      const R = new Route(raw, kindOf(raw), S.routes.length);
      S.routes.push(R); out.push(R);
    }
    return out;
  }
  function addVeh(list) {
    for (const v of list) {
      v.route = S.routes[v.r]; v.kind = v.route.kind;
      v.route.veh.push(v); S.byKind[v.kind].push(v); S.veh.push(v);
    }
  }
  async function start() {
    const loading = $('#lv-loading');
    let main;
    try { main = await fetchJSON('live_replay'); } catch (e) {
      loading.textContent = `재생 자료를 읽지 못했어요: ${e.message || e}`; loading.classList.add('err'); return;
    }
    S.head = main; G0 = main.grid0; STEP = main.step; SEG = main.seg || 5; MIN_NIGHTS = main.minNights || 4;
    addRoutes(main.routes, (r) => r.k);
    addVeh(prepVeh(main.veh, 0));
    S.TS = G0 + main.k0 * STEP; S.TE = G0 + main.k1 * STEP;
    slider.min = String(S.TS); slider.max = String(S.TE);
    const nightTxt = `${main.night.slice(0, 4)}-${main.night.slice(4, 6)}-${main.night.slice(6, 8)} 밤`;
    $('#lv-bdate').textContent = `(${nightTxt})`;
    $('#lv-bdate').classList.add('nw');
    $('#lv-night').textContent = main.label;
    document.title = `N버스 위치 재생(${nightTxt})`;
    const rb = $('#lv-routes');
    rb.innerHTML = `<button type="button" data-r="-1" aria-pressed="true">전체</button>` + S.routes.filter((R) => R.kind === 'n')
      .map((R) => `<button type="button" data-r="${R.idx}" aria-pressed="false" title="${esc(R.name)}: 기록된 차 ${R.veh.length}대">${esc(R.name)}<span class="c">${R.veh.length}대</span></button>`).join('');
    $('#lv-cr').textContent = '…';
    $('[data-kind=r]').classList.add('wait');
    drawLines(); buildStops();
    const hp = parseHash();
    const t0 = hashTime(hp.t);
    S.T = t0 != null ? Math.min(Math.max(t0, S.TS), S.TE) : Math.min(Math.max(23 * 3600 + 50 * 60, S.TS), S.TE);
    if (hp.x && ['30', '120', '300'].includes(hp.x)) { S.speed = +hp.x; document.querySelectorAll('#lv-speed button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.x === hp.x))); }
    if (hp.k) for (const k of ['n', 'r', 'f']) { S.kinds[k] = hp.k.includes(k); $(`[data-kind=${k}]`).setAttribute('aria-pressed', String(S.kinds[k])); }
    if (hp.r) { const R = S.routes.find((x) => x.kind === 'n' && x.name.toUpperCase() === hp.r.toUpperCase()); if (R) setRoute(R.idx); }
    if (hp.z && hp.c) { const [la, lo] = hp.c.split(',').map(Number); if (isFinite(la) && isFinite(lo)) map.setView([la, lo], Math.min(18, Math.max(10.5, +hp.z || 12))); }
    $('#lv-aboutx').innerHTML = aboutHtml();
    loading.hidden = true;
    drawSpark();
    S.dirty = true;
    setPlaying(hp.p ? hp.p === '1' : !reduceMotion);
    requestAnimationFrame(frame);
    if (hp.s) {                               // 정류소 고르기(바로 가기 링크): #s=<정류소 번호>
      const g = S.stopGroups.find((x) => x.ars === hp.s);
      if (g) select({ type: 'stop', g });
    }
    try {
      const rbd = await fetchJSON('live_replay_rbus');
      if (rbd.night !== main.night) throw new Error('일반 버스 자료의 밤이 다름');
      const off = S.routes.length;
      addRoutes(rbd.routes, () => 'r');
      addVeh(prepVeh(rbd.veh, off));
      S.rLoaded = true;
      $('[data-kind=r]').classList.remove('wait');
      $('#lv-rnote').textContent = `일반 버스: 막차 기록 ${main.rbusRoutes}개 노선${main.scan && main.scan.r ? `, ${hm(main.scan.r.calls[0])}~${hm(main.scan.r.calls[1])}` : ''}만`;
      $('#lv-aboutx').innerHTML = aboutHtml();
      updateCounts();
      S.dirty = true;
      if (hp.v) {                             // 차 고르기: #v=<노선>-<순번>
        const [rn, nn] = hp.v.split('-');
        const v = S.veh.find((x) => x.route.name === rn && x.n === +nn);
        if (v) select({ type: 'veh', v });
      }
    } catch (e) {
      $('#lv-cr').textContent = '못 읽음';
      $('#lv-rnote').textContent = `일반 버스 자료를 읽지 못했어요(${e.message || e}). N버스와 반딧불이만 표시`;
    }
  }
  start();
})();
