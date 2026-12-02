# -*- coding: utf-8 -*-
"""2026-12-02 [장후 낙폭]을 종목 크기(20일 평균 거래대금)로 나눠 보기 — H0439 덧붙임
  사용자 "거래금액이 높은 주식들로 할만한 데이규칙". 큰 종목에서도 통하면 종목당 넣는 돈을 키울 수 있다.
  패널·손익 틀은 nxt_nqrel_1126 과 같다(19:51~20:00 VWAP 매수 → 다음 날 KRX 시가 - 0.23 - 사고·파는 충격).
  크기 = 공장 과거 자료의 amt20(전날까지 20일 평균 거래대금, 억). 공장 유니버스(거래대금 위 40%) 밖이면 '작음'."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent


def impact(won, a):
    p = np.clip(won / np.where(a > 0, a, np.nan), 0, None)
    return np.maximum(0, -0.25 + 2.40 * np.sqrt(p))


Z = pd.read_pickle(r"C:\temp\kp\nxt_full0_panel.pkl")
cal = sorted(pd.read_parquet(ROOT / "cache/m1_daysum.parquet", columns=["d"]).d.unique()); nx = dict(zip(cal, cal[1:]))
Z["d1"] = Z.d.map(nx)
Z = Z.merge(pd.read_pickle(r"C:\temp\kp\nxt_v0.pkl"), on=["t", "d1"], how="left")
Z["v0f"] = Z.v0.fillna(Z.a10); Z["v41"] = Z.v41.fillna(0)
F = pd.read_pickle(ROOT / "cache" / "factory_kr.pkl")[["ticker", "date", "amt20"]].rename(columns={"ticker": "t", "date": "d"})
F = F[F.d >= Z.d.min()]
Z = Z.merge(F, on=["t", "d"], how="left")
mid = (Z.dayr.abs() <= 1.0).fillna(False)
Z = Z[~mid].copy(); Z["L"] = Z.d < "20260101"
print("패널 %s건 · %s~%s · 장후 등락 범위 %.2f ~ %.2f%% · amt20 붙은 비율 %.0f%%" % (f"{len(Z):,}", Z.d.min(), Z.d.max(), Z.AH50.min(), Z.AH50.max(), Z.amt20.notna().mean() * 100))
BINS = [("작음(유니버스 밖)", Z.amt20.isna()), ("100억 미만", Z.amt20 < 100), ("100~300억", (Z.amt20 >= 100) & (Z.amt20 < 300)), ("300~1000억", (Z.amt20 >= 300) & (Z.amt20 < 1000)), ("1000억↑", Z.amt20 >= 1000)]


def row(S, amt):
    if len(S) < 15: return None
    r = S.g_vw.values - impact(amt, S.a10.values) - impact(amt, S.v0f.values)
    S = S.assign(r=r)
    out = []
    for lab_, T in (("학", S[S.L]), ("검", S[~S.L])):
        if len(T) < 8: out.append("%s -" % lab_); continue
        dm = T.groupby("d").r.mean()
        t = dm.mean() / dm.std(ddof=1) * np.sqrt(len(dm)) if len(dm) > 2 and dm.std(ddof=1) > 0 else 0
        out.append("%s %4d건 %+.2f%% 승 %2.0f%% 날t %4.1f" % (lab_, len(T), T.r.mean(), (T.r > 0).mean() * 100, t))
    return " | ".join(out)


for thr in (-2.5, -2.0, -1.5):
    B = Z[Z.AH50 <= thr]
    print("\n## 장후 등락 ≤ %.1f%% (낮 등락 ±1%% 안 뺌) — %s건" % (thr, f"{len(B):,}"))
    for name, m in BINS:
        S = B[m.reindex(B.index)]
        if len(S) < 15: print("  %-16s %d건 — 적음" % (name, len(S))); continue
        print("  %-16s 19:41~50 거래대금 중앙 %5.1f억 · 10분 창 중앙 %5.1f억" % (name, S.v41.median() / 1e8, S.a10.median() / 1e8))
        for amt in (100e4, 500e4, 2000e4):
            x = row(S, amt)
            if x: print("      한 건 %4d만: %s" % (amt / 1e4, x))
# 큰 종목만: 한 건 금액을 '19:41~50 거래대금의 10%' 한도로 실제 넣을 수 있는 돈
B = Z[(Z.AH50 <= -2.5) & (Z.amt20 >= 300)]
if len(B):
    can = np.minimum(2000e4, 0.10 * B.v41.values)
    print("\n큰 종목(300억↑) 장후 -2.5%%↓: %d건 · %d일 중 %d일에 있음 · 거래대금 10%% 한도로 넣을 수 있는 돈 중앙 %.0f만(2천만 상한) · 500만↑ 가능 %.0f%%" % (len(B), Z.d.nunique(), B.d.nunique(), np.median(can) / 1e4, (can >= 500e4).mean() * 100))
    print("  하루 건수: 평균 %.1f · 중앙 %.0f · 없는 날 %.0f%%" % (len(B) / Z.d.nunique(), B.groupby("d").size().reindex(sorted(Z.d.unique()), fill_value=0).median(), (1 - B.d.nunique() / Z.d.nunique()) * 100))
