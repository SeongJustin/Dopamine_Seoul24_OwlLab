# 막차계산기 transit.json의 N버스 차편만 바꿈
# 사용: python patch_transit_nbus.py <지금 transit.json 또는 .json.gz> <막차계산기 자료 폴더> <새 transit.json.gz> [N버스_현행안_차편.json] [N노선 경로좌표 csv]
#   (차편 파일 기본값: <막차계산기 자료 폴더>/N버스_현행안_차편.json(만들기\prep_nbus_trips.py가 만듦).
#    경로좌표 기본값: <프로젝트>/01_원천데이터/노선정류소/ 안에서 지금 버전 src.shape.nbus와 이름이 같은 파일, 회차 정류소를 넣거나 뺄 때만 씀)
# - build_transit.py를 처음부터 다시 돌릴 재료(osm 폴더, rbus.json 및 열차 시각표 등)가 없을 때를 위해,
#   지금 버전에서 N버스 방향 28개의 'trips', 'hw'와 src.nbus만 build_transit.py와 같은 규칙으로 바꿈(정류소, 걷기, 지하철, 철도,
#   일반 버스, 노선 모양 및 정류소 막차(lastBoard)는 그대로).
# - 차편 파일 방향의 '회차정류소_앞'(prep_nbus_trips.py NBUS_TURN_BOARD)이 지금 버전과 다르면 그 방향의 stops, lastBoard, firstApi, lastFix 맨 앞에
#   회차 정류소(방향 0 마지막 정류소: 같은 정류소 번호)를 넣거나 빼고, 노선 모양(sh, si)을 build_transit.py의 맞춤 함수(sh_*)로 다시 냄.
#   회차 정류소의 lastBoard = 방향 1 첫 정류소 막차 − 마지막 차편의 회차 정류소 → 첫 정류소 시간, firstApi, lastFix = false(build_transit.py와 같음).
# - 확인: (1) 지금 버전 N버스 방향의 정류소(ARS 및 이름)와 막차(lastBoard)가 정류소 시각표(N버스_정류소_시각표.csv)와 같고, 차편 파일의 정류소 ID 순서도 같음
#   (2) 차편마다 시각이 늘어나고 정류소마다 추월 없음 (3) 바꾼 뒤 N버스 trips, hw, src.nbus(회차 정류소를 넣은 방향은 stops, lastBoard,
#   firstApi, lastFix, sh, si도) 말고 다른 값은 하나도 안 바뀜 (4) 경로좌표로 다시 낸 방향 0 모양이 지금 버전과 같음(맞춤 함수 및 경로좌표가 같은지).
import ast, csv, glob, gzip, json, math, os, sys, collections
import numpy as np
OLD, D14, OUT = sys.argv[1:4]
NBT = sys.argv[4] if len(sys.argv) > 4 else os.path.join(D14, 'N버스_현행안_차편.json')
HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.environ.get('PROJ') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))


def tsec(s):                      # build_transit.py와 같음
    s = (s or '').strip()
    if ':' not in s: return None
    p = s.split(':'); h, m = int(p[0]), int(p[1]); sec = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
    v = h * 3600 + m * 60 + sec
    return v + 86400 if h < 12 else v


def shape_funcs():
    """build_transit.py의 버스 경로 모양 함수(sh_*)와 상수(SH_*)만 읽어 씀: 맞춤 규칙은 build_transit.py 한 곳에"""
    tree = ast.parse(open(os.path.join(HERE, 'build_transit.py'), encoding='utf-8').read())
    keep = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith('sh_'):
            keep.append(node)
        elif isinstance(node, ast.Assign):
            names = [e.id for t in node.targets for e in (t.elts if isinstance(t, ast.Tuple) else [t]) if isinstance(e, ast.Name)]
            if names and all(x.startswith('SH_') for x in names):
                keep.append(node)
    ns = {'math': math, 'np': np, 'collections': collections}
    exec(compile(ast.Module(body=keep, type_ignores=[]), 'build_transit.py', 'exec'), ns)
    return ns


raw = open(OLD, 'rb').read()
T = json.loads(gzip.decompress(raw) if OLD.endswith('.gz') else raw)
nbt = json.load(open(NBT, encoding='utf-8'))
by = collections.defaultdict(list)
for r in csv.DictReader(open(os.path.join(D14, 'N버스_정류소_시각표.csv'), encoding='utf-8-sig')):
    by[r['노선']].append(r)
segs = {}
for rt, rs in by.items():
    rs.sort(key=lambda r: int(r['순번']))
    cur, k = [rs[0]], 0
    for a, b in zip(rs, rs[1:]):
        if b['방향'] != a['방향']:
            segs[(rt, k)] = cur; cur = [b]; k += 1
        else:
            cur.append(b)
    segs[(rt, k)] = cur
nb = {r['id']: r for r in T['routes'] if r['mode'] == 'nbus'}

done, rep, reshape = set(), [], []
for r in T['routes']:
    if r['mode'] != 'nbus':
        continue
    rt, di = r['line'], int(r['id'].rsplit('-', 1)[1])
    seg = segs[(rt, di)]
    J = nbt['노선'][rt]['방향'][di]
    want_turn = bool(J.get('회차정류소_앞'))
    if want_turn and di == 0:
        sys.exit(f'[ERROR] {r["id"]}: 회차 정류소는 방향 1에만 넣음')
    turn = segs[(rt, 0)][-1] if di == 1 else None
    ti = nb[f'{rt}-0']['stops'][-1] if di == 1 else None        # 회차 정류소 = 방향 0 마지막 정류소(같은 정류소 번호)
    if di == 1 and (T['stops'][ti][4], T['stops'][ti][0]) != (turn['ARS'], turn['정류소명']):
        sys.exit(f'[ERROR] {rt}: 방향 0 마지막 정류소가 정류소 시각표의 회차 정류소와 다름')
    has_turn = di == 1 and len(r['stops']) == len(seg) + 1 and r['stops'][0] == ti
    k0 = 1 if has_turn else 0                                   # 지금 버전에 회차 정류소가 이미 있으면 그 칸은 빼고 확인
    if [(T['stops'][s][4], T['stops'][s][0]) for s in r['stops'][k0:]] != [(x['ARS'], x['정류소명']) for x in seg]:
        sys.exit(f'[ERROR] {r["id"]}: 지금 버전 정류소가 정류소 시각표와 다름')
    if r['lastBoard'][k0:] != [tsec(x['막차예정']) for x in seg]:
        sys.exit(f'[ERROR] {r["id"]}: 지금 버전 정류소 막차가 정류소 시각표와 다름')
    if J['정류소ID'] != ([turn['정류소ID']] if want_turn else []) + [x['정류소ID'] for x in seg]:
        sys.exit(f'[ERROR] {r["id"]}: 차편 파일의 정류소 순서가 정류소 시각표와 다름')
    trips = [list(t) for t in J['차편']]
    n = len(J['정류소ID'])
    assert all(len(t) == n for t in trips), r['id']
    assert all(t[i] <= t[i + 1] for t in trips for i in range(len(t) - 1)), r['id']
    assert all(trips[j][i] <= trips[j + 1][i] for j in range(len(trips) - 1) for i in range(n)), r['id']
    hw = (trips[-1][0] - trips[0][0]) / max(1, len(trips) - 1)
    rep.append((r['id'], len(r['trips']), len(trips), r['hw'], round(hw / 60, 1)))
    r['trips'] = trips; r['hw'] = round(hw / 60, 1)
    if want_turn or has_turn:
        base = r['stops'][k0:]
        lb = r['lastBoard'][k0:]; fa = r['firstApi'][k0:]; lf = r['lastFix'][k0:]
        if want_turn:            # 회차 정류소 막차 = 방향 1 첫 정류소 막차 − 마지막 차편의 그 구간 시간(차편이 바뀌면 다시 셈)
            lb_turn = None if lb[0] is None else lb[0] - (trips[-1][1] - trips[-1][0])
            r['stops'], r['lastBoard'], r['firstApi'], r['lastFix'] = [ti] + base, [lb_turn] + lb, [False] + fa, [False] + lf
        else:
            r['stops'], r['lastBoard'], r['firstApi'], r['lastFix'] = base, lb, fa, lf
        if want_turn != has_turn:
            reshape.append(r)
    done.add((rt, di))
if done != set(segs):
    sys.exit(f'[ERROR] 바꾼 방향 {len(done)}개: 정류소 시각표 방향 {len(segs)}개와 다름')
old_src = T['src']['nbus']
T['src']['nbus'] = nbt['설명']

# 회차 정류소를 넣거나 뺀 방향의 노선 모양: build_transit.py와 같은 맞춤(sh_match, sh_build)
sh_note = ''
if reshape:
    SHAPES = sys.argv[5] if len(sys.argv) > 5 else None
    if not SHAPES:
        name = (T['src'].get('shape') or {}).get('nbus')
        cand = glob.glob(os.path.join(PROJ, '01_원천데이터', '노선정류소', name)) if name else []
        SHAPES = cand[0] if cand else None
    if not SHAPES or not os.path.exists(SHAPES):
        sys.exit('[ERROR] N노선 경로좌표 csv가 없음: 다섯째 인수로 주세요')
    F = shape_funcs()
    npaths = F['sh_path_rows'](csv.DictReader(open(SHAPES, encoding='utf-8-sig')), lambda x: x['노선'], lambda x: int(x['순번']))

    def make_shape(rr):
        sxy = [(T['stops'][s][1], T['stops'][s][2]) for s in rr['stops']]
        pth = npaths.get(rr['line'])
        if not pth or len(pth) < 2:
            return None, None
        M, _cost = F['sh_match'](pth, sxy)
        if sum(m is not None for m in M) < 2:
            return None, None
        return F['sh_build'](pth, M)
    # 맞춤 함수 및 경로좌표가 지금 버전을 만든 것과 같은지: 방향 0을 다시 내어 비교
    same = sum(1 for k, rr in nb.items() if k.endswith('-0') and make_shape(rr) == (rr.get('sh'), rr.get('si')))
    if same != sum(1 for k in nb if k.endswith('-0')):
        sys.exit(f'[ERROR] 경로좌표로 다시 낸 방향 0 모양이 지금 버전과 다름({same}개만 같음): 다른 경로좌표 파일이거나 build_transit.py 맞춤 함수가 바뀜')
    for rr in reshape:
        enc, si = make_shape(rr)
        if enc is None:
            rr.pop('sh', None); rr.pop('si', None)
        else:
            rr['sh'], rr['si'] = enc, si
    sh_note = f'회차 정류소 {"넣음" if any(nbt["노선"][x["line"]]["방향"][1].get("회차정류소_앞") for x in reshape) else "뺌"} {len(reshape)}방향, 모양 다시 냄(방향 0 {same}개로 맞춤 함수 확인, {os.path.basename(SHAPES)})'

# 다른 값이 그대로인지: 지금 버전을 다시 읽어 바꿔도 되는 값만 새 값으로 덮은 것과 새 버전이 같아야 함
#   (N버스 방향은 trips, hw, 회차 정류소가 있는 방향은 맨 앞 칸 하나의 stops, lastBoard, firstApi, lastFix, 넣거나 뺀 방향은 sh, si도)
O = json.loads(gzip.decompress(raw) if OLD.endswith('.gz') else raw)
TURN_KEYS = ('stops', 'lastBoard', 'firstApi', 'lastFix')
rs_ids = {x['id'] for x in reshape}
for a, b in zip(O['routes'], T['routes']):
    if a['mode'] != 'nbus':
        continue
    keys = ['trips', 'hw']
    if a['stops'] != b['stops'] or a['lastBoard'] != b['lastBoard']:
        ins = b['stops'][1:] == a['stops'] and all(b[k][1:] == a[k] for k in TURN_KEYS)           # 회차 정류소를 넣음
        rem = a['stops'][1:] == b['stops'] and all(a[k][1:] == b[k] for k in TURN_KEYS)           # 뺌
        upd = a['stops'] == b['stops'] and all(a[k][1:] == b[k][1:] for k in TURN_KEYS)            # 맨 앞 칸(회차 정류소 막차)만 바뀜
        assert a['id'].endswith('-1') and (ins or rem or upd), a['id']
        keys += TURN_KEYS
    if a['id'] in rs_ids:
        keys += ['sh', 'si']
    for k in keys:
        if k in b:
            a[k] = b[k]
        else:
            a.pop(k, None)
O['src']['nbus'] = T['src']['nbus']
assert json.dumps(O, ensure_ascii=False, sort_keys=True) == json.dumps(T, ensure_ascii=False, sort_keys=True)

body = json.dumps(T, ensure_ascii=False, separators=(',', ':')).encode('utf-8')     # build_transit.py와 같은 꼴
tmp = OUT + '.tmp'
with open(tmp, 'wb') as f:
    f.write(gzip.compress(body, compresslevel=9, mtime=0) if OUT.endswith('.gz') else body)
os.replace(tmp, OUT)
print('N버스 방향', len(rep), '편도 차편', sum(x[1] for x in rep), '→', sum(x[2] for x in rep))
print('[방향, 옛 차편, 새 차편, 옛 배차, 새 배차]', rep)
if sh_note:
    print(sh_note)
print('src.nbus:', old_src, '→', T['src']['nbus'])
print('→', OUT, len(body), 'B(풀었을 때)', os.path.getsize(OUT), 'B')
