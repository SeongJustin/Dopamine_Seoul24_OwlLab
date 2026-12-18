// 막차계산기 다국어(한국어, English, 中文, 日本語): 화면 문구 사전, 정류소와 지명 자동 로마자 표기, 언어 고르기
// 쓰는 쪽: index.html(app.js, notify.js, anonlog.js, arrival.js, boundary.js), boundary.html. 콘솔(console.html)은 한국어 그대로라 부르지 않음.
// 언어: localStorage 'mk_lang' = 'ko' | 'en' | 'zh' | 'ja'(없으면 한국어). 주소 ?lang=en 은 그 값을 고른 것으로 봄(시험, 시연).
//   브라우저 언어가 en, zh, ja이고 아직 고른 적이 없으면 그 언어를 '제안'만 함(한국어 화면은 그대로). 닫으면 'ko'로 기억.
// 문구: 아래 D의 키 → [한국어, English, 中文, 日本語]. 값이 함수면 (p, h)로 부름(p = 넣을 값, HTML 자리에는 부르는 쪽이 이미 이스케이프한 값을 넘김).
//   HTML에 그대로 있는 문구(data-i18n)는 한국어 칸을 null로 두고, 한국어로 돌아갈 때 처음 읽은 원문(HTML)을 되돌림.
// 이름: 정류소, 역, 동, 길 이름은 번역하지 않고 한국어 + 자동 로마자 표기(국어의 로마자 표기법, 문화체육관광부 고시: 자음 동화,
//   연음, 행정 구역 붙임표 반영, 끝의 '역'은 Station, 'N번 출구'는 Exit N). 널리 쓰는 지하철역 영문 이름 몇 개는 STN 표로.
//   영문 정류소명 원자료가 프로젝트 자료(search, transit)에 없어 자동 표기를 씀. 화면에 '자동 로마자 표기'라고 알림.
// 번역은 시험판(검수 전)이고 화면에도 그렇게 적음. 데이터 출처 문구는 한국어 원문을 두고 옆에 번역을 붙임(lang="ko"로 표시).
'use strict';
(() => {
  const LANGS = ['ko', 'en', 'zh', 'ja'];
  const LI = { ko: 0, en: 1, zh: 2, ja: 3 };
  const HTML_LANG = { ko: 'ko', en: 'en', zh: 'zh-CN', ja: 'ja' };
  const NAME = { ko: '한국어', en: 'English', zh: '中文', ja: '日本語' };
  const SHORT = { ko: '한', en: 'EN', zh: '中', ja: '日' };   // 머리의 짧은 단추(data-short): 'KO' 대신 '한'
  const KEY = 'mk_lang';
  const rd = () => { try { const v = localStorage.getItem(KEY); return v && v[0] === '"' ? JSON.parse(v) : v; } catch (e) { return null; } };
  const wr = (v) => { try { localStorage.setItem(KEY, v); } catch (e) { /* 저장을 막은 브라우저 */ } };
  let lang = (() => {
    let q = null;
    try { q = new URLSearchParams(location.search).get('lang'); } catch (e) { /* */ }
    if (LANGS.includes(q)) { wr(q); return q; }
    const v = rd();
    return LANGS.includes(v) ? v : 'ko';
  })();

  // ---------------- 도움 함수 ----------------
  const escH = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const pl = (n, one, many) => `${n} ${Number(n) === 1 ? one : many}`;
  // 받침에 따라 '와/과'
  const waGwa = (w) => { const c = String(w || '').trim().slice(-1).charCodeAt(0); return c >= 0xAC00 && c <= 0xD7A3 && (c - 0xAC00) % 28 ? '과' : '와'; };
  // 걸리는 시간: 한국어는 app.js, boundary.js의 dur과 같은 글
  function dur(sec, L = lang) {
    const m = Math.round(sec / 60), h = Math.floor(m / 60), r = m % 60;
    if (L === 'en') return m < 60 ? `${m} min` : `${h} h${r ? ` ${r} min` : ''}`;
    if (L === 'zh') return m < 60 ? `${m}分钟` : `${h}小时${r ? `${r}分钟` : ''}`;
    if (L === 'ja') return m < 60 ? `${m}分` : `${h}時間${r ? `${r}分` : ''}`;
    return m < 60 ? `${m}분` : `${h}시간 ${r ? `${r}분` : ''}`.trim();
  }
  // 원: 한국어는 app.js won, wonR과 같은 글
  const won = (n) => { const s = Math.round(n).toLocaleString(); return lang === 'en' ? `₩${s}` : lang === 'zh' ? `${s}韩元` : lang === 'ja' ? `${s}ウォン` : `${s}원`; };
  const wonR = (lo, hi) => (lo === hi ? won(hi) : lang === 'en' ? `₩${lo.toLocaleString()}-${Math.round(hi).toLocaleString()}` : lang === 'ja' ? `${lo.toLocaleString()}〜${won(hi)}` : `${lo.toLocaleString()}~${won(hi)}`);
  const H = { pl, waGwa, dur: (s) => dur(s), won, wonR };

  // ---------------- 문구 사전 ----------------
  // [한국어, English, 中文, 日本語]: 한국어 null = HTML 원문
  const D = {
    // ---- 쪽(index.html) ----
    title: ['올빼미랩 막차계산기', 'Last Ride Calculator: Owl Lab', '末班车计算器：Owl Lab', '終電・終バス計算機：Owl Lab'],
    aside: [null, 'Last Ride Calculator', '末班车计算器', '終電・終バス計算機'],
    h1: [null, 'Last Ride Calculator', '末班车计算器', '終電・終バス計算機'],
    sub: [null, 'Pick where you start and where you are going. We combine the subway, regular buses, N buses (night buses) and real walking paths to show your way home and the latest time you can leave (the last ride).',
      '选择出发地和目的地，我们会结合地铁、普通公交、N路夜班公交和实际步行路线，告诉您回家的路线和最晚出发时间（末班车）。',
      '出発地と目的地を選ぶと、地下鉄・一般バス・Nバス（深夜バス）と実際の徒歩ルートを組み合わせて、家までの経路と出発の締め切り時刻（終電・終バス）をお知らせします。'],
    i18n_note: [null, 'Stop and place names are shown in Korean with automatic romanization.',
      '站名和地名以韩文显示，并附自动罗马字标注。', '停留所名・地名は韓国語に自動ローマ字表記を添えて表示します。'],
    form: [null, 'From, To, Time', '出发、到达、时间', '出発・到着・時刻'],
    dot_o: [null, 'A', '起', '発'], dot_d: [null, 'B', '终', '着'],
    oq_ph: [null, 'From: place, station, stop (Korean or romanized)', '出发地：地点、车站、公交站（韩文或罗马字）', '出発地：場所・駅・バス停（韓国語／ローマ字）'],
    oq: [null, 'From', '出发地', '出発地'],
    opick: [null, 'Pick the start on the map', '在地图上选择出发地', '地図で出発地を選ぶ'],
    me: [null, 'Use my location as the start', '以我的位置为出发地', '現在地を出発地にする'],
    dq_ph: [null, 'To: place, station, stop (Korean or romanized)', '目的地：地点、车站、公交站（韩文或罗马字）', '目的地：場所・駅・バス停（韓国語／ローマ字）'],
    dq: [null, 'To', '目的地', '目的地'],
    dpick: [null, 'Pick the destination on the map', '在地图上选择目的地', '地図で目的地を選ぶ'],
    swap: [null, 'Swap start and destination', '交换出发地和目的地', '出発地と目的地を入れ替える'],
    tdep: [null, 'Leave at', '出发时间', '出発時刻'], tarr: [null, 'Arrive by', '到达时间', '到着時刻'],
    now: [null, 'Now', '现在', '今'], date: [null, 'Date', '日期', '日付'],
    dayseg: [null, 'Timetable day', '时刻表类型', '時刻表の曜日'],
    btn_평일: [null, 'Weekday', '工作日', '平日'], btn_토요일: [null, 'Saturday', '周六', '土曜'], btn_휴일: [null, 'Sun/holiday', '周日和节假日', '日曜・祝日'],
    walk: [null, 'Walk', '步行', '徒歩'], prof: [null, 'Walking route type', '步行路线类型', '徒歩ルートの種類'],
    prof_big: ['큰길 우선', 'Main roads', '优先大路', '大通り優先'], prof_short: ['최단 거리', 'Shortest', '最短距离', '最短距離'],
    prof_nostairs: ['계단 회피', 'No stairs', '避开楼梯', '階段を避ける'], prof_safe: ['안심 길', 'Safer streets', '安心路线', '安心ルート'],
    mm_lbl: [null, 'Plus', '搭配', '併用'], mm: [null, 'Also find routes using a taxi or Seoul Bike', '同时查找搭配出租车或首尔公共自行车的路线', 'タクシー・タルンイ（公共自転車）を使う経路も探す'],
    mm_taxi: [null, ' Taxi', ' 出租车', ' タクシー'], mm_bike: [null, ' Seoul Bike', ' 首尔公共自行车', ' タルンイ（公共自転車）'],
    mm_note: [null, 'Replaces only the part where buses stop running or the walk is long', '只替换公交停运或步行太久的那一段', 'バスがない区間や長く歩く区間だけを置き換えます'],
    loading: ['자료를 불러오는 중…', 'Loading data…', '正在加载数据…', 'データを読み込み中…'],
    alarms: [null, 'Departure alerts', '出发提醒', '出発アラーム'],
    req: [null, 'Report unmet demand', '提交未满足需求', '未充足の需要を報告'],
    req0: [null, 'You would have to wait outside more than 30 minutes to transfer, or there is no way to get there. Tap if you need this trip.',
      '换乘需要在外等候30分钟以上，或无法到达。如果需要这段行程请点击。', '乗り換えのため外で30分以上待つか、行く手段がありません。この移動が必要なら押してください。'],
    how: [null, 'How we calculate', '计算方法', '計算方法'],
    src1: [null, 'Subway: trips and transfers come from the Seoul Metro train timetable (2026-09-01 edition, Lines 1-9, including through trains on the Korail sections of Lines 1, 3 and 4 and the Line 1 and 9 express trains). A transfer between lines at the same station takes Seoul Metro’s transfer distance/time plus 1 minute (at least 2 minutes; Noryangjin and Geumjeong, which have no data, use the walking distance (more than 5 minutes)). A transfer to another branch of the same line also takes at least 2 minutes (the Line 2 circle timetable breaks at Seongsu, so trains continuing through Seongsu are paired by train number and treated as one train). Entrance → platform takes 3 minutes (4 minutes by elevator or lift). You never board or leave an express train at a station it skips. The Gyeongui-Jungang, Gyeongchun, Suin-Bundang, AREX, Shinbundang, Ui-Sinseol, Sillim, Seohae, GTX-A and Gimpo Goldline lines are not included in routes. Transfers among these lines and with Lines 1-9 use Seoul Metro transfer data where it exists (e.g. Bokjeong Line 8 ↔ Suin-Bundang), otherwise 5 minutes.',
      '地铁：根据首尔交通公社列车运行时刻表（2026-09-01版，1~9号线，含1、3、4号线韩国铁道公社区段的直通列车和1、9号线急行）计算行程和换乘。同站不同线路换乘按首尔交通公社换乘距离和所需时间加1分钟（至少2分钟；无数据的 Noryangjin、Geumjeong 按步行距离，超过5分钟）；换乘同一线路的其他支线也至少2分钟（2号线环线的时刻表在 Seongsu 中断，因此按车次把在 Seongsu 继续行驶的列车视为同一列车）；出入口→站台按3分钟（电梯或升降机4分钟）。急行列车不在不停靠的车站上下车。京义中央、京春、水仁盆唐、机场铁路、新盆唐、牛耳新设、新林、西海线、GTX-A、金浦黄金线不计入路线。这些线路之间以及与1~9号线的换乘时间，只在有首尔交通公社换乘数据的车站（如 Bokjeong 8号线↔水仁盆唐线）使用该值，否则按5分钟。',
      '地下鉄：ソウル交通公社の列車運行時刻表（2026-09-01版、1〜9号線：1・3・4号線のKORAIL区間直通列車と1・9号線急行を含む）で乗り換えまで計算します。同じ駅の別路線への乗り換えはソウル交通公社の乗換距離・所要時間に1分を足し（最低2分。データがない Noryangjin・Geumjeong は徒歩距離で5分超）、同じ路線の別系統（支線など）への乗り換えも最低2分（2号線の環状列車は時刻表が Seongsu で切れているため、Seongsu で続けて走る列車は列車番号で対応させて同じ列車とみなす）、出入口→ホームは3分（エレベーター・リフトは4分）とします。急行は止まらない駅で乗り降りしません。京義中央・京春・水仁盆唐・空港鉄道・新盆唐・牛耳新設・新林・西海線・GTX-A・金浦ゴールドラインは経路に含めません。これらの路線同士・1〜9号線との乗り換え時間は、ソウル交通公社の乗換データがある駅（Bokjeong 8号線↔水仁盆唐線など）だけその値、なければ5分とします。'],
    src2: [null, 'N buses: the number of trips and the departure times from the terminal match actual service (operating counts approved in October 2026; terminal departures from our night logs of 11/27-30, averaged over weekday nights and nights before a holiday). Times between stops come from TOPIS hourly section travel times, adjusted to the measured round-trip time at night (buses returning from the far terminal are set no later than measured; layover time at the terminal is not included, so times can be up to about 15 minutes early on some routes; when catching a bus you simply wait, but your arrival may be that much later). The last bus at each stop is set to the earlier of the values corrected with night logs, and later trips are not used. These are scheduled times and can vary by a few minutes day to day (rarely more than 10 minutes), so we allow 3 minutes when you transfer from an N bus to another ride. Departures 04:00-06:00 (arrivals 04:00-11:00 when searching by arrival time) are calculated with both the previous night’s service (N buses after midnight) and that day’s first and morning services.',
      'N路夜班公交：车次数量和起点发车时间与实际运营一致（2026年10月核定运营次数；起点发车取自11/27~30夜间实测记录，工作日夜间和节假日前夜的平均）。站间时间由TOPIS分时段区间运行时间按夜间实测一圈时间校正得出（从终点返回的车不晚于实测；不计终点休息时间，因此部分线路最多可能早约15分钟，去坐车时是等车一方，但下车时间可能因此晚一些）。各站末班车按用夜间实测记录校正后较早的一方确定，不搭乘更晚的车次。这些是计划时间，每天可能相差几分钟（偶尔超过10分钟），所以从N路夜班公交下车换乘其他车时预留3分钟。04~06点出发（按到达时间搜索时为04~11点到达）会同时计算前一晚的运营（午夜后的N路夜班公交）和当天的首班、早间运营。',
      'Nバス：便数と起点の発車時刻は実際の運行に合わせています（2026年10月認可の運行回数、11/27〜30の夜の実測記録による起点発車：平日の夜と休日前の夜の平均）。停留所間の時間はTOPISの時間帯別区間運行時間を夜の実測一周時間で補正して出しています（終点から戻る車は実測より遅くならないように合わせ、終点での休憩時間は入れていないため、路線によっては最大15分ほど早く出ることがあります。乗りに行くときは待つ側ですが、降りる時刻はその分遅くなることがあります）。各停留所の最終便は夜の実測記録で補正した早い方に合わせ、それより遅い便には乗せません。予定時刻なので日によって数分（まれに10分以上）ずれることがあり、Nバスを降りて別の車に乗り換えるときは3分の余裕を見ます。4〜6時発（到着時刻で探す場合は4〜11時着）は前夜の運行（深夜0時過ぎのNバス）とその日の始発・朝の運行を両方計算します。'],
    src3: [null, 'Regular buses (pilot): night schedules estimated from the last departure at the terminal (Seoul basic bus route data) and TOPIS hourly section travel times (trunk, branch, circular, express and village buses, 603 routes). Compared with the last hour in which TOPIS saw a bus pass each stop, about 98% are within 10 minutes; trips later than that hour were moved earlier, and the position of the last bus within that hour was set from the number of buses in that hour, with later trips not used. They are still estimates and can be off by ±10 minutes, so we plan for you to reach the stop 10 minutes early and allow 5 minutes when you transfer after getting off, and you cannot board or alight at virtual stops (route bend points) or at stops where buses rarely or never stop at night (alighting only at the final stop). Stops with few recorded night stops but many passengers are marked "please raise your hand". Morning first buses are not included yet.',
      '普通公交（试行）：根据起点末班车时间（首尔市公交线路基本信息）和TOPIS分时段区间运行时间推算的夜间运营估算表（干线、支线、循环、广域、社区公交603条线路）。与TOPIS中各站最后有车经过的时段相比，约98%相差在10分钟以内；晚于该时段的车次已提前，并按该时段的运行车辆数判断末班车在时段内的位置，不搭乘其后的车次。仍是估算，可能相差±10分钟，因此按提前10分钟到站计算，下车换乘时也预留5分钟，并且不在虚拟站（线路拐点）以及夜间不停或很少停车的车站上下车（线路终点站只能下车）。夜间记录的停车较少但上下车人数多的车站会标注"请举手示意"。暂不包含早上首班车。',
      '一般バス（試験）：起点の最終発車時刻（ソウル市バス路線基本情報）とTOPISの時間帯別区間運行時間から推定した夜の運行表です（幹線・支線・循環・広域・マウルバス603路線）。TOPISで各停留所を最後に車が通った時間帯と比べると約98%が10分以内で一致し、その時間帯を超える便は前倒しにし、最終便がその時間帯のどこにあるかも運行台数から判断して、それ以降の便には乗せません。それでも推定なので±10分ずれることがあります。停留所に10分早く着くように計算し、降りて乗り換えるときも5分の余裕を見て、仮想停留所（路線の折れ点）や夜に車が止まらない・めったに止まらない停留所では乗り降りしないようにしています（路線の終点では降車のみ）。夜に止まる車が少なく記録されているが乗降の多い停留所には「手を挙げてください」を付けます。朝の始発はまだありません。'],
    src4: [null, 'N bus "expected arrival" and "first pass" at stops: from Seoul bus location data (vehicle positions by route) recorded about every 8 minutes each night (12 nights, 11/27-12/8), we link each vehicle’s positions to estimate when it passed each stop, and show the 10-90% range of the difference from the app timetable for each trip and each 5-stop section (hidden if fewer than 4 nights were recorded). The first pass is the earlier of the service plan (including buses leaving from both terminals) and the location records (the first-bus time in stop arrival data can be later at some stops because it leaves out buses from the opposite terminal).',
      'N路夜班公交"预计到达"和车站"首次经过"：用每晚约每8分钟记录一次的首尔市公交位置信息（按线路的车辆位置，11/27~12/8共12晚），把每辆车的记录连起来推算经过各站的时间，并按车次和每5站区间显示与应用时刻表差值的10~90%范围（记录少于4晚时不显示）。首次经过取包含两端起点发车的运营计划与位置记录中较早的一方（车站到达信息中的首班车时间因不含从对面起点发出的车，有些车站会偏晚）。',
      'Nバスの「バス到着予想」と停留所の「最初の通過」：ソウル市バス位置情報（路線別の車両位置）を毎晩約8分間隔で記録したもの（11/27〜12/8の12晩）を車両ごとにつなげて各停留所を通過した時刻を出し、アプリの時刻表との差の10〜90%を便・停留所5区間ごとに示します（記録した夜が4晩未満なら表示しません）。最初の通過は、両方の起点から出る車を含む運行計画と位置記録のうち早い方です（停留所到着情報の始発時刻は反対側の起点から出た車を含まないため、遅く出る所があります）。'],
    src5: [null, 'Timetable days: weekday, Saturday, Sunday/holiday. Public and substitute holidays follow the special-day data of the Korea Astronomy and Space Science Institute (you can change it with the buttons above).',
      '时刻表类型：工作日、周六、周日、节假日。公休日和补休日按韩国天文研究院的特殊日信息选择（可用上方按钮更改）。', '時刻表の曜日：平日・土曜・日曜・祝日。祝日と振替休日は韓国天文研究院の特別日情報で選びます（上のボタンで変えられます）。'],
    src6: [null, 'Walking routes: inside Seoul we follow the Seoul pedestrian network (sidewalks, crosswalks, overpasses, underpasses and underground station passages, 2026-11-29); outside Seoul, OpenStreetMap paths (72 m per minute, 30 seconds per crosswalk). "Main roads" prefers paths along big roads; "No stairs" avoids stairs, overpasses and underpasses and uses station entrances with an elevator or lift (crosswalk marks are used only on links up to 60 m, and on straight links up to 120 m where a road actually crosses the middle); "Safer streets" chooses paths within 40 m of security CCTV (50,401) or emergency bells (25,789), or densely lit by streetlights within 25 m (167,360) (Gangnam, Mapo, Dongdaemun, Seongdong, Seodaemun and Dobong, which have no or few streetlight records, are judged by CCTV and emergency bells only).',
      '步行路线：首尔市内沿首尔市步行网络（人行道、人行横道、天桥、地下通道、车站地下通道，2026-11-29），首尔市外沿OpenStreetMap道路计算（每分钟72米，每个人行横道30秒）。"优先大路"优先选择大路旁的路；"避开楼梯"避开楼梯、天桥、地下通道，车站使用有电梯或升降机的出入口（人行横道标记只采用60米以下的路段，以及120米以下且中间确有车道穿过的直路段）；"安心路线"选择距防犯监控摄像头（50,401处）、紧急呼叫铃（25,789处）40米以内，或25米内路灯（167,360处）密集的路（没有或很少路灯数据的 Gangnam、Mapo、Dongdaemun、Seongdong、Seodaemun、Dobong 只按监控和呼叫铃判断）。',
      '徒歩ルート：ソウル市内はソウル市歩行ネットワーク（歩道・横断歩道・歩道橋・地下道・駅の地下通路、2026-11-29）、市外はOpenStreetMapの道に沿って計算します（毎分72m、横断歩道ごとに30秒）。「大通り優先」は大きな道路沿いの道を、「階段を避ける」は階段・歩道橋・地下道を避けて駅はエレベーター・リフトのある出入口へ（横断歩道の表示は60m以下のリンクと、120m以下でまっすぐ、中央を実際に車道が横切るリンクだけ使用）、「安心ルート」は防犯カメラ（50,401か所）・非常ベル（25,789か所）から40m以内、または防犯灯（167,360か所）が25m以内に密な道を選びます（防犯灯データがない・少ない Gangnam・Mapo・Dongdaemun・Seongdong・Seodaemun・Dobong は防犯カメラ・非常ベルだけで判断）。'],
    src7: [null, 'Taxi and Seoul Bike (only when checked): among the public transport routes, we replace a broken segment or a long walk with a taxi or Seoul Bike and show the fastest, the one with the least night exposure and the cheapest (a taxi all the way is always shown for comparison). Taxi fares are estimated from Seoul mid-size taxi rates (from 2023-02-01: base fare ₩4,800; 20% surcharge 22-23 h and 02-04 h, 40% surcharge 23-02 h; time and distance are charged together below 15.72 km/h), without call fees or tolls, and can differ if the driver takes another road. Taxi roads come from the national standard node-link road network and TOPIS vehicle speeds (2026-09-05 to 10-30, hourly medians for nights before a holiday and weekday nights). We allow 5 minutes to get a taxi (10 minutes when connecting to a later scheduled ride, 15 minutes between 23:00 and 02:00) and add 15% to the driving time when connecting to another ride. For Seoul Bike we recorded the real-time rental data every night (22:30-05:50) to estimate, for each station and 20-minute slot, the chance that 2 or more bikes are available, and use only stations at 80% or above (when connecting to a later ride: 90% or above, with a neighboring station within 300 m also at 80% or above) (1-hour pass ₩1,000; 2 minutes to rent, 1 minute to return). Bike paths use OpenStreetMap roads (motorways excluded), only within 17 minutes / 4 km between stations. Night exposure is the sum of walking far from CCTV and emergency bells, cycling, waiting at the roadside for a taxi or bike, and waiting at bus stops (inside subway stations is not counted).',
      '出租车和首尔公共自行车（仅勾选时）：在公共交通路线中，把中断的区间或较长的步行换成出租车或首尔公共自行车，显示最快的、夜间户外时间最少的和最便宜的（全程出租车始终作为对比显示）。出租车费按首尔中型出租车计费估算（2023.2.1起：起步价4,800韩元，22~23点和02~04点加价20%，23~02点加价40%，时速15.72公里以下按时间和距离同时计费），不含叫车费和通行费，司机走其他路线时会有差异。出租车路线按国家标准节点链路车道和TOPIS车辆通行速度（2026-09-05~10-30，按节假日前夜和工作日夜间分时段中位数）查找；打车按5分钟计（需衔接后续有固定时刻的车时10分钟，23~02点15分钟），衔接其他车辆时行驶时间按1.15倍宽裕计算。首尔公共自行车每晚（22:30~05:50）记录实时租借信息，按租赁点和每20分钟算出"有2辆以上的概率"，只使用80%以上的租赁点（衔接后续车辆时为90%以上，且300米内的邻近租赁点也在80%以上）（1小时票1,000韩元，租车2分钟，还车1分钟）。自行车路线沿OpenStreetMap道路（不含汽车专用道），只看租赁点之间17分钟、4公里以内。夜间户外时间 = 远离监控和紧急呼叫铃的步行时间 + 骑车时间 + 在路边等出租车或自行车的时间 + 在公交站等车的时间（不含地铁站内）。',
      'タクシー・タルンイ（チェックしたときだけ）：公共交通の経路のうち途切れた区間や長い徒歩をタクシー・タルンイに置き換えた経路を探し、最速・夜道の時間が最少・最安を示します（最初から最後までタクシーは比較として常に表示）。タクシー料金はソウルの中型タクシー料金（2023.2.1施行：基本料金4,800ウォン、22〜23時・2〜4時は20%、23〜2時は40%の割増、時速15.72km未満では時間・距離併算）で見積もり、配車料・通行料は含まず、運転手が別の道を通ると変わります。タクシーの道は国家標準ノードリンクの車道とTOPISの車両通行速度（2026-09-05〜10-30、休日前の夜・平日の夜別の時間帯中央値）で探し、タクシーをつかまえるのに5分（後に時刻の決まった車へ乗り継ぐときは10分、23〜2時は15分）、乗り継ぐときは走行時間を1.15倍と余裕を見ます。タルンイはソウル市公共自転車のリアルタイム貸出情報を毎晩記録し（22:30〜5:50）、貸出所・20分ごとに「2台以上ある確率」を出して80%以上の所だけ使います（後に車を乗り継ぐときは90%以上で、300m以内の隣の貸出所も80%以上の所だけ）（1時間券1,000ウォン、借りるのに2分・返却1分）。自転車の道はOpenStreetMapの道（自動車専用道路を除く）で、貸出所間17分・4km以内だけ見ます。夜道の時間は、防犯カメラ・非常ベルから遠い道を歩く時間、自転車に乗る時間、道路沿いでタクシー・自転車を待つ時間、バス停で待つ時間の合計です（地下鉄駅の中は除く）。'],
    src8_tr: [null, 'Map and place names: © OpenStreetMap contributors (ODbL). Pedestrian network, elevators, lifts, overpasses, underpasses and transfer times: Seoul Open Data Plaza. CCTV: Ministry of the Interior and Safety national CCTV standard data. Streetlights: national security-light standard data (Public Data Portal, Seoul district files). Emergency bells: LOCALDATA (Ministry of the Interior and Safety) emergency bell locations. Administrative boundaries: Statistics Korea SGIS (vuski/admdongkor, CC BY 4.0).',
      '地图和地名：© OpenStreetMap 贡献者（ODbL）。步行网络、电梯、升降机、天桥、地下通道、换乘所需时间：首尔开放数据广场。监控摄像头：行政安全部全国CCTV标准数据。路灯：全国防犯灯信息标准数据（公共数据门户，首尔各区文件）。紧急呼叫铃：LOCALDATA（行政安全部）紧急呼叫铃位置信息。行政洞边界：统计厅SGIS（vuski/admdongkor，CC BY 4.0）。',
      '地図・地名：© OpenStreetMap 寄稿者（ODbL）。歩行ネットワーク・エレベーター・リフト・歩道橋・地下道・乗換所要時間：ソウル開放データ広場。防犯カメラ：行政安全部 全国CCTV標準データ。防犯灯：全国防犯灯情報標準データ（公共データポータル、ソウル区別ファイル）。非常ベル：LOCALDATA（行政安全部）非常ベル位置情報。行政洞の境界：統計庁SGIS（vuski/admdongkor、CC BY 4.0）。'],
    src_kric_tr: [null, 'Urban and regional rail timetables from the Railway Industry Information Center (KRIC) are not used, because its terms do not allow letting third parties use them without prior consent. The Gyeongui-Jungang, Gyeongchun, Suin-Bundang, AREX, Shinbundang, Ui-Sinseol, Sillim, Seohae, GTX-A and Gimpo Goldline lines are therefore not included in routes.',
      '铁道产业信息中心（KRIC）的城市和广域铁路时刻表因其条款不允许未经事先同意让第三方使用，故不使用。因此京义中央、京春、水仁盆唐、机场铁路、新盆唐、牛耳新设、新林、西海线、GTX-A、金浦黄金线不计入路线。',
      '鉄道産業情報センター（KRIC）の都市・広域鉄道の時刻表は、事前承諾なしに第三者に利用させることを規約が禁じているため使いません。そのため京義中央・京春・水仁盆唐・空港鉄道・新盆唐・牛耳新設・新林・西海線・GTX-A・金浦ゴールドラインは経路に含めません。'],
    console_hint: [null, 'Demo: <a href="console.html">View the Owl Lab console (Seoul City mode, Korean only) →</a> Open it in the same window to see the unmet-demand requests saved on this device.',
      '演示：<a href="console.html">查看 Owl Lab 管理后台（首尔市模式，仅韩文）→</a> 需在同一窗口打开，才能看到本设备保存的"我需要这条路线"。',
      'デモ：<a href="console.html">Owl Lab コンソール（ソウル市モード、韓国語のみ）を見る →</a> 同じウィンドウで開くと、この端末に残した「この経路が必要です」がコンソールに表示されます。'],
    settings: [null, 'Settings', '设置', '設定'],
    footlinks: [null, 'Terms and guides', '条款与说明', '規約と案内'],
    terms: [null, 'Terms of Use', '使用条款', '利用規約'], privacy: [null, '<b>Privacy Policy</b>', '<b>个人信息处理方针</b>', '<b>個人情報処理方針</b>'],
    location: [null, 'Location Service Terms', '位置服务条款', '位置情報サービス利用規約'], sources: [null, 'Data sources and licenses', '数据来源和许可', 'データ出典・ライセンス'],
    event: [null, 'Getting home from events (beta, Korean)', '活动散场回家指南（beta，韩文）', 'イベント会場からの帰宅案内（beta・韓国語）'], boundary: [null, 'City-border transfers (beta)', '市界换乘指南（beta）', '市境乗り換え案内（beta）'],
    taxi: [null, 'Taxi demand alerts: demo (Korean)', '出租车需求提醒：演示（韩文）', 'タクシー需要通知：デモ（韓国語）'],
    live: [null, 'N-bus position replay: a recorded night (Korean)', 'N路夜班公交位置回放：记录的一夜（韩文）', 'Nバス位置の再生：記録した夜（韓国語）'],
    ko_only: [null, ' (Korean only)', '（仅韩文）', '（韓国語のみ）'],
    legal_note: [null, 'Legal documents are available in Korean only, and the Korean version is the binding one.', '法律文件只有韩文版，以韩文版为准。', '法的文書は韓国語のみで、韓国語版が正式な効力を持ちます。'],
    map: [null, 'Map', '地图', '地図'],
    lang_bar: ['언어, Language', 'Language', '语言, Language', '言語, Language'],
    sug_q: ['', 'This page is also available in English.', '本页面也提供中文版。', 'このページは日本語でも表示できます。'],
    sug_go: ['', 'Switch to English', '切换为中文', '日本語にする'],
    sug_no: ['', 'Keep Korean', '继续用韩文', '韓国語のまま'],

    // ---- 시각 안내(syncTimes) ----
    dn_평일: ['평일', 'weekday', '工作日', '平日'], dn_토요일: ['토요일', 'Saturday', '周六', '土曜'], dn_휴일: ['일요일 및 공휴일', 'Sunday/holiday', '周日和节假日', '日曜・祝日'],
    th_now: [(p) => `지금(${p.t}) 출발로 계산해요.`, (p) => `Leaving now (${p.t}).`, (p) => `按现在（${p.t}）出发计算。`, (p) => `今（${p.t}）出発で計算します。`],
    th_dep: [(p) => `${p.t} 출발로 계산해요.`, (p) => `Leaving at ${p.t}.`, (p) => `按 ${p.t} 出发计算。`, (p) => `${p.t} 出発で計算します。`],
    th_arr: [(p) => `${p.t}까지 도착하는 경로를 찾아요.`, (p) => `Finding routes that arrive by ${p.t}.`, (p) => `查找 ${p.t} 前到达的路线。`, (p) => `${p.t}までに着く経路を探します。`],
    th_alt: [(p) => ` ${p.pd} 밤 운행(자정 넘은 N버스, ${p.pday} 시각표)과 ${p.d} ${p.first ? '첫차' : '아침 운행'}(${p.day} 시각표)${p.first ? '를' : '을'} 함께 봐요`,
      (p) => ` Checking both the ${p.pd} night service (N buses after midnight, ${p.pday} timetable) and the ${p.d} ${p.first ? 'first services' : 'morning service'} (${p.day} timetable).`,
      (p) => ` 同时查看 ${p.pd} 夜间运营（午夜后的N路夜班公交，${p.pday}时刻表）和 ${p.d} ${p.first ? '首班车' : '早间运营'}（${p.day}时刻表）。`,
      (p) => ` ${p.pd}の夜間運行（深夜0時過ぎのNバス・${p.pday}ダイヤ）と${p.d}の${p.first ? '始発' : '朝の運行'}（${p.day}ダイヤ）を両方見ます。`],
    th_day: [(p) => ` ${p.d} ${p.am ? '아침' : '밤'} 운행, ${p.day} 시각표${p.pick ? '(직접 고름)' : p.hol ? `(${p.hol})` : ''}`,
      (p) => ` ${p.d} ${p.am ? 'morning' : 'night'} service, ${p.day} timetable${p.pick ? ' (chosen)' : p.hol ? ` (${p.hol})` : ''}`,
      (p) => ` ${p.d} ${p.am ? '早间' : '夜间'}运营，${p.day}时刻表${p.pick ? '（手动选择）' : p.hol ? `（${p.hol}）` : ''}`,
      (p) => ` ${p.d} ${p.am ? '朝' : '夜'}の運行・${p.day}ダイヤ${p.pick ? '（手動で選択）' : p.hol ? `（${p.hol}）` : ''}`],

    // ---- 지도 ----
    attr: ['지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자, 자료: 서울특별시 공공데이터', '<span lang="ko">지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자, 자료: 서울특별시 공공데이터</span> (Map © OpenStreetMap contributors, Data: Seoul Metropolitan Government public data)',
      '<span lang="ko">지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자, 자료: 서울특별시 공공데이터</span>（地图 © OpenStreetMap 贡献者，数据：首尔特别市公共数据）', '<span lang="ko">지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자, 자료: 서울특별시 공공데이터</span>（地図 © OpenStreetMap 寄稿者、データ：ソウル特別市公共データ）'],   // '서울특별시 공공데이터' 표시: 서울 열린데이터광장 이용약관 제10조③
    pin_o: ['출', 'A', '起', '発'], pin_d: ['도', 'B', '终', '着'],
    mk_o: ['출발지', 'Start', '出发地', '出発地'], mk_d: ['도착지', 'Destination', '目的地', '目的地'],
    pick: [(p) => `지도에서 ${p.o ? '출발지' : '도착지'}를 눌러 주세요`, (p) => `Tap the map to set the ${p.o ? 'start' : 'destination'}`, (p) => `请在地图上点选${p.o ? '出发地' : '目的地'}`, (p) => `地図で${p.o ? '出発地' : '目的地'}を押してください`],
    here_o: ['여기서 출발', 'Start here', '从这里出发', 'ここから出発'], here_d: ['여기로 도착', 'Go here', '到这里', 'ここへ行く'],
    // 이름에 붙는 말(app.js가 정한 이름)
    my_loc: ['내 위치', 'My location', '我的位置', '現在地'], map_pt: ['지도에서 고른 곳', 'Point on the map', '地图上选择的地点', '地図で選んだ場所'],
    near: [(p) => `${p.x} 근처`, (p) => `near ${p.x}`, (p) => `${p.x}附近`, (p) => `${p.x}付近`],
    origin: ['출발지', 'the start', '出发地', '出発地'], dest: ['도착지', 'your destination', '目的地', '目的地'], stop: ['정류장', 'the stop', '车站', '停留所'],
    bike_st: [(p) => `${p.x} 대여소`, (p) => `bike station ${p.x}`, (p) => `${p.x} 租赁点`, (p) => `${p.x} 貸出所`],
    pre_lbl: ['예시', 'Try', '示例', '例'],
    pre_h2: ['심야 경로 예시', 'Late-night examples', '深夜路线示例', '深夜ルートの例'],
    // 머리, 시각 요약, 지도 단추, 택시와 따릉이 안내
    when_now: ['지금 출발', 'Leave now', '现在出发', '今すぐ出発'],
    when_dep: [(p) => `${p.d} ${p.t} 출발`, (p) => `Leave ${p.d} ${p.t}`, (p) => `${p.d} ${p.t} 出发`, (p) => `${p.d} ${p.t} 発`],
    when_arr: [(p) => `${p.d} ${p.t} 도착`, (p) => `Arrive ${p.d} ${p.t}`, (p) => `${p.d} ${p.t} 到达`, (p) => `${p.d} ${p.t} 着`],
    zoom_in: ['확대', 'Zoom in', '放大', '拡大'], zoom_out: ['축소', 'Zoom out', '缩小', '縮小'],
    reset: [null, 'Reset', '重置', 'リセット'], opts: [null, 'Route options', '路线选项', 'ルート設定'], done: [null, 'Done', '完成', '完了'],
    back_calc: ['막차계산기', 'Last Ride Calculator', '末班车计算器', '終電・終バス計算機'],
    console_link: [null, 'Owl Lab console (Korean)', 'Owl Lab 控制台（韩文）', 'Owl Lab コンソール（韓国語）'],
    bike_safety: ['음주 후에는 따릉이를 타지 마세요. 안전모를 착용하세요.', 'Do not ride a Seoul Bike after drinking. Wear a helmet.', '饮酒后请勿骑公共自行车。请佩戴头盔。', '飲酒後は自転車に乗らないでください。ヘルメットを着用してください。'],
    bike_live: [(p) => `지금 남은 자전거 ${p.l}(${p.t} 실시간)`, (p) => `Bikes now: ${p.l} (live, ${p.t})`, (p) => `当前剩余自行车：${p.l}（${p.t} 实时）`, (p) => `いまの残り台数：${p.l}（${p.t} リアルタイム）`],
    bike_live_st: [(p) => `${p.no}번 ${p.n}대`, (p) => `#${p.no}: ${p.n}`, (p) => `${p.no}号 ${p.n}辆`, (p) => `${p.no}番 ${p.n}台`],
    x_bike_sum: ['따릉이 대여 확률 산정 기준', 'How bike availability is estimated', '自行车可借概率的计算依据', 'タルンイ貸出確率の算定基準'],
    x_bike_info: [(p) => `대여 가능 확률(그 시각에 자전거가 2대 이상 있었던 비율)이 80% 이상인 대여소만 써요. ${p.n}밤의 기록으로 계산했고, 휴일 전날 밤 기록은 ${p.he}밤뿐이라 평일 밤과 같은 기준을 적용했어요.`,
      (p) => `Only stations where the chance of 2+ bikes is 80% or more are used. Based on ${p.n} nights of records; only ${p.he} were nights before a holiday, so they use the weeknight rule.`,
      (p) => `只使用“有2辆以上的概率”在80%以上的租赁点。根据${p.n}个夜晚的记录计算；节假日前夜只有${p.he}个，因此采用与平日夜晚相同的标准。`,
      (p) => `「2台以上ある確率」が80%以上の貸出所だけを使います。${p.n}夜分の記録で計算し、休日前夜の記録は${p.he}夜のみのため平日夜と同じ基準を適用しています。`],

    // ---- 상태 줄 ----
    st_need_d: ['도착지를 정해 주세요(검색 또는 지도에서 선택).', 'Set a destination (search, or tap the map).', '请设置目的地（搜索或在地图上点选）。', '目的地を決めてください（検索するか地図で選択）。'],
    st_need_o: ['출발지를 정해 주세요(검색, 지도에서 선택 또는 내 위치).', 'Set a starting point (search, tap the map, or use my location).', '请设置出发地（搜索、点选地图或使用我的位置）。', '出発地を決めてください（検索・地図をタップ・現在地）。'],
    st_calc: ['계산하는 중…', 'Calculating…', '正在计算…', '計算中…'],
    st_done: [(p) => `계산 ${p.ms}ms, 출발지 주변 정류장과 역 ${p.a}곳, 도착지 주변 ${p.e}곳`, (p) => `Calculated in ${p.ms} ms, ${p.a} stops/stations near the start, ${p.e} near the destination`,
      (p) => `计算 ${p.ms}ms，出发地附近车站 ${p.a} 个，目的地附近 ${p.e} 个`, (p) => `計算 ${p.ms}ms・出発地周辺の停留所・駅 ${p.a}か所、目的地周辺 ${p.e}か所`],
    st_prev: [(p) => `, ${p.d} 밤 운행(자정 넘은 N버스)으로 계산`, (p) => `, using the ${p.d} night service (N buses after midnight)`, (p) => `，按 ${p.d} 夜间运营（午夜后的N路夜班公交）计算`, (p) => `・${p.d}の夜間運行（深夜0時過ぎのNバス）で計算`],
    st_err: [(p) => `계산 중 문제가 생겼어요: ${p.m}`, (p) => `Something went wrong while calculating: ${p.m}`, (p) => `计算时出现问题：${p.m}`, (p) => `計算中に問題が発生しました：${p.m}`],
    st_ready: [(p) => `준비됐어요(${p.ms}ms). 출발지와 도착지를 정해 주세요.`, (p) => `Ready (${p.ms} ms). Set your start and destination.`, (p) => `准备就绪（${p.ms}ms）。请设置出发地和目的地。`, (p) => `準備完了（${p.ms}ms）。出発地と目的地を決めてください。`],
    st_loadfail: [(p) => `자료를 불러오지 못했어요(${p.m}). 페이지를 새로 고쳐 주세요.`, (p) => `Could not load the data (${p.m}). Please reload the page.`,
      (p) => `无法加载数据（${p.m}），请刷新页面。`, (p) => `データを読み込めませんでした（${p.m}）。ページを再読み込みしてください。`],
    st_prefail: ['예시 장소를 찾지 못했어요.', 'Could not find the example places.', '找不到示例地点。', '例の場所が見つかりません。'],
    st_geo_none: ['이 브라우저는 위치를 알려 주지 않아요.', 'This browser does not provide your location.', '此浏览器无法提供位置。', 'このブラウザは位置情報を提供しません。'],
    st_geo_wait: ['내 위치를 찾는 중…', 'Finding your location…', '正在获取您的位置…', '現在地を取得中…'],
    st_geo_fail: ['위치를 받지 못했어요. 지도에서 출발지를 선택해 주세요.', 'Could not get your location. Tap the map to set the start.', '无法获取位置。请在地图上点选出发地。', '位置情報を取得できませんでした。地図で出発地を選んでください。'],

    // ---- 택시와 따릉이 ----
    xt_withBike: ['따릉이', 'Seoul Bike', '共享单车', 'シェアサイクル'],
    xt_fastest: ['가장 빠름', 'Fastest', '最快', '最速'], xt_leastExposure: ['밤길 노출 가장 적음', 'Least night exposure', '夜间户外时间最少', '夜道の時間が最少'], xt_cheapest: ['가장 쌈', 'Cheapest', '最便宜', '最安'],
    xn_taxiHours: ['택시는 21~06시에 타는 것만 계산해요.', 'Taxis are only calculated for rides between 21:00 and 06:00.', '仅计算21:00~06:00乘坐的出租车。', 'タクシーは21〜6時に乗る場合だけ計算します。'],
    xn_noStation: ['출발지와 도착지 가까이에 따릉이 대여소가 없어요.', 'No Seoul Bike stations near the start or the destination.', '起点和终点附近没有公共自行车租赁点。', '出発地と到着地の近くにタルンイの貸出所がありません。'],
    xn_noPickO: ['출발지 가까이에 택시를 잡을 큰길이 없어요.', 'No road to hail a taxi near the start.', '起点附近没有可以打车的道路。', '出発地の近くにタクシーを拾える道路がありません。'],
    xn_noPickD: ['도착지 가까이에 택시에서 내릴 길이 없어요.', 'No road to get off a taxi near the destination.', '终点附近没有可以下出租车的道路。', '到着地の近くにタクシーを降りられる道路がありません。'],
    xn_noBike: ['이 경로에는 따릉이로 더 나은 길이 없어요.', 'No better route with Seoul Bike here.', '此路线没有更好的公共自行车方案。', 'このルートにタルンイでより良い道はありません。'],
    h_bike: [(p) => `따릉이를 함께 쓰면 ${p.t} 도착`, (p) => `With Seoul Bike: arrive ${p.t}`, (p) => `搭配公共自行车 ${p.t} 到达`, (p) => `タルンイ併用で ${p.t} 着`],
    xn_bikeHours: ['따릉이는 22:30~05:50 대여만 계산해요.', 'Seoul Bike is only calculated for rentals between 22:30 and 05:50.', '首尔公共自行车仅计算22:30~05:50租借的情况。', 'タルンイは22:30〜5:50に借りる場合だけ計算します。'],
    xk_both: ['택시와 따릉이', 'taxi + Seoul Bike', '出租车和首尔公共自行车', 'タクシー・タルンイ'], xk_taxi: ['택시', 'taxi', '出租车', 'タクシー'], xk_bike: ['따릉이', 'Seoul Bike', '首尔公共自行车', 'タルンイ'],
    xb_taxi: [(p) => `택시 ${p.d}`, (p) => `Taxi ${p.d}`, (p) => `出租车 ${p.d}`, (p) => `タクシー ${p.d}`],
    xb_bike: [(p) => `따릉이 ${p.d}`, (p) => `Bike ${p.d}`, (p) => `自行车 ${p.d}`, (p) => `タルンイ ${p.d}`],
    walk_min: [(p) => `도보 ${p.n}분`, (p) => `Walk ${p.n} min`, (p) => `步行${p.n}分钟`, (p) => `徒歩${p.n}分`],
    fb_taxi: ['택시를 잡지 못하면', 'If you cannot get a taxi', '如果打不到出租车', 'タクシーがつかまらなければ'], fb_bike: ['따릉이가 없으면', 'If there is no bike', '如果没有自行车', '自転車がなければ'],
    fb_bike2: ['두 대여소 모두 비어 있으면', 'If both stations are empty', '如果两个租赁点都没有车', '両方の貸出所に自転車がなければ'],
    bike_alt: [(p) => `자전거가 없으면 ${p.st} 대여소(${p.m}m, 대여 가능 ${p.p}%)로 → ${p.arr} 도착(${p.late})`, (p) => `No bike? Go to ${p.st} (${p.m} m, ${p.p}% chance) → arrive ${p.arr} (${p.late})`,
      (p) => `没有车时：去${p.st}租赁点（${p.m}米，可租概率${p.p}%）→ ${p.arr} 到达（${p.late}）`, (p) => `自転車がなければ${p.st}貸出所（${p.m}m・借りられる確率${p.p}%）へ → ${p.arr} 着（${p.late}）`],
    fb_none: [(p) => `${p.what}(${p.t}) ${p.at}에서 대중교통이나 도보로 갈 길이 없어요. 택시 앱으로 미리 부르거나 다른 경로를 보세요.`,
      (p) => `${p.what} (${p.t}), there is no way to go on from ${p.at} by public transport or on foot; book a taxi in advance with an app, or look at other routes.`,
      (p) => `${p.what}（${p.t}），从${p.at}无法乘公共交通或步行前往，请提前用打车软件叫车，或查看其他路线。`,
      (p) => `${p.what}（${p.t}）、${p.at}から公共交通・徒歩で行く方法がありません。タクシーアプリで事前に呼ぶか、別の経路を見てください。`],
    fb_late: [(p) => `${p.d} 늦음`, (p) => `${p.d} later`, (p) => `晚${p.d}`, (p) => `${p.d}遅れ`], fb_same: ['도착 시각 비슷함', 'about the same', '几乎相同', 'ほぼ同じ'],
    fb_line: [(p) => `${p.what} ${p.t}에 ${p.at}에서 ${p.transit ? '대중교통으로' : '걸어서'} 출발, ${p.arr} 도착(${p.late})`,
      (p) => `${p.what}: leave ${p.at} at ${p.t} ${p.transit ? 'by public transport' : 'on foot'}, arrive ${p.arr} (${p.late})`,
      (p) => `${p.what}：${p.t} 从${p.at}${p.transit ? '乘公共交通' : '步行'}出发，${p.arr} 到达（${p.late}）`,
      (p) => `${p.what}：${p.t}に${p.at}から${p.transit ? '公共交通で' : '徒歩で'}出発、${p.arr} 着（${p.late}）`],
    tr_walk: [(p) => `환승 도보 ${p.d}<span class="s"> ${p.from} → ${p.to}${p.same ? '(같은 역)' : ''}</span>`, (p) => `Transfer walk ${p.d}<span class="s">: ${p.from} → ${p.to}${p.same ? ' (same station)' : ''}</span>`,
      (p) => `换乘步行 ${p.d}<span class="s">：${p.from} → ${p.to}${p.same ? '（同站）' : ''}</span>`, (p) => `乗り換え徒歩 ${p.d}<span class="s">：${p.from} → ${p.to}${p.same ? '（同じ駅）' : ''}</span>`],
    walk_row: [(p) => `${p.access ? '출발' : `${p.via}에서 나와`} 도보 ${p.d} → ${p.tgt}`, (p) => `${p.access ? 'Start:' : `From ${p.via}:`} walk ${p.d} → ${p.tgt}`,
      (p) => `${p.access ? '出发，' : `从${p.via}出来，`}步行${p.d} → ${p.tgt}`, (p) => `${p.access ? '出発・' : `${p.via}を出て`}徒歩${p.d} → ${p.tgt}`],
    taxi_walk: [(p) => `도보 ${p.d} → 택시 타는 길가${p.first ? '' : `(${p.from} 근처)`}`, (p) => `Walk ${p.d} → roadside to catch a taxi${p.first ? '' : ` (near ${p.from})`}`,
      (p) => `步行${p.d} → 打车的路边${p.first ? '' : `（${p.from}附近）`}`, (p) => `徒歩${p.d} → タクシーを拾う道路沿い${p.first ? '' : `（${p.from}付近）`}`],
    taxi_holdb: [(p) => `할증이 낮아지는 ${p.t}에 승차하는 것으로 계산했어요(그때까지 대기)`, (p) => `Planned to board at ${p.t}, when the late-night surcharge goes down (you wait at the roadside until then)`,
      (p) => `按夜间加价降低的 ${p.t} 上车计算（在路边等到那时）`, (p) => `深夜割増が下がる${p.t}に乗る想定です（それまで道路沿いで待ちます）`],
    taxi_hold: [(p) => `${p.t}까지 승차하는 것으로 계산했어요${p.last ? '' : '(다음 차를 놓치지 않도록 여유 포함)'}`, (p) => `Assumes you get a taxi by ${p.t}${p.last ? '' : ' (with a margin so you do not miss the next ride)'}`,
      (p) => `按 ${p.t} 前打到车计算${p.last ? '' : '（已留余量，以免错过下一班车）'}`, (p) => `${p.t}までに乗車する想定です${p.last ? '' : '（次の便に遅れないよう余裕を見ています）'}`],
    taxi_hail: [(p) => `<b class="tx">택시</b> 승차${p.first ? '' : ` (${p.from} 근처)`}<br><span class="s">${p.hold}</span>`, (p) => `Get a <b class="tx">taxi</b>${p.first ? '' : ` (near ${p.from})`}<br><span class="s">${p.hold}</span>`,
      (p) => `<b class="tx">打车</b>${p.first ? '' : `（${p.from}附近）`}<br><span class="s">${p.hold}</span>`, (p) => `<b class="tx">タクシー</b>をつかまえる${p.first ? '' : `（${p.from}付近）`}<br><span class="s">${p.hold}</span>`],
    taxi_fast: [(p) => `<br><span class="s">가장 빠른 길(${p.km})로 가면 약 ${p.w}, ${p.t} 하차</span>`, (p) => `<br><span class="s">If the driver takes the fastest road (${p.km}): about ${p.w}, get off ${p.t}</span>`,
      (p) => `<br><span class="s">如果司机走最快路线（${p.km}）：约${p.w}，${p.t} 下车</span>`, (p) => `<br><span class="s">運転手が最速ルート（${p.km}）を通ると約${p.w}・${p.t} 降車</span>`],
    taxi_plan: [(p) => `<br><span class="s">다음 차는 늦게 도착하는 경우(${p.t}) 기준이에요</span>`, (p) => `<br><span class="s">The next ride is timed for a late arrival (${p.t})</span>`,
      (p) => `<br><span class="s">下一班车按较晚到达的情况（${p.t}）安排</span>`, (p) => `<br><span class="s">次の便は遅く着く場合（${p.t}）に合わせています</span>`],
    taxi_drop: [(p) => `${p.to} 근처 하차, ${p.km}, 약 <b>${p.w}</b>`, (p) => `Get off near ${p.to}, ${p.km}, about <b>${p.w}</b>`, (p) => `在${p.to}附近下车，${p.km}，约<b>${p.w}</b>`, (p) => `${p.to}付近で降車・${p.km}・約<b>${p.w}</b>`],
    walk_to: [(p) => `도보 ${p.d} → ${p.to}`, (p) => `Walk ${p.d} → ${p.to}`, (p) => `步行${p.d} → ${p.to}`, (p) => `徒歩${p.d} → ${p.to}`],
    bike_walk: [(p) => `도보 ${p.d} → ${p.st} 대여소`, (p) => `Walk ${p.d} → bike station ${p.st}`, (p) => `步行${p.d} → ${p.st} 租赁点`, (p) => `徒歩${p.d} → ${p.st} 貸出所`],
    bike_rent: [(p) => `<b class="bk">따릉이</b> 대여 (${p.st})<br><span class="s">대여 가능 확률 ${p.p}%</span>`, (p) => `Rent a <b class="bk">Seoul Bike</b>: ${p.st}<br><span class="s">Chance a bike is available: ${p.p}%</span>`,
      (p) => `租<b class="bk">首尔公共自行车</b>：${p.st}<br><span class="s">可租概率 ${p.p}%</span>`, (p) => `<b class="bk">タルンイ</b>を借りる：${p.st}<br><span class="s">借りられる確率 ${p.p}%</span>`],
    bike_via: [(p) => `${p.l} 따라, 계단 없는 길`, (p) => `Via ${p.l}, no stairs`, (p) => `经 ${p.l}，无台阶`, (p) => `${p.l} 経由、階段なし`],
    bike_ret: [(p) => `반납 (${p.st}), 주행 ${p.d}${p.km ? `, ${p.km}` : ''}`,
      (p) => `Return: ${p.st}, bike ${p.d}${p.km ? `, ${p.km}` : ''}`,
      (p) => `还车：${p.st}，骑行${p.d}${p.km ? `，${p.km}` : ''}`,
      (p) => `返却：${p.st}・自転車 ${p.d}${p.km ? `・${p.km}` : ''}`],
    arrive_b: ['<b>도착</b>', '<b>Arrive</b>', '<b>到达</b>', '<b>到着</b>'],
    expo: [(p) => `밤길 노출 ${p.e} = 안전시설에서 먼 길 걷기 ${p.a} + 자전거 ${p.b} + 길가에서 기다림 ${p.c} + 정류장에서 기다림 ${p.d}`,
      (p) => `Night exposure ${p.e} = walking far from safety facilities ${p.a} + cycling ${p.b} + waiting at the roadside ${p.c} + waiting at stops ${p.d}`,
      (p) => `夜间户外时间 ${p.e} = 远离安全设施的步行 ${p.a} + 骑车 ${p.b} + 路边等候 ${p.c} + 车站等候 ${p.d}`,
      (p) => `夜道の時間 ${p.e} = 安全施設から遠い道の徒歩 ${p.a} + 自転車 ${p.b} + 道路沿いで待つ ${p.c} + 停留所で待つ ${p.d}`],
    xt_cmp_taxi: ['비교: 처음부터 끝까지 택시', 'Compare: taxi all the way', '对比：全程出租车', '比較：最初から最後までタクシー'],
    xt_door_taxi: ['처음부터 끝까지 택시', 'Taxi all the way', '全程出租车', '全区間タクシー'], xt_door_bike: ['처음부터 끝까지 따릉이', 'Seoul Bike all the way', '全程首尔公共自行车', '全区間タルンイ'],
    x_money_taxi: [(p) => `${p.both ? '택시와 따릉이' : '택시비'} 약 <b>${p.w}</b>`, (p) => `${p.both ? 'Taxi + bike' : 'Taxi fare'} about <b>${p.w}</b>`, (p) => `${p.both ? '出租车+自行车' : '出租车费'} 约<b>${p.w}</b>`, (p) => `${p.both ? 'タクシー＋タルンイ' : 'タクシー代'} 約<b>${p.w}</b>`],
    x_money_bike: ['따릉이 1시간권 <b>1,000원</b>', 'Seoul Bike 1-hour pass <b>₩1,000</b>', '首尔公共自行车1小时票 <b>1,000韩元</b>', 'タルンイ1時間券 <b>1,000ウォン</b>'],
    x_ref_transit: ['대중교통', 'public transport only', '仅公共交通', '公共交通のみ'], x_ref_walk: ['도보', 'walking only', '仅步行', '徒歩のみ'],
    x_cmp_none: ['대중교통이나 도보로는 갈 수 없어요.', 'You cannot get there by public transport or on foot.', '无法乘公共交通或步行到达。', '公共交通や徒歩では行けません。'],
    x_cmp: [(p, h) => `<span>${p.ref}${Math.abs(p.dA) < 60 ? h.waGwa(p.ref) : '보다'} ${p.dA >= 60 ? `<b>${h.dur(p.dA)} 일찍 도착</b>` : p.dA <= -60 ? `<span class="bad">${h.dur(-p.dA)} 늦게 도착</span>` : '도착 시간 비슷함'}</span>`,
      (p, h) => (p.dA >= 60 ? `Arrives <b>${h.dur(p.dA)} earlier</b> than ${p.ref}` : p.dA <= -60 ? `Arrives <span class="bad">${h.dur(-p.dA)} later</span> than ${p.ref}` : `Arrives at about the same time as ${p.ref}`),
      (p, h) => `比${p.ref}${p.dA >= 60 ? `<b>早${h.dur(p.dA)}</b>` : p.dA <= -60 ? `<span class="bad">晚${h.dur(-p.dA)}</span>` : '差不多同时'}到达`,
      (p, h) => `${p.ref}より${p.dA >= 60 ? `<b>${h.dur(p.dA)}早く</b>` : p.dA <= -60 ? `<span class="bad">${h.dur(-p.dA)}遅く</span>` : 'ほぼ同時に'}到着`],
    x_fb_bad: [(p) => `${p.what} ${p.none ? '갈 다른 길이 없어요' : `${p.d} 늦어져요`}`, (p) => `${p.what}: ${p.none ? 'there is no other way to go' : `${p.d} later`}`, (p) => `${p.what}：${p.none ? '没有其他路线' : `会晚${p.d}`}`, (p) => `${p.what}：${p.none ? 'ほかに行く方法がありません' : `${p.d}遅れます`}`],
    x_meta: [(p) => `<span>${p.money}</span><span>도보 ${p.m}m</span><span>환승 ${p.n}회</span>${p.p != null ? `<span>따릉이 대여 확률 ${p.p}%</span>` : ''}${p.late ? `<b>${p.late} 늦게 출발 가능</b>` : ''}`,
      (p, h) => `${p.money}, walk ${p.m} m, ${h.pl(p.n, 'transfer', 'transfers')}${p.p != null ? `, chance a bike is there ${p.p}%` : ''}${p.late ? `, <b>you can leave ${p.late} later</b>` : ''}`,
      (p) => `${p.money}，步行 ${p.m}米，换乘${p.n}次${p.p != null ? `，有车概率 ${p.p}%` : ''}${p.late ? `，<b>可晚${p.late}出发</b>` : ''}`,
      (p) => `${p.money}・徒歩 ${p.m}m・乗り換え${p.n}回${p.p != null ? `・自転車がある確率 ${p.p}%` : ''}${p.late ? `・<b>${p.late}遅く出ても大丈夫</b>` : ''}`],
    x_h2: [(p) => `${p.what}를 함께 쓰면${p.s != null ? `<small>계산 ${p.s}초</small>` : ''}`, (p) => `With ${p.what}${p.s != null ? `<small>calculated in ${p.s} s</small>` : ''}`,
      (p) => `搭配${p.what}${p.s != null ? `<small>计算 ${p.s}秒</small>` : ''}`, (p) => `${p.what}を併用すると${p.s != null ? `<small>計算 ${p.s}秒</small>` : ''}`],
    x_note1: ['택시 요금은 서울 중형택시 요금으로 어림한 범위예요(호출료와 통행료 빼고, 기사가 다른 길로 가면 달라져요). 택시를 잡는 데 5분(뒤 차로 이을 때는 10~15분), 차로 이을 때는 주행 시간을 1.15배로 넉넉히 잡았어요. ',
      'Taxi fares are an estimated range based on Seoul mid-size taxi rates (excluding call fees and tolls; the fare changes if the driver takes another road). We allow 5 minutes to get a taxi (10-15 minutes when connecting to a later ride) and add 15% to the driving time when connecting to another ride. ',
      '出租车费是按首尔中型出租车计费估算的范围（不含叫车费和通行费，司机走其他路线时会变化）。打车按5分钟计（衔接后续车辆时按10~15分钟），衔接其他车辆时行驶时间按1.15倍宽裕计算。',
      'タクシー料金はソウルの中型タクシー料金で見積もった範囲です（配車料・通行料を除く。運転手が別の道を通ると変わります）。タクシーをつかまえるのに5分（次の便に乗り継ぐときは10〜15分）、乗り継ぐときは走行時間を1.15倍と余裕を見ています。'],
    x_note2: [(p) => `따릉이는 '2대 이상 있을 확률'이 80% 이상인 대여소만 써요${p.nn ? `(밤 기록 ${p.nn}밤: 휴일 전날 밤은 ${p.he}밤뿐이라 아직 평일 밤과 같게 봐요)` : ''}${p.bike ? '. 술을 마셨다면 타지 마세요(자전거 음주운전도 처벌돼요), 안전모를 쓰세요' : ''}. `,
      (p) => `Seoul Bike only uses stations where the chance of 2 or more bikes is at least 80%${p.nn ? ` (from ${p.nn} nights of records; only ${p.he} were nights before a holiday, so for now they are treated like weekday nights)` : ''}${p.bike ? '. Do not ride if you have been drinking (drunk cycling is also punished by law), and wear a helmet' : ''}. `,
      (p) => `首尔公共自行车只使用"有2辆以上的概率"在80%以上的租赁点${p.nn ? `（夜间记录${p.nn}晚，节假日前夜只有${p.he}晚，暂按工作日夜间处理）` : ''}${p.bike ? '。饮酒后请勿骑车（酒后骑自行车也会受处罚），请戴头盔' : ''}。`,
      (p) => `タルンイは「2台以上ある確率」が80%以上の貸出所だけを使います${p.nn ? `（夜の記録${p.nn}晩、休日前の夜は${p.he}晩しかないため、今は平日の夜と同じに扱います）` : ''}${p.bike ? '。お酒を飲んだら乗らないでください（自転車の飲酒運転も処罰されます）。ヘルメットをかぶってください' : ''}。`],
    x_note3: ['밤길 노출 = 안전시설(CCTV, 비상벨)에서 먼 길 걷기 + 자전거 + 길가나 정류장에서 기다리는 시간(위 \'안심 길\'은 보안등도 보므로 기준이 조금 달라요).',
      'Night exposure = walking far from safety facilities (CCTV, emergency bells) + cycling + time waiting at the roadside or at stops (the “Safer streets” option above also counts streetlights, so its standard is slightly different).',
      '夜间户外时间 = 远离安全设施（监控摄像头、紧急呼叫铃）的步行 + 骑车 + 在路边和车站等候的时间（上方"安心路线"还考虑路灯，标准略有不同）。',
      '夜道の時間 = 安全施設（防犯カメラ・非常ベル）から遠い道の徒歩＋自転車＋道路沿い・停留所で待つ時間（上の「安心ルート」は防犯灯も見るため、基準が少し異なります）。'],
    // 택시와 따릉이 계산 안내(app.js S.xMsg: 한국어 문장을 그대로 키로 씀)
    xm_arrive: ['택시와 따릉이 연계는 출발 시각으로 찾을 때만 계산해요.', 'Taxi and Seoul Bike options are calculated only when you search by departure time.', '出租车和首尔公共自行车联运仅在按出发时间搜索时计算。', 'タクシー・タルンイの組み合わせは出発時刻で探すときだけ計算します。'],
    xm_finding: ['찾는 중…', 'Searching…', '正在查找…', '検索中…'], xm_loading: ['택시와 따릉이 자료를 불러오는 중…(처음 한 번)', 'Loading taxi and Seoul Bike data… (first time only)', '正在加载出租车和首尔公共自行车数据…（仅第一次）', 'タクシー・タルンイのデータを読み込み中…（初回のみ）'],
    xm_nowalk: ['출발지나 도착지 근처에 걷는 길이 없어 계산하지 못했어요.', 'Could not calculate: there is no walking path near the start or destination.', '出发地或目的地附近没有步行道路，无法计算。', '出発地か目的地の近くに歩ける道がないため計算できませんでした。'],
    xm_fail: [(p) => `계산하지 못했어요(${p.m})`, (p) => `Could not calculate (${p.m})`, (p) => `无法计算（${p.m}）`, (p) => `計算できませんでした（${p.m}）`],

    // ---- 결과 머리글과 카드 ----
    h_arrby: [(p) => `${p.t}까지 도착하려면`, (p) => `To arrive by ${p.t}`, (p) => `要在 ${p.t} 前到达`, (p) => `${p.t}までに着くには`],
    h_leaveat: [(p) => `${p.t}<small>에 출발</small>`, (p) => `<small class="pre">Leave at </small>${p.t}`, (p) => `${p.t}<small>出发</small>`, (p) => `${p.t}<small>に出発</small>`],
    h_arrline: [(p) => `${p.dep} 출발 → ${p.arr} 도착, ${p.d}${p.nb}`, (p) => `Leave ${p.dep} → arrive ${p.arr}, ${p.d}${p.nb}`, (p) => `${p.dep} 出发 → ${p.arr} 到达，${p.d}${p.nb}`, (p) => `${p.dep} 発 → ${p.arr} 着・${p.d}${p.nb}`],
    h_arrnone: [(p) => `${p.t}까지 도착하는 대중교통 경로가 없어요`, (p) => `No public transport route arrives by ${p.t}`, (p) => `没有能在 ${p.t} 前到达的公共交通路线`, (p) => `${p.t}までに着く公共交通の経路がありません`],
    h_arrnone2: ['도착 시각을 늦추거나 도보 경로를 확인해 보세요.', 'Try a later arrival time or check the walking route.', '请把到达时间调晚，或查看步行路线。', '到着時刻を遅らせるか、徒歩ルートを確認してください。'],
    l_morning: ['첫차와 아침 운행 기준이에요(막차 안내는 밤 시각에 보여 드려요)', 'Based on first and morning services (last-ride info is shown for night times)', '按首班车和早间运营计算（末班车信息在夜间时段显示）', '始発・朝の運行に基づいています（終電・終バスの案内は夜の時刻で表示します）'],
    h_depk: [(p) => `${p.now ? '지금' : p.t} 출발 기준 ${p.rec ? '추천 경로(따릉이 포함)' : `${p.wf ? '대중교통 ' : ''}최단 시간 경로`}`, (p) => `Leaving ${p.now ? 'now' : `at ${p.t}`}, ${p.rec ? 'recommended route (with Seoul Bike)' : `fastest ${p.wf ? 'public transport ' : ''}route`}`, (p) => `${p.now ? '现在' : p.t} 出发，${p.rec ? '推荐路线（含共享单车）' : `最快${p.wf ? '公共交通' : ''}路线`}`, (p) => `${p.now ? '今' : p.t} 出発・${p.rec ? 'おすすめルート（シェアサイクル利用）' : `${p.wf ? '公共交通の' : ''}最短時間ルート`}`],
    h_depbig: [(p) => `${p.arr}<small>도착 예정</small><small>${p.dep} 출발 추천${p.nb}</small>`, (p) => `<small class="pre">Arrive </small>${p.arr}<small>, leave at ${p.dep} (recommended)${p.nb}</small>`, (p) => `${p.arr}<small>到达，建议 ${p.dep} 出发${p.nb}</small>`, (p) => `${p.arr}<small>着・${p.dep} 発がおすすめ${p.nb}</small>`],
    h_walkfirst: [(p) => `<b>도보로 가면 ${p.t}에 도착해 더 빨라요</b> 도보 ${p.d}, ${p.m}m(아래 '도보' 카드)`, (p) => `<b>Walking gets you there at ${p.t}, which is faster</b>: walk ${p.d}, ${p.m} m (see the “Walk” card below)`,
      (p) => `<b>步行 ${p.t} 到达，更快</b>：步行${p.d}，${p.m}米（见下方"步行"卡片）`, (p) => `<b>歩くと${p.t}に着き、より速いです</b>：徒歩${p.d}・${p.m}m（下の「徒歩」カード）`],
    h_wait: [(p) => `중간에 ${p.d} 대기해야 해요.`, (p) => `You will have to wait ${p.d} on the way.`, (p) => `途中需要等候${p.d}。`, (p) => `途中で${p.d}待つ必要があります。`],
    h_nonek: ['이동 가능한 심야 대중교통 경로가 없습니다.', 'No night public transport route is available.', '没有可用的夜间公共交通路线。', '利用できる深夜の公共交通経路がありません。'],
    h_nonewalk: ['도보 경로를 확인해 보세요.', 'Check the walking route.', '请查看步行路线。', '徒歩ルートを確認してください。'],
    tag_ptfast: ['대중교통 최단 시간', 'Fastest by public transport', '公共交通最快', '公共交通で最速'], tag_fast: ['최단 시간', 'Fastest', '最快', '最速'], tag_subonly: ['지하철만', 'Subway only', '仅地铁', '地下鉄のみ'],
    tag_nbus: ['N버스', 'N bus', 'N路夜班公交', 'Nバス'], tag_fbus: ['반딧불이버스', 'Firefly bus', '萤火虫巴士', 'ホタルバス'], tag_abus: ['자율주행버스', 'Self-driving bus', '自动驾驶巴士', '自動運転バス'], tag_bus: ['일반 버스', 'Regular bus', '普通公交', '一般バス'], tag_lesswalk: ['최소 도보', 'Least walking', '步行最少', '徒歩最少'],
    card_meta: [(p) => `<span>도보 ${p.m}m</span><span>환승 ${p.n}회</span><span>대기 ${p.w}</span>`, (p, h) => `Walk ${p.m} m, ${h.pl(p.n, 'transfer', 'transfers')}, wait ${p.w}`, (p) => `步行 ${p.m}米，换乘${p.n}次，等候${p.w}`, (p) => `徒歩 ${p.m}m・乗り換え${p.n}回・待ち${p.w}`],
    walk_tt: [(p) => `도보 ${p.d}`, (p) => `Walk ${p.d}`, (p) => `步行 ${p.d}`, (p) => `徒歩 ${p.d}`],
    walk_same: [(p, h) => `${p.p}${p.also.length ? `(${p.also.join(', ')}${h.waGwa(p.also[p.also.length - 1])} 같음)` : ''}`, (p) => `${p.p}${p.also.length ? ` (same as ${p.also.join(', ')})` : ''}`,
      (p) => `${p.p}${p.also.length ? `（与${p.also.join('、')}相同）` : ''}`, (p) => `${p.p}${p.also.length ? `（${p.also.join('・')}と同じ）` : ''}`],
    r_show: ['경로 자세히 보기', 'Show route details', '查看路线详情', '経路の詳細を見る'], r_hide: ['경로 접기', 'Hide route details', '收起路线', '経路を閉じる'],
    req_done: ['미충족 수요 요청이 제출되었습니다.', 'Your unmet-demand request has been submitted.', '未满足需求已提交。', '未充足の需要の要望を送信しました。'],
    rq_title: ['미충족 수요 요청: 개인정보 수집 및 이용 동의', 'Unmet-demand request: consent to collection and use of personal information', '提交未满足需求：个人信息收集及使用同意', '未充足の需要の要望：個人情報の収集および利用への同意'],
    rq_lead: ['미충족 수요 요청을 제출하려면 아래와 같이 개인정보 수집 및 이용에 동의해 주세요.', 'To submit the request, please agree to the collection and use of personal information as follows.', '如需提交请求，请同意以下个人信息的收集及使用。', '要望を送るには、次のとおり個人情報の収集および利用に同意してください。'],
    rq_v1: ['필요한 심야 노선과 시간대 파악, 심야버스(N버스) 노선 및 배차의 개선과 통계', 'Finding the night routes and times people need; improving night bus (N bus) routes and schedules, and statistics',
      '了解所需的夜间线路和时段，改善夜班公交（N路）线路及发车安排，以及统计', '必要な深夜の路線と時間帯の把握、深夜バス（Nバス）の路線およびダイヤの改善と統計'],
    rq_v2: ['출발 및 도착 위치(약 250m 단위), 30분 단위 시각, 운행일 유형. 이 기기에만 저장하며 서버로 보내지 않습니다. 기기 정보, IP 정보 등은 수집하지 않습니다.',
      'Start and destination (rounded to about 250 m), time rounded to 30 minutes, and day type. Kept on this device only and not sent to a server. We do not collect device information, IP information or the like.',
      '出发及到达位置（约250米为单位）、以30分钟为单位的时间、运行日类型。只保存在本设备上，不发送到服务器。不收集设备信息、IP信息等。',
      '出発および到着の位置（約250m単位）、30分単位の時刻、運行日の種類。この端末にのみ保存し、サーバーには送信しません。端末情報、IP情報などは収集しません。'],
    rq_v4: ['막차계산기 이용자는 개인정보 수집 및 이용에 대한 동의를 거부할 권리가 있습니다. 다만, 동의를 거부할 경우 미충족 수요 요청이 제출되지 않습니다.',
      'You have the right to refuse consent to the collection and use of personal information. If you refuse, however, the request is not submitted.',
      '末班车计算器用户有权拒绝同意收集和使用个人信息。但拒绝同意时，请求将不会提交。', '終電・終バス計算機の利用者は、個人情報の収集および利用への同意を拒否する権利があります。ただし、同意を拒否した場合、要望は送信されません。'],
    rq_pol: ['<a href="legal/privacy.html">개인정보 처리방침</a>', '<a href="legal/privacy.html">Privacy Policy</a> (Korean only)', '<a href="legal/privacy.html">个人信息处理方针</a>（仅韩文）', '<a href="legal/privacy.html">個人情報処理方針</a>（韓国語のみ）'],
    // '내 위치' 처음 누를 때 위치 이용 동의 창(위치정보법 제18조와 제19조: 약관을 알리고 동의를 받은 뒤 기기 위치를 부름)
    lc_title: ['위치 이용 동의', 'Consent to use your location', '同意使用位置信息', '位置情報の利用への同意'],
    lc_v1: ['출발지를 정하고 가까운 역과 정류장을 찾는 데 씀', 'To set your start point and find nearby stations and stops', '用于设定出发地并查找附近的车站和站点', '出発地を決め、近くの駅と停留所を探すために使用'],
    lc_v2: ['기기의 현재 위치(좌표)', 'Your device\'s current location (coordinates)', '设备的当前位置（坐标）', '端末の現在地（座標）'],
    lc_v3: ['이 기기 안에서만 쓰고 서버로 보내지 않음. 마지막 출발지만 이 기기에 남음', 'Used only on this device and never sent to a server. Only your last start point stays on this device', '仅在本设备内使用，不发送到服务器。本设备只保留最后一次的出发地', 'この端末の中だけで使い、サーバーへ送りません。最後の出発地だけがこの端末に残ります'],
    lc_v4: ['동의하지 않아도 지도나 검색으로 출발지를 정할 수 있음', 'If you don\'t agree, you can still set the start point on the map or by search', '即使不同意，也可以在地图上或通过搜索设定出发地', '同意しなくても、地図や検索で出発地を決められます'],
    lc_k1: ['목적', 'Purpose', '目的', '目的'], lc_k2: ['항목', 'Data', '项目', '項目'], lc_k3: ['보관', 'Storage', '保存', '保存'], lc_k4: ['거부', 'If you refuse', '拒绝', '拒否'],
    lc_pol: ['<a href="legal/location.html">위치기반서비스 이용약관</a>', '<a href="legal/location.html">Location-Based Service Terms</a> (Korean only)', '<a href="legal/location.html">位置服务使用条款</a>（仅韩文）', '<a href="legal/location.html">位置情報サービス利用規約</a>（韓国語のみ）'],
    lc_ok: ['동의하고 내 위치 쓰기', 'Agree and use my location', '同意并使用我的位置', '同意して現在地を使う'],
    rq_ok: ['동의하고 제출', 'Agree and submit', '同意并提交', '同意して送信'], rq_no: ['동의하지 않음', "Don't agree", '不同意', '同意しない'],
    req_blocked: ['이 브라우저는 저장을 막아 두었어요.', 'This browser blocks saving.', '此浏览器禁止保存。', 'このブラウザは保存をブロックしています。'],
    alt_big: [(p) => `큰길 ${p.p}%`, (p) => `main roads ${p.p}%`, (p) => `大路 ${p.p}%`, (p) => `大通り ${p.p}%`],
    alt_stairs: [(p) => `계단과 육교 ${p.n}곳`, (p) => `stairs/overpasses ${p.n}`, (p) => `楼梯和天桥 ${p.n}处`, (p) => `階段・歩道橋 ${p.n}か所`],
    alt_cross: [(p) => `횡단보도 ${p.n}번`, (p) => `crosswalks ${p.n}`, (p) => `人行横道 ${p.n}次`, (p) => `横断歩道 ${p.n}回`],
    alt_d: [(p) => `${Math.abs(p.d)}분 ${p.d > 0 ? '더 걸림' : '단축'}`, (p) => `(${p.s}${p.d} min)`, (p) => `（${p.s}${p.d}分钟）`, (p) => `（${p.s}${p.d}分）`],
    step_cross: ['횡단보도 건너기', 'cross at the crosswalk', '过人行横道', '横断歩道を渡る'], step_stairs: ['계단, 육교, 지하도', 'stairs / overpass / underpass', '楼梯、天桥、地下通道', '階段・歩道橋・地下道'],
    sk_큰길: ['큰길', 'main road', '大路', '大通り'], sk_보행로: ['보행로', 'footpath', '步道', '歩行者道'], sk_골목: ['골목', 'alley', '小巷', '路地'], sk_길: ['', '', '', ''],
    next_sub: [(p) => `, 다음 열차 ${p.l}`, (p) => `, next trains ${p.l}`, (p) => `，后续列车 ${p.l}`, (p) => `・次の列車 ${p.l}`],
    next_bus: [(p) => `, 다음 버스 ${p.l}`, (p) => `, next buses ${p.l}`, (p) => `，后续公交 ${p.l}`, (p) => `・次のバス ${p.l}`],
    last_sub: [', 이 역 막차', ', last train from this station', ', 本站末班车', '・この駅の終電'], last_bus: [', 이 정류장 막차', ', last bus at this stop', ', 本站末班车', '・この停留所の最終バス'],
    ex_nbus: [(p) => `${p.n}개 정류장 이동, 예정 시각${p.hw != null ? `, 배차 약 ${p.hw}분` : ''}${p.nx}`, (p, h) => `${h.pl(p.n, 'stop', 'stops')}, scheduled time${p.hw != null ? `, every ~${p.hw} min` : ''}${p.nx}`,
      (p) => `坐${p.n}站，计划时间${p.hw != null ? `，约${p.hw}分钟一班` : ''}${p.nx}`, (p) => `${p.n}停留所・予定時刻${p.hw != null ? `・約${p.hw}分間隔` : ''}${p.nx}`],
    ex_bus: [(p) => `${p.n}개 정류장 이동, ${p.bt} 버스, 추정 시각(±10분, 10분 일찍 정류장에)${p.nx}`, (p, h) => `${h.pl(p.n, 'stop', 'stops')}, ${p.bt} bus, estimated time (±10 min; be at the stop 10 min early)${p.nx}`,
      (p) => `坐${p.n}站，${p.bt}公交，估算时间（±10分钟，请提前10分钟到站）${p.nx}`, (p) => `${p.n}停留所・${p.bt}バス・推定時刻（±10分、10分早く停留所へ）${p.nx}`],
    ex_sub: [(p) => `${p.n}개 역 이동${p.nx}`, (p, h) => `${h.pl(p.n, 'station', 'stations')}${p.nx}`, (p) => `坐${p.n}站${p.nx}`, (p) => `${p.n}駅${p.nx}`],
    few_from: ['<br><span class="s warn">그냥 지나칠 수 있어요. 버스가 보이면 손을 들어 주세요</span>', '<br><span class="s warn">Buses may pass by; raise your hand when you see yours</span>',
      '<br><span class="s warn">公交车可能不停，看到车请举手示意</span>', '<br><span class="s warn">通過することがあります。バスが見えたら手を挙げてください</span>'],
    few_to: [' <span class="s">(하차 벨을 미리 눌러 주세요)</span>', ' <span class="s">(press the stop bell early)</span>',
      ' <span class="s">（请提前按下车铃）</span>', ' <span class="s">（降車ボタンを早めに押してください）</span>'],
    ride_board: [(p) => `${p.line} ${p.from} 승차${p.w ? ` <span class="s">(대기 ${p.w})</span>` : ''}`, (p) => `${p.line} board at ${p.from}${p.w ? ` <span class="s">(wait ${p.w})</span>` : ''}`,
      (p) => `${p.line} 在${p.from}上车${p.w ? ` <span class="s">（等候${p.w}）</span>` : ''}`, (p) => `${p.line} ${p.from}で乗車${p.w ? ` <span class="s">（待ち${p.w}）</span>` : ''}`],
    ride_alight: [(p) => `${p.to} 하차${p.few}`, (p) => `Get off at ${p.to}${p.few}`, (p) => `在${p.to}下车${p.few}`, (p) => `${p.to}で降車${p.few}`],
    warn_miss: [(p) => `<br><span class="s warn">이 경로는 ${p.d} 더 걸려 ${p.t}에 출발해야 해요. 지금 출발하면 이 차를 놓칠 수 있어요</span>`, (p) => `<br><span class="s warn">This path takes ${p.d} longer, so you need to leave at ${p.t}; if you leave now you may miss this ride</span>`,
      (p) => `<br><span class="s warn">这条路多花${p.d}，需要在 ${p.t} 出发，现在出发可能赶不上这班车</span>`, (p) => `<br><span class="s warn">この道は${p.d}長くかかるため${p.t}に出発する必要があります。今出発するとこの便に乗り遅れるかもしれません</span>`],
    warn_early: [(p) => `<br><span class="s">이 경로는 ${p.d} 일찍(${p.t}) 출발하세요</span>`, (p) => `<br><span class="s">For this path, leave ${p.d} earlier (${p.t})</span>`, (p) => `<br><span class="s">走这条路请提前${p.d}（${p.t}）出发</span>`, (p) => `<br><span class="s">この道なら${p.d}早く（${p.t}）出発してください</span>`],
    note_nostairs: ['<p class="note">역은 엘리베이터나 리프트가 있는 출입구로 안내해요(서울시 지하철역 엘리베이터 위치정보). 역 안 환승 통로의 계단은 아직 반영하지 못했어요.</p>',
      '<p class="note">At stations we guide you to entrances with an elevator or lift (Seoul subway station elevator location data). Stairs in transfer passages inside stations are not reflected yet.</p>',
      '<p class="note">车站会引导至有电梯和升降机的出入口（首尔市地铁站电梯位置信息）。站内换乘通道的楼梯尚未反映。</p>',
      '<p class="note">駅はエレベーター・リフトのある出入口へ案内します（ソウル市地下鉄駅エレベーター位置情報）。駅構内の乗り換え通路の階段はまだ反映していません。</p>'],
    dot_board: [(p) => `${p.line} ${p.t} 승차, ${p.from}`, (p) => `${p.line} board ${p.t}, ${p.from}`, (p) => `${p.line} ${p.t} 上车，${p.from}`, (p) => `${p.line} ${p.t} 乗車・${p.from}`],
    dot_alight: [(p) => `${p.t} 하차, ${p.to}`, (p) => `Get off ${p.t}, ${p.to}`, (p) => `${p.t} 下车，${p.to}`, (p) => `${p.t} 降車・${p.to}`],
    taxi_dot_b: [(p) => `택시 승차 ${p.t}, ${p.at}`, (p) => `Taxi: board ${p.t}, ${p.at}`, (p) => `出租车 ${p.t} 上车，${p.at}`, (p) => `タクシー ${p.t} 乗車・${p.at}`],
    taxi_dot_d: [(p) => `택시 하차 ${p.t}, ${p.at}`, (p) => `${p.t} get out of the taxi, ${p.at}`, (p) => `${p.t} 下出租车，${p.at}`, (p) => `${p.t} タクシーを降りる・${p.at}`],
    bike_tip: ['따릉이 대여소 사이는 직선으로 표시했어요(실제 자전거 경로와 달라요)', 'Seoul Bike: drawn as a straight line between stations (the actual cycling route is different)', '首尔公共自行车：租赁点之间画成直线（实际骑行路线不同）', 'タルンイ：貸出所の間を直線で描いています（実際の自転車ルートとは異なります）'],
    bike_dot_r: [(p) => `따릉이 대여 ${p.t}, ${p.st}`, (p) => `Seoul Bike: rent ${p.t}, ${p.st}`, (p) => `首尔公共自行车 ${p.t} 租车，${p.st}`, (p) => `タルンイ ${p.t} 借りる・${p.st}`],
    bike_dot_t: [(p) => `따릉이 반납 ${p.t}, ${p.st}`, (p) => `${p.t} return, ${p.st}`, (p) => `${p.t} 还车，${p.st}`, (p) => `${p.t} 返却・${p.st}`],
    nb_tip: [(p) => `N버스 ${p.n}${p.ars ? ` ${p.ars}` : ''}`, (p) => `N bus ${p.n}${p.ars ? `, ${p.ars}` : ''}`, (p) => `N路夜班公交 ${p.n}${p.ars ? `，${p.ars}` : ''}`, (p) => `Nバス ${p.n}${p.ars ? `・${p.ars}` : ''}`],
    dow_sat: ['토', 'Sat', '周六', '土'], dow_wd: ['평일', 'Weekday', '工作日', '平日'],

    // ---- 출발 알림(notify.js) ----
    how_device: ['기기 알림', 'device notification', '设备通知', '端末の通知'], how_notify: ['브라우저 알림과 화면 알림', 'browser and on-screen alert', '浏览器通知和页面提醒', 'ブラウザ通知・画面通知'], how_page: ['화면 알림', 'on-screen alert', '页面提醒', '画面通知'],
    ph_sub: [(p) => `지하철로 가려면 ${p.t}까지 출발`, (p) => `Leave by ${p.t} to go by subway`, (p) => `乘地铁请在 ${p.t} 前出发`, (p) => `地下鉄なら${p.t}までに出発`],
    ph_any: [(p) => `버스까지 쓰면 ${p.t}까지 출발`, (p) => `Leave by ${p.t} if you also use buses`, (p) => `加上公交请在 ${p.t} 前出发`, (p) => `バスも使うなら${p.t}までに出発`],
    ph_leave: [(p) => `${p.t} 출발(가장 빠른 길)`, (p) => `Leave at ${p.t} (fastest route)`, (p) => `${p.t} 出发（最快路线）`, (p) => `${p.t} 出発（最速ルート）`],
    exact_msg: ["정확한 시각에 울리려면 기기 설정에서 '알람 및 리마인더'를 허용해 주세요. 허용하지 않으면 몇 분 늦게 울릴 수 있어요.", 'To ring at the exact time, allow “Alarms & reminders” in your device settings. Otherwise it may ring a few minutes late.',
      '要准时提醒，请在设备设置中允许"闹钟和提醒"。否则可能会晚几分钟。', '正確な時刻に鳴らすには、端末の設定で「アラームとリマインダー」を許可してください。許可しないと数分遅れて鳴ることがあります。'],
    open_set: ['설정 열기', 'Open settings', '打开设置', '設定を開く'], nt_btn: ['알림 예약', 'Set alert', '设提醒', 'アラーム予約'],
    nt_on: [(p) => `알림 ${p.t}`, (p) => `Alert ${p.t}`, (p) => `提醒 ${p.t}`, (p) => `アラーム ${p.t}`],
    nt_aria_on: [(p) => `${p.t} 출발 알림: 바꾸거나 끄기`, (p) => `Departure alert at ${p.t}: change or turn off`, (p) => `${p.t} 出发提醒：更改或关闭`, (p) => `${p.t} 出発アラーム：変更・解除`],
    nt_aria: ['출발 알림 예약', 'Set a departure alert', '设置出发提醒', '出発アラームを予約'],
    nt_q: [(p) => `${p.t} 출발: 언제 알려 드릴까요?`, (p) => `Leaving ${p.t}: when should we alert you?`, (p) => `${p.t} 出发，什么时候提醒您？`, (p) => `${p.t} 出発、いつお知らせしますか？`],
    nt_lead: [(p) => `${p.m}분 전(${p.t})`, (p) => `${p.m} min before (${p.t})`, (p) => `提前${p.m}分钟（${p.t}）`, (p) => `${p.m}分前（${p.t}）`],
    nt_off: ['알림 끄기', 'Turn off alert', '关闭提醒', 'アラームを解除'],
    nt_none: ['이미 지났거나 곧 출발할 시각이라 예약할 수 없어요.', 'This time has passed or is too soon, so an alert cannot be set.', '时间已过或即将出发，无法设置提醒。', 'すでに過ぎたか出発直前のため予約できません。'],
    nt_h_dev: ['기기 알림으로 예약해요(앱을 닫아도 울려요).', 'Set as a device notification (it rings even if the app is closed).', '以设备通知设置（关闭应用也会响）。', '端末の通知で予約します（アプリを閉じても鳴ります）。'],
    nt_h_ok: ['이 창(앱)을 열어 두면 브라우저 알림과 화면 알림으로 알려 드려요.', 'Keep this window (app) open and we will alert you with a browser notification and an on-screen alert.', '保持此窗口（应用）打开，将通过浏览器通知和页面提醒通知您。', 'このウィンドウ（アプリ）を開いておくと、ブラウザ通知と画面通知でお知らせします。'],
    nt_h_def: ['이 창(앱)을 열어 두어야 울려요. 브라우저 알림을 허용하면 다른 창을 보고 있어도 알려 드려요.', 'It only rings while this window (app) is open. If you allow browser notifications, we can alert you even while you are looking at another window.',
      '只有在此窗口（应用）打开时才会响。允许浏览器通知后，即使在看其他窗口也能提醒您。', 'このウィンドウ（アプリ）を開いている間だけ鳴ります。ブラウザ通知を許可すると、別のウィンドウを見ていてもお知らせします。'],
    nt_h_page: [(p) => `이 창(앱)을 열어 두어야 화면에 알려 드려요${p.denied ? '(이 브라우저는 알림을 막아 두었어요)' : ''}.`, (p) => `We can only alert you on screen while this window (app) is open${p.denied ? ' (this browser blocks notifications)' : ''}.`,
      (p) => `只有在此窗口（应用）打开时才会在页面上提醒${p.denied ? '（此浏览器已禁止通知）' : ''}。`, (p) => `このウィンドウ（アプリ）を開いている間だけ画面でお知らせします${p.denied ? '（このブラウザは通知をブロックしています）' : ''}。`],
    nt_offed: ['알림을 껐어요.', 'Alert turned off.', '已关闭提醒。', 'アラームを解除しました。'], nt_past: ['이미 지난 시각이에요.', 'That time has already passed.', '该时间已过。', 'すでに過ぎた時刻です。'],
    nt_set: [(p) => `${p.t}에 알려 드릴게요(출발 ${p.lead}분 전, ${p.how}).`, (p) => `We will alert you at ${p.t} (${p.lead} min before departure, ${p.how}).`, (p) => `将在 ${p.t} 提醒您（出发前${p.lead}分钟，${p.how}）。`, (p) => `${p.t}にお知らせします（出発${p.lead}分前・${p.how}）。`],
    nt_keep: [' 이 창(앱)을 열어 두세요.', ' Keep this window (app) open.', ' 请保持此窗口（应用）打开。', ' このウィンドウ（アプリ）を開いたままにしてください。'],
    nt_title: [(p) => `출발 ${p.m}분 전이에요`, (p) => `${p.m} min until departure`, (p) => `距出发还有${p.m}分钟`, (p) => `出発${p.m}分前です`],
    nt_go: ['지금 출발하세요', 'Leave now', '现在出发', '今すぐ出発してください'], nt_exact_ok: ['정확한 시각에 울리도록 허용했어요.', 'Exact-time alerts are allowed.', '已允许准时提醒。', '正確な時刻に鳴るよう許可しました。'],
    ok: ['확인', 'OK', '确定', 'OK'], nt_list: ['출발 알림', 'Departure alerts', '出发提醒', '出発アラーム'], nt_done: ['알렸어요', 'Alerted', '已提醒', '通知済み'],
    nt_item: [(p) => `출발 ${p.lead}분 전, ${p.how}`, (p) => `${p.lead} min before departure, ${p.how}`, (p) => `出发前${p.lead}分钟，${p.how}`, (p) => `出発${p.lead}分前・${p.how}`],
    nt_rm: ['삭제', 'Remove', '删除', '削除'], nt_cancel: ['취소', 'Cancel', '取消', 'キャンセル'],
    nt_note: ['이 창(앱)을 열어 두어야 울려요. 휴대폰 화면이 꺼지거나 브라우저가 쉬면 늦게 울릴 수 있어요.', 'It only rings while this window (app) is open. It may ring late if the phone screen turns off or the browser goes to sleep.',
      '只有在此窗口（应用）打开时才会响。手机屏幕关闭或浏览器休眠时可能会延迟。', 'このウィンドウ（アプリ）を開いている間だけ鳴ります。スマホの画面が消えたりブラウザが休止すると遅れて鳴ることがあります。'],

    // ---- 익명 검색 기록(anonlog.js) ----
    an_what: ["출발 및 도착 동, 30분 단위 시각, 밤 유형, 고른 수단만 보내요. 위치 좌표나 기기 정보는 보내지 않고, '내 위치'에서 찾으면 출발 동도 보내지 않아요",
      'We only send the start and destination neighborhoods (dong), the time rounded to 30 minutes, the night type and the modes you chose. We never send location coordinates or device information, and if you search from “My location” we do not send the start neighborhood either',
      '只发送出发和到达的洞、以30分钟为单位的时间、夜间类型和所选交通方式。不发送位置坐标和设备信息；从"我的位置"搜索时，连出发地的洞也不发送',
      '送るのは出発・到着の洞、30分単位の時刻、夜の種類、選んだ交通手段だけです。位置座標や端末情報は送らず、「現在地」から検索した場合は出発地の洞も送りません'],
    an_q: ['검색 기록 수집 및 이용 동의 (선택)', 'Consent to collection and use of search history (optional)', '搜索记录收集及使用同意（可选）', '検索履歴の収集および利用への同意（任意）'],
    an_lead: ['막차계산기는 심야 대중교통 운영 개선을 위해 아래와 같이 검색 기록을 수집 및 이용하고자 합니다.', 'To improve late-night public transport, the Last Ride Calculator would like to collect and use your search history as follows.',
      '为改善深夜公共交通运营，末班车计算器拟按以下方式收集和使用搜索记录。', '深夜の公共交通の運営改善のため、終電・終バス計算機は次のとおり検索履歴を収集および利用します。'],
    an_k1: ['수집 및 이용 목적', 'Purpose of collection and use', '收集及使用目的', '収集および利用の目的'],
    an_v1: ['심야버스(N버스) 노선 및 배차의 개선과 통계', 'Improving night bus (N bus) routes and schedules, and statistics', '改善夜班公交（N路）线路及发车安排，以及统计', '深夜バス（Nバス）の路線およびダイヤの改善と統計'],
    an_k2: ['수집 항목', 'Items collected', '收集项目', '収集する項目'],
    an_v2: ['출발 및 도착 행정동, 30분 단위 시각 등. 위치 좌표, 기기 정보, IP 정보 등은 수집하지 않습니다.',
      'Start and destination neighborhoods (dong), time rounded to 30 minutes, and similar. We do not collect location coordinates, device information, IP information or the like.',
      '出发及到达的行政洞、以30分钟为单位的时间等。不收集位置坐标、设备信息、IP信息等。', '出発および到着の行政洞、30分単位の時刻など。位置座標、端末情報、IP情報などは収集しません。'],
    an_k3: ['보유 및 이용 기간', 'Retention', '保存和使用期限', '保有・利用期間'],
    an_v3: ['기록 수집일로부터 90일 뒤 파기 혹은 목적 달성 후 즉시 파기', 'Destroyed 90 days after collection, or as soon as the purpose is met', '自收集之日起90天后销毁，或在目的达成后立即销毁', '収集日から90日後に破棄、または目的達成後すぐに破棄'],
    an_k4: ['동의 거부 권리 및 불이익', 'Right to refuse', '拒绝同意的权利及影响', '同意を拒否する権利と不利益'],
    an_v4: ['막차계산기 이용자는 개인정보 수집 및 이용에 대한 동의를 거부할 권리가 있습니다. 다만, 동의를 거부할 경우 귀하의 이동 수요가 차기 버스 배차에 활용되지 않을 수 있습니다.',
      'You have the right to refuse consent to the collection and use of personal information. If you refuse, however, your travel demand may not be used in future bus scheduling.',
      '末班车计算器用户有权拒绝同意收集和使用个人信息。但拒绝同意时，您的出行需求可能不会用于今后的公交发车安排。',
      '終電・終バス計算機の利用者は、個人情報の収集および利用への同意を拒否する権利があります。ただし、同意を拒否した場合、お客様の移動需要が今後のバスのダイヤに活用されないことがあります。'],
    an_s: ['<a href="legal/privacy.html">개인정보 처리방침</a>', '<a href="legal/privacy.html">Privacy Policy</a> (Korean only)', '<a href="legal/privacy.html">个人信息处理方针</a>（仅韩文）', '<a href="legal/privacy.html">個人情報処理方針</a>（韓国語のみ）'],
    an_on: ['동의', 'Agree', '同意', '同意する'], an_off: ['동의하지 않음', "Don't agree", '不同意', '同意しない'], an_aria: ['검색 기록 보내기', 'Send search history', '发送搜索记录', '検索履歴を送る'],
    an_lbl: [' 검색 기록 보내기', ' Send search history', ' 发送搜索记录', ' 検索履歴を送る'],
    an_line: [(p) => `${p.on ? `(켬) ${p.w}${p.n ? `(이 기기에 ${p.n}건)` : ''}.` : ''}`, (p) => `${p.on ? `(On) ${p.w}${p.n ? ` (${p.n} on this device)` : ''}.` : ''}`,
      (p) => `${p.on ? `（开启）${p.w}${p.n ? `（本设备${p.n}条）` : ''}。` : ''}`, (p) => `${p.on ? `（オン）${p.w}${p.n ? `（この端末に${p.n}件）` : ''}。` : ''}`],

    // ---- 쓰지 않는 문구(선택 모듈용, 버스 위치) ----
    bp_hide: ['버스 위치 끄기', 'Hide buses', '隐藏公交位置', 'バス位置を隠す'],
    bp_show: ['버스 위치 보기', 'Show buses', '显示公交位置', 'バス位置を表示'],
    bp_offtx: ['버스 위치 꺼짐', 'Bus positions off', '公交位置已关闭', 'バス位置オフ'],
    bp_load: ['버스 위치를 불러오는 중…', 'Loading bus positions…', '正在加载公交位置…', 'バス位置を読み込み中…'],
    bp_err: ['버스 위치 자료를 읽지 못했어요', 'Could not load bus positions', '无法加载公交位置', 'バス位置を読み込めませんでした'],
    bp_out: [(p) => `이 시각에는 기록한 버스 위치가 없어요(기록 ${p.a}~${p.b})`, (p) => `No recorded bus positions at this time (recorded ${p.a}-${p.b})`, (p) => `该时间没有记录的公交位置（记录 ${p.a}-${p.b}）`, (p) => `この時刻に記録したバス位置はありません（記録 ${p.a}〜${p.b}）`],
    bp_replay: [(p) => `${p.l} 위치, 기록한 밤 재생(실시간 아님)`, (p) => `${p.l} positions, recorded-night replay (not live)`, (p) => `${p.l} 位置，记录之夜回放（非实时）`, (p) => `${p.l} の位置、記録した夜の再生（リアルタイムではありません）`],
    bp_live: [(p) => `${p.l} 실시간 위치`, (p) => `${p.l} live positions`, (p) => `${p.l} 实时位置`, (p) => `${p.l} リアルタイム位置`],
    bp_srv_rep: [(p) => `${p.l} 위치: 서버가 기록한 밤 재생(실시간 아님)`, (p) => `${p.l} positions: server replay of a recorded night (not live)`, (p) => `${p.l} 位置：服务器回放记录之夜（非实时）`, (p) => `${p.l} の位置：サーバーによる記録した夜の再生（リアルタイムではありません）`],
    bp_miss: [(p) => `기록한 위치 없음: ${p.l}`, (p) => `No recorded positions: ${p.l}`, (p) => `无记录位置：${p.l}`, (p) => `記録した位置なし：${p.l}`],
    bp_cnt: [(p) => `차 ${p.n}대`, (p) => `${p.n} bus${p.n === 1 ? '' : 'es'}`, (p) => `${p.n}辆`, (p) => `${p.n}台`],
    bp_tip_rep: [(p) => `${p.l} ${p.n}호차, 기록한 밤 위치`, (p) => `${p.l} bus ${p.n}, recorded-night position`, (p) => `${p.l} ${p.n}号车，记录之夜位置`, (p) => `${p.l} ${p.n}号車、記録した夜の位置`],
    bp_tip_hold: [(p) => `${p.l} ${p.n}호차, 마지막 기록 위치`, (p) => `${p.l} bus ${p.n}, last recorded spot (no new position)`, (p) => `${p.l} ${p.n}号车，最后记录位置（无新位置）`, (p) => `${p.l} ${p.n}号車、最後に記録した位置（新しい位置なし）`],
    bp_tip_live: [(p) => `${p.l}${p.last ? ', 막차' : ''}${p.crowd ? `, ${p.crowd}` : ''}`, (p) => `${p.l}${p.last ? ', last bus' : ''}${p.crowd ? `, ${p.crowd}` : ''}`, (p) => `${p.l}${p.last ? '，末班车' : ''}${p.crowd ? `，${p.crowd}` : ''}`, (p) => `${p.l}${p.last ? '、終バス' : ''}${p.crowd ? `、${p.crowd}` : ''}`],
    bp_about: ['고른 경로에서 타는 버스 노선의 차 위치예요. 서버가 실시간 위치를 주지 않으면 기록한 밤(일반 버스는 막차 시간대만)의 같은 시각 위치를 다시 보여 줘요.', 'Positions of buses on the routes in your chosen trip. Without a live server feed, this replays the same clock time on a recorded night (N buses every 30 s; regular buses only around their last runs).', '所选路线中公交线路的车辆位置。没有服务器实时数据时，回放记录之夜同一时刻的位置（N公交每30秒，普通公交仅末班时段）。', '選んだ経路で乗るバス路線の車両位置です。サーバーのリアルタイム位置がない場合は、記録した夜の同じ時刻の位置を再生します（Nバスは30秒間隔、一般バスは終バス時間帯のみ）。'],
    // ---- 혼잡도, 노선 보기(app.js) ----
    cr_3: ['여유', 'not crowded', '宽松', '空いている'], cr_4: ['보통', 'moderate', '一般', '普通'], cr_5: ['혼잡', 'crowded', '拥挤', '混雑'],
    cr_6: ['매우혼잡', 'very crowded', '非常拥挤', '大変混雑'], cr_full: ['만차', 'full', '满员', '満車'],
    ln_tip: ['노선 보기', 'View route', '查看线路', '路線を見る'],
    ln_close: ['노선 닫기', 'Close route', '关闭线路', '路線を閉じる'],
    ln_board: ['승차', 'Board', '上车', '乗車'],
    ln_alight: ['하차', 'Get off', '下车', '降車'],
    ln_n: [(p) => `${p.sub ? '역' : '정류장'} ${p.n}개`, (p) => `${p.n} ${p.sub ? 'stations' : 'stops'}`, (p) => `${p.n}个${p.sub ? '站' : '车站'}`, (p) => `${p.sub ? '駅' : '停留所'} ${p.n}か所`],
    crowd_hist: [(p) => `과거 해당 시각 버스 혼잡도: ${p.l}`, (p) => `Past bus crowding at this hour: ${p.l}`, (p) => `以往该时段公交拥挤度：${p.l}`, (p) => `過去の同時刻のバス混雑度：${p.l}`],
    crowd_full: [(p) => `만차 ${p.n}회`, (p) => `full ${p.n}×`, (p) => `满员${p.n}次`, (p) => `満車${p.n}回`],
    crowd_title: [(p) => `지난 ${p.he ? '휴일 전날 밤' : '평일 밤'} ${p.n}번의 버스 위치 기록(서울시 버스위치정보)에서 이 노선 차의 혼잡도 비율`, (p) => `Share of crowding levels for this route in bus-position records from ${p.n} past ${p.he ? 'nights before a holiday' : 'weeknights'} (Seoul bus location data)`,
      (p) => `过去${p.n}个${p.he ? '节假日前夜' : '平日夜晚'}的公交位置记录（首尔公交位置信息）中该线路的拥挤程度比例`, (p) => `過去${p.n}回の${p.he ? '休日前夜' : '平日夜'}のバス位置記録（ソウル市バス位置情報）でのこの路線の混雑度の割合`],
    // 쓰지 않는 문구(선택 모듈용): 차 안 인원 80% 범위
    fc_line: [(p) => `붐빔 예보: 차 안 ${p.lo === p.hi ? p.hi : `${p.lo}~${p.hi}`}명`, (p) => `Crowding forecast: ${p.lo === p.hi ? p.hi : `${p.lo}-${p.hi}`} on board`,
      (p) => `拥挤预报：车内${p.lo === p.hi ? p.hi : `${p.lo}~${p.hi}`}人`, (p) => `混雑予報：車内${p.lo === p.hi ? p.hi : `${p.lo}〜${p.hi}`}人`],
    fc_title: [(p) => `예보라 실제와 다를 수 있어요. 이 정류소를 떠날 때 차 한 대 안의 인원이고, 10번 중 8번쯤 이 범위예요(${p.to}까지 기록 중 같은 요일 밤 16번으로 냄)`,
      (p) => `A forecast, so it may differ from reality: people on one bus as it leaves this stop; about 8 nights in 10 fall in this range (from the last 16 same-weekday nights recorded up to ${p.to})`,
      (p) => `这是预报，可能与实际不同：车辆离开本站时一辆车内的人数，约10次中有8次在此范围内（根据截至${p.to}记录中同一星期几的16个夜晚得出）`,
      (p) => `予報のため実際と異なる場合があります。この停留所を出るときのバス1台の車内人数で、10回中8回ほどがこの範囲です（${p.to}までの記録のうち同じ曜日の夜16回から算出）`],
    ar_live: [(p) => `실시간 ${p.l} 뒤 도착`, (p) => `Live: arrives in ${p.l}`, (p) => `实时：${p.l}后到达`, (p) => `リアルタイム：${p.l}後に到着`],
    ar_min: [(p) => (p.m ? `${p.m}분` : '곧'), (p) => (p.m ? `${p.m} min` : 'moments'), (p) => (p.m ? `${p.m}分钟` : '马上'), (p) => (p.m ? `${p.m}分` : 'まもなく')],
    ar_title: ['N버스 위치 기록으로 본, 이 차편이 이 정류장 근처를 지난 시각(10~90%)', 'When this bus actually passed near this stop, from N bus location records (10-90%)', '根据N路夜班公交位置记录，这班车经过本站附近的时间（10~90%）', 'Nバスの位置記録から見た、この便がこの停留所付近を通過した時刻（10〜90%）'],
    ar_range: [(p) => `버스 도착 예상 ${p.lo}~${p.hi}`, (p) => `Expected bus arrival ${p.lo}-${p.hi}`, (p) => `预计公交到达 ${p.lo}~${p.hi}`, (p) => `バス到着予想 ${p.lo}〜${p.hi}`],
    ar_first: [(p) => '첫 통과 ', (p) => 'First pass ', (p) => '首次经过 ', (p) => '最初の通過 '],

    // ---- 시 경계 환승(boundary.js, boundary.html) ----
    btitle: ['시 경계 환승 안내: 올빼미랩', 'City-border transfers: Owl Lab', '市界换乘指南：Owl Lab', '市境乗り換え案内：Owl Lab'],
    bh1: [null, 'City-border transfers', '市界换乘指南', '市境乗り換え案内'],
    bsub: [null, 'When you ride an N bus to the Seoul city border (pilot hubs Namtaeryeong and Bokjeong, plus N bus stops near the border) and change to a Gyeonggi bus, this shows when the next Gyeonggi bus comes and whether you missed the last one. Gyeonggi bus times are estimates. <a href="index.html">Back to the Last Ride Calculator</a>',
      '乘N路夜班公交到首尔市界（试点 Namtaeryeong、Bokjeong 以及靠近市界的N路夜班公交站）换乘京畿道公交时，显示下一班京畿道公交何时来、是否错过了末班车。京畿道公交时间为估算。<a href="index.html">返回末班车计算器</a>',
      'Nバスでソウルの市境（モデル拠点 Namtaeryeong・Bokjeong と市境に近いNバス停）まで来て京畿道のバスに乗り換えるとき、次の京畿道バスがいつ来るか、最終バスを逃したかを示します。京畿道バスの時刻は推定です。<a href="index.html">終電・終バス計算機に戻る</a>'],
    bform: [null, 'Hub, night, time', '枢纽、夜间、时间', '拠点・夜・時刻'],
    bl_hub: [null, 'Hub', '枢纽', '拠点'], bhub: [null, 'Border hub', '边界枢纽', '境界拠点'], bl_night: [null, 'Night', '夜间', '夜'], bnt: [null, 'Night type', '夜间类型', '夜の種類'],
    bwd: [null, 'Weekday night', '工作日夜间', '平日の夜'], bhe: [null, 'Night before a holiday', '节假日前夜', '休日前の夜'],
    bdate: [null, 'Night date (uses that day’s timetable)', '夜间日期（选择后用当天时刻表）', '夜の日付（選ぶとその日の時刻表）'], btonight: [null, 'Tonight', '今晚', '今夜'],
    bl_time: [null, 'Arrival', '到达时间', '到着時刻'], btime: [null, 'Time the N bus reaches the hub', 'N路夜班公交到达枢纽的时间', 'Nバスが拠点に着く時刻'], bclear: [null, 'Clear', '清除', 'クリア'],
    bl_city: [null, 'Going to', '去往', '行き先'], bcity: [null, 'City or county', '市、郡', '市・郡'],
    b_wd: ['평일 밤', 'weekday night', '工作日夜间', '平日の夜'], b_he: ['휴일 전날 밤', 'night before a holiday', '节假日前夜', '休日前の夜'],
    b_label: [(p) => `${p.md} 밤(${p.he ? '휴일 전날 밤' : '평일 밤'})`, (p) => `Night of ${p.md} (${p.he ? 'night before a holiday' : 'weekday night'})`, (p) => `${p.md} 夜间（${p.he ? '节假日前夜' : '工作日夜间'}）`, (p) => `${p.md}の夜（${p.he ? '休日前の夜' : '平日の夜'}）`],
    b_days: [(p) => `경기 버스 막차는 ${p.d0}${p.h0} ${p.g0}, 아침 첫차는 ${p.d1}${p.h1} ${p.g1} 시각표`, (p) => `Gyeonggi buses: last bus on the ${p.d0}${p.h0} ${p.g0} timetable, first bus on the ${p.d1}${p.h1} ${p.g1} timetable`,
      (p) => `京畿道公交：末班车按 ${p.d0}${p.h0} ${p.g0}时刻表，早上首班车按 ${p.d1}${p.h1} ${p.g1}时刻表`, (p) => `京畿道バス：最終便は${p.d0}${p.h0} ${p.g0}、朝の始発は${p.d1}${p.h1} ${p.g1}の時刻表`],
    b_he_label: ['휴일 전날 밤(금요일 밤으로 봄)', 'Night before a holiday (treated as a Friday night)', '节假日前夜（按周五晚上计）', '休日前の夜（金曜の夜として計算）'],
    b_he_days: ['경기 버스 막차는 금요일(평일), 아침 첫차는 토요일 시각표', 'Gyeonggi buses: last bus on the Friday (weekday) timetable, first bus on the Saturday timetable', '京畿道公交：末班车按周五（工作日）时刻表，早上首班车按周六时刻表', '京畿道バス：最終便は金曜（平日）、朝の始発は土曜の時刻表'],
    b_wd_label: ['평일 밤', 'Weekday night', '工作日夜间', '平日の夜'],
    b_wd_days: ['경기 버스 막차와 아침 첫차 모두 평일 시각표', 'Gyeonggi buses: both the last bus and the first bus use the weekday timetable', '京畿道公交：末班车和早上首班车都按工作日时刻表', '京畿道バス：最終便・朝の始発とも平日の時刻表'],
    g_평일: ['평일', 'weekday', '工作日', '平日'], g_토요일: ['토요일', 'Saturday', '周六', '土曜'], g_일요일: ['일요일', 'Sunday', '周日', '日曜'], g_공휴일: ['공휴일', 'public holiday', '公休日', '祝日'],
    wd_: ['일월화수목금토', ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'], '日一二三四五六', '日月火水木金土'],
    b_seoulbus: ['서울 버스', 'Seoul bus', '首尔公交', 'ソウルのバス'], b_gbus: [(p) => `경기 ${p.t}버스`, (p) => `Gyeonggi ${p.t ? `${p.t} ` : ''}bus`, (p) => `京畿道${p.t}公交`, (p) => `京畿道${p.t}バス`],
    b_inc_api: ['인천 버스 시각 자료는 아직 없어요.', 'Incheon bus times are not available yet.',
      '暂无仁川公交时刻数据。', '仁川バスの時刻データはまだありません。'],
    b_gtype: [(p) => `경기 ${p.t}`, (p) => `Gyeonggi ${p.t}`, (p) => `京畿道 ${p.t}`, (p) => `京畿道 ${p.t}`],
    b_nbus: ['서울 N버스', 'Seoul N bus', '首尔N路夜班公交', 'ソウルNバス'],
    b_est: [(p) => `추정 ±${p.u}분`, (p) => `est. ±${p.u} min`, (p) => `估算 ±${p.u}分钟`, (p) => `推定 ±${p.u}分`], b_sched: ['시각표 그대로', 'as timetabled', '按时刻表', '時刻表どおり'],
    b_now: ['곧 도착', 'comes right away', '马上来', 'すぐ来る'],
    b_wait: [(p) => `${p.ex ? '' : '약 '}${p.d} 대기`, (p) => `wait ${p.ex ? '' : '~'}${p.d}`, (p) => `${p.ex ? '' : '约'}等${p.d}`, (p) => `${p.ex ? '' : '約'}${p.d}待ち`],
    b_first: ['첫차', 'first bus', '首班车', '始発'], b_running: ['다니는 중', 'running', '运营中', '運行中'],
    b_every: [(p) => `${p.h}분 간격`, (p) => `every ${p.h} min`, (p) => `每${p.h}分钟`, (p) => `${p.h}分間隔`], b_tight: ['아슬아슬', 'tight', '时间紧', 'ぎりぎり'],
    b_from: [(p) => `${p.s}에서, ${p.d}`, (p) => `from ${p.s}, ${p.d}`, (p) => `在${p.s}，${p.d}`, (p) => `${p.s}から・${p.d}`],
    b_toward: [(p) => `${p.d} 방면`, (p) => `toward ${p.d}`, (p) => `开往${p.d}方向`, (p) => `${p.d}方面`],
    b_rtoward: [(p) => `${p.no}(${p.d} 방면)`, (p) => `${p.no} (toward ${p.d})`, (p) => `${p.no}（开往${p.d}方向）`, (p) => `${p.no}（${p.d}方面）`],
    b_to_near: ['도착지 근처로 가는', 'going near your destination', '开往目的地附近的', '目的地の近くへ行く'], b_to_city: [(p) => `${p.c} 가는`, (p) => `going to ${p.c}`, (p) => `开往${p.c}的`, (p) => `${p.c}へ行く`],
    b_to_out: ['서울 밖으로 가는', 'going outside Seoul', '开往首尔以外的', 'ソウルの外へ行く'],
    b_k: [(p) => `${p.label}, ${p.hub}, ${p.to} 버스 ${p.n}개`, (p) => `${p.label}, ${p.hub}, ${p.n} buses ${p.to}`, (p) => `${p.label}，${p.hub}，${p.to}公交 ${p.n}条`, (p) => `${p.label}・${p.hub}・${p.to}バス ${p.n}路線`],
    b_nonb: [(p) => `${p.label}에 ${p.hub}에 도착하는 N버스가 없어요.`, (p) => `No N bus reaches ${p.hub} (${p.label}).`, (p) => `${p.label}没有到达${p.hub}的N路夜班公交。`, (p) => `${p.label}に${p.hub}へ着くNバスはありません。`],
    b_big: [(p) => `${p.lines} ${p.n}번 도착 <small>${p.a}~${p.b}</small>`, (p) => `${p.lines} ${p.n} arrivals <small>${p.a}-${p.b}</small>`, (p) => `${p.lines} 到达${p.n}班 <small>${p.a}~${p.b}</small>`, (p) => `${p.lines} ${p.n}便到着 <small>${p.a}〜${p.b}</small>`],
    b_nogb: ['밤에 탈 수 있는 경기 버스가 없어요.', 'There are no Gyeonggi buses you can take at night.', '夜间没有可乘坐的京畿道公交。', '夜に乗れる京畿道バスはありません。'],
    b_last: [(p) => `밤 막차 ${p.b} <b>${p.t}</b>${p.early ? `, 첫 N버스(${p.f})보다 <b>${p.d}</b> 먼저 끊겨요` : ''}`, (p) => `Last bus at night ${p.b} <b>${p.t}</b>${p.early ? `, which stops running <b>${p.d}</b> before the first N bus (${p.f})` : ''}`,
      (p) => `夜间末班车 ${p.b} <b>${p.t}</b>${p.early ? `，比首班N路夜班公交（${p.f}）早<b>${p.d}</b>停运` : ''}`, (p) => `夜の最終バス ${p.b} <b>${p.t}</b>${p.early ? `、最初のNバス（${p.f}）より<b>${p.d}</b>早く終わります` : ''}`],
    b_firstm: [(p) => `아침 첫차 ${p.b} <b>${p.t}</b>`, (p) => `First bus in the morning ${p.b} <b>${p.t}</b>`, (p) => `早上首班车 ${p.b} <b>${p.t}</b>`, (p) => `朝の始発 ${p.b} <b>${p.t}</b>`],
    b_nightr: [(p) => `심야 운행 노선 ${p.l}`, (p) => `Routes running in the middle of the night ${p.l}`, (p) => `深夜运营的线路 ${p.l}`, (p) => `深夜に走る路線 ${p.l}`],
    b_nonight: ['00~06시에 운행하는 경기 버스는 없어요.', 'No Gyeonggi buses run between 00:00 and 06:00.', '00~06点没有运营的京畿道公交。', '0〜6時に走る京畿道バスはありません。'],
    b_soon: [(p) => `30분 안에 다음 차가 오는 도착 <b>${p.s}</b>번 / ${p.n}번`, (p) => `Arrivals with a connecting bus within 30 min: <b>${p.s}</b> of ${p.n}`, (p) => `30分钟内有下一班车的到达：<b>${p.s}</b>次 / 共${p.n}次`, (p) => `30分以内に次の車が来る到着 <b>${p.s}</b>回 / ${p.n}回`],
    b_worst: [(p) => `, 가장 오래 기다리는 때 <b>${p.d}</b>(${p.t} 도착 → ${p.r})`, (p) => `, longest wait <b>${p.d}</b> (arrive ${p.t} → ${p.r})`, (p) => `，最长等候 <b>${p.d}</b>（${p.t} 到达 → ${p.r}）`, (p) => `・最も長く待つとき <b>${p.d}</b>（${p.t} 着 → ${p.r}）`],
    b_th_arr: ['N버스 도착', 'N bus arrives', 'N路夜班公交到达', 'Nバス到着'], b_th_opt: ['갈아탈 차(빠른 순)', 'Connecting buses (soonest first)', '可换乘的车（按先后）', '乗り換える車（早い順）'], b_th_miss: ['놓친 막차', 'Missed last bus', '错过的末班车', '逃した最終バス'],
    b_afrom: [(p) => `${p.f}에서, ${p.al}`, (p) => `from ${p.f}, ${p.al}`, (p) => `从${p.f}出发，${p.al}`, (p) => `${p.f}から・${p.al}`],
    b_nomorn: ['아침까지 없음', 'none until morning', '到早上都没有', '朝までなし'], b_mlbl: ['놓친 막차 ', 'Missed last bus ', '错过的末班车 ', '逃した最終バス '],
    b_late: [(p) => `${p.d}, ${p.l < 60 ? '1분 안쪽으로' : p.ld} 늦게 도착`, (p) => `${p.d}, arrives ${p.l < 60 ? 'less than 1 min' : p.ld} too late`, (p) => `${p.d}，晚到${p.l < 60 ? '不到1分钟' : p.ld}`, (p) => `${p.d}・${p.l < 60 ? '1分以内' : p.ld}遅れて着く`],
    b_arrnote: ['N버스에서 내려 타는 곳까지 걷는 시간을 더했어요. 아슬아슬 = 갈아탈 여유 3분이 없거나 추정 폭 안이라 놓칠 수도 있는 차.', 'Includes the walk from where the N bus stops to the boarding point. Tight = less than the 3-minute transfer margin, or within the estimate range, so you might miss it.',
      '已加上从N路夜班公交下车处步行到上车点的时间。时间紧 = 没有3分钟换乘余量，或在估算误差范围内，可能赶不上的车。', 'Nバスを降りて乗り場まで歩く時間を加えています。ぎりぎり = 乗り換えの余裕3分がないか推定幅の中で、乗り遅れるかもしれない車。'],
    b_th_r: ['노선', 'Route', '线路', '路線'], b_th_go: ['가는 곳', 'Goes to', '去往', '行き先'], b_th_at: ['타는 곳', 'Boarding point', '上车点', '乗り場'], b_th_last: ['밤 막차', 'Last at night', '夜间末班', '夜の最終'], b_th_first: ['아침 첫차', 'First in morning', '早上首班', '朝の始発'], b_th_hw: ['배차', 'Interval', '间隔', '間隔'],
    b_nh: [(p) => `, ${p.s}에서 내리면 도착지까지 ${p.m}m`, (p) => `, get off at ${p.s}: ${p.m} m to your destination`, (p) => `，在${p.s}下车，距目的地${p.m}米`, (p) => `・${p.s}で降りると目的地まで${p.m}m`],
    b_walkn: [(p) => `N버스 내린 곳에서 걸어서 ${p.n}분`, (p) => `${p.n} min walk from the N bus stop`, (p) => `从N路夜班公交下车处步行${p.n}分钟`, (p) => `Nバスを降りた所から徒歩${p.n}分`],
    b_walk0: ['N버스 내린 자리', 'right where the N bus stops', 'N路夜班公交下车处', 'Nバスを降りた場所'],
    b_lnight: ['심야 운행', 'late-night service', '深夜运营', '深夜運行'], b_nosvc: ['운행 없음', 'no service', '不运营', '運行なし'], b_nodata: ['자료 없음', 'no data', '无数据', 'データなし'],
    b_hw1: [(p) => `${p.a}분`, (p) => `${p.a} min`, (p) => `${p.a}分钟`, (p) => `${p.a}分`], b_hw2: [(p) => `${p.a}~${p.b}분`, (p) => `${p.a}-${p.b} min`, (p) => `${p.a}~${p.b}分钟`, (p) => `${p.a}〜${p.b}分`],
    b_hidden: [(p) => `밤(21시~다음 날 7시)에 운행하지 않는 노선 ${p.n}개는 뺐어요.`, (p) => `${p.n} routes that do not run at night (21:00 to 07:00 the next day) are left out.`, (p) => `已去掉夜间（21点~次日7点）不运营的${p.n}条线路。`, (p) => `夜（21時〜翌7時）に走らない${p.n}路線は除きました。`],
    b_noin: ['밤에 이 거점으로 들어오는 경기 버스가 없어요.', 'No Gyeonggi buses come into this hub at night.', '夜间没有开进此枢纽的京畿道公交。', '夜にこの拠点へ来る京畿道バスはありません。'],
    b_th_gb: ['경기 버스', 'Gyeonggi bus', '京畿道公交', '京畿道バス'], b_th_in: ['거점에 닿는 때(막차, 한밤 운행) → 이어 탈 N버스', 'Arrives at the hub (last bus, late-night service) → N bus to connect to', '到达枢纽的时间（末班车、深夜运营）→ 可接续的N路夜班公交', '拠点に着く時刻（最終・深夜運行）→ 乗り継ぐNバス'],
    b_one: [(p) => `${p.nb} <b class="bnd-t">${p.t}</b> <span class="bnd-dim">${p.dir}, ${p.d} 뒤</span>`, (p) => `${p.nb} <b class="bnd-t">${p.t}</b> <span class="bnd-dim">${p.dir}, ${p.d} later</span>`, (p) => `${p.nb} <b class="bnd-t">${p.t}</b> <span class="bnd-dim">${p.dir}，${p.d}后</span>`, (p) => `${p.nb} <b class="bnd-t">${p.t}</b> <span class="bnd-dim">${p.dir}・${p.d}後</span>`],
    b_insub: [(p) => `${p.f}에서, ${p.c}, ${p.s}에서 내림`, (p) => `from ${p.f}, ${p.c}, get off at ${p.s}`, (p) => `从${p.f}出发，${p.c}，在${p.s}下车`, (p) => `${p.f}から・${p.c}・${p.s}で降車`],
    b_noconn: ['이어 탈 N버스 없음', 'no N bus to connect to', '没有可接续的N路夜班公交', '乗り継ぐNバスなし'], b_ifmiss: ['놓치면', 'if missed', '错过的话', '逃したら'],
    b_reach: [(p) => `<b class="bnd-t">${p.t}</b> 도착 → ${p.tail}`, (p) => `<b class="bnd-t">${p.t}</b> arrive → ${p.tail}`, (p) => `<b class="bnd-t">${p.t}</b> 到达 → ${p.tail}`, (p) => `<b class="bnd-t">${p.t}</b> 着 → ${p.tail}`],
    b_foot: ['자료 출처와 시각을 어떻게 셌나', 'Data sources and how times are counted', '数据来源和时间如何计算', 'データ出典・時刻の数え方'],
    b_f_gb: ['경기 버스: ', 'Gyeonggi buses: ', '京畿道公交：', '京畿道バス：'],
    b_f_nb: ['N버스: 막차계산기 N버스 시각표(서울시 현행 운행, 밤 유형별)', 'N buses: the Last Ride Calculator N bus timetable (current Seoul service, by night type)', 'N路夜班公交：末班车计算器的N路夜班公交时刻表（首尔市现行运营，按夜间类型）', 'Nバス：終電・終バス計算機のNバス時刻表（ソウル市の現行運行、夜の種類別）'],
    b_f_sb: [(p) => `서울 버스${p.sr}: `, (p) => `Seoul buses${p.sr}: `, (p) => `首尔公交${p.sr}：`, (p) => `ソウルのバス${p.sr}：`], b_f_etc: [' 등', ' etc.', ' 等', ' など'],
    b_f_sb2: [', 아침 첫차는 자료가 없어요.', '; no data for morning first buses.', '，没有早上首班车的数据。', '、朝の始発のデータはありません。'],
    b_f_walk: ['걷는 시간: ', 'Walking time: ', '步行时间：', '徒歩時間：'], b_f_walk2: [', 갈아탈 때 3분 여유를 더함', ', plus a 3-minute transfer margin', '，换乘时加3分钟余量', '、乗り換えに3分の余裕を加算'],
    b_f_hol: ['공휴일 시각표가 비어 있으면 일요일 시각표로 봤어요.', 'If the public-holiday timetable is empty, the Sunday timetable is used.', '公休日时刻表为空时按周日时刻表。', '祝日の時刻表が空なら日曜の時刻表を使いました。'],
    b_f_est: ['추정 시각이라 실제와 다를 수 있어요. 타기 전에 경기버스정보(GBIS) 실시간 도착을 확인하세요.', 'These are estimated times and may differ from reality. Before boarding, check real-time arrivals on Gyeonggi Bus Information (GBIS).', '这些是估算时间，可能与实际不同。乘车前请在京畿道公交信息（GBIS）查看实时到站。', '推定時刻なので実際と異なることがあります。乗る前に京畿道バス情報（GBIS）のリアルタイム到着を確認してください。'],
    b_f_pub: ['서울특별시 공공데이터를 사용한 결과입니다.', 'Results use Seoul Metropolitan Government public data (서울특별시 공공데이터).', '本结果使用了首尔特别市公共数据（서울특별시 공공데이터）。', 'ソウル特別市公共データ（서울특별시 공공데이터）を使用した結果です。'],
    b_f_made: [(p) => `자료 만든 때 ${p.m}`, (p) => `Data built ${p.m}`, (p) => `数据生成时间 ${p.m}`, (p) => `データ作成 ${p.m}`],
    b_loading: ['경계 환승 자료를 불러오는 중…', 'Loading border-transfer data…', '正在加载市界换乘数据…', '市境乗り換えデータを読み込み中…'],
    b_loadfail: [(p) => `경계 환승 자료를 못 읽었어요(${p.m}).`, (p) => `Could not read the border-transfer data (${p.m}).`, (p) => `无法读取市界换乘数据（${p.m}）。`, (p) => `市境乗り換えデータを読めませんでした（${p.m}）。`],
    b_full: [(p) => `${p.hub} 경계 환승 표 전체 보기`, (p) => `See the full border-transfer table for ${p.hub}`, (p) => `查看 ${p.hub} 市界换乘完整表`, (p) => `${p.hub}の市境乗り換え表をすべて見る`],
    b_fullnote: [', 경기 버스 시각은 추정', ', Gyeonggi bus times are estimates', '，京畿道公交时间为估算', '・京畿道バスの時刻は推定'],
    b_daysline: [(p) => `${p.days}, N버스는 막차계산기와 같은 현행 시각표(${p.he ? '휴일 전날 밤' : '평일 밤'})`, (p) => `${p.days}, and N buses use the same current timetable as the Last Ride Calculator (${p.he ? 'night before a holiday' : 'weekday night'})`,
      (p) => `${p.days}，N路夜班公交使用与末班车计算器相同的现行时刻表（${p.he ? '节假日前夜' : '工作日夜间'}）`, (p) => `${p.days}・Nバスは終電・終バス計算機と同じ現行時刻表（${p.he ? '休日前の夜' : '平日の夜'}）`],
    b_h_conn: [(p) => `N버스가 ${p.hub}에 닿을 때 갈아탈 차`, (p) => `Connections when the N bus reaches ${p.hub}`, (p) => `N路夜班公交到达${p.hub}时可换乘的车`, (p) => `Nバスが${p.hub}に着いたときに乗り換える車`],
    b_nomatch: ['고른 조건에 맞는 노선이 없어요.', 'No routes match the selected conditions.', '没有符合所选条件的线路。', '選んだ条件に合う路線はありません。'],
    b_h_out: [(p) => `${p.hub}에서 타는 서울 밖 방면 버스 <small>${p.n}개, ${p.side}</small>`, (p) => `Buses from ${p.hub} heading outside Seoul <small>${p.n}, ${p.side}</small>`, (p) => `从${p.hub}开往首尔以外方向的公交 <small>${p.n}条，${p.side}</small>`, (p) => `${p.hub}から乗るソウル外方面のバス <small>${p.n}路線・${p.side}</small>`],
    b_h_in: [(p) => `경기 버스로 ${p.hub}에 와서 N버스 타기`, (p) => `Coming to ${p.hub} by Gyeonggi bus and taking an N bus`, (p) => `乘京畿道公交到${p.hub}再换乘N路夜班公交`, (p) => `京畿道バスで${p.hub}に来てNバスに乗る`],
    b_inc: [(p) => `여기 서는 인천 버스 ${p.l}(${p.d} 방면)는 시각을 몰라 표에 넣지 않았어요. `, (p) => `Incheon buses stopping here (${p.l}, toward ${p.d}) are not in the table because their times are unknown. `, (p) => `在此停靠的仁川公交 ${p.l}（开往${p.d}方向）时间未知，未列入表中。`, (p) => `ここに止まる仁川のバス ${p.l}（${p.d}方面）は時刻がわからないため表に入れていません。`],
    b_inc2: [' 들어오면 같은 표에 더해요.', ' They will be added to the same table when the data arrives.', ' 数据到位后会加入同一张表。', ' データが入れば同じ表に加えます。'],
    b_all: ['모두', 'All', '全部', 'すべて'],
    b_hint_d: [(p) => `${p.label}: 밤 유형은 날짜로 정해져요.`, (p) => `${p.label}: the night type is set by the date.`, (p) => `${p.label}：夜间类型由日期决定。`, (p) => `${p.label}：夜の種類は日付で決まります。`],
    b_hint: ['날짜를 고르면 그날 요일이나 공휴일 시각표로 봐요.', 'Pick a date to use that day’s weekday or holiday timetable.', '选择日期后，按当天的星期或公休日时刻表计算。', '日付を選ぶと、その日の曜日・祝日の時刻表で見ます。'],
    b_opt_area: [(p) => `, ${p.a} 쪽`, (p) => `, ${p.a} side`, (p) => `，${p.a}方向`, (p) => `・${p.a}側`],
    b_pilot: ['시범 거점', 'Pilot hubs', '试点枢纽', 'モデル拠点'], b_others: ['다른 경계 거점(북쪽부터 시계 방향)', 'Other border hubs (clockwise from the north)', '其他边界枢纽（从北开始顺时针）', 'その他の境界拠点（北から時計回り）'],
    b_type_일반: ['일반', 'regular', '普通', '一般'], b_type_직행좌석: ['직행좌석', 'direct express', '直达座席', '直行座席'], b_type_좌석: ['좌석', 'seated', '座席', '座席'], b_type_광역급행: ['광역급행', 'metropolitan express', '广域急行', '広域急行'],
    b_type_공항: ['공항', 'airport', '机场', '空港'], b_type_시외: ['시외', 'intercity', '市外', '市外'], b_type_마을: ['마을', 'village', '社区', 'マウル'], b_type_직행좌석형농어촌버스: ['직행좌석형농어촌버스', 'rural direct express', '农渔村直达座席', '農漁村直行座席'],
  };
  // 시내버스 종류(engine.js r.type), 검색 종류, 공휴일 이름, 지하철 노선 이름
  const BTYPE = { 간선: ['간선', 'trunk', '干线', '幹線'], 지선: ['지선', 'branch', '支线', '支線'], 순환: ['순환', 'circular', '循环', '循環'], 광역: ['광역', 'express', '广域', '広域'], 마을: ['마을', 'village', '社区', 'マウル'] };
  const KIND = { 지하철역: ['Subway station', '地铁站', '地下鉄駅'], 동: ['Neighborhood (dong)', '洞（街道）', '洞（行政区域）'], 'N버스 정류장': ['N bus stop', 'N路夜班公交站', 'Nバス停'], 버스정류장: ['Bus stop', '公交站', 'バス停'],
    역: ['Station', '车站', '駅'], 교차로: ['Intersection', '路口', '交差点'], '아파트·주거': ['Apartments and housing', '公寓、住宅', 'マンション・住宅'], 음식점: ['Restaurant', '餐厅', '飲食店'], 카페: ['Cafe', '咖啡馆', 'カフェ'], 술집: ['Bar', '酒吧', '居酒屋・バー'],
    '편의점·마트': ['Convenience store or mart', '便利店、超市', 'コンビニ・スーパー'], 학교: ['School', '学校', '学校'], '병원·약국': ['Hospital or pharmacy', '医院、药店', '病院・薬局'], 공원: ['Park', '公园', '公園'], 숙소: ['Lodging', '住宿', '宿泊'],
    '관광·문화': ['Sights and culture', '观光、文化', '観光・文化'], 공공기관: ['Public office', '公共机关', '公共機関'], 은행: ['Bank', '银行', '銀行'], 종교: ['Religious site', '宗教场所', '宗教施設'], 가게: ['Shop', '商店', '店'], 회사: ['Company', '公司', '会社'],
    건물: ['Building', '建筑', '建物'], 다리: ['Bridge', '桥', '橋'], 산: ['Mountain', '山', '山'], 장소: ['Place', '地点', '場所'] };
  const HOL = { '1월1일': ['New Year’s Day', '元旦', '元日'], 신정: ['New Year’s Day', '元旦', '元日'], 설날: ['Seollal (Lunar New Year)', '春节（Seollal）', '旧正月（ソルラル）'], 삼일절: ['Independence Movement Day', '三一节', '三・一節'],
    어린이날: ['Children’s Day', '儿童节', 'こどもの日'], 부처님오신날: ['Buddha’s Birthday', '佛诞日', '釈迦誕生日'], 현충일: ['Memorial Day', '显忠日', '顕忠日'], 제헌절: ['Constitution Day', '制宪节', '制憲節'], 광복절: ['Liberation Day', '光复节', '光復節'],
    추석: ['Chuseok', '中秋节（Chuseok）', '秋夕（チュソク）'], 개천절: ['National Foundation Day', '开天节', '開天節'], 한글날: ['Hangeul Day', '韩文日', 'ハングルの日'], 기독탄신일: ['Christmas Day', '圣诞节', 'クリスマス'], 성탄절: ['Christmas Day', '圣诞节', 'クリスマス'],
    노동절: ['Labor Day', '劳动节', 'メーデー'], 대체공휴일: ['substitute holiday', '补休日', '振替休日'], 임시공휴일: ['temporary holiday', '临时公休日', '臨時公休日'], 국회의원선거: ['National Assembly election', '国会议员选举', '国会議員選挙'],
    전국동시지방선거: ['local elections', '全国地方选举', '全国同時地方選挙'], 공휴일: ['public holiday', '公休日', '祝日'] };
  const LINE = { 경의중앙선: ['Gyeongui-Jungang Line', '京义中央线', '京義中央線'], 경춘선: ['Gyeongchun Line', '京春线', '京春線'], 수인분당선: ['Suin-Bundang Line', '水仁盆唐线', '水仁盆唐線'], 공항철도: ['AREX (Airport Railroad)', '机场铁路', '空港鉄道'],
    신분당선: ['Shinbundang Line', '新盆唐线', '新盆唐線'], 우이신설선: ['Ui-Sinseol Line', '牛耳新设线', '牛耳新設線'], 신림선: ['Sillim Line', '新林线', '新林線'], 서해선: ['Seohae Line', '西海线', '西海線'], 김포골드라인: ['Gimpo Goldline', '金浦黄金线', '金浦ゴールドライン'], 'GTX-A': ['GTX-A', 'GTX-A', 'GTX-A'] };
  // 널리 쓰는 지하철역 영문 이름(서울교통공사, 코레일 표기, '역' 뺀 이름 → 영문). 없으면 자동 로마자
  const STN = { 서울: 'Seoul', 시청: 'City Hall', 홍대입구: 'Hongik Univ.', 서울대입구: 'Seoul Nat’l Univ.', 동대문역사문화공원: 'Dongdaemun History & Culture Park', 종로3가: 'Jongno 3(sam)-ga', 종로5가: 'Jongno 5(o)-ga',
    을지로입구: 'Euljiro 1(il)-ga', 을지로3가: 'Euljiro 3(sam)-ga', 을지로4가: 'Euljiro 4(sa)-ga', 이대: 'Ewha Womans Univ.', 건대입구: 'Konkuk Univ.', 고속터미널: 'Express Bus Terminal', 김포공항: 'Gimpo Int’l Airport',
    인천공항1터미널: 'Incheon Int’l Airport Terminal 1', 인천공항2터미널: 'Incheon Int’l Airport Terminal 2', 디지털미디어시티: 'Digital Media City', 가산디지털단지: 'Gasan Digital Complex', 구로디지털단지: 'Guro Digital Complex',
    국회의사당: 'National Assembly', 종합운동장: 'Sports Complex', 숙대입구: 'Sookmyung Women’s Univ.', 한양대: 'Hanyang Univ.', 성균관대: 'Sungkyunkwan Univ.', 고려대: 'Korea Univ.', 외대앞: 'Hankuk Univ. of Foreign Studies',
    동대입구: 'Dongguk Univ.', 월드컵경기장: 'World Cup Stadium', 어린이대공원: 'Children’s Grand Park', 올림픽공원: 'Olympic Park', 마포구청: 'Mapo-gu Office', 강남구청: 'Gangnam-gu Office', 영등포구청: 'Yeongdeungpo-gu Office',
    교대: 'Seoul Nat’l Univ. of Education', 성신여대입구: 'Sungshin Women’s Univ.', '총신대입구(이수)': 'Chongshin Univ. (Isu)', 효창공원앞: 'Hyochang Park', 서울숲: 'Seoul Forest', 학여울: 'Hangnyeoul', 명동: 'Myeong-dong', 회현: 'Hoehyeon',
    광화문: 'Gwanghwamun', 압구정로데오: 'Apgujeong Rodeo', 신촌: 'Sinchon', 경복궁: 'Gyeongbokgung', 독립문: 'Dongnimmun', 종각: 'Jonggak', 남태령: 'Namtaeryeong', 복정: 'Bokjeong', 강남: 'Gangnam', 신림: 'Sillim', 이태원: 'Itaewon', 여의도: 'Yeouido', 잠실: 'Jamsil' };

  function t(k, p, L = lang) {
    const e = D[k];
    if (!e) return k;
    let v = e[LI[L]];
    if (v == null) v = e[0];
    if (v == null) return '';
    const saved = lang; lang = L;                    // 함수 안의 dur, won이 고른 언어를 따르게
    try { return typeof v === 'function' ? v(p || {}, H) : v; } finally { lang = saved; }
  }
  const has = (k) => !!D[k];

  // ---------------- 로마자 표기(국어의 로마자 표기법) ----------------
  const CHO = ['g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b', 'pp', 's', 'ss', '', 'j', 'jj', 'ch', 'k', 't', 'p', 'h'];
  const JUNG = ['a', 'ae', 'ya', 'yae', 'eo', 'e', 'yeo', 'ye', 'o', 'wa', 'wae', 'oe', 'yo', 'u', 'wo', 'we', 'wi', 'yu', 'eu', 'ui', 'i'];
  // 받침 대표 소리(자음 앞, 낱말 끝): 0 없음, ㄱ ㄲ ㄳ ㄴ ㄵ ㄶ ㄷ ㄹ ㄺ ㄻ ㄼ ㄽ ㄾ ㄿ ㅀ ㅁ ㅂ ㅄ ㅅ ㅆ ㅇ ㅈ ㅊ ㅋ ㅌ ㅍ ㅎ
  const JREP = ['', 'k', 'k', 'k', 'n', 'n', 'n', 't', 'l', 'k', 'm', 'l', 'l', 'l', 'p', 'l', 'm', 'p', 'p', 't', 't', 'ng', 't', 't', 'k', 't', 'p', 't'];
  // 모음 앞(연음): [남는 소리, 다음 첫소리]
  const JLINK = [null, ['', 'g'], ['', 'kk'], ['k', 's'], ['', 'n'], ['n', 'j'], ['', 'n'], ['', 'd'], ['', 'r'], ['l', 'g'], ['l', 'm'], ['l', 'b'], ['l', 's'], ['l', 't'], ['l', 'p'], ['', 'r'],
    ['', 'm'], ['', 'b'], ['p', 's'], ['', 's'], ['', 'ss'], ['ng', ''], ['', 'j'], ['', 'ch'], ['', 'k'], ['', 't'], ['', 'p'], ['', '']];
  const isH = (c) => c >= 0xAC00 && c <= 0xD7A3;
  // 한글 음절만으로 된 한 낱말 → 로마자(소문자). 연음, 비음화, 유음화, ㄹ→ㄴ, ㅎ 거센소리, 구개음화(ㄷ, ㅌ+이) 반영
  function rr(w) {
    const sy = [];
    for (const ch of w) { const c = ch.charCodeAt(0) - 0xAC00; sy.push([Math.floor(c / 588), Math.floor((c % 588) / 28), c % 28]); }
    let out = '', carry = null;
    for (let i = 0; i < sy.length; i++) {
      const [ci, vi, ji] = sy[i], nx = sy[i + 1];
      const ini = carry != null ? carry : CHO[ci];
      carry = null;
      let fin = '';
      if (ji) {
        if (!nx) fin = JREP[ji];
        else {
          const nci = nx[0], rep = JREP[ji];
          if (nci === 11) {                                           // 다음이 모음: 연음
            const [stay, move] = JLINK[ji];
            fin = stay;
            carry = (ji === 7 || ji === 25) && nx[1] === 20 ? (ji === 7 ? 'j' : 'ch') : move;
            if (ji === 21) carry = null;
          } else if ((ji === 27 || ji === 6 || ji === 15) && (nci === 0 || nci === 3 || nci === 12)) {
            fin = ji === 6 ? 'n' : ji === 15 ? 'l' : ''; carry = nci === 0 ? 'k' : nci === 3 ? 't' : 'ch';   // ㅎ + ㄱ, ㄷ, ㅈ
          } else if (nci === 2 || nci === 6) {                        // ㄴ, ㅁ 앞
            if (rep === 'l' && nci === 2) { fin = 'l'; carry = 'l'; } else fin = rep === 'k' ? 'ng' : rep === 't' ? 'n' : rep === 'p' ? 'm' : rep;
          } else if (nci === 5) {                                     // ㄹ 앞
            if (rep === 'n' || rep === 'l') { fin = 'l'; carry = 'l'; } else { fin = rep === 'k' ? 'ng' : rep === 't' ? 'n' : rep === 'p' ? 'm' : rep; carry = 'n'; }
          } else fin = rep;
        }
      }
      out += ini + JUNG[vi] + fin;
    }
    return out;
  }
  const cap = (s) => s.replace(/(^|[\s(·/])([a-z])/g, (m, a, b) => a + b.toUpperCase());
  // 낱말 끝에서 떼어 띄어 쓰는 말(로마자로 읽기 쉽게, 번역하지 않음)
  // '|'는 로마자에서 띄어 쓰는 자리
  const SUF = ['광역|버스|환승|센터', '버스|환승|센터', '광역|환승|센터', '환승|센터', '행정|복지|센터', '주민|센터', '문화|센터', '공영|차고지', '차고지', '환승|주차장', '공영|주차장', '주차장', '승강장', '지하|상가', '상가', '광장', '연구소', '사무소', '공항', '구민|회관', '회관', '사거리', '삼거리', '오거리', '로터리', '교차로', '입구', '정문', '후문', '건너편', '종점', '정류장', '정류소',
    '구청', '시청', '우체국', '경찰서', '파출소', '지구대', '소방서', '보건소', '도서관', '체육관', '복지관', '박물관', '미술관', '기념관', '병원', '시장', '공원', '교회', '성당', '아파트', '단지', '마을', '초등학교', '중학교', '고등학교', '대학교', '중고교', '학교',
    '센터', '빌딩', '타워', '터미널', '대교', '남단', '북단', '방면', '출구', '앞', '광역'].map((x) => [x.replace(/\|/g, ''), x.split('|')]).sort((a, b) => b[0].length - a[0].length);
  const NOT_YEOK = ['광역', '지역', '구역', '영역', '권역', '전역', '무역', '해역', '성역'];   // 낱말 전체가 이것이면 '역'(Station)이 아님
  const NOT_DONG = ['운동', '공동', '자동', '아동', '활동', '행동', '이동', '합동', '협동', '노동', '감동', '진동', '작동', '출동'];
  const GU = new Set('종로구 중구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 서대문구 마포구 양천구 강서구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구 분당구 수정구 중원구 덕양구 일산동구 일산서구 만안구 동안구 원미구 소사구 오정구 장안구 권선구 팔달구 영통구 기흥구 수지구 처인구 단원구 상록구'.split(' '));
  const SI = new Set('서울시 성남시 과천시 안양시 고양시 부천시 광명시 하남시 구리시 의정부시 남양주시 김포시 수원시 용인시 시흥시 군포시 의왕시 인천시 광주시 파주시 양주시 포천시 화성시 안산시 동두천시'.split(' '));
  function splitSuf(w) {                                              // 낱말 → [머리, 꼬리말(조각 배열)…]
    const tail = [];
    for (let guard = 0; guard < 6; guard++) {
      const s = SUF.find((x) => w.length > x[0].length && w.endsWith(x[0]));
      if (!s) break;
      tail.unshift(s[1]); w = w.slice(0, -s[0].length);
    }
    return [w, ...tail];
  }
  function head(w) {
    if (w.length >= 2 && w.endsWith('역') && !NOT_YEOK.includes(w) && !/(광역|무역)$/.test(w)) { const s = w.slice(0, -1); return `${STN[s] || compound(s)} Station`; }
    if (w.length >= 2 && w.endsWith('동') && !NOT_DONG.some((x) => w.endsWith(x))) return `${cap(rr(w.slice(0, -1)))}-dong`;
    if (GU.has(w)) return `${cap(rr(w.slice(0, -1)))}-gu`;
    if (SI.has(w)) return `${cap(rr(w.slice(0, -1)))}-si`;
    return cap(rr(w));
  }
  function compound(w) {
    if (w === '역') return 'Station';
    const parts = splitSuf(w);
    return parts.map((x, i) => (i === 0 ? head(x) : x.map((y) => cap(rr(y))).join(' '))).join(' ');
  }
  function romSeg(s) {
    s = s.trim();
    if (!s) return '';
    const m0 = /^(.+?)역$/.exec(s);
    if (m0 && STN[m0[1]]) return `${STN[m0[1]]} Station`;
    if (LINE[s]) return LINE[s][0];
    if (/^\d+호선$/.test(s)) return `Line ${parseInt(s, 10)}`;
    let x = s.replace(/\(중\)/g, ' (Median) ').replace(/\(가상\)/g, ' (virtual) ')
      .replace(/(\d+(?:-\d+)?)\s*번\s*출구/g, ' Exit $1 ').replace(/(\d+)\s*번(?=\s*[가-힣])/g, ' $1-beon ').replace(/(\d+)\s*층/g, ' $1F ').replace(/(\d+)\s*호선/g, ' Line $1 ')
      .replace(/(\d+)\s*(동|가)(?![가-힣]{0,0}구)/g, (m, n, u) => ` ${n}-${u === '동' ? 'dong' : 'ga'} `)
      .replace(/(\d+)\s*단지/g, ' $1-danji ').replace(/(\d+)\s*길/g, ' $1-gil ').replace(/(\d+)\s*로(?![가-힣])/g, ' $1-ro ');
    // 괄호 안은 따로(노선 이름이면 영문 노선 이름)
    x = x.replace(/\(([^()]*[가-힣][^()]*)\)/g, (m, inner) => ` (${LINE[inner] ? LINE[inner][0] : romSeg(inner)}) `);
    // 한글 덩어리 → 로마자, 나머지는 그대로
    let out = '';
    for (const tok of x.match(/[가-힣]+|[^가-힣]+/g) || []) out += isH(tok.charCodeAt(0)) ? ` ${compound(tok)} ` : tok;
    return out.replace(/\s*·\s*/g, ' · ').replace(/\s+/g, ' ').replace(/\( /g, '(').replace(/ \)/g, ')').trim();
  }
  const romCache = new Map();
  // 이름 → 로마자 표기(한글이 없으면 '')
  function rom(name) {
    const s = String(name == null ? '' : name);
    if (!/[가-힣]/.test(s)) return '';
    if (romCache.has(s)) return romCache.get(s);
    const r = s.split(/\.(?!\d)/).map(romSeg).filter(Boolean).join(' · ');
    if (romCache.size > 20000) romCache.clear();
    romCache.set(s, r);
    return r;
  }
  // 길 이름(도로명): ○○대로 → -daero, ○○로 → -ro, ○○길 → -gil, 숫자 + 길 → N-gil
  function road(name) {
    const s = String(name || '');
    if (!/[가-힣]/.test(s)) return '';
    const m = /^([가-힣]+?)(대로|로|길)(\d+)?(번?길)?$/.exec(s.replace(/\s+/g, ''));
    if (m && m[1].length) {
      const base = `${cap(rr(m[1]))}-${m[2] === '대로' ? 'daero' : m[2] === '로' ? 'ro' : 'gil'}`;
      return m[3] ? `${base} ${m[3]}-${m[4] && m[4].startsWith('번') ? 'beon-gil' : 'gil'}` : base;
    }
    return rom(s);
  }
  // 검색용 키(소문자, 영문 숫자만): 자동 표기(낱말 그대로 이어 쓴 것)와 영문 역 이름
  const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  function searchKeys(name) {
    const s = String(name || '');
    if (!/[가-힣]/.test(s)) return [norm(s)];
    let raw = '';
    for (const tok of s.match(/[가-힣]+|[^가-힣]+/g) || []) raw += isH(tok.charCodeAt(0)) ? rr(tok) : tok;
    const keys = [norm(raw)];
    const m = /^(.+?)역$/.exec(s);
    if (m && STN[m[1]]) keys.push(norm(STN[m[1]]) + 'yeok');
    return keys;
  }
  const normQuery = (q) => norm(q).replace(/(station|stn)$/, 'yeok');

  // ---------------- 이름 보이기 ----------------
  // 앱이 붙인 이름(내 위치, 지도에서 고른 곳, ○○ 근처)은 옮기고, 나머지는 한국어 + 로마자
  function nameParts(name) {
    const s = String(name == null ? '' : name);
    if (s === '내 위치') return { tr: t('my_loc') };
    if (s === '지도에서 고른 곳') return { tr: t('map_pt') };
    if (s === '출발지') return { tr: t('origin') };
    if (s === '도착지') return { tr: t('dest') };
    const m = /^(.+) 근처$/.exec(s);
    if (m) return { near: m[1] };
    return { ko: s, r: rom(s) };
  }
  // HTML(esc = 부르는 쪽의 이스케이프, 한국어 화면은 esc(name) 그대로)
  function nm(name, esc = escH) {
    if (lang === 'ko') return esc(name);
    const p = nameParts(name);
    if (p.tr != null) return esc(p.tr);
    if (p.near != null) return t('near', { x: nm(p.near, esc) });
    return p.r ? `<span lang="ko">${esc(p.ko)}</span> <span class="rom">(${esc(p.r)})</span>` : esc(p.ko);
  }
  // 글(속성, 알림, 입력 칸)
  function nt(name) {
    if (lang === 'ko') return String(name == null ? '' : name);
    const p = nameParts(name);
    if (p.tr != null) return p.tr;
    if (p.near != null) return t('near', { x: nt(p.near) });
    return p.r ? `${p.ko} (${p.r})` : p.ko;
  }
  // 로마자만(짧은 단추, 예시)
  const romOnly = (name) => rom(name) || String(name || '');
  // 지하철 노선 이름('2호선', '1호선 급행', '수인분당선')
  function line(name) {
    const s = String(name == null ? '' : name);
    if (lang === 'ko') return s;
    const L = LI[lang] - 1;
    let m = /^(\d+)호선( 급행)?$/.exec(s);
    if (m) return lang === 'en' ? `Line ${m[1]}${m[2] ? ' Express' : ''}` : lang === 'zh' ? `${m[1]}号线${m[2] ? '急行' : ''}` : `${m[1]}号線${m[2] ? '急行' : ''}`;
    m = /^(.+?)( 급행)?$/.exec(s);
    if (m && LINE[m[1]]) return LINE[m[1]][L] + (m[2] ? (lang === 'en' ? ' Express' : '急行') : '');
    return s;
  }
  // 지도 역 이름표의 '1호선·3호선' 같은 줄
  const lines = (s) => (lang === 'ko' ? String(s) : String(s).split('·').map(line).join(' · '));
  const btype = (s) => (lang === 'ko' || !BTYPE[s] ? String(s == null ? '' : s) : BTYPE[s][LI[lang]]);
  const kind = (s) => (lang === 'ko' || !KIND[s] ? s : KIND[s][LI[lang] - 1]);
  function hol(s) {
    if (lang === 'ko' || !s) return s;
    const L = LI[lang] - 1;
    const m = /^(대체공휴일|임시공휴일)\((.+)\)$/.exec(s);
    if (m) return `${HOL[m[1]] ? HOL[m[1]][L] : m[1]} (${HOL[m[2]] ? HOL[m[2]][L] : m[2]})`;
    return HOL[s] ? HOL[s][L] : s;
  }
  // 방향(engine.js dirLabel): '○○ 방면', '○○행', '외선순환 · ○○ 방면 · ○○행'
  function dir(label, esc = escH) {
    const s = String(label == null ? '' : label);
    if (lang === 'ko') return esc(s);
    const T = (k, x) => ({ to: [`toward ${x}`, `开往${x}方向`, `${x}方面`], for: [`for ${x}`, `开往${x}`, `${x}行き`] }[k][LI[lang] - 1]);
    const ring = { 외선순환: ['Outer circle', '外环', '外回り'], 내선순환: ['Inner circle', '内环', '内回り'] };
    return s.split(' · ').map((part) => {
      if (ring[part]) return ring[part][LI[lang] - 1];
      let m = /^(.*) 방면$/.exec(part);
      if (m) return m[1].trim() ? T('to', nm(m[1], esc)) : esc(part);
      m = /^(.+)행$/.exec(part);
      if (m) return T('for', nm(m[1], esc));
      return nm(part, esc);
    }).join(' · ');
  }
  // 역 출입구와 엘리베이터 이름(engine.js access): '○○역 3번 출구 엘리베이터', '○○역 출입구', 정류소 이름
  function via(name, esc = escH) {
    const s = String(name == null ? '' : name);
    if (lang === 'ko') return esc(s);
    const L = LI[lang] - 1;
    const LIFT = { 엘리베이터: ['elevator', '电梯', 'エレベーター'], 리프트: ['lift', '升降机', 'リフト'] };
    const EXIT = (n) => [`Exit ${n}`, `${n}号出口`, `${n}番出口`][L];
    let m = /^(.*) (\S+)번 출구 (엘리베이터|리프트)$/.exec(s);
    if (m) return `${nm(m[1], esc)} ${EXIT(esc(m[2]))} ${LIFT[m[3]][L]}`;
    m = /^(.*) (엘리베이터|리프트)$/.exec(s);
    if (m) return `${nm(m[1], esc)} ${LIFT[m[2]][L]}`;
    m = /^(.*) (\S+)번 출구$/.exec(s);
    if (m) return `${nm(m[1], esc)} ${EXIT(esc(m[2]))}`;
    m = /^(.*) 출입구$/.exec(s);
    if (m) return `${nm(m[1], esc)} ${['entrance', '出入口', '出入口'][L]}`;
    return nm(s, esc);
  }
  // 도보 안내 한 조각(engine.js describe steps: [종류, 이름, m])
  function step(k, n, m, esc = escH) {
    if (k === '횡단보도') return esc(t('step_cross'));
    if (k === '계단·육교·지하도') return esc(t('step_stairs'));
    const kd = has(`sk_${k}`) ? t(`sk_${k}`) : esc(k);
    const r = n ? road(n) : '';
    const nmH = n ? (r ? `<span lang="ko">${esc(n)}</span> <span class="rom">(${esc(r)})</span>` : esc(n)) : '';
    return [nmH, kd, `${m}m`].filter(Boolean).join(' ');
  }
  // 엔진과 앱이 낸 한국어 문장 → 고른 언어(같은 문장이 사전에 있으면)
  const MSG = new Map();
  for (const k of ['xm_arrive', 'xm_finding', 'xm_loading', 'xm_nowalk']) MSG.set(D[k][0], k);
  const ENG = { '출발지 가까이(400m 안)에 도보 경로가 없어요. 지도에서 길 위를 찍어 주세요.': ['There is no walkable path near the start (within 400 m). Tap a point on a street on the map.', '出发地附近（400米内）没有步行路线。请在地图上点选道路上的位置。', '出発地の近く（400m以内）に歩ける道がありません。地図で道の上を選んでください。'],
    '도착지 가까이(400m 안)에 도보 경로가 없어요.': ['There is no walkable path near the destination (within 400 m).', '目的地附近（400米内）没有步行路线。', '目的地の近く（400m以内）に歩ける道がありません。'] };
  function msg(s) {
    if (lang === 'ko' || s == null) return s;
    if (MSG.has(s)) return t(MSG.get(s));
    if (ENG[s]) return ENG[s][LI[lang] - 1];
    let m = /^계산하지 못했어요\((.*)\)$/.exec(s);
    if (m) return t('xm_fail', { m: m[1] });
    m = /^계산 중 문제가 생겼어요: (.*)$/.exec(s);
    if (m) return t('st_err', { m: m[1] });
    return s;
  }
  // 데이터 출처처럼 한국어 원문을 두는 글
  const koKeep = (s, esc = escH) => (lang === 'ko' ? esc(s) : `<span lang="ko">${esc(s)}</span>`);
  // 경계 거점의 방면 글('과천 · 안양 · 군포 방면')
  function side(s, esc = escH) {
    const x = String(s || '');
    if (lang === 'ko') return esc(x);
    const m = /^(.*) 방면$/.exec(x);
    const names = (m ? m[1] : x).split(' · ').map((n) => nm(n, esc)).join(' · ');
    return m ? ({ en: `toward ${names}`, zh: `开往${names}方向`, ja: `${names}方面` }[lang]) : names;
  }

  // ---------------- 쪽 글(data-i18n) ----------------
  const orig = new WeakMap();
  function apply(root = document) {
    document.documentElement.lang = HTML_LANG[lang];
    document.documentElement.classList.toggle('i18n-ko', lang === 'ko');
    document.documentElement.classList.toggle('i18n-x', lang !== 'ko');
    root.querySelectorAll('[data-i18n]').forEach((el) => {
      if (!orig.has(el)) orig.set(el, { html: el.innerHTML, attrs: {} });
      const o = orig.get(el), k = el.dataset.i18n;
      const v = lang === 'ko' ? (D[k] && D[k][0] != null ? t(k) : o.html) : t(k);
      if (el.tagName === 'TITLE') document.title = lang === 'ko' && !(D[k] && D[k][0] != null) ? el.textContent : v;
      else if (el.innerHTML !== v) el.innerHTML = v;
    });
    // 출처처럼 한국어 원문을 두는 칸: 다른 언어에서는 원문(lang="ko") 아래에 번역
    root.querySelectorAll('[data-i18n-keep]').forEach((el) => {
      if (!orig.has(el)) orig.set(el, { html: el.innerHTML, attrs: {} });
      const o = orig.get(el);
      const v = lang === 'ko' ? o.html : `<span lang="ko">${o.html}</span><br><span class="i18n-tr">${t(el.dataset.i18nKeep)}</span>`;
      if (el.innerHTML !== v) el.innerHTML = v;
    });
    root.querySelectorAll('[data-i18n-x]').forEach((el) => { el.hidden = lang === 'ko'; });   // 다른 언어에서만 보이는 칸
    root.querySelectorAll('[data-i18n-attr]').forEach((el) => {
      if (!orig.has(el)) orig.set(el, { html: null, attrs: {} });
      const o = orig.get(el);
      for (const pair of el.dataset.i18nAttr.split(';')) {
        const [a, k] = pair.split(':').map((x) => x.trim());
        if (!a || !k) continue;
        if (!(a in o.attrs)) o.attrs[a] = el.getAttribute(a);
        el.setAttribute(a, lang === 'ko' ? (D[k] && D[k][0] != null ? t(k) : o.attrs[a]) : t(k));
      }
    });
    renderBars();
  }
  // 언어 단추(각 언어를 그 언어로)
  function renderBars() {
    document.querySelectorAll('[data-langbar]').forEach((nav) => {
      nav.setAttribute('aria-label', t('lang_bar'));
      const sh = nav.hasAttribute('data-short');
      if (!nav.children.length) nav.innerHTML = LANGS.map((l) => `<button type="button" data-lang="${l}" lang="${HTML_LANG[l]}"${sh ? ` title="${NAME[l]}" aria-label="${NAME[l]}"` : ''}>${sh ? SHORT[l] : NAME[l]}</button>`).join('');
      nav.querySelectorAll('[data-lang]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
    });
  }
  function set(l) {
    if (!LANGS.includes(l)) return;
    wr(l);
    const sg = document.querySelector('.i18n-suggest'); if (sg) sg.remove();
    if (l === lang) { apply(); return; }
    lang = l;
    romCache.clear();
    apply();
    window.dispatchEvent(new CustomEvent('owl:lang', { detail: { lang } }));
  }
  // 브라우저 언어 제안(아직 고른 적이 없고 브라우저가 en, zh, ja일 때만)
  function suggest() {
    if (rd() != null) return;
    const want = ((navigator.languages && navigator.languages[0]) || navigator.language || '').toLowerCase().slice(0, 2);
    if (!['en', 'zh', 'ja'].includes(want) || lang !== 'ko') return;
    const bar = document.querySelector('[data-langbar]');
    if (!bar || document.querySelector('.i18n-suggest')) return;
    const el = document.createElement('p');
    el.className = 'i18n-suggest'; el.lang = HTML_LANG[want];
    el.innerHTML = `${escH(t('sug_q', null, want))} <button type="button" data-lang="${want}">${escH(t('sug_go', null, want))}</button> <button type="button" data-sug-no>${escH(t('sug_no', null, want))}</button>`;
    (bar.closest('header') || bar).after(el);   // 머리 안에 끼면 제목이 접히고 출발지 칸을 가림
  }
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-lang]');
    if (b && (b.closest('[data-langbar]') || b.closest('.i18n-suggest'))) { set(b.dataset.lang); return; }
    if (e.target.closest('[data-sug-no]')) { wr('ko'); const s = document.querySelector('.i18n-suggest'); if (s) s.remove(); }
  });
  const boot = () => { apply(); suggest(); };
  // 이 파일은 body 끝(다른 스크립트 앞)에서 읽으므로 위 HTML은 이미 있음. 바로 한 번 옮겨 한국어가 번쩍 보이지 않게
  if (document.body) apply();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();

  window.I18N = {
    get lang() { return lang; }, get htmlLang() { return HTML_LANG[lang]; }, LANGS,
    crowd: (s) => { const k = { 여유: 3, 보통: 4, 혼잡: 5, 매우혼잡: 6 }[s]; return k ? t(`cr_${k}`) : ''; },
    t, has, set, apply, dur, won, wonR, nm, nt, rom, romOnly, road, line, lines, btype, kind, hol, dir, via, step, msg, koKeep, side, searchKeys, normQuery, norm,
    wd: (i) => (lang === 'ko' ? '일월화수목금토'[i] : t('wd_')[i]),
  };
})();
