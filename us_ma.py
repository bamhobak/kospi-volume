# -*- coding: utf-8 -*-
"""미장 종목의 인수합병·상장폐지를 SEC 공시(EDGAR)에서 찾는다 (2026-12-03 사용자 "어디로 인수되는지 … 붙여주고").

왜: 12-01 마린맥스(HZO)가 인수돼 거래가 끝났는데, 자동매매는 '누가·얼마에·현금인지 주식인지'를 몰라 마지막 거래 가격으로만 닫을 수 있었다.
공시에는 그대로 있다 — 8-K(항목 2.01 인수 완료 + 3.01 상장폐지 통지 / 5.01 지배권 변동)와 25-NSE(거래소의 상장폐지 통지).

lookup(sym) → dict 또는 None(회사·공시를 못 찾음)
    done        인수 완료 8-K 제출일 YYYYMMDD(없으면 None) — 이게 있어야 '인수돼 끝났다'로 본다
    delist      25-NSE 제출일 YYYYMMDD(없으면 None)
    acquirer    인수자 이름
    kind        cash | stock | mixed | unknown
    cash        옛 주식 1주당 현금(달러)       ratio   옛 주식 1주당 받는 새 주식 수
    new_ticker  새로 받을 종목 티커 — **본문에 거래소와 함께 적혀 있을 때만**(짐작한 티커로는 아무것도 안 판다)
조건(숫자·티커)은 본문을 클로드(구독 방식 claude -p, 공장과 같은 길)에게 읽혀 뽑고, **뽑힌 값이 본문에 그대로 있는지 대조**해 없으면 버린다.
클로드가 안 되면 현금 인수만 정규식으로 읽는다. 결과는 data/autotrade/ma_cache.json 에 서류 번호별로 남겨 밤마다 다시 묻지 않는다.

    python us_ma.py HZO          # 손으로 확인
"""
import ast, html, json, re, sys, time
from pathlib import Path

BASE = Path(__file__).resolve().parent
CACHE = BASE / "data" / "autotrade" / "ma_cache.json"
DAYS = 45                       # 이 안에 나온 공시만 본다


def _ua():
    """SEC 는 요청 머리말(User-Agent)을 요구한다 — 이 저장소가 이미 쓰는 값(us_sec.py)을 그대로 쓴다."""
    try:
        m = re.search(r"^UA\s*=\s*(\{.*\})\s*$", (BASE / "us_sec.py").read_text(encoding="utf-8", errors="replace"), re.M)
        if m: return ast.literal_eval(m.group(1))
    except Exception: pass
    return {"User-Agent": "kospi-volume research"}


def _get(url, js=True):
    import requests
    r = requests.get(url, headers=_ua(), timeout=40); r.raise_for_status(); time.sleep(0.15)      # SEC 초당 10번 제한 — 넉넉히
    return r.json() if js else r.text


def _cik(sym):
    for src in ("net", "file"):
        try:
            tk = _get("https://www.sec.gov/files/company_tickers.json") if src == "net" else json.loads((BASE / "data" / "us" / "company_tickers.json").read_text(encoding="utf-8"))
            c = next((str(v["cik_str"]) for v in tk.values() if v.get("ticker") == sym), None)
            if c: return c
        except Exception: pass
    return None


def _clean(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def _num(s):
    try: return float(s)
    except (TypeError, ValueError): return None


def _regex_terms(t):
    """현금 인수만 읽는다(클로드가 안 될 때)."""
    m = re.search(r"right to receive[^.]{0,160}?\$\s?(\d{1,5}(?:\.\d{1,4})?)[^.]{0,60}?per share", t, re.I)
    if m and re.search(r"in cash", m.group(0), re.I) and not re.search(r"shares? of [^.]{0,80}(common stock|ordinary shares)[^.]{0,80}for each", t, re.I):
        return {"kind": "cash", "cash": float(m.group(1))}
    return {"kind": "unknown"}


PROMPT = """아래는 미국 상장사가 낸 SEC 8-K 본문이다. 이 회사가 **인수당한** 거래의 조건을 뽑아 JSON 하나만 출력한다(앞뒤 설명·코드블록 없이).
{"acquirer": "인수자(Parent) 이름", "kind": "cash 또는 stock 또는 mixed 또는 unknown",
 "cash_per_share": 옛 주식 1주당 현금 달러(없으면 null), "stock_ratio": 옛 주식 1주당 받는 인수자 주식 수(없으면 null),
 "new_ticker": "받게 될 주식의 미국 티커 — 본문에 거래소 이름과 함께 적혀 있을 때만, 아니면 null", "effective_date": "YYYY-MM-DD 또는 null"}
규칙: 본문에 적힌 것만 쓴다. 짐작하지 않는다. 이 회사가 남을 인수한 내용이면 kind 는 unknown.

본문:
"""


def _llm_terms(t):
    sys.path.insert(1, str(BASE / "research" / "factory"))
    import claude_sub as CS
    ok, out = CS.run(PROMPT + t[:24000], model="sonnet", timeout=120, effort="low")
    if not ok: raise RuntimeError(str(out)[:160])
    m = re.search(r"\{.*\}", out, re.S)
    j = json.loads(m.group(0))
    return {"acquirer": (j.get("acquirer") or "").strip()[:80] or None, "kind": j.get("kind") if j.get("kind") in ("cash", "stock", "mixed") else "unknown",
            "cash": _num(j.get("cash_per_share")), "ratio": _num(j.get("stock_ratio")),
            "new_ticker": (str(j.get("new_ticker") or "").strip().upper() or None), "effective": j.get("effective_date")}


def _in_text(v, t):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return bool(re.search(r"(?<![\d.])" + re.escape(s) + r"0*(?![\d])", t))


def _check(j, t, sym):
    """뽑힌 값이 본문에 그대로 있는지 대조 — 없으면 버린다."""
    if j.get("cash") is not None and not (0 < j["cash"] < 100000 and _in_text(j["cash"], t)): j["cash"] = None
    if j.get("ratio") is not None and not (0 < j["ratio"] < 1000 and _in_text(j["ratio"], t)): j["ratio"] = None
    nt = j.get("new_ticker")
    if nt:
        ok = bool(re.fullmatch(r"[A-Z][A-Z.]{0,5}", nt)) and nt != sym and any(
            re.search(r"\b" + re.escape(nt) + r"\b", t[m.end():m.end() + 60]) for m in re.finditer(r"NYSE|Nasdaq|NASDAQ|New York Stock Exchange|symbol", t))
        if not ok: j["new_ticker"] = None
    k = j.get("kind")
    if k == "cash" and not j.get("cash"): j["kind"] = "unknown"
    if k == "stock" and not j.get("ratio"): j["kind"] = "unknown"
    if k == "mixed" and not (j.get("cash") and j.get("ratio")): j["kind"] = "unknown"
    if j.get("acquirer") and j["acquirer"].split()[0].lower() not in t.lower(): j["acquirer"] = None
    return j


def lookup(sym, llm=True):
    cik = _cik(sym)
    if not cik: return None
    j = _get("https://data.sec.gov/submissions/CIK%s.json" % cik.zfill(10))
    F = j["filings"]["recent"]
    rows = [dict(zip(F.keys(), v)) for v in zip(*F.values())]
    cut = time.strftime("%Y-%m-%d", time.localtime(time.time() - DAYS * 86400))
    rows = [r for r in rows if r.get("filingDate", "") >= cut]
    d25 = [r for r in rows if r.get("form") in ("25-NSE", "25")]
    k8 = [r for r in rows if r.get("form") == "8-K" and "2.01" in (r.get("items") or "") and (("3.01" in r["items"]) or ("5.01" in r["items"]) or d25)]
    out = dict(sym=sym, cik=cik, company=j.get("name"), delist=d25[0]["filingDate"].replace("-", "") if d25 else None, done=None,
               acquirer=None, kind="unknown", cash=None, ratio=None, new_ticker=None, acc=None)
    if not k8: return out
    r = k8[0]; out.update(done=r["filingDate"].replace("-", ""), acc=r["accessionNumber"])
    try: C = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception: C = {}
    if r["accessionNumber"] in C:
        out.update(C[r["accessionNumber"]]); return out
    t = _clean(_get("https://www.sec.gov/Archives/edgar/data/%s/%s/%s" % (cik, r["accessionNumber"].replace("-", ""), r["primaryDocument"]), js=False))
    terms, how = None, "정규식"
    if llm:
        try: terms, how = _llm_terms(t), "클로드"
        except Exception as ex: out["llm_err"] = repr(ex)[:120]
    if terms is None: terms = _regex_terms(t)
    terms = _check(terms, t, sym)
    if terms.get("kind") == "unknown" and how == "클로드":                 # 클로드 답이 대조에서 떨어지면 정규식으로 한 번 더
        rx = _check(_regex_terms(t), t, sym)
        if rx.get("kind") != "unknown": terms.update(rx); how = "정규식"
    keep = {k: terms.get(k) for k in ("acquirer", "kind", "cash", "ratio", "new_ticker")}; keep["how"] = how
    out.update(keep)
    if how == "클로드":                                                    # 정규식으로만 읽은 건 남기지 않는다 — 다음에 클로드로 다시(인수자 이름·주식 교환 비율)
        try:
            C[r["accessionNumber"]] = keep; CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_text(json.dumps(C, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception: pass
    return out


if __name__ == "__main__":
    for _n in ("stdout", "stderr"):
        try: getattr(sys, _n).reconfigure(encoding="utf-8", errors="replace")
        except Exception: pass
    for s in [a for a in sys.argv[1:] if not a.startswith("--")] or ["HZO"]:
        print(s, json.dumps(lookup(s.upper(), llm="--nollm" not in sys.argv), ensure_ascii=False))
