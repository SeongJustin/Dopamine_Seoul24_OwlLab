"""평가기 보호 정하기 v6: 선택용 난수(3000~3039, 40벌), 변동 같게(eq) 및 첫차 전 도착 폭 30분과 10분 두 가지로 낸
'현행보다 나빠지는 노선'(평균 대기, 20분 초과, 승차 실패한 승객 및 꽉 찬 차 지나침)을 (노선, 운행 수)로 바꿔 data/v6_simguard_<밤유형>.json에 씀.
  현행 운행 수에서 걸리면 → 'tt'(그 노선은 현행 운행 수일 때 현행 시간표), 다른 운행 수에서 걸리면 → 'excl'(그 운행 수를 고르지 않음),
  막차 시각 변경안(goal_ext)의 곡선 점이 걸리면 → 'excl_ext'.
최종 평가(난수 1000~, 기본 std)와 따로. 사용: python3 v6_guard.py <평일|휴일전날> [--merge [--round <판 번호>]]
둘째 판부터(--merge): 앞 판 보호로 배분이 바뀌어 새로 고른 (노선, 운행 수)도 같은 선택용 난수로 확인해 더함.
  detail 줄 앞에 판 꼬리표 '판<n>'(n = --round, 없으면 앞 판 번호 + 1)을 붙임. 첫 판 줄은 꼬리표 없이 쓰고 둘째 판에서 '판1'을 붙임."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json
nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
MERGE = '--merge' in sys.argv          # 둘째 판부터: 앞 판 보호를 넣은 시나리오를 같은 선택용 난수로 다시 본 결과를 앞 결과에 더함
ROUND = int(sys.argv[sys.argv.index('--round') + 1]) if '--round' in sys.argv else None   # 이번 판 번호(detail 줄 꼬리표)
D, L = opt2cfg.DATA, opt2cfg.LOGS
base = json.load(open(f"{D}/scen_v6_base_{nt}.json", encoding='utf-8'))
n0 = {rt: len(v) for rt, v in base.items()}
out = {'tt': set(), 'excl': {}, 'excl_ext': {}, 'detail': []}
if MERGE:
    old = json.load(open(f"{D}/v6_simguard_{nt}.json", encoding='utf-8'))
    out['tt'] = set(old['tt']); out['excl'] = {rt: set(v) for rt, v in old['excl'].items()}
    out['excl_ext'] = {rt: set(v) for rt, v in old.get('excl_ext', {}).items()}
    out['detail'] = [d if str(d[0]).startswith('판') else ['판1'] + d for d in old['detail']]   # 꼬리표 없는 줄 = 첫 판
    if ROUND is None:
        ROUND = 1 + max([int(str(d[0])[1:]) for d in out['detail']] or [1])
ext_rts = set()
try:
    gx = json.load(open(f"{D}/scen_v6_goal_ext_{nt}.json", encoding='utf-8'))
    gg = json.load(open(f"{D}/scen_v6_goal_{nt}.json", encoding='utf-8'))
    ext_rts = {rt for rt in gx if gx[rt] != gg[rt]}
except FileNotFoundError:
    pass
for sfx in ('_s3000_eq', '_lead10_s3000_eq'):
    w = json.load(open(f"{L}/eval_v6_worse_{nt}{sfx}.json", encoding='utf-8'))
    for k in ('0.25', '0.5'):
        for x in w.get(k, {}).get('worse', []):
            nm, rt = x[0], x[1]
            sc = json.load(open(f"{D}/scen_v6_{nm}_{nt}.json", encoding='utf-8'))
            n = len(sc[rt])
            out['detail'].append(([f'판{ROUND}'] if MERGE else []) + [sfx, k] + list(x) + [n])
            if nm == 'goal_ext' and rt in ext_rts:
                out['excl_ext'].setdefault(rt, set()).add(n)
            elif n == n0[rt]:
                out['tt'].add(rt)
            else:
                out['excl'].setdefault(rt, set()).add(n)
if MERGE:                                         # 이번 판에서 새로 더해진 보호 수(0이면 판을 멈춤)
    n_old = len(old['tt']) + sum(len(v) for v in old['excl'].values()) + sum(len(v) for v in old.get('excl_ext', {}).values())
    n_new = len(out['tt']) + sum(len(v) for v in out['excl'].values()) + sum(len(v) for v in out['excl_ext'].values())
    print('NEW', n_new - n_old)
res = {'tt': sorted(out['tt']), 'excl': {rt: sorted(v) for rt, v in out['excl'].items()},
       'excl_ext': {rt: sorted(v) for rt, v in out['excl_ext'].items()}, 'detail': out['detail']}
json.dump(res, open(f"{D}/v6_simguard_{nt}.json", 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(nt, '평가기 보호(선택용 난수, eq, 폭 30/10분): 현행 시간표', res['tt'], '/ 고르지 않는 운행 수', res['excl'], '/ 막차 변경안에서 뺀 n', res['excl_ext'])
for d in res['detail']:
    print(' ', d)
