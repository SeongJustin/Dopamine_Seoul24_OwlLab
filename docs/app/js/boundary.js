// 시 경계 환승 안내: 시 경계 거점(시범 거점 남태령, 복정과 경계 가까운 N버스 정류소)에서 N버스 ↔ 경기 버스
//   (자료 data/boundary.json)
// 쓰는 법: await Boundary.load(); Boundary.render(el, { stop: '남태령', date: '2026-12-31', time: '01:40' })
//   stop = 거점 id(namtaeryeong, bokjeong, gb03 …), 이름 또는 N버스 정류소 번호, date = 밤 날짜(밤 n = n일 23시 ~ n+1일 05시),
//   nt = 'wd'(평일 밤) | 'he'(휴일 전날 밤: 날짜가 없을 때는 금요일 밤으로 봄), time = N버스가 거점에 닿는 시각(그 줄을 밝힘),
//   route = 타고 온 N버스(같은 노선 줄을 먼저 찾음), city = 가는 시나 군, near = [경도, 위도](그 근처에 서는 노선만),
//   compact = true면 요약과 그 도착 줄만(막차계산기 결과에 붙일 때)
// 시각은 모두 '그 밤 운행일 0시부터 초'(자정 넘으면 24시간을 더함, engine.js와 같음). 쪽(boundary.html)은 맨 아래 mountPage.
'use strict';
const Boundary = (() => {
  const AFTER_N = 180;        // N버스에서 내려 갈아탈 때 3분 여유(engine.js AFTER_BUS)
  const BOARD_N = 60;         // N버스는 1분 전에 정류소에(engine.js BUS_MARGIN)
  const SEOUL_UNC = 10;       // 서울 버스 밤 시각은 막차계산기 추정(±10분)
  const NEAR_M = 700;         // 도착지에서 이 거리(곧은 거리) 안에 서는 노선
  const COLORS = { 일반: '#1f9d55', 직행좌석: '#e60012', 좌석: '#e60012', 광역급행: '#e60012', 공항: '#7a5cd6', 시외: '#8a6d3b', 마을: '#c9a400' };
  let B = null;
  const HOLI = new Map();
  let dataDir = 'data/';

  const pad = (n) => String(n).padStart(2, '0');
  const hm = (s) => { const m = Math.floor(s / 60); return `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`; };
  // 다국어(js/i18n.js): 한국어 화면(또는 i18n.js가 없을 때)은 원래 글 그대로, 다른 언어만 사전('b_' 키)과 이름 로마자를 씀
  const X = () => (typeof window !== 'undefined' && window.I18N && window.I18N.lang !== 'ko' ? window.I18N : null);
  const dur = (s) => { const x = X(); if (x) return x.dur(s); const m = Math.round(s / 60); return m < 60 ? `${m}분` : `${Math.floor(m / 60)}시간${m % 60 ? ` ${m % 60}분` : ''}`; };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const K = (ko, k, p) => { const x = X(); return x ? x.t(k, p) : ko; };                   // 한국어 글 | 사전 글
  const nmH = (s) => { const x = X(); return x ? x.nm(s, esc) : esc(s); };                  // 이름(HTML): 다른 언어는 한국어 + 자동 로마자
  const nmT = (s) => { const x = X(); return x ? x.nt(s) : String(s == null ? '' : s); };   // 이름(글: 속성, 고르기 칸)
  const towardH = (d) => K(`${esc(d)} 방면`, 'b_toward', { d: nmH(d) });                   // '○○ 방면'
  const citiesH = (a) => { const x = X(); return x ? a.map(nmH).join(', ') : esc(a.join(', ')); };
  const noH = (no) => { const x = X(); return x && /[가-힣]/.test(String(no)) ? `<span lang="ko">${esc(no)}</span>` : esc(no); };   // 노선 번호(한글이 든 번호 '100출'은 lang="ko")
  const gType = (t) => { const x = X(); return x && t && x.has(`b_type_${t}`) ? x.t(`b_type_${t}`) : (t || ''); };
  const sideH = (s) => { const x = X(); return x ? x.side(s, esc) : esc(s); };             // 거점 방면 글('과천 · 안양 방면')
  const sideT = (s) => {
    const x = X(); if (!x) return s;
    const m = /^(.*) 방면$/.exec(s || ''), names = (m ? m[1] : s || '').split(' · ').map((n) => x.nt(n)).join(' · ');
    return m ? x.t('b_toward', { d: names }) : names;
  };
  // 자료(boundary.json)에 든 한국어 설명: 아는 문장이면 옮기고, 아니면 한국어 원문(lang="ko")
  const koNote = (s) => { const x = X(); if (!x) return esc(s); return s && s === x.t('b_inc_api', null, 'ko') ? x.t('b_inc_api') : x.koKeep(s, esc); };
  const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const addDays = (s, k) => { const d = new Date(`${s}T00:00:00`); d.setDate(d.getDate() + k); return ymd(d); };
  const dow = (s) => new Date(`${s}T00:00:00`).getDay();
  const WD = '일월화수목금토';
  const md = (s) => { const x = X(); return `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}(${x ? x.wd(dow(s)) : WD[dow(s)]})`; };
  const hav = (x1, y1, x2, y2) => {
    const R = 6371008.8, r = Math.PI / 180, p1 = y1 * r, p2 = y2 * r;
    const a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((x2 - x1) * r / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(a));
  };

  // ---------------- 불러오기 ----------------
  async function load(opt = {}) {
    if (opt.dir) dataDir = opt.dir;
    if (opt.holidays instanceof Map) { HOLI.clear(); for (const [d, n] of opt.holidays) HOLI.set(d, n); }
    if (B) return B;
    const [b, h] = await Promise.all([
      fetch(`${dataDir}boundary.json`).then((r) => { if (!r.ok) throw new Error(`boundary.json ${r.status}`); return r.json(); }),
      opt.holidays ? null : fetch(`${dataDir}holidays.json`).then((r) => (r.ok ? r.json() : null)).catch(() => null)]);
    B = unpack(b);
    if (h && h.days) for (const [d, n] of Object.entries(h.days)) HOLI.set(d, n);
    return B;
  }
  // 압축 자료(b.v ≥ 2, build_boundary.py): 출발지 번호, (노선, 방면, 정류소)별 출발 시각, 시와 군 번호를 펼친 모양으로 풂
  function unpack(b) {
    if (!(b.v >= 2)) return b;
    const city = b.gxCity || [];
    b.gx = (b.gx || []).map((s) => [s[0], s[1], s[2], city[s[3]] || '']);
    const cmp = (x, y) => { for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1; return 0; };
    for (const H of b.hubs) {
      for (const nt of Object.keys(H.arrivals || {})) H.arrivals[nt] = H.arrivals[nt].map((a) => ({ r: a.r, from: (H.from || [])[a.f] || '', t: a.t }));
      for (const nt of Object.keys(H.departs || {})) {
        const out = [];
        for (const [rt, dir, ars, ts] of H.departs[nt]) for (const t of ts) out.push([t, rt, dir, ars]);
        H.departs[nt] = out.sort(cmp);
      }
    }
    return b;
  }
  function hub(id) {
    if (!B) return null;
    const k = String(id || '').trim();
    return B.hubs.find((x) => x.id === k || x.name === k || (k && k.startsWith(x.name)) || x.nStops.some((s) => s.ars === k || s.name === k)) || null;
  }

  // ---------------- 밤과 요일 ----------------
  const gDay = (s) => (HOLI.has(s) ? '공휴일' : dow(s) === 0 ? '일요일' : dow(s) === 6 ? '토요일' : '평일');   // 경기 버스(GBIS) 요일
  const aDay = (s) => (HOLI.has(s) || dow(s) === 0 ? '휴일' : dow(s) === 6 ? '토요일' : '평일');             // 서울 버스(막차계산기)
  const nightType = (s) => { const n = addDays(s, 1); return dow(n) === 0 || dow(n) === 6 || HOLI.has(n) ? 'he' : 'wd'; };
  function night(o = {}) {
    const x = X();
    if (o.date && /^\d{4}-\d{2}-\d{2}$/.test(o.date)) {
      const n1 = addDays(o.date, 1), nt = nightType(o.date);
      const hol = (s) => (HOLI.has(s) ? ` ${x ? x.hol(HOLI.get(s)) : HOLI.get(s)}` : '');
      const r = { date: o.date, nt, gN: gDay(o.date), gN1: gDay(n1), aN: aDay(o.date),
        label: `${md(o.date)} 밤(${nt === 'he' ? '휴일 전날 밤' : '평일 밤'})`,
        days: `경기 버스 막차는 ${md(o.date)}${hol(o.date)} ${gDay(o.date)}, 아침 첫차는 ${md(n1)}${hol(n1)} ${gDay(n1)} 시각표` };
      if (x) {   // gN, gN1, aN은 시각표를 찾는 열쇠라 한국어 그대로: 보이는 글(label, days)만 바꿈
        r.label = x.t('b_label', { md: md(o.date), he: nt === 'he' });
        r.days = x.t('b_days', { d0: md(o.date), h0: hol(o.date), g0: x.t(`g_${r.gN}`), d1: md(n1), h1: hol(n1), g1: x.t(`g_${r.gN1}`) });
      }
      return r;
    }
    const nt = o.nt === 'he' ? 'he' : 'wd';
    const r = nt === 'he'
      ? { nt, gN: '평일', gN1: '토요일', aN: '평일', label: '휴일 전날 밤(금요일 밤으로 봄)', days: '경기 버스 막차는 금요일(평일), 아침 첫차는 토요일 시각표' }
      : { nt, gN: '평일', gN1: '평일', aN: '평일', label: '평일 밤', days: '경기 버스 막차와 아침 첫차 모두 평일 시각표' };
    if (x) { r.label = x.t(nt === 'he' ? 'b_he_label' : 'b_wd_label'); r.days = x.t(nt === 'he' ? 'b_he_days' : 'b_wd_days'); }
    return r;
  }
  function parseTime(t) {
    if (t == null || t === '') return null;
    if (typeof t === 'number') return t;
    const m = /^(\d{1,2}):(\d{2})/.exec(String(t).trim());
    if (!m) return null;
    const s = Number(m[1]) * 3600 + Number(m[2]) * 60;
    return Number(m[1]) < 12 ? s + 86400 : s;           // 정오 전은 자정 넘은 그 밤
  }

  // ---------------- 차편 ----------------
  const unc = (r) => (r.src === 'seoul' ? SEOUL_UNC : r.unc || 0);
  function recs(r, c) {                                 // [요일 기록, 더할 초]: 운행일 n(막차 쪽), n+1(첫차 쪽)
    const out = [];
    const a = r.src === 'seoul' ? r.days[c.aN] : r.days[c.gN];
    if (a) out.push([a, 0]);
    if (r.src !== 'seoul') { const b = r.days[c.gN1]; if (b) out.push([b, 86400]); }
    return out;
  }
  function nextDep(r, T, c) {                           // T(밤 초) 뒤 가장 이른 차
    for (const [[f, l, h1, h2, runs], off] of recs(r, c)) {
      if (runs) { const t = runs.map((x) => x + off).find((x) => x >= T); if (t != null) return { t, exact: true }; continue; }
      if (T <= f + off) return { t: f + off, exact: true, first: true };
      if (T <= l + off) return { t: T, exact: false, h: h2 || h1 || null, last: l + off };
    }
    return null;
  }
  function lastEve(r, c) {                              // 그 밤 막차(운행일 n, 정오 뒤만: 아침에만 다니는 차는 없음)
    const a = r.src === 'seoul' ? r.days[c.aN] : r.days[c.gN];
    const l = a ? (a[4] ? a[4][a[4].length - 1] : a[1]) : null;
    return l != null && l >= 12 * 3600 ? l : null;
  }
  function firstMorn(r, c) {                            // 다음 날 아침 첫차(운행일 n+1, 정오 전만)
    if (r.src === 'seoul') return null;
    const b = r.days[c.gN1];
    if (!b) return null;
    const t = (b[4] ? b[4][0] : b[0]) + 86400;
    return t < 86400 + 12 * 3600 ? t : null;
  }
  function nightRuns(r, c) {                            // 00~06시에 다니는 차편(심야 노선, 이른 한 번)
    const a = r.src === 'seoul' ? null : r.days[c.gN];
    return a && a[4] ? a[4].filter((t) => t >= 86400 && t < 86400 + 6 * 3600) : [];
  }
  function relevant(r, c) {                             // 밤에 쓸 만한 노선: 막차가 21시 뒤, 밤 운행, 첫차가 07시 전 가운데 하나
    const l = lastEve(r, c), f = firstMorn(r, c);
    return (l != null && l >= 21 * 3600) || nightRuns(r, c).length > 0 || (f != null && f <= 86400 + 7 * 3600);
  }
  const walkOf = (H, stopId, ars) => { const g = H.gStops.find((x) => x.id === stopId); return g ? g.walk[ars] : null; };
  const stopName = (H, stopId) => { const g = H.gStops.find((x) => x.id === stopId); return g ? g.name : stopId; };
  const nameOfN = (H, ars) => { const s = H.nStops.find((x) => x.ars === ars); return s ? s.name : ars; };
  function nearOf(H, r, near, maxM) {                   // 도착지에 가장 가까운 정류소 [이름, 경도, 위도, 시], 거리
    if (!near || !r.go) return null;
    let best = null;
    const gx = B.gx || H.gx;                            // 거점끼리 같이 쓰는 서울 밖 정류소 목록(없으면 거점마다 둔 목록)
    for (const i of r.go) { const s = gx[i]; const m = hav(near[0], near[1], s[1], s[2]); if (!best || m < best.m) best = { s, m: Math.round(m) }; }
    return best && best.m <= maxM ? best : null;
  }

  // N버스 한 번 도착 → 경기 버스
  function connect(H, arr, routes, c) {
    const t0 = Math.min(...arr.t.map((x) => x[1]));
    const cands = [];
    let missed = null;
    for (const r of routes) {
      let A = Infinity;                                 // 타는 곳에 닿는 때
      for (const [ars, t] of arr.t) { const w = walkOf(H, r.stop, ars); if (w != null) A = Math.min(A, t + w); }
      if (!Number.isFinite(A)) continue;
      const T = A + AFTER_N;                            // 여유까지 둔 때: 이보다 이르면 아슬아슬
      const l = lastEve(r, c);
      if (l != null && l >= 21 * 3600 && l < A && (!missed || l > missed.t)) missed = { r, t: l, late: A - l };
      const d = nextDep(r, A, c);
      if (!d) continue;
      const u = unc(r) * 60;
      const wait = d.exact ? d.t - t0 : T - t0 + (d.h || 10) * 30;
      const tight = d.exact ? d.t - u < T : d.last - T < u;
      cands.push({ r, d, T, wait, tight });
    }
    cands.sort((a, b) => a.wait - b.wait);
    return { t0, best: cands[0] || null, safe: cands.find((x) => !x.tight) || null, missed, cands };
  }

  // ---------------- 계산(화면 없이) ----------------
  function compute(o = {}) {
    if (!B) throw new Error('Boundary.load()를 먼저 불러야 해요');
    const H = hub(o.stop) || B.hubs[0];
    const c = night(o);
    const outs = H.routes.filter((r) => r.way === 'out');
    const rel = outs.filter((r) => relevant(r, c));
    const cityCount = {};
    for (const r of rel) for (const x of r.cities) cityCount[x] = (cityCount[x] || 0) + 1;
    const cities = Object.keys(cityCount).sort((a, b) => cityCount[b] - cityCount[a] || a.localeCompare(b, 'ko'));
    const city = o.city && cities.includes(o.city) ? o.city : null;
    const near = Array.isArray(o.near) && o.near.length === 2 ? o.near.map(Number) : null;
    const nearM = o.nearM || NEAR_M;
    let use = rel.filter((r) => !city || r.cities.includes(city));
    const nearHit = new Map();
    if (near) {
      for (const r of use) { const n = nearOf(H, r, near, nearM); if (n) nearHit.set(r, n); }
      use = use.filter((r) => nearHit.has(r));
    }
    const rows = (H.arrivals[c.nt] || []).map((a) => ({ a, ...connect(H, a, use, c) }));
    const T = parseTime(o.time);
    let focus = -1;
    if (T != null && rows.length) {
      const pool = rows.map((x, i) => i).filter((i) => !o.route || rows[i].a.r === o.route);
      const by = (pool.length ? pool : rows.map((x, i) => i)).map((i) => [Math.abs(rows[i].t0 - T), i]).sort((a, b) => a[0] - b[0]);
      focus = by[0][0] <= 30 * 60 ? by[0][1] : rows.findIndex((x) => x.t0 >= T);
    }
    // 들어오는 쪽(경기 버스로 와서 N버스 타기)
    const deps = H.departs[c.nt] || [];
    const ins = H.routes.filter((r) => r.way === 'in' && ((lastEve(r, c) ?? 0) >= 21 * 3600 || nightRuns(r, c).length)).map((r) => {
      const nr = nightRuns(r, c);
      const times = nr.length ? nr : [lastEve(r, c)];
      const u = unc(r) * 60;
      const legs = times.map((t) => {
        let n = null, s = null;                         // 가장 빠른 N버스, 추정 폭만큼 늦게 와도 탈 N버스
        for (const [td, rt, dir, ars] of deps) {
          const w = walkOf(H, r.stop, ars);
          if (w == null) continue;
          if (td >= t + w + BOARD_N && (!n || td < n.t)) n = { t: td, rt, dir, ars, w };
          if (td >= t + w + BOARD_N + u && (!s || td < s.t)) s = { t: td, rt, dir, ars, w };
        }
        return { t, n, s };
      });
      return { r, legs };
    }).sort((a, b) => b.legs[b.legs.length - 1].t - a.legs[a.legs.length - 1].t);
    const routes = use.slice().sort((a, b) => (lastEve(b, c) ?? -1) - (lastEve(a, c) ?? -1));
    return { H, c, rows, focus, cities, city, near, nearM, nearHit, routes, hidden: outs.length - rel.length, ins, deps };
  }

  // ---------------- 그리기 ----------------
  function badge(r) {
    const bg = r.src === 'seoul' ? '#0068b7' : (COLORS[r.type] || '#1f9d55');
    const t = r.src === 'seoul' ? K('서울 버스', 'b_seoulbus') : K(`경기 ${r.type || ''}버스`, 'b_gbus', { t: gType(r.type) });
    return `<span class="bnd-rt" style="background:${bg}" title="${esc(t)}">${noH(r.no)}</span>`;
  }
  const nb = (no) => `<span class="bnd-rt n" title="${esc(K('서울 N버스', 'b_nbus'))}">${noH(no)}</span>`;
  function estTag(r) {
    const u = unc(r);
    return u ? `<span class="bnd-est">${K(`추정 ±${u}분`, 'b_est', { u })}</span>` : `<span class="bnd-est sched">${K('시각표 그대로', 'b_sched')}</span>`;
  }
  const waitTxt = (x) => {
    const m = Math.round(x.wait / 60);
    const cls = m > 60 ? 'bnd-bad' : m > 30 ? 'bnd-mid' : 'bnd-ok';
    return `<span class="${cls}">${x.wait < 60 ? K('곧바로 옴', 'b_now') : K(`${x.d.exact ? '' : '약 '}${dur(x.wait)} 기다림`, 'b_wait', { ex: x.d.exact, d: dur(x.wait) })}</span>`;
  };
  function optLine(H, x) {                              // 갈아탈 차 한 줄
    const { r, d } = x;
    const when = d.exact ? `<b class="bnd-t">${hm(d.t)}</b>${d.first ? ` <span class="bnd-dim">${K('첫차', 'b_first')}</span>` : ''}`
      : `<b class="bnd-t">${K('다니는 중', 'b_running')}</b>${d.h ? ` <span class="bnd-dim">${K(`${d.h}분 간격`, 'b_every', { h: d.h })}</span>` : ''}`;
    return `<div class="bnd-opt">${badge(r)} ${when} ${estTag(r)}, ${waitTxt(x)}${x.tight ? `, <span class="bnd-bad">${K('아슬아슬', 'b_tight')}</span>` : ''}`
      + `<div class="bnd-sub">${K(`${esc(stopName(H, r.stop))}에서, ${esc(r.dest)} 방면`, 'b_from', { s: nmH(stopName(H, r.stop)), d: towardH(r.dest) })}</div></div>`;
  }
  function options(x, n = 3) {                          // 빠른 순 n개(놓치지 않을 차가 하나는 들어가게, 많아야 n + 2개)
    const out = [];
    for (const c of x.cands) {
      if (out.length >= n && out.some((o) => !o.tight)) break;
      if (out.length >= n + 2) break;
      out.push(c);
    }
    return out;
  }
  const arrStops = (H, nt) => new Set((H.arrivals[nt] || []).flatMap((a) => a.t.map((x) => x[0])));
  const toward = (r) => `${r.no}(${r.dest} 방면)`;

  function heroHtml(R) {
    const { H, c, rows, routes, city, near } = R;
    const to = near ? K('도착지 근처로 가는', 'b_to_near') : city ? K(`${city} 가는`, 'b_to_city', { c: nmT(city) }) : K('서울 밖으로 가는', 'b_to_out');
    let h = `<p class="bnd-k">${K(`${esc(c.label)}, ${esc(H.name)}, ${esc(to)} 버스 ${routes.length}개`, 'b_k', { label: esc(c.label), hub: nmH(H.name), to: esc(to), n: routes.length })}</p>`;
    if (!rows.length) return `${h}<p class="bnd-big">${K(`${esc(c.label)}에 ${esc(H.name)}에 닿는 N버스가 없어요.`, 'b_nonb', { label: esc(c.label), hub: nmH(H.name) })}</p>`;
    const first = rows[0].t0, last = rows[rows.length - 1].t0;
    const lines = [...new Set(rows.map((x) => x.a.r))];
    h += `<p class="bnd-big">${K(`${lines.map(nb).join(' ')} ${rows.length}번 도착 <small>${hm(first)}~${hm(last)}</small>`, 'b_big', { lines: lines.map(nb).join(' '), n: rows.length, a: hm(first), b: hm(last) })}</p>`;
    if (!routes.length) return `${h}<p>${K('밤에 탈 수 있는 경기 버스가 없어요.', 'b_nogb')}</p>`;
    const soon = rows.filter((x) => x.best && x.best.wait <= 30 * 60).length;
    const worst = rows.reduce((m, x) => (x.best && (!m || x.best.wait > m.best.wait) ? x : m), null);
    const nightR = routes.filter((r) => nightRuns(r, c).length);
    const regular = routes.filter((r) => !nightRuns(r, c).length);
    const lastR = regular.reduce((m, r) => { const l = lastEve(r, c); return l != null && (!m || l > m.l) ? { r, l } : m; }, null);
    const firstR = regular.reduce((m, r) => { const f = firstMorn(r, c); return f != null && (!m || f < m.f) ? { r, f } : m; }, null);
    h += '<ul class="bnd-ul">';
    if (lastR) h += `<li>${K(`밤 막차 ${badge(lastR.r)} <b>${hm(lastR.l)}</b>${lastR.l < first ? `, 첫 N버스(${hm(first)})보다 <b>${dur(first - lastR.l)}</b> 먼저 끊겨요` : ''}`, 'b_last', { b: badge(lastR.r), t: hm(lastR.l), early: lastR.l < first, f: hm(first), d: dur(first - lastR.l) })}</li>`;
    if (firstR) h += `<li>${K(`아침 첫차 ${badge(firstR.r)} <b>${hm(firstR.f)}</b>`, 'b_firstm', { b: badge(firstR.r), t: hm(firstR.f) })}</li>`;
    h += nightR.length ? `<li>${K(`한밤에 다니는 노선 ${nightR.map((r) => `${badge(r)} <span class="bnd-dim">${esc(r.dest)} 방면</span> ${nightRuns(r, c).map(hm).join(', ')}`).join(' / ')}`, 'b_nightr', { l: nightR.map((r) => `${badge(r)} <span class="bnd-dim">${towardH(r.dest)}</span> ${nightRuns(r, c).map(hm).join(', ')}`).join(' / ') })}</li>`
      : `<li>${K('00~06시에 다니는 경기 버스는 없어요.', 'b_nonight')}</li>`;
    h += `<li>${K(`30분 안에 다음 차가 오는 도착 <b>${soon}</b>번 / ${rows.length}번`, 'b_soon', { s: soon, n: rows.length })}`;
    if (worst) h += K(`, 가장 오래 기다리는 때 <b>${dur(worst.best.wait)}</b>(${hm(worst.t0)} 도착 → ${esc(toward(worst.best.r))})`, 'b_worst', { d: dur(worst.best.wait), t: hm(worst.t0), r: K('', 'b_rtoward', { no: noH(worst.best.r.no), d: nmH(worst.best.r.dest) }) });
    return `${h}</li></ul>`;
  }

  function arrivalsTable(R, compact) {
    const { H, rows, focus } = R;
    let list = rows;
    if (compact) list = focus >= 0 ? rows.slice(focus, focus + 2) : rows.slice(0, 3);
    let h = `<table class="bnd-tab bnd-arr"><thead><tr><th>${K('N버스 도착', 'b_th_arr')}</th><th>${K('갈아탈 차(빠른 순)', 'b_th_opt')}</th><th>${K('놓친 막차', 'b_th_miss')}</th></tr></thead><tbody>`;
    for (const x of list) {
      const i = rows.indexOf(x);
      const al = x.a.t.map(([ars, t]) => `${nmH(nameOfN(H, ars))} ${hm(t)}`).join(', ');
      const op = options(x);
      h += `<tr${i === focus ? ' class="on"' : ''}><td><b class="bnd-t">${hm(x.t0)}</b> ${nb(x.a.r)}<div class="bnd-sub">${K(`${esc(x.a.from)}에서, ${al}`, 'b_afrom', { f: nmH(x.a.from), al })}</div></td>`;
      h += `<td>${op.length ? op.map((o) => optLine(H, o)).join('') : `<span class="bnd-dim">${K('아침까지 없음', 'b_nomorn')}</span>`}</td>`;
      h += `<td>${x.missed ? `<span class="bnd-mlbl">${K('놓친 막차 ', 'b_mlbl')}</span>${badge(x.missed.r)} <b class="bnd-t">${hm(x.missed.t)}</b><div class="bnd-sub">${K(`${esc(x.missed.r.dest)} 방면, ${x.missed.late < 60 ? '1분 안쪽으로' : dur(x.missed.late)} 늦게 닿음`, 'b_late', { d: towardH(x.missed.r.dest), l: x.missed.late, ld: dur(x.missed.late) })}</div>` : '<span class="bnd-dim">-</span>'}</td></tr>`;
    }
    return `${h}</tbody></table><p class="bnd-note">${K('N버스에서 내려 타는 곳까지 걷는 시간을 더했어요. 아슬아슬 = 갈아탈 여유 3분이 없거나 추정 폭 안이라 놓칠 수도 있는 차.', 'b_arrnote')}</p>`;
  }

  function routesTable(R) {
    const { H, c, routes, nearHit } = R;
    const inStops = arrStops(H, c.nt);
    const from = H.nStops.filter((s) => !inStops.size || inStops.has(s.ars));
    let h = `<table class="bnd-tab"><thead><tr><th>${K('노선', 'b_th_r')}</th><th>${K('가는 곳', 'b_th_go')}</th><th>${K('타는 곳', 'b_th_at')}</th><th>${K('밤 막차', 'b_th_last')}</th><th>${K('아침 첫차', 'b_th_first')}</th><th>${K('배차', 'b_th_hw')}</th></tr></thead><tbody>`;
    for (const r of routes) {
      const l = lastEve(r, c), f = firstMorn(r, c), nr = nightRuns(r, c);
      const w = Math.min(...from.map((s) => walkOf(H, r.stop, s.ars)).filter((x) => x != null));
      const ev = r.src === 'seoul' ? r.days[c.aN] : r.days[c.gN];
      const hw = ev && (ev[2] || ev[3]) ? (ev[2] === ev[3] || !ev[3] ? K(`${ev[2] || ev[3]}분`, 'b_hw1', { a: ev[2] || ev[3] }) : K(`${ev[2]}~${ev[3]}분`, 'b_hw2', { a: ev[2], b: ev[3] })) : '-';
      const nh = nearHit.get(r);
      h += `<tr><td>${badge(r)}<div class="bnd-sub">${r.src === 'seoul' ? K(esc('서울 버스'), 'b_seoulbus') : K(esc(`경기 ${r.type}`), 'b_gtype', { t: gType(r.type) })}</div></td>`;
      h += `<td>${citiesH(r.cities.slice(0, 4))}<div class="bnd-sub">${towardH(r.dest)}${nh ? K(`, ${esc(nh.s[0])}에서 내리면 도착지까지 ${nh.m}m`, 'b_nh', { s: nmH(nh.s[0]), m: nh.m }) : ''}</div></td>`;
      h += `<td>${nmH(stopName(H, r.stop))}<div class="bnd-sub">${Number.isFinite(w) ? (w ? K(`N버스 내린 곳에서 걸어서 ${Math.max(1, Math.round(w / 60))}분`, 'b_walkn', { n: Math.max(1, Math.round(w / 60)) }) : K('N버스 내린 자리', 'b_walk0')) : ''}</div></td>`;
      h += `<td>${nr.length ? `${nr.map((t) => `<b class="bnd-t">${hm(t)}</b>`).join(' ')}<div class="bnd-sub">${K('한밤 운행', 'b_lnight')}</div>` : l != null ? `<b class="bnd-t">${hm(l)}</b>` : `<span class="bnd-dim">${K('운행 없음', 'b_nosvc')}</span>`} ${l != null ? estTag(r) : ''}</td>`;
      h += `<td>${r.src === 'seoul' ? `<span class="bnd-dim">${K('자료 없음', 'b_nodata')}</span>` : f != null ? `<b class="bnd-t">${hm(f)}</b>` : `<span class="bnd-dim">${K('운행 없음', 'b_nosvc')}</span>`}</td>`;
      h += `<td>${esc(hw)}</td></tr>`;
    }
    h += '</tbody></table>';
    if (R.hidden) h += `<p class="bnd-note">${K(`밤(21시~다음 날 7시)에 다니지 않는 노선 ${R.hidden}개는 뺐어요.`, 'b_hidden', { n: R.hidden })}</p>`;
    return h;
  }

  function insTable(R) {
    const { H, ins } = R;
    if (!ins.length) return `<p class="bnd-dim">${K('밤에 이 거점으로 들어오는 경기 버스가 없어요.', 'b_noin')}</p>`;
    let h = `<table class="bnd-tab bnd-ins"><thead><tr><th>${K('경기 버스', 'b_th_gb')}</th><th>${K('거점에 닿는 때(막차, 한밤 운행) → 이어 탈 N버스', 'b_th_in')}</th></tr></thead><tbody>`;
    const one = (n, t) => K(`${nb(n.rt)} <b class="bnd-t">${hm(n.t)}</b> <span class="bnd-dim">${esc(n.dir)} 방면, ${dur(n.t - t)} 뒤</span>`, 'b_one', { nb: nb(n.rt), t: hm(n.t), dir: towardH(n.dir), d: dur(n.t - t) });
    for (const { r, legs } of ins) {
      h += `<tr><td>${badge(r)} ${estTag(r)}<div class="bnd-sub">${K(`${esc(r.dest)}에서 출발(${esc(r.cities.slice(0, 3).join(', '))}), ${esc(stopName(H, r.stop))}에서 내림`, 'b_insub', { f: nmH(r.dest), c: citiesH(r.cities.slice(0, 3)), s: nmH(stopName(H, r.stop)) })}</div></td><td>`;
      for (const g of legs) {
        const tail = !g.n ? `<span class="bnd-bad">${K('이어 탈 N버스 없음', 'b_noconn')}</span>`
          : !g.s || g.s.t !== g.n.t ? `${one(g.n, g.t)}, <span class="bnd-bad">${K('아슬아슬', 'b_tight')}</span>${g.s ? ` <span class="bnd-dim">${K('놓치면', 'b_ifmiss')}</span> ${nb(g.s.rt)} ${hm(g.s.t)}` : ''}`
            : one(g.n, g.t);
        h += `<div class="bnd-opt">${K(`<b class="bnd-t">${hm(g.t)}</b> 닿음 → ${tail}`, 'b_reach', { t: hm(g.t), tail })}</div>`;
      }
      h += '</td></tr>';
    }
    return `${h}</tbody></table>`;
  }

  function footHtml(R) {
    const s = B.src || {};
    const sr = [...new Set(R.H.routes.filter((r) => r.src === 'seoul' && r.way === 'out').map((r) => r.no))];
    const x = X();
    if (x) {   // 다른 언어: 자료 설명(boundary.json)은 한국어 원문(lang="ko")을 그대로 두고 앞뒤 글만 옮김
      const ko = (v) => x.koKeep(v == null ? '' : v, esc);
      return `<details class="bnd-foot"><summary>${x.t('b_foot')}</summary><ul>
<li>${x.t('b_f_gb')}${ko(s.gbis)}</li><li>${x.t('b_f_nb')}</li>
<li>${x.t('b_f_sb', { sr: sr.length ? ` (${esc(sr.slice(0, 4).join(', '))}${sr.length > 4 ? x.t('b_f_etc') : ''})` : '' })}${ko(s.seoul_bus)}${x.t('b_f_sb2')}</li><li>${x.t('b_f_walk')}${ko(s.walk)}${x.t('b_f_walk2')}</li>
<li>${ko(B.method && B.method.note)}</li><li>${x.t('b_f_hol')}</li>
<li>${x.t('b_f_est')}</li><li>${x.t('b_f_pub')}</li><li>${x.t('b_f_made', { m: esc(B.made) })}</li></ul></details>`;
    }
    return `<details class="bnd-foot"><summary>자료 출처와 시각을 어떻게 셌나</summary><ul>
<li>경기 버스: ${esc(s.gbis)}</li><li>N버스: 막차계산기 N버스 시각표(서울시 현행 운행, 밤 유형별)</li>
<li>서울 버스${sr.length ? `(${esc(sr.slice(0, 4).join(', '))}${sr.length > 4 ? ' 등' : ''})` : ''}: ${esc(s.seoul_bus)}. 아침 첫차는 자료가 없어요.</li><li>걷는 시간: ${esc(s.walk)}, 갈아탈 때 3분 여유를 더함</li>
<li>${esc(B.method && B.method.note)}</li><li>공휴일 시각표가 비어 있으면 일요일 시각표로 봤어요.</li>
<li>추정 시각이라 실제와 다를 수 있어요. 타기 전에 경기버스정보(GBIS) 실시간 도착을 확인하세요.</li><li>서울특별시 공공데이터를 사용한 결과입니다.</li><li>자료 만든 때 ${esc(B.made)}</li></ul></details>`;
  }

  function render(el, o = {}) {
    if (!el) return null;
    injectCss();
    if (!B) {
      el.innerHTML = `<div class="bnd"><p class="bnd-dim">${K('경계 환승 자료를 불러오는 중…', 'b_loading')}</p></div>`;
      load().then(() => render(el, o)).catch((e) => { el.innerHTML = `<div class="bnd"><p class="bnd-bad">${K(`경계 환승 자료를 못 읽었어요(${esc(e.message)}).`, 'b_loadfail', { m: esc(e.message) })}</p></div>`; });
      return null;
    }
    const R = compute(o);
    let h = `<div class="bnd${o.compact ? ' bnd-compact' : ''}"><div class="bnd-hero">${heroHtml(R)}</div>`;
    if (o.compact) {
      if (R.routes.length) h += arrivalsTable(R, true);
      const q = new URLSearchParams({ stop: R.H.id });
      if (R.c.date) q.set('date', R.c.date); else q.set('nt', R.c.nt);
      if (o.time) q.set('time', typeof o.time === 'number' ? hm(o.time) : o.time);
      if (R.city) q.set('city', R.city);
      h += `<p class="bnd-note"><a href="boundary.html?${esc(q.toString())}" target="_blank" rel="noopener">${K(`${esc(R.H.name)} 경계 환승 표 전체 보기`, 'b_full', { hub: nmH(R.H.name) })}</a>${K(', 경기 버스 시각은 추정', 'b_fullnote')}</p></div>`;
      el.innerHTML = h;
      return R;
    }
    h += `<p class="bnd-note">${K(`${esc(R.c.days)}, N버스는 막차계산기와 같은 현행 시각표(${R.c.nt === 'he' ? '휴일 전날 밤' : '평일 밤'})`, 'b_daysline', { days: esc(R.c.days), he: R.c.nt === 'he' })}</p>`;
    h += `<h3>${K(`N버스가 ${esc(R.H.name)}에 닿을 때 갈아탈 차`, 'b_h_conn', { hub: nmH(R.H.name) })}</h3>${R.routes.length ? arrivalsTable(R, false) : `<p class="bnd-dim">${K('고른 조건에 맞는 노선이 없어요.', 'b_nomatch')}</p>`}`;
    h += `<h3>${K(`${esc(R.H.name)}에서 타는 서울 밖 방면 버스 <small>${R.routes.length}개, ${esc(R.H.side)}</small>`, 'b_h_out', { hub: nmH(R.H.name), n: R.routes.length, side: sideH(R.H.side) })}</h3>${routesTable(R)}`;
    h += `<h3>${K(`경기 버스로 ${esc(R.H.name)}에 와서 N버스 타기`, 'b_h_in', { hub: nmH(R.H.name) })}</h3>${insTable(R)}`;
    const inc = R.H.incheon || [];
    const incD = [...new Set(inc.flatMap((x) => x[1]))];
    h += `<p class="bnd-note">${inc.length ? K(`여기 서는 인천 버스 ${inc.map((x) => esc(x[0])).join(', ')}(${esc(incD.join(', '))} 방면)는 시각을 몰라 표에 넣지 않았어요. `, 'b_inc', { l: inc.map((x) => esc(x[0])).join(', '), d: citiesH(incD) }) : ''}${koNote((B.incheon && B.incheon.note) || '')}${K(' 들어오면 같은 표에 더해요.', 'b_inc2')}</p>${footHtml(R)}</div>`;
    el.innerHTML = h;
    return R;
  }

  // ---------------- 막차계산기에 붙일 때 ----------------
  // 도착지(경도, 위도) 가까이 서는 서울 밖 방면 노선: [{hub, hubName, r, stop: [이름, 경도, 위도, 시], m}] 가까운 순
  function forPoint(lon, lat, maxM = NEAR_M) {
    if (!B) return [];
    const out = [];
    for (const H of B.hubs) for (const r of H.routes) {
      if (r.way !== 'out') continue;
      const n = nearOf(H, r, [lon, lat], maxM);
      if (n) out.push({ hub: H.id, hubName: H.name, r, stop: n.s, m: n.m });
    }
    return out.sort((a, b) => a.m - b.m);
  }
  // N버스 정류소(번호나 이름)가 경계 거점이면 거점 id
  function hubOfStop(arsOrName) {
    const H = B && B.hubs.find((x) => x.nStops.some((s) => s.ars === String(arsOrName) || s.name === arsOrName));
    return H ? H.id : null;
  }
  const hubs = () => (B ? B.hubs.map((x) => ({ id: x.id, name: x.name, side: x.side, area: x.area, pilot: x.pilot !== false, xy: x.xy, nStops: x.nStops.map((s) => s.ars) })) : []);

  let cssDone = false;
  function injectCss() {
    if (cssDone || typeof document === 'undefined') return;
    cssDone = true;
    const st = document.createElement('style');
    st.id = 'bnd-css';
    st.textContent = `
.bnd{color:var(--ink,#fff);font-size:14px;line-height:1.5}
.bnd h3{margin:18px 0 6px;font-size:16px}
.bnd h3 small{color:var(--dim,#a3a3a3);font-weight:400;font-size:13px}
.bnd-hero{background:var(--card,#0c0c0c);border:1px solid var(--edge,#2f2f2f);border-left:4px solid var(--acc,#eeff00);border-radius:12px;padding:10px 12px}
.bnd-hero p{margin:0}
.bnd-k{color:var(--mute,#d4d4d4);font-size:13px}
.bnd-big{font-size:20px;font-weight:800;margin:2px 0 4px!important}
.bnd-big small{font-size:14px;font-weight:600;color:var(--mute,#d4d4d4)}
.bnd-ul{margin:4px 0 0;padding-left:18px}
.bnd-ul li{margin:2px 0}
.bnd-ul b{color:var(--acc,#eeff00)}
.bnd-tab{width:100%;border-collapse:collapse;font-size:13.5px;margin-top:4px}
.bnd-tab th,.bnd-tab td{border-bottom:1px solid var(--edge,#2f2f2f);padding:6px;text-align:left;vertical-align:top}
.bnd-tab th{color:var(--mute,#d4d4d4);font-weight:600;font-size:12.5px;white-space:nowrap}
.bnd-tab tr.on td{background:#eef6ff}
.bnd-tab tr.on td:first-child{box-shadow:inset 3px 0 0 var(--acc,#eeff00)}
.bnd-t{font-variant-numeric:tabular-nums;font-weight:700}
.bnd-opt+.bnd-opt{margin-top:5px}
.bnd-opt .bnd-bad,.bnd-opt .bnd-ok,.bnd-opt .bnd-mid{white-space:nowrap}
.bnd-arr td:nth-child(1){width:27%}
.bnd-arr td:nth-child(2){width:51%}
.bnd-ins td:nth-child(1){width:34%}
.bnd-sub{color:var(--dim,#a3a3a3);font-size:12px;margin-top:1px}
.bnd-est{color:var(--warn,#ffc266);font-size:11.5px;white-space:nowrap}
.bnd-est.sched{color:#2359bd}
.bnd-bad{color:#be324a}
.bnd-mid{color:var(--warn,#ffc266)}
.bnd-ok{color:#007d60}
.bnd-dim{color:var(--dim,#a3a3a3)}
.bnd-note{color:var(--dim,#a3a3a3);font-size:12.5px;margin:6px 0 0}
.bnd-foot{margin-top:14px;color:var(--dim,#a3a3a3);font-size:12.5px}
.bnd-foot summary{cursor:pointer;color:var(--mute,#d4d4d4)}
.bnd-foot ul{padding-left:18px;margin:6px 0}
.bnd-rt{display:inline-block;min-width:2.4em;padding:0 6px;border-radius:6px;font-weight:700;color:#fff;text-align:center;font-size:12.5px;line-height:1.6;white-space:nowrap}
.bnd-rt.n{background:#2f6fec}
.bnd-mlbl{display:none;color:var(--dim,#a3a3a3);font-size:12.5px}
.bnd-compact .bnd-tab thead{display:none}
.bnd-compact .bnd-tab tr{display:block;border-bottom:1px solid var(--edge,#2f2f2f);padding:4px 0}
.bnd-compact .bnd-tab td{display:block;border:0;padding:2px 4px;width:auto!important}
.bnd-compact .bnd-mlbl{display:inline}
@media(max-width:640px){.bnd-tab thead{display:none}.bnd-tab tr{display:block;border-bottom:1px solid var(--edge,#2f2f2f);padding:4px 0}
.bnd-tab td{display:block;border:0;padding:2px 4px;width:auto!important}.bnd-mlbl{display:inline}}
`;
    document.head.appendChild(st);
  }

  // ---------------- 쪽(boundary.html) ----------------
  function mountPage() {
    const $ = (id) => document.getElementById(id);
    const out = $('bout'), hubSeg = $('bhub'), ntSeg = $('bnt'), dateIn = $('bdate'), timeIn = $('btime'), citySeg = $('bcity'), hint = $('bhint');
    const P = new URLSearchParams(location.search);
    const st = { stop: P.get('stop') || '', nt: P.get('nt') === 'he' ? 'he' : 'wd', date: P.get('date') || '', time: P.get('time') || '', city: P.get('city') || '' };
    const press = (seg, on) => seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(on(b))));
    function draw() {
      const H = hub(st.stop) || B.hubs[0];
      st.stop = H.id;
      const nt = st.date ? night({ date: st.date }).nt : st.nt;
      hubSeg.value = H.id;
      press(ntSeg, (b) => b.dataset.nt === nt);
      dateIn.value = st.date;
      timeIn.value = st.time;
      const R = render(out, { stop: H.id, date: st.date || null, nt: st.nt, time: st.time, city: st.city });
      citySeg.innerHTML = ['', ...R.cities].map((x) => `<button type="button" data-city="${esc(x)}" aria-pressed="${String(x === (R.city || ''))}">${x ? nmH(x) : K('모두', 'b_all')}</button>`).join('');
      hint.textContent = st.date ? K(`${R.c.label}: 밤 유형은 날짜로 정해져요.`, 'b_hint_d', { label: R.c.label }) : K('날짜를 고르면 그날 요일이나 공휴일 시각표로 봐요.', 'b_hint');
      const q = new URLSearchParams({ stop: H.id });
      if (st.date) q.set('date', st.date); else q.set('nt', st.nt);
      if (st.time) q.set('time', st.time);
      if (R.city) q.set('city', R.city);
      history.replaceState(null, '', `?${q}`);
    }
    const opt = (x) => `<option value="${esc(x.id)}" title="${esc(sideT(x.side))}">${esc(nmT(x.name))}${x.area ? K(`, ${esc(x.area)} 쪽`, 'b_opt_area', { a: esc(nmT(x.area)) }) : ''}</option>`;
    const pil = B.hubs.filter((x) => x.pilot !== false), rest = B.hubs.filter((x) => x.pilot === false);
    const fillHubs = () => {   // 언어를 바꾸면 다시 채움
      hubSeg.innerHTML = rest.length
        ? `<optgroup label="${K('시범 거점', 'b_pilot')}">${pil.map(opt).join('')}</optgroup><optgroup label="${K('다른 경계 거점(북쪽부터 시계 방향)', 'b_others')}">${rest.map(opt).join('')}</optgroup>`
        : pil.map(opt).join('');
    };
    fillHubs();
    hubSeg.addEventListener('change', () => { st.stop = hubSeg.value; st.city = ''; draw(); });
    ntSeg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { st.nt = b.dataset.nt; st.date = ''; draw(); } });
    dateIn.addEventListener('change', () => { st.date = dateIn.value; draw(); });
    timeIn.addEventListener('change', () => { st.time = timeIn.value; draw(); });
    citySeg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { st.city = b.dataset.city; draw(); } });
    $('btonight').addEventListener('click', () => { const d = new Date(); if (d.getHours() < 5) d.setDate(d.getDate() - 1); st.date = ymd(d); draw(); });
    $('bnotime').addEventListener('click', () => { st.time = ''; draw(); });
    draw();
    addEventListener('owl:lang', () => { fillHubs(); draw(); });
  }
  if (typeof document !== 'undefined') {
    const go = () => {
      if (!document.getElementById('bnd-page')) return;
      load().then(mountPage).catch((e) => { const o = document.getElementById('bout'); if (o) o.innerHTML = `<p class="bnd-bad">${K(`경계 환승 자료를 못 읽었어요(${esc(e.message)}).`, 'b_loadfail', { m: esc(e.message) })}</p>`; });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', go); else go();
  }

  return { load, render, compute, forPoint, hubOfStop, hubs, night, parseTime, get data() { return B; } };
})();
if (typeof window !== 'undefined') window.Boundary = Boundary;
