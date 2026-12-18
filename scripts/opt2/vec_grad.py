"""경사하강(Adam) + 선 탐색으로 시간표 다듬기: vec_joint 평가기를 그대로 씀
현재 공동 탐색(vec_joint.search)은 한 번에 운행 한두 개를 0.5~5분씩 무작위로 옮겨 보고 좋아지면 받는 국소 탐색이다.
여기서는 움직일 수 있는 운행 모두의 기울기를 한꺼번에 잰다(같은 난수로 운행마다 ±0.5분 옮긴 후보를 묶어 평가 = 중앙 차분).
그 기울기로 Adam 방향을 만들고, 그 방향과 기울기 방향을 따라 걸음 크기 9가지를 같은 묶음으로 재서 가장 좋은 것을 고른다.
받아들이기는 vec_joint와 같다: 따로 뽑은 확인용 난수에서 공통 난수 대응 차이가 표준오차 × Z_VAL보다 크게 좋아야 받음.
  - 움직이는 변수: 정류소 어디서든 첫차나 막차가 아닌 운행의 출발 시각(첫차 및 막차 운행은 시간대 조건 때문에 고정)
  - 거점 기다리기 H는 시작 값 그대로(기울기 단계 뒤에 vec_joint 국소 탐색으로 이어 다듬을 수 있음)
  - 목적식 및 제약(벌점)은 vec_joint.evaluate와 똑같음
사용: python vec_grad.py <평일|휴일전날|he|wd> [시작 안=tt] [시간(시)=1] [난수 S=32] [장치=gpu|cpu] [국소 탐색으로 이어 갈 비율=0.0] [--hmax 분]
  --hmax 5: 이어 가는 국소 탐색의 거점 최대 기다림 상한(기본 10). 10보다 작으면 결과 및 기록 이름 꼬리표에 _h<분>을 더함
결과: data/scen_v6_jointg_<시작 안>_<밤>.json, data/holds_jointg_<시작 안>_<밤>.json, 기록 joint_grad_<시작 안>_<밤>.txt
이어 돌기: OPT2_RESUME=1이면, 끊겼던 같은 실행의
  10분마다 쓴 중간 결과(scen, holds)와 상태 파일 data/resume_jointg_<시작 안>_<밤>.json(쓴 시간 및 단계)을 읽어 남은 시간만 돎.
  흔들기(OPT2_PERTURB)는 처음에만. 상태 파일 없이 끊긴 실행은 기록의 마지막 경사하강 시작 시각 ~ 중간 결과 쓴 시각으로 셈.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import opt2cfg
import json, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
import vec_joint as vj
import opt_v6 as o

CHUNK = 256                                           # 한 번에 GPU에 올리는 후보 수(정류소 대기를 조각별로 돌려 메모리가 적게 듦; 모자라면 반씩 줄임)
H_FD = 0.5                                            # 기울기 재는 폭(분)
STEPS = np.array([0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0])   # 선 탐색 걸음: 가장 크게 움직이는 운행의 이동 분(0.05 단계 포함)
STALL = 30                                            # 이만큼 걸음 동안 하나도 못 받으면 경사하강을 끝내고 남은 시간을 국소 탐색에 넘김
B1, B2, EPS = 0.9, 0.999, 1e-8
REFRESH = 10                                          # 이 횟수마다 기록(난수는 매 걸음 새로 뽑음)
TOPK = 8                                              # 확인용 난수로 다시 잴 선 탐색 후보 수
GSEED = int(os.environ.get('OPT2_GSEED', '7'))         # 탐색 난수 시드(기본 7, 이어 가는 국소 탐색은 시드 + 4 = 11). 같은 안을 다른 난수로 다시 찾아 재현성을 볼 때
TAG = os.environ.get('OPT2_TAG', '')                  # 결과 이름 꼬리표(예: s = 노선 보호를 시작안 기준으로: OPT2_GUARD_REF=start와 함께)


def is_oom(e):
    return 'memory' in str(e).lower() or 'Memory' in type(e).__name__


def batch_eval(vn, cands_t0, cands_H, noise, bref, full=False):
    """GPU 메모리가 모자라면 한 번에 올리는 후보 수(CHUNK)를 반으로 줄여 같은 묶음을 다시 잼"""
    global CHUNK
    while True:
        try:
            return _batch_eval(vn, cands_t0, cands_H, noise, bref, full)
        except Exception as e:
            if is_oom(e) and CHUNK > 8:
                CHUNK //= 2
                print('GPU 메모리 부족 → 한 번에 올리는 후보 수', CHUNK, flush=True)
                if vj.xp is not np:
                    vj.xp.get_default_memory_pool().free_all_blocks()
                continue
            raise


def _batch_eval(vn, cands_t0, cands_H, noise, bref, full=False):
    outs = []
    for s in range(0, len(cands_t0), CHUNK):
        t0s = [vj.fa(np.stack([c[k] for c in cands_t0[s:s + CHUNK]])) for k in range(len(vn.R))]
        out = vn.evaluate(t0s, vj.xp.asarray(np.stack(cands_H[s:s + CHUNK])), noise, bref)
        if full:
            return out
        outs.append({'J': vj.to_np(out['J']), 'Js': vj.to_np(out['Js']).astype(np.float64), 'Jdet': vj.to_np(out['Jdet']).astype(np.float64)})
    return {k: np.concatenate([q[k] for q in outs]) for k in outs[0]}


def free_vars(vn):
    """움직일 운행 목록 (노선 k, 운행 j): 정류소 어디서든 첫 통과 및 마지막 통과인 운행은 뺌"""
    xs = []
    for k, R in enumerate(vn.R):
        if not R['movable']:
            continue
        T, segT, hr = vn.plan(k, vj.fa(R['t0'][None, :]))
        Pp = vj.to_np(vn.times_at(k, T, np.arange(R['N'])))[0]                    # [n, N]
        pinned = set(np.argmin(Pp, axis=0).tolist()) | set(np.argmax(Pp, axis=0).tolist())
        xs += [(k, j) for j in range(R['n']) if j not in pinned]
    return xs


def paired(out, i, j):
    d = out['Js'][i] - out['Js'][j] + (out['Jdet'][i] - out['Jdet'][j])
    se = float(d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else 0.0
    return float(d.mean()), se


def search_grad(vn, hours, S, seed=7, log=None, save=None, t0=None, H=None):
    t0 = [R['t0'].copy() for R in vn.R] if t0 is None else [a.copy() for a in t0]
    H = np.zeros(len(vn.hubs), dtype=np.int64) if H is None else H.copy()
    xs = free_vars(vn); D = len(xs)
    m = np.zeros(D); v = np.zeros(D); tstep = 0

    def base_reference(noise):
        bt0 = [np.array(R['t0']) if (vj.GUARD_REF == 'start' or R['base_t0'] is None) else R['base_t0'] for R in vn.R]
        out = batch_eval(vn, [bt0], [np.zeros_like(H)], noise, None, full=True)
        return [vj.to_np(x)[0] for x in out['per_w']]

    def new_noise(sn):
        nz = vn.make_noise(S, sn); vz = vn.make_noise(S, 10_000_000 + sn)
        return nz, [vj.fa(np.array([x])) for x in base_reference(nz)], vz, [vj.fa(np.array([x])) for x in base_reference(vz)]

    def shifted(base, delta):
        c = [a.copy() for a in base]
        for i, (k, j) in enumerate(xs):
            if delta[i] != 0.0:
                c[k][j] = round(c[k][j] + float(delta[i]), 2)
        return c

    def write(msg):
        print(msg, flush=True)
        if log:
            open(log, 'a', encoding='utf-8').write(msg + '\n')

    t_start = time.time(); it = 0; sn = seed * 1000; n_acc = n_rej = 0; last_acc = 0
    noise, bref, vnoise, vbref = new_noise(sn)
    write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} {vn.nt} 시작 안 {vn.start} | 경사하강(Adam)+선 탐색 | 움직이는 운행 {D}개, 난수 S {S}(+확인 {S}), "
          f"{hours}시간, {'GPU' if vj.xp is not np else 'CPU'} | W_EVEN {vj.W_EVEN}, Z_VAL {vj.Z_VAL}, 보호 기준 {vj.GUARD_REF}" + (f", 반딧불이 연결 {vj.FF_LINKS}(흐름 {vn.ff_total:.0f}명, 무게 {vj.FF_W})" if vn.ext else ''))

    def report(tag):
        cur = batch_eval(vn, [t0], [H], noise, bref, full=True)
        f = lambda key: float(vj.to_np(cur[key])[0])
        el = max(time.time() - t_start, 1e-9)
        write(f"{tag} it {it} {el:.0f}s J {f('J'):.1f} stop {f('J_stop'):.1f} xfer {f('x_cost'):.1f} hold {f('hold_cost'):.1f} crowd {f('crowd'):.1f} "
              f"crush {f('crush'):.1f} even {f('even'):.1f} pen {f('pen'):.1f} guard {f('guard'):.1f} xwait {f('x_wait'):.2f} "
              + (f"ffwait {f('ff_wait'):.2f} " if vn.ext else '') + f"받음 {n_acc} 확인탈락 {n_rej}")
    report('start')
    last_save = time.time()
    while time.time() - t_start < hours * 3600:
        it += 1
        # ① 기울기(중앙 차분, 같은 난수)
        cands = [t0]
        for i in range(D):
            e = np.zeros(D); e[i] = H_FD; cands.append(shifted(t0, e)); cands.append(shifted(t0, -e))
        out = batch_eval(vn, cands, [H] * len(cands), noise, bref)
        J0 = float(out['J'][0]); g = (out['J'][1::2] - out['J'][2::2]) / (2 * H_FD)
        tstep += 1
        m = B1 * m + (1 - B1) * g; v = B2 * v + (1 - B2) * g * g
        d = (m / (1 - B1 ** tstep)) / (np.sqrt(v / (1 - B2 ** tstep)) + EPS)
        # ② 선 탐색: Adam 방향과 기울기 방향, 걸음 9가지(가장 크게 움직이는 운행 기준)
        dirs = [x / max(np.abs(x).max(), 1e-12) for x in (d, g) if np.abs(x).max() > 0]
        lc = [shifted(t0, -st * dr) for dr in dirs for st in STEPS]
        lo = batch_eval(vn, lc, [H] * len(lc), noise, bref)
        thr = max(1e-6, vj.MIN_GAIN * abs(J0))
        order = [int(b) for b in np.argsort(lo['J'])[:TOPK] if lo['J'][b] < J0 - thr]   # 고르는 난수에서 좋아진 상위 TOPK개를 확인용 난수로
        if order:
            vo = batch_eval(vn, [t0] + [lc[b] for b in order], [H] * (len(order) + 1), vnoise, vbref)
            best, best_m = None, 0.0
            for q, b in enumerate(order):
                mm, se = paired(vo, q + 1, 0)
                if mm < -max(vj.Z_VAL * se, thr) and mm < best_m:
                    best, best_m = b, mm
            if best is not None:
                t0 = lc[best]; n_acc += 1; last_acc = it
            else:
                n_rej += 1
        else:
            n_rej += 1
        sn += 1; noise, bref, vnoise, vbref = new_noise(sn)                    # 매 걸음 새 난수(같은 난수만 되풀이하지 않게)
        if it % REFRESH == 0:
            report('re')
        if save and time.time() - last_save > 600:
            save(t0, H); last_save = time.time()
        if it - last_acc >= STALL:
            write(f'경사하강 {STALL}걸음 동안 받은 것이 없어 끝냄(남은 시간은 국소 탐색으로)')
            break
    report('end')
    if save:
        save(t0, H)
    nb = max(S * 4, 64)
    big = vn.make_noise(nb, 999)
    st0 = [R['t0'].copy() for R in vn.R]
    fin = batch_eval(vn, [st0, t0], [np.zeros_like(H), H], big, None)
    m1, s1 = paired(fin, 1, 0)
    write(f"final(난수 {nb}벌, 보호 벌점 뺌) J 시작 {fin['J'][0]:.1f} / 결과 {fin['J'][1]:.1f} | 시작 대비(공통 난수 대응) {m1:+.1f}±{s1:.1f}")
    return t0, H


if __name__ == '__main__':
    if '--hmax' in sys.argv:                                          # 거점 기다리기 상한(분): vec_joint 국소 탐색에 넘김
        _i = sys.argv.index('--hmax'); vj.H_MAX = int(sys.argv[_i + 1]); del sys.argv[_i:_i + 2]
        assert 0 < vj.H_MAX <= 10, vj.H_MAX
        if vj.H_MAX < 10:
            TAG = TAG + f'_h{vj.H_MAX}'
    nt = {'he': '휴일전날', 'wd': '평일'}.get(sys.argv[1], sys.argv[1])
    start = sys.argv[2] if len(sys.argv) > 2 else 'tt'
    hours = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    S = int(sys.argv[4]) if len(sys.argv) > 4 else 32
    devname = sys.argv[5] if len(sys.argv) > 5 else 'gpu'
    ls_share = float(sys.argv[6]) if len(sys.argv) > 6 else 0.0
    if devname == 'gpu':
        cp = vj.use_gpu()
        nm = cp.cuda.runtime.getDeviceProperties(0)['name']
        print('GPU', nm.decode() if isinstance(nm, bytes) else nm, flush=True)
    vn = vj.VecNet(nt, start)
    L = opt2cfg.LOGS
    os.makedirs(L, exist_ok=True)
    log = os.path.join(L, f'joint_grad{TAG}_{start}_{nt}.txt')
    st0 = [R['t0'].copy() for R in vn.R]

    def night_costs(cands, Hs, seed0, n=4):
        """같은 난수 64밤 × n묶음에서 후보마다 밤별 비용 Js [C, 64n]와 계획 기준 비용 Jdet [C] (나쁜 밤 변환 없이)"""
        eta, vn.cvar_eta = getattr(vn, 'cvar_eta', None), None
        rs = []
        for q in range(n):
            out = batch_eval(vn, cands, Hs, vn.make_noise(64, seed0 + q), None)
            rs.append(out['Js']); jd = out['Jdet']
        vn.cvar_eta = eta
        return np.concatenate(rs, axis=1), jd
    if vj.CVAR_A > 0:                                  # 나쁜 밤 목적식: 기준 수준 η = 시작 안 밤별 비용의 1-α 분위(256밤, 탐색과 다른 씨앗)
        js0, _ = night_costs([st0], [np.zeros(len(vn.hubs), dtype=np.int64)], 4242)
        vn.cvar_eta = float(np.quantile(js0[0], 1.0 - vj.CVAR_A))
        msg = f'나쁜 밤 목적식: α {vj.CVAR_A}, λ {vj.CVAR_L}, η {vn.cvar_eta:.1f} (시작 안 밤별 비용 평균 {js0[0].mean():.1f}, 256밤)'
        print(msg, flush=True)
        open(log, 'a', encoding='utf-8').write(msg + '\n')

    def save(t0, H):
        scen = {}
        for k, R in enumerate(vn.R):
            scen[R['rt']] = [[int(s), float(t)] for s, t in sorted(zip(R['s0'], t0[k]), key=lambda x: x[1])]
        json.dump(scen, open(os.path.join(o.D, f'scen_v6_jointg{TAG}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        json.dump({'hubs': [[vn.rts[kb], ib, int(h)] for (kb, ib), h in zip(vn.hubs, H)], 'theta': vj.THETA, 'method': 'grad', 'hmax': vj.H_MAX},
                  open(os.path.join(o.D, f'holds_jointg{TAG}_{start}_{nt}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 끊겨도 이어 돌기: OPT2_RESUME=1일 때
    RESUME = os.environ.get('OPT2_RESUME') == '1'
    f_scen = os.path.join(o.D, f'scen_v6_jointg{TAG}_{start}_{nt}.json')
    f_hold = os.path.join(o.D, f'holds_jointg{TAG}_{start}_{nt}.json')
    f_res = os.path.join(o.D, f'resume_jointg{TAG}_{start}_{nt}.json')

    def resume_state():
        """(지난번까지 쓴 시간(시), 단계 1|2, 지난 실행 횟수): 이어 돌 것이 없으면 None(처음부터)"""
        if not (os.path.exists(f_scen) and os.path.exists(f_hold)):
            return None
        if os.path.exists(f_res):
            st = json.load(open(f_res, encoding='utf-8'))
            if st.get('done') or float(st.get('hours', -1)) != hours or float(st.get('ls_share', -1)) != ls_share:
                return None
            return float(st['elapsed_h']), int(st['phase']), int(st['runs'])
        if not os.path.exists(log):                       # 상태 파일 없이 끊긴 실행: 마지막 경사하강 시작 줄 ~ 중간 결과를 마지막으로 쓴 시각
            return None
        L_ = open(log, encoding='utf-8').read().splitlines()
        hs = [i for i, l in enumerate(L_) if l.startswith('=== ') and '경사하강(Adam)' in l]
        if not hs:
            return None
        k = hs[-1]
        p2 = [i for i in range(k, len(L_)) if L_[i].startswith('=== ') and '후보 C' in L_[i]]
        if p2 and any(l.startswith('end it') for l in L_[p2[-1]:]):
            return None                                   # 끝까지 돈 실행
        t_head = time.mktime(time.strptime(L_[k][4:23], '%Y-%m-%d %H:%M:%S'))
        el = (os.path.getmtime(f_scen) - t_head) / 3600.0
        if not (0 < el < hours * 1.2):
            return None
        return el, (2 if p2 or any('받은 것이 없어 끝냄' in l for l in L_[k:]) else 1), 1

    def load_t0(path):
        """중간 결과 scen(정류소 및 시각 짝, 시각순)을 vn.R 순서로: 같은 출발 정류소 안에서는 시작 안의 시각 순서대로 맞춤"""
        sc = json.load(open(path, encoding='utf-8'))
        out = []
        for R in vn.R:
            s0 = np.asarray(R['s0']); base = np.asarray(R['t0'], dtype=float); new = base.copy()
            for s in sorted(set(int(x) for x in s0)):
                idx = [int(j) for j in np.argsort(base, kind='stable') if int(s0[j]) == s]
                ts = sorted(float(t) for ss, t in sc[R['rt']] if int(ss) == s)
                assert len(idx) == len(ts), (R['rt'], s, len(idx), len(ts))
                for j, t in zip(idx, ts):
                    new[j] = t
            assert sorted(zip(s0.astype(int).tolist(), new.tolist())) == sorted((int(a), float(b)) for a, b in sc[R['rt']]), R['rt']
            out.append(new)
        return out

    def load_H(path):
        mp_ = {(rt, int(ib)): int(h) for rt, ib, h in json.load(open(path, encoding='utf-8'))['hubs']}
        return np.array([mp_.get((vn.rts[kb], int(ib)), 0) for (kb, ib) in vn.hubs], dtype=np.int64)

    prev_h, phase, runs = 0.0, 1, 0
    t_main = time.time()

    def write_state(done=False):
        st = {'elapsed_h': round(prev_h + (time.time() - t_main) / 3600.0, 4), 'phase': phase, 'runs': runs + 1, 'hours': hours,
              'ls_share': ls_share, 'saved': time.strftime('%Y-%m-%d %H:%M:%S'), 'done': done}
        json.dump(st, open(f_res, 'w', encoding='utf-8'), ensure_ascii=False)

    def save_(t0, H):
        save(t0, H)
        if RESUME:
            write_state()
    rs = resume_state() if RESUME else None
    H_init = None
    PERT = float(os.environ.get('OPT2_PERTURB', '0'))  # 여러 시작점 탐색: 움직이는 운행을 N(0, σ분)씩 흔든 데서 시작(노선 보호 및 마지막 비교 기준은 원래 시작 안 그대로)
    init_t0 = None
    if rs:
        prev_h, phase, runs = rs
        init_t0, H_init = load_t0(f_scen), load_H(f_hold)
        msg = (f"이어 돌기({runs + 1}번째): 지난번까지 {prev_h:.2f}시간 씀, 단계 {phase}, 남은 {max(hours - prev_h, 0):.2f}시간 "
               f"(중간 결과 {time.strftime('%m/%d %H:%M', time.localtime(os.path.getmtime(f_scen)))}, 흔들기 없이)")
        print(msg, flush=True)
        open(log, 'a', encoding='utf-8').write(msg + '\n')
    elif PERT > 0:
        prng = np.random.default_rng(int(os.environ.get('OPT2_PSEED', '1')))
        init_t0 = [R['t0'].copy() for R in vn.R]
        for (k, j) in free_vars(vn):
            init_t0[k][j] = round(float(init_t0[k][j] + prng.normal(0.0, PERT)), 2)
        msg = f"여러 시작점: 움직이는 운행을 σ {PERT}분으로 흔든 데서 시작(시드 {os.environ.get('OPT2_PSEED', '1')})"
        print(msg, flush=True)
        open(log, 'a', encoding='utf-8').write(msg + '\n')
    p1_left = hours * (1 - ls_share) - prev_h
    if phase == 1 and (not rs or p1_left > 0.02):
        t0, H = search_grad(vn, p1_left, S, seed=GSEED + 100 * runs, log=log, save=save_, t0=init_t0, H=H_init)
    else:                                              # 이어 돌기: 경사하강에 배정한 시간을 이미 다 씀
        t0, H = init_t0, H_init
    phase = 2
    if RESUME:
        write_state()
    ls_left = hours - prev_h - (time.time() - t_main) / 3600.0
    if ls_share > 0 and (not rs or ls_left > 0.02):    # 남은 시간은 국소 탐색으로(첫차 및 막차 운행과 거점 기다리기 H도 함께; 경사하강이 일찍 끝나면 그만큼 더)
        ls_hours = max(0.0 if rs else hours * ls_share, ls_left)
        C = max(8, CHUNK)
        while True:
            try:
                t0, H = vj.search(vn, ls_hours, C, S, seed=GSEED + 4 + 100 * runs, log=log, save=save_, init=(t0, H))
                break
            except Exception as e:
                if is_oom(e) and C > 8:
                    C //= 2
                    print('GPU 메모리 부족 → 후보 수', C, '로 다시', flush=True)
                    if vj.xp is not np:
                        vj.xp.get_default_memory_pool().free_all_blocks()
                    continue
                raise
    if vj.CVAR_A > 0:                                  # 나쁜 밤 요약: 변환 없이 평균과 나쁜 α 밤 평균을 시작 안과 비교(256밤, 따로 뽑은 시드)
        js, jd = night_costs([st0, t0], [np.zeros_like(H), H], 777)
        a, b = js[0] + jd[0], js[1] + jd[1]
        cv = lambda x: float(np.sort(x)[-max(1, int(round(len(x) * vj.CVAR_A))):].mean())
        d = b - a
        msg = (f"나쁜 밤 요약(256밤, 변환 없이) 평균 J 시작 {a.mean():.1f} → 결과 {b.mean():.1f} ({(b.mean() / a.mean() - 1) * 100:+.2f}%, "
               f"대응 차이 {d.mean():+.1f}±{d.std(ddof=1) / np.sqrt(len(d)):.1f}) | 나쁜 {vj.CVAR_A:.0%} 밤 평균 시작 {cv(a):.1f} → 결과 {cv(b):.1f} "
               f"({(cv(b) / cv(a) - 1) * 100:+.2f}%) | α {vj.CVAR_A} λ {vj.CVAR_L} η {vn.cvar_eta:.1f}")
        print(msg, flush=True)
        open(log, 'a', encoding='utf-8').write(msg + '\n')
    if RESUME:
        write_state(done=True)
