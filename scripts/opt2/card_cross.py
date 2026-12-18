# -*- coding: utf-8 -*-
"""카드 수요로 다시 찾은 시간표의 교차 평가: final_pick_<tag>.json의 위 안을 최종 안(기준)과 여러 수요에서 공통 난수로 비교

왜: 최종 안(기준)은 8~10월 수요(od_<밤 유형>)로 찾았다. 카드 수요(한 해 평균 cy12 및 카드 하차로 다시 맞춘 molit,
    2025-12 cm202512)로 다시 찾은 안(final_rank.py --tag final_<수요>_<밤>, OPT2_ODSFX)이 다른 수요(카드 24달 및 8~10월)에서도
    나은지 본다. 같은 밤(seed0~)을 모든 안이 같이 쓰므로 안끼리 차이는 공통 난수 대응 차이로 셈.
순서: 수요마다 scen_grid_eval.py --plans tt,optx,<최종 안(기준)>,<다시 찾은 안> (OPT2_ODSFX) → 밤마다 값(_nights.csv)으로
    현행 대비 ΔJ_user와 '다시 찾은 안 − 최종 안(기준) 첫째' 차이 ± 표준오차를 표에 모음.
이어 돌기: 수요마다 <OPT2_LOGS>/card_cross_<tag>__<수요>.done. 한 수요가 실패해도 다음으로 감(끝에 실패 수를 돌려줌).
사용: python scripts/opt2/card_cross.py <wd|he> --tag final_cy12_he --ref a,b --dems cy12,base,molit,cm202411,...
      [--n 1000] [--seed0 141000] [--ks 0.25] [--workers 4] [--top 2] [--part A] [--small]
      수요 base = 8~10월(OPT2_ODSFX 비움), 그 밖은 <OPT2_DATA>/od_<수요>_<밤 유형>.npz
출력: <OPT2_LOGS>/scen_grid_cx_<tag>_<수요>(.md, _summary.csv, _nights.csv) 및 card_cross_<tag>[_<part>].md
"""
import os, sys, time, json, argparse, subprocess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import pandas as pd
import opt2cfg

HERE = os.path.dirname(os.path.abspath(__file__))
D, L = opt2cfg.DATA, opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}


def paired(nights, a, b, k):
    """밤마다 J_user의 a − b 평균 ± 표준오차(같은 밤만). 이름은 그대로 또는 pl_ 붙은 것"""
    x = nights[nights['k'].round(4) == round(float(k), 4)]
    def col(nm):
        for c in (nm, 'pl_' + nm):
            s = x[x['name'] == c].set_index('seed')['J_user']
            if len(s):
                return s
        return None
    sa, sb = col(a), col(b)
    if sa is None or sb is None:
        return None
    d = (sa - sb).dropna()
    if len(d) < 2:
        return None
    return float(d.mean()), float(d.std(ddof=1) / np.sqrt(len(d))), int(len(d))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--tag', required=True, help='final_rank 꼬리표(final_pick_<tag>.json을 읽음)')
    ap.add_argument('--ref', required=True, help='최종 안(기준, 쉼표, 첫째가 비교 기준)')
    ap.add_argument('--dems', required=True, help='수요(쉼표): base, cy12, molit, cm<YYYYMM> …')
    ap.add_argument('--n', type=int, default=1000)
    ap.add_argument('--seed0', type=int, default=141000)
    ap.add_argument('--ks', default='0.25')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--top', type=int, default=2)
    ap.add_argument('--part', default='')
    ap.add_argument('--small', action='store_true', help='밤 2벌로 흐름만 시험(.done을 남기지 않음)')
    a = ap.parse_args()
    nt = NT[a.night]
    pk = os.path.join(L, f'final_pick_{a.tag}.json')
    if not os.path.exists(pk):
        print('[오류] 고른 안 파일이 없음:', pk, flush=True)
        return 2
    picks = json.load(open(pk, encoding='utf-8'))['picks'][:a.top]
    refs = [x for x in a.ref.split(',') if x]
    plans = list(dict.fromkeys(['tt', 'optx'] + refs + picks))
    for p in plans:
        f = os.path.join(D, f'scen_v6_{p}_{nt}.json')
        if not os.path.exists(f):
            print('[오류] 안 파일이 없음:', f, flush=True)
            return 2
    dems = [x for x in a.dems.split(',') if x]
    for dm in dems:
        f = os.path.join(D, f'od_{nt}.npz' if dm == 'base' else f'od_{dm}_{nt}.npz')
        if not os.path.exists(f):
            print('[오류] 수요 파일이 없음:', f, flush=True)
            return 2
    n = 2 if a.small else a.n
    sg = os.path.join(HERE, 'scen_grid_eval.py')
    ks = [x for x in a.ks.split(',') if x]
    fails, rows = 0, []
    print(f'=== {time.strftime("%Y-%m-%d %H:%M:%S")} 카드 교차 평가, {nt}, 안 {plans}, 수요 {dems}, {n}밤, k {ks}', flush=True)
    for dm in dems:
        tg = f'cx_{a.tag}_{dm}' + ('_small' if a.small else '')
        done = None if a.small else os.path.join(L, f'card_cross_{a.tag}__{dm}.done')
        env = dict(os.environ)
        if dm == 'base':
            env.pop('OPT2_ODSFX', None)
        else:
            env['OPT2_ODSFX'] = '_' + dm
        t0 = time.time()
        if done and os.path.exists(done):
            st = '전에 끝남: 건너뜀'
        else:
            cmd = [sys.executable, sg, a.night, '--plans', ','.join(plans), '--n', str(n), '--ds', '1', '--ks', a.ks,
                   '--workers', str(a.workers), '--seed0', str(a.seed0), '--tag', tg]
            print(f'--- {time.strftime("%H:%M:%S")} {dm}: scen_grid_eval ' + ' '.join(cmd[2:]), flush=True)
            rc = subprocess.call(cmd, env=env)
            if rc == 0:
                st = '정상'
                if done:
                    open(done, 'w', encoding='utf-8').write(time.strftime('%Y-%m-%d %H:%M') + '\n')
            else:
                st, fails = f'실패(종료 코드 {rc})', fails + 1
        mins = (time.time() - t0) / 60
        npath = os.path.join(L, f'scen_grid_{tg}_nights.csv')
        if os.path.exists(npath) and not st.startswith('실패'):
            nights = pd.read_csv(npath, encoding='utf-8-sig')
            for k in ks:
                for p in plans[2:]:
                    vb = paired(nights, p, 'base', k)
                    vr = paired(nights, p, refs[0], k) if p != refs[0] else None
                    rows.append({'수요': dm, 'k': k, '안': p, 'dJ_현행': vb, 'dJ_기준': vr})
        print(f'--- {dm}: {st}, {mins:.1f}분', flush=True)

    def f(v):
        return '-' if v is None else f'{v[0]:+,.0f} ± {v[1]:,.0f}'
    md = [f'# 카드 수요로 다시 찾은 안 교차 평가: {nt}, {a.tag}' + (f', {a.part}' if a.part else '') + ', '
          + time.strftime('%Y-%m-%d %H:%M') + (', [작게 시험]' if a.small else ''), '',
          f'- 다시 찾은 안(final_pick_{a.tag}.json 위 {a.top}개): {", ".join(picks)}',
          f'- 지금 최종 안(기준 = 첫째): {", ".join(refs)}',
          f'- 수요: {", ".join(dems)}, 밤 {a.seed0}~ {n}벌(안끼리 공통 난수 대응), k {", ".join(ks)}, J_user(정밀 평가기 sim_v1, 거점 기다리기 없음)',
          '- dJ_현행 = 그 안 − 현행(base), dJ_기준 = 그 안 − 최종 안(기준) 첫째. 음수가 좋음. ± 표준오차(공통 난수 대응).', '',
          '| 수요 | k | 안 | ΔJ_user − 현행 | ΔJ_user − 최종 안(기준) |', '|---|---|---|---|---|']
    for r in rows:
        md.append(f"| {r['수요']} | {r['k']} | {r['안']} | {f(r['dJ_현행'])} | {f(r['dJ_기준'])} |")
    if fails:
        md += ['', f'- **실패한 수요 {fails}개: 로그를 볼 것**']
    out = os.path.join(L, f'card_cross_{a.tag}' + (f'_{a.part}' if a.part else '') + ('_small' if a.small else '') + '.md')
    open(out, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('저장:', out, '/ 실패', fails, flush=True)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
