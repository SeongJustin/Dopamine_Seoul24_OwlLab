"""2단계 최적화 경로 설정: 프로젝트 폴더 기준(이 파일은 scripts\\opt2\\ 안에 있음). 환경변수로 바꿀 수 있음."""
import os
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('OPT2_ROOT', os.path.abspath(os.path.join(HERE, '..', '..')))
DATA = os.environ.get('OPT2_DATA', os.path.join(ROOT, '02_가공데이터', '2단계_최적화'))
# 기록(결과 표 및 로그) 폴더: OPT2_LOGS로 바꿀 수 있음
LOGS = os.environ.get('OPT2_LOGS', os.path.join(ROOT, '04_실행파일_메모', '결과메모', '2단계_최적화'))
os.makedirs(DATA, exist_ok=True)
os.makedirs(LOGS, exist_ok=True)
