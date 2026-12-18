# -*- coding: utf-8 -*-
"""딥러닝 운행 신경망(nn_demand.py --target tt)용 패널: 구간 운행시간 밤 × 노드(구간 시작) × 시간

대상표 구간시간(TOPIS OA-21217, N노선 14개)에서 출발 정류소 노드 v의 구간(v → 다음 정류소) 시간별 평균 운행시간(초)을
밤 배열 TT[n,v,7](23,0~5시, 분 단위, 운행 없으면 NaN)로 만든다. 밤 정의 및 노드 순서는 build_panel.py와 같다.
사용: python build_tt_panel.py   출력: 02_가공데이터/딥러닝/패널/panel_tt_v1.npz (+ 구간 길이 m)
"""
import os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_panel as bp


def _atomic_savez(path, **arrays):
    """다른 작업이 읽는 중에 덮어써도 깨지지 않게: 임시 파일에 쓰고 이름을 바꿈"""
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        np.savez_compressed(f, **arrays)
    os.replace(tmp, path)


def main():
    R, rnames, nodes, stops, sidx, by_rs, turn = bp.nodes_from_routes()
    V = len(nodes)
    TT = np.full((bp.ND, V, 7), np.nan, np.float32)
    CNT = np.zeros((bp.ND, V, 7), np.float32)
    files = bp.target_files('구간시간')     # 주간 파일과 겹치는 API_* 날짜 줄은 뺌(두 번 세지 않게)
    t0 = time.time()
    for i, (f, drop) in enumerate(files):
        df = bp.read_target(f, drop)
        # 2022-04 두 주 파일의 열이 밀린 줄(기준 날짜 자리에 노선 ID가 있고 순서는 NaN)은 먼저 뺌
        okr = (pd.to_datetime(df['기준_날짜'].astype(str).str[:8], format='%Y%m%d', errors='coerce').notna()
               & df['출발_정류장_순서'].notna()).to_numpy()
        if not okr.all():
            bp.log(f'  [경고] {os.path.basename(f)}: 날짜나 순서가 깨진 줄 {int((~okr).sum())}개는 뺌')
            df = df[okr].reset_index(drop=True)
        di = bp.day_idx(df['기준_날짜'])
        v = bp.map_nodes(df, by_rs, '출발_정류장_ID', '출발_정류장_순서')
        for k, h in enumerate(bp.HN):
            col = f'운행시간_{h:02d}시'
            val = df[col].to_numpy(np.float32)
            n = bp.night_of(di, h, 'tt')   # TOPIS 기준 날짜 = 운행일(00~05시도 밤 di). 구간 운행시간은 04~05시 경계를 가릴 수 없어 승차 및 운행처럼 나누지 않음. 달력 규칙은 PANEL_NIGHT_RULE=cal
            okk = (n >= 0) & (n < bp.ND) & (v >= 0) & np.isfinite(val) & (val > 0)
            cur = TT[n[okk], v[okk], k]
            c = CNT[n[okk], v[okk], k]
            new = np.where(np.isnan(cur), val[okk] / 60.0, (cur * c + val[okk] / 60.0) / (c + 1))
            TT[n[okk], v[okk], k] = new
            CNT[n[okk], v[okk], k] = c + 1
        if i % 20 == 0:
            bp.log(f'  구간시간 {i + 1}/{len(files)} {os.path.basename(f)} ({time.time() - t0:.0f}초)')
    # 구간 길이(정류소 좌표 직선, m)
    xy = np.array([[n[3], n[4]] for n in nodes])
    route = np.array([n[0] for n in nodes]); seq = np.array([n[1] for n in nodes])
    length = np.zeros(V, np.float32)
    for ri in range(len(rnames)):
        idx = np.where(route == ri)[0]; idx = idx[np.argsort(seq[idx])]
        a = xy[idx]; b = np.roll(a, -1, 0)
        dx = (b[:, 0] - a[:, 0]) * 88_000; dy = (b[:, 1] - a[:, 1]) * 111_000
        length[idx] = np.sqrt(dx * dx + dy * dy)
    # 너무 튀는 값(구간 길이로 봐서 시속 2km 미만 또는 100km 초과)은 뺌
    spd = (length[None, :, None] / 1000) / np.maximum(TT / 60, 1e-6)
    bad = np.isfinite(TT) & ((spd < 2) | (spd > 100)) & (length[None, :, None] > 100)
    TT[bad] = np.nan
    fin = np.isfinite(TT)
    bp.log(f'구간시간 칸 {fin.sum():,} (튀는 값 {bad.sum():,} 뺌), 시간별 중앙값(분) '
           f'{[round(float(np.nanmedian(TT[:, :, k])), 2) for k in range(7)]}')
    _atomic_savez(os.path.join(bp.OUT, 'panel_tt_v1.npz'), TT=TT, CNT=CNT, length=length, night_rule=np.array(bp.NIGHT_RULE))
    bp.log(f'저장 {bp.OUT}/panel_tt_v1.npz, TOPIS 밤 규칙 {bp.NIGHT_RULE}')


if __name__ == '__main__':
    main()
