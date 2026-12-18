# -*- coding: utf-8 -*-
"""프로스포츠 경기 일정 2022~2026: 경기 끝 → 심야 수요 변수
 KBO: koreabaseball.com ws/Schedule.asmx/GetScheduleList (정규 0, 시범 1, 포스트 3,4,5,7, 올스타 9, 6)
 K리그: kleague.com getScheduleList.do (K1=1, K2=2): 관중 수 포함
 전국 경기 다 받고 '서울경기장' 열로 표시(잠실, 고척, 서울월드컵경기장 및 목동). 출력: 01_원천데이터/행사_스포츠/"""
import csv, html, json, os, re, time, urllib.request
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, '01_원천데이터', '행사_스포츠'); os.makedirs(OUT, exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0'}
SEOUL = re.compile(r'잠실|고척|서울월드컵|상암|목동|장충')
def req(url, data, headers):
    for i in range(3):
        try: return urllib.request.urlopen(urllib.request.Request(url, data, {**UA, **headers}), timeout=60).read().decode('utf-8-sig')
        except Exception: time.sleep(3 * (i + 1))
    return ''
txt = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
# KBO
kbo = []
for y in range(2022, 2027):
    for m in range(2, 12):
        b = req('https://www.koreabaseball.com/ws/Schedule.asmx/GetScheduleList',
                f'leId=1&srIdList=0%2C1%2C3%2C4%2C5%2C7%2C9%2C6&seasonId={y}&gameMonth={m:02d}&teamId='.encode(),
                {'X-Requested-With': 'XMLHttpRequest', 'Referer': 'https://www.koreabaseball.com/Schedule/Schedule.aspx',
                 'Content-Type': 'application/x-www-form-urlencoded'})
        if not b: print('KBO 실패', y, m); continue
        day = ''
        for r in json.loads(b).get('rows', []):
            cells = {c.get('Class') or f'c{i}': c.get('Text') for i, c in enumerate(r['row'])}
            if 'day' in cells: day = txt(cells['day'])
            allc = [txt(c.get('Text')) for c in r['row']]
            if len(allc) < 4 or '경기가 없습니다' in ' '.join(allc): continue
            play = txt(cells.get('play', ''))
            mm = re.match(r'(\D+?)\s*(\d*)\s*vs\s*(\d*)\s*(\D+)$', play)
            stadium = allc[-2] if len(allc) >= 2 else ''
            note = allc[-1]
            kbo.append({'리그': 'KBO', '연도': y, '날짜': f'{y}.{day[:5]}', '요일': day[6:7], '시작': txt(cells.get('time', '')),
                        '원정': mm.group(1).strip() if mm else '', '홈': mm.group(4).strip() if mm else '', '원정점수': mm.group(2) if mm else '',
                        '홈점수': mm.group(3) if mm else '', '경기장': stadium, '비고': note, '서울경기장': int(bool(SEOUL.search(stadium))), '원문': ' | '.join(allc)})
        time.sleep(0.3)
    print('KBO', y, sum(1 for k in kbo if k['연도'] == y), flush=True)
# K리그
kl = []
for y in range(2022, 2027):
    for lg in (1, 2):
        for m in range(1, 13):
            b = req('https://www.kleague.com/getScheduleList.do', json.dumps({'leagueId': str(lg), 'year': str(y), 'month': f'{m:02d}'}).encode(), {'Content-Type': 'application/json'})
            for s in (json.loads(b).get('data', {}).get('scheduleList') or []) if b else []:
                kl.append({'리그': f'K리그{lg}', '연도': y, '날짜': s.get('gameDate'), '요일': s.get('weekdayShort'), '시작': s.get('gameTime'),
                           '원정': s.get('awayTeamName'), '홈': s.get('homeTeamName'), '원정점수': s.get('awayGoal'), '홈점수': s.get('homeGoal'),
                           '경기장': s.get('fieldNameFull') or s.get('fieldName'), '비고': s.get('codeName'), '관중': s.get('audienceQty'),
                           '끝남': s.get('endYn'), '서울경기장': int(bool(SEOUL.search(s.get('fieldNameFull') or s.get('fieldName') or '')))})
            time.sleep(0.2)
    print('K리그', y, sum(1 for k in kl if k['연도'] == y), flush=True)
for nm, rows in (('KBO_경기일정_2022_2026.csv', kbo), ('K리그_경기일정_2022_2026.csv', kl)):
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(OUT, nm), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    print(nm, len(rows), '서울경기장', sum(r['서울경기장'] for r in rows))
