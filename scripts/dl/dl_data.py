# -*- coding: utf-8 -*-
"""딥러닝 공용: 밤 패널 읽기, 나누기(학습, 검증 및 시험), 과거값 및 변수 만들기, 평가 지표

판(version)
  'expl'(설명용): 그 밤에 함께 관측되는 값(같은 정류소 다른 노선 승차, 그 밤 운행 및 날씨)과 전날까지의 과거값을 씀
  'pred'(예측용): 7일 전까지 알 수 있는 값만(과거값은 7일 전부터, 운행은 지난 같은 유형 밤의 계획값, 날씨는 예보 대용 실측)
나누기: 학습 ~2026-08-31, 검증 2026-09-01~10-31 및 시험 2026-11-01~ (표본 밖)
환경 변수로 패널 폴더, 학습 시작, 고정 변수 파일 및 행사 변수를 고름(안 주면 아래 기본값)
  DL_PAN     패널 폴더 이름(기본 '패널', 긴 기간 패널은 '패널_v3'): build_* 도 이 폴더에 씀
  DL_WARM    과거값이 찰 때까지 학습에서 뺄 날(기본 20231201, 패널_v3는 20220201)
  DL_STATIC  고정 변수 파일(기본 static_nodes.parquet, 패널_v3는 static_nodes_v2.parquet). DL_PAN 폴더에 없으면 '패널' 폴더에서 찾음
  행사 변수: DL_PAN 폴더에 events_v1.npz가 있고 DL_EVENTS=1이면 'event' 묶음(밤, 노드별 근처 문화행사 및 경기 수)을 더함
  DL_TRAIN_END, DL_VALID_END 및 DL_TEST_END(YYYYMMDD): 학습, 검증 및 시험 끝 날(롤링 검증용, 안 주면 위 나누기)
"""
import json, os, warnings
import numpy as np, pandas as pd
warnings.filterwarnings('ignore', category=RuntimeWarning)

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PAN0 = os.path.join(BASE, '02_가공데이터', '딥러닝', '패널')
PAN = os.path.join(BASE, '02_가공데이터', '딥러닝', os.environ.get('DL_PAN', '패널'))
RES = os.path.join(BASE, '04_실행파일_메모', '결과메모', '딥러닝')   # 지표 및 기록을 쓰는 폴더
TRAIN_END = int(os.environ.get('DL_TRAIN_END', '20260831'))   # 붐빔 예보 롤링 검증: 환경 변수로 나누는 날을 바꿈(기본은 그대로)
VALID_END = int(os.environ.get('DL_VALID_END', '20261031'))
TEST_END = int(os.environ.get('DL_TEST_END', '99999999'))      # 이 날 뒤 밤은 쓰지 않음(-1): 시험 달 하나만 재려고
WARM = int(os.environ.get('DL_WARM', '20231201'))          # 과거값이 찰 때까지(28일) 학습에서 뺌
STATIC_FILE = os.environ.get('DL_STATIC', 'static_nodes.parquet')
USE_EVENTS = os.environ.get('DL_EVENTS', '0') == '1'
HN = [23, 0, 1, 2, 3, 4, 5]
STATIC_DROP = ['route', 'ri', 'seq', 'stop', 'x', 'y', 'dong', 'adm_cd', 'adm_nm', 'key']


def log1p(a):
    return np.log1p(np.clip(np.nan_to_num(a, nan=0.0), 0, None))


class Panel:
    def __init__(self, name='panel_v1'):
        z = np.load(os.path.join(PAN, f'{name}.npz'))
        for k in z.files:
            setattr(self, k, z[k])
        self.meta = json.load(open(os.path.join(PAN, f'{name}_meta.json'), encoding='utf-8'))
        self.ND, self.V, self.H = self.Y.shape
        self.S = self.OTHB.shape[1]
        sp = os.path.join(PAN, STATIC_FILE)
        st = pd.read_parquet(sp if os.path.exists(sp) else os.path.join(PAN0, STATIC_FILE))
        assert len(st) == self.V, (len(st), self.V)
        assert (st['seq'].to_numpy() == self.node_seq).all(), '노드 순서가 패널과 다름'
        num = st.drop(columns=[c for c in STATIC_DROP if c in st.columns])
        num = num.apply(pd.to_numeric, errors='coerce')
        self.static_names = list(num.columns)
        X = num.to_numpy(np.float32)
        miss = np.isnan(X)
        # 개수 및 매출 같은 치우친 값은 log1p, 그다음 표준화. 빈 값은 0(+빈 값 표시 열)
        skew = [i for i, c in enumerate(self.static_names) if not c.startswith(('pos', 'dirB', 'median_lane', 'n_first', 'n_last',
                                                                                 'subway_last', 'regular_last'))]
        X[:, skew] = np.log1p(np.clip(X[:, skew], 0, None))
        mu = np.nanmean(X, 0); sd = np.nanstd(X, 0) + 1e-6
        X = np.where(miss, 0.0, (X - mu) / sd).astype(np.float32)
        mcols = [i for i in range(X.shape[1]) if miss[:, i].any()]
        self.static = np.concatenate([X, miss[:, mcols].astype(np.float32)], 1)
        self.static_names += [f'{self.static_names[i]}_na' for i in mcols]
        self.night_int = self.nights.astype(np.int64)
        self.split = np.where(self.night_int <= TRAIN_END, 0, np.where(self.night_int <= VALID_END, 1, 2))
        self.split[self.night_int < WARM] = -1
        self.split[self.night_int > TEST_END] = -1
        self.Ym = np.where(self.ok[:, None, None], self.Y, np.nan).astype(np.float32)
        self.month = (self.night_int // 100).astype(np.int64)

    # ---- 같은 유형 밤 과거 평균 (n에서 gap일 이상 앞, K밤)
    def same_type_mean(self, A, K, gap):
        out = np.full_like(A, np.nan)
        for t in (0, 1):
            idx = np.where(self.ok & (self.ntype == t))[0]
            for n in np.where(self.ntype == t)[0]:
                p = np.searchsorted(idx, n - gap, side='right')
                sel = idx[max(0, p - K):p]
                if len(sel):
                    with np.errstate(all='ignore'):
                        out[n] = np.nanmean(A[sel], 0)
        return out

    def last_year_mean(self, A, half=7):
        out = np.full_like(A, np.nan)
        for n in range(self.ND):
            lo, hi = n - 364 - half, n - 364 + half
            if lo < 0:
                continue
            sel = np.arange(lo, hi + 1)
            sel = sel[self.ok[sel] & (self.ntype[sel] == self.ntype[n])]
            if len(sel):
                with np.errstate(all='ignore'):
                    out[n] = np.nanmean(A[sel], 0)
        return out

    def lag(self, A, k):
        out = np.full_like(A, np.nan)
        out[k:] = A[:-k]
        return out

    # ---- 지금 방법(기준): 앞선 3개월 같은 유형 밤 평균
    def current_method(self):
        out = np.full_like(self.Ym, np.nan)
        months = sorted(set(self.month.tolist()))
        for m in months:
            y, mm = divmod(m, 100)
            prev = []
            for d in (1, 2, 3):
                q = mm - d; yy = y
                while q <= 0:
                    q += 12; yy -= 1
                prev.append(yy * 100 + q)
            for t in (0, 1):
                tgt = np.where((self.month == m) & (self.ntype == t))[0]
                src = np.where(np.isin(self.month, prev) & self.ok & (self.ntype == t))[0]
                if len(tgt) and len(src):
                    with np.errstate(all='ignore'):
                        out[tgt] = np.nanmean(self.Ym[src], 0)
        return out


class FeatureSet:
    """변수 묶음을 작은 배열로 들고 있다가, 필요한 (밤, 노드, 시간) 칸만 꺼내 표로 만든다(GBDT) / 밤 단위로 넘긴다(신경망)"""
    GROUPS = ['lags', 'supply', 'other', 'weather', 'calendar', 'static']

    def __init__(self, P, version, extra=None):
        self.P, self.version = P, version
        self.GROUPS = list(FeatureSet.GROUPS)
        gap = 1 if version == 'expl' else 7
        self.gap = gap
        Ym = P.Ym
        okm = P.ok[:, None, None]
        ks = (1, 7, 14, 21, 28) if gap == 1 else (7, 14, 21, 28)
        lags = [P.lag(Ym, k) for k in ks]
        st4 = P.same_type_mean(Ym, 4, gap); st8 = P.same_type_mean(Ym, 8, gap)
        ly = P.last_year_mean(Ym)
        nt = np.where(okm, np.nansum(Ym, 2, keepdims=True), np.nan)
        nt8 = np.broadcast_to(P.same_type_mean(nt, 8, gap), Ym.shape)
        rt = np.zeros_like(Ym)
        for ri in range(int(P.node_route.max()) + 1):
            m = P.node_route == ri
            srt = np.where(okm, np.nansum(Ym[:, m], 1, keepdims=True), np.nan)
            rt[:, m] = P.same_type_mean(srt, 8, gap)
        self.L = np.stack([*(log1p(a) for a in lags), log1p(st4), log1p(st8), log1p(ly), log1p(nt8), log1p(rt),
                           *(np.isnan(a).astype(np.float32) for a in (lags[0], st8, ly))], -1).astype(np.float32)
        self.L_names = [f'lag{k}' for k in ks] + ['st4', 'st8', 'lastyear', 'node_night8', 'route_hour8', 'lag_na', 'st8_na', 'ly_na']
        self.st8_raw = st8                       # 신경망 및 비교용(원래 단위)
        runs = P.RUNS if version == 'expl' else P.same_type_mean(np.where(okm, P.RUNS, np.nan), 4, gap)
        self.R = np.stack([log1p(runs), np.isnan(runs).astype(np.float32)], -1).astype(np.float32)
        if version == 'expl':
            ob, orr, db = P.OTHB, P.OTHR, P.DAYB
        else:
            ob = P.same_type_mean(np.where(okm, P.OTHB, np.nan), 4, gap)
            orr = P.same_type_mean(np.where(okm, P.OTHR, np.nan), 4, gap)
            db = P.same_type_mean(np.where(P.ok[:, None], P.DAYB, np.nan)[..., None], 4, gap)[..., 0]
        self.O = np.concatenate([log1p(ob), log1p(orr), log1p(db)[..., None]], -1).astype(np.float32)   # [ND,S,25]
        self.O_names = [f'othb{h}' for h in P.meta['hours_other']] + [f'othr{h}' for h in P.meta['hours_other']] + ['dayb']
        hw = P.meta['hours_weather']
        self.wi = np.array([hw.index(h) for h in HN]); self.wp = np.maximum(self.wi - 1, 0)
        self.W_names = [f'w_{n}' for n in P.meta['w_names']] + [f'wprev_{n}' for n in P.meta['w_names']] + P.meta['wd_names']
        self.names = {'lags': self.L_names, 'supply': ['runs', 'runs_na'], 'other': self.O_names, 'weather': self.W_names,
                      'calendar': P.meta['cal_names'], 'static': ['hour_idx', 'route_idx'] + P.static_names}
        if extra:                                   # 추가 변수: KT 생활인구 및 지하철(extra_v2.npz)
            z = np.load(os.path.join(PAN, f'extra_{extra}.npz'))
            KT = z['KT']                            # [ND,V,9,2] (log 인구, 서울 밖 몫)
            if version != 'expl':
                KT = P.same_type_mean(np.where(P.ok[:, None, None, None], KT, np.nan), 4, gap)
            ki = np.array([hw.index(h) for h in HN]); kp = np.maximum(ki - 1, 0)
            kt = np.stack([KT[:, :, ki, 0], KT[:, :, kp, 0], KT[:, :, ki, 1]], -1)       # [ND,V,7,3]
            self.K = np.concatenate([np.nan_to_num(kt), np.isnan(kt[..., :1]).astype(np.float32)], -1).astype(np.float32)
            SB = z['SUB'] if version == 'expl' else z['SUBP']
            self.SB = np.concatenate([np.nan_to_num(SB), np.isnan(SB[..., :1]).astype(np.float32)], -1).astype(np.float32)   # [ND,V,9]
            self.GROUPS += ['kt', 'subway']
            self.names['kt'] = ['kt_pop', 'kt_pop_prev', 'kt_out_share', 'kt_na']
            self.names['subway'] = [f'sub_{c}' for c in ('on22', 'on23', 'on0', 'on1', 'off22', 'off23', 'off0', 'off1')] + ['sub_na']
            rp = os.path.join(PAN, 'road_v1.npz')
            if os.path.exists(rp):                  # 도로 링크 속도로 본 구간 도로 시간(분)
                zr = np.load(rp)
                RD = zr['ROAD']
                if version != 'expl':
                    RD = P.same_type_mean(np.where(P.ok[:, None, None], RD, np.nan), 4, gap)
                rd = np.stack([np.log1p(RD[:, :, ki]), np.log1p(RD[:, :, kp])], -1)          # [ND,V,7,2]
                cov = np.broadcast_to(zr['cover'][None, :, None, None], rd.shape[:3] + (1,))
                self.RD = np.concatenate([np.nan_to_num(rd), np.isnan(rd[..., :1]).astype(np.float32), cov], -1).astype(np.float32)
                self.GROUPS += ['road']
                self.names['road'] = ['road_t', 'road_t_prev', 'road_na', 'road_cover']
        ep = os.path.join(PAN, 'events_v1.npz')
        if USE_EVENTS and os.path.exists(ep):       # 행사 변수: 밤, 노드별 근처 문화행사 및 경기(예정이라 예측용에도 그 밤 값을 씀)
            ze = np.load(ep, allow_pickle=True)
            assert ze['EV'].shape[:2] == (P.ND, P.V), ('events_v1 모양이 패널과 다름', ze['EV'].shape, P.ND, P.V)
            assert np.array_equal(ze['nights'].astype(np.int64), P.night_int), 'events_v1과 패널의 밤이 다름'
            self.EV = np.nan_to_num(ze['EV']).astype(np.float32)          # [ND,V,E]
            self.GROUPS += ['event']
            self.names['event'] = [str(x) for x in ze['names']]

    def rows(self, n, v, h, groups=None):
        P = self.P
        groups = groups or self.GROUPS
        parts = []
        for g in groups:
            if g == 'lags':
                parts.append(self.L[n, v, h])
            elif g == 'supply':
                parts.append(self.R[n, v, h])
            elif g == 'other':
                parts.append(self.O[n, P.node_stop[v]])
            elif g == 'weather':
                parts.append(np.concatenate([P.W[n, self.wi[h]], P.W[n, self.wp[h]], P.WD[n]], -1))
            elif g == 'calendar':
                parts.append(P.CAL[n])
            elif g == 'kt':
                parts.append(self.K[n, v, h])
            elif g == 'subway':
                parts.append(self.SB[n, v])
            elif g == 'road':
                parts.append(self.RD[n, v, h])
            elif g == 'event':
                parts.append(self.EV[n, v])
            elif g == 'static':
                parts.append(np.concatenate([h[:, None].astype(np.float32), P.node_route[v][:, None].astype(np.float32),
                                             P.static[v]], -1))
        return np.concatenate(parts, -1).astype(np.float32)

    def feature_names(self, groups=None):
        return [f'{g}:{c}' for g in (groups or self.GROUPS) for c in self.names[g]]


def metrics(y, mu, mask, alpha=None):
    """칸 단위 지표 + 노선-밤 합 및 망-시간 합 오차율"""
    y = np.where(mask, y, 0.0); mu = np.where(mask, mu, 0.0)
    n = mask.sum()
    mae = np.abs(y - mu).sum() / n
    rmse = np.sqrt(((y - mu) ** 2).sum() / n)
    eps = 1e-6
    dev = 2 * (np.where(y > 0, y * np.log((y + eps) / (mu + eps)), 0) - (y - mu))
    out = {'cells': int(n), 'MAE': float(mae), 'RMSE': float(rmse), 'PoissonDev': float(dev.sum() / n),
           'total_bias%': float(100 * (mu.sum() - y.sum()) / max(y.sum(), 1))}
    return out


def agg_errors(P, y, mu, mask, nights_idx):
    """노선-밤 합의 평균 절대 오차율(%)과 망-밤-시간 합 오차율(%)"""
    r_err, h_err = [], []
    for n in nights_idx:
        mk = mask[n]
        if not mk.any():
            continue
        for ri in range(int(P.node_route.max()) + 1):
            m = (P.node_route == ri)[:, None] & mk
            t = y[n][m].sum()
            if t > 20:
                r_err.append(abs(mu[n][m].sum() - t) / t)
        for h in range(P.H):
            t = y[n][:, h][mk[:, h]].sum()
            if t > 50:
                h_err.append(abs(mu[n][:, h][mk[:, h]].sum() - t) / t)
    return {'route_night_MAPE%': float(100 * np.mean(r_err)) if r_err else None,
            'net_hour_MAPE%': float(100 * np.mean(h_err)) if h_err else None}
