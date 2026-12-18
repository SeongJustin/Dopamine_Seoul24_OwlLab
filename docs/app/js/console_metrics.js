// 올빼미랩 콘솔: 성과 지표(시범 효과 이중차분 포함)와 현장 조건(미리 계산한 값으로 바로 답하기)
// 자료: data/console_metrics.json, data/fare_offset.json, data/did_demo.csv, data/holidays.json
// console.js 뒤에 불러야 함(S, C, D, map, lyr, render, drawDongs, setLegend, esc, fmt를 씀).
// 두 탭(metrics, cond)은 console.js render()의 덧붙인 탭 갈고리(window.CONSOLE_EXT)로 그림.
// 이중차분은 scripts/opt2/did_eval.py와 같은 식과 같은 난수(mulberry32)라 같은 입력이면 같은 값.
// 현장 조건은 evalScenario(cond) 하나로 셈:
//   cond = { nt: 'wd'|'he', scale: 1~1.4, cancel: 0~0.1, add: 0~160(버스 운행 시간), month: 'base'|'cy12'|'YYYYMM', plan: 'final'|'tt' }
//   결과 = { cond, kind: 'grid'|'interp'|'approx', base: {지표: 값}, plan: {지표: 값}, cost: {...}|null }
//   서버에 붙일 때는 window.OLB_SCENARIO_URL에 주소를 넣으면 cond를 POST로 보내고 같은 꼴의 결과(JSON)를 받아 씀.
// 시연 서버(주소와 응답 꼴은 서버의 owl_core.py Api.handle)에 붙기(서버가 있을 때만):
//   콘솔이 열릴 때 data/api.json을 한 번 읽음(js/anonlog.js의 OwlApi.caps와 같은 방식: Capacitor, file://에서는 묻지 않음,
//   실패하면 조용히 정적 모드). 정적 실행(serve.py, 윈도우 앱, 안드로이드)은 빈 목록이라 아무것도 바뀌지 않음.
//   - 'scenario'가 있고 OLB_SCENARIO_URL이 비어 있으면 '/api/scenario'로 둠. 서버 답이 실패하면(4초 초과, HTTP 오류, 꼴이 다름)
//     그 셈은 브라우저 안 evalScenario로 하고, 30초 동안은 서버를 부르지 않음. '달마다' 표는 늘 브라우저 셈.
//   - 'eval'이 있으면(127.0.0.1로 연 시연 서버만) 현장 조건 칸 아래 '직접 계산(서버)' 단추: 누를 때만 POST /api/eval →
//     2초마다 GET /api/eval/<번호> → done이면 결과(kind 'run')를 콘솔 셈 값(ref)과 나란히. 운행 추가는 직접 계산 격자
//     (0, 20, 40, 60, 80, 120, 160)의 가장 가까운 값으로 맞춰 보냄(같은 거리면 큰 쪽). 한 번에 하나, 기다리는 동안 다른 조작은 그대로.
'use strict';
(function () {
  const TABS = { metrics: renderMetrics, cond: renderCond };
  let M = null, FA = null, PL = null, XF = null, HOL = new Set(), HOLN = {}, loading = null;
  const G = L.layerGroup();                                    // 이 두 탭의 지도 층

  async function load() {
    if (M) return;
    if (!loading) {
      const get = (u) => fetch(u, { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error(u + ' HTTP ' + r.status); return r.json(); });
      // console_plans.json: 20분 초과 대기 지표의 현행 및 증편 +40시간 값을 '개선안 비교' 탭과 같은 셈(compare.*.rows base, cc40)으로 보이려고
      loading = Promise.all([get('data/console_metrics.json'), get('data/fare_offset.json').catch(() => null), get('data/holidays.json').catch(() => null), get('data/console_plans.json').catch(() => null), get('data/console_plan_xfer.json').catch(() => null)])
        .then(([m, f, h, p, x]) => { M = m; FA = f; PL = p; XF = x; HOL = new Set(h && h.days ? Object.keys(h.days) : []); HOLN = (h && h.days) || {}; })
        .catch((e) => { loading = null; throw e; });
    }
    await loading;
  }
  function failBox(id, e) { const b = $(id); if (b) b.innerHTML = `<p class="note err">자료를 불러오지 못했습니다: ${esc(e)}</p>`; }

  // ---------------- 탭 갈고리(console.js render의 window.CONSOLE_EXT) ----------------
  let myLegend = null;
  function legendMine(html) { setLegend(html); myLegend = legend; }
  window.CONSOLE_EXT = window.CONSOLE_EXT || {};
  for (const k of Object.keys(TABS)) {
    window.CONSOLE_EXT[k] = {
      show() { if (!map.hasLayer(G)) G.addTo(map); G.clearLayers(); TABS[k](); },
      hide() {
        G.clearLayers();
        if (legend && legend === myLegend) { map.removeControl(legend); legend = null; myLegend = null; }   // 범례를 다시 그리지 않는 탭에 남지 않게
      },
    };
  }

  // ---------------- 이중차분(did_eval.py와 같은 셈) ----------------
  const W_NT = { wd: 5, he: 2 }, Z95 = 1.96;
  const COLS = { night: ['밤', 'night', 'date', '날짜'], unit: ['노선', 'unit', 'route', '단위'], group: ['구분', 'group', '무리'],
    value: ['값', 'value', '지표값'], period: ['시기', 'period'], nt: ['밤유형', '밤 유형', 'nt', 'daytype'], metric: ['지표', 'metric'] };
  const GROUP = { '시범': 'T', '처치': 'T', treat: 'T', treatment: 'T', t: 'T', 1: 'T', '대조': 'C', control: 'C', c: 'C', 0: 'C' };
  const PERIOD = { '전': 'pre', '시행전': 'pre', pre: 'pre', before: 'pre', 0: 'pre', '후': 'post', '시행후': 'post', post: 'post', after: 'post', 1: 'post' };
  const NTV = { '평일': 'wd', wd: 'wd', weekday: 'wd', '휴일전날': 'he', he: 'he' };
  const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  function mulberry32(seed) {
    let a = seed | 0;
    return () => {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  // 날짜 뒤 시각: 0:00은 날짜만, 01~11시는 앞날 밤(밤 날짜는 시작일), 12시 뒤는 그날
  function normDate(s) {
    const tm = /^(.*?\d)\s+(\d{1,2}):(\d{2})(?::\d{2})?\s*$/.exec(String(s == null ? '' : s));
    if (tm) { const d0 = normDate(tm[1]), h = +tm[2]; if (!d0) return null; return h >= 1 && h < 12 && (h || +tm[3]) ? new Date(dayMs(d0) - 86400000).toISOString().slice(0, 10) : d0; }
    const m3 = /^\s*(\d{4})\s*[.\/-]\s*(\d{1,2})\s*[.\/-]\s*(\d{1,2})\s*\.?\s*$/.exec(String(s == null ? '' : s));   // 2027.3.2, 2027/3/2 꼴도 읽음
    const d = m3 ? m3[1] + m3[2].padStart(2, '0') + m3[3].padStart(2, '0') : String(s == null ? '' : s).replace(/\D/g, '');
    if (d.length !== 8) return null;
    const y = +d.slice(0, 4), m = +d.slice(4, 6), dd = +d.slice(6), t = new Date(Date.UTC(y, m - 1, dd));
    if (t.getUTCFullYear() !== y || t.getUTCMonth() !== m - 1 || t.getUTCDate() !== dd) return null;
    return t.toISOString().slice(0, 10);
  }
  const dayMs = (s) => Date.parse(s + 'T00:00:00Z');
  function nightType(night, hol) {
    const nx = new Date(dayMs(night) + 86400000), w = nx.getUTCDay();
    return w === 0 || w === 6 || hol.has(nx.toISOString().slice(0, 10)) ? 'he' : 'wd';
  }
  function csvRows(text) {
    const l1 = text.split(/\r?\n/, 1)[0], dl = !l1.includes(',') && l1.includes('\t') ? '\t' : ',';   // 탭으로 나눈 파일
    const out = []; let row = [], f = '', q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) { if (ch === '"') { if (text[i + 1] === '"') { f += '"'; i++; } else q = false; } else f += ch; }
      else if (ch === '"') q = true;
      else if (ch === dl) { row.push(f); f = ''; }
      else if (ch === '\n' || ch === '\r') { row.push(f); out.push(row); row = []; f = ''; if (ch === '\r' && text[i + 1] === '\n') i++; }
      else f += ch;
    }
    if (f !== '' || row.length) { row.push(f); out.push(row); }
    return out;
  }
  function parseRows(text) {
    const rd = csvRows(String(text).replace(/^﻿/, ''));
    if (!rd.length) return { rows: [], error: '빈 파일입니다' };
    const head = rd[0].map((h) => h.trim().toLowerCase().replace(/\s*\(.*\)$/, '')), col = {};   // 머리글 끝 괄호는 떼고 맞춤(양식 '밤(시작일)')
    for (const k of Object.keys(COLS)) {
      const names = COLS[k].map((n) => n.toLowerCase());
      const i = head.findIndex((h) => names.includes(h));
      if (i >= 0) col[k] = i;
    }
    const miss = ['night', 'unit', 'group', 'value'].filter((k) => !(k in col)).map((k) => COLS[k][0]);
    if (miss.length) return { rows: [], error: '필수 열이 없습니다: ' + miss.join(', ') };
    // 뺀 행은 까닭별로 셈. '시기' 값이 틀린 행, 밤과 노선과 지표가 모두 같은 행이 두 번 나온 것, 음수 값도 뺌
    // 칸 수가 머리글보다 많은 행(따옴표 없는 '2,100' 등)은 칸이 밀려 빼고, 까닭마다 첫 행 번호를 같이
    const rows = []; let skip = 0; const why = { 칸수: 0, 날짜: 0, 구분: 0, 값: 0, 시기: 0, 중복: 0, 음수: 0 }, whyAt = {}, seen = new Set(), seenV = new Map(); let dupDiff = 0;
    for (let ri = 1; ri < rd.length; ri++) {
      const r = rd[ri];
      if (!r.length || r.every((x) => !x.trim())) continue;
      const get = (k) => (k in col && col[k] < r.length ? r[col[k]].trim() : '');
      const unit = get('unit').toUpperCase().replace(/\s/g, '');   // 'n15', 'N 15'도 N15로
      const n = normDate(get('night')), gk = get('group').toLowerCase().replace(/\s*(노선|군)$/, ''), g = own(GROUP, gk) ? GROUP[gk] : null;
      const vs = get('value').replace(/,/g, '').trim(), v = vs === '' ? NaN : Number(vs);
      const pk = get('period').toLowerCase().replace(/\s/g, ''), nk = get('nt').toLowerCase().replace(/ /g, ''), key = [n, unit, g, get('metric')].join('|');
      const bad = r.length > head.length && r.slice(head.length).some((x) => x.trim()) ? '칸수' : n == null ? '날짜' : g == null ? '구분' : !Number.isFinite(v) ? '값' : v < 0 ? '음수' : pk && !own(PERIOD, pk) ? '시기' : seen.has(key) ? '중복' : '';
      if (bad) { skip++; why[bad]++; if (!(bad in whyAt)) whyAt[bad] = ri + 1; if (bad === '중복' && seenV.get(key) !== v) dupDiff++; continue; }
      seen.add(key); seenV.set(key, v);
      rows.push({ night: n, unit, group: g, value: v, period: own(PERIOD, pk) ? PERIOD[pk] : null, nt: own(NTV, nk) ? NTV[nk] : null, metric: get('metric') });
    }
    return { rows, skip, why, whyAt, dupDiff, hasPeriod: 'period' in col, metrics: [...new Set(rows.map((r) => r.metric))] };
  }
  const sum = (xs) => { let t = 0; for (const v of xs) t += v; return t; };
  const mean = (x) => sum(x) / x.length;
  const vari = (x) => { const m = mean(x); return sum(x.map((v) => (v - m) * (v - m))) / (x.length - 1); };
  function quant(s, q) { const pos = q * (s.length - 1), lo = Math.floor(pos), hi = Math.min(lo + 1, s.length - 1); return s[lo] + (s[hi] - s[lo]) * (pos - lo); }
  function slope(xs, ys) {
    if (xs.length < 3) return [null, null];
    const mx = mean(xs), my = mean(ys), sxx = sum(xs.map((x) => (x - mx) * (x - mx)));
    if (sxx <= 0) return [null, null];
    const b = sum(xs.map((x, i) => (x - mx) * (ys[i] - my))) / sxx, a = my - b * mx;
    const rss = sum(xs.map((x, i) => (ys[i] - a - b * x) * (ys[i] - a - b * x)));
    return [b, Math.sqrt(rss / (xs.length - 2) / sxx)];
  }
  function didEval(rowsIn, o = {}) {
    const start = o.start || null, scale = o.scale === 'log' ? 'log' : 'level', boot = o.boot == null ? 2000 : o.boot, seed = o.seed == null ? 20261218 : o.seed;
    const hol = o.hol || HOL, drop = new Set(o.drop || []);
    const mets = [...new Set(rowsIn.map((r) => r.metric))];
    const metric = o.metric != null ? o.metric : (mets.length ? mets[0] : '');
    const rows = rowsIn.filter((r) => r.metric === metric && !drop.has(r.unit));
    const warn = [], nights = new Map();
    for (const r of rows) {
      const p = r.period || (start ? (r.night >= start ? 'post' : 'pre') : null);
      if (p == null) return { error: "시행일을 넣거나 자료에 '시기' 열(전, 후)을 더해 주세요" };
      const nt = r.nt || nightType(r.night, hol);
      let e = nights.get(r.night);
      if (!e) { e = { period: p, nt, T: new Map(), C: new Map() }; nights.set(r.night, e); }
      else if (e.period !== p || e.nt !== nt) warn.push(`${r.night}: 같은 밤에 시기 또는 밤 유형이 다른 행이 있음(첫 행 값 적용)`);
      const g = e[r.group]; if (!g.has(r.unit)) g.set(r.unit, []); g.get(r.unit).push(r.value);
    }
    const series = []; let dropN = 0;
    for (const n of [...nights.keys()].sort()) {
      const e = nights.get(n);
      if (!e.T.size || !e.C.size) { dropN++; continue; }
      const gm = {};
      for (const g of ['T', 'C']) gm[g] = mean([...e[g].keys()].sort().map((u) => mean(e[g].get(u))));
      let d;
      if (scale === 'log') { if (gm.T <= 0 || gm.C <= 0) { dropN++; continue; } d = Math.log(gm.T) - Math.log(gm.C); }
      else d = gm.T - gm.C;
      series.push({ night: n, period: e.period, nt: e.nt, T: gm.T, C: gm.C, d, nT: e.T.size, nC: e.C.size });
    }
    const res = { metric, metrics: mets, scale, start, boot, seed, drop: dropN, series, by: {}, warn: warn.slice(0, 5) }, reps = {};
    ['wd', 'he'].forEach((nt, i) => {
      const P = series.filter((x) => x.nt === nt && x.period === 'pre'), Q = series.filter((x) => x.nt === nt && x.period === 'post');
      if (P.length < 2 || Q.length < 2) { res.by[nt] = { n_pre: P.length, n_post: Q.length, error: '시행 전과 후 밤이 각각 2개 이상 필요합니다' }; return; }
      const dP = P.map((x) => x.d), dQ = Q.map((x) => x.d);
      const est = mean(dQ) - mean(dP), se = Math.sqrt(vari(dP) / dP.length + vari(dQ) / dQ.length);
      const rnd = mulberry32(seed + i), bs = [];
      for (let b = 0; b < boot; b++) {
        let sp = 0; for (let k = 0; k < dP.length; k++) sp += dP[Math.floor(rnd() * dP.length)];
        let sq = 0; for (let k = 0; k < dQ.length; k++) sq += dQ[Math.floor(rnd() * dQ.length)];
        bs.push(sq / dQ.length - sp / dP.length);
      }
      reps[nt] = bs;
      const bsrt = bs.slice().sort((a, b) => a - b), d0 = dayMs(P[0].night);
      const [tb, tse] = slope(P.map((x) => (dayMs(x.night) - d0) / 86400000 / 7), dP);
      res.by[nt] = { n_pre: P.length, n_post: Q.length, est, se, ci: [est - Z95 * se, est + Z95 * se], bci: [quant(bsrt, 0.025), quant(bsrt, 0.975)],
        T_pre: mean(P.map((x) => x.T)), T_post: mean(Q.map((x) => x.T)), C_pre: mean(P.map((x) => x.C)), C_post: mean(Q.map((x) => x.C)), trend: tb, trend_se: tse };
    });
    const ok = ['wd', 'he'].filter((nt) => 'est' in res.by[nt]);
    if (ok.length) {
      const wsum = sum(ok.map((nt) => W_NT[nt])), w = {};
      for (const nt of ok) w[nt] = W_NT[nt] / wsum;
      const est = sum(ok.map((nt) => w[nt] * res.by[nt].est)), se = Math.sqrt(sum(ok.map((nt) => (w[nt] * res.by[nt].se) * (w[nt] * res.by[nt].se))));
      const bs = []; for (let j = 0; j < boot; j++) bs.push(sum(ok.map((nt) => w[nt] * reps[nt][j])));
      bs.sort((a, b) => a - b);
      res.by.all = { w, est, se, ci: [est - Z95 * se, est + Z95 * se], bci: [quant(bs, 0.025), quant(bs, 0.975)],
        T_pre: sum(ok.map((nt) => w[nt] * res.by[nt].T_pre)), n_pre: ok.reduce((s, nt) => s + res.by[nt].n_pre, 0), n_post: ok.reduce((s, nt) => s + res.by[nt].n_post, 0) };
    }
    for (const v of Object.values(res.by)) {
      if (!('est' in v)) continue;
      const f = scale === 'log' ? (x) => (Math.exp(x) - 1) * 100 : (x) => (v.T_pre ? x / v.T_pre * 100 : NaN);
      v.pct = f(v.est); v.pct_ci = [f(v.ci[0]), f(v.ci[1])]; v.pct_bci = [f(v.bci[0]), f(v.bci[1])];
    }
    return res;
  }
  window.OLB_DID = { parseRows, didEval, mulberry32, nightType };

  // ---------------- 성과 지표 탭 ----------------
  // 표지는 판정만(달성, 미달, 측정 전, 참고): 방법 이름(모형, 전후 비교)은 지표 이름에
  // 현행 값이 목표 전이면 '미달' 대신 '현행'(개선안 시행 전 값이라), 예측값으로 판정하는 지표는 '달성 예상'
  const STAT = { in: ['달성', 'ok'], out: ['현행', 'lt'], pred: ['달성 예상', 'ok'], predNo: ['예측 미달', 'no'], model: ['모형 추정', 'md'], did: ['측정 전', 'lt'], later: ['측정 전', 'lt'] };
  // 처음 보기는 '차이(값)'(did_eval.py 기본과 같음): 가상 자료를 켤 때 보기가 저절로 바뀌어 헷갈리지 않게
  // 양식 예시 값(그대로 열면 '양식 예시 값'으로 알림)
  const TPL_EX = [['2027-03-04', '전', '평일', 1900, 2400], ['2027-03-11', '전', '평일', 1950, 2420], ['2027-03-05', '전', '휴일 전날', 2100, 2600], ['2027-03-12', '전', '휴일 전날', 2150, 2610],
        ['2027-04-01', '후', '평일', 2100, 2430], ['2027-04-08', '후', '평일', 2120, 2410], ['2027-04-02', '후', '휴일 전날', 2350, 2650], ['2027-04-09', '후', '휴일 전날', 2380, 2640]];
  const DS = { text: null, name: '', demo: false, start: '', scale: 'level', metric: null, dropSpill: false, built: false };
  const sgn = (x, d) => (x > 0 ? '+' : x < 0 ? '−' : '') + fmt(Math.abs(x), d);
  function buildMetrics() {
    const P = M.pilot, demo = M.did_demo;
    $('#metricsBody').innerHTML = `
      <ol class="mind" id="mInd"></ol>
      <h2>시범 효과</h2>
      <div class="row">
        <button type="button" class="btn" id="mDidDemo">가상 자료</button>
        <label class="btn ghost filebtn">CSV 열기<input type="file" id="mDidFile" accept=".csv,text/csv"></label>
        <button type="button" class="btn ghost" id="mDidTpl">양식 받기</button>
      </div>
      <div class="row"><label class="lbl" for="mDidStart">시행일</label><input type="date" id="mDidStart" class="inp"></div>
      <div class="row"><div class="seg" id="mDidScale" role="group" aria-label="효과 표시 방식">
        <button type="button" data-s="level" aria-pressed="true">차이</button><button type="button" data-s="log" aria-pressed="false">비율</button></div></div>
      <div class="row" id="mDidMetricRow" hidden><label class="lbl" for="mDidMetric">지표</label><select id="mDidMetric" class="inp"></select></div>
      <label class="chk"><input type="checkbox" id="mDidSpill"> 대조 노선 ${esc((P.spill || []).join(', '))} 제외</label>
      <div id="mDidSrc" class="didsrc" role="status" aria-live="polite"></div>
      <table class="grid" id="mDidTbl" aria-label="시범 효과 결과"><thead><tr><th id="mDidH0">구분</th><th>효과<br><small id="mDidEffU"></small></th><th>95% 신뢰구간</th><th>밤 수<br><small>시행 전, 후</small></th></tr></thead><tbody></tbody></table>
      <div id="mDidChart" class="didchart"></div>
      <table class="grid" id="mDidMean" aria-label="노선당 평균"><thead><tr><th rowspan="2">노선 1개 평균<br><small id="mDidUnit"></small></th><th colspan="2">시범 노선</th><th colspan="2">대조 노선</th></tr><tr><th>시행 전</th><th>시행 후</th><th>시행 전</th><th>시행 후</th></tr></thead><tbody></tbody></table>
      <p class="note" id="mDidNote"></p>`;
    // 시행일은 자료를 불러올 때만 채움(빈 화면에 실제 시행일처럼 보이지 않게)
    $('#mDidStart').value = DS.start = '';
    $('#mDidDemo').addEventListener('click', toggleDemo);
    $('#mDidTpl').addEventListener('click', () => {
      // 형식 예시: 그대로 열어도 결과가 나오게 시행 전후, 평일, 휴일 전날을 각 2밤씩. 값은 형식을 보이는 예시
      const ex = TPL_EX;
      const t = '﻿밤(시작일),노선,구분,지표,값,시기,밤유형\n' + ex.map(([n, p, k, a, b]) => `${n},N13,시범,노선 승차(01~04시 명/밤),${a},${p},${k}\n${n},N26,대조,노선 승차(01~04시 명/밤),${b},${p},${k}\n`).join('');
      const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([t], { type: 'text/csv' })); a.download = '시범효과_양식.csv'; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    $('#mDidFile').addEventListener('change', (ev) => {
      const f = ev.target.files && ev.target.files[0];
      if (!f) return;
      f.arrayBuffer().then((buf) => {
        let text;
        const b8 = new Uint8Array(buf.slice(0, 2)), u16 = b8[0] === 0xff && b8[1] === 0xfe ? 'utf-16le' : b8[0] === 0xfe && b8[1] === 0xff ? 'utf-16be' : null;
        if (u16) text = new TextDecoder(u16).decode(buf);   // 엑셀 '유니코드 텍스트'
        else try { text = new TextDecoder('utf-8', { fatal: true }).decode(buf); } catch (e) { text = new TextDecoder('euc-kr').decode(buf); }
        Object.assign(DS, { text, name: f.name, demo: false, metric: null, start: '', prev: null }); $('#mDidStart').value = '';   // 앞 자료의 시행일을 이어 쓰지 않음
        drawDid();
      });
      ev.target.value = '';
    });
    $('#mDidStart').addEventListener('change', (ev) => { DS.start = ev.target.value; drawDid(); });
    document.querySelectorAll('#mDidScale button').forEach((b) => b.addEventListener('click', () => {
      DS.scale = b.dataset.s; document.querySelectorAll('#mDidScale button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); drawDid();
    }));
    $('#mDidMetric').addEventListener('change', (ev) => { DS.metric = ev.target.value; drawDid(); });
    $('#mDidSpill').addEventListener('change', (ev) => { DS.dropSpill = ev.target.checked; G.clearLayers(); drawPilotMap(); drawDid(); });
    DS.built = true;
  }
  // 시연용 자료는 '차이(값)' 보기로 엶: 넣은 효과(시범 노선 ×1.10)를 전체 +10.2%로 되찾음. '비율(%)' 보기는 시행 전부터 있던
  // 시범 ÷ 대조 비율의 오름세(실제 9~10월 승차, 평일 +0.8%p/주)가 섞여 +13.4%로 크게 나옴
  const DEMO_SCALE = 'level';
  async function loadDemo() {
    const d = M.did_demo;
    try {
      const r = await fetch(d.file, { cache: 'no-store' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const prev = DS.demo || DS.text == null ? DS.prev : { text: DS.text, name: DS.name, metric: DS.metric, start: DS.start, scale: DS.scale };
      Object.assign(DS, { text: await r.text(), name: d.file, demo: true, metric: null, start: d.start, scale: DEMO_SCALE, prev });
      $('#mDidStart').value = d.start;
      document.querySelectorAll('#mDidScale button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.s === DEMO_SCALE)));
    } catch (e) { $('#mDidSrc').innerHTML = `<span class="err">가상 자료를 불러오지 못했습니다: ${esc(e)}</span>`; return; }
    drawDid();
  }
  const didCtl = (on) => { [$('#mDidStart').closest('.row'), $('#mDidScale').closest('.row'), $('#mDidSpill').closest('label')].forEach((e) => { if (e) e.hidden = !on; }); };
  // 처음에는 비어 있음: 가상 자료는 단추로 켜고 끔
  function emptyDid() {
    $('#mDidSrc').textContent = '자료 없음';
    $('#mDidStart').disabled = false;
    { const sb = $('#mDidSpill'); if (sb) { if (sb.checked) { sb.checked = false; DS.dropSpill = false; G.clearLayers(); drawPilotMap(); } sb.disabled = true; sb.closest('label').classList.add('off'); sb.closest('label').title = ''; } }   // 자료 없을 때는 눌러도 바뀌는 것이 없음
    ['#mDidTbl', '#mDidMean'].forEach((s) => { $(s).hidden = true; });
    didCtl(false);   // 자료가 없으면 시행일, 차이/비율, 제외는 숨김
    $('#mDidChart').innerHTML = ''; $('#mDidNote').textContent = '';
    demoBtn();
  }
  const demoBtn = () => { $('#mDidDemo').textContent = DS.demo ? '가상 자료 끄기' : '가상 자료'; };
  function toggleDemo() {
    if (DS.demo) {
      Object.assign(DS, DS.prev || { text: null, name: '', metric: null, start: '' }, { demo: false, prev: null }); $('#mDidStart').value = DS.start || '';
      document.querySelectorAll('#mDidScale button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.s === (DS.scale || 'level'))));
      if (DS.text == null) emptyDid(); else drawDid(); return;
    }
    loadDemo();
  }
  // 지금 값 아래 짧은 기준(두 값이면 어느 밤인지, 범위면 무엇의 범위인지). 숫자는 자료(now_sub, nights)에서만 가져옴
  // 지표 이름: 자료(console_metrics.json)의 name은 그대로 두고 화면에서만 실무 용어로 바꿈
  // ride는 시범 구간 정류소만 센 값: 아래 시범 효과 표(노선 전체 승차)와 범위가 달라 이름에 '정류소'
  // 행정동 7곳은 '시범 지역'(구간, 구역 섞어 쓰지 않음), 남태령과 복정은 '시범 역', '모형' 대신 다른 탭과 같은 '정밀 평가'
  // '혼잡' 비율의 분모(위치 기록)를 이름에
  const IND_NAME = { gap30: '30분 이상 비는 역(일반 버스 포함)', wait20: '환승 후 20분 초과 대기', ride: '시범 정류소 승차', crowd: 'N15 혼잡 비율', cv: '배차간격 변동계수', users: '막차계산기 이용자', night_pop: '주요 장소 인구' };   // 뜻은 산정 기준
  const mm = (xs) => (xs.length ? [Math.min(...xs), Math.max(...xs)] : null);
  // 지도 색과 말풍선에만 있는 이름을 낭독기에(화면 글은 그대로)
  const srx = (it, tip) => { const t = it.id === 'gap30' ? (M.pilot.stations || []).filter((s) => !(M.pilot.stops || []).includes(s)).join(', ') : tip; return t ? `<span class="olb-sr">: ${esc(t)}</span>` : ''; };
  const crowdNow = (it) => { const r = (nt) => mm((it.nights || []).filter((x) => x.nt === nt).map((x) => x.pct)), w = r('wd'), h = r('he'); return w ? `${fmt(w[0], 1)}~${fmt(w[1], 1)}% / ${h ? `${fmt(h[0], 1)}~${fmt(h[1], 1)}` : it.now}` : it.now; };
  const SUB = {
    // 분 단위 시각표 값은 '막차 후 공백' 탭. 범위 위쪽 역은 지도 빨간 점(개수는 pilot.stations − stops)
    gap30: () => '시간 단위, 최대: 토요일 밤',   // 범위 전체가 토요일 값으로 읽히지 않게
    wait20: (it) => it.now_sub,                 // 평가기 조건(k 0.25)은 탭 위 '계산 기준'에
    ride: () => '평일 / 휴일 전날',
    // 휴일 전날 밤 최저~최고, 평일 밤 값도 같이(자료 nights)
    // 다른 카드처럼 '평일 / 휴일 전날' 순서로 두 값
    crowd: (it) => ((it.nights || []).some((x) => x.nt === 'wd') ? '평일 / 휴일 전날, 최저~최고' : '휴일 전날, 최저~최고'),
    // 재배분 탭의 0.32는 금, 토 밤만 센 값(console.json model.CV): 이 값은 기록 밤 9개(자료 detail)라 밤 수를 붙임.
    // 중앙값만으로는 목표를 넘는 노선이 가려져 그 수를 붙임(자료 routes)
    cv: (it) => {
      const nn = (/기록 밤 (\d+)개/.exec(it.detail || '') || [])[1], lim = parseFloat(it.target), rs = Array.isArray(it.routes) ? it.routes : [];
      const over = Number.isFinite(lim) ? rs.filter((r) => r.cv > lim).length : 0;
      return `중앙값${over ? `, 목표 초과 노선 ${over}개` : ''}`;
    },
    // 기록 밤 수(자료 detail '기록 밤 10개(평일 8, 휴일 전날 2)')를 밤 이름에
    night_pop: (it) => `평일 / 휴일 전날, ${(String(it.detail || '').split('.')[0].split(', ')).length}곳 합`,
  };
  // 목표 글: 자료 target은 그대로 두고 화면 말만
  // ride 목표는 아래 시범 효과 표(노선 전 구간)로 판정
  const GOAL = { cv: (it) => String(it.target).replace(/\s*유지$/, ''), ride: () => '효과 +10%', users: (it) => String(it.target), night_pop: () => '' };
  // 생활인구는 추정값이라 만 명 단위로: '31,231, 34,014' → '약 3.1만 / 3.4만'
  const manP = (s) => '약 ' + String(s).split(', ').map((x) => fmt(Number(x.replace(/,/g, '')) / 10000, 1) + '만').join(' / ');
  // 20분 초과 대기: 현행과 목표(증편 +40시간/밤)를 '개선안 비교' 탭과 같은 값(console_plans.json)으로, 없으면 자료 글 그대로
  function wait20Plans() {
    // 개선안 비교 표의 '환승 후 20분 초과'(console_plan_xfer.json xfer_p20)와 같은 값, 같은 셈: 별도 시뮬레이션 줄은 그 밤 묶음 현행 대비 차이를 표 현행에 더함(console_plans.js shownV)
    const pw = (nt, id) => {
      const x = XF && XF[nt], c = PL && PL.compare && PL.compare[nt], r = c && Array.isArray(c.rows) ? c.rows.find((y) => y.id === id) : null;
      const v = x && x.rows && x.rows[id], b0 = x && x.rows && x.rows.base;
      if (!v || !b0 || !Number.isFinite(v.xfer_p20) || !Number.isFinite(b0.xfer_p20)) return null;
      const g = r && r.g, bg = (g === 'cc1' || g === 'goal') && x.base ? x.base[g] : null;
      return (bg ? b0.xfer_p20 + (v.xfer_p20 - bg.xfer_p20) : v.xfer_p20) * 100;
    };
    const v = [pw('wd', 'base'), pw('he', 'base'), pw('wd', 'cc40'), pw('he', 'cc40')], h = [pw('wd', 'hold'), pw('he', 'hold')];
    if (!v.every((x) => x != null)) return null;
    // 판정은 보이는 값끼리(지금 > 목표면 미달)
    const r1 = (x) => Math.round(x * 10) / 10, miss = r1(v[0]) > r1(v[2]) || r1(v[1]) > r1(v[3]);
    // 목표는 증편안을 넣은 예측값임을 밝힘
    // 예측: 추천안(증차 없음)과 증편 +40시간 안(목표를 정한 안)의 정밀 평가 값: 판정은 +40시간 예측이 목표 이하인지(개선안 비교 탭과 같은 값)
    const pred = [h.every((x) => x != null) ? `추천안 ${fmt(h[0], 1)} / ${fmt(h[1], 1)}%` : '', `증편 +40시간 ${fmt(v[2], 1)} / ${fmt(v[3], 1)}%`].filter(Boolean);
    return { now: `${fmt(v[0], 1)} / ${fmt(v[1], 1)}`, goal: `${fmt(v[2], 1)} / ${fmt(v[3], 1)}%`, tail: miss ? '(증편 +40시간 시)' : '', pred, st: miss ? STAT.pred : STAT.in };   // '달성 예상'은 증편을 넣을 때. 목표가 +40시간 예측값이라 그 예측은 목표에 닿음: 현행이 이미 목표 이하면 '달성'
  }
  function renderMetrics() {
    if (!M) { load().then(() => { if (S.tab === 'metrics') render(); }, (e) => failBox('#metricsBody', e)); return; }
    if (!DS.built) buildMetrics();
    drawPilotMap();
    const w20 = wait20Plans();
    $('#mInd').innerHTML = M.indicators.map((it) => {
      const num = /\d$/.test(it.now);
      const pl = it.id === 'wait20' ? w20 : null, st = pl ? pl.st : STAT[it.status] || ['', 'lt'];
      // 20분 초과 대기는 현행 값임을 밝힘
      const sub = pl ? '현행, 평일 / 휴일 전날' : SUB[it.id] ? SUB[it.id](it) : '';
      const now = pl ? pl.now : it.id === 'crowd' ? crowdNow(it) : it.id === 'night_pop' ? manP(it.now) : it.id === 'ride' ? it.now.replace(', ', ' / ') : it.now;
      const tip = it.id === 'night_pop' ? String(it.detail || '').split('.')[0].split(', ').map((x) => x.replace(/\s*·\s*/g, '~')).join(', ') : '';   // 한 곳 안의 '·'는 '~', 다섯 곳 이름(자료 detail)은 말풍선에
      const goal = pl ? pl.goal : GOAL[it.id] ? GOAL[it.id](it) : String(it.target).replace('운행 +', '증편 +');
      // 줄: 이름, 지금 값(아래 기준), 목표, 상태
      return `<li class="${it.ref ? 'ref' : ''}"><div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;padding:11px 6px"><span class="t"><b>${esc(IND_NAME[it.id] || it.name)}</b></span>`
        + `<span class="n"><span class="v">${esc(now)}${num && it.unit ? `<small>${esc(it.unit)}</small>` : ''}</span>${sub ? `<span class="vs"${tip ? ` title="${esc(tip)}"` : ''}>${esc(sub)}${srx(it, tip)}</span>` : ''}${pl && pl.pred ? pl.pred.map((p) => `<span class="goal">예측 ${esc(p)}</span>`).join('') : ''}${goal ? `<span class="goal">목표 ${esc(goal)}${pl ? `<span style="white-space:nowrap">${esc(pl.tail)}</span>` : ''}</span>` : ''}`
        + `<span class="st ${st[1]}">${esc(it.ref ? '참고' : st[0])}</span></span></div></li>`;
    }).join('');
    if (DS.text == null) emptyDid(); else drawDid();
  }
  function drawPilotMap() {
    // 대조 노선은 바탕 지도와 구별되게 진하게, '제외'를 켜면 뺀 노선은 흐리게
    const pr = new Set(M.pilot.routes), sp = new Set(DS.dropSpill ? M.pilot.spill || [] : []);
    let nCtl = 0;
    for (const r of C.routes) {
      if (!r.shape || !r.shape.length) continue;
      const on = pr.has(r.id), off = sp.has(r.id);
      if (!on && !off) nCtl++;
      L.polyline(r.shape.map(ll), on ? { pane: 'lines', color: '#165cc9', weight: 4, opacity: 0.95 } : { pane: 'lines', color: '#5d6b80', weight: 2, opacity: off ? 0.2 : 0.85, dashArray: '5 4' })
        .bindTooltip(`${esc(r.id)}, ${on ? '시범 노선' : off ? '대조 노선(제외)' : '대조 노선'}`, { sticky: true, className: 'lbltip' }).addTo(G);
    }
    const dn = new Set(M.pilot.dongs);
    for (const d of C.dongs) {
      const nm = String(d.n).split(' ').pop();
      if (!dn.has(nm)) continue;
      L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { pane: 'dong', weight: 1.2, color: '#165cc9', opacity: 0.8, fillColor: '#165cc9', fillOpacity: 0.1 })
        .bindTooltip(`${esc(d.n)}, 시범 지역`, { sticky: true, className: 'lbltip' }).addTo(G);
    }
    const seen = new Set(), st = [];
    for (const g of C.gap || []) {
      if (!M.pilot.stations.includes(g.name) || seen.has(g.name)) continue;
      seen.add(g.name); st.push(g);
    }
    // 시범 역(남태령, 복정, pilot.stops)과 첫차 공백 우려 역(나머지: 위 '첫차 공백' 지표 범위 위쪽 4곳, 자료 detail)을 다른 색으로
    const stopSet = new Set(M.pilot.stops || []), PSC = '#ffd34e', GSC = '#d64262';
    for (const g of st) {
      // 바로 오른쪽에 다른 역이 있으면 이름을 왼쪽에
      const left = st.some((h) => h !== g && h.x > g.x && h.x - g.x < 0.03 && Math.abs(h.y - g.y) < 0.01);
      L.circleMarker([g.y, g.x], { pane: 'lines', radius: 6, color: '#ffffff', weight: 2, fillColor: stopSet.has(g.name) ? PSC : GSC, fillOpacity: 1 })
        .bindTooltip(esc(g.name), { permanent: true, direction: left ? 'left' : 'right', offset: [left ? -6 : 6, 0], className: 'lbltip' }).addTo(G);
    }
    const dot = (c) => `<span class="sw" style="background:${c};height:9px;width:9px;border-radius:50%"></span>`;
    legendMine(`<b>시범 운영</b><br><span class="sw" style="background:#165cc9"></span>시범 노선(계획) ${esc(M.pilot.routes.join(', '))}<br>`
      + `<span class="sw" style="background:repeating-linear-gradient(90deg,#5d6b80 0 5px,transparent 5px 9px)"></span>대조 노선(계획) ${fmt(nCtl)}개<br><span class="sw" style="background:rgba(22,92,201,.18);height:9px"></span>시범 지역<br>`
      + `${dot(PSC)}첫차 연계 시범 역<br>${dot(GSC)}30분 이상 비는 역`);   // 무엇의 시범인지 밝힘, 이름은 위 첫 지표와 같게
  }
  function drawDid() {
    if (!DS.built || S.tab !== 'metrics') return;
    if (DS.text == null) return emptyDid();   // 자료 없이 시행일, 보기, 제외를 바꿔도 안내 그대로
    ['#mDidTbl', '#mDidMean'].forEach((s) => { $(s).hidden = false; }); demoBtn(); didCtl(true);
    const src = $('#mDidSrc'), tb = $('#mDidTbl tbody'), mt = $('#mDidMean tbody'), note = $('#mDidNote'), ch = $('#mDidChart');
    const P = parseRows(DS.text || '');
    // 셀 수 없으면 빈 표 머리를 남기지 않음
    const clear = (msg) => { src.innerHTML = msg; tb.innerHTML = ''; mt.innerHTML = ''; ch.innerHTML = ''; note.textContent = ''; ['#mDidTbl', '#mDidMean'].forEach((s) => { $(s).hidden = true; }); };
    const mdd = (s) => s.slice(5).replace('-', '/');
    if (P.error) return clear(`<span class="err">${esc(DS.name)}: ${esc(P.error)}</span>`);
    const row = $('#mDidMetricRow'), sel = $('#mDidMetric');
    row.hidden = P.metrics.length < 2;
    if (P.metrics.length >= 2) {
      if (DS.metric == null || !P.metrics.includes(DS.metric)) DS.metric = P.metrics[0];
      sel.innerHTML = P.metrics.map((m) => `<option value="${esc(m)}"${m === DS.metric ? ' selected' : ''}>${esc(m || '(이름 없음)')}</option>`).join('');
    }
    // '시기' 열이 있으면 시행일 칸은 쓰이지 않음: 잠그고 그렇다고 밝힘
    const byCol = P.rows.length > 0 && P.rows.every((r) => r.period), someCol = P.hasPeriod;
    $('#mDidStart').disabled = byCol; $('#mDidStart').title = byCol ? "자료의 '시기' 열 사용" : '';
    // 시행일 칸은 자료 기간 안에서만
    const nAll = P.rows.map((r) => r.night).filter((x) => /^\d{4}-\d{2}-\d{2}$/.test(x)).sort(), d0 = nAll[0] || '', d1 = nAll[nAll.length - 1] || '';
    $('#mDidStart').min = d0; $('#mDidStart').max = d1;
    if (!byCol && DS.start && d0 && (DS.start < d0 || DS.start > d1)) return clear(`${DS.demo ? '<span class="st pl">가상 자료</span> ' : ''}<span class="err">시행일이 자료 기간(${esc(d0)}~${esc(d1)}) 밖</span>`);
    const R = didEval(P.rows, { start: normDate(DS.start), scale: DS.scale, metric: P.metrics.length >= 2 ? DS.metric : undefined, drop: DS.dropSpill ? M.pilot.spill : [] });
    const tag = DS.demo ? '<span class="st pl">가상 자료</span> ' : '';
    if (R.error) return clear(`${tag}<span class="err">${esc(DS.demo ? (DS.start ? '시행일 형식 오류' : '시행일을 넣어 주세요') : someCol ? "'시기' 칸이 빈 행이 있습니다: 전, 후를 채우거나 시행일을 넣어 주세요" : R.error)}</span>`);
    // 가상 자료는 파일 이름, 행 수 대신 무엇을 넣었는지만. 늘린 날은 자료의 시행일(시행일 칸을 바꿔도 자료는 그대로)
    // 위 카드(시범 지역 정류소 승차)와 다른 지표임을 밝힘
    // 뺀 행은 칸과 고칠 법으로, 셈한 노선을 밝힘, 시기 열로 나눴으면 '후'가 시작한 밤
    // 괄호 안에 덧붙임(괄호가 두 번 붙지 않게)
    const addIn = (s, x) => (!x ? s : s.endsWith(')') ? `${s.slice(0, -1)}, ${x})` : `${s}(${x})`);
    const HOW = { 칸수: '칸이 머리글보다 많은 행 n개(숫자 속 쉼표는 따옴표로)', 날짜: '날짜 칸 n행(2027-03-04 꼴로)', 구분: '구분 칸 n행(시범, 대조)', 값: '값 칸 n행(빈칸, 숫자 아님)', 시기: '시기 칸 n행(전, 후)', 중복: '중복 n행', 음수: '음수 n행' };
    const whyTxt = Object.entries(P.why || {}).filter(([, n]) => n).map(([k, n]) => addIn(HOW[k].replace('n', fmt(n)), [P.whyAt && P.whyAt[k] ? `파일 ${fmt(P.whyAt[k])}행부터` : '', k === '중복' && P.dupDiff ? `그중 값이 다른 행 ${fmt(P.dupDiff)}개, 첫 행 값으로 셈` : ''].filter(Boolean).join(', '))).join(', ');
    const used = P.rows.filter((r) => r.metric === R.metric && !(DS.dropSpill && (M.pilot.spill || []).includes(r.unit)));
    // 자료에 해당 대조 노선이 없으면 '제외' 상자를 흐리게(눌러도 바뀌지 않음)
    const hasSp = P.rows.some((r) => r.metric === R.metric && r.group === 'C' && (M.pilot.spill || []).includes(r.unit)), spB = $('#mDidSpill');
    if (spB && !hasSp && spB.checked) { spB.checked = false; DS.dropSpill = false; G.clearLayers(); drawPilotMap(); }   // 켠 채 남지 않게
    if (spB) { spB.disabled = !hasSp; spB.closest('label').classList.toggle('off', !hasSp); spB.closest('label').title = hasSp ? '' : '이 자료에 해당 노선 없음'; }
    const noG = ['T', 'C'].filter((g) => !used.some((r) => r.group === g));   // 원인을 바로
    if (noG.length) return clear(`<b>${esc(DS.name)}</b>: <span class="err">${P.skip ? `읽지 못한 행: ${whyTxt}` : `${noG.map((g) => (g === 'T' ? '시범' : '대조')).join(', ')} 노선 줄이 없습니다(구분 칸: 시범, 대조)`}</span>`);
    const uL = (g) => { const u = [...new Set(used.filter((r) => r.group === g).map((r) => r.unit))].sort(); return u.length > 3 ? `${u.length}개` : u.join(', ') || '없음'; };
    let post1 = null, perOut = [];
    if (byCol) {
      const pn = new Map(); for (const r of used) if (!pn.has(r.night)) pn.set(r.night, r.period);
      const ns = [...pn.keys()].sort(), isP = ns.map((n) => pn.get(n) === 'post');
      let best = 0, bc = Infinity, c = isP.filter((x) => !x).length;   // k = 0: 모두 '후'로 볼 때 어긋난 수 = '전' 수
      for (let k = 0; k <= ns.length; k++) { if (c < bc) { bc = c; best = k; } if (k < ns.length) c += isP[k] ? 1 : -1; }
      post1 = ns[best] || null; perOut = ns.filter((n, i) => (i < best) === isP[i]);
    }
    R.start0 = post1;
    $('#mDidStart').value = byCol ? post1 || '' : DS.start || '';
    // 받은 양식을 그대로 열면 예시 값임을 알림
    const isTpl = !DS.demo && TPL_EX != null && P.rows.length === TPL_EX.length * 2 && P.rows.every((r) => TPL_EX.some((x) => x[0] === r.night && (x[3] === r.value || x[4] === r.value)));
    const tplTag = isTpl ? '<span class="st pl">양식 예시 값</span> ' : '';
    src.innerHTML = DS.demo ? `${tag}${mdd(M.did_demo.start)}부터 시범 노선 +${fmt((M.did_demo.x - 1) * 100)}%, 시범 ${esc(uL('T'))} 및 대조 ${esc(uL('C'))}, ${fmt(R.series.length)}밤`
      : `${tplTag}<b>${esc(DS.name)}</b>, ${fmt(R.series.length)}밤, 시범 ${esc(uL('T'))} 및 대조 ${esc(uL('C'))}${post1 ? `, 시행 후 ${mdd(post1)}부터(자료 '시기' 열)` : ''}`;
    const bothOk = ['wd', 'he'].every((k) => R.by[k] && 'est' in R.by[k]);
    const failNt = ['wd', 'he'].filter((k) => R.by[k] && !('est' in R.by[k]) && R.by[k].n_pre + R.by[k].n_post > 0);
    const isLog = R.scale === 'log', NM = { wd: '평일', he: '휴일 전날', all: `전체${bothOk ? `<br><small style="white-space:nowrap">${W_NT.wd}:${W_NT.he} 가중</small>` : ''}` };   // 전체는 한 주 밤 수로 가중
    // 차이(값) 보기는 값 옆에 시행 전 시범 노선 평균 대비 %(목표 '+10%'와 견주게), 괄호 뜻은 머리에
    const pU = /비율|률|%/.test(R.metric || '') ? '%p' : '';   // % 지표의 차이는 %p
    const cell = (v) => (isLog ? `${sgn(v.pct, 1)}%` : `${sgn(v.est, 1)}${pU} <small>(${sgn(v.pct, 1)}%)</small>`);
    const span = R.series.length ? `(자료 기간 ${R.series[0].night}~${R.series[R.series.length - 1].night})` : '';   // 연도까지
    // 목표 +10%와 견줄 값은 차이 보기의 괄호
    // 단위는 지표 이름 끝 괄호에서(양식 '노선 승차(01~04시 명/밤)'), 없으면 그렇다고. 괄호 %는 카드 3 목표와 견줄 값
    const um = /(명\/밤|회\/밤|명|회|건|분|원|%)\)\s*$/.exec(R.metric || ''), uTxt = DS.demo ? '명/밤' : um ? um[1] : '단위 없음';
    $('#mDidH0').innerHTML = '구분';
    $('#mDidEffU').innerHTML = isLog ? '시범 ÷ 대조 비율 변화, %' : `${esc(pU && uTxt === '%' ? '%p' : uTxt)}, 노선 1개당`;
    R.unitTxt = uTxt === '단위 없음' ? '' : pU && uTxt === '%' ? '%p' : uTxt;
    const noCI = new Set(['wd', 'he'].filter((k) => R.by[k] && 'est' in R.by[k] && Math.min(R.by[k].n_pre, R.by[k].n_post) < 4));
    if (noCI.size) noCI.add('all');
    const trK = new Set(['wd', 'he'].filter((k) => R.by[k] && R.by[k].trend != null && Math.abs(R.by[k].trend) > 2 * R.by[k].trend_se));
    const rng = (a, b, pctMode) => (pctMode ? `${sgn(a, 1)} ~ ${sgn(b, 1)}%` : `${sgn(a, 1)} ~ ${sgn(b, 1)}`);
    tb.innerHTML = ['wd', 'he', 'all'].map((k) => {
      const v = R.by[k];
      if (!v || (k === 'all' && !bothOk && !failNt.length)) return '';
      if (k === 'all' && failNt.length) return `<tr class="sum"><td>${NM.all}</td><td colspan="2" class="err">${failNt.map((x) => NM[x]).join(', ')}을 셀 수 없어 내지 않음</td><td></td></tr>`;
      if (!('est' in v)) return `<tr><td>${NM[k]}</td><td colspan="2" class="err">${esc(v.error)}${esc(span)}</td><td>${fmt(v.n_pre)}, ${fmt(v.n_post)}</td></tr>`;
      const ci = noCI.has(k) ? '-' : isLog ? rng(v.pct_ci[0], v.pct_ci[1], true) : rng(v.ci[0], v.ci[1]) + pU;
      const cl = isLog ? v.pct_ci : v.ci, wk = noCI.has(k) || !cl || (cl[0] <= 0 && cl[1] >= 0) || trK.has(k) || (k === 'all' && trK.size > 0);
      return `<tr class="${k === 'all' ? 'sum' : ''}${wk ? ' weak' : ''}"${wk ? ' title="신뢰구간이 0을 포함하거나 없음, 또는 시행 전 추세 주의: 판정에 쓰지 않음"' : ''}><td>${NM[k]}</td><td><b>${cell(v)}</b></td><td>${ci}</td><td>${fmt(v.n_pre)}, ${fmt(v.n_post)}</td></tr>`;
    }).join('');
    // 가상 자료의 지표는 노선 전체 승차: 위 '시범 구간 정류소 승차'와 범위가 다름을 이름에
    $('#mDidUnit').textContent = R.metric ? `${DS.demo ? '전 구간 ' : ''}${R.metric}${DS.demo ? ', 명/밤' : ''}` : '';
    mt.innerHTML = ['wd', 'he'].map((k) => {
      const v = R.by[k];
      return v && 'est' in v ? `<tr><td>${NM[k]}</td><td>${fmt(v.T_pre, 1)}</td><td>${fmt(v.T_post, 1)}</td><td>${fmt(v.C_pre, 1)}</td><td>${fmt(v.C_post, 1)}</td></tr>` : '';
    }).join('');
    // 전체(5:2) 줄: 괄호 %의 분모(가중한 시행 전 시범 평균)가 보이게
    if (bothOk && !isLog) {
      const wm = (f) => (W_NT.wd * R.by.wd[f] + W_NT.he * R.by.he[f]) / (W_NT.wd + W_NT.he);
      mt.innerHTML += `<tr class="sum"><td>${NM.all}</td><td>${fmt(wm('T_pre'), 1)}</td><td>${fmt(wm('T_post'), 1)}</td><td>${fmt(wm('C_pre'), 1)}</td><td>${fmt(wm('C_post'), 1)}</td></tr>`;
    }
    $('#mDidMean').hidden = !mt.innerHTML;
    // 시행 전 추세는 두 집단 차이가 뚜렷이 벌어질 때(표준오차 2배 넘음)만 주의로 보임
    const tr = ['wd', 'he'].filter((k) => R.by[k] && R.by[k].trend != null && Math.abs(R.by[k].trend) > 2 * R.by[k].trend_se).map((k) => {
      const v = R.by[k], u = isLog ? 100 : 1;
      const up = (v.trend > 0) === ((isLog ? v.pct : v.est) > 0);
      return `${NM[k]} 주당 ${sgn(v.trend * u, isLog ? 2 : 1)}${isLog ? '%p' : R.unitTxt}: 효과가 ${up ? '부풀었을' : '줄었을'} 수 있음`;
    });
    // 가상 자료를 변화율로 보면 넣은 10%보다 크게 나옴(시행 전부터 시범 ÷ 대조 비율이 오름): 차이 보기 값과 견주지 않게 알림
    let dn = '';
    if (DS.demo && isLog && R.by.all) {
      const RL = didEval(P.rows, { start: normDate(DS.start), scale: 'level', metric: P.metrics.length >= 2 ? DS.metric : undefined, drop: DS.dropSpill ? M.pilot.spill : [] });
      if (RL.by && RL.by.all && Number.isFinite(RL.by.all.pct)) dn = '주의: 비율 %는 차이 %와 견주지 않음';
    }
    // 방향은 부호로(줄어도 '벌어짐'이라 하지 않게), 밤이 적으면 신뢰구간은 참고용
    const odd = [];
    for (const k of ['wd', 'he']) for (const pp of ['pre', 'post']) {
      const xs = R.series.filter((x) => x.nt === k && x.period === pp), md = (a) => { const s = [...a].sort((p, q) => p - q), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
      if (xs.length < 6) continue;
      const m0 = md(xs.map((x) => x.d)), mad = md(xs.map((x) => Math.abs(x.d - m0)));
      if (mad > 0) for (const x of xs) if (Math.abs(x.d - m0) > 5 * 1.4826 * mad) odd.push(x.night);
    }
    odd.sort();
    const few = ['wd', 'he'].filter((k) => R.by[k] && 'est' in R.by[k] && Math.min(R.by[k].n_pre, R.by[k].n_post) < 8);
    // 노선이 빠진 밤이 있으면 밤마다 노선 구성이 달라 효과가 틀릴 수 있음
    const sN = new Set(R.series.map((x) => x.night)), cnt = new Map();
    for (const r of used) if (sN.has(r.night)) { if (!cnt.has(r.unit)) cnt.set(r.unit, new Set()); cnt.get(r.unit).add(r.night); }
    const gapU = [...cnt].filter(([, ns]) => ns.size < sN.size).map(([u, ns]) => `${u} ${fmt(sN.size - ns.size)}밤`);
    // 밤유형 칸이 날짜(시작일 기준)와 다른 밤
    // 근거: 다음 날이 공휴일이면 그 이름, 아니면 요일
    const nxDay = (n) => { const d = new Date(dayMs(n) + 86400000), k = d.toISOString().slice(0, 10); return HOLN[k] ? `${HOLN[k]}` : '일월화수목금토'[d.getUTCDay()] + '요일'; };
    const ntBad = [...new Set(used.filter((r) => r.nt && r.nt !== nightType(r.night, HOL)).map((r) => r.night))].sort();
    const gOf = new Map(); for (const r of used) { if (!gOf.has(r.unit)) gOf.set(r.unit, new Set()); gOf.get(r.unit).add(r.group); }
    const both = [...gOf].filter(([, g]) => g.size > 1).map(([u]) => u).sort();
    const planT = new Set(M.pilot.routes || []), offPlan = [...gOf].filter(([u, g]) => planT.has(u) && g.has('C') && !g.has('T')).map(([u]) => u).sort();
    const prePost = perOut;
    // 같은 밤에 밤유형, 시기가 다른 행: 밤마다 몇 행이 어떤 값인지, 첫 행 값으로 셈(did_eval.py와 같음)
    // 계획 시범 노선이 이 지표 줄에 없으면(지표 이름이 조금 다르면 빠짐)
    const planMiss = isTpl || DS.demo ? [] : (M.pilot.routes || []).filter((u) => !offPlan.includes(u) && !used.some((r) => r.unit === u && r.group === 'T'));
    const otherM = [...new Set(P.rows.filter((r) => planMiss.includes(r.unit) && r.metric !== R.metric).map((r) => r.metric))];
    const NTN = { wd: '평일', he: '휴일 전날' }, PPN = { pre: '전', post: '후' }, byN = new Map();
    for (const r of used) { if (!byN.has(r.night)) byN.set(r.night, []); byN.get(r.night).push(r); }
    const mixed = [];
    for (const [n, rs] of [...byN].sort()) {
      const nOf = (r) => NTN[r.nt || nightType(r.night, HOL)], pOf = (r) => PPN[r.period] || '';
      const dN = new Set(rs.map(nOf)).size > 1, dP = new Set(rs.map(pOf)).size > 1;
      if (!dN && !dP) continue;
      const f = (r) => [dN ? nOf(r) : '', dP ? `시기 ${pOf(r)}` : ''].filter(Boolean).join(' '), c = new Map();
      for (const r of rs) c.set(f(r), (c.get(f(r)) || 0) + 1);
      mixed.push(`${n}: ${[...c].map(([k, v]) => `${k} ${v}행`).join(' / ')}, 첫 행 값(${f(rs[0])})으로 셈`);
    }
    $('#mDidTbl').classList.toggle('dimres', both.length > 0);
    const lines = [both.length ? `<b>주의: 시범과 대조 둘 다에 있는 노선(${esc(both.join(', '))}): 구분 칸을 확인하세요(효과 표 흐림)</b>` : '',
      offPlan.length ? `주의: 계획의 시범 노선이 대조로 적힘(${esc(offPlan.join(', '))})` : '',
      prePost.length ? `주의: 시기가 앞뒤 밤과 다른 밤 ${fmt(prePost.length)}개(예: ${prePost[0]} '${PPN[used.find((r) => r.night === prePost[0]).period]}'): 칸에 적힌 값으로 셈` : '',
      planMiss.length ? `참고: 계획 시범 노선 중 이 지표에 없는 노선(${esc(planMiss.join(', '))})${otherM.length ? `: 다른 지표 이름으로 적힘(${esc(otherM.join(', '))})` : ''}` : '',
      P.skip ? `주의: 읽지 않고 뺀 행: ${whyTxt}` : '', R.drop ? `주의: 뺀 밤 ${fmt(R.drop)}개(시범 또는 대조 노선 값 없음)` : '',
      mixed.length ? `주의: 같은 밤에 값이 다른 행(${esc(mixed.slice(0, 2).join('; '))})${mixed.length > 2 ? ` 외 ${mixed.length - 2}밤` : ''}` : '',
      dn, tr.length ? `주의: 시행 전에도 차이가 주마다 변함(${tr.join('; ')})` : '',
      odd.length ? `주의: 이상치 밤 ${fmt(odd.length)}개(예: ${odd[0]})` : '',
      noCI.size ? `주의: ${['wd', 'he'].filter((k) => noCI.has(k)).map((k) => NM[k]).join(', ')}은 시행 전 또는 후가 4밤 미만이라 신뢰구간을 내지 않음` : '',
      few.filter((k) => !noCI.has(k)).length ? `주의: ${few.filter((k) => !noCI.has(k)).map((k) => NM[k]).join(', ')}은 시행 전 또는 후가 8밤 미만이라 신뢰구간은 참고용` : '',
      gapU.length ? `주의: 값이 빠진 밤이 있는 노선(${esc(gapU.join(', '))}): 밤마다 노선 구성이 달라 효과가 틀릴 수 있음(값을 채우거나 그 노선을 빼고 다시 여세요)` : '',
      ntBad.length ? `주의: 밤유형 칸이 날짜와 맞지 않는 밤 ${fmt(ntBad.length)}개(예: ${ntBad[0]}, 다음 날 ${esc(nxDay(ntBad[0]))}): 칸에 적힌 값으로 셈(밤 날짜는 시작일 기준)` : ''].filter(Boolean);
    note.innerHTML = lines.join('<br>');
    const nW = lines.filter((l) => l.includes('주의')).length;   // '참고' 줄은 세지 않음
    ch.innerHTML = didChart(R);
  }
  function didChart(R) {
    const S2 = R.series; if (!S2.length) return '';
    // 변화율 보기는 시범 ÷ 대조 비율(배)을 그림: 효과는 두 점선의 차이가 아니라 비율의 변화
    const isLog = R.scale === 'log', val = (x) => (isLog ? Math.exp(x.d) : x.d);
    const W = 420, H = 196, ml = 44, mr = 8, mt = 18, mb = 30;
    const t0 = dayMs(S2[0].night), t1 = dayMs(S2[S2.length - 1].night), sx = (n) => ml + (W - ml - mr) * (t1 > t0 ? (dayMs(n) - t0) / (t1 - t0) : 0.5);
    let lo = Math.min(...S2.map(val)), hi = Math.max(...S2.map(val));
    if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
    const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
    const sy = (v) => mt + (H - mt - mb) * (1 - (v - lo) / (hi - lo));
    const COL = { wd: '#3169b6', he: '#cf7008' };
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="밤별 시범 노선과 대조 노선의 ${isLog ? '비율' : '차이'}(값은 아래 노선 1개 평균 표)" aria-describedby="mDidMean"><g class="ax">`;
    // 눈금: 1, 2, 2.5, 5 × 10^k 가운데 칸이 3~6개 되는 간격, 그 배수에만(30, 62, 94처럼 어중간한 값을 쓰지 않음)
    const raw = (hi - lo) / 4, p10 = Math.pow(10, Math.floor(Math.log10(raw))), stp = [1, 2, 2.5, 5, 10].map((m) => m * p10).find((s) => s >= raw) || 10 * p10;
    let tdp = 0; while (tdp < 3 && Math.abs(Math.round(stp * 10 ** tdp) - stp * 10 ** tdp) > 1e-6) tdp++;   // 간격에 필요한 소수 자리
    for (let v = Math.ceil(lo / stp) * stp; v <= hi + 1e-9; v += stp) svg += `<line x1="${ml}" x2="${W - mr}" y1="${sy(v)}" y2="${sy(v)}"/><text x="${ml - 4}" y="${sy(v) + 4}" text-anchor="end">${fmt(Math.abs(v) < 1e-9 ? 0 : v, tdp)}</text>`;
    svg += `<text x="${ml}" y="${mt - 4}">${isLog ? '시범 노선 ÷ 대조 노선(배)' : `시범 − 대조 노선(${R.unitTxt ? R.unitTxt + ', ' : ''}노선 1개당)`}</text>`;
    const md = (s) => s.slice(5).replace('-', '/');
    svg += `<text x="${ml}" y="${H - 8}">${md(S2[0].night)}</text><text x="${W - mr}" y="${H - 8}" text-anchor="end">${md(S2[S2.length - 1].night)}</text></g>`;
    // '시기' 칸으로 나뉜 자료면 시행일 칸 대신 첫 '뒤' 밤에 선을 그음
    const pre = S2.filter((x) => x.period === 'pre'), post = S2.filter((x) => x.period === 'post');
    const st = R.start0 || (R.start && (!pre.length || pre[pre.length - 1].night < R.start) && (!post.length || post[0].night >= R.start) ? R.start : (post[0] || {}).night);
    if (st) {
      const x = sx(st), rt = x > W * 0.7;
      svg += `<line class="go" x1="${x}" x2="${x}" y1="${mt}" y2="${H - mb}"/><text class="gol" x="${rt ? x - 3 : x + 3}" y="${H - mb + 12}"${rt ? ' text-anchor="end"' : ''}>시행 ${md(st)}</text>`;
    }
    for (const nt of ['wd', 'he']) {
      for (const per of ['pre', 'post']) {
        const xs = S2.filter((x) => x.nt === nt && x.period === per);
        if (xs.length < 2) continue;
        const mv = isLog ? Math.exp(mean(xs.map((x) => x.d))) : mean(xs.map((x) => x.d));
        svg += `<line x1="${sx(xs[0].night)}" x2="${sx(xs[xs.length - 1].night)}" y1="${sy(mv)}" y2="${sy(mv)}" stroke="${COL[nt]}" stroke-width="1.5" stroke-dasharray="5 3"/>`;
      }
      for (const x of S2.filter((y) => y.nt === nt)) svg += `<circle cx="${sx(x.night)}" cy="${sy(val(x))}" r="${nt === 'he' ? 3.2 : 2.4}" fill="${COL[nt]}"><title>${x.night} ${nt === 'he' ? '휴일 전날' : '평일'}, ${isLog ? `${fmt(val(x), 2)}배` : fmt(val(x), 1)}</title></circle>`;
    }
    return svg + '</svg>' + `<div class="lg"><span class="sw" style="background:${COL.wd}"></span>평일 <span class="sw" style="background:${COL.he}"></span>휴일 전날, 점선 = 전과 후 각각의 평균</div>`;
  }

  // ---------------- 서버(있을 때만, 머리 주석) ----------------
  // 콘솔은 js/anonlog.js를 부르지 않으므로 같은 셈의 OwlApi.caps()를 둠(먼저 읽힌 console_layers.js가 이미 뒀으면 그것을 씀, 한 번만 물음)
  if (!window.OwlApi) {
    let p = null;
    window.OwlApi = {
      caps() {
        if (p) return p;
        if (!/^https?:$/.test(location.protocol) || window.Capacitor) return (p = Promise.resolve(new Set()));
        p = fetch('data/api.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null))
          .then((j) => new Set(j && Array.isArray(j.api) ? j.api.map(String) : []))
          .catch(() => new Set());
        return p;
      },
    };
  }
  const SRV = { caps: new Set(), failAt: 0, err: '' };
  const SRV_RETRY_MS = 30000, SRV_WAIT_MS = 4000;
  window.OwlApi.caps().then((c) => {
    SRV.caps = c instanceof Set ? c : new Set();
    if (SRV.caps.has('scenario') && !window.OLB_SCENARIO_URL) window.OLB_SCENARIO_URL = '/api/scenario';
    if (!CS.built) return;                 // 현장 조건 탭을 아직 안 열었으면 열 때 반영
    runRow();
    if (S.tab === 'cond') drawCond();
  }).catch(() => {});

  // ---------------- 현장 조건(evalScenario) ----------------
  function lin(xs, ys, x) {
    let i = x <= xs[1] ? 0 : xs.length - 2;
    for (let k = 0; k < xs.length - 1; k++) if (xs[k] <= x && x <= xs[k + 1]) { i = k; break; }
    return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / (xs[i + 1] - xs[i]);
  }
  const at = (Gd, s, c, K) => lin(K.C, [0, 1, 2].map((j) => lin(K.S, [Gd[0][j], Gd[1][j], Gd[2][j]], s)), c);
  const clamp = (x, a, b) => Math.min(b, Math.max(a, Number.isFinite(+x) ? +x : a));
  const near = (x, xs) => xs.some((v) => Math.abs(v - x) < 1e-9);
  function fareAt(kind, a) {
    if (!FA || !FA.curve) return null;
    const pts = FA.curve.filter((r) => r.kind === kind).sort((x, y) => x.level - y.level);
    if (!pts.length) return null;
    const cp = pts[0].level > 0 ? [{ level: 0, cost: { lo: 0, mid: 0, hi: 0 } }].concat(pts) : pts;   // 운행비: +0시간은 0원
    const o = { cost: {}, rev: null };
    for (const k of ['lo', 'mid', 'hi']) o.cost[k] = lin(cp.map((p) => p.level), cp.map((p) => p.cost[k]), a);
    if (a >= pts[0].level && pts.length > 1) {                // 요금 수입: 자료가 있는 운행 시간부터
      o.rev = {};
      for (const k of ['lo', 'mid', 'hi']) o.rev[k] = lin(pts.map((p) => p.level), pts.map((p) => p.rev[k]), a);
    }
    return o;
  }
  const vehAt = (fam, a) => {
    const pts = FA && FA.curve ? FA.curve.filter((r) => r.kind === (fam === 'tt' ? 'tt' : 'cc')).sort((x, y) => x.level - y.level) : [];
    if (!pts.length || !(a > 0)) return null;
    const cp = pts[0].level > 0 ? [{ level: 0, veh: 0 }].concat(pts) : pts;
    return Math.round(lin(cp.map((p) => p.level), cp.map((p) => p.veh || 0), a));
  };
  const addTxt = (fam, a) => { const v = vehAt(fam, a); return `+${a}시간/밤${v ? `(약 ${v}대)` : ''}`; };
  function evalScenario(cond) {
    const K = M.cond, nt = cond && cond.nt === 'he' ? 'he' : 'wd', e = K.nt[nt];
    const s = clamp(cond.scale, 1, 1.4), c = clamp(cond.cancel, 0, 0.1), a = clamp(cond.add, 0, 160), fam = cond.plan === 'tt' ? 'tt' : 'final';
    const month = cond.month && (e.grid[cond.month] || (e.month[cond.month] && cond.month !== 'molit')) ? cond.month : 'base';
    const direct = e.grid[month], Gb = e.grid.base, mo = e.month[month], ref = e.month.molit, r = direct ? 1 : mo.r;
    const out = { cond: { nt, scale: s, cancel: c, add: a, month, plan: fam }, base: {}, plan: {} };
    for (const m of K.M) {
      const flat = direct || m === 'runs' || m === 'bus_hours', Gm = direct || Gb, sx = flat ? s : s * r;
      let b, d0;
      if (flat) { b = at(Gm.base[m], s, c, K); d0 = at(Gm[fam][m], s, c, K); }
      else {
        b = at(Gb.base[m], sx, c, K) - at(Gb.base[m], r, 0, K) + Gb.base[m][0][0] + (mo.base[m] - ref.base[m]);
        d0 = at(Gb[fam][m], sx, c, K) - at(Gb[fam][m], r, 0, K) + Gb[fam][m][0][0] + ((mo[fam][m] - mo.base[m]) - (ref[fam][m] - ref.base[m]));
      }
      // 운행 늘린 몫: 8~10월 격자에서 운행 a시간 안 − +0 안(a 사이는 꺾은선)
      // 증편 몫은 격자 안(수요 ×1.00 이상)에서만 셈: 수요가 낮은 달(r < 1)에 아래로 늘이면 만차 통과가 +93처럼 뒤집힘
      const si = Math.max(sx, K.S[0]), inc = lin(K.A, K.A.map((lv, k) => (k ? at(e.add[fam][k - 1][m], si, c, K) - at(Gb[fam][m], si, c, K) : 0)), a);
      let pv = b + d0 + inc;
      if (m === 'p_wait_gt20') { b = clamp(b, 0, 1); pv = clamp(pv, 0, 1); } else { b = Math.max(0, b); pv = Math.max(0, pv); }
      out.base[m] = b; out.plan[m] = pv;
    }
    const exact = near(s, K.S) && near(c, K.C) && near(a, K.A);
    out.kind = !direct || (a > 0 && month !== 'base') ? 'approx' : exact ? 'grid' : 'interp';
    const f = fareAt(fam === 'tt' ? 'tt' : 'cc', a);
    if (FA && FA.unit_cost && f) {
      const B = {}, Pn = {};
      for (const k of ['lo', 'mid', 'hi']) { B[k] = FA.n_vehicles * FA.unit_cost.veh_night[k]; Pn[k] = B[k] + f.cost[k]; }
      out.cost = { base: B, plan: Pn, add: f.cost, rev: f.rev };
    } else out.cost = null;
    return out;
  }
  // '현장 조건(evalScenario)' 표지부터 이 함수 이름 앞까지는 node로 따로 돌려 서버 셈과 견줄 수 있게 바깥(window 등)을 쓰는 줄을 두지 않음
  // → { R: 결과, src: 'local'(서버 주소 없음) | 'server' | 'fallback'(서버 답 실패 → 브라우저 셈) }
  async function runScenario(cond) {
    const u = window.OLB_SCENARIO_URL;
    if (!u) return { R: evalScenario(cond), src: 'local' };
    if (Date.now() - SRV.failAt < SRV_RETRY_MS) return { R: evalScenario(cond), src: 'fallback' };
    const ctl = typeof AbortController === 'function' ? new AbortController() : null, tm = ctl && setTimeout(() => ctl.abort(), SRV_WAIT_MS);
    try {
      const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cond), cache: 'no-store', credentials: 'omit', signal: ctl ? ctl.signal : undefined });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const R = await r.json();
      if (!scenOk(R)) throw new Error('답 꼴이 다름');
      SRV.failAt = 0;
      return { R, src: 'server' };
    } catch (e) {
      SRV.failAt = Date.now();
      SRV.err = e && e.name === 'AbortError' ? `${SRV_WAIT_MS / 1000}초 안에 답 없음` : String((e && e.message) || e);
      return { R: evalScenario(cond), src: 'fallback' };
    } finally { if (tm) clearTimeout(tm); }
  }
  // 서버 답이 이 화면이 그릴 수 있는 꼴인지(밤 유형과 수요 달이 이 자료에 있고 지표가 모두 수)
  function scenOk(R) {
    if (!R || typeof R !== 'object' || !R.cond || !R.base || !R.plan) return false;
    const e = M.cond.nt[R.cond.nt];
    if (!e || !(R.cond.month === 'base' || e.grid[R.cond.month] || e.month[R.cond.month])) return false;
    return M.cond.M.every((m) => Number.isFinite(R.base[m]) && Number.isFinite(R.plan[m]));
  }
  window.evalScenario = (cond) => { if (!M) throw new Error('console_metrics.json을 아직 못 읽음'); return evalScenario(cond); };

  const CS = { nt: 'wd', plan: 'final', scale: 1, cancel: 0, add: 0, month: 'base', built: false, seq: 0, monAll: false };
  function buildCond() {
    const K = M.cond;
    $('#condBody').innerHTML = `
      <div class="row"><div class="seg" id="cNt" role="group" aria-label="운행일 유형">
        <button type="button" data-v="wd" aria-pressed="true">평일</button><button type="button" data-v="he" aria-pressed="false">휴일 전날</button></div>
        <div class="seg" id="cPlan" role="group" aria-label="비교할 개선안">
        <button type="button" data-v="final" aria-pressed="true" title="거점 대기와 함께 찾은 출발 시각(증차 없음)">추천 시간표</button><button type="button" data-v="tt" aria-pressed="false" title="출발 시각만 따로 찾은 안">시간표만</button></div></div>
      <div class="sl"><label for="cScale">수요</label><input type="range" id="cScale" min="1" max="1.4" step="0.05" value="1"><output id="cScaleV" aria-live="off" for="cScale"></output></div>
      <div class="sl"><label for="cCancel">결행</label><input type="range" id="cCancel" min="0" max="10" step="1" value="0"><output id="cCancelV" for="cCancel" aria-live="off"></output></div>
      <div class="sl"><label for="cAdd">증편</label><input type="range" id="cAdd" min="0" max="160" step="10" value="0"><output id="cAddV" for="cAdd" aria-live="off"></output></div>
      <div class="row"><label class="lbl" for="cMonth">기준월</label><select id="cMonth" class="inp">${K.months.map(([k, t]) => `<option value="${esc(k)}">${esc(monthName(k))}${k === 'base' ? '(기준)' : K.direct.includes(k) ? '' : ' (추정)'}</option>`).join('')}</select>
        <button type="button" class="btn ghost" id="cReset">초기화</button></div>
      <div class="row" id="cRunRow" hidden><button type="button" class="btn" id="cRun">직접 계산(서버)</button><span class="hint" id="cRunHint" style="flex:1;min-width:160px"></span></div>
      <div class="selbox" id="cRunBox" hidden><div id="cRunSt" class="ckind" role="status" aria-live="polite"></div>
        <div class="hint"><span id="cRunCond"></span><b id="cRunStale" hidden style="color:var(--acc);font-weight:600">, 조건 변경됨</b></div><div id="cRunBody"></div></div>
      <div id="cKind" class="ckind" role="status" aria-live="polite"></div>
      <div class="kpis k2" id="cKpi"></div>
      <table class="grid" id="cTbl" aria-label="현행과 개선안 비교"><thead><tr><th>1밤</th><th>현행</th><th id="cPlanH">개선안</th><th>차이</th></tr></thead><tbody></tbody></table>
      <h2>월별 <small id="cMonSub"></small></h2>
      <table class="grid" id="cMon" aria-label="월별 현행과 개선안 비교"><thead><tr><th>기준월</th><th>수요<br><small>8~10월=100</small></th><th>첫 승차 대기(분)</th><th>미승차(명)</th></tr></thead><tbody></tbody></table>
      <button type="button" class="btn ghost" id="cMonAll" aria-controls="cMon"></button>`;
    const seg = (id, key) => document.querySelectorAll(`#${id} button`).forEach((b) => b.addEventListener('click', () => {
      CS[key] = b.dataset.v; document.querySelectorAll(`#${id} button`).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); drawCond();
    }));
    seg('cNt', 'nt'); seg('cPlan', 'plan');
    $('#cScale').addEventListener('input', (ev) => { CS.scale = +ev.target.value; drawCond(); });
    $('#cCancel').addEventListener('input', (ev) => { CS.cancel = +ev.target.value / 100; drawCond(); });
    $('#cAdd').addEventListener('input', (ev) => { CS.add = +ev.target.value; drawCond(); });
    $('#cMonth').addEventListener('change', (ev) => { CS.month = ev.target.value; CS.monWd = null; drawCond(); });
    $('#cMonAll').addEventListener('click', () => { CS.monAll = !CS.monAll; drawCond(); });
    // '8~10월 수준' 단추: 누르면 그 증편으로(안내 문장 대신)
    $('#cKpi').addEventListener('click', (e) => { const b = e.target.closest('#cNeed'); if (!b) return; $('#cAdd').focus(); CS.add = +b.dataset.v; $('#cAdd').value = CS.add; drawCond(); });
    // 운행일과 개선안도 처음 값으로
    $('#cReset').addEventListener('click', () => {
      Object.assign(CS, { nt: 'wd', plan: 'final', scale: 1, cancel: 0, add: 0, month: 'base', monAll: false, monWd: null });   // 펼친 목록도 접음
      [['cNt', 'wd'], ['cPlan', 'final']].forEach(([id, v]) => document.querySelectorAll(`#${id} button`).forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.v === v))));
      $('#cScale').value = 1; $('#cCancel').value = 0; $('#cAdd').value = 0; $('#cMonth').value = 'base'; drawCond();
    });
    $('#cRun').addEventListener('click', startRun);
    CS.built = true;
    runRow();
  }
  function renderCond() {
    if (!M) { load().then(() => { if (S.tab === 'cond') render(); }, (e) => failBox('#condBody', e)); return; }
    if (!CS.built) buildCond();
    for (const r of C.routes) if (r.shape && r.shape.length) L.polyline(r.shape.map(ll), { pane: 'lines', color: '#3169b6', weight: 2, opacity: 0.6 }).bindTooltip(esc(r.id), { sticky: true, className: 'lbltip' }).addTo(G);
    legendMine('<b>운영 여건</b><br><span class="sw" style="background:#3169b6"></span>N버스 14개 노선');
    drawCond();
  }
  // 꼬리표 이름의 뜻은 탭 위 '산정 기준'
  const KIND = { grid: ['', 'ok'], interp: ['추정(사이값)', 'pl', '미리 계산한 두 조건 사이를 이어 낸 값'], approx: ['추정(월 수요 환산)', 'md', '8~10월 결과를 그 달 심야 수요 비율로 옮긴 값'], run: ['서버 계산', 'ok'] };   // approx는 표의 '(추정)'과 같은 말로
  // 셈한 곳: 브라우저만(정적 모드)이면 아무것도 덧붙이지 않음
  const SRC_TXT = { local: () => '', server: () => '서버', fallback: () => `브라우저(서버 응답 없음: ${esc(SRV.err)})` };
  // 탭마다 같은 항목의 숫자가 같도록 대기, 20분 초과 대기, 미승차, 환승 대기를 '개선안 비교' 탭 값에 맞춤.
  // 2026-08~10, 수요 ×1.00, 결행 0%에서는 개선안 비교 표의 값(현행, 추천 시간표, 시간표만, 증편은 그 표의 증편 줄 사이 꺾은선) 그대로,
  // 조건(수요, 결행, 기준월)을 바꾸면 출발 불규칙 모의 운행(evalScenario)에서 잰 변화율을 곱함. 운행횟수, 차량 운행시간, 만차 통과는 모의 운행 값 그대로.
  const ANC_M = ['mean_wait', 'p_wait_gt20', 'stranded', 'xfer_mean_wait'];
  function plansV(nt, id, m) {   // 개선안 비교 표에 보이는 값(console_plans.js shownV, 20분 초과 대기는 성과지표 탭 wait20Plans와 같은 셈)
    const c = PL && PL.compare && PL.compare[nt], rows = c && Array.isArray(c.rows) ? c.rows : null;
    const r = rows && rows.find((y) => y.id === id), b = rows && rows.find((y) => y.id === 'base');
    if (!r || !b) return null;
    const sep = r.g === 'cc1' || r.g === 'goal';
    if (m === 'p_wait_gt20') {
      const x = XF && XF[nt], v = x && x.rows && x.rows[id], b0 = x && x.rows && x.rows.base;
      if (!v || !b0 || !Number.isFinite(v.xfer_p20) || !Number.isFinite(b0.xfer_p20)) return null;
      const bg = sep && x.base ? x.base[r.g] : null;
      return bg ? b0.xfer_p20 + (v.xfer_p20 - bg.xfer_p20) : v.xfer_p20;
    }
    const v = sep ? b[m] + (r.d ? r.d[m] : NaN) : r[m];
    return Number.isFinite(v) ? v : null;
  }
  const ANC_ADD = [[0, 'joint'], [20, 'cc20'], [40, 'cc40'], [80, 'cc80'], [160, 'cc160']];   // 추천 시간표 + 증편 = 개선안 비교의 '증편 +n시간/밤' 줄
  function planAnchor(nt, fam, add, m) {
    if (fam === 'tt') return plansV(nt, 'tt', m);   // 시간표만 + 증편은 표에 줄이 없어 아래에서 모의 운행 변화율로
    const pts = ANC_ADD.map(([a, id]) => [a, plansV(nt, id, m)]);
    if (pts.some(([, v]) => v == null)) return null;
    const a = clamp(add, 0, 160);
    for (let i = 1; i < pts.length; i++) if (a <= pts[i][0]) { const [a0, v0] = pts[i - 1], [a1, v1] = pts[i]; return v0 + (v1 - v0) * (a - a0) / (a1 - a0); }
    return pts[pts.length - 1][1];
  }
  function anchorR(R) {
    if (!R || !R.cond || !PL || !PL.compare) return R;
    const c = R.cond, nt = c.nt, fam = c.plan === 'tt' ? 'tt' : 'final';
    const S0 = evalScenario({ nt, plan: fam, scale: 1, cancel: 0, month: 'base', add: fam === 'tt' ? 0 : c.add });
    const out = { ...R, base: { ...R.base }, plan: { ...R.plan } };
    const sc = (v, v0, a) => (Math.abs(v0) > 1e-9 ? a * v / v0 : a + (v - v0));
    for (const m of ANC_M) {
      const ab = plansV(nt, 'base', m), ap = planAnchor(nt, fam, c.add, m);
      if (ab == null || ap == null) return R;   // 자료가 없으면 모의 운행 값 그대로
      let b = sc(R.base[m], S0.base[m], ab), p = sc(R.plan[m], S0.plan[m], ap);
      if (m === 'p_wait_gt20') { b = clamp(b, 0, 1); p = clamp(p, 0, 1); } else { b = Math.max(0, b); p = Math.max(0, p); }
      out.base[m] = b; out.plan[m] = p;
    }
    return out;
  }
  const evalA = (cond) => anchorR(evalScenario(cond));
  // 추정 오차(모의 운행 단위)도 같은 비율로(현행 8~10월 값 기준)
  function ancF(nt, m) {
    const a = plansV(nt, 'base', m), s = evalScenario({ nt, plan: 'final', scale: 1, cancel: 0, month: 'base', add: 0 }).base[m];
    return a != null && s > 1e-9 ? a / s : 1;
  }
  async function drawCond() {
    if (!CS.built || S.tab !== 'cond') return;
    const K = M.cond, seq = ++CS.seq;
    $('#cScaleV').textContent = `×${CS.scale.toFixed(2)}`; $('#cCancelV').textContent = `${Math.round(CS.cancel * 100)}%`; { const v = vehAt(CS.plan, CS.add); $('#cAddV').innerHTML = v ? `+${CS.add}시간/밤<br><small>약 ${v}대</small>` : `+${CS.add}시간/밤`; }   // 칸 높이는 CSS로 늘 두 줄(카드가 뛰지 않게)
    $('#cScale').setAttribute('aria-valuetext', `수요 ${CS.scale.toFixed(2)}배`); $('#cCancel').setAttribute('aria-valuetext', `결행률 ${Math.round(CS.cancel * 100)}%`); $('#cAdd').setAttribute('aria-valuetext', `증편 ${CS.add}시간/밤`);
    runHint();
    // 휴일 전날은 추정 달을 고르지 않게: 추정 오차(미승차 ±282명)가 값보다 큼
    const heX = CS.nt === 'he', estK = (k) => k !== 'base' && !K.direct.includes(k);
    [...$('#cMonth').options].forEach((o) => { o.disabled = o.hidden = heX && estK(o.value); });
    if (heX && estK(CS.month)) { CS.monWd = CS.month; CS.month = 'base'; $('#cMonth').value = 'base'; }
    else if (!heX && CS.monWd) { CS.month = CS.monWd; $('#cMonth').value = CS.month; CS.monWd = null; }   // 평일로 돌아오면 고른 달을 되살림
    const cond = { nt: CS.nt, scale: CS.scale, cancel: CS.cancel, add: CS.add, month: CS.month, plan: CS.plan };
    let R, src;
    try { ({ R, src } = await runScenario(cond)); } catch (e) { $('#cKind').innerHTML = `<span class="err">산정하지 못했습니다: ${esc(e)}</span>`; return; }
    if (seq !== CS.seq) return;
    R = anchorR(R);   // 개선안 비교 탭 값에 맞춤
    const B = R.base, P = R.plan, addOnD = R.kind === 'approx' && R.cond.add > 0 && R.cond.month !== 'base' && K.direct.includes(R.cond.month);
    const k = addOnD ? ['추정(8~10월 증편 폭)', 'md', '증편 효과는 8~10월 결과(같은 수요 배율과 결행률)에서 늘어난 폭을 그대로 더한 값'] : KIND[R.kind] || KIND.approx;
    const chk = K.check[R.cond.nt], ew = ancF(R.cond.nt, 'mean_wait') * Math.max(...Object.values(chk).map((x) => x.mean_wait)), es = ancF(R.cond.nt, 'stranded') * Math.max(...Object.values(chk).map((x) => x.stranded));
    // 증편은 개선안에만 더함 → 카드와 차이가 증편 몫을 포함함을 위에
    $('#cKind').innerHTML = `<span class="st md" title="2026-08~10, 수요 ×1.00, 결행 0% 값은 개선안 비교 탭과 같음, 조건을 바꾸면 모의 운행에서 잰 변화율을 곱함">개선안 비교 값 기준</span> ${k[0] ? `<span class="st ${k[1]}"${k[2] ? ` title="${k[2]}"` : ''}>${k[0]}</span> ` : ''}${(SRC_TXT[src] || SRC_TXT.local)()}`
      + (R.kind === 'approx' && R.cond.month !== 'base' && !K.direct.includes(R.cond.month) ? `<span class="s">추정 오차 ±${fmt(ew, 2)}분, ±${fmt(es, 0)}명</span>` : '');
    // 월별 표 머리는 비워 둠, 추정 오차는 위 꼬리표에만
    $('#cMonSub').textContent = '';   // 조건은 바로 위 조작에
    $('#cPlanH').innerHTML = '개선안';   // 증편은 개선안에만 더함(산정 기준에 적음)
    // 추정 달에서 차이가 추정 오차보다 작으면 색을 빼고 '오차보다 작음'
    const apx = R.kind === 'approx' && R.cond.month !== 'base' && !K.direct.includes(R.cond.month);
    // 차이는 보이는 두 값(반올림한 값)의 차이로 냄: 5 → 4가 −2로, 583 → 583이 −1로 보이지 않게. 0이면 부호 없이 0
    const rnd = (x, d) => Math.round(x * 10 ** d) / 10 ** d;
    const dif = (b, p, d) => { const x = rnd(p, d) - rnd(b, d); return Math.abs(x) < 0.5 / 10 ** d ? 0 : x; };
    const dd = (x, d, u) => `${x === 0 ? fmt(0, d) : sgn(x, d)}${u}`, cls = (x) => (x < -1e-9 ? 'good' : x > 1e-9 ? 'bad' : '');
    const man = (x) => fmt(x / 1e4, 0);
    const fmtT = (x, d) => (x == null || !isFinite(x) ? '없음' : x.toLocaleString('ko-KR', { maximumFractionDigits: d }));   // 뒤 0은 쓰지 않음(144.0 → 144)
    const dW = dif(B.mean_wait, P.mean_wait, 2), d20 = dif(B.p_wait_gt20 * 100, P.p_wait_gt20 * 100, 1), dS = dif(B.stranded, P.stranded, 0);
    // '오차 안'은 '허용 범위 안'으로 읽혀 '오차보다 작음', 대기 차이가 0.05분 미만이면 색 없음
    const inErr = (x, e) => apx && Math.abs(x) <= e, ER = '(오차보다 작음)', tinyW = (x) => Math.abs(x) < 0.05;
    const chg = !!(CS.cancel || CS.scale !== 1 || R.cond.month !== 'base'), HV = chg ? '같은 조건 현행' : '현행';
    const cards = [
      [`${fmt(rnd(P.mean_wait, 2), 2)}<small>분</small>`, inErr(dW, ew) || tinyW(dW) ? 0 : dW, '첫 승차 대기', dd(dW, 2, '분') + (inErr(dW, ew) ? ER : '')],   // 이름은 개선안 비교와 같게
      [`${fmt(rnd(P.p_wait_gt20 * 100, 1), 1)}<small>%</small>`, d20, '환승 후 20분 초과 대기', dd(d20, 1, '%p')],   // 개선안 비교, 성과지표 탭과 같은 이름 및 같은 값
      [`${fmt(P.stranded, 0)}<small>명</small>`, inErr(dS, es) ? 0 : dS, '미승차', dd(dS, 0, '명') + (inErr(dS, es) ? ER : ''), false],
    ];
    const dimS = apx && es >= P.stranded;   // 추정 오차가 값보다 크면 판정 줄을 내지 않음
    const mr = (x) => Math.round(x / 1e4), mS = (x) => `${x < 0 ? '−' : ''}${fmt(Math.abs(x), 0)}`;   // 만 원 단위로 반올림한 값끼리 셈
    // 비용, 수입은 연평균 1밤, 결행 0%, 수요 ×1.00 값: 그 조건을 바꾸면 흐리게 하고 카드에도 밝힘
    const noA = !!(CS.cancel || CS.scale !== 1);
    const dC = R.cost ? mr(R.cost.plan.mid) - mr(R.cost.base.mid) : 0;
    if (R.cost && CS.add) cards.push([`${man(R.cost.plan.mid)}<small>만 원</small>`, 0, '운행비용/밤', `${dC ? '+' : ''}${fmt(dC, 0)}만 원`, chg]);
    // 조건을 바꾸면 '현행'도 같은 조건 값이라, 평소(8~10월, 조건 없음) 개선안 값을 같이. 휴일 전날 추정 달처럼 오차가 값보다 크면 흐리게
    let nd = null;   // '8~10월 수준' 단추
    if (noA || CS.add || R.cond.month !== 'base') {
      const N0 = evalA({ nt: R.cond.nt, plan: CS.plan, scale: 1, cancel: 0, add: 0, month: 'base' }).plan;
      // 8~10월 값과 8~10월 수준은 20분 초과 대기 카드에만: 미승차는 막차 뒤 도착이 들어 있어 증편으로 잘 줄지 않음
      const w1 = (x) => Math.round(x * 1000), ep = apx ? ancF(R.cond.nt, 'p_wait_gt20') * Math.max(...Object.values(chk).map((x) => x.p_wait_gt20 || 0)) : 0;
      cards[1][5] = `<br>8~10월 개선안 ${fmt(rnd(N0.p_wait_gt20 * 100, 1), 1)}%`; cards[2][5] = `<br>8~10월 개선안 ${fmt(N0.stranded, 0)}명`;
      // 미승차가 8~10월 개선안 이하가 되는 가장 작은 증편(10시간 단위로 찾음), 끝까지 없으면 주의 색
      // 결행은 운행마다 따로 빠지고(대체 운행 없음) 증편은 빠진 자리를 메우지 않아, 결행이 있으면 '8~10월 수준'을 내지 않음
      if (!CS.cancel && P.p_wait_gt20 - N0.p_wait_gt20 > ep && (w1(P.p_wait_gt20) > w1(N0.p_wait_gt20) || CS.add)) {
        const st = +$('#cAdd').step || 10, mx = +$('#cAdd').max;
        let need = null; for (let a = 0; a <= mx && need == null; a += st) if (w1(evalA({ ...cond, add: a }).plan.p_wait_gt20) <= w1(N0.p_wait_gt20)) need = a;
        const fc = need ? fareAt(CS.plan === 'tt' ? 'tt' : 'cc', need) : null, vn = need ? vehAt(CS.plan, need) : 0;
        const nTxt = need ? `+${need}시간/밤(${[vn ? `약 ${vn}대` : '', fc ? `+${fmt(mr(fc.cost.mid), 0)}만 원/밤` : ''].filter(Boolean).join(', ')})` : '';
        nd = need == null ? `<br><span class="bad">8~10월 수준: +${mx}시간/밤 넘게</span>` : need && need !== CS.add ? `<br><button type="button" class="btn ghost" id="cNeed" data-v="${need}" title="증편 ${esc(nTxt.replace('()', ''))}으로 맞춤">8~10월 수준: +${need}시간/밤</button>` : null;   // 더할 양이 아니라 슬라이더 값임을 밝힘
      }
    }
    // 증편 몫(증편 0 대비): 차이에는 시간표 효과가 섞임
    if (CS.add) {
      const P0 = evalA({ ...cond, add: 0 }).plan, a0 = dif(P0.mean_wait, P.mean_wait, 2), s0 = dif(P0.stranded, P.stranded, 0);
      const nz = (x, e) => (apx && Math.abs(x) <= e ? ER : '');
      const nzT = (x) => (x > 0 ? ' title="증편해도 늘어난 값: 모의 운행 흔들림(오차 범위)"' : '');
      cards[0][3] += `<br><small${nzT(a0)}>증편 효과 ${dd(a0, 2, '분')}${nz(a0, ew)}</small>`; cards[2][3] += `<br><small${nzT(s0)}>증편 효과 ${dd(s0, 0, '명')}${nz(s0, es)}</small>`;   // '몫'은 낯설어 '효과'
    }
    // 추정 오차가 값보다 크면 흐리게 하고 그 뜻을 밝힘
    if (dimS) { cards[2][4] = true; cards[2][5] = (cards[2][5] || '') + '<br><span title="추정 오차가 값보다 큼">참고용</span>'; }
    if (nd) cards[1][5] = (cards[1][5] || '') + nd;
    // 첫 카드에 셈 기준 표지(.kb, 탭마다 같은 꼴: 간이 추정, 정밀 평가, 출발 불규칙 가정)
    $('#cKpi').innerHTML = cards.map(([v, d, kx, dt, dim, ex], i) => `<div class="kpi${dim ? ' dim' : ''}"><div class="v">${v}</div><div class="k">${kx}<br><b class="${cls(d)}">${dt}</b>${ex || ''}</div></div>`).join('');
    // 이 탭의 셈 기준(탭마다 현행 값이 다른 까닭)
    const gb = (M.cond.nt[R.cond.nt].grid[R.cond.month] || M.cond.nt[R.cond.nt].grid.base);
    $('#cBasis').textContent = `기준: 2026-08~10, 수요 ×1.00, 결행 0%의 환승 후 20분 초과 대기, 미승차, 환승 대기는 개선안 비교 탭 값과 같음. 수요, 결행, 기준월을 바꾸면 출발이 고르지 않은 날을 가정한 모의 운행(${fmt(gb.n)}회 평균)에서 잰 변화율을 곱함(20분 초과는 첫 승차 기준 변화율).`;
    const rowsT = [
      ['환승 대기(분)', B.xfer_mean_wait, P.xfer_mean_wait, 2, 1],
      ['만차 통과(회)', B.passed_by_full, P.passed_by_full, 0, 1],   // 한 사람이 여러 번 셀 수 있어 미승차보다 큼
      [CS.cancel ? '운행횟수(회, 결행 뺀 값)' : '운행횟수(회)', B.runs, P.runs, 0, 0, 1],   // 시각표 144회/밤(재배분 탭)에서 결행을 뺀 값
      ['차량 운행시간(시간)', B.bus_hours, P.bus_hours, 0, 0],
    ].filter(([n]) => CS.add || CS.cancel || !/^(운행횟수|차량 운행시간)/.test(n));   // 카드 세 줄은 표에서 빼고, 0인 두 줄은 증편 또는 결행 때만
    // 추정 달이면 첫 승차 대기와 미승차 차이도 추정 오차와 견줌(카드와 같게)
    const errOf = { '첫 승차 대기(분)': ew, '미승차(명)': es };
    let tb = rowsT.map(([n, b, p, d, good, trim]) => {
      // 값은 반올림한 값을 찍어 차이와 맞게, 20분 초과 대기 차이는 %p
      const x = dif(b, p, d), f = trim ? fmtT : fmt, ie = n in errOf && inErr(x, errOf[n]), mute = ie || (/\(분\)$/.test(n) && tinyW(x));
      return `<tr><td>${n}</td><td>${f(rnd(b, d), d)}</td><td>${f(rnd(p, d), d)}</td><td class="${good && !mute ? cls(x) : ''}">${x === 0 ? '0' : trim ? (x > 0 ? '+' : '−') + fmtT(Math.abs(x), d) : sgn(x, d)}${x && n.startsWith('20분') ? '%p' : ''}${ie ? '<small>오차보다 작음</small>' : ''}</td></tr>`;
    }).join('');
    if (R.cost) {
      const c = R.cost, rv = c.rev;
      // 비용과 수입은 결행, 수요 배율을 반영하지 않은 기준 조건 값: 범위는 증가분에만, 수입과 순비용은 '차이' 칸에만
      // 순비용은 보이는 값끼리 셈하고 부호를 붙임
      const addR = mr(c.add.mid) ? `${man(c.add.lo)}~${man(c.add.hi)}` : '';
      const noAdj = '', dm = chg ? ' class="dim"' : '';
      // 비용, 수입, 순비용 세 줄은 늘 연평균 1밤(달, 운행일, 결행, 수요 미반영): 한 번에 밝힘
      tb += `<tr class="sep${chg ? ' dim' : ''}"><td colspan="4"><small>만 원/밤, 연평균</small></td></tr>`;
      const net = rv ? dC - mr(rv.mid) : null;
      // 수입 바탕: 추천 시간표는 추천안(거점 대기 포함), 시간표만 조정은 +20시간부터만 자료가 있음
      tb += `<tr${dm}><td>운행비용</td><td>${man(c.base.mid)}</td><td>${man(c.plan.mid)}</td><td>${dC ? '+' : ''}${fmt(dC, 0)}${addR || noAdj ? `<small>${[noAdj, addR].filter(Boolean).join(', ')}</small>` : ''}</td></tr>`
        + `<tr${dm}><td>추가 수입</td><td></td><td></td><td>${rv ? `+${man(rv.mid)}<small>${man(rv.lo)}~${man(rv.hi)}</small>` : '-'}</td></tr>`
        // 순비용 범위: 비용 증가 범위 − 수입 범위(부호가 바뀔 수 있음)
        + `<tr${dm}><td>순비용</td><td></td><td></td><td>${net == null ? '-' : net > 0 ? '+' + fmt(net, 0) : net < 0 ? '−' + fmt(-net, 0) : '0'}${rv ? `<small>${mS(mr(c.add.lo) - mr(rv.hi))}~${mS(mr(c.add.hi) - mr(rv.lo))}</small>` : ''}</td></tr>`;
    }
    $('#cTbl tbody').innerHTML = tb;
    // 달마다(같은 조건): evalScenario를 바로 부름(서버를 붙여도 표는 이 자료로)
    // 어림값 달은 접어 둠: 바로 센 달과 지금 고른 달만, 단추로 모두
    const nAp = heX ? 0 : K.months.filter(([key]) => !K.direct.includes(key) && key !== R.cond.month).length;   // 이미 보이는 고른 달은 빼고 셈
    $('#cMonAll').textContent = CS.monAll ? '추정 월 접기' : `추정 월 ${nAp}개`; $('#cMonAll').hidden = !nAp; $('#cMonAll').setAttribute('aria-expanded', CS.monAll ? 'true' : 'false');
    $('#cMon tbody').innerHTML = K.months.filter(([key]) => (CS.monAll && !heX) || K.direct.includes(key) || key === R.cond.month).map(([key, t]) => {
      const x = evalA({ ...cond, month: key }), mo = M.cond.nt[x.cond.nt].month[key === 'base' ? 'molit' : key];
      const on = key === R.cond.month;
      const nm = key === 'cy12' ? '연평균' : monthName(key);
      const est = x.kind === 'approx' && !K.direct.includes(key), wk = est && es >= x.plan.stranded;
      return `<tr data-k="${esc(key)}" tabindex="0"${on ? ' aria-current="true"' : ''} class="${on ? 'on' : ''}${est ? ' ap' : ''}${wk ? ' wk' : ''}"${wk ? ' title="추정 오차가 미승차 값보다 큼(참고용)"' : ''}><td${key === 'cy12' ? ` title="${esc(monthName(key))}"` : ''}>${esc(nm)}</td><td>${mo ? fmt(mo.r * 100 * CS.scale, 0) : ''}</td>`
        + `<td>${fmt(x.base.mean_wait, 2)} → ${fmt(x.plan.mean_wait, 2)}</td><td>${fmt(x.base.stranded, 0)} → ${fmt(x.plan.stranded, 0)}</td></tr>`;
    }).join('');
    // 줄을 누르면 기준월이 바뀌므로 바뀐 카드가 보이게 올림
    // 키보드로 고르면 화면을 올리지 않음(포커스한 줄이 밀려 나감)
    document.querySelectorAll('#cMon tbody tr').forEach((tr) => { tr.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') tr.dataset.kb = '1'; }); onAct(tr, async () => { const kb = tr.dataset.kb === '1'; CS.month = tr.dataset.k; CS.monWd = null; $('#cMonth').value = CS.month; const k0 = tr.dataset.k; await drawCond(); const t2 = document.querySelector(`#cMon tbody tr[data-k="${k0}"]`); if (t2) t2.focus({ preventScroll: true }); if (!CS.monAll && !kb) $('#cKind').scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }); });   // 키보드 포커스는 고른 줄에, 펼친 목록에서는 자리를 지킴
  }

  // ---------------- 직접 계산(서버 POST /api/eval, api.json에 'eval'이 있을 때만) ----------------
  // 서버(owl_core.py Evaluator): 한 번에 하나, 현행과 고른 안을 같은 밤(난수 6000번대)에서 정밀 평가기로 다시 셈.
  // POST 답: running(202), done(같은 조건을 앞서 셌으면 바로), rejected(예상이 90초를 넘음), busy(429, 다른 계산이 도는 중), 400 및 403은 {error}.
  // GET /api/eval/<번호>: running → done, timeout(90초), failed. done이 아니면 서버가 준 콘솔 셈 값(ref)과 note를 보여 줌.
  const EVAL_ADD = [0, 20, 40, 60, 80, 120, 160];        // owl_core.py LEVELS: 직접 계산은 이 운행 추가만 받음(사이 값은 400)
  const POLL_MS = 2000, RUN_GIVEUP_S = 300, RUN_MAX_FAIL = 5;
  const RUN = { busy: false, n: 0, id: null, state: '', cond: null, want: 0, ref: null, res: null, note: '', est: null, sec: null, source: '', t0: 0, poll: 0, tick: 0, fails: 0 };
  const RUN_ST = { send: ['요청 전송 중', 'lt'], running: ['계산 중', 'pl'], done: KIND.run, rejected: ['직접 계산 거부', 'md'], busy: ['다른 계산 진행 중', 'md'],
    timeout: ['제한 시간 초과로 중단', 'md'], failed: ['평가기 오류', 'no'], error: ['직접 계산 실패', 'no'] };
  const RUN_ROWS = [      // [이름, 지표, 소수 자리, 곱, 서버 표준오차 칸, 줄면 좋음]
    ['첫 승차 대기(분)', 'mean_wait', 2, 1, 'mean_wait', 1],
    ['20분 초과 대기(%)', 'p_wait_gt20', 1, 100, null, 1],
    ['미승차(명)', 'stranded', 0, 1, 'stranded', 1],
    ['환승 대기(분)', 'xfer_mean_wait', 2, 1, null, 1],
    ['만차 통과(회)', 'passed_by_full', 0, 1, null, 1],
    ['운행횟수(회)', 'runs', 1, 1, null, 0],
    ['차량 운행시간(시간)', 'bus_hours', 0, 1, null, 0],
  ];
  const snapAdd = (a) => EVAL_ADD.reduce((b, v) => (Math.abs(v - a) <= Math.abs(b - a) ? v : b), EVAL_ADD[0]);   // 같은 거리면 큰 쪽
  const hasEval = () => SRV.caps.has('eval');
  const evalCond = () => ({ nt: CS.nt, scale: CS.scale, cancel: CS.cancel, add: snapAdd(CS.add), month: CS.month, plan: CS.plan });
  const sameCond = (a, b) => !!a && !!b && a.nt === b.nt && a.plan === b.plan && a.month === b.month && a.add === b.add
    && Math.abs(a.scale - b.scale) < 1e-9 && Math.abs(a.cancel - b.cancel) < 1e-9;
  function monthName(k) {
    if (k === 'base') return '2026-08~10';   // 연도를 붙임(자료 이름 '8~10월(최적화 수요)' = 2026-08~10 운행일 수요)
    if (k === 'cy12') { const m = M.cond.months.find((x) => x[0] === k); return m ? m[1].replace('한 해 평균', '연평균') : '연평균'; }
    const m = M.cond.months.find((x) => x[0] === k);
    return m ? m[1] : String(k);
  }
  const condTxt = (c) => `${c.nt === 'he' ? '휴일 전날 밤' : '평일 밤'}, ${c.plan === 'tt' ? '시간표만 조정' : '추천 시간표'}, 수요 ×${(+c.scale).toFixed(2)}, 결행률 ${Math.round(c.cancel * 100)}%, 증편 +${c.add}시간/밤, ${monthName(c.month)} 수요 기준`;
  function runRow() {
    const row = $('#cRunRow');
    if (!row) return;
    row.hidden = !hasEval();
    runHint();
  }
  // 단추 옆 안내(운행 추가가 격자 사이면 맞춘 값)와 결과 상자의 '지금 화면 조건과 다름'
  function runHint() {
    if (!CS.built || !hasEval()) return;
    const a = snapAdd(CS.add);
    $('#cRunHint').textContent = a !== CS.add ? `증편 +${a}시간 기준으로 계산` : '';
    $('#cRunStale').hidden = !RUN.cond || sameCond(RUN.cond, evalCond());
  }
  function runBtn(busy) {
    const b = $('#cRun');
    if (!b) return;
    b.disabled = busy; b.textContent = busy ? '계산 중…' : '직접 계산(서버)';
    b.style.opacity = busy ? '.55' : ''; b.style.cursor = busy ? 'progress' : '';
  }
  async function startRun() {
    if (RUN.busy || !hasEval() || !CS.built) return;
    clearTimeout(RUN.poll); clearInterval(RUN.tick);
    const cond = evalCond(), n = ++RUN.n;
    Object.assign(RUN, { busy: true, id: null, state: 'send', cond, want: CS.add, ref: null, res: null, note: '', est: null, sec: null, source: '', t0: Date.now(), fails: 0 });
    runBtn(true); drawRun();
    RUN.tick = setInterval(runSec, 1000);
    let r, j;
    try {
      r = await fetch('/api/eval', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cond), cache: 'no-store', credentials: 'omit' });
      j = await r.json().catch(() => null);
    } catch (e) { if (n === RUN.n) endRun('error', `서버에 연결하지 못했습니다(${(e && e.message) || e})`); return; }
    if (n !== RUN.n) return;
    if (!j || typeof j !== 'object' || !j.state) { endRun('error', (j && j.error) || `HTTP ${r.status}`); return; }
    takeJob(j);
  }
  async function pollRun() {
    const n = RUN.n;
    if (!RUN.busy || RUN.id == null) return;
    if ((Date.now() - RUN.t0) / 1000 > RUN_GIVEUP_S) { endRun('error', `${RUN_GIVEUP_S / 60}분 안에 끝나지 않아 대기를 중단했습니다`); return; }
    let r, j;
    try {
      r = await fetch(`/api/eval/${encodeURIComponent(RUN.id)}`, { cache: 'no-store', credentials: 'omit' });
      j = await r.json().catch(() => null);
    } catch (e) {
      if (n !== RUN.n) return;
      if (++RUN.fails >= RUN_MAX_FAIL) { endRun('error', `서버 응답이 끊겼습니다(${RUN_MAX_FAIL}회 연속 수신 실패)`); return; }
      RUN.poll = setTimeout(pollRun, POLL_MS);
      return;
    }
    if (n !== RUN.n) return;
    RUN.fails = 0;
    if (!r.ok || !j || typeof j !== 'object' || !j.state) { endRun('error', (j && j.error) || `HTTP ${r.status}`); return; }
    takeJob(j);
  }
  function takeJob(j) {
    if (j.id != null) RUN.id = j.id;
    if (j.ref && typeof j.ref === 'object' && j.ref.base && j.ref.plan) RUN.ref = j.ref;
    if (j.est_s != null) RUN.est = j.est_s;
    if (j.note) RUN.note = String(j.note);
    if (j.state === 'running') {
      if (RUN.state !== 'running') { RUN.state = 'running'; drawRun(); }
      RUN.poll = setTimeout(pollRun, POLL_MS);
      return;
    }
    if (j.state === 'done') {
      const res = j.result;
      if (!res || typeof res !== 'object' || !res.base || !res.plan) { endRun('failed', '결과가 비어 있습니다'); return; }
      Object.assign(RUN, { res, sec: j.sec != null ? j.sec : res.sec, source: j.source || '' });
      endRun('done');
      return;
    }
    endRun(Object.prototype.hasOwnProperty.call(RUN_ST, j.state) ? String(j.state) : 'error', RUN.note || `알 수 없는 상태입니다(${j.state})`);
  }
  function endRun(state, note) {
    clearTimeout(RUN.poll); clearInterval(RUN.tick);
    RUN.busy = false; RUN.state = state;
    if (note) RUN.note = note;
    if (!RUN.ref && RUN.cond) { try { RUN.ref = evalScenario(RUN.cond); } catch (e) { RUN.ref = null; } }   // 서버가 콘솔 셈 값을 못 줬으면 브라우저 셈
    runBtn(false); drawRun();
  }
  function runSec() {
    const el = document.getElementById('cRunSec');
    if (el) el.textContent = fmt(Math.round((Date.now() - RUN.t0) / 1000));
  }
  function drawRun() {
    const box = $('#cRunBox');
    if (!box || !RUN.cond) return;
    box.hidden = false;
    const c = RUN.cond, s = RUN_ST[RUN.state] || RUN_ST.error, res = RUN.res, done = RUN.state === 'done' && !!res;
    let head = `<span class="st ${s[1]}">${esc(s[0])}</span> `;
    if (done) head += `${esc(res.label || `직접 계산(시뮬레이션 ${res.nights}회)`)}${RUN.sec != null ? `, ${fmt(+RUN.sec, 1)}초` : ''}${RUN.source === 'cache' ? ', 저장된 결과' : ''}`;
    else if (RUN.busy) head += `서버에서 계산 중${RUN.est != null ? `, 예상 소요 약 ${fmt(+RUN.est)}초` : ''}`;
    else head += esc(RUN.note);
    $('#cRunSt').innerHTML = head;
    $('#cRunCond').textContent = condTxt(c);
    runHint();
    const body = $('#cRunBody');
    if (RUN.busy) {
      body.innerHTML = `<p class="note">경과 시간 <b id="cRunSec">${fmt(Math.round((Date.now() - RUN.t0) / 1000))}</b>초</p>`;
      return;
    }
    const ref = RUN.ref, rk = ref && KIND[ref.kind];
    const sm = (t, col) => `<small style="display:block;font-size:11.5px;font-weight:400;color:${col || 'var(--dim)'}">${t}</small>`;
    const cell = (X, m, d, u, se, good) => {
      if (!X || !X.base || !X.plan || !Number.isFinite(X.base[m]) || !Number.isFinite(X.plan[m])) return '없음';
      const b = X.base[m] * u, p = X.plan[m] * u, df = p - b;
      const col = !good || Math.abs(df) < 1e-9 ? 'var(--dim)' : df < 0 ? 'var(--good)' : 'var(--bad)';
      const sev = se && X.se && Number.isFinite(X.se[se]) ? ` ± ${fmt(X.se[se] * u, Math.max(d, 1))}` : '';
      return `${fmt(b, d)} → ${fmt(p, d)}${sm(`${sgn(df, d)}${sev}`, col)}`;
    };
    const th = (t, sub) => `<th>${t}${sm(sub)}</th>`;
    const tbl = `<table class="grid" style="font-size:12.5px;font-variant-numeric:tabular-nums" aria-label="${done ? '직접 계산과 콘솔 산정값 비교' : '콘솔 산정값'}"><thead><tr><th>N버스 전체(1밤)</th>`
      + (done ? th('직접 계산', '현행 → 개선안, 차이 ± 표준오차') : '') + th('콘솔 산정값', `현행 → 개선안, 차이${rk ? ', ' + rk[0] : ''}`) + '</tr></thead><tbody>'
      + RUN_ROWS.map(([nm, m, d, u, se, good]) => `<tr><td>${nm}</td>${done ? `<td>${cell(res, m, d, u, se, good)}</td>` : ''}<td>${cell(ref, m, d, u, null, good)}</td></tr>`).join('')
      + '</tbody></table>';
    body.innerHTML = tbl;
  }
})();
