# -*- coding: utf-8 -*-
"""딥러닝 기준 모형: 지금 방법, 최근 같은 유형 평균 및 그레이디언트 부스팅(XGBoost, GPU, 포아송)

신경망이 '지금 방법'과 GBDT를 표본 밖(11월)에서 이길 때만 바꾼다. 이 스크립트가 그 기준을 만든다.
  기준0 지금 방법: 앞선 3개월 같은 유형 밤의 (노드, 시간) 평균  ← 지금 평가기가 쓰는 수요와 같은 셈
  기준1 최근 같은 유형 8밤 평균(설명용은 전날까지, 예측용은 7일 전까지)
  기준2 XGBoost: 변수 6묶음(과거값, 공급, 다른 노선, 날씨, 달력 및 고정), 포아송 손실, GPU
사용: python base_gbdt.py --version expl|pred [--sample 0.35] [--ablate] [--smoke]
출력: 결과메모/딥러닝/gbdt_<판>_지표.json 및 .txt, 02_가공데이터/딥러닝/예측/gbdt_<판>.npz(검증 및 시험 밤 예측)
"""
import json, os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dl_data import Panel, FeatureSet, metrics, agg_errors, RES, BASE

PRED = os.path.join(BASE, '02_가공데이터', '딥러닝', '예측')


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def arg(name, default=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def cells(P, split, rng=None, frac=1.0):
    M = np.isfinite(P.Ym) & (P.split[:, None, None] == split)
    n, v, h = np.nonzero(M)
    if frac < 1.0:
        k = rng.random(len(n)) < frac
        n, v, h = n[k], v[k], h[k]
    return n, v, h


def build_X(F, n, v, h, groups, chunk=400_000):
    parts = [F.rows(n[i:i + chunk], v[i:i + chunk], h[i:i + chunk], groups) for i in range(0, len(n), chunk)]
    return np.concatenate(parts, 0)


def fit_predict(F, P, groups, frac, smoke, seed=0, device='cuda'):
    import xgboost as xgb
    rng = np.random.default_rng(seed)
    n, v, h = cells(P, 0, rng, frac)
    X = build_X(F, n, v, h, groups); y = P.Ym[n, v, h]
    nv, vv, hv = cells(P, 1, rng, 0.5)
    Xv = build_X(F, nv, vv, hv, groups); yv = P.Ym[nv, vv, hv]
    log(f'  학습 {len(y):,}칸 × 변수 {X.shape[1]}, 조기 멈춤용 검증 {len(yv):,}칸')
    dtr = xgb.QuantileDMatrix(X, y, max_bin=256)
    dva = xgb.QuantileDMatrix(Xv, yv, ref=dtr)
    params = {'objective': 'count:poisson', 'tree_method': 'hist', 'device': device, 'max_depth': 10, 'eta': 0.05,
              'subsample': 0.8, 'colsample_bytree': 0.8, 'min_child_weight': 5, 'lambda': 1.0, 'max_bin': 256,
              'eval_metric': 'poisson-nloglik', 'seed': seed, 'max_delta_step': 0.7}
    t0 = time.time()
    bst = xgb.train(params, dtr, num_boost_round=60 if smoke else 4000, evals=[(dva, 'valid')],
                    early_stopping_rounds=20 if smoke else 150, verbose_eval=200)
    log(f'  학습 끝: 나무 {bst.best_iteration + 1}개, {time.time() - t0:.0f}초')
    del X, dtr
    mu = np.full(P.Ym.shape, np.nan, np.float32)
    for sp in (1, 2):
        M = np.isfinite(P.Ym) & (P.split[:, None, None] == sp)
        # 예측은 그 밤 노드-시간이 다녔던 칸(정답이 있는 칸)만
        n2, v2, h2 = np.nonzero(M)
        for i in range(0, len(n2), 500_000):
            Xp = F.rows(n2[i:i + 500_000], v2[i:i + 500_000], h2[i:i + 500_000], groups)
            mu[n2[i:i + 500_000], v2[i:i + 500_000], h2[i:i + 500_000]] = bst.predict(
                xgb.DMatrix(Xp), iteration_range=(0, bst.best_iteration + 1))
    imp = bst.get_score(importance_type='gain')
    names = F.feature_names(groups)
    imp = sorted(((names[int(k[1:])], float(vv)) for k, vv in imp.items()), key=lambda t: -t[1])
    return mu, imp, bst.best_iteration + 1


def evaluate(P, mu, tag):
    out = {}
    for sp, nm in ((1, '검증 9~10월'), (2, '시험 11월')):
        M = np.isfinite(P.Ym) & (P.split[:, None, None] == sp) & np.isfinite(mu)
        r = metrics(np.nan_to_num(P.Ym), np.nan_to_num(mu), M)
        r.update(agg_errors(P, np.nan_to_num(P.Ym), np.nan_to_num(mu), M, np.where(P.split == sp)[0]))
        out[nm] = r
    return out


def main():
    version = arg('--version', 'expl')
    frac = arg('--sample', 0.35, float)
    smoke = '--smoke' in sys.argv
    os.makedirs(PRED, exist_ok=True); os.makedirs(RES, exist_ok=True)
    log(f'=== 기준 모형, 판 {version}, 표본 {frac} {"(시험 실행)" if smoke else ""} ===')
    P = Panel()
    if smoke:
        frac = min(frac, 0.03)
    extra = arg('--extra', None)
    F = FeatureSet(P, version, extra)
    log(f'패널: 밤 {P.ND}, 노드 {P.V}, 쓸 밤 {int(P.ok.sum())} (학습 {int(((P.split == 0) & P.ok).sum())}, '
        f'검증 {int(((P.split == 1) & P.ok).sum())}, 시험 {int(((P.split == 2) & P.ok).sum())})')
    res = {'version': version, 'made': time.strftime('%Y-%m-%d %H:%M')}
    cm = P.current_method()
    res['기준0 지금 방법(앞선 3개월 같은 유형 평균)'] = evaluate(P, cm, 'cm')
    res['기준1 최근 같은 유형 8밤 평균'] = evaluate(P, F.st8_raw, 'st8')
    mu, imp, ntree = fit_predict(F, P, F.GROUPS, frac, smoke)
    res['기준2 XGBoost(모든 묶음)'] = evaluate(P, mu, 'gbdt')
    res['기준2 나무 수'] = ntree
    res['중요 변수(이득) 상위 30'] = imp[:30]
    sfx = (f'_{extra}' if extra else '') + os.environ.get('DL_TAG', '') + ('_smoke' if smoke else '')   # DL_TAG(예: _v3)
    np.savez_compressed(os.path.join(PRED, f'gbdt_{version}{sfx}.npz'), mu=mu, cm=cm, st8=F.st8_raw)
    if '--ablate' in sys.argv:
        res['묶음 빼기'] = {}
        for g in F.GROUPS:
            gs = [x for x in F.GROUPS if x != g]
            log(f'묶음 빼기: {g}')
            mu2, _, nt2 = fit_predict(F, P, gs, frac, smoke)
            res['묶음 빼기'][g] = evaluate(P, mu2, f'no_{g}')
            res['묶음 빼기'][g]['나무 수'] = nt2
    tag = f'gbdt_{version}{sfx}'
    json.dump(res, open(os.path.join(RES, f'{tag}_지표.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    lines = [f'=== {tag} ({res["made"]}) ===']
    for k, v in res.items():
        if isinstance(v, dict) and '시험 11월' in v:
            for sp in ('검증 9~10월', '시험 11월'):
                r = v[sp]
                lines.append(f'{k} | {sp}: MAE {r["MAE"]:.3f}, RMSE {r["RMSE"]:.3f}, 포아송 이탈도 {r["PoissonDev"]:.3f}, '
                             f'합 치우침 {r["total_bias%"]:+.1f}%, 노선-밤 합 오차 {r["route_night_MAPE%"]:.1f}%, 망-시간 합 오차 {r["net_hour_MAPE%"]:.1f}%')
    if '묶음 빼기' in res:
        for g, v in res['묶음 빼기'].items():
            r = v['시험 11월']; r1 = v['검증 9~10월']
            lines.append(f'빼기 {g}: 검증 이탈도 {r1["PoissonDev"]:.3f}, 시험 이탈도 {r["PoissonDev"]:.3f}, 시험 노선-밤 {r["route_night_MAPE%"]:.1f}%')
    lines.append('중요 변수: ' + ', '.join(f'{a}({b:.0f})' for a, b in imp[:15]))
    open(os.path.join(RES, f'{tag}_지표.txt'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    for l in lines:
        log(l)


if __name__ == '__main__':
    main()
