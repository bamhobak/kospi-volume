# -*- coding: utf-8 -*-
"""공장 점검기 (2026-10-08 사용자: "잘한다고 가정하지 말고 … 자체적으로 잘 돌아가고 있는지 매일 체크해").

매일 09:20(예약 \\BamhobakFactory\\Check) — 지난 24시간 공장이 '돌았나'가 아니라 '맞게 돌았나'를 본다.
  A 예약 작업    4개(Morning·Close·Evening·Night) 마지막 실행 시각·결과 코드
  B 밤 작업      오늘 밤 보고서 · 수집 일꾼이 실제로 읽었나(이틀 연속 0이면 검색·자막 막힘) · 진화기 평가 수 ·
                 깔때기에 묵은 줄·오류 · 크레딧 한 달 예상이 한도를 넘나
  C 오늘 아침    (거래일) 전이표 파일(날짜·밤·종목 수) · 장전 호가 녹화(횟수·종목 수·마지막 시각) · NXT 체결가 녹화
  D 전 거래일    마감 녹화 · 1분봉 일봉 · 정답지 기록 · **숫자 점검**(유니버스 크기, 재료 빈칸 비율,
                 장전 예상 갭 - 실제 갭 오차, 전이표 예상 갭과 실제 갭 상관)
  E 기대는 자료  투자자 수급(flow11) 날짜 · 미장 일봉 날짜 · 남은 .busy_* 표시(남아 있으면 1분봉 과거 채우기가 영원히 쉰다 → 지운다) · 디스크
텔레그램: 문제 있을 때만(🚨/⚠ 목록) + 월요일에 지난 7일 한 줄(조용한 게 '죽어서 조용한' 것과 구별되게).
기록: data/factory/health/YYYYMMDD.md · health.csv. 밤 작업은 어제 점검 기록이 없으면 알린다(점검기 자체 감시).
"""
import json, os, re, shutil, sqlite3, subprocess, time, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd

import common as C

HD = C.DATA / "health"; HD.mkdir(exist_ok=True)
HCSV = HD / "health.csv"
TASKS = ["Morning", "Close", "Evening", "Night"]
REC_START = "20261012"        # 장전·마감 녹화·전이표 첫 실전일(10-09 한글날 휴장) — 그 전 날짜는 녹화 점검 안 함
FAC_START = "20261008"        # 공장 저녁 작업(정답지·매일 일봉) 첫날 — 그 전 날짜는 저녁 점검 안 함
def _kis_few(l):
    """12-23 점검 의사: 'KIS 예상체결 084035 792종목(실패 1)' 처럼 몇 종목(5% 이하)만 빠진 회차는 정상 — 한 종목 응답 실패로 알림이 나가던 헛경보."""
    m = re.search(r"KIS 예상체결 \S+ (\d+)종목\(실패 (\d+)\)", l)
    return bool(m) and int(m[2]) <= 0.05 * (int(m[1]) + int(m[2]))


def _late_open():
    """collect_m1.LATE_OPEN(수능일 등 10:00 개장 날) — 그날 NXT 장전은 시간이 달라 08시대 녹화엔 체결이 없다(헛경보 막기)."""
    try:
        import collect_m1 as _M                                         # 11-23: 손으로 적던 목록 대신 late_hours()(알려진 날 + 그날 달력에서 적힌 날)
        return {d for d, v in _M.late_hours().items() if v[0] != "0900"}
    except Exception:
        return set()


PS = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")   # 이름으로 부르면 이 PC PATH 함정(%SystemRoot% 미확장)에 걸린다


def calendar():
    """(오늘 YYYYMMDD, 오늘 거래일?, 직전 거래일)."""
    M = C.toss(5)
    cal = M.get("/api/v1/market-calendar/KR") or {}
    today = C.now().strftime("%Y%m%d")
    trading = bool((cal.get("today") or {}).get("integrated"))
    prev = (cal.get("previousBusinessDay") or {}).get("date", "").replace("-", "")
    return today, trading, prev


def task_info():
    ps = ("Get-ScheduledTask -TaskPath '\\BamhobakFactory\\' | ForEach-Object { $i = $_ | Get-ScheduledTaskInfo; "
          "[pscustomobject]@{n=$_.TaskName; last=$i.LastRunTime.ToString('yyyy-MM-dd HH:mm'); res=$i.LastTaskResult; nxt=$i.NextRunTime.ToString('yyyy-MM-dd HH:mm'); st=[string]$_.State} } | ConvertTo-Json")
    try:
        out = subprocess.run([PS, "-NoProfile", "-Command", ps], capture_output=True, timeout=60,
                             creationflags=0x08000000).stdout.decode("utf-8", "replace")
        j = json.loads(out)
        return {x["n"]: x for x in (j if isinstance(j, list) else [j])}
    except Exception as ex:
        return {"_err": str(ex)[:200]}


def check():
    P = []                                    # (등급, 글)
    ok = []                                   # 정상 확인한 것(보고서용)
    bad = lambda lv, s: P.append((lv, s))
    today, trading, prev = calendar()
    now = C.now()

    # ── A 예약 작업 ────────────────────────────────────────────────
    T = task_info()
    if "_err" in T:
        bad("⚠", "예약 작업 상태를 못 읽음: %s" % T["_err"])
    for n in (TASKS + ["Check"]) if "_err" not in T else []:
        x = T.get(n)
        if not x:
            bad("🚨", "예약 작업 %s 가 없음(지워졌나? 아직 등록 안 함?)" % n)
            continue
        if n == "Check": continue
        try: last = dt.datetime.strptime(x["last"], "%Y-%m-%d %H:%M").replace(tzinfo=C.KST)
        except Exception: last = None
        if last and last.year < 2001:                                  # 아직 한 번도 안 돎 — 첫 실행 전이면 정상
            ok.append("작업 %s 첫 실행 전(다음 %s)" % (n, x.get("nxt", "")[5:])); continue
        if not last or (now - last).total_seconds() > 27 * 3600:
            bad("🚨", "예약 작업 %s 가 27시간 넘게 안 돎(마지막 %s) — PC 꺼짐·작업 고장?" % (n, x.get("last")))
        elif int(x.get("res") or 0) not in (0, 267009):          # 267009 = 지금 실행 중
            bad("⚠", "예약 작업 %s 마지막 결과 코드 %s(0 이 정상) — %s" % (n, x.get("res"), x.get("last")))
        else:
            ok.append("작업 %s %s 정상" % (n, x["last"][5:]))

    # ── B 밤 작업 ──────────────────────────────────────────────────
    rp = C.REP / ("%s.md" % today)
    if not rp.exists():
        bad("🚨", "오늘 밤 보고서 없음(research/reports/factory/%s.md) — 밤 작업 안 돌았거나 중간에 죽음" % today)
    else:
        t = rp.read_text(encoding="utf-8")
        for sec in ("AI 수집 일꾼 실패", "진화기 실패", "정답지 후보 실패"):
            if sec in t: bad("⚠", "밤 작업 일부 실패: %s(보고서 확인)" % sec)
        m = re.search(r"진화기 — (\d+)개 평가", t)
        if not m or int(m.group(1)) == 0: bad("⚠", "진화기가 0개 평가")
        else: ok.append("진화기 %s개" % m.group(1))
    U = C.DATA / "llm_usage.jsonl"
    days_llm = set()
    if U.exists():
        for l in U.read_text(encoding="utf-8").splitlines():
            if l.strip(): days_llm.add(json.loads(l)["ts"][:10].replace("-", ""))
    y1 = (now - dt.timedelta(days=1)).strftime("%Y%m%d")
    if today not in days_llm and y1 not in days_llm and len(days_llm) > 0:
        bad("⚠", "수집 일꾼이 이틀째 클로드를 한 번도 안 부름 — 유튜브 검색·자막이 막혔거나 새 영상 0")
    try:
        import harvest
        rep = harvest.usage_report()[0]
        ok.append(rep)
        mm = re.search(r"한 달 예상 약 \$([\d.]+) \(한도 \$([\d.]+)\)", rep)
        if mm and float(mm.group(1)) > float(mm.group(2)):
            bad("⚠", "크레딧 한 달 예상 $%s 가 한도 $%s 를 넘음" % (mm.group(1), mm.group(2)))
    except Exception as ex:
        bad("⚠", "크레딧 기록 못 읽음: %s" % str(ex)[:100])
    try:
        import lab
        L = lab.load()
        err = [x["id"] for x in L if x.get("status") == "error"]
        old = [x["id"] for x in L if x.get("status") == "queued" and x.get("created", "9")[:10].replace("-", "") < y1]
        if err: bad("⚠", "깔때기 판정 오류 %d개: %s" % (len(err), ", ".join(err[:5])))
        if old: bad("⚠", "깔때기에 하루 넘게 묵은 명세 %d개(판정 안 됨)" % len(old))
        ok.append("명세 %d개(그림자 %d)" % (len(L), sum(x.get("status") in ("shadow", "propose", "review", "adopted") for x in L)))
    except Exception as ex:
        bad("🚨", "명세 등록부를 못 읽음: %s" % str(ex)[:150])
    gp = C.DATA / "gp_pop.json"
    if not gp.exists() or time.time() - gp.stat().st_mtime > 27 * 3600: bad("⚠", "진화기 개체군 파일이 하루 넘게 안 바뀜")

    # ── C 오늘 아침(거래일) ────────────────────────────────────────
    if trading and now.hour >= 9 and today >= REC_START:
        j = C.jload(C.DATA / "transfer" / ("%s.json" % today))
        if not j: bad("🚨", "오늘 전이표 없음(transfer/%s.json)" % today)
        else:
            npred = sum(1 for v in j["pred"].values() if v[3] is not None)
            if npred < 800: bad("⚠", "전이표 예상 갭 종목 %d개(800↑ 정상)" % npred)
            if j.get("inst", {}).get("EWY") is None: bad("⚠", "전이표에 EWY 밤사이 값 없음")
            nd = str(j.get("night"))
            if nd >= today or (dt.datetime.strptime(today, "%Y%m%d") - dt.datetime.strptime(nd, "%Y%m%d")).days > 4:
                bad("⚠", "전이표 '밤' 날짜 이상: %s(오늘 %s)" % (nd, today))
            else: ok.append("전이표 %d종목·밤 %s" % (npred, nd))
        _rec(bad, ok, today, "am", 4, "0855")
        fx = C.DATA / "auction" / ("KR_%s_nxt.parquet" % today)
        if today in _late_open(): ok.append("늦은 개장 — NXT 장전 녹화 확인 건너뜀")
        elif not fx.exists(): bad("🚨", "오늘 NXT 장전 체결가 녹화 없음")
        else:
            X = pd.read_parquet(fx)
            ntag, ntk = X.tag.nunique(), X[X.today].ticker.nunique()
            if ntag < 40: bad("⚠", "NXT 녹화 %d번(1분마다 ~55번 정상)" % ntag)
            if ntk < 200: bad("⚠", "NXT 장전에 오늘 체결 찍힌 종목 %d개(수백 개 정상)" % ntk)
            if ntag >= 40 and ntk >= 200: ok.append("NXT 녹화 %d번·%d종목" % (ntag, ntk))

    # ── D 전 거래일(마감 녹화·저녁) ─────────────────────────────────
    if prev and prev >= FAC_START:
        if prev >= REC_START: _rec(bad, ok, prev, "pm", 2, "1526")
        m1 = C.BASE / "data" / "m1" / "KR" / "day" / ("%s.parquet" % prev)
        if not m1.exists(): bad("🚨", "전 거래일 1분봉 매일 파일 없음(%s) — 공장 저녁·정답지가 못 돈다" % prev)
        try:
            import live
            A = pd.read_parquet(live.DAILY)
            n = int((A.date == prev).sum())
            if n < 2300: bad("🚨", "매일 일봉에 %s 종목 %d개(2,400↑ 정상) — 저녁 작업 확인" % (prev, n))
            else:
                on = A[A.date == prev].open.isna().mean() * 100
                if on > 10: bad("⚠", "%s 시가 빈칸 %.0f%%(첫 봉이 09:01 아닌 종목) — 1분봉 수집 확인" % (prev, on))
                ok.append("일봉 %s %d종목" % (prev, n))
                _quality(bad, ok, prev, A)
        except Exception as ex:
            bad("🚨", "매일 일봉 점검 실패: %s" % str(ex)[:150])
        icf = C.DATA / "answer" / "ic.csv"
        if not icf.exists() or (pd.read_csv(icf, dtype={"date": str}).date == prev).sum() < 15:
            bad("🚨", "정답지에 %s 기록 없음 — 저녁 작업 실패" % prev)
        else: ok.append("정답지 %s" % prev)

    # ── E 기대는 자료·청소 ─────────────────────────────────────────
    try:
        c = sqlite3.connect("file:" + str(C.BASE / "data" / "investor.db") + "?mode=ro", uri=True)
        fmax = c.execute("SELECT max(date) FROM flow11").fetchone()[0]
        if prev and fmax < prev and now.hour >= 9:
            bad("⚠", "투자자 수급(flow11) 마지막 %s < 전 거래일 %s — 외국인·개인 재료가 비어간다(20:30 연구 수집 확인)" % (fmax, prev))
        else: ok.append("수급 %s" % fmax)
    except Exception as ex:
        bad("⚠", "투자자 DB 못 읽음: %s" % str(ex)[:100])
    try:
        ud = pd.read_parquet(C.DATA / "us_daily.parquet", columns=["date"]).date.max()
        if (dt.datetime.strptime(today, "%Y%m%d") - dt.datetime.strptime(ud, "%Y%m%d")).days > 5:
            bad("⚠", "미장 일봉 마지막 %s — 전이표가 묵은 밤을 쓴다" % ud)
    except Exception as ex:
        bad("⚠", "미장 일봉 못 읽음: %s" % str(ex)[:100])
    for b in (C.BASE / "data" / "m1").glob(".busy_*"):
        age = (time.time() - b.stat().st_mtime) / 3600
        if age > 4:
            try: b.unlink()
            except Exception: pass
            bad("⚠", "%s 표시가 %.0f시간 남아 있어 지움(1분봉 과거 채우기가 그동안 멈춰 있었음)" % (b.name, age))
    # 출처별 수집 — 시도했는데 두 밤 연속 하나도 못 읽은 곳 · 속도 조절로 쉬는 사이트(2026-10-10)
    sf = C.DATA / "harvest_stats.jsonl"
    if sf.exists():
        import collections
        rows = [json.loads(l) for l in sf.read_text(encoding="utf-8").splitlines() if l.strip()]
        ds = sorted({r["date"] for r in rows})[-2:]
        by = collections.defaultdict(list)
        for r in rows:
            if r["date"] in ds: by[r["src"]].append(r)
        for src, rs_ in by.items():
            # 11-10: 받기는 됐는데 글이 짧은 것(short — 뽐뿌는 공시 봇 글이 대부분)은 막힌 게 아니다 → 짧은 글 뺀 시도가 있을 때만
            if len({r["date"] for r in rs_}) == 2 and all(r["tried"] - r.get("short", 0) > 0 and r["ok"] == 0 for r in rs_):
                bad("⚠", "수집처 '%s' 두 밤 연속 본문 0건(시도 %d) — 막혔거나 화면 구조가 바뀜" % (src, sum(r["tried"] for r in rs_)))
    try:
        import pace
        for h, p in pace.summary().items():
            if p["paused"]: bad("⚠", "수집처 %s 막힌 낌새로 12시간 쉬는 중(간격 %.0f초) — 자동으로 느리게 다시 시도" % (h, p["gap"]))
    except Exception: pass
    rs = C.env().get("REDDIT_SESSION")                                   # 레딧 로그인 쿠키 만료 2주 전 미리 알림(2026-10-10 · 쿠키는 6개월짜리)
    if rs:
        try:
            import base64
            p = rs.split(".")[1]; exp = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))["exp"]
            left = (exp - time.time()) / 86400
            if left < 14: bad("⚠", "레딧 로그인 쿠키가 %.0f일 뒤 만료 — 크롬에서 reddit_session 값을 .env.reddit 에 새로 넣기" % left)
            else: ok.append("레딧 쿠키 %.0f일 남음" % left)
        except Exception: pass
    free = shutil.disk_usage(str(C.BASE)).free / 1e9
    if free < 20: bad("⚠", "G: 남은 공간 %.0fGB" % free)
    lg = C.LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:] if C.LOG.exists() else []
    # 11-18 사용자(텔레그램 'arxiv 시간 초과' 경보): 해외 출처 한 곳이 하룻밤 응답 안 한 건 문제가 아니다(다른 출처는 그대로 읽고, 그 출처는 다음 밤에 다시)
    #   — 같은 출처가 최근 5일 중 3일↑ 실패할 때만 알린다(막혔거나 주소가 바뀐 것).
    ov = {}
    d5 = (C.now() - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    for l in lg:
        if "해외 수집 실패" in l and l[:10] >= d5:
            w = l.split("해외 수집 실패", 1)[1].split()
            ov.setdefault(w[0] if w else "?", set()).add(l[:10])
    for s_, ds in sorted(ov.items()):
        if len(ds) >= 3: bad("⚠", "해외 수집 %s 최근 5일 중 %d일 실패 — 출처가 막혔거나 주소가 바뀜" % (s_, len(ds)))
    if any(len(ds) < 3 for ds in ov.values()): ok.append("해외 수집 한때 실패(%s) — 다음 밤에 다시 읽음" % ", ".join(s_ for s_, ds in sorted(ov.items()) if len(ds) < 3))
    # 11-30 점검 의사: 어제 점검에서 이미 알린 실패 줄을 오늘 또 세던 헛경보 — 마지막 점검 줄 뒤만 본다
    last_chk = max((i for i, l in enumerate(lg) if "점검: 문제" in l), default=-1)
    fails = [l for l in lg[last_chk + 1:] if l[:10].replace("-", "") in (today, y1) and "실패" in l and "자막 실패" not in l and "검색 실패" not in l and "실패" in re.sub(r"실패 0(?!\d)", "", l) and "해외 수집 실패" not in l and "판독관이 막음" not in l]   # 11-15 "(실패 0)" 은 성공 기록 · 11-24 "중 실패 0 ·"(장중 추정 수급)도 성공 기록
    fails = [l for l in fails if not _kis_few(l)]
    if fails: bad("⚠", "공장 로그 실패 %d줄 — 첫 줄: %s" % (len(fails), fails[0][20:160]))
    return today, trading, prev, P, ok


def _rec(bad, ok, day, part, min_tags, last_tag):
    f = C.DATA / "auction" / ("KR_%s_%s.parquet" % (day, part))
    nm = "장전" if part == "am" else "마감"
    if not f.exists():
        bad("🚨", "%s %s 호가 녹화 없음" % (day, nm)); return
    X = pd.read_parquet(f, columns=["tag", "ticker"])
    per = X.drop_duplicates().groupby("tag").ticker.nunique()
    if len(per) < min_tags: bad("⚠", "%s %s 호가 녹화 %d번(%d번↑ 정상)" % (day, nm, len(per), min_tags))
    # 2026-10-13: 장전 08:50 전 회차는 NXT 장전 호가만 보인다(토스) → NXT 거래 종목(약 480)만 잡히는 게 정상, 08:50 뒤(KRX 단일가) 회차는 1,000 안팎
    early = per[per.index < "085000"] if part == "am" else per.iloc[:0]
    full = per[per.index >= "085000"] if part == "am" else per
    if len(early) and early.min() < 400: bad("⚠", "%s %s 08:50 전 호가 한 번에 %d종목뿐(NXT 종목 약 480 정상)" % (day, nm, early.min()))
    if len(full) and full.min() < 800: bad("⚠", "%s %s 호가 한 번에 %d종목뿐(1,000 안팎 정상)" % (day, nm, full.min()))
    if not len(full): bad("⚠", "%s %s 08:50 뒤(KRX 단일가) 호가 녹화 없음" % (day, nm))
    if per.index.max() < last_tag: bad("⚠", "%s %s 마지막 녹화 %s(%s 이후여야)" % (day, nm, per.index.max(), last_tag))
    if len(per) >= min_tags and len(full) and full.min() >= 800 and (not len(early) or early.min() >= 400):
        ok.append("%s 녹화 %d번·%d종목%s" % (nm, len(per), full.min(), ("(08:50 전 NXT %d)" % early.min()) if len(early) else ""))


def _quality(bad, ok, day, A):
    """숫자가 말이 되나 — 전 거래일 재료를 다시 만들어 본다."""
    import live
    U = live.frame(days=[day], A=A)
    n = len(U)
    if not 800 <= n <= 1200: bad("⚠", "%s 유니버스 %d종목(약 1,000 정상)" % (day, n))
    nan = lambda k: U[k].isna().mean() * 100 if k in U.columns else 100
    lim = {"gap": 3, "vm": 10, "r20": 15, "fr": 30}
    if (C.DATA / "transfer" / ("%s.json" % day)).exists(): lim["tr_pred"] = 35
    for k, v in lim.items():
        if nan(k) > v: bad("⚠", "%s 재료 %s 빈칸 %.0f%%(%d%% 이하 정상)" % (day, k, nan(k), v))
    if day in _late_open():                   # 2026-11-20 점검 의사: 늦은 개장 날 장전 녹화는 동시호가가 아니라 live.py 가 일부러 빈칸으로 둔다
        ok.append("%s 늦은 개장 — 장전 예상 갭 확인 건너뜀" % day)
    elif (C.DATA / "auction" / ("KR_%s_am.parquet" % day)).exists():
        if nan("a_eq") > 20: bad("⚠", "%s 장전 예상 갭(a_eq) 빈칸 %.0f%% — 녹화·계산 확인" % (day, nan("a_eq")))
        e = U.a_err.abs().median()
        if e == e:
            if e > 1.0: bad("⚠", "%s 장전 예상 갭 오차 중앙 %.2f%%p(평소 0.5 안팎, 시장 갭 %+.1f%% — 크게 출렁인 날은 커짐)" % (day, e, U.gap.median()))
            else: ok.append("장전 예상 갭 오차 중앙 %.2f%%p" % e)
    Z = U[["tr_pred", "gap"]].dropna()
    if len(Z) > 300:
        cr = float(np.corrcoef(Z.tr_pred, Z.gap)[0, 1])
        hist = HD / "tr_corr.csv"
        H = pd.read_csv(hist, dtype={"date": str}) if hist.exists() else pd.DataFrame(columns=["date", "corr"])
        H = pd.concat([H[H.date != day], pd.DataFrame([[day, cr]], columns=["date", "corr"])]).tail(60)
        H.to_csv(hist, index=False)
        r10 = H["corr"].tail(10).mean()
        if len(H) >= 10 and r10 < 0.1: bad("⚠", "전이표 예상 갭과 실제 갭 상관이 최근 10일 평균 %.2f — 짝이 낡았거나 밤 날짜 어긋남" % r10)
        else: ok.append("전이표 상관 %.2f" % cr)


def run():
    today, trading, prev, P, ok = check()
    fixed = []
    try:                                      # 2026-11-12 ⑩ 알려진 처방 먼저(heal.py) — 바로 풀리는 건 다시 점검해서 남은 것만 알린다
        import heal
        fixed, again = heal.heal(P)
        if again: today, trading, prev, P, ok = check()
        later = {s for s, r in fixed if not r.startswith("🔧 실패")}
        P = [(lv, s + (" → " + next(r for s2, r in fixed if s2 == s) if s in later else "")) for lv, s in P]
    except Exception as ex:
        C.log("고치기 실패:", repr(ex)[:300])
    lines = ["# 공장 점검 %s (%s · 전 거래일 %s)" % (today, "거래일" if trading else "휴장", prev), ""]
    lines += ["## 문제 %d개" % len(P), ""] + ["- %s %s" % p for p in P] + ["", "## 스스로 고친 것", ""] + ["- %s — %s" % f for f in fixed]
    lines += ["", "## 정상 확인", ""] + ["- " + s for s in ok]
    (HD / ("%s.md" % today)).write_text("\n".join(lines) + "\n", encoding="utf-8")
    H = pd.read_csv(HCSV, dtype={"date": str}) if HCSV.exists() else pd.DataFrame(columns=["date", "n", "crit", "first"])
    H = pd.concat([H[H.date != today], pd.DataFrame([dict(date=today, n=len(P), crit=sum(p[0] == "🚨" for p in P), first=P[0][1][:80] if P else "", fix=len(fixed))])], ignore_index=True)
    H.to_csv(HCSV, index=False, encoding="utf-8-sig")
    if P:
        C.tg("🩺 <b>공장 점검 %s/%s — 문제 %d개</b>\n" % (today[4:6], today[6:], len(P)) + "\n".join("%s %s" % p for p in P[:12]))
    elif C.now().weekday() == 0:
        w = H.tail(7)
        nf = int(pd.to_numeric(w.get("fix"), errors="coerce").fillna(0).sum()) if "fix" in w else 0
        C.tg("🩺 공장 점검 주간: 지난 %d번 중 문제 없음 %d번%s" % (len(w), int((w.n.astype(int) == 0).sum()), (" · 스스로 고침 %d번" % nf) if nf else ""))
    C.log("점검: 문제 %d · 정상 %d" % (len(P), len(ok)))
    return P, ok


def deadman():
    """밤 작업이 부른다 — 어제 점검 기록이 없으면 알린다(점검기 자체가 죽은 경우)."""
    y = (C.now() - dt.timedelta(days=1)).strftime("%Y%m%d")
    if HCSV.exists() and not (HD / ("%s.md" % y)).exists():
        C.tg("🩺 ⚠ 공장 점검기가 어제(%s/%s) 안 돌았음 — 예약 작업 \\BamhobakFactory\\Check 확인" % (y[4:6], y[6:]))
