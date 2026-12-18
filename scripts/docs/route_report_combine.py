# -*- coding: utf-8 -*-
"""노선별 분석 리포트 합본: route_report.py가 만든 노선별 md(N○○_노선분석.md)를 한 권으로

사용(아무 Python, 프로젝트 맨 위 기준 경로는 이 파일 위치로 찾음):
  python scripts/docs/route_report_combine.py            # 03_결과물/노선리포트/N○○_노선분석.md → 노선별_분석_리포트.md
  python scripts/docs/route_report_combine.py --src <폴더> # 노선별 md가 다른 폴더에 있을 때(예: route_report.py --all 을 다시 실행한 뒤)
그다음 PDF: python scripts/docs/build_report.py 03_결과물/노선리포트/노선별_분석_리포트.md

- 노선 순서(N13 … N75)대로 한 장씩. 각 노선 md의 '## 부록 A. 근거 파일', '## 부록 B. 셈 방법, 권고 규칙, 한계'는
  노선 번호만 다르고 글이 같아, 맨 끝 '공통 부록 A 및 B'에 한 번만 둠(노선 번호 자리는 N○○). 다르면 멈춤.
- 그림(그림/N○○_*.png)과 자료(자료/N○○_달별_간이평가.csv)는 그대로 씀.
"""
import argparse, glob, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT_DIR = os.path.join(ROOT, '03_결과물', '노선리포트')


def route_key(path):
    m = re.match(r'N(\d+)_', os.path.basename(path))
    return int(m.group(1)) if m else 999


def parse(path):
    s = open(path, encoding='utf-8').read().replace('\r\n', '\n')
    if not s.startswith('---\n'):
        raise SystemExit(f'[ERROR] YAML 머리말 없음: {path}')
    e = s.index('\n---\n', 4)
    meta = dict(re.findall(r'^(\w+):\s*"?(.*?)"?\s*$', s[4:e], re.M))
    body = s[e + 5:]
    ia, ib = body.index('## 부록 A'), body.index('## 부록 B')
    return meta, body[:ia].strip('\n'), body[ia:ib].strip('\n'), body[ib:].strip('\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=OUT_DIR)
    ap.add_argument('--out', default=os.path.join(OUT_DIR, '노선별_분석_리포트.md'))
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.src, 'N*_노선분석.md')), key=route_key)
    if not files:
        raise SystemExit(f'[ERROR] 노선별 md가 없음: {a.src}')
    chapters, app_a, app_b, rows, dates = [], None, None, [], set()
    for f in files:
        r = os.path.basename(f).split('_')[0]
        meta, main_txt, A, B = parse(f)
        A, B = A.replace(r, 'N○○'), B.replace(r, 'N○○')
        if app_a is None:
            app_a, app_b = A, B
        elif (A, B) != (app_a, app_b):
            raise SystemExit(f'[ERROR] {r}의 부록 A, B가 다른 노선과 다름: 공통 부록으로 합칠 수 없음')
        parts = [p.strip() for p in meta.get('subtitle', '').split(', ')]
        span = parts[2] if len(parts) > 2 else ''
        dates.add(meta.get('date', ''))
        main_txt = main_txt.replace('부록 A', '공통 부록 A').replace('부록 B', '공통 부록 B')
        chapters.append(f'# {r} {span}\n\n{main_txt}\n')
        rows.append(f'| {r} | {span} |')
    app_a = app_a.replace('## 부록 A.', '# 공통 부록 A.', 1)
    app_b = app_b.replace('## 부록 B.', '# 공통 부록 B.', 1)
    d = ', '.join(sorted(x for x in dates if x))
    head = f'''---
title: 노선별 분석 리포트
subtitle: 올빼미랩, 서울 심야버스(N버스) {len(files)}개 노선, 시연본
date: 노선별 작성 {d}
---

N버스 노선마다 현황, 최적화 안의 효과, 계절 민감도, 운행비와 요금 수입, 권고를 한 장씩 적었습니다. 장마다 절 순서(1 한눈에 보기 ~ 6 권고)는 같습니다. 근거 파일과 셈 방법은 모든 노선에 같아 맨 끝 공통 부록 A, B에 한 번만 적었습니다.

| 노선 | 구간 |
|---|---|
''' + '\n'.join(rows) + '\n'
    doc = head + '\n' + '\n'.join(chapters) + '\n' + app_a + '\n\n' + app_b + '\n'
    open(a.out, 'w', encoding='utf-8', newline='\n').write(doc)
    print(f'{len(files)}개 노선 → {a.out}')


if __name__ == '__main__':
    main()
