"""버스전용차로 고시문(2025-09-11) PDF → 구간 및 운영시간 표.
줄 맨 앞의 도로명은 서울 표준링크 도로명 목록으로 알아냄(띄어 쓴 '도 봉 로'도 처리), 병합 칸 도로명은 앞뒤 행에 이어 붙임."""
import os, re, pdfplumber, pandas as pd
CATS = [('24시간전일제(중앙버스전용차로)', '중앙버스전용차로', '00~24시(토, 공휴일 포함)', '예'),
        ('전일제(가로변버스전용차로)', '가로변(전일제)', '07~21시(토, 공휴일 제외)', '아니오'),
        ('시간제(가로변버스전용차로)', '가로변(시간제)', '07~10시, 17~21시(토, 공휴일 제외)', '아니오')]
SEP = '[․·]'

def is_road(s, known):
    parts = [p for p in re.split(SEP, s) if p]
    return bool(parts) and all(p in known for p in parts) and not s.startswith(('․', '·'))

def split_road(tokens, known):
    for k in range(min(len(tokens), 6), 0, -1):
        cand = ''.join(tokens[:k])
        if is_road(cand.rstrip('․·'), known):
            return cand.rstrip('․·'), tokens[k:]
    return '', tokens

def parse(path, known):
    pdf = pdfplumber.open(path)
    rows, cat, frag = [], None, ''
    for pg in pdf.pages[:6]:
        for line in (pg.extract_text() or '').splitlines():
            s = line.strip()
            key = s.replace(' ', '')
            hit = [c for c in CATS if key.startswith(c[0])]
            if hit:
                cat = hit[0]; frag = ''; continue
            if cat is None or key.startswith(('□', '도로명운영구간', '서울시보', '소계', '-')):
                continue
            tokens = s.split()
            road, rest = split_road(tokens, known)
            rest_s = ' '.join(rest)
            m = re.search(r'(?:^|\s)(\d+\.\d)\s*(.*)$', rest_s)
            if not m:
                if road and not rest:                      # 병합 칸 도로명만 있는 줄
                    rows.append({'_kind': 'name', '도로명': road, '유형': cat[1]})
                    frag = ''
                else:                                      # 구간 설명 조각
                    last = next((r for r in reversed(rows) if r['_kind'] == 'row'), None)
                    if last is not None and last.get('_need_tail'):
                        last['운영구간'] = (last['운영구간'] + ' ' + s).strip(); last['_need_tail'] = False
                    else:
                        frag = (frag + ' ' + s).strip()
                continue
            sec = rest_s[:m.start()].strip()
            need_tail = False
            if not sec:
                sec = frag; need_tail = sec.endswith(('→', '~', '←'))
            frag = ''
            rows.append({'_kind': 'row', '유형': cat[1], '운영시간': cat[2], '밤(23~05시) 전용': cat[3], '도로명': road,
                         '운영구간': sec, '거리_km': float(m.group(1)), '운영개시': m.group(2).strip(), '_need_tail': need_tail})
    # 도로명 채우기: 이름만 있는 줄 → 바로 앞뒤의 도로명 없는 행들(같은 유형)에 적용, 남은 빈칸은 앞 행 이름
    for i, r in enumerate(rows):
        if r['_kind'] != 'name':
            continue
        j = i - 1
        while j >= 0 and rows[j]['_kind'] == 'row' and not rows[j]['도로명'] and rows[j]['유형'] == r['유형']:
            rows[j]['도로명'] = r['도로명']; j -= 1
        j = i + 1
        while j < len(rows) and rows[j]['_kind'] == 'row' and not rows[j]['도로명'] and rows[j]['유형'] == r['유형']:
            rows[j]['도로명'] = r['도로명']; j += 1
    T = pd.DataFrame([r for r in rows if r['_kind'] == 'row']).drop(columns=['_kind'])
    T['도로명'] = T['도로명'].replace('', None)
    T['도로명'] = T.groupby('유형')['도로명'].transform(lambda x: x.ffill())
    # 병합 칸이 가운데 정렬돼 글자 순서만으로는 묶음을 알 수 없는 중앙차로 구간: 고시문 표를 눈으로 확인해 바로잡음
    FIX = {'망우역4 → 청량리R': '망우로', '신답R ~ 아차산역4': '천호대로', '신답철교 ~ 신답R': '천호대로', '강동역 ~ 서울시계': '천호대로',
           '신사역4 ~ 영동1교': '강남대로', '등촌중학교 ~ 양화교': '공항로', '발산역4 ~ 등촌중학교': '공항로', '김포공항입구 ~ 공항전화국': '공항로',
           '강서구청입구4(북단)': '공항로', '발산역4 ~ 공항전화국': '공항로', '고양시계 ~ 박석고개': '통일로'}
    T['운영구간'] = T['운영구간'].str.replace(r'^공 항 로\s*', '', regex=True)
    for sec, road in FIX.items():
        T.loc[(T['유형'] == '중앙버스전용차로') & (T['운영구간'] == sec), '도로명'] = road
    return T.drop(columns=['_need_tail'])

if __name__ == '__main__':
    import geopandas as gpd
    PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    L = gpd.read_file(os.path.join(PROJ, '02_가공데이터', '지도_도로망', '서울_도로망.gpkg'), layer='링크_전체', columns=['ROAD_NAME'], ignore_geometry=True)
    known = set(L['ROAD_NAME'].dropna()) | {'경부고속도로', '김포대로', '원효로', '종로'}
    T = parse(os.path.join(PROJ, '01_원천데이터', '지도_도로망', 'OA-12871_버스전용차로고시문_20250911.pdf'), known)
    print(T.groupby('유형')['거리_km'].agg(['count', 'sum']).round(1).to_string())
    print(T[['유형', '도로명', '운영구간', '거리_km', '운영개시']].to_string())
