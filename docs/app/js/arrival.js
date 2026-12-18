// N버스 실측 보정 도착 범위와 정류장 첫 통과: data/arrival_range.json, data/first_pass.json
// 결과의 N버스 승차 줄: '버스 도착 예상 00:41~00:49(기록된 밤 12개)'. 그 차편이 그 정류장 근처(정류장 5개 구간)를 실제로 지난 시각과
//   앱 시각표의 차이(N버스 위치 기록 11/27~12/8 밤)의 10~90%. 기록된 밤이 4개보다 적거나 차편을 못 찾으면(시각표가 바뀜) 보이지 않음.
// 지도 N버스 정류장 이름표: '첫 통과(양쪽 기점 반영)'. 그 밤 유형에 처음 지나는 시각(반대쪽 기점에서 떠난 차 포함, 노선마다).
// 실시간(서버가 있을 때만): OwlApi.caps()(js/anonlog.js)에 arrivals가 있으면 GET /api/arrivals?route=N15&stop=<정류장 번호(ARS)>를 먼저 씀.
//   응답 JSON: { "route": "N15", "stop": "22026", "at": <측정한 시각 epoch ms>, "arr": [<도착까지 남은 초>, …] }(가까운 차부터, 없으면 []).
//   '지금' 출발로 찾은 결과에서 승차 시각이 지금부터 -10~+60분 안인 구간에만 붙임. 못 받으면 기록 범위만.
(() => {
  'use strict';
  const A = { range: null, byLine: new Map(), ars: new Map() };
  const pad = (n) => String(n).padStart(2, '0');
  const hm = (sec) => { const m = Math.round(sec / 60); return `${pad(Math.floor(m / 60) % 24)}:${pad(((m % 60) + 60) % 60)}`; };
  const hmD = (sec) => hm(Math.floor(sec / 60) * 60);
  const hmA = (sec) => hm(Math.ceil(sec / 60) * 60);
  const I = window.I18N;   // 다국어(js/i18n.js)

  function load() {
    const get = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    return Promise.all([get('data/arrival_range.json'), get('data/first_pass.json')]).then(([r, f]) => {
      if (r && r.routes) {
        for (const [rid, x] of Object.entries(r.routes)) {
          x.T = x.trips.map((d) => { let s = 0; return d.map((v) => (s += v)); });
          if (!A.byLine.has(x.line)) A.byLine.set(x.line, []);
          A.byLine.get(x.line).push(rid);
        }
        A.range = r;
      }
      if (f && f.routes && f.cols) {
        const c = Object.fromEntries(f.cols.map((k, i) => [k, i]));
        for (const [line, ds] of Object.entries(f.routes)) for (const d of ds) for (const row of d.rows) {
          const ars = row[c.ars];
          if (!ars) continue;
          if (!A.ars.has(ars)) A.ars.set(ars, new Map());
          const m = A.ars.get(ars), o = m.get(line);
          const wd = row[c.first_wd], he = row[c.first_he];
          m.set(line, o ? { wd: Math.min(o.wd, wd), he: Math.min(o.he, he) } : { wd, he });
        }
      }
    }).catch(() => {});
  }

  // N버스 구간(engine.js rideDetail) → 그 차편과 승차 정류장의 기록 범위
  function cell(l) {
    if (!A.range || !l || l.mode !== 'nbus' || !l.fromXY) return null;
    const rids = [...(A.byLine.get(l.line) || [])].sort((a, b) => (A.range.routes[b].dir === l.dir) - (A.range.routes[a].dir === l.dir));
    for (const rid of rids) {
      const r = A.range.routes[rid];
      for (let i = 0; i < r.stops.length; i++) {
        const s = r.stops[i];
        if (Math.abs(s[0] - l.fromXY[0]) > 1e-4 || Math.abs(s[1] - l.fromXY[1]) > 1e-4) continue;
        for (let j = 0; j < r.T.length; j++) {
          if (Math.abs(r.T[j][i] - l.dep) > 30) continue;
          return { q: r.q[j][Math.floor(i / A.range.seg)] || null, ars: s[2], line: r.line };
        }
      }
    }
    return null;
  }

  // ---------------- 실시간(서버가 알릴 때만) ----------------
  let live = false;
  if (window.OwlApi) window.OwlApi.caps().then((c) => { live = c.has('arrivals'); });
  const liveCache = new Map();
  function liveOk(dep) {
    const n = new Date(), now = n.getHours() * 3600 + n.getMinutes() * 60 + n.getSeconds();
    const d = ((((dep - now) % 86400) + 86400 + 43200) % 86400) - 43200;
    return d >= -600 && d <= 3600;
  }
  function fillLive() {
    document.querySelectorAll('[data-live]:not([data-done])').forEach((el) => {
      el.dataset.done = '1';
      const [line, ars] = el.dataset.live.split('|'), key = `${line}|${ars}`, c = liveCache.get(key);
      const p = c && Date.now() - c.t < 30000 ? c.p
        : fetch(`/api/arrivals?route=${encodeURIComponent(line)}&stop=${encodeURIComponent(ars)}`, { cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      if (!c || c.p !== p) liveCache.set(key, { t: Date.now(), p });
      p.then((j) => {
        if (!j || !Array.isArray(j.arr) || !j.arr.length) return;
        // 측정한 뒤 흐른 시간만큼 뺌(기기 시계가 서버와 2분 넘게 어긋나면 빼지 않음)
        const age = j.at && Math.abs(Date.now() - j.at) < 120000 ? Math.max(0, (Date.now() - j.at) / 1000) : 0;
        const ms = j.arr.slice(0, 2).map((s) => Math.round((Number(s) - age) / 60)).filter((m) => isFinite(m) && m >= 0);
        if (!ms.length) return;
        const b0 = Array.isArray(j.buses) ? j.buses[0] : null, cw = b0 ? (b0.full ? I.t('cr_full') : I.crowd(b0.crowd)) : '';
        el.textContent = I.t('ar_live', { l: ms.map((m) => I.t('ar_min', { m })).join(', ') }) + (cw ? `, ${cw}` : '');
        el.hidden = false;
      });
    });
  }

  // 결과 승차 줄에 붙일 HTML(없으면 ''). now = '지금' 출발로 찾은 결과(실시간은 이때만)
  function html(l, now) {
    const c = cell(l);
    if (!c) return '';
    let h = '';
    if (live && now && c.ars && liveOk(l.dep)) {
      h += `<br><span class="s arrlive" data-live="${c.line}|${c.ars}" hidden></span>`;
      setTimeout(fillLive, 0);
    }
    return h;
  }

  // 지도 정류장 이름표 한 줄(없으면 ''), nt: 'wd' | 'he'
  function firstText(ars, nt) {
    const m = A.ars.get(String(ars));
    if (!m || !m.size) return '';
    const k = nt === 'he' ? 'he' : 'wd';
    return I.t('ar_first', { he: k === 'he' }) + [...m].map(([line, v]) => `${line} ${hm(v[k])}`).join(', ');
  }

  window.OwlArrival = { load, html, firstText, cell };
})();
