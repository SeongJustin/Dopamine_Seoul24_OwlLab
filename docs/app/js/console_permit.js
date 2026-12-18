// 올빼미랩 콘솔, '사업계획 변경' 탭: 추천 시간표(증차 없음)와 신설 노선(R2)이 사업계획 변경 '신고'로 될지
// '인가'가 필요할지 가늠하는 참고 표. 법령 판단이 아니라 추정이며 서울시 버스정책과 확인이 필요.
// 자료: data/console_permit.json (scripts/app/build_console_permit.py: 판단 규칙, 시간대 기준 셋, 출처는 그 파일 머리 주석).
// console.js 뒤에 불러야 함(map, S, C, ll, setLegend, legend, onAct, esc, fmt를 씀).
// 탭은 console.js render()의 덧붙인 탭 갈고리(window.CONSOLE_EXT.permit = { show, hide })로 그림.
'use strict';
(function (root) {
  if (typeof map === 'undefined' || typeof L === 'undefined') return;
  const TAB = 'permit';
  const G = L.layerGroup();
  const T = { plan: 'final', nt: 'wd', basis: 'hour', b: null, sel: null };
  const NTK = { wd: '평일', he: '휴일전날' };
  // 법률 검토: 시간대별 운행횟수는 같고 출발 시각만 옮긴 노선은 신고 목록(제33조 ①2 나목 및 아목)에 근거가 없어
  // '확인 필요'(인가 사업계획의 기재 방식에 따름)로 화면에서만 나눔. 자료(console_permit.json)의 flag는 그대로 'report'
  const FL = { approve: ['인가 대상 가능성', '#be324a'], check: ['신고 또는 인가', '#6f4bc4'], report: ['신고 대상 추정', '#cf7008'], none: ['현행과 같음', '#8999af'] };
  const dflag = (r, k) => (r.flag[k] === 'report' && (!(r.max[k] > 0) || r.moved > 0) ? 'check' : r.flag[k]);   // 출발 시각을 옮긴 운행이 있으면 증감 30% 이내여도 확인
  const R2C = FL.approve[1];   // 신설 노선도 판단 색(인가 대상 가능성)을 따름. 보라는 '신고 또는 인가'
  // 화면의 검토 조항은 법률 검토에서 원문을 확인한 목만(제33조①2 마목 및 아목, 제12조③1 아목).
  // 자료 P.law의 '가목'은 어느 규칙에 쓰였는지 확인되지 않아 화면에서 뺌(자료는 그대로)
  const BASIS = [['hour', '1시간 단위'], ['term', '기점별'], ['night', '하루 단위']];   // 기본은 1시간 단위
  const q = (s) => document.querySelector(s);
  let P = null, loading = null, R2 = null, r2loading = null, myLegend = null, LB = null, fitB = '', view0 = null;

  // ---------------- 탭 갈고리 ----------------
  const ext = (root.CONSOLE_EXT = root.CONSOLE_EXT || {});
  ext[TAB] = { show, hide };
  const sec = document.getElementById('tab-' + TAB);
  if (sec && root.MutationObserver) new MutationObserver(() => { if (sec.hidden) hide(); }).observe(sec, { attributes: true, attributeFilter: ['hidden'] });

  function hide() {
    G.clearLayers(); fitB = ''; view0 = null;   // 탭을 떠날 때 지도 보기 되돌림은 console.js가 함
    if (map.hasLayer(G)) map.removeLayer(G);
    if (myLegend && legend === myLegend) { map.removeControl(legend); legend = null; }
    myLegend = null;
  }
  async function show() {
    const box = q('#permitBody');
    if (!box) return;
    if (!P) {
      box.innerHTML = '<p class="note">불러오는 중…</p>';
      try {
        P = await (loading || (loading = fetch('data/console_permit.json', { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })));
      } catch (e) { loading = null; P = null; box.innerHTML = `<p class="note err">자료를 불러오지 못했습니다: ${esc(e)}</p>`; return; }
      if (T.b == null) T.b = P.r2.default || Object.keys(P.r2.budgets)[0];
      if (S.tab !== TAB) return;
    }
    if (S.nt && S.nt !== T.nt) T.nt = S.nt;   // 다른 탭에서 고른 운행일을 따름
    if (!map.hasLayer(G)) G.addTo(map);
    ruleBox(); panel(); drawMap();
  }
  // 새 노선 지도(길)는 노선 추가안 자료에 있음. R2를 고를 때만 받음
  function needR2() {
    if (R2 || r2loading) return;
    r2loading = fetch('data/console_plans.json', { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then((j) => { R2 = (j.r2 && j.r2.routes) || {}; if (S.tab === TAB && T.plan === 'r2') { panel(); drawMap(); } })
      .catch(() => { r2loading = null; });
  }

  // ---------------- 글 ----------------
  const hh = (h) => `${String((h + 24) % 24).padStart(2, '0')}시`;
  const hm = (m) => { if (m == null) return '없음'; const t = Math.round((m + 1440) % 1440); return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`; };
  const pctS = (b, f) => {
    if (b === f) return '0%';
    if (!b) return '신설';
    const r = (f - b) / b * 100;
    return `${r > 0 ? '+' : '−'}${fmt(Math.abs(r))}%`;
  };
  const over = (b, f) => (!b ? f > 0 : Math.abs(f - b) / b > P.limit + 1e-9);
  const flagTag = (k, extra = '') => `<span class="pm-flag ${k}">${FL[k][0]}${extra}</span>`;
  const limTxt = () => `${fmt(P.limit * 100)}%`;
  const rshort = (nm) => String(nm || '').split(' ↔ ').map((s) => s.replace(/^\S+구 /, '')).join(' ↔ ');   // 개선안 비교 탭과 같은 짧은 노선명
  // 이름이 같은 다른 경로(투입 차량별)는 '(경로 n)': 개선안 비교 탭과 같은 규칙(+10, +20, +40 순서로 처음 나온 차례)
  function rlab(cid) {
    if (!LB) {
      LB = {}; const byName = {};
      for (const b of ['10', '20', '40']) for (const x of ((P.r2.budgets[b] || {}).routes || [])) { const n = rshort(x.name); byName[n] = byName[n] || []; if (!byName[n].includes(x.cid)) byName[n].push(x.cid); }
      for (const n in byName) byName[n].forEach((c, i) => { LB[c] = byName[n].length > 1 ? `${n}(경로 ${i + 1})` : n; });
    }
    return LB[cid] || cid;
  }
  const garageNm = (r) => String((r && r.garage) || '').replace(/\s*\(.*\)\s*$/, '');
  const r2info = (cid) => { const r = R2 && R2[cid]; return r ? `기점 ${garageNm(r)}, 정류소 ${r.n_stops}곳` : ''; };   // 왕복 시간은 뺌(배차간격은 회차와 휴식 포함이라 왕복 ÷ 대수와 안 맞음)
  function seg(id, label, opts, val, key) {
    return `<div class="row"><span class="lbl">${label}</span><div class="seg" id="${id}" role="group" aria-label="${label}">`
      + opts.map(([v, t]) => `<button type="button" data-${key}="${v}" aria-pressed="${String(v === val)}">${t}</button>`).join('') + '</div></div>';
  }
  function bindSeg(id, key, set) {
    // 접근성: 패널을 다시 그려도 누른 단추에 초점을 돌려 둠(키보드, 화면 낭독기)
    document.querySelectorAll(`#${id} button`).forEach((b) => b.addEventListener('click', () => {
      const v = b.dataset[key]; set(v); if (id !== 'pmBasis') T.sel = null; panel(); if (T.sel) mark(); drawMap();
      const nb = q(`#${id} button[data-${key}="${v}"]`); if (nb) nb.focus();
    }));
  }
  const kpis = (items, cls = '') => `<div class="kpis${cls ? ' ' + cls : ''}">${items.map(([v, k, c]) => `<div class="kpi"><div class="v${c ? ' ' + c : ''}">${v}</div><div class="k">${k}</div></div>`).join('')}</div>`;

  function ruleBox() {
    const el = q('#permitRule');
    if (!el || el.dataset.done) return;
    el.dataset.done = '1';
    const phv = P && P.r2 && (Object.values(P.r2.budgets)[0] || {}).per_veh_h;
    const anyRep = !!P && Object.values(P.nt).some((N) => N.routes.some((r) => BASIS.some(([b]) => dflag(r, b) === 'report')));
    // 판정 규칙만(아목 원문, 현행 시간표 만든 법, 검토하지 않은 유형은 사용설명서)
    // 법률 검토: 출발 시각만 조정 → 확인 필요, 마목(연간 10%) 반영, 시간대 칸은 조문에 없는 계산 가정
    el.innerHTML = `<p>규칙을 일률 적용한 참고 추정이며 법률 해석이 아닙니다. 현행 = 버스 위치 기록으로 재구성한 시간표(인가 시간표 아님).</p>
      <ul class="pm-rule">
        <li>한 시간대 ${limTxt()} 초과(계산 가정), 시간대 신설, 노선 신설, 연간 10% 초과 증감 → ${flagTag('approve')} (여객자동차 운수사업법 시행규칙 제33조 제1항 제2호 마목 및 아목)</li>
        <li>시각 조정(첫차, 막차 포함) → ${flagTag('check')} (시행규칙 제12조 제3항 제1호 아목)</li>
        ${anyRep ? `<li>증감 모두 ${limTxt()} 이내, 출발 시각 그대로 → ${flagTag('report')} (시행규칙 제33조 제1항 제2호 아목)</li>` : ''}
        <li>운행횟수와 출발 시각 모두 같음 → ${flagTag('none')}</li>
      </ul>
      <p>집계 단위(계산 가정): 1시간 단위 = 두 기점 출발을 합쳐 1시간마다, 기점별 = 기점마다 1시간마다, 하루 단위 = 하룻밤 전체를 한 칸으로(참고). 운행횟수 = 기점 출발 합. 시각 조정 = 출발 시각이 바뀐 운행 수(회). 최대 증감 = 칸 중 증감률이 가장 큰 칸(작은 글씨 = 그 칸의 시각, 현행 → 안). 노선을 누르면 칸별(빨강 = ${limTxt()} 초과). 첫차, 막차 = 기점 중 가장 이른 출발, 가장 늦은 출발.</p>
      ${phv ? `<p>신설 노선 운행횟수(추정) = 운행 시간(현행 N버스 차량 평균 ${fmt(phv, 2)}시간) × 60 ÷ 배차간격 × 2. 투입 차량마다 노선 묶음을 따로 고름. (경로 n) = 같은 두 동, 다른 길.</p>` : ''}`;
  }

  // ---------------- 조작판 ----------------
  function panel() {
    const box = q('#permitBody');
    // 분류 규칙은 위 '적용 기준'에 있으므로 여기서 되풀이하지 않음
    let h = seg('pmPlan', '개선안', [['final', '추천 시간표'], ['r2', '신설 노선안']], T.plan, 'v')
      + seg('pmNt', '운행일', [['wd', '평일 밤'], ['he', '휴일 전날 밤']], T.nt, 'v');
    if (T.plan === 'final') h += seg('pmBasis', '집계 단위', BASIS, T.basis, 'v') + finalHtml();
    else h += seg('pmB', '투입 차량', Object.keys(P.r2.budgets).map((k) => [k, `+${k}대`]), T.b, 'v') + r2Html();
    box.innerHTML = h;
    bindSeg('pmPlan', 'v', (v) => { T.plan = v; });
    bindSeg('pmNt', 'v', (v) => { T.nt = v; S.nt = v; });
    if (T.plan === 'final') bindSeg('pmBasis', 'v', (v) => { T.basis = v; });
    else bindSeg('pmB', 'v', (v) => { T.b = v; });
    // 접근성: 줄은 마우스로 누르고, 키보드와 화면 낭독기는 노선 칸 단추(Enter, Space가 click으로 올라옴)
    box.querySelectorAll('tbody tr[data-r]').forEach((tr) => tr.addEventListener('click', () => { T.sel = T.sel === tr.dataset.r ? null : tr.dataset.r; mark(); drawMap(); fitSel(); }));
    mark();
    if (T.plan === 'r2') needR2();
  }
  function mark() {
    q('#permitBody').querySelectorAll('tbody tr[data-r]').forEach((tr) => {
      const on = tr.dataset.r === T.sel;
      tr.classList.toggle('on', on);
      const rb = tr.querySelector('.pm-rb'); if (rb) rb.setAttribute('aria-pressed', String(on));
      const nx = tr.nextElementSibling; if (nx && nx.classList.contains('sub')) nx.classList.toggle('on', on);
    });
  }
  // 한 노선의 시간대 칸들(현행 → 안, 변화율). 기준이 밤 전체면 하룻밤 한 칸
  function cells(r) {
    const one = (rows) => rows.map(([h, b, f]) => `<span class="${over(b, f) ? 'x' : b === f ? 'z' : ''}">${hh(h)} ${b}→${f}회${b === f ? '' : ` <b>${pctS(b, f)}</b>`}</span>`).join('');
    if (T.basis === 'night') return `<div class="hrs"><span class="${over(r.daily[0], r.daily[1]) ? 'x' : 'z'}">하루 ${r.daily[0]}→${r.daily[1]}회 <b>${pctS(r.daily[0], r.daily[1])}</b></span></div>`;
    if (T.basis === 'term') return r.terms.map((t) => `<div class="hrs"><span class="tn">${esc(t.nm)} 출발</span>${one(t.hours)}</div>`).join('');
    return `<div class="hrs">${one(r.hours)}</div>`;
  }
  function finalHtml() {
    const N = P.nt[T.nt], rows = N.routes, k = T.basis;
    const cnt = (f) => rows.filter((r) => dflag(r, k) === f).length;
    const add = (P.veh.final_add || {})[T.nt];
    const vehTxt = add == null ? '자료 없음' : add > 0.05 ? `+${fmt(add, 1)}대` : '증차 없음';
    const order = { approve: 0, check: 1, report: 2, none: 3 };
    const sorted = rows.slice().sort((a, b) => order[dflag(a, k)] - order[dflag(b, k)] || b.max[k] - a.max[k] || a.id.localeCompare(b.id, 'en', { numeric: true }));
    const bands = (r) => (k === 'night' ? [[0, r.daily[0], r.daily[1]]] : k === 'term' ? r.terms.flatMap((t) => t.hours.map((x) => [x[0], x[1], x[2], t.nm])) : r.hours);
    const tshort = (s) => String(s).split(/[.,·]/)[0].replace(/(광역)?환승센터.*$|공영차고지$|운수종점$/, '').slice(0, 8);
    const topB = (r) => bands(r).filter(([, b, f]) => b > 0 && b !== f).sort((x, y) => Math.abs(y[2] - y[1]) / y[1] - Math.abs(x[2] - x[1]) / x[1])[0];
    const big = (r) => { if (r.born[k]) return '시간대 신설'; const t = topB(r); if (!t && !r.max[k]) return '–'; return `${t ? (t[2] > t[1] ? '+' : '−') : ''}${fmt(r.max[k] * 100)}%${t && t[3] ? `<small class="nw">${esc(tshort(t[3]))}</small>` : ''}${t ? `<small class="nw">${k === 'night' ? '' : hh(t[0]) + ' '}${t[1]}→${t[2]}회</small>` : ''}`; };   // 0%는 '–'. 1회만 옮겨도 50~100%
    const why = (r) => {
      const f = dflag(r, k);
      if (r.daily[0] !== r.daily[1]) return '1일 운행횟수 변경';
      return '';   // 다른 시간대 기준이면 분류가 바뀌는 노선은 시간대 단추로 봄(사용설명서)
    };
    const span = (r) => {
      const [a, b] = r.span; if (!a || !b) return '';
      const s = [];
      if (hm(a[0]) !== hm(b[0])) s.push(`첫차 ${hm(a[0])} → ${hm(b[0])}`);
      if (hm(a[1]) !== hm(b[1])) s.push(`막차 ${hm(a[1])} → ${hm(b[1])}`);
      return s.join(', ');
    };
    // 분류 묶음 머리(색, 이름, 노선 수) 아래에 노선 줄
    let prev = null;
    const body = sorted.map((r) => {
      const f = dflag(r, k), sp = span(r), mv = sp;   // 시각 조정 횟수는 옆 칸에
      const grp = f === prev ? '' : `<tr class="pm-grp pm-${f}"><td colspan="3"><i class="pm-dot" style="background:${FL[f][1]}"></i>${FL[f][0]} <b>${cnt(f)}</b>노선</td></tr>`;
      prev = f;
      const w = why(r);
      return grp + `<tr data-r="${esc(r.id)}"><td><button type="button" class="pm-rb" aria-pressed="false" title="시간대별 운행횟수와 지도 강조">${esc(r.id)}</button></td><td>${r.moved || 0}</td><td>${big(r)}${w ? `<small>${esc(w)}</small>` : ''}</td></tr>`
        + `<tr class="sub fold" data-s="${esc(r.id)}"><td colspan="3">${cells(r)}${mv ? `<div class="mv">${mv}</div>` : ''}</td></tr>`;
    }).join('');
    return ''   // 표만(아래 줄로 이어짐)
      + `<table class="grid" id="pmTbl" aria-label="분류별 노선의 출발 시각 조정 횟수와 시간대 운행횟수 최대 증감률"><thead><tr><th>노선</th><th>시각 조정<br><small>회</small></th><th>최대 증감</th></tr></thead><tbody>${body}</tbody></table>`;
  }
  function r2Html() {
    const B = P.r2.budgets[T.b], nk = T.nt;
    const nmH = (s) => esc(s).replace(/\((경로 \d+)\)$/, '<span class="nw">($1)</span>');
    const body = B.routes.map((x) => { return `<tr data-r="${esc(x.cid)}"><td><button type="button" class="pm-rb" aria-pressed="false" title="${esc(x.name)}, 지도에 강조 표시">${nmH(rlab(x.cid))}</button></td><td>${x.n}대</td><td>${fmt(x.hw[nk], 1)}분</td>`
      + `<td>${fmt(Math.round(2 * x.pn[nk]))}</td></tr>`; }).join('');
    const grp = `<tr class="pm-grp pm-approve"><td colspan="4"><i class="pm-dot" style="background:${FL.approve[1]}"></i>${FL.approve[0]} <b>${B.routes.length}</b>노선</td></tr>`;   // 추천 시간표 표와 같은 분류 묶음 줄
    return ''   // 표만(아래 줄로 이어짐)
      + `<table class="grid" id="pmR2" aria-label="신설 노선별 차량, 배차간격, 추정 운행횟수"><thead><tr><th>신설 노선</th><th>차량</th><th>배차간격</th><th>운행횟수<br><small>약, 회/밤</small></th></tr></thead><tbody>${grp}${body}</tbody></table>`;
  }

  // ---------------- 지도 ----------------
  // 고른 노선 전체가 보이게(콘솔 최소 확대 11 안에서)
  // 지도 귀퉁이의 확대 단추, 범례, 출처 줄에 노선이 가리지 않게 그만큼 비움(개선안 비교 탭과 같은 방식)
  function pads(base, extra) {
    const el = map.getContainer(), sz = map.getSize(), m = sz.y < 400 ? 4 : 12;
    const box = (s, k) => { const e = el.querySelector(s); return e ? Math.ceil(e.getBoundingClientRect()[k]) : 0; };
    const bottom = Math.min(Math.max(box('.leaflet-bottom.leaflet-left', 'height'), box('.leaflet-bottom.leaflet-right', 'height')) + m, sz.y * 0.45);
    return Object.assign({ paddingTopLeft: [box('.leaflet-top.leaflet-left', 'width') + m, base], paddingBottomRight: [base, Math.max(base, bottom)], animate: false }, extra || {});
  }
  function fitSel() {
    if (!T.sel) return;
    let pts = null;
    if (T.plan === 'final') { const r = C.routes.find((x) => x.id === T.sel); if (r && r.shape) pts = r.shape.map(ll); }
    else { const rr = R2 && R2[T.sel]; if (rr && rr.path) pts = rr.path; }
    if (!pts || !pts.length) return;
    if (!view0) view0 = [map.getCenter(), map.getZoom()];
    map.fitBounds(L.latLngBounds(pts), pads(24, { maxZoom: 14 }));   // 범례 밑으로 노선이 숨지 않게
  }
  function drawMap() {
    G.clearLayers();
    if (S.tab !== TAB || !P) return;
    if (T.plan === 'final') {
      const k = T.basis, fl = Object.fromEntries(P.nt[T.nt].routes.map((r) => [r.id, dflag(r, k)]));
      const zs = { none: 0, report: 1, check: 2, approve: 3 };
      const rs = C.routes.filter((r) => r.shape && r.shape.length).sort((a, b) => (zs[fl[a.id]] || 0) - (zs[fl[b.id]] || 0));
      for (const r of rs) {
        const f = fl[r.id] || 'none', on = T.sel === r.id, dim = T.sel && !on;
        if (on) L.polyline(r.shape.map(ll), { pane: 'lines', color: '#fff', weight: 9, opacity: 0.9, interactive: false }).addTo(G);
        L.polyline(r.shape.map(ll), { pane: 'lines', color: FL[f][1], weight: on ? 6 : f === 'none' ? 2 : 3.5, opacity: dim ? 0.25 : 0.9 })
          .bindTooltip(`<b>${esc(r.id)}</b>, ${FL[f][0]}`, { sticky: true, className: 'lbltip' })
          .on('click', () => { T.sel = T.sel === r.id ? null : r.id; mark(); drawMap(); }).addTo(G);
      }
      setLegend(`<b>사업계획변경 (beta)</b>, ${esc(P.nt[T.nt].name)}<br><small>${esc(BASIS.find((b) => b[0] === k)[1])}</small>`
        + Object.keys(FL).filter((f) => Object.values(fl).includes(f)).map((f) => `<div><span class="sw" style="background:${FL[f][1]}"></span>${FL[f][0]}</div>`).join(''));
      // 휴대폰: 서울 기본 보기로는 노선 끝이 잘려 처음 한 번 14개 노선 전체에 맞춤
      if (!T.sel && !view0 && fitB !== 'final' && map.getSize().x < 560) {
        const bb = L.latLngBounds([]); rs.forEach((r) => r.shape.forEach((p) => bb.extend(ll(p))));
        if (bb.isValid()) { map.fitBounds(bb, pads(8)); fitB = 'final'; }
      }
    } else {
      for (const r of C.routes) if (r.shape && r.shape.length) L.polyline(r.shape.map(ll), { pane: 'lines', color: '#8999af', weight: 1.6, opacity: 0.55, interactive: false }).addTo(G);
      const B = P.r2.budgets[T.b];
      for (const x of B.routes) {
        const rr = R2 && R2[x.cid];
        if (!rr || !rr.path || !rr.path.length) continue;
        const on = T.sel === x.cid, dim = T.sel && !on;
        if (on) L.polyline(rr.path, { pane: 'lines', color: '#fff', weight: 9, opacity: 0.9, interactive: false }).addTo(G);
        L.polyline(rr.path, { pane: 'lines', color: R2C, weight: on ? 6 : 4, opacity: dim ? 0.3 : 0.95 })
          .bindTooltip(`<b>신설 노선 ${esc(rlab(x.cid))}</b><br>${esc(r2info(x.cid))}<br>차량 ${x.n}대, 인가 대상 가능성(노선 신설)`, { sticky: true, className: 'lbltip' })
          .on('click', () => { T.sel = T.sel === x.cid ? null : x.cid; mark(); drawMap(); }).addTo(G);
      }
      setLegend(`<b>사업계획변경 (beta)</b>, 신설 노선안 +${esc(T.b)}대<br><small>${esc(P.nt[T.nt].name)}</small>`
        + `<div><span class="sw" style="background:${R2C}"></span>신설 노선</div><div><span class="sw" style="background:#8999af"></span>현행 노선</div>`
        + (R2 ? '' : '<div><small>노선 경로를 불러오는 중…</small></div>'));
      if (R2 && fitB !== T.b) {
        const bb = L.latLngBounds([]);
        for (const x of B.routes) { const rr = R2[x.cid]; if (rr && rr.path) rr.path.forEach((p) => bb.extend(p)); }
        if (bb.isValid()) { if (!view0) view0 = [map.getCenter(), map.getZoom()]; map.fitBounds(bb, pads(24, { maxZoom: 13 })); fitB = T.b; }
      }
    }
    if (T.plan === 'final' && view0) { map.setView(view0[0], view0[1], { animate: false }); view0 = null; fitB = ''; }   // 추천 시간표로 돌아오면 앞 보기로
    myLegend = legend;
  }
})(typeof window !== 'undefined' ? window : globalThis);
