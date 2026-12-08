# -*- coding: utf-8 -*-
"""2026-12-08 [장후 낙폭] 안전 거르개 두 가지를 과거 자료로 — 12-07 코오롱티슈진 하한가 매수 뒤 사용자 "이런건 먼저 막을수 있는 문제였잖아"
  바탕 = 지금 실전 조건(11-05): 장후 등락(19:50 ÷ KRX 종가) ≤ -2.5% · 낮 등락 ±1% 안이면 뺌 · 깊은 순 계좌 3천만 · 종목당 min(500만, 19:41~50 거래대금 10%) · 30만 미만 안 삼
  패널 = C:/temp/kp/nxt_full0_panel.pkl(2025-03~2026-10, nxt_deep_1125 와 같음). 손익 = 19:51~20:00 VWAP 매수 → 다음 날 KRX 시가 - 0.23 - √충격.
  A (새 가설) 새 상장: 상장 뒤 N거래일(5·20·60·120) 안이면 안 삼. 상장일 = data/kr_scan.pkl 에 처음 나온 날.
  B (H0396 이어서) 장후 공시: 말한 그대로 = 그날 15:30~19:50 공시가 있으면 안 삼. 변형 = 창을 09:00~19:50 으로 · 장후 등락이 깊을 때만(-5%↓ · -10%↓).
     공시 수준 5개(미리 정함): 아무 공시 · 정보성 · 악재형(H0396 과 같은 낱말) · 투자판단 관련 주요경영사항 · 큰 것(악재형 또는 투자판단)
  덤: 다음 날 시가가 하한가(종가 대비 -29%↓)라 못 파는 경우가 패널에 몇 번 있었고 무엇이 미리 잡는가 · 실제 체결(11-05~)에 같은 표시
    python research/memguard.py research/nxt_guard_1208.py → research/reports/nxt_guard_1208.md"""
import sys, re, json, sqlite3
from pathlib import Path
import numpy as np, pandas as pd
sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent; BASE = ROOT.parent
OUT = []; P = lambda s="": (OUT.append(str(s)), print(s, flush=True))
ROUTINE = re.compile(r"증권발행실적|투자설명서|일괄신고|대량보유|소유상황|특정증권등|주주총회|의결권|사외이사|지배구조|사업보고서|분기보고서|반기보고서"
                     r"|감사보고서제출|소집|참고서류|임원ㆍ주요주주|최대주주등소유주식|주식등의|기업설명회|\(IR\)|신탁계약|수시공시의무관련|자기주식처분결과|자기주식취득결과")
NEG = re.compile(r"유상증자|전환사채|신주인수권|교환사채|감자|소송|횡령|배임|불성실공시|관리종목|상장적격성|상장폐지|매매거래정지|거래정지|감사의견|의견거절"
                 r"|투자주의|투자경고|투자위험|조회공시|최대주주변경|최대주주 변경|영업정지|회생|부도|파산|자본잠식|손상차손|공급계약해지|계약해지|철회|단기과열")


def impact(won, a):
    p = np.clip(won / np.where(a > 0, a, np.nan), 0, None)
    return np.maximum(0, -0.25 + 2.40 * np.sqrt(p))


Z = pd.read_pickle(r"C:\temp\kp\nxt_full0_panel.pkl")
cal = sorted(pd.read_parquet(ROOT / "cache/m1_daysum.parquet", columns=["d"]).d.unique()); nx = dict(zip(cal, cal[1:]))
Z["d1"] = Z.d.map(nx)
Z = Z.merge(pd.read_pickle(r"C:\temp\kp\nxt_v0.pkl"), on=["t", "d1"], how="left")
Z["v0f"] = Z.v0.fillna(Z.a10); Z["v41"] = Z.v41.fillna(0)
A = 100e4
Z["r"] = Z.g_vw - impact(A, Z.a10.values) - impact(A, Z.v0f.values)
Z["tot50"] = ((1 + Z.dayr / 100) * (1 + Z.AH50 / 100) - 1) * 100      # 전날 종가 → 19:50 (하한가 근처 거르개가 보는 값)
Z["o1c"] = (Z.o1 / Z.c - 1) * 100                                     # 다음 날 시가 ÷ 그날 종가
LM = Z.m[Z.d < "20260101"].nunique(); VM = Z.m[Z.d >= "20260101"].nunique()
B = Z[(Z.AH50 <= -2.5) & ~((Z.dayr.abs() <= 1.0).fillna(False))].copy().reset_index(drop=True)
B["L"] = B.d < "20260101"

# ── 상장 나이 ──
K = pd.read_pickle(BASE / "data/kr_scan.pkl")[["ticker", "date"]]
calk = sorted(K.date.unique()); ci = {d: i for i, d in enumerate(calk)}
first = K.groupby("ticker").date.min(); del K
B["age"] = [(ci[d] - ci[first[t]]) if (t in first.index and d in ci) else np.nan for t, d in zip(B.t, B.d)]
B.loc[B.t.map(first).fillna("") <= calk[0], "age"] = 9999                 # 자료 첫날부터 있던 종목

# ── 공시 ──
c = sqlite3.connect(str(BASE / "data/dart/kind_time.db"))
E = pd.read_sql("select day, hm, kcode, corp, title from kind where day >= '20250301' and market in ('유가증권','코스닥')", c); c.close()
E["title"] = E.title.fillna(""); E["hmi"] = E.hm.astype(int)
bt = E.title.str.replace(r"\[[^\]]*\]", "", regex=True)
E["any"] = True; E["info"] = ~bt.str.contains(ROUTINE); E["neg"] = bt.str.contains(NEG)
E["judg"] = bt.str.contains("투자판단 관련 주요경영사항"); E["big"] = E.neg | E.judg
LV = (("any", "아무 공시"), ("info", "정보성"), ("neg", "악재형"), ("judg", "투자판단 주요경영사항"), ("big", "악재형 또는 투자판단"))
# 외국 회사는 공시 코드가 종목 코드와 다르다(코오롱티슈진 = USA12) — 이름으로 잇는다
O = json.loads((BASE / "data/day/ledger.json").read_text(encoding="utf-8"))["orders"]
T6 = [o for o in O if o.get("rid") == "T6" and o.get("side") == "BUY" and (o.get("fq") or 0) > 0]
kset = set(E.kcode)
miss = sorted({t for t in set(B.t) | {o["t"] for o in T6} if t[:5] not in kset})
alias = {}; nm = {o["t"]: o.get("name") for o in T6}
try:
    sys.path.insert(0, str(BASE)); import autotrade as AT
    for i in range(0, len(miss), 100):
        for x in AT.tget("/api/v1/stocks", symbols=",".join(miss[i:i + 100])) or []: nm[x["symbol"]] = x.get("name")
except Exception as ex: print("이름 받기 실패", repr(ex)[:150])
c2k = E[~E.kcode.str.fullmatch(r"\d{5}")].drop_duplicates("corp").set_index("corp").kcode
for t in miss:
    if nm.get(t) in c2k.index: alias[t] = c2k[nm[t]]
key = lambda t: alias.get(t, t[:5])
W = {"장후(15:30~19:50)": E[(E.hmi >= 1530) & (E.hmi <= 1950)], "당일(09:00~19:50)": E[(E.hmi >= 900) & (E.hmi <= 1950)]}
SETS = {(w, lv): set(zip(e.kcode[e[lv]].values, e.day[e[lv]].values)) for w, e in W.items() for lv, _ in LV}
bk = B.t.map(key).values
for (w, lv), s in SETS.items():
    B["%s|%s" % (w, lv)] = [(a, b) in s for a, b in zip(bk, B.d.values)]

P("# [장후 낙폭] 안전 거르개 — 새 상장 · 장후 공시 (2026-12-08)\n")
P("- 바탕: 지금 실전 조건 %d건 · %s~%s · %d일 · 학습(2025) %d달 / 검증(2026) %d달" % (len(B), B.d.min(), B.d.max(), B.d.nunique(), LM, VM))
P("- 한 건 100만 기준 건당(비용·충격 뒤) 학습 %+.2f%% / 검증 %+.2f%%" % (B.r[B.L].mean(), B.r[~B.L].mean()))
P("- 공시 코드를 이름으로 이은 종목: %s · 못 이은 종목 %d개" % ({t: alias[t] for t in alias} or "없음", len(miss) - len(alias)))
P("- 상장 나이 분포(바탕 거래): 5일 안 %d건 · 20일 안 %d · 60일 안 %d · 120일 안 %d · 모름 %d" % ((B.age <= 5).sum(), (B.age <= 20).sum(), (B.age <= 60).sum(), (B.age <= 120).sum(), B.age.isna().sum()))
P("- 주의: 이 패널의 종목 풀은 매달 첫 거래일 시가총액 위 절반이라 **상장한 달의 새 종목은 들어 있지 않다**(실전 풀은 상장 며칠째도 들어옴) → 5일·20일 칸은 실전보다 건수가 적다")


def acct(z, Cap=3000e4, cap=500e4, k=0.10, px="g_vw"):
    z = z.sort_values(["d", "AH50"])
    amt = np.full(len(z), cap, float)
    if k: amt = np.minimum(amt, k * z.v41.values)
    amt = np.where(amt >= 30e4, amt, 0)
    cum = pd.Series(amt, index=z.index).groupby(z.d.values).cumsum().values
    amt = np.clip(Cap - (cum - amt), 0, amt)
    ok = amt >= 30e4; z = z[ok]; amt = amt[ok]
    r = z[px].values - impact(amt, z.a10.values) - impact(amt, z.v0f.values)
    pnl = pd.Series(r / 100 * amt / 1e4, index=z.index)
    pm = pnl.groupby(z.m.values).sum(); dp = pnl.groupby(z.d.values).sum()
    return dict(L=pnl[z.d < "20260101"].sum() / LM, V=pnl[z.d >= "20260101"].sum() / VM, tot=pnl.sum(), pm=(pm > 0).sum(), nm=len(pm), worst=dp.min() if len(dp) else 0, n=len(z), pnl=pnl, dp=dp)


rng = np.random.default_rng(7)
def ci_diff(a, b):
    ms = sorted(set(a.m) | set(b.m)); out = []
    ga = a.groupby("m").r.agg(["sum", "count"]).reindex(ms).fillna(0).values; gb = b.groupby("m").r.agg(["sum", "count"]).reindex(ms).fillna(0).values
    for _ in range(2000):
        k = rng.integers(0, len(ms), len(ms)); sa = ga[k].sum(0); sb = gb[k].sum(0)
        if sa[1] and sb[1]: out.append(sa[0] / sa[1] - sb[0] / sb[1])
    return np.percentile(out, 2.5), np.percentile(out, 97.5)


b0 = acct(B)
w5 = lambda a: a["dp"].nsmallest(5).sum()
HDR = "| 빼는 기준 | 빠지는 건(비율) | 빠진 건 건당 학/검 | 빠진 건 가장 나쁜 건(충격 전) | 빠진 건 -5%↓ 비율(충격 전) | 남은 건 건당 학/검 | 빠진-남은 95% 구간 | 계좌 20달 합계(만) | 지금 대비 | 월 학/검(만) | 최악의 날(만) | 나쁜 날 5개 합(만) |\n|---|---|---|---|---|---|---|---|---|---|---|---|"
BASEROW = "| 안 뺌(지금) | 0 | - | %+.1f%% | %.1f%% | %+.2f / %+.2f | - | %+.0f | 0 | %+.0f / %+.0f | %+.0f | %+.0f |" % (B.g_vw.min(), (B.g_vw <= -5).mean() * 100, B.r[B.L].mean(), B.r[~B.L].mean(), b0["tot"], b0["L"], b0["V"], b0["worst"], w5(b0))
cells = 0
def line(lab, m):
    global cells
    cells += 1
    m = pd.Series(np.asarray(m, bool), index=B.index)
    x, k = B[m], B[~m]
    if not len(x):
        P("| %s | 0 | - | - | - | - | - | %+.0f | 0 | - | - | - |" % (lab, b0["tot"])); return
    a = acct(k)
    lo, hi = ci_diff(x, k) if len(x) > 10 else (np.nan, np.nan)
    f = lambda s: "%+.2f" % s.r.mean() if len(s) else "-"
    P("| %s | %d (%.1f%%) | %s / %s | %+.1f%% | %.0f%% | %s / %s | %+.2f~%+.2f | %+.0f | %+.0f | %+.0f / %+.0f | %+.0f | %+.0f |" % (
        lab, len(x), len(x) / len(B) * 100, f(x[x.L]), f(x[~x.L]), x.g_vw.min(), (x.g_vw <= -5).mean() * 100, f(k[k.L]), f(k[~k.L]), lo, hi, a["tot"], a["tot"] - b0["tot"], a["L"], a["V"], a["worst"], w5(a)))


P("\n## 1) 새 상장 — 상장 뒤 N거래일 안이면 안 삼\n"); P(HDR); P(BASEROW)
for n in (5, 20, 60, 120):
    line("상장 %d거래일 안" % n, (B.age <= n).fillna(False))
for w in W:
    for dep, dl in ((None, ""), (-5, " · 장후 -5%↓일 때만"), (-10, " · 장후 -10%↓일 때만")):
        P("\n## 2) %s 공시가 있으면 안 삼%s%s\n" % (w, dl, " — 말한 그대로" if (w.startswith("장후") and dep is None) else " — 변형")); P(HDR); P(BASEROW)
        for lv, ln in LV:
            m = B["%s|%s" % (w, lv)].values
            if dep is not None: m = m & (B.AH50.values <= dep)
            line(ln, m)
P("\n## 3) 참고 — 이미 넣은 거르개를 같은 표로\n"); P(HDR); P(BASEROW)
line("하한가 근처(전날 종가→19:50 ≤ -27.5%)", (B.tot50 <= -27.5).fillna(False))
NL = B[(B.tot50 <= -27.5).fillna(False)].sort_values("d")
P("\n하한가 근처 %d건 낱낱이(손익 = 충격 전 · 19:41~50 거래대금 만):" % len(NL))
P("\n| 날 | 종목 | 낮 등락 | 장후 등락 | 전날 종가→19:50 | 손익 | 다음 날 시가(종가 대비) | 19:41~50 거래대금 |"); P("|---|---|---|---|---|---|---|---|")
for _, r in NL.iterrows():
    P("| %s | %s | %+.1f%% | %+.1f%% | %+.1f%% | %+.1f%% | %+.1f%% | %.0f |" % (r.d, r.t, r.dayr, r.AH50, r.tot50, r.g_vw, r.o1c, r.v41 / 1e4))

P("\n## 4) 다음 날 시가가 하한가(그날 종가 대비 -29%↓)였던 거래 — 이 표의 손익은 '시가에 팔았다' 가정이라 실제로는 못 팔고 더 잃는다\n")
S = B[B.o1c <= -29.0].sort_values("d")
P("바탕 거래 %d건 중 %d건" % (len(B), len(S)))
flg = lambda r: " · ".join([ln for lv, ln in LV[1:] if r["장후(15:30~19:50)|%s" % lv]] or (["아무 공시(정보성 아님)"] if r["장후(15:30~19:50)|any"] else ["장후 공시 없음"]))
if len(S):
    P("\n| 날 | 종목 | 장후 등락 | 전날 종가→19:50 | 다음 날 시가(종가 대비) | 상장 나이 | 장후 공시 | 하한가 근처 거르개 |"); P("|---|---|---|---|---|---|---|---|")
    for _, r in S.iterrows():
        P("| %s | %s | %+.1f%% | %s | %+.1f%% | %s | %s | %s |" % (r.d, r.t, r.AH50, ("%+.1f%%" % r.tot50) if pd.notna(r.tot50) else "모름", r.o1c, ("%d일" % r.age) if pd.notna(r.age) and r.age < 9999 else "오래됨" if r.age == 9999 else "모름", flg(r), "걸림" if (pd.notna(r.tot50) and r.tot50 <= -27.5) else "안 걸림"))
if len(S):
    P("\n그 거래들의 그날 09:00 ~ 다음 거래일 09:00 공시:")
    for _, r in S.iterrows():
        e = E[(E.kcode == key(r.t)) & (((E.day == r.d) & (E.hmi >= 900)) | ((E.day > r.d) & (E.day < r.d1)) | ((E.day == r.d1) & (E.hmi < 900)))].sort_values(["day", "hm"])
        P("- %s %s: %s" % (r.d, r.t, " / ".join("%s %s %s" % (a[4:], b, c[:40]) for a, b, c in zip(e.day, e.hm, e.title)) or "없음"))
P("\n## 5) 가장 크게 잃은 거래 15건(비용 0.23 뒤 · 충격 비용 빼기 전) — 무엇이 미리 잡는가\n")
P("| 날 | 종목 | 손익 | 장후 등락 | 다음 날 시가(종가 대비) | 상장 나이 | 장후 공시 |"); P("|---|---|---|---|---|---|---|")
for _, r in B.nsmallest(15, "g_vw").iterrows():
    P("| %s | %s | %+.1f%% | %+.1f%% | %+.1f%% | %s | %s |" % (r.d, r.t, r.g_vw, r.AH50, r.o1c, ("%d일" % r.age) if pd.notna(r.age) and r.age < 9999 else "오래됨" if r.age == 9999 else "모름", flg(r)))
bad = B[B.g_vw <= -5]
P("\n- -5%% 아래로 잃은 %d건 가운데: 장후 공시(아무) %d건 · 정보성 %d · 악재형 또는 투자판단 %d · 상장 60일 안 %d (전체 거래에서는 각각 %.1f%% · %.1f%% · %.1f%% · %.1f%%)" % (
    len(bad), bad["장후(15:30~19:50)|any"].sum(), bad["장후(15:30~19:50)|info"].sum(), bad["장후(15:30~19:50)|big"].sum(), (bad.age <= 60).sum(),
    B["장후(15:30~19:50)|any"].mean() * 100, B["장후(15:30~19:50)|info"].mean() * 100, B["장후(15:30~19:50)|big"].mean() * 100, (B.age <= 60).mean() * 100))

# ── 실제 체결(11-05~) — 화면에만 찍고 보고서 파일에는 안 적는다(저장소가 공개라 체결 금액은 빼 둔다) ──
N6 = len(OUT)
P("\n## 6) 실제 체결에 같은 표시 (실주문 시작~오늘, 판 것만 손익)\n")
SL = {}
for o in O:
    if o.get("side") == "SELL" and (o.get("fq") or 0) > 0: SL.setdefault(o.get("posId"), []).append(o)
rows = []
ws = SETS
LD = {}
try:
    tt = sorted({o["t"] for o in T6})
    for i in range(0, len(tt), 100):
        for x in AT.tget("/api/v1/stocks", symbols=",".join(tt[i:i + 100])) or []:
            LD[x["symbol"]] = re.sub(r"[^0-9]", "", str(x.get("listDate") or ""))[:8]
except Exception as ex: print("상장일 받기 실패", repr(ex)[:150])
def age_of(t, d):
    ld = LD.get(t)
    if ld and len(ld) == 8: return sum(1 for x in calk if ld < x <= d) if ld >= calk[0] else 9999
    return (ci[d] - ci[first[t]]) if (t in first.index and d in ci) else np.nan
for o in T6:
    ss = SL.get((o.get("pos") or {}).get("id")) or []
    sq = sum(float(x["fq"]) for x in ss); sp = sum(float(x["fq"]) * float(x["ap"]) for x in ss) / sq if sq else None
    ret = (sp / float(o["ap"]) - 1) * 100 - 0.23 if sp else np.nan
    d = o["date"]; k5 = key(o["t"])
    age = age_of(o["t"], d)
    rows.append(dict(d=d, t=o["t"], name=o.get("name"), amt=float(o["ap"]) * float(o["fq"]) / 1e4, sold=float(o["ap"]) * sq / 1e4, ret=ret, left=float(o["fq"]) - sq, age=age,
                     **{lv: (k5, d) in ws[("장후(15:30~19:50)", lv)] for lv, _ in LV}))
Rr = pd.DataFrame(rows)
P("체결 %d건 · 공시 자료 마지막 날 %s · 상장일 = 토스 종목 정보(%d종목 받음) · 상장 나이 모름 %d건\n" % (len(Rr), E.day.max(), len(LD), Rr.age.isna().sum()))
P("| 표시 | 건 | 판 건 건당 | 이긴 비율 | 가장 나쁜 건 | 손익 합(만) | 아직 안 팔린 건 |"); P("|---|---|---|---|---|---|---|")
def rrow(lab, m):
    g = Rr[m]; s = g.dropna(subset=["ret"])
    P("| %s | %d | %s | %s | %s | %+.1f | %d |" % (lab, len(g), ("%+.2f%%" % s.ret.mean()) if len(s) else "-", ("%.0f%%" % ((s.ret > 0).mean() * 100)) if len(s) else "-", ("%+.1f%%" % s.ret.min()) if len(s) else "-", (s.ret / 100 * s.sold).sum() if len(s) else 0, int((g.left > 0).sum())))
rrow("전체", np.ones(len(Rr), bool))
for lv, ln in LV: rrow("장후 공시 — " + ln, Rr[lv].values)
rrow("장후 공시 없음", ~Rr["any"].values)
for n in (5, 20, 60): rrow("상장 %d거래일 안" % n, (Rr.age <= n).fillna(False).values)
P("\n실제 체결 가운데 '악재형 또는 투자판단' 장후 공시가 있던 건:")
for _, r in Rr[Rr.big].iterrows():
    P("- %s %s · %d만 · %s%s" % (r.d[4:], r["name"], r.amt, ("%+.2f%%" % r.ret) if pd.notna(r.ret) else "아직", " · 남은 수량 있음" if r.left > 0 else ""))
P("\n실제 체결 가운데 상장 60거래일 안이던 건:")
for _, r in Rr[(Rr.age <= 60).fillna(False)].iterrows():
    P("- %s %s · 상장 %d일째 · %d만 · %s" % (r.d[4:], r["name"], r.age, r.amt, ("%+.2f%%" % r.ret) if pd.notna(r.ret) else "아직"))

P("\n시험 칸 %d" % cells)
(ROOT / "reports" / "nxt_guard_1208.md").write_text("\n".join(OUT[:N6] + ["", "시험 칸 %d" % cells]) + "\n", encoding="utf-8")
if "--nolog" not in sys.argv:
    try:
        from verdict import log_trials
        log_trials("nxt_guard_1208", cells)
    except Exception as ex: print("칸 수 기록 실패:", repr(ex)[:200])
