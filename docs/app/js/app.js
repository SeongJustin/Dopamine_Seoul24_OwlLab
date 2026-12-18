// 막차계산기 화면(지도, 검색, 시각, 결과). 계산은 js/engine.js(Web Worker)
'use strict';
const $ = (s) => document.querySelector(s);
// 다국어(js/i18n.js): 화면 글은 I.t(키), 정류소와 장소 이름은 I.nm(이름, esc)
const I = window.I18N;
const PROF = { big: '큰길 우선', short: '최단 거리', nostairs: '계단 회피', safe: '안심 길' };
const profName = (p) => I.t(`prof_${p}`);
const PCOL = { big: '#3463c5', short: '#00889d', nostairs: '#15865d', safe: '#8e49ba' };
// 공휴일(시각표 '휴일'로 봄): data/holidays.json(한국천문연구원 특일 정보, 대체공휴일 포함)을 시작할 때 읽음.
// 못 읽으면 아래 2026, 2027 목록으로. 틀리면 위 '시각표'에서 직접 고르면 됨
const HOLI = new Map(['2026-01-01', '2026-02-16', '2026-02-17', '2026-02-18', '2026-03-01', '2026-03-02', '2026-05-01', '2026-05-05', '2026-05-24', '2026-05-25',
  '2026-06-03', '2026-06-06', '2026-07-17', '2026-08-15', '2026-08-17', '2026-09-24', '2026-09-25', '2026-09-26', '2026-10-03', '2026-10-05', '2026-10-09', '2026-12-25',
  '2027-01-01', '2027-02-06', '2027-02-07', '2027-02-08', '2027-02-09', '2027-03-01', '2027-05-01', '2027-05-03', '2027-05-05', '2027-05-13', '2027-06-06',
  '2027-07-17', '2027-07-19', '2027-08-15', '2027-08-16', '2027-09-14', '2027-09-15', '2027-09-16', '2027-10-03', '2027-10-04', '2027-10-09', '2027-10-11',
  '2027-12-25', '2027-12-27'].map((d) => [d, '공휴일']));
// 지난 밤 이 시간 혼잡도(data/crowd_hist.json, scripts/app/build_crowd_hist.py): r[노선][he|wd][30분 칸] = [여유, 보통, 혼잡, 매우혼잡, 만차, 본 밤 수]
let CH = null, curNT = 'wd', curND = '';   // curND = 결과의 밤 날짜(YYYY-MM-DD, 23시가 든 날). 선택 모듈(window.OwlCrowdFc)에 넘김
fetch('data/crowd_hist.json').then((r) => (r.ok ? r.json() : null)).then((j) => { CH = j; if (j && S.res && !S.res.error) render(); }).catch(() => {});
window.addEventListener('owl:crowdfc', () => { if (S.res && !S.res.error) render(); });   // 선택 모듈(window.OwlCrowdFc)이 있을 때만 쓰임, 이 저장소에는 없음
function crowdHist(l) {
  if (!CH || (l.mode !== 'nbus' && l.mode !== 'bus')) return '';
  let m = Math.floor(l.dep / 60) % 1440; if (m < 720) m += 1440;
  const v = ((CH.r[l.line] || {})[curNT] || {})[Math.floor((m - 21 * 60) / 30)];
  const n = v ? v[0] + v[1] + v[2] + v[3] : 0;
  if (!v || n < 10 || v[5] < 2) return '';
  const parts = [3, 4, 5, 6].map((k, i) => [k, Math.round((v[i] / n) * 100)]).filter(([, p]) => p >= 1).map(([k, p]) => `${I.t(`cr_${k}`)} ${p}%`);
  if (v[4]) parts.push(I.t('crowd_full', { n: v[4] }));
  return `<br><span class="s crh" title="${esc(I.t('crowd_title', { n: v[5], he: curNT === 'he' }))}">${I.t('crowd_hist', { l: parts.join(', ') })}</span>`;
}
async function loadHolidays() {
  try {
    const j = await (await fetch('data/holidays.json')).json();
    HOLI.clear();
    for (const [d, n] of Object.entries(j.days || {})) HOLI.set(d, n);
  } catch (e) { console.warn('공휴일 목록을 못 읽어 안에 든 목록을 씀', e); }
}

const S = { o: null, d: null, mode: 'depart', clock: null, date: null, dayOverride: null, profile: 'big', pick: null, res: null, sel: 0, altSel: {},
  mm: { taxi: true, bike: true }, x: null, xMsg: '', xErr: false };   // 택시와 따릉이 체크(이 기기에 기억)와 그 결과
const store = { get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } } };
{ const m = store.get('mk_mm'); if (m) { S.mm.taxi = !!m.taxi; S.mm.bike = !!m.bike; } }

// ---------------- 시각 ----------------
const pad = (n) => String(n).padStart(2, '0');
const hm = (sec) => { const m = Math.round(sec / 60); return `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`; };
// 출발과 승차 시각은 내림, 도착과 하차 시각은 올림(23:31:30 출발은 23:31, 도착은 23:32로 표시해 늦지 않게)
const hmD = (sec) => hm(Math.floor(sec / 60) * 60);
const hmA = (sec) => hm(Math.ceil(sec / 60) * 60);
const dur = (sec) => I.dur(sec);   // 한국어: '12분', '1시간 5분'(js/i18n.js)
const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (s, k) => { const d = new Date(`${s}T00:00:00`); d.setDate(d.getDate() + k); return ymd(d); };
// 밤 유형(택시 속도, 따릉이 확률): 밤 n = n일 23시 ~ n+1일 05시. 다음 날이 토, 일, 공휴일이면 '휴일 전날 밤'(he), 아니면 평일 밤(wd)
const nightType = (s) => { const n = addDays(s, 1), w = new Date(`${n}T00:00:00`).getDay(); return w === 0 || w === 6 || HOLI.has(n) ? 'he' : 'wd'; };
function nowParts() { const n = new Date(); return { date: ymd(n), clock: n.getHours() * 60 + n.getMinutes() }; }
function service() {
  // 04시 전은 앞날 밤 운행으로 봄(시각 +24시간)
  const p = S.clock == null ? nowParts() : { date: S.date || nowParts().date, clock: S.clock };
  const d = new Date(`${p.date}T00:00:00`);
  let t = p.clock * 60;
  if (p.clock < 4 * 60) { d.setDate(d.getDate() - 1); t += 86400; }
  const sd = ymd(d), wd = d.getDay();
  const dayOf = (sdate, w) => (HOLI.has(sdate) || w === 0 ? '휴일' : w === 6 ? '토요일' : '평일');
  const auto = dayOf(sd, wd);
  // 새벽동행 자율주행 버스는 평일 아침에만: 이 운행일 다음 날 아침이 평일(공휴일 아님)인지
  const dawnAfter = (dt) => { const n = new Date(dt); n.setDate(n.getDate() + 1); return n.getDay() >= 1 && n.getDay() <= 5 && !HOLI.has(ymd(n)); };
  // 04~06시는 앞날 밤 운행(자정 넘어 다니는 N버스)으로도 계산
  let alt = null;
  // 출발은 04~06시, 도착은 04~11시(마감 5시간 전부터 나서는 길을 찾으므로 그 안에 자정 넘은 N버스가 들어옴)
  if (p.clock >= 4 * 60 && p.clock < (S.mode === 'arrive' ? 11 : 6) * 60) {
    const pd = new Date(d); pd.setDate(pd.getDate() - 1);
    alt = { t: t + 86400, day: S.dayOverride || dayOf(ymd(pd), pd.getDay()), sdate: ymd(pd), dawn: dawnAfter(pd) };
  }
  return { t, sdate: sd, auto, day: S.dayOverride || auto, now: S.clock == null, hol: HOLI.get(sd) || '', alt, dawn: dawnAfter(d) };
}
function syncTimes() {
  const sv = service();
  $('#date').value = S.date || nowParts().date;
  const clockStr = S.clock == null ? '' : `${pad(Math.floor(S.clock / 60))}:${pad(S.clock % 60)}`;
  $('#tdep').value = S.mode === 'depart' ? clockStr : '';
  $('#tarr').value = S.mode === 'arrive' ? clockStr : '';
  $('#tdep').closest('.tf').classList.toggle('active', S.mode === 'depart');
  $('#tarr').closest('.tf').classList.toggle('active', S.mode === 'arrive');
  $('#when span').textContent = S.clock == null ? I.t('when_now') : I.t(S.mode === 'depart' ? 'when_dep' : 'when_arr', { d: $('#date').value.slice(5).replace('-', '/'), t: clockStr });
  $('#options').classList.toggle('changed', S.profile !== 'big' || !S.mm.taxi || !S.mm.bike);
  const dn = (d) => I.t(`dn_${d}`), md = (s) => s.slice(5).replace('-', '/');
  $('#thint').textContent = (S.mode === 'depart' ? I.t(S.clock == null ? 'th_now' : 'th_dep', { t: hm(sv.t) }) : I.t('th_arr', { t: hm(sv.t) }))
    + (sv.alt
      ? I.t('th_alt', { pd: md(sv.alt.sdate), pday: dn(sv.alt.day), d: md(sv.sdate), first: sv.t < 6 * 3600, day: dn(sv.day) })
      : I.t('th_day', { d: md(sv.sdate), am: sv.t < 12 * 3600, day: dn(sv.day), pick: !!S.dayOverride, hol: I.hol(sv.hol) }));
  document.querySelectorAll('#dayseg button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.day === sv.day)));
}

// ---------------- 지도 ----------------
const FL = {"background": "#ffffff", "earth": "#f1f2f4", "park_a": "#c4eace", "park_b": "#ccefd5", "hospital": "#f9e6e5", "industrial": "#e7e9ee", "school": "#f9efdc", "wood_a": "#badfbc", "wood_b": "#badfbc", "pedestrian": "#f7f6f2", "scrub_a": "#d5ecd2", "scrub_b": "#d5ecd2", "glacier": "#eeeef2", "sand": "#faf1cd", "beach": "#faf1cd", "aerodrome": "#e7e9ee", "runway": "#d5dadd", "water": "#a5d7fc", "zoo": "#d5ecd2", "military": "#e8ede4", "tunnel_other_casing": "#dfe3ea", "tunnel_minor_casing": "#dfe3ea", "tunnel_link_casing": "#dfe3ea", "tunnel_major_casing": "#dfe3ea", "tunnel_highway_casing": "#dfe3ea", "tunnel_other": "#fafafa", "tunnel_minor": "#fafafa", "tunnel_link": "#fafafa", "tunnel_major": "#fafafa", "tunnel_highway": "#fafafa", "pier": "#d5dadd", "buildings": "#e1e4eb", "minor_service_casing": "#f1f2f4", "minor_casing": "#f1f2f4", "link_casing": "#f1f2f4", "major_casing_late": "#f1f2f4", "highway_casing_late": "#f1f2f4", "other": "#fff", "minor_service": "#fff", "minor_a": "#fff", "minor_b": "#fff", "link": "#fff", "major_casing_early": "#f1f2f4", "major": "#fff", "highway": "#ffda88", "railway": "#b5bdc9", "boundaries": "#a5b1c1", "bridges_other_casing": "#f1f2f4", "bridges_minor_casing": "#f1f2f4", "bridges_link_casing": "#f1f2f4", "bridges_major_casing": "#f1f2f4", "bridges_highway_casing": "#f1f2f4", "bridges_other": "#fff", "bridges_minor": "#fff", "bridges_link": "#fff", "bridges_major": "#fff", "bridges_highway": "#ffda88", "roads_label_minor": "#717785", "roads_label_minor_halo": "#ffffff", "roads_label_major": "#505d71", "roads_label_major_halo": "#ffffff", "ocean_label": "#428aba", "subplace_label": "#536278", "subplace_label_halo": "#ffffff", "city_label": "#354157", "city_label_halo": "#ffffff", "state_label": "#3d3d3d", "state_label_halo": "#fff", "country_label": "#5c5c5c", "address_label": "#525252", "address_label_halo": "#fff", "pois": {"blue": "#4299BB", "green": "#30C573", "lapis": "#2B5CEA", "pink": "#EF56BA", "red": "#F2567A", "slategray": "#93939F", "tangerine": "#F19B6E", "turquoise": "#00C3D4"}, "landcover": {"grassland":"#d3edcf","forest":"#c5e6c5","urban_area":"#f1f2f4","barren":"#eee","farmland":"#e2f2dc","glacier":"#fff","scrub":"#def1db"}};
// 안드로이드 앱(WebView)은 이미 잘린 응답에 Range를 다시 적용할 수 있어 바로잡음
if (location.hostname === 'appassets.androidplatform.net') {
  const nativeFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = new URL(input.url || input, location.href);
    if (url.pathname !== '/data/seoul.pmtiles') return nativeFetch(input, init);
    const headers = new Headers(init?.headers || input.headers);
    const range = headers.get('Range');
    if (!range) return nativeFetch(input, init);
    headers.delete('Range');
    url.searchParams.set('bytes', range);
    return nativeFetch(url, { ...init, headers });
  };
}
const P = protomapsL;
const labels = P.labelRules(FL, 'ko');
labels.push({ dataLayer: 'places', minzoom: 12, symbolizer: new P.CenteredTextSymbolizer({ labelProps: ['name'], fill: '#526176', stroke: '#ffffff', width: 2, font: '500 12px sans-serif' }),
  filter: (z, f) => f.props.kind === 'neighbourhood' && (z >= 14 || f.props.kind_detail !== 'neighbourhood') });
const map = L.map('map', { minZoom: 11, maxZoom: 19, /* 지도 자료(seoul.pmtiles)는 z10부터, 더 줄이면 바탕이 비어 11부터 */ zoomControl: false, preferCanvas: false }).setView([37.5455, 126.99], 12);
L.control.zoom({ position: 'topright', zoomInTitle: I.t('zoom_in'), zoomOutTitle: I.t('zoom_out') }).addTo(map);
let routeBounds = null;
function fitRoute() {
  if (!routeBounds) return;
  const y = Math.min(40, Math.floor(map.getSize().y / 5));
  map.fitBounds(routeBounds, { padding: [40, y], maxZoom: 16, animate: false });
}
new ResizeObserver(() => {
  map.invalidateSize({ animate: false });
  if (!S.pick && !document.querySelector('.sugg:not([hidden])')) fitRoute();
}).observe($('#map'));
map.setMaxBounds([[37.25, 126.55], [37.85, 127.45]]);
let attrNow = I.t('attr');   // 지도 출처 글: 언어를 바꾸면 갈아 끼움
P.leafletLayer({ url: 'data/seoul.pmtiles', maxDataZoom: 14, paintRules: P.paintRules(FL), labelRules: labels, backgroundColor: FL.background,
  attribution: attrNow }).addTo(map);
const lyr = { route: L.layerGroup().addTo(map), alts: L.layerGroup().addTo(map) };
const pinIcon = (k) => L.divIcon({ className: '', html: `<div class="pin ${k}"><b>${I.t(k === 'o' ? 'pin_o' : 'pin_d')}</b></div>`, iconSize: [30, 30], iconAnchor: [15, 30] });
const markers = {};
function setPoint(k, pt, from) {
  S[k] = pt;
  if (pt && from !== 'init') {
    $('#journeys').scrollTop = 0;
    if (S.o && S.d) setSheet('normal');
  }
  if (!pt) { if (markers[k]) { map.removeLayer(markers[k]); delete markers[k]; } $(`#${k}q`).value = ''; return; }
  if (!markers[k]) {
    markers[k] = L.marker([pt.lat, pt.lon], { icon: pinIcon(k), draggable: true, keyboard: true, title: I.t(k === 'o' ? 'mk_o' : 'mk_d'), zIndexOffset: 1000 }).addTo(map);
    markers[k].on('dragend', () => { const ll = markers[k].getLatLng(), here = !!(S[k] && (S[k].here || S[k].name === '내 위치')); setPoint(k, { lon: ll.lng, lat: ll.lat, name: nearName(ll.lng, ll.lat), here }, 'drag'); });   // '내 위치' 핀을 옮겨도 기기 위치에서 온 점으로 봄(동을 보내지 않음)
  } else markers[k].setLatLng([pt.lat, pt.lon]);
  $(`#${k}q`).value = displayName(I.nt(pt.name || ''));
  store.set('mk_od', { o: S.o, d: S.d });
  if (from !== 'init') schedule();
}
let pickHint = null;
function startPick(k) {
  if (k && $('#app').classList.contains('expanded')) setSheet('normal');
  S.pick = S.pick === k ? null : k;
  document.querySelectorAll('[data-pick]').forEach((b) => b.classList.toggle('on', b.dataset.pick === S.pick));
  if (pickHint) { pickHint.remove(); pickHint = null; }
  if (S.pick) { pickHint = document.createElement('div'); pickHint.className = 'pickhint'; pickHint.textContent = I.t('pick', { o: S.pick === 'o' }); $('#map').appendChild(pickHint); }
  $('#map').style.cursor = S.pick ? 'crosshair' : '';
}
map.on('click', (e) => {
  const k = S.pick || (!S.o ? 'o' : !S.d ? 'd' : null);
  const pt = { lon: e.latlng.lng, lat: e.latlng.lat, name: nearName(e.latlng.lng, e.latlng.lat) };
  if (k) { setPoint(k, pt); if (S.pick) startPick(null); return; }
  // 출발지와 도착지가 다 있으면 고르게 함
  const pop = L.popup({ className: 'popx', closeButton: false }).setLatLng(e.latlng)
    .setContent(`<div class="pp"><b>${I.nm(pt.name, esc)}</b><div><button type="button" data-set="o">${I.t('here_o')}</button><button type="button" data-set="d">${I.t('here_d')}</button></div></div>`).openOn(map);
  pop.getElement().querySelectorAll('[data-set]').forEach((b) => b.addEventListener('click', () => { setPoint(b.dataset.set, pt); map.closePopup(); }));
});

// ---------------- 검색 ----------------
let IDX = null;
const KP = { 지하철역: 0, 동: 1, 역: 2, 'N버스 정류소': 3, 버스정류장: 4, 교차로: 5 };
async function loadSearch() {
  const j = await (await fetch('data/search.json')).json();
  const items = j.items.filter((r) => !/\(가상\)/.test(r[0]));     // 가상 정류소(노선 꺾임점)는 검색에서 뺌
  IDX = { kinds: j.kinds, items, low: items.map((r) => r[0].toLowerCase().replace(/\s+/g, '')) };
}
// 로마자로 찾기(한국어가 아닌 화면에서 라틴 글자로 찾을 때만): 이름마다 자동 로마자 키(js/i18n.js searchKeys), 처음 한 번 만듦
let ROMK = null;
function search(q, max = 9) {
  if (!IDX) return [];
  const s = q.toLowerCase().replace(/\s+/g, '');
  if (!s) return [];
  const rs = I.lang !== 'ko' && !/[가-힣ㄱ-ㅎㅏ-ㅣ]/.test(s) && /[a-z]/.test(s) ? I.normQuery(q) : '';
  if (rs && !ROMK) ROMK = IDX.items.map((r) => I.searchKeys(r[0]));
  const c = map.getCenter();
  const out = [];
  for (let i = 0; i < IDX.items.length; i++) {
    const n = IDX.low[i];
    let p = n === s ? 0 : n.startsWith(s) ? 1 : n.includes(s) ? 2 : -1;
    if (rs) for (const k of ROMK[i]) { const p2 = k === rs ? 0 : k.startsWith(rs) ? 1 : k.includes(rs) ? 2 : -1; if (p2 >= 0 && (p < 0 || p2 < p)) p = p2; }
    if (p < 0) continue;
    const r = IDX.items[i], kind = IDX.kinds[r[3]];
    const kp = KP[kind] ?? 6;
    const dist = Math.hypot((r[1] - c.lng) * 88, (r[2] - c.lat) * 110.5);   // km
    out.push([p * 100 + kp * 8 + Math.min(dist, 30) / 4 + n.length / 40, i]);
  }
  out.sort((a, b) => a[0] - b[0]);
  return out.slice(0, max).map(([, i]) => IDX.items[i]);
}
function nearName(lon, lat) {
  if (!IDX) return `지도에서 고른 곳`;
  let best = null, bd = 60;
  for (const r of IDX.items) {
    const d = Math.hypot((r[1] - lon) * 88000, (r[2] - lat) * 110540);
    if (d < bd) { bd = d; best = r; }
  }
  return best ? `${best[0]} 근처` : '지도에서 고른 곳';
}
function bindSearch(k) {
  const inp = $(`#${k}q`), ul = $(`#${k}sugg`);
  let list = [], cur = -1, tm = null;
  const render = () => {
    ul.innerHTML = list.map((r, i) => `<li role="option" data-i="${i}" aria-selected="${i === cur}"><span>${I.nm(r[0], esc)}${r[4] ? `<span class="a">${I.nm(r[4], esc)}</span>` : ''}</span><span class="k">${esc(I.kind(IDX.kinds[r[3]].replace('정류소', '정류장')))}</span></li>`).join('');
    ul.hidden = !list.length;
  };
  inp.addEventListener('focus', () => {
    if (!matchMedia('(max-width:760px)').matches) return;
    showSettings(null);
    $('#app').classList.add('typing');
    inp.select();
  });
  inp.addEventListener('blur', () => {
    clearTimeout(tm);
    $('#app').classList.remove('typing');
  });
  const choose = (r) => { list = []; render(); inp.blur(); setPoint(k, { lon: r[1], lat: r[2], name: r[0] }); map.setView([r[2], r[1]], Math.max(map.getZoom(), 15)); };
  inp.addEventListener('input', () => { clearTimeout(tm); tm = setTimeout(() => { list = search(inp.value); cur = list.length ? 0 : -1; render(); }, 120); });
  inp.addEventListener('keydown', (e) => {
    if (ul.hidden) return;
    if (e.key === 'ArrowDown') { cur = Math.min(list.length - 1, cur + 1); render(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { cur = Math.max(0, cur - 1); render(); e.preventDefault(); }
    else if (e.key === 'Enter' && !e.isComposing && cur >= 0) { choose(list[cur]); e.preventDefault(); }
    else if (e.key === 'Escape') { list = []; render(); }
  });
  ul.addEventListener('mousedown', (e) => { const li = e.target.closest('li'); if (li) { e.preventDefault(); choose(list[+li.dataset.i]); } });
  inp.addEventListener('blur', () => setTimeout(() => { list = []; render(); if (S[k]) inp.value = displayName(I.nt(S[k].name || '')); }, 150));
}
const displayName = value => String(value).replace(/\s*[\u00b7\u2014\u2013]\s*|\s+-\s+/g, ' ');
const esc = (s) => displayName(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// ---------------- 계산 요청 ----------------
const worker = new Worker('js/engine.js');
let reqId = 0; const pend = new Map();
worker.onmessage = (ev) => { const m = ev.data, p = pend.get(m.id); if (!p) return; pend.delete(m.id); m.ok ? p.res(m.res) : p.rej(new Error(m.err)); };
const call = (type, q) => new Promise((res, rej) => { const id = ++reqId; pend.set(id, { res, rej }); worker.postMessage({ id, type, q }); });
let ready = false, timer = null, seq = 0;
function schedule() { clearTimeout(timer); timer = setTimeout(run, 80); }
let anonAuto = false;   // 1분마다 다시 하는 계산과 쪽을 열 때 첫 계산은 익명 기록에 남기지 않음
let bndSeq = 0, bndKey = '';   // 시 경계 환승 안내(bndShow)
async function run() {
  const auto = anonAuto; anonAuto = false;
  syncTimes();
  if (!ready) return;
  $('#presets').hidden = !!(S.o || S.d);
  $('#app').classList.toggle('has-route', !!(S.o && S.d));
  $('#app').classList.toggle('one-point', !!S.o !== !!S.d);
  if (!S.o || !S.d) { ++seq; S.res = null; say(() => ''); clearResults(); return; }
  const sv = service(), my = ++seq;
  say(() => I.t('st_calc'));
  try {
    const r = await call('plan', { o: S.o, d: S.d, mode: S.mode, t: sv.t, day: sv.day, profile: S.profile, dawn: sv.dawn, alt: sv.alt ? { t: sv.alt.t, day: sv.alt.day, dawn: sv.alt.dawn } : null });
    if (my !== seq) return;
    const ok = JSON.stringify([S.o && [S.o.lon, S.o.lat], S.d && [S.d.lon, S.d.lat], S.mode, S.clock, S.date, S.dayOverride, S.profile]);
    if (ok !== openKey) { openKey = ok; S.open = false; }
    S.res = r; S.sel = 0; S.selAuto = true; S.altSel = {}; S.x = null; S.xMsg = ''; planDone = my;
    if (r.error) { status(r.error, true); clearResults(); return; }
    say(() => '');
    render();
    runExtra(sv);
    if (window.OwlRecs) OwlRecs.run(sv);   // 추천 귀가 시각(js/recs.js, features recs:false면 끔)
    anonNote(auto, false, sv);
  } catch (e) { const m = e.message.split('\n')[0]; say(() => I.t('st_err', { m }), true); console.error(e); }
}
// 익명 검색 기록(js/anonlog.js): 출발 및 도착 동, 30분 단위 시각, 밤 유형, 고른 카드의 수단만. upd = 카드 고르기나 체크(이미 남길 기록만 고침)
function anonNote(auto, upd, sv0) {
  if (!window.OwlAnon || !S.res || S.res.error || !S.o || !S.d) return;
  const sv = sv0 || service(), r = S.res, j = typeof S.sel === 'number' ? r.journeys[S.sel] : null, xc = typeof S.sel === 'string' && S.sel[0] === 'x' ? xCard(S.sel) : null;
  const md = j ? j.modes : S.sel === 'walk' ? ['walk'] : xc ? [...xc.kinds, ...xc.legs.filter((l) => l.type === 'ride').map((l) => l.mode)] : [];
  OwlAnon.note({ o: S.o, d: S.d, min: Math.floor(sv.t / 60), k: S.mode === 'arrive' ? 'arr' : 'dep', nt: nightType(r.usedPrev && sv.alt ? sv.alt.sdate : sv.sdate),
    md, ck: Object.keys(S.mm).filter((k) => S.mm[k]), auto, upd });
}
// 상태 줄: 언어를 바꾸면 다시 옮길 수 있게 글을 만드는 함수로 둠. status(글)는 엔진이나 브라우저가 낸 한국어 글: 아는 문장이면 옮김
let stLast = null;
function paintStatus() { if (!stLast) return; const el = $('#status'), t = stLast.f(); el.textContent = I.lang === 'ko' ? displayName(t) : t; el.classList.toggle('err', !!stLast.err); }
function say(f, err) { stLast = { f, err }; paintStatus(); }
function status(t, err) { say(() => I.msg(t), err); }
function clearResults() {
  routeBounds = null;
  $('#summary').innerHTML = ''; $('#results').innerHTML = ''; lyr.route.clearLayers(); lyr.alts.clearLayers(); $('#reqbox').hidden = true;
  bndSeq++; bndKey = ''; if ($('#bndBox')) $('#bndBox').innerHTML = '';
  xseq++; S.x = null; S.xMsg = ''; for (const id of ['#extra', '#extraTop']) { $(id).innerHTML = ''; $(id).hidden = true; }
}

// ---------------- 택시와 따릉이 연계(체크했을 때만 기본 경로를 먼저 보이고 뒤에 따로 계산) ----------------
let v7p = null, xseq = 0, planDone = 0, openKey = '';
// 경로 목록 펼치기: 머리글 오른쪽 위 단추(.hchev) 또는 머리글 아무 곳(안의 단추와 링크는 빼고)
function applyOpen() {
  $('#app').classList.toggle('rshut', !S.open);
  const b = document.querySelector('#summary .hchev');
  if (b) { b.setAttribute('aria-expanded', String(!!S.open)); b.setAttribute('aria-label', I.t(S.open ? 'r_hide' : 'r_show')); }
}
const xOn = () => S.mm.taxi || S.mm.bike;
async function runExtra(sv) {
  const my = ++xseq, ps = seq;
  S.x = null; S.xErr = false; S.xMsg = '';
  if (!xOn() || !S.res || S.res.error) { renderExtra(); return; }
  if (S.mode === 'arrive') { S.xMsg = '택시와 따릉이 연계는 출발 시각으로 찾을 때만 계산해요.'; renderExtra(); return; }
  S.xMsg = v7p ? '찾는 중…' : '택시와 따릉이 자료를 불러오는 중…(처음 한 번)';
  renderExtra();
  try {
    if (!v7p) v7p = call('loadV7').catch((e) => { v7p = null; throw e; });
    await v7p;
    if (my !== xseq || ps !== seq) return;
    if (S.xMsg !== '찾는 중…') { S.xMsg = '찾는 중…'; renderExtra(); }
    const sd = (sv || service()).sdate;
    // 워커는 마지막 plan(지금 보이는 기본 경로 결과)으로 계산함. 그사이 새 계산을 시작했으면 버림(ps)
    const x = await call('extra', { taxi: S.mm.taxi, bike: S.mm.bike, nt: { cur: nightType(sd), prev: nightType(addDays(sd, -1)) } });
    if (my !== xseq || ps !== seq) return;
    if (x.error) { S.xErr = true; S.xMsg = x.error === 'noWalk' ? '출발지나 도착지 근처에 걷는 길이 없어 계산하지 못했어요.' : `계산하지 못했어요(${String(x.error).split('\n')[0]})`; }
    else if (x.note === 'arrive') S.xMsg = '택시와 따릉이 연계는 출발 시각으로 찾을 때만 계산해요.';
    else { S.x = x; S.xMsg = ''; }
  } catch (e) {
    if (my !== xseq) return;
    S.xErr = true; S.xMsg = '계산 중 문제가 생겼어요: ' + e.message.split('\n')[0]; console.error(e);
  }
  // 처음 보여 주는 경로 = 펼쳤을 때 맨 위 카드. 따릉이 카드가 있고 이용자가 아직 고르지 않았으면 그것을 고름(머리글과 지도도 그 길)
  const tb = my === xseq ? topBikeI() : -1;
  if (tb >= 0) { if (S.selAuto && S.sel === 0) S.sel = `x${tb}`; else S.keepView = true; render(); return; }   // 머리글도 따릉이 카드로 바뀌므로 다시 그림
  renderExtra();
}
// 맨 위에 놓이는 따릉이 카드(택시 없는 연계 카드 가운데 첫째, renderExtra의 bikeI[0]과 같음)
const topBikeI = () => (S.x && S.x.cards ? S.x.cards.findIndex((c) => !c.legs.some((l) => l.type === 'taxi')) : -1);
const TAXI_C = '#ffb000', BIKE_C = '#2fd08a';
// 카드 꼬리표와 안내(js/i18n.js 'xt_', 'xn_' 키, 모르는 값은 뺌)
const XTAG = (t) => (I.has(`xt_${t}`) ? I.t(`xt_${t}`) : '');
const XNOTE = (n) => (I.has(`xn_${n}`) ? I.t(`xn_${n}`) : '');
const won = (n) => I.won(n);   // 한국어: '4,800원'
const wonR = (m) => I.wonR(m.lo, m.hi);
const km = (m) => `${(m / 1000).toFixed(1)}km`;
const stepRow = (t, b) => `<div class="step"><span class="t">${t}</span><span class="b">${b}</span></div>`;
const xCard = (k) => (!S.x ? null : k === 'xd' ? S.x.doorTaxi : S.x.cards[+k.slice(1)] || null);
// 노선 이름(지하철은 고른 언어로, 버스 번호는 그대로, 한글이 든 마을버스 번호는 lang="ko")과 이름(한국어 + 로마자)
const lineName = (l) => (l.mode === 'subway' ? I.line(l.name) : l.line);
const lineHtml = (l) => { const s = lineName(l); return I.lang !== 'ko' && /[가-힣]/.test(s || '') ? `<span lang="ko">${esc(s)}</span>` : esc(s); };
const nmE = (s) => I.nm(s, esc);
// 노선 보기: 버스 번호(카드의 번호 칸, 단계의 노선 이름)를 누르면 그 노선의 정류장 순서와 경로를 보여 줌(엔진 'line')
const LREF = [];
const lnAttr = (l) => (l && l.ri != null ? ` data-ln="${LREF.push(l) - 1}" title="${esc(I.t('ln_tip'))}"` : '');
function xBadges(c) {
  return c.legs.map((l) => l.type === 'ride' ? `<span class="r"${lnAttr(l)} style="background:${safeCol(l.color)};color:${inkOn(safeCol(l.color))}">${lineHtml(l)}</span>`
    : l.type === 'taxi' ? `<span class="x taxi">${I.t('xb_taxi', { d: dur(l.arr - l.board) })}</span>`
    : l.type === 'bike' ? `<span class="x bike">${I.t('xb_bike', { d: dur(l.rideSec) })}</span>`
    : `<span class="w">${I.t('walk_min', { n: Math.max(1, Math.round(((l.alts && l.alts[0] ? l.alts[0].sec : l.sec) || 0) / 60)) })}</span>`).join('');
}
// 못 잡거나 자전거가 없으면: 그 자리, 그 시각에서 택시와 따릉이 없이 다시 찾은 길
function fbText(f) {
  if (!f) return '';
  const what = I.t(f.what === 'taxi' ? 'fb_taxi' : f.alt ? 'fb_bike2' : 'fb_bike');
  // f.at: '출발지', '○○ 대여소', 정류소 이름(엔진이 정함)
  const bs = /^(.*) 대여소$/.exec(f.at || ''), at = bs && I.lang !== 'ko' ? I.t('bike_st', { x: nmE(bs[1]) }) : nmE(f.at);
  if (f.none) return `<span class="s warn">${I.t('fb_none', { what, t: hmD(f.tFail), at })}</span>`;
  const late = f.lateBy > 60 ? I.t('fb_late', { d: dur(f.lateBy) }) : I.t('fb_same');
  return `<span class="s${f.warn ? ' warn' : ''}">${I.t('fb_line', { what, t: hmD(f.tFail), at, transit: f.how === 'transit', arr: hmA(f.arrive), late })}</span>`;
}
// 따릉이 남은 자전거(실시간): 서버가 'bikes'를 알릴 때만(GET /api/bikes?no=2112,2116, 서버 data/api.json). '지금' 출발로 찾은 결과에서
//   대여가 지금부터 -10~+60분 안일 때. 정적 사이트(서버 없음)에서는 지난 밤 기록의 대여 가능 확률만 보임
let bikeLive = false;
if (window.OwlApi) OwlApi.caps().then((c) => { bikeLive = c.has('bikes'); });
const bikeNo = (name) => { const m = /^\s*(\d+)\s*\./.exec(name || ''); return m ? m[1] : null; };
function bikeLiveTag(l, alt) {
  if (!bikeLive || S.clock != null) return '';
  const d = l.tRent - service().t;
  if (d < -600 || d > 3600) return '';
  const nos = [bikeNo(l.rent.name), alt ? bikeNo(alt.name) : null].filter(Boolean);
  if (!nos.length) return '';
  setTimeout(fillBikeLive, 0);
  return `<br><span class="s bklive" data-bk="${nos.join(',')}" hidden></span>`;
}
const bikeCache = { t: 0, key: '', p: null };
function fillBikeLive() {
  document.querySelectorAll('.bklive:not([data-done])').forEach((el) => {
    el.dataset.done = '1';
    const key = el.dataset.bk;
    if (bikeCache.key !== key || Date.now() - bikeCache.t > 30000) {
      bikeCache.key = key; bikeCache.t = Date.now();
      bikeCache.p = fetch(`/api/bikes?no=${encodeURIComponent(key)}`, { cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer' })
        .then((r) => (r.ok ? r.json() : null)).catch(() => null);
    }
    bikeCache.p.then((j) => {
      if (!j || !j.st) return;
      const parts = key.split(',').map((n) => (j.st[n] && j.st[n].n != null ? I.t('bike_live_st', { no: n, n: j.st[n].n }) : '')).filter(Boolean);
      if (!parts.length) return;
      const at = new Date(j.at || Date.now());
      el.textContent = I.t('bike_live', { l: parts.join(', '), t: `${String(at.getHours()).padStart(2, '0')}:${String(at.getMinutes()).padStart(2, '0')}` });
      el.classList.toggle('warn', j.st[key.split(',')[0]] && j.st[key.split(',')[0]].n === 0);
      el.hidden = false;
    });
  });
}
function xdetails(c) {
  const rows = [];
  let t = c.leave;   // 첫 구간이 택시나 따릉이면 엔진이 그 구간을 이미 나서는 시각(c.leave)에 맞춰 다시 계산
  for (const l of c.legs) {
    if (l.type === 'walk') {
      if (l.role === 'transfer') { rows.push(stepRow(hmA(t), I.t('tr_walk', { d: dur(l.sec), from: nmE(l.fromName), to: nmE(l.toName), same: l.same }))); t += l.sec; continue; }
      const a = l.alts && l.alts[0], sec = a ? a.sec : l.sec, via = (a && a.via) || l.via;
      rows.push(stepRow(l.role === 'access' ? hmD(t) : hmA(t), `${I.t('walk_row', { access: l.role === 'access', via: I.via(via || '', esc), d: dur(sec), tgt: l.role === 'access' ? (via ? I.via(via, esc) : esc(I.t('stop'))) : esc(I.t('dest')) })}`));
      t += sec;
    } else if (l.type === 'ride') { rows.push(...rideRows(l, t)); t = l.arr; }
    else if (l.type === 'taxi') {
      const first = l.role === 'door' || l.role === 'access', last = l.role === 'egress' || l.role === 'door';
      if (l.walkToSec >= 30) rows.push(stepRow((first ? hmD : hmA)(t), I.t('taxi_walk', { d: dur(l.walkToSec), first, from: nmE(l.fromName) })));
      const hold = l.waitBoundary ? I.t('taxi_holdb', { t: hmD(l.board) }) : '';   // 할증이 내려가는 때까지 기다려 타는 택시만 그 시각을 밝힘(요금과 도착이 그 시각 기준)
      rows.push(stepRow(hmD(first ? l.hail : Math.max(l.hail, t + (l.walkToSec || 0))), I.t('taxi_hail', { first, from: nmE(l.fromName), hold })));   // 내린 시각보다 앞서 보이지 않게
      const f = l.fare, fast = '';   // fast와 아래 plan은 쓰지 않음(빈 글)
      const plan = '';
      rows.push(stepRow(hmA(l.arr), `${I.t('taxi_drop', { to: nmE(l.toName), km: km(l.lenM), w: wonR(f) })}${fast}${plan}`));
      t = l.arr;
      if (l.walkEndSec >= 30) rows.push(stepRow(hmA(t), I.t('walk_to', { d: dur(l.walkEndSec), to: nmE(l.toName) })));
      t += l.walkEndSec;
    } else if (l.type === 'bike') {
      if (l.walkASec >= 30) rows.push(stepRow((l.role === 'access' || l.role === 'door' ? hmD : hmA)(t), I.t('bike_walk', { d: dur(l.walkASec), st: nmE(l.rent.name) })));
      // 그 대여소에 자전거가 없을 때 갈 옆 대여소(엔진 fallback.alt, 이 카드의 첫 따릉이 구간)
      const alt = c.fallback && c.fallback.what === 'bike' && c.fallback.alt && l === c.legs.find((x) => x.type === 'bike') ? c.fallback.alt : null;
      const altTx = '';
      rows.push(stepRow(hmD(l.tRent), I.t('bike_rent', { st: nmE(l.rent.name), p: Math.round(l.rent.p * 100) }) + altTx + bikeLiveTag(l, alt)));
      rows.push(stepRow(hmA(l.tRet), I.t('bike_ret', { st: nmE(l.ret.name), d: dur(l.rideSec), km: l.rideM ? km(l.rideM) : '', alt: l.altExtra && !alt })));
      t = l.tRet + 60;
      if (l.walkCSec >= 30) rows.push(stepRow(hmA(t), I.t('walk_to', { d: dur(l.walkCSec), to: nmE(l.toName) })));
      t += l.walkCSec;
    }
  }
  rows.push(stepRow(hmA(c.arrive), I.t('arrive_b')));
  return `<div class="det">${rows.join('')}</div>`;
}
function xCardHtml(c, key, x, door) {
  const sel = S.sel === key;
  const tags = door ? [I.t('xt_cmp_taxi')] : (c.tags || []).map(XTAG).filter(Boolean);
  if (!door && c.src === 'door') tags.push(I.t(c.kinds[0] === 'taxi' ? 'xt_door_taxi' : 'xt_door_bike'));
  const money = c.kinds.includes('taxi') ? I.t('x_money_taxi', { both: c.kinds.includes('bike'), w: wonR(c.money) }) : I.t('x_money_bike');
  const ref = x.base || x.walkOnly, refName = I.t(x.base ? 'x_ref_transit' : 'x_ref_walk');
  let cmp = I.t('x_cmp_none');
  if (ref) cmp = I.t('x_cmp', { ref: refName, arr: hmA(ref.arrive), e: dur(ref.expo), dA: ref.arrive - c.arrive, dE: ref.expo - c.expo, sel });
  const fb = '';   // 쓰지 않음(빈 글)
  return `<div class="card${sel ? ' sel' : ''}${door ? ' door' : ''}" data-x="${key}" tabindex="0" role="button" aria-expanded="${sel}">
    <div class="h"><span class="tt">${hmD(c.leave)} → ${hmA(c.arrive)}</span><span class="dur">${dur(c.arrive - c.leave)}${tags.map((t, k) => `<span class="tag${k === 0 && !door ? ' best' : ''}">${esc(t)}</span>`).join('')}</span></div>
    <div class="legs">${xBadges(c)}</div>
    <div class="meta facts">${I.t('x_meta', { money, e: dur(c.expo), m: c.walkM.toLocaleString(), n: c.transfers, p: c.pSucc < 0.9 ? Math.round(c.pSucc * 100) : null, late: '' })}</div>
    <div class="cmp">${cmp}</div>${fb}
    ${sel ? xdetails(c) : ''}
  </div>`;
}
// 미충족 수요(아래 '미충족 수요 요청' 단추를 띄움): 대중교통이 제 몫을 못 하는 길:
//   ① 길이 없음 ② 어느 길이든 갈아타려고 밖에서 30분 넘게 기다림(출발지 대기는 빼고, 엔진이 첫 차에 맞춰 늦게 나서게 함)
//   ③ 첫차(04시 뒤 출발하는 지하철, 일반 버스)를 30분 넘게 기다려야만 갈 수 있음
//   택시나 따릉이를 켰으면 대중교통을 낀 연계 카드가 있을 때 충족. 다만 택시를 낀 카드는 (택시비 + 대중교통 요금)이 처음부터 끝까지
//   택시보다 쌀 때만(아니면 대중교통이 보탠 게 없음). 처음부터 끝까지 택시나 따릉이뿐이면 미충족. 걸어서 30분 안이면 띄우지 않음
// 대중교통 요금: 교통카드 일반, 갈아타면 기본요금 하나로 봄(거리 추가 요금은 뺌). 심야버스 2,500, 시내버스 1,500(서울시 2023.8.12 조정),
//   지하철 1,550(2025.6.28 조정), 반딧불이01 3,000(광역버스 기준, 서울시 2026.11 발표)
const PT_FARE = { nbus: 2500, fbus: 3000, abus: 1200, bus: 1500, subway: 1550 };   // abus = 새벽동행 자율주행(A160 1,200원, 나머지는 안정화 기간 무료: 높은 쪽)
function unmetWhy() {
  const r = S.res;
  if (!r || r.error) return '';
  if (r.walkOnly && r.walkOnly.sec <= 1800) return '';
  const js = r.journeys || [];
  const outWait = (j) => Math.max(0, ...j.waits.slice(1));
  // 첫차 쪽 운행: 밤으로 찾은 결과는 다음 날 04시(28시) 뒤, 아침(04~12시)으로 찾은 결과는 04시 뒤에 떠나는 N버스 아닌 차
  const m0 = (r.info || {}).morning ? 4 * 3600 : 28 * 3600;
  const morningRide = (l) => l.type === 'ride' && l.mode !== 'nbus' && l.mode !== 'fbus' && l.dep >= m0;
  const first = (j) => j.legs.some(morningRide) && j.leave - r.T0 > 1800;
  if (js.some((j) => outWait(j) <= 1800 && !first(j))) return '';
  let why = !js.length ? 'none' : js.every(first) ? 'first' : 'wait';
  const x = S.x;
  if (x && x.cards) {
    const all = x.doorTaxi ? [...x.cards, x.doorTaxi] : x.cards;
    const door = all.find((c) => !c.legs.some((l) => l.type === 'ride') && c.legs.some((l) => l.type === 'taxi'));
    const mid = (m) => (m.lo + m.hi) / 2;
    const ok = (c) => {
      const rides = c.legs.filter((l) => l.type === 'ride');
      if (!rides.length || rides.some(morningRide)) return false;
      if (!c.legs.some((l) => l.type === 'taxi')) return true;
      const pt = Math.max(...rides.map((l) => PT_FARE[l.mode] || PT_FARE.bus));
      return !!door && mid(c.money) + pt < mid(door.money);
    };
    if (all.some(ok)) return '';
    if (all.length) why = all.some((c) => c.legs.some((l) => l.type === 'ride')) ? 'taxicost' : 'taxionly';
  }
  return why;
}
function updateReq() {
  const why = unmetWhy();
  $('#reqbox').hidden = !why;
}
function renderExtra() {
  const el = $('#extra'), top = $('#extraTop');
  updateReq();
  const hide = (e) => { e.hidden = true; e.innerHTML = ''; };
  if (!xOn() || !S.res || S.res.error) { hide(el); hide(top); return; }
  // 택시나 따릉이를 써도 나은 경로가 없으면 칸째 숨김(안내 글도 두지 않음)
  if (S.x && !S.x.cards.length && !S.x.doorTaxi && !S.xMsg) { hide(el); hide(top); return; }
  // 순서: 따릉이를 쓴 경로(택시 없음)는 대중교통 결과 위, 택시를 쓴 경로는 맨 아래
  const x = S.x, bikeI = [], taxiI = [];
  if (x) x.cards.forEach((c, i) => (c.legs.some((l) => l.type === 'taxi') ? taxiI : bikeI).push(i));
  // 택시 카드는 택시를 덜 타는 것(버스 + 짧은 택시)부터, 처음부터 끝까지 택시는 맨 아래
  const taxiM = (c) => c.legs.reduce((s, l) => s + (l.type === 'taxi' ? (l.lenM || 0) : 0), 0);
  taxiI.sort((a, b) => taxiM(x.cards[a]) - taxiM(x.cards[b]));
  const info = '';
  if (bikeI.length) {
    top.hidden = false;
    top.innerHTML = `<h2>${I.t('x_h2', { what: I.t('xk_bike'), s: null })}</h2>` + bikeI.map((i) => xCardHtml(x.cards[i], `x${i}`, x, false)).join('') + info;
  } else hide(top);
  // 머리글에 따릉이 한 줄(.xbike)이 남아 있으면 지움
  const hero = $('#summary .hero');
  if (hero) { const old = hero.querySelector('.xbike'); if (old) old.remove(); }
  let h = '';
  if (S.xMsg) h += `<p class="xmsg${S.xErr ? ' err' : ''}">${esc(I.msg(S.xMsg))}</p>`;
  if (x) {
    h += taxiI.map((i) => xCardHtml(x.cards[i], `x${i}`, x, false)).join('');
    if (x.doorTaxi) h += xCardHtml(x.doorTaxi, 'xd', x, true);
    // x.notes는 화면에 쓰지 않음
    if (!bikeI.length) h += info;
  }
  if (!h) { hide(el); return; }
  const what = I.t(taxiI.length || (x && x.doorTaxi) ? 'xk_taxi' : S.mm.taxi && S.mm.bike ? 'xk_both' : S.mm.taxi ? 'xk_taxi' : 'xk_bike');
  el.hidden = false;
  el.innerHTML = `<h2>${I.t('x_h2', { what, s: null })}</h2>` + h;
}
// 잠깐 뜨는 알림(화면 아래, 6초)
let toastT = 0;
function toast(msg) {
  let el = document.getElementById('toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.setAttribute('role', 'status'); el.setAttribute('aria-live', 'polite'); document.body.appendChild(el); }
  el.textContent = msg; el.classList.add('on');
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('on'), 6000);
}

// ---------------- 결과 ----------------
// 자료의 노선 색은 #rrggbb일 때만 그대로 씀(아니면 회색): HTML style 속성에 넣기 때문
function safeCol(c) { return /^#[0-9a-f]{6}$/i.test(c || '') ? c : '#888888'; }
// 노선 색 위 글자: 흰 글씨와 검정 글씨 가운데 대비가 큰 쪽 (WCAG 대비 식)
function lumOf(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || ''); if (!m) return null;
  const v = parseInt(m[1], 16), lin = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(v >> 16) + 0.7152 * lin((v >> 8) & 255) + 0.0722 * lin(v & 255);
}
const contrast = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
function inkOn(hex) {
  const L = lumOf(hex); if (L == null) return '#fff';
  // 흰 글씨 대비가 4.5:1 이상이면 흰색(N버스 #2f6fec처럼 흰 4.56, 검정 4.61로 비슷해도 흰색), 아니면 대비가 큰 쪽
  return contrast(L, 1) >= 4.5 || contrast(L, 1) >= contrast(L, 0) ? '#fff' : '#000';
}
// 카드(밝은 바탕) 위 노선 색 글자: 대비 4.5:1이 안 되면 검은색 쪽으로 어둡게 (기준은 마우스를 올린 카드 #f3f7ff)
const textCache = new Map();
function textOn(hex) {
  if (textCache.has(hex)) return textCache.get(hex);
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || ''); let out = 'var(--ink)';
  if (m) {
    const v = parseInt(m[1], 16), c0 = [v >> 16, (v >> 8) & 255, v & 255], bgL = lumOf('#f3f7ff');
    for (let k = 0; k <= 20; k++) {
      const h = '#' + c0.map((c) => Math.round(c - c * (k / 20)).toString(16).padStart(2, '0')).join('');
      if (contrast(lumOf(h), bgL) >= 4.5) { out = h; break; }
    }
  }
  textCache.set(hex, out);
  return out;
}
function legBadges(j) {
  return j.legs.map((l) => l.type === 'ride'
    ? `<span class="r"${lnAttr(l)} style="background:${safeCol(l.color)};color:${inkOn(safeCol(l.color))}">${lineHtml(l)}</span>`
    : `<span class="w">${I.t('walk_min', { n: Math.max(1, Math.round(((l.alts && l.alts[0] ? l.alts[0].sec : l.sec)) / 60)) })}</span>`).join('');
}
function render() {
  const r = S.res, sv = service();
  const js = r.journeys;
  let h = '';
  const best = js[0];
  const li0 = r.info || {};   // 쓰지 않음
  curND = r.usedPrev && sv.alt ? sv.alt.sdate : sv.sdate;
  curNT = nightType(curND);
  const ahead = (x) => x != null && x > sv.t;   // 이미 지난 마감에는 달지 않음
  const nbKey = best && ahead(best.leave + 60) ? 'leave' : '';
  const nb = (k) => (window.OwlNotify && k === nbKey ? OwlNotify.btn(k) : '');   // 출발 알림 단추(js/notify.js), 하나만
  // 걸어서 가는 게 대중교통 첫 길보다 1분 넘게 먼저 닿으면 머리글에 알림(한 정거장 타고 되돌아 걷는 길을 '가장 빨리 가는 길'로 보이지 않게)
  const walkArr = S.mode !== 'arrive' && r.walkOnly && r.T0 != null ? r.T0 + r.walkOnly.sec : null;
  const walkFirst = !!best && walkArr != null && walkArr < best.arrive - 60;
  if (S.mode === 'arrive') {
    if (r.info.latest != null && best) h += `<div class="hero"><p class="k">${I.t('h_arrby', { t: hm(sv.t) })}</p><p class="big">${I.t('h_leaveat', { t: hmD(best.leave) })}</p><p class="line">${I.t('h_arrline', { dep: hmD(best.leave), arr: hmA(best.arrive), d: dur(best.arrive - best.leave), nb: nb('leave') })}</p></div>`;
    else h += `<div class="hero"><p class="k">${I.t('h_arrnone', { t: hm(sv.t) })}</p><p class="line warn">${I.t('h_arrnone2')}</p></div>`;
  } else if (best && topBikeI() >= 0) {
    // 따릉이 카드가 맨 위면 머리글도 그 길(펼쳤을 때 맨 위 카드와 같게)
    const xb = S.x.cards[topBikeI()];
    h += `<div class="hero"><p class="k">${I.t('h_depk', { now: sv.now, t: hm(sv.t), rec: true })}</p><p class="big">${I.t('h_depbig', { arr: hmA(xb.arrive), dep: hmD(xb.leave), nb: nb('leave') })}</p></div>`;
  } else if (best) {
    const lines = [];   // 쓰지 않음(늘 빈 목록)
    const li = r.info;   // 쓰지 않음
    const wmax = Math.max(0, ...best.waits);
    h += `<div class="hero"><p class="k">${I.t('h_depk', { now: sv.now, t: hm(sv.t), wf: walkFirst || S.mm.taxi })}</p><p class="big">${I.t('h_depbig', { arr: hmA(best.arrive), dep: hmD(best.leave), nb: nb('leave') })}</p>`
      + (walkFirst ? `<p class="line">${I.t('h_walkfirst', { t: hmA(walkArr), d: dur(r.walkOnly.sec), m: r.walkOnly.m.toLocaleString() })}</p>` : '')
      + lines.map((x) => `<p class="line">${x}</p>`).join('')
      + (wmax >= 30 * 60 ? `<p class="line warn">${I.t('h_wait', { d: dur(wmax) })}</p>` : '') + '</div>';
  } else {
    // 경로 없음 안내, 걷기만 가능한 경우(r.walkOnly)는 걷기 경고
    h += `<div class="hero"><p class="k">${I.t('h_nonek', { now: sv.now, t: hm(sv.t) })}</p>${r.walkOnly ? `<p class="line warn">${I.t('h_nonewalk')}</p>` : ''}</div>`;
  }
  $('#summary').innerHTML = h;
  const hero = $('#summary .hero');
  if (hero) hero.insertAdjacentHTML('afterbegin', '<button type="button" class="hchev" aria-controls="results"></button>');
  if (window.OwlRecs) OwlRecs.paint();
  if (window.OwlNotify) OwlNotify.targets({ base: r.usedPrev && sv.alt ? sv.alt.sdate : sv.sdate, from: S.o && S.o.name, to: S.d && S.d.name,
    sub: (r.info || {}).lastSubway, any: (r.info || {}).lastAny, leave: best && topBikeI() >= 0 ? S.x.cards[topBikeI()].leave : best ? best.leave : null });
  // 차편 카드
  const cards = js.map((j, i) => {
    const tags = [];
    const bikeFaster = topBikeI() >= 0 && S.x.cards[topBikeI()].arrive < j.arrive;   // 따릉이 카드가 더 일찍 닿으면 '대중교통 최단 시간'
    if (i === 0) tags.push(I.t(walkFirst || bikeFaster ? 'tag_ptfast' : 'tag_fast'));
    if (j.modes.length === 1 && j.modes[0] === 'subway') tags.push(I.t('tag_subonly'));
    if (j.modes.includes('nbus')) tags.push(I.t('tag_nbus'));
    if (j.modes.includes('fbus')) tags.push(I.t('tag_fbus'));
    if (j.modes.includes('abus')) tags.push(I.t('tag_abus'));
    if (j.modes.includes('bus')) tags.push(I.t('tag_bus'));
    if (j.lessWalk && i > 0) tags.push(I.t('tag_lesswalk'));
    return `<div class="card${i === S.sel ? ' sel' : ''}" data-j="${i}" tabindex="0" role="button" aria-expanded="${i === S.sel}">
      <div class="h"><span class="tt">${hmD(j.leave)} → ${hmA(j.arrive)}</span><span class="dur">${dur(j.arrive - j.leave)}${tags.map((t, k) => `<span class="tag${i === 0 && k === 0 ? ' best' : ''}">${t}</span>`).join('')}</span></div>
      <div class="legs">${legBadges(j)}</div>
      <div class="meta facts">${I.t('card_meta', { m: j.walkM.toLocaleString(), n: j.transfers, w: dur(j.waits.reduce((a, b) => a + b, 0)) })}</div>
      ${i === S.sel ? details(j, i) : ''}
    </div>`;
  });
  if (r.walkOnly) {
    const w = r.walkOnly, a = w.alts[0];
    cards.push(`<div class="card${S.sel === 'walk' ? ' sel' : ''}" data-j="walk" tabindex="0" role="button"><div class="h"><span class="tt">${I.t('walk_tt', { d: dur(a.sec) })}</span><span class="dur">${a.m.toLocaleString()}m</span></div>
      <div class="meta">${I.t('walk_same', { p: esc(profName(a.profile)), also: a.also.map((p) => profName(p)) })}</div>${S.sel === 'walk' ? walkDetails(w, 'walk') : ''}</div>`);
  }
  $('#results').innerHTML = cards.join('');
  applyOpen();
  renderExtra();
  draw();
  bndShow();
}
// 시 경계 환승 안내(js/boundary.js): 고른 경로의 마지막 N버스가 경계 거점에서 내리면 그 거점, 아니면 도착지 700m 안 경계 노선 정류소의 거점
const nbArsAt = (xy) => { const s = xy && CTX.nb.find((x) => Math.abs(x[1] - xy[0]) < 1e-6 && Math.abs(x[2] - xy[1]) < 1e-6); return s ? s[3] : null; };
function bndShow() {
  const el = $('#bndBox'), B = window.Boundary, r = S.res, my = ++bndSeq;
  if (!el) return;
  if (!B || !r || r.error || !S.d) { bndKey = ''; el.innerHTML = ''; return; }
  const sv = service(), date = r.usedPrev && sv.alt ? sv.alt.sdate : sv.sdate;
  const j = typeof S.sel === 'number' ? r.journeys[S.sel] : typeof S.sel === 'string' && S.sel[0] === 'x' ? xCard(S.sel) : null;
  const l = j ? (j.legs || []).filter((x) => x.mode === 'nbus' && x.toXY).pop() : null;
  const ars = l ? nbArsAt(l.toXY) : null, near = [S.d.lon, S.d.lat];
  B.load().then(() => {
    if (my !== bndSeq) return;
    let o = null;
    if (ars && B.hubOfStop(ars)) {                                                  // N버스 내린 정류소가 경계 거점
      o = { stop: ars, date, time: l.arr, route: l.line, near, compact: true };
      if (!B.compute(o).routes.length) delete o.near;                              // 도착지 쪽으로 가는 경기 버스가 없으면(도착지가 거점 쪽) 거점의 버스 모두
    } else {                                                                        // 도착지 700m 안 경계 노선 정류소
      const f = B.forPoint(near[0], near[1]);
      if (f.length) o = { stop: f[0].hub, date, near, compact: true };
    }
    const key = o ? JSON.stringify(o) : '';
    if (key === bndKey) return;
    bndKey = key;
    if (o) B.render(el, o); else el.innerHTML = '';
  }).catch(() => { if (my === bndSeq) { bndKey = ''; el.innerHTML = ''; } });
}
function altButtons(alts, key) {
  const sel = S.altSel[key] || 0, base = alts[0];
  return `<div class="walkalts">${alts.map((a, i) => {
    const d = Math.round((a.sec - base.sec) / 60);
    const names = [a.profile, ...a.also].sort((x, y) => (y === S.profile) - (x === S.profile)).map((p) => profName(p)).join(', ');
    const note = a.info.stairs ? I.t('alt_stairs', { n: a.info.stairs }) : '';
    return `<button type="button" class="walkalt${i === sel ? ' on' : ''}" data-alt="${key}:${i}"><span class="sw" style="background:${PCOL[a.profile]}"></span>
      <span>${names} <b>${a.m.toLocaleString()}m ${dur(a.sec)}</b>${i && d ? ` <span class="d">${I.t('alt_d', { s: d > 0 ? '+' : '', d })}</span>` : ''}${a.via ? ` <span class="d">${I.via(a.via, esc)}</span>` : ''}<br><span class="d">${note}</span></span></button>`;
  }).join('')}</div>`;
}
function walkDetails(w, key) {
  return `<div class="det">${altButtons(w.alts, key)}</div>`;
}
function rideRows(l, t) {
  const wait = Math.max(0, l.dep - t);
  const last = l.next.length ? '' : `<br><span class="s">${I.t(l.mode === 'subway' ? 'last_sub' : 'last_bus').replace(/^[,\s·・]+/, '')}</span>`;
  // 밤에 차가 적게 기록되는 일반 버스 정류소(앞뒤 정류소는 보통)는 손을 들거나 벨을 미리 누르라고 안내
  const fewB = l.fewFrom ? I.t('few_from') : '';
  const fewA = l.fewTo ? I.t('few_to') : '';
  const arrq = l.mode === 'nbus' && window.OwlArrival ? OwlArrival.html(l, S.clock == null) : '';   // 서버가 있으면 실시간 도착(js/arrival.js)
  const fc = l.mode === 'nbus' && window.OwlCrowdFc ? OwlCrowdFc.html(l, curND, curNT) : '';      // 선택 모듈(window.OwlCrowdFc)이 있을 때만, 이 저장소에는 없어 늘 빈 값
  return [`<div class="step"><span class="t">${hmD(l.dep)}</span><span class="b">${I.t('ride_board', { line: `<b class="lnk"${lnAttr(l)} role="button" tabindex="0" style="color:${textOn(l.color)}">${lineHtml(l)}</b>`, from: nmE(l.fromName), w: wait >= 600 ? dur(wait) : '' })}${last}${arrq}${crowdHist(l)}${fc}${fewB}</span></div>`,
    `<div class="step"><span class="t">${hmA(l.arr)}</span><span class="b">${I.t('ride_alight', { to: nmE(l.toName), few: fewA })}</span></div>`];
}
function details(j, ji) {
  let t = j.leave;
  const rows = [];
  const T0 = S.res && S.res.T0 != null ? S.res.T0 : service().t;
  j.legs.forEach((l, li) => {
    if (l.type === 'walk') {
      const key = `${ji}-${li}`;
      if (l.role === 'transfer') { rows.push(`<div class="step"><span class="t">${hmA(t)}</span><span class="b">${I.t('tr_walk', { d: dur(l.sec), from: nmE(l.fromName), to: nmE(l.toName), same: l.same })}</span></div>`); t += l.sec; return; }
      const alts = l.alts || [];
      const a = alts[S.altSel[key] || 0];
      const sec = a ? a.sec : l.sec;
      const tgt = l.role === 'access' ? I.via((a && a.via) || l.via, esc) : esc(I.t('dest'));
      let warn = '';
      if (l.role === 'access' && a && alts[0] && a !== alts[0]) {
        // 더 오래 걷는 길을 고르면 그만큼 일찍 나서야 같은 차를 탐
        const more = a.sec - alts[0].sec;
        if (more > 0) {
          t = j.leave - more;
          // 출발 시각을 정한 계산에서만 '놓칠 수 있어요'(도착 시각으로 찾은 길은 나서는 시각을 당기면 됨)
          warn = I.t(S.mode !== 'arrive' && t < T0 - 30 ? 'warn_miss' : 'warn_early', { d: dur(more), t: hmD(t) });
        }
      }
      rows.push(`<div class="step"><span class="t">${l.role === 'access' ? hmD(t) : hmA(t)}</span><span class="b">${I.t('walk_row', { access: l.role === 'access', via: I.via((a && a.via) || l.via, esc), d: dur(sec), tgt })}${warn}</span></div>`);   // 걷는 길 다른 안(큰길 우선, 계단 회피 …) 목록은 두지 않음: 길은 경로 옵션에서 고름
      t += sec;
    } else {
      rows.push(...rideRows(l, t));
      t = l.arr;
    }
  });
  rows.push(`<div class="step"><span class="t">${hmA(t)}</span><span class="b">${I.t('arrive_b')}</span></div>`);
  if (S.profile === 'nostairs' && j.modes.includes('subway')) rows.push(I.t('note_nostairs'));
  return `<div class="det">${rows.join('')}</div>`;
}
function draw() {
  lyr.route.clearLayers(); lyr.alts.clearLayers();
  const r = S.res; if (!r) { if (window.OwlBusPos) OwlBusPos.show(map, []); return; }
  const bounds = [];
  const addWalk = (alts, key) => {
    const sel = S.altSel[key] || 0;
    alts.forEach((a, i) => {
      const ll = a.geom.map(([x, y]) => [y, x]); bounds.push(...ll);
      if (i === sel) L.polyline(ll, { color: PCOL[a.profile], weight: 6, opacity: 0.95, dashArray: '2 9', lineCap: 'round' }).addTo(lyr.route);
      else L.polyline(ll, { color: PCOL[a.profile], weight: 3, opacity: 0.55, dashArray: '1 7' }).bindTooltip(`${profName(a.profile)} ${a.m}m ${dur(a.sec)}`, { sticky: true, className: 'lbltip' }).addTo(lyr.alts);
    });
  };
  if (S.sel === 'walk' && r.walkOnly) addWalk(r.walkOnly.alts, 'walk');
  // html = 이미 이스케이프한 글(이름은 I.nm)
  const dot = (xy, col, html) => L.circleMarker([xy[1], xy[0]], { radius: 6, color: '#ffffff', weight: 2, fillColor: col, fillOpacity: 1 })
    .bindTooltip(html, { permanent: map.getZoom() >= 14, direction: 'right', className: 'lbltip' }).addTo(lyr.route);
  // 굵은 선(어두운 테두리 + 색)
  const thick = (geom, col) => {
    const ll = geom.map(([x, y]) => [y, x]); bounds.push(...ll);
    L.polyline(ll, { color: '#ffffff', weight: 10, opacity: 0.8 }).addTo(lyr.route);
    L.polyline(ll, { color: col, weight: 6, opacity: 1 }).addTo(lyr.route);
  };
  const drawRide = (l) => {
    thick(l.geom, l.color);
    [[l.fromXY, I.t('dot_board', { line: esc(lineName(l)), t: hmD(l.dep), from: nmE(l.fromName) })], [l.toXY, I.t('dot_alight', { t: hmA(l.arr), to: nmE(l.toName) })]].forEach(([xy, html]) => dot(xy, l.color, html));
  };
  const thinWalk = (w) => { if (w && w.geom && w.geom.length > 1) { const ll = w.geom.map(([x, y]) => [y, x]); bounds.push(...ll); L.polyline(ll, { color: '#c9d1ee', weight: 3, dashArray: '2 6' }).addTo(lyr.route); } };
  const j = typeof S.sel === 'number' ? r.journeys[S.sel] : null;
  if (j) {
    j.legs.forEach((l, li) => {
      if (l.type === 'walk') { if (l.alts && l.alts.length) addWalk(l.alts, `${S.sel}-${li}`); else if (l.geom) L.polyline(l.geom.map(([x, y]) => [y, x]), { color: '#c9d1ee', weight: 3, dashArray: '2 6' }).addTo(lyr.route); return; }
      drawRide(l);
    });
  }
  // 택시와 따릉이 카드: 택시는 노란 굵은 선, 따릉이는 대여소 사이 곧은 점선(실제 자전거 길이 아님)
  const xc = typeof S.sel === 'string' && S.sel[0] === 'x' ? xCard(S.sel) : null;
  if (xc) {
    xc.legs.forEach((l, li) => {
      if (l.type === 'walk') { if (l.alts && l.alts.length) addWalk(l.alts.slice(0, 1), `${S.sel}-${li}`); return; }
      if (l.type === 'ride') { drawRide(l); return; }
      thinWalk(l.walkTo); thinWalk(l.walkFrom);
      if (l.type === 'taxi' && l.geom && l.geom.length > 1) {
        thick(l.geom, TAXI_C);
        dot(l.geom[0], TAXI_C, I.t('taxi_dot_b', { t: hmD(l.board), at: I.t('near', { x: nmE(l.fromName) }) }));
        dot(l.geom[l.geom.length - 1], TAXI_C, I.t('taxi_dot_d', { t: hmA(l.arr), at: I.t('near', { x: nmE(l.toName) }) }));
      } else if (l.type === 'bike') {
        const ll = l.geom.map(([x, y]) => [y, x]); bounds.push(...ll);
        L.polyline(ll, l.roadGeom ? { color: BIKE_C, weight: 5, opacity: 0.95, lineJoin: 'round' } : { color: BIKE_C, weight: 5, opacity: 0.95, dashArray: '10 8' }).addTo(lyr.route);
        dot(l.rent.xy, BIKE_C, I.t('bike_dot_r', { t: hmD(l.tRent), st: nmE(l.rent.name) }));
        dot(l.ret.xy, BIKE_C, I.t('bike_dot_t', { t: hmA(l.tRet), st: nmE(l.ret.name) }));
      }
    });
  }
  // 탈 버스 노선의 차 위치: 선택 모듈(OwlBusPos)이 있을 때만, 이 저장소에는 없음
  const rides = (j ? j.legs : xc ? xc.legs.filter((l) => l.type === 'ride') : []).filter((l) => l.type !== 'walk' && (l.mode === 'nbus' || l.mode === 'bus'));
  if (window.OwlBusPos) OwlBusPos.show(map, rides, { now: S.clock == null });
  if (S.o) bounds.push([S.o.lat, S.o.lon]); if (S.d) bounds.push([S.d.lat, S.d.lon]);
  routeBounds = bounds.length > 1 ? L.latLngBounds(bounds) : null;
  if (lineOpen) { map.removeLayer(lyr.route); map.removeLayer(lyr.alts); S.keepView = false; return; }   // 노선 보기 중에는 경로를 숨겨 둠
  if (!S.keepView) fitRoute();
  S.keepView = false;
}
// ---- 노선 보기(네이버 지도처럼) ----
var lineOpen = null;   // var: draw()가 먼저 불려도 undefined로 읽히게
const lyrLine = L.layerGroup();
const lineEl = document.createElement('section');
lineEl.id = 'lineView'; lineEl.className = 'linev'; lineEl.hidden = true; lineEl.setAttribute('role', 'dialog');
document.body.appendChild(lineEl);
function placeLine() {
  const p = $('#panel'), r = p.getBoundingClientRect(), mob = getComputedStyle(p).display === 'contents' || r.width < 10;
  lineEl.classList.toggle('m', mob);
  if (mob) { lineEl.style.left = lineEl.style.top = lineEl.style.width = lineEl.style.height = ''; return; }
  Object.assign(lineEl.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
}
async function openLine(l) {
  if (!l || l.ri == null) return;
  let info = null;
  try { info = await call('line', { ri: l.ri }); } catch (e) { info = null; }
  if (!info || !info.stops || !info.stops.length) return;
  const st = info.stops, iF = st.findIndex((s) => s.id === l._from);
  const iT = iF >= 0 ? st.findIndex((s, i) => i > iF && s.id === l._to) : -1;
  const col = safeCol(info.color || l.color), ink = inkOn(col);
  const cls = (i) => (i === iF ? 'on' : i === iT ? 'off' : iF >= 0 && iT >= 0 && i > iF && i < iT ? 'mid' : iF >= 0 && iT >= 0 ? 'dim' : '');
  const tag = (i) => (i === iF || i === iT ? `<span class="tg" style="background:${col};color:${ink}">${I.t(i === iF ? 'ln_board' : 'ln_alight')}</span>` : '');
  lineEl.setAttribute('aria-label', I.t('ln_tip'));
  lineEl.innerHTML = `<div class="lv-h"><button type="button" class="lv-x" aria-label="${esc(I.t('ln_close'))}">&#8592;</button>`
    + `<span class="r" style="background:${col};color:${ink}">${lineHtml(l)}</span>`
    + `<span class="lv-d">${nmE(st[0].name)} &#8594; ${nmE(st[st.length - 1].name)}<small>${I.t('ln_n', { n: st.length, sub: info.mode === 'subway' })}</small></span></div>`
    + `<ol class="lv-st" style="--lc:${col}">${st.map((s, i) => `<li class="${cls(i)}" data-i="${i}"><span class="nm">${nmE(s.name)}</span>${tag(i)}</li>`).join('')}</ol>`;
  lineOpen = { l, info };
  placeLine();
  lineEl.hidden = false;
  map.removeLayer(lyr.route); map.removeLayer(lyr.alts);
  lyrLine.clearLayers(); lyrLine.addTo(map);
  const ll = (info.geom || []).map(([x, y]) => [y, x]);
  if (ll.length > 1) { L.polyline(ll, { color: '#ffffff', weight: 10, opacity: 0.85 }).addTo(lyrLine); L.polyline(ll, { color: col, weight: 6, opacity: 1 }).addTo(lyrLine); }
  st.forEach((s, i) => {
    const key = i === iF || i === iT;
    const m = L.circleMarker([s.lat, s.lon], { radius: key ? 8 : 3.5, color: col, weight: key ? 3 : 1.5, fillColor: key ? col : '#ffffff', fillOpacity: 1 })
      .bindTooltip(`${nmE(s.name)}${key ? `, ${I.t(i === iF ? 'ln_board' : 'ln_alight')}` : ''}`, { permanent: key, direction: 'top', className: 'lbltip' });
    m.on('click', () => { const li = lineEl.querySelector(`li[data-i="${i}"]`); if (li) li.scrollIntoView({ block: 'center', behavior: 'smooth' }); });
    m.addTo(lyrLine);
  });
  const pts = ll.length > 1 ? ll : st.map((s) => [s.lat, s.lon]);
  const mr = $('#map').getBoundingClientRect(), cover = lineEl.classList.contains('m') ? Math.max(0, mr.bottom - lineEl.getBoundingClientRect().top) : 0;   // 휴대폰: 아래 판이 가리는 만큼 비움
  map.fitBounds(L.latLngBounds(pts), { paddingTopLeft: [30, 30], paddingBottomRight: [30, 30 + cover], maxZoom: 15, animate: false });
  const on = lineEl.querySelector('li.on'); if (on) on.scrollIntoView({ block: 'center' });
  const x = lineEl.querySelector('.lv-x'); if (x) x.focus({ preventScroll: true });
}
function closeLine() {
  if (!lineOpen) return;
  lineOpen = null; lineEl.hidden = true;
  map.removeLayer(lyrLine); lyr.route.addTo(map); lyr.alts.addTo(map);
  fitRoute();
}
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('[data-ln]');
  if (!b) return;
  e.preventDefault(); e.stopPropagation();
  openLine(LREF[+b.dataset.ln]);
}, true);
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && lineOpen) { closeLine(); return; }
  if (e.key === 'Enter' && e.target && e.target.matches && e.target.matches('[data-ln]')) { e.preventDefault(); e.stopPropagation(); openLine(LREF[+e.target.dataset.ln]); }
}, true);
lineEl.addEventListener('click', (e) => {
  if (e.target.closest('.lv-x')) { closeLine(); return; }
  const li = e.target.closest('li[data-i]');
  if (li && lineOpen) { const s = lineOpen.info.stops[+li.dataset.i]; map.setView([s.lat, s.lon], Math.max(map.getZoom(), 16), { animate: true }); }
});
window.addEventListener('resize', () => { if (lineOpen) placeLine(); });
$('#results').addEventListener('click', (e) => {
  const alt = e.target.closest('[data-alt]');
  if (alt) { const [k, i] = alt.dataset.alt.split(':'); S.altSel[k] = +i; S.keepView = true; render(); e.stopPropagation(); return; }
  if (e.target.closest('.det')) return;
  const c = e.target.closest('.card'); if (!c) return;
  S.sel = c.dataset.j === 'walk' ? 'walk' : +c.dataset.j; S.selAuto = false; render(); anonNote(false, true);
});
$('#results').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.classList.contains('card')) e.target.click(); });
$('#summary').addEventListener('click', (e) => {
  const b = e.target.closest('.xbike [data-x]'); if (!b) return;
  e.stopPropagation(); S.open = true; S.sel = b.dataset.x; S.selAuto = false; render(); anonNote(false, true);
  toast(I.t('bike_safety'));
});
for (const id of ['#extra', '#extraTop']) {
  $(id).addEventListener('click', (e) => {
    if (e.target.closest('.det')) return;
    const c = e.target.closest('[data-x]'); if (!c) return;
    S.sel = c.dataset.x; S.selAuto = false; render(); anonNote(false, true);
    const xc = xCard(S.sel);
    if (xc && xc.legs.some((l) => l.type === 'bike')) toast(I.t('bike_safety'));
  });
  $(id).addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.classList.contains('card')) e.target.click(); });
}
// 택시와 따릉이 체크: 이 기기에 기억. 지금 보이는 기본 경로 결과가 최신이면 택시와 따릉이만 다시 계산
function setMM() {
  S.mm = { taxi: $('#mmTaxi').checked, bike: $('#mmBike').checked };
  store.set('mk_mm', S.mm); syncTimes();
  if (typeof S.sel === 'string' && S.sel[0] === 'x') { S.sel = 0; S.selAuto = true; }
  S.x = null; S.xMsg = '';   // 앞 옵션의 따릉이 카드로 머리글을 그리지 않게(따릉이를 꺼도 '도착 예정'이 그대로 남지 않도록)
  if (!S.res || S.res.error) { renderExtra(); return; }
  if (planDone === seq) { render(); runExtra(); }
  anonNote(false, true);
}
$('#mmTaxi').addEventListener('change', setMM);
$('#mmBike').addEventListener('change', setMM);

// ---------------- 입력 묶기 ----------------
function showSettings(id) {
  $('#app').classList.toggle('editing', !!id);
  for (const btn of document.querySelectorAll('.tools button')) {
    btn.setAttribute('aria-expanded', String(btn.id === id));
    document.getElementById(btn.getAttribute('aria-controls')).hidden = btn.id !== id;
  }
}
for (const btn of document.querySelectorAll('.tools button')) {
  btn.onclick = () => showSettings(btn.getAttribute('aria-expanded') === 'true' ? null : btn.id);
}
document.querySelectorAll('.done').forEach(b => b.onclick = () => showSettings(null));
const panel = $('#panel'), sheet = $('#sheet');
function setSheet(mode) {
  $('#app').classList.toggle('expanded', mode === 'expanded');
  $('#app').classList.toggle('folded', mode === 'folded');
  if (mode === 'folded') showSettings(null);
  const folded = mode === 'folded';
  panel.scrollTop = 0; $('#journeys').scrollTop = 0;
  sheet.setAttribute('aria-expanded', String(!folded));
  sheet.setAttribute('aria-label', folded || mode === 'expanded' ? '검색창 열기' : '지도 넓게 보기');
}
let dragY;
sheet.onpointerdown = e => { dragY = e.clientY; sheet.setPointerCapture(e.pointerId); };
sheet.onpointerup = e => {
  const delta = e.clientY - dragY;
  const expanded = $('#app').classList.contains('expanded');
  const folded = $('#app').classList.contains('folded');
  if (Math.abs(delta) < 15) return;
  e.preventDefault();
  setSheet(delta < 0 ? (folded ? 'normal' : 'expanded') : (expanded ? 'normal' : 'folded'));
  sheet.dataset.dragged = '1';
};
sheet.addEventListener('pointerdown', () => delete sheet.dataset.dragged);
sheet.onclick = e => {
  if (e.detail && sheet.dataset.dragged) return;
  setSheet($('#app').matches('.folded,.expanded') ? 'normal' : 'folded');
};

window.closePanel = () => {
  if (document.activeElement.matches('input[type=search]')) document.activeElement.blur();
  else if (S.pick) startPick(null);
  else if ($('#app').classList.contains('editing')) showSettings(null);
  else if ($('#app').matches('.expanded,.folded')) setSheet('normal');
  else if ($('#journeys').scrollTop > 0) $('#journeys').scrollTop = 0;
  else return false;
  return true;
};

$('#reset').onclick = () => {
  if(S.pick) startPick(S.pick);
  setPoint('o', null); setPoint('d', null); store.set('mk_od', null);
  S.mode = 'depart'; S.date = S.clock = S.dayOverride = null;
  showSettings(null); setSheet('normal'); map.closePopup(); run();
};
bindSearch('o'); bindSearch('d');
document.querySelectorAll('[data-pick]').forEach((b) => b.addEventListener('click', () => startPick(b.dataset.pick)));
$('#swap').addEventListener('click', () => { const o = S.o, d = S.d; setPoint('o', d, 'init'); setPoint('d', o, 'init'); schedule(); });
// 공개 모드: data/features.json이 {"geo": false}면 '내 위치' 단추를 숨기고 navigator.geolocation을 부르지 않음.
// 파일이 없거나 못 읽으면 켬(로컬 개발, serve.py). 공개 빌드는 이 파일을 넣음.
let geoOn = false;
$('#me').hidden = true;
fetch('data/features.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null)
  .then((f) => { geoOn = !(f && f.geo === false); $('#me').hidden = !geoOn; });
// '내 위치'를 처음 누르면 위치 이용 동의 창(목적, 항목, 보관, 거부 권리, 위치기반서비스 이용약관 링크)을 띄우고, 동의한 때에만 기기 위치를 부름.
// 동의는 이 기기에만 남김(mk_locok). 기기나 브라우저의 위치 허용 창은 그 뒤에 따로 뜸.
function locDialog() {
  let d = document.getElementById('locdlg');
  if (!d) {
    d = document.createElement('dialog'); d.id = 'locdlg'; d.className = 'reqdlg';
    d.addEventListener('click', (e) => {
      const b = e.target.closest('[data-lc]');
      if (b) { d.close(); if (b.dataset.lc === 'ok') { store.set('mk_locok', { at: new Date().toISOString().slice(0, 10) }); locate(); } }
      else if (e.target === d) d.close();
    });
    document.body.appendChild(d);
  }
  const terms = [1, 2, 3, 4].map((i) => `<dt>${I.t('lc_k' + i)}</dt><dd>${I.t('lc_v' + i)}</dd>`).join('');
  d.setAttribute('aria-labelledby', 'locdlg-h');
  d.innerHTML = `<h2 id="locdlg-h">${I.t('lc_title')}</h2><dl>${terms}</dl><p class="pol">${I.t('lc_pol')}</p>`
    + `<div class="opts"><button type="button" data-lc="ok" class="pri">${I.t('lc_ok')}</button><button type="button" data-lc="no">${I.t('rq_no')}</button></div>`;
  if (d.showModal) d.showModal(); else if (confirm(I.t('lc_title'))) { store.set('mk_locok', { at: new Date().toISOString().slice(0, 10) }); locate(); }
}
$('#me').addEventListener('click', () => {
  if (!geoOn) return;
  if (!navigator.geolocation) { say(() => I.t('st_geo_none'), true); return; }
  if (store.get('mk_locok')) locate(); else locDialog();
});
function locate() {
  say(() => I.t('st_geo_wait'));
  navigator.geolocation.getCurrentPosition((p) => { setPoint('o', { lon: p.coords.longitude, lat: p.coords.latitude, name: '내 위치', here: true }); map.setView([p.coords.latitude, p.coords.longitude], 16); },
    () => say(() => I.t('st_geo_fail'), true), { enableHighAccuracy: true, timeout: 8000 });
}
const toMin = (v) => { const [h, m] = v.split(':').map(Number); return h * 60 + m; };
$('#tdep').addEventListener('change', (e) => { if (!e.target.value) return; S.mode = 'depart'; S.clock = toMin(e.target.value); if (!S.date) S.date = nowParts().date; schedule(); });
$('#tarr').addEventListener('change', (e) => { if (!e.target.value) return; S.mode = 'arrive'; S.clock = toMin(e.target.value); if (!S.date) S.date = nowParts().date; schedule(); });
$('#date').addEventListener('change', (e) => { if (!e.target.value) return; S.date = e.target.value; if (S.clock == null) S.clock = nowParts().clock; schedule(); });
$('#now').addEventListener('click', () => { S.mode = 'depart'; S.clock = null; S.date = null; S.dayOverride = null; schedule(); });
document.querySelectorAll('#dayseg button').forEach((b) => b.addEventListener('click', () => { S.dayOverride = b.dataset.day === service().auto ? null : b.dataset.day; schedule(); }));
document.querySelectorAll('#prof button').forEach((b) => b.addEventListener('click', () => {
  S.profile = b.dataset.p; document.querySelectorAll('#prof button').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); schedule();
}));
$('#summary').addEventListener('click', (e) => {
  if (!e.target.closest('.hero')) return;
  if (e.target.closest('a, input, select, summary, .ntpick') || (e.target.closest('button') && !e.target.closest('.hchev'))) return;
  S.open = !S.open; applyOpen();
});
// 미충족 수요 요청: 누르면 개인정보 수집 및 이용 동의 창(목적, 항목, 보유 기간, 거부 권리)을 띄우고, 동의한 경우에만 남김
function reqDialog() {
  let d = document.getElementById('reqdlg');
  if (!d) {
    d = document.createElement('dialog'); d.id = 'reqdlg'; d.className = 'reqdlg';
    d.addEventListener('click', (e) => {
      const b = e.target.closest('[data-rq]');
      if (b) { d.close(); if (b.dataset.rq === 'ok') saveReq(); }
      else if (e.target === d) d.close();            // 바깥(뒤 배경)을 누르면 닫음
    });
    document.body.appendChild(d);
  }
  const terms = [['an_k1', 'rq_v1'], ['an_k2', 'rq_v2'], ['an_k3', 'an_v3'], ['an_k4', 'rq_v4']].map(([k, v]) => `<dt>${I.t(k)}</dt><dd>${I.t(v)}</dd>`).join('');
  d.setAttribute('aria-labelledby', 'reqdlg-h');
  d.innerHTML = `<h2 id="reqdlg-h">${I.t('rq_title')}</h2><p class="lead">${I.t('rq_lead')}</p><dl>${terms}</dl><p class="pol">${I.t('rq_pol')}</p>`
    + `<div class="opts"><button type="button" data-rq="ok" class="pri">${I.t('rq_ok')}</button><button type="button" data-rq="no">${I.t('rq_no')}</button></div>`;
  if (d.showModal) d.showModal(); else if (confirm(I.t('rq_title'))) saveReq();
}
// 요청은 이 기기에만 둠(서버로 보내지 않음). 동의 창의 보유 기간대로 요청한 때(at, UTC)부터 90일이 지난 건은 지움(열 때와 저장할 때)
function keepReq(l) { const cut = Date.now() - 90 * 864e5; return (Array.isArray(l) ? l : []).filter((r) => !(r && r.at && Date.parse(String(r.at).slice(0, 16) + 'Z') < cut)); }
{ const l = store.get('mk_req'); if (Array.isArray(l) && keepReq(l).length !== l.length) store.set('mk_req', keepReq(l)); }
function saveReq() {
  const sv = service(), list = keepReq(store.get('mk_req'));
  const g = (p) => p ? [Math.round(p.lon * 400) / 400, Math.round(p.lat * 400) / 400] : null;     // 약 250m 칸으로만
  const half = (t) => hm(Math.floor(t / 1800) * 1800);                                              // 시각도 30분 단위로
  const at = new Date(); at.setMinutes(at.getMinutes() < 30 ? 0 : 30, 0, 0);                       // 요청한 때도 30분 단위로
  list.push({ o: g(S.o), d: g(S.d), t: half(sv.t), day: sv.day, at: at.toISOString().slice(0, 16) });
  toast(store.set('mk_req', list) ? I.t('req_done') : I.t('req_blocked'));
}
$('#req').addEventListener('click', reqDialog);
setInterval(() => { if (S.clock == null && ready) { const before = $('#thint').textContent; syncTimes(); if ($('#thint').textContent !== before) { anonAuto = true; schedule(); } } }, 30000);

// ---------------- 지도 위 역, 정류소 ----------------
const CTX = { nb: [], st: [], layer: L.layerGroup().addTo(map) };
function drawContext() {
  CTX.layer.clearLayers();
  const z = map.getZoom(), b = map.getBounds().pad(0.1);
  if (z >= 14) for (const [n, x, y, lines] of CTX.st) {
    if (!b.contains([y, x])) continue;
    L.circleMarker([y, x], { radius: z >= 15 ? 6 : 4, color: '#3682d9', weight: 2, fillColor: '#ffffff', fillOpacity: 1, interactive: true })
      .bindTooltip(`${nmE(n)}${lines ? ` (${esc(I.lines(lines))})` : ''}`, { permanent: z >= 15, direction: 'top', offset: [0, -6], className: 'lbltip' }).addTo(CTX.layer);
  }
  if (z >= 16) { let k = 0; const fnt = window.OwlArrival ? nightType(service().sdate) : null; for (const [n, x, y, ars] of CTX.nb) {
    if (!b.contains([y, x]) || k++ > 400) continue;
    const fp = fnt && ars ? OwlArrival.firstText(ars, fnt) : '';   // 첫 통과(양쪽 기점 반영, js/arrival.js)
    L.circleMarker([y, x], { radius: 4, color: '#ffffff', weight: 1, fillColor: '#2f6fec', fillOpacity: 1 }).bindTooltip(`${I.t('nb_tip', { n: nmE(n), ars: ars ? esc(ars) : '' })}${fp ? `<br><span class="fp">${esc(fp)}</span>` : ''}`, { className: 'lbltip' }).addTo(CTX.layer);
  } }
}

// ---------------- 예시 ----------------
// l = 한국어 단추 글(다른 언어는 w 요일, 시각, 로마자 이름 lo → ld로 만듦)
const PRE = [
  // 세 예시 모두 '중간 환승을 따릉이로 하면 빨라지는 경로'(버스 → 따릉이 → 버스). 숫자는 앱에서 확인한 값
  { l: '토 00:30 서울대입구역 → 시흥5동', w: 'sat', lo: '서울대입구역', ld: '시흥5동', o: '서울대입구역', d: '금천구 시흥5동', date: '2026-11-29', t: '00:30' },   // N15 → 따릉이 14분 → N51, 대중교통보다 1시간 6분 일찍('시흥동'은 성남에도 있어 동 이름을 씀)
  { l: '평일 01:00 여의도역 → 녹번역', w: 'wd', lo: '여의도역', ld: '녹번역', o: '여의도역', d: '녹번역', date: '2026-11-26', t: '01:00' },   // N16 → 따릉이 12분 → N37, 29분 일찍
  { l: '토 01:30 신림역 → 문래동', w: 'sat', lo: '신림역', ld: '문래동', o: '신림역', d: '문래동1가', date: '2026-11-29', t: '01:30' },   // N61 → 따릉이 8분 → N16, 14분 일찍
];
const preRoute = (p) => (I.lang === 'ko' ? `${p.lo} → ${p.ld}` : `${I.romOnly(p.lo)} → ${I.romOnly(p.ld)}`);
const preWhen = (p) => (I.lang === 'ko' ? p.l.split(' ').slice(0, 2).join(' ') : `${I.t(p.w === 'sat' ? 'dow_sat' : 'dow_wd')} ${p.t}`);
function findItem(name) {
  if (!IDX) return null;
  let best = null;
  for (const r of IDX.items) if (r[0] === name && (!best || (KP[IDX.kinds[r[3]]] ?? 9) < (KP[IDX.kinds[best[3]]] ?? 9))) best = r;
  return best;
}
function paintPresets() {
  $('#presets').innerHTML = `<h2>${I.t('pre_h2')}</h2>` + PRE.map((p, i) => `<button type="button" data-pre="${i}"><span>${esc(preRoute(p))}</span><small>${esc(preWhen(p))}</small></button>`).join('');
}
function showPresets() {
  const el = $('#presets');
  paintPresets();
  el.addEventListener('click', (e) => {
    const b = e.target.closest('[data-pre]'); if (!b) return;
    showSettings(null); panel.scrollTop = 0; $('#journeys').scrollTop = 0;
    const p = PRE[+b.dataset.pre], o = findItem(p.o), d = findItem(p.d);
    if (!o || !d) { say(() => I.t('st_prefail'), true); return; }
    S.mode = 'depart'; S.date = p.date; S.clock = toMin(p.t); S.dayOverride = null;
    setPoint('o', { lon: o[1], lat: o[2], name: o[0] }, 'init'); setPoint('d', { lon: d[1], lat: d[2], name: d[0] }, 'init');
    schedule();
  });
}

// ---------------- 시작 ----------------
(async () => {
  say(() => I.t('loading'));
  syncTimes();
  const [info] = await Promise.all([call('load'), loadSearch(), loadHolidays(), window.OwlArrival ? OwlArrival.load() : null]);
  syncTimes();
  ready = true;
  showPresets();
  CTX.nb = info.nbStops || []; CTX.st = info.stations || [];
  map.on('moveend zoomend', drawContext); drawContext();
  if (info.hasSafe) document.querySelector('#prof [data-p=safe]').hidden = false;
  say(() => '');
  const saved = store.get('mk_od');
  const qs = new URLSearchParams(location.search);
  if (qs.get('o') && qs.get('d')) {
    const [ox, oy] = qs.get('o').split(',').map(Number), [dx, dy] = qs.get('d').split(',').map(Number);
    setPoint('o', { lon: ox, lat: oy, name: qs.get('on') || nearName(ox, oy) }, 'init'); setPoint('d', { lon: dx, lat: dy, name: qs.get('dn') || nearName(dx, dy) }, 'init');
    if (qs.get('t')) { S.clock = toMin(qs.get('t')); S.date = qs.get('date') || nowParts().date; S.mode = qs.get('mode') === 'arrive' ? 'arrive' : 'depart'; }
    if (['평일', '토요일', '휴일'].includes(qs.get('day'))) S.dayOverride = qs.get('day');   // 아는 값만(아니면 무시)
    if (Object.prototype.hasOwnProperty.call(PROF, qs.get('p') || '')) { S.profile = qs.get('p'); document.querySelectorAll('#prof button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.p === S.profile))); }
  } else if (saved && saved.o && saved.d) { setPoint('o', saved.o, 'init'); setPoint('d', saved.d, 'init'); }
  // ?taxi=1&bike=1(시연 및 시험용, 이 기기에 기억하지 않음)
  if (qs.get('taxi') != null) S.mm.taxi = qs.get('taxi') === '1';
  if (qs.get('bike') != null) S.mm.bike = qs.get('bike') === '1';
  $('#mmTaxi').checked = S.mm.taxi; $('#mmBike').checked = S.mm.bike;
  anonAuto = true; run();
})().catch((e) => { const m = e.message.split('\n')[0]; say(() => I.t('st_loadfail', { m }), true); console.error(e); });

// ---------------- 언어 바꾸기(js/i18n.js 'owl:lang'): 다시 계산하지 않고 화면 글만 다시 그림 ----------------
window.addEventListener('owl:lang', () => {
  syncTimes(); paintStatus();
  for (const k of ['o', 'd']) {
    if (markers[k]) { markers[k].options.title = I.t(k === 'o' ? 'mk_o' : 'mk_d'); markers[k].setIcon(pinIcon(k)); }
    if (S[k] && document.activeElement !== $(`#${k}q`)) $(`#${k}q`).value = displayName(I.nt(S[k].name || ''));
  }
  if (pickHint) pickHint.textContent = I.t('pick', { o: S.pick === 'o' });
  map.closePopup();
  if (map.attributionControl) { map.attributionControl.removeAttribution(attrNow); attrNow = I.t('attr'); map.attributionControl.addAttribution(attrNow); }
  if (ready) { paintPresets(); drawContext(); }
  if (S.res && !S.res.error) { bndKey = ''; S.keepView = true; render(); }
});
