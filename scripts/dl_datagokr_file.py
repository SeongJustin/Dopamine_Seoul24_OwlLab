# -*- coding: utf-8 -*-
"""공공데이터포털 파일데이터 받기: python dl_datagokr_file.py <publicDataPk> <저장폴더(01_원천데이터 아래)>
 상세 페이지에서 publicDataDetailPk 및 파일명을 읽고 POST /tcs/dss/selectFileDataDownload.do → atchFileId → GET fileDownload.do"""
import json, os, re, sys, urllib.parse, urllib.request, http.cookiejar
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pk, sub = sys.argv[1], sys.argv[2]
out = os.path.join(BASE, '01_원천데이터', sub); os.makedirs(out, exist_ok=True)
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
H = {'User-Agent': 'Mozilla/5.0', 'Referer': f'https://www.data.go.kr/data/{pk}/fileData.do'}
t = op.open(urllib.request.Request(f'https://www.data.go.kr/data/{pk}/fileData.do', headers=H), timeout=60).read().decode('utf-8', 'replace')
dpk = sorted(set(re.findall(r'uddi:[0-9a-f-]{36}(?:_\d+)?', t)))
title = re.search(r'<title>([^<|]+)', t).group(1).strip()
mod = re.search(r'수정일\s*</th>\s*<td[^>]*>\s*([\d-]+)', t)
print(pk, title, '수정일', mod.group(1) if mod else '?', 'detailPk', dpk[:3])
for d in dpk[:1]:
    b = op.open(urllib.request.Request('https://www.data.go.kr/tcs/dss/selectFileDataDownload.do', urllib.parse.urlencode(
        {'publicDataPk': pk, 'publicDataDetailPk': d, 'fileDetailSn': '1', 'publicDataTyCode': 'PR0051'}).encode(), H), timeout=60)
    try: b = b.read()
    except Exception as e: b = getattr(e, 'partial', b'')
    b = b.decode('utf-8', 'replace')
    j = json.loads(b); inf = j.get('dataSetFileDetailInfo') or j.get('fileDataRegistVO') or j
    a = inf.get('atchFileId'); sn = inf.get('fileDetailSn') or '1'
    r = op.open(urllib.request.Request(f'https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={a}&fileDetailSn={sn}', headers=H), timeout=300)
    cd = r.headers.get('Content-Disposition', ''); m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
    nm = urllib.parse.unquote(m.group(1)) if m else f'{pk}.csv'
    try: nm = nm.encode('latin1').decode('utf-8')
    except Exception: pass
    try: data = r.read()
    except Exception as e: data = getattr(e, 'partial', b''); print('[경고] 받다 끊김(서버 길이 불일치): 받은 만큼 저장, 내용 확인 필요', len(data))
    p = os.path.join(out, f'datagokr{pk}_{os.path.basename(nm)}'); open(p, 'wb').write(data)
    print('저장', p, len(data))
