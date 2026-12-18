# -*- coding: utf-8 -*-
"""md 보고서 표 손질: 목록 안에 들여 쓴 표(공백 + '|')를 맨 앞으로 빼고 앞뒤에 빈 줄을 넣음,
구분 줄의 '-' 개수를 칸 내용 길이에 맞춤(pandoc 칸 너비). build_report.py가 불러 씀.
사용(따로): python fix_tables.py in.md out.md"""
import re, sys, unicodedata


def W(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)


def fix_text(text):
    src = text.split('\n')
    out, i = [], 0
    while i < len(src):
        if re.match(r'^\s*\|', src[i]):
            j = i
            while j < len(src) and re.match(r'^\s*\|', src[j]):
                j += 1
            block = [l.strip() for l in src[i:j]]
            cells = [[c.strip() for c in l.strip('|').split('|')] for l in block]
            sep = next((k for k, r in enumerate(cells) if all(re.fullmatch(r':?-+:?', c or '-') for c in r)), None)
            # 작성자가 칸마다 다른 대시 수를 준 구분 줄(칸 너비를 정한 표)은 그대로 둠: 모든 칸이 같은 대시(---)일 때만 자동으로 정함
            explicit = sep is not None and len({len(c.strip(':')) for c in cells[sep]}) > 1
            if sep is not None and not explicit:
                n = max(len(r) for r in cells)

                # 머리 칸은 두 줄로 접혀도 되므로 절반만 셈, 내용 칸은 한 줄에 들게(숫자 칸이 접히지 않게)
                def colw(c):
                    body = [W(r[c]) for k, r in enumerate(cells) if k not in (0, sep) and c < len(r)]
                    head = W(cells[0][c]) if c < len(cells[0]) else 3
                    return max(max(body or [3]), -(-head // 2))
                widths = [colw(c) for c in range(n)]
                tot = sum(widths) or 1
                dashes = [max(3, round(60 * w / tot), min(w, 12) + 4) for w in widths]   # 짧은 칸(#, 숫자)은 한 줄에 들게
                block[sep] = '|' + '|'.join('-' * d for d in dashes) + '|'
            if out and out[-1].strip():
                out.append('')
            out.extend(block)
            if j < len(src) and src[j].strip():
                out.append('')
            i = j
        else:
            out.append(src[i])
            i += 1
    return '\n'.join(out)


if __name__ == '__main__':
    t = open(sys.argv[1], encoding='utf-8').read()
    open(sys.argv[2], 'w', encoding='utf-8').write(fix_text(t))
