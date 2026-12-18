# -*- coding: utf-8 -*-
"""firefly_next.py 그림: 공백 지도 및 산점도"""
import math

import numpy as np

from firefly_next_model import HOT_MIN, TOPN

SLOT = {'1': '#257de0', '2': '#f47230', '3': '#00b894'}   # 회랑 색: 색각이상(CVD)에서도 구분되는 3색
INK, INK2, GRIDC = '#191919', '#666666', '#e7e7e7'
FFC = '#4d4d4d'     # 반딧불이01 선
MAP_LAB = {   # 지도 라벨 자리: 대표점에서 (dx, dy) km와 정렬. 다른 장소 및 선과 겹치지 않게 손으로 고름
    'POI079': (0.7, 0.0, 'left'), 'POI071': (0.9, 0.15, 'left'), 'POI013': (-0.7, 0.0, 'right'),
    'POI044': (-0.6, 0.45, 'right'), 'POI072': (0.8, -0.25, 'left'), 'POI084': (-0.6, 0.5, 'right'),
    'POI005': (0.7, 0.95, 'left'), 'POI049': (0.7, 0.3, 'left'), 'POI019': (0.1, -1.05, 'center'),
    'POI004': (0.5, -1.0, 'center'), 'POI007': (0.7, -0.9, 'left'), 'POI023': (-0.8, 0.15, 'right'),
    'POI059': (0.9, -0.5, 'left'), 'POI051': (0.6, -0.1, 'left'),
}
MAP_BOX = {'1': (204.0, 543.6), '2': (200.6, 549.9), '3': (188.0, 545.6)}   # 회랑 이름표 자리(km, EPSG:5186 ÷ 1000)
MAP_FF_LAB = (195.3, 551.6)                                                # '반딧불이01' 글자 자리(km)
SC_LAB = {    # 산점도 라벨: ('off', dx, dy, 정렬) = 점에서 포인트만큼, ('at', 운행 수, 사람 수, 정렬) = 그 자리에 두고 지시선
    'POI079': ('off', 7, 0, 'left'), 'POI071': ('off', 7, 0, 'left'), 'POI013': ('off', 7, 0, 'left'),
    'POI044': ('off', 7, 0, 'left'), 'POI072': ('off', 7, 0, 'left'), 'POI005': ('off', 7, 4, 'left'),
    'POI120': ('off', 7, -5, 'left'), 'POI007': ('off', -7, 0, 'right'), 'POI074': ('off', 7, 0, 'left'),
    'POI037': ('off', 7, 0, 'left'),
    'POI084': ('at', 3.5, 3850, 'right'), 'POI019': ('at', 3.5, 2960, 'right'), 'POI049': ('at', 3.5, 2600, 'right'),
    'POI023': ('at', 3.5, 2300, 'right'), 'POI051': ('at', 3.5, 2050, 'right'), 'POI059': ('at', 11.9, 4350, 'right'),
    'POI004': ('at', 13.4, 5000, 'right'),
}
ISO_K = (200, 500, 1000, 2000, 5000)     # 산점도 사선: 공백 지수가 이 값인 선


def short(nm):
    return nm.replace(' 관광특구', '').replace('(디지털미디어시티)', '').replace('역·목동운동장', '').replace('(이수)역', '').replace(' 신경제 중심지', '')


def _plt():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.family'] = 'Malgun Gothic'
    plt.rcParams['axes.unicode_minus'] = False
    return matplotlib, plt


def _sz(v):
    return 8 + np.clip(v, 0, None) / 55


def _members(ci):
    memb = {}
    for cid in ('3', '2', '1'):            # 신사(가로수길)는 회랑 1과 2 둘 다 → 회랑 1 색
        for _, spec in ci[cid]['c']['nodes']:
            if spec.startswith('POI'):
                memb[spec] = cid
    return memb


def make_map(R, path):
    """지도: 공백 상위 15곳, 후보 회랑 셋, 반딧불이01, N버스 정류소. 범례는 지도 아래."""
    _, plt = _plt()
    from matplotlib.lines import Line2D
    t, ns, ff, ci = R['tab'], R['ns'], R['ff'], R['cinfo']
    fig = plt.figure(figsize=(12, 12.2))
    fig.patch.set_facecolor('white')
    ax = fig.add_axes([0.02, 0.2, 0.96, 0.75])
    ax.scatter(ns.x / 1000, ns.y / 1000, s=2.5, c='#d4d4d4', lw=0, zorder=1)
    fs = ff.sort_values('seq')
    ax.plot(fs.x / 1000, fs.y / 1000, color=FFC, lw=1.6, zorder=2, solid_joinstyle='round')
    oth, hot, top = t[~t.핫스폿], t[t.핫스폿 & (t.순위 > TOPN)], t[t.순위 <= TOPN]
    ax.scatter(oth.x / 1000, oth.y / 1000, s=_sz(oth.심야비상주), facecolor='#ececec', edgecolor='#b5b5b5', lw=0.5, zorder=3)
    ax.scatter(hot.x / 1000, hot.y / 1000, s=_sz(hot.심야비상주), facecolor='#c9c9c9', edgecolor='#808080', lw=0.6, zorder=3)
    ax.scatter(top.x / 1000, top.y / 1000, s=_sz(top.심야비상주), facecolor='#8f8f8f', edgecolor=INK, lw=1.1, zorder=4)
    for cid in ('1', '2', '3'):
        P = ci[cid]['P']
        xs, ys = [p[2] / 1000 for p in P], [p[3] / 1000 for p in P]
        ax.plot(xs, ys, color=SLOT[cid], lw=3.4, solid_capstyle='round', solid_joinstyle='round', zorder=5, alpha=0.95)
        ax.scatter(xs, ys, s=30, color=SLOT[cid], edgecolor='white', lw=1.4, zorder=6)
    done = set()
    for r in top.itertuples(index=False):
        key = (round(r.x / 100), round(r.y / 100))
        if key in done:
            continue
        done.add(key)
        same = top[(np.hypot(top.x - r.x, top.y - r.y) < 100)]
        lab = ', '.join(str(int(v)) for v in sorted(same.순위)) + ' ' + short(r.AREA_NM)
        dx, dy, ha = MAP_LAB.get(r.AREA_CD, (0.6, 0.4, 'left'))
        ax.annotate(lab, (r.x / 1000, r.y / 1000), (r.x / 1000 + dx, r.y / 1000 + dy), fontsize=10, color=INK, ha=ha, va='center',
                    zorder=8, arrowprops=dict(arrowstyle='-', color='#8a8a8a', lw=0.6, shrinkA=0, shrinkB=3))
    for cid, (bx_, by_) in MAP_BOX.items():
        ax.text(bx_, by_, f'회랑 {cid}', fontsize=10.5, fontweight='bold', color=INK, ha='center', va='center', zorder=9,
                bbox=dict(boxstyle='round,pad=0.25', fc='white', ec=SLOT[cid], lw=1.6))
    ax.text(*MAP_FF_LAB, '반딧불이01', fontsize=9, color=FFC, ha='center', va='center', zorder=7)
    xs = t[~t.AREA_CD.isin(['POI100'])]
    x0, x1 = xs.x.min() / 1000 - 1.5, xs.x.max() / 1000 + 1.5
    y0, y1 = xs.y.min() / 1000 - 1.5, xs.y.max() / 1000 + 1.5
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect('equal')
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_color('#d0d0d0')
    # 축척 막대 5 km
    sx, sy = x1 - 6.5, y0 + 0.8
    ax.plot([sx, sx + 5], [sy, sy], color=INK2, lw=2, solid_capstyle='butt', zorder=7)
    for v in (sx, sx + 5):
        ax.plot([v, v], [sy - 0.15, sy + 0.15], color=INK2, lw=1, zorder=7)
    ax.text(sx + 2.5, sy + 0.35, '5 km', fontsize=9, color=INK2, ha='center', va='bottom', zorder=7)
    ax.set_title(f'심야 공백 상위 {TOPN}곳과 후보 회랑 (00~03시, 장소 121곳)', fontsize=14, color=INK, loc='left', pad=8)
    h = [Line2D([], [], color=SLOT[c], lw=3.4, label=f"회랑 {c}: {ci[c]['c']['name']}") for c in ('1', '2', '3')]
    h += [Line2D([], [], color=FFC, lw=1.6, label='반딧불이01 (지금 노선, 강남역-홍대입구역)'),
          Line2D([], [], ls='', marker='o', ms=3, color='#d4d4d4', label=f'N버스 정류소 ({ns.노선.nunique()}개 노선)'),
          Line2D([], [], ls='', marker='o', ms=math.sqrt(_sz(4000)), mfc='#8f8f8f', mec=INK, mew=1.1, label=f'공백 상위 {TOPN}곳 (숫자 = 순위)'),
          Line2D([], [], ls='', marker='o', ms=math.sqrt(_sz(4000)), mfc='#c9c9c9', mec='#808080', mew=0.6, label=f'다른 심야 핫스폿 (비상주 {HOT_MIN:,}명 이상)'),
          Line2D([], [], ls='', marker='o', ms=math.sqrt(_sz(1000)), mfc='#ececec', mec='#b5b5b5', mew=0.5, label='핫스폿이 아닌 장소')]
    for v in (2000, 5000, 10000):
        h.append(Line2D([], [], ls='', marker='o', ms=math.sqrt(_sz(v)), mfc='white', mec='#808080', mew=0.8, label=f'원 크기: 심야 비상주 {v:,}명'))
    fig.legend(handles=h, loc='upper left', bbox_to_anchor=(0.02, 0.188), ncol=2, fontsize=9.5, frameon=False, labelcolor=INK,
               columnspacing=2.5, handlelength=2.2, borderaxespad=0)
    fig.text(0.02, 0.064, '장소 위치는 가까운 역이나 정류소로 근사했습니다. 회랑 선은 마디를 이은 직선이며 도로 경로가 아닙니다. 참고용 분석.',
             fontsize=8.8, color=INK2)
    fig.text(0.02, 0.048, '출처: 서울특별시·KT, 서울시 통신데이터 (실시간 도시데이터 인구, 11/29~12/4 6밤). 정류소, 노선, 반딧불이01 위치 기록의 출처는 문서 2절 자료 표',
             fontsize=8.8, color=INK2)
    fig.savefig(path, dpi=120, bbox_inches='tight', pad_inches=0.15)
    plt.close(fig)


def make_scatter(R, path):
    """산점도: 핫스폿의 심야 비상주 인구(세로)와 500 m 안 01~03시 운행 수(가로), 둘 다 로그 눈금. 사선 = 공백 지수가 같은 선."""
    matplotlib, plt = _plt()
    from matplotlib.lines import Line2D
    t, ci = R['tab'], R['cinfo']
    hs = t[t.핫스폿].copy()
    hs['c'] = hs.AREA_CD.map(_members(ci))
    hs['x1'] = hs.운행합_0103 + 1
    fig = plt.figure(figsize=(11, 7.6))
    fig.patch.set_facecolor('white')
    bx = fig.add_axes([0.085, 0.1, 0.89, 0.745])
    X0, X1, Y0, Y1 = 0.8, 120, 1800, 17500
    xx = np.geomspace(X0, X1, 50)
    for k in ISO_K:
        bx.plot(xx, k * xx, color='#d2d2d2', lw=1, zorder=1)
        xe = Y1 / k                                                   # 위 테두리와 만나는 곳
        if X0 < xe < X1:
            bx.text(xe, Y1 * 0.97, f'{k:,}', fontsize=8.5, color=INK2, ha='right', va='top', zorder=2)
    g = hs[hs.c.isna()]
    bx.scatter(g.x1, g.심야비상주, s=46, color='#a6a6a6', edgecolor='white', lw=1.2, zorder=3)
    for cid in ('1', '2', '3'):
        q = hs[hs.c == cid]
        bx.scatter(q.x1, q.심야비상주, s=70, color=SLOT[cid], edgecolor='white', lw=1.4, zorder=4)
    lab = hs[(hs.순위 <= TOPN) | hs.AREA_CD.isin(SC_LAB)]
    for r in lab.itertuples(index=False):
        spec = SC_LAB.get(r.AREA_CD, ('off', 7, 0, 'left'))
        text = f'{int(r.순위)} {short(r.AREA_NM)}'
        col = INK if r.순위 <= TOPN else INK2
        if spec[0] == 'off':
            bx.annotate(text, (r.x1, r.심야비상주), xytext=(spec[1], spec[2]), textcoords='offset points',
                        fontsize=9.5, color=col, ha=spec[3], va='center', zorder=6)
        else:
            bx.annotate(text, (r.x1, r.심야비상주), xytext=(spec[1] + 1, spec[2]), textcoords='data',
                        fontsize=9.5, color=col, ha=spec[3], va='center', zorder=6,
                        arrowprops=dict(arrowstyle='-', color='#9a9a9a', lw=0.6, shrinkA=1, shrinkB=4))
    bx.set_xscale('log')
    bx.set_yscale('log')
    bx.set_xlim(X0, X1)
    bx.set_ylim(Y0, Y1)
    xt = [0, 1, 2, 5, 10, 20, 50, 100]
    bx.set_xticks([v + 1 for v in xt])
    bx.set_xticklabels([str(v) for v in xt])
    yt = [2000, 3000, 5000, 7000, 10000, 15000]
    bx.set_yticks(yt)
    bx.set_yticklabels([f'{v:,}' for v in yt])
    bx.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    bx.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    bx.set_xlabel('대표점 500 m 안 01~03시 운행 수 (N버스 + 반딧불이01, 두 방향 합, 로그 눈금)', fontsize=10, color=INK2)
    bx.set_ylabel('00~03시 심야 비상주 인구 (명, 6밤 평균, 로그 눈금)', fontsize=10, color=INK2)
    bx.grid(True, color=GRIDC, lw=0.8)
    bx.set_axisbelow(True)
    for sp in ('top', 'right'):
        bx.spines[sp].set_visible(False)
    for sp in ('left', 'bottom'):
        bx.spines[sp].set_color('#c2c2c2')
    bx.tick_params(colors=INK2, labelsize=9.5)
    h2 = [Line2D([], [], ls='', marker='o', ms=8.4, color=SLOT[c], mec='white', label=f'회랑 {c} 마디') for c in ('1', '2', '3')]
    h2.append(Line2D([], [], ls='', marker='o', ms=6.8, color='#a6a6a6', mec='white', label='다른 핫스폿'))
    bx.legend(handles=h2, loc='upper left', bbox_to_anchor=(0.0, 0.95), fontsize=9.5, frameon=False, labelcolor=INK)
    fig.text(0.085, 0.962, f'심야 핫스폿 {R["nhot"]}곳: 사람은 많은데 심야버스 운행은 적은 곳', fontsize=14, color=INK, ha='left')
    fig.text(0.085, 0.927, f'왼쪽 위로 갈수록 공백이 큽니다. 이름 앞 숫자 = 공백 순위(상위 {TOPN}곳은 검은 글자). 운행 0회는 맨 왼쪽 세로줄입니다.',
             fontsize=9.8, color=INK2, ha='left')
    fig.text(0.085, 0.899, '회색 사선 = 공백 지수(심야 비상주 ÷ (운행 수 + 1))가 같은 선이고, 위 끝의 숫자가 그 값입니다.',
             fontsize=9.8, color=INK2, ha='left')
    fig.text(0.085, 0.012, '출처: 서울특별시·KT, 서울시 통신데이터 (실시간 도시데이터 인구, 11/29~12/4 6밤). 참고용 분석.',
             fontsize=8.8, color=INK2)
    fig.savefig(path, dpi=120, bbox_inches='tight', pad_inches=0.15)
    plt.close(fig)
