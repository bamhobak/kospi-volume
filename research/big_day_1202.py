# -*- coding: utf-8 -*-
"""거래대금 큰 종목 전용 데이 규칙 찾기 (2026-12-02 사용자 "거래금액이 높은 주식들로 할만한 데이규칙")

자료: 공장 과거 자료 research/cache/factory_kr.pkl (2010~ · 유니버스 = 거래대금 위 40%)
큰 종목: A = 유니버스 안 거래대금 위 1/3(하루 약 290종목·20일 평균 중앙 220억)
         B = 20일 평균 거래대금 300억↑(하루 약 110종목·중앙 550억)
방식: oc 시가→종가 · on 종가→다음 시가 · m10c 10:00→종가 · m14c 14:00→종가  (비용 0.23%, 장중은 +0.05%)
기간: 일봉 방식 = 참고 2010~15 · 학습 2016~22 · 검증 2023~   /   장중 = 학습 2022-12~2024 · 검증 2025~
1단계: 재료 하나 × 문턱 6개(그날 큰 종목 안 순위 아래 5·10·20% / 위 20·10·5%) + 날 재료(시장 국면) 문턱 4개
2단계: 학습 통과한 재료 위 12개를 둘씩 묶기
판정: 학습 건당>0 · 하루 바구니 t≥3 · 플러스 해 60%↑ · 300건↑  →  검증 건당>0 · t≥1.5 · 80건↑
"""
import sys, math, time, pathlib, itertools
import numpy as np, pandas as pd
BASE = pathlib.Path(r"C:\vscode\kospi-volume")
sys.path[:0] = [str(BASE / "research" / "factory"), str(BASE / "research"), str(BASE)]
import feats as FT
import common as C
t00 = time.time()
U = pd.read_pickle(C.CACHE / "factory_kr.pkl")
U = U[U.date >= "20100101"].reset_index(drop=True)
print("자료 %s줄 · %s~%s" % (f"{len(U):,}", U.date.min(), U.date.max()))
DAYF = ["mk_r1", "mk_r5", "mgap", "kdev", "us_ewy"]
SKIP = {"amt20", "liq"}
THR = [("<=", 0.05), ("<=", 0.10), ("<=", 0.20), (">=", 0.80), (">=", 0.90), (">=", 0.95)]
PER_D = {"ref": ("20100101", "20151231"), "tr": ("20160101", "20221231"), "va": ("20230101", "20991231")}
PER_I = {"tr": ("20221201", "20241231"), "va": ("20250101", "20991231")}
MODES = ["oc", "on", "m10c", "m14c"]
OUT = []                                             # 전부 모은다
NCELL = [0]


def target(S, mode):
    y = S[mode].to_numpy(np.float64).clip(-60, 60)
    if mode == "on":
        lim = np.where(S.date.to_numpy() < "20150615", 14.5, 29.5)
        with np.errstate(invalid="ignore"): y[S.r1t.to_numpy() >= lim] = np.nan          # 상한가 마감은 종가에 못 산다
    return y - FT.COST - (FT.INTRA_SLIP if mode.startswith("m") else 0.0)


class Ctx:
    def __init__(self, S, mode):
        self.S = S; self.mode = mode
        self.y = target(S, mode)
        d = S.date.to_numpy(); self.ud, self.di = np.unique(d, return_inverse=True); self.nd = len(self.ud)
        self.yi = np.array([int(x[:4]) for x in self.ud])[self.di]
        self.per = PER_I if mode.startswith("m") else PER_D
        self.pm = {k: (d >= a) & (d <= b) for k, (a, b) in self.per.items()}
        fin = np.isfinite(self.y)
        s = np.bincount(self.di[fin], weights=self.y[fin], minlength=self.nd); c = np.bincount(self.di[fin], minlength=self.nd)
        self.base = (s / np.maximum(c, 1))[self.di]                                  # 같은 날 큰 종목 평균(초과 수익용)

    def st(self, m, k):
        m = m & self.pm[k] & np.isfinite(self.y)
        n = int(m.sum())
        if n < 30: return None
        y = self.y[m]; di = self.di[m]
        s = np.bincount(di, weights=y, minlength=self.nd); c = np.bincount(di, minlength=self.nd)
        ok = c > 0; d = s[ok] / c[ok]
        sd = d.std(ddof=1) if len(d) > 2 else 0.0
        yy = self.yi[m]; ys = np.unique(yy)
        ypos = sum(1 for v in ys if y[yy == v].mean() > 0)
        return dict(n=n, days=int(ok.sum()), mean=float(y.mean()), dmean=float(d.mean()), t=float(d.mean() / sd * math.sqrt(len(d))) if sd > 0 else 0.0,
                    win=float((y > 0).mean() * 100), ypos=int(ypos), ny=int(len(ys)), ex=float((y - self.base[m]).mean()), worst=float(d.min()))


def tr_ok(s):
    return bool(s and s["n"] >= 300 and s["mean"] > 0 and s["dmean"] > 0 and s["t"] >= 3.0 and s["ypos"] >= 0.6 * s["ny"])


def va_ok(s):
    return bool(s and s["n"] >= 80 and s["mean"] > 0 and s["t"] >= 1.5)


def scan(uname, S):
    S = S.reset_index(drop=True)
    print("\n##", uname, "· 하루 %.0f종목 · %s줄 · (%.0f초)" % (S.groupby("date").size().mean(), f"{len(S):,}", time.time() - t00))
    allf = [f for f in FT.HIST if f in S.columns and f not in SKIP and f not in DAYF]
    g = S.groupby("date", sort=False)
    Q = {f: g[f].rank(pct=True).to_numpy(np.float32) for f in allf}
    dayv = {}
    old = (S.date <= "20221231").to_numpy()
    for f in DAYF:
        if f not in S.columns: continue
        x = S[f].to_numpy(np.float64); dv = pd.Series(x[old]).groupby(S.date.to_numpy()[old]).first().dropna()
        if len(dv) > 200: dayv[f] = (x, [("<=", float(dv.quantile(0.1))), ("<=", float(dv.quantile(0.2))), (">=", float(dv.quantile(0.8))), (">=", float(dv.quantile(0.9)))])
    for mode in MODES:
        X = Ctx(S, mode)
        okat = FT.MODES[mode][1]
        b = {k: X.st(np.ones(len(S), bool), k) for k in X.per}
        print("  [%s] 조건 없이: " % mode + " · ".join("%s 건당 %+.3f(t %.1f)" % (k, v["mean"], v["t"]) for k, v in b.items() if v))
        OUT.append(dict(uni=uname, mode=mode, cond="(조건 없음)", stage=0, **{k + "_" + kk: vv for k, v in b.items() if v for kk, vv in v.items()}))
        singles = []
        cells = []
        for f in allf:
            if FT.FEATS[f][1] not in okat: continue
            q = Q[f]
            for op, v in THR:
                with np.errstate(invalid="ignore"): m = (q <= v) if op == "<=" else (q >= v)
                cells.append((f, op, v, "순위", m))
        for f, (x, th) in dayv.items():
            if FT.FEATS[f][1] not in okat: continue
            for op, v in th:
                with np.errstate(invalid="ignore"): m = (x <= v) if op == "<=" else (x >= v)
                cells.append((f, op, round(v, 2), "값", m))
        for f, op, v, kind, m in cells:
            NCELL[0] += 1
            tr = X.st(m, "tr")
            if not tr: continue
            row = dict(uni=uname, mode=mode, cond="%s %s %s%s" % (f, op, v, "" if kind == "순위" else "(값)"), stage=1, f=f)
            row.update({"tr_" + k: x_ for k, x_ in tr.items()})
            if tr_ok(tr):
                va = X.st(m, "va"); rf = X.st(m, "ref") if "ref" in X.per else None
                if va: row.update({"va_" + k: x_ for k, x_ in va.items()})
                if rf: row.update({"ref_" + k: x_ for k, x_ in rf.items()})
                row["pass_tr"] = True; row["pass_va"] = va_ok(va)
                singles.append((tr["t"], f, m, row["cond"]))
            OUT.append(row)
        # 2단계: 학습 통과 재료 위 12개(재료마다 가장 센 문턱 하나) 둘씩
        best = {}
        for t, f, m, cname in sorted(singles, key=lambda z: -z[0]):
            if f not in best: best[f] = (t, m, cname)
        top = sorted(best.items(), key=lambda kv: -kv[1][0])[:12]
        for (fa, (ta, ma, ca)), (fb, (tb, mb, cb)) in itertools.combinations(top, 2):
            NCELL[0] += 1
            m = ma & mb
            tr = X.st(m, "tr")
            if not tr: continue
            row = dict(uni=uname, mode=mode, cond=ca + " & " + cb, stage=2, f=fa + "+" + fb)
            row.update({"tr_" + k: x_ for k, x_ in tr.items()})
            if tr_ok(tr) and tr["t"] >= 4.0 and tr["mean"] > max(X.st(ma, "tr")["mean"], X.st(mb, "tr")["mean"]):
                va = X.st(m, "va"); rf = X.st(m, "ref") if "ref" in X.per else None
                if va: row.update({"va_" + k: x_ for k, x_ in va.items()})
                if rf: row.update({"ref_" + k: x_ for k, x_ in rf.items()})
                row["pass_tr"] = True; row["pass_va"] = va_ok(va)
            OUT.append(row)
        P = [r for r in OUT if r["uni"] == uname and r["mode"] == mode and r.get("pass_tr")]
        print("     학습 통과 %d(1단계 %d · 2단계 %d) → 검증도 통과 %d" % (len(P), sum(1 for r in P if r["stage"] == 1), sum(1 for r in P if r["stage"] == 2), sum(1 for r in P if r.get("pass_va"))))


scan("A 위 1/3", U[U.liq >= 2 / 3])
scan("B 300억↑", U[U.amt20 >= 300])
D = pd.DataFrame(OUT)
D.to_pickle(C.CACHE / "big_day_1202.pkl")
print("\n시험 칸 %d · 걸린 시간 %.1f분" % (NCELL[0], (time.time() - t00) / 60))
P = D[D.pass_tr == True].copy() if "pass_tr" in D else D.iloc[:0]
print("학습 통과 %d칸 → 검증 통과 %d칸" % (len(P), int((P.pass_va == True).sum()) if len(P) else 0))
cols = ["uni", "mode", "cond", "tr_n", "tr_mean", "tr_t", "tr_win", "tr_ypos", "tr_ny", "tr_ex", "va_n", "va_mean", "va_t", "va_win", "va_ex", "va_worst", "ref_mean", "ref_t", "pass_va"]
pd.set_option("display.width", 320); pd.set_option("display.max_rows", 400); pd.set_option("display.max_colwidth", 70)
if len(P):
    for c_ in cols:
        if c_ not in P: P[c_] = np.nan
    print(P.sort_values(["pass_va", "va_t"], ascending=[False, False])[cols].round(2).head(70).to_string(index=False))
