"""노선 재설계 도구의 폴더 위치: <프로젝트>/02_가공데이터/2단계_노선재설계"""
import os
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))          # 이 파일은 <프로젝트>/scripts/rr/
BASE = os.path.join(ROOT, '02_가공데이터', '2단계_노선재설계')
OPTD = os.environ.get('OPT2_DATA') or os.path.join(ROOT, '02_가공데이터', '2단계_최적화')   # OPT2_DATA = 운행일 자료 폴더(카드 OD 운행일판)
RAW = os.path.join(ROOT, '01_원천데이터')
RRD = os.path.join(BASE, 'data')
RRO = os.path.join(BASE, 'out')
os.makedirs(RRO, exist_ok=True)

# 생활인구 판(환경변수 RR_POP). 비우면 기본 v1 인구판(11월 중 6일, pop250_night.parquet와 그것으로 만든 파일).
#   RR_POP=v2(8/1~10/30 밤 전부, OD와 같은 기간), v2_y12 및 v2_dec25(견고성)이면 인구로 만든 파일 이름 뒤에 _<판>을 붙여 읽고 씀:
#   data/pop250_night_<판>.parquet → (pop_points) data/dong_pts_pop_<판>, pt_stop_pop_<판> 및 pop_cells_dong_<판>.parquet
#   → (rr_gap) out/od_gap_pop_<판>.csv → (rr_r2_pool5) out/pool5_<판>/ → (rr_eval5, rr_eval5_sens 및 rr_rl) 새 RR_EVAL_TAG(예: op_p2)
# 후보 풀 폴더는 RR_POOL_DIR로 따로 고를 수 있음(예: RR_POP=v2 RR_POOL_DIR=pool5 = 풀은 v1 인구판 풀(pool5)을 쓰고 평가 표본점만 v2)
POP = os.environ.get('RR_POP', '').strip()
if POP and not all(c.isascii() and (c.isalnum() or c == '_') for c in POP):
    raise SystemExit(f'[멈춤] RR_POP은 영문, 숫자, _만: {POP!r}')
POP_SFX = f'_{POP}' if POP else ''
POOL_DIR = os.environ.get('RR_POOL_DIR', '').strip() or ('pool5' + POP_SFX)


def guard_v1(paths, what):
    """RR_POP 없이(v1) 이미 있는 v1 결과 파일을 다시 쓰려 하면 멈춤(v1 인구판 R2 결과 보존). RR_ALLOW_V1_OVERWRITE=1이면 덮음"""
    if POP or os.environ.get('RR_ALLOW_V1_OVERWRITE') == '1':
        return
    hit = [p for p in paths if os.path.exists(p)]
    if hit:
        raise SystemExit(f'[멈춤] {what}: v1 결과가 이미 있음({os.path.basename(hit[0])} 등). 새 인구로 돌리려면 RR_POP=v2, '
                         f'v1을 다시 만들려면 RR_ALLOW_V1_OVERWRITE=1')
