"""최종 안 거점 기다리기: final_rank.py가 고른 상위 안(final_pick_<tag>.json)마다 거점 기다리기 순서(칸 훑기 → 칸 다듬기 → 새 밤 확인)를 돌림

순서: 칸 훑기(hold_hub_scan) → 칸 다듬기(hold_cell_refine) → 새 밤 확인(hold_holdout, k 0.25 및 --n벌)
  시간표는 OPT2_HOLD_SCEN=<고른 안>. 정책 표 시드는 --tables(기본 1,2: 둘 다): 시간표 및 밤 유형마다 나은 시드가 다를 수 있어
  표마다 따로 돌리고 표에 R1, R2 및 sel0을 나란히 적음.
  새 밤 확인은 --hold-seed0(기본 71000)부터: 표 시드를 고를 때 쓴 9000~과 겹치지 않게. 결과 이름 끝에 _s<seed0>.
이어 돌기: 단계마다 끝나면 <OPT2_LOGS>/final_hold_<tag>__<안>__s<표>__<단계>.done을 남기고, 다시 돌리면 끝난 단계는 건너뜀.
  새 밤 확인 결과가 이미 있는 (안, 표)는 통째로 건너뜀.
사용: python scripts/opt2/final_hold.py <wd|he> [--tag final_<밤>] [--top 2] [--tables 1,2] [--workers 5] [--n 1600] [--hold-seed0 71000] [--small]
  --small: 아주 작게(밤 2벌 및 옮기기 2번) 흐름만 시험(결과 이름은 n2)
  칸 훑기에서 개선되는 칸이 하나도 없으면(칸 다듬기가 'ΔJ < 0인 칸이 없음'으로 멈춤) 그 (안, 표)는 기다리기 없음으로 적고 다음으로 감(실패 아님).
출력: <OPT2_LOGS>/final_hold_<tag>.md + 각 단계의 원래 출력
"""
import os, sys, time, json, argparse, subprocess

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg

HERE = os.path.dirname(os.path.abspath(__file__))
L = opt2cfg.LOGS
NT = {'he': '휴일전날', 'wd': '평일'}


def headline(p):
    """hold_holdout md에서 'sel0 − none', 'R1 − none', 'R2 − none' 줄의 첫 숫자 칸"""
    out = []
    if os.path.exists(p):
        for ln in open(p, encoding='utf-8'):
            c = [x.strip() for x in ln.split('|')]
            if len(c) > 2 and c[1] in ('sel0 − none', 'R1 − none', 'R2 − none'):
                out.append(f'{c[1].split(" ")[0]} {c[2]}')
    return ', '.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('night', choices=['he', 'wd'])
    ap.add_argument('--tag', default='')
    ap.add_argument('--top', type=int, default=2)
    ap.add_argument('--tables', default='1,2')
    ap.add_argument('--workers', type=int, default=5)
    ap.add_argument('--n', type=int, default=1600)
    ap.add_argument('--hold-seed0', type=int, default=71000)
    ap.add_argument('--small', action='store_true')
    a = ap.parse_args()
    nt, tag = NT[a.night], a.tag or f'final_{a.night}'
    pk = os.path.join(L, f'final_pick_{tag}.json')
    if not os.path.exists(pk):
        print('[오류] 고른 안 파일이 없음(final_rank가 안 돌았거나 실패):', pk, flush=True)
        return 2
    picks = json.load(open(pk, encoding='utf-8'))['picks'][:a.top]
    tables = [int(x) for x in a.tables.split(',') if x]
    n = 2 if a.small else a.n
    W = str(a.workers)
    sm = {'scan': ['--n-search', '2', '--n', '2'], 'refine': ['--n-search', '2', '--n', '2', '--max-moves', '2'],
          'holdout': []} if a.small else {'scan': [], 'refine': [], 'holdout': []}
    md = [f'# 최종 안 거점 기다리기: {nt}, {time.strftime("%Y-%m-%d %H:%M")}' + (', [작게 시험]' if a.small else ''), '',
          f'- 고른 안(`final_pick_{tag}.json`): {", ".join(picks) or "(없음)"}, 정책 표 시드 {", ".join(f"s{t}" for t in tables)}, '
          f'새 밤 {n}벌(seed0 {a.hold_seed0}, 표를 고를 때 안 쓴 밤), 작업 프로세스 {W}',
          '', '| 안 | 표 | 단계 | 결과 | 걸린 분 |', '|---|---|---|---|---|']
    mdp = os.path.join(L, f'final_hold_{tag}' + ('' if tables == [1, 2] else '_t' + ''.join(map(str, tables))) + '.md')   # --tables를 나눠 돌리면 결과 파일 이름이 달라짐
    bad = 0
    for p in picks:
        for ts in tables:
            tab = f'holds_rl2_goal_{nt}_cem_warm_st_base+nov+dlnn_s{ts}_h5'
            pol = f'goal_{nt}_' + tab[len('holds_rl2_'):] + f'_on_{p}'
            htag = f'{pol}_k0.25_n{n}_s{a.hold_seed0}'
            out_h = os.path.join(L, f'hold_holdout_{htag}.md')
            if os.path.exists(out_h):
                md.append(f'| {p} | s{ts} | 전부 | 이미 있음, 건너뜀: {headline(out_h)} | 0 |')
                open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
                continue
            env = dict(os.environ, OPT2_HOLD_SCEN=p)
            steps = [('scan', 'hold_hub_scan.py', [a.night, '--table', tab, '--workers', W] + sm['scan']),
                     ('refine', 'hold_cell_refine.py', [a.night, '--table', tab, '--workers', W] + sm['refine']),
                     ('holdout', 'hold_holdout.py', [a.night, '--table', tab, '--n', str(n), '--workers', W, '--policy-from', pol,
                                                     '--seed0', str(a.hold_seed0), '--tag', htag] + sm['holdout'])]
            for st, sc, args in steps:
                mk = os.path.join(L, f'final_hold_{tag}__{p}__s{ts}__{st}' + ('_small' if a.small else '') + '.done')
                if os.path.exists(mk):
                    if 'no_gain' in open(mk, encoding='utf-8').read():
                        md.append(f'| {p} | s{ts} | {st} | 전에 끝남: 개선되는 칸이 없어 기다리기를 붙이지 않음 | 0 |')
                        break
                    md.append(f'| {p} | s{ts} | {st} | 전에 끝남: 건너뜀 | 0 |')
                    continue
                print(f'[{time.strftime("%H:%M")}] {p}, s{ts}, {st} 시작', flush=True)
                t0 = time.time()
                pr = subprocess.Popen([sys.executable, os.path.join(HERE, sc)] + args, env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
                tail = []
                for ln in pr.stdout:
                    print(ln, end='', flush=True)
                    tail = (tail + [ln.strip()])[-30:]
                rc = pr.wait()
                m = (time.time() - t0) / 60
                if rc != 0 and st == 'refine' and any('ΔJ < 0인 칸이 없음' in x for x in tail):
                    md.append(f'| {p} | s{ts} | {st} | 칸 훑기에서 개선되는 칸이 없음: 기다리기를 붙이지 않음(정상 결과) | {m:.1f} |')
                    open(mk, 'w', encoding='utf-8').write(time.strftime('%Y-%m-%d %H:%M') + ' no_gain\n')
                    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
                    break
                if rc != 0:
                    md.append(f'| {p} | s{ts} | {st} | **실패**(종료 코드 {rc}): 이 (안, 표)는 여기서 멈춤 | {m:.1f} |')
                    bad += 1
                    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
                    break
                open(mk, 'w', encoding='utf-8').write(time.strftime('%Y-%m-%d %H:%M') + '\n')
                md.append(f'| {p} | s{ts} | {st} | 정상' + (f': {headline(out_h)}' if st == 'holdout' else '') + f' | {m:.1f} |')
                open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print('끝, 실패', bad, flush=True)
    return 1 if bad or not picks else 0


if __name__ == '__main__':
    sys.exit(main())
