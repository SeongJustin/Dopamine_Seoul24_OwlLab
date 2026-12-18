# -*- coding: utf-8 -*-
"""safe_return.py 안전지수 및 순위 계산"""
import numpy as np
import pandas as pd

TOP_OFF, LOW_SAFE = 0.20, 0.30        # 밤 하차 상위 20% 및 안전지수 하위 30%
LAYERS = ('cctv', 'light', 'bell')


def variant(off, adj, groups=None):
    M = pd.DataFrame({L: pd.Series(adj[L]) for L in LAYERS})
    pct = M.rank(pct=True) if groups is None else M.groupby(groups).rank(pct=True)
    n = pct.notna().sum(axis=1)
    idx = pct.mean(axis=1).where(n >= 2)
    spct = idx.rank(pct=True)
    off = pd.Series(off)
    opct = off.rank(pct=True)
    score = opct * (1 - spct)
    prio = (opct > 1 - TOP_OFF) & (spct <= LOW_SAFE)
    order = pd.DataFrame({'s': score, 'o': off}).sort_values(['s', 'o'], ascending=False, na_position='last').index
    rank = pd.Series(np.arange(1, len(order) + 1), index=order).reindex(score.index).where(score.notna())
    return dict(pct=pct, n=n, idx=idx, spct=spct, opct=opct, score=score, prio=prio, rank=rank)


def compare(b, v):
    top = lambda x, k: set(x['rank'][x['rank'] <= k].index)
    bp, vp = set(b['prio'][b['prio']].index), set(v['prio'][v['prio']].index)
    ok = b['score'].notna() & v['score'].notna()
    return dict(top10=len(top(b, 10) & top(v, 10)), top30=len(top(b, 30) & top(v, 30)), prio=len(vp),
                prio_common=len(bp & vp), rho=float(b['score'][ok].corr(v['score'][ok], method='spearman')))


def variant_idx(off, idx):
    """미리 만든 안전 점수(높을수록 안전, 0~1)로 variant()와 같은 규칙의 순위를 매김"""
    idx = pd.Series(np.asarray(idx, dtype=float))
    spct = idx.rank(pct=True)
    off = pd.Series(np.asarray(off, dtype=float))
    opct = off.rank(pct=True)
    score = opct * (1 - spct)
    prio = (opct > 1 - TOP_OFF) & (spct <= LOW_SAFE)
    order = pd.DataFrame({'s': score, 'o': off}).sort_values(['s', 'o'], ascending=False, na_position='last').index
    rank = pd.Series(np.arange(1, len(order) + 1), index=order).reindex(score.index).where(score.notna())
    return dict(pct=None, n=idx.notna().astype(int), idx=idx, spct=spct, opct=opct, score=score, prio=prio, rank=rank)
