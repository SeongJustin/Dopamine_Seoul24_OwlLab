// 택시 수요 알림(시연): taxi.html
// 막차계산기에서 '택시'를 고른 검색을 행정동 × 30분으로 익명 집계(10건 미만 가림)해 택시 플랫폼에 보내고,
// 플랫폼과 기사가 그 공유본을 보고 빈 차를 미리 보내는 흐름을 가상 하룻밤으로 보여 줌.
// 자료: data/taxi_sim.json(.gz로 들어 있음. 풀린 자료를 못 받으면 .gz를 받아 브라우저에서 풂)
//       = scripts/app/build_taxi_sim.py(콘솔 택시 공유본 원본, 행정동 경계, 밤 인구 칸, 동쌍 비율, TOPIS 밤 속도)
// 가상 하룻밤(난수 고정): 동 × 30분 칸 기댓값 = 콘솔 4주 가상 검색(2%) ÷ 밤 수 × (이용 가정 ÷ 2%) → 포아송으로 요청 수,
//   칸 안 시각은 고르게, 타는 자리와 내리는 자리는 그 동 밤 인구 칸에서, 내리는 동은 동쌍 비율로. 요청마다 '칸이 시작되기 전에 검색했는지'(P_PRE).
// 공유본: 칸이 시작될 때(00:00, 00:30 …) 그 칸에 떠날 검색 가운데 이미 들어온 것만 동별로 계산 → 10건 미만 가림, 합계로 되짚지 못하게 2차 가림.
// 배차 모형(단순): 같은 요청, 같은 빈 차 N대, 같은 배차 규칙(가장 가까운 빈 차, 4km 안)으로 두 경우를 견줌
//   A 공유본 활용: 공유본이 오면 빈 차를 보이는 동에 '건수만큼'(한 건에 한 대) 가까운 차부터 보냄(6km 안), 손님을 내린 차도 자리가 남은 동으로
//   B 공유본 없이: 손님을 내린 곳 근처(1.5km)를 천천히 돌며 기다림
// 화면과 지도는 console.js, console_layers.js와 같은 바탕(Leaflet, protomaps, seoul.pmtiles). 서버, 위치 권한, 바깥 주소를 쓰지 않음.
// module.exports 부분은 node에서 모형만 불러 쓸 때.
'use strict';
(function (root) {
  // ---------------- 가정(화면 '가정' 칸에 같은 값을 적음) ----------------
  const P = {
    K: 10,              // 가림 기준(건): 콘솔과 같음
    P_PRE: 0.7,         // 그 30분에 떠날 검색 가운데 칸이 시작되기 전에 들어온 몫(공유본에 들어감)
    DETOUR: 1.3,        // 직선 → 길 거리
    R_COVER: 1000,      // '가까이 빈 차' 기준(직선 m)
    R_MATCH: 4000,      // 이 안(직선)에 빈 차가 없으면 못 잡음
    CRUISE_R: 1500,     // B(와 A의 남는 차): 손님을 내린 곳 둘레(m)를 돎
    STAY_R: 700,        // A: 보낸 동 가운데 둘레(m)에서 기다림
    D_MAX: 6000,        // A: 이보다 먼(직선) 동으로는 보내지 않음
    GAMMA: 1.0,         // A: 공유본 건수 × 1대까지 그 동에 둠(한 건에 한 대)
    CRUISE_F: 0.5,      // 도는 속도 = 밤 속도 × 0.5
    HOLD: [1, 4],       // 돌다가 멈춰 기다리는 시간(분, 고르게)
    INIT_HOLD: 4,       // 00:00에 처음 기다리는 시간(분, 0~)
    T_END: 300,         // 05:00(분)
  };
  const SLOT_MIN = 30;

  // ---------------- 난수(시드 고정) ----------------
  function makeRng(seed) {
    let s = seed >>> 0;
    const sm = () => { s = (s + 0x9e3779b9) | 0; let z = s; z = Math.imul(z ^ (z >>> 16), 0x85ebca6b); z = Math.imul(z ^ (z >>> 13), 0xc2b2ae35); return (z ^ (z >>> 16)) >>> 0; };
    let a = sm(), b = sm(), c = sm(), d = sm();
    const f = () => {
      a |= 0; b |= 0; c |= 0; d |= 0;
      const t = (((a + b) | 0) + d) | 0;
      d = (d + 1) | 0; a = b ^ (b >>> 9); b = (c + (c << 3)) | 0; c = (c << 21) | (c >>> 11); c = (c + t) | 0;
      return (t >>> 0) / 4294967296;
    };
    for (let i = 0; i < 12; i++) f();
    return f;
  }
  const mix = (...xs) => xs.reduce((h, x) => Math.imul(h ^ (x >>> 0), 0x01000193) >>> 0, 0x811c9dc5);
  function poisson(lam, r) {                       // 크누스(기댓값이 작음: 칸마다 많아야 수백)
    if (!(lam > 0)) return 0;
    if (lam > 500) return Math.max(0, Math.round(lam + Math.sqrt(lam) * Math.sqrt(-2 * Math.log(r() || 1e-12)) * Math.cos(2 * Math.PI * r())));
    let n = 0, p = 1;
    const lim = Math.exp(-lam);
    for (;;) { p *= r(); if (p <= lim) return n; n++; }
  }
  // 누적 무게 배열에서 하나(lo..hi-1)
  function pick(cum, lo, hi, u) {
    const tot = cum[hi - 1], x = u * tot;
    let a = lo, b = hi - 1;
    while (a < b) { const m = (a + b) >> 1; if (cum[m] > x) b = m; else a = m + 1; }
    return a;
  }

  // ---------------- 자료 → 모형 세계 ----------------
  function buildWorld(J) {
    const nD = J.dongs.length, KX = J.kx, KY = J.ky, S = J.slots.length;
    const cx = new Float64Array(nD), cy = new Float64Array(nD);
    J.dongs.forEach((d, i) => { cx[i] = (d.p[0] - 127) * KX; cy[i] = (d.p[1] - 37.55) * KY; });
    // 밤 인구 칸(동마다 이어 붙임) + 동 안 누적 무게
    let nc = 0;
    for (const f of J.cells) nc += f.length / 3;
    const cs = new Int32Array(nD + 1), cxs = new Float64Array(nc), cys = new Float64Array(nc), cum = new Float64Array(nc), cpop = new Float64Array(nc);
    let k = 0;
    J.cells.forEach((f, i) => {
      cs[i] = k; let acc = 0;
      for (let j = 0; j < f.length; j += 3) { cxs[k] = f[j]; cys[k] = f[j + 1]; acc += f[j + 2]; cum[k] = acc; cpop[k] = f[j + 2]; k++; }
    });
    cs[nD] = k;
    // 칸 찾기 격자(500m): 도는 차가 강이나 산 한가운데로 가지 않게 가까운 인구 칸에 붙임
    const CG = 500;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i < nc; i++) { x0 = Math.min(x0, cxs[i]); y0 = Math.min(y0, cys[i]); x1 = Math.max(x1, cxs[i]); y1 = Math.max(y1, cys[i]); }
    x0 -= 2000; y0 -= 2000; x1 += 2000; y1 += 2000;
    const cgw = Math.ceil((x1 - x0) / CG), cgh = Math.ceil((y1 - y0) / CG);
    const cgCount = new Int32Array(cgw * cgh + 1);
    const cgOf = (x, y) => Math.min(cgh - 1, Math.max(0, Math.floor((y - y0) / CG))) * cgw + Math.min(cgw - 1, Math.max(0, Math.floor((x - x0) / CG)));
    for (let i = 0; i < nc; i++) cgCount[cgOf(cxs[i], cys[i]) + 1]++;
    for (let i = 0; i < cgw * cgh; i++) cgCount[i + 1] += cgCount[i];
    const cgIdx = new Int32Array(nc), fill = cgCount.slice(0, cgw * cgh);
    for (let i = 0; i < nc; i++) cgIdx[fill[cgOf(cxs[i], cys[i])]++] = i;
    // 내리는 동(누적)
    const dest = {};
    for (const nt of Object.keys(J.dest)) {
      dest[nt] = J.dest[nt].map((f) => {
        const n = f.length / 2, ds = new Int32Array(n), c = new Float64Array(n);
        let acc = 0;
        for (let j = 0; j < n; j++) { ds[j] = f[2 * j]; acc += f[2 * j + 1]; c[j] = acc; }
        return { ds, c };
      });
    }
    return { J, nD, S, KX, KY, cx, cy, cs, cxs, cys, cum, cpop, nc, CG, cx0: x0, cy0: y0, cgw, cgh, cgCount, cgIdx, cgOf, dest };
  }
  const speedAt = (W, nt, t) => { const sp = W.J.speed[nt]; return sp[Math.max(0, Math.min(sp.length - 1, Math.floor(t / 60)))]; };   // km/h
  const mPerMin = (W, nt, t) => speedAt(W, nt, t) * 1000 / 60;
  // 동 안 자리(인구 칸 → 칸 안 ±110m)
  function pointIn(W, i, r) {
    const a = W.cs[i], b = W.cs[i + 1];
    if (b <= a) return [W.cx[i], W.cy[i]];
    const c = pick(W.cum, a, b, r());
    return [W.cxs[c] + (r() - 0.5) * 220, W.cys[c] + (r() - 0.5) * 220];
  }
  // (x, y)에서 400m 안 가장 가까운 인구 칸(없으면 -1)
  function nearCell(W, x, y) {
    const gx = Math.floor((x - W.cx0) / W.CG), gy = Math.floor((y - W.cy0) / W.CG);
    let best = -1, bd = 400 * 400;
    for (let j = gy - 1; j <= gy + 1; j++) {
      if (j < 0 || j >= W.cgh) continue;
      for (let i = gx - 1; i <= gx + 1; i++) {
        if (i < 0 || i >= W.cgw) continue;
        const g = j * W.cgw + i;
        for (let k = W.cgCount[g]; k < W.cgCount[g + 1]; k++) {
          const c = W.cgIdx[k], dx = W.cxs[c] - x, dy = W.cys[c] - y, d = dx * dx + dy * dy;
          if (d < bd) { bd = d; best = c; }
        }
      }
    }
    return best;
  }

  // ---------------- 가상 하룻밤 ----------------
  // opt: { nt: 'wd' | 'he', a: 이용 가정(어려운 동쌍 차량 이동 가운데 막차계산기에서 택시를 골라 타는 몫), seed }
  function makeNight(W, opt) {
    const J = W.J, nt = opt.nt, S = W.S, nD = W.nD;
    const r = makeRng(mix(opt.seed, nt === 'he' ? 2 : 1, Math.round(opt.a * 1000)));
    const scale = opt.a / J.rate / J.nights[nt];
    const T = [], O = [], D = [], PX = [], PY = [], QX = [], QY = [], PRE = [];
    const lamSum = new Float64Array(S);
    for (let s = 0; s < S; s++) {
      for (let i = 0; i < nD; i++) {
        const lam = J.o4w[nt][i][s] * scale;
        if (!(lam > 0)) continue;
        lamSum[s] += lam;
        const n = poisson(lam, r), dl = W.dest[nt][i];
        for (let k = 0; k < n; k++) {
          const d = dl.ds.length ? dl.ds[pick(dl.c, 0, dl.ds.length, r())] : i;
          const p = pointIn(W, i, r), q = pointIn(W, d, r);
          T.push(s * SLOT_MIN + r() * SLOT_MIN); O.push(i); D.push(d); PX.push(p[0]); PY.push(p[1]); QX.push(q[0]); QY.push(q[1]);
          PRE.push(r() < P.P_PRE ? 1 : 0);
        }
      }
    }
    const n = T.length, ord = Array.from({ length: n }, (_, k) => k).sort((a, b) => T[a] - T[b] || a - b);
    const N = {
      n, nt, a: opt.a, seed: opt.seed,
      t: Float64Array.from(ord, (k) => T[k]), o: Int32Array.from(ord, (k) => O[k]), d: Int32Array.from(ord, (k) => D[k]),
      px: Float64Array.from(ord, (k) => PX[k]), py: Float64Array.from(ord, (k) => PY[k]), qx: Float64Array.from(ord, (k) => QX[k]), qy: Float64Array.from(ord, (k) => QY[k]),
      pre: Uint8Array.from(ord, (k) => PRE[k]), lamSum,
    };
    // 칸마다 실제 요청 수와 공유본(칸이 시작되기 전에 들어온 검색)
    N.slotN = new Int32Array(S);
    const cnt = Array.from({ length: S }, () => new Int32Array(nD));
    for (let k = 0; k < n; k++) { const s = Math.min(S - 1, Math.floor(N.t[k] / SLOT_MIN)); N.slotN[s]++; if (N.pre[k]) cnt[s][N.o[k]]++; }
    N.push = cnt.map((c, s) => maskColumn(c, s));
    return N;
  }

  // ---------------- 가림(한 칸짜리 표: 동 × 다음 30분 + 서울 합계) ----------------
  // 콘솔(js/console_layers.js maskTable)과 같은 규칙을 한 칸 표에 씀: 10건 미만은 가림(1차). 합계가 보이면 가린 칸이 하나뿐이거나
  // 가린 칸 합이 10 미만일 때 보이는 칸 가운데 가장 작은 것부터 더 가림(2차 가림): 합계에서 빼서 한 동의 값을 알아내지 못하게.
  // 돌려줌 { c: 원래 값(시연 확인용, 공유본에는 넣지 않음), v: 보내는 값(Int32Array, 가림 = -1), total: 서울 합계(가리면 null), vis[], hid1, hid2 }
  function maskColumn(c, s) {
    const n = c.length, K = P.K, v = new Int32Array(n);
    let tot = 0, hid1 = 0, hid2 = 0, hs = 0, hn = 0;
    for (let i = 0; i < n; i++) { tot += c[i]; if (c[i] < K) { v[i] = -1; hid1++; hn++; hs += c[i]; } else v[i] = c[i]; }
    let total = tot >= K ? tot : null;
    if (total != null) {
      while (hn > 0 && (hn === 1 || hs < K)) {
        let m = -1;
        for (let i = 0; i < n; i++) if (v[i] >= 0 && (m < 0 || v[i] < v[m])) m = i;
        if (m < 0) { total = null; break; }
        hs += v[m]; v[m] = -1; hn++; hid2++;
      }
    }
    const vis = [];
    let visSum = 0;
    for (let i = 0; i < n; i++) if (v[i] >= 0) { vis.push(i); visSum += v[i]; }
    vis.sort((a, b) => v[b] - v[a] || a - b);
    return { s, c, v, total, vis, visSum, hid1, hid2, raw: tot };
  }

  // ---------------- 배차 모형 ----------------
  // 차 상태: 0 빈 차(돌거나 기다림), 1 빈 차(공유본 동으로 가는 중, A만), 2 손님에게 가는 중, 3 손님 태움
  const ST_IDLE = 0, ST_REPOS = 1, ST_PICK = 2, ST_OCC = 3;
  const GG = 1000;                                  // 빈 차 찾기 격자(m)
  function Fleet(W, N, nCars, strat, seed) {
    this.W = W; this.N = N; this.nCars = nCars; this.A = strat === 'A'; this.seed = seed;
    this.reset();
  }
  Fleet.prototype.reset = function () {
    const W = this.W, N = this.N, M = this.nCars, nD = W.nD, S = W.S;
    this.t = -1e-9;
    this.st = new Uint8Array(M);
    this.x0 = new Float64Array(M); this.y0 = new Float64Array(M); this.t0 = new Float64Array(M);
    this.x1 = new Float64Array(M); this.y1 = new Float64Array(M); this.t1 = new Float64Array(M); this.th = new Float64Array(M);
    this.ax = new Float64Array(M); this.ay = new Float64Array(M); this.ar = new Float64Array(M);
    this.ver = new Int32Array(M); this.tgt = new Int32Array(M).fill(-1); this.req = new Int32Array(M).fill(-1);
    this.mileE = 0; this.mileO = 0;                // 빈 차, 손님 태운 주행(길 km)
    this.repos = 0;                                // 공유본 동으로 보낸 횟수
    this.cap = new Int32Array(nD); this.asg = new Int32Array(nD); this.capOn = false;
    // 요청 결과
    this.near = new Float32Array(N.n).fill(NaN); this.wait = new Float32Array(N.n).fill(NaN); this.pk = new Float32Array(N.n).fill(NaN);
    this.ri = 0; this.pi = 0;                     // 다음 요청, 다음 공유본
    this.sum = { n: 0, cover: 0, match: 0, wait: 0, pick: 0 };
    this.bySlot = Array.from({ length: S }, () => ({ n: 0, cover: 0, match: 0, wait: 0, pick: 0 }));
    // 사건 힙(작은 값이 위): 차 i의 다음 사건(움직임 끝 + 기다림 끝)
    this.ht = []; this.hi = []; this.hv = [];
    // 빈 차 격자
    let gx0 = Infinity, gy0 = Infinity, gx1 = -Infinity, gy1 = -Infinity;
    for (let i = 0; i < W.nc; i++) { gx0 = Math.min(gx0, W.cxs[i]); gy0 = Math.min(gy0, W.cys[i]); gx1 = Math.max(gx1, W.cxs[i]); gy1 = Math.max(gy1, W.cys[i]); }
    this.gx0 = gx0 - 3000; this.gy0 = gy0 - 3000;
    this.gw = Math.ceil((gx1 + 3000 - this.gx0) / GG); this.gh = Math.ceil((gy1 + 3000 - this.gy0) / GG);
    this.grid = Array.from({ length: this.gw * this.gh }, () => []);
    this.gcell = Array.from({ length: M }, () => []);
    this.seen = new Int32Array(M); this.stamp = 0;
    // 처음 자리: 첫 두 칸(o4w 0, 1번 칸) 승차 수요 비율로 동을 고르고, 반은 그 동에서 손님을 내려준 동(W.dest 비율)으로 옮김. A와 B는 같은 처음 자리
    const r = makeRng(mix(this.seed, 77, M)), oc = new Float64Array(nD);
    let acc = 0;
    for (let i = 0; i < nD; i++) { acc += W.J.o4w[N.nt][i][0] + W.J.o4w[N.nt][i][1] + 1e-6; oc[i] = acc; }
    this.rc = makeRng(mix(this.seed, 99, this.A ? 1 : 2));   // 도는 길(A와 B 따로, 같은 요청과 같은 처음 자리)
    for (let i = 0; i < M; i++) {
      let d = pick(oc, 0, nD, r());
      if (r() < 0.5) { const dl = W.dest[N.nt][d]; if (dl.ds.length) d = dl.ds[pick(dl.c, 0, dl.ds.length, r())]; }
      const p = pointIn(W, d, r);
      this.ax[i] = p[0]; this.ay[i] = p[1]; this.ar[i] = P.CRUISE_R;
      this.setSeg(i, p[0], p[1], p[0], p[1], 0, 0, r() * P.INIT_HOLD);
    }
  };
  // 힙
  Fleet.prototype.hpush = function (t, i, v) {
    const T = this.ht, I = this.hi, V = this.hv;
    let k = T.length; T.push(t); I.push(i); V.push(v);
    while (k > 0) { const p = (k - 1) >> 1; if (T[p] <= t) break; T[k] = T[p]; I[k] = I[p]; V[k] = V[p]; k = p; }
    T[k] = t; I[k] = i; V[k] = v;
  };
  Fleet.prototype.hpop = function () {
    const T = this.ht, I = this.hi, V = this.hv, n = T.length - 1;
    const t = T[0], i = I[0], v = V[0], lt = T[n], li = I[n], lv = V[n];
    T.pop(); I.pop(); V.pop();
    if (n > 0) {
      let k = 0;
      for (;;) {
        let c = 2 * k + 1; if (c >= n) break;
        if (c + 1 < n && T[c + 1] < T[c]) c++;
        if (T[c] >= lt) break;
        T[k] = T[c]; I[k] = I[c]; V[k] = V[c]; k = c;
      }
      T[k] = lt; I[k] = li; V[k] = lv;
    }
    this._t = t; this._i = i; this._v = v;
  };
  // 격자(빈 차만): 지금 움직이는 줄의 네모가 걸친 칸에 올림
  Fleet.prototype.gUnreg = function (i) {
    const L = this.gcell[i];
    for (let k = 0; k < L.length; k++) { const a = this.grid[L[k]], j = a.indexOf(i); if (j >= 0) { a[j] = a[a.length - 1]; a.pop(); } }
    L.length = 0;
  };
  Fleet.prototype.gReg = function (i) {
    this.gUnreg(i);
    const c = (v, o, n) => Math.min(n - 1, Math.max(0, Math.floor((v - o) / GG)));
    const i0 = c(Math.min(this.x0[i], this.x1[i]), this.gx0, this.gw), i1 = c(Math.max(this.x0[i], this.x1[i]), this.gx0, this.gw);
    const j0 = c(Math.min(this.y0[i], this.y1[i]), this.gy0, this.gh), j1 = c(Math.max(this.y0[i], this.y1[i]), this.gy0, this.gh);
    const L = this.gcell[i];
    for (let j = j0; j <= j1; j++) for (let k = i0; k <= i1; k++) { const g = j * this.gw + k; this.grid[g].push(i); L.push(g); }
  };
  Fleet.prototype.posX = function (i, t) { const t0 = this.t0[i], t1 = this.t1[i]; return t >= t1 || t1 <= t0 ? this.x1[i] : this.x0[i] + (this.x1[i] - this.x0[i]) * Math.max(0, (t - t0) / (t1 - t0)); };
  Fleet.prototype.posY = function (i, t) { const t0 = this.t0[i], t1 = this.t1[i]; return t >= t1 || t1 <= t0 ? this.y1[i] : this.y0[i] + (this.y1[i] - this.y0[i]) * Math.max(0, (t - t0) / (t1 - t0)); };
  // 새 움직임(dur분 걸려 (x1, y1)로, 닿은 뒤 hold분 기다림): 사건 하나를 힙에 넣음
  Fleet.prototype.setSeg = function (i, x0, y0, x1, y1, t0, dur, hold) {
    this.x0[i] = x0; this.y0[i] = y0; this.x1[i] = x1; this.y1[i] = y1; this.t0[i] = t0; this.t1[i] = t0 + dur; this.th[i] = t0 + dur + hold;
    this.ver[i]++;
    this.hpush(this.th[i], i, this.ver[i]);
    if (this.st[i] <= ST_REPOS) this.gReg(i); else this.gUnreg(i);
  };
  // 지금 움직임을 t에서 끊음(달린 만큼 주행에 더함) → 지금 자리
  Fleet.prototype.cut = function (i, t) {
    const x = this.posX(i, t), y = this.posY(i, t);
    const L = Math.hypot(x - this.x0[i], y - this.y0[i]) * P.DETOUR / 1000;
    if (this.st[i] === ST_OCC) this.mileO += L; else this.mileE += L;
    return [x, y];
  };
  Fleet.prototype.done = function (i) {           // 움직임을 끝까지 달림
    const L = Math.hypot(this.x1[i] - this.x0[i], this.y1[i] - this.y0[i]) * P.DETOUR / 1000;
    if (this.st[i] === ST_OCC) this.mileO += L; else this.mileE += L;
  };
  // 돎: 둘레(ar) 안 아무 곳 → 가까운 인구 칸에 붙여 천천히 감, 닿으면 잠깐 기다림
  Fleet.prototype.cruise = function (i, t, x, y) {
    const W = this.W, r = this.rc;
    let tx = this.ax[i], ty = this.ay[i];
    for (let k = 0; k < 4; k++) {
      const ang = r() * 2 * Math.PI, rad = this.ar[i] * Math.sqrt(r());
      const c = nearCell(W, this.ax[i] + rad * Math.cos(ang), this.ay[i] + rad * Math.sin(ang));
      if (c >= 0) { tx = W.cxs[c] + (r() - 0.5) * 200; ty = W.cys[c] + (r() - 0.5) * 200; break; }
    }
    const v = mPerMin(W, this.N.nt, t) * P.CRUISE_F;
    this.st[i] = ST_IDLE;
    this.setSeg(i, x, y, tx, ty, t, Math.hypot(tx - x, ty - y) * P.DETOUR / v, P.HOLD[0] + r() * (P.HOLD[1] - P.HOLD[0]));
  };
  // 공유본 동 k로 보냄(A)
  Fleet.prototype.send = function (i, k, t, x, y) {
    const W = this.W, p = pointIn(W, k, this.rc), v = mPerMin(W, this.N.nt, t);
    this.st[i] = ST_REPOS; this.tgt[i] = k; this.repos++;
    this.ax[i] = W.cx[k]; this.ay[i] = W.cy[k]; this.ar[i] = P.STAY_R;
    this.setSeg(i, x, y, p[0], p[1], t, Math.hypot(p[0] - x, p[1] - y) * P.DETOUR / v, 0);
  };
  // 손님을 내린 빈 차(또는 공유본 계획에서 빠진 차)가 할 일
  Fleet.prototype.idle = function (i, t, x, y, fresh) {
    this.tgt[i] = -1;
    if (this.A && this.capOn) {
      const ps = this.N.push[this.pi - 1];
      let best = -1, bd = P.D_MAX;
      for (const k of ps.vis) {
        if (this.asg[k] >= this.cap[k]) continue;
        const d = Math.hypot(this.W.cx[k] - x, this.W.cy[k] - y);
        if (d < bd) { bd = d; best = k; }
      }
      if (best >= 0) {
        this.asg[best]++;
        if (bd <= P.STAY_R) { this.tgt[i] = best; this.ax[i] = this.W.cx[best]; this.ay[i] = this.W.cy[best]; this.ar[i] = P.STAY_R; }
        else return this.send(i, best, t, x, y);
      }
    }
    if (this.tgt[i] < 0) { this.ax[i] = x; this.ay[i] = y; this.ar[i] = P.CRUISE_R; }
    this.st[i] = ST_IDLE;
    // 손님을 막 내렸으면 잠깐 서 있다가 돎
    if (fresh) this.setSeg(i, x, y, x, y, t, 0, P.HOLD[0] + this.rc() * (P.HOLD[1] - P.HOLD[0]));
    else this.cruise(i, t, x, y);
  };
  // 공유본 도착(A만 씀): 보이는 동을 건수 큰 순으로, '건수 × GAMMA'대까지 6km 안 가까운 빈 차부터
  Fleet.prototype.onPush = function (s, t) {
    if (!this.A) return;
    const W = this.W, ps = this.N.push[s], M = this.nCars;
    this.cap.fill(0); this.asg.fill(0); this.capOn = true;
    for (const k of ps.vis) this.cap[k] = Math.ceil(P.GAMMA * ps.v[k]);
    const used = new Uint8Array(M), keep = new Uint8Array(M);
    const RC = Math.ceil(P.D_MAX / GG) + 1;
    for (const k of ps.vis) {
      const kx = W.cx[k], ky = W.cy[k];
      const ci = Math.floor((kx - this.gx0) / GG), cj = Math.floor((ky - this.gy0) / GG);
      const cand = [];
      this.stamp++;
      for (let j = cj - RC; j <= cj + RC; j++) {
        if (j < 0 || j >= this.gh) continue;
        for (let q = ci - RC; q <= ci + RC; q++) {
          if (q < 0 || q >= this.gw) continue;
          const a = this.grid[j * this.gw + q];
          for (let z = 0; z < a.length; z++) {
            const i = a[z];
            if (this.seen[i] === this.stamp || used[i]) continue;
            this.seen[i] = this.stamp;
            const d = Math.hypot(this.posX(i, t) - kx, this.posY(i, t) - ky);
            if (d <= P.D_MAX) cand.push(d, i);
          }
        }
      }
      const ord = [];
      for (let z = 0; z < cand.length; z += 2) ord.push(z);
      ord.sort((a, b) => cand[a] - cand[b] || cand[a + 1] - cand[b + 1]);
      for (let z = 0; z < ord.length && this.asg[k] < this.cap[k]; z++) {
        const d = cand[ord[z]], i = cand[ord[z] + 1];
        used[i] = 1; this.asg[k]++;
        if (this.st[i] === ST_REPOS && this.tgt[i] === k) continue;            // 이미 그 동으로 가는 중
        if (d <= P.STAY_R) {                                                   // 이미 그 둘레: 거기서 기다림
          if (this.st[i] === ST_REPOS) { const p = this.cut(i, t); this.st[i] = ST_IDLE; this.tgt[i] = k; this.ax[i] = W.cx[k]; this.ay[i] = W.cy[k]; this.ar[i] = P.STAY_R; this.cruise(i, t, p[0], p[1]); }
          else { this.tgt[i] = k; this.ax[i] = W.cx[k]; this.ay[i] = W.cy[k]; this.ar[i] = P.STAY_R; keep[i] = 1; }
        } else { const p = this.cut(i, t); this.send(i, k, t, p[0], p[1]); }
      }
    }
    // 계획에서 빠진 빈 차: 다른 동으로 가던 차는 그 자리에서 멈춰 돎
    for (let i = 0; i < M; i++) {
      if (used[i]) continue;
      if (this.st[i] === ST_REPOS) { const p = this.cut(i, t); this.tgt[i] = -1; this.st[i] = ST_IDLE; this.ax[i] = p[0]; this.ay[i] = p[1]; this.ar[i] = P.CRUISE_R; this.cruise(i, t, p[0], p[1]); }
      else if (this.st[i] === ST_IDLE && this.tgt[i] >= 0 && !keep[i]) this.tgt[i] = -1;
    }
  };
  // 요청: 가장 가까운 빈 차(직선), 4km 안이면 배차
  Fleet.prototype.onReq = function (r) {
    const N = this.N, t = N.t[r], px = N.px[r], py = N.py[r];
    const ci = Math.floor((px - this.gx0) / GG), cj = Math.floor((py - this.gy0) / GG);
    let best = Infinity, bi = -1;
    this.stamp++;
    const RMAX = Math.ceil(P.R_MATCH / GG) + 1;
    for (let ring = 0; ring <= RMAX; ring++) {
      if (ring > 0 && (ring - 1) * GG >= best) break;
      for (let j = cj - ring; j <= cj + ring; j++) {
        if (j < 0 || j >= this.gh) continue;
        const edge = j === cj - ring || j === cj + ring;
        for (let q = ci - ring; q <= ci + ring; q += (edge || ring === 0) ? 1 : 2 * ring) {
          if (q < 0 || q >= this.gw) continue;
          const a = this.grid[j * this.gw + q];
          for (let z = 0; z < a.length; z++) {
            const i = a[z];
            if (this.seen[i] === this.stamp) continue;
            this.seen[i] = this.stamp;
            const dx = this.posX(i, t) - px, dy = this.posY(i, t) - py, d = Math.sqrt(dx * dx + dy * dy);
            if (d < best || (d === best && i < bi)) { best = d; bi = i; }
          }
        }
      }
    }
    const s = Math.min(this.W.S - 1, Math.floor(t / SLOT_MIN)), B = this.bySlot[s], A = this.sum;
    this.near[r] = best;
    B.n++; A.n++;
    if (best <= P.R_COVER) { B.cover++; A.cover++; }
    if (bi < 0 || best > P.R_MATCH) return;
    // 배차
    const p = this.cut(bi, t);
    if (this.tgt[bi] >= 0) { this.asg[this.tgt[bi]] = Math.max(0, this.asg[this.tgt[bi]] - 1); this.tgt[bi] = -1; }
    const dist = Math.hypot(px - p[0], py - p[1]) * P.DETOUR, dur = dist / mPerMin(this.W, N.nt, t);
    this.st[bi] = ST_PICK; this.req[bi] = r;
    this.setSeg(bi, p[0], p[1], px, py, t, dur, 0);
    this.wait[r] = dur; this.pk[r] = dist / 1000;
    B.match++; A.match++; B.wait += dur; A.wait += dur; B.pick += dist / 1000; A.pick += dist / 1000;
  };
  Fleet.prototype.onCar = function (i, t) {
    const st = this.st[i];
    if (st === ST_PICK) {                         // 손님 태움 → 내리는 곳으로
      this.done(i);
      const r = this.req[i], N = this.N, qx = N.qx[r], qy = N.qy[r], x = this.x1[i], y = this.y1[i];
      this.st[i] = ST_OCC;
      this.setSeg(i, x, y, qx, qy, t, Math.hypot(qx - x, qy - y) * P.DETOUR / mPerMin(this.W, N.nt, t), 0);
    } else if (st === ST_OCC) {                   // 손님 내림 → 빈 차
      this.done(i);
      this.req[i] = -1;
      this.idle(i, t, this.x1[i], this.y1[i], true);
    } else if (st === ST_REPOS) {                 // 공유본 동에 닿음 → 둘레를 돌며 기다림
      this.done(i);
      this.st[i] = ST_IDLE;
      this.setSeg(i, this.x1[i], this.y1[i], this.x1[i], this.y1[i], t, 0, P.HOLD[0] + this.rc() * (P.HOLD[1] - P.HOLD[0]));
    } else {                                      // 돌던 길 끝 → 다음 길
      this.done(i);
      this.cruise(i, t, this.x1[i], this.y1[i]);
    }
  };
  // t분까지 사건을 차례로(같은 때는 공유본 → 요청 → 차)
  Fleet.prototype.runUntil = function (T) {
    const N = this.N, S = this.W.S;
    for (;;) {
      const tp = this.pi < S ? this.pi * SLOT_MIN : Infinity;
      const tr = this.ri < N.n ? N.t[this.ri] : Infinity;
      const tc = this.ht.length ? this.ht[0] : Infinity;
      const tn = Math.min(tp, tr, tc);
      if (!(tn <= T)) break;
      if (tp <= tr && tp <= tc) { this.t = tp; this.pi++; this.onPush(this.pi - 1, tp); }
      else if (tr <= tc) { this.t = tr; this.onReq(this.ri++); }
      else { this.hpop(); this.t = this._t; if (this._v === this.ver[this._i]) this.onCar(this._i, this._t); }
    }
    this.t = Math.max(this.t, T);
  };
  // 지금(t) 상태별 차 수
  Fleet.prototype.counts = function () {
    const c = [0, 0, 0, 0];
    for (let i = 0; i < this.nCars; i++) c[this.st[i]]++;
    return c;
  };

  // 공유본 → 플랫폼이 받는 JSON, CSV(가린 동은 null 또는 '가림')
  function shareJSON(W, N, s, nameOf) {
    const ps = N.push[s], J = W.J, sl = (k) => (k < J.slots.length ? J.slots[k] : '05:00');
    return {
      type: 'owllab.taxi_demand_share', version: 1, demo: true,
      night: N.nt, sent: sl(s), window: { start: sl(s), end: sl(s + 1) },
      total: ps.total, visibleRows: ps.vis.length, hiddenRows: W.nD - ps.vis.length,
      rows: ps.vis.map((k) => ({ code: J.dongs[k].c, name: nameOf(k), n: ps.v[k] })),
      unit: '막차계산기에서 택시를 고른 검색(건), 보낼 때까지 들어온 것',
      area: '행정동(통계청 SGIS 8자리 코드)',
      rule: { k: P.K, hidden: '10건 미만 및 2차 가림 동은 rows에서 뺌(CSV는 가림)' },
      attribution: J.attr,
    };
  }
  function shareCSV(W, N, s, nameOf, ntName) {
    const ps = N.push[s], J = W.J, sl = (k) => (k < J.slots.length ? J.slots[k] : '05:00');
    const q = (x) => { x = String(x); return /[",\r\n]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x; };
    const rows = Array.from({ length: W.nD }, (_, k) => k).sort((a, b) => (ps.v[b] - ps.v[a]) || (J.dongs[a].c < J.dongs[b].c ? -1 : 1));
    const out = [q(`# 올빼미랩 택시 수요 공유본(시연, 가상), ${ntName}, ${sl(s)}~${sl(s + 1)}, 단위: 막차계산기에서 택시를 고른 검색(건), ${P.K}건 미만 가림, ${J.attr}`),
      ['행정동코드', '행정동', '시작', '끝', '건수'].join(',')];
    for (const k of rows) out.push([J.dongs[k].c, nameOf(k), sl(s), sl(s + 1), ps.v[k] >= 0 ? ps.v[k] : '가림'].map(q).join(','));
    out.push(['', '서울 합계', sl(s), sl(s + 1), ps.total == null ? '가림' : ps.total].map(q).join(','));
    return out;
  }

  const API = { P, makeRng, mix, poisson, buildWorld, makeNight, maskColumn, Fleet, speedAt, shareJSON, shareCSV, SLOT_MIN, ST_IDLE, ST_REPOS, ST_PICK, ST_OCC };
  if (typeof module === 'object' && module.exports) { module.exports = API; return; }
  root.OwlTaxi = API;
  if (typeof document === 'undefined' || typeof L === 'undefined') return;

  // ---------------- 화면 ----------------
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (v, d = 0) => (v == null || !isFinite(v) ? '-' : v.toLocaleString('ko-KR', { maximumFractionDigits: d, minimumFractionDigits: d }));
  const pad = (n) => String(n).padStart(2, '0');
  const hhmm = (m) => { m = Math.max(0, Math.floor(m + 1e-6)); return `${pad(Math.floor(m / 60))}:${pad(m % 60)}`; };
  const NTN = { wd: '평일 밤', he: '휴일 전날 밤' };
  const DEM_RAMP = ['#fbe3ea', '#f7c3d2', '#f09cb5', '#e57397', '#d64d7a', '#bb2f5f', '#931c47'];   // 보이는 동(10건 이상)은 모두 가림 빗금보다 밝게
  const COL = { idle: '#1264df', repos: '#e07b00', pick: '#7b4fc9', occ: '#a5b1c1', good: '#069174', bad: '#d64262', dem: '#d64d7a' };
  const PLACES = [['교대역', 127.0142, 37.4934], ['신림역', 126.9297, 37.4842], ['합정역', 126.9139, 37.5495], ['건대입구역', 127.0700, 37.5404], ['노원역', 127.0614, 37.6551], ['잠실역', 127.1002, 37.5133]];
  const RING = 5;                                   // 요청 표시가 남는 시간(분)
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const UI = { t: 0, playing: false, speed: 3, nt: 'wd', a: 0.2, cars: 3000, seed: 20261218, view: 'A', tab: 'alert',
    shown: -1, car: null, carPlace: 0, lastTs: 0, dirty: true, uiAt: 0, toastT: 0, pending: null };
  let J = null, W = null, N = null, FA = null, FB = null;
  const status = (s, err) => { const e = $('#status'); if (!e) return; e.textContent = s || ''; e.classList.toggle('err', !!err); e.hidden = !s; };

  // ---------------- 자료 받기(.json → 안 되면 .gz를 직접 풂) ----------------
  async function loadData() {
    try {
      const r = await fetch('data/taxi_sim.json', { cache: 'no-cache' });
      if (r.ok) return await r.json();
    } catch (e) { /* 아래 .gz로 */ }
    const r = await fetch('data/taxi_sim.json.gz', { cache: 'no-cache' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const buf = new Uint8Array(await r.arrayBuffer());
    if (buf[0] === 0x1f && buf[1] === 0x8b) {
      if (typeof DecompressionStream === 'undefined') throw new Error('이 브라우저는 .gz를 풀지 못해요');
      const st = new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'));
      return JSON.parse(await new Response(st).text());
    }
    return JSON.parse(new TextDecoder().decode(buf));
  }

  // ---------------- 지도(콘솔과 같은 바탕) ----------------
  const FL = {"background": "#ffffff", "earth": "#f1f2f4", "park_a": "#c4eace", "park_b": "#ccefd5", "hospital": "#f9e6e5", "industrial": "#e7e9ee", "school": "#f9efdc", "wood_a": "#badfbc", "wood_b": "#badfbc", "pedestrian": "#f7f6f2", "scrub_a": "#d5ecd2", "scrub_b": "#d5ecd2", "glacier": "#eeeef2", "sand": "#faf1cd", "beach": "#faf1cd", "aerodrome": "#e7e9ee", "runway": "#d5dadd", "water": "#a5d7fc", "zoo": "#d5ecd2", "military": "#e8ede4", "tunnel_other_casing": "#dfe3ea", "tunnel_minor_casing": "#dfe3ea", "tunnel_link_casing": "#dfe3ea", "tunnel_major_casing": "#dfe3ea", "tunnel_highway_casing": "#dfe3ea", "tunnel_other": "#fafafa", "tunnel_minor": "#fafafa", "tunnel_link": "#fafafa", "tunnel_major": "#fafafa", "tunnel_highway": "#fafafa", "pier": "#d5dadd", "buildings": "#e1e4eb", "minor_service_casing": "#f1f2f4", "minor_casing": "#f1f2f4", "link_casing": "#f1f2f4", "major_casing_late": "#f1f2f4", "highway_casing_late": "#f1f2f4", "other": "#fff", "minor_service": "#fff", "minor_a": "#fff", "minor_b": "#fff", "link": "#fff", "major_casing_early": "#f1f2f4", "major": "#fff", "highway": "#ffda88", "railway": "#b5bdc9", "boundaries": "#a5b1c1", "bridges_other_casing": "#f1f2f4", "bridges_minor_casing": "#f1f2f4", "bridges_link_casing": "#f1f2f4", "bridges_major_casing": "#f1f2f4", "bridges_highway_casing": "#f1f2f4", "bridges_other": "#fff", "bridges_minor": "#fff", "bridges_link": "#fff", "bridges_major": "#fff", "bridges_highway": "#ffda88", "roads_label_minor": "#717785", "roads_label_minor_halo": "#ffffff", "roads_label_major": "#505d71", "roads_label_major_halo": "#ffffff", "ocean_label": "#428aba", "subplace_label": "#536278", "subplace_label_halo": "#ffffff", "city_label": "#354157", "city_label_halo": "#ffffff", "state_label": "#3d3d3d", "state_label_halo": "#fff", "country_label": "#5c5c5c", "address_label": "#525252", "address_label_halo": "#fff", "pois": {"blue": "#4299BB", "green": "#30C573", "lapis": "#2B5CEA", "pink": "#EF56BA", "red": "#F2567A", "slategray": "#93939F", "tangerine": "#F19B6E", "turquoise": "#00C3D4"}, "landcover": {"grassland":"#d3edcf","forest":"#c5e6c5","urban_area":"#f1f2f4","barren":"#eee","farmland":"#e2f2dc","glacier":"#fff","scrub":"#def1db"}};
  const map = L.map('tmap', { minZoom: 10, maxZoom: 16, zoomControl: true, zoomSnap: 0.5 });
  map.fitBounds([[37.44, 126.81], [37.69, 127.17]], { padding: [6, 6] });
  map.setMaxBounds([[37.25, 126.55], [37.85, 127.45]]);
  if (typeof protomapsL !== 'undefined') {
    protomapsL.leafletLayer({ url: 'data/seoul.pmtiles', maxDataZoom: 14, paintRules: protomapsL.paintRules(FL), labelRules: protomapsL.labelRules(FL, 'ko'), backgroundColor: FL.background,
      attribution: '지도 © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자 | 행정동 경계: 통계청 SGIS(vuski/admdongkor, CC BY 4.0) | 출처: 서울특별시·KT, 서울시 통신데이터 | 자료: 서울특별시 공공데이터' }).addTo(map);   // 열린데이터광장 약관 제10조③
  }
  (function attrCompact() {                       // 좁은 화면: 지도 출처를 한 줄로(누르면 펼침), 콘솔과 같음
    const a = map.attributionControl && map.attributionControl.getContainer();
    if (!a) return;
    a.title = '지도 출처 펼치기';
    a.addEventListener('click', (e) => { if (e.target.closest('a')) return; a.classList.toggle('open'); });
  })();
  map.createPane('dong'); map.getPane('dong').style.zIndex = 350;
  map.createPane('taxi'); map.getPane('taxi').style.zIndex = 450; map.getPane('taxi').style.pointerEvents = 'none';
  map.createPane('route'); map.getPane('route').style.zIndex = 460; map.getPane('route').style.pointerEvents = 'none';
  const svgR = L.svg({ pane: 'dong', padding: 0.3 });
  const gDong = L.layerGroup().addTo(map), gLab = L.layerGroup().addTo(map), gRoute = L.layerGroup().addTo(map);
  let polys = [], legendCtl = null, kpiBox = null, hatchOk = false;
  const toast = L.DomUtil.create('div', 'toast', map.getContainer());
  toast.setAttribute('aria-hidden', 'true');
  function ensureHatch() {
    if (hatchOk || !svgR._container) return;
    const NS = 'http://www.w3.org/2000/svg', svg = svgR._container;
    const defs = document.createElementNS(NS, 'defs'), pt = document.createElementNS(NS, 'pattern');
    pt.setAttribute('id', 'tx-hatch'); pt.setAttribute('patternUnits', 'userSpaceOnUse'); pt.setAttribute('width', '7'); pt.setAttribute('height', '7'); pt.setAttribute('patternTransform', 'rotate(45)');
    const bg = document.createElementNS(NS, 'rect'); bg.setAttribute('width', '7'); bg.setAttribute('height', '7'); bg.setAttribute('fill', '#f1f3f6');
    const ln = document.createElementNS(NS, 'rect'); ln.setAttribute('width', '2'); ln.setAttribute('height', '7'); ln.setAttribute('fill', '#c9d0da');
    pt.appendChild(bg); pt.appendChild(ln); defs.appendChild(pt); svg.insertBefore(defs, svg.firstChild);
    hatchOk = true;
  }

  // 빈 차와 요청 점(캔버스 한 장, 지도 이동이나 확대 때 다시 그림)
  const TaxiLayer = L.Layer.extend({
    onAdd(m) {
      this._c = L.DomUtil.create('canvas', 'taxi-canvas');
      m.getPane('taxi').appendChild(this._c);
      m.on('resize zoomend moveend viewreset', this._reset, this);
      m.on('move', this._move, this);
      this._reset();
    },
    onRemove(m) { L.DomUtil.remove(this._c); m.off('resize zoomend moveend viewreset', this._reset, this); m.off('move', this._move, this); },
    _reset() {
      const s = map.getSize(), dpr = Math.min(2, window.devicePixelRatio || 1), c = this._c;
      if (c.width !== Math.round(s.x * dpr) || c.height !== Math.round(s.y * dpr)) { c.width = Math.round(s.x * dpr); c.height = Math.round(s.y * dpr); c.style.width = s.x + 'px'; c.style.height = s.y + 'px'; }
      this._dpr = dpr;
      this._move();
    },
    _move() { L.DomUtil.setPosition(this._c, map.containerPointToLayerPoint([0, 0])); UI.dirty = true; },
  });
  const taxiLayer = new TaxiLayer().addTo(map);
  // 지역 m(x, y) → 화면 점: 메르카토르를 프레임마다 한 번 맞춤
  function projector() {
    const z = map.getZoom(), S = 256 * Math.pow(2, z), o = map.getPixelOrigin(), lp = map.containerPointToLayerPoint([0, 0]);
    const ox = o.x + lp.x, oy = o.y + lp.y, KX = W.KX, KY = W.KY;
    return {
      z,
      x: (x) => (127 + x / KX + 180) / 360 * S - ox,
      y: (y) => { const phi = (37.55 + y / KY) * Math.PI / 180; return (0.5 - Math.log(Math.tan(Math.PI / 4 + phi / 2)) / (2 * Math.PI)) * S - oy; },
    };
  }
  function drawTaxis() {
    const c = taxiLayer._c;
    if (!c || !W) return;
    const ctx = c.getContext('2d'), dpr = taxiLayer._dpr || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, c.width, c.height);
    const F = UI.view === 'B' ? FB : FA, pr = projector(), t = UI.t;
    const w = c.width / dpr, h = c.height / dpr;
    const rr = pr.z <= 10.5 ? 1.15 : pr.z <= 11.5 ? 1.4 : pr.z <= 13 ? 2.2 : 3;
    if (UI.view !== 'off') {
      const order = [ST_OCC, ST_PICK, ST_REPOS, ST_IDLE], col = [COL.idle, COL.repos, COL.pick, COL.occ];
      for (const st of order) {
        ctx.fillStyle = col[st]; ctx.globalAlpha = st === ST_OCC ? 0.55 : st === ST_IDLE ? (pr.z <= 11.5 ? 0.72 : 0.9) : 1;
        ctx.beginPath();
        const r = st === ST_OCC ? rr * 0.8 : rr;
        for (let i = 0; i < F.nCars; i++) {
          if (F.st[i] !== st) continue;
          const x = pr.x(F.posX(i, t)), y = pr.y(F.posY(i, t));
          if (x < -5 || y < -5 || x > w + 5 || y > h + 5) continue;
          ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, 2 * Math.PI);
        }
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    // 요청(최근 RING분): 1km 안에 빈 차가 있었으면 초록, 없었으면 빨강(차를 끄면 수요 빛)
    const Nn = N, near = F.near;
    let lo = lowerBound(Nn.t, t - RING);
    ctx.lineWidth = 1.6;
    for (let k = lo; k < F.ri && Nn.t[k] <= t; k++) {
      const age = (t - Nn.t[k]) / RING;
      if (age < 0 || age > 1) continue;
      const x = pr.x(Nn.px[k]), y = pr.y(Nn.py[k]);
      if (x < -20 || y < -20 || x > w + 20 || y > h + 20) continue;
      ctx.globalAlpha = 0.95 * (1 - age);
      ctx.strokeStyle = UI.view === 'off' ? COL.dem : (near[k] <= P.R_COVER ? COL.good : COL.bad);
      ctx.beginPath(); ctx.arc(x, y, 2.5 + 9 * age, 0, 2 * Math.PI); ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }
  function lowerBound(a, v) { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < v) lo = m + 1; else hi = m; } return lo; }

  // 범례
  function setLegend(mx) {
    if (legendCtl) map.removeControl(legendCtl);
    legendCtl = L.control({ position: 'bottomleft' });
    legendCtl.onAdd = () => {
      const d = L.DomUtil.create('div', 'legend');
      d.innerHTML = `<b>다음 30분 수요(공유본)</b><div class="bar">${DEM_RAMP.map((c) => `<span style="background:${c}"></span>`).join('')}</div>`
        + `<div class="ends"><span>10건</span><span>${mx >= P.K ? fmt(mx) + '건' : '-'}</span></div>`
        + '<div><span class="hatch"></span>가림</div>'
        + (UI.view === 'off' ? `<div class="lt">가상 차 숨김</div><div class="lr">요청<i class="ring" style="border-color:${COL.dem}"></i>생긴 곳</div>`
          : `<div class="lt">가상 차: ${UI.view === 'B' ? '미활용' : '공유본 활용'}</div><div class="lg2">`
          + `<span><i class="dot" style="background:${COL.idle}"></i>빈 차</span><span><i class="dot" style="background:${COL.repos}"></i>수요 동으로</span>`
          + `<span><i class="dot" style="background:${COL.pick}"></i>손님에게</span><span><i class="dot" style="background:${COL.occ}"></i>손님 태움</span></div>`
          + `<div class="lr">요청 1km 안 빈 차<i class="ring" style="border-color:${COL.good}"></i>있음<i class="ring" style="border-color:${COL.bad}"></i>없음</div>`);
      L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d);
      return d;
    };
    legendCtl.addTo(map);
  }
  // 지도 위 견줌 상자(누르면 '배차 비교')
  const KpiCtl = L.Control.extend({
    options: { position: 'topright' },
    onAdd() {
      const d = L.DomUtil.create('div', 'mapbox mapkpi');
      d.setAttribute('role', 'button'); d.tabIndex = 0; d.title = '배차 비교 보기';
      L.DomEvent.disableClickPropagation(d);
      const go = () => setTab('fleet');
      d.addEventListener('click', go);
      d.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
      return d;
    },
  });
  kpiBox = new KpiCtl().addTo(map);
  const ViewCtl = L.Control.extend({
    options: { position: 'topright' },
    onAdd() {
      const d = L.DomUtil.create('div', 'mapbox mapview');
      d.innerHTML = '<div class="t">가상 차</div><div class="seg" id="mapView" role="group" aria-label="지도에 그릴 경우">'
        + '<button type="button" data-v="A" aria-pressed="true">공유본 활용</button><button type="button" data-v="B" aria-pressed="false">미활용</button><button type="button" data-v="off" aria-pressed="false">끔</button></div>';
      L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d);
      return d;
    },
  });
  new ViewCtl().addTo(map);

  // ---------------- 동 ----------------
  const SHORT = (n) => n.replace(/^\S+구 /, '');
  const nameOf = (k) => J.dongs[k].n;
  let dongBox = null;
  function buildDongs() {
    gDong.clearLayers(); polys = [];
    dongBox = J.dongs.map((d) => {
      let x0 = 180, y0 = 90, x1 = -180, y1 = -90;
      for (const p of d.g) for (const [x, y] of p[0]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      return [x0, y0, x1, y1];
    });
    J.dongs.forEach((d, k) => {
      const pl = L.polygon(d.g.map((p) => p.map((r) => r.map((q) => [q[1], q[0]]))), { renderer: svgR, pane: 'dong', weight: 0.6, color: '#b5bdc9', opacity: 0.85, fillColor: '#eef1f5', fillOpacity: 0.5 })
        .bindTooltip('', { sticky: true, className: 'lbltip' }).addTo(gDong);
      pl.on('mouseover', () => pl.setStyle({ weight: 2, color: '#192d60' }));
      pl.on('mouseout', () => pl.setStyle({ weight: 0.6, color: '#b5bdc9' }));
      polys.push(pl);
    });
    ensureHatch();
  }
  function inRing(x, y, ring) {
    let c = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c;
    }
    return c;
  }
  function dongAt(lon, lat) {
    for (let k = 0; k < J.dongs.length; k++) {
      const b = dongBox[k];
      if (lon < b[0] || lon > b[2] || lat < b[1] || lat > b[3]) continue;
      for (const p of J.dongs[k].g) if (inRing(lon, lat, p[0]) && !p.slice(1).some((h) => inRing(lon, lat, h))) return k;
    }
    return -1;
  }
  const rampK = (v, mx) => (mx <= P.K ? DEM_RAMP.length - 1 : Math.max(0, Math.min(DEM_RAMP.length - 1, Math.floor(Math.log(v / P.K) / Math.log(mx / P.K + 1e-9) * DEM_RAMP.length))));
  function paintDongs(s) {
    const ps = N.push[s], mx = ps.vis.length ? ps.v[ps.vis[0]] : 0, sl = slotRange(s);
    polys.forEach((pl, k) => {
      const v = ps.v[k], hid = v < 0;
      pl.setStyle(hid ? { fillColor: 'url(#tx-hatch)', fillOpacity: 0.5 } : { fillColor: DEM_RAMP[rampK(v, mx)], fillOpacity: 0.78 });
      pl.setTooltipContent(`<b>${esc(nameOf(k))}</b><br>${esc(sl)} ${hid ? '가림' : `<b>${fmt(v)}</b>건`}`);
    });
    placeLabels();
    setLegend(mx);
  }
  // 수요 많은 동 이름표(화면 안, 겹치지 않게 큰 순으로 7개까지): 확대나 이동이 끝나면 다시 놓음
  function placeLabels() {
    gLab.clearLayers();
    if (!N || UI.shown < 0) return;
    const ps = N.push[UI.shown], sz = map.getSize();
    const cp = UI.car ? map.latLngToContainerPoint([UI.car.lat, UI.car.lon]) : null;
    const boxes = cp ? [[cp.x - 22, cp.y - 38, cp.x + 22, cp.y + 18]] : [];    // 내 차 표시와 '내 차' 이름표 자리
    let n = 0;
    for (const k of ps.vis) {
      if (n >= 7) break;
      const p = J.dongs[k].p, pt = map.latLngToContainerPoint([p[1], p[0]]);
      const nm = SHORT(nameOf(k)), w = nm.length * 12.5 + String(ps.v[k]).length * 7.5 + 26, h = 22;
      const b = [pt.x - w / 2, pt.y - h / 2, pt.x + w / 2, pt.y + h / 2];
      if (b[0] < 4 || b[1] < 4 || b[2] > sz.x - 4 || b[3] > sz.y - 4) continue;
      if (boxes.some((q) => !(b[2] < q[0] || b[0] > q[2] || b[3] < q[1] || b[1] > q[3]))) continue;
      boxes.push(b); n++;
      L.tooltip({ permanent: true, direction: 'center', className: 'dlab', interactive: false, opacity: 1 })
        .setLatLng([p[1], p[0]]).setContent(`${esc(nm)}<em>${fmt(ps.v[k])}</em>`).addTo(gLab);
    }
  }
  map.on('zoomend moveend', () => { if (N) placeLabels(); });

  // ---------------- 내 차(기사 화면) ----------------
  const carIcon = L.divIcon({ className: '', html: '<div class="mycar" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 11l1.5-4.5A2 2 0 0 1 8.4 5h7.2a2 2 0 0 1 1.9 1.5L19 11v6a1 1 0 0 1-1 1h-1a1 1 0 0 1-1-1v-1H8v1a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1zm2.2-1h9.6l-1-3H8.2zM7.5 14a1.25 1.25 0 1 0 0-2.5 1.25 1.25 0 0 0 0 2.5zm9 0a1.25 1.25 0 1 0 0-2.5 1.25 1.25 0 0 0 0 2.5z"/></svg></div>', iconSize: [30, 30], iconAnchor: [15, 15] });
  const carMk = L.marker([PLACES[0][2], PLACES[0][1]], { icon: carIcon, draggable: true, keyboard: true, title: '내 차: 끌어서 옮기기', zIndexOffset: 1000, autoPan: true })
    .bindTooltip('내 차', { permanent: true, direction: 'top', offset: [0, -16], className: 'mycar-lab' });
  carMk.on('drag', () => { setCarLL(carMk.getLatLng(), -1, false); });
  carMk.on('dragend', () => { setCarLL(carMk.getLatLng(), -1, true); });
  function setCarLL(ll, place, full) {
    UI.car = { x: (ll.lng - 127) * W.KX, y: (ll.lat - 37.55) * W.KY, lon: ll.lng, lat: ll.lat };
    UI.carPlace = place;
    if (full) { renderPlaces(); renderDriver(false); placeLabels(); } else renderRoute();
  }
  function renderPlaces() {
    const box = $('#pCarPick');
    box.innerHTML = PLACES.map((p, i) => `<button type="button" data-i="${i}" aria-pressed="${String(i === UI.carPlace)}">${esc(p[0])}</button>`).join('');
    box.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
      const p = PLACES[+b.dataset.i], ll = L.latLng(p[2], p[1]);
      carMk.setLatLng(ll); setCarLL(ll, +b.dataset.i, true);
      if (!map.getBounds().pad(-0.1).contains(ll)) map.panTo(ll);
    }));
    const k = dongAt(UI.car.lon, UI.car.lat);
    $('#pCarName').textContent = (UI.carPlace >= 0 ? PLACES[UI.carPlace][0] + ', ' : '') + (k >= 0 ? nameOf(k) : '서울 밖');
  }
  // 가까운 수요: 15분 안에 닿는 보이는 동 가운데 건수 많은 순(모자라면 가까운 순으로 채움)
  function nearDemand(s) {
    const ps = N.push[s], v = mPerMin(W, N.nt, UI.t), out = [];
    for (const k of ps.vis) {
      const d = Math.hypot(W.cx[k] - UI.car.x, W.cy[k] - UI.car.y) * P.DETOUR;
      out.push({ k, n: ps.v[k], km: d / 1000, min: Math.max(1, Math.round(d / v)) });
    }
    const near = out.filter((o) => o.min <= 15).sort((a, b) => b.n - a.n || a.min - b.min);
    const far = out.filter((o) => o.min > 15).sort((a, b) => a.min - b.min);
    return { list: near.concat(far).slice(0, 3), nNear: near.length };
  }
  function renderRoute() {
    gRoute.clearLayers();
    if (!N || UI.shown < 0) return;
    const r = nearDemand(UI.shown).list[0];
    if (!r) return;
    const p = J.dongs[r.k].p;
    L.polyline([[UI.car.lat, UI.car.lon], [p[1], p[0]]], { pane: 'route', color: '#1264df', weight: 2.5, opacity: 0.9, dashArray: '6 7', interactive: false }).addTo(gRoute);
    L.circleMarker([p[1], p[0]], { pane: 'route', radius: 6, color: '#1264df', weight: 2, fillColor: '#fff', fillOpacity: 0.9, interactive: false }).addTo(gRoute);
  }
  function renderDriver(notify) {
    const s = UI.shown;
    if (s < 0) return;
    const ps = N.push[s], R = nearDemand(s), sl = slotRange(s);
    $('#pSlot').textContent = sl;
    const top = R.list;
    $('#pTop').innerHTML = top.length ? top.map((o, i) => `<li tabindex="0" data-k="${o.k}"><span class="rk">${i + 1}</span><span class="nm"><b>${esc(SHORT(nameOf(o.k)))}</b><span>${esc(nameOf(o.k).split(' ')[0])}${o.min > 15 ? ', 15분 넘음' : ''}</span></span>`
      + `<span class="c"><b class="num">${fmt(o.n)}<small style="font-size:12px;color:var(--mute);font-weight:600">건</small></b><span class="m">${fmt(o.km, 1)}km, ${fmt(o.min)}분</span></span></li>`).join('')
      : '<li class="pempty" style="display:block;cursor:default">보이는 동 없음</li>';
    $('#pTop').querySelectorAll('li[data-k]').forEach((li) => { const go = () => focusDong(+li.dataset.k); li.addEventListener('click', go); li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }); });
    $('#pStat').textContent = `보이는 동 ${fmt(ps.vis.length)}곳, 가림 ${fmt(W.nD - ps.vis.length)}곳, 15분 안 ${fmt(R.nNear)}곳`;
    // 알림
    const nb = $('#pNotif');
    let title, body;
    if (!top.length) { title = `${sl} 보이는 수요 없음`; body = `서울 합계 ${ps.total == null ? '가림' : fmt(ps.total) + '건'}`; }
    else if (top[0].min > 15) { title = `${sl} 가까운 동은 모두 가림`; body = `가장 가까운 수요 <b>${esc(SHORT(nameOf(top[0].k)))}</b> ${fmt(top[0].n)}건, 지금 가면 <b>${fmt(top[0].min)}분</b>`; }
    else { title = `${sl} ${SHORT(nameOf(top[0].k))} 수요 많음`; body = `지금 가면 <b>${fmt(top[0].min)}분</b>, 다음 30분 ${fmt(top[0].n)}건`; }
    nb.innerHTML = `<div class="pn-app"><i></i>올빼미 택시 알림<em>${esc(hhmm(s * SLOT_MIN))}</em></div><div class="pn-title">${esc(title)}</div><div class="pn-body">${body}</div>`;
    nb.hidden = false;
    if (notify && !reduce) { nb.classList.remove('show'); void nb.offsetWidth; nb.classList.add('show'); }
    // 받은 알림(앞 공유본들)
    const h = [];
    for (let k = s; k >= 0 && h.length < 10; k--) {
      const q = N.push[k], f = q.vis[0];
      h.push(`<li><b>${esc(hhmm(k * SLOT_MIN))}</b> 보이는 동 ${fmt(q.vis.length)}곳${f != null ? `, 1위 ${esc(SHORT(nameOf(f)))} ${fmt(q.v[f])}건` : ''}</li>`);
    }
    $('#pHist').innerHTML = h.join('');
    renderRoute();
  }
  function focusDong(k) {
    const d = J.dongs[k], b = dongBox[k];
    map.flyToBounds([[b[1], b[0]], [b[3], b[2]]], { maxZoom: 14, duration: reduce ? 0 : 0.6, padding: [30, 30] });
    setTimeout(() => polys[k] && polys[k].openTooltip([d.p[1], d.p[0]]), reduce ? 0 : 650);
  }

  // ---------------- 수요 알림(공유본) ----------------
  const slotRange = (s) => `${J.slots[s]}~${s + 1 < J.slots.length ? J.slots[s + 1] : '05:00'}`;
  function renderAlert(s) {
    const ps = N.push[s];
    $('#pushCard').innerHTML = `<div class="ph"><b>공유본 ${s + 1}/${J.slots.length}, ${esc(hhmm(s * SLOT_MIN))} 도착</b><span>${esc(slotRange(s))} 택시 수요</span></div>`
      + '<div class="kv">'
      + `<div><b>${fmt(ps.vis.length)}<small>곳</small></b><span>보이는 동</span></div>`
      + `<div><b>${fmt(W.nD - ps.vis.length)}<small>곳</small></b><span>가림${ps.hid2 ? `(2차 ${fmt(ps.hid2)})` : ''}</span></div>`
      + `<div><b>${ps.total == null ? '가림' : fmt(ps.total) + '<small>건</small>'}</b><span>서울 합계(보이는 동 ${fmt(ps.visSum)}건)</span></div>`
      + '</div>';
    $('#topSub').textContent = slotRange(s);
    const mx = ps.vis.length ? ps.v[ps.vis[0]] : 1;
    $('#topList').innerHTML = ps.vis.length ? ps.vis.slice(0, 10).map((k, i) => `<li tabindex="0" data-k="${k}"><span class="r">${i + 1}</span><span class="nm"><i>${esc(nameOf(k).split(' ')[0])}</i>${esc(SHORT(nameOf(k)))}<span class="bw"><span style="width:${(ps.v[k] / mx * 100).toFixed(1)}%"></span></span></span><span class="c num">${fmt(ps.v[k])}</span></li>`).join('')
      : '<li class="empty" style="display:block;cursor:default">보이는 동 없음</li>';
    $('#topList').querySelectorAll('li[data-k]').forEach((li) => { const go = () => focusDong(+li.dataset.k); li.addEventListener('click', go); li.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } }); });
    // 받은 공유본 막대
    const mv = Math.max(1, ...N.push.map((q) => q.vis.length));
    $('#slotBars').innerHTML = N.push.map((q, k) => `<div class="${k < s ? 'got' : k === s ? 'cur' : ''}" title="${esc(slotRange(k))}, 보이는 동 ${fmt(q.vis.length)}곳"><b>${k <= s ? fmt(q.vis.length) : ''}</b><i style="height:${k <= s ? Math.max(3, q.vis.length / mv * 52) : 3}px"></i><em>${k % 2 ? '' : J.slots[k].slice(0, 2) + '시'}</em></div>`).join('');
    document.querySelectorAll('#ticks .pm').forEach((m, k) => m.classList.toggle('got', k <= s));
  }
  function renderData(s) {
    const js = shareJSON(W, N, s, nameOf), rows = js.rows;
    // 보기: 줄마다 한 동(앞 5곳), 나머지는 '… n곳 더'
    const rl = rows.slice(0, 5).map((r) => '    ' + JSON.stringify(r));
    if (rows.length > 5) rl.push(`    … 보이는 동 ${rows.length - 5}곳 더`);
    const txt = JSON.stringify({ ...js, rows: '\u0000' }, null, 2).replace('"\\u0000"', rows.length ? '[\n' + rl.join(',\n') + '\n  ]' : '[]');
    $('#jsonBox').innerHTML = hiJSON(txt);
    $('#jsonSub').textContent = `${hhmm(s * SLOT_MIN)} 공유본, 앞 5곳`;
    const csv = shareCSV(W, N, s, nameOf, NTN[N.nt]);
    $('#csvBox').textContent = csv.slice(0, 8).join('\n') + `\n… (동 ${fmt(W.nD)}곳, 서울 합계)`;
  }
  function hiJSON(txt) {
    return esc(txt).replace(/(&quot;(?:[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(-?\d+(?:\.\d+)?)\b|\b(null|true|false)\b|(… [^\n]*)/g, (m0, str, colon, num, lit, more) => {
      if (str) return colon ? `<span class="k">${str}</span>${colon}` : `<span class="s">${str}</span>`;
      if (num) return `<span class="n">${num}</span>`;
      if (lit) return `<span class="z">${lit}</span>`;
      return `<span class="z">${more}</span>`;
    });
  }
  function download(kind) {
    const s = UI.shown;
    if (s < 0) return;
    const name = `택시수요_공유본_시연_${NTN[N.nt].replace(/ /g, '')}_${J.slots[s].replace(':', '')}`;
    const body = kind === 'json' ? JSON.stringify(shareJSON(W, N, s, nameOf), null, 1) : '﻿' + shareCSV(W, N, s, nameOf, NTN[N.nt]).join('\r\n') + '\r\n';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([body], { type: kind === 'json' ? 'application/json' : 'text/csv;charset=utf-8' }));
    a.download = `${name}.${kind}`;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }
  function showToast(s) {
    const ps = N.push[s];
    toast.innerHTML = `<b>${esc(hhmm(s * SLOT_MIN))} 공유본 도착</b><span>보이는 동 ${fmt(ps.vis.length)}곳, 가림 ${fmt(W.nD - ps.vis.length)}곳, 서울 합계 ${ps.total == null ? '가림' : fmt(ps.total) + '건'}${ps.vis.length ? `, 1위 ${esc(SHORT(nameOf(ps.vis[0])))} ${fmt(ps.v[ps.vis[0]])}건` : ''}</span>`;
    toast.classList.add('on');
    UI.toastT = performance.now() + 3200;
  }

  // ---------------- 배차 비교 ----------------
  const pct = (a, b) => (b > 0 ? a / b * 100 : NaN);
  function fleetStats(F) {
    const A = F.sum;
    return { n: A.n, cover: pct(A.cover, A.n), wait: A.match ? A.wait / A.match : NaN, pick: A.match ? A.pick / A.match : NaN, miss: pct(A.n - A.match, A.n), empty: F.mileE / F.nCars, repos: F.repos };
  }
  function renderFleet() {
    const a = fleetStats(FA), b = fleetStats(FB), end = UI.t >= P.T_END - 1e-6;
    $('#cmpN').textContent = `(요청 ${fmt(a.n)}건)`;
    const row = (lab, va, vb, unit, d, better, digits) => {
      const diff = va - vb, good = better === 'up' ? diff > 0 : diff < 0;
      const ds = !isFinite(diff) || Math.abs(diff) < Math.pow(10, -digits) / 2 ? '±0' : `${diff > 0 ? '+' : '−'}${fmt(Math.abs(diff), digits)}${d}`;
      return `<tr><td>${lab}</td><td class="a">${fmt(va, digits)}${unit}</td><td class="b">${fmt(vb, digits)}${unit}</td><td class="d ${better === 'none' || ds === '±0' ? '' : good ? 'good' : 'bad'}">${ds}</td></tr>`;
    };
    $('#cmpTbl tbody').innerHTML = a.n ? row('1km 안 빈 차', a.cover, b.cover, '%', '%p', 'up', 1)
      + row('평균 기다림', a.wait, b.wait, '분', '분', 'down', 2)
      + row('평균 픽업 거리', a.pick, b.pick, 'km', 'km', 'down', 2)
      + row('못 잡은 요청', a.miss, b.miss, '%', '%p', 'down', 1)
      + row('빈 차 주행(대당)', a.empty, b.empty, 'km', 'km', 'down', 1)
      + `<tr><td>수요 동으로 보낸 횟수</td><td class="a">${fmt(a.repos)}번</td><td class="b">-</td><td class="d"></td></tr>`
      : '<tr><td colspan="4">아직 요청 없음</td></tr>';
    $('#headline').innerHTML = a.n
      ? `${end ? '05:00' : esc(hhmm(UI.t))}까지 요청 <b>${fmt(a.n)}</b>건: 1km 안 빈 차 <b>${fmt(a.cover, 0)}%</b> <span class="bb">(미활용 ${fmt(b.cover, 0)}%)</span>, 평균 기다림 <b>${fmt(a.wait, 1)}분</b> <span class="bb">(미활용 ${fmt(b.wait, 1)}분)</span>`
        + `<small>빈 차 ${fmt(UI.cars)}대, 모형 추정</small>`
      : `▶ 재생하면 비교 시작<small>빈 차 ${fmt(UI.cars)}대, 이용 가정 ${fmt(UI.a * 100)}%, ${NTN[UI.nt]}</small>`;
    // 지도 위 상자
    const kb = kpiBox && kpiBox.getContainer();
    if (kb) kb.innerHTML = `<div class="t"><span>배차 비교(${end ? '밤 전체' : hhmm(UI.t) + '까지'})</span><span>›</span></div>`
      + (a.n ? `1km 안 빈 차 <b class="a">${fmt(a.cover, 0)}%</b> vs <b class="b">${fmt(b.cover, 0)}%</b><br>평균 기다림 <b class="a">${fmt(a.wait, 1)}분</b> vs <b class="b">${fmt(b.wait, 1)}분</b>`
        : '<span style="color:var(--dim)">재생하면 비교 시작</span>');
    renderChart();
    // 지금 차 상태(지도에 그린 쪽)
    const F = UI.view === 'B' ? FB : FA, c = F.counts();
    $('#stSub').textContent = UI.view === 'off' ? '(공유본 활용)' : `(${UI.view === 'B' ? '미활용' : '공유본 활용'}, ${hhmm(UI.t)})`;
    const cell = (col, lab, v) => `<div><i style="background:${col}"></i>${lab}<b class="num">${fmt(v)}</b></div>`;
    $('#states').innerHTML = cell(COL.idle, '빈 차', c[ST_IDLE]) + cell(COL.repos, '수요 동으로', c[ST_REPOS]) + cell(COL.pick, '손님에게', c[ST_PICK]) + cell(COL.occ, '손님 태움', c[ST_OCC]);
  }
  function renderChart() {
    const svg = $('#chart'), S = J.slots.length, Wd = 360, H = 150, x0 = 30, y0 = 12, ch = 104, gw = (Wd - x0 - 4) / S, cur = Math.min(S - 1, Math.floor(UI.t / SLOT_MIN));
    let h = '';
    for (const v of [0, 50, 100]) { const y = y0 + ch - ch * v / 100; h += `<line x1="${x0}" x2="${Wd - 2}" y1="${y}" y2="${y}" stroke="#e7ecf3" stroke-width="1"/><text x="${x0 - 5}" y="${y + 4}" fill="#647083" font-size="10" text-anchor="end">${v}%</text>`; }
    for (let s = 0; s < S; s++) {
      const gx = x0 + s * gw, ba = FA.bySlot[s], bb = FB.bySlot[s], bw = gw * 0.36;
      if (s === cur && UI.t < P.T_END) h += `<rect x="${gx + 1}" y="${y0 - 6}" width="${gw - 2}" height="${ch + 6}" fill="#eef6ff" rx="3"/>`;
      if (ba.n) {
        const va = ba.cover / ba.n * 100, vb = bb.cover / bb.n * 100;
        h += `<rect x="${gx + gw * 0.12}" y="${y0 + ch - ch * va / 100}" width="${bw}" height="${ch * va / 100}" fill="#1264df" rx="1.5"><title>${slotRange(s)} 공유본 활용 ${fmt(va, 0)}% (요청 ${fmt(ba.n)}건)</title></rect>`;
        h += `<rect x="${gx + gw * 0.12 + bw + 1}" y="${y0 + ch - ch * vb / 100}" width="${bw}" height="${ch * vb / 100}" fill="#8f9bb8" rx="1.5"><title>${slotRange(s)} 미활용 ${fmt(vb, 0)}%</title></rect>`;
      }
      if (s % 2 === 0) h += `<text x="${gx + gw / 2}" y="${y0 + ch + 14}" fill="#647083" font-size="10" text-anchor="middle">${J.slots[s]}</text>`;
    }
    h += `<rect x="${x0}" y="${H - 14}" width="9" height="9" fill="#1264df" rx="2"/><text x="${x0 + 13}" y="${H - 6}" fill="#465366" font-size="10.5">공유본 활용</text>`
      + `<rect x="${x0 + 92}" y="${H - 14}" width="9" height="9" fill="#8f9bb8" rx="2"/><text x="${x0 + 105}" y="${H - 6}" fill="#465366" font-size="10.5">미활용</text>`;
    svg.innerHTML = h;
  }
  function renderAssume() {
    const sp = J.speed[UI.nt];
    $('#assume').innerHTML = [
      `<b>이용 가정</b>: ${fmt(UI.a * 100)}%`,
      `<b>요청</b>: 오늘 밤 ${fmt(N.n)}건`,
      `<b>공유본</b>: 검색의 ${fmt(P.P_PRE * 100)}%를 미리 받음`,
      `<b>배차</b>: 가장 가까운 빈 차, ${fmt(P.R_MATCH / 1000)}km 안`,
      `<b>속도</b>: 00시 ${fmt(sp[0], 1)}, 04시 ${fmt(sp[sp.length - 1], 1)}km/h(TOPIS)`,
      `<b>거리</b>: 직선 × ${P.DETOUR}`,
      `<b>공유본 활용</b>: 수요 동에 건수만큼 배치, ${fmt(P.D_MAX / 1000)}km 안`,
      `<b>미활용</b>: 내린 곳 둘레 ${fmt(P.CRUISE_R / 1000, 1)}km 순회`,
      '실제 차이는 더 작을 수 있음',
    ].map((x) => `<li>${x}</li>`).join('');
  }

  // ---------------- 시계 ----------------
  function announce() { if (UI.shown >= 0) { showToast(UI.shown); renderDriver(true); } }
  function setPlaying(on) {
    UI.playing = !!on && UI.t < P.T_END;
    $('#playIcon').setAttribute('d', UI.playing ? 'M7 5h4v14H7zM13 5h4v14h-4z' : 'M8 5v14l11-7z');
    $('#bPlay').setAttribute('aria-label', UI.playing ? '멈춤' : '재생');
    UI.lastTs = 0;
  }
  function seek(t, fromUser) {
    t = Math.max(0, Math.min(P.T_END, t));
    if (t < FA.t - 1e-9) { FA.reset(); FB.reset(); }
    UI.t = t;
    FA.runUntil(t); FB.runUntil(t);
    UI.dirty = true;
    syncSlot(fromUser ? false : UI.playing);
    renderClock(); renderFleet();
  }
  function syncSlot(animate) {
    const s = Math.min(J.slots.length - 1, Math.floor(UI.t / SLOT_MIN));
    if (s === UI.shown) return;
    const step = s === UI.shown + 1;
    UI.shown = s;
    paintDongs(s); renderAlert(s); renderData(s); renderDriver(animate && step);
    if (animate && step) showToast(s);
  }
  function renderClock() {
    $('#clk').textContent = hhmm(UI.t);
    $('#pTime').textContent = hhmm(UI.t);
    const tl = $('#tl');
    if (document.activeElement !== tl) tl.value = String(Math.round(UI.t));
    tl.setAttribute('aria-valuetext', hhmm(UI.t));
    $('#clkSub').textContent = `${NTN[UI.nt]}, 이용 가정 ${fmt(UI.a * 100)}%`;
    const nx = (Math.floor(UI.t / SLOT_MIN) + 1) * SLOT_MIN;
    $('#nextTxt').innerHTML = UI.t >= P.T_END - 1e-6 ? '밤 끝(05:00)'
      : nx >= P.T_END ? `마지막 공유본, 밤 끝까지 <b>${fmt(Math.ceil(P.T_END - UI.t))}분</b>`
        : `다음 공유본 <b>${hhmm(nx)}</b>, <b>${fmt(Math.ceil(nx - UI.t - 1e-9))}분</b> 뒤`;
    const b = $('#bNext');
    b.disabled = UI.t >= P.T_END - 1e-6;
  }
  function frame(ts) {
    if (UI.pending != null) { const t = UI.pending; UI.pending = null; seek(t, true); }   // 시각 막대 끌기는 프레임마다 한 번만
    if (UI.playing) {
      const dt = UI.lastTs ? Math.min(0.25, (ts - UI.lastTs) / 1000) : 0;
      UI.lastTs = ts;
      UI.t = Math.min(P.T_END, UI.t + dt * UI.speed);
      FA.runUntil(UI.t); FB.runUntil(UI.t);
      syncSlot(true);
      if (UI.t >= P.T_END) { setPlaying(false); renderFleet(); renderClock(); }
      UI.dirty = true;
    }
    if (UI.dirty) { drawTaxis(); UI.dirty = false; }
    if (ts - UI.uiAt > 250) { UI.uiAt = ts; renderClock(); if (UI.playing) renderFleet(); }
    if (UI.toastT && performance.now() > UI.toastT) { toast.classList.remove('on'); UI.toastT = 0; }
    requestAnimationFrame(frame);
  }

  // ---------------- 탭, 틀 ----------------
  function setTab(tab) {
    if (tab === 'driver' && $('#app').classList.contains('three')) tab = 'alert';
    UI.tab = tab;
    $('#app').dataset.tab = tab;
    document.querySelectorAll('.tabs [role=tab]').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tab === tab)));
    for (const k of ['alert', 'fleet', 'data']) $('#tab-' + k).hidden = k !== tab;
    if (tab === 'fleet' && N) renderFleet();
  }
  function layout() {
    const app = $('#app'), drv = $('#driver'), wide = window.innerWidth >= 1200;
    if (wide && !app.classList.contains('three')) { app.classList.add('three'); app.appendChild(drv); if (UI.tab === 'driver') setTab('alert'); }
    else if (!wide && (app.classList.contains('three') || drv.parentNode !== $('#panel'))) {
      app.classList.remove('three');
      $('#panel').insertBefore(drv, $('#tab-alert'));
    }
    map.invalidateSize();
  }

  // ---------------- 밤 만들기 ----------------
  function rebuild(keepT) {
    const t = keepT ? UI.t : 0;
    N = makeNight(W, { nt: UI.nt, a: UI.a, seed: UI.seed });
    FA = new Fleet(W, N, UI.cars, 'A', UI.seed);
    FB = new Fleet(W, N, UI.cars, 'B', UI.seed);
    UI.shown = -1; UI.t = 0;
    seek(t, true);
    renderAssume();
  }
  function bindSeg(id, fn) {
    const box = $(id);
    box.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
      box.querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      fn(b.dataset.v);
    }));
  }
  function setView(v) {
    UI.view = v;
    document.querySelectorAll('#viewSeg button, #mapView button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.v === v)));
    UI.dirty = true;
    if (UI.shown >= 0) setLegend(N.push[UI.shown].vis.length ? N.push[UI.shown].v[N.push[UI.shown].vis[0]] : 0);
    renderFleet();
  }

  async function start() {
    layout();
    window.addEventListener('resize', layout);
    // 시각 눈금
    const tk = $('#ticks');
    let th = '';
    for (let m = 0; m <= 300; m += 60) th += `<span style="left:${m / 300 * 100}%">${pad(m / 60)}시</span>`;
    for (let m = 0; m < 300; m += 30) th += `<i class="pm" style="left:${m / 300 * 100}%"></i>`;
    tk.innerHTML = th;
    document.querySelectorAll('.tabs [role=tab]').forEach((b) => b.addEventListener('click', () => setTab(b.dataset.tab)));
    if (!$('#app').classList.contains('three')) setTab('driver');
    try {
      J = await loadData();
    } catch (e) {
      status(`자료(data/taxi_sim.json)를 불러오지 못했어요: ${e && e.message ? e.message : e}`, true);
      return;
    }
    W = buildWorld(J);
    buildDongs();
    UI.car = { x: (PLACES[0][1] - 127) * W.KX, y: (PLACES[0][2] - 37.55) * W.KY, lon: PLACES[0][1], lat: PLACES[0][2] };
    carMk.addTo(map);
    renderPlaces();
    rebuild(false);
    status('');
    // 조작
    $('#bPlay').addEventListener('click', () => {
      const fresh = UI.t >= P.T_END - 1e-6 || UI.t < 1e-6;
      if (UI.t >= P.T_END - 1e-6) seek(0, true);
      setPlaying(!UI.playing);
      if (UI.playing && fresh) announce();
    });
    $('#bRestart').addEventListener('click', () => { seek(0, true); setPlaying(true); announce(); });
    $('#bNext').addEventListener('click', () => { const nx = Math.min(P.T_END, (Math.floor(UI.t / SLOT_MIN) + 1) * SLOT_MIN); const was = UI.playing; UI.playing = true; seek(nx, false); UI.playing = was; if (nx >= P.T_END) setPlaying(false); });
    const tl = $('#tl');
    tl.addEventListener('input', () => { UI.pending = +tl.value; });
    tl.addEventListener('change', () => { UI.pending = null; seek(+tl.value, true); });
    bindSeg('#spd', (v) => { UI.speed = +v; });
    bindSeg('#ntSeg', (v) => { UI.nt = v; rebuild(true); });
    bindSeg('#aSeg', (v) => { UI.a = +v; rebuild(true); });
    bindSeg('#nSeg', (v) => { UI.cars = +v; rebuild(true); });
    bindSeg('#viewSeg', setView);
    bindSeg('#mapView', setView);
    $('#bSeed').addEventListener('click', () => { UI.seed = (UI.seed * 1103515245 + 12345) >>> 0; rebuild(true); });
    $('#bZoomTop').addEventListener('click', () => {
      const k = UI.shown >= 0 ? N.push[UI.shown].vis[0] : null;
      if (k == null) return;
      const p = J.dongs[k].p;
      map.flyTo([p[1], p[0]], 13.5, { duration: reduce ? 0 : 0.8 });
      if (window.innerWidth <= 760) $('#tmap').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'center' });
    });
    $('#dlJson').addEventListener('click', () => download('json'));
    $('#dlCsv').addEventListener('click', () => download('csv'));
    document.addEventListener('keydown', (e) => {
      if (e.target && /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(e.target.tagName)) return;
      if (e.key === ' ') { e.preventDefault(); setPlaying(!UI.playing); }
    });
    // 주소로 시작 상태 정하기: ?t=분 &play=0 &tab=fleet &view=B &a=0.3 &n=4000 &nt=he &ll=위도,경도 &z=확대
    const q = new URLSearchParams(location.search);
    if (q.has('nt') && NTN[q.get('nt')]) { UI.nt = q.get('nt'); document.querySelectorAll('#ntSeg button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.v === UI.nt))); }
    if (q.has('a') && [0.1, 0.2, 0.3].includes(+q.get('a'))) { UI.a = +q.get('a'); document.querySelectorAll('#aSeg button').forEach((x) => x.setAttribute('aria-pressed', String(+x.dataset.v === UI.a))); }
    if (q.has('n') && [2000, 3000, 4000].includes(+q.get('n'))) { UI.cars = +q.get('n'); document.querySelectorAll('#nSeg button').forEach((x) => x.setAttribute('aria-pressed', String(+x.dataset.v === UI.cars))); }
    if (q.has('nt') || q.has('a') || q.has('n')) rebuild(false);
    if (q.has('view') && ['A', 'B', 'off'].includes(q.get('view'))) setView(q.get('view'));
    if (q.has('tab') && ['driver', 'alert', 'fleet', 'data'].includes(q.get('tab'))) setTab(q.get('tab'));
    if (q.has('ll')) { const m = /^(-?[\d.]+),(-?[\d.]+)$/.exec(q.get('ll')); if (m) map.setView([+m[1], +m[2]], Math.max(10, Math.min(16, +q.get('z') || 13))); }
    if (q.has('t')) seek(+q.get('t') || 0, true);
    setPlaying(q.get('play') !== '0' && !reduce && !q.has('t'));
    if (UI.playing) setTimeout(announce, 500);
    requestAnimationFrame(frame);
  }
  start();
})(typeof window !== 'undefined' ? window : globalThis);
