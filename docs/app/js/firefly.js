// 올빼미랩 콘솔: 반딧불이01(서울시 심야 반딧불이버스, 11/27 운행 시작) 층
// 자료: data/firefly.json. 지도에 노선, 정류소, 거점을 그림(개요 탭에서만, console.js ffSync). 실제 운행 시각, 거점별 N버스 갈아타기 대기,
// 출발 시각 맞추기 제안, 추천 시간표 결과를 담는 상자(#ffbox)는 만들기만 하고 화면에는 붙이지 않음.
// console.js의 map(Leaflet 지도)을 그대로 쓰므로 console.js 뒤에 불러야 함.
'use strict';
(function () {
  const COL = '#007d70';                              // 다른 선(분홍, 주황 동쌍, 파란 N노선)과 겹치지 않는 청록
  const e2 = (s) => readable(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const hn = (s) => String(s).replace(/\s*[,\u00b7]\s*/g, '/');   // 거점 이름 '고속터미널, 반포' → '고속터미널/반포'(쉼표면 두 거점처럼 읽힘. 가운뎃점은 readable이 쉼표로 바꿈)
  const pct = (v) => (v == null ? '없음' : `${Math.round(v * 100)}%`);
  const num = (v) => (v == null ? '없음' : Number(v).toFixed(1));
  if (typeof map === 'undefined' || typeof L === 'undefined') return;
  fetch('data/firefly.json').then((r) => (r.ok ? r.json() : null)).then((F) => { if (F) build(F); }).catch(() => {});

  function build(F) {
    map.createPane('ff'); map.getPane('ff').style.zIndex = 430;
    const g = L.layerGroup();
    // 끊은 선: 초록 계열의 다른 선(운행 늘림, 새 노선, 요청 출발)과 겹쳐도 가려 보이게(범례 한 줄은 console.js setLegend가 붙임)
    // 선 모양: 도로를 따라 이은 F.line(만들기/road_geom.py), 없으면 정류소끼리 직선
    L.polyline(F.line && F.line.length > 1 ? F.line : F.stops.map((s) => [s.y, s.x]), { pane: 'ff', color: COL, weight: 4, opacity: 0.9, dashArray: '10 5' }).bindTooltip('반딧불이01', { sticky: true, className: 'lbltip' }).addTo(g);
    F.stops.forEach((s) => L.circleMarker([s.y, s.x], { pane: 'ff', radius: 2.5, color: COL, weight: 1, fillOpacity: 0.9 })
      .bindTooltip(`${e2(s.nm)}${s.t ? ', ' + e2(String(s.t).replace(/^출발 뒤 0분$/, '강남역 출발').replace(/^출발 뒤/, '강남역 출발 후')) : ''}`).addTo(g));
    const hubMarks = F.hubs.map((h) => L.circleMarker([h.y, h.x], { pane: 'ff', radius: 7, color: '#fff', weight: 2, fillColor: COL, fillOpacity: 1 }));   // 환승 거점 점. 오른쪽 위 상자는 화면에 붙이지 않음: N버스 노선과 같게 선과 정류소만 보임
    // 상자와 선은 개요 탭에서만(다른 탭 지도를 가리지 않게). 숨기기 단추는 두지 않음
    let nt = 'wd', on = true, fold = true;
    g.addTo(map);
    const legSync = () => {
      // 이 자료보다 먼저 그려진 범례에는 줄이 없으므로 붙임(FF_LEG는 console.js)
      const lg = document.querySelector('#map .legend');
      if (lg && !lg.querySelector('.ffleg') && typeof FF_LEG === 'string') lg.insertAdjacentHTML('beforeend', FF_LEG);
      document.querySelectorAll('.legend .ffleg').forEach((el) => { el.hidden = !on; });
    };
    legSync();

    const box = document.createElement('div');
    box.id = 'ffbox';
    box.setAttribute('role', 'region');
    box.setAttribute('aria-label', '반딧불이01 환승 연계');
    box.style.cssText = 'position:absolute;top:10px;right:10px;z-index:1100;width:330px;max-height:80vh;overflow:auto;background:rgba(14,18,36,.95);'
      + 'color:#e8e8f0;border:1px solid #3a3f63;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;box-shadow:0 2px 10px rgba(0,0,0,.45)';
    const TOUCH = window.matchMedia('(pointer:coarse)').matches;
    L.DomEvent.disableClickPropagation(box);
    L.DomEvent.disableScrollPropagation(box);
    window.OLB_FF = { shown: () => on, tab(v) { if (v === on) return; on = v; box.hidden = !v; if (v) g.addTo(map); else map.removeLayer(g); legSync(); } };

    function hubTip() {
      const N = F.nights[nt]; if (!N) return;
      F.hubs.forEach((h, i) => {
        const v = N.hubs[h.name];
        hubMarks[i].bindTooltip(v ? `<b>${e2(hn(h.name))}</b><br>환승 N버스 ${e2(v.routes.join(', '))}<br>환승 대기 평균 ${num(v.wait)}분, 10분 이내 ${pct(v.p10)}`
          : `<b>${e2(hn(h.name))}</b>`, TOUCH ? { direction: 'top', offset: [0, -8] } : {});   // 손가락 화면: 위로 열어 범례와 출처 줄에 가리지 않게
      });
    }

    function render() {
      const N = F.nights[nt] || {};
      const A = F.actual;
      const ov = N.overall || {};
      const rows = Object.entries(N.hubs || {}).map(([k, v]) => `<tr><td>${e2(hn(k))}</td><td style="text-align:right">${v.routes.length}</td>`
        + `<td style="text-align:right">${num(v.wait)}</td><td style="text-align:right">${pct(v.p10)}</td></tr>`).join('');
      // '목표 우선' 안의 차량 수(차 +44~46대, 운행 +194~204시간/밤)는 firefly.json에 없어 이름에 붙여 씀
      // '공동 탐색(…)' 여러 시작안은 한 줄로: 보이는 값이 같으면 그 값, 다르면 가장 작은~가장 큰 값
      const rng = (xs, f) => { const a = [...new Set(xs.map(f))]; return a.length === 1 ? a[0] : `${f(Math.min(...xs))}~${f(Math.max(...xs))}`; };
      const ent = [];
      for (const [k, v] of Object.entries(ov)) {
        if (/^공동 탐색/.test(k)) { const j = ent.find((e) => e.k === '추천 시간표'); if (j) j.vs.push(v); else ent.push({ k: '추천 시간표', vs: [v] }); }
        else ent.push({ k, vs: [v] });
      }
      const ORD = ['현행', '시간표만', '추천 시간표', '목표 우선'];   // 개선안 비교 표와 같은 순서
      ent.sort((a, b) => (ORD.indexOf(a.k) + 1 || 99) - (ORD.indexOf(b.k) + 1 || 99));
      const scen = ent.map(({ k, vs }) => `<tr><td>${e2(k === '목표 우선' ? '증차 최대안(약 45대)' : k === '시간표만' ? '시간표만 조정' : k)}</td><td style="text-align:right">${rng(vs.map((v) => v.mean), num)}</td>`
        + `<td style="text-align:right">${rng(vs.map((v) => v.p10), pct)}</td><td style="text-align:right">${rng(vs.map((v) => v.p20), pct)}</td></tr>`).join('');
      const dp = N.dep;
      const depTxt = dp ? '<table style="width:100%;border-collapse:collapse;margin-top:2px"><tr style="color:#18263e"><td>구분</td><td style="text-align:right">환승 대기(분, N버스 승객 가중)</td></tr>'
        + ['기준', '안A', '안B'].filter((p) => dp[p]).map((p) => `<tr><td>${p === '기준' ? '현행' : p === '안A' ? '첫차, 막차 유지' : '첫차, 막차 ±10분'}</td><td style="text-align:right">${num(dp[p].mean)}</td></tr>`
        + (p === '기준' && A ? '' : `<tr><td colspan="2" style="color:#18263e;padding-bottom:4px">${e2(dp[p].deps.join(', '))}</td></tr>`)).join('') + '</table>' : '<div>산정 결과 없음</div>';   // 표로 보여 주고, 위 표(단순 평균)와 이름을 나눔
      // 밤 고르기는 두 칸 단추(콘솔의 '평일 밤', '휴일 전날 밤'과 같음): 누를 때 이름이 바뀌는 단추는 상태인지 동작인지 헷갈림. 펼친 뒤에만 보임
      // 두 표의 '현행' 값이 다른 까닭: 위 표는 환승 승객 단순 평균(firefly_xfer), 아래 출발 시각 조정은 N노선 승객 수 가중, 막차 뒤 40분으로 계산(firefly_dep)
      const ntSeg = `<div class="ffnt" role="group" aria-label="운행일">${[['wd', '평일 밤'], ['he', '휴일 전날 밤']].map(([k, t]) => `<button type="button" data-nt="${k}" aria-pressed="${nt === k}">${t}</button>`).join('')}</div>`;
      box.innerHTML = `<div class="ffhd" style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px">
          <span><b style="color:${COL}">반딧불이01</b><br><small style="color:#18263e;font-size:12px">심야 순환버스</small></span>
          <button id="fffold" type="button" style="font-size:12px;white-space:nowrap" aria-expanded="${!fold}">${fold ? '펼치기' : '접기'}</button></div>
        <div id="ffbody" style="display:${fold ? 'none' : 'block'}">
        ${ntSeg}
        <div style="color:#18263e">정류소 ${F.stops.length}곳${A && A.round ? `, 순환 1회 ${Number(A.round)}분` : ''}</div>
        ${A ? `<details class="ffx"><summary><b>강남역 출발</b> ${A.deps.length}회/밤</summary><div>${e2(A.deps.join(', '))}</div></details>` : ''}
        <div style="margin-top:6px"><b>반딧불이 → N버스 환승 대기</b></div>
        <table style="width:100%;border-collapse:collapse;margin-top:2px"><tr style="color:#18263e"><td>구분</td><td style="text-align:right">평균(분)</td>`
        + `<td style="text-align:right">10분 이내</td><td style="text-align:right">20분 초과</td></tr>${scen}</table>
        <details class="ffhub" style="margin-top:6px"><summary><b>환승 지점별</b>(현행)</summary>
        <table style="width:100%;border-collapse:collapse;margin-top:2px"><tr style="color:#18263e"><td>환승 지점</td><td style="text-align:right">노선 수(개)</td>`
        + `<td style="text-align:right">평균(분)</td><td style="text-align:right">10분 이내</td></tr>${rows}</table></details>
        <details class="ffx" style="margin-top:6px"><summary><b>반딧불이 출발 조정</b></summary>${depTxt}</details></div>`;   // 출발 시각 목록은 접어 둠
      box.querySelectorAll('.ffnt button').forEach((b) => { b.onclick = () => { if (nt === b.dataset.nt) return; nt = b.dataset.nt; hubTip(); render(); const nb = box.querySelector(`.ffnt button[data-nt="${nt}"]`); if (nb) nb.focus(); }; });
      // 다시 그린 뒤 초점을 같은 단추로(키보드나 화면 낭독기에서 초점이 문서 처음으로 떨어지지 않게)
      box.querySelector('#fffold').onclick = (e) => { const kb = document.activeElement === e.currentTarget; fold = !fold; render(); if (kb) box.querySelector('#fffold').focus({ preventScroll: true }); if (!fold && box.classList.contains('inpanel')) box.scrollIntoView({ block: 'start', behavior: 'smooth' }); };   // 패널 안(휴대폰)에서 펼치면 상자 머리로
      hubTip();
    }
    render();
    window.OLB_FF.tab(typeof S === 'undefined' || S.tab === 'home');
  }
})();
