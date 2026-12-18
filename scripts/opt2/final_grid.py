"""최종 안 시나리오 격자: final_rank.py가 고른 상위 안(final_pick_<tag>.json)을 수요 배율 × 운행 흔들림 격자에서
현행, 기준 안(tt, optx)과 같은 밤 및 같은 난수 짝으로 견줌

왜: 순위는 보통 밤(수요 × 1, k 0.25) 평균으로 고름. '수요가 늘면?', '나쁜 밤(비 및 행사)에도 나아지나?'에 답하려면
    고른 안의 격자 및 꼬리 값(CVaR10, 현행이 가장 나빴던 10% 밤)이 필요. 고를 때 쓴 밤(seed0 51000~)과 겹치지 않는 새 밤으로 잼.
사용: python scripts/opt2/final_grid.py <wd|he> [--tag final_<밤>] [--top 2] [--keep tt,optx] [--n 600] [--seed0 61000]
      [--ds 0.8,1,1.2] [--ks 0.25,0.5] [--workers 5]
출력: <OPT2_LOGS>/scen_grid_<tag>_grid.md, _summary.csv 및 _nights.csv (scen_grid_eval 안 묶음 모드)
"""
import os, sys, json, argparse, subprocess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg

HERE = os.path.dirname(os.path.abspath(__file__))
L = opt2cfg.LOGS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--tag', default='')
    ap.add_argument('--top', type=int, default=2)
    ap.add_argument('--keep', default='tt,optx')
    ap.add_argument('--n', type=int, default=600)
    ap.add_argument('--seed0', type=int, default=61000)
    ap.add_argument('--ds', default='0.8,1,1.2')
    ap.add_argument('--ks', default='0.25,0.5')
    ap.add_argument('--workers', type=int, default=5)
    a = ap.parse_args()
    tag = a.tag or f'final_{a.night}'
    pk = os.path.join(L, f'final_pick_{tag}.json')
    if not os.path.exists(pk):
        print('[오류] 고른 안 파일이 없음(final_rank가 안 돌았거나 실패):', pk, flush=True)
        return 2
    picks = json.load(open(pk, encoding='utf-8'))['picks'][:a.top]
    if not picks:
        print('[오류] 고른 안이 없음:', pk, flush=True)
        return 2
    plans = list(dict.fromkeys([k for k in a.keep.split(',') if k] + picks))
    cmd = [sys.executable, os.path.join(HERE, 'scen_grid_eval.py'), a.night, '--plans', ','.join(plans), '--n', str(a.n),
           '--seed0', str(a.seed0), '--ds', a.ds, '--ks', a.ks, '--workers', str(a.workers), '--tag', f'{tag}_grid', '--routes']
    print('[돌림] ' + ' '.join(cmd[1:]), flush=True)
    return subprocess.call(cmd)


if __name__ == '__main__':
    sys.exit(main())
