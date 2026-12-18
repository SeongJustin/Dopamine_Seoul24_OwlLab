# 행정동 찾기 칸(dong_grid.json): 막차계산기 익명 검색 기록(js/anonlog.js)이 출발 및 도착 좌표를 행정동 코드로 바꿀 때 씀
# 사용: python build_dong_grid.py [console.json] [out.json]   (기본: ../data/console.json → ../data/dong_grid.json, 몇 초)
# - 동 경계는 콘솔과 같은 data/console.json의 dongs(행정동 코드 c, 이름 n 및 경계 g)를 씀 → 기록의 동 코드가 콘솔의 동 코드와 같음.
# - 경도 0.0005° × 위도 0.0005°(약 44m × 55m, 환경 변수 DONG_STEP) 칸의 가운데 점이 든 동을 그 칸의 동으로 봄(경계에서 칸 반쯤 어긋날 수 있음).
# - 줄마다 [동 번호, 칸 수, …] 런 길이로 적음(동 번호 -1 = 서울 밖).
# 점검: 무작위 점 2만 개를 칸 값과 경계 다각형 직접 판정으로 비교해 맞은 비율을 찍음.
import json, math, os, sys, time
import numpy as np
from matplotlib.path import Path

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, '..', 'data', 'console.json')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, '..', 'data', 'dong_grid.json')
STEP = float(os.environ.get('DONG_STEP', '0.0005'))

C = json.load(open(SRC, encoding='utf-8'))
dongs = C['dongs']
xs = [p[0] for d in dongs for poly in d['g'] for p in poly[0]]
ys = [p[1] for d in dongs for poly in d['g'] for p in poly[0]]
x0, y0 = math.floor(min(xs) / STEP) * STEP, math.floor(min(ys) / STEP) * STEP
W, H = int(math.ceil((max(xs) - x0) / STEP)) + 1, int(math.ceil((max(ys) - y0) / STEP)) + 1
cx = x0 + (np.arange(W) + 0.5) * STEP
cy = y0 + (np.arange(H) + 0.5) * STEP


def inside(d, px, py):
    """점들이 동 d 안에 있는지(바깥 고리 안 및 구멍 밖, 여러 조각이면 하나라도)"""
    pts = np.c_[px, py]
    ok = np.zeros(len(px), bool)
    for poly in d['g']:
        a = Path(np.asarray(poly[0])).contains_points(pts)
        for hole in poly[1:]:
            a &= ~Path(np.asarray(hole)).contains_points(pts)
        ok |= a
    return ok


grid = np.full((H, W), -1, np.int16)
for k, d in enumerate(dongs):
    ring = np.asarray([p for poly in d['g'] for p in poly[0]])
    i0, i1 = np.searchsorted(cx, ring[:, 0].min()), np.searchsorted(cx, ring[:, 0].max())
    j0, j1 = np.searchsorted(cy, ring[:, 1].min()), np.searchsorted(cy, ring[:, 1].max())
    if i1 <= i0 or j1 <= j0:
        continue
    gx, gy = np.meshgrid(cx[i0:i1], cy[j0:j1])
    m = inside(d, gx.ravel(), gy.ravel()).reshape(gx.shape)
    sub = grid[j0:j1, i0:i1]
    sub[(sub < 0) & m] = k                       # 겹치면 먼저 든 동

rows = []
for j in range(H):
    r, run = grid[j], []
    s = 0
    while s < W:
        e = s
        while e < W and r[e] == r[s]:
            e += 1
        run += [int(r[s]), e - s]
        s = e
    rows.append(run)
empty = [k for k in range(len(dongs)) if not (grid == k).any()]

# 점검: 무작위 점(서울 경계 상자 안)을 칸 값과 직접 판정으로 비교
rng = np.random.default_rng(7)
px, py = rng.uniform(x0, x0 + W * STEP, 20000), rng.uniform(y0, y0 + H * STEP, 20000)
truth = np.full(len(px), -1)
for k, d in enumerate(dongs):
    hit = inside(d, px, py) & (truth < 0)
    truth[hit] = k
gi = np.minimum(((px - x0) / STEP).astype(int), W - 1)
gj = np.minimum(((py - y0) / STEP).astype(int), H - 1)
pred = grid[gj, gi]
inS = truth >= 0
acc = float((pred[inS] == truth[inS]).mean())
out = {'v': 1, 'made': time.strftime('%Y-%m-%d %H:%M'), 'src': '행정동 경계: 통계청 SGIS(vuski/admdongkor, CC BY 4.0), data/console.json과 같은 경계',
       'x0': round(x0, 6), 'y0': round(y0, 6), 'dx': STEP, 'dy': STEP, 'w': W, 'h': H,
       'codes': [d['c'] for d in dongs], 'names': [d['n'] for d in dongs], 'rows': rows}
tmp = OUT + '.tmp'
json.dump(out, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
os.replace(tmp, OUT)
print(f'동 {len(dongs)}개, 칸 {W}×{H}, 런 {sum(len(r) for r in rows) // 2:,}개, 칸이 하나도 없는 동 {len(empty)}개 {[dongs[k]["n"] for k in empty]}')
print(f'점검: 서울 안 무작위 점 {int(inS.sum()):,}개 중 칸 값이 맞은 비율 {acc * 100:.2f}%, 서울 밖인데 칸이 동을 준 점 {int(((pred >= 0) & ~inS).sum())}개')
print('→', OUT, round(os.path.getsize(OUT) / 1e3), 'KB')
