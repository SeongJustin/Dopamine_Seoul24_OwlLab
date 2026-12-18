# -*- coding: utf-8 -*-
"""11월 수요로 다시 평가한 결과(eval_v6.py를 OPT2_ODSFX=_nov로 돌린 것, 꼬리표 _nov)를 8~10월 평가(같은 설정, k = 0.25, 난수 40벌)와 나란히 놓기

시간표 안들은 8~10월 수요로 만들었으므로, 11월 수요 평가는 표본 밖 확인이다.
읽는 것: 결과메모/2단계_최적화/eval_v6_<밤>_k0.25.csv 및 eval_v6_diff_<밤>_k0.25.csv 와 그 _nov 판
쓰는 것: 결과메모/2단계_최적화/11월수요_표본밖확인.txt 및 11월수요_표본밖확인.csv
"""
import os
import pandas as pd

BASE = os.environ.get('PROJ') or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
L = os.path.join(BASE, '04_실행파일_메모', '결과메모', '2단계_최적화')
NICE = {'tt': '시간표만(차량 그대로)', 'fixed': '시간표만(고정)', 'add20': '+20시간', 'add40': '+40시간', 'add80': '+80시간',
        'add120': '+120시간', 'add160': '+160시간', 'goal': '목표 우선', 'goal_nopre': '목표 우선(첫차 앞당김 없음)',
        'goal_lead10': '목표 우선(첫차 전 10분)', 'goal_ext': '목표 우선(막차 늦춤)'}


def main():
    out, rows = [], []
    out.append('=== 11월 수요로 다시 평가(표본 밖) vs 8~10월 평가: k = 0.25, 난수 40벌, 같은 평가기 ===')
    for nt in ('평일', '휴일전날'):
        a = pd.read_csv(os.path.join(L, f'eval_v6_{nt}_k0.25.csv'), index_col=0, encoding='utf-8-sig')
        b = pd.read_csv(os.path.join(L, f'eval_v6_{nt}_k0.25_nov.csv'), index_col=0, encoding='utf-8-sig')
        da = pd.read_csv(os.path.join(L, f'eval_v6_diff_{nt}_k0.25.csv'), index_col=0, encoding='utf-8-sig')
        db = pd.read_csv(os.path.join(L, f'eval_v6_diff_{nt}_k0.25_nov.csv'), index_col=0, encoding='utf-8-sig')
        out.append(f'\n[{nt}] 현행 평균 대기 8~10월 {a.loc["mean_wait", "base"]:.2f}분 → 11월 {b.loc["mean_wait", "base"]:.2f}분, '
                   f'20분 넘음 {a.loc["p_wait_gt20", "base"]:.1%} → {b.loc["p_wait_gt20", "base"]:.1%}, '
                   f'승차 실패한 승객 {a.loc["stranded", "base"]:.1f} → {b.loc["stranded", "base"]:.1f}명/밤')
        out.append(f'{"안":<26}{"평균 대기 변화(분) 8~10월 → 11월":<36}{"20분 넘음 변화(%p) 8~10월 → 11월":<36}{"승차 실패한 승객 변화(명) 8~10월 → 11월"}')
        for sc in da.index:
            if sc not in db.index:
                continue
            x, y = da.loc[sc], db.loc[sc]
            out.append(f'{NICE.get(sc, sc):<24}  {x.d_mean:+.3f}±{x.se_mean:.3f} → {y.d_mean:+.3f}±{y.se_mean:.3f}'
                       f'      {100 * x.d_p20:+.2f}±{100 * x.se_p20:.2f} → {100 * y.d_p20:+.2f}±{100 * y.se_p20:.2f}'
                       f'      {x.d_stranded:+.1f}±{x.se_stranded:.1f} → {y.d_stranded:+.1f}±{y.se_stranded:.1f}')
            rows.append({'밤': nt, '안': sc, '평균대기_변화_8_10월': x.d_mean, 'se_8_10월': x.se_mean, '평균대기_변화_11월': y.d_mean,
                         'se_11월': y.se_mean, '20분넘음_변화_8_10월': x.d_p20, '20분넘음_변화_11월': y.d_p20,
                         '못탄승객_변화_8_10월': x.d_stranded, '못탄승객_변화_11월': y.d_stranded,
                         '평균대기_비(11월/8_10월)': (y.d_mean / x.d_mean) if x.d_mean else None})
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(L, '11월수요_표본밖확인.csv'), index=False, encoding='utf-8-sig')
    keep = df[df['안'].isin(['tt', 'add40', 'add80', 'goal'])]
    if len(keep):
        out.append('\n요약: 11월 개선 / 8~10월 개선 (평균 대기): ' + ', '.join(
            f"{r['밤']} {NICE.get(r['안'], r['안'])} {r['평균대기_비(11월/8_10월)']:.2f}배" for _, r in keep.iterrows()))
    txt = '\n'.join(out)
    open(os.path.join(L, '11월수요_표본밖확인.txt'), 'w', encoding='utf-8').write(txt + '\n')
    print(txt)


if __name__ == '__main__':
    main()
