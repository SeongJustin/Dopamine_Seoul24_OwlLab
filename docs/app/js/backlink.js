// 위쪽 '← 돌아가기' 단추(taxi, event, live, boundary.html). 윈도우 앱에는 브라우저 뒤로 가기 단추가 없어서 둠.
//   열어 준 쪽(console.html 또는 막차계산기 index.html)으로 돌아감. 어디서 왔는지 모르면 <script data-home="console|calc">를 따름
(() => {
  const me = document.currentScript;
  const from = (() => { try { return new URL(document.referrer); } catch { return null; } })();
  const same = from && from.origin === location.origin;
  const page = same ? from.pathname.split('/').pop() : '';
  const home = page === 'console.html' ? 'console' : page === 'index.html' || (same && page === '') ? 'calc' : (me && me.dataset.home) || 'calc';
  const I = window.I18N;
  const label = home === 'console' ? '올빼미랩 콘솔' : I && I.has && I.has('back_calc') ? I.t('back_calc') : '막차계산기';
  const css = document.createElement('style');
  css.textContent = '.backlink{display:inline-flex;align-items:center;gap:4px;margin:0 0 8px;padding:5px 11px;border:1px solid #d0d7e2;border-radius:999px;'
    + 'font-size:13px;font-weight:600;color:#1d4ed8;background:#fff;text-decoration:none}.backlink:hover{background:#eef4ff}'
    + '.backlink:focus-visible{outline:2px solid #1d4ed8;outline-offset:2px}';
  document.head.appendChild(css);
  const a = document.createElement('a');
  a.className = 'backlink';
  a.href = home === 'console' ? 'console.html' : 'index.html';
  a.textContent = `← ${label}`;
  if (home === 'calc' && from && same) a.href = (from.pathname.split('/').pop() || 'index.html') + from.search;   // 막차계산기 검색 그대로
  const top = document.querySelector('header.top') || document.body;
  top.insertBefore(a, top.firstChild);
})();
