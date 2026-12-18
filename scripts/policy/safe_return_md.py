# -*- coding: utf-8 -*-
"""safe_return.py md 표 만들기 도우미"""

def f0(v):
    return f'{v:,.0f}'


def f1(v):
    return f'{v:,.1f}'


def pc(v, d=0):
    return f'{100 * v:.{d}f}%'


def md_table(head, rows, widths=None):
    # widths: 칸 너비 비율(대시 수). 좁은 칸의 숫자와 노선 이름 줄바꿈을 막음
    out = ['| ' + ' | '.join(head) + ' |', '|' + '|'.join(['-' * w for w in widths] if widths else ['---'] * len(head)) + '|']
    out += ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows]
    return out
