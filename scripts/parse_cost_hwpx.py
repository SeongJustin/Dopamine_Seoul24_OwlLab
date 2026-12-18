"""서울시 표준운송원가 정산지침(hwpx)에서 본문 텍스트와 표를 뽑아낸다.

사용: python scripts/parse_cost_hwpx.py <입력.hwpx> <출력폴더>
출력: <이름>_본문.txt, <이름>_표NN.csv (병합셀은 첫 칸에만 값, 빈 칸은 공란)
hwpx 는 zip(OWPML XML)이다. 표는 hp:tbl/hp:tr/hp:tc, 셀 위치는 hp:cellAddr, 병합은 hp:cellSpan.
"""
import csv, os, re, sys, zipfile
import xml.etree.ElementTree as ET


def local(tag):
    return tag.rsplit('}', 1)[-1]


def text_of(el, skip_tables=True):
    out = []
    def walk(e, depth):
        name = local(e.tag)
        if skip_tables and name == 'tbl' and depth > 0:
            return
        if name == 't':
            out.append(''.join(e.itertext()))
        for c in e:
            walk(c, depth + 1)
        if name == 'p':
            out.append('\n')
    walk(el, 0)
    s = ''.join(out)
    s = re.sub(r'[ \t ]+', ' ', s)
    return '\n'.join(x.strip() for x in s.split('\n') if x.strip())


def main(src, outdir):
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(src))[0]
    z = zipfile.ZipFile(src)
    secs = sorted(n for n in z.namelist() if re.match(r'Contents/section\d+\.xml$', n))
    body_lines, tables = [], []
    for sname in secs:
        root = ET.fromstring(z.read(sname))
        parent = {c: p for p in root.iter() for c in p}
        def in_table(e):
            q = parent.get(e)
            while q is not None:
                if local(q.tag) == 'tbl':
                    return True
                q = parent.get(q)
            return False
        last_heading = ''; last_title = ''
        for e in root.iter():
            name = local(e.tag)
            if name == 'p' and not in_table(e):
                t = text_of(e)
                if t:
                    body_lines.append(t)
                    last_heading = t.split('\n')[-1]
                    if re.match(r'^\d+-[a-z]\.', last_heading) or '산정표' in last_heading:
                        last_title = last_heading
            elif name == 'tbl' and not in_table(e):
                rows = int(e.get('rowCnt', '0')); cols = int(e.get('colCnt', '0'))
                grid = [[''] * cols for _ in range(rows)]
                for tc in e.iter():
                    if local(tc.tag) != 'tc':
                        continue
                    # 바깥 표의 셀만 (중첩 표의 셀 제외)
                    q = parent.get(tc); owner = None
                    while q is not None:
                        if local(q.tag) == 'tbl':
                            owner = q; break
                        q = parent.get(q)
                    if owner is not e:
                        continue
                    addr = next((c for c in tc if local(c.tag) == 'cellAddr'), None)
                    if addr is None:
                        continue
                    r = int(addr.get('rowAddr')); c = int(addr.get('colAddr'))
                    if r < rows and c < cols:
                        grid[r][c] = text_of(tc, skip_tables=False).replace('\n', ' / ')
                tables.append((last_heading, rows, cols, grid, last_title))
                if rows <= 1 or cols <= 1:  # 장 제목 상자: 본문에 글자만 넣는다
                    body_lines.append('[제목] ' + ' '.join(x for r in grid for x in r if x))
                else:
                    body_lines.append(f'[표{len(tables):02d}] {rows}행 x {cols}열 -> {base}_표{len(tables):02d}.csv')
    with open(os.path.join(outdir, f'{base}_본문.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(body_lines) + '\n')
    tidy = []
    for i, (head, rows, cols, grid, title) in enumerate(tables, 1):
        if cols == 7 and grid and grid[0][0].replace(' ', '') == '구분' and '대' in grid[1][3]:
            tidy += tidy_unit_cost(grid, title, i)
    if tidy:
        with open(os.path.join(outdir, f'{base}_대당1일원가_정리.csv'), 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(['표번호', '산정표', '구분', '항목', '세부', '적용기간', '차종', '금액_원'])
            w.writerows(tidy)
        print('정리표 행', len(tidy))
    for i, (head, rows, cols, grid, title) in enumerate(tables, 1):
        if rows <= 1 or cols <= 1:
            continue
        with open(os.path.join(outdir, f'{base}_표{i:02d}.csv'), 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow([f'# 앞 문단: {head}', f'{rows}x{cols}'])
            w.writerows(grid)
        print(f'표{i:02d} {rows}x{cols} | 앞 문단: {head[:60]}')
    print('본문 줄', len(body_lines), '표', len(tables))


def tidy_unit_cost(grid, title, no):
    """'차량별 일대당 표준원가 산정표'(구분 3열 + 기간x차종 4열)를 긴 형식으로 바꾼다."""
    clean = lambda s: s.replace(' / ', '').replace(' ', '')
    periods = []
    cur = ''
    for c in range(3, 7):
        if grid[0][c].strip():
            cur = clean(grid[0][c])
        periods.append((cur, clean(grid[1][c])))
    out = []; g1 = g2 = ''
    for r in range(2, len(grid)):
        row = grid[r]
        if row[0].strip():
            g1 = clean(row[0])
        if row[1].strip():
            g2 = clean(row[1])
        g3 = clean(row[2])
        if clean(row[0]).startswith('표준운송원가'):
            g1, g2, g3 = '합계', '표준운송원가합계', ''
        elif g2 == '소계':
            g3 = ''
        for (per, typ), v in zip(periods, row[3:7]):
            v = v.replace(',', '').strip()
            if v:
                out.append([f'표{no:02d}', title, g1, g2, g3, per, typ, int(float(v))])
    return out


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
