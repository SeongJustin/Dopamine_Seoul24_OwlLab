"""지금 N버스 망으로 못 가는 밤 수요(동→동) 재기 (밤 인구 가중 표본점)
- 망 평가기(rr_net)로 현행 14개 노선(배차 = out/validate_<밤>.csv의 현행 01~03시 간격)을 평가해 동 쌍마다 일반화 시간 GT를 구함
- un = 못 가는 수요량: GT가 벌점 상한(CAP)에 닿은(표본점 쌍 모두 못 가는) 동 쌍은 수요 w(대중교통 + 0.1 × 차량), 아니면 0
- 표본점: pts='pop'(밤 인구 가중, 기본) 또는 'unif'(동 안 고르게 뿌린 점): 둘 다 만들어 비교
결과: out/od_gap_<pop|unif>.csv (o, d, w, T, C, GT, un, o_nm, d_nm, night_type)
인구판: RR_POP(예: v2)이 있으면 pop 표본점을 그 인구판으로 읽고 결과를 out/od_gap_pop_<판>.csv에 씀(기본 v1 파일은 그대로 둠).
  RR_POP 없이 이미 있는 od_gap_pop.csv를 다시 쓰려 하면 멈춤(RR_ALLOW_V1_OVERWRITE=1이면 덮음)
사용: python3 rr_gap.py [pop|unif]   (새 인구: RR_POP=v2 OPT2_DATA=02_가공데이터/2단계_최적화_운행일 python scripts/rr/rr_gap.py pop)
"""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rrcfg
import rr_net as rn

PTS = sys.argv[1] if len(sys.argv) > 1 else 'pop'
OUTF = os.path.join(rrcfg.RRO, f"od_gap_{PTS}{rrcfg.POP_SFX if PTS == 'pop' else ''}.csv")
rrcfg.guard_v1([OUTF], 'rr_gap')
old = pd.read_csv(os.path.join(rrcfg.RRO, 'od_gap_current.csv'), dtype={'o': str, 'd': str})
nm = dict(zip(old.o, old.o_nm)); nm.update(dict(zip(old.d, old.d_nm)))
out = []
for nt in ('휴일전날', '평일'):
    v = pd.read_csv(os.path.join(rrcfg.RRO, f'validate_{nt}.csv'))
    hw = dict(zip(v.route, v.headway))
    data = rn.Data(nt, K=6, alpha=0.1, pts=PTS)
    routes = rn.current_routes(hw)
    net = rn.Net(data, routes)
    h = np.array([r['headway'] for r in routes])
    ev = rn.evaluate(net, h, detail=True)
    GT = np.asarray(ev['GT'], float)
    o = np.array(data.dongs)[data.od_o]; d = np.array(data.dongs)[data.od_d]
    un = np.where(GT >= rn.CAP - 1e-6, data.od_w, 0.0)
    df = pd.DataFrame({'o': o, 'd': d, 'w': data.od_w, 'T': data.od_T, 'C': data.od_C, 'GT': GT, 'un': un})
    df['o_nm'] = df.o.map(nm); df['d_nm'] = df.d.map(nm); df['night_type'] = nt
    out.append(df)
    top = df.groupby('o').un.sum().add(df.groupby('d').un.sum(), fill_value=0).sort_values(ascending=False).head(8)
    print(nt, PTS, f"J {ev['J']:,.0f} 평균 GT {ev['mean_GT']:.2f} 갈 수 있는 비율 {ev['served'] * 100:.1f}% | 못 가는 수요 {un.sum():,.0f} / {data.od_w.sum():,.0f}")
    print('  못 가는 수요 상위 동:', ', '.join(f'{nm.get(k, k)} {v:.0f}' for k, v in top.items()))
pd.concat(out).to_csv(OUTF, index=False, encoding='utf-8-sig')
print('저장', OUTF, '| 인구', rrcfg.POP or 'v1')
