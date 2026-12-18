// 올빼미랩 콘솔(서울시 모드): 처음 화면, ① 문제 찾기(공백 지도, 시민 요청, 연계 레이어), ② 고칠 안 만들기(운행 재배분, 첫차 조정, 노선 추가안,
// 심야 DRT, 변경 신고 검토), ③ 효과 확인(성과 지표, 분담률 분석, 운영 여건). 처음 화면과 안내는 js/console_guide.js, 변경 신고 검토는 js/console_permit.js
// 자료: data/console.json. 막차계산기와 같은 주소로 열면 미충족 수요 요청(localStorage mk_req)을 함께 봄.
'use strict';
const $ = (s) => document.querySelector(s);
// 자료 글의 중점은 쉼표로, 줄표는 쌍점으로(숫자 사이 중점은 행정동 이름이라 그대로: 상계3·4동)
const readable = s => String(s ?? '').replace(/(\S?)\s*\u00b7\s*(?=(\S?))/g, (m, a, b) => (/\d/.test(a) && /\d/.test(b) ? a + '\u00b7' : a + ', ')).replace(/\s*[\u2014\u2013]\s*|\s+-\s+/g, ': ').replaceAll('레버','정책');
const esc = (s) => readable(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (v, d = 0) => (v == null || !isFinite(v) ? '없음' : v.toLocaleString('ko-KR', { maximumFractionDigits: d, minimumFractionDigits: d }));
const hm = (s) => { if (s == null) return '없음'; const m = Math.round(s / 60); return `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; };
// 초가 있는 시각은 초까지(지하철 막차 23:57:30을 분으로 반올림하면 목록의 분 숫자와 1분 어긋나 보이므로)
const hmS = (s) => { if (s == null) return '없음'; const t = Math.round(s), p2 = (x) => String(x).padStart(2, '0'); return `${p2(Math.floor(t / 3600) % 24)}:${p2(Math.floor(t % 3600 / 60))}${t % 60 ? ':' + p2(t % 60) : ''}`; };
const store = { get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } } };
// 목록 항목: 누르기와 키보드(Enter, Space) 모두
function onAct(el, fn) { el.addEventListener('click', fn); el.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(); } }); }
const CLS_COL = { '정류소없음': '#d64262', '환승1회': '#cf7008', '직결': '#069174' };
// 분류 꼬리표: class에는 아는 분류 이름만 넣고 글자는 escape
const clsName = (c) => (c === '정류소없음' ? '정류소 없음' : c === '환승1회' ? '환승 1회' : c);
const clsTag = (c) => `<span class="tag${Object.prototype.hasOwnProperty.call(CLS_COL, c) ? ' ' + c : ''}">${esc(clsName(c))}</span>`;
// 동 색(한 가지 색의 밝기 단계: 공백이 클수록 짙게)
const RAMP = ['#e4edff','#c5dafe','#99bffc','#669df5','#4179df','#2359bd','#143987'];

let C = null;
let DIRS = {};   // 노선 → 기점 수(data/console_permit.json terms: 2 = 양 기점, 1 = 한 기점 순환 N30). 배차간격을 방향별로 셈
const S = { tab: 'home', metric: 'nostop', cls: new Set(['정류소없음']), topn: 10,   // 서비스 공백은 정류소 거리 색 + 정류소 없음 상위 10구간으로 고정(조작 단추는 숨김)
  showN: true, sel: null,
  nt: 'wd', crowd: false, f: {}, fday: '토요일', fbase: 'sub', fsel: null, fshift: 0 };

// ---------------- 지도(막차계산기와 같은 바탕) ----------------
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
// 바탕 지도가 비지 않게 11부터(자료 z10 = 화면 z11). 좁은 화면은 서울이 더 들어오게 10.5까지(0.5 단위, live.js와 같음)
const NARROW = window.matchMedia && window.matchMedia('(max-width:820px)').matches;
const COARSE = window.matchMedia && window.matchMedia('(pointer:coarse)').matches;   // 손가락 화면: 마우스 올리기 풍선 대신 누르면 뜨는 풍선
const map = L.map('map', { minZoom: 10.5, zoomSnap: 0.5, maxZoom: 17, zoomControl: false }).setView([37.555, 126.99], 11);
L.control.zoom({ zoomInTitle: '확대', zoomOutTitle: '축소' }).addTo(map);
// 끝까지 확대 또는 축소해 꺼진 단추는 Tab 초점에서 뺌
{ const zd = () => document.querySelectorAll('#map .leaflet-control-zoom a').forEach((a) => { const off = a.classList.contains('leaflet-disabled'); a.tabIndex = off ? -1 : 0; a.setAttribute('aria-disabled', String(off)); }); map.on('zoomend zoomlevelschange', () => setTimeout(zd, 0)); setTimeout(zd, 0); }
// 서울 전체로 돌아가기(목록 행으로 확대한 뒤 '−'를 여러 번 누르지 않게)
(function homeCtl() {
  // 서울 행정동 경계 전체가 들어오게(1024px 화면에서도 강서구 서쪽까지)
  let sb = null; const seoulB = () => sb || (sb = L.latLngBounds(C.dongs.flatMap((d) => d.g.flat(2).map(ll))));
  const c = L.control({ position: 'topleft' });
  c.onAdd = () => { const d = L.DomUtil.create('div', 'leaflet-bar olbhome'); d.innerHTML = '<a href="#" role="button" title="서울 전체 보기" aria-label="서울 전체 보기">전체</a>';
    L.DomEvent.disableClickPropagation(d); d.firstChild.addEventListener('click', (e) => { e.preventDefault(); map.closePopup(); const lg = document.querySelector('#map .legend'), lh = lg && lg.offsetHeight ? lg.offsetHeight + 12 : 8; map.fitBounds(seoulB(), { paddingTopLeft: [8, 8], paddingBottomRight: [8, lh] });   /* 범례가 덮는 아래쪽을 비움 */ }); return d; };
  c.addTo(map);
})();   // 단추 이름을 한국어로
// Leaflet 기본 영어 글을 한국어로: 풍선 닫기 단추, 지도 출처의 Leaflet 링크 풍선
map.on('popupopen', (e) => { const c = e.popup._closeButton; if (c) { c.setAttribute('aria-label', '닫기'); c.title = '닫기'; } });
if (map.attributionControl && map.attributionControl.options.prefix) map.attributionControl.setPrefix(String(map.attributionControl.options.prefix).replace(/ title="[^"]*"/, ' title="Leaflet 지도 라이브러리"'));
// Esc로 지도 풍선 닫기(목록 행이나 지도로 연 풍선)
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !e.defaultPrevented && map._popup && map.hasLayer(map._popup)) map.closePopup(); });
// 지도 선과 점(값은 목록과 표에도 있음)은 Tab 순서에서 뺌: Tab이 지도 path 수십 개를 거치지 않고 확대, 범례로 가게. 마우스와 터치 풍선은 그대로
map.on('layeradd', (e) => { const el = e.layer && e.layer.getElement ? e.layer.getElement() : null; if (el && el.tagName && el.tagName.toLowerCase() === 'path') el.setAttribute('tabindex', '-1'); });
map.on('popupopen', () => map.eachLayer((l) => { if (l.closeTooltip) l.closeTooltip(); }));   // 터치에서 툴팁과 풍선이 같은 내용으로 겹쳐 뜨지 않게
map.setMaxBounds([[37.25, 126.55], [37.85, 127.45]]);
P.leafletLayer({ url: 'data/seoul.pmtiles', maxDataZoom: 14, paintRules: P.paintRules(FL), labelRules: P.labelRules(FL, 'ko'), backgroundColor: FL.background,
  attribution: '지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자 | 행정동 경계: 통계청 SGIS(vuski/admdongkor, CC BY 4.0) | 출처: 서울특별시·KT, 서울시 통신데이터 | 자료: 서울특별시 공공데이터' }).addTo(map);   // 열린데이터광장 약관 제10조③
map.createPane('dong'); map.getPane('dong').style.zIndex = 350;
map.createPane('lines'); map.getPane('lines').style.zIndex = 420;
const canvas = L.canvas({ pane: 'dong' });
const lyr = { dong: L.layerGroup().addTo(map), nroute: L.layerGroup().addTo(map), pair: L.layerGroup().addTo(map), req: L.layerGroup().addTo(map), stn: L.layerGroup().addTo(map) };
let legend = null;
// 반딧불이01 선(js/firefly.js, 모든 탭에 그려짐)은 어느 탭 범례에나 한 줄 덧붙임. 숨기면 firefly.js가 이 줄을 숨김
const FF_LEG = '<div class="ffleg"><span class="sw" style="background:repeating-linear-gradient(90deg,#007d70 0 7px,transparent 7px 10px)"></span>반딧불이01</div>';
// 휴대폰(820px 이하): 범례는 '범례' 단추 하나로 접어 두고 누르면 펼침(작은 지도를 가리지 않게). 펼친 상태는 탭을 바꿔도 유지
const LEG = { open: false };
function legClose() {   // 좁은 화면에서 지도나 목록 줄을 누르면 범례를 접어 고른 곳을 가리지 않게
  if (!LEG.open || !window.matchMedia('(max-width:820px), (max-height:500px)').matches) return;   // 접는 범례(좁은 화면, 가로 휴대폰)만
  LEG.open = false; const d = document.querySelector('#map .legend'); if (d) { d.classList.remove('open'); const t = d.querySelector('.lgt'); if (t) t.setAttribute('aria-expanded', 'false'); }
}
map.on('click', legClose);
document.addEventListener('click', (e) => { if (e.target.closest && e.target.closest('#panel li[role=button], #panel tr[data-r]')) legClose(); }, true);
function setLegend(html) {
  if (legend) map.removeControl(legend);
  legend = L.control({ position: 'bottomleft' });       // CSS로 지도 출처 표시(한 줄) 위로 띄움
  const ff = window.OLB_FF ? window.OLB_FF.shown() : null;
  legend.onAdd = () => {
    const d = L.DomUtil.create('div', 'legend' + (LEG.open ? ' open' : ''));
    d.innerHTML = `<button type="button" class="lgt" aria-expanded="${LEG.open}">범례</button><div class="lgb">${html}</div>` + (ff == null ? '' : FF_LEG.replace('class="ffleg"', `class="ffleg"${ff ? '' : ' hidden'}`));
    d.querySelector('.lgt').addEventListener('click', (e) => { LEG.open = !LEG.open; d.classList.toggle('open', LEG.open); e.currentTarget.setAttribute('aria-expanded', String(LEG.open)); });
    L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d);   // 좁은 화면에서 범례를 굴려도 지도가 움직이지 않게
    return d;
  };
  legend.addTo(map);
}
// 지도 출처: 지도 폭을 넘으면 한 줄로 줄여 두고(…), 누르면 펼침: 좁은 화면에서 여러 줄로 범례를 가리지 않게
(function attrCompact() {
  const a = map.attributionControl && map.attributionControl.getContainer();
  if (!a) return;
  a.title = '지도 출처';
  a.addEventListener('mouseenter', () => { a.title = a.innerText.replace(/\s+/g, ' ').trim(); });   // 가리키면 출처 전체
  a.addEventListener('click', (e) => { const l = e.target.closest('a'); if (l) { l.target = '_blank'; l.rel = 'noopener'; return; } a.classList.toggle('open'); });   // 출처 링크는 새 탭(고른 상태가 사라지지 않게)
})();
// 손가락 화면: 누른 곳에 뜬 툴팁이 지도 밖(탭 줄 밑, 화면 오른쪽)으로 나가면 안으로 밀어 넣음
if (COARSE) map.on('tooltipopen', (e) => {
  const el = e.tooltip && e.tooltip.getElement(); if (!el) return;
  el.style.marginTop = ''; el.style.marginLeft = '';
  requestAnimationFrame(() => {
    const m = map.getContainer().getBoundingClientRect(), r = el.getBoundingClientRect(), cs = getComputedStyle(el), R = Math.min(m.right, innerWidth) - 4;
    let dy = 0, dx = 0;
    if (r.top < m.top + 4) dy = m.top + 4 - r.top; else if (r.bottom > m.bottom - 4) dy = m.bottom - 4 - r.bottom;
    if (r.right > R) dx = R - r.right; else if (r.left < m.left + 4) dx = m.left + 4 - r.left;
    for (const k of ['topleft', 'bottomleft']) {   /* 왼쪽 위 확대와 전체 단추, 왼쪽 아래 범례 단추와 겹치면 오른쪽으로 */
      const cc = map._controlCorners && map._controlCorners[k]; if (!cc) continue;
      const q = [...cc.children].filter((x) => x.offsetWidth).map((x) => x.getBoundingClientRect()); if (!q.length) continue;
      const cr = { right: Math.max(...q.map((x) => x.right)), top: Math.min(...q.map((x) => x.top)), bottom: Math.max(...q.map((x) => x.bottom)) };
      const L0 = r.left + dx, T0 = r.top + dy, B0 = r.bottom + dy;
      if (L0 < cr.right + 4 && T0 < cr.bottom && B0 > cr.top) dx += Math.min(cr.right + 4 - L0, Math.max(0, R - (r.right + dx)));
    }
    if (dy) el.style.marginTop = `${(parseFloat(cs.marginTop) || 0) + dy}px`; if (dx) el.style.marginLeft = `${(parseFloat(cs.marginLeft) || 0) + dx}px`;
  });
});
// 지도 출처가 여러 줄로 접혀 왼쪽 아래 범례와 겹치면 범례를 그만큼 올림(360px 화면)
(function legLift() {
  const a = map.attributionControl && map.attributionControl.getContainer(), c = map._controlCorners && map._controlCorners.bottomleft;
  if (!a || !c) return;
  const f = () => {
    c.style.bottom = '';
    const lg = c.firstElementChild; if (!lg) return;
    const ar = a.getBoundingClientRect(), lr = lg.getBoundingClientRect();
    if (ar.width && lr.width && ar.left < lr.right && lr.bottom > ar.top - 4) c.style.bottom = `${Math.ceil(lr.bottom - ar.top + 4)}px`;
  };
  if (window.ResizeObserver) { const ro = new ResizeObserver(f); ro.observe(a); ro.observe(c); }   // 범례가 바뀌거나 펼쳐질 때도
  window.addEventListener('resize', f); map.whenReady(() => setTimeout(f, 0));
})();
// 휴대폰 머리: 다른 화면 링크 셋(막차계산기, 버스 위치 재생, 택시 수요 알림)을 '바로가기' 단추 아래 목록으로(숨기기만 하면 갈 길이 없으므로)
(function moreMenu() {
  const b = document.getElementById('moreBtn'), m = document.getElementById('moreMenu');
  if (!b || !m) return;
  let hs = false;   // 손가락 화면: 열 때 기록 하나(뒤로 가기 = 닫기), 다른 방법으로 닫으면 그 기록을 거둠
  const set = (v, fromPop) => { b.setAttribute('aria-expanded', String(v)); m.classList.toggle('open', v); if (!COARSE) return; if (v && !hs) { try { history.pushState({ olbPop: 1 }, '', location.href); hs = true; } catch (e) { hs = false; } } else if (!v && hs) { hs = false; if (!fromPop) history.back(); } };
  b.addEventListener('click', (e) => { e.stopPropagation(); set(b.getAttribute('aria-expanded') !== 'true'); });
  document.addEventListener('click', (e) => { if (!m.contains(e.target) && !b.contains(e.target)) { if (COARSE && m.classList.contains('open')) { e.preventDefault(); e.stopPropagation(); } set(false); } }, true);   /* 손가락 화면: 바깥을 누르면 닫기만(그 밑 단추가 같이 눌리지 않게) */
  window.addEventListener('popstate', () => set(false, true)); window.addEventListener('hashchange', () => set(false, true));   // 뒤로 가기에 열린 메뉴를 닫음
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && m.classList.contains('open')) { set(false); b.focus(); } });
})();
// 머리 '검토용 결과': 누르면 뜻을 작은 상자로(마우스를 올려야만 보이는 title 대신)
(function decPop() {
  const b = document.getElementById('decBtn'), p = document.getElementById('decPop');
  if (!b || !p) return;
  let hs = false;   // 바로가기와 같게
  const set = (v, fromPop) => {
    if (COARSE && v && !hs && p.hidden) { try { history.pushState({ olbPop: 1 }, '', location.href); hs = true; } catch (e) { hs = false; } }
    else if (!v && hs) { hs = false; if (!fromPop) history.back(); }
    b.setAttribute('aria-expanded', String(v)); p.hidden = !v;
    if (v) { const r = b.getBoundingClientRect(), w = Math.min(320, innerWidth - 24); const hd = b.closest('header'), hb = hd ? hd.getBoundingClientRect().bottom : r.bottom; p.style.top = `${Math.round(r.bottom + 6)}px`; void hb;   /* 좁은 화면도 단추 바로 아래(탭 줄 위에 겹침) */ p.style.left = `${Math.round(Math.max(12, Math.min(r.left, innerWidth - 12 - w)))}px`; }   // 단추 바로 아래, 화면 안
  };
  b.addEventListener('click', (e) => { e.stopPropagation(); set(p.hidden); });
  document.addEventListener('click', (e) => { if (!p.hidden && !b.contains(e.target)) { if (COARSE && !p.contains(e.target)) { e.preventDefault(); e.stopPropagation(); } set(false); } }, true);
  window.addEventListener('popstate', () => set(false, true)); window.addEventListener('hashchange', () => set(false, true));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !p.hidden) { set(false); b.focus(); } });
})();
// 좁은 화면 탭 줄: 양 끝 밖에 탭이 더 있으면 그쪽 끝을 흐리게(옆으로 밀 수 있음을 보이게)
(function tabFade() {
  const t = document.querySelector('.tabs'); if (!t) return;
  const f = () => { t.classList.toggle('fl', t.scrollLeft > 4); t.classList.toggle('fr', t.scrollLeft + t.clientWidth < t.scrollWidth - 4); };
  t.addEventListener('scroll', f, { passive: true }); window.addEventListener('resize', f); setTimeout(f, 0);
})();
// ---------------- 반딧불이 상자(js/firefly.js가 만드는 #ffbox) ----------------
// 좁은 화면: 처음 뜰 때 접어 둠(지도를 거의 다 가림). 연계 레이어 탭: 들어갈 때 펼쳐져 있으면 접고, 떠날 때 되돌림(그 사이 손으로 바꿨으면 그대로)
const FF_FOLD_TABS = new Set(['taxi', 'bike', 'safe']);
const FF = { tab: null, auto: false, prog: false };
const ffOpen = () => { const b = document.getElementById('fffold'); return b ? b.getAttribute('aria-expanded') === 'true' : null; };
function ffToggle() { const b = document.getElementById('fffold'); if (!b) return; FF.prog = true; try { b.click(); } finally { FF.prog = false; } }
function ffSync(first) {
  if (window.OLB_FF && window.OLB_FF.tab) window.OLB_FF.tab(S.tab === 'home');
  if (ffOpen() == null) return;
  if (first && window.matchMedia('(max-width: 820px), (max-height: 500px)').matches && ffOpen()) ffToggle();
  if (!first && S.tab === FF.tab) return;
  FF.tab = S.tab;
  if (FF_FOLD_TABS.has(S.tab)) { if (ffOpen()) { ffToggle(); FF.auto = true; } }
  else if (FF.auto) { FF.auto = false; if (!ffOpen()) ffToggle(); }
}
document.addEventListener('click', (e) => { if (!FF.prog && e.target.closest && e.target.closest('#fffold')) FF.auto = false; }, true);
if (window.MutationObserver) {
  const mo = new MutationObserver(() => { if (document.getElementById('ffbox') && ffOpen() != null) { mo.disconnect(); ffSync(true); } });
  mo.observe(document.body, { childList: true });      // firefly.js는 상자를 body에 바로 붙임
}
const ll = (p) => [p[1], p[0]];
// 두 점 사이를 살짝 휜 선으로(겹치는 왕복과 가까운 동쌍을 구분)
function arc(a, b, k = 0.12) {
  const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2, dx = b[0] - a[0], dy = b[1] - a[1];
  const cx = mx - dy * k, cy = my + dx * k, out = [];
  for (let t = 0; t <= 1.0001; t += 0.1) out.push([(1 - t) * (1 - t) * a[1] + 2 * (1 - t) * t * cy + t * t * b[1], (1 - t) * (1 - t) * a[0] + 2 * (1 - t) * t * cx + t * t * b[0]]);
  return out;
}

// ---------------- 행정동 ----------------
let D = {};       // 코드 → 동
function inRing(x, y, r) {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c;
  }
  return c;
}
function dongAt(x, y) {
  for (const d of C.dongs) {
    if (x < d.bb[0] || x > d.bb[2] || y < d.bb[1] || y > d.bb[3]) continue;
    for (const poly of d.g) if (inRing(x, y, poly[0]) && !poly.slice(1).some((h) => inRing(x, y, h))) return d;
  }
  return null;
}
// 통행 유형을 하나만 고르면 툴팁, 범례, 풍선 이름도 그 유형으로(KPI와 같게), 걸러져 값이 없는 동은 '선택 유형 해당 없음'
const clsOne = () => (S.cls.size === 1 ? clsName([...S.cls][0]) : '');
let TOPD = null;
let PMORE = false;   // 공백 구간 목록을 다 펼쳤는지
const emptyTxt = (c) => (S.cls.size < 2 && (TOPD || (TOPD = new Set(C.pairs.flatMap((p) => [p.o, p.d])))).has(c) ? '해당 통행 없음' : '상위 300개 구간 밖');   /* '정류소 없음 통행 없음'처럼 겹치지 않게 */
function dongValue() {
  const v = {};
  if (S.metric === 'gap') { for (const p of C.pairs) if (S.cls.has(p.cls)) { const t = Math.round(p.trips); v[p.o] = (v[p.o] || 0) + t; v[p.d] = (v[p.d] || 0) + t; } }   // 풍선에 보이는 구간 값(반올림)의 합
  else if (S.metric === 'nostop') { for (const x of C.nostop) v[x.c] = Math.round(x.trips); }   // 정류소 없는 행정동(500m)의 '정류소 없음' 심야 이동
  else if (S.metric === 'routes') { for (const d of C.dongs) { const n = C.dongN[d.c]; v[d.c] = n ? n.b.length : 0; } }
  else for (const d of C.dongs) { const n = C.dongN[d.c]; if (n) v[d.c] = n.near; }
  return v;
}
function drawDongs() {
  lyr.dong.clearLayers();
  if (S.tab !== 'gap') {
    // 다른 화면에서는 동 경계선만(동 색은 공백 지도의 범례와 함께만 보여 줌)
    for (const d of C.dongs) L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.5, color: '#8999af', opacity: 0.42, fill: false, interactive: false }).addTo(lyr.dong);
    return;
  }
  const v = dongValue(), vals = Object.values(v).filter((x) => x > 0).sort((a, b) => a - b);
  // 단계 경계: 값이 있는 동의 분위(못 가는 이동, 가까운 정류소) / 노선 수는 0~6개 고정
  let edges;
  if (S.metric === 'routes') edges = [0, 1, 2, 3, 4, 6];
  else edges = [0.15, 0.3, 0.5, 0.7, 0.85, 0.95].map((q) => vals[Math.min(vals.length - 1, Math.floor(q * vals.length))] || 0);
  const step = (x) => {
    if (x == null) return -1;
    if (S.metric === 'routes') return x === 0 ? 6 : x === 1 ? 5 : x === 2 ? 4 : x <= 3 ? 3 : x <= 4 ? 2 : x <= 6 ? 1 : 0;
    if (!(x > 0)) return -1;
    let k = 0; while (k < edges.length && x > edges[k]) k++; return k;
  };
  let nNo = 0;                                          // 값이 없어 옅게 칠한 동 수(범례에 그 색을 넣을지)
  for (const d of C.dongs) {
    const x = v[d.c], k = step(x);
    if (k < 0) nNo++;
    const poly = L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), { renderer: canvas, pane: 'dong', weight: 0.6, color: '#7088a6', opacity: 0.8,
      fillColor: k < 0 ? '#f3f7fc' : RAMP[k], fillOpacity: k < 0 ? 0.08 : 0.55 });
    const n = C.dongN[d.c];
    const tip = S.metric === 'nostop' ? `${esc(d.n)}<br>${x > 0 ? `정류소 없음(500m), ${fmt(x, 0)} [수요/밤]` : '500m 안 N버스 정류소 있음'}`
      : S.metric === 'gap' ? `${esc(d.n)}<br>${x > 0 ? `${clsOne() ? clsOne() + ' 통행' : '환승 없이 갈 수 없는 통행'} ${fmt(x, 0)}회/밤(상위 300개 구간)` : emptyTxt(d.c)}`
      : S.metric === 'routes' ? `${esc(d.n)}<br>500m 이내 N버스 노선 ${n ? n.b.length : 0}개${n && n.b.length ? ': ' + n.b.map(esc).join(', ') : ''}`
        : `${esc(d.n)}<br>${n ? (n.near > 0 ? `정류소 거리 ${fmt(n.near)}m` : '행정동 안 정류소 있음') : '거리 자료 없음'}`;
    poly.bindTooltip(tip, { sticky: true, className: 'lbltip' });
    poly.on('click', () => selectDong(d.c));
    poly.addTo(lyr.dong);
  }
  // 범례 양 끝은 지금 칠한 값의 가장 작은 값과 가장 큰 값(노선 수는 고정 단계)
  const v0 = vals.length ? vals[0] : null, v1 = vals.length ? vals[vals.length - 1] : null;
  const lab = S.metric === 'nostop' ? [v0 == null ? '' : fmt(v0), v1 == null ? '' : fmt(v1), '정류소 없는 행정동 수요 [수요/밤]', '500m 안 정류소 있음']
    : S.metric === 'gap' ? [v0 == null ? '' : `${fmt(v0)}회/밤`, v1 == null ? '' : `${fmt(v1)}회/밤`, `${clsOne() || '환승 없이 갈 수 없는'} 통행`, S.cls.size < 2 ? '해당 통행 없음' : '상위 300개 구간 밖']
    : S.metric === 'routes' ? ['6개 초과', '0개', 'N버스 노선 수(500m 이내)', '']
      : [v0 == null ? '근접' : `${fmt(v0)}m`, v1 == null ? '원거리' : `${fmt(v1)}m`, 'N버스 정류소 거리', '행정동 안 정류소 있음'];
  const noVal = lab[3] && nNo ? `<div class="laysw"><span class="sw" style="background:#d5dde8"></span>${lab[3]}</div>` : '';
  // 동쌍 선 색은 자료에 있는 분류(정류소 없음, 환승 1회)만: 직결 쌍은 상위 300쌍에 없음
  setLegend(`<b>${lab[2]}</b><div class="bar">${RAMP.map((c) => `<span style="background:${c}"></span>`).join('')}</div><div class="ends"><span>${lab[0]}</span><span>${lab[1]}</span></div>${noVal}`
    + `<div style="margin-top:6px">${['정류소없음', '환승1회'].filter((k) => S.metric !== 'nostop' && S.cls.has(k)).map((k) => `<span class="sw" style="background:${CLS_COL[k]}"></span>${k === '환승1회' ? '환승 1회' : '정류소 없음'}`).join(' &nbsp;')}</div>`
    + (S.showN ? '<div><span class="sw" style="background:#3169b6"></span>N버스 노선</div>' : ''));
}
function selectDong(c) {
  const d = D[c]; if (!d) return;
  const rel = C.pairs.filter((p) => (p.o === c || p.d === c) && S.cls.has(p.cls)).sort((a, b) => b.trips - a.trips);
  const ns = C.nostop.find((x) => x.c === c);   // 정류소 없는 행정동이면 목록 행과 같은 값
  // 행정동 색 기준이 노선 수나 정류소 거리면 그 값도(손가락 화면은 마우스 올리기 툴팁이 없음)
  const dn = C.dongN[c], mv = S.metric === 'routes' ? `<br><small>500m 이내 N버스 노선 ${dn ? dn.b.length : 0}개</small>`
    : S.metric === 'near' && !ns ? `<br><small>${dn ? (dn.near > 0 ? `정류소 거리 ${fmt(dn.near)}m` : '행정동 안 정류소 있음') : '거리 자료 없음'}</small>` : '';
  L.popup({ className: 'lbltip', autoPanPaddingTopLeft: [56, 12], autoPanPaddingBottomRight: [12, 12], maxWidth: 260 }).setLatLng([d.cy, d.cx]).setContent(`<b>${esc(d.n)}</b>${ns ? `<br><small>정류소 거리 ${fmt(ns.dist)}m, ${fmt(ns.trips)} [수요/밤]</small>` : ''}${mv}${rel.length > (NARROW ? 3 : 6) ? `<br><small>구간 ${rel.length}개 중 통행 많은 ${NARROW ? 3 : 6}개</small>` : ''}<br>${rel.slice(0, NARROW ? 3 : 6).map((p) => `${esc(D[p.o === c ? p.d : p.o].n)}${p.o === c ? '행' : '발'} ${fmt(p.trips, 0)}회/밤 ${clsTag(p.cls)}`).join('<br>') || emptyTxt(c)}`).openOn(map);
}

// ---------------- 공백 화면 ----------------
function drawPairs() {
  lyr.pair.clearLayers();
  if (S.tab !== 'gap' || (S.metric === 'nostop' && !S.sel)) return;   // 행정동 기준에서는 목록에서 고른 구간 선 하나만 그림
  const top = C.pairs.filter((p) => S.cls.has(p.cls)).sort((a, b) => b.trips - a.trips).slice(0, S.topn);
  if (S.sel && !top.includes(S.sel)) S.sel = null;
  const list = S.metric === 'nostop' ? (S.sel ? [S.sel] : []) : top;   // 표시 구간 밖으로 밀린 선택은 풂
  const mx = list.length ? list[0].trips : 1;
  list.slice().reverse().forEach((p) => {
    const a = D[p.o], b = D[p.d]; if (!a || !b) return;
    const w = 1 + 4 * Math.sqrt(p.trips / mx);
    const line = L.polyline(arc([a.cx, a.cy], [b.cx, b.cy]), { pane: 'lines', color: CLS_COL[p.cls], weight: w, opacity: S.sel && S.sel !== p ? 0.18 : 0.82, lineCap: 'round' });
    const tt = `${esc(a.n)} → ${esc(b.n)}<br>${fmt(p.trips, 0)} [수요/밤], ${esc(clsName(p.cls))}, 택시, 승용차 ${fmt(p.car * 100)}%`;
    if (!COARSE) line.bindTooltip(tt, { sticky: true, className: 'lbltip' });   // 손가락 화면은 누른 곳 툴팁이 화면 밖으로 잘림
    // 선을 누르면 목록 행을 누른 것과 같게(고름, 확대, 풍선). 목록(상위 20개) 밖 구간은 누른 곳에 지도 안에 맞추는 풍선
    line.on('click', (e) => { if (!PMORE && S.tab === 'gap' && !document.querySelector(`#pairlist li[data-i="${C.pairs.indexOf(p)}"]`)) { PMORE = true; renderGap(); } const li = document.querySelector(`#pairlist li[data-i="${C.pairs.indexOf(p)}"]`); if (li) { li.click(); li.scrollIntoView({ block: 'nearest' }); } else L.popup({ className: 'lbltip', autoPanPaddingTopLeft: [56, 12], autoPanPaddingBottomRight: [12, 12], maxWidth: 260 }).setLatLng(e.latlng).setContent(tt).openOn(map); });
    line.addTo(lyr.pair);
  });
}
let RL = {};   // 노선 번호 → 지도 선(재배분 표에서 강조)
function drawRoutes(color, tip) {
  lyr.nroute.clearLayers(); RL = {};
  if (!S.showN && S.tab === 'gap') return;
  for (const r of C.routes) {
    if (!r.shape || !r.shape.length) continue;
    const c = color ? color(r) : '#3169b6';
    const w = color ? 4 : 2;
    RL[r.id] = L.polyline(r.shape.map(ll), { pane: 'lines', color: c, weight: w, opacity: color ? 0.9 : 0.45, interactive: !(COARSE && S.tab === 'gap') }).bindTooltip(tip ? tip(r) : esc(r.id), { sticky: true, className: 'lbltip' }).addTo(lyr.nroute);
  }
}
let XSD = null;
function renderGap() {
  // 두 번째 숫자는 고른 이동 유형만 더함(둘 다 고르면 상위 300구간 전체)
  const sumSel = C.pairs.filter((p) => S.cls.has(p.cls)).reduce((s, p) => s + p.trips, 0);
  const one = S.cls.size === 1 ? clsName([...S.cls][0]) : '';
  $('#gapkpi').innerHTML = [
    // 개요 ① 카드와 같은 세 줄
    [XSD ? fmt(XSD.base.xfer_mean, 2) + '<small>분</small>' : '…', '환승 대기 평균'],
    [XSD ? fmt(XSD.base.xfer_sd, 1) + '<small>분</small>' : '…', '환승 대기 표준편차'],
    // 미충족 수요와 상위 300구간 통행 줄은 넣지 않음
    [fmt(C.nostop.length) + '<small>곳</small>', '정류소 없는 행정동(500m)'],
  ].map(([v, k]) => `<div class="kpi"><div class="v">${v}</div><div class="k">${k}</div></div>`).join('');
  const all = C.pairs.filter((p) => S.cls.has(p.cls)).sort((a, b) => b.trips - a.trips).slice(0, S.topn), list = PMORE ? all : all.slice(0, 10);   // 처음 10개, 나머지는 '더 보기'. 목록도 지도 표시 구간 수만큼
  { const pn = document.getElementById('pairn'); if (pn) pn.textContent = String(S.topn); }
  $('#pairlist').innerHTML = (list.map((p, i) => `<li tabindex="0" role="button" aria-pressed="${S.sel === p}" data-i="${C.pairs.indexOf(p)}"${S.sel === p ? ' class="sel"' : ''} title="택시, 승용차 ${fmt(p.car * 100)}%"><span class="t"><b>${esc(D[p.o].n)} → ${esc(D[p.d].n)}</b></span><span class="n">${fmt(p.trips, 0)}</span></li>`).join('')
    || '<li class="empty"><span class="t">통행 유형 미선택</span></li>')
    + (all.length > 10 ? `<li class="more"><button type="button" class="btn ghost" id="pairmore" aria-expanded="${PMORE}">${PMORE ? '접기' : `${all.length - list.length}개 더 보기`}</button></li>` : '');
  { const mb = document.getElementById('pairmore'); if (mb) mb.addEventListener('click', () => { PMORE = !PMORE; renderGap(); const li = PMORE ? document.querySelectorAll('#pairlist li[data-i]')[10] : document.getElementById('pairmore'); if (li) li.focus(); }); }
  $('#pairlist').querySelectorAll('li[data-i]').forEach((li) => onAct(li, () => {
    const p = C.pairs[+li.dataset.i]; S.sel = S.sel === p ? null : p; drawPairs();
    $('#pairlist').querySelectorAll('li[data-i]').forEach((x) => { const on = x === li && !!S.sel; x.classList.toggle('sel', on); x.setAttribute('aria-pressed', String(on)); });
    map.closePopup();
    if (S.sel) {
      const a = D[p.o], b = D[p.d];
      map.fitBounds(L.latLngBounds([[a.cy, a.cx], [b.cy, b.cx]]).pad(0.6), { maxZoom: 13, padding: [24, 24], animate: false });
      L.popup({ className: 'lbltip', autoPanPaddingTopLeft: [56, 12], autoPanPaddingBottomRight: [12, 12], maxWidth: 260 }).setLatLng([(a.cy + b.cy) / 2, (a.cx + b.cx) / 2])
        .setContent(`${esc(a.n)} → ${esc(b.n)}<br>${fmt(p.trips, 0)} [수요/밤], ${esc(clsName(p.cls))}, 택시, 승용차 ${fmt(p.car * 100)}%`)
        .on('remove', () => { if (S.sel !== p) return; S.sel = null; drawPairs(); document.querySelectorAll('#pairlist li[data-i]').forEach((x) => { x.classList.remove('sel'); x.setAttribute('aria-pressed', 'false'); }); })   // 풍선을 닫으면(Esc, ✕, 다른 풍선, 탭 이동) 선택도 풂
        .openOn(map);
    }
  }));
  // 오른쪽 숫자: 그 동에서 출발하거나 그 동에 도착하는 '정류소 없음' 통행(01~04시, 2km 초과)의 밤 평균(scripts/s1_gap_metrics.py 정류소없는동_상위.csv)
  $('#nostopn').textContent = C.nostop.length > 10 ? '상위 10곳' : `${C.nostop.length}곳`;
  $('#nostoplist').innerHTML = C.nostop.slice().sort((a, b) => b.trips - a.trips).slice(0, 10).map((x) => `<li tabindex="0" role="button" data-c="${esc(x.c)}"><span class="t"><span><b>${esc(D[x.c] ? D[x.c].n : x.c)}</b> (정류소 거리 ${fmt(x.dist)}m)</span></span><span class="n">${fmt(x.trips, 0)}</span></li>`).join('');
  $('#nostoplist').querySelectorAll('li').forEach((li) => onAct(li, () => { const d = D[li.dataset.c]; if (d) { map.setView([d.cy, d.cx], 14, { animate: false }); selectDong(d.c); } }));
}

// ---------------- 시민 요청 ----------------
// 시연용 가상 요청: data/req_demo.json.gz(scripts/app/build_req_demo.py, 실제 시민 요청 아님): 생활이동 OD의 공백 동쌍 00~04시 차량 이동 비율로 뽑은 4주치
const RQ = { file: null, loading: null, off: false };   // 시연 요청도 미충족 수요로 늘 집계('가상'으로 구분, 켜고 끄기 없음)
function loadReqDemo() {
  if (!RQ.loading) RQ.loading = (async () => {
    const r = await fetch('data/req_demo.json.gz', { cache: 'no-cache' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    let buf = new Uint8Array(await r.arrayBuffer());
    if (buf[0] === 0x1f && buf[1] === 0x8b) buf = new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
    const j = JSON.parse(new TextDecoder().decode(buf));
    RQ.days = j.period ? Math.round((Date.parse(j.period[1]) - Date.parse(j.period[0])) / 864e5) + 1 : 0;   // 가상 요청 기간(일)
    RQ.file = j.r.map((x) => ({ o: [x[0], x[1]], d: [x[2], x[3]], oc: x[4], dc: x[5], t: x[6], day: x[7], at: x[8], demo: true }));
  })().catch((e) => { RQ.file = []; console.warn('req_demo', e); });
  return RQ.loading;
}
function reqs() {
  const real = (store.get('mk_req') || []).map((r) => ({ ...r, demo: false, src: 'dev' }));   // src: CSV '자료' 칸('가상 자료' 표시)
  const demo = (store.get('mk_req_demo') || []).map((r) => ({ ...r, demo: false, src: 'demo' }));
  return real.concat(demo, (RQ.file || []).map((r) => ({ ...r, demo: false, src: 'demo' }))).filter((r) => r && Array.isArray(r.o) && Array.isArray(r.d));
}
function renderReq() {
  lyr.req.clearLayers();
  if (!RQ.off && !RQ.file) { loadReqDemo().then(() => { if (S.tab === 'req') renderReq(); }); }
  const R = reqs(), agg = new Map();
  for (const r of R) {
    const a = r.oc ? D[r.oc] : dongAt(r.o[0], r.o[1]), b = r.dc ? D[r.dc] : dongAt(r.d[0], r.d[1]);
    const key = `${a ? a.c : '?'}>${b ? b.c : '?'}`;
    if (!agg.has(key)) agg.set(key, { a, b, n: 0, demo: 0, times: [], list: [] });
    const g = agg.get(key); g.n++; if (r.demo) g.demo++; g.times.push(r.t); g.list.push(r);
  }
  const groups = [...agg.values()].sort((x, y) => y.n - x.n);
  const real = R.filter((r) => !r.demo).length, nDemo = R.length - real;
  const top = new Set(C.pairs.map((p) => p.o + '>' + p.d));
  const inGap = groups.filter((g) => g.a && g.b && top.has(g.a.c + '>' + g.b.c)).reduce((s, g) => s + g.n, 0);
  $('#reqkpi').innerHTML = [[fmt(R.length) + '<small>건</small>', '미충족 수요 요청'],   // 요청 건수와 요청 구간 수는 거의 같아 한 줄로
    [R.length ? fmt(inGap / R.length * 100, 1) + '<small>%</small>' : '–', '미충족 구간의 상위 300개 구간 점유율']].map(([v, k]) => `<div class="kpi"><div class="v">${v}</div><div class="k">${k}</div></div>`).join('');
  const mx = groups.length ? groups[0].n : 1;
  const btn = $('#demo'); btn.setAttribute('aria-pressed', String(!RQ.off)); btn.classList.toggle('ghost', RQ.off); btn.textContent = '가상 요청';   // 켜짐은 aria-pressed와 채운 색
  $('#export').disabled = !R.length;   // 0건이면 빈 파일을 받지 않게
  $('#export').title = R.length ? '' : '내보낼 요청이 없습니다';
  const many = R.length > 200;   // 요청이 많으면 상위 20구간 선만(지도가 선과 점으로 덮이지 않게)
  for (const g of groups.slice(0, many ? 20 : groups.length).reverse()) {      // 가상 자료를 켜면 상위 20구간만 그림(지도가 선으로 덮이지 않게)
    for (const r of g.list) {
      if (many) continue;                                    // 가상 요청 점은 많으면 생략(선만)
      L.circleMarker(ll(r.o), { pane: 'lines', radius: 4, color: '#ffffff', weight: 1, fillColor: '#3ccf86', fillOpacity: r.demo ? 0.35 : 0.9 }).addTo(lyr.req);
      L.circleMarker(ll(r.d), { pane: 'lines', radius: 4, color: '#ffffff', weight: 1, fillColor: '#d64262', fillOpacity: r.demo ? 0.35 : 0.9 }).addTo(lyr.req);
    }
    const on = !!(g.a && g.b) && RQ.sel === g.a.c + '>' + g.b.c;   // 목록에서 고른 구간: 굵게, 실선, 풍선
    if (g.a && g.b) {
      const ln = L.polyline(arc([g.a.cx, g.a.cy], [g.b.cx, g.b.cy], 0.22), { pane: 'lines', color: on ? '#b8400f' : '#ef5f24', weight: (on ? 5 : 2) + 6 * g.n / mx, opacity: on ? 1 : RQ.sel ? 0.35 : 0.85, dashArray: g.demo === g.n && !on ? '6 6' : null })
        .bindTooltip(`${esc(g.a.n)} → ${esc(g.b.n)}<br>요청 ${g.n}건`, { sticky: true, className: 'lbltip', direction: on ? 'top' : 'auto', offset: on ? [0, -12] : [0, 0] }).addTo(lyr.req);   // 고른 구간 풍선은 선을 덮지 않게 위로
      if (on) ln.openTooltip(ln.getCenter());
    }
  }
  $('#reqlist').innerHTML = groups.slice(0, 20).map((g) => {
    const gp = g.a && g.b ? C.pairs.find((p) => p.o === g.a.c && p.d === g.b.c) : null;
    return `<li${g.a && g.b ? ` tabindex="0" role="button" aria-pressed="${RQ.sel === g.a.c + '>' + g.b.c}" data-k="${groups.indexOf(g)}"${RQ.sel === g.a.c + '>' + g.b.c ? ' class="sel"' : ''}` : ''}><span class="t"><b>${esc(g.a ? g.a.n : '서울 밖')} → ${esc(g.b ? g.b.n : '서울 밖')}</b>${gp ? clsTag(gp.cls) : ''}</span><span class="n">${g.n}건</span></li>`;
  }).join('');   // 요청이 없으면 목록과 제목을 숨김(0건은 위 숫자로)
  { const h = document.getElementById('reqh'); if (h) h.hidden = !groups.length; }
  $('#reqlist').querySelectorAll('li[data-k]').forEach((li) => onAct(li, () => { const g = groups[+li.dataset.k], k = g.a.c + '>' + g.b.c; RQ.sel = RQ.sel === k ? null : k; renderReq();   /* 다시 누르면 풂(서비스 공백 목록과 같게) */ const l2 = document.querySelector(`#reqlist li[data-k="${li.dataset.k}"]`); if (l2) l2.focus({ preventScroll: true }); map.closePopup(); if (RQ.sel) map.fitBounds(L.latLngBounds([[g.a.cy, g.a.cx], [g.b.cy, g.b.cx]]).pad(0.6), { maxZoom: 13, paddingTopLeft: [64, 24], paddingBottomRight: [24, 24] }); }));
  $('#reqn').textContent = groups.length > 20 ? ' (상위 20개)' : '';
  setLegend('<span class="sw" style="background:#ef5f24"></span>' + (many ? '<b>미충족 수요 상위 20개 구간</b>' : '<b>미충족 수요 구간</b>')
    + (R.length && !many ? '<br><span class="sw" style="background:#3ccf86"></span>출발 <span class="sw" style="background:#d64262"></span>도착' : ''));
}

// ---------------- 운행 재배분 모형 ----------------
function par(r) { return { n: r['n_' + S.nt], B: r['B_' + S.nt], S: r.S, L: r['L_' + S.nt] }; }
const crowdOn = () => S.crowd && C.model.L_ok;
// 방향별 출발 수: 운행횟수 f(양 기점 합)를 기점 수 k로 고르게 나눔 → [k, 적은 쪽 출발 수, 한 회 더 많은 방향 수](자료의 현행도 6/6, 7/6, 5/4처럼 고르게 나뉨)
function dirN(r, f) { const k = DIRS[r.id] || 2, lo = Math.floor(f / k); return [k, lo, f - lo * k]; }
function hw(r, f) { const lo = dirN(r, f)[1]; return lo > 0 ? par(r).S * 60 / lo : Infinity; }   // 배차간격(분): 한 방향 정류소 기준, 두 방향 수가 다르면 긴 쪽
function cost(r, f) {
  const M = C.model, p = par(r), cv = M.CV, [k, lo, m] = dirN(r, f);      // 변동계수는 버스 위치 실측값(console.json의 model.CV)
  const h = (n) => (n > 0 ? p.S * 60 / n : Infinity);
  const avgWait = ((k - m) * h(lo) + m * h(lo + 1)) / k / 2 * (1 + cv * cv);   // 무작위 도착 승객의 평균 대기(분): 방향별 배차간격 ÷ 2 × (1 + CV²)의 방향 평균
  const wait = p.B * avgWait;                                               // 분, 인
  // 대기 시간 제곱의 기댓값(표준편차용): 배차간격이 감마 분포(평균 H, 변동계수 cv)일 때 E[W²] = H² (1 + cv²)(1 + 2cv²) / 3
  const ew2 = ((k - m) * h(lo) ** 2 + m * h(lo + 1) ** 2) / k * (1 + cv * cv) * (1 + 2 * cv * cv) / 3;
  // 혼잡: 가장 붐비는 구간의 정원 초과 인원 × 벌점(시간대 비중 φ는 곱하지 않음)
  const crowd = crowdOn() && p.L != null ? M.K_OVER * Math.max(0, p.L * p.n - M.CAP * f) : 0;
  return { avgWait, wait, ew2, crowd, total: M.W_WAIT * wait + crowd };
}
function bounds(r) { const p = par(r); return [Math.max(2, Math.ceil(p.S)), Math.max(2 * p.n, Math.ceil(p.S) + 1)]; }
function autoAlloc() {
  const F = C.routes.reduce((s, r) => s + par(r).n, 0), f = {};
  for (const r of C.routes) f[r.id] = bounds(r)[0];
  let left = F - Object.values(f).reduce((s, x) => s + x, 0);
  while (left > 0) {
    let best = null, gain = -Infinity;
    for (const r of C.routes) { const x = f[r.id]; if (x >= bounds(r)[1]) continue; const g = cost(r, x).total - cost(r, x + 1).total; if (g > gain) { gain = g; best = r; } }
    if (!best) break; f[best.id]++; left--;
  }
  S.f[S.nt] = f;
}
function curF() { if (!S.f[S.nt]) { S.f[S.nt] = {}; for (const r of C.routes) S.f[S.nt][r.id] = par(r).n; } return S.f[S.nt]; }
function renderRun() {
  const f = curF();
  const rows = C.routes.map((r) => { const p = par(r), a = cost(r, p.n), b = cost(r, f[r.id]); return { r, p, a, b }; });
  const F0 = rows.reduce((s, x) => s + x.p.n, 0), F1 = rows.reduce((s, x) => s + f[x.r.id], 0);
  const W0 = rows.reduce((s, x) => s + x.a.wait, 0), W1 = rows.reduce((s, x) => s + x.b.wait, 0), B = rows.reduce((s, x) => s + x.p.B, 0);
  const T0 = rows.reduce((s, x) => s + x.a.total, 0), T1 = rows.reduce((s, x) => s + x.b.total, 0);
  const sdOf = (k, W) => { const e2 = rows.reduce((s, x) => s + x.p.B * x[k].ew2, 0) / B, mu = W / B; return Math.sqrt(Math.max(0, e2 - mu * mu)); };   // 전체 승객의 대기 시간 표준편차
  const SD0 = sdOf('a', W0), SD1 = sdOf('b', W1);
  const dT = (T1 - T0) / T0 * 100;   // 혼잡 반영(자료 L_ok일 때만) 총 비용 증감: 혼잡을 빼면 평균 대기 변화와 같은 정보라 따로 보이지 않음
  const sgn = (v) => (Math.abs(v) < 0.05 ? '0' : `${v > 0 ? '+' : '−'}${fmt(Math.abs(v), 1)}`);
  $('#runkpi').innerHTML = [
    [`${fmt(F1)}<small>회/밤</small>`, '총 운행횟수', F1 === F0 ? '' : 'bad'],
    // 기준 표지(.kb)는 탭마다 같은 꼴: 간이 추정(이 탭), 정밀 평가(개선안 비교), 개선안 비교 값 기준(운영 여건)
    [`${sgn(W1 / B - W0 / B)}<small>분</small>`, '평균 대기 시간 변화(간이 추정)', W1 < W0 - 0.05 * B ? 'good' : W1 > W0 + 0.05 * B ? 'bad' : ''],   // 절대값보다 변화를 앞에(탭마다 셈이 달라 절대값끼리 견주지 않게)
    [`${isFinite(SD1 - SD0) ? sgn(SD1 - SD0) : '–'}<small>분</small>`, '대기 시간 표준편차 변화(간이 추정)', SD1 < SD0 - 0.05 ? 'good' : SD1 > SD0 + 0.05 ? 'bad' : ''],
    ...(!crowdOn() || Math.abs(dT) < 0.05 ? [] : [[`${dT > 0 ? '+' : '−'}${fmt(Math.abs(dT), 1)}<small>%</small>`, '혼잡 반영 증감', dT < 0 ? 'good' : 'bad']]),
  ].map(([v, k, c]) => `<div class="kpi"><div class="v ${c}">${v}</div><div class="k">${k}</div></div>`).join('');
  // 탭마다 평균 대기가 다른 까닭(셈 방식)을 짧게: 이 탭은 배차 간격 식으로 셈(사용설명서 0절 표)
  // 변동계수 0.32 = 위치 기록 11/27(금), 11/28(토) 2밤의 14개 노선 중앙값. 성과지표 0.30은 11/26~12/06 9밤 값(console_metrics.json)
  $('#runnote').textContent = '';
  $('#runsum').textContent = `${fmt(F1)}회/밤, 평균 대기 시간 변화 ${sgn(W1 / B - W0 / B)}분, 표준편차 변화 ${isFinite(SD1 - SD0) ? sgn(SD1 - SD0) : '–'}분(추정)${!crowdOn() || Math.abs(dT) < 0.05 ? '' : `, 혼잡 반영 ${dT > 0 ? '+' : '−'}${fmt(Math.abs(dT), 1)}%`}`;   // 낮은 화면(가로 휴대폰)에서 요약 숫자 대신 한 줄
  requestAnimationFrame(() => { const h = document.querySelector('#tab-run .runhead'); if (h && h.offsetHeight) $('#runtbl').style.setProperty('--kh', `${h.offsetHeight}px`); });   // 고정 머리 아래에 표 머리
  $('#runbasis').innerHTML = `<b>현행 평균 대기</b>: ${fmt(W0 / B, 1)}분(간이 추정)입니다.<br><b>변동계수 ${fmt(C.model.CV, 2)}</b>: 배차간격의 표준편차 ÷ 평균(버스 위치 기록 11/27~28 2밤, 14개 노선 중앙값)입니다.` + (C.routes.every((r) => r.n_wd === r.n_he && r.B_wd === r.B_he) ? '<br><b>운행일</b>: 운행횟수가 같고, 승차 인원 자료(서울시 정류장별 시간대별 승하차, 2026-08~10 달마다 하루 평균)가 평일과 휴일 전날을 나누지 않아 한 표로 봅니다.' : '');   // 운행일 단추가 숨을 때 까닭(승차가 실제로 같다는 뜻은 아님)
  const tb = $('#runtbl tbody');
  tb.innerHTML = rows.map(({ r, p, a, b }) => {
    const d = f[r.id] - p.n, hwc = Math.round(hw(r, p.n)) !== Math.round(hw(r, f[r.id]));   // 긴 쪽 간격이 그대로면 화살표 없이(13 → 12회: 7/6 → 6/6)
    return `<tr class="${d ? 'on' : ''}" data-r="${esc(r.id)}"><td title="배차간격 ${fmt(hw(r, p.n))}분${hwc ? ` → ${fmt(hw(r, f[r.id]))}분` : ''}${(DIRS[r.id] || 2) > 1 ? '(한 방향)' : ''}"><b>${esc(r.id)}</b><small class="hw">${fmt(hw(r, p.n))}${hwc ? `→${fmt(hw(r, f[r.id]))}` : ''}분</small></td><td>${fmt(p.B)}</td><td>${fmt(p.n)}</td><td><span class="step"><button type="button" data-id="${esc(r.id)}" data-k="-1" aria-label="${esc(r.id)} 1회 감회, 배차간격 ${fmt(hw(r, f[r.id]))}분"${f[r.id] <= bounds(r)[0] ? ` aria-disabled="true" title="하한 ${bounds(r)[0]}회(운행시간 1시간에 1회)"` : ' title="감회"'}>−</button><span class="sn">${Number(f[r.id])}</span><button type="button" data-id="${esc(r.id)}" data-k="1" aria-label="${esc(r.id)} 1회 증회"${F1 >= F0 ? ' aria-disabled="true" title="증회 가능 0회"' : f[r.id] >= bounds(r)[1] ? ` aria-disabled="true" title="상한 ${bounds(r)[1]}회${bounds(r)[1] === 2 * par(r).n ? '(현행의 2배)' : ''}"` : ' title="증회"'}>+</button></span>${d ? `<span class="d ${d > 0 ? 'up' : 'dn'}">${d > 0 ? '+' : '−'}${Math.abs(d)}회</span>` : '<span class="d z" aria-hidden="true">0회</span>'}</td><td title="평균 대기 ${fmt(a.avgWait, 1)}분${d ? ` → ${fmt(b.avgWait, 1)}분` : ''}(간이 추정)">${d ? `<span class="d ${b.avgWait < a.avgWait ? 'up' : 'dn'}">${sgn(b.avgWait - a.avgWait)}</span>` : '<span class="d0">0</span>'}</td></tr>`;   /* 현행 대비 변화(분)가 주인공, 절대값은 title */
  }).join('') + `<tr><td><b>합계</b></td><td>${fmt(B)}</td><td>${fmt(F0)}</td><td>${fmt(F1)}</td><td></td></tr>`;   // 대기 변화는 가중 평균이라 합계 줄에 쓰지 않음
  const hl = (id, on) => { const l = RL[id]; if (!l) return; l.setStyle({ weight: on ? 8 : 4, opacity: on ? 1 : 0.9 }); if (on) l.bringToFront(); };
  tb.querySelectorAll('tr[data-r]').forEach((tr) => {
    tr.addEventListener('mouseenter', () => hl(tr.dataset.r, true)); tr.addEventListener('mouseleave', () => hl(tr.dataset.r, false));
    tr.addEventListener('focusin', () => hl(tr.dataset.r, true)); tr.addEventListener('focusout', () => hl(tr.dataset.r, false));
  });
  tb.querySelectorAll('button[data-id]').forEach((bt) => bt.addEventListener('click', () => {
    const r = C.routes.find((x) => x.id === bt.dataset.id), [lo, hi] = bounds(r), k = bt.dataset.k;
    if (bt.getAttribute('aria-disabled') === 'true') { const why = bt.title.replace(/\(.*\)$/, ''), n = $('#runnote'), sm = $('#runsum');
      if (why === '증회 가능 0회') { const el = sm && getComputedStyle(sm).display !== 'none' ? sm : n; if (el === n) { n.textContent = why; n.classList.remove('warn'); } el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); return; }   /* 총량 제한은 노선 이름 없이 요약과 안내 줄을 칠함 */
      n.textContent = `${r.id}: ${why}`; n.classList.add('warn');
      requestAnimationFrame(() => { const h = document.querySelector('#tab-run .runhead'); if (h && h.offsetHeight) $('#runtbl').style.setProperty('--kh', `${h.offsetHeight}px`); }); return; }   /* 빨간 줄만큼 표 머리를 내림 */   /* 괄호 뜻은 단추 title과 산정 기준에 */
    if (+k > 0 && Object.values(f).reduce((a, b) => a + b, 0) >= C.routes.reduce((a, x) => a + par(x).n, 0)) return;   // 총 운행횟수 유지
    f[r.id] = Math.min(hi, Math.max(lo, f[r.id] + +k)); renderRun();
    const nb = document.querySelector(`#runtbl button[data-id="${CSS.escape(r.id)}"][data-k="${k}"]`), ob = document.querySelector(`#runtbl button[data-id="${CSS.escape(r.id)}"][data-k="${-k}"]`);
    if (nb && !nb.disabled) nb.focus(); else if (ob) ob.focus();   // 다시 그린 뒤 같은 단추로 초점
  }));
  // 지도: 노선마다 늘림(초록)  줄임(빨강)
  drawRoutes((r) => { const d = f[r.id] - par(r).n; return d > 0 ? '#069174' : d < 0 ? '#d64262' : '#3169b6'; },
    (r) => { const n0 = par(r).n, n1 = f[r.id]; return `${esc(r.id)}, ${n0 === n1 ? `${fmt(n0)}회/밤` : `${fmt(n0)} → ${fmt(n1)}회/밤`}`; });
  for (const r of C.routes) if (RL[r.id] && f[r.id] !== par(r).n) RL[r.id].bringToFront();   // 증회, 감회 노선이 변경 없음 선에 가리지 않게
  // 지도 선을 누르면 표의 그 노선 줄로(다른 탭처럼 지도 → 목록)
  for (const id in RL) RL[id].on('click', () => { const tr = tb.querySelector(`tr[data-r="${CSS.escape(id)}"]`); if (!tr) return; tr.scrollIntoView({ block: 'center' }); tr.classList.remove('flash'); void tr.offsetWidth; tr.classList.add('flash'); });
  setLegend('<b>운행횟수 재배분</b><br><span class="sw" style="background:#069174"></span>증회 <span class="sw" style="background:#d64262"></span>감회 <span class="sw" style="background:#3169b6"></span>변경 없음');
}

// ---------------- 첫 운행 조정 ----------------
// 빈 시간은 분 단위로 반올림한 값(자료)  '30분 이상' 기준
// 공백은 화면에 보인 분 단위 두 시각(반올림)의 차: 자료 gapSub, gapAll(초 단위 차)과 1분 안팎 다를 수 있으나 30분 이상 곳 수는 같음
const mnR = (s) => Math.round(s / 60);
function fPrep() {
  if (C.gap._p) return;
  for (const y of C.gap) if (!y.noN && y.firstN != null) { y.gS = mnR(y.firstN) - mnR(y.lastSub); y.gA = mnR(y.firstN) - mnR(Math.max(y.lastSub, y.lastBus || 0)); }
  C.gap._p = 1;
}
const fkey = () => { fPrep(); return S.fbase === 'sub' ? 'gS' : 'gA'; };
const gcol = (v) => (v >= 30 ? '#d64262' : v > 0 ? '#cf7008' : '#069174');
const gtcol = (v) => (v >= 30 ? '#b3264a' : v > 0 ? '#a35400' : '#007d60');   // 글자용 진한 색(흰 바탕 대비 4.5:1 이상). 지도 점은 gcol
const hmF = (s) => { if (s == null) return '없음'; const t = Math.round(s / 60), p2 = (x) => String(x).padStart(2, '0'); return `${p2(Math.floor(t / 60) % 24)}:${p2(t % 60)}`; };   // 이 탭은 분까지만
// 앞당김 최대 = 공백(막차 시각보다 앞당기면 그 첫차를 놓치므로), 5분 단위. 공백이 5분 미만이면 1분 단위
const fMax = (v) => Math.max(0, Math.min(60, Math.floor(v)));   // 공백 전체(분)까지: 5분 단위로 자르면 끝까지 당겨도 공백이 남음
const fGt = (v) => (v > 0 ? fmt(v) + '분' : '공백 없음');
let FM = {};   // 첫차 탭 지도 점(역 번호 → 점)
// 목록 제목 옆 곳 수: 고른 역을 앞당기면 '8 → 7곳'처럼(시험값)
const sameR = (x, y) => (x.nRoute ? y.nRoute === x.nRoute : y.g === x.g);
function firstCount(x) {
  const key = fkey(), L0 = C.gap.filter((z) => z.day === S.fday && !z.noN), n0 = L0.filter((y) => y[key] >= 30).length;
  const on = x && S.fshift, n1 = on ? L0.filter((y) => (sameR(x, y) ? y[key] - S.fshift : y[key]) >= 30).length : n0;
  const nt = Math.min(15, L0.filter((y) => y[key] > 0).length);   // 목록 줄 수(공백 상위 15곳): 소제목 곳 수와 목록 줄 수가 달라 보이지 않게
  $('#firstk').textContent = nt >= 15 ? '막차 후 공백 상위 15곳' : nt ? `막차 후 공백 역 ${nt}곳` : '막차 후 공백 역 없음';   // 목록 줄 수는 제목에
  $('#firstn').textContent = !nt ? '' : `${S.fday}, ` + (on && n1 !== n0 ? `30분 이상 ${n0}곳 → ${n1}곳` : `30분 이상 ${n0}곳`);   // 고른 막차 시각표(처음은 토요일)를 숫자 옆에   // 바뀔 때만 화살표
}
function fillSel(box, x) {
  const v = x[fkey()], g0 = Math.max(0, v); if (S.fshift > fMax(v)) S.fshift = fMax(v);
  const g1 = v - S.fshift;
  box.querySelector('.ft').textContent = hmF(x.firstN);                         // 당긴 시각은 아래 줄에(첫 줄 길이가 바뀌어 막대가 뛰지 않게)
  box.querySelector('.gtx').innerHTML = box.id !== 'fsel' ? (S.fshift ? `첫차 <b>${hmF(x.firstN)} → ${hmF(x.firstN - S.fshift * 60)}</b>` : '') : (S.fshift ? `첫차 <b>${hmF(x.firstN)} → ${hmF(x.firstN - S.fshift * 60)}</b>, ` : '') + `공백 <b>${g0 > 0 ? fmt(g0) + '분' : '없음'}${S.fshift ? ` → ${g1 > 0 ? fmt(g1) + '분' : '없음'}` : ''}</b>`;
  if (!S.fshift) box.querySelector('.gtx').innerHTML = '';   // 앞당기기 전 공백은 목록 줄에만(두 번 쓰지 않게)
  box.querySelector('input').setAttribute('aria-valuetext', `${S.fshift}분 앞당김`);
  box.querySelector('.sv').textContent = `${S.fshift}분`;
  { const m = +box.querySelector('input').max || 0; box.querySelectorAll('.fstep button').forEach((b) => b.setAttribute('aria-disabled', String(+b.dataset.d < 0 ? S.fshift <= 0 : S.fshift >= m))); }   // 끝에서 −/+ 흐리게
  // 같은 노선이 첫차인 역: 목록 값과 지도 점도 함께
  const key = fkey(); let zr = false;
  for (const y of C.gap) {
    if (y.day !== S.fday || y.noN || !sameR(x, y)) continue;
    const a = Math.max(0, y[key]), b = y[key] - S.fshift, gg = S.fshift ? b : a; if (S.fshift && a > 0 && b <= 0) zr = true;
    const n = document.querySelector(`#firstlist li[data-g="${CSS.escape(String(y.g))}"] .n`);
    if (n) { n.textContent = S.fshift ? `${fGt(a)} → ${fGt(b)}` : fGt(a); n.style.color = gtcol(gg); }
    const m = FM[y.g];
    if (m) { m.setRadius(3 + Math.min(12, Math.max(0, gg) / 4)); m.setStyle({ fillColor: gg >= 30 ? '#d64262' : gg > 0 ? '#cf7008' : '#1f9e74', fillOpacity: 0.85 }); m.setTooltipContent(gg > 0 ? `${esc(y.name)}, 막차 후 공백 ${fmt(gg)}분` : `${esc(y.name)}, 막차 후 공백 없음`); }
  }
  const fz = document.querySelector('#map .legend .fz'); if (fz) fz.hidden = !zr;   // 앞당겨 공백이 없어진 역(초록)이 있을 때만
  firstCount(x);
}
function mountSel(box, x) {
  const v = x[fkey()], mx = fMax(v);
  box.innerHTML = `${box.id === 'fsel' ? `<b>${esc(x.name)}</b>, ` : ''}${esc(x.nRoute || 'N버스')} ${esc(x.nStop)}<span class="ft" hidden></span>
    <label class="shl" for="fshift" hidden>첫차 앞당김 <b class="sv"></b> <small>${mx ? `최대 ${mx}분` : '공백 없음'}</small></label>
    <div class="fstep" hidden><button type="button" data-d="-1" aria-label="앞당김 줄이기"${mx ? '' : ' disabled'}>−</button><input id="fshift" type="range" min="0" max="${mx}" step="1" value="${Math.min(S.fshift, mx)}"${mx ? '' : ' disabled'} aria-label="${esc(x.name)} ${esc(x.nRoute || 'N버스')} 첫차 앞당김(분)"><button type="button" data-d="1" aria-label="앞당김 늘리기"${mx ? '' : ' disabled'}>+</button></div>
    <div class="gtx"></div>`;
  fillSel(box, x);
  // 끄는 동안에는 입력 칸을 다시 만들지 않고 글자만 바꿈(다시 만들면 끌기가 첫 칸에서 끊김). 최대 60분
  const inp = box.querySelector('input');
  let t0 = null;   /* 손가락: 트랙을 누르거나 세로로 밀 때 값이 뛰지 않게, 가로로 10px 넘게 끈 뒤에만 바꿈 */
  inp.addEventListener('input', (e) => { if (t0 && !t0.h) { e.target.value = t0.v; return; } S.fshift = +e.target.value; fillSel(box, x); });
  if (COARSE) {
    inp.addEventListener('touchstart', (e) => { const t = e.touches[0]; t0 = { x: t.clientX, y: t.clientY, v: S.fshift, h: false }; }, { passive: true });
    inp.addEventListener('touchmove', (e) => { if (!t0 || t0.h) return; const t = e.touches[0], dx = Math.abs(t.clientX - t0.x), dy = Math.abs(t.clientY - t0.y); if (dx > 10 && dx > dy) t0.h = true; }, { passive: true });
    const done = () => { if (t0 && !t0.h && S.fshift !== t0.v) { S.fshift = t0.v; inp.value = t0.v; fillSel(box, x); } else if (t0 && !t0.h) inp.value = t0.v; t0 = null; };
    inp.addEventListener('touchend', done); inp.addEventListener('touchcancel', done);
  }
  box.querySelectorAll('.fstep button').forEach((b) => b.addEventListener('click', () => { const st = mx >= 5 ? 5 : 1, nv = Math.max(0, Math.min(mx, +b.dataset.d > 0 ? Math.floor(S.fshift / st) * st + st : Math.ceil(S.fshift / st) * st - st));   /* 5분씩, 끝은 공백 전체 */ if (nv === S.fshift) return; S.fshift = nv; inp.value = nv; fillSel(box, x); }));
}
function renderFirst() {
  lyr.stn.clearLayers(); FM = {};
  const key = fkey();
  const all = C.gap.filter((x) => x.day === S.fday), list = all.filter((x) => !x.noN).sort((a, b) => b[key] - a[key]), noN = all.filter((x) => x.noN);
  const top = list.filter((y) => y[key] > 0).slice(0, 15);                  // 공백 없는 역은 목록에서 뺌
  const x = list.find((y) => y.g === S.fsel), inTop = !!x && top.includes(x);
  const gtxt = (v) => (v > 0 ? fmt(v) + '분' : '공백 없음');
  // 고른 역의 상자는 그 항목 바로 아래에(목록 아래쪽 역을 골라도 보이게). 목록 밖 역(지도에서 고름)은 목록 위 상자에
  // 30분 이상 역 수(이 탭의 기준: 분 단위 시각표, 성과 지표의 '0~4곳'은 1시간 칸 범위, 사용설명서 4절과 7절)
  firstCount(null);   // 성과지표 '0~4곳'(1시간 단위 운행횟수 범위)과 셈이 다른 것은 산정 기준에
  // 한 줄: 시각을 이름과 함께 나열(→는 시간 순서로 읽히므로 쓰지 않음: N버스 첫 통과가 일반 버스 막차보다 이를 수 있음)
  $('#firstlist').innerHTML = top.map((y) => `<li tabindex="0" role="button" aria-pressed="${S.fsel === y.g}" data-g="${esc(y.g)}"${S.fsel === y.g ? ' class="sel"' : ''}><span class="t"><b>${esc(y.name)}</b><span class="s">${S.fbase === 'all' ? (y.lastBus > y.lastSub ? `일반 버스 막차 ${hmF(y.lastBus)}` : `지하철 막차 ${hmF(y.lastSub)}`) : `막차 ${hmF(y.lastSub)}`}, ${esc(y.nRoute || 'N버스')} 첫차 ${hmF(y.firstN)}</span></span><span class="n" style="color:${gtcol(y[key])}">${gtxt(y[key])}</span></li>`
    + (inTop && y === x ? '<li class="selrow"><div class="selbox" id="fselin"></div></li>' : '')).join('');   // 빈 목록은 제목 '첫차 공백 역 없음'만
  $('#firstlist').querySelectorAll('li[data-g]').forEach((li) => onAct(li, () => pickStation(+li.dataset.g, true)));
  // 400m 안에 N버스 정류소가 없는 역: 첫 운행을 당겨도 메울 수 없음(노선과 정류소가 있어야 함)
  $('#nonn').textContent = noN.length > 12 ? `${noN.length}곳 중 12곳` : `${noN.length}곳`;
  $('#nonlist').innerHTML = noN.slice().sort((a, b) => b.nDist - a.nDist).slice(0, 12).map((y) => `<li tabindex="0" role="button" aria-pressed="${S.fnon === y.g}" data-g="${esc(y.g)}"${S.fnon === y.g ? ' class="sel"' : ''}><span class="t"><b>${esc(y.name)}</b><span class="s">가까운 정류소 ${esc(y.nStop)}</span></span><span class="n">${fmt(y.nDist)}m</span></li>`).join('');
  $('#nonlist').querySelectorAll('li').forEach((li) => onAct(li, () => {
    const y = all.find((z) => z.g === +li.dataset.g); if (!y) return;
    fmemSave(); S.fsel = null; S.fshift = 0; S.fnon = y.g; renderFirst();
    map.fitBounds(L.latLngBounds([[y.y, y.x], [y.ny, y.nx]]), { paddingTopLeft: [150, 40], paddingBottomRight: [190, 40], maxZoom: 15 });   /* 양옆 이름표가 지도 밖으로 잘리지 않게 */
  }));
  const yn = noN.find((z) => z.g === S.fnon);
  if (yn) {   // 고른 '정류소 없는 역'과 가장 가까운 N버스 정류소를 점선으로
    L.polyline([[yn.y, yn.x], [yn.ny, yn.nx]], { pane: 'lines', color: '#8b96bd', weight: 2, dashArray: '4 4' }).addTo(lyr.stn);
    L.circleMarker([yn.ny, yn.nx], { pane: 'lines', radius: 6, color: '#ffffff', weight: 2, fillColor: '#2f6fec', fillOpacity: 1 }).bindTooltip(`${esc(yn.nStop)}(${fmt(yn.nDist)}m)`, { className: 'lbltip', permanent: true, direction: 'right' }).addTo(lyr.stn);
    L.circleMarker([yn.y, yn.x], { pane: 'lines', radius: 6, color: '#ffffff', weight: 2, fillColor: '#8b96bd', fillOpacity: 1 }).bindTooltip(esc(yn.name), { className: 'lbltip', permanent: true, direction: 'left' }).addTo(lyr.stn);
  }
  for (const y of noN) {
    L.circleMarker([y.y, y.x], { pane: 'lines', radius: 4, color: '#ffffff', weight: 1, fillColor: '#8b96bd', fillOpacity: 0.8 })
      .bindTooltip(`${esc(y.name)}, 가까운 정류소 ${fmt(y.nDist)}m`, { className: 'lbltip' }).addTo(lyr.stn);
  }
  for (const y of list.slice().reverse()) {   // 공백 큰 역을 나중에(위에) 그림: 겹친 점에서 1위 역을 가리킬 수 있게
    const g = y[key];
    if (g <= 0) continue;
    FM[y.g] = L.circleMarker([y.y, y.x], { pane: 'lines', radius: 3 + Math.min(12, g / 4), color: '#ffffff', weight: 1, fillColor: g >= 30 ? '#d64262' : '#cf7008', fillOpacity: 0.85 })
      .bindTooltip(`${esc(y.name)}, 막차 후 공백 ${fmt(g)}분`, { className: 'lbltip' }).on('click', () => pickStation(y.g, false)).addTo(lyr.stn);
  }
  $('#fsel').hidden = !(x && !inTop);
  if (x) {
    mountSel(inTop ? $('#fselin') : $('#fsel'), x);
    L.polyline([[x.y, x.x], [x.ny, x.nx]], { pane: 'lines', color: '#9fb4ff', weight: 2, dashArray: '4 4' }).addTo(lyr.stn);
    L.circleMarker([x.ny, x.nx], { pane: 'lines', radius: 6, color: '#ffffff', weight: 2, fillColor: '#2f6fec', fillOpacity: 1 }).bindTooltip(`${esc(x.nRoute ? x.nRoute + ' ' : '')}${esc(x.nStop)}`, { className: 'lbltip', permanent: true, direction: 'right' }).addTo(lyr.stn);
    if (!map.getBounds().contains([x.y, x.x])) map.setView([x.y, x.x], 14);
  }
  setLegend('<b>막차 후 공백' + (S.fbase === 'sub' ? '' : '(일반 버스 막차 포함)') + '</b><br><span class="sw dot" style="background:#d64262"></span>30분 이상 &nbsp;<span class="sw dot" style="background:#cf7008"></span>30분 미만<span class="fz"' + (S.fshift ? '' : ' hidden') + '> &nbsp;<span class="sw dot" style="background:#1f9e74"></span>공백 없음</span><br><span class="sw dot" style="background:#8b96bd"></span>정류소 없는 역(400m)<br>점 크기 = 공백(분)');
}
// 역 고르기: 다시 그린 뒤 같은 항목으로 초점을 돌려주고(키보드), 고른 역의 상자가 보이게 옮김
// 역마다 앞당김 값을 기억: 다른 역을 눌렀다 돌아와도 그대로. 같은 역을 다시 눌러 닫으면 지움
const FMEM = {};
const fmk = (g) => `${S.fday}|${S.fbase}|${g}`;
function fmemSave() { if (S.fsel != null) FMEM[fmk(S.fsel)] = S.fshift; }
function pickStation(g, fromList) {
  const again = S.fsel === g;   // 같은 역을 다시 누르면 상자를 닫음(앞당김도 0)
  if (again) delete FMEM[fmk(g)]; else fmemSave();
  S.fsel = again ? null : g; S.fshift = again ? 0 : (FMEM[fmk(g)] || 0); S.fnon = null; renderFirst();
  const li = document.querySelector(`#firstlist li[data-g="${CSS.escape(String(g))}"]`), box = document.querySelector('#firstlist .selrow') || $('#fsel');
  if (fromList && li) li.focus({ preventScroll: true });
  if (box && !box.hidden) box.scrollIntoView({ block: 'nearest' });
  const x = !again && C.gap.find((z) => z.g === g && z.day === S.fday);   /* 오른쪽 정류소 이름표가 화면 밖으로 잘리지 않게 */
  if (x && x.ny != null && map.getSize().x < 700) { map.panInside([x.y, x.x], { paddingTopLeft: [60, 40], paddingBottomRight: [60, 100], animate: false }); map.panInside([x.ny, x.nx], { paddingTopLeft: [60, 40], paddingBottomRight: [190, 100] }); }   // 아래 100px: 범례 단추와 출처 줄
}

// ---------------- 분담률 분석: data/share_bridge.json(scripts/opt2/share_bridge.py), data/fare_offset.json(scripts/opt2/fare_offset.py) ----------------
// 최적화 효과(분)를 연구 문헌 탄력성 범위로 01시부터 04시까지 대중교통 분담률(%p)으로 바꾼 추정. 막대 = 가운데 값, 선 = 낮음~높음.
// 요금 수입, 순비용: 늘어난 승차의 요금과 서울시 표준운송원가 정산 방식의 운행비.
// 공급 쪽 수단으로 올릴 수 있는 만큼과 규모를 키운 묶음, 수요 쪽 대책을 함께 보여 줌.
let SB = null, FO = null;
const fmtN = (x, d = 0) => Number(x).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d });
const man = (x) => fmtN(x / 1e4);
const pct = (x) => (x == null ? '자료 없음' : `${Math.round(x * 100)}%`);
const SHORT = { joint: ['추천안'], add40: ['증편', '+40시간'], r2: ['신설', '노선'], app: ['막차계산기', '(가정)'] };   // 가정임을 그래프에도
// 정책, 묶음, 대안 이름: 자료(share_bridge.json)의 name은 그대로 두고 화면에서만 실무 용어로 바꿈
const LEVER_NAME = { joint: '추천안(시간표 + 거점 대기, 증차 없음)', add40: '증편 +40시간/밤(시간표만 조정 안 기준)', r2: '신설 노선 +10대', app: '막차계산기(가정: 실시간 도착 정보 사례 준용)' };
// 묶음 A의 증편은 시간표만 조정 안 기준(자료 add120, 다른 탭과 같은 이름), 막차계산기는 다른 표처럼 '(가정)'
const BUNDLE_NAME = { b_add120: '묶음 A: 추천안 + 증편 +120시간(시간표만 조정 기준) + 막차계산기(가정)', b_goal_r2_10: '묶음 B: 증차 최대안 + 신설 노선 +10대 + 막차계산기(가정)', b_goal_r2_40: '묶음 C: 증차 최대안 + 신설 노선 +40대 + 막차계산기(가정)' };
const ALT_NAME = { '목표 우선 공동 탐색': '증차 최대안(추천안과 증편 +40시간 대신)', '운행 +120시간': '증편 +120시간/밤(+40시간 대신)', '운행 약 +200시간': '증편 약 +200시간/밤(+40시간 대신)', '새 노선 R2 +20대': '신설 노선 +20대(+10대 대신)', '새 노선 R2 +40대': '신설 노선 +40대(+10대 대신)' };
const levName = (L) => LEVER_NAME[L.id] || L.name, bunName = (b) => BUNDLE_NAME[b.id] || b.name;
async function renderShare() {
  if (!SB) {
    try { SB = await (await fetch('data/share_bridge.json', { cache: 'no-store' })).json(); }
    catch (e) { $('#bridge').textContent = '자료를 불러오지 못했습니다: ' + e; return; }
  }
  if (!FO) {
    try { FO = await (await fetch('data/fare_offset.json', { cache: 'no-store' })).json(); }
    catch (e) { FO = { err: String(e) }; }
  }
  if (S.tab !== 'share') return;
  const fareOf = (id) => (FO && FO.rows ? FO.rows.find((r) => r.id === id) : null);
  const J = SB, B = J.base.share;
  const bs = J.bundles || [];
  const big = bs.reduce((m, b) => (!m || b.after.mid > m.after.mid ? b : m), null);  // 가장 크게 올리는 묶음
  const bigName = big ? bunName(big).split(':')[0] : '';
  // 숫자 칸, 그래프, 표 모두 소수 둘째 자리(25.95 + 0.88 ≈ 26.84로 맞아 보이게)
  // 묶음과 4개 정책의 비용, 수입, 순비용은 부분(정책 줄)의 보이는 만 원 값을 더함: 부분합과 1만 원 어긋나지 않게
  // 순비용 범위 = 비용 하한 − 수입 상한 ~ 비용 상한 − 수입 하한, 연간 = 1밤 × 자료 year_nights
  const m4 = (x) => Math.round(x / 1e4);
  const money = (ids) => {
    const fs = ids.map(fareOf); if (!fs.every((f) => f && f.cost && f.rev)) return null;
    const S = (g, k) => fs.reduce((s, f) => s + m4(f[g][k]), 0), raw = fs.reduce((s, f) => s + f.cost.mid - f.rev.mid, 0);
    return { c: S('cost', 'mid'), r: S('rev', 'mid'), clo: S('cost', 'lo'), chi: S('cost', 'hi'), rlo: S('rev', 'lo'), rhi: S('rev', 'hi'), veh: fs.reduce((s, f) => s + Math.round(f.veh || 0), 0), n: S('cost', 'mid') - S('rev', 'mid'), nlo: S('cost', 'lo') - S('rev', 'hi'), nhi: S('cost', 'hi') - S('rev', 'lo'), yr: raw * ((FO && FO.year_nights) || 365) / 1e8 };
  };
  const sN = (x) => `${x < 0 ? '−' : ''}${fmtN(Math.abs(x))}`;
  const fBig = big && FO && FO.bundles ? FO.bundles.find((b) => b.id === big.id) : null;
  const mon4 = money(J.levers.map((L) => L.id)), monB = fBig && fBig.parts ? money(fBig.parts) : null;
  const dpp = (x) => `+${(Math.round(x * 100) / 100 - Math.round(B * 100) / 100).toFixed(2)}%p`;   // 보이는 두 값의 차
  // 카드 괄호는 증가분 범위(%p와 짝), 합은 뜻이 읽히게 '중복 미차감'
  const dl = (x) => (x - B).toFixed(2), rngP = (o) => `<wbr><span style="white-space:nowrap">(${dl(o.lo)}~${dl(o.hi)}%p)</span>`;   // '중복 미차감'과 하한~상한 뜻은 산정 기준에
  // 카드는 연 순비용과 그 범위(억 원): 예산은 연 단위로 읽음. 범위 = 1밤 하한과 상한(보이는 만 원) × 365
  const yN = (FO && FO.year_nights) || 365, sN1 = (x) => `${x < 0 ? '−' : ''}${fmtN(Math.abs(x), 1)}`;
  const netK = (o) => (o == null ? '' : `<br>순비용 연 ${fmtN(o.yr, 1)}억 원`);
  $('#sharekpi').innerHTML = [
    [`${B.toFixed(2)}<small>%</small>`, '현행 대중교통'],   // 범위를 카드에
    // 증가분이 아니라 적용 뒤 수준임을, 중복 효과를 빼지 않은 합
    [`${J.after.mid.toFixed(2)}<small>%</small>`, `4개 정책 합 ${dpp(J.after.mid)}${rngP(J.after)}${netK(mon4)}`],
    ...(big ? [[`${big.after.mid.toFixed(2)}<small>%</small>`, `${esc(bigName)} ${dpp(big.after.mid)}${rngP(big.after)}${netK(monB)}`]] : []),
  ].map(([v, k]) => `<div class="kpi"><div class="v">${v}</div><div class="k">${k}</div></div>`).join('');

  // 막대 설명은 이름과 값만(비용과 수입은 아래 표). 통행 단위는 표와 같은 '회/밤'
  const items = [{ kind: 'tot', short: ['현행'], name: `현행 ${J.window}, 2km 초과 대중교통 수단분담률`, y0: 0, y1: B,
    tip: `대중교통 ${fmtN(J.base.T)}회/밤, 전체 ${fmtN(J.base.all)}회/밤` }];
  let run = B;
  for (const L of J.levers) {
    items.push({ kind: 'lev', short: SHORT[L.id] || [L.name], name: levName(L), y0: run, y1: run + L.pp.mid, lo: run + L.pp.lo, hi: run + L.pp.hi, L,
      tip: `+${L.pp.mid.toFixed(2)}%p(${L.pp.lo.toFixed(2)}~${L.pp.hi.toFixed(2)}), 통행 +${fmtN(L.trips.mid)}회/밤` });
    run += L.pp.mid;
  }
  // 같은 26.84%를 카드와 같은 이름으로, 묶음 막대는 '다른 조합'을 이름에
  items.push({ kind: 'tot', short: ['4개 정책', '합'], name: '4개 정책 합', y0: 0, y1: run, lo: J.after.lo, hi: J.after.hi,
    tip: `예상 ${run.toFixed(2)}%(${J.after.lo.toFixed(2)}~${J.after.hi.toFixed(2)}%), 통행 +${fmtN(J.total.mid)}회/밤` });
  // 묶음 C는 4개 정책 대신 증차 최대안을 바탕으로 한 조합
  if (big) items.push({ kind: 'big', short: [bigName], name: bunName(big), y0: 0, y1: big.after.mid, lo: big.after.lo, hi: big.after.hi,
    tip: `예상 ${big.after.mid.toFixed(2)}%(${big.after.lo.toFixed(2)}~${big.after.hi.toFixed(2)}%), 4개 정책과 다른 조합` });

  const W = 420, H = 260, ml = 28, mr = 6, mt = 24, mb = 38;
  const ymin = Math.max(0, Math.floor(B - 1)), ymax = Math.ceil(Math.max(J.after.hi, big ? big.after.hi : 0) + 0.7);
  const sy = (v) => mt + (H - mt - mb) * (1 - (Math.max(v, ymin) - ymin) / (ymax - ymin));
  const n = items.length, slot = (W - ml - mr) / n, bw = Math.min(32, slot * 0.62);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="group" aria-label="${esc(J.window)} 수단분담률 ${B.toFixed(2)}%, 4개 정책 적용 시 ${run.toFixed(2)}%${big ? `, ${esc(bigName)} ${big.after.mid.toFixed(2)}%` : ''}">`;
  svg += '<defs><pattern id="brhatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
    + '<line x1="0" y1="0" x2="0" y2="6" stroke="#e76624" stroke-width="2"/></pattern></defs><g class="ax">';
  for (let v = ymin; v <= ymax; v++) svg += `<line x1="${ml}" x2="${W - mr}" y1="${sy(v)}" y2="${sy(v)}"/><text x="${ml - 4}" y="${sy(v) + 4}" text-anchor="end">${v}</text>`;
  // 세로축을 잘랐다는 표시는 축 머리에(묶음 막대 설명처럼 보이지 않게)
  svg += `<text x="${ml - 4}" y="${mt - 10}">%(${ymin} 아래 생략)</text></g>`;
  items.forEach((it, i) => {
    const cx = ml + slot * (i + 0.5), x = cx - bw / 2, ya = sy(it.y1), yb = sy(it.y0), h = Math.max(1.5, yb - ya);
    // 묶음 막대는 '적용 후'에 더한 것이 아니라 다른 조합이라 잇는 점선을 긋지 않음
    if (i < n - 1 && items[i + 1].kind !== 'big') svg += `<line class="cn" x1="${x + bw}" x2="${ml + slot * (i + 1.5) - bw / 2}" y1="${ya}" y2="${ya}"/>`;
    if (it.kind === 'big') svg += `<line class="tg" x1="${ml + slot * i}" x2="${ml + slot * i}" y1="${mt}" y2="${H - 4}"/>`;   // 폭포와 떼어 놓는 세로선
    let g = `<g class="bar" tabindex="0" role="img" data-i="${i}" aria-label="${esc(it.name)}: ${esc(it.tip)}">`;
    g += `<rect class="hit" x="${cx - slot / 2}" y="${mt}" width="${slot}" height="${H - mt - mb}"/>`;
    if (it.kind === 'big') g += `<rect class="m" x="${x}" y="${ya}" width="${bw}" height="${h}" fill="url(#brhatch)" stroke="#e76624" stroke-width="1.5" rx="2"/>`;
    else g += `<rect class="m" x="${x}" y="${ya}" width="${bw}" height="${h}" fill="${it.kind === 'lev' ? '#338ced' : '#6f6f6f'}" rx="2"/>`;
    if (it.lo != null) {
      const a = sy(it.lo), b = sy(it.hi);
      g += `<line class="wh" x1="${cx}" x2="${cx}" y1="${a}" y2="${b}"/><line class="wh" x1="${cx - 4}" x2="${cx + 4}" y1="${a}" y2="${a}"/><line class="wh" x1="${cx - 4}" x2="${cx + 4}" y1="${b}" y2="${b}"/>`;
    }
    const top = it.hi != null ? Math.min(sy(it.hi), ya) : ya;
    // 정책 막대가 소수 둘째 자리라 합계 막대도 둘째 자리까지(26.0 + 0.88 = 26.8처럼 안 맞아 보이지 않게 25.95 + 0.88 → 26.84)
    const lab = it.kind === 'lev' ? `+${it.L.pp.mid.toFixed(2)}%p` : `${it.y1.toFixed(2)}%`;   // 증가분은 %p
    g += `<text class="lab" x="${cx}" y="${top - 5}" text-anchor="middle">${lab}</text>`;
    g += `<text class="xl" x="${cx}" y="${H - mb + 14}" text-anchor="middle">${it.short.map((s, k) => `<tspan x="${cx}" dy="${k ? 13 : 0}">${esc(s)}</tspan>`).join('')}</text></g>`;
    svg += g;
  });
  $('#bridge').innerHTML = svg + '</svg>';
  const tip = $('#bridgetip');
  // 말풍선은 누른 막대 반대쪽 절반에(누른 막대 값을 가리지 않게)
  const show = (i) => { const it = items[i]; tip.innerHTML = `<b>${esc(it.name)}</b><br>${esc(it.tip)}`;
    const R = i >= n / 2; tip.style.left = R ? '6px' : '50%'; tip.style.right = R ? '50%' : '6px'; tip.hidden = false; };
  if (!renderShare.esc) { renderShare.esc = 1; document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { const t = $('#bridgetip'); if (t) t.hidden = true; } }); }
  document.querySelectorAll('#bridge g.bar').forEach((g) => {
    const i = +g.dataset.i;
    // 다른 막대에 초점이 남아 있으면 풀어 테두리와 말풍선이 같은 막대를 가리키게, Esc로 닫기
    g.addEventListener('mouseenter', () => { const a = document.activeElement; if (a && a !== g && a.closest && a.closest('#bridge')) a.blur(); show(i); });
    g.addEventListener('focus', () => show(i));
    g.addEventListener('keydown', (e) => { if (e.key === 'Escape') tip.hidden = true; });   // 포커스는 막대에 둠
    g.addEventListener('mouseleave', () => { tip.hidden = true; }); g.addEventListener('blur', () => { tip.hidden = true; });
  });

  const rng = (o, d) => `${fmtN(o.lo, d)}~${fmtN(o.hi, d)}`;
  // 대안마다 차량과 추가 운행비용(fare_offset.json 같은 id)을 붙여 재정을 견주게
  const nw = (t) => `<span style="white-space:nowrap">${t}</span>`;
  // 이름에 '+n대'가 있으면 대수를 되풀이하지 않음
  // 증편은 거점 대기 없는 안에 더한 몫(자료 add40 = 요금수입 표와 같은 기준)
  const TB_NAME = { joint: '추천안', app: '막차계산기(가정)' };   // 긴 이름은 그래프 말풍선과 산정 기준에
  let tb = J.levers.map((L) => `<tr><td>${esc(TB_NAME[L.id] || levName(L))}${L.id === 'add40' && fareOf('add40') && fareOf('add40').veh ? `<small>약 ${Math.round(fareOf('add40').veh)}대</small>` : ''}</td><td>${fmtN(L.trips.mid)}<small>${rng(L.trips, 0)}</small></td>`
    + `<td>+${L.pp.mid.toFixed(2)}<small>${rng(L.pp, 2)}</small></td></tr>`).join('');
  // 합계 증가폭은 보이는 분담률끼리 뺀 값(26.84 − 25.95 = 0.89, 정책 줄 합과 같게), 통행 합계는 보이는 줄 값의 합
  const r2 = (x) => Math.round(x * 100) / 100, dB = (x) => (r2(x) - r2(B)).toFixed(2);
  const tS = (k) => J.levers.reduce((s, L) => s + Math.round(L.trips[k]), 0);
  tb += `<tr class="sum"><td>4개 정책 합</td><td>${fmtN(tS('mid'))}<small>${fmtN(tS('lo'))}~${fmtN(tS('hi'))}</small></td><td>+${dB(J.after.mid)}<small>${dB(J.after.lo)}~${dB(J.after.hi)}</small></td></tr>`;
  $('#sharetbl tbody').innerHTML = tb;
  // 별도 검토 대안은 표로: 무엇 대신인지는 사용설명서
  $('#sharealt').innerHTML = J.alts.map((a) => { const nm = a.name.split(' \u2014 ')[0].replace(/\(.*\)$/, ''), f = fareOf(a.id), an = (ALT_NAME[nm] || nm).replace(/\(.*\)$/, '').replace('/밤', '');
    return `<tr><td>${esc(an)}</td><td>+${a.pp.mid.toFixed(2)}</td><td>${fmtN(a.trips.mid)}</td><td>${f && f.veh ? `약 ${Math.round(f.veh)}대` : '—'}</td><td>${f && f.cost ? man(f.cost.mid) : '—'}</td><td>${f && f.rev ? man(f.rev.mid) : '—'}</td></tr>`; }).join('');
  // 묶음 표: 적용 뒤 분담률은 share_bridge.json, 운행비와 회수율은 fare_offset.json(같은 id)
  const fb = (id) => (FO && FO.bundles ? FO.bundles.find((b) => b.id === id) : null);
  // 묶음 순비용(비용 − 수입, 보이는 만 원 값끼리): 예산 보고에 쓰게 비용 아래 작게
  // 비용, 수입, 순비용(범위) 칸을 나눔, 회수율 칸은 두지 않음(비용 없는 정책 수입이 섞여 뜻이 갈림)
  const monTd = (o) => (o ? `<td>${fmtN(o.c)}<small>${fmtN(o.clo)}~${fmtN(o.chi)}</small></td><td>${fmtN(o.r)}<small>${fmtN(o.rlo)}~${fmtN(o.rhi)}</small></td><td>${sN(o.n)}<small>${sN(o.nlo)}~${sN(o.nhi)}</small></td>` : '<td colspan="3">자료 없음</td>');
  // 맨 위에 그래프의 4개 정책 합(정책 행의 비용과 수입을 더함)
  // 정책 이름은 그래프, 통행 표와 같게(막차계산기 붙여 씀, 신설 노선 +10대)
  // 증편 기준은 묶음 A와 같게 적음
  const lvShort = (L) => (L.id === 'app' ? '막차계산기(가정)' : L.id === 'add40' ? '증편 +40시간' : levName(L).replace(/\(.*\)$/, '').replace('/밤', ''));
  // 회수율은 묶음마다 비용 없는 정책(추천안, 막차계산기) 수입까지 넣은 값(자료 bundles도 같음) → 열 머리에 밝힘
  const vehS = (o) => (o && o.veh ? `, <span style="white-space:nowrap">약 ${fmtN(o.veh)}대</span>` : '');   // 좁은 단에서 '약 / 29대'로 갈리지 않게
  // 묶음 구성은 짧게(막차계산기(가정)는 모든 묶음에 있어 산정 기준에, 긴 이름은 그래프 말풍선에)
  const BUN_SHORT = { b_add120: '추천안 + 증편 +120시간', b_goal_r2_10: '증차 최대안 + 신설 노선 +10대', b_goal_r2_40: '증차 최대안 + 신설 노선 +40대' };
  $('#bundletbl tbody').innerHTML = `<tr class="sum"><td>4개 정책 합${mon4 && mon4.veh ? `<small>약 ${fmtN(mon4.veh)}대</small>` : ''}</td>`
    + `<td>${J.after.mid.toFixed(2)}%<small>${dpp(J.after.mid)}</small></td>`
    + `${monTd(mon4)}</tr>`
    + bs.map((b) => {
      const f = fb(b.id), bn = bunName(b), i = bn.indexOf(': '), mo = f && f.parts ? money(f.parts) : null;
      // 묶음 A의 증편 기준은 이름(BUNDLE_NAME)에: 요금수입 표의 증편과 같은 기준
      return `<tr><td>${esc(i > 0 ? bn.slice(0, i) : bn)}<small>${esc((BUN_SHORT[b.id] || (i > 0 ? bn.slice(i + 2) : '')).replace(/^, /, ''))}${vehS(mo)}</small></td>`
        + `<td>${b.after.mid.toFixed(2)}%<small>${dpp(b.after.mid)}</small></td>`
        + `${monTd(mo)}</tr>`;
    }).join('');
  renderFare();
}

function renderFare() {
  if (!FO || FO.err || !FO.rows) {
    $('#farenote').textContent = '요금수입 자료를 불러오지 못했습니다' + (FO && FO.err ? ': ' + FO.err : '');
    return;
  }
  $('#farenote').textContent = '';
  // 산정 기준의 1회 평균 요금(자료 fare.mid)
  if ($('#shFare') && FO.fare) $('#shFare').textContent = `(${fmtN(FO.fare.mid)}원, 기후동행카드와 환승은 0원)`;
  // 운행비가 0이면 회수율(수입 ÷ 운행비)은 셀 수 없음 → '해당 없음'. 순비용이 음수면(수입만 늚) 빼기표는 '−'
  const recNA = (r, v) => (v != null ? null : r.cost && !(r.cost.mid > 0) ? '비용 없음' : '자료 없음');
  const manS = (x) => (x < 0 ? '−' : '') + man(Math.abs(x)), M4 = (x) => Math.round(x / 1e4);
  $('#faretbl tbody').innerHTML = FO.rows.filter((r) => r.kind === 'lever').map((r) => {
    // 증편 +40시간은 시간표만 조정 안에 더한 몫: '개선안 비교', 아래 규모별 표(추천 시간표 기준)와 값이 달라 기준을 이름 줄에
    // 막차계산기는 운행비용만 0(앱 구축과 운영비는 표 밖)
    const car = r.veh > 0.05 ? `약 ${Math.round(r.veh)}대` : '';   // km와 기준은 산정 기준에   // 추천안 '증차 없음'은 이름, 비용 0과 겹쳐 뺌
    // 회수율 범위는 운행비용 범위까지 섞여 화면 숫자로 되짚을 수 없어 가운데 값만
    const rec = recNA(r, r.recovery.mid) || pct(r.recovery.mid);
    // 기준은 무엇이 빠졌는지로, 막차계산기는 다른 표처럼 '(가정)', 순비용은 보이는 값끼리 뺌
    const nm = ({ joint: '추천안', app: '막차계산기(가정)' })[r.id] || LEVER_NAME[r.id] || r.name;   // 정책별 변화 표와 같은 이름   // 막차계산기는 SHORT에 '(가정)'이 있음
    const sm = /\+\d+대/.test(nm) ? '' : car;   // 기준은 이름에(개선안 비교의 '증편 +40시간/밤'과 다른 항목임을 이름으로)   // 개선안 비교 표(추천안 기준)와 수입이 다른 까닭
    return `<tr><td>${esc(nm)}${sm ? `<small>${sm}</small>` : ''}</td><td>${man(r.cost.mid)}${r.cost.hi > 0 ? `<small>${man(r.cost.lo)}~${man(r.cost.hi)}</small>` : ''}</td><td>${man(r.rev.mid)}<small>${man(r.rev.lo)}~${man(r.rev.hi)}</small></td>`
      // 순비용 범위 = 비용 하한 − 수입 상한 ~ 비용 상한 − 수입 하한(묶음 표와 같게)
      + `<td>${manS((M4(r.cost.mid) - M4(r.rev.mid)) * 1e4)}<small>${manS((M4(r.cost.lo) - M4(r.rev.hi)) * 1e4)}~${manS((M4(r.cost.hi) - M4(r.rev.lo)) * 1e4)}</small></td><td>${rec}</td></tr>`;
  }).join('');
  // 공동 탐색 곡선은 현행 대비, 차량 없이 얻는 시간표와 거점 기다리기 몫(+0 줄)이 들어 있어, 그 몫을 뺀 '늘린 몫' 회수율을 따로 보임
  const cc = FO.curve.filter((r) => r.kind === 'cc');
  const c0 = cc.find((r) => r.level === 0);
  // '전체 회수율'(추천안 수입 47 포함 ÷ 증편 비용)은 노선망 전체로 읽혀 빼고 증편분만. +0 줄 = 추천안(자료 cc0 = 시간표와 거점 기다리기)
  $('#curvetbl tbody').innerHTML = cc.map((r) => {
    const inc = r.level > 0 && c0 ? (r.rev.mid - c0.rev.mid) / r.cost.mid : null;
    return `<tr><td>${r.level ? `+${Number(r.level)}` : '+0 <small>추천안</small>'}</td><td>${r.veh > 0.05 ? `약 ${Math.round(r.veh)}대` : '증차 없음'}</td><td>${man(r.cost.mid)}</td><td>${man(r.rev.mid)}</td>`
      + `<td>${inc == null ? (r.level > 0 ? '자료 없음' : '비용 없음') : pct(inc)}</td></tr>`;
  }).join('');
}

// ---------------- 화면 고르기 ----------------
// 덧붙인 탭: window.CONSOLE_EXT[탭 이름] = { show, hide } (예: js/console_layers.js)
// 들어갈 때 지도를 스스로 맞추는 탭(안 비교는 좁은 화면에서 확대 10까지 넓힘): 떠날 때 들어가기 전 보기로 되돌림
const VIEW_TABS = new Set(['plans', 'drt']);
const VW = { tab: null, saved: null };
function render() {
  if (S.tab !== VW.tab) {
    if (VW.saved && VIEW_TABS.has(VW.tab)) map.setView(VW.saved.c, VW.saved.z, { animate: false });
    else if (VW.tab && map.getZoom() > 11) map.setView([37.555, 126.99], 11, { animate: false });   // 12 이하 확대도 되돌림   // 목록 행으로 확대한 보기는 다른 탭에 남기지 않음
    VW.saved = VIEW_TABS.has(S.tab) ? { c: map.getCenter(), z: map.getZoom() } : null;
    VW.tab = S.tab;
  }
  lyr.pair.clearLayers(); lyr.req.clearLayers(); lyr.stn.clearLayers();
  const ext = window.CONSOLE_EXT || {};
  for (const k in ext) if (k !== S.tab && ext[k].hide) ext[k].hide();
  ffSync(false);
  drawDongs();
  if (S.tab === 'gap') { drawRoutes(); drawPairs(); renderGap(); }
  else if (S.tab === 'req') { lyr.nroute.clearLayers(); renderReq(); }
  else if (S.tab === 'run') renderRun();
  else if (S.tab === 'share') { lyr.nroute.clearLayers(); renderShare(); }
  else if (ext[S.tab]) { lyr.nroute.clearLayers(); ext[S.tab].show(); }
  else { lyr.nroute.clearLayers(); renderFirst(); }
}
function bindSeg(sel, attr, set, after) {
  document.querySelectorAll(`${sel} button`).forEach((b) => b.addEventListener('click', () => {
    document.querySelectorAll(`${sel} button`).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); set(b.dataset[attr]); render();
    if (after) after();
  }));
}
// 고른 역의 상자를 보이는 곳으로(기준을 바꾸면 목록 순서가 바뀌어 상자가 화면 밖으로 갈 수 있으므로)
function revealSel() {
  if (S.fsel == null) return;
  const box = document.querySelector('#firstlist .selrow') || $('#fsel');
  if (box && !box.hidden) box.scrollIntoView({ block: 'nearest' });
}
function bindUI() {
  const tabs = [...document.querySelectorAll('.tabs button[role=tab]')];
  // 주소 끝 #탭이름으로 바로 열기(예: console.html#plans). 탭을 바꾸면 주소 끝도 바꿈(뒤로 가기 기록은 늘리지 않음)
  const byHash = () => { let h = ''; try { h = decodeURIComponent(location.hash.slice(1)); } catch (e) { /* 깨진 주소 */ } return tabs.find((b) => b.dataset.tab === h) || null; };
  const SCR = {};   // 탭별 패널 스크롤 위치: 뒤로 가기로 돌아오면 읽던 자리
  const pick = (b, keepHash, push, back) => {
    SCR[S.tab] = $('#panel').scrollTop;
    S.tab = b.dataset.tab;
    // 탭을 누르면 방문 기록을 쌓아 브라우저 뒤로 가기가 앞 탭으로(화면 안내 등은 바꾸기만)
    if (!keepHash && window.history && history.replaceState) { try { const u = S.tab === 'home' ? location.pathname + location.search : '#' + S.tab; if (push && u !== (location.hash ? location.hash : location.pathname + location.search)) history.pushState(null, '', u); else history.replaceState(null, '', u); } catch (e) { /* file:// 등 */ } }
    $('#app').dataset.view = S.tab;
    document.title = S.tab === 'home' ? '올빼미랩 콘솔' : b.textContent.trim() + ' | 올빼미랩 콘솔';   // 탭마다 창 제목(접근성)
    $('#panel').scrollTop = 0;
    b.scrollIntoView({ block: 'nearest', inline: 'center' });
    if (S.tab !== 'share') map.invalidateSize({animate:false});
    tabs.forEach((x) => { x.setAttribute('aria-selected', String(x === b)); x.tabIndex = x === b ? 0 : -1; });
    document.querySelectorAll('.tab').forEach((t) => { t.hidden = t.id !== 'tab-' + S.tab; });
    map.closePopup(); map.eachLayer((l) => { if (l.closeTooltip) l.closeTooltip(); });   // 앞 탭의 풍선과 툴팁이 남지 않게
    render();
    if (back && SCR[S.tab]) $('#panel').scrollTop = SCR[S.tab];
  };
  // 처음 화면 카드와 안내가 씀. focus면 새 탭의 제목으로 초점을 옮김(카드 단추를 누른 뒤 초점이 문서 처음으로 떨어지지 않게)
  window.OLB_PICK = (id, focus, push) => {
    const b = tabs.find((x) => x.dataset.tab === id); if (!b) return false;
    pick(b, false, push);
    if (focus) { const h = document.querySelector(`#tab-${CSS.escape(id)} .qh-q`); if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); } }
    return true;
  };
  window.addEventListener('hashchange', () => { const b = byHash(); if (b && b.dataset.tab !== S.tab) pick(b, true); });
  window.addEventListener('popstate', () => { const b = byHash() || tabs.find((x) => x.dataset.tab === 'home'); if (b && b.dataset.tab !== S.tab) pick(b, true, false, true); });   // 뒤로 가기로 개요(주소 # 없음)까지
  { const h1 = document.querySelector('header h1'); if (h1) { const go = () => { const b = tabs.find((x) => x.dataset.tab === 'home'); if (b && S.tab !== 'home') pick(b, false, true); }; h1.style.cursor = 'pointer'; h1.title = '개요로 이동'; h1.tabIndex = 0; h1.addEventListener('click', go); h1.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } }); } }   // 로고나 제목을 누르면 개요
  { const b = byHash(); if (b) { S.tab = b.dataset.tab; $('#app').dataset.view = S.tab;   // 처음 그리기(render)는 이 뒤에 한 번
    tabs.forEach((x) => x.setAttribute('aria-selected', String(x === b))); document.querySelectorAll('.tab').forEach((t) => { t.hidden = t.id !== 'tab-' + S.tab; });
    b.scrollIntoView({ block: 'nearest', inline: 'center' }); } }   // 주소로 연 탭도 탭 줄 가운데로(끝 흐림에 걸리지 않게)
  tabs.forEach((b, i) => {
    b.setAttribute('aria-controls', 'tab-' + b.dataset.tab); b.tabIndex = b.getAttribute('aria-selected') === 'true' ? 0 : -1;
    b.addEventListener('click', () => pick(b, false, true));
    b.addEventListener('keydown', (e) => {          // 왼쪽, 오른쪽 화살표로 탭 옮기기
      const k = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0, j = e.key === 'Home' ? 0 : e.key === 'End' ? tabs.length - 1 : null;
      if (!k && j == null) return;
      e.preventDefault(); const nb = j == null ? tabs[(i + k + tabs.length) % tabs.length] : tabs[j]; nb.focus(); const now = Date.now(); pick(nb, false, now - (pick.kb || 0) > 1500); pick.kb = now;   /* 화살표를 잇달아 누르면 기록은 처음 한 번만 */
    });
  });
  bindSeg('#metric', 'm', (v) => { S.metric = v; map.closePopup(); });   /* 기준을 바꾸면 앞 풍선을 닫음 */
  bindSeg('#topn', 'n', (v) => { S.topn = +v; PMORE = false; map.closePopup(); });
  bindSeg('#nt', 'nt', (v) => { S.nt = v; });
  bindSeg('#fday', 'd', (v) => { S.fday = v; S.fsel = null; S.fnon = null; S.fshift = 0; });
  bindSeg('#fbase', 'b', (v) => { fmemSave(); S.fbase = v; S.fsel = null; S.fnon = null; S.fshift = 0; }, revealSel);   /* 기준이 바뀌면 고른 역 칸을 닫음 */
  document.querySelectorAll('#cls button').forEach((b) => b.addEventListener('click', () => {
    const c = b.dataset.c; if (S.cls.has(c)) S.cls.delete(c); else S.cls.add(c);
    b.setAttribute('aria-pressed', String(S.cls.has(c))); S.sel = null; map.closePopup(); render();
  }));
  $('#showN').addEventListener('change', (e) => { S.showN = e.target.checked; render(); });
  $('#demo').addEventListener('click', () => { RQ.off = !RQ.off; store.set('mk_req_demo_off', RQ.off); render(); });
  $('#export').addEventListener('click', () => {
    // CSV(엑셀에서 바로 열리게 BOM): 출발 행정동, 도착 행정동, 30분 단위 시각, 운행일, 자료(가상 자료, 이 기기 요청)
    const q = (v) => `"${String(v == null ? '' : v).replace(/"/g, '""')}"`;
    const nm = (code, xy) => { const d = code ? D[code] : (xy ? dongAt(xy[0], xy[1]) : null); return d ? d.n : '서울 밖'; };
    const rows = reqs().map((r) => [nm(r.oc, r.o), nm(r.dc, r.d), r.t, r.day || '', r.src === 'dev' ? '이 기기 요청' : '가상 자료'].map(q).join(','));
    const blob = new Blob(['\ufeff' + ['출발 행정동,도착 행정동,시각(30분 단위),운행일,자료'].concat(rows).join('\r\n')], { type: 'text/csv' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `미충족수요요청_${new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10)}.csv`; a.click();   // 파일 이름은 한국 날짜
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
  $('#auto').addEventListener('click', () => { autoAlloc(); renderRun(); });
  $('#reset').addEventListener('click', () => { S.f[S.nt] = null; renderRun(); });
  $('#crowd').addEventListener('change', (e) => { S.crowd = e.target.checked; renderRun(); });
  // 구간 재차 자료가 없으면 '혼잡도 반영'은 쓸 수 없어 숨김(사용설명서 3절). 있으면 혼잡 항을 넣은 배분이 기본
  if (!C.model.L_ok) { $('#crowd').disabled = true; $('#crowd').parentElement.hidden = true; }
  else { S.crowd = true; $('#crowd').checked = true; }
  // 운행일: 두 밤의 입력(운행 횟수, 승차, 재차)이 모든 노선에서 같으면 고를 것이 없어 숨김(승차 자료가 밤 유형을 나누지 못함)
  if (C.routes.every((r) => r.n_wd === r.n_he && r.B_wd === r.B_he && r.L_wd === r.L_he)) $('#nt').closest('.row').hidden = true;
  window.addEventListener('storage', (e) => { if (S.tab === 'req' && (e.key === 'mk_req' || e.key === 'mk_req_demo')) render(); });
}

(async () => {
  try {
    fetch('data/console_xfer_sd.json').then((r) => (r.ok ? r.json() : null)).then((j) => { XSD = j; if (S.tab === 'gap') renderGap(); }).catch(() => {});   // 환승 대기 평균과 표준편차(현황 진단)
    const pmP = fetch('data/console_permit.json').then((r) => (r.ok ? r.json() : null)).catch(() => null);   // 기점 수만 씀(없으면 양 기점 2로 셈)
    C = await (await fetch('data/console.json')).json();
    { const pm = await pmP; if (pm && pm.nt && pm.nt.wd) for (const r of pm.nt.wd.routes) if (r.terms && r.terms.length) DIRS[r.id] = r.terms.length; }
    // 덧붙인 탭(js/console_*.js)이 모두 붙은 뒤에 처음 그리기(처음 화면은 맨 끝 console_guide.js가 그림: 자료가 먼저 오면 그 파일을 아직 안 읽었을 수 있음)
    if (document.readyState === 'loading') await new Promise((r) => document.addEventListener('DOMContentLoaded', r, { once: true }));
    for (const d of C.dongs) {
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const poly of d.g) for (const [x, y] of poly[0]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      d.bb = [x0, y0, x1, y1]; D[d.c] = d;
    }
    bindUI(); render();
    $('#status').textContent = '';
  } catch (e) {
    $('#status').textContent = '자료를 불러오지 못했습니다: ' + e; $('#status').classList.add('err');
  }
})();