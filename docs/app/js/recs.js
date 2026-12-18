// 추천 귀가 시각: 출발 시각 두세 개를 제시함(끌 수 있음)
// - 기본 경로 결과를 그린 뒤 워커에 'recs'를 따로 보내(js/engine.js recsFor) 머리글 아래에 2~3개를 붙임. 누르면 그 시각 출발로 다시 찾음.
// - 끄기: data/features.json에 "recs": false로 두면 이 파일은 아무것도 하지 않음. 완전히 빼려면 index.html의 이 script 줄과
//   app.js의 OwlRecs 두 줄을 지우면 됨(engine.js recsFor는 부르지 않으면 쓰이지 않음).
(() => {
  const W = {
    k: ['추천 귀가 시각', 'Suggested times to head home', '推荐回家时间', 'おすすめの帰宅時刻'],
    dep: [(p) => `${p.t} 출발`, (p) => `Leave ${p.t}`, (p) => `${p.t} 出发`, (p) => `${p.t} 出発`],
    arr: [(p) => `${p.t} 도착`, (p) => `Arrive ${p.t}`, (p) => `${p.t} 到达`, (p) => `${p.t} 到着`],
    sub: ['지하철 막차', 'Last subway', '地铁末班', '終電'],
    go: [(p) => `${p.t} 출발로 찾기`, (p) => `Search leaving at ${p.t}`, (p) => `按 ${p.t} 出发查找`, (p) => `${p.t} 出発で検索`],
  };
  const LI = { ko: 0, en: 1, zh: 2, ja: 3 };
  const tr = (k, p) => { const e = W[k]; let v = e[LI[I.lang]]; if (v == null) v = e[0]; return typeof v === 'function' ? v(p || {}) : v; };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  let on = false, cur = null;
  const key = () => JSON.stringify([S.o && [S.o.lon, S.o.lat], S.d && [S.d.lon, S.d.lat], S.mode, S.clock, S.date, S.dayOverride, S.profile]);
  const ready = fetch('data/features.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((f) => { on = !(f && f.recs === false); });

  async function run(sv) {
    cur = null; paint();
    await ready;
    if (!on || S.mode === 'arrive' || !S.res || S.res.error) return;
    const k = key();
    try {
      const x = await call('recs', {});
      if (k !== key() || !x || x.error) return;
      cur = { k, list: x.list || [], sdate: S.res.usedPrev && sv.alt ? sv.alt.sdate : sv.sdate };
      paint();
    } catch (e) { console.error(e); }
  }
  function html() {
    return `<p class="rk">${tr('k')}</p><div class="rl">` + cur.list.map((x, i) => {
      const what = x.kind === 'sub' ? tr('sub') : (x.legs || []).map((l) => lineHtml(l)).join(' → ');
      return `<button type="button" class="rec" data-rec="${i}" title="${esc(tr('go', { t: hmD(x.leave) }))}">`
        + `<b>${esc(tr('dep', { t: hmD(x.leave) }))}</b><span>${what}</span><small>${esc(tr('arr', { t: hmA(x.arrive) }))}</small></button>`;
    }).join('') + '</div>';
  }
  function paint() {
    const hero = document.querySelector('#summary .hero');
    let el = document.querySelector('#summary .recs');
    if (!on || !cur || !cur.list.length || cur.k !== key() || !hero) { if (el) el.remove(); return; }
    if (!el) { el = document.createElement('div'); el.className = 'recs'; hero.appendChild(el); }
    el.innerHTML = html();
  }
  document.getElementById('summary').addEventListener('click', (e) => {
    const b = e.target.closest('[data-rec]');
    if (!b || !cur) return;
    e.stopPropagation();
    const x = cur.list[+b.dataset.rec];
    if (!x) return;
    // 운행일 기준 초(자정 넘으면 86400 넘음) → 달력 날짜와 분
    const next = x.leave >= 86400, sec = next ? x.leave - 86400 : x.leave;
    S.mode = 'depart'; S.date = next ? addDays(cur.sdate, 1) : cur.sdate; S.clock = Math.floor(sec / 60); S.dayOverride = null;
    schedule();
  }, true);
  window.OwlRecs = { run, paint };
})();
