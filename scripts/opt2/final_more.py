"""최종 안 뒤 확인 묶음: final_pick_<tag>.json의 위 안에, 기준 안(t10 optx_law)이 받은 확인을 같은 조건으로 돌림

 1) month  달별 수요(<DATA>/od_m<YYYYMM>_<밤>.npz 전부) 400밤: scen_grid_eval --plans <고른 안>,<기준 안>,optx (OPT2_ODSFX)
 2) wsens  무게 민감도: weight_sens --plans tt,optx,<기준 안>,<고른 안> --n 1600
 3) equity 형평(구, 동): x7_equity --plans base,optx,<기준 안>,<고른 안> --n 200
 4) bussd  평가기 변형(버스 속도 변동 OPT2_BUS_SD=0.028, 평가기 검증(e4_validate)에서 실측 한 바퀴 시간 변동이 평가기의 약 2배): scen_grid_eval 400밤 k 0.25
 5) hrob   기다리기 견고성(첫 고른 안, final_hold에서 R1이 나은 표): k 0.25 3,200밤, 그리고 1,600밤씩 k 0.5, 수요 1.2, 수요 0.8: hold_holdout(새 밤 --hold-seed0~)
 6) xmass  기다리기의 갈아탈 손님 가정: hold_confirm_v1 --xmass uniform 및 alight(첫 고른 안, 나은 표의 R1 정책) 1,600밤
기준 안 = --ref(기본 jointgsopwe0t10_optx_law). 고른 안이 기준 안과 같으면 그대로 한 번만.
이어 돌기: 단계마다 <OPT2_LOGS>/final_more_<tag>__<단계>.done. 한 단계가 실패해도 다음 단계로 감(끝에 실패 수를 돌려줌).
사용: python scripts/opt2/final_more.py <wd|he> [--tag final_<밤>] [--top 2] [--workers 4] [--ref jointgsopwe0t10_optx_law] [--hold-seed0 71000] [--hold-n 1600] [--only month,wsens,...] [--small]
출력: <OPT2_LOGS>/final_more_<tag>.md + 각 스크립트의 원래 출력(이름에 _<tag> 꼬리표)
"""
import os, sys, time, json, glob, argparse, subprocess, re

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg

HERE = os.path.dirname(os.path.abspath(__file__))
D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}


def best_of(p):
    """hold_holdout md의 'sel0 − none', 'R1 − none', 'R2 − none' 가운데 가장 좋은(가장 작은) 값과 그 이름: 없으면 (None, None)
    R1이 sel0과 같으면 R1 줄이 없으므로 셋 중 가장 좋은 값을 씀"""
    best = (None, None)
    if os.path.exists(p):
        for ln in open(p, encoding='utf-8'):
            c = [x.strip() for x in ln.split('|')]
            if len(c) > 2 and c[1] in ('sel0 − none', 'R1 − none', 'R2 − none'):
                try:
                    v = float(c[2].split('±')[0].replace(',', ''))
                except ValueError:
                    continue
                if best[0] is None or v < best[0]:
                    best = (v, c[1].split(' ')[0])
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--tag', default='')
    ap.add_argument('--top', type=int, default=2)
    ap.add_argument('--ref', default='jointgsopwe0t10_optx_law')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--hold-seed0', type=int, default=71000)
    ap.add_argument('--hold-n', type=int, default=1600)
    ap.add_argument('--only', default='')
    ap.add_argument('--small', action='store_true', help='밤 수를 아주 작게(흐름 시험)')
    a = ap.parse_args()
    nt, tag = NT[a.night], a.tag or f'final_{a.night}'
    pk = os.path.join(L, f'final_pick_{tag}.json')
    if not os.path.exists(pk):
        print('[오류] 고른 안 파일이 없음:', pk, flush=True)
        return 2
    picks = json.load(open(pk, encoding='utf-8'))['picks'][:a.top]
    if not picks:
        print('[오류] 고른 안이 없음', flush=True)
        return 2
    W, sn = str(a.workers), (lambda n: '2' if a.small else str(n))
    plans = list(dict.fromkeys(picks + [a.ref, 'optx']))
    months = sorted(m for m in (os.path.basename(f)[len('od'):-len(f'_{nt}.npz')] for f in glob.glob(os.path.join(D, f'od_m*_{nt}.npz')))
                    if re.match(r'_m\d{6}', m))      # od_molit(8~10월 카드 맞춤)은 달이 아님
    p0 = picks[0]
    best_ts, best_r1, pol, best_nm = None, None, None, None
    for ts in (1, 2):
        pol_ = f'goal_{nt}_goal_{nt}_cem_warm_st_base+nov+dlnn_s{ts}_h5_on_{p0}'
        v, nm = best_of(os.path.join(L, f'hold_holdout_{pol_}_k0.25_n{a.hold_n}_s{a.hold_seed0}.md'))
        if v is not None and (best_r1 is None or v < best_r1):
            best_ts, best_r1, pol, best_nm = ts, v, pol_, nm
    sg = os.path.join(HERE, 'scen_grid_eval.py')
    steps = []
    for m in months:
        steps.append((f'month{m}', [sg, a.night, '--plans', ','.join(plans), '--n', sn(400), '--ds', '1', '--ks', '0.25', '--workers', W,
                                    '--seed0', '17000', '--tag', f'{m[1:]}_{a.night}_{tag}_n400'], {'OPT2_ODSFX': m}))
    steps.append(('wsens', [os.path.join(HERE, 'weight_sens.py'), a.night, '--plans', ','.join(['tt'] + plans), '--n', sn(1600), '--workers', W,
                            '--tag', f'{nt}_n1600_{tag}'], {}))
    steps.append(('equity', [os.path.join(HERE, 'x7_equity.py'), a.night, '--plans', ','.join(['base'] + plans), '--n', sn(200), '--workers', W,
                             '--tag', f'x7_{tag}'], {'CUDA_VISIBLE_DEVICES': '-1'}))
    steps.append(('bussd', [sg, a.night, '--plans', ','.join(['tt'] + plans), '--n', sn(400), '--ds', '1', '--ks', '0.25', '--workers', W,
                            '--seed0', '82000', '--tag', f'bussd028_{a.night}_{tag}'], {'OPT2_BUS_SD': '0.028'}))
    if pol:
        tab = f'holds_rl2_goal_{nt}_cem_warm_st_base+nov+dlnn_s{best_ts}_h5'
        hh = os.path.join(HERE, 'hold_holdout.py')
        base_h = [a.night, '--table', tab, '--workers', W, '--policy-from', pol, '--seed0', str(a.hold_seed0)]
        for nm, extra, tg in (('hrob_n3200', ['--n', sn(3200)], f'{pol}_k0.25_n3200_s{a.hold_seed0}'),
                              ('hrob_k05', ['--n', sn(1600), '--k', '0.5'], f'{pol}_k0.5_n1600_s{a.hold_seed0}'),
                              ('hrob_ds12', ['--n', sn(1600), '--demand-scale', '1.2'], f'{pol}_k0.25_n1600_ds1.2_s{a.hold_seed0}'),
                              ('hrob_ds08', ['--n', sn(1600), '--demand-scale', '0.8'], f'{pol}_k0.25_n1600_ds0.8_s{a.hold_seed0}')):
            steps.append((nm, [hh] + base_h + extra + ['--tag', tg], {'OPT2_HOLD_SCEN': p0}))
        # holds_hub_scan_<pol>.json은 sel0이 아니라 sel 정책: 갈아탈 손님 가정 확인은 다듬은 정책(z1, 없으면 z2)으로만
        pz = next((os.path.join(L, f'holds_cell_refine_{pol}_{z}.json') for z in ('z1', 'z2')
                   if os.path.exists(os.path.join(L, f'holds_cell_refine_{pol}_{z}.json'))), None)
        for xm in (('uniform', 'alight') if pz else ()):
            steps.append((f'xmass_{xm}', [os.path.join(HERE, 'hold_confirm_v1.py'), a.night, pz, '--n', sn(1600), '--workers', W,
                                          '--seed0', str(a.hold_seed0), '--xmass', xm, '--tag', f'xmass_{xm}_{tag}_s{best_ts}'],
                          {'OPT2_HOLD_SCEN': p0}))
    only = [x for x in a.only.split(',') if x]
    md = [f'# 최종 안 뒤 확인 묶음: {nt}, {time.strftime("%Y-%m-%d %H:%M")}' + (', [작게 시험]' if a.small else ''), '',
          f'- 고른 안 {", ".join(picks)}, 기준 안 {a.ref}, 달 {len(months)}개, 기다리기 표: '
          + (f's{best_ts}({best_nm} − 없음 {best_r1:+.1f}, {p0})' if pol else '**없음: final_hold 결과가 없어 기다리기 확인을 못 함(실패로 셈)**'),
          '', '| 단계 | 결과 | 걸린 분 |', '|---|---|---|']
    mdp = os.path.join(L, f'final_more_{tag}.md')
    bad = 0
    if not months and (not only or any(o.startswith('month') for o in only)):     # 달별 수요가 없으면 조용히 건너뛰지 않고 실패로 셈
        bad += 1
        md.append(f'| month | **실패: <DATA>/od_m*_{nt}.npz가 하나도 없음(prep_month.py로 먼저 만들 것)** | 0 |')
    if not pol and (not only or any(o.startswith(('hrob', 'xmass')) for o in only)):
        ng = [ts for ts in (1, 2) if os.path.exists(os.path.join(L, f'final_hold_{tag}__{p0}__s{ts}__refine.done'))
              and 'no_gain' in open(os.path.join(L, f'final_hold_{tag}__{p0}__s{ts}__refine.done'), encoding='utf-8').read()]
        if ng:      # 개선되는 칸이 없어 기다리기를 안 붙인 것은 정상 결과: 실패로 세지 않음
            md.append(f'| hrob, xmass | 첫 고른 안은 기다리기로 개선되는 칸이 없음(표 {", ".join(f"s{t}" for t in ng)}): 확인할 것 없음(정상) | 0 |')
        else:
            bad += 1
            md.append('| hrob, xmass | **실패: 첫 고른 안의 기다리기 결과(final_hold)가 없음** | 0 |')
    for nm, args, env in steps:
        if only and not any(nm.startswith(o) for o in only):
            continue
        mk = os.path.join(L, f'final_more_{tag}__{nm}' + ('_small' if a.small else '') + '.done')
        if os.path.exists(mk):
            md.append(f'| {nm} | 전에 끝남: 건너뜀 | 0 |')
            continue
        print(f'[{time.strftime("%H:%M")}] {nm} 시작', flush=True)
        t0 = time.time()
        rc = subprocess.call([sys.executable] + args, env=dict(os.environ, **env))
        m = (time.time() - t0) / 60
        if rc == 0:
            open(mk, 'w', encoding='utf-8').write(time.strftime('%Y-%m-%d %H:%M') + '\n')
            md.append(f'| {nm} | 정상 | {m:.1f} |')
        else:
            bad += 1
            md.append(f'| {nm} | **실패**(종료 코드 {rc}) | {m:.1f} |')
        open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('끝, 실패', bad, flush=True)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
