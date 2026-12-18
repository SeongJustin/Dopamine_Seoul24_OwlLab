"""반딧불이01 → N버스 갈아타기 대기 (서울시 발표 시간표 가정)

반딧불이01(노선 ID 113000009, 정류소 64곳, 강남역 → 홍대입구역 회차 → 강남역)의 각 정류소에서 내려
걸어서 갈 수 있는 N버스 정류소(직선 300m 안)로 옮겨 탈 때, 다음 N버스까지 기다리는 시간을 노선 및 방향별로 셈.
반딧불이 시간표(가정, 서울시 11/26 발표): 강남역 출발 23:20 ~ 02:10, 하루 8회(간격을 고르게 약 24.3분), 왕복 200분.
  정류소별 도착 시각은 왕복 200분을 정류소 사이 거리에 비례해 나눔.
N버스: 시나리오(현행, 시간표만, 목표 우선 및 공동 탐색 결과)의 계획 통과 시각(sim.plan_passes, 구간 시간 중앙값 × 노선 보정).
걷기: 직선거리 ÷ 1.2m/s + 1분(건너기 및 찾기).
<OPT2_LOGS>/firefly_tt_<밤>.csv(firefly_tt.py, 실제 운행 재구성)이 있으면 가장 최근 밤의 실제 출발 및 정류소 통과 시각을 씀.
결과: <OPT2_LOGS>/firefly_xfer_<밤>.csv(정류소, 노선, 방향 및 회차별 대기), <OPT2_LOGS>/firefly_xfer_요약.txt
사용: python scripts/opt2/firefly_xfer.py [he wd]
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import glob, json, math
import numpy as np, pandas as pd
import sim

ROOT = opt2cfg.ROOT
D = opt2cfg.DATA
L = opt2cfg.LOGS
FIRST, LAST, NTRIP, ROUND = -40.0, 130.0, 8, 200.0       # 밤 분(0 = 자정): 23:20, 02:10 / 8회 / 왕복 200분
WALK_MAX, WALK_V, WALK_ADD = 300.0, 1.2, 1.0
SCEN = [('현행', 'v6_base'), ('시간표만', 'v6_tt'), ('목표 우선', 'v6_goal'), ('공동 탐색(기본)', 'v6_jointg_tt')]
HUBS = {'강남': ('강남',), '고속터미널, 반포': ('고속터미널', '반포대교'), '서울역': ('서울역',), '명동, 회현': ('명동', '회현'),
        'DDP, 동대문': ('동대문역사문화공원',), '을지로': ('을지로',), '광화문, 시청': ('광화문', '청계광장', '시청'),
        '신촌, 이대': ('신촌', '이대'), '홍대': ('홍대입구',)}


def hav(x1, y1, x2, y2):
    R = 6371000.0
    p1, p2 = math.radians(y1), math.radians(y2)
    dp, dl = p2 - p1, math.radians(x2 - x1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def hm(t):
    t = t % 1440
    return f'{int(t // 60):02d}:{int(round(t % 60)) % 60:02d}'


def load_ff():
    fs = sorted(glob.glob(f"{ROOT}/01_원천데이터/실시간_반딧불이로그/노선정보_*/정류소_*.csv"))
    if not fs:
        raise SystemExit('반딧불이 정류소 목록이 없습니다(firefly_logger.py를 먼저 돌려야 함).')
    f = pd.read_csv(fs[-1], encoding='utf-8-sig').drop_duplicates('seq').sort_values('seq').reset_index(drop=True)   # 기록기를 같은 날 두 번 켜면 목록이 두 번 붙어 있어 겹친 줄을 뺌
    xs, ys = f['gpsX'].astype(float).values, f['gpsY'].astype(float).values
    straight = np.r_[0.0, [hav(xs[i - 1], ys[i - 1], xs[i], ys[i]) for i in range(1, len(f))]]
    sect = pd.to_numeric(f.get('fullSectDist', pd.Series([np.nan] * len(f))), errors='coerce').fillna(0).values
    # fullSectDist가 '앞 정류소 → 이 정류소' 거리로 보이고 합이 40~60km면 그것을, 아니면 직선거리를 씀
    use = sect if 40000 <= sect.sum() <= 60000 else straight
    cum = np.cumsum(use)
    f['cum_m'] = cum
    f['frac'] = cum / cum[-1]
    return f, fs[-1], ('fullSectDist' if use is sect else '직선거리'), float(cum[-1])


def load_act():
    fs = sorted(glob.glob(f"{L}/firefly_tt_*.csv"))
    if not fs:
        return None, None
    T = pd.read_csv(fs[-1], encoding='utf-8-sig')
    act = {int(k): dict(zip(g.seq.astype(int), g.t.astype(float))) for k, g in T.groupby('trip')}
    act = {k: v for k, v in act.items() if 1 in v}
    return (act if act else None), os.path.basename(fs[-1])


def arr_of(act, k, seq, d0, frac):
    if act is not None:
        tt = act[sorted(act)[k]]
        if seq in tt:
            return tt[seq]
        qs = sorted(tt)
        lo = max([q for q in qs if q < seq], default=None)
        hi = min([q for q in qs if q > seq], default=None)
        if lo is not None and hi is not None:
            return tt[lo] + (tt[hi] - tt[lo]) * (seq - lo) / (hi - lo)
    return d0 + ROUND * frac


def main(nts):
    ff, ffpath, dsrc, total_m = load_ff()
    act, actname = load_act()
    deps = ([act[k][1] for k in sorted(act)] if act is not None
            else [FIRST + k * (LAST - FIRST) / (NTRIP - 1) for k in range(NTRIP)])
    routes = json.load(open(f"{D}/routes.json", encoding='utf-8'))
    lines = [f'반딧불이 정류소 {len(ff)}곳 ({os.path.basename(ffpath)}), 거리 {dsrc} 합 {total_m / 1000:.1f}km, '
             + (f'실제 운행({actname}) 출발 ' if act is not None else '발표 시간표 가정 출발 ') + ', '.join(hm(d) for d in deps)]
    # 반딧불이 정류소마다 300m 안 N버스 정류소(노선 및 방향별 가장 가까운 곳)
    pairs = []
    for _, s in ff.iterrows():
        if '가상' in str(s['stationNm']):
            continue
        for rt, info in routes.items():
            best = {}
            for i, st in enumerate(info['stops']):
                d = hav(float(s['gpsX']), float(s['gpsY']), st['x'], st['y'])
                if d <= WALK_MAX:
                    key = st.get('dir', '')
                    if key not in best or d < best[key][1]:
                        best[key] = (i, d, st['nm'])
            for dr, (i, d, nm) in best.items():
                pairs.append({'ff_seq': int(s['seq']), 'ff_stop': s['stationNm'], 'ff_frac': float(s['frac']), 'route': rt,
                              'dir': dr, 'n_idx': i, 'n_stop': nm, 'dist_m': round(d), 'walk_min': round(d / WALK_V / 60 + WALK_ADD, 2)})
    P = pd.DataFrame(pairs)
    lines.append(f'걸어서 갈 수 있는 (반딧불이 정류소, N노선, 방향) 짝 {len(P)}개, N노선 {P.route.nunique()}개, 반딧불이 정류소 {P.ff_seq.nunique()}곳')
    out = []
    for nt in nts:
        nt = {'he': '휴일전날', 'wd': '평일'}.get(nt, nt)
        net = sim.Net(nt, speed=True)
        for lab, stem in SCEN:
            fn = f"{D}/scen_{stem}_{nt}.json"
            if not os.path.exists(fn):
                continue
            sc = json.load(open(fn, encoding='utf-8'))
            times = {}
            for rt, runs in sc.items():
                ps = sim.plan_passes(net, rt, [tuple(x) for x in runs])
                N = net.r[rt]['N']
                tt = [[] for _ in range(N)]
                for seq, tm in ps:
                    for q, t in zip(seq[:-1], tm[:-1]):
                        tt[int(q)].append(float(t))
                times[rt] = [np.sort(np.array(v)) for v in tt]
            for _, p in P.iterrows():
                if p.route not in times:
                    continue
                T = times[p.route][int(p.n_idx)]
                for k, d0 in enumerate(deps):
                    arr = arr_of(act, k, int(p.ff_seq), d0, p.ff_frac)
                    ready = arr + p.walk_min
                    nx = T[T >= ready]
                    w = float(nx[0] - ready) if len(nx) else np.nan
                    out.append({'night': nt, 'scenario': lab, 'trip': k + 1, 'ff_dep': hm(d0), 'ff_seq': p.ff_seq, 'ff_stop': p.ff_stop,
                                'ff_arr': hm(arr), 'route': p.route, 'dir': p.dir, 'n_stop': p.n_stop, 'dist_m': p.dist_m,
                                'walk_min': p.walk_min, 'wait_min': None if np.isnan(w) else round(w, 1),
                                'n_dep': None if np.isnan(w) else hm(nx[0])})
    O = pd.DataFrame(out)
    for nt, g in O.groupby('night'):
        g.to_csv(f"{L}/firefly_xfer_{nt}.csv", index=False, encoding='utf-8-sig')
        lines.append(f'\n[{nt}] 반딧불이에서 내려 N버스로 갈아탈 때 대기(분): 짝과 회차 모두, N버스가 이미 끊긴 경우는 따로')
        for lab, h in g.groupby('scenario', sort=False):
            w = h['wait_min'].dropna()
            lines.append(f'  {lab}: 평균 {w.mean():.1f}, 중앙 {w.median():.1f}, 10분 이하 {(w <= 10).mean() * 100:.0f}%, '
                         f'20분 넘음 {(w > 20).mean() * 100:.0f}%, 끊김 {h["wait_min"].isna().mean() * 100:.0f}% (건수 {len(h)})')
        base = g[g.scenario == '현행']
        lines.append(f'  거점별(현행 시간표): 갈아탈 수 있는 N노선, 평균 대기, 10분 이하 비율')
        for hub, keys in HUBS.items():
            h = base[base.ff_stop.astype(str).apply(lambda s: any(k in s for k in keys))]
            if len(h) == 0:
                continue
            w = h['wait_min'].dropna()
            rts = sorted(h.route.unique())
            lines.append(f'    {hub}: {", ".join(rts)}, {w.mean():.1f}분, {(w <= 10).mean() * 100:.0f}%')
    txt = '\n'.join(lines)
    open(f"{L}/firefly_xfer_요약.txt", 'w', encoding='utf-8').write(txt + '\n')
    print(txt)


if __name__ == '__main__':
    args = sys.argv[1:]
    if '--extra' in args:                              # 더 견줄 안(쉼표로 여럿, 예: v6_jointgff_tt): data/scen_<안>_<밤>.json
        i = args.index('--extra')
        SCEN.extend((x, x) for x in args[i + 1].split(',') if x)
        del args[i:i + 2]
    main(args or ['he', 'wd'])
