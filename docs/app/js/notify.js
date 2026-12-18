// 출발 알림: 결과의 '몇 시까지 출발' 옆 '알림 예약'(5, 10, 15분 전). 예약은 이 기기 localStorage 'mk_alarm'에 두어 다시 열어도 이어 감.
// 알리는 방법: 안드로이드 앱(Capacitor 네이티브)에 기기 알림(@capacitor/local-notifications)이 있으면 기기에 예약(앱을 닫아도 울림):
//   requestPermissions → checkExactNotificationSetting(안드로이드 12+, 'denied'면 changeExactNotificationSetting으로 가는 단추를 보임.
//   허용하지 않아도 예약은 되지만 몇 분 늦게 울릴 수 있음) → schedule. 끄기는 cancel, 앱을 열 때와 다시 볼 때 getPending으로 맞춤
//   (기기가 이미 알린 것은 끝냄, 사라진 예약은 다시 넣음, 목록에 없는 예약은 지움).
//   없으면 브라우저 알림(Notification, 처음에 권한을 물음)과 화면 안 알림. 이 둘은 이 창(앱)이 열려 있어야 울림.
// app.js render()가 btn(k)로 단추 자리를 넣고 targets({ base, from, to, sub, any, leave })로 시각을 넘김
//   (base = 결과 시각의 기준 날짜 'YYYY-MM-DD', sub, any, leave = 그날 0시부터 초: 차례로 지하철로 갈 마감 출발, 버스까지 쓸 마감 출발, 가장 빠른 길 출발).
// 예약 한 건: { id, at: 알릴 시각(epoch ms), dep: 출발 시각(epoch ms), lead: 몇 분 전, k: 'sub' | 'any' | 'leave', from, to: 출발지와 도착지 이름,
//   how: 'device' | 'notify' | 'page', done: 알렸거나 지나갔으면 true }. 출발 30분 뒤에 목록에서 빠짐.
(() => {
  'use strict';
  const KEY = 'mk_alarm', LEADS = [5, 10, 15];
  const I = window.I18N;   // 다국어(js/i18n.js)
  const HOW = (k) => I.t(I.has(`how_${k}`) ? `how_${k}` : 'how_page');
  const get = () => { try { const v = JSON.parse(localStorage.getItem(KEY)); return Array.isArray(v) ? v : []; } catch (e) { return []; } };
  const put = (v) => { try { localStorage.setItem(KEY, JSON.stringify(v)); return true; } catch (e) { return false; } };
  const pad = (n) => String(n).padStart(2, '0');
  const hhmm = (ms) => { const d = new Date(ms); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
  const day = (ms) => { const d = new Date(ms); return d.toDateString() === new Date().toDateString() ? '' : `${d.getMonth() + 1}/${d.getDate()} `; };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const plugin = () => { const C = window.Capacitor; return (C && typeof C.isNativePlatform === 'function' && C.isNativePlatform() && C.Plugins && C.Plugins.LocalNotifications) || null; };
  const phrase = (a) => I.t(a.k === 'sub' ? 'ph_sub' : a.k === 'any' ? 'ph_any' : 'ph_leave', { t: hhmm(a.dep) });
  const EXACT_MSG = () => I.t('exact_msg');
  const exactBtn = () => `<button type="button" class="lnkb" data-exact>${I.t('open_set')}</button>`;
  const route = (a) => (a.from || a.to ? `, ${I.nt(a.from)} → ${I.nt(a.to)}` : '');   // 알림 글의 출발지 → 도착지

  let list = get(), cur = null, tm = null, exact = null, arming = 0;
  const find = (dep) => list.find((a) => !a.done && cur && a.dep === dep && a.from === cur.from && a.to === cur.to);

  // ---------------- 결과 머리글의 단추 ----------------
  const btn = (k) => `<button type="button" class="ntb" data-nt="${k}" aria-haspopup="true">${I.t('nt_btn')}</button>`;
  function targets(t) {
    const b0 = t && t.base ? new Date(`${t.base}T00:00:00`).getTime() : NaN;
    cur = { from: (t && t.from) || '', to: (t && t.to) || '', dep: {} };
    for (const k of ['sub', 'any', 'leave']) if (t && t[k] != null && isFinite(b0)) cur.dep[k] = b0 + Math.floor(t[k] / 60) * 60000;
    marks();
  }
  function marks() {
    const now = Date.now();
    document.querySelectorAll('.ntb[data-nt]').forEach((b) => {
      const k = b.dataset.nt, dep = cur && cur.dep[k];
      // '가장 빠른 길' 출발은 지금 나서는 길이면 숨김(마감 시각 단추는 지나도 보여 줌: 누르면 까닭을 알림)
      b.hidden = dep == null || (k === 'leave' && dep - LEADS[0] * 60000 <= now);
      if (b.hidden) return;
      const a = find(dep);
      b.classList.toggle('on', !!a);
      b.textContent = a ? I.t('nt_on', { t: hhmm(a.at) }) : I.t('nt_btn');
      b.setAttribute('aria-label', a ? I.t('nt_aria_on', { t: hhmm(a.at) }) : I.t('nt_aria'));
    });
  }
  function open(b) {
    const k = b.dataset.nt, old = document.querySelector('.ntpick');
    if (old) { old.remove(); if (old.dataset.k === k) return; }
    if (!cur || cur.dep[k] == null) return;
    const el = document.createElement('div');
    el.className = 'ntpick'; el.dataset.k = k;
    el.setAttribute('role', 'group'); el.setAttribute('aria-label', I.t('nt_aria'));
    (b.closest('p') || b.parentElement).after(el);
    pick(el);
  }
  function pick(el, msg, extra = '') {
    const k = el.dataset.k, dep = cur.dep[k], now = Date.now(), a = find(dep);
    const none = LEADS.every((m) => dep - m * 60000 <= now);
    el.innerHTML = `<p class="q">${I.t('nt_q', { t: day(dep) + hhmm(dep) })}</p><div class="opts">`
      + LEADS.map((m) => { const at = dep - m * 60000; return `<button type="button" data-lead="${m}"${at <= now ? ' disabled' : ''}${a && a.lead === m ? ' class="on" aria-pressed="true"' : ''}>${I.t('nt_lead', { m, t: hhmm(at) })}</button>`; }).join('')
      + (a ? `<button type="button" data-lead="0">${I.t('nt_off')}</button>` : '') + '</div>'
      + `<p class="msg">${esc(msg || (none ? I.t('nt_none') : hint()))}${extra}</p>`;
  }
  function hint() {
    if (plugin()) return I.t('nt_h_dev');
    const p = 'Notification' in window ? Notification.permission : 'none';
    return p === 'granted' ? I.t('nt_h_ok')
      : p === 'default' ? I.t('nt_h_def')
      : I.t('nt_h_page', { denied: p === 'denied' });
  }
  async function choose(b) {
    const el = b.closest('.ntpick'), k = el.dataset.k, lead = +b.dataset.lead, dep = cur && cur.dep[k];
    if (dep == null) return;
    const old = find(dep);
    if (old) await drop(old.id);
    if (!lead) { pick(el, I.t('nt_offed')); return; }
    const at = dep - lead * 60000;
    if (at <= Date.now()) { pick(el, I.t('nt_past')); return; }
    const a = { id: 1 + Math.floor(Math.random() * 2e9), at, dep, lead, k, from: cur.from, to: cur.to, how: 'page', done: false };
    arming++;
    try {
      a.how = await arm(a);
      list = get().filter((x) => x.id !== a.id).concat([a]).sort((x, y) => x.at - y.at);
      put(list);
    } finally { arming--; }
    drawList(); marks(); plan();
    const late = a.how === 'device' && exact === 'denied';
    if (el.isConnected) pick(el, `${I.t('nt_set', { t: day(at) + hhmm(at), lead, how: HOW(a.how) })}${a.how === 'device' ? (late ? ` ${EXACT_MSG()}` : '') : I.t('nt_keep')}`, late ? ` ${exactBtn()}` : '');
  }

  // ---------------- 알리는 방법 ----------------
  const devNote = (a) => ({ id: a.id, title: I.t('nt_title', { m: a.lead }), body: `${phrase(a)}${route(a)}`, schedule: { at: new Date(a.at), allowWhileIdle: true } });
  async function exactState(LN) {
    if (typeof LN.checkExactNotificationSetting !== 'function') return null;
    try { const r = await LN.checkExactNotificationSetting(); return (r && r.exact_alarm) || null; } catch (e) { return null; }   // 안드로이드 12 아래와 iOS는 물을 것이 없음
  }
  async function openExact() {
    const LN = plugin();
    if (!LN || typeof LN.changeExactNotificationSetting !== 'function') return;
    try { const r = await LN.changeExactNotificationSetting(); exact = (r && r.exact_alarm) || exact; } catch (e) { /* 설정 화면을 못 엶 */ }
    drawList();
    const el = document.querySelector('.ntpick');
    if (el && cur && cur.dep[el.dataset.k] != null) pick(el, exact === 'denied' ? EXACT_MSG() : I.t('nt_exact_ok'), exact === 'denied' ? ` ${exactBtn()}` : '');
  }
  async function arm(a) {
    const LN = plugin();
    if (LN) {
      try {
        const p = await LN.requestPermissions();          // 이미 허용했으면 묻지 않고 답함
        if (p && p.display === 'granted') {
          exact = await exactState(LN);
          await LN.schedule({ notifications: [devNote(a)] });
          return 'device';
        }
      } catch (e) { /* 기기 알림이 안 되면 아래 방법으로 */ }
    }
    if ('Notification' in window) {
      try { if (Notification.permission === 'default') await Notification.requestPermission(); } catch (e) { /* 권한을 물을 수 없는 곳 */ }
      if (Notification.permission === 'granted') return 'notify';
    }
    return 'page';
  }
  async function drop(id) {
    const a = list.find((x) => x.id === id);
    list = get().filter((x) => x.id !== id);
    put(list);
    if (a && a.how === 'device' && !a.done && plugin()) { try { await plugin().cancel({ notifications: [{ id }] }); } catch (e) { /* 이미 울렸거나 없음 */ } }
    drawList(); marks(); plan();
  }
  function fire(a, now) {
    const left = Math.max(0, Math.round((a.dep - now) / 60000));
    const title = left ? I.t('nt_title', { m: left }) : I.t('nt_go');
    const body = `${phrase(a)}${route(a)}`;
    if (a.how === 'notify' && 'Notification' in window && Notification.permission === 'granted') {
      try { const n = new Notification(title, { body, tag: `owl-alarm-${a.id}`, requireInteraction: true }); n.onclick = () => { window.focus(); n.close(); }; } catch (e) { /* 안드로이드 크롬처럼 창에서 바로 못 띄우는 곳은 화면 알림만 */ }
    }
    let el = document.getElementById('owlalarm');
    if (!el) { el = document.createElement('div'); el.id = 'owlalarm'; el.className = 'owlalarm'; el.setAttribute('role', 'alert'); document.body.appendChild(el); }
    el.innerHTML = `<div><b>${esc(title)}</b><span>${esc(body)}</span></div><button type="button" data-owlalarm-close>${I.t('ok')}</button>`;
    el.hidden = false;
    try { if (navigator.vibrate) navigator.vibrate([300, 150, 300]); } catch (e) { /* 진동 없음 */ }
  }
  function tick() {
    list = get();
    const now = Date.now();
    let ch = false;
    for (const a of list) {
      if (a.done || a.at > now) continue;
      a.done = true; ch = true;
      if (a.dep < now - 60000) continue;                        // 창이 닫혀 있는 동안 출발 시각이 지남
      if (a.how === 'device' && now - a.at > 90000) continue;   // 기기가 이미 알림
      fire(a, now);
    }
    const keep = list.filter((a) => a.dep > now - 30 * 60000);
    if (keep.length !== list.length) { list = keep; ch = true; }
    if (ch) { put(list); marks(); }
    drawList();
    plan();
  }
  // 기기 예약과 목록 맞추기(앱을 열 때, 다시 볼 때)
  async function syncDevice() {
    const LN = plugin();
    if (!LN || typeof LN.getPending !== 'function' || arming) return;
    let ids;
    try { const r = await LN.getPending(); ids = new Set(((r && r.notifications) || []).map((n) => Number(n.id))); } catch (e) { return; }
    if (arming) return;
    list = get();
    const now = Date.now(), mine = new Set(list.map((a) => a.id));
    let ch = false;
    for (const a of list) {
      if (a.how !== 'device' || a.done || ids.has(a.id)) continue;
      ch = true;
      if (a.at <= now) { a.done = true; continue; }                       // 기기가 이미 알림
      try {                                                               // 예약이 사라짐(앱 업데이트, 기기 정리): 권한이 있으면 다시 넣음
        const p = await LN.checkPermissions();
        if (p && p.display === 'granted') { await LN.schedule({ notifications: [devNote(a)] }); continue; }
      } catch (e) { /* 아래로 */ }
      a.how = 'page';
    }
    const orphan = [...ids].filter((id) => !mine.has(id));
    if (orphan.length) { try { await LN.cancel({ notifications: orphan.map((id) => ({ id })) }); } catch (e) { /* 이미 없음 */ } }
    if (ch) put(list);
    if (exact == null && list.some((a) => a.how === 'device' && !a.done)) exact = await exactState(LN);
    drawList(); marks(); plan();
  }
  function plan() {
    clearTimeout(tm);
    const next = list.filter((a) => !a.done).reduce((m, a) => Math.min(m, a.at), Infinity);
    if (next < Infinity) tm = setTimeout(tick, Math.min(Math.max(0, next - Date.now()) + 50, 2147483647));
  }

  // ---------------- 예약 목록(#alarms) ----------------
  function drawList() {
    const el = document.getElementById('alarms');
    if (!el) return;
    el.hidden = !list.length;
    if (!list.length) { el.innerHTML = ''; return; }
    el.innerHTML = `<h2>${I.t('nt_list')}</h2><ul>` + list.map((a) => `<li class="${a.done ? 'done' : ''}"><span class="t">${day(a.at)}${hhmm(a.at)}</span>`
      + `<span class="b">${esc(phrase(a))}${a.from || a.to ? `<br><span class="s">${I.nm(a.from, esc)} → ${I.nm(a.to, esc)}</span>` : ''}<br><span class="s">${a.done ? I.t('nt_done') : I.t('nt_item', { lead: a.lead, how: HOW(a.how) })}</span></span>`
      + `<button type="button" data-alarm-cancel="${a.id}">${I.t(a.done ? 'nt_rm' : 'nt_cancel')}</button></li>`).join('') + '</ul>'
      + (list.some((a) => !a.done && a.how !== 'device') ? `<p class="note">${I.t('nt_note')}</p>` : '')
      + (exact === 'denied' && list.some((a) => !a.done && a.how === 'device') ? `<p class="note">${esc(EXACT_MSG())} ${exactBtn()}</p>` : '');
  }

  document.addEventListener('click', (e) => {
    const t = e.target;
    const b = t.closest('.ntb[data-nt]'); if (b) { open(b); return; }
    const o = t.closest('.ntpick [data-lead]'); if (o) { if (!o.disabled) choose(o); return; }
    const c = t.closest('[data-alarm-cancel]'); if (c) { drop(+c.dataset.alarmCancel); return; }
    if (t.closest('[data-exact]')) { openExact(); return; }
    if (t.closest('[data-owlalarm-close]')) document.getElementById('owlalarm').hidden = true;
  });
  addEventListener('storage', (e) => { if (e.key === KEY) { list = get(); drawList(); marks(); plan(); } });
  // 언어를 바꾸면(js/i18n.js) 열린 고르기 칸은 닫고 목록과 단추 글만 다시 씀
  addEventListener('owl:lang', () => { const p = document.querySelector('.ntpick'); if (p) p.remove(); drawList(); marks(); });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') { tick(); syncDevice(); } });
  setInterval(tick, 15000);
  const start = () => { tick(); syncDevice(); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();

  window.OwlNotify = { btn, targets, list: () => list.slice(), cancel: drop };
})();
