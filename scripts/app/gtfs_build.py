# 서울 심야 N버스 정적 GTFS(막차계산기와 같은 시각표) + 일반 버스 밤 추정표 GTFS(따로)
# 사용: python gtfs_build.py [--out <폴더>] [--start <YYYYMMDD>] [--end <YYYYMMDD>] [--publisher-url URL] [--no-rbus]
# 입력(막차계산기 빌더가 읽는 자료)
#   02_가공데이터/막차계산기/N버스_현행안_차편.json(만들기/prep_nbus_trips.py) 및 N버스_정류소_시각표.csv
#   03_결과물/3단계_막차계산기/data/transit.json.gz: 노선 모양(sh, si), 일반 버스 밤 추정표(build_rbus.py 결과)
#   01_원천데이터/노선정류소/data.go.kr-15000193_N노선_기본정보_20261128.csv: N노선 ID, 기점 및 종점
#   01_원천데이터/노선정류소/OA-1095_버스노선별정류소정보_20261102.xlsx: 일반 버스 정류소 ID 및 노선 ID(build_rbus.py와 같은 파일)
#   03_결과물/3단계_막차계산기/data/holidays.json: 공휴일
# 규칙(막차계산기 engine.js와 같게)
#   N버스: 정류소 막차(lastBoard)보다 2분 넘게 늦은 차편은 그 정류소에서 승차 불가(pickup_type 1). 가상 정류소는 타고 내리지 못함.
#   일반 버스: 정류소 막차 뒤 승차 불가, 막차보다 10분 넘게 늦게 닿으면 못 내림, 밤 운행 없는 정류소는 타고 내리지 못함
#     (노선 끝 정류소의 내리기는 됨), 적게 세는 정류소는 기사에게 알려야 함(3).
#   N버스 stop_sequence는 서울시 노선 정류소 순번(방향 1은 순번이 이어짐)으로, 실시간 위치의 sectOrd와 같음. 일반 버스는 1부터.
import argparse, csv, datetime as dt, gzip, io, json, math, os, sys, time, zipfile, collections

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..'))
D14 = os.path.join(PROJ, '02_가공데이터', '막차계산기')
APPD = os.path.join(PROJ, '03_결과물', '3단계_막차계산기', 'data')
RINFO = os.path.join(PROJ, '01_원천데이터', '노선정류소', 'data.go.kr-15000193_N노선_기본정보_20261128.csv')
OA1095 = os.path.join(PROJ, '01_원천데이터', '노선정류소', 'OA-1095_버스노선별정류소정보_20261102.xlsx')

# 운행은 서울 시내버스지만 이 피드는 서울시가 낸 것이 아님: 이름에 비공식 재가공을 밝히고, 서울시 전화번호는 넣지 않음
AGENCY = {'agency_id': 'SEOUL', 'agency_name': '서울 시내버스(올빼미랩 비공식 재가공, 서울시 공식 피드 아님)', 'agency_url': 'https://topis.seoul.go.kr/',
          'agency_timezone': 'Asia/Seoul', 'agency_lang': 'ko'}
PUBLISHER = '올빼미랩(Owl-lab) 비공식 재가공: 서울시 공식 피드 아님'
NB_COLOR = '2F6FEC'
RB_COLOR = {'간선': '0068B7', '지선': '53B332', '순환': 'F2B70A', '광역': 'E60012', '마을': '6FBA2C'}
NOSVC_RB = 17 * 3600
DAYSVC = {'평일': 'WD', '토요일': 'SAT', '휴일': 'HOL'}


def tsec(s):                                 # build_transit.py와 같음(12시 전은 다음 날)
    s = (s or '').strip()
    if ':' not in s:
        return None
    p = s.split(':'); h, m = int(p[0]), int(p[1]); sec = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
    v = h * 3600 + m * 60 + sec
    return v + 86400 if h < 12 else v


def hms(v):
    v = int(round(v))
    return f'{v // 3600:02d}:{v % 3600 // 60:02d}:{v % 60:02d}'


def hav(lon1, lat1, lon2, lat2):
    R = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(min(1.0, a)))


def poly_dec(s):
    """구글 인코딩 폴리라인(1e-5) → [(경도, 위도)]"""
    pts, i, lat, lon = [], 0, 0, 0
    while i < len(s):
        vals = []
        for _ in range(2):
            sh = res = 0
            while True:
                b = ord(s[i]) - 63; i += 1
                res |= (b & 0x1f) << sh; sh += 5
                if b < 0x20:
                    break
            vals.append(~(res >> 1) if res & 1 else res >> 1)
        lat += vals[0]; lon += vals[1]
        pts.append((lon / 1e5, lat / 1e5))
    return pts


def cumdist(pts):
    c = [0.0]
    for a, b in zip(pts, pts[1:]):
        c.append(c[-1] + hav(a[0], a[1], b[0], b[1]))
    return c


def project(pts, cum, x, y, lo, hi):
    """점 (x, y)를 꼭짓점 lo~hi 사이 선분에 내린 가장 가까운 곳의 거리(m)"""
    kx = 111320 * math.cos(math.radians(y)); ky = 110540
    best, bd = cum[lo], float('inf')
    for k in range(lo, max(lo, hi)):
        ax, ay = pts[k]; bx, by = pts[k + 1]
        dx, dy = (bx - ax) * kx, (by - ay) * ky
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * kx * dx + (y - ay) * ky * dy) / L2))
        d = math.hypot((x - ax) * kx - t * dx, (y - ay) * ky - t * dy)
        if d < bd:
            bd, best = d, cum[k] + t * (cum[k + 1] - cum[k])
    return best


def stop_dists(pts, cum, si, sxy):
    """정류소마다 노선 모양 위 거리(m, 0.1m 단위로 늘 커짐). si(정류소의 꼭짓점 번호, 못 맞추면 -1)를 쓰고,
    못 맞춘 정류소는 앞뒤 맞춘 정류소 사이를 정류소 간 직선 거리 비로 나눔(앞뒤 한쪽이 없으면 선분에 내림)"""
    n = len(si); out = [None] * n
    ok = [si[k] is not None and si[k] >= 0 for k in range(n)]
    for k in range(n):
        if ok[k]:
            out[k] = cum[si[k]]
    k = 0
    while k < n:
        if out[k] is not None:
            k += 1; continue
        j = k
        while j < n and out[j] is None:
            j += 1
        a = out[k - 1] if k > 0 else None
        b = out[j] if j < n else None
        if a is not None and b is not None and b > a:
            gaps = [hav(sxy[i - 1][0], sxy[i - 1][1], sxy[i][0], sxy[i][1]) for i in range(k, j + 1)]
            tot = sum(gaps) or 1.0; acc = 0.0
            for i in range(k, j):
                acc += gaps[i - k]; out[i] = a + (b - a) * acc / tot
        else:
            for i in range(k, j):
                lo = max([si[q] for q in range(i) if ok[q]] or [0])
                hi = min([si[q] for q in range(i + 1, n) if ok[q]] or [len(pts) - 1])
                out[i] = project(pts, cum, sxy[i][0], sxy[i][1], lo, hi)
        k = j
    d = [int(round(v * 10)) for v in out]       # 0.1m 단위
    for k in range(1, n):
        d[k] = max(d[k], d[k - 1] + 1)
    top = int(math.floor(cum[-1] * 10 + 1e-9))
    if d[-1] > top:                              # 모양 끝을 넘지 않게 뒤에서부터 당김
        d[-1] = top
        for k in range(n - 2, -1, -1):
            d[k] = min(d[k], d[k + 1] - 1)
    return [v / 10 for v in d]


def shape_rows(shape_id, pts, cum):
    return [[shape_id, f'{y:.5f}', f'{x:.5f}', k + 1, f'{c:.2f}'] for k, ((x, y), c) in enumerate(zip(pts, cum))]


def write_zip(path, files):
    tmp = path + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, (hdr, rows) in files.items():
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator='\n')
            w.writerow(hdr); w.writerows(rows)
            zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, buf.getvalue().encode('utf-8'))
    os.replace(tmp, path)


def common_files(args, version, desc):
    return {
        'agency.txt': (list(AGENCY), [list(AGENCY.values())]),
        'feed_info.txt': (['feed_publisher_name', 'feed_publisher_url', 'feed_lang', 'feed_start_date', 'feed_end_date', 'feed_version'],
                          [[PUBLISHER, args.publisher_url, 'ko', args.start, args.end, f'{version}, {desc}']]),
        'attributions.txt': (['attribution_id', 'organization_name', 'is_producer', 'is_operator', 'is_authority', 'attribution_url'],
                             [['owl-lab', '올빼미랩(Owl-lab): 비공식 재가공, 시연용', 1, 0, 0, args.publisher_url],
                              ['seoul', '서울특별시: 원자료 출처(TOPIS, 서울 열린데이터광장, 공공데이터포털). 이 피드를 내거나 검토하지 않음',
                               0, 0, 1, 'https://data.seoul.go.kr/']]),
    }


# ---------------- N버스 ----------------
def build_nbus(args, T, nb_node_of_stop):
    J = json.load(open(os.path.join(D14, 'N버스_현행안_차편.json'), encoding='utf-8'))
    rows = list(csv.DictReader(open(os.path.join(D14, 'N버스_정류소_시각표.csv'), encoding='utf-8-sig')))
    info = {r['노선']: r for r in csv.DictReader(open(RINFO, encoding='utf-8-sig'))}
    by = collections.defaultdict(list)
    for r in rows:
        by[r['노선']].append(r)
    tr = {r['id']: r for r in T['routes'] if r['mode'] == 'nbus'}
    if set(by) != set(J['노선']):
        sys.exit(f"[ERROR] 노선이 다름: 시각표 {sorted(by)}, 차편 {sorted(J['노선'])}")
    stops, routes, trips, st, shapes = {}, [], [], [], []
    n_trip = collections.Counter(); n_nopick = 0
    for rt in sorted(by, key=lambda x: int(x[1:])):
        rs = sorted(by[rt], key=lambda r: int(r['순번']))
        segs, cur = [], [rs[0]]
        for a, b in zip(rs, rs[1:]):
            if b['방향'] != a['방향']:
                segs.append(cur); cur = [b]
            else:
                cur.append(b)
        segs.append(cur)
        Jr = J['노선'][rt]
        if len(segs) != len(Jr['방향']):
            sys.exit(f'[ERROR] {rt}: 방향 수가 다름')
        ri = info.get(rt)
        if not ri:
            sys.exit(f'[ERROR] {rt}: 노선 기본정보에 없음')
        rid = ri['busRouteId'].strip()
        routes.append([rid, 'SEOUL', rt, f"{ri['stStationNm'].strip()} - {ri['edStationNm'].strip()}", '서울 심야(N)버스', 3, NB_COLOR, 'FFFFFF', int(rt[1:])])
        for di, seg0 in enumerate(segs):
            Jd = Jr['방향'][di]
            # 차편 파일의 '회차정류소_앞'(prep_nbus_trips.py): 방향 1 맨 앞에 회차 정류소(= 앞 방향 마지막 정류소)에서 타는 칸(build_transit.py와 같음)
            turn = bool(Jd.get('회차정류소_앞'))
            if turn and di == 0:
                sys.exit(f'[ERROR] {rt}-0: 회차 정류소는 방향 1에만 넣음')
            seg = ([segs[di - 1][-1]] if turn else []) + seg0
            if Jd['정류소ID'] != [r['정류소ID'] for r in seg]:
                sys.exit(f'[ERROR] {rt}-{di}: 정류소 순서가 차편 파일과 다름')
            r = tr.get(f'{rt}-{di}')
            if r is None or [(T['stops'][s][4], T['stops'][s][0]) for s in r['stops']] != [(x['ARS'], x['정류소명']) for x in seg]:
                sys.exit(f'[ERROR] {rt}-{di}: transit.json 정류소가 시각표와 다름')
            if r['trips'] != Jd['차편']:
                sys.exit(f'[ERROR] {rt}-{di}: transit.json 차편이 차편 파일과 다름(patch_transit_nbus.py를 먼저)')
            for s, x in zip(r['stops'], seg):
                nb_node_of_stop[s] = x['정류소ID']
            for x in seg:
                k = x['정류소ID']
                v = [k, (x['ARS'] or '').strip(), x['정류소명'], x['행정동'], f"{float(x['위도']):.6f}", f"{float(x['경도']):.6f}", 0]
                if k in stops and stops[k][:6] != v[:6]:
                    sys.exit(f'[ERROR] 정류소 {k}: 노선마다 이름이나 좌표가 다름')
                stops[k] = v
            pts = poly_dec(r['sh']); cum = cumdist(pts)
            sxy = [(float(x['경도']), float(x['위도'])) for x in seg]
            sd = stop_dists(pts, cum, r['si'], sxy)
            shp = f'{rid}_{di}'
            shapes += shape_rows(shp, pts, cum)
            lastb = [tsec(x['막차예정']) for x in seg]
            if turn:     # 회차 정류소 칸: 방향 1 첫 정류소 막차 − 마지막 차편의 그 구간 시간(build_transit.py 및 patch_transit_nbus.py와 같음)
                l1 = tsec(seg0[0]['막차예정']); tl = Jd['차편'][-1] if Jd['차편'] else None
                lastb[0] = None if (l1 is None or tl is None) else l1 - (tl[1] - tl[0])
            virt = ['(가상)' in x['정류소명'] for x in seg]
            seqs = [int(x['순번']) for x in seg]
            if int(Jr['인가_운행']) != len(Jd['차편']):
                sys.exit(f'[ERROR] {rt}-{di}: 차편 수 {len(Jd["차편"])}, 인가 운행 {Jr["인가_운행"]}')
            for j, tt in enumerate(Jd['차편']):
                tid = f'{rt}_{di}_{j + 1:02d}'
                trips.append([rid, 'NBUS_DAILY', tid, seg0[0]['방향'], di, shp])
                n_trip[rt] += 1
                for i, t in enumerate(tt):
                    pick = 1 if virt[i] or (lastb[i] is not None and t > lastb[i] + 120) else 0
                    n_nopick += pick and not virt[i]
                    st.append([tid, hms(t), hms(t), seg[i]['정류소ID'], seqs[i], pick, 1 if virt[i] else 0, f'{sd[i]:.1f}', 0])
    files = common_files(args, f"{time.strftime('%Y%m%d-%H%M')} N버스 현행안({J['만든시각']})", '서울 심야 N버스 현행 시각표(추정)')
    files.update({
        'stops.txt': (['stop_id', 'stop_code', 'stop_name', 'stop_desc', 'stop_lat', 'stop_lon', 'location_type'], sorted(stops.values())),
        'routes.txt': (['route_id', 'agency_id', 'route_short_name', 'route_long_name', 'route_desc', 'route_type', 'route_color', 'route_text_color', 'route_sort_order'], routes),
        'trips.txt': (['route_id', 'service_id', 'trip_id', 'trip_headsign', 'direction_id', 'shape_id'], trips),
        'stop_times.txt': (['trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence', 'pickup_type', 'drop_off_type', 'shape_dist_traveled', 'timepoint'], st),
        'calendar.txt': (['service_id', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'start_date', 'end_date'],
                         [['NBUS_DAILY', 1, 1, 1, 1, 1, 1, 1, args.start, args.end]]),
        'shapes.txt': (['shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence', 'shape_dist_traveled'], shapes),
    })
    out = os.path.join(args.out, 'nbus_gtfs.zip')
    write_zip(out, files)
    print(f'N버스 GTFS: 노선 {len(routes)}, 차편 {len(trips)} {dict(n_trip)}, 정류소 {len(stops)}(가상 {sum("(가상)" in v[2] for v in stops.values())}), '
          f'stop_times {len(st)}, 정류소 막차 뒤라 못 타는 칸 {n_nopick}, 모양 점 {len(shapes)} → {out} {os.path.getsize(out) // 1024} KB')
    return out


# ---------------- 일반 버스(밤 추정표) ----------------
def build_rbus(args, T, nb_node_of_stop):
    import openpyxl
    ws = openpyxl.load_workbook(OA1095, read_only=True).worksheets[0]
    it = ws.iter_rows(values_only=True); hdr = next(it)
    oa = [dict(zip(hdr, r)) for r in it if r and r[0]]
    by_key = collections.defaultdict(set)              # (이름, 경도, 위도) → NODE_ID
    by_nm_ars = collections.defaultdict(set)
    rid_of = collections.defaultdict(set)                # 노선명 → ROUTE_ID
    nodes_of = collections.defaultdict(set)              # ROUTE_ID → NODE_ID
    for r in oa:
        nid = str(r['NODE_ID'])
        by_key[(str(r['정류소명']), round(float(r['X좌표']), 6), round(float(r['Y좌표']), 6))].add(nid)
        by_nm_ars[(str(r['정류소명']), str(r['ARS_ID'] or '').strip())].add(nid)
        rid_of[str(r['노선명'])].add(str(r['ROUTE_ID']))
        nodes_of[str(r['ROUTE_ID'])].add(nid)
    hol = json.load(open(os.path.join(APPD, 'holidays.json'), encoding='utf-8'))['days']
    node = {}
    miss = collections.Counter()

    def node_of(s):
        if s in node:
            return node[s]
        v = T['stops'][s]
        if v[3] == 1:
            nid = nb_node_of_stop.get(s)
        else:
            c = by_key.get((v[0], v[1], v[2])) or set()
            if len(c) != 1:
                c2 = by_nm_ars.get((v[0], str(v[4] or '').strip())) or set()
                c = c2 if len(c2) == 1 else c
                miss['정류소 ID를 이름과 ARS로 찾음' if len(c2) == 1 else '정류소 ID 못 찾음'] += 1
            nid = next(iter(c)) if len(c) == 1 else None
        if nid is None:
            nid = f'X{s}'
        node[s] = nid
        return nid

    stops, routes, trips, st, shapes = {}, {}, [], [], []
    n_st = collections.Counter(); n_tr = collections.Counter()
    for r in T['routes']:
        if r['mode'] != 'bus':
            continue
        di = int(r['id'].rsplit('-', 1)[1]); line = r['line']
        ids = [node_of(s) for s in r['stops']]
        cand = sorted(rid_of.get(line, ()))
        if not cand:
            sys.exit(f'[ERROR] {line}: OA-1095에 노선이 없음')
        rid = max(cand, key=lambda c: (len(nodes_of[c] & set(ids)), c)) if len(cand) > 1 else cand[0]
        if len(cand) > 1:
            miss['같은 이름 노선이 여럿(정류소가 많이 겹치는 쪽)'] += 1
        for s, nid in zip(r['stops'], ids):
            v = T['stops'][s]
            stops.setdefault(nid, [nid, '' if not str(v[4] or '').strip() or str(v[4]).strip() == '0' else str(v[4]).strip(), v[0], '', f'{v[2]:.6f}', f'{v[1]:.6f}', 0])
        if rid not in routes:
            routes[rid] = [rid, 'SEOUL', line, '', r.get('type', ''), 3, RB_COLOR.get(r.get('type'), '3D7BD9'), 'FFFFFF', '']
        if di == 0:
            routes[rid][3] = f"{T['stops'][r['stops'][0]][0]} - {T['stops'][r['stops'][-1]][0]}"
        pts = poly_dec(r['sh']); cum = cumdist(pts)
        sd = stop_dists(pts, cum, r['si'], [(T['stops'][s][1], T['stops'][s][2]) for s in r['stops']])
        shp = f'{rid}_{di}'
        shapes += shape_rows(shp, pts, cum)
        n = len(r['stops'])
        virt = ['(가상)' in T['stops'][s][0] for s in r['stops']]
        for day, enc in r['tr'].items():
            svc = DAYSVC[day]
            lb = (r.get('lastBoardByDay') or {}).get(day) or [None] * n
            few = set((r.get('few') or {}).get(day) or [])
            for j, e in enumerate(enc):
                tid = f'{rid}_{di}_{svc}_{j + 1:03d}'
                trips.append([rid, svc, tid, r['dir'], di, shp])
                n_tr[svc] += 1
                t = e[0]; tt = [t]
                for x in e[1:]:
                    t += x * 10; tt.append(t)
                for i in range(n):
                    endok = i == n - 1 and r.get('endFinal') is not False
                    pick = virt[i] or (lb[i] is not None and tt[i] > lb[i])
                    drop = virt[i] or (lb[i] is not None and not endok and (lb[i] == NOSVC_RB or tt[i] > lb[i] + 600))
                    pk = 1 if pick else (3 if i in few else 0)
                    dr = 1 if drop else (3 if i in few else 0)
                    n_st[(pk, dr)] += 1
                    st.append([tid, hms(tt[i]), hms(tt[i]), ids[i], i + 1, pk, dr, f'{sd[i]:.1f}', 0])
    svcs = [['WD', 1, 1, 1, 1, 1, 0, 0, args.start, args.end], ['SAT', 0, 0, 0, 0, 0, 1, 0, args.start, args.end],
            ['HOL', 0, 0, 0, 0, 0, 0, 1, args.start, args.end]]
    cdates = []
    d0 = dt.date(int(args.start[:4]), int(args.start[4:6]), int(args.start[6:]))
    d1 = dt.date(int(args.end[:4]), int(args.end[4:6]), int(args.end[6:]))
    for ds in sorted(hol):
        d = dt.date.fromisoformat(ds)
        if d0 <= d <= d1 and d.weekday() != 6:     # 일요일이 아닌 공휴일은 휴일 시각표
            cdates.append(['WD' if d.weekday() < 5 else 'SAT', d.strftime('%Y%m%d'), 2])
            cdates.append(['HOL', d.strftime('%Y%m%d'), 1])
    files = common_files(args, f"{time.strftime('%Y%m%d-%H%M')} 일반 버스 밤 추정표(build_rbus.py)", '서울 일반 버스 저녁 및 막차 추정 시각표')
    files.update({
        'stops.txt': (['stop_id', 'stop_code', 'stop_name', 'stop_desc', 'stop_lat', 'stop_lon', 'location_type'], sorted(stops.values())),
        'routes.txt': (['route_id', 'agency_id', 'route_short_name', 'route_long_name', 'route_desc', 'route_type', 'route_color', 'route_text_color', 'route_sort_order'], sorted(routes.values())),
        'trips.txt': (['route_id', 'service_id', 'trip_id', 'trip_headsign', 'direction_id', 'shape_id'], trips),
        'stop_times.txt': (['trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence', 'pickup_type', 'drop_off_type', 'shape_dist_traveled', 'timepoint'], st),
        'calendar.txt': (['service_id', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'start_date', 'end_date'], svcs),
        'calendar_dates.txt': (['service_id', 'date', 'exception_type'], cdates),
        'shapes.txt': (['shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence', 'shape_dist_traveled'], shapes),
    })
    out = os.path.join(args.out, 'rbus_evening_est_gtfs.zip')
    write_zip(out, files)
    print(f'일반 버스 GTFS: 노선 {len(routes)}, 차편 {len(trips)} {dict(n_tr)}, 정류소 {len(stops)}, stop_times {len(st)}, '
          f'(타기, 내리기) {dict(n_st)}, 공휴일 칸 {len(cdates)}, {dict(miss)} → {out} {os.path.getsize(out) // 1024} KB')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(PROJ, '03_결과물', '3단계_GTFS'))
    ap.add_argument('--start', default='20261126')          # 실시간 기록이 있는 첫 밤부터(재생 피드의 start_date가 운행일 안에 들게)
    ap.add_argument('--end', default='20270331')
    ap.add_argument('--publisher-url', default='http://127.0.0.1:8797/')
    ap.add_argument('--no-rbus', action='store_true', help='일반 버스 밤 추정표 GTFS는 만들지 않음')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    T = json.loads(gzip.decompress(open(os.path.join(APPD, 'transit.json.gz'), 'rb').read()))
    nb_node = {}
    build_nbus(args, T, nb_node)
    if not args.no_rbus:
        build_rbus(args, T, nb_node)


if __name__ == '__main__':
    main()
