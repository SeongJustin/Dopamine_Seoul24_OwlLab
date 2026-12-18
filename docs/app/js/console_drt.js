// 올빼미랩 콘솔의 '심야 DRT' 탭: N버스로 환승 없이 갈 수 없는 01~04시 이동이 몰린 구역에 수요응답형 승합차(DRT)를 몇 대 두면
// 처리율, 기다림, 1인당 비용이 어떻게 되는지 본 시뮬레이션. 운영 중인 서비스가 아님.
// 자료: data/console_drt.json (scripts/opt2/drt_report.py, 시뮬레이터 scripts/opt2/drt_sim.py).
// console.js 뒤에 불러야 함(map, S, C, D, ll, setLegend, legend, onAct, esc, fmt를 씀).
// 탭은 console.js render()의 덧붙인 탭 훅(window.CONSOLE_EXT.drt = { show, hide })로 그림. 떠날 때 지도 보기 되돌림은 console.js가 함.
'use strict';
(function (root) {
  if (typeof map === 'undefined' || typeof L === 'undefined') return;
  const TAB = 'drt';
  const G = L.layerGroup();
  const T = { z: 'Z1', nt: 'wd', p: '0.10', V: null, fitted: '' };   // 처음 밤은 다른 탭과 같게 평일 밤
  const NTL = { wd: '평일 밤', he: '휴일 전날 밤' };
  const PS = ['0.05', '0.10', '0.20'];
  const ZC = '#13896b', OC = '#8e49ba', HC = '#cf7008', RC = '#3169b6';   // 고른 구역(초록, 노선 파랑과 헷갈리지 않게), 다른 후보 구역, 갈아타는 정류소, N노선
  const q = (s) => document.querySelector(s);
  let J = null, loading = null, IX = null, ROWS = null, myLegend = null, hubMk = {};

  // ---------------- 탭 훅 ----------------
  const ext = (root.CONSOLE_EXT = root.CONSOLE_EXT || {});
  ext[TAB] = { show, hide };
  const sec = document.getElementById('tab-' + TAB);
  if (sec && root.MutationObserver) new MutationObserver(() => { if (sec.hidden) hide(); }).observe(sec, { attributes: true, attributeFilter: ['hidden'] });

  function hide() {
    G.clearLayers(); hubMk = {}; T.fitted = '';
    if (map.hasLayer(G)) map.removeLayer(G);
    if (myLegend && legend === myLegend) { map.removeControl(legend); legend = null; }   // 범례를 다시 그리지 않는 탭에 남지 않게
    myLegend = null;
  }
  async function show() {
    const box = q('#drtBody');
    if (!box) return;
    if (!J) {
      box.innerHTML = '<p class="note">불러오는 중…</p>';
      try {
        J = await (loading || (loading = fetch('data/console_drt.json', { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })));
        index();
      } catch (e) { loading = null; J = null; box.innerHTML = `<p class="note err">자료를 불러오지 못했습니다: ${esc(e)}</p>`; return; }
      if (S.tab !== TAB) return;
    }
    if (S.nt && S.nt !== T.nt) { const r0 = T.V != null && T.V === rec().V; T.nt = S.nt; if (r0) T.V = rec().V; }   // 다른 탭에서 고른 운행일을 따름(권장 대수였으면 새 권장 대수)
    if (!map.hasLayer(G)) G.addTo(map);
    if (T.V == null || !rows().some((r) => g(r, 'V') === T.V)) T.V = rec().V;
    const cb = q('#drtCost'), cu = J.cost_unit;
    if (cb && cu) cb.innerHTML = `<b>1인당 운행비용</b>: 운행비용/밤 ÷ 배차된 요청(이용 요금, 보조금 반영 전). 차 1대 하룻밤 약 ${fmt(cu.mid / 1e4)}만 원 + km당 ${fmt(cu.km)}원. 택시 = 배차된 요청을 중형택시로 탔을 때의 평균 요금.`;
    panel(); drawMap();
  }

  // ---------------- 자료 ----------------
  function index() {
    IX = Object.fromEntries(J.grid.cols.map((c, i) => [c, i]));
    ROWS = {};
    for (const r of J.grid.rows) { const k = `${r[IX.z]}|${r[IX.nt]}|${Number(r[IX.p]).toFixed(2)}`; (ROWS[k] = ROWS[k] || []).push(r); }
    for (const k in ROWS) ROWS[k].sort((a, b) => a[IX.V] - b[IX.V]);
    const pilot = J.zones.find((z) => z.pilot) || J.zones[0];
    if (!J.zones.some((z) => z.id === T.z)) T.z = pilot.id;
  }
  const zone = () => J.zones.find((z) => z.id === T.z);
  const rows = () => ROWS[`${T.z}|${T.nt}|${T.p}`] || [];
  const rec = () => ((zone().rec || {})[T.nt] || {})[T.p] || {};
  const g = (r, k) => (r ? r[IX[k]] : null);
  const cur = () => rows().find((r) => g(r, 'V') === T.V) || null;

  // ---------------- 글 ----------------
  const pct = (v, d = 1) => (v == null ? '' : `${fmt(v * 100, d)}%`);
  const won = (v) => (v == null ? '' : `${fmt(v)}원`);
  const mn = (v) => (v == null ? '' : `${fmt(v, 1)}분`);
  const dv = (k, v) => ` data-k="${k}" data-v="${v == null ? '' : v}"`;
  // 구역 이름은 단추, 카드, 툴팁, 범례 모두 이 꼴 하나('축' 뺌, 동 이름은 카드 아래 줄에)
  const zshort = (z) => `${z.id} ${z.name.replace(/\(.*?\)/g, '').replace(/\s*축$/, '').trim()}${z.pilot ? '(시범)' : ''}`;
  const dshort = (n) => String(n || '').replace(/^\S+구 /, '');
  function seg(id, label, opts, val, key, tail = '') {
    return `<div class="row"><span class="lbl">${label}</span><div class="seg" id="${id}" role="group" aria-label="${label}">`
      + opts.map(([v, t]) => `<button type="button" data-${key}="${v}" aria-pressed="${String(v === val)}">${t}</button>`).join('') + `</div>${tail}</div>`;
  }
  const kpi = (v, k) => `<div class="kpi"><div class="v">${v}</div><div class="k">${k}</div></div>`;
  function kpiHtml() {
    const r = cur();
    if (!r) return '<p class="note">산정 결과 없음</p>';
    const V = g(r, 'V');
    // DRT 실무 용어 '배차 성공률'(배차된 요청 ÷ 요청), rate10은 '하위 10% 밤'(밤 30개 중 성공률 낮은 쪽 10%), 90백분위는 '10명 중 9명'
    return kpi(`<span${dv('rate', g(r, 'rate'))}>${fmt(g(r, 'rate') * 100, 1)}</span><small>%</small>`,
      `배차 성공률<span hidden${dv('rate10', g(r, 'rate10'))}></span>`)   // 보조 값(하위 10% 밤, 10명 중 9명, 택시 요금)은 숨긴 칸(data-k, data-v)에만 두고 화면에는 보이지 않음
      + kpi(`<span${dv('wait', g(r, 'wait'))}>${fmt(g(r, 'wait'), 1)}</span><small>분</small>`,
        `평균 대기<span hidden${dv('wait90', g(r, 'wait90'))}></span>`)
      + kpi(`<span${dv('cost_mid', g(r, 'cost_mid'))}>${fmt(g(r, 'cost_mid'))}</span><small>원</small>`,
        `1인당 운행비용<span hidden${dv('taxi', g(r, 'taxi'))}></span>`)
      + `<span hidden${dv('night_mid', g(r, 'night_mid'))}></span><span hidden${dv('V', V)}></span>`;
  }
  // 슬라이더 옆에는 대수만(권장 대수는 바로 아래 줄에 한 번만)
  function vHtml() {
    return `${T.V}대`;
  }
  // 정류소 이름: 방향만 다른 같은 이름은 한 줄로 합치고, 타고 내릴 수 없는 '(가상)' 꼬리는 떼어 보임(지도 점은 따로 둠)
  const hname = (n) => String(n || '').replace(/\s*\(가상\)\s*$/, '');
  function hubRows(z, nt) {
    const m = new Map();
    for (const h of z.hubs) {
      const v = h.req_p10[nt] || 0;   // 전환율 10%일 때 이 정류소를 쓰는 DRT ↔ N버스 연계 요청/밤(자료 fields.req_p10, 전환율 단추와 무관)
      if (!(v > 0)) continue;
      const k = hname(h.name);
      if (!m.has(k)) m.set(k, { name: k, req: 0, routes: new Set(), sids: [], top: h, topv: -1 });
      const e = m.get(k);
      e.req += v; h.routes.forEach((r) => e.routes.add(r)); e.sids.push(h.sid);
      if (v > e.topv) { e.topv = v; e.top = h; }
    }
    return [...m.values()].filter((e) => e.req >= 0.5).sort((a, b) => b.req - a.req);
  }
  function recHtml() {
    const rc = rec();
    if (rc.V == null) return '권장 대수 없음';
    const on = T.nt === 'wd' ? 'he' : 'wd', ro = (((zone().rec || {})[on] || {})[T.p] || {}).V;
    return `권장 <b>${rc.V}대</b>${ro != null && ro !== rc.V ? ` <span class="nw">(${NTL[on]} ${ro}대)</span>` : ''}`
      + (T.V !== rc.V ? ' <button type="button" class="btn ghost" id="drtGo">권장 대수 적용</button>' : '');
  }
  function tableHtml() {
    const rc = rec();
    return rows().map((r) => {
      const V = g(r, 'V');
      // 접근성: 키보드와 화면 낭독기는 첫 칸 단추(눌림 상태), 줄 어디를 눌러도 같음
      return `<tr data-v="${V}"${V === T.V ? ' class="on"' : ''}><td><button type="button" class="pm-rb" aria-pressed="${String(V === T.V)}" aria-label="${V}대">${V}</button>${V === rc.V ? ' <span class="tag rec">권장</span>' : ''}</td>`
        + `<td>${fmt(g(r, 'rate') * 100, 1)}</td><td>${fmt(g(r, 'wait'), 1)}</td>`   // 표는 평균만(하위 10% 밤과 10명 중 9명 값은 위 카드의 숨긴 칸에만 있음)
        + `<td>${fmt(g(r, 'cost_mid'))}</td><td>${fmt(g(r, 'night_mid') / 1e4)}</td></tr>`;
    }).join('');
  }

  // ---------------- 패널 ----------------
  function panel() {
    const box = q('#drtBody'), z = zone(), vs = rows().map((r) => g(r, 'V')), vi = Math.max(0, vs.indexOf(T.V));
    const dm = (z.demand || {})[T.nt] || {}, tgt = (dm.in || 0) + (dm.out || 0) + (dm.into || 0);
    const pilot = J.zones.find((x) => x.pilot) || J.zones[0];
    const pv = PS.map((p) => ((pilot.rec.he || {})[p] || {}).V);
    const cu = J.cost_unit, A = J.assume;
    const hubs = hubRows(z, T.nt).slice(0, 8), p10 = Math.abs(Number(T.p) - 0.1) < 1e-9;
    box.innerHTML = `<div class="row"><span class="lbl">구역</span><div class="chips drt-z" id="drtZone" role="group" aria-label="DRT 구역">`
      + J.zones.map((x) => `<button type="button" data-z="${esc(x.id)}" aria-pressed="${String(x.id === T.z)}">${esc(zshort(x))}</button>`).join('') + '</div></div>'
      + seg('drtNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'nt')
      + seg('drtP', '전환율', PS.map((p) => [p, `${fmt(Number(p) * 100)}%`]), T.p, 'p')
      + `<div class="row"><span class="lbl">차량</span><input type="range" id="drtV" min="0" max="${Math.max(0, vs.length - 1)}" step="1" value="${vi}" aria-label="DRT 투입 대수" aria-valuetext="${T.V}대">`
      + `<span class="drt-vv" id="drtVv" aria-live="polite"${dv('V', T.V)}>${vHtml()}</span></div>`
      + `<p class="drt-rec" id="drtRec" data-rec="${rec().V == null ? '' : rec().V}">${recHtml()}</p>`
      + `<div class="kpis" id="drtKpi">${kpiHtml()}</div>`
      + `<h2>요청 ${fmt(g(rows()[0], 'req'))}건/밤 <small>대상 통행 ${fmt(tgt)}건/밤</small></h2>`   // 대상 통행은 따로 카드 없이 머리에
      + `<table class="grid" id="drtTbl" aria-label="차량 대수별 배차 성공률, 대기시간, 1인당 운행비용"><thead><tr><th>차량(대)</th><th>성공률(%)</th><th>대기(분)</th><th>1인당(원)</th><th>운행비용(만 원/밤)</th></tr></thead>`
      + `<tbody>${tableHtml()}</tbody></table>`
      + `<details class="drt-dong"><summary>행정동 ${z.dongs.length}곳, ${fmt(z.km2, 1)}km²</summary><p class="note">대상 통행 중 택시, 승용차 ${pct(dm.car, 0)}. ${z.dong_names.map((n) => esc(dshort(n))).join(', ')}</p></details>`
      + `<h2>연계 정류소 <small>${p10 ? '요청/밤' : '전환율 10% 기준 순'}</small></h2>`
      + `<ol class="list" id="drtHubs">${hubs.map((h) => `<li tabindex="0" role="button" data-sid="${esc(h.top.sid)}"><span class="t"><b>${esc(h.name)}</b><span class="s">${esc([...h.routes].sort().join(' '))}</span></span>`
        + `<span class="n">${p10 ? `${fmt(h.req)}건` : ''}</span></li>`).join('') || '<li>연계 없음</li>'}</ol>`
      + '<p class="note">출처: 서울특별시·KT, 서울시 통신데이터</p>';
    bind(vs);
  }
  function bind(vs) {
    const keep = (sel) => { const b = q(sel); if (b) b.focus(); };
    document.querySelectorAll('#drtZone button').forEach((b) => b.addEventListener('click', () => { pickZone(b.dataset.z); keep(`#drtZone button[data-z="${b.dataset.z}"]`); }));
    // 운행일이나 전환율을 바꿔도 고른 대수는 그대로(같은 대수로 견줌), 그 대수가 없을 때만 권장 대수로
    const wasRec = () => T.V === rec().V;
    const keepV = (r0) => { if (r0 || !rows().some((r) => g(r, 'V') === T.V)) T.V = rec().V; };   // 권장 대수였으면 새 권장 대수로
    document.querySelectorAll('#drtNt button').forEach((b) => b.addEventListener('click', () => { const r0 = wasRec(); T.nt = b.dataset.nt; S.nt = T.nt; keepV(r0); panel(); drawMap(); keep(`#drtNt button[data-nt="${b.dataset.nt}"]`); }));
    document.querySelectorAll('#drtP button').forEach((b) => b.addEventListener('click', () => { const r0 = wasRec(); T.p = b.dataset.p; keepV(r0); panel(); drawMap(); keep(`#drtP button[data-p="${b.dataset.p}"]`); }));
    const sl = q('#drtV');
    if (sl) sl.addEventListener('input', () => setV(vs[+sl.value], false));
    document.querySelectorAll('#drtTbl tbody tr').forEach((tr) => tr.addEventListener('click', () => setV(+tr.dataset.v, true)));
    bindRec();
    document.querySelectorAll('#drtHubs li[data-sid]').forEach((li) => onAct(li, () => {
      const mk = hubMk[li.dataset.sid]; if (!mk) return;
      Object.values(hubMk).forEach((m) => { if (m !== mk) m.closeTooltip(); });   // 앞 툴팁이 쌓이지 않게
      map.setView(mk.getLatLng(), Math.max(map.getZoom(), 14)); mk.openTooltip();   // 구역 경계가 보이게 한 단계 덜
    }));
  }
  function bindRec() { const b = q('#drtGo'); if (b) b.addEventListener('click', () => { setV(rec().V, true); const s = q('#drtV'); if (s) s.focus(); }); }   // 단추가 사라져도 초점이 슬라이더에 남게
  // 차량 수만 바꿀 때는 패널을 다시 그리지 않음(슬라이더를 끄는 중에 다시 그리면 끌기가 끊김)
  function setV(V, moveSlider) {
    if (V == null || V === T.V) return;
    T.V = V;
    const vs = rows().map((r) => g(r, 'V')), sl = q('#drtV'), vv = q('#drtVv'), rb = q('#drtRec'), kb = q('#drtKpi');
    if (sl) { if (moveSlider) sl.value = String(Math.max(0, vs.indexOf(V))); sl.setAttribute('aria-valuetext', `${V}대`); }
    if (vv) { vv.dataset.v = String(V); vv.innerHTML = vHtml(); }
    if (rb) { rb.innerHTML = recHtml(); bindRec(); }
    if (kb) kb.innerHTML = kpiHtml();
    document.querySelectorAll('#drtTbl tbody tr').forEach((tr) => { const on = +tr.dataset.v === V; tr.classList.toggle('on', on); const b = tr.querySelector('.pm-rb'); if (b) b.setAttribute('aria-pressed', String(on)); });
  }
  function pickZone(id) {
    if (!J.zones.some((z) => z.id === id)) return;
    T.z = id; T.V = rec().V; T.fitted = '';
    panel(); drawMap();
  }

  // ---------------- 지도 ----------------
  function drawMap() {
    G.clearLayers(); hubMk = {};
    const z = zone(), nt = T.nt;
    for (const x of J.zones) {
      const sel = x.id === T.z;
      for (const c of x.dongs) {
        const d = D[c]; if (!d) continue;
        const pg = L.polygon(d.g.map((p) => p.map((r) => r.map(ll))), sel
          ? { pane: 'dong', weight: 1.5, color: ZC, opacity: 0.95, fillColor: ZC, fillOpacity: 0.18 }
          : { pane: 'dong', weight: 1, color: OC, opacity: 0.8, fillColor: OC, fillOpacity: 0.1 });
        pg.bindTooltip(`${esc(d.n)}<br>${esc(zshort(x))}`, { sticky: true, className: 'lbltip' });
        if (!sel) pg.on('click', () => pickZone(x.id));
        pg.addTo(G);
      }
    }
    const zr = new Set(z.routes);
    for (const r of C.routes) {
      if (!zr.has(r.id) || !r.shape || !r.shape.length) continue;
      L.polyline(r.shape.map(ll), { pane: 'lines', color: RC, weight: 2.5, opacity: 0.75 }).bindTooltip(esc(r.id), { sticky: true, className: 'lbltip' }).addTo(G);
    }
    const gs = hubRows(z, nt), mx = Math.max(1, ...gs.map((e) => e.req));   // 같은 이름 정류소(길 건너 두 곳)는 목록처럼 한 원, 같은 숫자
    gs.forEach((e) => {     // 큰 원부터 그려 작은 점이 위에(큰 원에 가려 못 집지 않게)
      const h = e.top;
      const mk = L.circleMarker([h.y, h.x], { pane: 'lines', radius: 4 + 8 * Math.sqrt(e.req / mx), color: '#ffffff', weight: 1.5, fillColor: HC, fillOpacity: 0.95 });
      e.sids.forEach((s) => { hubMk[s] = mk; });
      mk.bindTooltip(`<b>${esc(e.name)}</b><br>${esc([...e.routes].sort().join(' '))}${Math.abs(Number(T.p) - 0.1) < 1e-9 ? `<br>연계 요청 ${fmt(e.req)}건/밤` : ''}`, { className: 'lbltip', direction: 'top', offset: [0, -6] })   // 위로: 휴대폰 좁은 지도에서 옆으로 잘리지 않게, 목록과 같은 이름과 단위
        .addTo(G);
    });
    setLegend(`<b>심야 DRT</b><br>${esc(zshort(z))}`
      + `<div class="laysw"><span class="sw blk" style="background:rgba(19,137,107,.18);border:1px solid ${ZC}"></span>선택 구역</div>`
      + `<div><span class="sw blk" style="background:rgba(195,140,255,.2);border:1px solid ${OC}"></span>후보 구역</div>`
      + `<div><span class="sw dot" style="background:${HC};width:10px;height:10px"></span>연계 정류소</div>`
      + `<div><span class="sw" style="background:${RC}"></span>N버스 노선</div>`);
    myLegend = legend;
    if (T.fitted !== T.z) { fitZone(z); T.fitted = T.z; }
  }
  // 구역에 맞춤: 오른쪽 위 반딧불이 상자(#ffbox)와 왼쪽 아래 범례에 가리지 않게 비워 둠
  function fitZone(z) {
    const b = L.latLngBounds([]);
    for (const c of z.dongs) { const d = D[c]; if (d && d.bb) b.extend([[d.bb[1], d.bb[0]], [d.bb[3], d.bb[2]]]); }
    if (!b.isValid()) return;
    const sz = map.getSize(), mc = map.getContainer().getBoundingClientRect();
    const tl = [30, 30], br = [30, 30];
    const fb = document.getElementById('ffbox');
    if (fb && fb.offsetParent !== null) {
      const r = fb.getBoundingClientRect();
      const ow = Math.max(0, Math.min(r.right, mc.right) - Math.max(r.left, mc.left)), oh = Math.max(0, Math.min(r.bottom, mc.bottom) - Math.max(r.top, mc.top));
      if (ow > 0 && oh > 0) { if (ow > sz.x * 0.5) tl[1] = Math.min(r.bottom - mc.top + 8, sz.y * 0.4); else br[0] = Math.min(ow + 16, sz.x * 0.45); }
    }
    const lg = myLegend && myLegend.getContainer && myLegend.getContainer();
    if (lg) { const lr = lg.getBoundingClientRect(); if (lr.height) br[1] = Math.max(br[1], Math.min(mc.bottom - lr.top + 8, sz.y * 0.45)); }
    map.fitBounds(b, { paddingTopLeft: tl, paddingBottomRight: br, maxZoom: 14, animate: false });
  }
})(typeof window !== 'undefined' ? window : globalThis);
