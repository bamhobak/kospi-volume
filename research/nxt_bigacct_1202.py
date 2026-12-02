# -*- coding: utf-8 -*-
"""2026-12-02 [장후 낙폭] 큰 종목은 종목당 한도를 더 주면 — 계좌 단위(H0439 덧붙임)
  사용자 "지금은 거래대금 상관없이 모두 500만까지 매수하나? 너의 추천은 뭐야?"
  지금 실전: 장후 -2.5%↓ · 낮 등락 ±1% 안 뺌 · 종목당 min(500만, 19:41~50 거래대금 10%) · 30만 미만 안 삼 · 깊은 순 하룻밤 3천만
  바꿔 보는 것: 20일 평균 거래대금 300억↑·1000억↑ 종목의 종목당 상한 / 1000억↑ 는 문턱 -1.5% / 하룻밤 한도 3천·5천만
  손익 틀은 nxt_nqrel_1126 과 같다."""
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
Z = Z.merge(F[F.d >= Z.d.min()], on=["t", "d"], how="left")
Z["amt20"] = Z.amt20.fillna(0)
mid = (Z.dayr.abs() <= 1.0).fillna(False)
Z = Z[~mid].copy()
DAYS = sorted(Z.d.unique()); ND = len(DAYS)
LM = Z.m[Z.d < "20260101"].nunique(); VM = Z.m[Z.d >= "20260101"].nunique()


def acct(z, capn, Cap=3000e4, k=0.10):
    o = np.lexsort((z.AH50.values, z.d.values)); z = z.iloc[o]; capn = np.asarray(capn, float)[o]
    amt = np.minimum(capn, k * z.v41.values)
    amt = np.where(amt >= 30e4, amt, 0)
    cum = pd.Series(amt, index=z.index).groupby(z.d.values).cumsum().values
    amt = np.clip(Cap - (cum - amt), 0, amt)
    ok = amt >= 30e4; z = z[ok]; amt = amt[ok]
    r = z.g_vw.values - impact(amt, z.a10.values) - impact(amt, z.v0f.values)
    pnl = pd.Series(r / 100 * amt / 1e4, index=z.index)
    dp = pnl.groupby(z.d.values).sum(); pm = pnl.groupby(z.m.values).sum()
    used = pd.Series(amt / 1e4, index=z.index).groupby(z.d.values).sum()
    big = z.amt20.values >= 300
    return dict(n=len(z), L=pnl[z.d < "20260101"].sum() / LM, V=pnl[z.d >= "20260101"].sum() / VM, tot=pnl.sum(), pm=int((pm > 0).sum()), nm=len(pm),
                worst=dp.min(), w5=dp.nsmallest(5).sum(), dwin=(dp > 0).mean() * 100, ret=pnl.sum() / (amt.sum() / 1e4) * 100,
                used=used.sum() / ND, full=(used >= Cap / 1e4 * 0.98).mean() * 100, bigsh=amt[big].sum() / amt.sum() * 100, top1=float((pd.Series(amt / 1e4, index=z.index).groupby(z.d.values).max() / used).median() * 100))


def caps(z, c300, c1000):
    return np.where(z.amt20.values >= 1000, c1000, np.where(z.amt20.values >= 300, c300, 500e4))


B = Z[Z.AH50 <= -2.5]
X = Z[(Z.AH50 <= -2.5) | ((Z.amt20 >= 1000) & (Z.AH50 <= -1.5))]           # 1000억↑ 만 -1.5% 까지
print("바탕 %d건 · %d일(걸린 날 %d) · 학습 %d달 / 검증 %d달 · 1000억↑ -1.5~-2.5%% 덧붙는 건 %d" % (len(B), ND, B.d.nunique(), LM, VM, len(X) - len(B)))
H = "| 판 | 산 건 | 달 평균 학습 | 달 평균 검증 | 20달 합계 | 이긴 달 | 최악의 날 | 나쁜 날 5개 합 | 이긴 날 | 넣은 돈 대비 | 하루 평균 쓰는 돈 | 한도 다 찬 날 | 큰 종목 몫 | 한 종목 최대 몫(중앙) |\n|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"
for Cap in (3000e4, 5000e4):
    print("\n## 하룻밤 한도 %d만\n" % (Cap / 1e4)); print(H)
    for name, z, c in (("지금(전부 500만)", B, caps(B, 500e4, 500e4)),
                       ("300억↑ 1,000만", B, caps(B, 1000e4, 1000e4)),
                       ("300억↑ 1,000만 · 1000억↑ 2,000만", B, caps(B, 1000e4, 2000e4)),
                       ("300억↑ 2,000만", B, caps(B, 2000e4, 2000e4)),
                       ("1000억↑ 만 1,000만", B, caps(B, 500e4, 1000e4)),
                       ("지금 + 1000억↑ 문턱 -1.5%(500만)", X, caps(X, 500e4, 500e4)),
                       ("300억↑ 1,000만 + 1000억↑ 문턱 -1.5%(1,000만)", X, caps(X, 1000e4, 1000e4))):
        a = acct(z, c, Cap)
        print("| %s | %d | %+.0f | %+.0f | %+.0f | %d/%d | %.0f | %.0f | %.0f%% | %+.2f%% | %.0f | %.0f%% | %.0f%% | %.0f%% |" % (
            name, a["n"], a["L"], a["V"], a["tot"], a["pm"], a["nm"], a["worst"], a["w5"], a["dwin"], a["ret"], a["used"], a["full"], a["bigsh"], a["top1"]))
