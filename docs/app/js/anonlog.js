// 익명 검색 기록: 처음 열 때 '보내기'를 고른 경우에만, 검색할 때마다 출발 및 도착 행정동, 30분 단위 시각, 밤 유형, 고른 수단만 남김
// (위치 좌표, 기기 번호, IP, 정확한 시각은 남기지 않음). 이 브라우저 안 큐(localStorage)에 쌓고, 같은 주소로 연 콘솔이 읽음.
// 서버가 /api/log를 알리면 같은 기록을 POST(아래 '서버'), 알리지 않으면 아무 요청도 보내지 않음.
//
// 기록 형식: localStorage 'mk_log' = 기록 배열(오래된 것부터, 최대 500건, 넘으면 앞에서 버림), 한 건:
//   { v: 1,                     형식 판
//     o: '11680640' | 'here' | null,  출발 행정동 코드(8자리, data/console.json dongs[].c, data/dong_grid.json codes와 같은 체계).
//                               'here' = '내 위치'(기기 위치)로 정한 출발: 동을 남기지 않음. 서울 밖이거나 못 찾으면 null
//     d: '11620595' | 'here' | null,  도착 행정동 코드(같은 체계, 같은 규칙)
//     t: '23:30',               시각을 30분 단위로 내림('HH:MM', '00:00'~'23:30'). k가 dep면 출발 시각(지금 출발이면 지금), arr면 도착 시각
//     k: 'dep' | 'arr',         t가 출발 시각인지 도착 시각인지
//     nt: 'wd' | 'he',          밤 유형: 밤 n = n일 23시 ~ n+1일 05시(04시 전 검색은 앞날 밤). n+1일이 토, 일, 공휴일이면 he(휴일 전날 밤), 아니면 wd(평일 밤)
//                               (낮 시각 검색도 그날 기준으로 같은 규칙, 막차계산기 app.js nightType과 같음)
//     md: ['subway', 'nbus'],   고른 수단: 이용자가 고른 경로 카드(고르지 않았으면 맨 위 카드)의 수단.
//                               값과 순서: subway(지하철, 도시철도), bus(일반 버스), nbus(N버스), taxi, bike(따릉이), walk(걷기만 카드).
//                               경로가 없고 아무 카드도 고르지 않았으면 []
//     ck: ['taxi', 'bike'] }    '함께' 칸에서 체크한 수단(taxi, bike 순), 없으면 []
//   한 번 검색에 한 건: 결과가 나오고 20초 동안(그 전에 다른 검색을 하거나 쪽을 떠나면 그때) 고른 카드를 반영해 남김.
//   같은 쪽에서 같은 (o, d, t, k, nt)를 이어서 다시 계산하면(도보 방식 바꾸기, 지도에서 핀 살짝 옮기기, 1분마다 다시 계산) 새로 남기지 않음.
//   쪽을 열 때 저장된 출발과 도착으로 하는 첫 계산도 남기지 않음.
// 보내기 여부: localStorage 'mk_log_ok' = true(보내기) | false(안 보내기), 없으면 아직 고르지 않음: 결과 위에 고르는 칸을 띄우고 그동안은 남기지 않음.
//   화면 아래 '설정 → 검색 기록 보내기'에서 바꿈. 끄면 남기지도 보내지도 않음(이미 남은 것은 그대로). 끄기 키 'mk_log_off' = true도 '안 보내기'로 봄.
// 콘솔: 막차계산기와 같은 주소(origin)에서 localStorage 'mk_log'를 읽고, window 'storage' 이벤트(key 'mk_log')로 새 기록을 받음.
//   시연용 가짜 기록은 'mk_log_demo'에 같은 형식으로 두면 실제 기록과 섞이지 않음(미충족 수요 요청의 mk_req, mk_req_demo처럼).
// 서버: data/api.json의 api 목록에 'log'가 있으면 POST /api/log(본문 = 위 기록 한 건, JSON, 응답은 보지 않음).
//   이 폴더의 data/api.json은 빈 목록이라 serve.py, 윈도우 앱, 정적 호스팅에서는 아무것도 보내지 않음.
//   서버를 둘 때 그 서버가 GET /data/api.json을 가로채 {"api": ["log", "arrivals"]}처럼 답함. 안드로이드 앱(Capacitor)과 file:// 에서는 묻지도 않음.
//   OwlApi.caps()는 js/arrival.js(실시간 도착 /api/arrivals)도 씀.
(() => {
  'use strict';
  const KEY = 'mk_log', OK = 'mk_log_ok', OLD_OFF = 'mk_log_off', MAX = 500, HOLD_MS = 20000;
  const ORDER = ['subway', 'bus', 'nbus', 'taxi', 'bike', 'walk'];
  const get = (k) => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } };
  const put = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } };
  const pad = (n) => String(n).padStart(2, '0');

  // ---------------- 서버 알아보기(한 번) ----------------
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

  // ---------------- 행정동 찾기(data/dong_grid.json) ----------------
  let gridP = null;
  function grid() {
    if (gridP) return gridP;
    gridP = fetch('data/dong_grid.json').then((r) => (r.ok ? r.json() : null)).then((g) => {
      if (!g || !g.rows) return null;
      const a = new Int16Array(g.w * g.h).fill(-1);
      g.rows.forEach((row, j) => { let i = j * g.w; for (let k = 0; k < row.length; k += 2) { a.fill(row[k], i, i + row[k + 1]); i += row[k + 1]; } });
      return { ...g, a, rows: null };
    }).catch(() => null);
    return gridP;
  }
  function dongOf(g, p) {
    if (!p || !isFinite(p.lon) || !isFinite(p.lat)) return null;
    const i = Math.floor((p.lon - g.x0) / g.dx), j = Math.floor((p.lat - g.y0) / g.dy);
    if (i < 0 || j < 0 || i >= g.w || j >= g.h) return null;
    const k = g.a[j * g.w + i];
    return k >= 0 ? g.codes[k] : null;
  }
  // '내 위치'(app.js가 기기 위치로 정한 점)는 동을 찾지 않음
  const isHere = (p) => !!p && (p.here === true || p.name === '내 위치');
  const side = (g, p) => (isHere(p) ? 'here' : dongOf(g, p));

  // ---------------- 보내기 여부 ----------------
  let mem = null;                                   // 저장을 막은 브라우저에서는 이 쪽에서만 기억
  if (get(OK) == null && get(OLD_OFF) === true) put(OK, false);
  const choice = () => { const v = get(OK); return v === true || v === false ? v : mem; };
  const off = () => choice() !== true;
  function setChoice(v) {
    mem = !!v;
    put(OK, !!v);
    if (!v) { pending = null; clearTimeout(timer); }
    renderLine(); renderAsk();
  }

  // ---------------- 기록 ----------------
  const order = (xs) => { const ys = (xs || []).map((m) => (m === 'fbus' || m === 'abus' ? 'bus' : m)); return ORDER.filter((m) => ys.includes(m)); };   // 반딧불이와 새벽 자율주행은 '버스'로 계산(서버 수단 목록 그대로)
  const slot = (min) => { const m = ((Math.floor(min) % 1440) + 1440) % 1440, h = Math.floor(m / 60); return `${pad(h)}:${m % 60 < 30 ? '00' : '30'}`; };
  let pending = null, lastKey = null, timer = null, chain = Promise.resolve();

  // st = { o: {lon, lat, name}, d: {lon, lat, name}, min: 시계 분(1440 넘어도 됨), k: 'dep' | 'arr', nt: 'wd' | 'he', md: [...], ck: [...],
  //        auto: 이용자가 하지 않은 계산(남기지 않음), upd: 카드 고르기나 체크(남길 기록의 md, ck만 고침) }
  function note(st) { chain = chain.then(() => note0(st)).catch(() => {}); return chain; }
  async function note0(st) {
    if (off()) { pending = null; return; }
    const g = await grid();
    if (!g) return;
    const rec = { v: 1, o: side(g, st.o), d: side(g, st.d), t: slot(st.min), k: st.k === 'arr' ? 'arr' : 'dep', nt: st.nt === 'he' ? 'he' : 'wd', md: order(st.md), ck: order(st.ck) };
    const key = [rec.o, rec.d, rec.t, rec.k, rec.nt].join('|');
    if (pending && pending.key === key) { pending.rec.md = rec.md; pending.rec.ck = rec.ck; return; }
    if (st.auto || st.upd) return;
    if (pending) flush();
    if (key === lastKey) return;
    pending = { key, rec };
    clearTimeout(timer);
    timer = setTimeout(flush, HOLD_MS);
  }
  function flush() {
    clearTimeout(timer);
    const p = pending;
    pending = null;
    if (!p || off()) return;
    lastKey = p.key;
    const list = get(KEY) || [];
    list.push(p.rec);
    put(KEY, list.length > MAX ? list.slice(list.length - MAX) : list);
    window.OwlApi.caps().then((c) => {
      if (!c.has('log')) return;
      // 쪽 주소(?o=경도,위도 …)가 Referer로 따라가지 않게 no-referrer
      fetch('/api/log', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p.rec), keepalive: true, credentials: 'omit', referrerPolicy: 'no-referrer' }).catch(() => {});
    });
    renderLine();
  }
  addEventListener('pagehide', flush);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush(); });

  // ---------------- 화면: 처음 고르는 칸(#anonask), 설정 줄(#anonline) ----------------
  // 화면 글은 js/i18n.js 사전에서
  const I = window.I18N;
  const WHAT = () => I.t('an_what');
  function renderAsk() {
    let el = document.getElementById('anonask');
    if (choice() != null) { if (el) el.remove(); return; }
    // 결과를 가리지 않게 아래쪽(출처 칸 바로 앞)에 둠
    const at = document.querySelector('#journeys > .foot2') || document.getElementById('status');   // 바닥 칸(.foot2), 없으면 상태 줄 앞
    if (!at) return;
    if (!el) {
      el = document.createElement('section');
      el.id = 'anonask'; el.className = 'anonask';
      el.setAttribute('role', 'group');
      at.before(el);
    }
    el.setAttribute('aria-label', I.t('an_aria'));
    // 개인정보 보호법 제15조 제2항의 네 가지(목적, 항목, 보유 기간, 거부 권리와 불이익)를 알린 뒤 고르게 함
    const terms = [1, 2, 3, 4].map((i) => `<dt>${I.t('an_k' + i)}</dt><dd>${I.t('an_v' + i)}</dd>`).join('');
    el.innerHTML = `<p class="q">${I.t('an_q')}</p><p class="lead">${I.t('an_lead')}</p><dl>${terms}</dl><p class="s">${I.t('an_s')}</p>`
      + `<div class="opts"><button type="button" data-anon="on">${I.t('an_on')}</button><button type="button" data-anon="off">${I.t('an_off')}</button></div>`;
  }
  function renderLine() {
    const el = document.getElementById('anonline');
    if (!el) return;
    const on = !off(), n = (get(KEY) || []).length;
    el.innerHTML = `<label class="chk"><input type="checkbox" data-anon-ck${on ? ' checked' : ''}>${I.t('an_lbl')}</label>`
      + ` <span>${I.t('an_line', { on, w: WHAT(), n })}</span>`;
  }
  function bind() {
    document.addEventListener('click', (e) => {
      const b = e.target.closest('[data-anon]');
      if (b) setChoice(b.dataset.anon === 'on');
    });
    document.addEventListener('change', (e) => { if (e.target.matches('[data-anon-ck]')) setChoice(e.target.checked); });
    renderLine(); renderAsk();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind); else bind();
  addEventListener('storage', (e) => { if (e.key === KEY || e.key === OK) { renderLine(); renderAsk(); } });
  addEventListener('owl:lang', () => { renderLine(); renderAsk(); });

  window.OwlAnon = { note, flush, off, choice, setChoice, grid, dongOf };
})();
