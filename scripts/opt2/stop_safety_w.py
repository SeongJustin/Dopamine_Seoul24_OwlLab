# -*- coding: utf-8 -*-
"""정류소 안전 무게: 밤에 기다리기 덜 안전한 정류소의 대기 시간을 더 무겁게 셈

무게 w(정류소) = 1 + β × (1 − 안전 점수). 안전 점수(0~1)는 02_가공데이터/2단계_최적화/stop_safety.csv의 safety_u
(구마다 자료 기준이 같은 CCTV, 비상벨, 가로등, 영업 중 편의점 및 지구대 등으로 만든 점수, stop_safety_설명.md).
점수가 없는 정류소와 서울 밖 정류소(in_seoul = 0)는 점수들의 가운데 값. β = 0이면 모든 무게가 1(안전 무게 없음).
쓰는 곳: vec_joint.py(OPT2_SAFE_B > 0일 때 처음 대기 및 20분 넘김 흐름에 곱함), joint_validate.py(성분 c_first_s05 및 c_first_s10)
환경 변수: OPT2_SAFE_FILE(안전 점수 파일, 기본 위 경로) 및 OPT2_SAFE_COL(열, 기본 safety_u)
"""
import os
import numpy as np, pandas as pd

ROOT = os.environ.get('OPT2_ROOT') or os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
FILE = os.environ.get('OPT2_SAFE_FILE') or os.path.join(ROOT, '02_가공데이터', '2단계_최적화', 'stop_safety.csv')
COL = os.environ.get('OPT2_SAFE_COL', 'safety_u')
_S = None


def table():
    """정류소 ID(문자) → 안전 점수(0~1). 파일이 없으면 None"""
    global _S
    if _S is None:
        if not os.path.exists(FILE):
            return None
        d = pd.read_csv(FILE, dtype=str, encoding='utf-8-sig')
        key = next((c for c in ('stop', 'stop_id', 'node_id', 'NODE_ID', 'id', '정류소ID') if c in d.columns), None)
        assert key is not None and COL in d.columns, f'{FILE}: 정류소 ID 열이나 {COL} 열을 못 찾음 ({list(d.columns)[:12]})'
        v = pd.to_numeric(d[COL], errors='coerce')
        if 'in_seoul' in d.columns:                            # 서울 밖 정류소(4곳)는 안전 자료가 서울 것뿐이라 '모름' → 가운데 값(stop_safety_설명.md)
            v = v.where(pd.to_numeric(d['in_seoul'], errors='coerce') != 0)
        _S = dict(zip(d[key].astype(str).str.strip(), v))   # routes.json stops[].id(9자리 문자, 예 '110000093')와 맞춤
        _S['__median__'] = float(np.nanmedian(v))
    return _S


def weights(stop_ids, beta):
    """노선 정류소 순서대로의 무게 배열. 파일이 없거나 β = 0이면 모두 1"""
    S = table()
    if S is None or beta <= 0:
        return np.ones(len(stop_ids))
    med = S['__median__']
    s = np.array([S.get(str(i), med) for i in stop_ids], float)
    s = np.where(np.isfinite(s), s, med)
    return 1.0 + beta * (1.0 - np.clip(s, 0.0, 1.0))
