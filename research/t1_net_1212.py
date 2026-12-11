# -*- coding: utf-8 -*-
"""2026-12-12 [갭하락] 그물(지정가 문턱)을 조이면 — 사용자 "응"(내 물음: 조이면 어떻게 되는지 과거 자료로 다시 재 볼까)
  배경: 점검 의사 T1C 기각(연구 조건 밖 체결 32~36%). 지정가 = 어제 종가 × (1 + 예상 시장 갭 + LIMIT_THR), 11-10 부터 LIMIT_THR -2.0. 연구 조건 = 실제 시장 대비 ≤ -1.5.
  0) 실전 기록(data/audit/live.csv, 11-11~) 뜯어 보기 — 조건 맞음/밖 × 시가 체결/장중 체결, 같은 날 짝
  A) 말한 그대로 · 실전 후보 재생: snap 후보(11-11~)의 지정가만 낮춰 다시 맞춤. 사짐 = KRX 시가 ≤ 새 지정가 → 시가에 사서 종가에 판다, 비용 0.23.
     돈 = 제한 없음 / 아침 3천만(주문 순서대로 주문 금액이 묶임 — 문턱을 조여도 주문 수는 그대로다). 장중에 내려와 사지는 건(취소 전 체결)은 재생에 없다.
  B) 말한 그대로 · 과거 2016~: data/y1_hist.pkl 그물 안 종목에 실전 예상 시장 갭 오차 e(예상 − 실제, 11-02~ 날마다)를 날마다 무작위로 입혀
     후보 = 실제 시장 대비 ≤ -1.0 + e · 사짐 = 실제 시장 대비 ≤ 문턱 + e. 금액 = 30만 × 깊이(1~3) × 거래대금 배율(0.3~3). 시드 100번 평균. 학습 2016~22 / 검증 2023~.
  C) 변형 · 조건 밖 시가 체결을 일찍 팔면: 실전 시가 체결 건을 09:01·09:05·09:10 봉 시가에 팔았다면(1분봉, 실전 기록만)
    python research/memguard.py research/t1_net_1212.py → research/reports/t1_net_1212.md"""
import sys, json, glob
from pathlib import Path
ROOT = Path(__file__).resolve().parent; BASE = ROOT.parent
sys.path.insert(0, str(BASE)); sys.stdout.reconfigure(encoding="utf-8")
import numpy as np, pandas as pd
import day_alert as D

THRS = (-2.0, -2.25, -2.5, -2.75, -3.0)
NOW, COND, CAND, COST = -2.0, -1.5, -1.0, 0.23
CAPS = ((None, "돈 제한 없음"), (3000e4, "아침 3천만"))
FROM = "20261111"
OUT = []; P = lambda s="": (OUT.append(str(s)), print(s, flush=True))
cells = 0
MD = BASE / "data" / "m1" / "KR" / "day"
allm = sorted(p[-16:-8] for p in glob.glob(str(MD / "*.parquet")))
_m = {}
def m1(day):
    if day not in _m:
        f = MD / ("%s.parquet" % day)
        _m[day] = None
        if f.exists():
            X = pd.read_parquet(f, columns=["t", "ts", "o", "c", "v"]); _m[day] = X.sort_values(["t", "ts"])
    return _m[day]
def oc(day):
    X = m1(day)
    if X is None: return None
    X = X[X.v > 0]; g = X.groupby("t"); return pd.DataFrame({"o": g.o.first(), "c": g.c.last()})
def tick(p):
    t = 1 if p < 2000 else 5 if p < 5000 else 10 if p < 20000 else 50 if p < 50000 else 100 if p < 200000 else 500 if p < 500000 else 1000
    return int(p // t * t)
tt = lambda s: (s.mean() / s.std() * np.sqrt(len(s))) if len(s) > 2 and s.std() > 0 else np.nan

P("# [갭하락] 그물(지정가 문턱) 조이기 (2026-12-12)\n")
# ── 0) 실전 기록 ──
T = pd.read_csv(BASE / "data/audit/live.csv", dtype={"t": str, "buy_day": str, "sell_day": str})
G = T[T.rid.isin(["T1", "T2", "T3"]) & (T.buy_day >= FROM) & T.in_cond.notna()].copy()
P("## 0) 실전 기록 뜯어 보기 (%s~%s · %d왕복 · %d거래일)\n" % (G.buy_day.min(), G.buy_day.max(), len(G), G.buy_day.nunique()))
P("| 몫 | 건 | 건당 | 이긴 비율 | 실제 시장 대비(중앙) | 날 수 |"); P("|---|---|---|---|---|---|")
for lab, m in (("조건 맞음 · 시가 체결", (G.in_cond == 1) & (G.fill_odd != 1)), ("조건 맞음 · 장중 체결", (G.in_cond == 1) & (G.fill_odd == 1)),
               ("조건 밖 · 시가 체결(딱 걸림)", (G.in_cond == 0) & (G.fill_odd != 1)), ("조건 밖 · 장중 체결(시가는 지정가 위)", (G.in_cond == 0) & (G.fill_odd == 1)), ("전체", G.in_cond.notna())):
    g = G[m]
    P("| %s | %d | %+.2f%% | %.0f%% | %+.2f | %d |" % (lab, len(g), g.live.mean(), (g.live > 0).mean() * 100, g.rel_actual.median(), g.buy_day.nunique()))
O0 = G[G.fill_odd != 1]
pv = O0.groupby(["buy_day", "in_cond"]).live.agg(["mean", "size"]).unstack()
pv = pv.dropna()
P("\n같은 날 짝(시가 체결만, 조건 맞음·밖이 둘 다 있는 날):\n"); P("| 날 | 조건 맞음 건당(건) | 조건 밖 건당(건) | 차이(맞음−밖) |"); P("|---|---|---|---|")
dif = []
for d, r in pv.iterrows():
    a, b = r[("mean", 1.0)], r[("mean", 0.0)]; dif.append(a - b)
    P("| %s | %+.2f%% (%d) | %+.2f%% (%d) | %+.2f%%p |" % (d[4:], a, r[("size", 1.0)], b, r[("size", 0.0)], a - b))
dif = pd.Series(dif)
P("\n- 날마다 차이 평균 %+.2f%%p (%d날, t %.1f) — 0 에 가까우면 '조건 밖이라 잃은 게 아니라 그날 장 탓'" % (dif.mean(), len(dif), tt(dif)))

# ── A) 실전 후보 재생 ──
rows = []; days = sorted(p[-13:-5] for p in glob.glob(str(BASE / "data/day/snap_*.json")) if p[-13:-5] >= FROM)
ERR = {}
for d in sorted(p[-13:-5] for p in glob.glob(str(BASE / "data/day/snap_*.json")) if p[-13:-5] >= "20261102"):
    K = oc(d); pvd = max([x for x in allm if x < d], default=None); Kp = oc(pvd) if pvd else None
    if K is None or Kp is None: continue
    s = json.loads((BASE / "data/day" / ("snap_%s.json" % d)).read_text(encoding="utf-8"))
    uni = [t for t in (s.get("all") or {}) if t in K.index and t in Kp.index]
    if len(uni) < 300: continue
    mg = float(np.median([(K.o[t] / Kp.c[t] - 1) * 100 for t in uni]))
    if s.get("mgap") is not None: ERR[d] = float(s["mgap"]) - mg
    if d < FROM: continue
    for i, (x, rid) in enumerate(D.order_list(s.get("cand") or [])):
        t = x["t"]
        if t not in K.index or t not in Kp.index or not x.get("lim") or not x.get("pc"): continue
        o, c, pcK = float(K.o[t]), float(K.c[t]), float(Kp.c[t])
        rows.append(dict(date=d, k=i, t=t, rid=rid, lim=float(x["lim"]), o=o, c=c, relK=(o / pcK - 1) * 100 - mg, ret=(c / o - 1) * 100 - COST,
                         amt=D.DAY_BASE * D.day_mult(x) * (float(x.get("lm") or 1) if rid != "T4" else 1)))
A = pd.DataFrame(rows).sort_values(["date", "k"]).reset_index(drop=True)
A["cum"] = A.groupby("date").amt.cumsum()
nd = A.date.nunique()
E = pd.Series(ERR)
P("\n## A) 실전 후보 재생 — 지정가만 낮춰 다시 맞춤 (%s~%s · %d거래일 · 후보 줄 %d · 하루 주문 금액 중앙 %.0f만·최대 %.0f만)\n" % (A.date.min(), A.date.max(), nd, len(A), A.groupby("date").amt.sum().median() / 1e4, A.groupby("date").amt.sum().max() / 1e4))
P("- 재생의 '지금(-2.0)'에는 장중에 내려와 사진 건이 없다(실전 %d건 중 %d건이 그런 건) — 문턱끼리 견주는 용도" % (len(G), int((G.fill_odd == 1).sum())))
for cap, cn in CAPS:
    S = A if cap is None else A[A.cum <= cap]
    P("\n### %s\n" % cn)
    P("| 지정가 문턱 | 사진 건(하루) | 건당 | 이긴 비율 | 연구 조건 맞는 비율 | 손익 합(만) | 지금 대비 | 빠진 몫 건당(건) | 손해 본 날/날 | 최악의 날(만) |"); P("|---|---|---|---|---|---|---|---|---|---|")
    base = None
    for th in THRS:
        sh = th - NOW
        lim = np.array([tick(l * (1 + sh / 100)) for l in S.lim]) if sh else S.lim.to_numpy()
        Z = S[S.o.to_numpy() <= lim]; w = (Z.amt * Z.ret / 100) / 1e4; dp = w.groupby(Z.date).sum()
        if th == NOW: base = Z
        else: cells += 1
        dr = base[~base.index.isin(Z.index)]
        P("| %s%.2f | %d (%.1f) | %+.2f%% | %.0f%% | %.0f%% | %+.0f | %+.0f | %s | %d/%d | %+.0f |" % ("**지금** " if th == NOW else "", th, len(Z), len(Z) / nd, Z.ret.mean(), (Z.ret > 0).mean() * 100,
          (Z.relK <= COND).mean() * 100, w.sum(), w.sum() - (base.amt * base.ret / 100).sum() / 1e4, ("%+.2f%% (%d)" % (dr.ret.mean(), len(dr))) if len(dr) else "-", (dp < 0).sum(), len(dp), dp.min() if len(dp) else 0))
S = A
P("\n날마다 (돈 제한 없음 · 손익 만 · 건):\n"); P("| 날 | 예상−실제 시장 갭 | " + " | ".join("%.2f" % th for th in THRS) + " |"); P("|---" * (len(THRS) + 2) + "|")
for d in sorted(S.date.unique()):
    z = S[S.date == d]; cs = []
    for th in THRS:
        sh = th - NOW; lim = np.array([tick(l * (1 + sh / 100)) for l in z.lim]) if sh else z.lim.to_numpy()
        f = z[z.o.to_numpy() <= lim]; cs.append("%+.0f (%d)" % ((f.amt * f.ret / 100).sum() / 1e4, len(f)))
    P("| %s | %+.2f | %s |" % (d[4:], ERR.get(d, np.nan), " | ".join(cs)))

# ── B) 과거 오차 모형 ──
P("\n## B) 과거 2016~ 에 실전 예상 오차를 입힘 (시드 100번 평균)\n")
P("- 실전 예상 시장 갭 오차(예상 − 실제) %d일(%s~%s): 평균 %+.2f%%p · 중앙 %+.2f · 표준편차 %.2f · 범위 %+.2f~%+.2f" % (len(E), E.index.min(), E.index.max(), E.mean(), E.median(), E.std(), E.min(), E.max()))
U = pd.read_pickle(BASE / "data" / "y1_hist.pkl")
W = U[(U.date >= "20160101") & (U.liq <= 2 / 3) & (U.q_gap <= 0.40) & (U.q_vm.fillna(1) <= 0.30) & (U.rgap <= 1.0)].dropna(subset=["oc", "rgap", "amt20"]).copy()
W["ret"] = W.oc - COST
W["lq"] = (W.amt20 / W.groupby("date").amt20.transform("median")).clip(0.3, 3)
W = W.sort_values(["date", "rgap"]).reset_index(drop=True)
hd = np.array(sorted(U[U.date >= "20160101"].date.unique())); nh = len(hd); del U
di = pd.Series(np.arange(nh), index=hd); wi = di[W.date].to_numpy()
st = np.r_[0, np.flatnonzero(np.diff(wi)) + 1]; stw = np.zeros(nh, int); stw[wi[st]] = st; rs = stw[wi]
rg = W.rgap.to_numpy(); r = W.ret.to_numpy(); lq = W.lq.to_numpy()
isL = (W.date <= "20221231").to_numpy(); yL = (hd <= "20221231").sum() / 250; yV = (hd >= "20230101").sum() / 250
yi = W.date.str[:4].astype(int).to_numpy() - 2016; ny = yi.max() + 1
P("- 기간 %s~%s · %d거래일(학습 %.1f년 / 검증 %.1f년) · 그물 안 줄 %d\n" % (hd[0], hd[-1], nh, yL, yV, len(W)))
rng = np.random.default_rng(7)
acc = {(th, c): [] for th in THRS for c, _ in CAPS}; yr = {th: [] for th in THRS}
for _ in range(100):
    ew = rng.choice(E.to_numpy(), nh)[wi]
    cand = rg <= CAND + ew
    amt = 30e4 * np.clip(-(rg - ew), 1, 3) * lq * cand
    cs = np.cumsum(amt); cum = cs - np.where(rs > 0, cs[np.maximum(rs - 1, 0)], 0.0)
    for cap, _c in CAPS:
        ok = cand if cap is None else (cand & (cum <= cap))
        for th in THRS:
            m = ok & (rg <= th + ew); pnl = amt * r / 100 * m / 1e4
            dp = np.bincount(wi, weights=pnl, minlength=nh)
            acc[(th, cap)].append((m.sum(), r[m].mean(), (r[m] > 0).mean() * 100, pnl[isL].sum() / yL, pnl[~isL].sum() / yV, r[m & isL].mean(), r[m & ~isL].mean(),
                                   (rg[m] <= COND).mean() * 100, dp.min(), np.sort(dp)[:int(nh * 0.01)].mean(), (dp < 0).sum() / max((dp != 0).sum(), 1) * 100))
            if cap is None: yr[th].append(np.bincount(yi[m], weights=r[m], minlength=ny) / np.maximum(np.bincount(yi[m], minlength=ny), 1))
for cap, cn in CAPS:
    P("### %s\n" % cn)
    P("| 지정가 문턱 | 사진 건(하루) | 건당 학습/검증 | 이긴 비율 | 연구 조건 맞는 비율 | 연 손익 학습/검증(만) | 지금 대비 학습/검증 | 손해 본 날 비율 | 최악의 날(만) | 나쁜 날 1% 평균(만) |"); P("|---|---|---|---|---|---|---|---|---|---|")
    b = np.mean(acc[(NOW, cap)], axis=0)
    for th in THRS:
        a = np.mean(acc[(th, cap)], axis=0)
        if th != NOW: cells += 1
        P("| %s%.2f | %.0f (%.1f) | %+.2f / %+.2f%% | %.0f%% | %.0f%% | %+.0f / %+.0f | %+.1f%% / %+.1f%% | %.0f%% | %+.0f | %+.0f |" % ("**지금** " if th == NOW else "", th, a[0], a[0] / nh, a[5], a[6], a[2], a[7], a[3], a[4],
          (a[3] / b[3] - 1) * 100, (a[4] / b[4] - 1) * 100, a[10], a[8], a[9]))
    P("")
P("### 해마다 건당(%) — 돈 제한 없음\n"); P("| 해 | " + " | ".join("%.2f" % th for th in THRS) + " |"); P("|---" * (len(THRS) + 1) + "|")
for y in range(ny):
    P("| %d | %s |" % (2016 + y, " | ".join("%+.2f" % np.mean([s[y] for s in yr[th]]) for th in THRS)))
# 실제 시장 대비 구간별(오차 없이) — 얕은 몫이 원래 어떤가
P("\n### 참고 — 실제 시장 대비 구간별 시가→종가(비용 뒤, 그물 안 전부)\n"); P("| 실제 시장 대비 | 건 | 건당 학습 | 건당 검증 | 이긴 비율 |"); P("|---|---|---|---|---|")
for a, b in ((-1.0, -0.5), (-1.25, -1.0), (-1.5, -1.25), (-1.75, -1.5), (-2.0, -1.75), (-2.5, -2.0), (-3.0, -2.5), (-99, -3.0)):
    m = (rg > a) & (rg <= b)
    P("| %s | %d | %+.2f%% | %+.2f%% | %.0f%% |" % (("%+.2f ~ %+.2f" % (a, b)) if a > -99 else "%+.2f 아래" % b, m.sum(), r[m & isL].mean(), r[m & ~isL].mean(), (r[m] > 0).mean() * 100))

# ── C) 일찍 팔기 ──
P("\n## C) 변형 — 시가 체결 건을 일찍 팔았다면 (실전 %s~ 시가 체결만, 1분봉 그 시각 봉 시가 · 비용 0.23 뒤)\n" % FROM[4:])
rows = []
for _, x in O0.iterrows():
    X = m1(x.buy_day)
    if X is None: continue
    z = X[X.t == x.t]
    if not len(z): continue
    t0 = int(z.ts.iloc[0]); row = dict(d=x.buy_day, in_cond=x.in_cond, close=x.live)
    for k in (1, 5, 10):
        q = z[z.ts >= t0 + 60 * k]
        row["m%d" % k] = (float(q.o.iloc[0]) / float(x.buy) - 1) * 100 - COST if len(q) else np.nan
    rows.append(row)
C = pd.DataFrame(rows)
P("| 몫 | 건 | 종가에 팔기(지금) | 09:01 | 09:05 | 09:10 |"); P("|---|---|---|---|---|---|")
for lab, m in (("조건 밖 · 시가 체결", C.in_cond == 0), ("조건 맞음 · 시가 체결", C.in_cond == 1)):
    g = C[m]; P("| %s | %d | %+.2f%% | %+.2f%% | %+.2f%% | %+.2f%% |" % (lab, len(g), g.close.mean(), g.m1.mean(), g.m5.mean(), g.m10.mean()))
cells += 3
g = C[C.in_cond == 0]
P("\n조건 밖 · 시가 체결 날마다:\n"); P("| 날 | 건 | 종가 | 09:01 | 09:05 | 09:10 |"); P("|---|---|---|---|---|---|")
for d, z in g.groupby("d"):
    P("| %s | %d | %+.2f%% | %+.2f%% | %+.2f%% | %+.2f%% |" % (d[4:], len(z), z.close.mean(), z.m1.mean(), z.m5.mean(), z.m10.mean()))
P("\n시험 칸 %d" % cells)
(ROOT / "reports" / "t1_net_1212.md").write_text("\n".join(OUT) + "\n", encoding="utf-8")
if "--nolog" not in sys.argv:
    try:
        from verdict import log_trials
        log_trials("t1_net_1212", cells)
    except Exception as ex: print("칸 수 기록 실패:", repr(ex)[:200])
