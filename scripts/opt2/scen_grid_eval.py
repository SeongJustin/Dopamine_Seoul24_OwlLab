"""시나리오 격자 및 나쁜 밤 평가: 수요 배율 × 운행 시간 변동(k) 격자에서 현행, 시작 안, 공동 탐색 결과(시간표만, 시간표 + 거점 기다리기)를
정밀 평가기(sim_v1, joint_validate와 같은 규칙)로 재고, 평균과 함께 나쁜 밤 10%(CVaR10)와 '현행이 가장 나빴던 10% 밤'에서의 차이도 봄
왜: 보통 밤 평균만으로는 '수요가 늘면?', '나쁜 밤(비, 행사)에도 나아지나?'에 답할 수 없어 격자 및 꼬리 값을 냄.
안: base = 현행, start = 시작 안(scen_v6_<start>), joint = 공동 탐색 시간표(scen_v6_<tag>_<start>), joint_hold = joint + 거점 기다리기(holds_<tag>_<start>)
    joint_validate._init, _one을 그대로 씀(같은 평가 및 같은 J_user, 노선별 표는 버림).
격자: 수요 × --ds(기본 0.8, 1, 1.2, sim_v1 demand_scale) × --ks(기본 0.25, 0.5). 밤 --seed0(기본 13000, 다른 확인에 안 쓴 밤)부터 --n벌, 안끼리 공통 난수 대응.
사용: python scen_grid_eval.py <wd|he> [시작 안 tt] [꼬리표 jointgsop] [--n 400] [--seed0 13000] [--ds 0.8,1,1.2] [--ks 0.25,0.5] [--workers 0] [--tag 이름]
      [--plans tt,goal,goal_ext,...]  안 묶음 모드: 현행과 scen_v6_<안>_<밤> 여러 개를 같은 격자에서 견줌(거점 기다리기 없음)
출력: <OPT2_LOGS>/scen_grid_<이름>.md, _summary.csv 및 _nights.csv(밤마다 값: 나중에 다른 꼬리 지표를 다시 셀 수 있게)
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import time
from multiprocessing import Pool
import numpy as np, pandas as pd
import joint_validate as jvm
import opt2cfg

NAMES = ('base', 'start', 'joint', 'joint_hold')
COLS = ['J_user', 'mean_wait', 'p_wait_gt20', 'xfer_mean_wait', 'xfer_gt10', 'stranded', 'xfer_stranded', 'passed_by_full', 'hold_bus_min']


def arg(name, default, cast=str):
    if name in sys.argv:
        return cast(sys.argv[sys.argv.index(name) + 1])
    return default


def _key(p_):
    """joint_validate._one은 이름이 joint로 시작하면 G['scen']['joint']를 씀 → 안 묶음에서는 그런 안을 pl_ 이름으로 둠"""
    return 'pl_' + p_ if p_.startswith('joint') else p_


def _init(nt, start, k, tag, ds, plans=()):
    jvm._init(nt, start, k, tag)
    if plans:
        import eval_v6
        for p_ in plans:
            jvm.G['scen'][_key(p_)] = eval_v6.load(f'scen_v6_{p_}_{nt}')
    if ds != 1.0:
        import sim_v1
        orig = sim_v1.simulate

        def sim_ds(*a, **kw):
            kw['demand_scale'] = ds
            return orig(*a, **kw)
        sim_v1.simulate = sim_ds


def _one(a):
    r = jvm._one(a)
    rr = r.pop('routes', None)
    if os.environ.get('OPT2_SG_ROUTES') == '1' and rr is not None:     # --routes면 노선별 값도 돌려줌
        r['_routes'] = rr
    return r


def cvar(x, q=0.1):
    x = np.sort(np.asarray(x, float))[::-1]
    n = max(1, int(round(len(x) * q)))
    return float(x[:n].mean())


def main():
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    pos = []
    for a in sys.argv[2:]:                                      # 위치 인자는 첫 '--' 선택지 앞까지만
        if a.startswith('--'):
            break
        pos.append(a)
    start = pos[0] if len(pos) > 0 else 'tt'
    tag = pos[1] if len(pos) > 1 else 'jointgsop'
    ns = arg('--n', 400, int); seed0 = arg('--seed0', 13000, int)
    dss = [float(x) for x in arg('--ds', '0.8,1,1.2').split(',')]; ks = [float(x) for x in arg('--ks', '0.25,0.5').split(',')]
    workers = arg('--workers', 0, int) or max(1, (os.cpu_count() or 2) - 1)
    plans = [x for x in arg('--plans', '').split(',') if x]
    names = ('base',) + tuple(_key(p_) for p_ in plans) if plans else NAMES
    otag = arg('--tag', (f'plans_{nt}_n{ns}' if plans else f'{tag}_{start}_{nt}_n{ns}'))
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    routes = '--routes' in sys.argv
    if routes:
        os.environ['OPT2_SG_ROUTES'] = '1'                      # 작업 프로세스(spawn)가 물려받음
    seeds = list(range(seed0, seed0 + ns))
    t0 = time.time()
    print(f'=== 시나리오 격자, 나쁜 밤 평가, {nt}, ' + (f'안 묶음 {plans}, ' if plans else f'시작 안 {start}, 꼬리표 {tag}, ') + f' 수요 × {dss}, k {ks}, 밤 {seed0}~{seed0 + ns - 1}, 일꾼 {workers}', flush=True)
    _init(nt, start, ks[0], tag, 1.0, tuple(plans))                 # 미리 점검: 입력 파일이 없으면 여기서 바로 실패(작업 프로세스 안에서 실패하면 Pool이 멈춤)
    rows = []
    for ds in dss:
        for k in ks:
            t1 = time.time()
            with Pool(workers, initializer=_init, initargs=(nt, start, k, tag, ds, tuple(plans))) as pool:
                for r in pool.imap_unordered(_one, [(nm, sd) for nm in names for sd in seeds], chunksize=1):
                    r.update(ds=ds, k=k); rows.append(r)
            print(f'  {time.strftime("%H:%M:%S")} 수요 × {ds:g}, k {k:g}: {len(names) * ns}번 {time.time() - t1:.0f}초', flush=True)
    if routes:      # 노선별 처음 대기 평균, 20분 넘김, 승차 실패 및 만차 통과(밤마다): final_rank의 노선 보호 확인에 씀
        rt_rows = [dict(x, ds=r['ds'], k=r['k'], name=r['name'], seed=r['seed']) for r in rows for x in (r.pop('_routes', None) or [])]
        rcols = ['ds', 'k', 'name', 'seed', 'route', 'mean_wait', 'p_gt20', 'stranded', 'passed'] + [c for c in ('cost', 'n') if rt_rows and c in rt_rows[0]]
        pd.DataFrame(rt_rows)[rcols].to_csv(
            os.path.join(L, f'scen_grid_{otag}_routes.csv'), index=False, encoding='utf-8-sig')
    for r in rows:
        r.pop('_routes', None)
    df = pd.DataFrame(rows)
    cols = [c for c in COLS if c in df.columns]
    df[['ds', 'k', 'name', 'seed'] + cols].sort_values(['ds', 'k', 'name', 'seed']).to_csv(os.path.join(L, f'scen_grid_{otag}_nights.csv'), index=False, encoding='utf-8-sig')
    summ = []
    md = [f'# 시나리오 격자, 나쁜 밤 평가(정밀 평가기 sim_v1): {nt}, ' + (f'안 묶음 {", ".join(plans)}(거점 기다리기 없음)' if plans else f'시작 안 {start}, {tag}'), '',
          f'- 밤 {seed0}~{seed0 + ns - 1}({ns}벌, 안끼리 공통 난수 대응), 격자 수요 × {", ".join(f"{d:g}" for d in dss)}, k {", ".join(f"{k:g}" for k in ks)}, '
          f'{time.strftime("%Y-%m-%d %H:%M")}, {time.time() - t0:.0f}초',
          '- J_user = 처음 대기 + 20분 넘김 벌점 + 승차 실패 벌점 + 갈아타기 대기(10분부터 늘어나는 벌점) + 차 안 지연(joint_validate와 같음, 계획 항은 뺌). '
          'CVaR10 = 그 안의 J_user가 가장 나빴던 10% 밤의 평균. "현행 나쁜 10%" = 현행 J_user가 가장 나빴던 10% 밤에서의 공통 난수 대응 차이.', '',
          '- "현행 나쁜 10%"는 현행 값으로 밤을 골라 차이가 커 보이는 치우침이 있음 → "둘 평균 나쁜 10%"(현행과 그 안의 평균으로 고른 밤)도 함께 적음. '
          '나쁜 밤 비교는 CVaR 차이나 둘 평균 쪽을 씀.', '',
          '| 수요 × | k | 현행 J_user | 안 | ΔJ_user ± se(− 현행) | Δ% | Δ처음 대기(분) | Δ20분 넘김(%p) | Δ승차 실패(명) | CVaR10 현행 → 안 | 현행 나쁜 10% 밤 ΔJ ± se | 둘 평균 나쁜 10% 밤 ΔJ ± se |',
          '|---|---|---|---|---|---|---|---|---|---|---|---|']
    for ds in dss:
        for k in ks:
            s = df[(df.ds == ds) & (df.k == k)].set_index(['name', 'seed'])
            b = s.loc['base']
            worst = b['J_user'].sort_values(ascending=False).index[:max(1, int(round(ns * 0.1)))]
            for nm in names[1:]:
                a = s.loc[nm]
                d = a['J_user'] - b['J_user']
                dw = d.loc[worst]
                pair = ((a['J_user'] + b['J_user']) / 2).sort_values(ascending=False).index[:max(1, int(round(ns * 0.1)))]
                dp = d.loc[pair]
                rec = {'ds': ds, 'k': k, '안': nm, 'J_base': float(b['J_user'].mean()), 'dJ': float(d.mean()), 'se': float(d.std(ddof=1) / np.sqrt(ns)),
                       'dJ_pct': float(d.mean() / b['J_user'].mean() * 100), 'd_mean_wait': float((a['mean_wait'] - b['mean_wait']).mean()),
                       'd_p_wait_gt20_pp': float((a['p_wait_gt20'] - b['p_wait_gt20']).mean() * 100),
                       'd_stranded': float((a['stranded'] - b['stranded']).mean()),
                       'cvar10_base': cvar(b['J_user']), 'cvar10': cvar(a['J_user']),
                       'dJ_worst10': float(dw.mean()), 'se_worst10': float(dw.std(ddof=1) / np.sqrt(len(dw))) if len(dw) > 1 else np.nan,
                       'dJ_worst10_pair': float(dp.mean()), 'se_worst10_pair': float(dp.std(ddof=1) / np.sqrt(len(dp))) if len(dp) > 1 else np.nan}
                summ.append(rec)
                md.append(f"| {ds:g} | {k:g} | {rec['J_base']:.0f} | {nm} | {rec['dJ']:+.0f} ± {rec['se']:.0f} | {rec['dJ_pct']:+.2f}% | {rec['d_mean_wait']:+.3f} | "
                          f"{rec['d_p_wait_gt20_pp']:+.2f} | {rec['d_stranded']:+.2f} | {rec['cvar10_base']:.0f} → {rec['cvar10']:.0f} | "
                          f"{rec['dJ_worst10']:+.0f} ± {rec['se_worst10']:.0f} | {rec['dJ_worst10_pair']:+.0f} ± {rec['se_worst10_pair']:.0f} |")
    pd.DataFrame(summ).to_csv(os.path.join(L, f'scen_grid_{otag}_summary.csv'), index=False, encoding='utf-8-sig')
    open(os.path.join(L, f'scen_grid_{otag}.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('\n'.join(md[6:]), flush=True)
    print('저장:', f'scen_grid_{otag}.md,', '끝', round(time.time() - t0), 's', flush=True)


if __name__ == '__main__':
    main()
