# -*- coding: utf-8 -*-
"""막차계산기 알림함의 '개선 소식'(검토안, 시연용): data/news.json

소식은 콘솔이 보여 주는 검토안에서만 만듦(시행된 변경이 아니므로 앱은 '검토안(시연용)'으로 표시):
  - 시간표 조정안(kind 'tt'): data/console_permit.json nt.<wd|he>.routes에서 출발 시각을 바꾼 운행이 있는 N버스 노선
    (daily = 1일 운행횟수, moved = 출발 시각을 바꾼 운행 수, 밤 유형별)
  - 신설 노선 권장안(kind 'new'): data/console_plans.json r2에서 콘솔 개선안 비교의 기본(+10대) 노선
    (hw = 배차간격(분), n = 차량 수, 정류소는 차고지에서 나가 돌아오는 한 바퀴)
관심 구간과 맞추려고 소식마다 지나는 행정동 순서(dirs, 방향마다)를 넣음. 행정동은 data/dong_grid.json(막차계산기 익명 기록 및 콘솔과 같은 체계).
앱은 관심 구간에 닿는 소식(등록한 경로에서 타는 노선이거나 출발 동 또는 도착 동을 지나는 노선)을 보여 주고, 탈 노선이거나 출발 동 → 도착 동 순서로 지나는 소식을 앞에 둠(js/account.js).

  python scripts/app/build_news.py            # 03_결과물/3단계_막차계산기/data/news.json
"""
import gzip
import json
import os
import sys
from datetime import datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
APP = os.path.join(ROOT, '03_결과물', '3단계_막차계산기')
DATA = os.path.join(APP, 'data')
R2_BUDGET = '10'          # 콘솔 개선안 비교의 기본(권장안 +10대), js/console_plans.js T.b와 같음


def load(name):
    p = os.path.join(DATA, name)
    if name.endswith('.gz'):
        with gzip.open(p, 'rt', encoding='utf-8') as f:
            return json.load(f)
    with open(p, encoding='utf-8') as f:
        return json.load(f)


class Grid:
    """data/dong_grid.json(행 단위 길이 부호화)을 풀어 씀. anonlog.js grid(), dongOf()와 같은 셈"""
    def __init__(self, g):
        self.g = g
        self.a = []
        for row in g['rows']:
            r = []
            for k in range(0, len(row), 2):
                r.extend([row[k]] * row[k + 1])
            self.a.append(r)

    def at(self, lon, lat):
        g = self.g
        i, j = int((lon - g['x0']) // g['dx']), int((lat - g['y0']) // g['dy'])
        if i < 0 or j < 0 or i >= g['w'] or j >= g['h']:
            return None
        k = self.a[j][i] if i < len(self.a[j]) else -1
        return g['codes'][k] if k >= 0 else None


def seq(grid, pts):
    """정류소 좌표(경도, 위도) 차례 → 행정동 차례(같은 동이 이어지면 하나로, 서울 밖은 뺌)"""
    out = []
    for lon, lat in pts:
        c = grid.at(lon, lat)
        if c and (not out or out[-1] != c):
            out.append(c)
    return out


def main():
    grid = Grid(load('dong_grid.json'))
    permit, plans, transit = load('console_permit.json'), load('console_plans.json'), load('transit.json.gz')
    st = transit['stops']
    dirs = {}
    for r in transit['routes']:
        if r.get('mode') == 'nbus':
            dirs.setdefault(r['line'], []).append(seq(grid, [(st[i][1], st[i][2]) for i in r['stops']]))
    items = []
    made = str(permit.get('made', ''))[:10]
    rows = {nt: {r['id']: r for r in permit['nt'][nt]['routes']} for nt in ('wd', 'he')}
    for line in sorted(set(rows['wd']) | set(rows['he']), key=lambda s: (len(s), s)):
        mv = {nt: rows[nt][line]['moved'] for nt in ('wd', 'he') if line in rows[nt]}
        if not any(mv.values()):
            continue
        if line not in dirs:
            print(f'[경고] {line}: transit.json.gz에 N버스 노선이 없어 뺌', file=sys.stderr)
            continue
        daily = {nt: rows[nt][line]['daily'][1] for nt in ('wd', 'he') if line in rows[nt]}
        items.append({'id': f'tt-{line}', 'kind': 'tt', 'date': made, 'line': line, 'daily': daily, 'moved': mv, 'dirs': dirs[line]})
    R = plans['r2']['routes']
    for k, b in enumerate(plans['r2']['budgets'][R2_BUDGET]['routes'], 1):
        r = R[b['cid']]
        s = seq(grid, [(x, y) for y, x, _ in r['stops']])     # stops = [위도, 경도, 이름], 차고지에서 한 바퀴
        items.append({'id': f'new-{b["cid"]}', 'kind': 'new', 'date': made, 'no': k, 'a': r['A'], 'b': r['B'], 'n': b['n'],
                      'hw': {'wd': b['hw'].get('평일'), 'he': b['hw'].get('휴일전날')}, 'dirs': [s]})
    out = {'v': 1, 'made': datetime.now().strftime('%Y-%m-%d %H:%M'), 'demo': True,
           'label': '검토안(시연용): 콘솔의 개선안이며 시행된 변경이 아님',
           'src': {'tt': 'console_permit.json nt.*.routes(moved > 0)', 'new': f'console_plans.json r2.budgets["{R2_BUDGET}"]',
                   'dong': 'dong_grid.json'},
           'items': items}
    p = os.path.join(DATA, 'news.json')
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{p}: 소식 {len(items)}개(시간표 {sum(1 for x in items if x["kind"] == "tt")}, 신설 {sum(1 for x in items if x["kind"] == "new")}), '
          f'{os.path.getsize(p):,}바이트')


if __name__ == '__main__':
    main()
