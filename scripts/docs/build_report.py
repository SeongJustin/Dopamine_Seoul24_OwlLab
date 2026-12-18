# -*- coding: utf-8 -*-
"""보고서 빌더(Windows 및 Linux 공용): md → docx(A4, 본문 11pt, 표 테두리 및 머리 칸 색, 쪽 번호) → pdf → 쪽 그림(PNG)

사용:
  python scripts/docs/build_report.py <입력.md> [--name 출력이름] [--out 출력폴더] [--footer 올빼미랩] [--no-backup] [--keep-docx]
    - 기본 출력: 입력 md와 같은 폴더에 <md이름>.pdf. 중간 산출물 docx는 %TEMP%/olbaemi_docx/<md이름>.docx에 둠
    - --keep-docx: docx도 md 옆(출력 폴더)에 둠(docx를 다시 읽는 도구용).
      md 옆에 같은 이름 docx가 이미 있으면 --keep-docx 없이도 거기에 새로 씀(그 docx를 읽는 도구가 낡은 파일을 쓰지 않게)
    - 같은 이름의 docx나 pdf가 이미 있으면 _이전판/보고서_이전판/<이름>_<YYYYMMDD_HHMM>.<확장자>로 옮긴 뒤 새로 씀
      (--no-backup이면 옮기지 않고 덮어씀)
    - 쪽 그림: 임시 폴더(%TEMP%/olbaemi_pages/<이름>_<시각>/pg-01.png …)에 만들고 마지막 줄에 경로를 찍음
    - md 맨 앞에 YAML 머리말(--- title / subtitle / date ---)이 있어야 함
    - 작은따옴표는 짝을 맞춰 ‘ ’로 바뀜. 짝 없는 작은따옴표(코드 밖)가 남으면 멈춤 → 고친 뒤 다시
필요한 것(없으면 무엇을 설치할지 알려 주고 멈춤):
  pandoc      Windows: winget install --id JohnMacFarlane.Pandoc  (계정별 설치 위치 %LOCALAPPDATA%\\Pandoc도 찾음)
  PDF 변환    LibreOffice(soffice): winget install --id TheDocumentFoundation.LibreOffice
              또는 MS Word + pywin32(pip install docx2pdf 하면 같이 깔림). Word는 따로 띄운 인스턴스로만 씀:
              이미 켜 둔 다른 Word에는 붙지 않고, 시간이 넘으면 이 빌더가 띄운 Word만 끝냄
  쪽 그림     pip install pymupdf  (또는 poppler의 pdftoppm)
pywin32 및 pymupdf가 깔린 Python으로 돌림:
  PYTHONUTF8=1 python scripts/docs/build_report.py <입력.md>
넣는 XML은 OOXML 요소 순서(pPr, rPr 및 tblPr)를 지킴(Word는 순서가 틀리면 '읽을 수 없는 내용'으로 봄): 빌드 때 순서를 검사해 알림.
"""
import argparse, datetime as dt, glob, json, os, re, shutil, subprocess, sys, tempfile, zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from fix_tables import fix_text  # noqa: E402


def find_exe(name, extra):
    p = shutil.which(name)
    if p:
        return p
    for c in extra:
        c = os.path.expandvars(c)
        if os.path.exists(c):
            return c
    return None


def text_fix(p):
    p = re.sub(r'(?<!\\)~', r'\\~', p)
    p = re.sub(r"'([^'\n]+?)'", r'‘\1’', p)                                   # 작은따옴표 짝 → ‘ ’
    p = re.sub(r'"([^"\n]*[가-힣][^"\n]*?)"', r'“\1”', p)                      # 한글이 든 큰따옴표 짝 → “ ”
    return p


def style_xml(st):
    def style_block(sid):
        return re.search(r'<w:style [^>]*w:styleId="%s".*?</w:style>' % sid, st, re.S)

    def set_sz(sid, sz, color=None):
        nonlocal st
        m = style_block(sid)
        if not m:
            return
        b = m.group(0)
        nb = re.sub(r'<w:sz w:val="\d+" />', f'<w:sz w:val="{sz}" />', b)
        nb = re.sub(r'<w:szCs w:val="\d+" />', f'<w:szCs w:val="{sz}" />', nb)
        if '<w:sz ' not in nb:
            nb = (nb.replace('</w:rPr>', f'<w:sz w:val="{sz}" /><w:szCs w:val="{sz}" /></w:rPr>') if '<w:rPr>' in nb
                  else nb.replace('</w:style>', f'<w:rPr><w:sz w:val="{sz}" /><w:szCs w:val="{sz}" /></w:rPr></w:style>'))
        if color:
            nb = re.sub(r'<w:color [^>]*/>', f'<w:color w:val="{color}" />', nb)
        st = st.replace(b, nb)

    def edit_ppr(sid, fn, what):
        """스타일의 pPr 안만 고침(속성 순서와 상관없이 정규식). 아무것도 안 바뀌면 알림"""
        nonlocal st
        m = style_block(sid)
        pm = re.search(r'<w:pPr>.*?</w:pPr>', m.group(0), re.S) if m else None
        if not pm:
            print(f'[경고] 스타일 {sid}에 pPr이 없어 {what}을 못 넣음')
            return
        b = m.group(0)
        new = fn(pm.group(0))
        if new == pm.group(0):
            print(f'[경고] 스타일 {sid}의 {what}: 바꿀 곳을 못 찾음')
        st = st.replace(b, b[:pm.start()] + new + b[pm.end():])

    # 본문 11pt: docDefaults의 글자 크기(기본값은 pandoc 3.14 이전 20, 3.14는 24인데 값과 상관없이 22로)
    in_default = r'(<w:rPrDefault>(?:(?!</w:rPrDefault>).)*?)'          # rPrDefault 밖으로는 안 나감
    st, n1 = re.subn(in_default + r'<w:sz w:val="\d+" ?/>', r'\1<w:sz w:val="22" />', st, count=1, flags=re.S)
    st, n2 = re.subn(in_default + r'<w:szCs w:val="\d+" ?/>', r'\1<w:szCs w:val="22" />', st, count=1, flags=re.S)
    if not (n1 and n2):
        print('[경고] docDefaults에 글자 크기가 없어 본문 11pt를 못 맞춤')
    # Word는 한글과 숫자나 영문 사이에 저절로 틈을 둬 '3개월'이 '3 개월'처럼 보임(LibreOffice는 안 둠) → 기본 문단에서 끔
    pm = re.search(r'<w:pPrDefault>\s*<w:pPr>(.*?)</w:pPr>', st, re.S)
    if pm and 'autoSpaceDN' not in pm.group(1):
        inner = insert_child(pm.group(1), '<w:autoSpaceDE w:val="0" /><w:autoSpaceDN w:val="0" />', 'pPr', 'autoSpaceDN')
        st = st[:pm.start(1)] + inner + st[pm.end(1):]
    set_sz('Title', 40, '1F3864'); set_sz('Heading1', 32, '1F3864'); set_sz('Heading2', 26, '2E5A94'); set_sz('Heading3', 23, '2E5A94')
    set_sz('Subtitle', 26, '2E5A94'); set_sz('Date', 19, '595959')
    # OOXML pPr 순서: … numPr, pBdr, shd, …, spacing, ind, …, jc, outlineLvl → 테두리 및 바탕은 spacing 앞에
    h1_bdr = '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="4" w:color="9DB3D6" /></w:pBdr>'
    edit_ppr('Heading1', lambda p: re.sub(r'<w:spacing [^>]*/>', h1_bdr + '<w:spacing w:after="120" w:before="480" />', p, count=1), '제목1 간격, 밑줄')
    edit_ppr('Heading2', lambda p: re.sub(r'<w:spacing [^>]*/>', '<w:spacing w:after="60" w:before="300" />', p, count=1), '제목2 간격')
    q_box = ('<w:pBdr><w:left w:val="single" w:sz="24" w:space="8" w:color="4F81BD" /></w:pBdr>'
             '<w:shd w:val="clear" w:color="auto" w:fill="EEF3FA" />')

    def block_text(p):                        # 인용(쉽게 말하면 상자): 옅은 바탕 + 왼쪽 굵은 선
        p = re.sub(r'<w:spacing [^>]*/>', q_box + '<w:spacing w:after="0" w:before="0" w:line="300" w:lineRule="auto" />', p, count=1)
        return re.sub(r'<w:ind [^>]*/>', '<w:ind w:firstLine="0" w:left="200" w:right="200" />', p, count=1)
    edit_ppr('BlockText', block_text, '인용 상자')
    for sid in ('ImageCaption', 'Caption'):
        m = style_block(sid)
        if m:
            b = m.group(0)
            cap = '<w:rPr><w:i w:val="0" /><w:iCs w:val="0" /><w:color w:val="595959" /><w:sz w:val="18" /><w:szCs w:val="18" /></w:rPr>'
            nb = b.replace('</w:style>', cap + '</w:style>') if '<w:rPr>' not in b else re.sub(r'<w:rPr>.*?</w:rPr>', cap, b, flags=re.S)
            st = st.replace(b, nb)
    return st


TBL_BORDERS = ('<w:tblBorders><w:top w:val="single" w:sz="4" w:color="BFBFBF" /><w:left w:val="single" w:sz="4" w:color="BFBFBF" />'
               '<w:bottom w:val="single" w:sz="4" w:color="BFBFBF" /><w:right w:val="single" w:sz="4" w:color="BFBFBF" />'
               '<w:insideH w:val="single" w:sz="4" w:color="BFBFBF" /><w:insideV w:val="single" w:sz="4" w:color="BFBFBF" /></w:tblBorders>')
TBL_CELLMAR = '<w:tblCellMar><w:top w:w="60" w:type="dxa" /><w:left w:w="100" w:type="dxa" /><w:bottom w:w="60" w:type="dxa" /><w:right w:w="100" w:type="dxa" /></w:tblCellMar>'
SZ10 = '<w:sz w:val="20" /><w:szCs w:val="20" />'

# OOXML(ECMA-376) 자식 요소 순서: Word는 순서가 틀리면 '읽을 수 없는 내용'으로 봄. 넣을 때와 마지막 검사에 씀
ORDER = {
    'rPr': ['rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps', 'strike', 'dstrike', 'outline', 'shadow', 'emboss',
            'imprint', 'noProof', 'snapToGrid', 'vanish', 'webHidden', 'color', 'spacing', 'w', 'kern', 'position', 'sz', 'szCs',
            'highlight', 'u', 'effect', 'bdr', 'shd', 'fitText', 'vertAlign', 'rtl', 'cs', 'em', 'lang', 'eastAsianLayout',
            'specVanish', 'oMath', 'rPrChange'],
    'pPr': ['pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr', 'widowControl', 'numPr', 'suppressLineNumbers', 'pBdr',
            'shd', 'tabs', 'suppressAutoHyphens', 'kinsoku', 'wordWrap', 'overflowPunct', 'topLinePunct', 'autoSpaceDE', 'autoSpaceDN',
            'bidi', 'adjustRightInd', 'snapToGrid', 'spacing', 'ind', 'contextualSpacing', 'mirrorIndents', 'suppressOverlap', 'jc',
            'textDirection', 'textAlignment', 'textboxTightWrap', 'outlineLvl', 'divId', 'cnfStyle', 'rPr', 'sectPr', 'pPrChange'],
    'tblPr': ['tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual', 'tblStyleRowBandSize', 'tblStyleColBandSize', 'tblW', 'jc',
              'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout', 'tblCellMar', 'tblLook', 'tblCaption', 'tblDescription', 'tblPrChange'],
    'tcPr': ['cnfStyle', 'tcW', 'gridSpan', 'hMerge', 'vMerge', 'tcBorders', 'shd', 'noWrap', 'tcMar', 'textDirection', 'tcFitText',
             'vAlign', 'hideMark', 'headers', 'cellIns', 'cellDel', 'cellMerge', 'tcPrChange'],
    'sectPr': ['headerReference', 'footerReference', 'footnotePr', 'endnotePr', 'type', 'pgSz', 'pgMar', 'paperSrc', 'pgBorders',
               'lnNumType', 'pgNumType', 'cols', 'formProt', 'vAlign', 'noEndnote', 'titlePg', 'textDirection', 'bidi', 'rtlGutter',
               'docGrid', 'printerSettings', 'sectPrChange'],
}


def insert_child(inner, xml, kind, name):
    """inner(부모 안쪽 글)에 xml(자식 name)을 ORDER[kind] 순서에 맞는 자리에 넣음: name보다 뒤에 와야 하는 첫 자식 앞"""
    later = set(ORDER[kind][ORDER[kind].index(name) + 1:])
    depth = 0
    for m in re.finditer(r'<(/?)w:([A-Za-z]+)\b[^>]*?(/?)>', inner):        # 바로 아래 자식만 봄
        closing, tag, selfclose = m.group(1), m.group(2), m.group(3)
        if closing:
            depth -= 1
            continue
        if depth == 0 and tag in later:
            return inner[:m.start()] + xml + inner[m.start():]
        if not selfclose:
            depth += 1
    return inner + xml


def rpr_add_sz(inner):
    """run의 rPr 안쪽에 10pt(sz, szCs)를 순서에 맞게(b, bCs 및 rStyle 뒤). 이미 sz가 있으면 그대로"""
    if re.search(r'<w:sz\b', inner):
        return inner
    return insert_child(inner, SZ10, 'rPr', 'szCs')


def fix_tbl(m):
    t = m.group(0)
    pm = re.search(r'<w:tblPr>(.*?)</w:tblPr>', t, re.S)                # 표 테두리 및 칸 여백(OOXML 순서대로)
    if pm:
        inner = pm.group(1)
        if '<w:tblBorders>' not in inner:
            inner = insert_child(inner, TBL_BORDERS, 'tblPr', 'tblBorders')
        if '<w:tblCellMar>' not in inner:
            inner = insert_child(inner, TBL_CELLMAR, 'tblPr', 'tblCellMar')
        t = t[:pm.start(1)] + inner + t[pm.end(1):]
    i = t.find('<w:tr>'); j = t.find('</w:tr>', i) + len('</w:tr>')         # 머리 줄: 바탕색 + 굵게
    head = t[i:j]
    head = head.replace('<w:tcPr />', '<w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="DCE6F2" /></w:tcPr>')
    head = re.sub(r'<w:r>(?!<w:rPr)', '<w:r><w:rPr><w:b /><w:bCs /></w:rPr>', head)
    # 머리 줄이 쪽 끝에 홀로 남지 않게: 머리 칸 문단을 다음 줄과 같은 쪽에(keepNext, pStyle 바로 뒤)
    head = re.sub(r'<w:pPr>(.*?)</w:pPr>', lambda mm: '<w:pPr>' + (mm.group(1) if '<w:keepNext' in mm.group(1)
                  else insert_child(mm.group(1), '<w:keepNext />', 'pPr', 'keepNext')) + '</w:pPr>', head, flags=re.S)
    head = re.sub(r'<w:p>(?!<w:pPr)', '<w:p><w:pPr><w:keepNext /></w:pPr>', head)
    t = t[:i] + head + t[j:]
    # 표 안 글자 10pt: rPr이 있으면 순서에 맞는 자리에(b 및 rStyle보다 뒤), 없으면 새로
    t = re.sub(r'(<w:r><w:rPr>)(.*?)(</w:rPr>)', lambda mm: mm.group(1) + rpr_add_sz(mm.group(2)) + mm.group(3), t, flags=re.S)
    t = re.sub(r'<w:r>(?!<w:rPr)', '<w:r><w:rPr>' + SZ10 + '</w:rPr>', t)
    return t


LONG_ROW = 1200   # 글자가 이보다 많은 표 줄(한 쪽의 3/4쯤, 한 쪽은 1,500자 안팎)은 쪽 사이에서 나뉘게 둠. cantSplit이면 한 쪽보다 긴 줄이 쪽 밑 머리글과 겹침


def _cant_split(mm):
    row = mm.group(0)
    if len(''.join(re.findall(r'<w:t(?: [^>]*)?>([^<]*)</w:t>', row))) > LONG_ROW:
        return row
    return row.replace('<w:tr>', '<w:tr><w:trPr><w:cantSplit /></w:trPr>', 1)


def document_xml(d):
    d = d.replace('QQBRQQ', '</w:t></w:r><w:r><w:br /><w:t xml:space="preserve">')
    d = re.sub(r'<w:tbl>.*?</w:tbl>', fix_tbl, d, flags=re.S)
    # 표 줄이 쪽 사이에서 안 갈라지게. 머리 줄 tblHeader 값은 pandoc 판마다 다름(3.14 이전 "true", 3.14 "on")
    d = re.sub(r'<w:trPr><w:tblHeader\b', '<w:trPr><w:cantSplit /><w:tblHeader', d)
    d = re.sub(r'<w:tr>(?!<w:trPr).*?</w:tr>', _cant_split, d, flags=re.S)
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rIdFtr1" /><w:pgSz w:w="11906" w:h="16838" />'
            '<w:pgMar w:top="1247" w:right="1247" w:bottom="1247" w:left="1247" w:header="708" w:footer="567" w:gutter="0" /></w:sectPr>')
    # 본문 끝 sectPr: 3.14 이전은 빈 <w:sectPr />, 3.14는 <w:sectPr><w:footnotePr>…</w:sectPr> → 어느 쪽이든 정확히 1개를 우리 것으로
    secs = list(re.finditer(r'<w:sectPr\b[^>]*/>|<w:sectPr\b[^>]*>.*?</w:sectPr>', d, re.S))
    if len(secs) != 1:
        raise SystemExit(f'[ERROR] pandoc docx 구조가 예상과 다름(sectPr {len(secs)}개): pandoc 판을 확인')
    d = d[:secs[0].start()] + sect + d[secs[0].end():]
    if 'xmlns:r=' not in d[:2000]:
        d = d.replace('<w:document ', '<w:document xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ', 1)
    return d


def footer_xml(text):
    r = '<w:r><w:rPr><w:color w:val="808080" /><w:sz w:val="18" /></w:rPr>'
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<w:p><w:pPr><w:jc w:val="center" /></w:pPr>'
            f'{r}<w:t xml:space="preserve">{xml_escape(text)} | </w:t></w:r>'
            f'{r}<w:fldChar w:fldCharType="begin" /></w:r>'
            f'{r}<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
            f'{r}<w:fldChar w:fldCharType="separate" /></w:r>'
            f'{r}<w:t>1</w:t></w:r>'
            f'{r}<w:fldChar w:fldCharType="end" /></w:r></w:p></w:ftr>')


def word_pids():
    """지금 떠 있는 WINWORD.EXE의 PID 집합(Windows 아니면 빈 집합)"""
    if os.name != 'nt':
        return set()
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq WINWORD.EXE', '/FO', 'CSV', '/NH'], capture_output=True).stdout
    return {int(p) for p in re.findall(r'^"WINWORD\.EXE","(\d+)"', out.decode('mbcs', 'replace'), re.M | re.I)}


# 하위 프로세스에서 돌리는 Word 변환. DispatchEx = 늘 새 Word 인스턴스(이미 켜 둔 Word에 붙지 않음).
# docx2pdf.convert는 Dispatch로 켜진 Word에 붙고 끝에 Quit해서 이미 켜 둔 Word를 닫을 수 있어 쓰지 않음.
WORD_CHILD = r'''
import json, os, re, subprocess, sys
pidfile, docx, pdf = sys.argv[1:4]
before = set(json.loads(os.environ.get('OLB_WORD_BEFORE', '[]')))
def pids():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq WINWORD.EXE', '/FO', 'CSV', '/NH'], capture_output=True).stdout
    return {int(p) for p in re.findall(r'^"WINWORD\.EXE","(\d+)"', out.decode('mbcs', 'replace'), re.M | re.I)}
import pythoncom, win32com.client
pythoncom.CoInitialize()
word = win32com.client.DispatchEx('Word.Application')
with open(pidfile, 'w') as f:
    json.dump(sorted(pids() - before), f)          # 이 빌더가 띄운 Word(시간이 넘으면 이것만 끝냄)
try:
    word.Visible = False
    word.DisplayAlerts = 0                          # wdAlertsNone
    doc = word.Documents.Open(docx, False, True, False)   # FileName, ConfirmConversions, ReadOnly, AddToRecentFiles
    doc.ExportAsFixedFormat(pdf, 17)                # wdExportFormatPDF
    doc.Close(0)                                    # wdDoNotSaveChanges
finally:
    word.Quit(0)
    pythoncom.CoUninitialize()
'''


def word_to_pdf(docx, pdf, work, timeout=180):
    """MS Word(따로 띄운 인스턴스)로 docx → pdf. 시간이 넘으면 이 빌더가 띄운 Word PID만 끝냄(그 전부터 있던 Word는 건드리지 않음)"""
    try:
        import win32com.client  # noqa: F401  (pywin32)
    except ImportError:
        print('[경고] Word 변환을 쓸 수 없음(pywin32 없음). pywin32 및 pymupdf가 깔린 Python으로 돌리거나 pip install pywin32')
        return False
    before = word_pids()
    child = os.path.join(work, '_word2pdf.py'); pidfile = os.path.join(work, '_word_pid.json')
    open(child, 'w', encoding='utf-8').write(WORD_CHILD)
    env = dict(os.environ, OLB_WORD_BEFORE=json.dumps(sorted(before)))
    try:
        r = subprocess.run([sys.executable, child, pidfile, docx, pdf], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        mine = []
        if os.path.exists(pidfile):
            mine = [p for p in json.load(open(pidfile)) if p not in before]
        if len(mine) == 1:
            subprocess.run(['taskkill', '/PID', str(mine[0]), '/F'], capture_output=True)
            print(f'[경고] Word 변환이 {timeout}초를 넘어 이 빌더가 띄운 Word(PID {mine[0]})만 끝냄')
        else:
            print(f'[경고] Word 변환이 {timeout}초를 넘음. 이 빌더가 띄운 Word를 하나로 가려내지 못해 그대로 둠(새 PID {mine})')
        return False
    if r.returncode != 0 or not os.path.exists(pdf):
        print('[경고] Word 변환 실패:', (r.stderr or r.stdout).strip()[-400:])
        return False
    return True


def to_pdf(docx, work):
    """docx → pdf. LibreOffice 먼저, 없으면 MS Word(따로 띄운 인스턴스)."""
    soffice = find_exe('soffice', [r'%ProgramFiles%\LibreOffice\program\soffice.exe',
                                   r'%ProgramFiles(x86)%\LibreOffice\program\soffice.exe'])
    pdf = os.path.splitext(docx)[0] + '.pdf'
    if soffice:
        r = subprocess.run([soffice, '--headless', '--convert-to', 'pdf', '--outdir', work, docx],
                           capture_output=True, text=True, timeout=300)
        if os.path.exists(pdf):
            return pdf, 'LibreOffice'
        print('[경고] LibreOffice 변환 실패:', (r.stderr or r.stdout)[-300:])
    if os.name == 'nt' and word_to_pdf(docx, pdf, work):
        return pdf, 'MS Word(따로 띄운 인스턴스)'
    raise SystemExit('[ERROR] PDF로 바꿀 도구가 없음: LibreOffice 설치(winget install --id TheDocumentFoundation.LibreOffice) '
                     '또는 Word가 있으면 pywin32 및 pymupdf가 깔린 Python으로 돌림(pip install pywin32). docx는 만들어 두었음: ' + docx)


def order_problems(xml_text):
    """ORDER에 적은 부모(pPr, rPr, tblPr, tcPr 및 sectPr)의 바로 아래 자식 순서가 OOXML과 어긋나는 곳 목록"""
    W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    bad = []
    for el in ET.fromstring(xml_text.encode('utf-8')).iter():
        kind = el.tag.replace(W, '')
        if kind not in ORDER:
            continue
        seq = ORDER[kind]
        names = [c.tag.replace(W, '') for c in el]
        idx = [seq.index(n) for n in names if n in seq]
        if any(a > b for a, b in zip(idx, idx[1:])):
            bad.append(f'{kind}: {names}')
    return bad


def render_pages(pdf, outdir, dpi=70):
    os.makedirs(outdir, exist_ok=True)
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz  # 구버전 PyMuPDF는 fitz로만 있음
        doc = fitz.open(pdf)
        n = doc.page_count
        for i, page in enumerate(doc):
            page.get_pixmap(dpi=dpi).save(os.path.join(outdir, f'pg-{i + 1:02d}.png'))
        doc.close()
        return n, 'PyMuPDF'
    except ImportError:
        pass
    pdftoppm = find_exe('pdftoppm', [])
    if pdftoppm:
        subprocess.run([pdftoppm, '-png', '-r', str(dpi), pdf, os.path.join(outdir, 'pg')], check=True)
        return len(glob.glob(os.path.join(outdir, 'pg-*.png'))), 'pdftoppm'
    print('[경고] 쪽 그림을 만들 도구가 없음: pip install pymupdf 후 다시. (PDF는 만들어짐)')
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('md')
    ap.add_argument('--name')
    ap.add_argument('--out')
    ap.add_argument('--footer', default='올빼미랩')
    ap.add_argument('--no-backup', action='store_true')
    ap.add_argument('--keep-docx', action='store_true', help='docx를 md 옆(출력 폴더)에도 둠(기본은 %%TEMP%%/olbaemi_docx/)')
    a = ap.parse_args()
    md = os.path.abspath(a.md)
    name = a.name or os.path.splitext(os.path.basename(md))[0]
    outdir = os.path.abspath(a.out) if a.out else os.path.dirname(md)
    pandoc = find_exe('pandoc', [r'%LOCALAPPDATA%\Pandoc\pandoc.exe', r'%ProgramFiles%\Pandoc\pandoc.exe'])
    if not pandoc:
        raise SystemExit('[ERROR] pandoc이 없음. Windows에서는 winget install --id JohnMacFarlane.Pandoc (설치 뒤 새 창에서 다시)')

    s = open(md, encoding='utf-8').read().replace('\r\n', '\n')
    if not s.startswith('---\n'):
        raise SystemExit('[ERROR] md 맨 앞에 YAML 머리말(---\\ntitle: ...\\n---)이 필요함')
    fm_end = s.index('\n---\n', 4) + 5                    # YAML 머리말은 건드리지 않음
    head, body = s[:fm_end], s[fm_end:]
    parts = re.split(r'(```.*?```|`[^`]*`)', body, flags=re.S)
    body = ''.join(p if p.startswith('`') else text_fix(p) for p in parts)
    stray = [ln for ln in re.sub(r'```.*?```', '', body, flags=re.S).split('\n') if "'" in re.sub(r'`[^`]*`', '', ln)]
    if stray:
        raise SystemExit('[ERROR] 짝 없는 작은따옴표가 있음(코드 밖). 이 줄들을 고친 뒤 다시:\n  ' + '\n  '.join(x[:120] for x in stray[:8]))
    s = fix_text((head + body).replace('<br>', 'QQBRQQ'))

    work = tempfile.mkdtemp(prefix='olb_report_')
    src = os.path.join(work, 'in.md'); raw = os.path.join(work, 'raw.docx'); rx = os.path.join(work, 'rx')
    open(src, 'w', encoding='utf-8').write(s)
    # in.md를 임시 폴더에 쓰므로 그림의 상대 경로는 원래 md 폴더에서 찾게 함(--resource-path, Windows는 ; 로 나눔)
    subprocess.run([pandoc, '-f', 'markdown-smart', '--resource-path', os.pathsep.join([os.path.dirname(md), '.']), src, '-o', raw], check=True)
    zipfile.ZipFile(raw).extractall(rx)

    st0 = open(os.path.join(HERE, 'styles_base.xml'), encoding='utf-8').read()
    st1 = style_xml(st0)
    open(os.path.join(rx, 'word', 'styles.xml'), 'w', encoding='utf-8').write(st1)
    dp = os.path.join(rx, 'word', 'document.xml')
    d = open(dp, encoding='utf-8').read()                # 먼저 읽고(같은 줄에서 'w'로 열면 비어 버림)
    d1 = document_xml(d)
    open(dp, 'w', encoding='utf-8').write(d1)
    for label, before, after in (('styles.xml', st0, st1), ('document.xml', d, d1)):   # 넣은 XML 검사
        try:
            new_bad = [p for p in order_problems(after) if p not in set(order_problems(before))]
        except ET.ParseError as e:
            raise SystemExit(f'[ERROR] 고친 {label}가 XML로 읽히지 않음: {e}')
        if new_bad:
            print(f'[경고] {label}: 빌더가 넣은 곳에서 OOXML 요소 순서가 어긋남 {len(new_bad)}곳(Word가 못 열 수 있음). 예: {new_bad[:3]}')
    open(os.path.join(rx, 'word', 'footer1.xml'), 'w', encoding='utf-8').write(footer_xml(a.footer))
    rp = os.path.join(rx, 'word', '_rels', 'document.xml.rels')
    rel = open(rp, encoding='utf-8').read()
    rel = rel.replace('</Relationships>', '<Relationship Id="rIdFtr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/></Relationships>')
    open(rp, 'w', encoding='utf-8').write(rel)
    cp = os.path.join(rx, '[Content_Types].xml')
    ct = open(cp, encoding='utf-8').read()
    ct = ct.replace('</Types>', '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/></Types>')
    open(cp, 'w', encoding='utf-8').write(ct)
    for part in (os.path.join(rx, 'word', 'footer1.xml'), rp, cp):         # 손댄 나머지 부분도 XML로 읽히는지
        try:
            ET.parse(part)
        except ET.ParseError as e:
            raise SystemExit(f'[ERROR] {os.path.basename(part)}가 XML로 읽히지 않음: {e}')

    docx = os.path.join(work, name + '.docx')
    with zipfile.ZipFile(docx, 'w', zipfile.ZIP_DEFLATED) as z:      # [Content_Types].xml 먼저, 폴더 항목 없이
        z.write(cp, '[Content_Types].xml')
        for dirpath, _, files in os.walk(rx):
            for f in sorted(files):
                full = os.path.join(dirpath, f)
                arc = os.path.relpath(full, rx).replace(os.sep, '/')
                if arc != '[Content_Types].xml':
                    z.write(full, arc)
    pdf, how = to_pdf(docx, work)

    os.makedirs(outdir, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M')
    bdir = os.path.join(ROOT, '_이전판', '보고서_이전판')
    keep_docx = a.keep_docx or os.path.exists(os.path.join(outdir, name + '.docx'))
    docx_dir = outdir if keep_docx else os.path.join(tempfile.gettempdir(), 'olbaemi_docx')
    os.makedirs(docx_dir, exist_ok=True)
    for ext in ('.docx', '.pdf'):
        dst = os.path.join(docx_dir if ext == '.docx' else outdir, name + ext)
        if os.path.exists(dst) and not a.no_backup and not (ext == '.docx' and not keep_docx):
            os.makedirs(bdir, exist_ok=True)
            bk = os.path.join(bdir, f'{name}_{stamp}{ext}')
            k = 1
            while os.path.exists(bk):
                bk = os.path.join(bdir, f'{name}_{stamp}_{k}{ext}'); k += 1
            shutil.move(dst, bk)
        shutil.copyfile(docx if ext == '.docx' else pdf, dst)

    pages_dir = os.path.join(tempfile.gettempdir(), 'olbaemi_pages', f'{name}_{dt.datetime.now().strftime("%H%M%S")}')
    n, how2 = render_pages(pdf, pages_dir)
    shutil.rmtree(work, ignore_errors=True)       # 임시 작업 폴더 지움(pdf는 outdir, docx는 docx_dir로 위에서 복사함, 쪽 그림은 olbaemi_pages에 남음)
    print(f'pdf: {os.path.join(outdir, name)}.pdf, docx: {os.path.join(docx_dir, name)}.docx  (PDF 변환: {how})')
    if n:
        print(f'{n}쪽, 쪽 그림({how2}): {pages_dir}')
        print('→ 쪽 그림으로 표 넘침, 글자 깨짐, 빈 쪽을 살펴볼 수 있음')


if __name__ == '__main__':
    main()
