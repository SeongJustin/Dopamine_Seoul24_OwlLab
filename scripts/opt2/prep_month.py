# -*- coding: utf-8 -*-
"""달마다 밤 수요 자료(시뮬레이터 OD) 만들기: 딥러닝 대상표(TOPIS)에서, prep_opday --rule op와 같은 규칙 및 같은 IPF

왜: 시간표 안들은 2026년 8~10월 밤 수요(prep_opday.py --period aug_oct → 운행일 폴더 od_<밤 유형>.npz)로 골랐다.
    다른 달, 특히 12월(패널 숫자로는 휴일 전날 밤 승차가 8~10월보다 40%쯤 많음: 다만 2025-12는 대상표에 밤이 적어 op 규칙으로 1밤뿐,
    meta 참고)에서 어떻게 버티는지 재려고 달마다 수요 파일을 만든다.

무엇을 하나
  달 YYYYMM의 밤 = 그달 1일 밤 ~ 마지막 날 밤(밤 d = d일 23시 ~ d+1일 05시).
  셈은 prep_opday.py의 op 규칙을 그대로 부른다(prep_opday.stop_hour, prep_opday.build_od = prep_nov.build와 같은 IPF):
    승차 및 재차는 04:00, 운행은 03:00에 기준 날짜(운행일)가 바뀜. 반쪽 밤, 승차 및 운행 합이 가운데 값의 절반 미만인 밤,
    기준 날짜 d나 d+1 줄이 나쁘거나 없는 밤은 뺌. 읽는 기준 날짜 창은 prep_opday와 같이 (첫 밤 − 1일) ~ (마지막 밤 + 1일).
  다른 점은 읽는 곳 하나: 02_가공데이터/실측_TOPIS의 CSV 대신 딥러닝 대상표 02_가공데이터/딥러닝/대상/{승차,운행,재차}/<주>.parquet
    (build_targets.py)를 읽고 14개 N노선 줄만 남김. 빈 칸은 0, 숫자는 float64로 바꿔 셈(prep_opday와 같음).
    같은 기준 날짜가 두 파일에 있으면 앞 파일(주간 파일 → 달 파일(2022~2023) → API 파일 순)의 줄만 씀(prep_nov.load_set과 같은 규칙).
    바뀐 지 2분이 안 된 파일(다른 작업이 쓰는 중일 수 있음)은 읽지 않고 멈춤.
  공휴일(밤 유형): prep_nov는 불러올 때 01_원천데이터/달력_특일의 공휴일 표를 읽는다(모듈 맨 위 'HOL = holidays()').
    이 스크립트는 01_원천데이터를 읽지 않으려고 환경 변수 PREP_NOV_HOL_EXTERNAL로 prep_nov의 표 읽기를 건너뛰고 HOL만 바꿔 넣으며(나머지 코드는 그대로),
    공휴일은 딥러닝 패널 달력(패널/panel_v1.npz의 CAL today_off 및 next_off: 같은 공휴일 표 + 2023-12-25)에서 얻는다.
    밤 유형 규칙(다음 날이 토, 일 또는 공휴일이면 휴일전날)은 prep_nov.night_type 그대로. 패널 범위 밖의 달은 --hol-file로 공휴일 표를 줌.
  정류장 순서 확인: 노선마다 TOPIS 순서별 정류소 ID가 routes.json과 다른 칸(승차 및 재차)과 그 칸의 밤 승차 비중을 meta에 적음
    (옛 달은 노선이 바뀌었을 수 있음. 대상표의 승차는 지금 N버스 정류소만 남긴 표라, 없어진 정류소의 승차는 아예 없음 → 재차로 봄).
  노선 모양이 바뀐 노선 옮기기(기본 켬, --no-remap으로 끔): 재차 표의 순서별 출발 정류소가 routes.json과 다른 노선만(2026-08~11은 없음 →
    8~10월 회귀 시험에 영향 없음) 지금 노선 순서로 옮김(remap, align_load). 승차 및 운행은 정류소 ID로(같은 정류소가 두 번이면 순서가 가까운 쪽:
    딥러닝 패널과 같은 규칙), 재차는 날짜마다 두 노선에 다 있는 정류소(기준 정류소) 사이의 옛 구간을 지금 구간에 비례로 붙임
    (새 정류소만 끼면 앞 구간 값을 이어 씀, ID만 바뀌면 이름만 바꿈, 옛 정류소 여럿이 다른 정류소 여럿으로 바뀌면 비례로 나눔).
    지금 노선에 없는 옛 정류소의 승차는 재차와 같은 비례 자리로 옮김(2023-12 N64 밤 승차의 5%). 옮긴 비중 및 간격은 meta의 remap에.
    예: 2026년 7월 전 N61은 4번 정류소가 없어 그 뒤가 한 칸씩 밀림: 옮기지 않으면 수요가 한 정류소 앞에 놓임.
    IPF 재차 오차(휴일 전날, 옮기지 않음 → 옮김): 2023-12 N62 0.261 → 0.005, N73 0.278 → 0.020 및 2026-03 N75 0.063 → 0.036.
  --rule opb(변형): 밤을 뺄지 볼 때 운행 표 대신 승차 및 재차 표를 봄(stop_hour_b). 2025년 12월은 대상표에 운행 줄이 빠진 날이 많아
    op로는 평일 2 및 휴일 전날 1밤만 남음 → opb로 만든 파일은 꼬리표 끝에 b(od_m202512b_*). 기본(op)과 섞지 말고 따로 견줄 것.

입력: 02_가공데이터/딥러닝/대상/{승차,운행,재차}/*.parquet, 02_가공데이터/2단계_최적화/routes.json(prep_opday와 같음),
      02_가공데이터/딥러닝/패널/panel_v1.npz(CAL만) 및 panel_v1_meta.json
출력(--out, 기본 02_가공데이터/2단계_최적화_운행일: 이미 있는 파일은 건너뛰고 덮어쓰지 않음):
  od_m<YYYYMM>_<평일|휴일전날>.npz        평가기(sim.Net)는 OPT2_ODSFX=_m<YYYYMM>로 읽음
  od_m<YYYYMM>_<평일|휴일전날>_meta.json  밤 수, 밤 목록, 뺀 밤과 까닭, 밤 승차(23~05시) 밤마다, 평균, 노선별, IPF 오차, 정류장 순서 확인 및 입력 파일
  stop_hour_m<YYYYMM>.parquet             그달 정류소 및 시간 평균(두 밤 유형, prep_opday의 stop_hour와 같은 열)
사용(프로젝트 맨 위에서, numpy, pandas 및 pyarrow가 있는 Python):
  python scripts/opt2/prep_month.py --months 202512,202601 [--types 평일,휴일전날] [--out 폴더] [--rule opb] [--hol-file 표]
  python scripts/opt2/prep_month.py --range 20260801-20261030 --tag _chk_augoct --out <확인 폴더> --compare ""
        회귀 시험: 8~10월(prep_opday aug_oct와 같은 밤 창)을 이 방법으로 만들어 운행일 폴더의 od<비교 꼬리표>_<밤 유형>.npz와 칸마다 견줌
  python scripts/opt2/prep_month.py --table [--out 폴더]   만든 달들의 밤 수, 밤 승차 및 8~10월과 정류소 상관 표(md)를 찍음
"""
import argparse, calendar, datetime as dt, glob, json, os, re, shutil, sys, tempfile, time
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(HERE))
TG = os.path.join(BASE, '02_가공데이터', '딥러닝', '대상')
PANEL = os.path.join(BASE, '02_가공데이터', '딥러닝', '패널')
OUT_DEF = os.path.join(BASE, '02_가공데이터', '2단계_최적화_운행일')
KINDS = {'board': ('승차', ['정류장_ID']), 'runs': ('운행', ['정류장_ID']), 'load': ('재차', ['출발_정류장_ID', '도착_정류장_ID'])}
TYPES = ('평일', '휴일전날')
FRESH_SEC = 120                      # 이보다 최근에 바뀐 대상표 파일은 쓰는 중일 수 있어 읽지 않음
WEEK_RE = re.compile(r'(\d{4})\.(\d{2})\.(\d{2})-(\d{2})\.(\d{2})$')
MONTH_RE = re.compile(r'_(\d{4})(\d{2})$')
SHARE_FLAG = 0.001                   # 정류장 순서 확인: 어긋난 칸의 밤 승차 비중이 이보다 크면 표시(끝 정류소 ID 차이처럼 승차 0인 칸은 표시 안 함)
REF_SH = {'': 'stop_hour', '_nov': 'stop_hour_2611'}   # --compare 꼬리표 → 운행일 폴더의 stop_hour 파일 이름


def log(s):
    print(f'{time.strftime("%H:%M:%S")} {s}', flush=True)


def d8(x):
    return dt.datetime.strptime(str(x), '%Y%m%d').date()


# 공휴일: 패널 달력(+ 선택 --hol-file)

def panel_holidays():
    """패널 CAL에서 쉬는 날(today_off, 마지막 다음 날은 next_off) 가운데 평일인 날 = 공휴일. 돌려줌: (공휴일 set, 첫날, 마지막 날)"""
    m = json.load(open(os.path.join(PANEL, 'panel_v1_meta.json'), encoding='utf-8'))
    with np.load(os.path.join(PANEL, 'panel_v1.npz')) as z:
        C = z['CAL']
    nm = m['cal_names']
    d0 = dt.date.fromisoformat(m['D0'])
    if C.shape[0] != m['ND'] or nm[:7] != [f'dow{k}' for k in range(7)]:
        raise SystemExit('[멈춤] 패널 달력과 meta가 어긋남(패널을 다시 만드는 중일 수 있음): 몇 분 뒤 다시')
    if not (C[:, :7].argmax(1) == np.array([(d0 + dt.timedelta(days=i)).weekday() for i in range(len(C))])).all():
        raise SystemExit('[멈춤] 패널 달력의 요일이 meta의 D0와 맞지 않음: 몇 분 뒤 다시')
    nx = C[:, nm.index('next_off')] > 0.5
    off = np.append(C[:, nm.index('today_off')] > 0.5, nx[-1])
    if not (off[1:] == nx).all():
        raise SystemExit('[멈춤] 패널 달력의 today_off와 next_off가 맞지 않음')
    days = [d0 + dt.timedelta(days=i) for i in range(len(off))]
    return {d.strftime('%Y%m%d') for d, o in zip(days, off) if o and d.weekday() < 5}, days[0], days[-1]


def file_holidays(path):
    """--hol-file: 특일 표와 같은 꼴(locdate 및 isHoliday). 그 표에 있는 해의 1/1 ~ 12/31을 덮는 것으로 봄"""
    h = pd.read_csv(path, dtype=str, encoding='utf-8-sig')
    col = [c for c in h.columns if 'locdate' in c.lower() or '날짜' in c][0]
    dd = h[col].str.replace('-', '').str[:8]
    s = set(dd[h['isHoliday'] == 'Y']) if 'isHoliday' in h.columns else set(dd)
    ys = sorted({int(x[:4]) for x in dd})
    return s, dt.date(ys[0], 1, 1), dt.date(ys[-1], 12, 31)


def load_prep(hol):
    """prep_nov 및 prep_opday를 불러옴. prep_nov의 공휴일(HOL, 01_원천데이터 공휴일 표 읽기)만 주어진 hol로 바꾸고
    나머지 코드(night_type, melt, to_num 및 build = IPF)는 그대로. prep_opday는 보통대로 import(이 prep_nov를 씀)."""
    os.environ['PREP_NOV_HOL_EXTERNAL'] = '1'
    import prep_nov as mod
    mod.HOL = set(hol)
    import prep_opday
    if prep_opday.pn is not mod:
        raise SystemExit('[멈춤] prep_opday가 다른 prep_nov를 불러옴')
    return mod, prep_opday


# 대상표 읽기

def file_span(stem):
    """파일 이름의 날짜 범위와 우선순위(0 주간, 1 달, 2 API). 주간 '..._2026.09.07-09.13', 달 '..._202201'(2022~2023 zip), API 'API_2026.11.23-11.28'"""
    m = WEEK_RE.search(stem)
    if m:
        y, mo, d, mo2, d2 = map(int, m.groups())
        return (2 if stem.startswith('API_') else 0), dt.date(y, mo, d), dt.date(y + (1 if mo2 < mo else 0), mo2, d2)
    m = MONTH_RE.search(stem)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        return 1, dt.date(y, mo, 1), dt.date(y, mo, calendar.monthrange(y, mo)[1])
    return None


def target_files(sub, a, b):
    """대상표 폴더 sub에서 날짜 창 [a, b]와 겹치는 파일: 주간 파일(시작일 순) → 달 파일 → API 파일 순"""
    out = []
    for p in glob.glob(os.path.join(TG, sub, '*.parquet')):
        stem = os.path.splitext(os.path.basename(p))[0]
        sp = file_span(stem)
        if sp is None:
            log(f'  [주의] 이름에서 날짜를 못 읽은 파일 건너뜀: {sub}/{stem}')
            continue
        if sp[2] >= a and sp[1] <= b:
            out.append((sp[0], sp[1], sp[2], p))
    return sorted(out)


def load_kind(pn, key, d0, d1):
    """기준 날짜 d0~d1(YYYYMMDD) 및 N노선 14개 줄. prep_opday.load_extracted와 같은 손질(빈 칸 0, 똑같은 줄 뺌, 순서 int)"""
    sub, ids = KINDS[key]
    files = target_files(sub, d8(d0), d8(d1))
    parts, seen, used = [], set(), []
    for _, a, b, p in files:
        age = time.time() - os.path.getmtime(p)
        if age < FRESH_SEC:
            raise SystemExit(f'[멈춤] {sub}/{os.path.basename(p)}가 {age:.0f}초 전에 바뀜(쓰는 중일 수 있음): 몇 분 뒤 다시')
        df = pd.read_parquet(p)
        df['기준_날짜'] = df['기준_날짜'].astype(str).str[:8]
        df = df[df['노선_ID'].isin(pn.CITY) & (df['기준_날짜'] >= d0) & (df['기준_날짜'] <= d1)]
        dates = set(df['기준_날짜'].unique())
        dup = dates & seen
        if dup:
            log(f'  [주의] {sub}/{os.path.basename(p)}: 앞 파일에 이미 있는 기준 날짜 {sorted(dup)} 줄은 뺌(앞 파일 우선)')
            df = df[~df['기준_날짜'].isin(dup)]
        seen |= dates
        parts.append(df)
        used.append(os.path.basename(p))
    if not parts:
        raise SystemExit(f'[멈춤] {sub}: 기준 날짜 {d0}~{d1}와 겹치는 대상표 파일이 없음')
    df = pd.concat(parts, ignore_index=True)
    idc = ['기준_날짜', '노선_ID'] + ids
    for c in df.columns:
        if c in idc:
            df[c] = df[c].astype(object).where(df[c].notna(), '').astype(str)
        else:
            df[c] = pd.to_numeric(df[c], errors='coerce').astype('float64')
    df = pn.to_num(df, set(idc))
    n_all = len(df)
    df = df.drop_duplicates()
    df['정류장_순서'] = df['정류장_순서'].astype(int)
    dupk = int(df.duplicated(['기준_날짜', '노선_ID', ids[0], '정류장_순서']).sum())
    log(f'  {key}: 대상표 {sub} 파일 {len(used)}개, 기준 날짜 {d0}~{d1} N노선 14개 {len(df):,}줄 '
        f'(똑같은 줄 {n_all - len(df)} 뺌, 열쇠만 같은 줄 {dupk}), 있는 기준 날짜 {len(seen)}일')
    return df, used


# 정류장 순서 확인 및 밤 승차

def night_board(pn, df):
    """승차 표 줄마다 밤 시간(23~05시) 승차 합"""
    return df[[f'승차_승객_수_{h:02d}시' for h in pn.HOURS]].sum(axis=1).to_numpy()


def seq_check(pn, R, board, load):
    """노선마다(옮기기 전 표로): 승차 및 재차 표의 (순서, 정류소 ID)가 routes.json과 다른 순서 수, 재차에는 있는데 승차에는 없는 순서 수,
    창 안 승차 표의 밤 시간(23~05시) 승차 가운데 어긋난 칸 비중"""
    out = {}
    for rid, rt in pn.CITY.items():
        ids = {s['seq']: s['id'] for s in R[rt]['stops']}
        rec = {'N': len(ids)}
        seqs = {}
        for nm, df, col in (('board', board, '정류장_ID'), ('load', load, '출발_정류장_ID')):
            sub = df[df['노선_ID'] == rid][['정류장_순서', col]].drop_duplicates()
            mis = sorted({int(q) for q, s in zip(sub['정류장_순서'], sub[col]) if ids.get(int(q)) != s})
            seqs[nm] = set(int(q) for q in sub['정류장_순서'])
            rec[nm] = {'seqs': len(seqs[nm]), 'max_seq': max(seqs[nm]) if seqs[nm] else 0, 'mismatch': len(mis), 'ex': mis[:6]}
        rec['load_not_in_board'] = len(seqs['load'] - seqs['board'])
        b = board[board['노선_ID'] == rid]
        nb = night_board(pn, b)
        bad = np.array([ids.get(int(q)) != s for q, s in zip(b['정류장_순서'], b['정류장_ID'])], dtype=bool)
        rec['board_share_mismatch'] = round(float(nb[bad].sum() / nb.sum()), 4) if nb.sum() > 0 else None
        out[rt] = rec
    return out


def align_load(sub, ids, occ):
    """한 노선의 재차 줄(그 날짜 TOPIS 순서)을 지금 노선(routes.json) 순서로 맞춤: 날짜마다 따로.
    옛 정류소 줄을 순서대로 보며 지금 노선에도 있는 정류소(기준 정류소, 순서가 늘어나는 것만)끼리 짝짓고,
    기준 정류소 a → 다음 기준 정류소 b 사이의 옛 구간 g_old개를 지금 구간 g_cur개에 비례로 붙임(i번째 지금 구간 ← 옛 구간 floor(i × g_old/g_cur)).
      g_old = g_cur = 1: 그대로 옮김 / 새 정류소만 낌(g_old 1 < g_cur): 앞 구간 값을 이어 씀(그 정류소에서 타고 내린 사람 0)
      정류소 ID만 바뀜(g_old = g_cur): 순서대로 이름만 바꿈 / 옛 정류소 여럿이 다른 정류소 여럿으로 바뀜(예: N75 2026-07 전 회차 쪽):
      비례로 나눔: 옛 회차 정류소에서 내린 사람이 지금 노선의 비슷한 자리에서 내림(앞 구간 값을 그대로 이으면 회차를 지나 타는 사람이 생김)
    마지막 기준 정류소 뒤: 마지막 줄의 도착 정류소가 지금 노선에 있으면 그곳까지를 같은 규칙으로. 첫 기준 정류소 앞은 비워 둠.
    돌려줌: (새 재차 줄, [(날짜, 기준 정류소가 아닌 지금 순서 k)], {(날짜, 옛 순서): 지금 순서}: 지금 노선에 없는 옛 정류소 자리, 간격 요약)"""
    src, tgt, fills, omap, gaps = [], [], [], {}, {}
    for d, g in sub.groupby('기준_날짜', sort=True):
        g = g.sort_values('정류장_순서')
        oid = g['출발_정류장_ID'].tolist()
        oseq = [int(q) for q in g['정류장_순서']]
        cur = [min(occ[s_], key=lambda t: abs(t - q)) if s_ in occ else -1 for s_, q in zip(oid, oseq)]
        anc, last = [], 0
        for i, c in enumerate(cur):
            if c > last:
                anc.append(i)
                last = c
        if not anc:
            continue
        dest = str(g['도착_정류장_ID'].iloc[-1])
        xl = anc[-1]
        tail = min(occ[dest], key=lambda t: abs(t - (cur[xl] + len(g) - xl))) if dest in occ else -1
        ends = [(cur[y], y) for y in anc[1:]] + [(tail, len(g)) if tail > cur[xl] else (cur[xl] + 1, xl + 1)]
        for x, (b_cur, y) in zip(anc, ends):
            a_cur, g_old = cur[x], y - x
            g_cur = b_cur - a_cur
            if g_old != 1 or g_cur != 1:
                gaps.setdefault((int(a_cur), int(b_cur), int(g_old), int(g_cur)), 0)
                gaps[(int(a_cur), int(b_cur), int(g_old), int(g_cur))] += 1
            for i in range(g_cur):
                src.append(g.index[x + (i * g_old) // g_cur])
                tgt.append(a_cur + i)
                if i > 0:
                    fills.append((d, a_cur + i))
            for j in range(x + 1, y):                     # 지금 노선에 없는 옛 정류소 → 같은 비례 자리(승차 줄 옮기기용)
                if cur[j] < 0:
                    omap[(d, oseq[j])] = a_cur + ((j - x) * g_cur) // g_old
    out = sub.loc[src].copy()
    out['정류장_순서'] = tgt
    out['출발_정류장_ID'] = [ids[k] for k in tgt]
    out['도착_정류장_ID'] = [ids.get(k + 1, '') for k in tgt]
    return out.reset_index(drop=True), fills, omap, gaps


def remap(pn, R, board, runs, load):
    """노선 모양이 routes.json과 다른 노선(재차 표의 순서별 출발 정류소 ID가 하나라도 다름. 예: N61 및 N75는 2026년 7월 전, N16은 6월 전)만
    지금 노선 순서로 옮김. 노선 모양이 같은 노선 및 날짜는 손대지 않음(2026-08~11은 해당 없음 → 8~10월 회귀 시험에 영향 없음).
      재차: align_load(기준 정류소 정류소 사이를 비례로 붙임).
      승차 및 운행: 정류소 ID로 지금 노선 순서에 붙임(같은 정류소가 두 번이면 순서가 가까운 쪽: 딥러닝 패널 map_nodes와 같은 규칙).
        지금 노선에 없는 정류소 줄은 재차 맞춤의 같은 자리로 옮기고(omap), 그 자리도 없으면 뺌(뺀 밤 승차 비중을 적음). 옮긴 뒤 키가 같은 줄은 더함.
        기준 정류소가 아닌 지금 정류소(새로 생긴 정류소 등)에는 0인 줄을 둠: prep_opday.stop_hour가 재차를 운행 및 승차 줄에 왼쪽으로 붙이므로
        줄이 있어야 재차가 남음(비워 두면 IPF가 '그 정류소에서 모두 내림'으로 셈)."""
    info = {}
    tabs = {'board': board, 'runs': runs, 'load': load}
    num = {k: [c for c in tabs[k].columns if c not in ('기준_날짜', '노선_ID', '정류장_ID', '출발_정류장_ID', '도착_정류장_ID', '정류장_순서')]
           for k in tabs}
    for rid, rt in pn.CITY.items():
        ids = {int(s_['seq']): str(s_['id']) for s_ in R[rt]['stops']}
        lr = load[load['노선_ID'] == rid]
        mm = np.array([ids.get(int(q)) != s_ for q, s_ in zip(lr['정류장_순서'], lr['출발_정류장_ID'])], dtype=bool)
        if not mm.any():
            continue
        occ = {}
        for q, s_ in ids.items():
            occ.setdefault(s_, []).append(q)
        rec = {'old_geometry_dates': int(lr.loc[mm, '기준_날짜'].nunique()), 'dates': int(lr['기준_날짜'].nunique())}
        fills, omap = [], {}
        for nm, col in (('load', '출발_정류장_ID'), ('board', '정류장_ID'), ('runs', '정류장_ID')):
            df = tabs[nm]
            msk = (df['노선_ID'] == rid).to_numpy()
            sub = df[msk].copy()
            if nm == 'load':
                sub, fills, omap, gaps = align_load(sub, ids, occ)
                rec['filled_load_rows'] = len(fills)
                rec['filled_seqs'] = sorted({int(k) for _, k in fills})
                top = sorted(gaps.items(), key=lambda kv: -kv[1])[:6]
                rec['gaps'] = [{'cur_from': k[0], 'cur_to': k[1], 'old_segs': k[2], 'cur_segs': k[3], 'dates': v} for k, v in top]
            else:
                new = np.array([min(occ[s_], key=lambda t: abs(t - int(q))) if s_ in occ else omap.get((d, int(q)), -1)
                                for s_, q, d in zip(sub[col], sub['정류장_순서'], sub['기준_날짜'])], dtype=int)
                if nm == 'board':
                    nb = night_board(pn, sub)
                    tot = nb.sum()
                    off = np.array([s_ not in occ for s_ in sub[col]], dtype=bool)
                    rec['board_share_dropped'] = round(float(nb[new < 0].sum() / tot), 4) if tot > 0 else None
                    rec['board_share_moved_off_route'] = round(float(nb[off & (new > 0)].sum() / tot), 4) if tot > 0 else None
                    rec['dropped_stops'] = sorted(set(sub.loc[new < 0, col]))
                    rec['moved_rows'] = int((new != sub['정류장_순서'].to_numpy()).sum())
                sub['정류장_순서'] = new
                sub = sub[new > 0]
                sub[col] = [ids[k] for k in sub['정류장_순서']]
                keys = ['기준_날짜', '노선_ID', col, '정류장_순서']
                if sub.duplicated(keys).any():
                    rec[f'{nm}_merged_rows'] = int(sub.duplicated(keys).sum())
                    agg = {c: ('sum' if c in num[nm] else 'first') for c in sub.columns if c not in keys}
                    sub = sub.groupby(keys, as_index=False).agg(agg)
                if fills:
                    z = pd.DataFrame({'기준_날짜': [d for d, _ in fills], '노선_ID': rid, col: [ids[k] for _, k in fills],
                                      '정류장_순서': [int(k) for _, k in fills], **{c: 0.0 for c in num[nm]}})
                    have = set(zip(sub['기준_날짜'], sub['정류장_순서']))
                    z = z[[(d, k) not in have for d, k in zip(z['기준_날짜'], z['정류장_순서'])]].drop_duplicates(['기준_날짜', '정류장_순서'])
                    sub = pd.concat([sub, z[sub.columns]], ignore_index=True)
            sub['정류장_순서'] = sub['정류장_순서'].astype(df['정류장_순서'].dtype)
            tabs[nm] = pd.concat([df[~msk], sub], ignore_index=True)
        info[rt] = rec
    return tabs['board'], tabs['runs'], tabs['load'], info


def stop_hour_b(pn, po, runs, board, load, n0, n1):
    """--rule opb(변형, 기본 아님): prep_opday.stop_hour(rule op)와 같은 셈이되 밤을 뺄 때 운행 표 대신 승차 및 재차 표를 봄.
    시뮬레이터 수요는 승차(lam, B)와 재차(L, IPF)만 쓰므로, 대상표의 운행 줄만 많이 빠진 달(2025년 12월: 운행 기준 날짜 33일 중 18일)에
    쓸 밤을 살리려는 것. 밤 붙이기, 합치기 및 평균은 op와 같고, 다른 것은 셋뿐:
      반쪽 밤 = 그대로(23 및 0~3시가 있어야 함) / 낮은 밤 = 밤 승차 합 또는 재차 합이 가운데 값의 절반 미만(op는 승차 및 운행)
      나쁜 기준 날짜 줄 = 21~05시 승차 합 또는 재차 합이 가운데 값의 절반 미만이거나 창 안에 줄이 없음(op는 승차 및 운행)"""
    rm = pn.melt(runs, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '버스운행횟수_{:02d}시').rename(columns={'v': 'runs'})
    bm = pn.melt(board, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '승차_승객_수_{:02d}시').rename(columns={'v': 'board'})
    lm = pn.melt(load, ['기준_날짜', '노선_ID', '출발_정류장_ID', '정류장_순서'], '재차인원합_{}시').rename(
        columns={'v': 'load_sum', '출발_정류장_ID': '정류장_ID'})
    key = ['night', '노선_ID', '정류장_ID', '정류장_순서', 'hour']
    parts = []
    for df, kind in ((rm, 'runs'), (bm, 'board'), (lm, 'load')):
        df = df[df['hour'].isin(pn.HOURS_NIGHT)].copy()
        df['night'] = po.assign_night(df, 'op', kind)
        df = df.drop(columns=['기준_날짜'])
        if df.duplicated(key).any():
            raise SystemExit(f'[멈춤] {kind}: 밤을 붙인 뒤 열쇠가 같은 줄이 있음')
        parts.append(df)
    m = parts[0].merge(parts[1], on=key, how='outer').merge(parts[2], on=key, how='left')
    m = m[(m['night'] >= n0) & (m['night'] <= n1)]
    nights = sorted(m['night'].unique())
    m['ntype'] = m['night'].map({n: pn.night_type(n) for n in nights})
    have = m.groupby('night')['hour'].agg(lambda s: set(s))
    full = [n for n, hs in have.items() if {23, 0, 1, 2, 3}.issubset(hs)]
    half = sorted(set(nights) - set(full))
    tot = m.groupby('night')[['board', 'load_sum']].sum()
    bad = sorted(int(n) for n in tot.index[(tot['board'] < 0.5 * tot['board'].median()) | (tot['load_sum'] < 0.5 * tot['load_sum'].median())])
    hb = [f'승차_승객_수_{h:02d}시' for h in pn.HOURS_NIGHT]
    hl = [f'재차인원합_{h}시' for h in pn.HOURS_NIGHT]
    tb = board.groupby(board['기준_날짜'].astype(str).str[:8])[hb].sum().sum(axis=1)
    tl = load.groupby(load['기준_날짜'].astype(str).str[:8])[hl].sum().sum(axis=1)
    alld = sorted(set(tb.index) | set(tl.index))
    tb, tl = tb.reindex(alld, fill_value=0), tl.reindex(alld, fill_value=0)
    rows_bad = {x for x in alld if tb[x] < 0.5 * tb.median() or tl[x] < 0.5 * tl.median()}
    span = pd.date_range(pd.Timestamp(po.ymd(n0, -1)), pd.Timestamp(po.ymd(n1, 1))).strftime('%Y%m%d')
    rows_bad |= {x for x in span if x not in set(alld)}
    row_drop = sorted(int(n) for n in nights if po.ymd(n) in rows_bad or po.ymd(n, 1) in rows_bad)
    drop = sorted(set(int(x) for x in half) | set(bad) | set(row_drop))
    m = m[m['night'].isin(full) & ~m['night'].isin(bad) & ~m['night'].isin(row_drop)]
    cnt = m.groupby('ntype')['night'].nunique().to_dict()
    g = m.groupby(['노선_ID', '정류장_순서', '정류장_ID', 'ntype', 'hour'])[['runs', 'board', 'load_sum']].sum().reset_index()
    g['nights'] = g['ntype'].map(cnt)
    for c in ('runs', 'board', 'load_sum'):
        g[c] = g[c] / g['nights']
    g['route'] = g['노선_ID'].map(pn.CITY)
    g = g.rename(columns={'정류장_순서': 'seq', '정류장_ID': 'stop'}).drop(columns=['노선_ID'])
    per_night = m[m['hour'].isin(pn.HOURS)].groupby(['night', 'ntype'])['board'].sum().reset_index()
    meta = {'rule': 'opb', 'cut_hour': po.CUT, 'excluded_by_option': [],
            'nights': {k: int(v) for k, v in cnt.items()},
            'nights_list': {k: sorted(int(n) for n in m.loc[m['ntype'] == k, 'night'].unique()) for k in cnt},
            'dropped': drop, 'dropped_half': [int(x) for x in half], 'dropped_low': bad,
            'dropped_rows': row_drop, 'bad_rows': sorted(rows_bad),
            'period': f'{n0}~{n1} 밤', 'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'),
            'board_23_05_per_night_mean': {k: round(float(per_night.loc[per_night['ntype'] == k, 'board'].mean()), 1) for k in cnt}}
    return g, meta


def seq_flag(v):
    """표시할 어긋남: 재차 순서별 정류소가 다름, 재차에만 있는 순서 및 어긋난 칸의 밤 승차 비중 > SHARE_FLAG
    (8~10월에도 끝 순서(N)나 1번은 승차 표의 ID가 routes.json과 다르지만 승차 0이라 표시하지 않음)"""
    return bool(v['load']['mismatch'] or v['load_not_in_board'] or (v['board_share_mismatch'] or 0) > SHARE_FLAG)


def per_night_board(pn, po, board, nights):
    """밤마다 N노선 승차(23~05시): prep_opday.stop_hour의 per_night와 같은 셈(승차 줄만 같은 밤 규칙으로)"""
    bm = pn.melt(board, ['기준_날짜', '노선_ID', '정류장_ID', '정류장_순서'], '승차_승객_수_{:02d}시')
    bm = bm[bm['hour'].isin(pn.HOURS)].copy()
    bm['night'] = po.assign_night(bm, 'op', 'board')
    s = bm[bm['night'].isin(nights)].groupby('night')['v'].sum()
    return {int(k): round(float(v), 1) for k, v in s.items()}


# 한 달(또는 한 창) 만들기

def build_window(pn, po, R, n0, n1, tag, types_, out_dir, label, hol_src, rule='op', do_remap=True):
    """밤 n0~n1을 만들어 out_dir에 od{tag}_<밤 유형>.npz, _meta.json 및 stop_hour{tag}.parquet(없을 때만)"""
    todo = [nt for nt in types_ if not os.path.exists(os.path.join(out_dir, f'od{tag}_{nt}.npz'))]
    for nt in types_:
        npz, mj = os.path.join(out_dir, f'od{tag}_{nt}.npz'), os.path.join(out_dir, f'od{tag}_{nt}_meta.json')
        if os.path.exists(npz) and not os.path.exists(mj):
            raise SystemExit(f'[멈춤] {os.path.basename(npz)}는 있는데 meta가 없음: 직접 확인 필요(덮어쓰지 않음)')
        if not os.path.exists(npz) and os.path.exists(mj):
            raise SystemExit(f'[멈춤] {os.path.basename(mj)}만 있고 npz가 없음: 직접 확인 필요(덮어쓰지 않음)')
    if not todo:
        log(f'[{label}] 이미 있음: 건너뜀 (od{tag}_{", ".join(types_)})')
        return None
    t0 = time.time()
    d0, d1 = po.ymd(n0, -1), po.ymd(n1, 1)
    log(f'=== [{label}] 밤 {n0}~{n1}, 기준 날짜 {d0}~{d1}, 꼬리표 {tag}, 만들 밤 유형 {todo} ===')
    board, f_b = load_kind(pn, 'board', d0, d1)
    runs, f_r = load_kind(pn, 'runs', d0, d1)
    load, f_l = load_kind(pn, 'load', d0, d1)
    sc = seq_check(pn, R, board, load)
    bad = {rt: (v['board']['mismatch'], v['load']['mismatch'], v['load_not_in_board'], v['board_share_mismatch'])
           for rt, v in sc.items() if seq_flag(v)}
    log('정류장 순서 확인: ' + ('모든 노선 routes.json과 같음(승차 0인 끝 정류소 ID 차이 빼고)' if not bad else
                          ' / '.join(f'{rt} 승차 어긋남 {a}, 재차 어긋남 {b}, 재차만 있는 순서 {c}, 어긋난 칸 승차 비율 {d}' for rt, (a, b, c, d) in bad.items())))
    rinfo = {}
    if do_remap:
        board, runs, load, rinfo = remap(pn, R, board, runs, load)
        if rinfo:
            log('노선 모양이 다른 노선을 지금 노선 순서로 옮김: ' + ' / '.join(
                f"{rt} 옛 모양 날짜 {v['old_geometry_dates']}/{v['dates']}, 옮긴 승차 줄 {v['moved_rows']}, 노선 밖 정류소 승차를 같은 자리로 옮긴 몫 "
                f"{v['board_share_moved_off_route']}, 뺀 비율 {v['board_share_dropped']}, 기준 정류소가 아닌 자리 재차 {v['filled_load_rows']}줄 순서 {v['filled_seqs'][:8]}, 간격 "
                + ', '.join(f"{g['cur_from']}→{g['cur_to']}(옛 {g['old_segs']}, 지금 {g['cur_segs']})" for g in v['gaps'][:3]) for rt, v in rinfo.items()))
    if rule == 'opb':
        H, meta = stop_hour_b(pn, po, runs, board, load, n0, n1)
    else:
        H, meta = po.stop_hour(runs, board, load, 'op', n0, n1)
    log(f"밤({rule}): 평일 {meta['nights'].get('평일', 0)}, 휴일전날 {meta['nights'].get('휴일전날', 0)}, 뺀 밤 {meta['dropped']}"
        f" (반쪽 {meta['dropped_half']}, 낮음 {meta['dropped_low']}, d나 d+1 줄 나쁨 {meta['dropped_rows']})"
        f", 밤 승차(23~05시) 평균 {meta['board_23_05_per_night_mean']}")
    sh = os.path.join(out_dir, f'stop_hour{tag}.parquet')
    if not os.path.exists(sh):
        H.to_parquet(sh + '.tmp', index=False)
        os.replace(sh + '.tmp', sh)
    hol_in = sorted(x for x in pn.HOL if d0 <= x <= po.ymd(n1, 1))
    made = []
    for nt in todo:
        if meta['nights'].get(nt, 0) == 0:
            log(f'  [주의] {nt}: 쓸 밤이 없어 만들지 않음')
            continue
        nl = meta['nights_list'][nt]
        pnb = per_night_board(pn, po, board, nl)
        mean_chk = float(np.mean(list(pnb.values())))
        if abs(mean_chk - meta['board_23_05_per_night_mean'][nt]) > 0.11:
            raise SystemExit(f'[멈춤] 밤마다 승차 평균 {mean_chk:.1f}이 stop_hour 평균 {meta["board_23_05_per_night_mean"][nt]}과 다름')
        tmp = tempfile.mkdtemp(prefix='prep_month_')
        rep = po.build_od(R, H, nt, tmp, tag)
        g = H[(H['ntype'] == nt) & H['hour'].isin(pn.HOURS)]
        mt = {'what': '달별 밤 수요(시뮬레이터 OD): scripts/opt2/prep_month.py (prep_opday op 규칙, prep_nov.build IPF, 딥러닝 대상표에서)',
              'label': label, 'ntype': nt, 'tag': tag, 'odsfx_for_sim': tag, 'rule': rule, 'cut_hour': meta['cut_hour'],
              'remap': {'on': do_remap, 'routes': rinfo},
              'nights_window': f'{n0}~{n1}', 'rows_window': f'{d0}~{d1}',
              'nights': int(meta['nights'][nt]), 'nights_list': nl,
              'nights_all_types': meta['nights'],
              'dropped': meta['dropped'], 'dropped_half': meta['dropped_half'], 'dropped_low': meta['dropped_low'],
              'dropped_rows': meta['dropped_rows'], 'bad_rows': meta['bad_rows'],
              'dropped_this_type': [n for n in meta['dropped'] if pn.night_type(n) == nt],
              'board_23_05_per_night_mean': meta['board_23_05_per_night_mean'][nt],
              'board_23_05_per_night': pnb,
              'board_23_05_by_route_mean': {rt: round(float(v), 1) for rt, v in g.groupby('route')['board'].sum().items()},
              'ipf': [{'route': r[0], 'board': int(r[1]), 'alight': int(r[2]), 'load_err': r[3]} for r in rep],
              'seq_check': sc,
              'holidays': {'source': hol_src, 'in_rows_window': hol_in},
              'inputs': {'승차': f_b, '운행': f_r, '재차': f_l},
              'made': dt.datetime.now().strftime('%Y-%m-%d %H:%M'), 'secs': round(time.time() - t0, 1)}
        dst = os.path.join(out_dir, f'od{tag}_{nt}.npz')
        mj = os.path.join(out_dir, f'od{tag}_{nt}_meta.json')
        if os.path.exists(dst) or os.path.exists(mj):
            raise SystemExit(f'[멈춤] {os.path.basename(dst)}가 그새 생김: 덮어쓰지 않음')
        json.dump(mt, open(mj + '.tmp', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        os.replace(mj + '.tmp', mj)
        shutil.move(os.path.join(tmp, f'od{tag}_{nt}.npz'), dst)
        os.rmdir(tmp)
        log(f'  [{nt}] 밤 {mt["nights"]}, 밤 승차 평균 {mt["board_23_05_per_night_mean"]:,.1f}, IPF 재차 오차 '
            + ' '.join(f'{r[0]}:{r[3]}' for r in rep) + f' → {os.path.basename(dst)}')
        made.append(nt)
    log(f'[{label}] 끝 {time.time() - t0:.0f}초, 만든 밤 유형 {made}')
    return H, meta


# 회귀 시험 및 표

def compare(pn, out_dir, tag, ref, ref_dir):
    """out_dir/od{tag}_<밤 유형>.npz를 ref_dir/od{ref}_<밤 유형>.npz와 칸마다 견줌(+ stop_hour 및 밤 목록)"""
    res = {}
    shn = REF_SH.get(ref)
    if shn and os.path.exists(os.path.join(ref_dir, f'{shn}.parquet')):
        old = pd.read_parquet(os.path.join(ref_dir, f'{shn}.parquet'))
        new = pd.read_parquet(os.path.join(out_dir, f'stop_hour{tag}.parquet'))
        k = ['route', 'seq', 'stop', 'ntype', 'hour']
        m = old.merge(new, on=k, how='outer', suffixes=('_old', '_new'), indicator=True)
        log(f'[비교] stop_hour 칸: 기준 {len(old):,}, 새 {len(new):,}, 짝 {m["_merge"].value_counts().to_dict()}')
        for c in ('runs', 'board', 'load_sum', 'nights'):
            dd = (m[f'{c}_old'] - m[f'{c}_new']).abs()
            log(f'[비교]   {c}: 가장 큰 차이 {dd.max():.6g}, 합 기준 {m[f"{c}_old"].sum():,.3f}, 새 {m[f"{c}_new"].sum():,.3f}')
        mo = os.path.join(ref_dir, f'{shn}_meta.json')
        if os.path.exists(mo):
            om = json.load(open(mo, encoding='utf-8'))
            for nt in TYPES:
                nm = json.load(open(os.path.join(out_dir, f'od{tag}_{nt}_meta.json'), encoding='utf-8'))
                log(f'[비교] {nt} 밤 목록 같음 {om["nights_list"].get(nt) == nm["nights_list"]} (기준 {len(om["nights_list"].get(nt, []))}, 새 {nm["nights"]})'
                    f', 뺀 밤 기준 {om["dropped"]}, 새 {nm["dropped"]}, 밤 승차 평균 기준 {om["board_23_05_per_night_mean"].get(nt)}, 새 {nm["board_23_05_per_night_mean"]}')
    for nt in TYPES:
        a = np.load(os.path.join(ref_dir, f'od{ref}_{nt}.npz'))
        b = np.load(os.path.join(out_dir, f'od{tag}_{nt}.npz'))
        same_keys = sorted(a.files) == sorted(b.files)
        by = {}
        for x in a.files:
            kind = x.split('__')[1]
            da = np.abs(a[x] - b[x])
            rel = float(da.max() / max(np.abs(a[x]).max(), 1e-12))
            ab, rl = by.get(kind, (0.0, 0.0))
            by[kind] = (max(ab, float(da.max())), max(rl, rel))
        res[nt] = {'same_keys': same_keys, 'by_kind': by}
        log(f'[비교] od{ref}_{nt} 대 새 파일: 열쇠 같음 {same_keys}, 종류별 가장 큰 차이(절대 / 그 종류 최댓값 대비) '
            + ', '.join(f'{k} {v[0]:.3g} / {v[1]:.3g}' for k, v in by.items()))
    return res


def table(out_dir, base_dir):
    """만든 달 표: 밤 수, 밤 승차(23~05시) 평균, 8~10월 대비 및 노드(노선 × 순서) 승차 상관.
    대비와 상관은 시뮬레이터가 쓰는 승차율 lam(23~05시, 노드별 합)으로 8~10월 od_<밤 유형>.npz와 견줌"""
    metas = sorted(glob.glob(os.path.join(out_dir, 'od_m*_*_meta.json')))
    ref = {nt: np.load(os.path.join(base_dir, f'od_{nt}.npz')) for nt in TYPES}
    rows = []
    for p in metas:
        m = json.load(open(p, encoding='utf-8'))
        nt, tag = m['ntype'], m['tag']
        z = np.load(os.path.join(out_dir, f'od{tag}_{nt}.npz'))
        keys = sorted(x for x in z.files if x.endswith('__lam'))
        a = np.concatenate([z[x].sum(1) for x in keys]); b = np.concatenate([ref[nt][x].sum(1) for x in keys])
        rows.append({'달': tag[2:], '밤 유형': nt, '밤 수': m['nights'], '뺀 밤': len(m['dropped_this_type']),
                     '밤 승차(23~05시) 평균': m['board_23_05_per_night_mean'], '8~10월 대비': float(a.sum() / b.sum()),
                     '정류소 상관': float(np.corrcoef(a, b)[0, 1]),
                     '어긋난 칸 노선': ','.join(rt for rt, v in m['seq_check'].items() if seq_flag(v))})
    T = pd.DataFrame(rows)
    if T.empty:
        print('만든 달이 없음')
        return T
    lines = ['| 달 | 밤 유형 | 밤 수 | 뺀 밤 | 밤 승차(23~05시) 평균 | 8~10월 대비(lam 합) | 노드 승차 상관(8~10월) | routes.json과 어긋난 노선 |',
             '|---|---|---|---|---|---|---|---|']
    for r in T.sort_values(['밤 유형', '달']).itertuples(index=False):
        lines.append(f'| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]:,.0f} | {r[5]:.3f} | {r[6]:.4f} | {r[7] or "-"} |')
    print('\n'.join(lines))
    return T


def month_range(ym):
    y, m = int(ym[:4]), int(ym[4:6])
    return int(f'{y:04d}{m:02d}01'), int(f'{y:04d}{m:02d}{calendar.monthrange(y, m)[1]:02d}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--months', default='', help='YYYYMM 쉼표 목록')
    ap.add_argument('--range', default='', help='밤 창 YYYYMMDD-YYYYMMDD(회귀 시험용, --tag 필요)')
    ap.add_argument('--tag', default='', help='--range일 때 출력 꼬리표(예 _chk_augoct)')
    ap.add_argument('--types', default='평일,휴일전날')
    ap.add_argument('--out', default=OUT_DEF)
    ap.add_argument('--compare', default=None, help='--range 뒤 운행일 폴더 od<이 꼬리표>_<밤 유형>.npz와 견줌("" = 8~10월 op)')
    ap.add_argument('--hol-file', default='', help='패널 달력 범위 밖 달용 공휴일 표(locdate, isHoliday)')
    ap.add_argument('--rule', choices=['op', 'opb'], default='op', help='op = prep_opday와 같음(기본), opb = 밤 고르기에 운행 대신 승차 및 재차(꼬리표 끝에 b)')
    ap.add_argument('--no-remap', action='store_true', help='노선 모양이 다른 달도 정류소 순서 그대로(옮기지 않음, 확인용)')
    ap.add_argument('--table', action='store_true')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.table:
        table(a.out, OUT_DEF)
        return
    types_ = [t for t in a.types.split(',') if t]
    assert all(t in TYPES for t in types_), types_
    jobs = []
    if a.range:
        if not a.tag or not a.tag.startswith('_'):
            sys.exit('--range에는 _로 시작하는 --tag가 필요함')
        n0, n1 = (int(x) for x in a.range.split('-'))
        jobs.append((n0, n1, a.tag, a.range))
    for ym in [x.strip() for x in a.months.split(',') if x.strip()]:
        n0, n1 = month_range(ym)
        jobs.append((n0, n1, f'_m{ym}' + ('b' if a.rule == 'opb' else '') + ('_noremap' if a.no_remap else ''), ym))
    if not jobs:
        sys.exit('--months 또는 --range가 필요함')
    hol, h0, h1 = panel_holidays()
    src = f'딥러닝 패널 달력(panel_v1 CAL, {h0}~{h1})'
    if a.hol_file:
        hf, f0, f1 = file_holidays(a.hol_file)
        hol |= hf
        h0, h1 = min(h0, f0), max(h1, f1)
        src += f' + {os.path.basename(a.hol_file)}({f0}~{f1})'
    for n0, n1, tag, label in jobs:
        if d8(n0) + dt.timedelta(days=1) < h0 or d8(n1) + dt.timedelta(days=1) > h1:
            sys.exit(f'[멈춤] {label}: 밤 유형을 가릴 공휴일 정보가 없음({src}): --hol-file로 공휴일 표를 줄 것')
    pn, po = load_prep(hol)
    R = json.load(open(os.path.join(pn.DATA, 'routes.json'), encoding='utf-8'))
    log(f'공휴일: {src}, 공휴일 {len(hol)}일, 출력 {a.out}')
    for n0, n1, tag, label in jobs:
        build_window(pn, po, R, n0, n1, tag, types_, a.out, label, src, rule=a.rule, do_remap=not a.no_remap)
    if a.compare is not None and a.range:
        compare(pn, a.out, a.tag, a.compare, OUT_DEF)


if __name__ == '__main__':
    main()
