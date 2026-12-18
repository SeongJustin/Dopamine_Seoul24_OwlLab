// 올빼미랩 콘솔, '개선안 비교' 탭: 시간표, 거점 대기, 증편, 증차 최대안, 신설 노선(R2)을 승객 대기와 운행비용으로 견줌,
// 새 노선을 지도에 그리고, 반딧불이 연계안을 켜고 끌 수 있게 함.
// 자료: data/console_plans.json(시연용 계산값).
// console.js 뒤에 불러야 함(map, S, lyr, setLegend, drawRoutes, onAct, esc를 씀).
// 탭은 console.js render()의 덧붙인 탭 갈고리(window.CONSOLE_EXT.plans = { show, hide })로 그림.
'use strict';
(function (root) {
  if (typeof map === 'undefined' || typeof L === 'undefined') return;
  const TAB = 'plans';
  const G = L.layerGroup(), GF = L.layerGroup();      // G: 새 노선과 거점, GF: 반딧불이 연계안
  const T = { nt: 'wd', b: '10', sel: null, f6: false, hub: true, showN: true, fitted: '' };   // 기본 = 권장안(+10대)
  const NTK = { wd: '평일', he: '휴일전날' };
  const NTL = { wd: '평일 밤', he: '휴일 전날 밤' };   // 운행일 단추와 같은 이름
  const COL = ['#d64262', '#cf7008', '#069174', '#7b4fc9', '#1d9bb3', '#5b6b80', '#6b9a1f', '#c43aa8', '#9a6a2f', '#8c1d40', '#2f6b3a', '#e57fa8', '#2b2b2b'];   // 노선마다 다른 색, 밝은 지도용(현행 N버스 파랑과 겹치지 않게)
  const FFC = '#007d70';                               // 반딧불이(firefly.js와 같은 청록)
  const LKC = '#cf7008', NLC = '#a5b1c1';              // 반딧불이 연계안: 연계 노선(주황), 연계 아님(회색)
  // 반딧불이 연계안 칸: 다른 노선 후보(v1)로 셈한 +20대 비교라 새 노선(v2) 숫자와 맞지 않아 화면에서 뺌. 보이려면 true
  const SHOW_F6 = false;
  const q = (s) => document.querySelector(s);
  let PD = null, loading = null;

  const num = (v, d = 0) => (v == null || !isFinite(v) ? '' : Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d }));
  const sgn = (v, d = 0) => {
    if (v == null || !isFinite(v)) return '';
    const r = Number(Number(v).toFixed(d));
    return (r > 0 ? '+' : r < 0 ? '−' : '±') + num(Math.abs(r), d);
  };
  const man = (x) => num(x / 1e4);                     // 만 원
  const dcls = (v, eps) => (v < -eps ? 'up' : v > eps ? 'dn' : '');   // console.css .grid .d.up = 좋아짐
  const short = (nm) => String(nm || '').replace(/^\S+구 /, '');
  const rname = (r) => `${short(r.A)} ↔ ${short(r.B)}`;
  // 신설 노선 색은 노선마다 고정(투입 차량을 바꿔도 같은 색), 이름이 같은 다른 경로는 '(경로 n)'
  let CM = null, LB = null;
  const BUD = ['10', '20', '40'];
  function routeMeta() {
    CM = {}; LB = {};
    const bs = BUD.map((b) => PD.r2.budgets[b].routes.map((x) => x.cid));
    const all = [...new Set(bs.flat())];
    if (all.length <= COL.length) all.forEach((cid, i) => { CM[cid] = COL[i]; });   // 색이 넉넉하면 노선마다 하나씩
    for (const ids of bs.slice().reverse()) for (const cid of ids) {
      if (CM[cid]) continue;
      const used = new Set();
      for (const o of bs) if (o.includes(cid)) o.forEach((id) => { if (CM[id]) used.add(CM[id]); });
      CM[cid] = COL.find((c) => !used.has(c)) || COL[0];
    }
    const byName = {};
    for (const ids of bs) for (const cid of ids) { const n = rname(PD.r2.routes[cid]); byName[n] = byName[n] || []; if (!byName[n].includes(cid)) byName[n].push(cid); }
    for (const n in byName) byName[n].forEach((cid, i) => { LB[cid] = byName[n].length > 1 ? `${n}(경로 ${i + 1})` : n; });
  }
  const rcol = (cid) => (CM || routeMeta() || CM)[cid] || COL[0];
  const rlab = (cid) => (LB || routeMeta() || LB)[cid] || cid;

  // ---------------- 탭 갈고리(console.js render의 window.CONSOLE_EXT) ----------------
  const ext = (root.CONSOLE_EXT = root.CONSOLE_EXT || {});
  ext[TAB] = { show, hide };
  // 탭 칸이 숨겨지면 이 층도 치움(render를 거치지 않고 숨겨지는 때를 위해)
  const sec = document.getElementById('tab-' + TAB);
  if (sec && root.MutationObserver) new MutationObserver(() => { if (sec.hidden) hide(); }).observe(sec, { attributes: true, attributeFilter: ['hidden'] });

  // 별도 시뮬레이션 줄(증편, 증차 최대안)은 그 밤 묶음의 현행 대비 차이(d)로 붙임. 다른 칸과 같은 방식(shownV)
  function addXfer(pd, X) {
    for (const nt of Object.keys(pd.compare)) {
      const x = X[nt]; if (!x) continue;
      for (const r of pd.compare[nt].rows) {
        const v = x.rows[r.id]; if (!v) continue;
        const b = r.g === 'cc1' || r.g === 'goal' ? x.base[r.g] : x.rows.base;
        for (const m of ['xfer_sd', 'xfer_p20']) { r[m] = v[m]; r.d = r.d || {}; r.d[m] = v[m] - b[m]; }
      }
    }
  }
  function hide() {
    G.clearLayers(); GF.clearLayers(); T.fitted = ''; T.sel = null; T.hubSel = null; map.getContainer().classList.remove('plans-on');
    if (map.hasLayer(G)) map.removeLayer(G);
    if (map.hasLayer(GF)) map.removeLayer(GF);
  }
  async function show() {
    const box = q('#plansBody');
    if (!box) return;
    if (!PD) {
      box.innerHTML = '<p class="note">불러오는 중…</p>';
      try {
        PD = await (loading || (loading = fetch('data/console_plans.json', { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })));
        // 환승 대기 표준편차와 환승 후 20분 초과: 같은 평가기, 같은 밤으로 따로 잰 값(만들기/calc_xfer_sd.py) → 줄마다 붙임
        try { const X = await fetch('data/console_plan_xfer.json', { cache: 'no-store' }).then((r) => r.json()); addXfer(PD, X); } catch (e) { /* 없으면 두 칸은 – */ }
      } catch (e) { loading = null; box.innerHTML = `<p class="note err">자료를 불러오지 못했습니다: ${esc(e)}</p>`; return; }
      if (S.tab !== TAB) return;
    }
    if (S.nt && S.nt !== T.nt) { T.nt = S.nt; T.hubSel = null; }   // 다른 탭에서 고른 운행일을 따름
    if (!map.hasLayer(G)) G.addTo(map);
    map.getContainer().classList.add('plans-on');           // 범례를 지도 출처 표시 위로
    draw();
  }

  // ---------------- 패널 ----------------
  function seg(id, label, opts, cur, key) {
    return `<div class="row"><span class="lbl">${label}</span><div class="seg" id="${id}" role="group" aria-label="${label}">`
      + opts.map(([v, t]) => `<button type="button" data-${key}="${v}" aria-pressed="${String(v === cur)}">${t}</button>`).join('') + '</div></div>';
  }
  function bindSegP(id, key, fn) {
    document.querySelectorAll(`#${id} button`).forEach((b) => b.addEventListener('click', () => {
      fn(b.dataset[key]); draw();
      const nb = q(`#${id} button[data-${key}="${b.dataset[key]}"]`); if (nb) nb.focus();
    }));
  }
  const kpis = (list) => `<div class="kpis">${list.map(([v, k, c]) => `<div class="kpi"><div class="v${c ? ' ' + c : ''}">${v}</div><div class="k">${k}</div></div>`).join('')}</div>`;

  function nightTxt(c, r) {
    const g = c.grids;
    // 난수 번호는 화면에 쓰지 않음(사용설명서)
    if (r.g === 'final') return `시뮬레이션 ${num(g.final.n)}회 평균`;
    if (r.g === 'final+hold') return `시뮬레이션 ${num(g.final.n)}회 평균, 거점 대기 효과는 별도 시뮬레이션`;
    if (r.g === 'cc1') return `별도 시뮬레이션 ${num(g.cc1.n)}회`;
    return `별도 시뮬레이션 ${num(g.goal.n)}회`;
  }
  // 별도 시뮬레이션 줄(증편안, 증차 최대안)은 그 시뮬레이션의 현행 대비 차이를 이 표의 현행 값에 더해 보임(산정 기준, 사용설명서와 같은 방식).
  // 자료의 r[m]은 그 시뮬레이션 자체 평균이라 현행 값이 조금 다름. 그래서 작은 숫자(차이)는 보이는 값끼리 뺀 것
  const sepRow = (r) => r.g === 'cc1' || r.g === 'goal';
  const shownV = (r, base, m) => (sepRow(r) ? base[m] + r.d[m] : r[m]);
  const rd = (x, d) => { const k = 10 ** d; return Math.round(x * k + Math.sign(x) * 1e-6) / k; };   // 보이는 값과 차이가 같은 반올림을 쓰게
  const shownD = (r, base, m, d, scale = 1) => rd(rd(shownV(r, base, m) * scale, d) - rd(base[m] * scale, d), d);
  function cell(r, base, m, d, scale, unit, eps, dunit = '', ref = null) {
    const v = rd(shownV(r, base, m) * scale, d);
    if (r.id === 'base') return `<td>${num(v, d)}${unit}</td>`;
    const dv = ref ? rd(v - rd(shownV(ref, base, m) * scale, d), d) : shownD(r, base, m, d, scale);   // ref = 추천안(운행을 늘린 안 줄)
    return `<td>${num(v, d)}${unit}<small class="d ${dcls(dv, eps)}">${sgn(dv, d)}${dunit}</small></td>`;
  }
  // 운행 늘리는 안과 목표 우선은 다른 밤 묶음에서 잰 현행 대비 차이를 현행 값에 더한 것(줄 이름에 마우스를 두면 밤 묶음). 사용설명서 9절
  // 안 이름: 자료(console_plans.json)의 name은 그대로 두고 화면에서만 실무 용어로 바꿈
  // 추천안 이름 하나로(추천 시간표 + 거점 대기 = 추천안), 차량은 정수, 알고리즘 이름은 화면에 쓰지 않음
  // 이름은 둘만: '추천 시간표'(joint), '추천안(증차 없음)'(hold, 위 숫자와 개요 카드와 같은 이름)
  const ROW_NAME = { tt: '시간표만 조정', joint: '추천 시간표', hold: '추천안' };
  // 줄 이름에 마우스를 두면 정의(휴대폰은 산정 기준에 같은 글)
  const ROW_DEF = { base: '현행 시간표', tt: '출발 시각만 따로 찾은 것, 증차 없음', joint: '거점 대기와 함께 찾은 14개 노선 출발 시각, 증차 없음', hold: '추천 시간표 + 거점 대기, 증차 없음' };   // 산정 기준, 수단분담률 탭과 같은 정의
  const vehN = (r) => (r.money && r.money.veh > 0.05 ? Math.round(r.money.veh) : 0);
  const rowName = (r) => ROW_NAME[r.id] || (r.id === 'goal' ? `증차 최대안 +${num(r.money.bus_h)}시간/밤` : /^cc\d+$/.test(r.id) ? `${r.name.replace(/^운행/, '증편')}/밤` : r.name);   // 대수는 운행비용 표 '증차' 칸에
  const nameHtml = (s) => esc(s).replace(/(\+\d+시간\/밤)/, '<span class="nw">$1</span>').replace(/\((약 \d+대)\)$/, '<span class="nw">($1)</span>');   // 휴대폰에서 '(약 / 6대)'로 갈리지 않게
  // '+n시간'이 무엇인지 묶음 줄에 짧게(이름 '증편 +n시간/밤'은 다른 탭과 같게 둠)
  const grpTxt = (vsRec) => `운행을 늘린 안${vsRec ? ' <small><b>작은 숫자 = 추천안 대비</b>, ≈ = 오차 범위 안</small>' : ''}`;   // ≈ 뜻을 표에서. 표 중간에서 기준이 바뀜을 굵게. 증편과 증차 최대안을 함께 덮는 이름, 정의는 산정 기준
  // 별도 시뮬레이션 줄의 미승차가 추천안과 오차 범위 안이면 '≈'로 흐리게(돈을 더 쓴 안이 나빠 보이지 않게)
  function strCell(r, b0, hr, thr) {
    const rf = sepRow(r) ? hr : null, s = cell(r, b0, 'stranded', 1, 1, '', 0.05, '', rf);
    if (!rf || Math.abs(rd(shownV(r, b0, 'stranded'), 1) - rd(shownV(rf, b0, 'stranded'), 1)) > thr) return s;
    return s.replace('<td>', '<td class="ns" title="추천안과 차이가 오차 범위">').replace(/<small class="d [^"]*">/, '<small class="d">≈ ');
  }
  const cellX = (r, b0, m, ...a) => (r[m] == null || b0[m] == null ? '<td>–</td>' : cell(r, b0, m, ...a));   // 따로 잰 값이 없으면 –
  function cmpTable(c, thr) {
    let h = '';
    const hr = c.rows.find((x) => x.id === 'hold');
    for (const r of c.rows) {
      if (r.id === 'cc20') h += `<tr class="grp"><td colspan="5">${grpTxt(!!hr)}</td></tr>`;
      const rf = sepRow(r) ? hr : null;
      const fin = r.id === 'hold';   // 강조는 위 숫자와 같은 추천안 한 줄
      const b0 = c.rows[0], tip = [ROW_DEF[r.id], nightTxt(c, r)].filter(Boolean).join(', ');
      h += `<tr class="${fin ? 'fin' : ''}"><td role="rowheader" title="${esc(tip)}"><b>${nameHtml(rowName(r))}</b></td>`
        + cellX(r, b0, 'xfer_p20', 1, 100, '', 0.05, '%p', rf) + strCell(r, b0, hr, thr) + cell(r, b0, 'xfer_mean_wait', 2, 1, '', 0.005, '', rf) + cellX(r, b0, 'xfer_sd', 1, 1, '', 0.05, '', rf) + '</tr>';
    }
    return h;
  }
  function moneyCells(m, base, exact = false) {
    if (base) {
      const C = PD.cost;
      return `<td><small>보유 ${num(C.n_veh)}대</small></td><td>${man(C.base_cost.mid)}</td><td>${man(C.base_rev.mid)}</td>`
        + `<td>${man(C.base_cost.mid - C.base_rev.mid)}<small class="nw">회수율 ${Math.round(C.base_rec * 100)}%</small></td>`;
    }
    if (!m) return '<td></td><td></td><td></td><td></td>';
    const veh = m.veh > 0.05 ? (exact ? `${Math.round(m.veh)}대` : `<span class="nw">약 ${Math.round(m.veh)}대</span>`) : '0대';   // 신설 노선만 정확한 대수, 나머지는 '약'
    const rng = (o) => (o && o.lo != null && o.hi != null && o.lo !== o.hi ? `<small>(${man(o.lo)}~${man(o.hi)})</small>` : '');
    const cost = m.cost ? (m.cost.mid ? `+${man(m.cost.mid)}${rng(m.cost)}` : '0') : '';
    const rev = m.rev ? `+${man(m.rev.mid)}${rng(m.rev)}` : '<small>미산정</small>';   // 계산하지 않은 칸
    const net = m.net && m.cost && m.rev ? sgn(Math.round(m.cost.mid / 1e4) - Math.round(m.rev.mid / 1e4)) : m.net ? sgn(m.net.mid / 1e4) : '<small>미산정</small>';   // 보이는 두 칸의 차
    return `<td>${veh}</td><td>${cost}</td><td>${rev}</td><td>${net}</td>`;
  }
  function costTable(c) {
    let h = '';
    for (const r of c.rows) {
      if (r.id === 'tt' || r.id === 'joint') continue;   // 0대 또는 미산정뿐인 줄은 비용 표에서 뺌
      if (r.id === 'cc20') h += '<tr class="grp"><td colspan="5">운행을 늘린 안 <small>추천안 + 증편</small></td></tr>';   // 수단분담률 탭의 '증편 +n시간'(거점 대기 없는 안)과 다른 안임을 밝힘
      // 증차 칸에 대수가 있으므로 줄 이름의 '(약 n대)'는 뺌
      h += `<tr class="${r.id === 'hold' ? 'fin' : ''}"><td role="rowheader"><b>${r.id === 'base' ? '현행 총액' : nameHtml(rowName(r).replace(/\(약 \d+대\)$/, '').trim())}</b></td>${moneyCells(r.money, r.id === 'base')}</tr>`;
    }
    // 신설 노선안은 승객 대기 지표가 없어 이 표에서 빼고 아래 신설 노선안 카드에 비용과 수입
    return h;
  }
  // 같은 정류소(이름 같고 80m 안)의 거점은 지도 점 하나로 묶음(점이 겹쳐 툴팁이 하나만 뜨지 않게)
  function hubIdx(hubs) {
    const gs = [], idx = [];
    hubs.forEach((h) => {
      let k = gs.findIndex((g) => g.nm === h.nm && Math.abs(g.y - h.y) < 0.0008 && Math.abs(g.x - h.x) < 0.001);
      if (k < 0) { k = gs.length; gs.push({ nm: h.nm, y: h.y, x: h.x, hs: [] }); }
      gs[k].hs.push(h); idx.push(k);
    });
    gs.forEach((g) => { const same = gs.filter((o) => o.nm === g.nm); g.lab = same.length > 1 ? `${g.nm} (${same.indexOf(g) + 1})` : g.nm; });   // 이름이 같은 다른 정류소
    idx.groups = gs;
    return idx;
  }
  let hubMk = [];
  function holdHtml(c) {
    const H = c.hold, E = H.eff;
    // 같은 정류소 두 방향을 가르는 행선, 누가 기다리는지(버스)
    const gi = hubIdx(H.hubs);
    const on = (i) => T.hubSel === i;
    const rows = H.hubs.map((h, i) => `<tr data-g="${gi[i]}" data-i="${i}"${on(i) ? ' class="sel"' : ''}><td><button type="button" class="pm-rb" aria-pressed="${on(i)}" title="지도에서 보기" aria-label="${esc(h.rt)} ${esc(gi.groups[gi[i]].lab)}${h.dir ? `, ${esc(h.dir)} 방향` : ''}">${esc(h.rt)}</button></td><td style="text-align:left">${esc(gi.groups[gi[i]].lab)}${h.dir ? `<small>${esc(h.dir)} 방향</small>` : ''}</td><td>${h.w1 > 0 ? num(h.w1, 1) : '–'}</td><td>${h.w2 > 0 ? num(h.w2, 1) : '–'}</td></tr>`).join('');
    return `<details class="plhd"${T.holdOpen || T.hubSel != null ? ' open' : ''}><summary>거점 대기 <small>버스 최대 대기(분)</small></summary>
      <table class="grid" id="plhold" aria-label="거점별 최대 대기시간(분)"><thead><tr><th>노선</th><th style="text-align:left">정류소</th><th>23~01시대</th><th>02~05시대</th></tr></thead><tbody>${rows}</tbody></table></details>
      <label class="chk"><input type="checkbox" id="plHub"${T.hub ? ' checked' : ''}> 거점 표시</label>`;
  }
  const byBoard = (B, nk) => B.routes.slice().sort((a, b) => ((b.board && b.board[nk]) || -1) - ((a.board && a.board[nk]) || -1));   // 승차 많은 순
  function r2Html() {
    const B = PD.r2.budgets[T.b], R = PD.r2.routes, nk = NTK[T.nt], V = PD.r2.v1[T.b];
    const items = byBoard(B, nk).map((x, i) => {
      const r = R[x.cid];
      const bd = x.board ? `${num(x.board[nk])}<small>명/밤 승차</small>` : '<small>–</small>';
      // 기점(차고지)을 보이고, 같은 이름 다른 경로는 '경로 n', 왕복 시간과 km는 뺌(배차간격과 헷갈림), 단위가 끊기지 않게
      return `<li tabindex="0" role="button" aria-pressed="${String(T.sel === x.cid)}" data-c="${esc(x.cid)}"${T.sel === x.cid ? ' class="sel"' : ''}><span class="t"><b><i class="plsw" style="background:${rcol(x.cid)}"></i>${esc(rlab(x.cid))}</b><span class="tag demo">${x.n}대</span>`
        + `<span class="s">${num(x.hw[nk])}분 간격</span></span><span class="n">${bd}</span></li>`;
    }).join('');
    const pairs = (a) => a.map((s) => s.split(' ↔ ').map(short).join(' ↔ ')).join(', ');
    const gone = V.gone.map((s, i) => `${pairs([s])}${V.gone_in_v2pool[i] ? '' : '(현 후보군에 없음)'}`).join(', ');
    return `<h2>신설 노선안</h2>
      ${seg('plB', '투입 차량', [['10', '+10대'], ['20', '+20대'], ['40', '+40대']], T.b, 'b')}
      <div class="row"><label class="chk"><input type="checkbox" id="plN"${T.showN ? ' checked' : ''}> 현행 노선</label></div>
      ${kpis([[`${sgn(-B.pct, 1)}<small>%</small>`, '심야 이동시간(주 합계)', 'good'],
        [`${num(B.newconn[nk])}<small>건</small>`, '잠재 이동/밤'],
        [`${man(B.money.cost.mid)}<small>만 원</small>`, '추가 운행비용/밤']])}
      <ol class="list" id="plr2">${items}</ol>
      <p class="note">출처: 서울특별시·KT, 서울시 통신데이터</p>`;
  }
  function f6Html() {
    const F = PD.f6, Tb = F.table, ff = F.ff;
    const lab = { ff0: '없음', ff24: `24분(지금, 차 ${ff.veh24}대)`, ff12: `12분(차 ${ff.veh12}대)` };
    const rows = ['ff0', 'ff24', 'ff12'].filter((v) => Tb[v] && Tb[v]['20']).map((v) => {
      const x = Tb[v]['20'];
      return `<tr${v === 'ff12' ? ' class="fin"' : ''}><td>${lab[v]}</td><td>${num(x.pct, 3)}%</td><td>${Math.round(x.linked / x.routes * 100)}%<small>${x.linked}/${x.routes}</small></td><td>${x.seeds}</td></tr>`;
    }).join('');
    const a = Tb.ff24 && Tb.ff24['20'], b = Tb.ff12 && Tb.ff12['20'];
    const v0 = a && b ? ((a.V0 - b.V0) / a.V0 * 100) : null;
    const items = F.routes.map((r) => {
      const xs = [...new Set(r.xfer.map((x) => x.ff))];
      return `<li tabindex="0" data-f="${esc(r.cid)}"><span class="t"><b>${esc(rname(r))}</b><span class="tag demo">${r.n}대</span>${r.linked ? '<span class="tag" style="background:#faf1cd;color:#8a4b00">연계</span>' : ''}`
        + `<span class="s">${r.linked ? `환승 지점: ${esc(xs.join(', '))}` : '연계 없음'}</span></span></li>`;
    }).join('');
    return `<h2>반딧불이 연계 <small>이전 후보</small></h2>
      <label class="chk"><input type="checkbox" id="plF6"${T.f6 ? ' checked' : ''}> 지도에 연계안 보기</label>
      <table class="grid" aria-label="반딧불이 배차 가정별 새 노선 +20대"><thead><tr><th>반딧불이 배차</th><th>+20대 이득</th><th>연계 노선 몫</th><th>시드</th></tr></thead><tbody>${rows}</tbody></table>
      <ol class="list" id="plf6">${items}</ol>`;
  }

  function draw() {
    if (!PD || S.tab !== TAB) return;
    const c = PD.compare[T.nt], rows = c.rows, fin = rows.find((r) => r.id === 'hold'), base = rows[0];
    const seMax = Math.max(...rows.filter(sepRow).map((r) => (r.se && r.se.stranded) || 0)), ct = costTable(c);
    const thr = Math.ceil(1.96 * Math.SQRT2 * seMax), cm = cmpTable(c, thr);   // 두 시뮬레이션 차이의 95% 범위(표준오차 √2배)
    const KB = '<span class="kb" title="정밀 평가기(승객 한 사람씩 재현하는 시뮬레이션) 값">정밀 평가</span>';
    q('#plansBody').innerHTML = seg('plNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'n')
      // 추천안 뜻은 표 머리에(미승차, 첫 승차 대기, 추가 비용은 아래 표에)
      + `<h2>승객 대기</h2>
      <table class="grid" id="plcmp" aria-label="개선안별 승객 대기 비교"><thead><tr><th></th><th>환승 후 20분 초과 대기<br><small>[%]</small></th><th>미승차 인원<br><small>[명/밤]</small></th><th>환승 대기 평균<br><small>[분]</small></th><th>환승 대기 표준편차<br><small>[분]</small></th></tr></thead>
      <tbody>${cm}</tbody></table>
      <h2>운행비용 <small>두 운행일 평균, 현행 대비</small></h2>
      <table class="grid" id="plcost" aria-label="개선안별 증차, 운행비용, 요금수입, 순비용(만 원/밤)"><thead><tr><th><small>만 원/밤</small></th><th>증차</th><th>운행비용</th><th>요금수입</th><th>순비용</th></tr></thead>
      <tbody>${ct}</tbody></table>
      ${ct.includes('미산정') ? '<p class="note">미산정 = 계산하지 않은 칸.</p>' : ''}`
      + holdHtml(c) + r2Html() + (SHOW_F6 ? f6Html() : '');
    const pb = document.getElementById('plBasis');      // 평가 조건은 탭 위 '계산 기준'(console.html)에 적음
    // 판정에 필요한 것만(평가기, k, 난수 설명은 사용설명서)
    const E0 = c.hold && c.hold.eff, nh = c.hold ? hubIdx(c.hold.hubs).groups.length : 0;
    if (pb) pb.innerHTML = [   // 화면 순서대로 한 항목 한 줄(결과 숫자와 방법 자세히는 사용설명서)
      `<b>추천안</b>: 추천 시간표 + 정류소 ${nh}곳 거점 대기(${NTL[T.nt]}), 증차 없음.`,
      `<b>승객 대기</b>: 현행~추천 시간표는 같은 시뮬레이션, 추천안과 운행을 늘린 안은 별도 시뮬레이션의 현행 대비 차이를 현행 값에 더함(회수는 줄 이름에 마우스).`,
      `<b>≈</b>: 추천안과 미승차 인원 차이 ${thr}명 이하(오차 범위).`,
      `<b>운행을 늘린 안</b>: 차량 운행시간을 늘리고 출발 시각을 함께 다시 찾은 안. '증편 +n시간/밤' = 늘린 운행시간, 증차 최대안 = 가장 크게 늘린 안, '약 n대' = 차량 환산.`,
      `<b>운행비용 표</b>: 괄호 = 낮은~높은 추정(예비차 활용~야간, 휴일 가산), 요금수입 = 늘어난 승차 추정 × 평균 운임, 회수율 = 요금수입 ÷ 운행비용.`,
      E0 && E0.bus_min != null ? `<b>거점 대기</b>: 버스가 환승객을 기다리는 최대 시간(분), – = 그 시간대 대기 없음.` : '',
    ].filter(Boolean).join('<br>');
    bindSegP('plNt', 'n', (v) => { T.nt = v; S.nt = v; if (T.hubSel != null) T.fitted = ''; T.hubSel = null; });   // 운행일마다 거점이 달라 선택을 풂
    bindSegP('plB', 'b', (v) => { T.b = v; T.sel = null; T.hubSel = null; });
    q('#plHub').addEventListener('change', (e) => {
      T.hub = e.target.checked;
      if (!T.hub && T.hubSel != null) {   // 점을 끄면 거점 선택도 풀고 신설 노선 보기로
        T.hubSel = null; T.fitted = '';
        q('#plhold').querySelectorAll('tbody tr[data-g]').forEach((t) => { t.classList.remove('sel'); const bt = t.querySelector('.pm-rb'); if (bt) bt.setAttribute('aria-pressed', 'false'); });
      }
      drawMap();
    });
    const hd = q('#plansBody .plhd'); if (hd) hd.addEventListener('toggle', () => { T.holdOpen = hd.open; });   // 접은 거점 표를 다시 그려도 그대로
    q('#plhold').querySelectorAll('tbody tr[data-g]').forEach((tr) => tr.addEventListener('click', () => {   // 단추는 Enter, Space가 click으로 올라옴
      const k = +tr.dataset.g, i = +tr.dataset.i;
      T.hubSel = T.hubSel === i ? null : i;   // 다시 누르면 풂, 줄마다 따로
      q('#plhold').querySelectorAll('tbody tr[data-g]').forEach((t) => { const s = +t.dataset.i === T.hubSel; t.classList.toggle('sel', s); const bt = t.querySelector('.pm-rb'); if (bt) bt.setAttribute('aria-pressed', String(s)); });
      hubMk.forEach((m) => m.closeTooltip());
      if (typeof legClose === 'function') legClose();   // 휴대폰 범례가 거점 풍선을 덮지 않게(노선 줄과 같게)
      if (T.hubSel != null && T.sel) {   // 거점을 고르면 노선 선택은 풂
        T.sel = null;
        document.querySelectorAll('#plr2 li').forEach((li) => { li.classList.remove('sel'); li.setAttribute('aria-pressed', 'false'); });
        drawMap();
      }
      if (T.hubSel == null) { T.fitted = ''; drawMap(); return; }   // 신설 노선 전체 보기로
      if (!T.hub) { T.hub = true; const cb = q('#plHub'); if (cb) cb.checked = true; drawMap(); }
      const mk = hubMk[k]; if (!mk) return;
      map.setView(mk.getLatLng(), Math.max(map.getZoom(), 15)); mk.openTooltip();
    }));
    q('#plN').addEventListener('change', (e) => { T.showN = e.target.checked; drawMap(); });
    if (SHOW_F6) q('#plF6').addEventListener('change', (e) => { T.f6 = e.target.checked; drawMap(T.f6 ? 'f6' : 'r2'); });
    q('#plr2').querySelectorAll('li').forEach((li) => onAct(li, () => pickRoute(li.dataset.c)));
    if (SHOW_F6) q('#plf6').querySelectorAll('li').forEach((li) => onAct(li, () => pickF6(li.dataset.f)));
    drawMap();
  }

  // ---------------- 지도 ----------------
  // 노선명, 차량, 배차간격, 승차, 비용만(차고지를 쓰는 노선 번호, 회차 정류소 목록, 회차 근거 노선은 뺌)
  const garageNm = (r) => String(r.garage || '').replace(/\s*\(.*\)\s*$/, '');
  function routeTip(x, r) {
    const nk = NTK[T.nt];
    return `<b>신설 노선 ${esc(rlab(x.cid))}</b><br>기점 ${esc(garageNm(r))}, 차량 ${x.n}대, 배차간격 ${num(x.hw[nk])}분(${NTL[T.nt]})<br>`
      + `${x.board ? `승차 ${num(x.board[nk])}명/밤, ` : ''}추가 운행비용 ${man(x.cost.mid)}만 원/밤`;
  }
  function drawMap(fit) {
    G.clearLayers(); GF.clearLayers();
    if (T.showN) drawRoutes(); else lyr.nroute.clearLayers();
    const B = PD.r2.budgets[T.b], R = PD.r2.routes, dim = T.f6;
    const bounds = L.latLngBounds([]);
    B.routes.forEach((x, i) => {
      const r = R[x.cid], col = rcol(x.cid), on = T.sel === x.cid, fade = dim || (T.sel && !on);   // 고른 노선 밖은 흐리게
      if (!r.path.length) return;
      if (on) L.polyline(r.path, { pane: 'lines', color: '#fff', weight: 9, opacity: 0.9, interactive: false }).addTo(G);
      const ln = L.polyline(r.path, { pane: 'lines', color: col, weight: on ? 6 : 4, opacity: fade ? 0.3 : 0.95 })
        .bindTooltip(routeTip(x, r), { sticky: true, className: 'lbltip' }).on('click', () => pickRoute(x.cid)).addTo(G);
      bounds.extend(ln.getBounds());
      if (!fade) {
        for (const s of r.stops) L.circleMarker([s[0], s[1]], { pane: 'lines', radius: on ? 3 : 2, color: col, weight: 1, fillColor: '#ffffff', fillOpacity: 1 }).bindTooltip(`${esc(s[2])}<br><small>신설 노선 ${esc(rlab(x.cid))} 정류소</small>`, { className: 'lbltip' }).addTo(G);
        if (r.stops.length) L.circleMarker([r.stops[0][0], r.stops[0][1]], { pane: 'lines', radius: 5, color: '#ffffff', weight: 2, fillColor: col, fillOpacity: 1 })
          .bindTooltip(`<b>기점</b> ${esc(garageNm(r))}<br><small>신설 노선 ${esc(rlab(x.cid))}</small>`, { className: 'lbltip' }).addTo(G);
      }
    });
    hubMk = [];
    if (T.hub && !dim) {
      const wm = (v) => (v > 0 ? `${num(v, 1)}분` : '–');   // 표와 같은 표시
      hubIdx(PD.compare[T.nt].hold.hubs).groups.forEach((g, k) => {
        hubMk[k] = L.circleMarker([g.y, g.x], { pane: 'lines', radius: 6, color: '#192d60', weight: 2, fillColor: '#ffd34e', fillOpacity: 1 })
          .bindTooltip(`<b>거점 대기, ${esc(g.lab || g.nm)}</b><br>`
            + g.hs.map((h) => `${esc(h.rt)}${h.dir ? ` ${esc(h.dir)} 방향` : ''}: 23~01시대 ${wm(h.w1)}, 02~05시대 ${wm(h.w2)}`).join('<br>'), { className: 'lbltip', direction: 'top', offset: [0, -6] }).addTo(G);
      });
    }
    if (T.f6) drawF6();
    legend();
    const want = fit || (T.fitted !== T.b + (T.f6 ? 'f' : '') ? (T.f6 ? 'f6' : 'r2') : '');
    if (want === 'r2' && bounds.isValid()) fitTo(bounds);
    if (want === 'f6') { const fb = L.latLngBounds([]); GF.eachLayer((l) => { if (l.getBounds) fb.extend(l.getBounds()); }); if (fb.isValid()) fitTo(fb); }
    if (want) T.fitted = T.b + (T.f6 ? 'f' : '');
  }
  // 오른쪽 위 반딧불이 창(firefly.js #ffbox)에 가리지 않게 오른쪽을 비워 맞춤
  function fitTo(b) {
    const el = map.getContainer(), sz = map.getSize(), w = sz.x;
    const fb = document.getElementById('ffbox');
    const right = fb && fb.offsetParent !== null ? Math.min(fb.getBoundingClientRect().width + 16, w * 0.45) : 30;
    const lowMap = sz.y < 400, m = lowMap ? 4 : 12;   // 휴대폰: 여백을 줄여 노선 전체가 들어오게(최소 확대 안에서)
    const box = (s, k) => { const e = el.querySelector(s); return e ? Math.ceil(e.getBoundingClientRect()[k]) : 0; };
    // 왼쪽 위 확대 단추, 아래 범례와 출처 줄에 노선이 가리지 않게 그만큼 비움
    const left = box('.leaflet-top.leaflet-left', 'width') + m;
    const bottom = Math.min(Math.max(box('.leaflet-bottom.leaflet-left', 'height'), box('.leaflet-bottom.leaflet-right', 'height')) + m, sz.y * 0.45);
    map.fitBounds(b, { paddingTopLeft: [left, lowMap ? 14 : 30], paddingBottomRight: [lowMap ? 8 : right, bottom], animate: false });
  }
  function drawF6() {
    const F = PD.f6;
    L.polyline(F.ff_line, { pane: 'lines', color: FFC, weight: 3, opacity: 0.8, dashArray: '2 6', interactive: false }).addTo(GF);
    for (const r of F.routes) {
      if (!r.path.length) continue;
      L.polyline(r.path, { pane: 'lines', color: r.linked ? LKC : NLC, weight: 4, opacity: 0.95, dashArray: '10 6' })
        .bindTooltip(`<b>${esc(rname(r))}</b>, ${r.n}대<br>${r.linked ? '반딧불이 연계' : '연계 없음'}, 한 바퀴 ${num(r.cycle)}분, 정류소 ${r.n_stops}곳`,
          { sticky: true, className: 'lbltip' }).addTo(GF);
      for (const x of r.xfer) {
        L.circleMarker([x.fy, x.fx], { pane: 'lines', radius: 8, color: '#192d60', weight: 3, fill: false })
          .bindTooltip(`<b>환승 지점</b><br>반딧불이 '${esc(x.ff)}' ↔ ${esc(rname(r))} '${esc(x.st)}' ${num(x.m)}m`, { className: 'lbltip' }).addTo(GF);
      }
    }
    if (!map.hasLayer(GF)) GF.addTo(map);
  }
  function legend() {
    const B = PD.r2.budgets[T.b], R = PD.r2.routes;
    const rs = byBoard(B, NTK[T.nt]), narrow = true;   // 노선 이름과 대수는 왼쪽 목록에만(휴대폰에서 범례가 지도를 덮지 않게)
    let h = `<b>신설 노선안 +${T.b}대</b><br>` + (narrow ? '<small>색 = 노선(목록)</small>'
      : rs.map((x) => `<span class="sw" style="background:${rcol(x.cid)}"></span>${esc(rlab(x.cid))} ${x.n}대`).join('<br>'));
    const c0 = T.sel ? rcol(T.sel) : '#596a80';   // 고른 노선 색, 없으면 회색. 지도처럼 노선 색(정류소 = 흰 점에 노선 색 테, 기점 = 노선 색 원에 흰 테)
    if (!T.f6) h += `<br><span class="sw" style="background:#fff;height:7px;width:7px;border-radius:50%;box-shadow:0 0 0 1.5px ${c0}"></span>정류소`
      + (narrow ? ' &nbsp; ' : '<br>') + `<span class="sw" style="background:${c0};height:9px;width:9px;border-radius:50%;box-shadow:0 0 0 2px #fff,0 0 0 3px #8a97a8"></span>기점`;
    if (T.hub && !T.f6) h += '<br><span class="sw" style="background:#ffd34e;height:9px;width:9px;border-radius:50%;box-shadow:0 0 0 2px #192d60"></span>거점 대기';
    if (T.showN) h += '<br><span class="sw" style="background:#3169b6"></span>현행 노선';
    if (T.f6) h += `<div style="margin-top:4px"><b>반딧불이 연계안</b><br><span class="sw" style="background:${LKC}"></span>연계 노선<br>`
      + `<span class="sw" style="background:${NLC}"></span>미연계 노선<br><span class="sw" style="background:${FFC}"></span>반딧불이01<br>◯ 환승 지점</div>`;
    setLegend(h);
  }
  function pickRoute(cid) {
    T.sel = T.sel === cid ? null : cid;
    if (T.hubSel != null) {   // 노선을 고르면 거점 선택은 풂(지도가 노선으로 가므로)
      T.hubSel = null;
      document.querySelectorAll('#plhold tbody tr[data-g]').forEach((t) => { t.classList.remove('sel'); const bt = t.querySelector('.pm-rb'); if (bt) bt.setAttribute('aria-pressed', 'false'); });
    }
    const r = PD.r2.routes[cid];
    document.querySelectorAll('#plr2 li').forEach((li) => { li.classList.toggle('sel', li.dataset.c === T.sel); li.setAttribute('aria-pressed', String(li.dataset.c === T.sel)); });   // 키보드와 화면 낭독기용 눌림 상태
    if (!T.sel) T.fitted = '';   // 풀면 신설 노선 전체 보기로
    drawMap();
    if (T.sel && r && r.path.length) fitTo(L.latLngBounds(r.path));
  }
  function pickF6(cid) {
    if (!T.f6) { T.f6 = true; const cb = q('#plF6'); if (cb) cb.checked = true; drawMap(); }
    const r = PD.f6.routes.find((x) => x.cid === cid);
    if (r && r.path.length) fitTo(L.latLngBounds(r.path));
  }
})(typeof window !== 'undefined' ? window : globalThis);
