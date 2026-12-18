# -*- coding: utf-8 -*-
"""월 파이프라인: 재학습 → 음이항 수요 표본 → 강건 선택 → 보고

단계(번호로 --from 및 --to 고름):
  0 (--refresh 줄 때만, 01_원천데이터가 있을 때) 새 달 자료: build_targets.py → build_panel.py. panel_v1.npz를 덮어쓰므로 다른 학습이 돌 때는 하지 않음.
  1 재학습: nn_demand.py --version pred --seeds 5 --seed0 S(기존 앙상블과 같은 설정) → 예측/nn_pred_sS.npz (평균 μ 및 퍼짐 α)
  2 수요 표본: 시험 밤(11/1~21, to_sim과 같음) 가운데 밤 유형마다 K개를 고르고, 노드 및 시간마다 승차 ~ 음이항(μ, α)로 뽑아
    to_sim과 같은 셈(하차는 지금 방법 하차 모양을 승차 합에 맞춤, 노선별 거리 감쇠 시드 행렬 IPF)으로 평가기 수요 od_nbS_kK_<밤>.npz를 만듦
    (수요 파일만 OPT2_DATA에 더함: 같은 이름이 없으면 기존 파일은 건드리지 않음)
  3 평가: eval_v6.py <밤> 40벌 k 0.25를 수요 표본마다(OPT2_ODSFX=_nbS_kK) → 같은 시나리오(현행, 시간표만, 목표 우선 등), 공통 난수
  4 강건 선택 및 보고: 안마다 K개 수요 표본에서 평균 대기의 평균, 가장 나쁜 값, CVaR(나쁜 쪽 25% 평균) 및 현행 대비 차이,
    같은 운행 시간 묶음(현행 시간과 ±1% 안)과 목표 우선 묶음 안에서 CVaR이 가장 작은 안을 '강건 선택'으로 적음
    → 결과메모/2단계_F5/월파이프라인_<시각>.md
  5 분기 운영계획 보고서: scripts/docs/quarter_report.py(최근 3달 수요, 11월 예측, 시간표 조정안 및 지표 추이 → 03_결과물/노선리포트/분기운영계획_<날짜>.pdf).
    실패해도 파이프라인 결과는 그대로(종료 코드만 적음). --no-report면 건너뜀.
강건 최적화는 이미 만든 안들 가운데 '수요가 흔들려도 덜 나빠지는 안 고르기'이다(시간표 자체를 표본들로 다시 찾지는 않음).
사용: python monthly_pipeline.py [--seed0 60] [--K 8] [--from 1] [--to 5] [--refresh] [--no-report]
결과는 참고용.
"""
import os, sys, json, time, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np, pandas as pd


def arg(n, d, c=str):
    return c(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d


S = arg('--seed0', 60, int); K = arg('--K', 8, int); A = arg('--from', 1, int); Z = arg('--to', 5, int)
ROOT = os.path.dirname(os.path.dirname(HERE))
DATA = os.environ.get('OPT2_DATA') or os.path.join(ROOT, '02_가공데이터', '2단계_최적화_운행일')
DATA = DATA if os.path.isabs(DATA) else os.path.join(ROOT, DATA)
os.environ['OPT2_DATA'] = DATA
LOGS = os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_F5')
os.makedirs(LOGS, exist_ok=True)
PRED = os.path.join(ROOT, '02_가공데이터', '딥러닝', '예측')
PY = sys.executable
T0 = time.time()
NTS = ((0, '평일'), (1, '휴일전날'))


def log(s):
    print(f'{time.strftime("%H:%M:%S")} [{(time.time() - T0) / 60:.1f}분] {s}', flush=True)


def run(script, *a, env=None):
    log(f'실행 {os.path.relpath(script, ROOT)} {" ".join(a)}')
    r = subprocess.run([PY, script, *a], env={**os.environ, **(env or {})}, cwd=ROOT)
    if r.returncode:
        log(f'[ERROR] 종료 코드 {r.returncode}'); sys.exit(r.returncode)


def tag(k):
    return f'_nb{S}_k{k}'


if A <= 0 and '--refresh' in sys.argv:
    run(os.path.join(HERE, 'build_targets.py'))
    run(os.path.join(HERE, 'build_panel.py'))

if A <= 1 <= Z:
    run(os.path.join(HERE, 'nn_demand.py'), '--version', 'pred', '--seeds', '5', '--seed0', str(S), '--epochs', '80', '--bs', '8', '--lr', '0.003')

if A <= 2 <= Z:
    import to_sim as ts
    from dl_data import Panel
    z = np.load(os.path.join(PRED, f'nn_pred_s{S}.npz'))
    MU, AL = z['mu'].astype(float), z['alpha'].astype(float)
    R = json.load(open(os.path.join(DATA, 'routes.json'), encoding='utf-8'))
    rnames = sorted(R)
    P = Panel()
    test = np.where((P.split == 2) & P.ok & (P.night_int <= 20261121))[0]
    prev = [202608, 202609, 202610]

    def cm_of(arr):
        out = np.full_like(arr, np.nan)
        for t in (0, 1):
            src = np.where(np.isin(P.month, prev) & P.ok & (P.ntype == t))[0]
            out[(P.ntype == t)] = np.nanmean(np.where(P.ok[src, None, None], arr[src], np.nan), 0)
        return out
    Bcm, Acm = cm_of(P.Ym), cm_of(P.ALI)
    rng = np.random.default_rng(S)
    meta = {}
    for t, nt in NTS:
        nts = test[P.ntype[test] == t]
        pick = rng.choice(nts, K, replace=len(nts) < K)
        Bc = ts.night_means(P, Bcm, nts); Ac = ts.night_means(P, Acm, nts)
        for k, n in enumerate(pick):
            mu = np.nan_to_num(MU[n]); al = np.clip(np.nan_to_num(AL[n], nan=1.0), 1e-4, None)
            r = 1.0 / al
            Bm = rng.negative_binomial(r, r / (r + np.maximum(mu, 1e-9))).astype(float)
            Bm[~np.isfinite(MU[n])] = 0.0
            Am = np.zeros_like(Ac)
            for ri in range(len(rnames)):
                m = P.node_route == ri
                Am[m] = Ac[m] * (Bm[m].sum(0) / np.maximum(Bc[m].sum(0), 1e-6))[None, :]
            out = {}
            for ri, rt in enumerate(rnames):
                info = R[rt]; N = len(info['stops'])
                idx = np.where(P.node_route == ri)[0]; idx = idx[np.argsort(P.node_seq[idx])]
                lam = Bm[idx]; B = lam.sum(1); Ad = Am[idx].sum(1)
                out[rt] = {'OD': ts.ipf_route(info, B, Ad), 'lam': lam, 'B': B, 'A': Ad, 'L': np.zeros(N), 'Lhat': np.zeros(N), 'runs': np.zeros(N)}
            fn = os.path.join(DATA, f'od{tag(k)}_{nt}.npz')
            np.savez_compressed(fn, **{f'{rt}__{kk}': v for rt, d in out.items() for kk, v in d.items()})
            meta[f'{nt}_k{k}'] = {'night': int(P.night_int[n]), 'board': float(Bm.sum()), 'board_mu': float(mu.sum())}
            log(f'{nt} 표본 {k}: 밤 {int(P.night_int[n])}, 승차 합 {Bm.sum():,.0f} (μ 합 {mu.sum():,.0f}) → {os.path.basename(fn)}')
    json.dump(meta, open(os.path.join(LOGS, f'수요표본_nb{S}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

if A <= 3 <= Z:
    for _, nt in NTS:
        for k in range(K):
            run(os.path.join(ROOT, 'scripts', 'opt2', 'eval_v6.py'), nt, '40', '-', '0.25', '30', '1000', 'std',
                env={'OPT2_ODSFX': tag(k), 'OPT2_LOGS': LOGS})

if A <= 4 <= Z:
    ts_ = time.strftime('%Y%m%d_%H%M')
    meta = json.load(open(os.path.join(LOGS, f'수요표본_nb{S}.json'), encoding='utf-8'))
    L = [f'# 월 파이프라인: 수요 표본 {K}개로 본 안별 강건성 ({time.strftime("%Y-%m-%d %H:%M")})', '',
         f'- 재학습: 수요 예측 신경망 예측용 씨앗 {S}~{S + 4}(앙상블 5개, 기존과 같은 설정) → 11/1~21 시험 밤의 음이항(μ, α)에서 밤 유형마다 {K}개 표본.',
         '- 평가: eval_v6 40벌, 구간 흔들림 k 0.25, 출발 흔들림 std, 첫차 전 폭 30분, 표본마다 같은 난수. 값은 평균 대기(분).',
         '- CVaR = 표본 가운데 나쁜 쪽 25% 평균. 강건 선택 = 같은 묶음 안에서 CVaR이 가장 작은 안.',
         '- 이미 만든 안 가운데 고르기(시간표를 표본으로 다시 찾지는 않음). 참고용 분석입니다.', '']
    for _, nt in NTS:
        W, H = {}, {}
        for k in range(K):
            f = os.path.join(LOGS, f'eval_v6_{nt}_k0.25{tag(k)}.csv')
            if not os.path.exists(f):
                continue
            M = pd.read_csv(f, index_col=0, encoding='utf-8-sig')
            for nm in M.columns:
                W.setdefault(nm, []).append(float(M.loc['mean_wait', nm])); H.setdefault(nm, []).append(float(M.loc['bus_hours', nm]))
        if not W:
            L.append(f'## {nt}: 평가 결과 없음'); continue
        smp = ', '.join(f"{v['night']}({v['board']:,.0f}명)" for kk, v in meta.items() if kk.startswith(nt))
        L += [f'## {nt}', '', f'수요 표본(밤, 승차 합): {smp}', '',
              '| 안 | 운행 시간 | 평균 대기 평균 | 가장 나쁨 | CVaR 25% | 현행 대비 평균 차이 | 현행보다 나쁜 표본 수 |', '|---|---|---|---|---|---|---|']
        b = np.array(W.get('base', [np.nan]))
        stat = {}
        for nm, w in W.items():
            w = np.array(w); s = np.sort(w)[::-1]; cv = s[:max(1, int(np.ceil(len(s) * 0.25)))].mean()
            d = w - b if len(b) == len(w) else np.full_like(w, np.nan)
            stat[nm] = (np.mean(H[nm]), w.mean(), w.max(), cv, np.nanmean(d), int(np.nansum(d > 0)))
            L.append(f'| {nm} | {stat[nm][0]:.1f} | {w.mean():.3f} | {w.max():.3f} | {cv:.3f} | {np.nanmean(d):+.3f} | {stat[nm][5]}/{len(w)} |')
        h0 = stat.get('base', (np.nan,))[0]
        same = [nm for nm in stat if abs(stat[nm][0] - h0) <= 0.01 * h0]
        goal = [nm for nm in stat if nm.startswith('goal')]
        L.append('')
        for lab, grp in (('같은 운행 시간(±1%)', same), ('목표 우선 묶음', goal)):
            if grp:
                bst = min(grp, key=lambda nm: stat[nm][3])
                L.append(f'- 강건 선택, {lab}: **{bst}** (CVaR {stat[bst][3]:.3f}분, 평균 {stat[bst][1]:.3f}분, 운행 {stat[bst][0]:.1f}시간)')
        L.append('')
    p = os.path.join(LOGS, f'월파이프라인_{ts_}.md')
    open(p, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
    log(f'보고 {p}')

if A <= 5 <= Z and '--no-report' not in sys.argv:
    q = os.path.join(ROOT, 'scripts', 'docs', 'quarter_report.py')
    log(f'실행 {os.path.relpath(q, ROOT)} --seed0 {S} --K {K}')
    r = subprocess.run([PY, q, '--seed0', str(S), '--K', str(K), '--pdf-tries', '1'], env={**os.environ, 'PYTHONUTF8': '1'}, cwd=ROOT)
    log('분기 보고서 끝' if r.returncode == 0 else f'[경고] 분기 보고서 종료 코드 {r.returncode}: 파이프라인 결과는 그대로')
log('끝')
