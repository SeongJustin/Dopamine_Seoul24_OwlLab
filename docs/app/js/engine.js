importScripts('gzfetch.js'); // 정적 호스팅용 자료 풀기
// 막차계산기 계산 엔진 (Web Worker): 걷는 길(다익스트라, 길 고르기 4가지) + 대중교통(RAPTOR: 지하철, N버스, 일반 버스, 반딧불이, 새벽동행 버스)
// 시각은 모두 '그 밤 운행일 0시부터 초'(자정 넘으면 24시간을 더함, 예: 01:30 → 91800)
'use strict';

const SPEED = 1.2;                 // 걷는 속도 m/s (분당 72m)
const CROSS_WAIT = 30;             // 횡단보도 하나마다 기다림(초, 평균)
const BUS_MARGIN = 60;             // 버스는 예정 시각 1분 전에 정류소에 닿도록
const BUS_MARGIN_RB = 600;         // 일반 버스는 추정 시각이라 10분 전에 (추정이 실제보다 늦을 확률: 3.5분 넘게 14%, 5.5분 넘게 9%. 5분 여유로도 놓치는 정류소-날짜 2.9%, 10분이면 약 0.5%)
const NOSVC_RB = 17 * 3600;         // 일반 버스 자료의 '밤 운행 없음' 정류소 lastBoard(17시): 타기도 내리기도 못 함(노선 끝 정류소는 내리기만)
const AFTER_BUS = 180;             // N버스에서 내려 다른 차로 갈아탈 때 3분 여유(버스 시각은 예정이라 늦게 닿을 수 있음)
const AFTER_BUS_RB = 300;          // 일반 버스는 추정 시각이라 내려서 갈아탈 때 5분 여유(타기 5분 일찍과 같은 폭)
const XFER_SAME = 120;             // 같은 역 같은 호선의 다른 계통(성수와 신도림의 지선, 구로의 경인선과 경부선 등)으로 갈아탈 때 최소 2분.
const XFER_THRU = 30;              // 다만 2호선 성수에서 이어 달리는 같은 열차는 30초~3분(낮에 0초 짝이 섞임)
const ACCESS_MAX = 1500;           // 정류소나 역까지 걷기 최대(초, 25분)
const WALK_ONLY_MAX = 3600;        // 걷기만 하는 길 최대(초)
const MAX_ROUNDS = 4;              // 갈아타기 3번까지
const INF = 1e9;
const F = { BIG: 1, STAIRS: 2, CROSS: 4, PATH: 8, ALLEY: 16, TUNNEL: 32, SAFE: 64, BLDG: 128 };
const PROFILES = ['big', 'short', 'nostairs', 'safe'];

let G = null;    // 걷는 길 그래프
let TR = null;   // 대중교통
const dayCache = {};
// 새벽동행 자율주행 버스(mode 'abus')는 평일 아침에만 다님: 앱이 '다음 날 아침이 평일인 밤'인지(q.dawn)를 넘기고, 아니면 그 차편은 탈 수 없게 둠.
// 노선 목록(D.routes 번호)은 둘 다 같게 두어 앞서 낸 경로(leg.rk)를 그대로 쓸 수 있게 함
let DAWN = true;

// ---------------- 불러오기 ----------------
async function load() {
  const meta = await (await fetch('../data/walk_meta.json')).json();
  const buf = await (await fetch('../data/walk.bin')).arrayBuffer();
  const A = {};
  const C = { int32: Int32Array, float32: Float32Array, uint8: Uint8Array };
  for (const [nm, dt, off, n] of meta.arrays) A[nm] = new C[dt](buf, off, n);
  G = { ...A, N: meta.N, E: meta.E, names: meta.names, hasSafe: !!meta.hasSafe, source: meta.source };
  // 격자 색인(약 220m 칸)
  const CX = 0.0025, CY = 0.002;
  let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
  for (let i = 0; i < G.N; i++) {
    const x = G.nx[i], y = G.ny[i];
    if (x < minx) minx = x; if (x > maxx) maxx = x; if (y < miny) miny = y; if (y > maxy) maxy = y;
  }
  const gw = Math.ceil((maxx - minx) / 1e6 / CX) + 1, gh = Math.ceil((maxy - miny) / 1e6 / CY) + 1;
  const cellOf = new Int32Array(G.N), cnt = new Int32Array(gw * gh + 1);
  // 지하 통로(32)만 닿는 노드는 출발점과 도착점을 붙이지 않음 (역 좌표가 지하 통로에 붙지 않게)
  G.ground = new Uint8Array(G.N);
  for (let i = 0; i < G.N; i++) for (let k = G.aoff[i]; k < G.aoff[i + 1]; k++) if (!(G.eflag[G.adj[k]] & 32)) { G.ground[i] = 1; break; }
  for (let i = 0; i < G.N; i++) {
    if (G.aoff[i + 1] === G.aoff[i] || !G.ground[i]) { cellOf[i] = -1; continue; }
    const c = Math.floor((G.nx[i] - minx) / 1e6 / CX) + gw * Math.floor((G.ny[i] - miny) / 1e6 / CY);
    cellOf[i] = c; cnt[c + 1]++;
  }
  for (let c = 0; c < gw * gh; c++) cnt[c + 1] += cnt[c];
  const items = new Int32Array(cnt[gw * gh]), fill = cnt.slice(0, gw * gh);
  for (let i = 0; i < G.N; i++) if (cellOf[i] >= 0) items[fill[cellOf[i]]++] = i;
  G.grid = { CX, CY, minx, miny, gw, gh, start: cnt, items };
  // 길 고르기별 가중치(초 단위 비용 = 시간 × 배수 + 덧붙임)
  G.time = new Float32Array(G.E);
  for (let e = 0; e < G.E; e++) G.time[e] = G.elen[e] / SPEED + ((G.eflag[e] & F.CROSS) ? CROSS_WAIT : 0);
  G.cost = {};
  for (const p of PROFILES) {
    const c = new Float32Array(G.E);
    for (let e = 0; e < G.E; e++) {
      const f = G.eflag[e];
      let m = 1;
      if (p === 'big') {
        // 밤길: 큰 도로 옆 > 그 밖의 길 > 골목 > 공원, 산길 같은 보행로
        if (f & (F.BIG | F.CROSS)) m = 1; else if (f & F.PATH) m = 2.6; else if (f & F.ALLEY) m = 1.5; else m = 1.3;
        if (f & F.TUNNEL) m *= 1.4;
      } else if (p === 'short') {
        c[e] = G.elen[e] / SPEED; continue;
      } else if (p === 'nostairs') {
        m = (f & F.STAIRS) ? 40 : 1;
      } else if (p === 'safe') {
        m = (f & F.SAFE) ? 1 : (f & F.BIG) ? 1.15 : (f & F.PATH) ? 2.6 : 1.5;
      }
      c[e] = G.time[e] * m;
    }
    G.cost[p] = c;
  }
  // 따릉이 선 모양(multimodal.js bikeOut): 계단, 육교, 지하도(STAIRS)와 지하, 터널(TUNNEL)은 40배로 피함
  // (건물 안(BLDG)은 대여소 앞 단지 길에도 붙어 있어 막으면 몇 km를 돌아감, 그대로 둠)
  G.cost.bike = new Float32Array(G.E);
  for (let e = 0; e < G.E; e++) G.cost.bike[e] = (G.eflag[e] & (F.STAIRS | F.TUNNEL)) ? G.time[e] * 40 : G.time[e];
  G.dist = new Float64Array(G.N).fill(INF);
  G.tim = new Float64Array(G.N);
  G.len = new Float64Array(G.N);
  G.pe = new Int32Array(G.N).fill(-1);
  G.touched = [];

  TR = await (await fetch('../data/transit.json')).json();
  TR.S = TR.stops.length;
  TR.thru = new Uint8Array(TR.S);   // 같은 열차로 이어짐을 확인한 역: 2호선 성수만(구로, 용산, 강동 등은 지나가는 다른 열차)
  TR.stops.forEach((st, i) => { if (st[3] === 0 && st[0] === '성수역' && String(st[4]).split('·').includes('2')) TR.thru[i] = 1; });
  // 역 묶음(같은 역의 여러 호선은 한 묶음, 버스 정류소는 저마다): 처음 탄 역으로 되돌아와 내리지 않게
  TR.grp = new Int32Array(TR.S);
  TR.stops.forEach((st, i) => { TR.grp[i] = st[7] >= 0 ? st[7] : 1000000 + i; });
  // 가상 정류소(노선 모양과 시간용, '○○(가상)')는 타고 내리지 못함
  TR.virt = new Uint8Array(TR.S);
  TR.stops.forEach((st, i) => { if (/\(가상\)/.test(st[0])) TR.virt[i] = 1; });
  TR.subDays = new Set(TR.routes.filter((r) => r.tripsByDay).flatMap((r) => Object.keys(r.tripsByDay)));   // 시각표에 있는 요일
  TR.footAdj = Array.from({ length: TR.S }, () => []);
  for (const [a, b, s] of TR.foot) { TR.footAdj[a].push([b, s]); TR.footAdj[b].push([a, s]); }
  // 역 출입구 → 승강장 3분(엘리베이터나 리프트는 4분), 출입구가 없으면 역 좌표 노드에서 4분
  TR.access = Array.from({ length: TR.S }, () => []);   // [걷는길노드, 덧붙는 초, 이름, 엘리베이터]
  for (let s = 0; s < TR.S; s++) {
    const st = TR.stops[s];
    if (st[3] === 1 || st[3] === 2) { if (st[5] >= 0) TR.access[s].push([st[5], st[6] / SPEED, st[0], 0]); continue; }   // N버스, 일반 버스 정류소
    const g = st[7] >= 0 ? TR.stations[st[7]] : null;
    if (g && g.ent.length) for (const e of g.ent) {
      const lift = e[5] === 'lift' ? '리프트' : '엘리베이터';
      const nm = e[4] ? (e[2] ? `${g.name} ${e[2]}번 출구 ${lift}` : `${g.name} ${lift}`) : (e[2] ? `${g.name} ${e[2]}번 출구` : `${g.name} 출입구`);
      TR.access[s].push([e[3], e[4] ? 240 : 180, nm, e[4] ? 1 : 0]);
    }
    else if (st[5] >= 0) TR.access[s].push([st[5], 240 + st[6] / SPEED, st[0], 0]);
  }
  // 걷는길노드 → [[정류소, 덧붙는 초, 이름]]. '계단 없음'은 엘리베이터나 리프트가 있는 역이면 그 출입구만 씀
  TR.nodeStops = new Map(); TR.nodeStopsNS = new Map();
  for (let s = 0; s < TR.S; s++) {
    const hasElev = TR.access[s].some((a) => a[3]);
    for (const [n, add, nm, el] of TR.access[s]) {
      if (!TR.nodeStops.has(n)) TR.nodeStops.set(n, []);
      TR.nodeStops.get(n).push([s, add, nm]);
      if (hasElev && !el) continue;
      if (!TR.nodeStopsNS.has(n)) TR.nodeStopsNS.set(n, []);
      TR.nodeStopsNS.get(n).push([s, add, nm]);
    }
  }
  const lite = TR.stops.filter((st) => st[3] === 1 && st[1] != null && !/\(가상\)/.test(st[0])).map((st) => [st[0], st[1], st[2], st[4]]);   // 가상 정류소는 지도에서 뺌
  // 역 이름 옆 호선은 보이는 이름으로(1~9 → 'N호선', 도시 및 광역철도 → '수인분당선' 등, transit.json의 lineNames)
  const LN = TR.lineNames || {};
  const lineLabel = (l) => LN[l] || (/^\d$/.test(String(l)) ? `${l}호선` : String(l));
  const stl = (TR.stations || []).filter((g) => g.x != null).map((g) => [g.name, g.x, g.y, [...new Set(g.stops.map((s) => TR.stops[s][4]))].map(lineLabel).join('·')]);
  return { N: G.N, E: G.E, stops: TR.S, routes: TR.routes.length, walkSource: G.source, subway: TR.src.subway, hasSafe: G.hasSafe, nbStops: lite, stations: stl };
}

// 요일별 운행표(평탄화)
function dayData(day) {
  const ck = DAWN ? day : `${day}|noDawn`;
  if (dayCache[ck]) return dayCache[ck];
  const routes = [];
  TR.routes.forEach((r, ri) => {
    let trips, dk = day;
    if (r.mode === 'nbus' || r.mode === 'fbus') trips = r.trips.map((t) => t.map((x) => [x, x]));   // fbus = 반딧불이01(밤 위치 기록에서 되짚은 시간표, 요일 구분 없음)
    else if (r.mode === 'bus') {
      // 일반 버스: [첫 정류소 시각(초), 다음 정류소까지 10초 단위 …]
      trips = (r.tr[day] || []).map((e) => { const out = [[e[0], e[0]]]; let t = e[0]; for (let i = 1; i < e.length; i++) { t += e[i] * 10; out.push([t, t]); } return out; });
    }
    else if (r.tripsByDay) {
      dk = r.tripsByDay[day] ? day : (TR.subDays.has(day) ? day : (day === '휴일' ? '토요일' : '평일'));
      trips = r.tripsByDay[dk] || [];
    }
    else trips = [];
    if (!trips.length) return;
    const n = r.stops.length, m = trips.length;
    trips.sort((a, b) => a[0][1] - b[0][1]);
    const arr = new Int32Array(n * m), dep = new Int32Array(n * m);
    const lb = (r.lastBoardByDay && r.lastBoardByDay[day]) || r.lastBoard || null;
    trips.forEach((t, j) => { for (let i = 0; i < n; i++) {
      arr[j * n + i] = t[i][0]; dep[j * n + i] = r.mode === 'abus' && !DAWN ? 2e9 : t[i][1];
      if (lb && lb[i] != null && t[i][1] > lb[i] + (r.mode === 'bus' ? 0 : 120)) dep[j * n + i] = 2e9;   // 정류소 막차 시각 뒤 차편은 승차 불가(하차는 가능). 일반 버스는 TOPIS 마지막 칸 끝까지, 그 밖은 2분 여유
      // 일반 버스가 그 정류소의 TOPIS 마지막 칸 끝보다 10분 넘게 늦게 닿으면 그 시각엔 거기 서지 않는 것으로 봄: 내리기도 못 함
      if (r.mode === 'bus' && lb && lb[i] != null && lb[i] !== NOSVC_RB && t[i][0] > lb[i] + 600 && !(i === n - 1 && r.endFinal !== false)) arr[j * n + i] = 2e9;   // 노선 끝 정류소는 빼고
    } });
    // 일반 버스의 '밤 운행 없음'(드물게 서거나 밤에 서지 않는) 정류소는 내리기도 못 함. 노선 끝 정류소만 빼고(TOPIS가 노선 끝은 세지 않는 일이 있음.
    // 방향0의 마지막인 회차 정류소는 TOPIS가 제대로 세므로 막음)
    let noAl = null;
    if (r.mode === 'bus' && lb) { noAl = new Uint8Array(n); for (let i = 0; i < n; i++) if (lb[i] === NOSVC_RB && !(i === n - 1 && r.endFinal !== false)) noAl[i] = 1; }
    // 2호선 성수에서 이어 달리는 열차 짝(자료를 만들 때 열차번호로 짝지음): [이 차편, 이어 달리는 노선(TR 번호), 차편]
    const pairRaw = r.mode === 'subway' && r.thru && r.thru[dk] ? r.thru[dk] : null;
    // 밤에 적게 세는 일반 버스 정류소(방향 안 순서): 앱이 '손을 들어 주세요'
    const fewSet = r.mode === 'bus' && r.few && r.few[day] ? new Set(r.few[day]) : null;
    routes.push({ ri, mode: r.mode, n, m, stops: r.stops, arr, dep, noAl, pairRaw, fewSet });
  });
  const kOf = new Map(routes.map((R, k) => [R.ri, k]));
  for (const R of routes) {
    if (!R.pairRaw) continue;
    R.pair = new Map();
    for (const [t, rj, t2] of R.pairRaw) if (kOf.has(rj)) R.pair.set(t, [kOf.get(rj), t2]);
  }
  const hasPair = TR.routes.some((r) => r.thru);
  const stopRoutes = Array.from({ length: TR.S }, () => []);
  routes.forEach((r, k) => r.stops.forEach((s, i) => stopRoutes[s].push([k, i])));
  return (dayCache[ck] = { routes, stopRoutes, hasPair });
}

// ---------------- 걷는 길 ----------------
function snap(lon, lat, maxM = 400) {
  const g = G.grid, x = lon * 1e6, y = lat * 1e6;
  const cx = Math.floor((x - g.minx) / 1e6 / g.CX), cy = Math.floor((y - g.miny) / 1e6 / g.CY);
  const kx = 111320 * Math.cos(lat * Math.PI / 180) / 1e6, ky = 110540 / 1e6;
  let best = -1, bd = Infinity;
  for (let r = 0; r <= 3; r++) {
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const X = cx + dx, Y = cy + dy;
      if (X < 0 || Y < 0 || X >= g.gw || Y >= g.gh) continue;
      const c = X + g.gw * Y;
      for (let k = g.start[c]; k < g.start[c + 1]; k++) {
        const i = g.items[k];
        const d = Math.hypot((G.nx[i] - x) * kx, (G.ny[i] - y) * ky);
        if (d < bd) { bd = d; best = i; }
      }
    }
    if (best >= 0 && r >= 1 && bd <= r * 200) break;      // 다음 고리의 칸은 r×약 220m보다 멀리 있음
  }
  return bd <= maxM ? { n: best, d: bd } : null;
}

// 힙(비용, 노드)
class Heap {
  constructor() { this.k = []; this.v = []; }
  push(k, v) { const a = this.k, b = this.v; let i = a.length; a.push(k); b.push(v);
    while (i > 0) { const p = (i - 1) >> 1; if (a[p] <= k) break; a[i] = a[p]; b[i] = b[p]; i = p; } a[i] = k; b[i] = v; }
  pop() { const a = this.k, b = this.v, top = b[0], last = a.pop(), lv = b.pop(), n = a.length;
    if (n) { let i = 0; while (true) { let l = 2 * i + 1; if (l >= n) break; const r = l + 1; if (r < n && a[r] < a[l]) l = r; if (a[l] >= last) break; a[i] = a[l]; b[i] = b[l]; i = l; } a[i] = last; b[i] = lv; }
    return top; }
  get size() { return this.k.length; }
}
function reset() { for (const i of G.touched) { G.dist[i] = INF; G.pe[i] = -1; } G.touched = []; }
// 출발 노드들 [노드, 처음 비용, 처음 시간, 처음 거리] 에서 비용 maxCost까지
function dijkstra(sources, profile, maxCost, stopAt = -1) {
  reset();
  const cost = G.cost[profile], h = new Heap();
  for (const [n, c0, t0, l0] of sources) {
    if (c0 < G.dist[n]) { if (G.dist[n] === INF) G.touched.push(n); G.dist[n] = c0; G.tim[n] = t0; G.len[n] = l0; G.pe[n] = -1; h.push(c0, n); }
  }
  while (h.size) {
    const u = h.pop(), du = G.dist[u];
    if (u === stopAt) break;
    for (let k = G.aoff[u]; k < G.aoff[u + 1]; k++) {
      const e = G.adj[k], v = G.eu[e] === u ? G.ev[e] : G.eu[e];
      const nd = du + cost[e];
      if (nd < G.dist[v] && nd <= maxCost) {
        if (G.dist[v] === INF) G.touched.push(v);
        G.dist[v] = nd; G.tim[v] = G.tim[u] + G.time[e]; G.len[v] = G.len[u] + G.elen[e]; G.pe[v] = e; h.push(nd, v);
      }
    }
  }
}
function pathTo(n) {
  const edges = [];
  let u = n;
  while (G.pe[u] >= 0) { const e = G.pe[u]; edges.push(e); u = G.eu[e] === u ? G.ev[e] : G.eu[e]; }
  edges.reverse();
  return { start: u, edges };
}
function geom(start, edges) {
  const out = [[G.nx[start] / 1e6, G.ny[start] / 1e6]];
  let u = start;
  for (const e of edges) {
    const fwd = G.eu[e] === u, v = fwd ? G.ev[e] : G.eu[e];
    const pts = [];
    for (let k = G.goff[e]; k < G.goff[e + 1]; k++) pts.push([G.gxy[2 * k] / 1e6, G.gxy[2 * k + 1] / 1e6]);
    if (!fwd) pts.reverse();
    for (const p of pts) out.push(p);
    out.push([G.nx[v] / 1e6, G.ny[v] / 1e6]);
    u = v;
  }
  return out;
}
function describe(start, edges) {
  // 같은 이름, 같은 종류 구간을 묶어 '○○로 따라 200m', '횡단보도', '계단' 등으로
  const steps = [];
  let u = start, cur = null;
  let big = 0, stairs = 0, cross = 0, path = 0, alley = 0, safe = 0, total = 0;
  for (const e of edges) {
    const f = G.eflag[e], L = G.elen[e];
    total += L;
    if (f & F.BIG) big += L; if (f & F.STAIRS) stairs++; if (f & F.CROSS) cross++; if (f & F.PATH) path += L; if (f & F.ALLEY) alley += L; if (f & F.SAFE) safe += L;
    const kind = (f & F.CROSS) ? '횡단보도' : (f & F.STAIRS) ? '계단·육교·지하도' : (f & F.BIG) ? '큰길' : (f & F.PATH) ? '보행로' : (f & F.ALLEY) ? '골목' : '길';
    const name = G.ename[e] >= 0 ? G.names[G.ename[e]] : '';
    const key = kind === '횡단보도' || kind === '계단·육교·지하도' ? kind : `${kind}|${name}`;
    if (cur && cur.key === key) cur.m += L;
    else { cur = { key, kind, name, m: L }; steps.push(cur); }
    u = G.eu[e] === u ? G.ev[e] : G.eu[e];
  }
  // 아주 짧은 조각은 앞 조각에 붙임
  const merged = [];
  for (const s of steps) {
    if (merged.length && s.m < 25 && s.kind !== '횡단보도' && s.kind !== '계단·육교·지하도') merged[merged.length - 1].m += s.m;
    else merged.push({ ...s });
  }
  return { steps: merged.map((s) => [s.kind, s.name, Math.round(s.m)]), share: total ? { big: big / total, path: path / total, alley: alley / total, safe: safe / total } : null, stairs, cross };
}
function walkLegResult(start, edges, extraM = 0) {
  let t = 0, m = 0;
  for (const e of edges) { t += G.time[e]; m += G.elen[e]; }
  return { sec: t + extraM / SPEED, m: Math.round(m + extraM), geom: geom(start, edges), info: describe(start, edges), edges };
}

// 출발점에서 모든 정류소와 역까지 걷기(정해진 길 고르기로)
function accessFrom(pt, profile, maxSec = ACCESS_MAX) {
  const s = snap(pt.lon, pt.lat);
  if (!s) return null;
  dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], profile, maxSec * 2.2);
  const acc = new Map();   // 정류소 → {sec, node, add, via}
  const NS = profile === 'nostairs' ? TR.nodeStopsNS : TR.nodeStops;
  for (const n of G.touched) {
    if (G.dist[n] >= INF || G.tim[n] > maxSec) continue;
    const list = NS.get(n);
    if (!list) continue;
    for (const [st, add, nm] of list) {
      const sec = G.tim[n] + add;
      const cur = acc.get(st);
      if (!cur || sec < cur.sec) acc.set(st, { sec, node: n, add, via: nm, m: G.len[n] });
    }
  }
  return { snap: s, acc };
}

// ---------------- RAPTOR ----------------
function raptor(day, T0, acc, egr, onlySubway, maxRounds = MAX_ROUNDS) {
  const D = dayData(day), S = TR.S;
  const tau = [new Float64Array(S).fill(INF)];
  const par = [new Array(S).fill(null)];
  const srcR = [new Int32Array(S).fill(-1)];     // 그 정류소 표지를 만든 차(노선 번호, 걷기와 출발은 -1)
  const srcT = [new Int32Array(S).fill(-1)];     // 그 차의 차편 번호(성수 이어 달리기 짝 찾기)
  const og = [new Int32Array(S).fill(-1)];       // 그 표지 길에서 처음 탄 역 묶음(처음 탄 역으로 되돌아와 내리지 않게)
  const best = new Float64Array(S).fill(INF);
  // 차를 타고 닿은 시각(걸어서 더 빨리 닿는 정류소라도 기록). 도착지 계산은 이것만 씀(차 없이 걷기만 한 길은 '걷기만'에서 따로 보여 줌)
  const rideArr = new Float64Array(S).fill(INF), rpar = new Array(S).fill(null);
  let marked = new Set();
  for (const [s, a] of acc) { tau[0][s] = T0 + a.sec; best[s] = tau[0][s]; par[0][s] = { t: 'access', a }; marked.add(s); }
  let bestDest = INF;
  const results = [];
  const destAt = () => {
    let bt = INF, bs = -1;
    for (const [s, e] of egr) { const t = rideArr[s] + e.sec; if (t < bt) { bt = t; bs = s; } }
    return [bt, bs];
  };
  for (let k = 1; k <= maxRounds; k++) {
    tau.push(Float64Array.from(tau[k - 1])); par.push(new Array(S).fill(null)); srcR.push(Int32Array.from(srcR[k - 1]));
    srcT.push(Int32Array.from(srcT[k - 1])); og.push(Int32Array.from(og[k - 1]));
    const Q = new Map();
    for (const p of marked) for (const [r, i] of D.stopRoutes[p]) {
      if (onlySubway && D.routes[r].mode !== 'subway') continue;
      const q = Q.get(r); if (q === undefined || i < q) Q.set(r, i);
    }
    const newMarked = new Set();
    for (const [r, i0] of Q) {
      const R = D.routes[r], n = R.n;
      let trip = -1, bIdx = -1, bSlack = -INF, tOg = -1;
      for (let i = i0; i < n; i++) {
        const p = R.stops[i];
        if (trip >= 0 && !TR.virt[p] && !(R.noAl && R.noAl[i]) && TR.grp[p] !== tOg) {
          const a = R.arr[trip * n + i];
          if (a < bestDest && a < 1e9) {
            if (a < rideArr[p]) { rideArr[p] = a; rpar[p] = { r, trip, from: bIdx, to: i, k }; }
            const ra = R.mode === 'subway' ? a : a + (R.mode === 'bus' ? AFTER_BUS_RB : AFTER_BUS);     // 다음 차를 탈 수 있는 시각(도착지 계산은 실제 도착 a를 씀)
            if (ra < best[p] && ra < tau[k][p]) {
              tau[k][p] = ra; best[p] = ra; par[k][p] = { t: 'ride', r, trip, from: bIdx, to: i }; srcR[k][p] = r; srcT[k][p] = trip; og[k][p] = tOg; newMarked.add(p);
            }
          }
        }
        const prev = tau[k - 1][p];
        if (prev < INF) {
          const sr = srcR[k - 1][p];
          let xs = 0, pairT = -1;
          if (R.mode === 'subway' && sr >= 0) {
            // 앞 차가 이 역에서 끝나고 같은 호선, 같은 방향으로 이어지면 같은 열차(같은 승강장)로 봄:
            // 2호선 순환열차는 시각표에서 성수마다 끊겨 다음 운행(같은 패턴의 첫 역 또는 다른 패턴)으로 이어짐.
            // 짝 자료가 있으면 열차번호로 짝지은 그 열차만 갈아타기 없이 이어 탐 (낮에 다른 열차가 3분 안에 섞임), 다른 열차는 2분
            const P = D.routes[sr], pr = TR.routes[P.ri], cr = TR.routes[R.ri], ends = P.stops[P.n - 1] === p;
            if (sr !== r || ends) {
              const thru = TR.thru[p] && ends && pr.line === cr.line && pr.dir === cr.dir;
              if (thru && D.hasPair) {
                xs = XFER_SAME;
                const pp = P.pair && P.pair.get(srcT[k - 1][p]);
                if (pp && pp[0] === r) pairT = pp[1];
              } else xs = thru ? XFER_THRU : XFER_SAME;
            }
          }
          const need = prev + (R.mode === 'bus' ? BUS_MARGIN_RB : R.mode !== 'subway' ? BUS_MARGIN : 0) + xs;
          let ans = -1;
          if (trip < 0 || need <= R.dep[trip * n + i]) {
            // 이 정류소에서 탈 수 있는 가장 이른 운행(이분 탐색)
            let lo = 0, hi = (trip < 0 ? R.m : trip + 1) - 1;
            while (lo <= hi) { const mid = (lo + hi) >> 1; if (R.dep[mid * n + i] >= need) { ans = mid; hi = mid - 1; } else lo = mid + 1; }
            if (ans >= 0 && R.dep[ans * n + i] >= 1e9) ans = -1;     // 이 정류소 막차 뒤 차편(2e9)은 탈 수 없음
          }
          if (pairT >= 0) {
            const pd = R.dep[pairT * n + i];
            if (pd < 1e9 && pd >= prev && (ans < 0 || pd < R.dep[ans * n + i])) ans = pairT;   // 같은 열차로 이어 달림
          }
          const og0 = og[k - 1][p] >= 0 ? og[k - 1][p] : TR.grp[p];
          if (ans >= 0 && (trip < 0 || ans < trip)) { trip = ans; bIdx = i; bSlack = R.dep[ans * n + i] - prev; tOg = og0; }
          else if (k === 1 && trip >= 0 && ans === trip) {
            // 같은 차를 더 가까운 정류소에서 탈 수 있으면 거기서(집에서 더 늦게 나서도 됨)
            const sl = R.dep[trip * n + i] - prev;
            if (sl > bSlack) { bIdx = i; bSlack = sl; tOg = og0; }
          }
        }
      }
    }
    // 갈아타기 걷기
    for (const p of [...newMarked]) for (const [q, sec] of TR.footAdj[p]) {
      const t = tau[k][p] + sec;
      if (t < Math.min(best[q], bestDest) && t < tau[k][q]) {
        tau[k][q] = t; best[q] = t; par[k][q] = { t: 'foot', from: p, sec }; srcR[k][q] = -1; srcT[k][q] = -1; og[k][q] = og[k][p]; newMarked.add(q);
      }
    }
    marked = newMarked;
    const [bt, bs] = destAt();
    if (bt < bestDest) { bestDest = bt; results.push({ k: rpar[bs].k, arr: bt, stop: bs, journey: rebuild(D, par, rpar[bs], bs, egr.get(bs)) }); }
    if (!marked.size) break;
  }
  return results;
}
function rideLeg(D, p) {
  const R = D.routes[p.r];
  return { type: 'ride', route: R.ri, mode: R.mode, from: R.stops[p.from], to: R.stops[p.to], dep: R.dep[p.trip * R.n + p.from], arr: R.arr[p.trip * R.n + p.to],
    fromIdx: p.from, toIdx: p.to, trip: p.trip, rk: p.r };
}
function rebuild(D, par, rp, s, eg) {
  // 마지막 차(rp: s에 내린 차)부터 거꾸로: 그 차를 탄 정류소의 앞 라운드 표지를 따라감
  const legs = [{ type: 'egress', stop: s, eg }, rideLeg(D, rp)];
  let cur = D.routes[rp.r].stops[rp.from], kk = rp.k - 1;
  let guard = 0;
  while (guard++ < 40) {
    const p = par[kk][cur];
    if (!p) { kk--; if (kk < 0) break; continue; }
    if (p.t === 'access') { legs.push({ type: 'access', stop: cur, a: p.a }); break; }
    if (p.t === 'foot') { legs.push({ type: 'transfer', from: p.from, to: cur, sec: p.sec }); cur = p.from; continue; }
    if (p.t === 'ride') {
      legs.push(rideLeg(D, p));
      cur = D.routes[p.r].stops[p.from]; kk--;
    }
  }
  return legs.reverse();
}

// ---------------- 계획 ----------------
// 노선 보기(버스 번호를 누르면): 그 노선과 방향의 정류소 순서와 전체 경로(가상 정류소 = 꺾임점은 뺌)
function lineInfo(q) {
  const r = TR.routes[q && q.ri];
  if (!r) return null;
  const st = r.stops, n = st.length, stops = [];
  for (let i = 0; i < n; i++) {
    if (TR.virt[st[i]]) continue;
    const s = stopInfo(st[i]);
    if (s.lon == null) continue;
    stops.push({ id: st[i], name: s.name, lon: s.lon, lat: s.lat });
  }
  return { ri: q.ri, line: r.line, name: r.name, mode: r.mode, color: r.color, stops, geom: legLine(q.ri, st, 0, n - 1) };
}
function stopInfo(s) { const st = TR.stops[s]; return { name: st[0], lon: st[1], lat: st[2], kind: st[3], extra: st[4] }; }
// 버스 경로 모양(노선 경로좌표로 만든 구글 인코딩 폴리라인 'sh'와 정류장마다의 꼭짓점 번호 'si'): 처음 쓸 때 풂
const shapeCache = new Map();
function decPoly(s) {
  const out = []; let i = 0, lat = 0, lon = 0;
  while (i < s.length) {
    for (let k = 0; k < 2; k++) {
      let r = 0, sh = 0, b;
      do { b = s.charCodeAt(i++) - 63; r |= (b & 0x1f) << sh; sh += 5; } while (b >= 0x20);
      const d = (r & 1) ? ~(r >> 1) : (r >> 1);
      if (k === 0) lat += d; else lon += d;
    }
    out.push([lon / 1e5, lat / 1e5]);
  }
  return out;
}
function shapeOf(ri) {
  const r = TR.routes[ri];
  if (!r.sh || !r.si) return null;
  if (!shapeCache.has(ri)) shapeCache.set(ri, { pts: decPoly(r.sh), si: r.si });
  return shapeCache.get(ri);
}
// 지하철과 철도: 이웃한 두 역 사이의 선로 모양(OpenStreetMap 노선 관계의 선로로 만든 'railSeg', 작은 정류장 번호 역 → 큰 번호 역)
const railCache = new Map();
function railSegOf(a, b) {
  const k = a < b ? `${a},${b}` : `${b},${a}`;
  if (!railCache.has(k)) { const e = TR.railSeg && TR.railSeg[k]; railCache.set(k, e ? decPoly(e) : null); }
  const pts = railCache.get(k);
  return pts && a > b ? pts.slice().reverse() : pts;
}
const farM = (p, q) => Math.hypot((p[0] - q[0]) * 88000, (p[1] - q[1]) * 110540);
// 탄 정류장부터 내릴 정류장까지의 선: 버스는 노선 경로를 따라(도로), 지하철과 철도는 선로를 따라. 모양이 없는 구간은 정류장(역)끼리 곧게
function legLine(ri, stopsArr, fromIdx, toIdx) {
  const S = shapeOf(ri), out = [];
  const push = (p) => { const q = out[out.length - 1]; if (!q || q[0] !== p[0] || q[1] !== p[1]) out.push(p); };
  if (TR.routes[ri].mode === 'subway') {
    const xy = (i) => { const st = TR.stops[stopsArr[i]]; return st[1] != null ? [st[1], st[2]] : null; };
    for (let i = fromIdx; i < toIdx; i++) {
      const seg = railSegOf(stopsArr[i], stopsArr[i + 1]);
      if (seg) { for (const p of seg) push(p); }
      else { const a = xy(i), b = xy(i + 1); if (a) push(a); if (b) push(b); }
    }
    // 역 좌표가 선로에서 30m 넘게 떨어져 있으면 탄 역과 내릴 역 표시까지 이어 그림(역 사이 가운데 역에서는 잇지 않음, 선이 꺾여 튀지 않게)
    const a = xy(fromIdx), b = xy(toIdx);
    if (a && (!out.length || farM(a, out[0]) > 30)) out.unshift(a);
    if (b && farM(b, out[out.length - 1]) > 30) out.push(b);
    return out;
  }
  for (let i = fromIdx; i <= toIdx; i++) {
    const st = TR.stops[stopsArr[i]];
    if (S && i > fromIdx && S.si[i - 1] >= 0 && S.si[i] >= 0 && S.si[i] >= S.si[i - 1]) { for (let k = S.si[i - 1]; k <= S.si[i]; k++) push(S.pts[k]); }
    else if (S && S.si[i] >= 0) push(S.pts[S.si[i]]);
    else if (st[1] != null) push([st[1], st[2]]);
  }
  return out;
}
function rideDetail(leg, day) {
  const r = TR.routes[leg.route], D = dayData(day), R = D.routes[leg.rk];
  const pts = legLine(leg.route, R.stops, leg.fromIdx, leg.toIdx);
  // 같은 정류소에서 다음 차(최대 3대)와 그 정류소 막차. 지하철은 같은 호선, 같은 방향으로 내릴 역까지 가는 열차를 모두 봄(종착역이 다른 열차 포함)
  let deps = [];
  if (r.mode === 'subway') {
    for (const R2 of D.routes) {
      const r2 = TR.routes[R2.ri];
      if (R2.mode !== 'subway' || r2.line !== r.line || r2.dir !== r.dir) continue;
      const i0 = R2.stops.indexOf(leg.from); if (i0 < 0) continue;
      const j = R2.stops.indexOf(leg.to, i0 + 1); if (j < 0) continue;
      const i = R2.stops.lastIndexOf(leg.from, j - 1);     // 같은 역을 두 번 지나는 패턴(6호선 응암 순환)은 내릴 역 바로 앞의 그 역
      for (let t = 0; t < R2.m; t++) { const v = R2.dep[t * R2.n + i]; if (v < 1e9) deps.push(v); }
    }
    deps = [...new Set(deps)].sort((a, b) => a - b);
  } else {
    // 탈 정류소에서 탈 수 있고 내릴 정류소에서 내릴 수 있는 차편만
    for (let t = 0; t < R.m; t++) { const v = R.dep[t * R.n + leg.fromIdx]; if (v < 1e9 && R.arr[t * R.n + leg.toIdx] < 1e9) deps.push(v); }
    deps.sort((a, b) => a - b);     // 일반 버스는 앞당긴 차편 때문에 정류소마다 순서가 어긋날 수 있어 정렬
  }
  const next = deps.filter((v) => v > leg.dep).slice(0, 3);
  const before = deps.filter((v) => v < leg.dep);
  const prev = before.length ? before[before.length - 1] : null;
  const lastDep = deps.length ? deps[deps.length - 1] : null;
  // 방향 표시: 지하철은 '○○행'(2호선은 내선과 외선), N버스는 '○○ 방면'. 서울역은 '서울행'이 아니라 '서울역행'
  let dirLabel = `${r.dir || ''} 방면`;
  if (r.mode === 'subway') {
    const bare = (nm) => (nm === '서울역' ? nm : nm.replace(/역$/, ''));
    const term = bare(stopInfo(R.stops[R.n - 1]).name);
    if (r.line === '2' && (r.dir === 'IN' || r.dir === 'OUT')) {
      // 시각표의 IN 열차는 시청→충정로(신촌 방면) = 외선순환, OUT은 시청→을지로입구 = 내선순환.
      // 순환 열차는 양쪽 다 '성수행'이라 다음 역 방면을 함께 적음
      const nx = leg.fromIdx + 1 < R.n ? bare(stopInfo(R.stops[leg.fromIdx + 1]).name) : term;
      dirLabel = `${r.dir === 'IN' ? '외선' : '내선'}순환 · ${nx} 방면` + (term !== '성수' ? ` · ${term}행` : '');
    } else dirLabel = `${term}행`;
  }
  // 'N개 정류장 이동'은 가상 정류소(노선 꺾임점)를 빼고 계산
  let stopsCount = 0;
  for (let i = leg.fromIdx + 1; i <= leg.toIdx; i++) if (!TR.virt[R.stops[i]]) stopsCount++;
  return { ri: leg.route, line: r.line, name: r.name, dir: r.dir, dirLabel, color: r.color, mode: r.mode, btype: r.type || null, hw: r.hw || null, stopsCount, geom: pts,
    fromName: stopInfo(leg.from).name, toName: stopInfo(leg.to).name, fromXY: [stopInfo(leg.from).lon, stopInfo(leg.from).lat], toXY: [stopInfo(leg.to).lon, stopInfo(leg.to).lat],
    next, prev, lastDep, corrected: r.firstApi ? !!r.firstApi[leg.fromIdx] : false,
    fewFrom: !!(R.fewSet && R.fewSet.has(leg.fromIdx)), fewTo: !!(R.fewSet && R.fewSet.has(leg.toIdx)) };
}
// 걸음 구간의 길을 길 고르기 4가지로(서로 같으면 합침)
const altCache = new Map();
function walkAlternatives(fromPt, toNode, extraEndSec, profileSel, nsTargets = null) {
  const ck = `${fromPt.lon},${fromPt.lat}|${toNode}|${extraEndSec}|${profileSel}|${nsTargets ? nsTargets.map((x) => x[0]).join(',') : ''}`;
  if (altCache.has(ck)) return JSON.parse(altCache.get(ck));
  const r = walkAlternatives0(fromPt, toNode, extraEndSec, profileSel, nsTargets);
  if (altCache.size > 300) altCache.clear();
  altCache.set(ck, JSON.stringify(r));
  return r;
}
function walkAlternatives0(fromPt, toNode, extraEndSec, profileSel, nsTargets) {
  const s = snap(fromPt.lon, fromPt.lat);
  if (!s || toNode < 0) return [];
  const out = [];
  for (const p of PROFILES) {
    if (p === 'safe' && !G.hasSafe) continue;
    // '계단 없음' 대안은 그 역의 엘리베이터나 리프트 출입구로(고른 출입구가 계단 출입구일 때)
    let tgt = toNode, add = extraEndSec, via = null;
    if (p === 'nostairs' && nsTargets && nsTargets.length && !nsTargets.some((x) => x[0] === toNode)) {
      dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], p, WALK_ONLY_MAX * 3);
      let bc = INF;
      for (const [n, a, nm] of nsTargets) if (G.dist[n] < INF && G.dist[n] + a < bc) { bc = G.dist[n] + a; tgt = n; add = a; via = nm; }
      if (via == null) continue;
    } else dijkstra([[s.n, s.d / SPEED, s.d / SPEED, s.d]], p, WALK_ONLY_MAX * 3, toNode);
    if (G.dist[tgt] >= INF) continue;
    const { start, edges } = pathTo(tgt);
    const w = walkLegResult(start, edges, s.d);
    w.geom.unshift([fromPt.lon, fromPt.lat]);
    w.profile = p; w.sec += add;
    if (via) w.via = via;
    const same = out.find((o) => o.edges.length === edges.length && o.edges.every((e, i) => e === edges[i]));
    if (same) { same.also.push(p); continue; }
    w.also = [];
    out.push(w);
  }
  const has = (o) => o.profile === profileSel || o.also.includes(profileSel);    // 고른 방식(다른 방식과 같은 길이어도)이 맨 앞
  out.sort((a, b) => (has(a) === has(b) ? 0 : has(a) ? -1 : 1));
  return out.map(({ edges, ...rest }) => rest);
}
function reverseAlternatives(fromNode, toPt, extraStartSec, profileSel, nsTargets = null) {
  // 정류소 → 도착점: 도착점에서 거꾸로 찾고 길을 뒤집음(양방향 그래프라 같음)
  const alts = walkAlternatives(toPt, fromNode, extraStartSec, profileSel, nsTargets);
  for (const a of alts) { a.geom.reverse(); a.info.steps.reverse(); }
  return alts;
}

// 성수에서 이어 타는 2호선 구간의 출발 시각 목록: from에서 떠나 vias(성수)에서 끝나고 3분 안에 이어지는 열차로 to까지 가는 차,
// 또는 from에서 to까지 한 번에 가는 차
function throughDeps(day, line, dir, from, vias, to) {
  const D = dayData(day);
  const pats = D.routes.filter((R2) => R2.mode === 'subway' && TR.routes[R2.ri].line === line && TR.routes[R2.ri].dir === dir);
  const deps = new Set();
  if (D.hasPair) {
    // 열차번호 짝을 따라감: from에서 떠나 성수(vias)에서 끝나는 열차가 짝지은 열차로 이어져 to까지 가는 차
    D.routes.forEach((R2, k2) => {
      if (R2.mode !== 'subway' || TR.routes[R2.ri].line !== line || TR.routes[R2.ri].dir !== dir || R2.stops[R2.n - 1] !== vias[0]) return;
      const i = R2.stops.lastIndexOf(from, R2.n - 2); if (i < 0) return;
      for (let t = 0; t < R2.m; t++) {
        const dv = R2.dep[t * R2.n + i]; if (dv >= 1e9) continue;
        let ck = k2, ct = t, ok = true;
        for (let v = 0; v < vias.length && ok; v++) {
          const pp = D.routes[ck].pair && D.routes[ck].pair.get(ct);
          if (!pp) { ok = false; break; }
          [ck, ct] = pp;
          const R3 = D.routes[ck];
          if (R3.stops[0] !== vias[v]) { ok = false; break; }
          if (v < vias.length - 1) { if (R3.stops[R3.n - 1] !== vias[v + 1]) ok = false; }
          else { const jj = R3.stops.indexOf(to, 1); if (jj < 0 || R3.arr[ct * R3.n + jj] >= 1e9) ok = false; }
        }
        if (ok) deps.add(dv);
      }
    });
  } else {
    // 'thru'(열차번호 짝)가 없는 transit.json일 때: 성수에서 끝나고 30초~3분 안에 이어지는 열차로 이음
    const stages = [from, ...vias, to];
    let cur = null;     // [from 출발 시각, 이 단계 끝 역 도착 시각]
    for (let k = 0; k < stages.length - 1; k++) {
      const a = stages[k], b = stages[k + 1], last = k === stages.length - 2, segs = [];
      for (const R2 of pats) {
        const i0 = R2.stops.indexOf(a); if (i0 < 0) continue;
        const j = last ? R2.stops.indexOf(b, i0 + 1) : (R2.stops[R2.n - 1] === b && R2.n - 1 > i0 ? R2.n - 1 : -1);
        if (j < 0) continue;
        const i = R2.stops.lastIndexOf(a, j - 1);
        for (let t = 0; t < R2.m; t++) { const dv = R2.dep[t * R2.n + i]; if (dv < 1e9) segs.push([dv, R2.arr[t * R2.n + j]]); }
      }
      if (k === 0) cur = segs;
      else cur = cur.map(([d0, e]) => { let bestA = INF; for (const [dv, av] of segs) if (dv - e >= XFER_THRU && dv - e <= 180 && av < bestA) bestA = av; return bestA < INF ? [d0, bestA] : null; }).filter(Boolean);
    }
    for (const [d0] of cur || []) deps.add(d0);
  }
  for (const R2 of pats) {     // 한 번에 가는 차(성수에서 끊기지 않은 열차가 있으면)
    const i0 = R2.stops.indexOf(from); if (i0 < 0) continue;
    const j = R2.stops.indexOf(to, i0 + 1); if (j < 0) continue;
    const i = R2.stops.lastIndexOf(from, j - 1);
    for (let t = 0; t < R2.m; t++) { const dv = R2.dep[t * R2.n + i]; if (dv < 1e9) deps.add(dv); }
  }
  return [...deps].sort((x, y) => x - y);
}
function journeyOut(res, day, oPt, dPt, accMap, egrMap, profile, T0) {
  let legs = res.journey;
  // 이어진 갈아타기 걷기(정류소 → 정류소 → 정류소)는 하나로
  const ml = [];
  for (const L of legs) {
    const P = ml[ml.length - 1];
    if (L.type === 'transfer' && P && P.type === 'transfer') ml[ml.length - 1] = { type: 'transfer', from: P.from, to: L.to, sec: P.sec + L.sec, via: [...(P.via || [P.from]), L.from] };
    else ml.push(L);
  }
  legs = ml;
  const out = [];
  let firstBoard = null;
  for (const L of legs) {
    if (L.type === 'access') {
      const a = L.a;
      out.push({ type: 'walk', role: 'access', toStop: L.stop, via: a.via, node: a.node, add: a.add, sec: a.sec, m: a.m });
    } else if (L.type === 'ride') {
      const d = rideDetail(L, day);
      if (!firstBoard) firstBoard = L;
      const P = out[out.length - 1];
      // 이어 달리는 같은 열차(2호선 성수)는 한 번 타기로 합침
      const linked = (A_, B_) => {
        // 같은 열차로 이어 달림: 짝 자료가 있으면 열차번호 짝만, 없으면 30초~3분
        const D_ = dayData(day);
        if (!D_.hasPair) return B_.dep - A_.arr >= XFER_THRU && B_.dep - A_.arr <= 180;
        const pp = D_.routes[A_._rk].pair && D_.routes[A_._rk].pair.get(A_._trip);
        return !!pp && pp[0] === B_.rk && pp[1] === B_.trip;
      };
      if (P && P.type === 'ride' && P.mode === 'subway' && d.mode === 'subway' && P.line === d.line && P.dir === d.dir && P._endsHere && TR.thru[L.from] && linked(P, L)) {
        P.toName = d.toName; P.toXY = d.toXY; P.geom = P.geom.concat(d.geom.slice(1)); P.stopsCount += d.stopsCount; P.arr = L.arr; P._rk = L.rk; P._trip = L.trip;
        P.through = (P.through || 0) + 1; P._endsHere = L.toIdx === dayData(day).routes[L.rk].n - 1;
        P._vias.push(L.from); P._to = L.to;
        // 다음 차와 막차: 처음 탄 역에서 떠나 성수에서 이어지는 열차로 내릴 역까지 가는 차만 계산 (성수에서 끝나는 열차는 계산에서 뺌)
        const deps = throughDeps(day, P.line, P.dir, P._from, P._vias, P._to);
        P.next = deps.filter((v) => v > P.dep).slice(0, 3);
        const before = deps.filter((v) => v < P.dep); P.prev = before.length ? before[before.length - 1] : null;
        P.lastDep = deps.length ? deps[deps.length - 1] : null;
        continue;
      }
      out.push({ type: 'ride', ...d, dep: L.dep, arr: L.arr, _endsHere: L.toIdx === dayData(day).routes[L.rk].n - 1, _from: L.from, _to: L.to, _vias: [], _rk: L.rk, _trip: L.trip });
    } else if (L.type === 'transfer') {
      const a = stopInfo(L.from), b = stopInfo(L.to);
      const mid = (L.via || []).slice(1).map((s) => stopInfo(s)).filter((x) => x.lon != null).map((x) => [x.lon, x.lat]);
      out.push({ type: 'walk', role: 'transfer', sec: L.sec, fromName: a.name, toName: b.name, geom: [[a.lon, a.lat], ...mid, [b.lon, b.lat]], same: TR.stops[L.from][7] >= 0 && TR.stops[L.from][7] === TR.stops[L.to][7] });
    } else if (L.type === 'egress') {
      const e = L.eg;
      out.push({ type: 'walk', role: 'egress', fromStop: L.stop, via: e.via, node: e.node, add: e.add, sec: e.sec, m: e.m });
    }
  }
  // 첫 걸음은 첫 차 출발에 맞춰 늦게 나섬(정류소에서 덜 기다리게)
  const rides = out.filter((l) => l.type === 'ride');
  let leave = T0;
  if (rides.length) {
    const acc = out.find((l) => l.role === 'access');
    leave = Math.max(T0, rides[0].dep - (acc ? acc.sec : 0) - (rides[0].mode === 'bus' ? BUS_MARGIN_RB : rides[0].mode !== 'subway' ? BUS_MARGIN : 0));
  }
  // 걸음 구간의 길(고른 방식 + 다른 방식)
  for (const l of out) {
    // 지하철역이면 엘리베이터나 리프트 출입구 목록(계단 없음 대안용)
    const ns = (st) => (st != null && TR.stops[st][3] === 0 ? TR.access[st].filter((x) => x[3]).map((x) => [x[0], x[1], x[2]]) : null);
    if (l.role === 'access') l.alts = walkAlternatives(oPt, l.node, l.add, profile, ns(l.toStop));
    if (l.role === 'egress') l.alts = reverseAlternatives(l.node, dPt, l.add, profile, ns(l.fromStop));
  }
  const wait = [];
  let t = leave;
  for (const l of out) {
    if (l.type === 'walk') { const sel = l.alts && l.alts[0]; const w = sel ? sel.sec : l.sec; if (w != null) t += w; if (l.sec == null && sel) { l.sec = sel.sec; l.m = sel.m; } }
    else { wait.push(Math.max(0, l.dep - t)); t = l.arr; }
  }
  return { leave, arrive: res.arr != null ? res.arr : t, transfers: Math.max(0, rides.length - 1), legs: out, waits: wait, lessWalk: !!res.lessWalk,
    modes: [...new Set(rides.map((r) => r.mode))], walkM: Math.round(out.filter((l) => l.type === 'walk').reduce((s, l) => s + (l.alts && l.alts[0] ? l.alts[0].m : (l.sec * SPEED)), 0)) };
}

function earliest(day, t, acc, egr, onlySubway) {
  const r = raptor(day, t, acc, egr, onlySubway);
  return r.length ? r[r.length - 1].arr : INF;
}
// 출발 시각 t에서 마감(arrBy)까지 닿는 가장 늦은 출발(가장 이른 도착은 출발 시각에 대해 줄지 않으므로 이분 탐색)
function latestDeparture(day, lo, hi, acc, egr, onlySubway, arrBy) {
  if (earliest(day, lo, acc, egr, onlySubway) > arrBy) return null;
  let a = lo, b = hi;
  // 가운데를 분 단위로 맞추되, 그 값이 a~b 안에 들지 않으면(시각에 초가 붙은 경우) 그냥 가운데. a가 바뀌지 않으면 끝나지 않으므로
  while (b - a > 60) { let m = Math.floor((a + b) / 2 / 60) * 60; if (m <= a || m >= b) m = Math.floor((a + b) / 2); if (earliest(day, m, acc, egr, onlySubway) <= arrBy) a = m; else b = m; }
  return a;
}

function planCore(q, A, B, walkOnly) {
  const { o, d, mode, t, day, profile } = q;
  const acc = A.acc, egr = B.acc;
  const SERVICE_END = 30 * 3600;     // 다음 날 06:00(운행일 기준) 전까지만 봄
  const morning = t < 12 * 3600;      // 이날 아침(첫차 쪽): 막차 안내는 하지 않음
  let journeys = [], depT = t, info = { morning };
  if (mode === 'arrive') {
    const lo = Math.max(4 * 3600, t - 5 * 3600);
    const ld = latestDeparture(day, lo, t, acc, egr, false, t);
    if (ld != null) { depT = ld; journeys = raptor(day, ld, acc, egr, false).filter((r) => r.arr <= t); }
    info.latest = ld;
  } else {
    journeys = raptor(day, t, acc, egr, false);
    // 걷기 적은 길(정류소나 역까지 8분 안)도 하나 넣음: 가장 빠른 길이 오래 걷는 길일 때
    const near = (m) => new Map([...m].filter(([, a]) => a.sec <= 480));
    const accN = near(acc), egrN = near(egr);
    if (accN.size && egrN.size) {
      const lw = raptor(day, t, accN, egrN, false);
      if (lw.length) { const x = lw[lw.length - 1]; x.lessWalk = true; journeys.push(x); }
      if (lw.length > 1) { const x = lw[0]; x.lessWalk = true; journeys.push(x); }
    }
    const sub = raptor(day, t, acc, egr, true);
    // 지하철만 쓰는 길도 하나 넣음(N버스 길보다 늦어도)
    if (sub.length) { const s = sub[sub.length - 1]; if (!journeys.some((j) => Math.abs(j.arr - s.arr) < 1 && j.k === s.k)) journeys.push(s); }
    if (!morning) {
      info.lastSubway = latestDeparture(day, t, SERVICE_END - 3600, acc, egr, true, SERVICE_END);
      info.lastAny = latestDeparture(day, t, SERVICE_END - 3600, acc, egr, false, SERVICE_END);
      // 지하철 막차가 이미 지났으면 마지막으로 탈 수 있던 출발 시각(6시간 안). 화면에서는 쓰지 않음
      if (info.lastSubway == null) info.lastSubwayPassed = latestDeparture(day, Math.max(12 * 3600, t - 6 * 3600), t, acc, egr, true, SERVICE_END);
      // 그 시각에 나서면 걷기만 하는 것보다 느린지(버스 한 정거장 + 19분 걷기 같은 길). 화면에서는 쓰지 않음
      if (walkOnly) {
        const slow = (m, sub) => m != null && earliest(day, m, acc, egr, sub) - m >= walkOnly.sec;
        info.lastSubwaySlow = slow(info.lastSubway, true);
        info.lastAnySlow = slow(info.lastAny, false);
      }
    }
  }
  // 같은 차편 묶음은 하나로, 도착 시각 순
  const seen = new Set(), outJ = [];
  for (const r of journeys.sort((a, b) => a.arr - b.arr)) {
    const key = r.journey.filter((l) => l.type === 'ride').map((l) => `${l.route}:${l.dep}`).join('|');
    if (seen.has(key)) continue; seen.add(key);
    // 앞에서 탄 역(같은 역 묶음)으로 되돌아와 내리는 길은 뺌: 출발과 도착이 같은 역 근처일 때 '차를 타고 닿기'만 맞추려고 한 정거장 갔다 오는 길
    const grp = (s) => (TR.stops[s][7] >= 0 ? 'g' + TR.stops[s][7] : 's' + s);
    const boarded = new Set(); let loop = false;
    for (const l of r.journey) { if (l.type !== 'ride') continue; boarded.add(grp(l.from)); if (boarded.has(grp(l.to))) { loop = true; break; } }
    if (loop) continue;
    const jo = journeyOut(r, day, o, d, acc, egr, profile, depT);
    // 4시간 넘게 뒤에 나서는 길(아침에 계산하면 그날 밤 차편이 나옴)은 뺌
    if (mode !== 'arrive' && jo.leave > t + 4 * 3600) continue;
    // 갈아타려고 3시간 넘게 기다리는 길은 뺌(밤 기록으로 만든 일반 버스 시각표는 아침과 낮 차편이 비어 저녁 차까지 기다리는 길이 나옴)
    if (Math.max(0, ...jo.waits.slice(1)) > 3 * 3600) continue;
    // '걷기 적게'는 가장 빠른 길보다 실제로 300m 넘게 덜 걸을 때만 보여 줌
    if (jo.lessWalk && outJ.length && jo.walkM > outJ[0].walkM - 300) continue;
    // 앞에 둔 길보다 도착, 걷기 거리, 환승 수가 모두 낫지 않고 하나라도 나쁜 길(파레토 열위)은 뺌('걷기 적게' 길은 빼지 않음).
    // 지하철만 쓰는 길은 지하철만 쓰는 길에만 밀려 빠짐. 앞 길이 막차(다음 차 없음)를 타는 길이면 놓쳤을 때를 위해 뒤 길을 남김
    const subOnly = (x) => x.modes.length === 1 && x.modes[0] === 'subway';
    const usesLast = (x) => x.legs.some((l) => l.type === 'ride' && l.next && l.next.length === 0);
    if (!jo.lessWalk && outJ.some((k) => k.arrive <= jo.arrive && k.walkM <= jo.walkM && k.transfers <= jo.transfers
      && (k.arrive < jo.arrive || k.walkM < jo.walkM || k.transfers < jo.transfers) && (subOnly(k) || !subOnly(jo)) && !usesLast(k))) continue;
    outJ.push(jo);
    if (outJ.length >= 4) break;
  }
  return { journeys: outJ, info, depT, T0: t, day, accN: acc.size, egrN: egr.size, snapO: A.snap.d, snapD: B.snap.d };
}

function plan(q) {
  const t0 = performance.now();
  const { o, d, profile } = q;
  const A = accessFrom(o, profile), B = accessFrom(d, profile);
  if (!A || !B) { lastPlan = null; return { error: !A ? '출발지 가까이(400m 안)에 도보 경로가 없어요. 지도에서 길 위를 찍어 주세요.' : '도착지 가까이(400m 안)에 도보 경로가 없어요.' }; }
  // 걷기만
  let walkOnly = null;
  const sd = Math.hypot((o.lon - d.lon) * 88000, (o.lat - d.lat) * 110540);
  if (sd < 4500) {
    const alts = walkAlternatives(o, B.snap.n, B.snap.d / SPEED, profile);
    if (alts.length && alts[0].sec <= WALK_ONLY_MAX) { alts.forEach((a) => a.geom.push([d.lon, d.lat])); walkOnly = { sec: alts[0].sec, m: alts[0].m, alts }; }
  }
  DAWN = q.dawn !== false;
  let r = planCore(q, A, B, walkOnly), dawnUsed = DAWN;
  r.usedPrev = false;
  // 04~06시: 앞 운행일(자정 넘어 다니는 N버스, 시각 +24시간)로도 계산해 더 나은 쪽을 씀
  if (q.alt) {
    DAWN = q.alt.dawn !== false;
    const p = planCore({ ...q, t: q.alt.t, day: q.alt.day }, A, B, walkOnly);
    const score = (x, shift) => {
      if (!x.journeys.length) return null;
      if (q.mode === 'arrive') return x.info.latest != null ? x.info.latest - shift : null;   // 늦게 나설수록 좋음
      return -(x.journeys[0].arrive - shift);                                                 // 일찍 닿을수록 좋음
    };
    const sb = score(r, 0), sp = score(p, 86400);
    if (sp != null && (sb == null || sp >= sb)) { r = p; r.usedPrev = true; dawnUsed = DAWN; }
  }
  DAWN = dawnUsed;   // 노선 보기, 택시, 따릉이 연계가 고른 결과와 같은 차편을 보게
  r.walkOnly = walkOnly;
  r.ms = Math.round(performance.now() - t0);
  lastPlan = { q, A, B, r, dawn: dawnUsed };
  return r;
}
// 추천 귀가 시각(js/recs.js가 기본 경로 결과 뒤에 따로 부름, data/features.json recs:false면 부르지 않음).
// 바로 앞 plan(출발 시각 기준, 아침 제외)의 출발과 도착 걷기로 오늘 밤 나서기 좋은 시각 2~3개:
//  ① 지하철 막차: 지하철만으로 닿는 가장 늦은 출발(info.lastSubway)
//  ② 그 뒤(없으면 지금부터) 05시까지 '딱 맞춰 나서는' 출발(같은 도착에 가장 늦게 나서는 시각)을 모아, 가장 짧게 걸리는 것보다
//     크게 늦지 않은 것(1.25배 + 10분 안) 가운데 이른 것부터 30분 넘게 떨어지게, 합쳐 3개. 지금 결과(머리글)와 같은 출발은 뺌
// 기본 경로 결과는 바꾸지 않음(lastPlan만 읽음).
function recsFor() {
  if (!lastPlan) return { error: 'noPlan' };
  const { q, A, B, r } = lastPlan;
  if (q.mode === 'arrive' || !r.info || r.info.morning) return { list: [] };
  DAWN = lastPlan.dawn;
  const day = r.day, t = r.T0, acc = A.acc, egr = B.acc, END = 29 * 3600;
  let n = 0;
  const E = (s, sub) => { n++; return earliest(day, s, acc, egr, sub); };
  const latestFor = (lo, arr, sub) => {
    let a = lo, b = arr;
    while (b - a > 60) { let m = Math.floor((a + b) / 2 / 60) * 60; if (m <= a || m >= b) m = Math.floor((a + b) / 2); if (E(m, sub) <= arr) a = m; else b = m; }
    return a;
  };
  const show = (leave, sub, kind) => {
    const rr = raptor(day, leave, acc, egr, sub);
    if (!rr.length) return null;
    const jo = journeyOut(rr[rr.length - 1], day, q.o, q.d, acc, egr, q.profile, leave);
    const rides = jo.legs.filter((l) => l.type === 'ride');
    if (!rides.length) return null;
    return { kind, leave: jo.leave, arrive: jo.arrive, legs: rides.slice(0, 3).map((l) => ({ line: l.line, name: l.name, mode: l.mode })), modes: jo.modes };
  };
  const out = [];
  const ls = r.info.lastSubway, hero = r.journeys[0] ? r.journeys[0].leave : null;
  const nearHero = (v, m) => hero != null && Math.abs(v - hero) < m * 60;
  if (ls != null && ls >= t) { const x = show(ls, true, 'sub'); if (x && !nearHero(x.leave, 3)) out.push(x); }
  const cand = [];
  let s = ls != null && ls >= t ? ls + 60 : t;
  while (s < END && cand.length < 14 && n < 140) {
    const arr = E(s, false);
    if (arr >= INF) break;
    const lv = latestFor(s, arr, false);
    cand.push({ leave: lv, arrive: arr });
    s = lv + 60;
  }
  const want = 3 - out.length, pick = [];
  const minDur = Math.min(...cand.map((c) => c.arrive - c.leave));
  const ok = (c) => !nearHero(c.leave, 5) && !out.some((p) => Math.abs(p.leave - c.leave) < 10 * 60);
  for (const c of cand) {                                         // 이른 것부터(cand는 출발 순)
    if (pick.length >= want) break;
    if (!ok(c) || c.arrive - c.leave > minDur * 1.25 + 600) continue;
    if (pick.some((p) => Math.abs(p.leave - c.leave) < 30 * 60)) continue;
    pick.push(c);
  }
  for (const c of cand) { if (pick.length + out.length >= 2) break; if (ok(c) && !pick.includes(c)) pick.push(c); }   // 2개가 안 되면 채움
  for (const c of pick.sort((a, b) => a.leave - b.leave)) { const x = show(c.leave, false, 'night'); if (x) out.push(x); }
  return { list: out.sort((a, b) => a.leave - b.leave), runs: n };
}
// 택시와 따릉이 연계는 기본 경로 결과를 먼저 보낸 뒤 따로 계산('extra' 메시지, 체크했을 때만 js/multimodal.js를 읽음).
// 바로 앞 plan의 출발과 도착 걷기, 기본 경로 결과를 그대로 씀. 기본 경로 결과는 바꾸지 않음.
let lastPlan = null;
function extraFor(q2) {
  if (!lastPlan) return { error: 'noPlan' };
  if (typeof planExtra !== 'function') return { error: 'notLoaded' };
  const { q, A, B, r } = lastPlan;
  DAWN = lastPlan.dawn;
  try { return planExtra({ ...q, ...q2 }, A, B, r); } catch (e) { return { error: String(e && e.stack || e) }; }
}

onmessage = async (ev) => {
  const m = ev.data;
  try {
    if (m.type === 'load') postMessage({ id: m.id, ok: true, res: await load() });
    else if (m.type === 'plan') postMessage({ id: m.id, ok: true, res: plan(m.q) });
    else if (m.type === 'extra') postMessage({ id: m.id, ok: true, res: extraFor(m.q) });
    else if (m.type === 'line') postMessage({ id: m.id, ok: true, res: lineInfo(m.q) });
    else if (m.type === 'recs') postMessage({ id: m.id, ok: true, res: recsFor() });
    else if (m.type === 'loadV7') {     // 택시와 따릉이 자료(처음 체크할 때 한 번)
      if (typeof loadV7 !== 'function') importScripts('taxi_fare.js', 'multimodal.js');
      postMessage({ id: m.id, ok: true, res: await loadV7() });
    }
  } catch (e) {
    postMessage({ id: m.id, ok: false, err: String(e && e.stack || e) });
  }
};
