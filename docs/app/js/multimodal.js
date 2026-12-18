// 막차계산기 택시, 따릉이 연계(함께 보기)
//  engine.js(Web Worker)가 체크박스를 켤 때만 importScripts('taxi_fare.js', 'multimodal.js')로 읽고('loadV7' 메시지), 화면이 기본 경로 결과를 그린 뒤
//  'extra' 메시지로 planExtra(직전 plan의 q, 출발, 도착, 기본 경로 결과)를 부름(기본 경로 결과는 기다리지 않고 바로 보임). 기본 경로 결과(경로 목록, 막차 안내, 앞날 운행 고르기)는 바꾸지 않음(끄든 켜든 같은 결과여야 함).
//   1) 상태를 넓힌 RAPTOR: 상태 0 없음, 1 따릉이(이용권 삼), 2 택시(따릉이 더 탈 돈 남음), 3 택시(예산 다 씀). 택시는 한 여정에 한 번.
//      선택지가 많은 상태(0 ⊇ 1 ⊇ 2 ⊇ 3)가 같은 정류소에 같은 시각 이하로 닿았으면 뒤 상태 표지는 버림.
//      돈 예산 b로 돌리고, 찾은 여정의 돈 c에서 b = min(c − 100, 0.7c)로 다시(적응형 ε, 최대 8번; 4,800원 아래면 따릉이만) → (도착, 돈) 비열위.
//   2) 차편 고정 바꾸기: 기본 경로 여정의 처음과 마지막 걷기를 택시나 따릉이로 바꿔, 같은 차를 타면서 걷기만 줄이는 후보.
//   3) (도착, 더 드는 돈, 안전시설에서 먼 곳에 있는 시간) 세 기준 비열위 → 대표 최대 3개. 대표마다 '택시를 못 잡거나 자전거가 없으면'
//      그 자리, 그 시각에서 기본 경로 방식(대중교통과 도보)으로 다시 찾은 대안.
//   4) 늦게 나서기: 첫 차까지 시간이 남으면 카드의 나서는 시각을 늦춤. 첫 다리가 택시나 따릉이면 그 다리를 1분 단위로 늦춰 같은 길로
//      다시 세어(잡는 시간, 시각별 속도, 요금 시간대, 따릉이 칸 확률) 같은 첫 차에 닿고 요금이 오르지 않을 때만 늦춤(shiftFirst).
//  택시: 표준노드링크 방향 그래프, TOPIS 밤 링크 속도 B0(1시간 칸, 칸이 바뀌면 다음 칸 속도로 셈: 늦게 떠나 일찍 닿지 않음), 길 고르기 = 시간 + km당 20초.
//        출발과 환승은 여러 출발점 다익스트라(주행 25분 컷오프), 도착 쪽은 도착지에서 거꾸로 한 번(45분, 시간 칸별 주행 시간을 함께 셈).
//        환승 택시의 도착 대상은 지하철과 N버스 정류소만. 21:00~06:00에 타는 것만(속도표가 밤뿐).
//        시각이 정해진 차로 이을 때는 잡는 시간 10분(23~02시 15분), 주행 시간 × 1.15, 타기 여유 max(5분, 기본 경로의 타기 여유)로 보수적으로 셈.
//        요금 범위 = 아래(거리 단위만) ~ 높게 잡은 값(자유 흐름보다 늦은 시간을 모두 저속으로, 단위는 시작할 때). 예산 판정은 높게 잡은 값.
//        02:00과 04:00에 요금이 싸지므로, 예산을 넘으면 60분 안의 그 경계까지 기다렸다 타는 후보도 봄(같은 길, 같은 주행 시간으로 어림).
//  따릉이: 대여소 사이 자전거 시간 표(30분, 7km 안), 자전거 2대 이상 있을 확률(B0, 20분 칸 22:30~05:50, 그 밖 시각은 쓰지 않음).
//        뒤에 차를 탈 때 p ≥ 0.9이고 300m 안 다른 대여소 p ≥ 0.8, 그 대여소로 가는 시간(약 6분)을 여유로 더함. 마지막 구간은 p ≥ 0.8.
//  한계: 여러 출발점 다익스트라는 노드마다 표지 하나라 예산을 넘는 출발점이 노드를 차지하면 더 싼 출발점 길을 놓칠 수 있음.
//        도착 쪽 택시는 탄 시각의 1시간 칸 속도로 길 전체를 어림. 카드는 그 길(거꾸로 찾은 나무)을 그대로 따라 시각별 속도로 다시 셈
//        (앞으로 새로 찾으면 더 멀고 비싼 자동차길이 나와 예산 안에서 고른 후보가 카드에서 예산을 넘을 수 있으므로).
//        승하차점은 걷는 길 노드마다 차도 링크 하나(build_pickup.py)라서 양방향 길의 반대 방향에서 타는 경우는 보지 않음.
'use strict';
(function () {
  const MM = {
    W_END: 300,           // 택시 잡는 시간: 뒤에 시각이 정해진 차가 없을 때(마지막 구간, 처음부터 끝까지)
    W_NEXT: 600,          // 뒤에 시각이 정해진 차로 이을 때
    W_NEXT_PEAK: 900,     //   그중 23~02시
    CONS: 1.15,           // 시각이 정해진 차로 이을 때 택시 주행 시간 보수 배수(B0 중앙값 → 위쪽)
    BOARD: 300,           // 택시나 따릉이에서 내려 시각이 정해진 차를 탈 때 최소 여유(기본 경로의 타기 여유가 더 크면 그것)
    PICK_WALK: 600,       // 걸어서 승차점까지 최대
    CAR_CUT: 1500,        // 출발 및 환승 택시 주행 최대(초)
    CAR_CUT_EGR: 2700,    // 도착 쪽(거꾸로) 주행 최대
    CAR_CUT_DOOR: 7200,   // 처음부터 끝까지 택시
    KM_PEN: 0.02,         // 길 고르기 벌점(초/m) = km당 20초
    BIKE_WALK: 900,       // 걸어서 대여소까지 최대(큰길 우선 길로 셈. 직선 300m 남짓도 9분을 넘는 곳이 있어 15분, 표본 420건에서 노출 45 → 59%)
    RENT: 120, RETURN: 60,
    P_NEXT: 0.9, P_ALT: 0.8, ALT_M: 300, P_END: 0.8, P_TRIP: 0.8,
    ALT_EXTRA: 370,       // 대체 대여소까지 걷기(300m ≈ 250초) + 다시 빌리기(120초)
    ALT_WALK: 250,
    PASS: 1000,           // 따릉이 1시간권(첫 구간에만)
    MAX_RUNS: 8,
    EPS_STEP: 0.7,        // 다음 예산 = min(찾은 돈 − 100, 찾은 돈 × 0.7): 8번 안에 싼 쪽까지 내려가게(촘촘한 −100원 걸음은 비싼 쪽에서 다 써 버림)
    FALLBACK_LATE: 3600,  // 못 잡았을 때 대안이 이만큼 넘게 늦으면 경고
    BETTER_ARR: 60, BETTER_WALK: 300, NEAR_FAST: 1200, MAX_CARDS: 8,
    BIKE_LATE: 300,       // 따릉이 대표 카드: 걷기를 줄이는 대신 기준보다 이만큼까지 늦게 닿아도 됨
    TAXI_MIN_M: 2000,     // 거리 규칙: 택시는 2km 넘게 타는 구간만(짧은 구간은 걷거나 따릉이)
    BIKE_MAX_M: 3000,     // 따릉이 한 번에 타는 거리 상한 3km(자료는 7km까지, 긴 따릉이 길은 극단적이라 3km)
    BIKE_MAX_SEC: 900,    // 따릉이 한 번에 타는 시간 상한 15분
    BIKE_SWAP_GAIN: 600,  // 버스 구간을 따릉이로 바꾼 길은 대중교통보다 10분 넘게 빨라야 보여 줌(비슷하면 버스)
    BIKE_MIN_M: 1000,     // 거리 규칙: 따릉이는 1km 넘게 탈 때만
    BIKE_OWN_LATE: 120,   // 걷기를 따릉이로 바꾼 후보: 같은 차편 여정보다 이만큼(초)까지 늦어도 됨
    BIKE_GAIN_WALK: 300,  //   그 대신 걷기가 이만큼(초) 넘게 줄어야 함(1분 넘게 빨라지면 걷기는 안 따짐)
  };
  const HR = 3600, DAY = 86400, SLOW = 15.72 / 3.6;
  let V = null;

  // ---------------- 불러오기 ----------------
  const CT = { int32: Int32Array, float32: Float32Array, uint8: Uint8Array, uint16: Uint16Array };
  function arrays(meta, buf) { const A = {}; for (const [nm, dt, off, n] of meta.arrays) A[nm] = new CT[dt](buf, off, n); return A; }
  async function get(u, json) { const r = await fetch(u); if (!r.ok) throw new Error(`${u} ${r.status}`); return json ? r.json() : r.arrayBuffer(); }
  // 따릉이 대여소 짝 표(bbo, bbd, bbt, bbm)에서 MM.BIKE_MAX_M 또는 BIKE_MAX_SEC를 넘는 짝을 뺌
  function capBike(bk) {
    const nB = bk.bbo.length - 1;
    let n = 0;
    for (let j = 0; j < bk.bbd.length; j++) if (bk.bbm[j] <= MM.BIKE_MAX_M && bk.bbt[j] <= MM.BIKE_MAX_SEC) n++;
    const bbo = new Int32Array(nB + 1), bbd = new Int32Array(n), bbt = new Uint16Array(n), bbm = new Uint16Array(n);
    let k = 0;
    for (let a = 0; a < nB; a++) {
      bbo[a] = k;
      for (let j = bk.bbo[a]; j < bk.bbo[a + 1]; j++) if (bk.bbm[j] <= MM.BIKE_MAX_M && bk.bbt[j] <= MM.BIKE_MAX_SEC) { bbd[k] = bk.bbd[j]; bbt[k] = bk.bbt[j]; bbm[k] = bk.bbm[j]; k++; }
    }
    bbo[nB] = k;
    bk.bbo = bbo; bk.bbd = bbd; bk.bbt = bbt; bk.bbm = bbm;
  }
  async function loadV7() {
    if (V) return V.info;
    if (!G || !TR) throw new Error('걷는 길과 대중교통 자료를 먼저 불러와야 해요');
    const t0 = performance.now();
    const [cm, bm, cb, bb, sb] = await Promise.all([get('../data/v7/car_meta.json', 1), get('../data/v7/bike_meta.json', 1),
      get('../data/v7/car.bin'), get('../data/v7/bike.bin'), get('../data/walk_safe_cb.bin')]);
    const car = arrays(cm, cb), bike = arrays(bm, bb), safe = new Uint8Array(sb);
    capBike(bike);
    // walk_safe_cb.bin 조각 수가 걷는 길(walk.bin)과 다르면 → scripts/taxi/build_walk_safe_cb.py로 다시 만듦
    if (safe.length !== G.E) throw new Error('걷는 길 자료와 안전시설 자료 판이 서로 맞지 않아요(자료를 다시 만들어야 해요)');
    // 택시, 따릉이 자료(data/v7)의 정류소 수가 transit.json과 다르면 → scripts/taxi/export_car_v7.py, export_bike_v7.py로 다시 만듦
    if (car.sco.length !== TR.S + 1 || bike.sbo.length !== TR.S + 1) throw new Error('택시 및 따릉이 자료 판이 서로 맞지 않아요(자료를 다시 만들어야 해요)');
    const N = cm.N, E = cm.E, B = bm.B;
    const outOff = new Int32Array(N + 1), inOff = new Int32Array(N + 1);
    for (let e = 0; e < E; e++) { outOff[car.eu[e] + 1]++; inOff[car.ev[e] + 1]++; }
    for (let i = 0; i < N; i++) { outOff[i + 1] += outOff[i]; inOff[i + 1] += inOff[i]; }
    const outE = new Int32Array(E), inE = new Int32Array(E), fo = outOff.slice(0, N), fi = inOff.slice(0, N);
    for (let e = 0; e < E; e++) { outE[fo[car.eu[e]]++] = e; inE[fi[car.ev[e]]++] = e; }
    const spd = new Float32Array(E * 18);
    for (let i = 0; i < E * 18; i++) spd[i] = Math.max(car.espd[i], 6) * 0.5 / 3.6;   // m/s(3km/h 아래는 3km/h)
    const vfree = new Float32Array(E * 2), trep = new Float32Array(E * 2);           // 자유 흐름(9시간 중 가장 빠른 값), 대표 주행 시간(9시간 평균)
    for (let e = 0; e < E; e++) for (let t = 0; t < 2; t++) {
      let mx = 0, sum = 0;
      for (let h = 0; h < 9; h++) { const v = spd[e * 18 + t * 9 + h]; if (v > mx) mx = v; sum += car.elen[e] / v; }
      vfree[e * 2 + t] = mx; trep[e * 2 + t] = sum / 9;
    }
    const pickAt = new Map(), edgePk = new Map();
    for (let i = 0; i < car.pkn.length; i++) {
      pickAt.set(car.pkn[i], i);
      const e = car.pke[i]; if (!edgePk.has(e)) edgePk.set(e, []); edgePk.get(e).push(i);
    }
    const taxiTargets = [];
    for (let s = 0; s < TR.S; s++) if ((TR.stops[s][3] === 0 || TR.stops[s][3] === 1) && !TR.virt[s] && car.sco[s + 1] > car.sco[s]) taxiTargets.push(s);
    const stAt = new Map();
    for (let b = 0; b < B; b++) { const n = bike.bsw[b]; if (n < 0) continue; if (!stAt.has(n)) stAt.set(n, []); stAt.get(n).push(b); }
    const bsOff = new Int32Array(B + 1);
    for (let k = 0; k < bike.sbs.length; k++) bsOff[bike.sbs[k] + 1]++;
    for (let b = 0; b < B; b++) bsOff[b + 1] += bsOff[b];
    const bsStop = new Int32Array(bike.sbs.length), bsSec = new Uint16Array(bike.sbs.length), fb = bsOff.slice(0, B);
    for (let s = 0; s < TR.S; s++) for (let k = bike.sbo[s]; k < bike.sbo[s + 1]; k++) { const b = bike.sbs[k], j = fb[b]++; bsStop[j] = s; bsSec[j] = bike.sbt[k]; }
    const near = Array.from({ length: B }, () => []);
    const kx = 111320 * Math.cos(37.55 * Math.PI / 180) / 1e6, ky = 110540 / 1e6;
    for (let a = 0; a < B; a++) for (let b = a + 1; b < B; b++) {
      const dx = (bike.bsx[a] - bike.bsx[b]) * kx;
      if (dx > MM.ALT_M || dx < -MM.ALT_M) continue;
      if (Math.hypot(dx, (bike.bsy[a] - bike.bsy[b]) * ky) <= MM.ALT_M) { near[a].push(b); near[b].push(a); }
    }
    V = { car, bike, safe, N, E, B, outOff, outE, inOff, inE, spd, vfree, trep, pickAt, edgePk, taxiTargets, stAt, bsOff, bsStop, bsSec, near,
      names: bm.names, nights: bm.nights || null, speedSource: cm.speedSource, avail: bm.avail,
      cs: { key: new Float64Array(N).fill(INF), arr: new Float64Array(N), dist: new Float64Array(N), slow: new Float64Array(N), board: new Float64Array(N),
        pe: new Int32Array(N), src: new Int32Array(N), touched: [] },
      rv: { key: new Float64Array(N).fill(INF), rt: new Float64Array(N), nxt: new Int32Array(N), root: new Int32Array(N), dist: new Float64Array(N),
        tH: new Float32Array(N * 9), sH: new Float32Array(N * 9), touched: [] },
      bA: new Float64Array(B), bP: new Int32Array(B), bR: new Float64Array(B), bC: new Int32Array(B) };
    V.info = { carN: N, carE: E, bikeB: B, bikePairs: bike.bbd.length, pickups: car.pkn.length, taxiTargets: taxiTargets.length, nights: V.nights,
      speedSource: V.speedSource, avail: V.avail, ms: Math.round(performance.now() - t0) };
    return V.info;
  }

  // ---------------- 시각, 속도, 요금 ----------------
  const tod = (t) => ((t % DAY) + DAY) % DAY;
  const HIDX = new Int8Array(24).fill(-1);
  [21, 22, 23, 0, 1, 2, 3, 4, 5].forEach((h, i) => { HIDX[h] = i; });
  function hIdx(t) { const h = Math.floor(tod(t) / HR), i = HIDX[h]; return i >= 0 ? i : (h < 13 ? 8 : 0); }
  const taxiHours = (t) => { const s = tod(t); return s >= 21 * HR || s < 6 * HR; };
  const wNext = (t) => { const s = tod(t); return s >= 23 * HR || s < 2 * HR ? MM.W_NEXT_PEAK : MM.W_NEXT; };
  // 링크 e의 f0~f1 몫을 t에 떠나 달린 시간(초): 1시간 칸이 바뀌면 다음 칸 속도로(FIFO)
  function drive(e, t, f0, f1, nto) {
    let L = V.car.elen[e] * (f1 - f0), cur = t;
    for (let g = 0; g < 12 && L > 1e-6; g++) {
      const v = V.spd[e * 18 + nto + hIdx(cur)], rem = Math.max(1e-3, HR - (tod(cur) % HR));
      if (L <= v * rem) { cur += L / v; L = 0; } else { L -= v * rem; cur += rem; }
    }
    return cur - t;
  }
  // '높게 잡은' 요금용 저속 시간: 평균 속도가 15.72km/h 아래면 전부, 아니면 자유 흐름보다 늦은 몫
  function slowInc(e, len, dur, nto) {
    if (dur <= 0) return 0;
    if (len / dur < SLOW) return dur;
    return Math.max(0, dur - len / V.vfree[e * 2 + (nto ? 1 : 0)]);
  }
  function bounds(t0, t1) {
    const out = [];
    for (let d = Math.floor(t0 / DAY) * DAY; d <= t1; d += DAY) for (const m of [2, 4, 22, 23]) { const b = d + m * HR; if (b > t0 && b < t1) out.push(b); }
    return out.sort((a, b) => a - b);
  }
  // 요금 어림(주행 중 시간대 경계가 있으면 시간 비례로 나눔). hi: 저속 시간을 세고 단위를 시작할 때 붙임
  function fareLin(board, arr, dist, slow, hi) {
    const T = Math.max(arr - board, 1e-6), cuts = [board, ...bounds(board, arr), arr];
    const U = hi ? (d) => (d > TaxiFare.BASE_M ? Math.ceil((d - TaxiFare.BASE_M) / TaxiFare.DIST_M - 1e-9) : 0)
                 : (d) => Math.max(0, Math.floor((d - TaxiFare.BASE_M) / TaxiFare.DIST_M + 1e-9));
    const TU = hi ? (x) => (x > 0 ? Math.ceil(x / TaxiFare.TIME_S - 1e-9) : 0) : () => 0;
    let won = TaxiFare.bandAt(board).base, u0 = 0, t0 = 0;
    for (let k = 0; k + 1 < cuts.length; k++) {
      const f = (cuts[k + 1] - board) / T, u1 = U(dist * f), t1 = TU(slow * f);
      won += (u1 - u0 + t1 - t0) * TaxiFare.bandAt((cuts[k] + cuts[k + 1]) / 2).unit;
      u0 = u1; t0 = t1;
    }
    return Math.round(won / 100) * 100;
  }
  const fareLB = (board, dist) => TaxiFare.bandAt(board).base + Math.max(0, Math.floor((dist - TaxiFare.BASE_M) / TaxiFare.DIST_M)) * 100;
  // t 뒤 60분 안에 요금이 싸지는 경계(02:00, 04:00)
  function cheaperAt(t) {
    const d0 = t - tod(t);
    for (const h of [2, 4, 26, 28]) { const b = d0 + h * HR; if (b > t && b - t <= HR) return b; }
    return -1;
  }
  function withWait(x) {
    const nb = cheaperAt(x.board);
    if (nb < 0 || !taxiHours(nb)) return null;
    const sh = nb - x.board;
    return { ...x, board: nb, arrMed: x.arrMed + sh, arrCons: x.arrCons + sh, t: x.t + sh, wait: sh,
      lo: fareLin(nb, nb + x.dur, x.dist, 0, false), hi: fareLin(nb, nb + x.dur, x.dist, x.slow, true) };
  }
  function fit(x, cap) { if (!x) return null; if (x.hi <= cap) return x; const w = withWait(x); return w && w.hi <= cap ? w : null; }

  // ---------------- 따릉이 확률 ----------------
  function slotOf(t) { const s = tod(t), x = s >= 22.5 * HR ? s - 22.5 * HR : s + DAY - 22.5 * HR, k = Math.floor(x / 1200); return k >= 0 && k < 22 ? k : -1; }
  function pAt(b, t, nt) { const k = slotOf(t); return k < 0 ? -1 : V.bike.bav[(b * 22 + k) * 2 + nt] / 255; }
  function rentOK(a, t, nt, next) {
    const p = pAt(a, t, nt);
    if (p < 0) return false;
    if (!next) return p >= MM.P_END;
    if (p < MM.P_NEXT) return false;
    for (const b of V.near[a]) if (pAt(b, t, nt) >= MM.P_ALT) return true;
    return false;
  }
  function bikeRide(a, c) { const bk = V.bike; for (let j = bk.bbo[a]; j < bk.bbo[a + 1]; j++) if (bk.bbd[j] === c) return { sec: bk.bbt[j], m: bk.bbm[j] }; return null; }

  // ---------------- 차도 찾기 ----------------
  function carReset() { const c = V.cs; for (const i of c.touched) c.key[i] = INF; c.touched.length = 0; }
  // 여러 출발점 앞으로 찾기. srcs[i] = {e, f, t}: 링크 e의 몫 f에서 시각 t에 탐. 노드마다 (시간 + 벌점)이 가장 작은 표지 하나
  function carForward(srcs, nto, cut, cap, bestCap = INF, stopNode = -1, pen = MM.KM_PEN) {
    carReset();
    const c = V.cs, A = V.car, h = new Heap();
    srcs.forEach((s, id) => {
      const e = s.e, v = A.ev[e], len = A.elen[e] * (1 - s.f), dur = drive(e, s.t, s.f, 1, nto), key = s.t + dur + pen * len;
      if (key < c.key[v]) {
        if (c.key[v] === INF) c.touched.push(v);
        c.key[v] = key; c.arr[v] = s.t + dur; c.dist[v] = len; c.slow[v] = slowInc(e, len, dur, nto); c.board[v] = s.t; c.pe[v] = -1; c.src[v] = id; h.push(key, v);
      }
    });
    while (h.size) {
      const k0 = h.k[0], u = h.pop();
      if (k0 > c.key[u]) continue;
      if (u === stopNode) break;
      if (c.arr[u] - c.board[u] > cut || c.arr[u] >= bestCap || fareLB(c.board[u], c.dist[u]) > cap) continue;
      for (let k = V.outOff[u]; k < V.outOff[u + 1]; k++) {
        const e = V.outE[k], w = A.ev[e], len = A.elen[e], dur = drive(e, c.arr[u], 0, 1, nto), key = c.key[u] + dur + pen * len;
        if (key < c.key[w]) {
          if (c.key[w] === INF) c.touched.push(w);
          c.key[w] = key; c.arr[w] = c.arr[u] + dur; c.dist[w] = c.dist[u] + len; c.slow[w] = c.slow[u] + slowInc(e, len, dur, nto);
          c.board[w] = c.board[u]; c.pe[w] = e; c.src[w] = c.src[u]; h.push(key, w);
        }
      }
    }
  }
  // 링크 e의 몫 f 지점(내리는 곳)에 닿는 표지: 꼬리 노드 표지에서 이어 감
  function dropAt(e, f, nto) {
    const c = V.cs, u = V.car.eu[e];
    if (c.key[u] >= INF) return null;
    const len = V.car.elen[e] * f, dur = drive(e, c.arr[u], 0, f, nto);
    return { u, arr: c.arr[u] + dur, dist: c.dist[u] + len, slow: c.slow[u] + slowInc(e, len, dur, nto), board: c.board[u], src: c.src[u] };
  }
  function bestDrop(q, nto) {
    const A = V.car;
    let best = null;
    for (let j = A.sco[q]; j < A.sco[q + 1]; j++) {
      const d = dropAt(A.sce[j], A.sct[j] / 255, nto);
      if (!d) continue;
      const t = d.arr + A.scs[j];
      if (!best || t < best.t) best = { t, j, d };
    }
    return best;
  }
  // 택시 선택지(시각이 정해진 차로 이을 때 cons = true → 주행 × 1.15)
  function mkTaxi(src, d, cons, walkEnd, extra) {
    const dur = d.arr - d.board, durC = cons ? dur * MM.CONS : dur;
    return { src, board: d.board, hail: src.hail, dur, arrMed: d.arr, arrCons: d.board + durC, dist: d.dist, slow: d.slow,
      lo: fareLin(d.board, d.arr, d.dist, 0, false), hi: fareLin(d.board, d.arr, d.dist, d.slow, true), walkEnd, t: d.board + durC + walkEnd, wait: 0, cons, ...extra };
  }
  function carPathTo(u) {
    const c = V.cs, A = V.car, edges = [];
    let x = u, g = 0;
    while (c.pe[x] >= 0 && g++ < 200000) { const e = c.pe[x]; edges.push(e); x = A.eu[e]; }
    return edges.reverse();
  }
  const cpt = (n) => [V.car.nx[n] / 1e6, V.car.ny[n] / 1e6];
  function onEdge(e, f) { const a = cpt(V.car.eu[e]), b = cpt(V.car.ev[e]); return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]; }
  // 정해진 길을 앞으로 다시 셈(시각별 속도) → 정확한 시각, 요금(taxi_fare.js), 선 모양
  function taxiExact(src, board, edges, dropE, dropF, nto) {
    const A = V.car, P = [], PH = [];
    let t = board;
    const add = (e, f0, f1) => {
      const len = A.elen[e] * (f1 - f0);
      if (len <= 0) return;
      const dur = drive(e, t, f0, f1, nto);
      P.push({ len, dur });
      if (len / dur < SLOW) PH.push({ len, dur });
      else { const fd = Math.min(dur, len / V.vfree[e * 2 + (nto ? 1 : 0)]); PH.push({ len, dur: fd }); if (dur - fd > 0.01) PH.push({ len: 0, dur: dur - fd }); }
      t += dur;
    };
    const same = dropE === src.e && dropF > src.f && !edges.length;
    if (same) add(src.e, src.f, dropF);
    else { add(src.e, src.f, 1); for (const e of edges) add(e, 0, 1); add(dropE, 0, dropF); }
    const lo = TaxiFare.fare(board, P, { noTime: true }), hi = TaxiFare.fare(board, PH, { unitAtStart: true });
    const geom = same ? [onEdge(src.e, src.f), onEdge(dropE, dropF)]
      : [onEdge(src.e, src.f), cpt(A.ev[src.e]), ...edges.map((e) => cpt(A.ev[e])), onEdge(dropE, dropF)];
    return { board, arr: t, dur: t - board, lenM: Math.round(lo.lenM), lo: lo.fare, hi: hi.fare, geom, edges: same ? [] : edges };
  }
  // 한 출발점에서 한 내리는 곳까지(카드용): 길(벌점 pen) 찾고 앞으로 다시 셈
  function taxiLeg(src, board, dropE, dropF, nto, pen = MM.KM_PEN) {
    if (dropE === src.e && dropF > src.f) return taxiExact(src, board, [], dropE, dropF, nto);
    const u = V.car.eu[dropE];
    carForward([{ e: src.e, f: src.f, t: board }], nto, MM.CAR_CUT_DOOR, INF, INF, u, pen);
    if (V.cs.key[u] >= INF) return null;
    return taxiExact(src, board, carPathTo(u), dropE, dropF, nto);
  }
  // 도착 쪽: 도착지 근처 하차점에서 거꾸로(대표 주행 시간 = 9시간 평균): 노드마다 다음 링크, 시간 칸별 주행 시간, 저속 시간, 거리
  function rvReset() { const R = V.rv; for (const i of R.touched) R.key[i] = INF; R.touched.length = 0; }
  function egressPrep(X, drops) {
    rvReset();
    const R = V.rv, A = V.car, h = new Heap(), nto = X.nto, ti = nto ? 1 : 0;
    const set = (x, k, rt, nxt, root, dist) => { if (R.key[x] === INF) R.touched.push(x); R.key[x] = k; R.rt[x] = rt; R.nxt[x] = nxt; R.root[x] = root; R.dist[x] = dist; h.push(k, x); };
    drops.forEach((d, i) => {
      const e = d.e, u = A.eu[e], len = A.elen[e] * d.f, rt = V.trep[e * 2 + ti] * d.f, k = rt + MM.KM_PEN * len + d.walk;
      if (k < R.key[u]) {
        set(u, k, rt, -1, i, len);
        for (let hh = 0; hh < 9; hh++) { const dur = len / V.spd[e * 18 + nto + hh]; R.tH[u * 9 + hh] = dur; R.sH[u * 9 + hh] = slowInc(e, len, dur, nto); }
      }
    });
    while (h.size) {
      const k0 = h.k[0], u = h.pop();
      if (k0 > R.key[u] || R.rt[u] > MM.CAR_CUT_EGR) continue;
      for (let k = V.inOff[u]; k < V.inOff[u + 1]; k++) {
        const e = V.inE[k], x = A.eu[e], len = A.elen[e], rt = V.trep[e * 2 + ti], nk = R.key[u] + rt + MM.KM_PEN * len;
        if (nk < R.key[x]) {
          set(x, nk, R.rt[u] + rt, e, R.root[u], R.dist[u] + len);
          for (let hh = 0; hh < 9; hh++) { const dur = len / V.spd[e * 18 + nto + hh]; R.tH[x * 9 + hh] = R.tH[u * 9 + hh] + dur; R.sH[x * 9 + hh] = R.sH[u * 9 + hh] + slowInc(e, len, dur, nto); }
        }
      }
    }
    const egT = new Array(TR.S).fill(null);
    for (let s = 0; s < TR.S; s++) {
      let best = INF, g = null;
      for (let j = A.sco[s]; j < A.sco[s + 1]; j++) {
        const e = A.sce[j], f = A.sct[j] / 255, y = A.ev[e];
        if (R.key[y] >= INF) continue;
        const k = A.scs[j] + (V.trep[e * 2 + ti] + MM.KM_PEN * A.elen[e]) * (1 - f) + R.key[y];
        if (k < best) { best = k; g = { j, e, f, w: A.scs[j], y }; }
      }
      egT[s] = g;
    }
    X.egT = egT;
  }
  function egTaxiOpt(X, p, a, cap) {
    const g = X.egT && X.egT[p];
    if (!g) return null;
    const R = V.rv, A = V.car, hail = a + g.w, board = hail + MM.W_END;
    if (!taxiHours(board)) return null;
    const hh = hIdx(board), len = A.elen[g.e] * (1 - g.f), d0 = len / V.spd[g.e * 18 + X.nto + hh];
    const dur = d0 + R.tH[g.y * 9 + hh], dist = len + R.dist[g.y], slow = slowInc(g.e, len, d0, X.nto) + R.sH[g.y * 9 + hh];
    const dr = X.drops[R.root[g.y]];
    const x = { g, src: { e: g.e, f: g.f }, hail, board, dur, arrMed: board + dur, arrCons: board + dur, dist, slow, drop: dr,
      lo: fareLin(board, board + dur, dist, 0, false), hi: fareLin(board, board + dur, dist, slow, true), walkEnd: dr.walk, t: board + dur + dr.walk, wait: 0, cons: false };
    return fit(x, cap);
  }
  function egBikeOpt(X, p, a) {
    const bk = V.bike;
    let best = null;
    for (let j = bk.sbo[p]; j < bk.sbo[p + 1]; j++) {
      const A = bk.sbs[j], tA = a + bk.sbt[j];
      if (X.eBike[A] >= INF || !rentOK(A, tA, X.ntB, false)) continue;
      const t = tA + MM.RENT + X.eBike[A];
      if (!best || t < best.t) best = { a: A, c: X.eBikeC[A], tRent: tA, tRet: tA + MM.RENT + X.eBikeR[A], walkA: bk.sbt[j], walkC: X.dWalk[X.eBikeC[A]], p: pAt(A, tA, X.ntB), t };
    }
    return best;
  }

  // ---------------- 걷기 ----------------
  // 출발지와 도착지에서 걸어서 닿는 승차점(차도 링크마다 가장 가까운 것)과 대여소
  function nearFrom(pt, profile) {
    const s = snap(pt.lon, pt.lat);
    if (!s) return null;
    const mx = Math.max(MM.PICK_WALK, MM.BIKE_WALK);
    dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], profile, mx * 2.6);
    const picks = new Map(), sts = new Map();
    for (const n of G.touched) {
      if (G.dist[n] >= INF) continue;
      const w = G.tim[n];
      if (w > mx) continue;
      const j = V.pickAt.get(n);
      if (j !== undefined && w <= MM.PICK_WALK) {
        const e = V.car.pke[j], c = picks.get(e);
        if (!c || w < c.walk) picks.set(e, { e, f: V.car.pkt[j] / 255, walk: w, m: G.len[n], node: n });
      }
      const bl = V.stAt.get(n);
      if (bl) for (const b of bl) {
        const ww = w + V.bike.bswd[b] / SPEED;
        if (ww <= MM.BIKE_WALK) { const c = sts.get(b); if (!c || ww < c.walk) sts.set(b, { b, walk: ww, m: G.len[n] + V.bike.bswd[b], node: n }); }
      }
    }
    return { s, picks: [...picks.values()], sts: [...sts.values()] };
  }
  // 한 점 → 걷는 길 노드(고른 방식으로 한 길): 안전시설(CCTV, 비상벨)에서 먼 조각의 시간과 길이를 함께. 서울 밖 조각도 먼 것으로 세고 따로 표시
  function walkPath(pt, toNode, add, profile, reverse) {
    const s = snap(pt.lon, pt.lat);
    if (!s || toNode < 0) return null;
    dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], profile, WALK_ONLY_MAX * 3, toNode);
    if (G.dist[toNode] >= INF) return null;
    const { start, edges } = pathTo(toNode);
    const w = walkLegResult(start, edges, s.d);
    w.geom.unshift([pt.lon, pt.lat]);
    w.sec += add; w.profile = profile; w.also = [];
    let far = 0, farM = 0, out = 0;
    for (const e of edges) { const c = V.safe[e]; if ((c & 2) || !(c & 1)) { far += G.time[e]; farM += G.elen[e]; if (c & 2) out += G.time[e]; } }
    w.farSec = far + s.d / SPEED; w.farM = Math.round(farM + s.d); w.outSec = out;
    if (reverse) { w.geom.reverse(); w.info.steps.reverse(); }
    delete w.edges;
    return w;
  }
  // 대여소 → 반납 대여소 자전거 길 모양: 걷는 길 그래프에서 계단, 육교, 지하도, 지하 통로를 빼고 찾은 길(G.cost.bike).
  // 시각은 자전거 길 그래프로 미리 셈(bbt). 여기서는 지도 선과 지나는 길 이름만
  function bikePath(n0, n1, a, c) {
    if (n0 < 0 || n1 < 0 || n0 === n1) return null;
    dijkstra([[n0, 0, 0, 0]], 'bike', 20000, n1);
    if (G.dist[n1] >= INF) return null;
    const { start, edges } = pathTo(n1);
    if (!edges.length) return null;
    const g = geom(start, edges), by = new Map();
    let m = 0;
    for (const e of edges) { m += G.elen[e]; const nm = G.ename[e] >= 0 ? G.names[G.ename[e]] : ''; if (nm) by.set(nm, (by.get(nm) || 0) + G.elen[e]); }
    g.unshift([a.lon, a.lat]); g.push([c.lon, c.lat]);
    const via = [...by].filter(([, L]) => L >= 150).sort((p, q) => q[1] - p[1]).slice(0, 3).map(([nm]) => nm);
    return { geom: g, m: Math.round(m), via };
  }
  const stopPt = (s) => { const st = TR.stops[s]; return st[1] != null ? { lon: st[1], lat: st[2] } : null; };
  const stPt = (b) => ({ lon: V.bike.bsx[b] / 1e6, lat: V.bike.bsy[b] / 1e6 });
  // 정류소 ↔ 승하차점 걷기(정류소 좌표 → 그 링크의 승하차 노드 가운데 가장 가까운 것): 선 모양과 노출용(시각은 표지의 걷기 시간을 씀)
  function stopToPick(s, e, profile, reverse) {
    const pt = stopPt(s), list = V.edgePk.get(e);
    if (!pt || !list) return null;
    let best = null;
    for (const i of list) { const n = V.car.pkn[i], d = Math.hypot((G.nx[n] / 1e6 - pt.lon) * 88000, (G.ny[n] / 1e6 - pt.lat) * 110540); if (!best || d < best.d) best = { n, d }; }
    return walkPath(pt, best.n, 0, profile, reverse);
  }

  // ---------------- 상태를 넓힌 RAPTOR ----------------
  const NS = 4;
  function domB(st, σ, p) { let m = INF; for (let j = 0; j <= σ; j++) { const v = st[j].best[p]; if (v < m) m = v; } return m; }
  function domR(st, σ, p) { let m = INF; for (let j = 0; j <= σ; j++) { const v = st[j].rideArr[p]; if (v < m) m = v; } return m; }
  // engine.js raptor()의 노선 훑기와 같음(상태 하나). 다른 점: 앞 상태가 더 이르면 버림, 택시나 따릉이로 닿은 표지는 타기 여유 max(5분, 기본 경로의 타기 여유)
  function scanX(D, st, σ, k, run) {
    const s = st[σ], tauK = s.tau[k], tauP = s.tau[k - 1], srcRP = s.srcR[k - 1], srcTP = s.srcT[k - 1], ogP = s.og[k - 1], mmP = s.mm[k - 1];
    const Q = new Map();
    for (const p of s.marked) for (const [r, i] of D.stopRoutes[p]) { const q = Q.get(r); if (q === undefined || i < q) Q.set(r, i); }
    for (const [r, i0] of Q) {
      const R = D.routes[r], n = R.n;
      let trip = -1, bIdx = -1, bSlack = -INF, tOg = -1;
      for (let i = i0; i < n; i++) {
        const p = R.stops[i];
        if (trip >= 0 && !TR.virt[p] && !(R.noAl && R.noAl[i]) && TR.grp[p] !== tOg) {
          const a = R.arr[trip * n + i];
          if (a < run.bd && a < 1e9) {
            if (a < domR(st, σ, p)) { s.rideArr[p] = a; s.rpar[p] = { r, trip, from: bIdx, to: i, k }; s.upd.add(p); }
            const ra = R.mode === 'subway' ? a : a + (R.mode === 'bus' ? AFTER_BUS_RB : AFTER_BUS);
            if (ra < domB(st, σ, p) && ra < tauK[p]) {
              tauK[p] = ra; s.best[p] = ra; s.par[k][p] = { t: 'ride', r, trip, from: bIdx, to: i }; s.srcR[k][p] = r; s.srcT[k][p] = trip; s.og[k][p] = tOg; s.mm[k][p] = 0; s.newM.add(p);
            }
          }
        }
        const prev = tauP[p];
        if (prev < INF) {
          const sr = srcRP[p];
          let xs = 0, pairT = -1;
          if (R.mode === 'subway' && sr >= 0) {
            const P = D.routes[sr], pr = TR.routes[P.ri], cr = TR.routes[R.ri], ends = P.stops[P.n - 1] === p;
            if (sr !== r || ends) {
              const thru = TR.thru[p] && ends && pr.line === cr.line && pr.dir === cr.dir;
              if (thru && D.hasPair) { xs = XFER_SAME; const pp = P.pair && P.pair.get(srcTP[p]); if (pp && pp[0] === r) pairT = pp[1]; }
              else xs = thru ? XFER_THRU : XFER_SAME;
            }
          }
          const mg = R.mode === 'bus' ? BUS_MARGIN_RB : R.mode !== 'subway' ? BUS_MARGIN : 0;
          const need = prev + (mmP[p] ? Math.max(MM.BOARD, mg) : mg) + xs;
          let ans = -1;
          if (trip < 0 || need <= R.dep[trip * n + i]) {
            let lo = 0, hi = (trip < 0 ? R.m : trip + 1) - 1;
            while (lo <= hi) { const mid = (lo + hi) >> 1; if (R.dep[mid * n + i] >= need) { ans = mid; hi = mid - 1; } else lo = mid + 1; }
            if (ans >= 0 && R.dep[ans * n + i] >= 1e9) ans = -1;
          }
          if (pairT >= 0) { const pd = R.dep[pairT * n + i]; if (pd < 1e9 && pd >= prev && (ans < 0 || pd < R.dep[ans * n + i])) ans = pairT; }
          const og0 = ogP[p] >= 0 ? ogP[p] : TR.grp[p];
          if (ans >= 0 && (trip < 0 || ans < trip)) { trip = ans; bIdx = i; bSlack = R.dep[ans * n + i] - prev; tOg = og0; }
          else if (k === 1 && trip >= 0 && ans === trip) { const sl = R.dep[trip * n + i] - prev; if (sl > bSlack) { bIdx = i; bSlack = sl; tOg = og0; } }
        }
      }
    }
  }
  function footX(st, σ, k, run) {
    const s = st[σ], tk = s.tau[k];
    for (const p of [...s.newM]) for (const [q, sec] of TR.footAdj[p]) {
      const t = tk[p] + sec;
      if (t < Math.min(domB(st, σ, q), run.bd) && t < tk[q]) {
        tk[q] = t; s.best[q] = t; s.par[k][q] = { t: 'foot', from: p, sec }; s.srcR[k][q] = -1; s.srcT[k][q] = -1; s.og[k][q] = s.og[k][p]; s.mm[k][q] = 0; s.newM.add(q);
      }
    }
  }
  // 택시, 따릉이 표지 넣기. par.ride = 그 앞 차(같은 라운드 표지가 뒤에 덮여도 길을 되짚을 수 있게)
  function putX(st, to, k, q, t, par, og) {
    const T = st[to];
    if (!(t < domB(st, to, q) && t < T.tau[k][q])) return;
    T.tau[k][q] = t; T.best[q] = t; T.par[k][q] = par; T.srcR[k][q] = -1; T.srcT[k][q] = -1; T.og[k][q] = og; T.mm[k][q] = 1; T.newM.add(q);
  }
  // 차를 타고 닿은 표지(이번 라운드)만: 택시, 따릉이 환승의 출발점
  function rideSrcs(s, k, run) {
    const out = [];
    for (const p of s.newM) {
      const pr = s.par[k][p];
      if (!pr || pr.t !== 'ride') continue;
      const t0 = s.tau[k][p];
      if (t0 < run.bd) out.push({ p, t0, ride: pr, og: s.og[k][p] });
    }
    return out;
  }
  // 환승 택시: 차를 타고 닿은 정류소에서 → 지하철, N버스 정류소
  function taxiX(X, st, k, b, run) {
    const A = V.car;
    for (const σ of [0, 1]) {
      const s = st[σ];
      if (!s.newM.size) continue;
      const cap = σ === 0 ? b : b - MM.PASS;
      if (cap < TaxiFare.BANDS.day.base) continue;
      const srcs = [];
      for (const r of rideSrcs(s, k, run)) for (let j = A.sco[r.p]; j < A.sco[r.p + 1]; j++) {
        const hail = r.t0 + A.scs[j], board = hail + wNext(hail);
        if (taxiHours(board) && board < run.bd) srcs.push({ e: A.sce[j], f: A.sct[j] / 255, t: board, hail, p: r.p, ride: r.ride, og: r.og, walk0: A.scs[j] });
      }
      if (!srcs.length) continue;
      carForward(srcs, X.nto, MM.CAR_CUT, cap, run.bd);
      for (const q of V.taxiTargets) {
        const c = bestDrop(q, X.nto);
        if (!c) continue;
        const src = srcs[c.d.src];
        if (TR.grp[src.p] === TR.grp[q]) continue;
        const x = fit(mkTaxi(src, c.d, true, A.scs[c.j], { j: c.j }), cap);
        if (!x || x.t >= run.bd) continue;
        putX(st, σ === 0 && x.hi > b - MM.PASS ? 3 : 2, k, q, x.t, { t: 'taxiX', from: src.p, fs: σ, ride: src.ride, x }, src.og);
      }
    }
  }
  // 환승 따릉이: 차를 타고 닿은 정류소 → 대여소 → 대여소 → 정류소(모든 정류소)
  function bikeX(X, st, k, b, run) {
    const bk = V.bike, B = V.B, tA = V.bA, pA = V.bP, tR = V.bR, aR = V.bC;
    for (const σ of [0, 1, 2]) {
      const s = st[σ];
      if (!s.newM.size || (σ === 0 && b < MM.PASS)) continue;
      const to = σ === 2 ? 2 : 1;
      const rs = rideSrcs(s, k, run);
      if (!rs.length) continue;
      tA.fill(INF);
      for (let i = 0; i < rs.length; i++) { const r = rs[i]; for (let j = bk.sbo[r.p]; j < bk.sbo[r.p + 1]; j++) { const a = bk.sbs[j], t = r.t0 + bk.sbt[j]; if (t < tA[a]) { tA[a] = t; pA[a] = i; } } }
      tR.fill(INF);
      for (let a = 0; a < B; a++) {
        if (tA[a] >= run.bd || !rentOK(a, tA[a], X.ntB, true)) continue;
        const t1 = tA[a] + MM.RENT;
        for (let j = bk.bbo[a]; j < bk.bbo[a + 1]; j++) { const c = bk.bbd[j], t = t1 + bk.bbt[j]; if (t < tR[c]) { tR[c] = t; aR[c] = a; } }
      }
      for (let c = 0; c < B; c++) {
        if (tR[c] >= run.bd) continue;
        const a = aR[c], r = rs[pA[a]];
        for (let j = V.bsOff[c]; j < V.bsOff[c + 1]; j++) {
          const q = V.bsStop[j], t = tR[c] + MM.RETURN + V.bsSec[j] + MM.ALT_EXTRA;
          if (t >= run.bd || TR.grp[q] === TR.grp[r.p]) continue;
          putX(st, to, k, q, t, { t: 'bikeX', from: r.p, fs: σ, ride: r.ride,
            x: { a, c, tRent: tA[a], tRet: tR[c], walkA: tA[a] - r.t0, walkC: V.bsSec[j], p: pAt(a, tA[a], X.ntB), t } }, r.og);
        }
      }
    }
  }
  function destX(X, st, b) {
    let best = null;
    for (let σ = 0; σ < NS; σ++) {
      const s = st[σ];
      for (const p of s.upd) {
        const a = s.rideArr[p];
        if (a >= INF) continue;
        const eg = X.egr.get(p);
        if (eg && (!best || a + eg.sec < best.arr)) best = { arr: a + eg.sec, σ, stop: p, kind: 'walk', eg };
        if (X.taxi && σ <= 1) { const x = egTaxiOpt(X, p, a, σ === 0 ? b : b - MM.PASS); if (x && (!best || x.t < best.arr)) best = { arr: x.t, σ, stop: p, kind: 'taxi', x }; }
        if (X.bike && σ <= 2 && (σ > 0 || b >= MM.PASS)) { const x = egBikeOpt(X, p, a); if (x && (!best || x.t < best.arr)) best = { arr: x.t, σ, stop: p, kind: 'bike', x }; }
      }
    }
    return best;
  }
  function rebuildX(X, st, c) {
    const D = X.D, segs = [];
    segs.push(c.kind === 'walk' ? { k: 'walkE', stop: c.stop, eg: c.eg } : { k: c.kind === 'taxi' ? 'taxiE' : 'bikeE', stop: c.stop, x: c.x });
    let σ = c.σ;
    const rp = st[σ].rpar[c.stop];
    segs.push({ k: 'ride', L: rideLeg(D, rp) });
    let cur = D.routes[rp.r].stops[rp.from], kk = rp.k - 1, guard = 0, ok = false;
    while (guard++ < 80 && kk >= 0) {
      const p = st[σ].par[kk][cur];
      if (!p) { kk--; continue; }
      if (p.t === 'access') { segs.push({ k: 'walkA', stop: cur, a: p.a }); ok = true; break; }
      if (p.t === 'taxiA' || p.t === 'bikeA') { segs.push({ k: p.t, stop: cur, x: p.x }); ok = true; break; }
      if (p.t === 'foot') { segs.push({ k: 'foot', from: p.from, to: cur, sec: p.sec }); cur = p.from; continue; }
      if (p.t === 'taxiX' || p.t === 'bikeX') {
        segs.push({ k: p.t, from: p.from, to: cur, x: p.x });
        segs.push({ k: 'ride', L: rideLeg(D, p.ride) });
        cur = D.routes[p.ride.r].stops[p.ride.from]; σ = p.fs; kk--; continue;
      }
      if (p.t === 'ride') { segs.push({ k: 'ride', L: rideLeg(D, p) }); cur = D.routes[p.r].stops[p.from]; kk--; }
    }
    return ok ? segs.reverse() : null;
  }
  function raptorX(X, b) {
    const D = X.D, S = TR.S, run = { bd: INF, res: null }, st = [];
    for (let σ = 0; σ < NS; σ++) st.push({ tau: [new Float64Array(S).fill(INF)], par: [new Array(S).fill(null)], srcR: [new Int32Array(S).fill(-1)],
      srcT: [new Int32Array(S).fill(-1)], og: [new Int32Array(S).fill(-1)], mm: [new Uint8Array(S)], best: new Float64Array(S).fill(INF),
      rideArr: new Float64Array(S).fill(INF), rpar: new Array(S).fill(null), marked: new Set(), newM: null, upd: null });
    const put0 = (σ, p, t, par) => {
      const s = st[σ];
      if (t < domB(st, σ, p) && t < s.tau[0][p]) { s.tau[0][p] = t; s.best[p] = t; s.par[0][p] = par; s.mm[0][p] = par.t === 'access' ? 0 : 1; s.marked.add(p); }
    };
    for (const [p, a] of X.acc) put0(0, p, X.T0 + a.sec, { t: 'access', a });
    if (X.bike && b >= MM.PASS) for (const [p, x] of X.accBike) put0(1, p, x.t, { t: 'bikeA', x });
    if (X.taxi) for (const [p, x0] of X.accTaxi) { const x = fit(x0, b); if (x) put0(x.hi <= b - MM.PASS ? 2 : 3, p, x.t, { t: 'taxiA', x }); }
    for (let k = 1; k <= MAX_ROUNDS; k++) {
      for (const s of st) {
        s.tau.push(Float64Array.from(s.tau[k - 1])); s.par.push(new Array(S).fill(null)); s.srcR.push(Int32Array.from(s.srcR[k - 1]));
        s.srcT.push(Int32Array.from(s.srcT[k - 1])); s.og.push(Int32Array.from(s.og[k - 1])); s.mm.push(Uint8Array.from(s.mm[k - 1])); s.newM = new Set(); s.upd = new Set();
      }
      for (let σ = 0; σ < NS; σ++) if (st[σ].marked.size) scanX(D, st, σ, k, run);
      for (let σ = 0; σ < NS; σ++) footX(st, σ, k, run);
      if (k < MAX_ROUNDS) { if (X.taxi) taxiX(X, st, k, b, run); if (X.bike) bikeX(X, st, k, b, run); }
      const c = destX(X, st, b);
      if (c && c.arr < run.bd) { const segs = rebuildX(X, st, c); if (segs) { run.bd = c.arr; c.k = k; c.segs = segs; run.res = c; } }
      for (const s of st) s.marked = s.newM;
      if (st.every((s) => !s.marked.size)) break;
    }
    return run.res;
  }

  // ---------------- 후보, 지표 ----------------
  const isTaxi = (k) => k === 'taxiA' || k === 'taxiX' || k === 'taxiE' || k === 'taxiD';
  const isBike = (k) => k === 'bikeA' || k === 'bikeX' || k === 'bikeE' || k === 'bikeD';
  const ROLE = { taxiA: 'access', taxiX: 'transfer', taxiE: 'egress', taxiD: 'door', bikeA: 'access', bikeX: 'transfer', bikeE: 'egress', bikeD: 'door' };
  function moneyOf(segs) {
    let hi = 0, lo = 0, bike = false;
    for (const s of segs) { if (isTaxi(s.k)) { hi += s.x.hi; lo += s.x.lo; } if (isBike(s.k)) bike = true; }
    return bike ? { hi: hi + MM.PASS, lo: lo + MM.PASS } : { hi, lo };
  }
  // 걷기 시간(표지 값, 거르기용; 카드는 길을 다시 찾아 셈)
  function walkOf(segs) {
    let w = 0;
    for (const s of segs) {
      const x = s.x;
      if (s.k === 'walkA') w += s.a.sec; else if (s.k === 'walkE') w += s.eg.sec; else if (s.k === 'foot') w += s.sec;
      else if (s.k === 'taxiA' || s.k === 'taxiD') w += x.src.walk + x.walkEnd; else if (s.k === 'taxiX') w += x.src.walk0 + x.walkEnd; else if (s.k === 'taxiE') w += x.g.w + x.walkEnd;
      else if (isBike(s.k)) w += x.walkA + x.walkC;
    }
    return w;
  }
  const pOf = (segs) => segs.reduce((p, s) => (isBike(s.k) && s.x.p >= 0 ? p * s.x.p : p), 1);

  // ---------------- 카드 만들기 ----------------
  function mgOf(mode) { return mode === 'bus' ? BUS_MARGIN_RB : mode !== 'subway' ? BUS_MARGIN : 0; }
  // 택시 다리 → 화면용. 시각은 표지 값(보수)과 다시 센 값(중앙값)을 함께, 요금은 taxi_fare.js로 다시 셈(벌점 0인 가장 빠른 길 요금도)
  function taxiOut(X, s, role) {
    const x = s.x, A = V.car;
    let src, dropE, dropF;
    if (s.k === 'taxiE') { src = { e: x.g.e, f: x.g.f }; dropE = x.drop.e; dropF = x.drop.f; }
    else if (s.k === 'taxiD') { src = x.src; dropE = x.drop.e; dropF = x.drop.f; }
    else { src = x.src; dropE = A.sce[x.j]; dropF = A.sct[x.j] / 255; }
    let ex = null;
    if (s.k === 'taxiE' && !(dropE === src.e && dropF > src.f)) {
      // 도착 쪽은 표지와 같은 길(거꾸로 찾은 나무)을 따라 다시 셈. 앞으로 새로 찾으면 시각별 속도로 다른 길(더 멀고 비싼 자동차길)이 나와
      // 예산 안에서 고른 후보가 카드에서 예산을 넘을 수 있음
      const R = V.rv, edges = [];
      let y = x.g.y, guard = 0;
      while (R.nxt[y] >= 0 && guard++ < 200000) { const e = R.nxt[y]; edges.push(e); y = A.ev[e]; }
      if (y === A.eu[dropE]) ex = taxiExact(src, x.board, edges, dropE, dropF, X.nto);
    }
    if (!ex) ex = taxiLeg(src, x.board, dropE, dropF, X.nto);
    let wTo, wFrom;
    if (s.k === 'taxiA' || s.k === 'taxiD') wTo = walkPath(X.o, x.src.node, 0, X.profile, false);
    else wTo = stopToPick(s.k === 'taxiX' ? s.from : s.stop, src.e, X.profile, false);
    if (s.k === 'taxiE' || s.k === 'taxiD') wFrom = walkPath(X.d, x.drop.node, 0, X.profile, true);
    else wFrom = stopToPick(s.k === 'taxiX' ? s.to : s.stop, dropE, X.profile, true);
    const walkToSec = s.k === 'taxiE' ? x.g.w : s.k === 'taxiX' ? x.src.walk0 : x.src.walk;
    const fromName = s.k === 'taxiA' || s.k === 'taxiD' ? '출발지' : stopInfo(s.k === 'taxiX' ? s.from : s.stop).name;
    const toName = s.k === 'taxiE' || s.k === 'taxiD' ? '도착지' : stopInfo(s.k === 'taxiX' ? s.to : s.stop).name;
    return { type: 'taxi', role, fromName, toName, hail: x.hail, board: x.board, wait: x.board - x.hail, waitBoundary: x.wait || 0,
      arr: ex ? ex.arr : x.arrMed, arrPlan: x.arrCons, cons: !!x.cons, lenM: ex ? ex.lenM : Math.round(x.dist),
      fare: { lo: ex ? ex.lo : x.lo, hi: ex ? ex.hi : x.hi },
      geom: ex ? ex.geom : [], walkTo: wTo, walkFrom: wFrom, walkToSec, walkEndSec: x.walkEnd, wNormal: MM.W_END,
      _q: { src, dropE, dropF, edges: ex ? ex.edges : null, dur0: ex ? ex.dur : 0 } };
  }
  function bikeOut(X, s, role) {
    const x = s.x, ride = bikeRide(x.a, x.c), bk = V.bike;
    let wTo = null, wFrom = null;
    if (s.k === 'bikeA' || s.k === 'bikeD') wTo = walkPath(X.o, bk.bsw[x.a], bk.bswd[x.a] / SPEED, X.profile, false);
    else { const pt = stopPt(s.k === 'bikeX' ? s.from : s.stop); if (pt) wTo = walkPath(pt, bk.bsw[x.a], bk.bswd[x.a] / SPEED, X.profile, false); }
    if (s.k === 'bikeE' || s.k === 'bikeD') wFrom = walkPath(X.d, bk.bsw[x.c], bk.bswd[x.c] / SPEED, X.profile, true);
    else { const pt = stopPt(s.k === 'bikeX' ? s.to : s.stop); if (pt) wFrom = walkPath(pt, bk.bsw[x.c], bk.bswd[x.c] / SPEED, X.profile, true); }
    const nt = X.ntB === 0 ? 'he' : 'wd', a = stPt(x.a), c = stPt(x.c), bp = bikePath(bk.bsw[x.a], bk.bsw[x.c], a, c);
    const fromName = s.k === 'bikeA' || s.k === 'bikeD' ? '출발지' : stopInfo(s.k === 'bikeX' ? s.from : s.stop).name;
    const toName = s.k === 'bikeE' || s.k === 'bikeD' ? '도착지' : stopInfo(s.k === 'bikeX' ? s.to : s.stop).name;
    return { type: 'bike', role, fromName, toName, rent: { name: V.names[x.a], xy: [a.lon, a.lat], p: x.p }, ret: { name: V.names[x.c], xy: [c.lon, c.lat] },
      tRent: x.tRent, tRet: x.tRet, rideSec: ride ? ride.sec : x.tRet - x.tRent - MM.RENT, rideM: ride ? ride.m : null,
      geom: bp ? bp.geom : [[a.lon, a.lat], [c.lon, c.lat]], roadGeom: !!bp, via: bp ? bp.via : [], walkTo: wTo, walkFrom: wFrom, walkASec: x.walkA, walkCSec: x.walkC,
      nights: V.nights ? V.nights[nt] : null, ntype: nt, altExtra: role === 'access' || role === 'transfer' ? MM.ALT_EXTRA : 0, _q: { a: x.a, c: x.c } };
  }
  // 걷기 다리(기본 경로와 같은 모양, alts[0]에 고른 방식의 길 하나)
  function walkOut(X, role, pt, node, add, reverse, extra) {
    const w = walkPath(pt, node, add, X.profile, reverse);
    return { type: 'walk', role, node, add, alts: w ? [w] : [], ...extra, sec: w ? w.sec : extra.sec, m: w ? w.m : extra.m };
  }
  // 대중교통 조각(ride, foot)을 engine.js journeyOut으로(성수 이어 달리기 합치기, 다음 차, 막차 그대로)
  function coreOut(X, segs) {
    const legs = segs.map((s) => (s.k === 'ride' ? s.L : { type: 'transfer', from: s.from, to: s.to, sec: s.sec }));
    const last = legs.filter((l) => l.type === 'ride').pop();
    return journeyOut({ journey: legs, arr: last.arr }, X.day, X.o, X.d, X.acc, X.egr, X.profile, X.T0).legs;
  }
  // 상태를 넓힌 RAPTOR 및 처음부터 끝까지 후보(segs) → 카드
  function cardOf(X, cand) {
    const out = [];
    let chunk = [];
    const flush = () => { if (chunk.length) { out.push(...coreOut(X, chunk)); chunk = []; } };
    for (const s of cand.segs) {
      if (s.k === 'ride' || s.k === 'foot') { chunk.push(s); continue; }
      flush();
      if (s.k === 'walkA') out.push(walkOut(X, 'access', X.o, s.a.node, s.a.add, false, { toStop: s.stop, via: s.a.via, sec: s.a.sec, m: s.a.m }));
      else if (s.k === 'walkE') out.push(walkOut(X, 'egress', X.d, s.eg.node, s.eg.add, true, { fromStop: s.stop, via: s.eg.via, sec: s.eg.sec, m: s.eg.m }));
      else if (isTaxi(s.k)) out.push(taxiOut(X, s, ROLE[s.k]));
      else if (isBike(s.k)) out.push(bikeOut(X, s, ROLE[s.k]));
    }
    flush();
    return finishCard(X, out, cand);
  }
  // 차편 고정 바꾸기 후보 → 카드(기본 경로 여정의 대중교통 다리를 그대로 쓰고 처음과 마지막만 바꿈)
  function cardFixed(X, c) {
    const bs = c.base, legs = [];
    for (const s of c.segs) {
      if (s.k === 'walkV6') legs.push(s.leg);
      else if (s.k === 'coreV6') legs.push(...bs.jo.legs.filter((l) => !(l.type === 'walk' && (l.role === 'access' || l.role === 'egress'))));
      else if (isTaxi(s.k)) legs.push(taxiOut(X, s, ROLE[s.k]));
      else if (isBike(s.k)) legs.push(bikeOut(X, s, ROLE[s.k]));
    }
    return finishCard(X, legs, c);
  }
  // 갈아타기 걷기의 노출: 같은 역 안은 0, 아니면 걷는 시간 전부(길 자료가 없어 보수적으로)
  const xferExpo = (l) => (l.same ? 0 : l.sec || 0);
  // 정류장에서 기다리는 시간(버스와 N버스만, 지하철은 역 안이라 뺌). 나서는 시각부터 차례로, 택시와 따릉이는 보통 경우 시각(잡는 5분, 중앙값 주행)
  // 첫 다리가 택시나 따릉이면 그 다리는 이미 늦게 나서는 시각으로 다시 센 것(shiftFirst)
  function stopWait(legs, leave) {
    let t = leave, w = 0;
    for (const l of legs) {
      if (l.type === 'walk') t += (l.alts && l.alts[0] ? l.alts[0].sec : l.sec) || 0;
      else if (l.type === 'taxi') { const eb = l.waitBoundary ? l.board : l.hail + l.wNormal; t = eb + (l.arr - l.board) + l.walkEndSec; }
      else if (l.type === 'bike') t = l.tRet + MM.RETURN + l.walkCSec;
      else if (l.type === 'ride') { if (l.mode !== 'subway') w += Math.max(0, l.dep - t); t = l.arr; }
    }
    return w;
  }
  // 늦게 나서기: 첫 다리(택시, 따릉이)를 L초 늦춰 다시 셈. 늦추면 잡는 시간(23~02시 15분), 시각별 속도, 요금 시간대,
  //   따릉이 20분 칸 확률이 바뀌므로, 같은 길로 다시 세어 같은 첫 차에 닿고(deadline) 요금이 오르지 않고 따릉이 기준을 넘을 때만 늦춘 다리를 돌려줌
  function shiftFirst(X, l, L, deadline) {
    if (l.type === 'taxi') {
      const q = l._q;
      if (!q || !q.edges) return null;
      const hail = l.hail + L;
      let board = hail + (l.role === 'door' ? MM.W_END : wNext(hail)), wb = 0;
      if (l.waitBoundary && board < l.board) { wb = l.board - board; board = l.board; }   // 할증이 내려가는 때까지 기다리는 택시: 덜 기다림
      if (!taxiHours(board)) return null;
      const ex = taxiExact(q.src, board, q.edges, q.dropE, q.dropF, X.nto);
      const arrPlan = l.arrPlan + (board - l.board) + (l.cons ? MM.CONS : 1) * (ex.dur - q.dur0);
      if (arrPlan + l.walkEndSec > deadline + 0.5 || ex.hi > l.fare.hi || ex.lo > l.fare.lo) return null;
      return { ...l, hail, board, wait: board - hail, waitBoundary: wb, arr: ex.arr, arrPlan, lenM: ex.lenM, fare: { lo: ex.lo, hi: ex.hi }, geom: ex.geom,
        _q: { ...q, dur0: ex.dur } };
    }
    if (l.type === 'bike') {
      const tRent = l.tRent + L;
      if (!l._q || !rentOK(l._q.a, tRent, X.ntB, true)) return null;
      if (l.tRet + L + MM.RETURN + l.walkCSec + l.altExtra > deadline + 0.5) return null;
      return { ...l, tRent, tRet: l.tRet + L, rent: { ...l.rent, p: pAt(l._q.a, tRent, X.ntB) } };
    }
    return null;
  }
  // 다리 목록 → 지표(도착, 늦게 나서도 되는 몫, 걷기, 노출, 돈)
  function finishCard(X, out, c) {
    const rides = out.filter((l) => l.type === 'ride');
    // 늦게 나서도 되는 몫: 첫 차 출발 − 여유 − (지금 나섰을 때 그 정류소에 닿는 시각). 첫 다리가 택시나 따릉이면 1분 단위로 큰 쪽부터
    //   늦춘 다리를 다시 세어 처음 맞는 것(할증 경계까지 기다리는 택시는 그 기다림만큼 더 늦게 나설 수 있음)
    let late = 0, pSucc = c.p;
    const first = out[0];
    if (rides.length && first) {
      const r0 = rides[0], mg = mgOf(r0.mode);
      if (first.type === 'walk' && first.role === 'access') late = Math.max(0, r0.dep - mg - (X.T0 + first.sec));
      else if (first.type === 'taxi' || first.type === 'bike') {
        const deadline = r0.dep - Math.max(MM.BOARD, mg);
        const at = first.type === 'taxi' ? first.arrPlan + first.walkEndSec : first.tRet + MM.RETURN + first.walkCSec + first.altExtra;
        for (let L = Math.floor((deadline - at + (first.waitBoundary || 0)) / 60) * 60, n = 0; L >= 60 && n < 240; L -= 60, n++) {
          const s = shiftFirst(X, first, L, deadline);
          if (!s) continue;
          if (s.type === 'bike') {
            const p1 = first.rent.p > 0 ? c.p / first.rent.p * s.rent.p : c.p;
            if (p1 < MM.P_TRIP) continue;
            pSucc = p1;
          }
          out[0] = s; late = L;
          break;
        }
      }
    }
    let walkSec = 0, walkM = 0, farSec = 0, farM = 0, outSec = 0, bikeSec = 0, waitCurb = 0, taxiHi = 0, taxiLo = 0, nTaxi = 0, nBike = 0;
    const addW = (w) => { if (!w) return; walkSec += w.sec; walkM += w.m; farSec += w.farSec || 0; farM += w.farM || 0; outSec += w.outSec || 0; };
    for (const l of out) {
      if (l.type === 'walk') {
        if (l.role === 'transfer') { walkSec += l.sec || 0; walkM += Math.round((l.sec || 0) * SPEED); farSec += xferExpo(l); continue; }
        let w = l.alts && l.alts[0] && l.alts[0].farSec != null ? l.alts[0] : null;
        if (!w && l.role === 'access') w = walkPath(X.o, l.node, l.add, X.profile, false);
        if (!w && l.role === 'egress') w = walkPath(X.d, l.node, l.add, X.profile, true);
        if (w) addW(w); else { walkSec += l.sec || 0; walkM += l.m || 0; farSec += l.sec || 0; }
      } else if (l.type === 'taxi') { addW(l.walkTo); addW(l.walkFrom); waitCurb += l.wNormal + (l.waitBoundary || 0); taxiHi += l.fare.hi; taxiLo += l.fare.lo; nTaxi++; }
      else if (l.type === 'bike') { addW(l.walkTo); addW(l.walkFrom); bikeSec += l.rideSec; waitCurb += MM.RENT + MM.RETURN; nBike++; }
    }
    const lastL = out[out.length - 1];
    let arrive = c.arrive;
    if (lastL && lastL.type === 'taxi' && (lastL.role === 'egress' || lastL.role === 'door')) arrive = lastL.arr + lastL.walkEndSec;
    else if (lastL && lastL.type === 'bike' && (lastL.role === 'egress' || lastL.role === 'door')) arrive = lastL.tRet + MM.RETURN + lastL.walkCSec;
    const money = nTaxi || nBike ? { hi: taxiHi + (nBike ? MM.PASS : 0), lo: taxiLo + (nBike ? MM.PASS : 0) } : c.money;
    const kinds = [...new Set(out.filter((l) => l.type === 'taxi' || l.type === 'bike').map((l) => l.type))];
    const waitStop = stopWait(out, X.T0 + late);
    return { arrive, leave: X.T0 + late, late, money, walkSec: Math.round(walkSec), walkM: Math.round(walkM), farSec: Math.round(farSec), farM: Math.round(farM),
      outSec: Math.round(outSec), bikeSec: Math.round(bikeSec), waitCurb: Math.round(waitCurb), waitStop: Math.round(waitStop),
      expo: Math.round(farSec + bikeSec + waitCurb + waitStop), legs: out, kinds,
      transfers: Math.max(0, rides.length - 1), modes: [...new Set(rides.map((r) => r.mode))], pSucc, src: c.src, sameTrips: !!c.same,
      key: out.map((l) => (l.type === 'ride' ? `${l.line || l.name}@${l.dep}` : l.type === 'walk' ? '' : `${l.type}:${l.role}`)).join('|') + `|${money.hi}` };
  }
  // 기본 경로 여정(출력 모양)의 지표: 비교 기준
  function baseOf(X, jo) {
    if (!jo) return null;
    let walkSec = 0, walkM = 0, farSec = 0, farM = 0;
    for (const l of jo.legs) {
      if (l.type !== 'walk') continue;
      if (l.role === 'transfer') { walkSec += l.sec || 0; walkM += Math.round((l.sec || 0) * SPEED); farSec += xferExpo(l); continue; }
      let w = null;
      if (l.role === 'access') w = walkPath(X.o, l.node, l.add, X.profile, false);
      else if (l.role === 'egress') w = walkPath(X.d, l.node, l.add, X.profile, true);
      if (w) { walkSec += w.sec; walkM += w.m; farSec += w.farSec; farM += w.farM; } else { walkSec += l.sec || 0; walkM += l.m || 0; farSec += l.sec || 0; }
    }
    const waitStop = stopWait(jo.legs, jo.leave);
    return { arrive: jo.arrive, leave: jo.leave, walkSec: Math.round(walkSec), walkM: Math.round(walkM), farSec: Math.round(farSec), farM: Math.round(farM),
      waitStop: Math.round(waitStop), expo: Math.round(farSec + waitStop), transfers: jo.transfers, modes: jo.modes };
  }
  // 대표 카드만: 택시 다리마다 벌점 0(가장 빠른 길)일 때 요금, 거리, 도착(기사가 다른 길로 가면 요금이 달라짐)
  function addFast(X, card) {
    for (const l of card.legs) {
      if (l.type !== 'taxi' || !l._q) continue;
      const f = taxiLeg(l._q.src, l.board, l._q.dropE, l._q.dropF, X.nto, 0);
      if (f) Object.assign(l.fare, { fastLo: f.lo, fastHi: f.hi, fastM: f.lenM, fastArr: f.arr });
    }
  }
  const dropQ = (card) => { for (const l of card.legs) if (l.type === 'taxi' || l.type === 'bike') delete l._q; };
  // 대여소에 자전거가 없을 때 300m 안 다른 대여소: 가 보고(60초) 걸어가서(직선 × 1.3) 빌림.
  //   뒤에 탈 차가 있으면 그 차를 놓치지 않는 곳만, 도착지까지 자전거면 도착 시각을 다시 셈. 대여 가능 확률 80% 이상 가운데 가장 일찍 닿는 곳
  function altRent(X, card, leg) {
    const a = leg._q ? leg._q.a : -1;
    if (a < 0) return null;
    const pa = stPt(a), i = card.legs.indexOf(leg), nxt = card.legs.slice(i + 1).find((l) => l.type === 'ride');
    let best = null;
    for (const b of V.near[a]) {
      const pb = stPt(b), m = Math.hypot((pb.lon - pa.lon) * 88000, (pb.lat - pa.lat) * 110540);
      const tRent = leg.tRent + 60 + Math.max(60, m * 1.3 / SPEED), p = pAt(b, tRent, X.ntB);
      if (p < MM.P_ALT) continue;
      let arrive;
      if (nxt) {
        const ride = leg._q.c >= 0 ? bikeRide(b, leg._q.c) : null;   // 같은 대여소에 반납
        if (!ride) continue;
        if (tRent + MM.RENT + ride.sec + MM.RETURN + leg.walkCSec > nxt.dep - Math.max(MM.BOARD, mgOf(nxt.mode)) + 0.5) continue;
        arrive = card.arrive;
      } else {
        if (!X.eBike || X.eBike[b] >= INF) continue;
        arrive = tRent + MM.RENT + X.eBike[b];
      }
      if (!best || arrive < best.arrive - 30 || (Math.abs(arrive - best.arrive) <= 30 && p > best.p)) best = { name: V.names[b], m: Math.round(m / 10) * 10, p: Math.round(p * 100), arrive, lateBy: arrive - card.arrive };
    }
    return best;
  }
  // 못 잡거나 자전거가 없으면: 그 자리, 그 시각에서 기본 경로 방식(택시와 따릉이 없이)으로 다시 찾음
  function fallbackOf(X, card) {
    const leg = card.legs.find((l) => l.type === 'taxi' || l.type === 'bike');
    if (!leg) return null;
    let pt = null, at, tFail;
    if (leg.type === 'taxi') {
      tFail = leg.board + wNext(leg.board);               // 계획한 잡는 시간을 다 쓰고 같은 만큼 더 기다린 뒤 포기
      if (leg.role === 'access' || leg.role === 'door') { pt = X.o; at = '출발지'; }
      else { const g = leg.walkTo && leg.walkTo.geom; pt = g && g.length ? { lon: g[0][0], lat: g[0][1] } : null; at = leg.fromName; }
    } else {
      tFail = leg.tRent + MM.RENT + MM.ALT_WALK;           // 첫 대여소에서 못 빌리고 옆 대여소까지 가 봐도 없음
      pt = { lon: leg.rent.xy[0], lat: leg.rent.xy[1] };
      at = `${leg.rent.name} 대여소`;
    }
    if (!pt) return null;
    let best = null;
    const A2 = accessFrom(pt, X.profile);
    if (A2 && A2.acc.size) { const res = raptor(X.day, tFail, A2.acc, X.egr, false); if (res.length) best = { arrive: res[res.length - 1].arr, how: 'transit' }; }
    const sd = Math.hypot((pt.lon - X.d.lon) * 88000, (pt.lat - X.d.lat) * 110540);
    if (sd < 6000 && X.dsnap) {
      const s = snap(pt.lon, pt.lat);
      if (s) {
        dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], X.profile, WALK_ONLY_MAX * 3, X.dsnap.n);
        if (G.dist[X.dsnap.n] < INF) { const w = tFail + G.tim[X.dsnap.n] + X.dsnap.d / SPEED; if (!best || w < best.arrive) best = { arrive: w, how: 'walk', sec: G.tim[X.dsnap.n] }; }
      }
    }
    const what = leg.type === 'taxi' ? 'taxi' : 'bike';
    const alt = leg.type === 'bike' ? altRent(X, card, leg) : null;
    if (!best) return { what, at, tFail, none: true, warn: !alt, alt };
    const lateBy = best.arrive - card.arrive;
    return { what, at, tFail, arrive: best.arrive, how: best.how, lateBy, warn: lateBy > MM.FALLBACK_LATE && !(alt && alt.lateBy <= MM.FALLBACK_LATE), alt };
  }

  // ---------------- 계획 ----------------
  function planExtra(q, A, B, r6) {
    const t0 = performance.now();
    if (!V) return { error: 'notLoaded' };
    if (q.mode === 'arrive') return { note: 'arrive' };
    const prev = !!(r6.usedPrev && q.alt);
    const T0 = prev ? q.alt.t : q.t, day = prev ? q.alt.day : q.day;
    const nt = q.nt || { cur: 'wd', prev: 'wd' };
    const ntName = prev || T0 < 12 * HR ? nt.prev : nt.cur;
    const X = { T0, day, D: dayData(day), taxi: !!q.taxi, bike: !!q.bike, nto: ntName === 'he' ? 0 : 9, ntB: ntName === 'he' ? 0 : 1,
      acc: A.acc, egr: B.acc, profile: q.profile, o: q.o, d: q.d, dsnap: B.snap, accTaxi: new Map(), accBike: new Map(), egT: null, drops: [] };
    const notes = [], timing = {};
    const tick = (k, t) => { timing[k] = Math.round(performance.now() - t); };
    let t1 = performance.now();
    const O = nearFrom(q.o, q.profile), Dn = nearFrom(q.d, q.profile);
    tick('near', t1);
    if (!O || !Dn) return { error: 'noWalk' };
    if (X.taxi && !taxiHours(T0) && !taxiHours(T0 + 3 * HR)) notes.push('taxiHours');
    if (X.bike && slotOf(T0) < 0 && slotOf(T0 + 3 * HR) < 0) notes.push('bikeHours');
    if (X.taxi && !O.picks.length) notes.push('noPickO');
    if (X.taxi && !Dn.picks.length) notes.push('noPickD');
    if (X.bike && !O.sts.length && !Dn.sts.length) notes.push('noStation');
    // 출발 쪽 택시(보수: 잡는 시간 10~15분, 주행 × 1.15)
    t1 = performance.now();
    if (X.taxi && O.picks.length) {
      const srcs = [];
      for (const p of O.picks) { const hail = T0 + p.walk, board = hail + wNext(hail); if (taxiHours(board)) srcs.push({ e: p.e, f: p.f, t: board, hail, walk: p.walk, node: p.node }); }
      if (srcs.length) {
        carForward(srcs, X.nto, MM.CAR_CUT, INF);
        for (let s = 0; s < TR.S; s++) { if (TR.virt[s]) continue; const c = bestDrop(s, X.nto); if (c) X.accTaxi.set(s, mkTaxi(srcs[c.d.src], c.d, true, V.car.scs[c.j], { j: c.j })); }
      }
    }
    tick('taxiAccess', t1);
    // 도착 쪽 택시(거꾸로)
    t1 = performance.now();
    if (X.taxi && Dn.picks.length) { X.drops = Dn.picks; egressPrep(X, Dn.picks); }
    tick('taxiEgress', t1);
    // 따릉이: 도착 쪽(대여소 → 도착지), 출발 쪽(출발지 → 대여소 → 정류소)
    t1 = performance.now();
    X.eBike = new Float64Array(V.B).fill(INF); X.eBikeC = new Int32Array(V.B).fill(-1); X.eBikeR = new Float64Array(V.B); X.dWalk = new Float64Array(V.B).fill(INF);
    if (X.bike) {
      const bk = V.bike;
      for (const s of Dn.sts) X.dWalk[s.b] = s.walk;
      for (let a = 0; a < V.B; a++) for (let j = bk.bbo[a]; j < bk.bbo[a + 1]; j++) {
        const c = bk.bbd[j];
        if (X.dWalk[c] >= INF) continue;
        const v = bk.bbt[j] + MM.RETURN + X.dWalk[c];
        if (v < X.eBike[a]) { X.eBike[a] = v; X.eBikeC[a] = c; X.eBikeR[a] = bk.bbt[j]; }
      }
      for (const s of O.sts) {
        const tRent = T0 + s.walk;
        if (!rentOK(s.b, tRent, X.ntB, true)) continue;
        for (let j = bk.bbo[s.b]; j < bk.bbo[s.b + 1]; j++) {
          const c = bk.bbd[j], tRet = tRent + MM.RENT + bk.bbt[j];
          for (let k = V.bsOff[c]; k < V.bsOff[c + 1]; k++) {
            const q2 = V.bsStop[k], t = tRet + MM.RETURN + V.bsSec[k] + MM.ALT_EXTRA, cur = X.accBike.get(q2);
            if (!cur || t < cur.t) X.accBike.set(q2, { a: s.b, c, tRent, tRet, walkA: s.walk, walkC: V.bsSec[k], node: s.node, p: pAt(s.b, tRent, X.ntB), t });
          }
        }
      }
    }
    tick('bikePrep', t1);
    // 후보 1: 상태를 넓힌 RAPTOR + 적응형 ε
    t1 = performance.now();
    const cands = [];
    let b = Infinity, runs = 0, capHit = false;
    const runLog = [];
    while (true) {
      if (runs >= MM.MAX_RUNS) { capHit = true; break; }
      const res = raptorX(X, b);
      runs++;
      if (!res) { runLog.push([b, null, null]); break; }
      const money = moneyOf(res.segs);
      runLog.push([b, Math.round(res.arr), money.hi]);
      if (money.hi > 0) cands.push({ src: 'raptor', segs: res.segs, arrive: res.arr, money, walk: walkOf(res.segs), p: pOf(res.segs) });
      if (money.hi <= 0) break;
      let nb = Math.floor(Math.min(money.hi - 100, money.hi * MM.EPS_STEP) / 100) * 100;
      if (nb < TaxiFare.BANDS.day.base) { if (!X.bike || money.hi <= MM.PASS) break; nb = MM.PASS; }   // 택시는 4,800원 아래가 없음 → 따릉이만
      b = nb;
    }
    tick('raptor', t1);
    // 후보 2: 차편 고정 바꾸기: 기본 경로 여정의 처음과 마지막 걷기를 택시나 따릉이로(같은 차를 탐)
    t1 = performance.now();
    for (const jo of r6.journeys || []) {
      const rides = jo.legs.filter((l) => l.type === 'ride');
      const accL = jo.legs[0] && jo.legs[0].role === 'access' ? jo.legs[0] : null, egL = jo.legs[jo.legs.length - 1] && jo.legs[jo.legs.length - 1].role === 'egress' ? jo.legs[jo.legs.length - 1] : null;
      if (!rides.length || !accL || !egL) continue;
      const bs = { jo, s: accL.toStop, dep: rides[0].dep, mode: rides[0].mode, e: egL.fromStop, a: rides[rides.length - 1].arr, accL, egL };
      const coreWalk = jo.legs.reduce((w, l) => w + (l.type === 'walk' && l.role === 'transfer' ? l.sec : 0), 0);
      const ownWalk = bs.accL.sec + coreWalk + bs.egL.sec;
      const accOpts = [{ k: 'walk' }], egOpts = [{ k: 'walk' }];
      const needBy = bs.dep - Math.max(MM.BOARD, mgOf(bs.mode));
      if (X.taxi) { const x = X.accTaxi.get(bs.s); if (x && x.t <= needBy) accOpts.push({ k: 'taxiA', x }); }
      if (X.bike) { const x = X.accBike.get(bs.s); if (x && x.t <= needBy) accOpts.push({ k: 'bikeA', x }); }
      if (X.taxi) { const x = egTaxiOpt(X, bs.e, bs.a, INF); if (x) egOpts.push({ k: 'taxiE', x }); }
      if (X.bike) { const x = egBikeOpt(X, bs.e, bs.a); if (x) egOpts.push({ k: 'bikeE', x }); }
      for (const ao of accOpts) for (const eo of egOpts) {
        if (ao.k === 'walk' && eo.k === 'walk') continue;
        if (isTaxi(ao.k) && isTaxi(eo.k)) continue;
        const segs = [ao.k === 'walk' ? { k: 'walkV6', leg: bs.accL } : { k: ao.k, stop: bs.s, x: ao.x }, { k: 'coreV6' },
          eo.k === 'walk' ? { k: 'walkV6', leg: bs.egL } : { k: eo.k, stop: bs.e, x: eo.x }];
        const xs = segs.filter((s) => s.x);
        const walk = (ao.k === 'walk' ? bs.accL.sec : walkOf([segs[0]])) + coreWalk + (eo.k === 'walk' ? bs.egL.sec : walkOf([segs[2]]));
        cands.push({ src: 'fixed', segs, arrive: eo.k === 'walk' ? jo.arrive : eo.x.t, money: moneyOf(xs), walk, p: pOf(xs), same: true, base: bs, ownArr: jo.arrive, ownWalk });
      }
    }
    // 후보 3: 처음부터 끝까지 택시나 따릉이
    let doorCand = null;
    if (X.taxi && O.picks.length && Dn.picks.length) {
      const srcs = [];
      for (const p of O.picks) { const hail = T0 + p.walk, board = hail + MM.W_END; if (taxiHours(board)) srcs.push({ e: p.e, f: p.f, t: board, hail, walk: p.walk, node: p.node }); }
      if (srcs.length) {
        carForward(srcs, X.nto, MM.CAR_CUT_DOOR, INF);
        let best = null;
        // 내리는 곳 고르기도 길 고르기와 같은 값(시간 + km당 20초 + 걷기). 시간만 보면 1분 빠르고 5km 먼 하차점(서울 경계의 나가는 링크 등)을 고름(예: 강남역→복정역)
        for (const dp of Dn.picks) { const d = dropAt(dp.e, dp.f, X.nto); if (!d) continue; const k = d.arr + MM.KM_PEN * d.dist + dp.walk; if (!best || k < best.k) best = { k, t: d.arr + dp.walk, d, dp }; }
        if (best) {
          const x = mkTaxi(srcs[best.d.src], best.d, false, best.dp.walk, { drop: best.dp });
          doorCand = { src: 'door', segs: [{ k: 'taxiD', x }], arrive: x.t, money: { hi: x.hi, lo: x.lo }, walk: x.src.walk + x.walkEnd, p: 1 };
          cands.push(doorCand);
          const w = withWait(x);
          if (w) cands.push({ src: 'door', segs: [{ k: 'taxiD', x: w }], arrive: w.t, money: { hi: w.hi, lo: w.lo }, walk: w.src.walk + w.walkEnd, p: 1 });
        }
      }
    }
    if (X.bike) {
      let best = null;
      for (const s of O.sts) {
        const tRent = T0 + s.walk;
        if (X.eBike[s.b] >= INF || !rentOK(s.b, tRent, X.ntB, false)) continue;
        const t = tRent + MM.RENT + X.eBike[s.b];
        if (!best || t < best.t) best = { a: s.b, c: X.eBikeC[s.b], tRent, tRet: tRent + MM.RENT + X.eBikeR[s.b], walkA: s.walk, walkC: X.dWalk[X.eBikeC[s.b]], node: s.node, p: pAt(s.b, tRent, X.ntB), t };
      }
      if (best) cands.push({ src: 'door', segs: [{ k: 'bikeD', x: best }], arrive: best.t, money: { hi: MM.PASS, lo: MM.PASS }, walk: best.walkA + best.walkC, p: best.p });
    }
    tick('candidates', t1);
    // 비교 기준: 기본 경로 첫 여정(없으면 걷기만)
    t1 = performance.now();
    const jo0 = (r6.journeys || [])[0] || null;
    const base = jo0 ? baseOf(X, jo0) : null;
    let walkOnly = null;
    if (r6.walkOnly) {
      const w = walkPath(X.o, X.dsnap.n, X.dsnap.d / SPEED, X.profile, false);
      walkOnly = { arrive: T0 + r6.walkOnly.sec, walkSec: Math.round(r6.walkOnly.sec), walkM: r6.walkOnly.m, expo: Math.round(w ? w.farSec : r6.walkOnly.sec) };
    }
    // 거르기 1(표지 값): 여정 성공 확률, 기준보다 나은 점(1분 넘게 일찍 또는 걷기 5분 넘게 적게), (도착, 돈, 걷기) 비열위
    const refArr = Math.min(base ? base.arrive : INF, walkOnly ? walkOnly.arrive : INF), refWalk = base ? base.walkSec : walkOnly ? walkOnly.walkSec : INF;
    // 따릉이만 쓰는 후보(택시 없음, 따릉이는 1km 넘게): 기준보다 BIKE_LATE까지 늦어도 걷기가 5분 넘게 줄면 남김
    const bikeOnly = (c) => c.segs.some((s) => /^bike/.test(s.k)) && !c.segs.some((s) => isTaxi(s.k))
      && c.segs.every((s) => !/^bike/.test(s.k) || ((bikeRide(s.x.a, s.x.c) || {}).m || 0) >= MM.BIKE_MIN_M);
    const better = (c, arr, walk) => c.arrive < arr - MM.BETTER_ARR || c.walk < walk - MM.BETTER_WALK;
    const keep1 = (c) => {
      if (c.p < MM.P_TRIP) return false;
      // 기본 경로 여정의 처음과 마지막 걷기만 바꾼 후보는 먼저 그 여정보다 늦지 않고 나아야 함(첫 여정과만 견주면 다른 여정의 늦은 변형이 남음)
      if (c.src === 'fixed') {
        const bk = bikeOnly(c);
        if (c.arrive > c.ownArr + (bk ? MM.BIKE_OWN_LATE : 1)) return false;
        if (!(c.arrive < c.ownArr - MM.BETTER_ARR || c.walk < c.ownWalk - (bk ? MM.BIKE_GAIN_WALK : MM.BETTER_WALK))) return false;
      }
      // 같은 차편의 처음과 마지막 걷기만 따릉이로 바꾼 후보(버스는 그대로)는 위 검사로 충분. 버스 구간을 따릉이로 바꾼 후보는 10분 넘게 빨라야 함
      if (bikeOnly(c)) return c.src === 'fixed' ? c.arrive <= refArr + MM.BIKE_LATE : c.arrive <= refArr - MM.BIKE_SWAP_GAIN;
      return better(c, refArr, refWalk);
    };
    let C = cands.filter(keep1);
    const dom = (a, b2) => a.arrive <= b2.arrive && a.money.hi <= b2.money.hi && a.walk <= b2.walk && (a.arrive < b2.arrive || a.money.hi < b2.money.hi || a.walk < b2.walk);
    C = C.filter((c) => !C.some((o) => o !== c && dom(o, c)));
    C.sort((a, b2) => a.arrive - b2.arrive || a.money.hi - b2.money.hi);
    // 택시 없이 따릉이를 쓰는 후보는 도착순 8개(대개 택시)에 밀려 빠지지 않게 가장 빠른 3개를 더 넣음
    const Cb = X.bike ? C.filter(bikeOnly).slice(0, 3) : [];
    C = C.slice(0, MM.MAX_CARDS);
    for (const c of Cb) if (!C.includes(c)) C.push(c);
    // 카드 만들기(길을 다시 찾아 정확한 걷기, 먼 길 시간, 요금), 거르기 2: (도착, 돈, 노출) 비열위 → 대표 3개
    const cards = [], seen = new Set();
    for (const c of C) {
      const card = c.src === 'fixed' ? cardFixed(X, c) : cardOf(X, c);
      if (!card || seen.has(card.key)) continue;
      seen.add(card.key); cards.push(card);
    }
    const domC = (a, b2) => a.arrive <= b2.arrive && a.money.hi <= b2.money.hi && a.expo <= b2.expo && (a.arrive < b2.arrive || a.money.hi < b2.money.hi || a.expo < b2.expo);
    // 돈이 안 드는 기준(기본 경로 첫 여정, 걷기만)이 도착도 노출도 같거나 나으면 그 카드는 뺌(돈만 더 듦)
    const refs = [base, walkOnly].filter(Boolean);
    const byRef = (c) => refs.some((r) => r.arrive <= c.arrive && r.expo <= c.expo);
    // 거리 규칙: 택시 다리는 2km 이상, 따릉이 다리는 1km 이상 탈 때만 카드로 보여 줌
    const ruleOK = (c) => c.legs.every((l) => (l.type !== 'taxi' || (l.lenM || 0) >= MM.TAXI_MIN_M) && (l.type !== 'bike' || (l.rideM || 0) >= MM.BIKE_MIN_M));
    const cardsR = cards.filter(ruleOK);
    const P = cardsR.filter((c) => !byRef(c) && !cardsR.some((o) => o !== c && domC(o, c)));
    const pick = [];
    const add = (c, tag) => { if (!c) return; if (pick.includes(c)) c.tags.push(tag); else { c.tags = [tag]; pick.push(c); } };
    const byArr = [...P].sort((a, b2) => a.arrive - b2.arrive || a.money.hi - b2.money.hi);
    if (byArr[0] && byArr[0].arrive < refArr - MM.BETTER_ARR) add(byArr[0], 'fastest');   // 기준보다 빠를 때만 '가장 빠름'
    const lim = byArr.length ? Math.max(byArr[0].arrive + MM.NEAR_FAST, refArr < INF ? refArr : 0) : INF;
    const refExpo = Math.min(...refs.map((r) => r.expo), INF);
    const le = [...P].filter((c) => c.arrive <= lim).sort((a, b2) => a.expo - b2.expo || a.money.hi - b2.money.hi || a.arrive - b2.arrive)[0];
    if (le && le.expo < refExpo) add(le, 'leastExposure');       // 기준보다 덜 노출될 때만 '가장 덜 노출'
    add([...P].sort((a, b2) => a.money.hi - b2.money.hi || a.arrive - b2.arrive)[0], 'cheapest');
    // 따릉이 대표: 고른 카드에 택시 없는 따릉이 경로가 없으면, 따릉이 카드 가운데 가장 빨리 닿는 것 하나를 더함
    // (거르기 1을 지난 것: 기준보다 1분 넘게 일찍 또는 걷기 5분 넘게 적게. 늦어도 BIKE_LATE까지)
    if (X.bike && !pick.some((c) => c.kinds.includes('bike') && !c.kinds.includes('taxi'))) {
      add(cardsR.filter((c) => c.kinds.includes('bike') && !c.kinds.includes('taxi') && c.arrive <= refArr + MM.BIKE_LATE)
        .sort((a, b2) => a.arrive - b2.arrive || a.expo - b2.expo)[0], 'withBike');
    }
    pick.sort((a, b2) => a.arrive - b2.arrive);
    // '가장 쌈'은 돈이 안 드는 기준(대중교통, 걷기)이 없을 때만. 기준이 있으면 대중교통이 더 쌈. 카드는 그대로 둠
    if (refs.length) for (const c of pick) c.tags = c.tags.filter((t) => t !== 'cheapest');
    // 처음부터 끝까지 택시(늘 비교로 보여 줌: 대표에 없으면 따로)
    const isDoorTaxi = (c) => c.src === 'door' && c.kinds.length === 1 && c.kinds[0] === 'taxi';
    let doorTaxi = null;
    if (!pick.some(isDoorTaxi)) doorTaxi = cards.find(isDoorTaxi) || (doorCand ? cardOf(X, doorCand) : null);
    if (doorTaxi && !ruleOK(doorTaxi)) doorTaxi = null;
    tick('cards', t1);
    t1 = performance.now();
    for (const c of doorTaxi ? [...pick, doorTaxi] : pick) { addFast(X, c); c.fallback = fallbackOf(X, c); dropQ(c); }
    tick('fallback', t1);
    return { ok: true, ms: Math.round(performance.now() - t0), timing, T0, day, ntype: ntName, cards: pick, doorTaxi,
      base, walkOnly, notes, runs, runLog, capHit, nCand: cands.length, nCards: cards.length, nPareto: P.length,
      nights: V.nights };
  }

  globalThis.loadV7 = loadV7;
  globalThis.planExtra = planExtra;
  globalThis.__mm = { MM, fareLin, cheaperAt, slotOf, hIdx, taxiHours, wNext, drive, taxiLeg, pAt, rentOK, get V() { return V; } };
})();
