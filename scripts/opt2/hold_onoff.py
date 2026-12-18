"""거점 기다리기(holding)만 켠 것과 끈 것의 대조 평가

같은 공동 탐색 시간표(scen_v6_<tag>_<start>_<밤>.json)에서 거점별 기다리기(holds_<tag>_<start>_<밤>.json)를
켠 안(joint_hold)과 끈 안(joint)을 CPU 정밀 평가기로 공통 난수 짝 비교합니다. 평가 함수는 joint_validate.py의
_init과 _one을 그대로 씁니다(같은 정원, 갈아타기, 출발 변동 및 노선별 지표).
차이 = 켬 − 끔(음수 = 기다리기가 좋게 함). 공동 탐색 결과와 시작 안의 차이에는 시간표 효과가 섞여 있어, 기다리기만의 효과를 따로 잽니다.

사용: python scripts/opt2/hold_onoff.py <tag:start:밤> [<tag:start:밤> ...] [--seeds 200] [--workers 2] [--k 0.25]
  예: python scripts/opt2/hold_onoff.py jointgs:tt:he jointgs:tt:wd jointgff:tt:he jointgff:tt:wd jointgs:goal:he jointgs:goal:wd
  밤: he = 휴일전날, wd = 평일. 자료 폴더는 OPT2_DATA, 결과 폴더는 OPT2_LOGS(opt2cfg).
결과: <LOGS>/hold_onoff_summary.csv(안과 지표별 켬, 끔 평균, 대응 차이 평균 및 표준오차),
      <LOGS>/hold_onoff_routes_<tag>_<start>_<밤>.csv(노선별 처음 대기 대응 차이 및 나빠짐 표시)
"""
import os, sys, time, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import opt2cfg
from multiprocessing import Pool
import numpy as np, pandas as pd
import joint_validate as jv

NT = {'he': '휴일전날', 'wd': '평일'}
SKIP = {'name', 'seed', 'routes'}


def run_one(tag, start, nt, seeds, workers, k):
    jobs = [(nm, sd) for nm in ('joint', 'joint_hold') for sd in range(6000, 6000 + seeds)]
    rows = []
    with Pool(workers, initializer=jv._init, initargs=(nt, start, k, tag)) as pool:
        for r in pool.imap_unordered(jv._one, jobs, chunksize=2):
            rows.append(r)
    RT = pd.DataFrame([dict(x, name=r['name'], seed=r['seed']) for r in rows for x in r['routes']])
    df = pd.DataFrame([{c: v for c, v in r.items() if c != 'routes'} for r in rows])
    num = [c for c in df.columns if c not in SKIP and pd.api.types.is_numeric_dtype(df[c])]
    d = df.set_index(['name', 'seed'])[num]
    on, off = d.loc['joint_hold'].sort_index(), d.loc['joint'].sort_index()
    diff = on - off
    out = []
    for c in num:
        x = diff[c].dropna()
        se = float(x.std(ddof=1) / np.sqrt(len(x))) if len(x) > 1 else np.nan
        out.append({'tag': tag, 'start': start, 'night': nt, 'k': k, 'seeds': seeds, 'metric': c,
                    'off_mean': float(off[c].mean()), 'on_mean': float(on[c].mean()),
                    'diff_mean': float(x.mean()), 'diff_se': se,
                    'z': float(x.mean() / se) if se and se > 0 else np.nan})
    # 노선별(처음 대기 승객): 켬 − 끔, 나빠짐 = 차이 > 2 × 표준오차이고 0.05분 / 0.5%p / 1명 넘음(joint_validate와 같은 기준)
    a = RT[RT.name == 'joint_hold'].set_index(['route', 'seed']); b = RT[RT.name == 'joint'].set_index(['route', 'seed'])
    cols = ['mean_wait', 'p_gt20', 'stranded', 'passed']
    dd = (a[cols] - b[cols]).groupby('route')
    m = dd.mean(); se = dd.std() / np.sqrt(seeds)
    rr = []
    for rt in m.index:
        worse = [c for c, thr in (('mean_wait', 0.05), ('p_gt20', 0.005), ('stranded', 1.0), ('passed', 1.0))
                 if m.loc[rt, c] > max(2 * se.loc[rt, c], thr)]
        better = [c for c, thr in (('mean_wait', 0.05), ('p_gt20', 0.005), ('stranded', 1.0), ('passed', 1.0))
                  if -m.loc[rt, c] > max(2 * se.loc[rt, c], thr)]
        rr.append({'route': rt, **{f'd_{c}': round(float(m.loc[rt, c]), 4) for c in cols},
                   **{f'se_{c}': round(float(se.loc[rt, c]), 4) for c in cols},
                   'worse': ','.join(worse), 'better': ','.join(better)})
    return pd.DataFrame(out), pd.DataFrame(rr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('combos', nargs='+')
    ap.add_argument('--seeds', type=int, default=200)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--k', type=float, default=0.25)
    ap.add_argument('--out', default='hold_onoff')
    a = ap.parse_args()
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    print(f'자료 {opt2cfg.DATA}\n결과 {L}\n난수 {a.seeds}밤(6000번부터), 작업 프로세스 {a.workers}, k {a.k}', flush=True)
    t0 = time.time()
    allS = []
    for cb in a.combos:
        tag, start, n = cb.split(':')
        nt = NT.get(n, n)
        t1 = time.time()
        S, R = run_one(tag, start, nt, a.seeds, a.workers, a.k)
        allS.append(S)
        R.to_csv(os.path.join(L, f'{a.out}_routes_{tag}_{start}_{nt}.csv'), index=False, encoding='utf-8-sig')
        show = S.set_index('metric').reindex(['mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'xfer_p_gt20', 'stranded',
                                              'xfer_stranded', 'passed_by_full', 'hold_bus_min', 'hold_pax_min', 'J_user']).dropna(how='all')
        print(f'\n== {tag}, {start}, {nt} ({time.time() - t1:.0f}s): 켬 − 끔(음수 = 기다리기가 좋게 함)', flush=True)
        print(show[['off_mean', 'on_mean', 'diff_mean', 'diff_se', 'z']].round(4).to_string(), flush=True)
        W = R[R.worse != '']; B = R[R.better != '']
        print('나빠지는 노선:', 'none' if W.empty else W[['route', 'worse', 'd_mean_wait', 'd_p_gt20', 'd_stranded', 'd_passed']].to_string(index=False), flush=True)
        print('좋아지는 노선:', 'none' if B.empty else B[['route', 'better', 'd_mean_wait', 'd_p_gt20', 'd_stranded', 'd_passed']].to_string(index=False), flush=True)
        pd.concat(allS).to_csv(os.path.join(L, f'{a.out}_summary.csv'), index=False, encoding='utf-8-sig')
    print(f'\n끝 {time.time() - t0:.0f}s, {os.path.join(L, a.out + "_summary.csv")}', flush=True)


if __name__ == '__main__':
    main()
