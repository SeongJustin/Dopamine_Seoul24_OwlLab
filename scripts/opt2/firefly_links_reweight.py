# -*- coding: utf-8 -*-
"""반딧불이 연결 파일(firefly_links_<he|wd>.json)의 흐름 무게만 다른 정류소 승차 자료로 다시 셈

firefly_links.py는 연결마다 흐름 = X × (그 N노선 그 정류소 밤새 승차 ÷ 모든 연결의 합)으로 나눔(stop_hour.parquet의 board).
그 파일을 다시 만들면 반딧불이 정류소 목록 및 실제 운행 재구성(가장 최근 밤)까지 바뀌므로, 연결 및 도착 시각은 그대로 두고
승차 무게만 다시 셈. links를 만들 때 쓴 stop_hour로 돌리면 입력 파일과 같아야 함(--check).
  --links-dir  다시 셀 firefly_links_*.json 폴더   --stop-hour  무게를 셀 stop_hour.parquet   --out-dir  쓸 폴더(--check면 쓰지 않음)
"""
import argparse
import copy
import json
import os

import numpy as np
import pandas as pd

NT = {'he': '휴일전날', 'wd': '평일'}


def reweight(links, sh, nt):
    X = float(links['meta']['pax_per_trip'])
    bsum = sh[sh.ntype == nt].groupby(['route', 'seq']).board.sum()
    keys = [(g['route'], int(ib)) for g in links['groups'] for ib in g['ib']]
    w = np.array([float(bsum.get((rt, ib + 1), 0.0)) for rt, ib in keys])
    w = w / w.sum() if w.sum() > 0 else np.full(len(keys), 1.0 / len(keys))
    out = copy.deepcopy(links)
    j = 0
    for g in out['groups']:
        n = len(g['ib'])
        for kk in range(len(g['F'])):
            g['F'][kk] = [round(X * float(x), 6) for x in w[j:j + n]]
        j += n
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--links-dir', required=True)
    ap.add_argument('--stop-hour', required=True)
    ap.add_argument('--out-dir')
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    sh = pd.read_parquet(a.stop_hour)
    for key, nt in NT.items():
        old = json.load(open(os.path.join(a.links_dir, f'firefly_links_{key}.json'), encoding='utf-8'))
        new = reweight(old, sh, nt)
        fo = np.array([f for g in old['groups'] for f in g['F'][0]])
        fn = np.array([f for g in new['groups'] for f in g['F'][0]])
        byr_o = {g['route']: sum(g['F'][0]) for g in old['groups']}
        byr_n = {g['route']: sum(g['F'][0]) for g in new['groups']}
        top = sorted(byr_o, key=lambda r: -abs(byr_n[r] - byr_o[r]))[:4]
        print(f'[{nt}] 연결 {len(fo)}, 1회 흐름 합 {fo.sum():.3f} → {fn.sum():.3f}, 연결 흐름 |차| 최대 {np.abs(fn - fo).max():.4f}명, '
              f'이동한 흐름 비율 {50 * np.abs(fn - fo).sum() / max(fo.sum(), 1e-9):.1f}%, 노선별(1회): ' + ', '.join(f'{r} {byr_o[r]:.2f}→{byr_n[r]:.2f}' for r in top))
        if a.check:
            print('   검산(입력 파일의 승차 자료로 다시 계산하면 입력 파일과 같아야 함):', '같음' if np.abs(fn - fo).max() < 1e-6 else '다름')
        elif a.out_dir:
            os.makedirs(a.out_dir, exist_ok=True)
            new['meta']['note'] = new['meta'].get('note', '') + f', 승차 무게를 {os.path.basename(a.stop_hour)}로 다시 셈(firefly_links_reweight.py)'
            p = os.path.join(a.out_dir, f'firefly_links_{key}.json')
            json.dump(new, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
            print('   ->', p)


if __name__ == '__main__':
    main()
