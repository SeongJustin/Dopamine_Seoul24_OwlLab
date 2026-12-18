# -*- coding: utf-8 -*-
"""특별한 밤 고르기(nn_demand.py의 DL_NIGHT_W 가중 학습) 및 노선-밤 배율 지표

특별한 밤(패널의 날씨 W 및 WD와 달력 CAL로만 정함, 원래 단위):
  snow   눈: 그 밤(21~05시) 적설 최대 ≥ 1cm 또는 그날 낮 적설 ≥ 1cm
  rain   큰비: 그 밤 강수 합 ≥ 10mm 또는 그날 강수 ≥ 30mm
  yearend 연말: 12/20~12/31 밤(크리스마스이브 및 마지막 밤 포함)
  holiday 명절 앞: 설 및 추석 표시 밤, 또는 다음 날부터 3일 넘게 쉬는 밤
  event  큰 행사: events_v1.npz가 있으면 그 밤 행사 변수 합이 상위 5%인 밤
배율 지표(노선-밤 단위, 버스가 다닌 칸만: 정답이 있는 칸):
  평소 = 같은 유형 8밤 평균(예측용은 7일 전까지만 쓰는 F.st8_raw), 실제 배율 = 실제 합 / 평소 합, 예보 배율 = 예측 합 / 평소 합
  상관, 상위 10% 적중(예보 배율 상위 10% 가운데 실제 배율 > 1.10 비율, 무작위로 고르면 전체에서 > 1.10 비율),
  놓치지 않은 비율(실제 > 1.10 가운데 예보 배율 ≥ 1.05), 노선별 하룻밤 합 오차(평균 |예측−실제|/실제, 승객 가중 Σ|예측−실제|/Σ실제)
"""
import numpy as np

KINDS = ('snow', 'rain', 'yearend', 'holiday', 'event')


def special_nights(P, ev=None):
    """{종류: bool[ND]}를 돌려줌. P는 dl_data.Panel, ev는 events_v1의 EV [ND,V,E] (없으면 event는 모두 False)"""
    wn = P.meta['w_names']; dn = P.meta['wd_names']; cn = P.meta['cal_names']
    W, WD, CAL = P.W, P.WD, P.CAL
    with np.errstate(all='ignore'):
        snow_n = np.nanmax(W[:, :, wn.index('dsnw')], 1)
        rain_n = np.nansum(W[:, :, wn.index('rn')], 1)
    snow = (np.nan_to_num(snow_n) >= 1) | (np.nan_to_num(WD[:, dn.index('snow_day')]) >= 1)
    rain = (rain_n >= 10) | (np.nan_to_num(WD[:, dn.index('rn_day')]) >= 30)
    md = P.night_int % 10000
    yearend = (md >= 1220) & (md <= 1231)
    holiday = (CAL[:, cn.index('seol')] > 0) | (CAL[:, cn.index('chuseok')] > 0) | \
              ((CAL[:, cn.index('next_off')] > 0) & (CAL[:, cn.index('off_len')] >= 3))
    event = np.zeros(P.ND, bool)
    if ev is not None:
        tot = np.nan_to_num(ev).sum((1, 2))
        ok = P.ok & (tot > 0)
        if ok.any():
            event = tot >= np.quantile(tot[ok], 0.95)
    return {'snow': snow, 'rain': rain, 'yearend': yearend, 'holiday': holiday, 'event': event}


def route_night(P, Y, mu, base, nights):
    """노선-밤 합 표: 실제, 예측, 평소(정답, 예측 및 평소가 모두 있는 칸만). 돌려줌 dict(arrays [len(nights), R])"""
    R = int(P.node_route.max()) + 1
    A = np.full((len(nights), R), np.nan); Pp = A.copy(); B = A.copy()
    for i, n in enumerate(nights):
        M = np.isfinite(Y[n]) & np.isfinite(mu[n]) & np.isfinite(base[n])
        for r in range(R):
            m = M & (P.node_route == r)[:, None]
            if m.sum() >= 20:
                A[i, r] = Y[n][m].sum(); Pp[i, r] = mu[n][m].sum(); B[i, r] = base[n][m].sum()
    return {'actual': A, 'pred': Pp, 'base': B}


def ratio_metrics(t, sel=None):
    """t: route_night 결과. sel: bool[len(nights)] 고를 밤. 지표 dict"""
    A, Pp, B = t['actual'], t['pred'], t['base']
    if sel is not None:
        A, Pp, B = A[sel], Pp[sel], B[sel]
    m = np.isfinite(A) & np.isfinite(Pp) & np.isfinite(B) & (A > 0) & (B > 0)
    if m.sum() < 5:
        return {'노선-밤 수': int(m.sum())}
    a, p, b = A[m], Pp[m], B[m]
    ra, rp = a / b, p / b
    out = {'노선-밤 수': int(m.sum()), '실제 배율 평균': float(ra.mean())}
    out['배율 상관'] = float(np.corrcoef(ra, rp)[0, 1]) if ra.std() > 0 and rp.std() > 0 else None
    k = max(1, int(round(0.1 * len(rp))))
    top = np.argsort(-rp)[:k]
    hit = float((ra[top] > 1.10).mean()); rnd = float((ra > 1.10).mean())
    out.update({'상위10% 적중': hit, '무작위 적중': rnd, '적중 배수': (hit / rnd) if rnd > 0 else None})
    big = ra > 1.10
    out['놓치지 않은 몫(실제>1.10 중 예보≥1.05)'] = float((rp[big] >= 1.05).mean()) if big.any() else None
    out['노선-밤 합 오차% AI'] = float(100 * np.mean(np.abs(p - a) / a))
    out['노선-밤 합 오차% 8밤평균'] = float(100 * np.mean(np.abs(b - a) / a))
    out['승객가중 오차% AI'] = float(100 * np.abs(p - a).sum() / a.sum())
    out['승객가중 오차% 8밤평균'] = float(100 * np.abs(b - a).sum() / a.sum())
    return out


def night_weights(P, factor, ev=None):
    """특별한 밤(KINDS 중 하나라도)은 factor, 나머지 1: 가중 학습용"""
    sp = special_nights(P, ev)
    any_ = np.zeros(P.ND, bool)
    for v in sp.values():
        any_ |= v
    return np.where(any_, float(factor), 1.0).astype(np.float32), any_
