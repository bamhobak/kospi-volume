# -*- coding: utf-8 -*-
"""토스 자동매매 — 규칙 신호대로 **실제로 사고 판다** (2026-10-03 사용자: "바로 자동", "완전 자동을 직접 허용").

사용자 결정(2026-10-03): 시드 국장 5천만·미장 5천만(원화 기준, 미장은 달러로 직접 환전해 둔다) · 한 건에 국장 150만·미장 100만
  · 하루 최대 국장 5건·미장 5건. 시드가 차거나 토스 매수가능 금액이 모자라면 우선순위 낮은 것부터 못 사고 알린다.
무엇을 사나: 사이트 '매수 대기'와 같은 목록 — notify_new.py 가 매 수집 뒤 Supabase '__filters__' 에 저장하는
  규칙별 신호(그 규칙으로 아직 안 산 종목). 순서는 사이트 우선순위(하루당 기대수익 = stats.avg ÷ hold).
무엇을 파나: **자동매매가 산 포지션(auto=true)만**. 손으로 기록한 것·토스 계좌의 다른 보유분(스페이스X 등)은 절대 안 건드린다.
  보유일은 사이트·매도일 알림과 같은 셈법(매수일 = 1일째, 거래일로 센다) — 보유일 ≥ 규칙 hold 인 날 **종가**에 판다.

예약작업(이 PC — 토스 허용 IP 가 이 PC 다):
  plan kr  08:35  → 08:51 장전 시가 단일가에 시장가(OPG) · 09:01 체결 확인 · 사이트 보유 목록에 기록
  plan us  21:50·22:50 → 개장 70분 전 안이면 개장+1분까지 기다렸다 시장가(정수 주) · 체결 확인 · 기록
  sell kr  15:15  → 15:21 종가 단일가에 시장가 매도 · 15:32 체결 확인 · 사이트에 매도 기록
  sell us  04:15·05:15 → 마감 50~12분 전이면 LOC(종가 지정가, 낮은 지정가 = 사실상 종가) · 마감 뒤 체결 확인 · 기록
  check            → 토큰·계좌·매수가능·장 시간·신호만 본다(주문 없음)
멈추기: .env 에 AUTOTRADE_MODE=off (live 일 때만 주문) · 또는 data/autotrade/STOP 파일을 만든다.
시험: --dry → 주문·사이트 쓰기·텔레그램 대신 기록만(체결은 현재가로 가정) · --wait0 → 기다리지 않는다 · AUTOTRADE_PIN 으로 다른 PIN.

⚠ 토큰은 키당 1개만 산다 — collect_toss.py 와 같은 캐시(toss.token)를 쓴다. 따로 받으면 서로를 끊는다.
⚠ 허용 IP 밖이면 403 — 지금 공인 IP 를 텔레그램으로 알린다.
⚠ 예약작업(pythonw)은 sys.stdout 이 None — print 대신 log().
⚠ 미장 소수점 주문은 정규장 마감 1시간 전까지만 팔 수 있어 종가 매도(LOC)가 안 된다 → **정수 주로만 산다**.
⚠ 사이트는 보유 목록을 통째로 덮어쓴다(updated 가 늦은 쪽이 이김). 열린 탭이 옛 목록을 올리면 자동 기록이 지워질 수 있어
   매 실행 처음에 원장(ledger.json)과 맞춰 **빠진 자동 포지션을 되살린다**.
"""
import datetime as dt, gzip, http.client, json, math, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

BASE = Path(__file__).parent
sys.path.insert(0, str(BASE))
OUT = BASE / "data" / "autotrade"; OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "run.log"; LEDGER = OUT / "ledger.json"
if sys.stdout is not None:
    try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass

PER = {"KR": 1_500_000, "US": 1_000_000}      # 규칙 하나당(원) — 2026-10-03 사용자: 국장 150만·미장 100만
SEED = {"KR": 50_000_000, "US": 0}            # 2026-11-15 사용자 "미장 시드는 일단 5천만 빼줘, 나중에 다시 정하자" → 0 = 미장 실금액 새 매수 쉼(1주 테스트 SWING_QTY 동안은 계속 · 들고 있는 건 규칙대로 판다) · 시장별 시드(원) — 자동매매가 들고 있는 매수금(미장은 그때 환율) + 오늘 살 것 ≤ 시드
# 하루 최대 매수 건수는 없앴다(2026-11-02 사용자 "하루상한 없애줘" — 11-02 미장 [저PBR 낙폭] 9건 중 티커 알파벳 순 4건이 잘림). 시드·매수가능이 막는다.
# 2026-10-15 사용자 "스윙도 일단 1주씩": 테스트 동안 신호마다 1주만(PER 금액 무시). 돈 제대로 넣을 때 None 으로 되돌린다.
SWING_QTY = 1
# 2026-10-18 [지수 덮개] IX1(사용자 '둘 다 적용' · research H0360): 코스피200 종가가 60일선 +3% 위로 마감 → 다음날 시가에 KODEX 200 매수,
#   60일선 -3% 아래로 마감 → 다음날 시가에 매도(띠 안에서는 그대로). 금액 = 시드에서 자동 보유를 뺀 남은 돈의 50%(10-18 사용자, 처음 30%) · 테스트 동안은 SWING_QTY 주.
#   계좌(2005~): 연 +15.4% → +18.2% · 낙폭 -12.4% → -14.3% · 수익 난 해 21/22 그대로. 스윙 매도(보유일)는 이 포지션을 건드리지 않는다(overlay=True).
OVL_ID, OVL_SYM, OVL_NAME, OVL_MA, OVL_BAND, OVL_W = "IX1", "069500", "KODEX 200", 60, 3.0, 0.50   # 10-18 사용자: 30% → 50%
# 2026-11-07 사용자 '후보 2 해줘'(research/timing_daily_1107.py · timing_cand_1107.py, 2016~ 일봉 학습·검증 둘 다 같은 쪽):
#   [외인 매집](P7) 매수일 종가에 산다 +0.68%p(8/11해) · 매도일 시가에 판다 +0.60%p(8/11해) · [저PBR 낙폭](D2) 매도일 시가에 판다 +0.66%p(7/10해)
#   종가 매수 = 15:15 'sell kr' 실행이 'buyclose kr' 를 따로 띄워 15:21 종가 단일가 시장가 · 시가 매도 = 08:35 'plan kr' 실행이 'sellopen kr' 을 띄워 08:51 OPG 시장가.
#   시가에 못 판 몫은 그날 15:21 원래 매도(종가)가 받는다. 가상 보유(paper)는 원래대로 종가로 기록.
BUY_CLOSE = {"P7"}
SELL_OPEN = {"P7", "D2"}
KST = dt.timezone(dt.timedelta(hours=9))
DRY = "--dry" in sys.argv
WAIT0 = "--wait0" in sys.argv
FINAL = ("FILLED", "CANCELED", "REJECTED", "CANCEL_REJECTED", "REPLACE_REJECTED", "REPLACED")
DONE = ("FILLED", "CANCELED", "REJECTED")           # 2026-11-01: 주문이 정말 끝난 상태 — CANCEL_REJECTED 는 취소가 거절됐을 뿐 주문은 살아 있다
SYNC_FROM = os.environ.get("AUTOTRADE_SYNC_FROM") or "20261102"                              # 주문 확정(reconcile)은 이 날 주문부터 — 그 전 원장은 10-31 토스 잔고 대조로 맞음을 확인(165종목 어긋남 0)
HIGH_VALUE = 100_000_000                            # 주문 1건 1억 이상이면 토스가 confirmHighValueOrder 를 요구한다
_idn = [0]


def new_id():
    """포지션 id — 같은 ms 에 여러 개 만들어도 겹치지 않게."""
    _idn[0] += 1
    return int(time.time() * 1000) + _idn[0]


def log(*a):
    s = time.strftime("%Y-%m-%d %H:%M:%S ") + ("[DRY] " if DRY else "") + " ".join(str(x) for x in a)
    try:
        with open(LOG, "a", encoding="utf-8") as f: f.write(s + "\n")
    except Exception: pass
    if sys.stdout is not None:
        try: print(s, flush=True)
        except Exception: pass


def env():
    e = {}
    f = BASE / ".env"
    if f.exists():
        for ln in f.read_text(encoding="utf-8").splitlines():
            if "=" in ln and not ln.strip().startswith("#"):
                k, v = ln.split("=", 1); e[k.strip()] = v.strip()
    e.update({k: v for k, v in os.environ.items() if k.startswith(("TOSS_", "TELEGRAM_", "AUTOTRADE_"))})
    return e


E = env()
MODE = E.get("AUTOTRADE_MODE", "notify")


def telegram(text):
    if DRY:
        log("텔레그램(보내지 않음):\n" + text); return
    tg_send(E.get("TELEGRAM_BOT_TOKEN"), E.get("TELEGRAM_CHAT_ID"), text)


TG_PEND = BASE / "data" / "autotrade" / "tg_pending.jsonl"
TG_MAINT = BASE / "data" / "autotrade" / "tg_maint.json"


def _maint_quiet(text, n=None):
    """토스 서버 점검 실패 알림 — 주말(토 07:00~월 07:00)엔 하루 한 번만 보낸다. → 보낼 글(None 이면 안 보냄).
    2026-11-29(일) 02~09시 토스 점검: 달력 조회가 'maintenance' 로 막혀 예약 작업 13개가 저마다 실패 알림을 보냈다(사용자 "허락해").
    평일은 그대로 다 보낸다 — 장 시간에 걸린 점검은 놓친 매매가 있을 수 있다. 여기서 뭐가 틀어지면 원래 글을 그대로 보낸다."""
    try:
        n = n or now()
        wd = n.weekday()
        if not (wd == 6 or (wd == 5 and n.hour >= 7) or (wd == 0 and n.hour < 7)): return text
        hit = bool(re.search(r'"code"\s*:\s*"maintenance"', text)) or "점검 중입니다" in text
        with FileLock(str(TG_MAINT) + ".lock", wait=5):
            try: st = json.loads(TG_MAINT.read_text(encoding="utf-8"))
            except Exception: st = {}
            # '반복 실패 /api/…' 는 점검이란 말이 없다 — 2시간 안에 점검 응답을 본 적이 있으면 같은 일로 본다
            if not hit and not ("반복 실패 /api/" in text and time.time() - (st.get("last") or 0) < 7200): return text
            day = n.strftime("%Y%m%d"); first = st.get("day") != day
            st = {"day": day, "last": time.time() if hit else st.get("last"), "n": 1 if first else (st.get("n") or 0) + 1}
            TG_MAINT.parent.mkdir(parents=True, exist_ok=True)
            TG_MAINT.write_text(json.dumps(st), encoding="utf-8")
        if first: return "🛠 <b>토스 서버 점검 중</b> — 점검 실패 알림 오늘은 이것만\n" + text[:120]
        log("텔레그램 안 보냄(토스 점검 · 오늘 %d번째):" % st["n"], text.replace("\n", " | ")[:160]); return None
    except Exception:
        return text
_TGC = []


def _tg_ctx():
    """텔레그램 TLS 검증 — certifi 묶음 우선. 2026-10-26 서버 첫 실전날: 윈도우 루트 목록에 GoDaddy 루트가 아직 없어서
    (윈도우는 처음 쓸 때 받아 오지만 파이썬은 안 받아 옴) 'self-signed certificate in chain' 으로 아침 알림이 전부 막혔다."""
    if not _TGC:
        try:
            import ssl, certifi
            _TGC.append(ssl.create_default_context(cafile=certifi.where()))
        except Exception:
            _TGC.append(None)
    return _TGC[0]


def tg_send(tok, chat, text):
    """텔레그램 — 몇 번 다시 하고, 그래도 안 되면 파일에 쌓아 두었다가 다음 알림 때 같이 보낸다(10-06 매도 실패 알림도 같이 사라졌다)."""
    if not (tok and chat):
        log("텔레그램 미설정:", text.replace("\n", " | ")); return
    text = _maint_quiet(text)                           # 주말 토스 점검 실패는 하루 한 번만(11-29)
    if text is None: return
    msgs = []
    try:
        with FileLock(str(TG_PEND) + ".lock", wait=5):      # 꺼내면서 지운다 — 작업 두 개가 겹치면 서로의 대기열을 덮어썼다
            if TG_PEND.exists():
                msgs = [json.loads(l) for l in TG_PEND.read_text(encoding="utf-8").splitlines() if l.strip()]
                TG_PEND.unlink()
    except Exception: msgs = []
    msgs.append(text)
    left, dead = [], False
    for m in msgs:
        if dead:                                       # 앞 알림이 못 나갔다 — 쌓인 걸 하나씩 기다리다 09:00 매수 시각을 넘긴 적이 있다(장애 훈련)
            left.append(m); continue
        ok, html = False, True
        for i in range(3):
            try:
                d = {"chat_id": chat, "text": m, "disable_web_page_preview": True}
                if html: d["parse_mode"] = "HTML"
                else: d["text"] = re.sub(r"</?(b|i|u|s|code|pre)>", "", m)          # 서식 없이 — 굵은 글씨 꼬리표만 떼고 나머지 글자는 그대로
                rq = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=json.dumps(d).encode(), headers={"Content-Type": "application/json"})
                urllib.request.urlopen(rq, timeout=10, context=_tg_ctx()).read(); ok = True; break
            except urllib.error.HTTPError as ex:
                # 2026-10-27: 실패 알림에 '<HTTPError 403: ...>' 같은 글자가 들어가 HTML 서식이 깨져 400 으로 거절 → 04:15 미장 매도 실패 알림이 사라졌다.
                #   400 이면 서식 없이 한 번 더 보낸다. 그래도 거절이면 형식 문제라 다시 해도 같다 — 쌓지 않는다.
                if ex.code == 400 and html:
                    log("텔레그램 서식 거절(400) — 서식 없이 다시"); html = False; continue
                if ex.code == 429 or ex.code >= 500:           # 잠깐 막힌 것 — 버리지 않고 다시, 끝내 안 되면 쌓아 둔다
                    log("텔레그램 %d — 다시" % ex.code); time.sleep(2 * (i + 1)); continue
                log("텔레그램 거절:", ex.code); ok = True; break
            except Exception as ex:
                log("텔레그램 실패(%d):" % (i + 1), repr(ex)[:120]); time.sleep(2 * (i + 1))
        if not ok: left.append(m); dead = True
    try:
        if left:
            TG_PEND.parent.mkdir(parents=True, exist_ok=True)
            with FileLock(str(TG_PEND) + ".lock", wait=5):
                with open(TG_PEND, "a", encoding="utf-8") as fh:
                    fh.write("".join(json.dumps(m, ensure_ascii=False) + "\n" for m in left))
    except Exception: pass


def now():
    return dt.datetime.now(KST)


def sleep_until(t, why=""):
    s = (t - now()).total_seconds()
    if s > 0:
        log("%s까지 기다림(%s) %.0f초" % (t.strftime("%H:%M:%S"), why, s))
        if not WAIT0:
            time.sleep(s)


def won(v):
    v = round(v / 1e4)
    return (f"{v // 10000}억" + (f" {v % 10000:,}만" if v % 10000 else "")) if v >= 10000 else f"{v:,}만"


# ── 토스 ───────────────────────────────────────────────────────────────
import toss


GZ = bytes([0x1F, 0x8B])


class TossErr(Exception):
    def __init__(self, msg, code=None, status=None):
        super().__init__(msg); self.code = code; self.status = status


_acct = {}


def _blocked(path, code=None):
    """토스 403 — 허용 IP 밖. 지금 공인 IP 를 같이 알려 준다(서버 공유기·회선이 바뀌면 생긴다)."""
    ip = "?"
    try: ip = urllib.request.urlopen("https://ifconfig.me/ip", timeout=10).read().decode().strip()
    except Exception: pass
    return TossErr("토스 403 차단 %s — 허용 IP 밖일 수 있다(지금 공인 IP %s). 토스 웹 설정 > Open API > 허용 IP 관리에 추가" % (path, ip), code or "forbidden", 403)


NET_WAIT = 300      # 네트워크가 끊겨도 이만큼(초)은 다시 해 본다 — 종가 단일가(15:20~30) 안에 붙어야 한다


def call(method, path, acct=False, body=None, **q):
    """2026-10-06: 15:21 데이 종가 매도가 DNS 실패(getaddrinfo) 한 번에 통째로 죽었다 → 3주가 안 팔렸다.
    이제 네트워크 오류(DNS·연결 끊김·시간 초과)는 NET_WAIT 동안 5→30초 간격으로 다시 한다.
    clientOrderId 가 10분 멱등키라 주문을 다시 보내도 두 번 체결되지 않는다."""
    t0 = time.time(); k = 0; n401 = 0
    limit = 120 if method == "POST" else NET_WAIT      # 주문은 같은 번호가 10분만 멱등이라 길게 다시 하면 두 번 체결된다(장애 훈련) — 그 뒤는 submit 이 목록으로 확정
    while True:
        try:
            return _call(method, path, acct, body, **q)
        except TossErr:
            raise
        except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as ex:
            # 2026-10-27: 서버 공유기 교체로 공인 IP 가 바뀌자 토큰 발급·계좌번호 조회(_call 의 try 밖)가 403 → 여기서 '네트워크 오류'로
            #   5분 넘게 다시 했다(04:15 미장 매도). 403 은 다시 해도 같다 — 바로 '허용 IP 밖' 으로 끝낸다.
            if isinstance(ex, urllib.error.HTTPError) and ex.code == 403:
                raise _blocked(path)
            if isinstance(ex, urllib.error.HTTPError) and ex.code == 401:      # 토큰·계좌 조회의 401 — 네트워크 오류로 몇 분씩 돌지 말고 토큰만 새로
                n401 += 1
                if n401 >= 3: raise TossErr("토스 401 계속 %s" % path, "unauthorized", 401)
                _renew_token(n401 >= 2); continue
            k += 1
            if time.time() - t0 > limit:
                raise TossErr("네트워크 %d번 실패(%.0f초) %s: %s" % (k, time.time() - t0, path, repr(ex)[:120]), "network")
            w = min(30, 5 * k); log("네트워크 오류 — %d초 뒤 다시(%d번째):" % (w, k), path, repr(ex)[:120])
            time.sleep(w)


_TH = []


def _renew_token(drop_file):
    """401 — 먼저 파일을 다시 읽고(다른 프로세스가 새로 받았을 수 있다), 그래도 안 되면 파일을 지워 새로 받는다."""
    toss._TOK.update(v=None, exp=0)
    if drop_file:
        try: (BASE / "data" / ".toss_token.json").unlink()
        except Exception: pass


def _pace():
    """2026-10-26 사용자 "후보 많아질 걸 미리 대비" — 주문·조회 호출도 collect_m1 시세 호출과 **같은 자물쇠**로 초당 ~14회(토스 한도 20/초) 안에.
    전엔 주문 쪽엔 속도 조절이 없어 데이 09:00 시가 확인(8갈래 동시)에서 HTTP 429 가 4건 났다. 한 프로세스 안에서만 맞춘다."""
    if not _TH:
        try:
            import collect_m1 as _M
            _TH.append(_M._throttle)
        except Exception:
            _TH.append(None)
    if _TH[0]: _TH[0]()


def _call(method, path, acct=False, body=None, **q):
    u = toss.B + path + ("?" + urllib.parse.urlencode(q) if q else "")
    for att in range(6):
        _pace()
        h = {"Authorization": "Bearer " + toss.token(), "Accept": "application/json"}
        if acct: h["X-Tossinvest-Account"] = ACCT()
        data = None
        if body is not None:
            data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, data=data, headers=h, method=method), timeout=30)
            b = r.read()
            if b.startswith(GZ):
                b = gzip.decompress(b)
            try:
                d = json.loads(b.decode() or "{}")
            except ValueError:                           # 응답이 깨졌다 — 주문이면 들어갔는지 모른다(submit 이 확정한다)
                raise TossErr("응답 깨짐 %s" % path, "bad-response", 0)
            return d.get("result", d)
        except urllib.error.HTTPError as ex:
            raw = ex.read()
            if raw.startswith(GZ):              # 토스 오류 본문이 gzip 으로 올 때가 있다(10-06 데이 매수 422 원인을 못 읽음)
                try: raw = gzip.decompress(raw)
                except Exception: pass
            raw = raw.decode(errors="replace")[:500]
            try: code = json.loads(raw).get("error", {}).get("code")
            except Exception: code = None
            if ex.code == 401 and att < 2:               # 다른 프로세스가 새 토큰을 받아 이 토큰이 죽은 경우
                _renew_token(att == 1); continue
            if ex.code == 401:
                raise TossErr("토스 401 계속 %s" % path, "unauthorized", 401)
            if ex.code >= 500 and method == "GET" and att < 4:   # 조회는 다시 해도 안전하다 — 503 한 번에 그날 매수가 통째로 사라지지 않게
                time.sleep(min(5.0, 2.0 ** att)); continue
            if ex.code == 429 and att < 5:                 # 10-26: 2번 → 5번 · 0.5→1→2→4→5초(토스가 Retry-After 를 주면 그 값)
                try: w = float(ex.headers.get("Retry-After"))
                except Exception: w = min(5.0, 0.5 * 2 ** att)
                time.sleep(w); continue
            if ex.code == 403:
                raise _blocked(path, code)
            raise TossErr("HTTP %d %s %s" % (ex.code, path, raw), code, ex.code)
    raise TossErr("재시도 뒤에도 실패 %s" % path)


def tget(path, acct=False, **q):
    return call("GET", path, acct, None, **q)


def ACCT():
    if "v" not in _acct:
        h = {"Authorization": "Bearer " + toss.token(), "Accept": "application/json"}
        d = json.loads(urllib.request.urlopen(urllib.request.Request(toss.B + "/api/v1/accounts", headers=h), timeout=20).read().decode())
        L = [a for a in d.get("result", []) if a.get("accountType") == "BROKERAGE"] or d.get("result", [])
        if not L: raise TossErr("계좌가 없다")
        _acct["v"] = str(L[0]["accountSeq"])
    return _acct["v"]


def prices(symbols):
    out = {}
    for i in range(0, len(symbols), 200):
        for x in tget("/api/v1/prices", symbols=",".join(symbols[i:i + 200])) or []:
            try: v = float(x["lastPrice"])
            except (KeyError, TypeError, ValueError): v = 0
            if v > 0: out[x["symbol"]] = v               # 값이 없거나 0 인 종목 하나가 그날 주문 전체를 죽이지 않게 — 그 종목만 '현재가 없음'
            else: log("현재가 없음:", x.get("symbol"))
    return out


def names(symbols):
    out = {}
    for i in range(0, len(symbols), 100):
        try:
            for x in tget("/api/v1/stocks", symbols=",".join(symbols[i:i + 100])) or []:
                out[x["symbol"]] = (x.get("name") or x["symbol"], x.get("status"), (x.get("koreanMarketDetail") or {}).get("krxTradingSuspended"))
        except TossErr as ex:
            log("종목 정보 실패:", ex)
    return out


def usdkrw():
    return float(tget("/api/v1/exchange-rate", baseCurrency="USD", quoteCurrency="KRW")["rate"])


def buying_power(cur):
    return float(tget("/api/v1/buying-power", acct=True, currency=cur)["cashBuyingPower"])


def sellable(sym):
    return float(tget("/api/v1/sellable-quantity", acct=True, symbol=sym)["sellableQuantity"])


_dry_px = {}


# ── 하한가 근처 매수 막기(국장 전체) ──
# 2026-12-08 사용자 "하한가 근처 안사는건 전체 규칙으로 넣어줘" — 12-07 [장후 낙폭]이 코오롱티슈진을 그날 하한가에 샀다가 다음 날 점하한가에 묶였다(563주 중 100주만 팔림).
#   국장 매수 주문은 어느 규칙이든(스윙·[갭하락]·[장전 되돌림]·[장후 낙폭]·시험 1주·앞으로 생길 규칙) submit·place 를 지난다:
#   주문 가격(지정가 · 시장가면 지금 가격)이 그날 기준가(전 거래일 KRX 종가) 대비 NOBUY_LIMIT 이하면 주문을 안 내고 TossErr(code '하한가 근처').
#   부르는 쪽은 다른 거부와 똑같이 "못 낸 것: 종목(주문 거부 하한가 근처)"로 알린다. 매도는 안 막는다. 미장은 가격제한폭이 없어 해당 없음.
#   기준가·가격을 모르면 막지 않는다(자료가 없다고 매매를 세우지 않는다) — 로그만. 권리락 날은 전 거래일 종가와 기준가가 달라 헛걸릴 수 있다(안 사는 쪽이라 둠).
#   [갭하락] NOBUY_GAP(예상 시가)·[장후 낙폭] LIVE_NOBUY(고를 때)는 그대로 — 여기는 그 뒤의 마지막 문.
NOBUY_LIMIT = -27.5
_kr_base, _lg_ok = {}, set()


def kr_sym(sym):
    return bool(re.fullmatch(r"[0-9][0-9A-Z]{5}", str(sym or "")))


def kr_base(today=None):
    """전 거래일 KRX 종가 {종목: 값}. 날짜마다 한 번 읽어 둔다. 못 읽으면 {}.
    ① 1분봉 매일 파일(data/m1/KR/day/날짜.parquet)의 거래 있는 마지막 봉(day_alert.krx_closes 와 같은 값) — 2,600종목쯤, 9로 시작하는 종목(코오롱티슈진 등)은 없다
    ② NXT 그림자의 15:36 KRX 종가 기록(data/nxt/close_날짜.json) — 1,360종목쯤, ① 에 없는 종목을 채운다
    둘 다 오늘보다 앞선 가장 최근 날짜 것만(10일 넘게 묵었으면 안 씀). 토스 일봉 종가는 NXT 장후 끝값이라 기준가가 아니다."""
    today = today or now().strftime("%Y%m%d")
    if today in _kr_base: return _kr_base[today]
    R, src = {}, []
    fresh = lambda stem: (dt.datetime.strptime(today, "%Y%m%d") - dt.datetime.strptime(stem, "%Y%m%d")).days <= 10
    try:
        fs = sorted(f for f in (BASE / "data" / "nxt").glob("close_2*.json") if f.stem[6:] < today)
        if fs and fresh(fs[-1].stem[6:]):
            R.update({t: float(c) for t, c in (json.loads(fs[-1].read_text(encoding="utf-8")).get("close") or {}).items() if c})
            src.append("NXT 종가 기록 %s %d" % (fs[-1].stem[6:], len(R)))
    except Exception as ex:
        log("기준가(NXT 종가 기록) 읽기 실패:", repr(ex)[:160])
    try:
        fs = sorted(f for f in (BASE / "data" / "m1" / "KR" / "day").glob("2*.parquet") if f.stem < today)
        if fs and fresh(fs[-1].stem):
            import pandas as pd
            D = pd.read_parquet(fs[-1], columns=["t", "ts", "c", "v"])
            D = D[D.v > 0].sort_values(["t", "ts"])
            M1 = {t: float(c) for t, c in D.groupby("t").c.last().items()}
            R.update(M1); src.append("1분봉 %s %d" % (fs[-1].stem, len(M1)))
    except Exception as ex:
        log("기준가(1분봉) 읽기 실패:", repr(ex)[:160])
    log("기준가 읽음:", " · ".join(src) or "없음 — 하한가 근처는 토스 일봉 어림으로만 확인", "· 합", len(R), "종목")
    _kr_base[today] = R
    return R


def kr_base_guess(sym, today=None):
    """기준가 표에 없는 종목 — 토스 일봉의 직전 거래일 종가로 어림(NXT 장후 끝값이라 KRX 종가와 평균 0.8% 다르다). 못 받으면 None."""
    today = today or now().strftime("%Y%m%d")
    c = tget("/api/v1/candles", symbol=sym, interval="1d", count=5).get("candles") or []
    c = sorted((x["timestamp"][:10].replace("-", ""), float(x["closePrice"])) for x in c if x.get("closePrice"))
    c = [v for d_, v in c if d_ < today]
    return c[-1] if c else None


def limit_guard(body, today=None):
    """국장 매수 주문이 하한가 근처면 TossErr(code '하한가 근처'). 그 밖엔 조용히 지나간다."""
    try:
        if body.get("side") != "BUY" or not kr_sym(body.get("symbol")): return
        sym = body["symbol"]
        base = kr_base(today).get(sym)
        if not base:                                            # 표에 없는 종목(드묾) — 매수 호가가 하나도 없으면(하한가에 묶인 모습) 막고, 아니면 토스 일봉 어림으로 본다
            ob = tget("/api/v1/orderbook", symbol=sym)
            if ob.get("asks") and not ob.get("bids"):
                log("하한가 근처라 매수 안 냄(기준가 모름 · 매수 호가 없음):", sym)
                raise TossErr("하한가 근처(매수 호가 없음) — 매수 안 냄", "하한가 근처", 400)
            base = kr_base_guess(sym, today)
        if not base: return
        if body.get("price"): px = float(body["price"])
        else:                                                   # 시장가 — 지금 가격으로 본다
            r = tget("/api/v1/prices", symbols=sym)
            r = r if isinstance(r, list) else (r.get("prices") or r.get("result") or [])
            px = float(next(x["lastPrice"] for x in r if x.get("symbol") == sym))
        pct = (px / base - 1) * 100
    except TossErr as ex:
        if ex.code == "하한가 근처": raise
        log("하한가 근처 확인 실패(막지 않음):", body.get("symbol"), repr(ex)[:120]); return
    except Exception as ex:
        log("하한가 근처 확인 실패(막지 않음):", body.get("symbol"), repr(ex)[:120]); return
    if pct <= NOBUY_LIMIT:
        log("하한가 근처라 매수 안 냄:", sym, "%.0f · 기준가 %.0f 대비 %+.1f%%" % (px, base, pct))
        raise TossErr("하한가 근처(기준가 대비 %+.1f%%) — 매수 안 냄" % pct, "하한가 근처", 400)


def place(body):
    """주문 → orderId. DRY 면 가짜 id."""
    if body.get("clientOrderId") not in _lg_ok: limit_guard(body)      # submit 을 안 거친 주문(시험 1주 등)도 여기서 걸린다
    if DRY:
        log("주문(보내지 않음):", json.dumps(body, ensure_ascii=False))
        return "DRY-" + body["clientOrderId"]
    r = call("POST", "/api/v1/orders", acct=True, body=body)
    try: return r["orderId"]
    except (KeyError, TypeError): raise TossErr("주문 응답에 orderId 없음", "bad-response", 0)


def high_value(body, amount_krw):
    """주문 1건이 1억 이상이면 토스가 확인 표시를 요구한다."""
    if amount_krw >= HIGH_VALUE: body["confirmHighValueOrder"] = True
    return body


DEFINITE = {"opposite-pending-order-exists"}   # 11-06: 같은 종목에 반대 방향 주문이 걸려 있어 거절 — 분명한 거부(전엔 409 라 '모름'으로 35초씩 다시 냈다)


def _unknown(ex):
    """주문 결과를 알 수 없는 오류인가 — 5xx·409·시간 초과·깨진 응답은 토스에 들어갔을 수 있다. 그 밖의 4xx 는 분명한 거부."""
    if ex.code in DEFINITE: return False
    return ex.status is None or ex.status == 0 or ex.status in (408, 409, 425) or (ex.status or 0) >= 500


def order_list(status, pages=6, since=None):
    """토스 주문 목록 — status=OPEN|CLOSED, 최신순 20건씩. ⚠ clientOrderId 칸이 없어 종목·방향·수량·시각으로 맞춘다.
    since(시각)를 주면 그 시각보다 옛 주문이 나올 때까지 넘긴다 — 못 닿으면 TossErr('list-cut').
    2026-11-01: 6쪽(120건)에서 잘린 '없음'을 '안 나간 주문'으로 맺어, 체결된 주문이 장부에서 빠질 수 있었다."""
    out, cur = [], None
    for _ in range(pages):
        q = {"status": status}
        if cur: q["cursor"] = cur
        r = tget("/api/v1/orders", acct=True, **q) or {}
        page = r.get("orders") or []
        out += page
        cur = r.get("nextCursor")
        if not r.get("hasNext") or not cur: return out
        if since is not None:
            try:
                if min(ts(z["orderedAt"]) for z in page) < since: return out
            except (KeyError, TypeError, ValueError):
                pass                                   # 시각을 못 읽은 쪽 — 다음 쪽으로 넘어가 본다
    if since is not None:
        raise TossErr("주문 목록이 %d쪽 안에 %s 까지 안 닿음" % (pages, since), "list-cut")
    return out


OID_KEY = 64


def okey(oid):
    """주문번호에서 그 주문을 가리키는 부분(앞 64자). 2026-11-26: 토스 주문번호 86자 중 뒤 22자는 주문 낼 때 받은 번호와
    주문 목록의 번호가 다르다(스윙·데이 54건 전부 앞 64자로 맞고 종목·방향·수량 일치, 통째로 같은 건 0건)."""
    return (oid or "")[:OID_KEY]


def used_oids(Lg):
    """이미 원장에 잡힌 주문번호(okey = 앞 64자) — 스윙·데이 원장을 함께 본다.
    2026-11-26: 통째로 모아 목록 번호와 견줘서 한 번도 안 맞았다(뒤 22자가 다름) → 앞 64자로 모은다.
    2026-11-01: 자기 원장만 보면 같은 종목·수량으로 같은 때 낸 다른 원장의 주문을 내 주문으로 잡았다.
    다른 원장을 못 읽어도 멈추지 않는다(자기 원장은 Lg 로 이미 봤다)."""
    used = {okey(o.get("oid")) for o in Lg["orders"] if o.get("oid")}
    for f in (LEDGER, BASE / "data" / "day" / "ledger.json"):
        try: used |= {okey(o.get("oid")) for o in json.loads(f.read_text(encoding="utf-8"))["orders"] if o.get("oid")}
        except FileNotFoundError: pass
        except (OSError, ValueError, KeyError, TypeError) as ex: log("다른 원장 못 읽음:", f.name, repr(ex)[:80])
    return used


def find_order(o, used=()):
    """결과를 모르는 주문을 토스 목록에서 찾는다 — 접수됐으면 그 주문, 없으면 None."""
    t0 = ts(o["at"])
    for st in ("OPEN", "CLOSED"):
        for z in order_list(st, pages=50, since=t0 - dt.timedelta(seconds=120)):
            if okey(z.get("orderId")) in used or z.get("symbol") != o.get("t") or z.get("side") != o.get("side"): continue
            try:
                if abs(float(z.get("quantity") or 0) - float(o.get("qty") or 0)) > 1e-9: continue
                at = ts(z["orderedAt"])
            except (KeyError, TypeError, ValueError):
                continue
            if t0 - dt.timedelta(seconds=120) <= at <= t0 + dt.timedelta(seconds=900):
                return z
    return None


def list_state(o):
    """끝난 주문 목록에서 같은 주문번호 줄을 찾는다 → 그 줄 또는 None.
    2026-11-26 스윙 셀로맥스사이언스(시가부터 상한가라 안 사짐): 09:01 취소가 받아들여져 목록은 09:03 CANCELED 인데
    주문 한 건 조회는 종일 PENDING·canceledAt 없음을 돌려줬다 → 원장이 '살아 있는 매수'로 남았다(다시 취소하면 422 cancel-restricted).
    주문번호는 okey(앞 64자) + 종목·방향으로 맞춘다."""
    key = okey(o.get("oid"))
    if len(key) < OID_KEY: return None
    try: t0 = ts(o["at"])
    except (KeyError, TypeError, ValueError): return None
    try:
        for z in order_list("CLOSED", pages=50, since=t0 - dt.timedelta(seconds=120)):
            if okey(z.get("orderId")) == key and z.get("symbol") == o.get("t") and z.get("side") == o.get("side"): return z
    except TossErr as ex:
        log("끝난 주문 목록 조회 실패:", ex)
    return None


def submit(Lg, o, body, save=None):
    """주문 내기(2026-11-01 장애 훈련 뒤) — ① 의도를 원장에 먼저 적고 ② 보내고 ③ 결과를 모르면 같은 번호로 다시 낸다(10분 멱등)
    ④ 그래도 모르면 토스 주문 목록으로 확정. 분명한 거부는 TossErr 그대로. 끝내 모르면 False — 다음 실행의 reconcile 이 맺는다."""
    save = save or led_save
    if (OUT / "STOP").exists():
        raise TossErr("STOP 파일 — 주문 안 냄", "stopped", 400)
    limit_guard(body); _lg_ok.add(body["clientOrderId"])          # 12-08: 국장 매수가 하한가 근처면 원장에 적기 전에 거부
    o.update(cid=body["clientOrderId"], intent=True, unk=False, oid=None)
    if not any(z is o for z in Lg["orders"]): Lg["orders"].append(o)
    save(Lg)
    used = used_oids(Lg)

    def look():
        try: z = find_order(o, used)
        except TossErr as ex:
            log("주문 목록 조회 실패:", ex); return False
        if z:
            o.update(oid=z["orderId"], unk=False, err=""); save(Lg); log("주문 목록에서 찾음:", o.get("t"), o["oid"])
        return bool(z)
    t0 = time.time()
    for att in range(4):
        try:
            o["oid"] = place(body); o.update(intent=False, unk=False, err=""); save(Lg)
            return True
        except TossErr as ex:
            o.update(intent=False, err=ex.code or str(ex)[:120])
            if not _unknown(ex):
                save(Lg); raise
            o["unk"] = True; save(Lg)
            log("주문 결과 모름(%s):" % o["err"], o.get("t"), o["cid"])
        if look(): return True
        if time.time() - t0 >= 360: break               # 같은 번호로 다시 내는 건 멱등 10분 안에서만
        time.sleep(3 * (att + 1))
    return look()


def detail(oid, sym=None, qty=None):
    if DRY:
        p = _dry_px.get(sym) or prices([sym])[sym]
        return {"status": "FILLED", "execution": {"filledQuantity": str(qty), "averageFilledPrice": str(p), "commission": "0"}}
    return tget("/api/v1/orders/%s" % oid, acct=True)


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def session(mk):
    """지금과 관련된 정규장 하나 → dict(date, start, end, ...) 또는 None(오늘 장 없음).
    미장은 한국 시각으로 하루를 넘기므로 '직전 영업일'·'오늘' 중 아직 안 끝난 쪽을 고른다."""
    cal = tget("/api/v1/market-calendar/" + mk)
    n = now()
    if mk == "KR":
        it = (cal.get("today") or {}).get("integrated")
        if not it: return None
        rm = it["regularMarket"]; pm = it.get("preMarket") or {}
        return dict(date=cal["today"]["date"].replace("-", ""), start=ts(rm["startTime"]), end=ts(rm["endTime"]),
                    close_auction=ts(rm["singlePriceAuctionStartTime"]) if rm.get("singlePriceAuctionStartTime") else ts(rm["endTime"]) - dt.timedelta(minutes=10),
                    open_auction=ts(pm["singlePriceAuctionStartTime"]) if pm.get("singlePriceAuctionStartTime") else ts(rm["startTime"]) - dt.timedelta(minutes=10),
                    prev=cal["previousBusinessDay"]["date"].replace("-", ""))
    for key in ("previousBusinessDay", "today", "nextBusinessDay"):
        x = cal.get(key) or {}
        rm = x.get("regularMarket")
        if rm and n < ts(rm["endTime"]):
            prev = cal["previousBusinessDay"]["date"].replace("-", "") if key == "today" else None
            return dict(date=x["date"].replace("-", ""), start=ts(rm["startTime"]), end=ts(rm["endTime"]), prev=prev)
    return None


# ── 사이트(Supabase) ────────────────────────────────────────────────────
_sb = {}


def _sbinit():
    if not _sb:
        js = (BASE / "assets" / "sb.js").read_text(encoding="utf-8")
        _sb["url"] = re.search(r"url:'([^']+)'", js).group(1); key = re.search(r"key:'([^']+)'", js).group(1)
        _sb["H"] = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        _sb["pin"] = E.get("AUTOTRADE_PIN") or re.search(r"DEFAULT_PIN='([^']+)'", (BASE / "index.html").read_text(encoding="utf-8")).group(1)


def rpc(fn, b):
    import requests
    _sbinit()
    r = requests.post(f"{_sb['url']}/rest/v1/rpc/{fn}", headers=_sb["H"], json=b, timeout=30); r.raise_for_status()
    return r.json() if r.text else None


def filters_state():
    return rpc("kospi_state_get", {"p_pin": "__filters__"}) or {}


def site_state():
    _sbinit()
    return rpc("kospi_state_get", {"p_pin": _sb["pin"]}) or {}


def site_raw():
    """쓰기 전 읽기 — 못 읽었으면(None) 빈 상태로 덮어쓰면 안 된다. 다른 칸(데이 보유·설정)이 지워진다."""
    _sbinit()
    d = rpc("kospi_state_get", {"p_pin": _sb["pin"]})
    if not isinstance(d, dict): raise RuntimeError("사이트 상태를 못 읽음 — 쓰지 않는다")
    return d


SITE_LOCK = OUT / "site_state.lock"      # 사이트 상태(보유·데이 보유)를 고쳐 쓰는 모든 서버 프로그램이 같이 잡는다


def _dedupe(before, pos):
    """고친 뒤 같은 id 가 원래보다 많아졌으면 늘어난 몫을 뺀다 — 앞 시도가 실제론 써졌는데 확인만 어긋났을 때 다시 넣어 두 번 되는 것 막기."""
    cnt = {}
    for p in before: cnt[p] = cnt.get(p, 0) + 1
    seen, out = {}, []
    for p in pos:
        k = p.get("id") if isinstance(p, dict) else None
        if k is not None:
            seen[k] = seen.get(k, 0) + 1
            if seen[k] > max(cnt.get(k, 0), 1): continue
        out.append(p)
    return out


def state_update(key, mutate, why):
    """사이트 상태의 한 칸(positions·positions_scalp)을 읽고 고쳐서 다시 쓴다(다른 칸은 그대로). updated = ms.
    2026-11-09: 09:01 스윙 매수 확인·데이 체결 확인·시가 매도 확인이 동시에 읽고-고치고-써서 확인이 3번 다 어긋남 → 스윙 9건이 사이트에서 빠짐.
    → 서버 안 쓰는 쪽 전부 같은 파일 잠금(SITE_LOCK) 안에서 하고, 어긋나면 간격을 늘려 6번까지. 브라우저 저장과 겹치는 것만 남는다."""
    _sbinit()
    with FileLock(SITE_LOCK, wait=180.0):
        for att in range(6):
            d = site_raw()
            pos = d.get(key) if isinstance(d.get(key), list) else []
            before = [p.get("id") for p in pos if isinstance(p, dict) and p.get("id") is not None]
            if not mutate(pos):
                return False
            pos = _dedupe(before, pos)
            d[key] = pos; d["updated"] = int(time.time() * 1000)
            if DRY:
                log("사이트 쓰기(보내지 않음):", why, "· 보유", len([p for p in pos if not p.get("sell")])); return True
            rpc("kospi_state_set", {"p_pin": _sb["pin"], "p_data": d})
            if site_state().get("updated") == d["updated"]:
                log("사이트 기록:", why, "(%d번째)" % (att + 1) if att else ""); return True
            log("사이트 기록 어긋남 — 다시(%d):" % (att + 1), why)
            time.sleep(1.5 * (att + 1))
    raise RuntimeError("사이트 기록 실패: " + why)


def site_update(mutate, why):
    """스윙 보유 목록(positions)을 고쳐 쓴다."""
    return state_update("positions", mutate, why)


def rules():
    """index.html FILTERS → {id: (이름, 보유일, 하루당 기대수익)} — 사이트 priMap 과 같은 계산."""
    s = (BASE / "index.html").read_text(encoding="utf-8")
    R = {}
    for m in re.finditer(r"\{id:'([NPD]\d+)'(.*?)stats:\{(.*?)\}", s, re.S):
        rid, body, st = m.groups()
        h = re.search(r"hold:(\d+)", body); a = re.search(r"avg:([-\d.]+)", st); nm = re.search(r"name:'([^']*)'", body)
        pr = re.search(r"\bpri:([-\d.]+)", body)                       # 11-12 같은 기준(2016~ 건당 ÷ 보유일, data/rule_pri.json) — 없으면 예전 avg ÷ hold
        if h and a and rid not in R:
            R[rid] = ((nm.group(1).split(" · ")[-1] if nm else rid), int(h.group(1)), float(pr.group(1)) if pr else float(a.group(1)) / int(h.group(1)))
    return R


def day_pri():
    """데이 [갭하락](T1) 하루당 기대 — 08:53 데이 주문보다 순위 낮은 스윙은 그 몫 돈을 남긴다(11-12 사용자 '② 고쳐놔줘')."""
    s = (BASE / "index.html").read_text(encoding="utf-8")
    m = re.search(r"\{id:'T1'[^\n]*?\bpri:([-\d.]+)", s)
    return float(m.group(1)) if m else None


def day_reserve():
    """08:53 데이 [갭하락] 계열(T1~T4)이 지정가로 묶을 돈 어림 — 최근 20거래일 원장의 그날 주문 합(lim × 주수) 중앙값.
    실금액 모드(day_alert DAY_QTY = None)면 최소 '그날 주문 수 중앙 × DAY_BASE × 1.5'. 데이 실주문이 꺼져 있으면 0."""
    try:
        env = {}
        for l in (BASE / ".env").read_text(encoding="utf-8").splitlines():
            if "=" in l and not l.strip().startswith("#"): k, v = l.split("=", 1); env[k.strip()] = v.strip()
        if env.get("DAY_MODE", "notify") != "live": return 0.0, "데이 실주문 꺼짐"
        L = json.loads((BASE / "data" / "day" / "ledger.json").read_text(encoding="utf-8"))["orders"]
        by = {}
        for o in L:
            if o.get("side") == "BUY" and o.get("rid") in ("T1", "T2", "T3", "T4") and o.get("lim"):
                d = by.setdefault(o["date"], [0.0, 0]); d[0] += float(o["lim"]) * float(o.get("qty") or 1); d[1] += 1
        ds = sorted(by)[-20:]
        if not ds: return 0.0, "데이 주문 기록 없음"
        amt = sorted(by[d][0] for d in ds)[len(ds) // 2]; cnt = sorted(by[d][1] for d in ds)[len(ds) // 2]
        src = (BASE / "day_alert.py").read_text(encoding="utf-8")
        qty = re.search(r"^DAY_QTY\s*=\s*(\S+)", src, re.M); base = re.search(r"^DAY_BASE\s*=\s*([\d_]+)", src, re.M)
        if qty and qty.group(1) == "None" and base:
            amt = max(amt, cnt * float(base.group(1).replace("_", "")) * 1.5)
        return float(amt), "최근 %d일 중앙 %d건" % (len(ds), cnt)
    except Exception as ex:
        return 0.0, "어림 실패 %s" % repr(ex)[:80]


def mk_of(t):
    return "KR" if re.fullmatch(r"[0-9A-Z]{6}", t or "") and any(c.isdigit() for c in t[:2]) else "US"


# ── 원장 ───────────────────────────────────────────────────────────────
class LedgerBad(Exception):
    pass


class FileLock:
    """프로세스 사이 잠금 — 프로세스가 죽으면 OS 가 풀어 줘서 잠금이 남지 않는다."""

    def __init__(self, path, wait=60.0):
        self.path, self.wait, self.fd = str(path), wait, None

    def __enter__(self):
        import msvcrt
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR)
        for _ in range(max(1, int(self.wait / 0.05))):
            try:
                os.lseek(self.fd, 0, 0); msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
                return self
            except OSError:
                time.sleep(0.05)
        os.close(self.fd); self.fd = None
        raise TimeoutError("잠금 대기 초과 " + self.path)

    def __exit__(self, *a):
        if self.fd is not None:
            import msvcrt
            try:
                os.lseek(self.fd, 0, 0); msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(self.fd); self.fd = None


def led_read(path):
    """원장 읽기 — 파일이 없으면 새 장부. **못 읽으면 빈 장부로 치지 않는다**(전엔 빈 장부를 그대로 덮어써 31줄이 1줄이 됐다, 장애 훈련).
    깨졌으면 .bak 으로 되돌리고 알린 뒤 이 실행은 멈춘다 — 다음 실행이 되돌린 장부로 토스와 맞춘다."""
    bak = path.with_suffix(".bak"); why = None
    for _ in range(40):
        try:
            L = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(L, dict) or not isinstance(L.get("orders"), list): raise ValueError("형식이 다름")
            for i, o in enumerate(L["orders"]): o.setdefault("_k", "i%d" % i)
            return L
        except FileNotFoundError:
            if not bak.exists(): return {"orders": []}
            why = "원장 파일 없음"; break
        except ValueError as ex:
            why = "원장 깨짐 " + repr(ex)[:80]; break
        except OSError as ex:                          # 윈도우 공유 위반 — 다른 프로세스가 막 바꾸는 중이다
            why = "원장 못 읽음 " + repr(ex)[:80]; time.sleep(0.05)
    else:
        raise LedgerBad(why)
    log("⚠", why, path)
    try:
        json.loads(bak.read_text(encoding="utf-8"))
        if path.exists(): shutil.copyfile(path, path.with_suffix(".broken"))
        shutil.copyfile(bak, path)
        telegram("🚨 <b>원장 복구</b> %s — .bak 으로 되돌림. 이번 실행은 멈춤" % path.name)
    except Exception as ex:
        telegram("🚨 <b>원장 못 읽음</b> %s — 주문 멈춤, 손으로 확인" % path.name)
    raise LedgerBad(why)


def _merge_order(d, m):
    """같은 주문의 디스크 값 d 에 메모리 값 m 을 합친다 — 더 많이 아는 쪽이 이긴다(옛 복사본이 체결 기록을 지우지 않게)."""
    for k, v in m.items():
        if v is None: continue
        if k == "status" and d.get(k) in DONE and v not in DONE: continue
        if k == "fq" and float(d.get(k) or 0) > float(v or 0): continue
        if k == "ap" and float(d.get("fq") or 0) > float(m.get("fq") or 0): continue
        d[k] = v


def led_write(path, L):
    """원장 쓰기 — 잠금 안에서 디스크 원장을 다시 읽어 주문 단위로 합친다. 두 프로세스가 각자 들고 있던 장부로 서로를 지우지 않게(덮개·이월·지킴이)."""
    if DRY: return
    with FileLock(str(path) + ".lock"):
        disk = led_read(path)
        by = {o["_k"]: o for o in disk["orders"]}
        for o in L["orders"]:
            if not o.get("_k"):
                _idn[0] += 1; o["_k"] = "%x-%x-%x" % (os.getpid(), int(time.time() * 1000), _idn[0])
            d = by.get(o["_k"])
            if d is None:
                disk["orders"].append(o); by[o["_k"]] = o
            elif d is not o:
                _merge_order(d, o); o.update({k: v for k, v in d.items() if k not in o or o.get(k) is None})
        mine = {o["_k"] for o in L["orders"]}
        L["orders"] += [o for o in disk["orders"] if o["_k"] not in mine]
        tmp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(disk, ensure_ascii=False, indent=1)); fh.flush(); os.fsync(fh.fileno())
        for i in range(40):
            try:
                if path.exists(): shutil.copyfile(path, path.with_suffix(".bak"))
                os.replace(tmp, path); break
            except PermissionError:
                if i == 39: raise
                time.sleep(0.05)


def led():
    return led_read(LEDGER)


def led_save(L):
    led_write(LEDGER, L)


def apply_detail(o, d):
    ex_ = (d or {}).get("execution") or {}
    o["status"] = (d or {}).get("status")
    o["fq"] = float(ex_.get("filledQuantity") or 0); o["ap"] = float(ex_.get("averageFilledPrice") or 0)
    o["fee"] = ex_.get("commission"); o["tax"] = ex_.get("tax")


def _num(v):
    return int(v) if float(v) == int(v) else float(v)


def settle_sell(Lg, o, update, why, extra=None):
    """체결된 매도를 원장·사이트에 적는다. 다 팔렸으면 매도 기록 → True. **일부만 팔렸으면** 판 몫을 완료 줄로 떼어 내고
    남은 몫은 그대로 보유로 둔다 → False(다음 실행이 판다). 전엔 3주 중 1주만 팔려도 전량 매도로 적혀 나머지가 영영 안 팔렸다."""
    fq, q, pid = float(o["fq"]), float(o["qty"]), o["posId"]
    sold = {"sell": o["ap"], "sellDate": o["date"]}
    sold.update(extra or {})
    if fq >= q - 1e-9:
        o["sold"] = sold

        def mark(P):
            for x in P:
                if x.get("id") == pid and not x.get("sell"):
                    x.update(sold); return True
            return False
        update(mark, why)
        return True
    part = {}

    def split(P):
        for x in P:
            if x.get("id") == pid and not x.get("sell"):
                part.update(x); part.update(sold); part.update(id=new_id(), qty=_num(fq))
                x["qty"] = _num(float(x.get("qty") or q) - fq)
                P.append(dict(part)); return True
        return False
    update(split, why + " (일부)")
    if part: o["part"] = part
    return False


def left_qty(Lg, pos):
    """그 포지션의 남은 수량 — 매수 수량에서 일부 매도로 떼어 낸 몫을 뺀다."""
    return float(pos.get("qty") or 0) - sum(float(z["part"]["qty"]) for z in Lg["orders"] if z.get("posId") == pos.get("id") and z.get("part"))


def close_buy_live(o, n):
    """국장 종가 단일가에 낸 주문이 아직 단일가 안에 있나 — 오늘 15:20 뒤에 냈고 낸 지 11분이 안 됐다(15:21 주문이면 15:32 까지).
    낸 시각부터 재서 장이 한 시간 늦는 날(수능일)도 같다."""
    try: at = ts(o["at"]).astimezone(KST)
    except (KeyError, TypeError, ValueError, AttributeError): return False
    return o.get("date") == n.strftime("%Y%m%d") and at.strftime("%H%M") >= "1520" and 0 <= (n - at).total_seconds() < 660


def sync_orders(Lg, save, update, make_pos, since):
    """끝나지 않은 주문을 토스에 물어 맺는다(2026-11-01) — 주문은 나갔는데 프로그램이 결과를 놓친 경우가 가장 큰 구멍이었다.
    체결됐는데 기록이 없으면 포지션·매도를 만들고, 시가가 지났는데 살아 있는 매수는 취소한다. 고친 내용을 줄로 돌려준다."""
    if DRY: return []
    n = now(); today = n.strftime("%Y%m%d"); msgs = []
    used = used_oids(Lg)

    def hours(o):
        try: return (n - ts(o["at"])).total_seconds() / 3600
        except (KeyError, TypeError, ValueError): return 99.0 if o.get("date", "") < today else 0.0
    for o in [z for z in Lg["orders"] if z.get("date", "") >= since and not z.get("closed") and not z.get("passive")]:
        side = o.get("side")
        if not o.get("oid"):
            if not (o.get("intent") or o.get("unk")):
                o["closed"] = True; save(Lg); continue
            try: z = find_order(o, used)
            except TossErr as ex:
                log("주문 목록 조회 실패:", ex); continue
            if z:
                o.update(oid=z["orderId"], intent=False, unk=False, err=""); used.add(okey(z["orderId"]))
                log("놓친 주문 찾음:", side, o.get("t"), o["oid"]); save(Lg)
            elif (n - ts(o["at"])).total_seconds() >= 720:
                o.update(intent=False, unk=False, closed=True, err=o.get("err") or "no-order"); save(Lg)
                log("토스에 없는 주문 — 안 나간 걸로 맺음:", side, o.get("t"))
                msgs.append("⚠ 결과 모름 주문이 토스에 없음 %s %s" % (side, o.get("name") or o.get("t"))); continue
            else:
                continue
        old = hours(o) >= 20                           # 하루 지난 주문 — 미장은 세션 날짜와 한국 날짜가 달라 날짜로 재면 안 된다(장애 훈련)
        try: d = detail(o["oid"], o.get("t"), o.get("qty"))
        except TossErr as ex:
            log("주문 조회 실패(다음에 다시):", o.get("t"), ex)
            if ex.status == 404 and old: o["closed"] = True; save(Lg)
            continue
        apply_detail(o, d)
        stale = False
        kr = (o.get("mk") or "KR") == "KR"
        past_open = o.get("date") < today or n.strftime("%H%M") >= "0902" if kr else hours(o) >= 0.13
        # 2026-12-27: 종가 단일가에 낸 국장 매수는 단일가가 끝날 때까지 건드리지 않는다 — 15:21 [단기과열] 종가 매수를 15:24 매도 2차 실행이
        #   '시가 지난 미체결'로 취소해 5번(12-10·11·15·22·23) 모두 체결 0 이었다. 체결 확인과 남은 몫 취소는 주문을 낸 buyclose 실행이 장 끝난 뒤에 한다
        if kr and past_open and close_buy_live(o, n): past_open = False
        if side == "BUY" and o["status"] not in DONE and past_open and not o.get("canceled") and not old:
            try:
                call("POST", "/api/v1/orders/%s/cancel" % o["oid"], acct=True, body={}); o["canceled"] = True
                log("시가 지난 미체결 매수 취소:", o.get("t"))
                apply_detail(o, detail(o["oid"], o.get("t"), o.get("qty")))
            except TossErr as ex:
                if ex.code in ("already-filled", "already-canceled"): o["canceled"] = True
                if ex.code == "cancel-restricted": stale = True       # 취소할 수량이 없다 = 이미 취소 중이거나 끝난 주문
                log("취소 안 됨(%s):" % ex.code, o.get("t"))
        if o.get("status") not in DONE and (o.get("canceled") or stale):   # 11-26: 취소는 보냈는데 한 건 조회가 계속 살아 있다고 함 → 목록으로 확정
            z = list_state(o)
            if z and z.get("status") in DONE:
                apply_detail(o, z); log("주문 목록으로 상태 확정:", o.get("t"), o["status"])
        fq, st = o.get("fq") or 0, o.get("status")
        if side == "BUY" and fq > 0 and o.get("ap", 0) > 0:
            if not o.get("pos"):
                # 사이트에 같은 주문번호 줄이 있으면 그 줄을 쓴다 — 원장을 되돌린 뒤 새 줄을 만들면 이중으로 잡힌다
                o["pos"] = make_pos(o); o["pf"] = fq
                pos = dict(o["pos"])

                def add(P):
                    for x in P:
                        if x.get("oid") == pos["oid"]:
                            o["pos"] = dict(x); return False
                    P.append(pos); return True
                if update(add, "놓친 매수 기록") is not False or o["pos"].get("id") == pos["id"]:
                    msgs.append("⚠ 놓친 매수 확정 %s %s주 @ %s" % (o.get("name") or o.get("t"), _num(fq), f"{o['ap']:,.2f}".rstrip("0").rstrip(".")))
            elif fq > float(o.get("pf") or o["pos"].get("qty") or 0):      # 일부 체결로 기록했는데 나머지가 뒤에 체결됨
                add = fq - float(o.get("pf") or o["pos"]["qty"]); o["pf"] = fq
                pid = o["pos"]["id"]; o["pos"]["qty"] = _num(float(o["pos"]["qty"]) + add); o["pos"]["price"] = o["ap"]

                def grow(P, pid=pid, add=add, ap=o["ap"]):
                    for x in P:
                        if x.get("id") == pid and not x.get("sell"):
                            x["qty"] = _num(float(x.get("qty") or 0) + add); x["price"] = ap; return True
                    return False
                update(grow, "늦게 체결된 몫 반영")
                msgs.append("⚠ 늦게 체결 %s +%s주" % (o.get("name") or o.get("t"), _num(add)))
        if side == "SELL" and fq > 0 and o.get("ap", 0) > 0 and not o.get("sold") and not o.get("part") and (st in DONE or old):
            extra = None
            if o.get("mk") == "US":
                try: extra = {"sellFx": usdkrw()}
                except TossErr: extra = None
            whole = settle_sell(Lg, o, update, "놓친 매도 기록", extra)
            msgs.append(("⚠ 놓친 매도 확정 %s %s주" if whole else "⚠ 일부만 팔림 %s %s주 — 남은 몫은 다음에 판다") % (o.get("name") or o.get("t"), _num(fq)))
        if st in DONE or old:
            o["closed"] = True
        save(Lg)
    return msgs


def swing_pos(o):
    fx = None
    if o.get("mk") == "US":
        try: fx = usdkrw()
        except TossErr: fx = None
    pos = {"id": new_id(), "code": o["t"], "name": o.get("name"), "date": o["date"], "price": o["ap"], "qty": _num(o["fq"]),
           "filters": [o.get("rid")], "fx": fx, "auto": True, "oid": o["oid"]}
    if o.get("overlay"):
        pos.update(overlay=True); pos.pop("fx", None)
    return pos


def reconcile():
    """매 실행 처음 — 스윙 원장을 토스와 맞춘다. 토스가 막혀도 그날 일을 막지는 않는다(원장이 깨졌을 때만 멈춘다)."""
    try:
        L = led(); msgs = sync_orders(L, led_save, site_update, swing_pos, SYNC_FROM); led_save(L)
        if msgs: telegram("🛟 <b>자동매매 주문 확정</b>\n" + "\n".join(msgs[:12]))
    except LedgerBad:
        raise
    except Exception as ex:
        log("주문 확정 실패:", repr(ex)[:300]); telegram("⚠ 주문 확정 실패: %s" % str(ex)[:150])


HIDDEN = OUT / "site_hidden.json"     # 2026-11-02 사용자: 사이트에서 일부러 지운 자동 포지션 id — heal 이 되살리지 않는다(원장은 그대로)


def site_hidden():
    try: return set(json.loads(HIDDEN.read_text(encoding="utf-8")).get("ids") or [])
    except FileNotFoundError: return set()


def heal(L=None, update=None, since=""):
    """원장에 체결로 남은 자동 포지션이 사이트에서 빠졌거나 매도 기록이 없으면 되살린다. 되살렸으면 알린다(조용히 넘어가지 않게)."""
    L = L or led(); update = update or site_update
    O = [o for o in L["orders"] if o.get("date", "") >= since]
    buys = {o["pos"]["id"]: o for o in O if o.get("side") == "BUY" and o.get("pos")}
    sells = {o["posId"]: o for o in O if o.get("side") == "SELL" and o.get("sold")}
    hid = site_hidden()
    buys = {k: o for k, o in buys.items() if k not in hid}
    parts = [o["part"] for o in O if o.get("part") and o["part"].get("id") not in hid]
    gone = {}
    for o in O:
        if o.get("part"): gone[o["posId"]] = gone.get(o["posId"], 0.0) + float(o["part"]["qty"])
    if not buys: return
    fixed = []

    def fix(pos):
        ids = {p.get("id") for p in pos}
        for pid, o in buys.items():
            if pid not in ids:
                pos.append(dict(o["pos"], qty=_num(float(o["pos"]["qty"]) - gone.get(pid, 0.0)))); fixed.append(o["pos"]["code"]); log("되살림:", o["pos"]["code"], o["pos"]["filters"])
        for x in parts:
            if x["id"] not in ids:
                pos.append(dict(x)); fixed.append(x["code"])
        for p in pos:
            s = sells.get(p.get("id"))
            if s and not p.get("sell"):
                p.update(s["sold"]); fixed.append(p["code"]); log("매도 기록 되살림:", p["code"])
        return bool(fixed)
    update(fix, "원장 맞춤")
    if fixed: telegram("⚠ 사이트 기록 되살림 %d건: %s" % (len(fixed), ", ".join(sorted(set(fixed))[:8])))


def safe_heal():
    try: heal()
    except LedgerBad: raise
    except Exception as ex:
        log("원장 맞춤 실패:", repr(ex)[:200]); telegram("⚠ 사이트 맞춤 실패: %s" % str(ex)[:120])


def ledger_positions(mk):
    """사이트를 못 읽을 때 — 원장으로 지금 들고 있는 자동 포지션을 만든다."""
    L = led()
    sold = {o["posId"] for o in L["orders"] if o.get("side") == "SELL" and o.get("sold")} | site_hidden()   # 일부러 지운 것은 이미 판 것
    return [dict(o["pos"]) for o in L["orders"] if o.get("side") == "BUY" and o.get("pos") and o["pos"]["id"] not in sold
            and mk_of(o["pos"].get("code")) == mk and not o["pos"].get("overlay")]


def guard():
    if (OUT / "STOP").exists():
        log("STOP 파일 — 멈춤"); telegram("⛔ 자동매매 멈춤(STOP)"); return False
    return True


def wait_fills(orders):
    """체결 확인 — 조회가 실패하면 '미체결'이 아니라 '모름'이다(status None). 그런 주문은 다음 실행의 reconcile 이 맺는다."""
    for o in orders:
        dtl = None
        for k in range(20):
            try: dtl = detail(o["oid"], o["t"], o["qty"])
            except TossErr as ex: log("주문 조회 실패", ex); time.sleep(3); continue
            if dtl.get("status") in FINAL: break
            time.sleep(6)
        if dtl is None:
            o["status"] = None; o.setdefault("fq", 0.0); o.setdefault("ap", 0.0)
        else:
            apply_detail(o, dtl)


# ── 미장 단계 지정가(2026-11-06 사용자 "둘 다 고쳐줘 · 놓치지 않게") ──
#   개장 1분 뒤 시장가는 호가 간격이 넓은 얇은 종목에서 정규장 시가보다 1.3~3.6% 비싸게 샀다(18건 중 3건 — VYLR·SVRN·FLNC, 평균은 +0.17%).
#   미장 1분봉 2024~: 개장 30분 뒤 가격 ÷ 시가 평균 +0.02%(거래대금 어느 쪽이든) — 기다리는 비용은 거의 없다.
#   매도·매수 1호가 간격 ≤ US_SPREAD% 면 지금처럼 시장가. 넓으면(호가를 모르면) 현재가 지정가 → 개장 +9분 새 현재가 +0.5% → +19분 +1%
#   → +29분 시장가(놓치지 않는다). 다시 낼 땐 취소가 끝난 것만(이중 매수 막기), 남은 수량만.
US_SPREAD = 0.5
US_LADDER = ((9, 0.5), (19, 1.0), (29, None))


def us_px(p):
    return f"{p:.2f}" if p >= 1 else f"{p:.4f}"


def us_book(t):
    r = tget("/api/v1/orderbook", symbol=t) or {}
    a = (r.get("asks") or [{}])[0].get("price"); b = (r.get("bids") or [{}])[0].get("price")
    return (float(a) if a else None), (float(b) if b else None)


def us_ladder(Lg, placed, S, fx):
    for mins, up in US_LADDER:
        lad = [o for o in placed if o.get("lad") and not o.get("lad_done")]
        if not lad: return
        sleep_until(S["start"] + dt.timedelta(minutes=mins), "미장 단계 지정가 개장 +%d분" % mins)
        for o in lad:
            o["lad_done"] = True
            try: apply_detail(o, detail(o["oid"], o["t"], o["qty"]))
            except TossErr as ex:
                log("단계 지정가 조회 실패", o["t"], ex); o["lad_done"] = False; continue
            if o.get("status") == "FILLED": continue
            try:
                call("POST", "/api/v1/orders/%s/cancel" % o["oid"], acct=True, body={}); o["canceled"] = True
            except TossErr as ex:
                log("단계 지정가 취소 안 됨(%s)" % ex.code, o["t"])
            try: apply_detail(o, detail(o["oid"], o["t"], o["qty"]))
            except TossErr: pass
            left = int(float(o["qty"]) - (o.get("fq") or 0))
            if o.get("status") == "FILLED" or left < 1: continue
            if o.get("status") not in DONE:
                log("단계 지정가: 취소가 확정 안 됨 — 다시 안 냄(이중 매수 막기)", o["t"], o.get("status")); continue
            try: p = prices([o["t"]]).get(o["t"]) or o["ref"]
            except TossErr: p = o["ref"]
            n = sum(1 for z in placed if z["t"] == o["t"] and z["rid"] == o["rid"])
            cid = re.sub(r"[^A-Za-z0-9_-]", "", o["cid"][:32] + "L%d" % n)[:36]
            body = {"clientOrderId": cid, "symbol": o["t"], "side": "BUY", "quantity": str(left)}
            body.update({"orderType": "LIMIT", "timeInForce": "DAY", "price": us_px(p * (1 + up / 100))} if up is not None else {"orderType": "MARKET"})
            body = high_value(body, left * p * (fx or 0))
            o2 = dict(side="BUY", mk="US", date=o["date"], rid=o["rid"], t=o["t"], name=o["name"], qty=left, cid=cid, at=now().isoformat(),
                      ref=p, lad=up is not None, step=mins)
            try:
                ok = submit(Lg, o2, body)
            except TossErr as ex:
                log("단계 지정가 다시 내기 거부(%s)" % ex.code, o["t"]); continue
            if ok:
                o["replaced"] = True
                placed.append(o2); log("단계 지정가 개장 +%d분:" % mins, o["t"], body.get("price") or "시장가", left, "주")


# ── 매수 ───────────────────────────────────────────────────────────────
def candidates(mk, F, ST, R, rank, today_keys):
    pos = [p for p in (ST.get("positions") or []) if p and p.get("code") and not p.get("sell")]
    held_by = {}
    for p in pos: held_by.setdefault(p["code"], set()).update(str(f) for f in (p.get("filters") or []))
    streak = F.get("streaks") or {}
    toss_us = _toss_us() if mk == "US" else None
    C = []
    for rid, L in (F.get("filters") or {}).items():
        for t in L:
            if mk_of(t) != mk or rid not in R or rid in held_by.get(t, set()) or f"{rid}:{t}" in today_keys:
                continue
            if toss_us and t not in toss_us:
                log("토스에 없는 미장 종목이라 건너뜀:", rid, t); continue
            C.append((rank.get(rid, 99), streak.get(f"{rid}:{t}", 1), rid, t))
    od = F.get("order") or {}                                         # 11-12 ③ 같은 규칙 안 순서(notify_new → data/rule_order.json, 근거 있는 규칙만) — 없으면 종목 코드 순
    return sorted(C, key=lambda c: (c[0], c[1], od.get(f"{c[2]}:{c[3]}", 0.0), c[3]))


def _toss_us():
    """토스에서 살 수 있는 미장 종목(toss_us_list.py → data/us/toss_us.csv). 10-26 VSECU(유닛)가 [N4] 에 걸린 사고 —
    사이트 표는 다음 CI 부터 걸러지지만 그 사이·목록 밖 종목을 여기서도 막는다. 파일이 없거나 이상하면 None(거르지 않음)."""
    try:
        import csv
        with open(BASE / "data" / "us" / "toss_us.csv", encoding="utf-8") as fh:
            s = {r["symbol"] for r in csv.DictReader(fh)}
        return s if len(s) >= 5000 else None
    except Exception:
        return None


def ovl_state():
    """코스피200 ±3% 띠 상태 — (들어가 있어야 하나, 마지막 종가일, 종가, 60일선). 띠는 이력에 따라 달라서 처음부터 다시 돌린다."""
    import index_cal as IC
    k = IC.naver_closes("KPI200", 700)
    ds = sorted(k); c = [k[d] for d in ds]
    if len(c) < OVL_MA + 20: raise RuntimeError("코스피200 종가 부족 %d" % len(c))
    inpos = False; ma = None
    for i in range(OVL_MA - 1, len(c)):
        ma = sum(c[i - OVL_MA + 1:i + 1]) / OVL_MA
        if not inpos and c[i] > ma * (1 + OVL_BAND / 100): inpos = True
        elif inpos and c[i] < ma * (1 - OVL_BAND / 100): inpos = False
    return inpos, ds[-1], c[-1], ma


def ovl_plan(S, ST):
    """오늘 아침 할 일 — None / ("BUY", 주수) / ("SELL", 포지션). 판정은 어제(직전 거래일) 종가까지."""
    inpos, d, c, ma = ovl_state()
    if S.get("prev") and d < S["prev"]:
        log("지수 덮개: 코스피200 종가가 묵음(%s < %s) — 오늘은 안 건드림" % (d, S["prev"])); return None, (inpos, d, c, ma)
    held = [p for p in (ST.get("positions") or []) if p.get("overlay") and not p.get("sell")]
    log("지수 덮개: 코스피200 %s 종가 %.2f · 60일선 %.2f(%+.1f%%) → %s · 보유 %d" % (d, c, ma, (c / ma - 1) * 100, "들어감" if inpos else "나옴", len(held)))
    if inpos and not held:
        return ("BUY", None), (inpos, d, c, ma)
    if not inpos and held:
        return ("SELL", held[0]), (inpos, d, c, ma)
    return None, (inpos, d, c, ma)


def ovl_place(plan, S, ST):
    """덮개 주문(시가 단일가 시장가) — 원장에 남기고 주문 dict 를 돌려준다. 체결 확인·사이트 기록은 ovl_record."""
    act, x = plan
    cid = re.sub(r"[^A-Za-z0-9_-]", "", f"ov{S['date']}{act[0]}")[:36]
    if act == "BUY":
        px = prices([OVL_SYM]).get(OVL_SYM)
        if not px: log("지수 덮개: 현재가 없음 — 안 삼"); return None
        tied = sum(float(p.get("price") or 0) * float(p.get("qty") or 0) for p in (ST.get("positions") or [])
                   if p.get("auto") and not p.get("sell") and mk_of(p.get("code")) == "KR")
        q = SWING_QTY or math.floor(OVL_W * max(SEED["KR"] - tied, 0) / px)
        try: q = min(q, math.floor(buying_power("KRW") / px)) if not DRY else q
        except TossErr as ex: log("매수가능 조회 실패", ex)
        if q < 1: log("지수 덮개: 살 돈 없음"); return None
    else:
        q = x["qty"]
        px = float(x.get("price") or 0)
    body = high_value({"clientOrderId": cid, "symbol": OVL_SYM, "side": act, "orderType": "MARKET", "quantity": str(q), "timeInForce": "OPG"}, q * (px or 0))
    o = dict(side=act, mk="KR", date=S["date"], rid=OVL_ID, t=OVL_SYM, name=OVL_NAME, qty=q, cid=cid, at=now().isoformat(), overlay=True)
    if act == "SELL": o["posId"] = x["id"]
    Lg = led()
    if any(z.get("cid") == cid and (z.get("oid") or z.get("unk") or z.get("intent")) for z in Lg["orders"]):
        log("지수 덮개: 오늘 주문 이미 나감"); return None
    try:
        if not submit(Lg, o, body):
            telegram("🚨 <b>[지수 덮개]</b> %s 주문 결과 모름 — 다음 실행에서 확정" % ("매수" if act == "BUY" else "매도"))
    except TossErr as ex:
        telegram("⚠ <b>[지수 덮개]</b> %s 주문 거부: %s" % ("매수" if act == "BUY" else "매도", ex.code or str(ex)[:120]))
    log("지수 덮개 주문:", act, q, "주", o.get("oid"))
    return o if o.get("oid") else None


def ovl_record(o, S, info):
    if not o: return
    wait_fills([o])
    Lg = led()
    me = next((z for z in Lg["orders"] if z.get("cid") == o["cid"]), o)
    me.update({k: o[k] for k in ("fq", "ap", "status", "fee", "tax") if k in o})
    inpos, d, c, ma = info
    why = "코스피200 %s 종가 %s · 60일선 %s(%+.1f%%)" % (d[4:], f"{c:,.2f}", f"{ma:,.2f}", (c / ma - 1) * 100)
    if not (o.get("fq", 0) > 0 and o.get("ap", 0) > 0):
        led_save(Lg); telegram("❌ <b>[지수 덮개]</b> %s 미체결(%s) — %s" % ("매수" if o["side"] == "BUY" else "매도", o.get("status") or "확인 못 함, 다음 실행에서 확정", why)); return
    if o["side"] == "BUY":
        pos = {"id": new_id(), "code": OVL_SYM, "name": OVL_NAME, "date": S["date"], "price": o["ap"], "qty": int(o["fq"]),
               "filters": [OVL_ID], "auto": True, "overlay": True, "oid": o["oid"]}
        me["pos"] = pos; me["pf"] = o["fq"]                            # heal() 이 사이트에서 빠지면 되살린다
        led_save(Lg)
        site_update(lambda P: (P.append(dict(pos)) or True), "지수 덮개 매수")
        telegram("📈 <b>[지수 덮개] 매수</b> %s %d주 @ %s원 = %s\n%s" % (
            OVL_NAME, int(o["fq"]), f"{o['ap']:,.0f}", won(o["fq"] * o["ap"]), why))
    else:
        whole = settle_sell(Lg, me, site_update, "지수 덮개 매도")
        led_save(Lg)
        if not whole:
            telegram("⚠ <b>[지수 덮개]</b> 일부만 팔림 %d/%d주 — 남은 몫은 다음에 판다" % (int(o["fq"]), int(o["qty"])))
        bp_ = next((float(p["price"]) for p in (site_state().get("positions") or []) if p.get("id") == o["posId"]), None)
        r = (o["ap"] / bp_ - 1) * 100 if bp_ else float("nan")
        telegram("📉 <b>[지수 덮개] 매도</b> %s %d주 @ %s원 (%+.1f%%)\n%s" % (OVL_NAME, int(o["fq"]), f"{o['ap']:,.0f}", r, why))


def buy(mk, at_close=False):
    """at_close: 국장 BUY_CLOSE 규칙만 매수일 종가 단일가에(15:21 시장가) — 아침 실행은 그 규칙을 건너뛴다."""
    if not guard(): return
    S = session(mk)
    if not S:
        log(mk, "오늘 장 없음 — 건너뜀"); return
    n = now()
    if at_close:
        if mk != "KR" or not (S["close_auction"] - dt.timedelta(minutes=30) <= n < S["end"] - dt.timedelta(minutes=2)):
            log("국장 종가 단일가 근처 아님 — 종가 매수 건너뜀"); return
        at = max(n, S["close_auction"] + dt.timedelta(seconds=60))
    elif mk == "KR":
        if n >= S["start"]:
            log("국장 이미 개장 — 시가 매수 시각 지남, 건너뜀"); return
        at = max(n, S["open_auction"] + dt.timedelta(seconds=60))        # 장전 시가 단일가 접수 중(08:51)
    else:
        # 2026-11-01: 21:50·22:50 둘 다 어느 계절이든 창 안에 들게 넓혔다 — 예전엔 서머타임 땐 22:50, 겨울엔 21:50 이 건너뛰어 2차 실행이 사실상 없었다
        if S["start"] - dt.timedelta(minutes=110) <= n < S["start"]:
            at = S["start"] + dt.timedelta(seconds=60)
        elif S["start"] <= n < S["start"] + dt.timedelta(minutes=25):
            at = n
        else:
            log("미장 개장 %s 근처 아님 — 건너뜀" % S["start"].strftime("%m/%d %H:%M")); return
    reconcile()
    safe_heal()
    ovp = ovi = None                                                  # [지수 덮개] — 국장 아침마다 판정(스윙 신호와 무관)
    if mk == "KR" and not at_close:
        try: ovp, ovi = ovl_plan(S, site_state())
        except Exception as ex:
            log("지수 덮개 판정 실패:", repr(ex)[:200]); telegram("⚠ <b>[지수 덮개]</b> 판정 실패: %s" % str(ex)[:150])
    job = FileLock(OUT / ("job_buy%s_%s.lock" % ("c" if at_close else "", mk)), wait=900)   # 같은 작업이 겹쳐도 주문은 한 줄로 — 뒤 실행은 앞 실행이 적은 원장을 보고 건너뛴다

    def ovl_alone():
        if not ovp: return
        sleep_until(at, "국장 장전 시가 단일가(지수 덮개)")
        with job:
            o = ovl_place(ovp, S, site_state())
        if o:
            sleep_until(S["start"] + dt.timedelta(seconds=90), "지수 덮개 체결 확인"); ovl_record(o, S, ovi)
    F = filters_state()
    have = F.get("date") if mk == "KR" else F.get("usasof")
    stale = None
    if not have:
        stale = "신호 기준일을 모른다"
    elif S.get("prev") and have < S["prev"]:
        stale = "신호가 묵었다 — 신호 %s · 직전 거래일 %s" % (have, S["prev"])
    elif at_close and have >= S["date"]:                              # 종가 매수는 어제 신호를 오늘 종가에 — 오늘 신호면 하루 이르다
        stale = "신호가 오늘 것 — 종가 매수는 어제 신호만(%s)" % have
    if stale:
        log(mk, "매수 안 함:", stale)
        telegram("⚠ <b>자동매매 %s 매수 안 함</b>\n%s — 묵은 신호" % ("국장" if mk == "KR" else "미장", stale))
        ovl_alone(); return
    R = rules()
    rank = {rid: i + 1 for i, rid in enumerate(sorted([r for r in R if (r[0] == "N") == (mk == "US")], key=lambda r: -R[r][2]))}
    Lg = led()
    today_keys = {f"{o['rid']}:{o['t']}" for o in Lg["orders"] if o.get("side") == "BUY" and (o.get("date") == S["date"] or (o.get("date", "") >= SYNC_FROM and not o.get("closed")))}   # 안 맺어진 옛 주문도 다시 사지 않는다
    ST = site_state()
    C = [c for c in candidates(mk, F, ST, R, rank, today_keys) if (c[2] in BUY_CLOSE) == at_close]   # 종가 매수 규칙은 15:21 실행에서만
    if not C:
        log(mk, "살 것 없음%s · 신호일" % (" (종가 매수)" if at_close else ""), have); ovl_alone(); return
    if SEED[mk] <= 0 and not SWING_QTY:                                 # 11-15 시드 0 = 실금액 새 매수 쉼 · 1주 테스트(SWING_QTY)는 계속(사용자 "미장 1주씩 매수 매도 테스트는 계속")
        log(mk, "시드 0 — 신규 매수 쉼(신호 %d건 · %s)" % (len(C), ", ".join(sorted({c[2] for c in C})))); ovl_alone(); return
    syms = sorted({c[3] for c in C})
    nm = names(syms)
    fx = usdkrw() if mk == "US" else None
    # 시드: 자동매매가 이 시장에서 들고 있는 매수금(원) — 손으로 기록한 것·토스의 다른 보유분은 안 센다
    tied = sum(float(p.get("price") or 0) * float(p.get("qty") or 0) * ((float(p.get("fx") or fx or 0)) if mk == "US" else 1)
               for p in (ST.get("positions") or []) if p.get("auto") and not p.get("sell") and mk_of(p.get("code")) == mk)
    room = SEED[mk] - tied if (SEED[mk] > 0 or not SWING_QTY) else float("inf")   # 시드 0 + 1주 테스트 = 시드로 안 막음
    sleep_until(at, "국장 종가 단일가(종가 매수)" if at_close else "국장 장전 시가 단일가" if mk == "KR" else "미장 개장+1분")
    try: px = prices(syms)
    except TossErr as ex:                                             # 시세가 막혀도 덮개·알림은 간다
        px = {}; log("시세 조회 실패:", ex); telegram("⚠ 자동매매 %s 시세 조회 실패 — 오늘 신규 매수 건너뜀: %s" % (mk, str(ex)[:120]))
    if DRY: _dry_px.update(px)
    # 2026-10-06 사용자: 돈이 모자라면 1주씩만 산다(규칙이 제대로 도는지 보는 게 먼저) — 매수가능(그 시장 통화)을 들고 깎아 간다
    try: cash = buying_power("KRW" if mk == "KR" else "USD") if not DRY else float("inf")
    except TossErr as ex: cash = None; log("매수가능 조회 실패", ex)
    placed, skip, stop_reason = [], [], None
    # 11-12 ② 08:51 국장 스윙 주문은 08:53 데이 [갭하락] 보다 먼저 돈을 잡는다 — 순위(하루당 기대)가 [갭하락]보다 낮은 스윙은 그 몫을 남기고 산다
    dpri = day_pri() if mk == "KR" and not at_close else None
    res_left, res_why = day_reserve() if dpri is not None else (0.0, "")
    reserved = False
    job.__enter__()
    Lg = led()                                                        # 잠금 안에서 다시 읽는다 — 겹친 실행이 낸 주문을 본다
    today_keys = {f"{o['rid']}:{o['t']}" for o in Lg["orders"] if o.get("side") == "BUY" and o.get("date") == S["date"]}
    for rk, stk, rid, t in C:
        info = nm.get(t, (t, None, None))
        if f"{rid}:{t}" in today_keys: continue
        if stop_reason:
            skip.append((rid, t, info[0], stop_reason)); continue
        if t not in px:
            skip.append((rid, t, info[0], "현재가 없음")); continue
        if info[1] not in (None, "ACTIVE") or info[2]:
            skip.append((rid, t, info[0], "거래 정지·비활성")); continue
        one = px[t] * (fx if mk == "US" else 1)                       # 1주 원화 값
        if SWING_QTY:
            q = SWING_QTY                                             # 테스트: 금액 상관없이 정해진 주수
        else:
            q = math.floor(PER[mk] / one)
            if q < 1 and one <= PER[mk] * 2:                         # 2026-10-03 사용자: 한 건 금액의 2배까지는 1주 산다
                q = 1
            if q < 1:
                skip.append((rid, t, info[0], "1주가 %s원 초과" % won(PER[mk] * 2))); continue
        if res_left > 0 and cash is not None and R[rid][2] < dpri:
            cash = max(0.0, cash - res_left); reserved = True
            log("데이 [갭하락] 몫 %s 남김(%s) — %s 부터 순위가 그보다 낮음" % (won(res_left), res_why, rid)); res_left = 0
        if cash is not None and q * px[t] > cash:
            if px[t] > cash:
                skip.append((rid, t, info[0], "매수가능 부족(1주도 못 삼)" + (" · 데이 [갭하락] 몫 남김" if reserved else ""))); continue
            q2 = math.floor(cash / px[t]) if not SWING_QTY else 1          # 테스트(1주) 땐 전처럼, 실전 금액이면 살 수 있는 만큼
            log("매수가능 부족 — 줄임:", rid, t, "%d→%d주" % (q, q2)); q = q2
        cost = q * px[t] * (fx if mk == "US" else 1)
        if cost > room:
            skip.append((rid, t, info[0], "시드 %s 다 참" % won(SEED[mk]))); continue
        cid = re.sub(r"[^A-Za-z0-9_-]", "", f"ab{S['date']}{rid}{t}")[:36]
        body = high_value({"clientOrderId": cid, "symbol": t, "side": "BUY", "orderType": "MARKET", "quantity": str(q)}, cost)
        if mk == "KR" and not at_close: body["timeInForce"] = "OPG"   # 종가 매수는 15:21 시장가(종가 단일가에 든다 — 국장 매도와 같은 방식)
        lad, spr = False, None
        if mk == "US":                                                # 호가 간격이 넓으면 단계 지정가(위 US_LADDER)
            try:
                a_, b_ = us_book(t)
                spr = round((a_ / b_ - 1) * 100, 2) if (a_ and b_) else None
            except Exception as ex:
                log("미장 호가 조회 실패", t, repr(ex)[:80])
            if spr is None or spr > US_SPREAD:
                lad = True
                body.update(orderType="LIMIT", timeInForce="DAY", price=us_px(px[t]))
        o = dict(side="BUY", mk=mk, date=S["date"], rid=rid, t=t, name=info[0], qty=q, cid=cid, at=now().isoformat(), ref=px[t], lad=lad, spread=spr)
        err = None
        try:
            ok = submit(Lg, o, body)
        except TossErr as ex:
            ok, err = False, ex
            if mk == "KR" and not at_close and ex.code in ("order-hours-closed", "order-type-not-allowed"):
                # 장전 사전접수가 막히면 개장 직후 시장가로 — 시가 근처
                log("OPG 거절(%s) — 개장 직후 시장가로" % ex.code)
                sleep_until(S["start"] + dt.timedelta(seconds=20), "국장 개장 직후")
                body.pop("timeInForce", None); body["clientOrderId"] = (cid + "m")[:36]
                o = dict(o, _k=None)
                try:
                    ok = submit(Lg, o, body); err = None
                except TossErr as ex2:
                    err = ex2
        if err is not None and err.code == "insufficient-buying-power" and q > 1:
            # 시장가는 토스가 현재가보다 넉넉히 잡아 둬서 미리 본 매수가능으론 모자랄 수 있다 → 1주로 한 번 더
            log("매수가능 부족 거절 — 1주로 다시:", rid, t)
            q = 1; body["quantity"] = "1"; body["clientOrderId"] = (body["clientOrderId"] + "o")[:36]; body.pop("confirmHighValueOrder", None)
            o = dict(o, _k=None, qty=1); cost = px[t] * (fx if mk == "US" else 1)
            try:
                ok = submit(Lg, o, body); err = None
            except TossErr as ex3:
                err = ex3
        if err is not None:
            if err.code == "stopped":
                stop_reason = "STOP 파일"
            elif err.code == "insufficient-buying-power" and cash is None:
                stop_reason = "매수가능 금액 부족"     # 남은 돈을 모를 때만 멈춘다 — 알면 더 싼 종목 1주는 계속 시도
            elif err.code == "insufficient-buying-power":
                cash = min(cash, px[t] * 0.999)             # 이 값 1주도 안 됐으니 이보다 비싼 건 건너뛴다
            skip.append((rid, t, info[0], "주문 거부 " + (err.code or str(err)[:60]))); continue
        if not ok:
            skip.append((rid, t, info[0], "주문 결과 모름 — 다음 실행에서 확정")); room -= cost; continue
        placed.append(o); room -= cost
        if cash is not None: cash -= q * px[t]
        log("매수 주문:", mk, rid, t, q, "주", ("단계 지정가 %s(간격 %s%%)" % (body.get("price"), spr)) if lad else "")
        time.sleep(0.3)
    ov_o = None
    if ovp:
        try: ov_o = ovl_place(ovp, S, ST)
        except Exception as ex:
            log("지수 덮개 주문 실패:", repr(ex)[:200]); telegram("⚠ <b>[지수 덮개]</b> 주문 실패: %s" % str(ex)[:150])
    job.__exit__()
    if mk == "US" and any(o.get("lad") for o in placed):
        us_ladder(Lg, placed, S, fx)
    if placed or ov_o:
        sleep_until((S["end"] + dt.timedelta(seconds=90)) if at_close else (S["start"] + dt.timedelta(seconds=90)) if mk == "KR" else now() + dt.timedelta(seconds=15), "체결 확인")
    wait_fills(placed)
    if ov_o:
        try: ovl_record(ov_o, S, ovi)
        except Exception as ex:
            log("지수 덮개 기록 실패:", repr(ex)[:200]); telegram("⚠ <b>[지수 덮개]</b> 기록 실패(다음 실행에서 확정): %s" % str(ex)[:150])
    for o in placed:                                                  # 확인이 끝났는데 남은 몫이 살아 있으면 취소 — 장중에 체결돼 기록과 어긋나지 않게
        if o.get("status") and o["status"] not in DONE and (mk != "KR" or o["fq"] > 0 or now() >= S["start"]):
            try:
                call("POST", "/api/v1/orders/%s/cancel" % o["oid"], acct=True, body={}); o["canceled"] = True
                apply_detail(o, detail(o["oid"], o["t"], o["qty"]))
            except TossErr as ex:
                log("남은 몫 취소 실패(%s):" % ex.code, o["t"])
    filled = []
    for o in placed:
        if o["fq"] > 0 and o["ap"] > 0:
            o["pos"] = {"id": new_id(), "code": o["t"], "name": o["name"], "date": S["date"], "price": o["ap"],
                        "qty": int(o["fq"]) if o["fq"] == int(o["fq"]) else o["fq"], "filters": [o["rid"]],
                        "fx": fx if mk == "US" else None, "auto": True, "oid": o["oid"]}
            o["pf"] = o["fq"]
            filled.append(o)
    led_save(Lg)
    if filled:
        site_update(lambda P: (P.extend(dict(o["pos"]) for o in filled) or True), "%s 매수 %d건" % (mk, len(filled)))
    L = ["🤖 <b>자동매매 %s 매수%s</b> %s/%s" % ("국장" if mk == "KR" else "미장", " (종가)" if at_close else "", S["date"][4:6], S["date"][6:])]
    for o in filled:
        if mk == "KR":
            L.append("✅ [%s] %s %d주 @ %s원 = %s" % (R[o["rid"]][0], o["name"], int(o["fq"]), f"{o['ap']:,.0f}", won(o["fq"] * o["ap"])))
        else:
            L.append("✅ [%s] %s(%s) %d주 @ $%s = $%s (≈%s)%s" % (R[o["rid"]][0], o["name"], o["t"], int(o["fq"]), f"{o['ap']:,.2f}", f"{o['fq']*o['ap']:,.0f}", won(o["fq"] * o["ap"] * fx),
                                                               (" · 단계 지정가 개장 +%d분" % o["step"]) if o.get("step") else (" · 지정가(호가 간격 %s%%)" % o.get("spread")) if o.get("lad") else ""))
    for o in filled:
        if o["fq"] < float(o["qty"]):
            L.append("⚠ %s 일부 체결 %s/%s주" % (o["name"], _num(o["fq"]), o["qty"]))
    for o in placed:
        if o not in filled and not o.get("replaced"):                 # 단계 지정가로 다시 낸 앞 주문은 빼고
            L.append("❌ [%s] %s 미체결(%s)" % (R[o["rid"]][0], o["name"], o.get("status") or "확인 못 함, 다음 실행에서 확정"))
    if skip:
        L.append("못 산 것 %d건: " % len(skip) + " · ".join("[%s] %s(%s)" % (R[r][0] if r in R else r, n_, w) for r, t, n_, w in skip[:8]) + (" …" if len(skip) > 8 else ""))
    L.append("시드 0 — 1주 테스트라 시드로 안 막음" if room == float("inf") else "시드 %s 중 남은 %s" % (won(SEED[mk]), won(max(room, 0))))
    try:
        L.append("토스 매수가능 %s" % (won(buying_power("KRW")) if mk == "KR" else "$" + f"{buying_power('USD'):,.0f}"))
    except TossErr: pass
    telegram("\n".join(L))


# ── 매도 ───────────────────────────────────────────────────────────────
def held_days(sym, buy_date, sess_date):
    """보유일(거래일) — 200봉이 한 쪽이라 [분사주]처럼 250일 보유는 쪽을 넘겨 센다. 전엔 200에서 멈춰 자동 매도가 영영 안 났다."""
    ds, before = {sess_date}, None
    for _ in range(5):
        q = dict(symbol=sym, interval="1d", count=200)
        if before: q["before"] = before
        c = tget("/api/v1/candles", **q) or {}
        L = c.get("candles") or []
        ds |= {x["timestamp"][:10].replace("-", "") for x in L}
        if len(L) < 200: break
        oldest = min(x["timestamp"] for x in L)
        if oldest[:10].replace("-", "") <= buy_date: break
        before = c.get("nextBefore") or oldest
    return len([d for d in ds if buy_date <= d <= sess_date])


# ── 거래가 끝난 보유 종목 닫기 (2026-12-03 사용자 "자동으로 닫아주게 해" · "붙여주고 … 새 종목이 주식 교환으로 들어오면 바로 매도") ──
#   12-01 마린맥스(HZO)가 인수합병으로 상장폐지 — 토스 시세는 체결 시각이 비고 미장 표에서도 빠져 사이트에 '시세없음'으로 남았고,
#   60일 뒤 예정 매도는 거래가 없어 나갈 수 없었다(그때는 손으로 $53 매도 기록).
#   미장만. 바로 앞 거래일에 한 주도 거래되지 않은 보유 종목을 본다(그날 시장은 열렸다 — SPY 일봉으로 센다).
#     ① SEC 공시에 **인수 완료 8-K** 가 있으면(us_ma.lookup) 그날 바로 닫는다 — 현금 인수면 인수가, 주식 교환이면 비율 × 새 종목 가격.
#     ② 공시를 못 찾으면 **연속 END_DAYS 거래일** 거래가 없을 때 마지막 거래 종가로 닫는다.
#   사이트 기록만 닫는다(주문은 없다 — 팔 수 없으니까). 국장은 안 한다(거래정지는 풀리는 일이 많고, 정리매매 땐 평소 매도가 판다).
#   안전장치: 한 번에 END_MAX 개 넘게 걸리면 자료 이상으로 보고 안 닫는다 · 닫은 뒤 다시 거래되면(잠깐 멈춘 것) 보유로 되돌린다 ·
#     계좌에서 주식이 빠지면(대금 지급) 한 번 알린다. 닫은 기록은 data/autotrade/ended.json.
#   주식 교환: 새 종목이 계좌에 들어오면 **그날 종가에 판다**(_swap_sell) — 옛 주식이 계좌에서 빠졌고, 새 종목이 닫을 때 재 둔 수량보다
#     받을 주수만큼 늘었을 때만(그 사이 자동매매가 산 몫은 뺀다). 받을 주수는 수량 × 비율의 정수 몫(1주 미만은 현금으로 들어온다).
#     새 종목 티커는 공시 본문에 거래소와 함께 적혀 있을 때만 쓴다 — 모르면 알리기만 하고 아무것도 안 판다.
END_DAYS, END_MAX = 3, 2
ENDED = OUT / "ended.json"


def _ended_load():
    try: return json.loads(ENDED.read_text(encoding="utf-8"))
    except Exception: return []


def _ended_save(E):
    if not DRY: ENDED.write_text(json.dumps(E, ensure_ascii=False, indent=1), encoding="utf-8")


def _px_raw(symbols):
    out = {}
    for i in range(0, len(symbols), 200):
        for x in tget("/api/v1/prices", symbols=",".join(symbols[i:i + 200])) or []: out[x["symbol"]] = x
    return out


def _daily(sym, n=12):
    """[(날짜, 종가, 거래량)] 오래된 순"""
    c = (tget("/api/v1/candles", symbol=sym, interval="1d", count=n) or {}).get("candles") or []
    return sorted((x["timestamp"][:10].replace("-", ""), float(x.get("closePrice") or 0), float(x.get("volume") or 0)) for x in c)


def _ma(sym):
    """SEC 공시의 인수 조건(us_ma.lookup). 못 찾거나 오류면 None — 그땐 '연속 END_DAYS 거래일 거래 없음'으로만 판단한다."""
    try:
        import us_ma
        return us_ma.lookup(sym)
    except Exception as ex:
        log("인수 공시 확인 실패", sym, repr(ex)[:150]); return None


def _deal_value(info, last_close):
    """(닫을 가격 = 옛 주식 1주당 달러, 설명). 조건을 못 읽으면 마지막 거래 종가."""
    if not info or not info.get("done"): return last_close, ""
    who = info.get("acquirer") or "인수자 이름 못 읽음"
    k, cash, ratio, nt = info.get("kind"), info.get("cash"), info.get("ratio"), info.get("new_ticker")
    if k == "cash" and cash: return float(cash), "인수 %s · 주당 현금 %s" % (who, us_px(float(cash)))
    if k in ("stock", "mixed") and ratio:
        npx = None
        if nt:
            try: npx = prices([nt]).get(nt)
            except TossErr: npx = None
        tail = (" + 현금 %s" % us_px(float(cash))) if cash else ""
        if npx: return float(ratio) * npx + float(cash or 0), "인수 %s · 1주 → %s %s주%s" % (who, nt, _num(float(ratio)), tail)
        return last_close, "인수 %s · 주식 교환 1주 → %s주%s · 새 종목 %s — 마지막 가격으로 적음" % (who, _num(float(ratio)), tail, nt or "티커 모름")
    return last_close, "인수 %s · 조건 못 읽음 — 마지막 가격으로 적음" % who


def _swap_sell(E, e, S, gone):
    """주식 교환으로 받은 새 종목을 그날 종가에 판다. 바뀐 게 있으면 True."""
    nt, exp, name = e["new_ticker"], int(e["exp_new"]), e.get("name") or e["code"]
    o = e.get("new_order")
    if o and o.get("oid"):                                               # 낸 주문 결과
        try: d = detail(o["oid"], nt, exp)
        except TossErr as ex:
            log("새 종목 매도 확인 실패", nt, ex); return False
        st, ex_ = d.get("status"), d.get("execution") or {}
        fq, ap = float(ex_.get("filledQuantity") or 0), float(ex_.get("averageFilledPrice") or 0)
        if st in DONE and fq > 0 and ap > 0:
            val = float(e.get("cash") or 0) + ap * fq / float(e["qty"])
            try: fx = usdkrw()
            except TossErr: fx = None

            def fix(P, pid=e["id"]):
                for x in P:
                    if x.get("id") == pid and x.get("ended"):
                        x.update(sell=round(val, 4), sellDate=o["date"])
                        if fx: x["sellFx"] = fx
                        return True
                return False
            site_update(fix, "주식 교환으로 받은 %s 매도 반영(%s)" % (nt, e["code"]))
            telegram("💱 %s → %s %s주 팔림 @ %s · 기록 %s 로 고침" % (name, nt, _num(fq), us_px(ap), us_px(val)))
            e.update(new_done=now().isoformat(), sell=val); return True
        if st in DONE:                                                   # 안 팔리고 끝남 — 다음 날 다시
            e.pop("new_order", None); e["new_tries"] = int(e.get("new_tries") or 0) + 1
            if e["new_tries"] >= 3:
                telegram("⚠ %s 로 받은 %s %d주 매도가 3번 안 됨 — 토스에서 직접 확인" % (name, nt, exp)); e["new_done"] = "gave-up"
            return True
        return False                                                     # 아직 살아 있는 주문
    if o:                                                                # 번호를 못 받은 주문
        if o.get("date") == S["date"]: return False                      #   오늘 낸 것 — 결과를 모르니 또 내지 않는다
        e.pop("new_order", None)                                         #   지난 날 것 — 종가 주문은 그날로 끝난다
    try: have_new = sellable(nt)
    except TossErr as ex:
        log("새 종목 수량 확인 실패", nt, ex); return False
    if e.get("base_new") is None:                                        # 닫을 때 못 잰 기준 수량 — 옛 주식이 아직 있을 때만 다시 잰다
        if gone:
            telegram("⚠ %s 로 받을 %s — 기준 수량을 못 재서 자동 매도 안 함, 토스에서 확인" % (name, nt)); e["new_done"] = "no-base"
        else: e["base_new"] = have_new
        return True
    if not gone: return False                                            # 옛 주식이 아직 계좌에 있다 — 교환 전
    since = str(e.get("at") or "")[:10].replace("-", "")
    bought = sum(float(z.get("fq") or 0) for z in led()["orders"] if z.get("side") == "BUY" and z.get("t") == nt and (z.get("date") or "") >= since)
    if have_new - float(e["base_new"]) - bought < exp: return False      # 새 주식이 아직 안 들어왔다
    if (OUT / "STOP").exists():
        log("STOP 파일 — 새 종목 매도 안 냄", nt); return False
    px = prices([nt]).get(nt)
    if not px: return False
    cid = re.sub(r"[^A-Za-z0-9_-]", "", "sw%s%s" % (S["date"], e["id"]))[:36]
    body = {"clientOrderId": cid, "symbol": nt, "side": "SELL", "quantity": str(exp), "orderType": "LIMIT", "timeInForce": "CLS",
            "price": "%.2f" % (math.floor(px * 80) / 100)}                # 평소 미장 매도와 같게 — 현재가의 80% 지정가, 종가가 그 위면 종가 체결
    high_value(body, exp * px * 1400)
    e["new_order"] = {"cid": cid, "date": S["date"], "qty": exp}; _ended_save(E)       # 내기 전에 먼저 적는다 — 죽었다 살아나도 두 번 안 낸다
    try: e["new_order"]["oid"] = place(body)
    except TossErr as ex:
        if _unknown(ex):
            log("새 종목 매도 결과 모름:", nt, ex); return True
        e.pop("new_order", None); e["new_tries"] = int(e.get("new_tries") or 0) + 1
        telegram("⚠ %s 로 받은 %s 매도 거부: %s" % (name, nt, str(ex.code or ex)[:80]))
        if e["new_tries"] >= 3: e["new_done"] = "gave-up"
        return True
    telegram("💱 %s → %s %d주 들어옴 — 오늘 종가에 매도 주문" % (name, nt, exp))
    return True


def _ended_follow(E, S):
    """전에 닫은 종목 — 다시 거래되면 보유로 되돌리고, 새 종목이 들어오면 팔고, 계좌에서 빠지면 한 번 알린다."""
    todo = [e for e in E if not e.get("final") and not e.get("reopened")]
    if not todo: return
    raw = _px_raw(sorted({e["code"] for e in todo})); ch = False
    for e in todo:
        ts = ((raw.get(e["code"]) or {}).get("timestamp") or "")[:10].replace("-", "")
        try: have = sellable(e["code"])
        except TossErr as ex:
            log("닫은 종목 계좌 확인 실패", e["code"], ex); continue
        q = float(e.get("qty") or 0)
        if ts and ts > e["sellDate"] and q > 0 and have >= q:                    # 다시 거래된다 — 잠깐 멈춘 것이었다
            def undo(P, pid=e["id"]):
                for x in P:
                    if x.get("id") == pid and x.get("ended"):
                        for k in ("sell", "sellDate", "sellFx", "ended"): x.pop(k, None)
                        return True
                return False
            if site_update(undo, "거래 다시 열림 — 보유로 되돌림 " + e["code"]):
                telegram("↩ <b>거래 다시 열림</b> — 보유로 되돌림: %s" % (e.get("name") or e["code"]))
            e["reopened"] = now().isoformat(); ch = True; continue
        gone = have < q
        swap = bool(e.get("new_ticker")) and int(e.get("exp_new") or 0) >= 1 and not e.get("new_done")
        if swap:
            try: ch = _swap_sell(E, e, S, gone) or ch
            except Exception as ex: log("새 종목 매도 처리 실패", e["code"], repr(ex)[:200])
            if gone and not e.get("new_done") and not e.get("new_order"):          # 옛 주식은 빠졌는데 새 주식이 오래 안 보이면 알리고 그만 본다
                if not e.get("gone_at"): e["gone_at"] = now().isoformat(); ch = True
                elif (now() - dt.datetime.fromisoformat(e["gone_at"])).days >= 20:
                    telegram("⚠ %s 로 받을 %s 가 20일째 안 보임 — 토스에서 확인" % (e.get("name") or e["code"], e["new_ticker"])); e["new_done"] = "timeout"; ch = True
            swap = not e.get("new_done")
        if gone and not swap:
            if not e.get("new_done") or e.get("new_done") in ("gave-up", "no-base", "timeout"):
                telegram("💵 %s 계좌에서 빠짐 — 받은 돈 확인(기록 %s)" % (e.get("name") or e["code"], us_px(float(e["sell"]))))
            e["final"] = now().isoformat(); ch = True
    if ch: _ended_save(E)


def close_ended(mine, S):
    """미장 보유(mine) 중 거래가 끝난 종목을 닫고, 닫은 것을 뺀 목록을 돌려준다. 부르는 쪽이 try 로 감싼다 — 여기서 뭐가 틀어져도 매도는 그대로 가야 한다."""
    E = _ended_load()
    try: _ended_follow(E, S)
    except Exception as ex: log("닫은 종목 뒤따라 보기 실패:", repr(ex)[:200])
    pos = [p for p in mine if not p.get("paper") and p.get("id") and p.get("price")]
    if not pos: return mine
    ref = [d for d, c, v in _daily("SPY") if v > 0 and d < S["date"]][-END_DAYS:]       # 오늘 앞의 장이 열린 날들
    if len(ref) < END_DAYS: return mine
    codes = sorted({p["code"] for p in pos})
    raw = _px_raw(codes)
    if len(raw) < len(codes) * 0.8:
        log("거래 끝 확인: 시세가 덜 왔다(%d/%d) — 건너뜀" % (len(raw), len(codes))); return mine
    hit = []
    for p in pos:
        ts = ((raw.get(p["code"]) or {}).get("timestamp") or "")[:10].replace("-", "")
        if ts and ts >= ref[-1]: continue                                          # 바로 앞 거래일이나 오늘 체결이 있었다
        if str(p.get("date")) >= ref[0]: continue                                  # 막 산 종목
        try: D = _daily(p["code"])
        except TossErr as ex:
            log("거래 끝 확인: 일봉 못 받음", p["code"], ex); continue
        vol = {d: v for d, c, v in D}
        if vol.get(ref[-1], 0) > 0: continue
        last = [(d, c) for d, c, v in D if v > 0 and c > 0 and d < ref[-1]]
        if not last:
            log("거래 끝으로 보이는데 마지막 거래 가격을 못 구함:", p["code"]); continue
        info = _ma(p["code"])
        if not ((info and info.get("done")) or not any(vol.get(d, 0) > 0 for d in ref)): continue   # 인수 완료 공시가 있으면 바로, 없으면 END_DAYS 거래일을 기다린다
        hit.append((p, last[-1], info))
    if not hit: return mine
    names_ = ", ".join(p.get("name") or p["code"] for p, _, _ in hit[:6])
    if len(hit) > END_MAX:
        log("거래 끝 후보 %d개 — 자료 이상일 수 있어 안 닫음:" % len(hit), names_)
        telegram("⚠ 거래 끝난 것으로 보이는 보유 %d개 — 자료 이상일 수 있어 안 닫음: %s" % (len(hit), names_)); return mine
    try: fx = usdkrw()
    except TossErr: fx = None
    plan = {}
    for p, (d, c), info in hit:
        val, note = _deal_value(info, c)
        plan[p["id"]] = (p, round(float(val), 4), (info or {}).get("done") or d, note, info or {}, d)

    def mark(P):
        ch = False
        for x in P:
            if x.get("id") in plan and not x.get("sell"):
                _, val, sd, _, _, _ = plan[x["id"]]; x.update(sell=val, sellDate=sd, ended=True)
                if fx: x["sellFx"] = fx
                ch = True
        return ch
    if not site_update(mark, "거래 끝난 종목 닫음 %d건(%s)" % (len(hit), names_)): return mine
    L = ["🔚 <b>거래 끝난 종목 닫음</b>"]
    for pid, (p, val, sd, note, info, d) in plan.items():
        q = float(p.get("qty") or 0); nt, ratio = info.get("new_ticker"), info.get("ratio")
        swap = info.get("kind") in ("stock", "mixed") and ratio
        exp = int(math.floor(q * float(ratio) + 1e-9)) if (swap and nt) else 0
        base = None
        if exp >= 1:
            try: base = sellable(nt)
            except TossErr: base = None
        E.append(dict(id=pid, code=p["code"], name=p.get("name"), qty=p.get("qty"), sell=val, sellDate=sd, at=now().isoformat(), kind=info.get("kind"),
                      acquirer=info.get("acquirer"), cash=info.get("cash"), ratio=ratio, new_ticker=nt, exp_new=exp, base_new=base))
        L.append("%s %s → %s (%+.1f%%) · 마지막 거래 %s/%s" % (p.get("name") or p["code"], us_px(float(p["price"])), us_px(val), (val / float(p["price"]) - 1) * 100, d[4:6], d[6:]))
        if note: L.append("  " + note)
        if swap: L.append("  새 주식 %d주 들어오면 그날 종가에 팖" % exp if exp >= 1 else ("  새 종목 티커를 못 읽음 — 들어오면 토스에서 직접" if not nt else "  받을 주식이 1주 미만 — 현금으로 들어옴"))
    L.append("받은 돈이 다르면 알려줘" if all(v[4].get("done") for v in plan.values()) else "공시를 못 찾음(인수·상장폐지로 보임) — 받은 돈이 다르면 알려줘")
    _ended_save(E); telegram("\n".join(L))
    return [p for p in mine if p.get("id") not in plan]


def sell(mk, at_open=False):
    """at_open: 국장 SELL_OPEN 규칙 중 오늘 매도일인 것만 시가 단일가(OPG 시장가)로 — 못 판 몫은 그날 종가 실행이 받는다."""
    if not guard(): return
    S = session(mk)
    if not S:
        log(mk, "오늘 장 없음 — 건너뜀"); return
    n = now()
    if at_open:
        if mk != "KR" or n >= S["start"]:
            log("국장 이미 개장 — 시가 매도 건너뜀"); return
        at = max(n, S["open_auction"] + dt.timedelta(seconds=60))
    elif mk == "KR":
        if not (S["close_auction"] - dt.timedelta(minutes=30) <= n < S["end"] - dt.timedelta(minutes=2)):
            log("국장 종가 단일가 근처 아님 — 건너뜀"); return
        at = max(n, S["close_auction"] + dt.timedelta(seconds=60))
    else:
        if not (S["end"] - dt.timedelta(minutes=50) <= n < S["end"] - dt.timedelta(minutes=12)):
            log("미장 마감 %s 50~12분 전 아님 — 건너뜀" % S["end"].strftime("%H:%M")); return
        at = n
    reconcile()
    safe_heal()
    R = rules()
    try:
        ST = site_state()
        mine = [p for p in (ST.get("positions") or []) if p.get("auto") and not p.get("sell") and not p.get("overlay") and mk_of(p.get("code")) == mk]   # 지수 덮개는 띠로 판다(ovl_*)
    except Exception as ex:                                           # 사이트가 막혀도 원장으로 판다
        log("사이트 못 읽음 — 원장으로:", repr(ex)[:150]); telegram("⚠ 사이트 못 읽음 — 원장 기준으로 매도 판단"); mine = ledger_positions(mk)
    if mk == "US":                                                    # 12-03: 인수·상장폐지로 거래가 끝난 보유 종목은 마지막 가격으로 닫는다
        try: mine = close_ended(mine, S)
        except Exception as ex: log("거래 끝 종목 확인 실패:", repr(ex)[:200])
    if at_open:
        mine = [p for p in mine if (p.get("filters") or [None])[0] in SELL_OPEN and not p.get("paper")]
    Lg = led()
    open_sell = {o.get("posId") for o in Lg["orders"] if o.get("side") == "SELL" and o.get("date", "") >= SYNC_FROM and o.get("date") != S["date"] and not o.get("closed")}
    due, warn = [], []
    for p in mine:
        rid = (p.get("filters") or [None])[0]
        if rid not in R:
            log("규칙 모름 — 매도 판단 못함:", p["code"], rid); warn.append("%s 규칙 모름(%s)" % (p["code"], rid)); continue
        if p.get("id") in open_sell:                                  # 맺어지지 않은 옛 매도가 있다 — 또 팔면 손으로 산 몫을 건드릴 수 있다
            log("안 맺어진 매도 주문 있음 — 건너뜀:", p["code"]); warn.append("%s 지난 매도 결과 모름" % p["code"]); continue
        try: d = held_days(p["code"], str(p["date"]), S["date"])
        except TossErr as ex:
            log("보유일 계산 실패", p["code"], ex); warn.append("%s 보유일 계산 실패" % p["code"]); continue
        log("보유", p["code"], rid, "%d/%d일" % (d, R[rid][1]) + (" (가상)" if p.get("paper") else ""))
        if d >= R[rid][1]: due.append((p, rid, d))
    if warn and not at_open:                                          # 시가 매도 실행은 경고를 종가 실행에 맡긴다(같은 경고 두 번)
        telegram("⚠ <b>자동매매 %s 매도 판단 못 한 것</b> %d건\n%s" % (mk, len(warn), " · ".join(warn[:10])))
    if not due:
        log(mk, "오늘 팔 것 없음%s (자동 보유 %d)" % (" (시가 매도)" if at_open else "", len(mine))); return
    # 2026-10-16 사용자: 돈 없어 못 산 것을 '산 걸로' 넣은 가상 보유(paper)는 토스 주문 없이 그날 종가로 매도 기록만
    paper = [x for x in due if x[0].get("paper")]
    due = [x for x in due if not x[0].get("paper")]
    sleep_until(at, "국장 시가 단일가(시가 매도)" if at_open else "국장 종가 단일가" if mk == "KR" else "미장 LOC 접수")
    job = FileLock(OUT / ("job_sell%s_%s.lock" % ("o" if at_open else "", mk)), wait=300)
    job.__enter__()
    Lg = led()
    # 끝났는데 안 팔린 주문(접수 뒤 거절·취소)이나 일부만 팔린 주문은 다시 낸다 — 나머지는 이미 나간 것
    live_sell = [o for o in Lg["orders"] if o.get("side") == "SELL" and o.get("date") == S["date"]
                 and (o.get("oid") or o.get("intent")) and not (o.get("status") in DONE and (float(o.get("fq") or 0) < float(o.get("qty") or 0)))]
    done_ids = {o["posId"] for o in live_sell}
    tries, unk = {}, {}
    for o in Lg["orders"]:
        if o.get("side") == "SELL" and o.get("date") == S["date"]:
            if o.get("oid"): tries[o.get("posId")] = tries.get(o.get("posId"), 0) + 1
            elif o.get("unk"): unk[o.get("posId")] = o          # reconcile 이 목록에서 못 찾았다 = 안 들어간 것 — 같은 번호로 다시 낸다
    due = [x for x in due if x[0]["id"] not in done_ids]
    if not due and not paper:          # 두 번째(지킴이) 실행 — 앞 실행이 이미 다 냈다
        job.__exit__()
        log(mk, "매도 주문 이미 다 나감 — 지킴이 할 일 없음"); return
    try: px = prices(sorted({p["code"] for p, _, _ in due}))
    except TossErr as ex:
        px = {}; log("시세 조회 실패:", ex)
    if DRY: _dry_px.update(px)
    placed, fail = [], []
    for p, rid, d in due:
        if p["id"] in done_ids: continue
        q = p["qty"]
        try:
            have = sellable(p["code"]) if not DRY else float(q)
        except TossErr as ex:
            have = None; log("매도가능 조회 실패", ex)
        if have is not None and have < float(q):
            fail.append((p, "매도가능 %s주 < 기록 %s주" % (have, q))); continue
        k = tries.get(p["id"], 0)
        cid = re.sub(r"[^A-Za-z0-9_-]", "", f"as{S['date']}{p['id']}" + ("r%d" % k if k else ""))[:36]
        body = {"clientOrderId": cid, "symbol": p["code"], "side": "SELL", "quantity": str(q)}
        if mk == "KR":
            body["orderType"] = "MARKET"
            if at_open: body["timeInForce"] = "OPG"
        else:
            ref = px.get(p["code"], float(p["price"]))
            body.update(orderType="LIMIT", timeInForce="CLS", price="%.2f" % (math.floor(ref * 80) / 100))   # 현재가의 80% — 종가가 그 위면 종가 체결
        high_value(body, float(q) * px.get(p["code"], float(p["price"])) * (float(p.get("fx") or 1400) if mk == "US" else 1))
        o = unk.get(p["id"]) or dict(side="SELL", mk=mk, date=S["date"], posId=p["id"], t=p["code"], name=p.get("name"), rid=rid, qty=q, cid=cid, at=now().isoformat(), days=d)
        if p["id"] in unk: body["clientOrderId"] = o["cid"]
        ok, why = False, None
        try:
            ok = submit(Lg, o, body)
            if not ok: why = "주문 결과 모름 — 다음 실행에서 확정"
        except TossErr as ex:
            why = "주문 거부 " + str(ex.code or str(ex)[:120])
            if mk == "US" and ex.code in ("order-type-not-allowed", "price-out-of-range", "invalid-request"):
                log("LOC 거절(%s) — 시장가로" % ex.code)
                body = {"clientOrderId": (cid + "m")[:36], "symbol": p["code"], "side": "SELL", "orderType": "MARKET", "quantity": str(q)}
                o = dict(o, _k=None)
                try:
                    ok = submit(Lg, o, body); why = None if ok else "주문 결과 모름 — 다음 실행에서 확정"
                except TossErr as ex2:
                    why = "주문 거부 " + str(ex2.code or str(ex2)[:120])
        if ok: placed.append((o, p))
        else: fail.append((p, why))
        time.sleep(0.3)
    job.__exit__()
    if placed:
        if at_open: sleep_until(S["start"] + dt.timedelta(seconds=90), "시가 체결 확인")
        else: sleep_until(S["end"] + dt.timedelta(seconds=90 if mk == "KR" else 150), "종가 체결 확인")
    wait_fills([o for o, _ in placed])
    if at_open:                                                       # 시가에 안 팔린 몫은 취소 — 그날 종가 실행이 다시 낸다(살아 있으면 종가 실행이 건너뛴다)
        for o, _ in placed:
            if o.get("status") and o["status"] not in DONE:
                try:
                    call("POST", "/api/v1/orders/%s/cancel" % o["oid"], acct=True, body={}); o["canceled"] = True
                    apply_detail(o, detail(o["oid"], o["t"], o["qty"]))
                except TossErr as ex:
                    log("시가 매도 남은 몫 취소 실패(%s):" % ex.code, o["t"])
    led_save(Lg)                                                      # 체결부터 원장에 — 환율·사이트가 실패해도 안 사라진다
    fx = None
    if mk == "US":
        try: fx = usdkrw()
        except TossErr as ex: log("환율 조회 실패:", ex)
    sold, parted = [], []
    for o, p in placed:
        if o["fq"] > 0 and o["ap"] > 0 and o["fq"] < float(o["qty"]) and o.get("status") not in DONE:
            fail.append((p, "일부 체결 %s/%s주 — 주문이 아직 살아 있어 다음 실행에서 확정" % (_num(o["fq"]), o["qty"])))   # 나머지가 뒤에 체결될 수 있다
            continue
        if o["fq"] > 0 and o["ap"] > 0:
            try:
                whole = settle_sell(Lg, o, site_update, "%s 매도" % mk, {"sellFx": fx} if (mk == "US" and fx) else None)
            except Exception as ex:
                log("매도 기록 실패(다음 실행에서 되살림):", o["t"], repr(ex)[:150]); whole = True
                o["sold"] = {"sell": o["ap"], "sellDate": S["date"]}
                fail.append((p, "팔렸는데 사이트 기록 실패 — 다음 실행에서 되살림"))
            sold.append((o, p))
            if not whole: parted.append(o)
    led_save(Lg)
    L = ["🤖 <b>자동매매 %s 매도%s</b> %s/%s" % ("국장" if mk == "KR" else "미장", " (시가)" if at_open else "", S["date"][4:6], S["date"][6:])]
    for o, p in sold:
        r = (o["ap"] / float(p["price"]) - 1) * 100
        bp_, sp_ = (f"{float(p['price']):,.0f}", f"{o['ap']:,.0f}") if mk == "KR" else ("$%.2f" % float(p["price"]), "$%.2f" % o["ap"])
        L.append("%s [%s] %s %d주 %s → %s (%+.1f%%, %d일)" % ("🔺" if r > 0 else "🔻", R[o["rid"]][0], p.get("name"), int(o["fq"]), bp_, sp_, r, o["days"]))
    for o in parted:
        L.append("⚠ %s 일부만 팔림 %s/%s주 — 남은 몫은 다음에 판다" % (o.get("name"), _num(o["fq"]), o["qty"]))
    sold_ids = {id(o) for o, _ in sold}
    for o, p in placed:
        if id(o) not in sold_ids and not o.get("fq"):
            L.append("❌ %s 매도 미체결(%s)" % (p.get("name"), o.get("status") or "확인 못 함, 다음 실행에서 확정"))
    for p, why in fail:
        L.append("⚠ %s 매도 실패: %s" % (p.get("name"), why))
    if paper:
        sleep_until(S["end"] + dt.timedelta(seconds=90 if mk == "KR" else 150), "가상 보유 종가 확인")
        ppx = prices(sorted({p["code"] for p, _, _ in paper}))
        upd = {p["id"]: ppx[p["code"]] for p, _, _ in paper if ppx.get(p["code"])}

        def pmark(P):
            ch = False
            for x in P:
                if x.get("id") in upd and not x.get("sell"):
                    x.update(sell=upd[x["id"]], sellDate=S["date"])
                    if mk == "US": x["sellFx"] = usdkrw()
                    ch = True
            return ch
        if upd and site_update(pmark, "%s 가상 매도 %d건" % (mk, len(upd))):     # 지킴이 두 번째 실행은 이미 팔려 있어 False → 알림 안 겹침
            for p, rid, d in paper:
                if p["id"] not in upd: continue
                r = (upd[p["id"]] / float(p["price"]) - 1) * 100
                L.append("🧾 [%s] %s %s주 %s → %s (%+.1f%%, %d일) 가상" % (
                    R[rid][0], p.get("name"), p["qty"], f"{float(p['price']):,.0f}", f"{upd[p['id']]:,.0f}", r, d))
        if len(L) == 1: return
    telegram("\n".join(L))


def paper_buy(mk, code, rid, day):
    """돈 없어 못 산 스윙 신호를 '그날 시가에 1주 산 걸로' 사이트에 넣는다(토스 주문 없음). 국장만 — 시가 = 1분봉 첫 체결 봉 시가(시가 단일가)."""
    import collect_m1 as M
    rows = sorted((r for r in M.fetch_day(mk, code, day) if r[6] > 0), key=lambda r: r[1])
    if not rows: raise RuntimeError("시가 못 찾음 %s %s" % (code, day))
    op = rows[0][2]
    nm = names([code]).get(code, (code,))[0]

    def add(P):
        if any(p.get("code") == code and str(p.get("date")) == day and p.get("paper") for p in P): return False
        P.append({"id": int(time.time() * 1000), "code": code, "name": nm, "date": day, "price": op, "qty": SWING_QTY or 1,
                  "filters": [rid], "auto": True, "paper": True})
        return True
    site_update(add, "가상 매수 %s %s [%s] %s원" % (nm, code, rid, f"{op:,.0f}"))
    log("가상 매수:", nm, code, rid, day, op)


# ── 점검 ───────────────────────────────────────────────────────────────
def check():
    log("모드", MODE, "· STOP" if (OUT / "STOP").exists() else "")
    log("계좌 seq", ACCT())
    for c in ("KRW", "USD"): log("매수가능", c, f"{buying_power(c):,.2f}")
    log("환율", usdkrw())
    for mk in ("KR", "US"):
        s = session(mk); log(mk, "세션", {k: (v.strftime("%m/%d %H:%M") if hasattr(v, "strftime") else v) for k, v in (s or {}).items()})
    F = filters_state()
    log("신호 기준일", F.get("date"), "미장", F.get("usasof"), "· 대기", {k: len(v) for k, v in (F.get("filters") or {}).items() if v})
    ST = site_state()
    log("보유", len([p for p in ST.get("positions") or [] if not p.get("sell")]), "· 자동", len([p for p in ST.get("positions") or [] if p.get("auto") and not p.get("sell")]))
    log("우선순위", {k: round(v[2], 3) for k, v in sorted(rules().items(), key=lambda x: -x[1][2])})


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    try:
        if a[:1] == ["check"]:
            check()
        elif a[:1] == ["paper"] and len(a) >= 5:          # python autotrade.py paper kr 298040 P6 20261016
            paper_buy(a[1].upper(), a[2], a[3], a[4])
        elif a[:1] in (["plan"], ["buy"], ["sell"], ["sellopen"], ["buyclose"]) and len(a) > 1 and a[1].lower() in ("kr", "us"):
            if MODE != "live" and not DRY:
                log("AUTOTRADE_MODE=%s — 주문하지 않는다(live 일 때만)" % MODE)
            elif a[0] == "sellopen":
                sell(a[1].upper(), at_open=True)
            elif a[0] == "buyclose":
                buy(a[1].upper(), at_close=True)
            else:
                # 2026-11-07: 국장은 시가 매도(SELL_OPEN)·종가 매수(BUY_CLOSE)를 따로 띄운다 — 같은 시각에 주문을 내야 해서 한 줄로 못 돈다(예약 작업은 그대로)
                if a[1].lower() == "kr" and (SELL_OPEN if a[0] != "sell" else BUY_CLOSE):
                    import subprocess
                    sub = "sellopen" if a[0] != "sell" else "buyclose"
                    try:
                        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), sub, "kr"] + [x for x in sys.argv[1:] if x.startswith("--")],
                                         cwd=str(BASE), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        log("따로 띄움:", sub, "kr")
                    except Exception as ex:
                        log("따로 띄우기 실패:", sub, repr(ex)[:150]); telegram("⚠ 자동매매 %s 못 띄움: %s" % (sub, str(ex)[:120]))
                if a[0] == "sell":
                    sell(a[1].upper())
                else:
                    buy(a[1].upper())
        else:
            log("사용법: python autotrade.py check | plan kr|us | sell kr|us | sellopen kr | buyclose kr  [--dry] [--wait0]")
    except (Exception, SystemExit) as ex:
        log("실패:", repr(ex)[:500])
        telegram("⚠ <b>자동매매 실패</b>: %s" % (str(ex)[:300]))
        raise
