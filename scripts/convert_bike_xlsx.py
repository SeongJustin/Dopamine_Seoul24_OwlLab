# -*- coding: utf-8 -*-
"""따릉이 대여소 정보(OA-13252) 엑셀 → CSV 변환
s1_lastbus_data.py는 01_원천데이터/따릉이/*.csv 에서 '위도' 및 '경도' 열을 읽는다.
원본 엑셀은 머리글이 5줄(병합 셀)이라 그대로는 못 읽어, 같은 폴더에 '_변환.csv'를 만든다. 원본은 그대로 둔다.
사용: python convert_bike_xlsx.py   (따릉이 폴더의 OA-13252_*.xlsx 전부)"""
import csv, glob, os
import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(os.path.dirname(HERE), '01_원천데이터', '따릉이')
HEAD = ['대여소번호', '대여소명', '자치구', '상세주소', '위도', '경도', '설치시기', '거치대수_LCD', '거치대수_QR', '운영방식']
for f in sorted(glob.glob(os.path.join(D, 'OA-13252_*.xlsx'))):
    wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    out, skip = [], 0
    for row in ws.iter_rows(min_row=6, values_only=True):      # 1~5행은 머리글
        row = list(row) + [None] * 11
        try:
            lat, lon = float(row[4]), float(row[5])
        except (TypeError, ValueError):
            skip += 1
            continue
        if not (37.0 < lat < 38.0 and 126.0 < lon < 128.0):
            skip += 1
            continue
        t = row[6]
        out.append([row[0], (row[1] or '').strip(), row[2], row[3], lat, lon,
                    t.strftime('%Y-%m-%d') if hasattr(t, 'strftime') else (t or ''), row[7] or '', row[8] or '', row[9] or ''])
    dst = f[:-5] + '_변환.csv'
    with open(dst, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        w.writerows(out)
    print(f'{os.path.basename(f)} → {os.path.basename(dst)}: {len(out)}곳 (좌표 없음, 범위 밖 {skip}행 뺌)')
