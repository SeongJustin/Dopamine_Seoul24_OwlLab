// 올빼미랩 콘솔: 처음 화면(탭 'home': 어디부터 볼지 카드 셋, 탭 한눈에)과 화면 안내(처음 들어오면 한 번, 머리의 '안내 다시 보기'로 다시).
// 숫자는 모두 자료에서 읽음: data/console.json(headline), data/console_plans.json(compare), data/console_xfer_sd.json, data/share_bridge.json, data/console_permit.json.
// 안내를 끝내거나 건너뛰면 localStorage 'olb_console_tour'에 적어 다음부터 저절로 뜨지 않음. 바깥 라이브러리 없음.
// console.js 뒤에 불러야 함(map, S, C, setLegend, legend, drawRoutes, esc, fmt를 씀).
'use strict';
(function (root) {
  if (typeof map === 'undefined' || typeof L === 'undefined') return;
  const q = (s) => document.querySelector(s);
  const KEY = 'olb_console_tour';
  const get = (u) => fetch(u, { cache: 'no-store' }).then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  let myLegend = null, PL = null, SB = null, PM = null, XS = null, asked = false;

  // ---------------- 처음 화면 ----------------
  const ext = (root.CONSOLE_EXT = root.CONSOLE_EXT || {});
  ext.home = { show, hide };
  function hide() {
    if (myLegend && legend === myLegend) { map.removeControl(legend); legend = null; }
    myLegend = null;
  }
  function show() {
    drawRoutes();
    setLegend('<div><span class="sw" style="background:#3169b6"></span>N버스 노선</div><div><span class="sw" style="background:#8999af;height:1px"></span>행정동 경계</div>');
    myLegend = legend;
    flow(); cards();
    if (!asked) {
      asked = true;
      get('data/console_plans.json').then((j) => { PL = j; cards(); }, () => { PL = { err: 1 }; cards(); });
      get('data/console_xfer_sd.json').then((j) => { XS = j; cards(); }, () => { XS = { err: 1 }; cards(); });   // 환승 대기 평균, 표준편차
      get('data/share_bridge.json').then((j) => { SB = j; cards(); }, () => { SB = { err: 1 }; cards(); });
      get('data/console_permit.json').then((j) => { PM = j; cards(); }, () => { PM = { err: 1 }; cards(); });
    }
  }
  const pct = (v, d = 1) => (v == null || !isFinite(v) ? '없음' : `${fmt(v * 100, d)}%`);
  const wait = '<span class="hwait">불러오는 중…</span>';
  function cards() {
    const box = q('#homeCards');
    if (!box || S.tab !== 'home') return;
    // ② 차량 그대로 최종 안(노선 추가안 탭의 '거점 기다리기' 줄 = 최종 안)
    let c2 = wait, c2s = '', c2p = '';
    if (PL && PL.compare) {
      const c = PL.compare.wd, base = c.rows[0], fin = c.rows.find((r) => r.id === 'hold');
      if (fin) {
        const cost = fin.money && fin.money.cost ? fin.money.cost.mid : null;
        const r = (k, v) => `<span class="hr"><span class="hl">${k}</span><span class="hn">${v}</span></span>`;   // 줄마다 이름: 값(같은 크기)
        c2 = r('평균', `${fmt(base.xfer_mean_wait, 2)}<small>분</small> → ${fmt(fin.xfer_mean_wait, 2)}<small>분</small>`)
          + (XS && XS.base ? r('표준편차', `${fmt(XS.base.xfer_sd, 1)}<small>분</small> → ${fmt(XS.rec.xfer_sd, 1)}<small>분</small>`) : '');
      }
    } else if (PL && PL.err) c2 = '자료를 불러오지 못했습니다';
    if (PM && PM.nt) {
      const n = PM.nt.wd.routes.filter((r) => r.flag.hour === 'approve').length;
      const ns = ['hour', 'term', 'night'].map((k) => PM.nt.wd.routes.filter((r) => r.flag[k] === 'approve').length);   // 시간대 기준(1시간 단위, 기점별, 운행 시간 전체)마다 다름
      c2p = n >= 0 ? '사업계획변경 (beta)' : '';   // 다른 카드 링크처럼 탭 이름(사업계획 변경 탭의 이름과 같게). 인가 대상 가능성 노선 수와 기준별 범위는 그 탭에
    }
    // ③ 분담률
    let c3 = wait, c3s = '';
    if (SB && SB.base) {
      const jl = (SB.levers || []).find((l) => l.id === 'joint');   // 추천 개선안(시간표, 거점 대기)만 적용
      c3 = jl ? `${SB.base.share.toFixed(2)}% → ${(SB.base.share + jl.pp.mid).toFixed(2)}%` : wait;   // 수단분담률 탭과 같은 소수 둘째 자리
      c3s = `01~04시, 2km 초과, ${(SB.levers || []).length}개 정책 합`;   // 정책 이름, 범위, 운행비용은 수단분담률 탭과 사용설명서. 증가분은 보이는 두 값의 차(25.95 → 26.84 = +0.89). levers 4개: share_bridge.json
    } else if (SB && SB.err) c3 = '자료를 불러오지 못했습니다';
    const H = C.headline || {};
    // ① 현재 환승 대기(평균, 표준편차, 개선안 비교 '현행' 줄과 같은 밤) + 미충족 수요(N버스 정류소가 가까이 없어 갈 수 없는 이동, 정류소 기준 3가지 범위)
    const xb = XS && XS.base, xm = PL && PL.compare ? PL.compare.wd.rows[0].xfer_mean_wait : (xb && xb.xfer_mean);   // 평균은 ②와 같은 값(개선안 비교 '현행')
    const r1 = (k, v) => `<span class="hr"><span class="hl">${k}</span><span class="hn">${v}</span></span>`;
    const c1 = r1('환승 대기 평균', xb && xm != null ? `${fmt(xm, 2)}<small>분</small>` : wait)
      + r1('환승 대기 표준편차', xb ? `${fmt(xb.xfer_sd, 1)}<small>분</small>` : wait)
      + r1('미충족 수요', H.unmet ? `${esc(H.unmet)}<small>%</small>` : wait);
    box.innerHTML = [
      // 설명 글은 자료(headline.text)와 같은 뜻을 실무 용어로 씀(숫자는 자료 그대로)
      // 카드는 '무엇의 비율인지 한 문장 + 숫자'만
      ['1', '현황 진단', '현재 심야 이동의 환승 대기와 미충족 수요', c1, '', [['gap', '서비스 공백'], ['req', '미충족 수요']]],
      ['2', '개선안 수립', '추천 개선안 적용 전후 추정 환승 대기시간', c2, c2s, [['plans', '개선안 비교'], ...(c2p ? [['permit', c2p]] : [])]],
      ['3', '성과 평가', '개선안 적용 시 심야 대중교통 분담률', c3, '', [['share', '수단분담률']]],
    ].map(([g, gl, t, v, s, go]) => `<div class="hcard" data-g="${g}"><div class="hg"><i class="gn">${g}</i>${gl}</div><div class="hq">${t}</div><div class="hv">${v}</div>`
      + `${s ? `<div class="hs">${s}</div>` : ''}<div class="hgo">${go.map(([id, txt]) => `<button type="button" data-go="${id}">${esc(txt)} <span aria-hidden="true">→</span></button>`).join('')}</div></div>`).join('');
    box.querySelectorAll('button[data-go]').forEach((b) => b.addEventListener('click', () => root.OLB_PICK && root.OLB_PICK(b.dataset.go, true, true)));
  }
  const DESC = {
    gap: '01~04시 N버스로 환승 없이 갈 수 없는 이동이 많은 행정동과 구간',
    req: '막차계산기 이용자가 남긴 미충족 수요 요청',
    run: '총 운행횟수를 유지한 노선 간 재배분과 평균 대기시간',
    first: '지하철 막차 뒤 N버스가 오기까지 공백이 긴 역',
    plans: '추천안과 신설 노선안의 대기시간, 운행비용 비교',
    drt: '수요응답형 교통(DRT) 투입 대수 시뮬레이션',
    taxi: '막차계산기에서 택시가 포함된 경로를 고른 행정동과 시간대',
    bike: 'N버스 정류소와 먼 곳의 따릉이 대여소 신설 후보',
    safe: '야간 하차가 많고 방범 시설이 적은 정류소',
    permit: '추천 시간표와 신설 노선의 사업계획변경 신고, 인가 해당 여부 추정(beta)',
    metrics: '시범 운영 성과지표의 목표 대비 현황과 시범 효과 분석',
    share: '정책별 대중교통 수단분담률 변화와 운행비용, 요금수입',
    cond: '수요 증가, 결행 등 운영 여건 악화 시 개선안 효과 유지 여부',
  };
  function flow() {
    const box = q('#homeFlow');
    if (!box || box.dataset.done) return;
    box.dataset.done = '1';
    box.className = 'hflow';
    box.innerHTML = [...document.querySelectorAll('.tabs .tgrp')].map((g) => `<div class="hf" data-g="${esc(g.dataset.g)}"><b><i class="gn">${esc(g.dataset.g)}</i>${esc(g.querySelector('.tgl').textContent.replace(/^\d+/, ''))}</b><ul>`
      + [...g.querySelectorAll('button[role=tab]')].map((b) => `<li><button type="button" data-go="${esc(b.dataset.tab)}">${esc(b.textContent)}</button><span>${esc(DESC[b.dataset.tab] || '')}</span></li>`).join('')
      + '</ul></div>').join('');
    box.querySelectorAll('button[data-go]').forEach((b) => b.addEventListener('click', () => root.OLB_PICK && root.OLB_PICK(b.dataset.go)));
  }

  // ---------------- 화면 안내 ----------------
  // 안내는 5단계(자세한 설명은 사용설명서 2부)
  const STEPS = [
    { sel: null, t: '올빼미랩 콘솔', b: '심야 N버스 운영 검토 화면입니다.' },
    { sel: '.tabs', t: '탭 묶음', b: () => '업무 순서대로 묶었습니다.' + ((q('.tabs') || {}).scrollWidth > (q('.tabs') || {}).clientWidth + 4 ? '(옆으로 밀기)' : '') },   // 묶음 이름은 바로 위에 보임
    // 개요 탭에는 산정 기준이 없어 이 단계에서만 '서비스 공백' 탭을 열어 보여 주고, 안내를 마치면 처음 탭으로 돌아감
    { sel: '#panel .tab:not([hidden]) .qh-b summary', go: 'gap', t: '산정 기준', b: '펼치면 계산 방법과 용어 뜻이 나옵니다.' },
    { sel: '#map', go: 'gap', t: '지도', b: () => (root.matchMedia && root.matchMedia('(pointer:coarse)').matches ? '누르면 수치가 나옵니다.' : '가리키거나 누르면 수치가 나옵니다.') },
    { sel: '#tourBtn', t: '다시 보기', b: () => `상단 '${((q('#tourBtn') || {}).innerText || '화면 안내').trim()}'로 다시 봅니다.`   /* 사용설명서는 아래 링크 */,
      a: ['사용설명서(PDF)', 'https://seongjustin.github.io/Dopamine_Seoul24_OwlLab/media/owl-lab-manual.pdf'] },   // 넓은 화면 '화면 안내', 휴대폰 '안내'. 사용설명서는 공개 사이트 media/
  ];
  const TR = { i: 0, el: null, hl: null, pop: null, back: null, from: null };
  function onPop() { if (TR.pop) { TR.hs = false; end(true); } }   // 안내 중 뒤로 가기 = 안내 닫기(콘솔을 떠나지 않게)
  function tour(start = 0) {
    if (TR.pop) { step(start); return; }
    TR.back = document.activeElement; TR.from = null;
    TR.sc = [(q('#panel') || {}).scrollTop || 0, root.scrollY || 0];   // 닫을 때 패널과 화면 위치를 되돌림
    TR.el = document.createElement('div'); TR.el.className = 'tour-ov'; TR.el.setAttribute('aria-hidden', 'true');
    TR.hl = document.createElement('div'); TR.hl.className = 'tour-hl';
    TR.pop = document.createElement('div'); TR.pop.className = 'tour-pop'; TR.pop.setAttribute('role', 'dialog'); TR.pop.setAttribute('aria-modal', 'true'); TR.pop.setAttribute('aria-labelledby', 'tourT'); TR.pop.setAttribute('aria-describedby', 'tourB');
    document.body.append(TR.el, TR.hl, TR.pop);
    document.addEventListener('keydown', onKey, true);
    root.addEventListener('resize', place);
    try { history.pushState({ olbTour: 1 }, '', location.href); TR.hs = true; } catch (e) { TR.hs = false; }
    root.addEventListener('popstate', onPop);
    step(start);
  }
  function step(i) {
    TR.i = Math.max(0, Math.min(STEPS.length - 1, i));
    const s = STEPS[TR.i], last = TR.i === STEPS.length - 1;
    // 이 단계의 대상이 지금 탭에 없으면(개요 탭의 산정 기준) 보여 줄 탭을 잠시 엶. 처음 탭은 안내를 마칠 때 되돌림
    if (!s.go && TR.from != null && root.OLB_PICK && S.tab !== TR.from) root.OLB_PICK(TR.from);   // '이전'으로 탭을 쓰지 않는 단계에 오면 처음 탭으로
    if (s.go && s.sel && (!q(s.sel) || !q(s.sel).offsetWidth) && root.OLB_PICK) { /* 없거나 안 보이면(지도 없는 탭) 그 탭으로 */ if (TR.from == null) TR.from = S.tab; root.OLB_PICK(s.go); }
    TR.pop.innerHTML = `<div class="tn">${TR.i + 1} / ${STEPS.length}</div><h3 id="tourT">${s.g ? `<i class="gn" data-g="${s.g}">${s.g}</i>` : ''}${esc(s.t)}</h3><p id="tourB">${esc(typeof s.b === 'function' ? s.b() : s.b)}</p>${s.a ? `<p class="tlk"><a href="${esc(s.a[1])}" target="_blank" rel="noopener">${esc(s.a[0])} <span aria-hidden="true">↗</span></a></p>` : ''}`
      + `<div class="tb">${last ? '' : '<button type="button" class="tl" data-a="skip">건너뛰기</button>'}<span class="sp"></span>`
      + (TR.i ? '<button type="button" class="btn ghost" data-a="prev">이전</button>' : '')
      + `<button type="button" class="btn" data-a="next">${last ? '닫기' : '다음'}</button></div>`;
    TR.pop.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
      const a = b.dataset.a;
      if (a === 'next') { if (last) end(true); else step(TR.i + 1); } else if (a === 'prev') step(TR.i - 1); else end(true);
    }));
    const t = s.sel && q(s.sel);
    if (t && t.scrollIntoView) { try { t.scrollIntoView({ block: t.closest && t.closest('#panel') ? 'center' : 'nearest', inline: 'center' }); } catch (e) { /* 오래된 브라우저 */ } }
    place();
    const nb = TR.pop.querySelector('[data-a=next]'); if (nb) nb.focus({ preventScroll: true });
  }
  function place() {
    if (!TR.pop) return;
    const s = STEPS[TR.i], t = s.sel && q(s.sel), vw = root.innerWidth, vh = root.innerHeight, P = 6;
    const r = t && t.getBoundingClientRect && t.getBoundingClientRect();
    const ok = r && r.width > 0 && r.height > 0;
    if (ok) {
      // 화면 밖으로 넘는 부분(긴 지도, 탭 줄)은 잘라서 테두리를 그림
      const x0 = Math.max(4, r.left - P), y0 = Math.max(4, r.top - P), x1 = Math.min(vw - 4, r.right + P), y1 = Math.min(vh - 4, r.bottom + P);
      Object.assign(TR.hl.style, { left: x0 + 'px', top: y0 + 'px', width: Math.max(0, x1 - x0) + 'px', height: Math.max(0, y1 - y0) + 'px' });
      TR.hl.hidden = false; TR.el.classList.remove('dim');
    } else { TR.hl.hidden = true; TR.el.classList.add('dim'); }
    const pw = TR.pop.offsetWidth, ph = TR.pop.offsetHeight, M = 12;
    let x, y;
    if (!ok) { x = (vw - pw) / 2; y = (vh - ph) / 2; }
    else {
      const below = vh - (r.bottom + P) - M, above = r.top - P - M;
      x = r.left;
      if (r.width > pw && r.width > vw * 0.6) x = r.left + (r.width - pw) / 2;
      if (below >= ph) y = r.bottom + P + 10;
      else if (above >= ph) y = r.top - P - 10 - ph;
      else {                                                  // 위아래 모두 좁으면(큰 지도 등) 대상 안 오른쪽 아래, 왼쪽 아래 범례와 겹치면 오른쪽 위
        const lg = q('#map .legend'), lr = lg && lg.getBoundingClientRect();
        x = Math.min(vw, r.right) - pw - M; y = Math.min(vh, r.bottom) - ph - M;
        if (lr && lr.width && x < lr.right + 8 && y < lr.bottom) y = Math.max(0, r.top) + M + 48;
      }
    }
    TR.pop.style.left = Math.max(M, Math.min(vw - pw - M, x)) + 'px';
    TR.pop.style.top = Math.max(M, Math.min(vh - ph - M, y)) + 'px';
  }
  function onKey(e) {
    if (!TR.pop) return;
    if (e.key === 'Escape') { e.preventDefault(); end(true); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); if (TR.i < STEPS.length - 1) step(TR.i + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); if (TR.i > 0) step(TR.i - 1); }
    else if (e.key === 'Tab') {                                  // 안내 상자 안에서만 돌기
      const bs = [...TR.pop.querySelectorAll('button, a[href]')]; if (!bs.length) return;
      const i = bs.indexOf(document.activeElement), n = (i + (e.shiftKey ? -1 : 1) + bs.length) % bs.length;
      e.preventDefault(); bs[n].focus();
    }
  }
  function end(save) {
    if (save) { try { localStorage.setItem(KEY, 'done'); } catch (e) { /* 저장 못 해도 닫기는 함 */ } }
    if (!TR.pop) return;
    document.removeEventListener('keydown', onKey, true);
    root.removeEventListener('resize', place);
    root.removeEventListener('popstate', onPop);
    TR.el.remove(); TR.hl.remove(); TR.pop.remove(); TR.el = TR.hl = TR.pop = null;
    if (TR.from != null && root.OLB_PICK && S.tab !== TR.from) root.OLB_PICK(TR.from);
    TR.from = null;
    if (TR.hs) { TR.hs = false; try { history.back(); } catch (e) { /* 기록 없음 */ } }   // 안내를 열 때 넣은 기록을 거둠
    { const sc = TR.sc; TR.sc = null; if (sc) requestAnimationFrame(() => { const p = q('#panel'); if (p) p.scrollTop = sc[0]; root.scrollTo(0, sc[1]); }); }
    { const bk = TR.back && TR.back !== document.body && TR.back.focus && document.contains(TR.back) ? TR.back : q('#tourBtn'); if (bk) bk.focus({ preventScroll: true }); }   // 처음 자동으로 켠 안내는 닫은 뒤 '화면 안내' 단추로
  }
  root.OLB_TOUR = { start: tour, end: () => end(true), steps: STEPS.length };
  const tb = q('#tourBtn'); if (tb) tb.addEventListener('click', () => tour(0));
  document.addEventListener('click', (e) => { if (e.target && e.target.id === 'homeTour') tour(0); });

  // 처음 들어오면(안내를 끝낸 적이 없으면) 자료를 다 읽고 첫 화면을 그린 뒤 한 번 띄움
  let seen = null; try { seen = localStorage.getItem(KEY); } catch (e) { seen = 'done'; }
  if (!seen) {
    let n = 0;
    const tm = setInterval(() => {
      n += 1;
      const st = q('#status'), ready = typeof C !== 'undefined' && C && st && !st.textContent;
      if (ready || n > 100) { clearInterval(tm); if (ready && !TR.pop) setTimeout(() => tour(0), 300); }
    }, 150);
  }
})(typeof window !== 'undefined' ? window : globalThis);
