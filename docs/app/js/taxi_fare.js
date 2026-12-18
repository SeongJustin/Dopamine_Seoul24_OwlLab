/* 서울 중형택시 요금 추정: 막차계산기 택시 연계
 *
 * 요금표: 서울시 고시, 2023.2.1 04시 시행(서울시 물가정보 '택시', 서울시 교통 '서울 택시요금' 확인)
 *   주간 04~22시      기본 4,800원(1.6km까지), 거리 131m당 100원, 시간 30초당 100원
 *   22~23시, 02~04시 기본 5,800원, 단위 120원 (심야 할증 20%)
 *   23~02시          기본 6,700원, 단위 140원 (심야 할증 40%)
 *   시속 15.72km 미만으로 달리는 동안은 시간 단위와 거리 단위를 함께 셈(시간과 거리 동시병산).
 *   최종 요금은 십원 단위에서 반올림(100원 단위).
 * 가정(옵션으로 바꿀 수 있음):
 *   - 기본요금은 탄 시각의 시간대, 단위요금은 그 단위가 다 찬 시각의 시간대로 셈.
 *   - timeInBase(기본 true): 기본거리(1.6km) 안에서도 느리게 달린 시간은 시간 단위로 더함. false면 기본거리를 지난 뒤의 느린 시간만 셈.
 *   - 호출료, 통행료, 시계외 할증은 넣지 않음(서울 밖으로 나가는 경로는 부르는 쪽에서 '추정 못 함'으로 처리).
 *   - opt.noTime: 시간 단위를 세지 않음: 요금 범위의 '아래 값'(거리 단위만).
 *   - opt.unitAtStart: 단위를 다 찬 때가 아니라 시작할 때 붙임(1.6km를 넘자마자 +1): '높게 잡은 값'용.
 *
 * 쓰는 법: TaxiFare.fare(boardSec, pieces, opt)
 *   boardSec: 탄 시각, 그날 0시부터 초(자정을 넘으면 86400 이상이어도 됨)
 *   pieces  : [{len: 미터, dur: 초}, ...] 달린 순서대로. 멈춘 시간은 {len: 0, dur: 초}
 *   반환    : {fare, raw, base, distUnits, timeUnits, lenM, durS}
 * Web Worker에서는 importScripts('taxi_fare.js'), node에서는 require.
 */
(function (root) {
  'use strict';
  const BASE_M = 1600, DIST_M = 131, TIME_S = 30;
  const SLOW_MPS = 15.72 / 3.6;
  const BANDS = {
    day: { base: 4800, unit: 100 },
    n20: { base: 5800, unit: 120 },
    n40: { base: 6700, unit: 140 },
  };
  const H = 3600, DAYS = 86400;

  function bandAt(t) {
    const s = ((t % DAYS) + DAYS) % DAYS;
    if (s >= 23 * H || s < 2 * H) return BANDS.n40;
    if (s >= 22 * H || s < 4 * H) return BANDS.n20;
    return BANDS.day;
  }

  // t0 ~ t1 사이 시간대 경계(02, 04, 22, 23시)를 오름차순으로
  function boundaries(t0, t1) {
    const out = [];
    const marks = [2 * H, 4 * H, 22 * H, 23 * H];
    for (let d = Math.floor(t0 / DAYS) * DAYS; d <= t1; d += DAYS) {
      for (const m of marks) { const b = d + m; if (b > t0 && b < t1) out.push(b); }
    }
    return out;
  }

  function fare(boardSec, pieces, opt) {
    opt = opt || {};
    const timeInBase = opt.timeInBase !== false;
    const noTime = !!opt.noTime, atStart = !!opt.unitAtStart;
    const U = atStart ? (d) => (d > BASE_M ? Math.ceil((d - BASE_M) / DIST_M - 1e-9) : 0)
                      : (d) => Math.max(0, Math.floor((d - BASE_M) / DIST_M + 1e-9));
    const TU = atStart ? (x) => (x > 0 ? Math.ceil(x / TIME_S - 1e-9) : 0) : (x) => Math.floor(x / TIME_S + 1e-9);
    const base = bandAt(boardSec).base;
    let t = boardSec, dist = 0, slow = 0;          // 탄 뒤 쌓인 거리, 느린 시간
    let dUnits = 0, tUnits = 0, won = base;
    let lenM = 0, durS = 0;
    for (const p of pieces) {
      const L = Math.max(0, +p.len || 0), T = Math.max(0, +p.dur || 0);
      if (T <= 0 && L <= 0) continue;
      lenM += L; durS += T;
      const v = T > 0 ? L / T : Infinity;
      const isSlow = !noTime && v < SLOW_MPS;
      // 조각을 시간대 경계에서 나눔(속도는 조각 안에서 같다고 봄)
      const cuts = T > 0 ? [t, ...boundaries(t, t + T), t + T] : [t, t];
      for (let k = 0; k + 1 < cuts.length; k++) {
        const a = cuts[k], b = cuts[k + 1];
        const frac = T > 0 ? (b - a) / T : 1;
        const unit = bandAt(T > 0 ? (a + b) / 2 : a).unit;
        // 거리 단위: 1.6km 뒤 131m마다
        const d0 = dist, d1 = dist + L * frac;
        const du = U(d1) - U(d0);
        dUnits += du; won += du * unit;
        // 시간 단위: 느리게 달린(또는 선) 시간 30초마다
        if (isSlow) {
          let span = b - a;
          if (!timeInBase && d0 < BASE_M) {
            // 기본거리를 지나는 시점 이후의 시간만
            if (d1 <= BASE_M) span = 0;
            else span = (b - a) * (d1 - BASE_M) / (d1 - d0);
          }
          const s0 = slow, s1 = slow + span;
          const tu = TU(s1) - TU(s0);
          tUnits += tu; won += tu * unit;
          slow = s1;
        }
        dist = d1;
      }
      t += T;
    }
    const fareWon = Math.round(won / 100) * 100;   // 십원 단위에서 반올림
    return { fare: fareWon, raw: won, base, distUnits: dUnits, timeUnits: tUnits, lenM, durS };
  }

  const API = { fare, bandAt, BANDS, BASE_M, DIST_M, TIME_S, SLOW_KMH: 15.72 };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.TaxiFare = API;
})(typeof self !== 'undefined' ? self : this);
