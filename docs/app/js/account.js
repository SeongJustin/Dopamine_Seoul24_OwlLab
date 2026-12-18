// 알림함, 관심 구간, 선택 로그인(선택 로그인과 개선 소식 알림)
// - 관심 구간: 결과 아래 '☆ 구간 저장'으로 등록: 출발 및 도착 행정동(8자리, data/dong_grid.json)과 30분 단위 시각대(검색 시각부터 2시간)만.
//   로그인해야 저장함. 서버 로그인이면 서버(/api/watch)에, 서버가 없을 때의 시연용 로그인이면 이 기기 localStorage 'mk_watch'에 둠(서버로 보내지 않음).
// - 개선 소식: data/news.json(scripts/app/build_news.py: 콘솔의 검토안, 시연용) 가운데 관심 구간에 닿는 것. 등록할 때 고른 경로에서 타는 N버스 노선(lines,
//   이 기기 관심 구간만), 또는 출발 동이나 도착 동을 지나는 노선. 탈 노선이나 출발 → 도착을 바로 지나는 소식을 앞에 둠.
//   서버에 로그인했으면 서버 알림함(/api/inbox: 시간표 판이 바뀌면 서버 notify가 넣음)도 함께 보임.
//   본 소식은 'mk_news_seen'에 남겨 머리의 알림함 단추 숫자에서 뺌. 안드로이드 앱(기기 알림 플러그인)이면 새 소식을 기기 알림으로 한 번 알림('mk_news_ntf').
// - 선택 로그인: 서버가 data/api.json에 'account'를 알리면(js/anonlog.js OwlApi.caps) 서버 계정(아이디와 비밀번호만, 만 14세 이상 확인, 앱 안 계정 삭제),
//   아니면 시연용 로그인(아이디만 이 기기에, 비밀번호 확인 안 함).
//   '내 위치'(기기 위치)로 정한 출발이나 도착이 든 관심 구간은 로그인해도 서버로 보내지 않고 이 기기에만 둠(처리방침: 현재 위치의 행정동은 보내지 않음).
//   쿠키 owl_sid(HttpOnly, Path=/api/)는 서버가 다룸.
// app.js 뒤에 읽음(S, service를 씀). 화면 글은 아래 W(한국어, 영어, 중국어, 일본어).
(() => {
  'use strict';
  const I = window.I18N;
  const W = {
    box: ['알림함', 'Inbox', '通知箱', '通知'],
    watch_add: ['☆ 구간 저장', '☆ Save trip', '☆ 保存路段', '☆ 区間を保存'],
    watch_on: ['★ 저장한 구간', '★ Saved', '★ 已保存', '★ 保存済み'],
    watch_none: ['서울 안에서 출발하고 도착하는 구간만 저장할 수 있습니다.', 'Only trips starting and ending in Seoul can be saved.', '仅可保存首尔市内出发和到达的路段。', 'ソウル市内発着の区間のみ保存できます。'],
    watch_max: ['구간은 20개까지 저장할 수 있습니다.', 'You can save up to 20 trips.', '最多可保存20个路段。', '保存できる区間は20件までです。'],
    saved: ['구간을 저장했습니다.', 'Trip saved.', '已保存路段。', '区間を保存しました。'],
    removed: ['저장을 취소했습니다.', 'Trip removed.', '已取消保存。', '保存を解除しました。'],
    news: ['소식', 'Updates', '消息', 'お知らせ'],
    demo: ['검토안(시연용), 시행 전', 'Proposal (demo), not in effect', '方案（演示），尚未实施', '検討案（デモ）、未実施'],
    no_watch: ['로그인 후 경로 결과에서 ☆ 구간 저장을 누르세요.', 'Sign in, then tap ☆ Save trip under a route.', '登录后在路线结果中点 ☆ 保存路段。', 'ログイン後、経路の結果で ☆ 区間を保存 を押してください。'],
    none: ['없음', 'None', '无', 'なし'],
    no_news: ['저장한 구간에 닿는 소식이 없습니다.', 'No updates for your saved trips.', '已保存路段暂无消息。', '保存した区間のお知らせはありません。'],
    watches: ['저장한 구간', 'Saved trips', '已保存路段', '保存した区間'],
    del: ['빼기', 'Remove', '删除', '解除'],
    here_local: ['\'내 위치\'가 든 구간은 이 기기에만 저장됩니다.', 'Trips using \'My location\' are saved on this device only.', '含“我的位置”的路段仅保存在本设备。', '「現在地」を含む区間はこの端末にのみ保存されます。'],
    local: ['이 기기에만 저장됩니다.', 'Saved on this device only.', '仅保存在本设备。', 'この端末にのみ保存されます。'],
    acct: ['계정(선택)', 'Account (optional)', '账号（可选）', 'アカウント（任意）'],
    acct_why: ['로그인하면 다른 기기에서도 저장한 구간과 소식을 봅니다.', 'Sign in to see your saved trips and updates on other devices.', '登录后可在其他设备查看已保存路段和消息。', 'ログインすると他の端末でも保存した区間とお知らせを見られます。'],
    id: ['아이디', 'ID', '账号', 'ID'],
    id_ph: ['영문 소문자 및 숫자 3~20자', 'Lowercase letters and digits, 3-20', '小写字母和数字，3-20位', '英小文字と数字 3〜20文字'],
    pw: ['비밀번호', 'Password', '密码', 'パスワード'],
    pw_ph: ['8자 이상', '8 or more characters', '至少8位', '8文字以上'],
    over14: ['만 14세 이상입니다.', 'I am 14 or older.', '本人已满14周岁。', '14歳以上です。'],
    login: ['로그인', 'Sign in', '登录', 'ログイン'],
    join: ['가입', 'Sign up', '注册', '新規登録'],
    login_b: ['로그인', 'Sign in', '登录', 'ログイン'],
    signup: ['회원가입', 'Sign up', '注册', '新規登録'],
    find_pw: ['비밀번호 찾기', 'Forgot password', '找回密码', 'パスワードを忘れた'],
    demo_acct: ['시연용 계정: 아이디만 이 기기에 저장하고 비밀번호는 확인하지 않습니다.', 'Demo account: only the ID is kept on this device and the password is not checked.', '演示账号：仅在本设备保存账号，不验证密码。', 'デモ用アカウント：IDだけをこの端末に保存し、パスワードは確認しません。'],
    pw2: ['비밀번호 확인', 'Confirm password', '确认密码', 'パスワード（確認）'],
    pw_diff: ['비밀번호가 서로 다릅니다.', 'Passwords do not match.', '两次输入的密码不一致。', 'パスワードが一致しません。'],
    find_msg: ['가입할 때 연락처를 받지 않아 비밀번호를 찾을 수 없습니다. 새 아이디로 가입해 주세요.', 'We do not collect contact details, so passwords cannot be recovered. Please sign up with a new ID.', '注册时未收集联系方式，无法找回密码。请用新账号注册。', '連絡先を登録しないため、パスワードは復元できません。新しいIDで登録してください。'],
    to_login: ['로그인으로', 'Back to sign in', '返回登录', 'ログインへ'],
    acct_b: ['계정', 'Account', '账号', 'アカウント'],
    acct_static: ['시연 사이트에서는 로그인을 쓸 수 없습니다.', 'Sign-in is not available on this demo site.', '演示网站无法登录。', 'デモサイトではログインできません。'],
    need_login: ['로그인 후 이용 가능합니다.', 'Please sign in to use this.', '登录后可使用。', 'ログイン後に利用できます。'],
    logout: ['로그아웃', 'Sign out', '退出', 'ログアウト'],
    delacct: ['계정 삭제', 'Delete account', '删除账号', 'アカウント削除'],
    del_q: ['계정과 저장한 구간, 알림함을 모두 지웁니다. 되돌릴 수 없습니다. 지울까요?', 'This deletes your account, saved trips and inbox for good. Delete?', '将永久删除账号、已保存路段和通知。确定删除吗？', 'アカウント・保存した区間・お知らせをすべて削除します。元に戻せません。削除しますか？'],
    deleted: ['계정을 지웠습니다.', 'Account deleted.', '账号已删除。', 'アカウントを削除しました。'],
    as: [(p) => `${p.id}(으)로 로그인함`, (p) => `Signed in as ${p.id}`, (p) => `已登录：${p.id}`, (p) => `${p.id} でログイン中`],
    move: [(p) => `이 기기에 저장한 구간 ${p.n}개 계정으로 옮기기`, (p) => `Move ${p.n} saved trip(s) from this device to your account`, (p) => `将本设备的 ${p.n} 个已保存路段移到账号`, (p) => `この端末の保存区間 ${p.n} 件をアカウントへ移す`],
    need14: ['가입하려면 만 14세 이상 확인이 필요합니다.', 'Please confirm you are 14 or older to sign up.', '注册需确认已满14周岁。', '新規登録には14歳以上の確認が必要です。'],
    bad_login: ['아이디 또는 비밀번호가 맞지 않습니다.', 'Wrong ID or password.', '账号或密码不正确。', 'IDまたはパスワードが違います。'],
    dup_id: ['이미 있는 아이디입니다.', 'That ID is taken.', '该账号已存在。', 'このIDは使われています。'],
    bad_form: ['아이디는 영문 소문자, 숫자, _ 3~20자, 비밀번호는 8~64자입니다.', 'ID: a-z, 0-9, _ (3-20). Password: 8-64 characters.', '账号为3-20位小写字母、数字或_，密码为8-64位。', 'IDは英小文字・数字・_ 3〜20文字、パスワードは8〜64文字です。'],
    wait: ['잠시 뒤에 다시 해 주세요.', 'Please try again shortly.', '请稍后再试。', 'しばらくしてから再度お試しください。'],
    fail: ['서버에 연결하지 못했습니다.', 'Could not reach the server.', '无法连接服务器。', 'サーバーに接続できませんでした。'],
    privacy: ['개인정보 처리방침', 'Privacy policy', '隐私政策', 'プライバシーポリシー'],
    close: ['닫기', 'Close', '关闭', '閉じる'],
    nt_wd: ['평일 밤', 'weeknights', '平日夜', '平日夜'],
    nt_he: ['휴일 전날 밤', 'nights before holidays', '节假日前夜', '休日前夜'],
    tt: [(p) => `${p.line} 출발 시각 조정안: ${p.what}`, (p) => `${p.line} departure-time changes: ${p.what}`, (p) => `${p.line} 发车时间调整方案：${p.what}`, (p) => `${p.line} 発車時刻の調整案：${p.what}`],
    tt_n: [(p) => `${p.nt} ${p.n}회`, (p) => `${p.n} trips on ${p.nt}`, (p) => `${p.nt}${p.n}班`, (p) => `${p.nt}${p.n}便`],
    nw: [(p) => `신설 노선안 ${p.no}: ${p.a} ↔ ${p.b}, 약 ${p.hw}분 간격`, (p) => `New route proposal ${p.no}: ${p.a} ↔ ${p.b}, every ~${p.hw} min`, (p) => `新线路方案 ${p.no}：${p.a} ↔ ${p.b}，约每${p.hw}分钟一班`, (p) => `新設路線案 ${p.no}：${p.a} ↔ ${p.b}、約${p.hw}分間隔`],
    srv: ['서버 알림', 'Server notice', '服务器通知', 'サーバー通知'],
    ntf_t: ['올빼미랩 개선 소식', 'Owl Lab updates', 'Owl Lab 改善消息', 'Owl Lab 改善のお知らせ'],
    ntf_more: [(p) => ` 외 ${p.n}건`, (p) => ` and ${p.n} more`, (p) => ` 等${p.n + 1}条`, (p) => ` ほか${p.n}件`],
  };
  const LI = { ko: 0, en: 1, zh: 2, ja: 3 };
  const t = (k, p) => { const e = W[k]; let v = e[LI[I.lang]]; if (v == null) v = e[0]; return typeof v === 'function' ? v(p || {}) : v; };
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const nm = (s) => (I.nm ? I.nm(s) : esc(s));     // 동 이름(다른 언어면 로마자 함께)
  const get = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } };
  const put = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } };
  const pad = (n) => String(n).padStart(2, '0');
  const slot = (min) => { const m = ((Math.floor(min / 30) * 30) % 1440 + 1440) % 1440; return `${pad(Math.floor(m / 60))}:${pad(m % 60)}`; };
  const say = (m) => (typeof toast === 'function' ? toast(m) : null);
  const MAX = 20;

  const A = { srv: false, user: null, sw: [], inbox: [], news: [], names: {}, ready: false };
  // ---------------- 서버(선택) ----------------
  async function api(m, path, body) {
    const r = await fetch(path, { method: m, headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin', referrerPolicy: 'no-referrer', cache: 'no-store' });
    let j = null; try { j = await r.json(); } catch (e) { /* 빈 답 */ }
    if (!r.ok) { const e = new Error((j && j.error) || String(r.status)); e.status = r.status; throw e; }
    return j || {};
  }
  // 로그인한 적이 있을 때만 서버에 물음(처음 온 사람에게 401을 만들지 않게). 'mk_acct'는 로그인 여부 표시일 뿐 아이디와 비밀번호는 두지 않음
  const ERR = { 401: 'bad_login', 409: 'dup_id', 400: 'bad_form', 429: 'wait' };
  const why = (e) => t(ERR[e.status] || 'fail');
  async function refreshSrv() {
    if (!A.srv) { A.demo = true; A.user = get('mk_demo_user', null); return; }   // 서버가 없으면 시연용 로그인
    if (!get('mk_acct', false)) { A.user = null; A.sw = []; A.inbox = []; return; }
    try { A.user = (await api('GET', '/api/auth/me')).id || null; } catch (e) { A.user = null; }
    if (!A.user) put('mk_acct', false);
    if (!A.user) { A.sw = []; A.inbox = []; return; }
    try { A.sw = (await api('GET', '/api/watch')).items || []; } catch (e) { A.sw = []; }
    try { A.inbox = (await api('GET', '/api/inbox')).items || []; } catch (e) { A.inbox = []; }
  }

  // ---------------- 관심 구간 ----------------
  const local = () => get('mk_watch', []).filter((w) => w && w.o && w.d);
  const isHere = (p) => !!p && (p.here === true || p.name === '내 위치');   // anonlog.js와 같은 판단
  const devOnly = (w) => !A.user || A.demo || !!w.here;                      // 이 기기에 둔 관심 구간인지
  const watches = () => (A.user && !A.demo ? A.sw.concat(local().filter((w) => w.here)) : local());
  async function here() {
    // 지금 결과의 출발과 도착 → 행정동 코드와 이름, 시각대
    if (!window.OwlAnon || typeof S === 'undefined' || !S.o || !S.d) return null;
    const g = await OwlAnon.grid();
    if (!g) return null;
    const o = OwlAnon.dongOf(g, S.o), d = OwlAnon.dongOf(g, S.d);
    if (!o || !d || o === d) return { bad: true };
    const nmOf = (c) => (g.names ? g.names[g.codes.indexOf(c)] : '') || c;
    const t0m = Math.floor((typeof service === 'function' ? service().t : 0) / 60);
    const js = (S.res && S.res.journeys) || [], j = js[S.sel] || js[0];
    const lines = j ? [...new Set((j.legs || []).filter((l) => l.type === 'ride' && l.mode === 'nbus' && l.line).map((l) => l.line))] : [];
    return { o, d, on: nmOf(o), dn: nmOf(d), t0: slot(t0m), t1: slot(t0m + 120), lines, here: isHere(S.o) || isHere(S.d) };
  }
  const same = (a, b) => a && b && a.o === b.o && a.d === b.d;
  async function toggleWatch() {
    const h = await here();
    if (!h) return;
    if (h.bad) { say(t('watch_none')); return; }
    const cur = watches().find((w) => same(w, h));
    if (!cur && !A.user) { say(t('need_login')); return; }   // 구간 저장은 로그인 후
    try {
      if (cur) {
        if (!devOnly(cur)) { await api('DELETE', `/api/watch/${cur.id}`); A.sw = A.sw.filter((w) => w !== cur); }
        else put('mk_watch', local().filter((w) => !same(w, h)));
        say(t('removed'));
      } else {
        if (watches().length >= MAX) { say(t('watch_max')); return; }
        if (A.user && !A.demo && !h.here) A.sw.push(await api('POST', '/api/watch', { o: h.o, d: h.d, t0: h.t0, t1: h.t1 }));
        else put('mk_watch', local().concat([{ o: h.o, d: h.d, o_name: h.on, d_name: h.dn, t0: h.t0, t1: h.t1, lines: h.lines, here: h.here || undefined, made: new Date().toISOString().slice(0, 10) }]));
        say(t(A.user && !A.demo && h.here ? 'here_local' : 'saved'));
        askDevice();
      }
    } catch (e) { say(e.status === 400 ? t(watches().length >= MAX ? 'watch_max' : 'watch_none') : why(e)); }
    update();
  }

  // ---------------- 소식 맞추기 ----------------
  const passes = (seq, w) => { const i = seq.indexOf(w.o); return i >= 0 && seq.lastIndexOf(w.d) > i; };
  // 2 = 등록한 경로에서 타는 노선이거나 출발 동 → 도착 동을 바로 지남, 1 = 출발 동이나 도착 동을 지남, 0 = 닿지 않음
  const score = (x, w) => (((w.lines || []).includes(x.line) || (x.dirs || []).some((s) => passes(s, w))) ? 2
    : (x.dirs || []).some((s) => s.includes(w.o) || s.includes(w.d)) ? 1 : 0);
  function matched() {
    const ws = watches();
    return A.news.map((x) => [x, Math.max(0, ...ws.map((w) => score(x, w)))]).filter((p) => p[1] > 0)
      .sort((a, b) => b[1] - a[1]).map((p) => p[0]);
  }
  function text(x) {
    if (x.kind === 'tt') {
      const parts = ['wd', 'he'].filter((k) => x.moved && x.moved[k]).map((k) => t('tt_n', { nt: t('nt_' + k), n: x.moved[k] }));
      return t('tt', { line: x.line, what: parts.join(['，', '、'][LI[I.lang] - 2] || ', ') });
    }
    if (x.kind === 'new') return t('nw', { no: x.no, a: I.nt ? I.nt(x.a) : x.a, b: I.nt ? I.nt(x.b) : x.b, hw: Math.round((x.hw && x.hw.wd) || 0) });
    return '';
  }
  const unseen = () => {
    const seen = new Set(get('mk_news_seen', []));
    return matched().filter((x) => !seen.has(x.id)).length + A.inbox.filter((x) => !x.seen).length;
  };

  // ---------------- 기기 알림(안드로이드 앱) ----------------
  const plugin = () => { const C = window.Capacitor; return (C && typeof C.isNativePlatform === 'function' && C.isNativePlatform() && C.Plugins && C.Plugins.LocalNotifications) || null; };
  async function askDevice() {
    const P = plugin();
    if (!P) return;
    try { await P.requestPermissions(); } catch (e) { /* 거절해도 알림함은 그대로 */ }
  }
  async function pushNew() {
    const P = plugin();
    if (!P) return;
    const done = new Set(get('mk_news_ntf', [])), fresh = matched().filter((x) => !done.has(x.id));
    if (!fresh.length) return;
    try {
      const p = await P.checkPermissions();
      if (!p || p.display !== 'granted') return;
      await P.schedule({ notifications: [{ id: 7000 + (Date.now() % 100000), title: t('ntf_t'), body: text(fresh[0]) + (fresh.length > 1 ? t('ntf_more', { n: fresh.length - 1 }) : ''), schedule: { at: new Date(Date.now() + 2000) } }] });
      put('mk_news_ntf', [...done, ...fresh.map((x) => x.id)]);
    } catch (e) { /* 기기 알림을 못 보내도 알림함에는 있음 */ }
  }

  // ---------------- 화면 ----------------
  const PERSON = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/></svg>';
  const BELL = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10.3 20a2 2 0 0 0 3.4 0"/></svg>';
  function head() {
    let b = document.getElementById('inbox');
    if (!b) {
      const at = document.getElementById('reset');
      if (!at) return;
      b = document.createElement('button');
      b.type = 'button'; b.id = 'inbox'; b.className = 'inboxb';
      b.addEventListener('click', openBox);
      at.before(b);
    }
    const n = unseen();
    b.innerHTML = BELL + (n ? `<span class="badge">${n > 9 ? '9+' : n}</span>` : '');
    b.title = t('box'); b.setAttribute('aria-label', t('box') + (n ? ` (${n})` : ''));
    let lb = document.getElementById('loginb');        // 로그인 단추: 누르면 알림함의 계정 칸으로
    if (!lb) {
      lb = document.createElement('button');
      lb.type = 'button'; lb.id = 'loginb'; lb.className = 'inboxb';
      lb.addEventListener('click', () => openBox(true));
      b.after(lb);
    }
    lb.innerHTML = PERSON + (A.user ? '<span class="dot" aria-hidden="true"></span>' : '');
    lb.title = A.user ? t('as', { id: A.user }) : t('login_b');
    lb.setAttribute('aria-label', A.user ? t('acct_b') : t('login_b'));
  }
  async function row() {
    let el = document.getElementById('watchbox');
    const res = document.getElementById('results');
    if (!res) return;
    if (!el) {
      el = document.createElement('section');
      el.id = 'watchbox'; el.className = 'watchrow';
      el.innerHTML = '<button type="button" id="watchbtn" aria-pressed="false"></button>';
      res.after(el);
      el.querySelector('button').addEventListener('click', toggleWatch);
    }
    const ok = typeof S !== 'undefined' && S.res && S.o && S.d && res.children.length > 0;
    el.hidden = !ok;
    if (!ok) return;
    const h = await here(), on = !!(h && !h.bad && watches().some((w) => same(w, h)));
    const b = el.querySelector('button');
    b.textContent = t(on ? 'watch_on' : 'watch_add');
    b.setAttribute('aria-pressed', String(on));
  }
  function wlabel(w) {
    return `${nm(w.o_name || w.o)} → ${nm(w.d_name || w.d)} <small>${esc(w.t0)}~${esc(w.t1)}</small>`;
  }
  function boxHtml() {
    const ws = watches(), ms = matched(), seen = new Set(get('mk_news_seen', []));
    const items = A.inbox.map((x) => `<li class="${x.seen ? '' : 'new'}"><span class="tag">${t('srv')}</span>${esc(x.msg)} <small>${esc(x.made)}</small></li>`)
      .concat(ms.map((x) => `<li class="${seen.has(x.id) ? '' : 'new'}">${esc(text(x))}</li>`));
    let h = `<div class="hd"><h2 id="acct-h">${t('box')}</h2><button type="button" class="x" data-ac="close" aria-label="${t('close')}">✕</button></div>`
      + `<h3>${t('news')}</h3>`
      + (ms.length ? `<p class="demo">${t('demo')}</p>` : '')
      + (items.length ? `<ul class="nlist">${items.join('')}</ul>` : `<p class="empty">${ws.length ? t('no_news') : t('none')}</p>`)
      + `<h3>${t('watches')}</h3>`
      + (ws.length ? `<ul class="wlist">${ws.map((w, i) => `<li><span>${wlabel(w)}</span><button type="button" data-wdel="${i}">${t('del')}</button></li>`).join('')}</ul>` : `<p class="empty">${t('no_watch')}</p>`);
    return h;
  }
  // 로그인 창(사람 단추를 누르면 설명 없이 바로 로그인 창)
  function loginHtml() {
    const hd = (title) => `<div class="hd"><h2 id="acct-h">${title}</h2><button type="button" class="x" data-ac="close" aria-label="${t('close')}">✕</button></div>`;
    const h = hd(t('acct_b'));
    if (A.user && A.demo) return h + `<p class="s">${esc(t('as', { id: A.user }))}</p><div class="opts"><button type="button" data-ac="logout">${t('logout')}</button></div>`;
    if (A.user) {
      const n = local().filter((w) => !w.here).length;
      return h + `<p class="s">${esc(t('as', { id: A.user }))}</p>`
        + (n ? `<p><button type="button" data-ac="move">${esc(t('move', { n }))}</button></p>` : '')
        + `<div class="opts"><button type="button" data-ac="logout">${t('logout')}</button><button type="button" data-ac="delete" class="warn">${t('delacct')}</button></div>`;
    }
    const fl = (name, label, type, ac, hint) => `<div class="fl"><input id="lg-${name}" name="${name}" type="${type}" placeholder=" " autocomplete="${ac}"`
      + (type === 'text' ? ' autocapitalize="none" spellcheck="false" maxlength="20"' : ' maxlength="64"') + (hint ? ` aria-describedby="lg-${name}-h"` : '')
      + `><label for="lg-${name}">${label}</label>${hint ? `<small id="lg-${name}-h">${hint}</small>` : ''}</div>`;
    const err = `<p class="err" role="alert" hidden></p>`;
    if (sub === 'find') return hd(t('find_pw')) + `<p class="s">${t('find_msg')}</p>`
      + `<p class="lk"><button type="button" data-ac="to-join">${t('signup')}</button><span aria-hidden="true">|</span><button type="button" data-ac="to-login">${t('to_login')}</button></p>`;
    if (sub === 'join') return hd(t('signup')) + `<form class="lg" data-kind="join" novalidate>`
      + fl('id', t('id'), 'text', 'username', t('id_ph')) + fl('pw', t('pw'), 'password', 'new-password', t('pw_ph')) + fl('pw2', t('pw2'), 'password', 'new-password')
      + `<label class="chk"><input type="checkbox" name="over14"> ${t('over14')}</label>` + err
      + `<button type="submit" class="go">${t('join')}</button>`
      + (A.demo ? `<p class="s">${t('demo_acct')}</p>` : '')   // 시연판 로그인은 비밀번호를 받지만 확인하지 않음(약관 제2조)을 창에도
      + `<p class="lk"><a href="legal/privacy.html">${t('privacy')}</a><span aria-hidden="true">|</span><button type="button" data-ac="to-login">${t('to_login')}</button></p></form>`;
    return hd(t('login_b')) + `<form class="lg" data-kind="login" novalidate>`
      + fl('id', t('id'), 'text', 'username') + fl('pw', t('pw'), 'password', 'current-password') + err
      + `<button type="submit" class="go">${t('login')}</button>`
      + (A.demo ? `<p class="s">${t('demo_acct')}</p>` : '')
      + `<p class="lk"><button type="button" data-ac="to-find">${t('find_pw')}</button><span aria-hidden="true">|</span><button type="button" data-ac="to-join">${t('signup')}</button></p></form>`;
  }
  let dlg = null, mode = 'box', sub = 'login';
  const html = () => (mode === 'login' ? loginHtml() : boxHtml());
  function openBox(acct) {
    mode = acct === true ? 'login' : 'box'; sub = 'login';
    if (!dlg) {
      dlg = document.createElement('dialog');
      dlg.id = 'acctdlg'; dlg.className = 'reqdlg acctdlg';
      dlg.setAttribute('aria-labelledby', 'acct-h');
      dlg.addEventListener('click', onClick);
      dlg.addEventListener('submit', onSubmit);
      dlg.addEventListener('close', () => { if (mode === 'box') markSeen(); head(); });
      document.body.appendChild(dlg);
    }
    dlg.innerHTML = html();
    if (dlg.showModal) { if (!dlg.open) dlg.showModal(); } else dlg.setAttribute('open', '');
    const inp = mode === 'login' && dlg.querySelector('input[name=id]');
    if (inp) inp.focus();
  }
  const redraw = () => { if (dlg && dlg.open) dlg.innerHTML = html(); head(); row(); };
  function markSeen() {
    put('mk_news_seen', [...new Set([...get('mk_news_seen', []), ...matched().map((x) => x.id)])]);
    if (A.user && A.inbox.some((x) => !x.seen)) { api('POST', '/api/inbox/seen', {}).catch(() => {}); A.inbox.forEach((x) => { x.seen = true; }); }
  }
  async function onClick(e) {
    if (e.target === dlg) { dlg.close(); return; }
    const del = e.target.closest('[data-wdel]');
    if (del) {
      const w = watches()[+del.dataset.wdel];
      if (!w) return;
      try {
        if (!devOnly(w)) { await api('DELETE', `/api/watch/${w.id}`); A.sw = A.sw.filter((x) => x !== w); }
        else put('mk_watch', local().filter((x) => !same(x, w)));
      } catch (er) { say(why(er)); }
      redraw(); return;
    }
    const b = e.target.closest('[data-ac]');
    if (!b || b.type === 'submit') return;
    const a = b.dataset.ac;
    if (a.startsWith('to-')) {                         // 로그인, 회원가입, 비밀번호 찾기 사이 옮기기
      sub = a.slice(3); dlg.innerHTML = html();
      const inp = dlg.querySelector('input[name=id]'); if (inp) inp.focus(); else { const h2 = dlg.querySelector('h2'); h2.tabIndex = -1; h2.focus(); }
      return;
    }
    try {
      if (a === 'close') { dlg.close(); return; }
      if (a === 'logout') sub = 'login';
      if (a === 'logout' && A.demo) { A.user = null; try { localStorage.removeItem('mk_demo_user'); } catch (x) {} }
      else if (a === 'logout') { await api('POST', '/api/auth/logout', {}); A.user = null; A.sw = []; A.inbox = []; put('mk_acct', false); }
      if (a === 'delete') {
        if (!confirm(t('del_q'))) return;
        await api('DELETE', '/api/auth/me'); A.user = null; A.sw = []; A.inbox = []; put('mk_acct', false); say(t('deleted'));
      }
      if (a === 'move') {
        const left = [];
        for (const w of local()) {
          if (w.here || A.sw.length >= MAX) { left.push(w); continue; }          // '내 위치' 구간은 옮기지 않음
          if (!A.sw.some((x) => same(x, w))) A.sw.push(await api('POST', '/api/watch', { o: w.o, d: w.d, t0: w.t0, t1: w.t1 }));
        }
        put('mk_watch', left);
      }
    } catch (er) { say(why(er)); }
    redraw();
  }
  async function onSubmit(e) {
    e.preventDefault();
    const f = e.target, who = f.dataset.kind === 'join' ? 'join' : 'login', err = f.querySelector('.err'), el = f.elements;
    const id = el.namedItem('id').value.trim().toLowerCase(), pw = el.namedItem('pw').value;
    const show = (m) => { err.textContent = m; err.hidden = !m; };
    if (who === 'join') {
      if (!/^[a-z0-9]{3,20}$/.test(id) || pw.length < 8   /* 가입 아이디: 영문 소문자와 숫자만(안내 글과 같게) */ || pw.length > 64) { show(t('bad_form')); return; }
      if (pw !== el.namedItem('pw2').value) { show(t('pw_diff')); return; }
      if (!el.namedItem('over14').checked) { show(t('need14')); return; }
    }
    if (A.demo) {                                       // 시연용(서버 없는 판): 가입한 아이디만 이 기기에 둠. 비밀번호는 저장하거나 전송하지 않음
      const ids = get('mk_demo_ids', []);
      if (who === 'login' && !ids.includes(id)) { show(t('bad_login')); return; }
      if (who === 'join' && ids.includes(id)) { show(t('dup_id')); return; }
      if (who === 'join') put('mk_demo_ids', ids.concat([id]).slice(-20));
      A.user = id; put('mk_demo_user', id); sub = 'login'; redraw(); say(t('as', { id })); return;
    }
    try {
      await api('POST', who === 'join' ? '/api/auth/register' : '/api/auth/login', who === 'join' ? { id, pw, over14: true } : { id, pw });
      put('mk_acct', true); sub = 'login';
      await refreshSrv();
    } catch (er) { show(er.status === 401 && who === 'join' ? t('fail') : why(er)); return; }
    redraw();
  }

  // ---------------- 시작 ----------------
  function update() { head(); row(); if (dlg && dlg.open) dlg.innerHTML = html(); fitTop(); }
  // 머리 줄 맞추기: 넘치면 f1(단추 좁게) → f2(제목 작게) → f3(초기화는 아이콘만) → f4(더 좁게) → f5(제목 줄바꿈 허용) 순서로 붙임
  let fitting = false;
  function fitTop() {
    const top = document.querySelector('.top'); if (!top || fitting) return;
    fitting = true;
    const st = ['f1', 'f2', 'f3', 'f4', 'f5'];
    top.classList.remove(...st);
    for (const c of st) { if (top.scrollWidth <= top.clientWidth + 1) break; top.classList.add(c); }
    fitting = false;
  }
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => requestAnimationFrame(fitTop));
    const top = document.querySelector('.top'), h1 = top && top.querySelector('h1');
    if (top) ro.observe(top); if (h1) ro.observe(h1);
  } else window.addEventListener('resize', fitTop);
  async function boot() {
    try { const j = await (await fetch('data/news.json', { cache: 'no-cache' })).json(); A.news = Array.isArray(j.items) ? j.items : []; } catch (e) { A.news = []; }
    try { A.srv = !!(window.OwlApi && (await OwlApi.caps()).has('account')); } catch (e) { A.srv = false; }
    await refreshSrv();
    A.ready = true;
    update();
    pushNew();
  }
  const res = document.getElementById('results');
  if (res && window.MutationObserver) new MutationObserver(() => row()).observe(res, { childList: true });
  addEventListener('owl:lang', update);
  addEventListener('storage', (e) => { if (e.key === 'mk_watch' || e.key === 'mk_news_seen') update(); });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && A.ready) refreshSrv().then(() => { update(); pushNew(); }); });
  head();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
  window.OwlAccount = { update, open: openBox };
})();
