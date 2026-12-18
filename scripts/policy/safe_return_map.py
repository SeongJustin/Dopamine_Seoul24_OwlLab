# -*- coding: utf-8 -*-
"""safe_return.py 지도 그리기"""
import numpy as np
import pandas as pd
import shapely

# 안전지수 백분위 구간(하위 → 상위)과 색: 파랑 한 색 계열, 진할수록 시설이 적다(색각 이상에서도 순서가 보이는 색)
BINS = [0, 0.10, 0.30, 0.50, 0.70, 1.0]
RAMP = ['#0e3d7e', '#1b64be', '#257de0', '#519ced', '#84b9f3']
BIN_LABEL = ['하위 10% (가장 적음)', '하위 10~30%', '30~50%', '50~70%', '상위 30% (많음)']
INK, INK2, LINE = '#191919', '#666666', '#c2c2c2'


def draw_map(S, base, names, polys, thin_txt, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import patheffects as pe
    from matplotlib.lines import Line2D
    # Noto Sans KR은 가변 글꼴(굵기 100으로만 잡힘)이라 맑은 고딕(보통, 굵게)을 쓴다
    plt.rcParams['font.family'] = ['Malgun Gothic', 'NanumGothic', 'sans-serif']
    plt.rcParams['axes.unicode_minus'] = False
    fig, ax = plt.subplots(figsize=(11, 10.2), dpi=170)
    for poly in polys:
        for gpart in shapely.get_parts(poly):
            if gpart.geom_type == 'Polygon':
                x, y = gpart.exterior.xy
                ax.plot(x, y, color=LINE, lw=0.6, zorder=1)
    for nm, poly in zip(names, polys):
        pt = shapely.point_on_surface(poly)
        ax.text(pt.x, pt.y, nm, color=INK2, fontsize=7.5, ha='center', va='center', zorder=4,
                path_effects=[pe.withStroke(linewidth=2.2, foreground='white')])
    cls = pd.cut(base['spct'], BINS, labels=False, include_lowest=True)
    col = np.array([RAMP[int(c)] if pd.notna(c) else LINE for c in cls])
    size = 2 + 1.1 * S['n14'].to_numpy()
    order = np.argsort(-S['n14'].to_numpy(), kind='stable')
    x, y = S['tx'].to_numpy(), S['ty'].to_numpy()
    ax.scatter(x[order], y[order], s=size[order], c=col[order], edgecolors='white', linewidths=0.35, zorder=3)
    x0, y0, x1, y1 = shapely.total_bounds(polys)
    ax.set_xlim(x0 - 600, x1 + 600)
    ax.set_ylim(y0 - 600, y1 + 600)
    ax.set_aspect('equal')
    ax.set_axis_off()
    # 상위 30 번호: 겹치지 않는 자리를 차례로 찾는다
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    placed = []
    cands = [(8, 8), (8, -9), (-9, 8), (-9, -9), (12, 0), (-13, 0), (0, 12), (0, -13),
             (17, 13), (17, -14), (-18, 13), (-18, -14), (24, 0), (-25, 0), (0, 21), (0, -22),
             (26, 18), (26, -19), (-27, 18), (-27, -19), (34, 0), (-35, 0)]
    top = base['rank'][base['rank'] <= 30].sort_values()
    for i, rk in top.items():
        kw = dict(textcoords='offset points', fontsize=8.5, fontweight='bold', color=INK, ha='center', va='center',
                  zorder=6, path_effects=[pe.withStroke(linewidth=2.4, foreground='white')])
        t = None
        for dx, dy in cands:
            arrow = dict(arrowstyle='-', color=INK2, lw=0.7, shrinkA=0, shrinkB=1.5) if max(abs(dx), abs(dy)) > 12 else None
            t = ax.annotate(str(int(rk)), (x[i], y[i]), xytext=(dx, dy), arrowprops=arrow, **kw)
            bb = t.get_window_extent(rend).expanded(1.15, 1.2)
            if not any(bb.overlaps(o) for o in placed):
                placed.append(bb)
                break
            t.remove()
            t = None
        if t is None:   # 자리가 없으면 첫 자리에 둔다
            ax.annotate(str(int(rk)), (x[i], y[i]), xytext=cands[0], **kw)
    h1 = [Line2D([0], [0], marker='o', ls='', markersize=8, markerfacecolor=c, markeredgecolor='white', label=l)
          for c, l in zip(RAMP, BIN_LABEL)]
    h1.append(Line2D([0], [0], marker='o', ls='', markersize=8, markerfacecolor=LINE, markeredgecolor='white',
                     label='층 2개 미만(계산 안 함)'))
    lg1 = ax.legend(handles=h1, loc='upper left', title='색: 안전지수 순위\n(250 m 안 CCTV, 보안등, 비상벨)',
                    fontsize=8, title_fontsize=8.5, frameon=False, labelcolor=INK2, alignment='left')
    lg1.get_title().set_color(INK2)
    ax.add_artist(lg1)
    h2 = [Line2D([0], [0], marker='o', ls='', markersize=np.sqrt(2 + 1.1 * v), markerfacecolor='#9c9c9c',
                 markeredgecolor='white', label=f'{v}명') for v in (10, 50, 150)]
    lg2 = ax.legend(handles=h2, loc='lower left', title='점 크기: 01~04시 N버스 하차\n(밤 평균)', fontsize=8,
                    title_fontsize=8.5, frameon=False, labelcolor=INK2, labelspacing=1.3, borderpad=1.0, alignment='left')
    lg2.get_title().set_color(INK2)
    sx, sy = x1 - 7000, y0 + 400
    ax.plot([sx, sx + 5000], [sy, sy], color=INK2, lw=1.5, zorder=5)
    ax.text(sx + 2500, sy + 250, '5 km', color=INK2, fontsize=8, ha='center', va='bottom')
    ax.set_title('N버스 정류소의 밤 하차와 둘레 안전시설: 안심 귀갓길 우선순위 (참고용)', loc='left', fontsize=13.5,
                 color=INK, pad=24)
    ax.text(0, 1.012, f'점 = N버스 정류소 {len(S):,}곳, 숫자 = 우선순위 상위 30 (순위 점수 = 하차 백분위 × (1 − 안전지수 백분위))'
            ', 2025-11 ~ 2026-10 밤 평균', transform=ax.transAxes, fontsize=8.5, color=INK2, ha='left', va='bottom')
    fig.text(0.02, 0.012, f'참고용 분석. {thin_txt}\n자료: 서울시 OA-12913 시간대별 승하차, 행정안전부 CCTV, LOCALDATA 안전비상벨, '
             '자치구 보안등 표준데이터, 경계 vuski/admdongkor 2026-10', fontsize=7.2, color=INK2, ha='left', va='bottom')
    fig.subplots_adjust(left=0.01, right=0.99, top=0.93, bottom=0.06)
    fig.savefig(path, dpi=170, facecolor='white')
    plt.close(fig)
