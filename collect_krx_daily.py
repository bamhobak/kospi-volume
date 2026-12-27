# -*- coding: utf-8 -*-
"""KRX 날짜별 전종목 수집 — 밸류에이션 / 공매도 잔고 / 공매도 거래량.
   날짜당 시장별 1콜(0.2~0.8초)로 전종목을 받는다. data/krx_daily.db, 재개 가능.
사용: python collect_krx_daily.py fund|shortbal|shortvol [--gap 1.5] [--from 20180102]
받을 수 있는 시작점(실측): fund 2005~ · shortvol 2005~ · shortbal 2016~
"""
import os, sqlite3, sys, time, logging, warnings
from pathlib import Path
import pandas as pd
warnings.filterwarnings("ignore")
BASE = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    handlers=[logging.FileHandler(BASE/"krx_daily.log", encoding="utf-8"), logging.StreamHandler(sys.stdout)])
log = logging.getLogger()
for l in (BASE/".env").read_text(encoding="utf-8").splitlines():
    if "=" in l: k, v = l.split("=", 1); os.environ[k.strip()] = v.strip()
from pykrx import stock

arg = lambda k, d: sys.argv[sys.argv.index(k)+1] if k in sys.argv else d
MODE = sys.argv[1]
GAP = float(arg("--gap", "1.5"))          # KRX 재차단 방지: 콜 사이 대기
FROM = arg("--from", "20180102")

SPEC = {
 "fund": dict(table="fundamental", fn=lambda d, mk: stock.get_market_fundamental(d, market=mk),
              cols=[("bps","BPS"),("per","PER"),("pbr","PBR"),("eps","EPS"),("div","DIV"),("dps","DPS")]),
 "shortvol": dict(table="short_volume", fn=lambda d, mk: stock.get_shorting_volume_by_ticker(d, mk),
              cols=[("short_vol","공매도"),("total_vol","매수"),("vol_rto","비중")]),   # 실측 컬럼 3개
 "shortbal": dict(table="short_balance", fn=lambda d, mk: stock.get_shorting_balance_by_ticker(d, mk),
              cols=[("bal_qty","공매도잔고"),("shrs","상장주식수"),("bal_amt","공매도금액"),
                    ("mktcap","시가총액"),("bal_rto","비중")]),
}
S = SPEC[MODE]; CN = [c for c, _ in S["cols"]]
c = sqlite3.connect(BASE/"data"/"krx_daily.db", timeout=600)
c.executescript(f"""
create table if not exists {S['table']}(date text, ticker text, {', '.join(x+' real' for x in CN)}, primary key(date,ticker));
create index if not exists ix_{S['table']} on {S['table']}(ticker,date);
create table if not exists done(mode text, date text, mk text, n integer, primary key(mode,date,mk));""")
c.commit()
# ⚠ 빈 날(0건)을 영구 완료로 못 박으면 **영영 안 받는다**(2026-09-21 수정).
#    공매도 잔고는 공시까지 T+2~3 이 걸려, 수집이 돌 때 아직 안 나와 있는 날이 흔하다.
#    그 순간 0건으로 기록되면 며칠 뒤 KRX 가 내놓아도 다시 묻지 않는다 —
#    실제로 2026-09-01~09-04 네 거래일이 그렇게 빈 채로 굳어 있었다.
#    그래서 **최근 구간의 0건 기록은 없는 셈 치고 다시 묻는다.** 진짜 휴장일은
#    이 창을 지나면 확정 처리돼 더는 재시도하지 않는다(낭비는 최대 며칠 × 2콜).
RECHECK = (pd.Timestamp.today() - pd.Timedelta(days=25)).strftime("%Y%m%d")
done = {(r[0], r[1]) for r in c.execute("select date,mk,n from done where mode=?", (MODE,))
        if not (not r[2] and r[0] >= RECHECK)}

days = [d.strftime("%Y%m%d") for d in pd.bdate_range(pd.Timestamp(FROM), pd.Timestamp(time.strftime("%Y-%m-%d")))]
# 2026-12-27: 오늘 날짜는 18시 뒤에만 받는다 — 낮에 다시 돌리면 KRX 가 0 이나 덜 된 값을 주는데, insert or ignore 라
#    한 번 들어간 줄은 저녁에 제대로 된 값이 나와도 안 바뀐다(그날 자료가 그대로 굳는다).
if time.strftime("%H") < "18": days = [d for d in days if d != time.strftime("%Y%m%d")]
todo = [(d, mk) for d in days for mk in ("KOSPI", "KOSDAQ") if (d, mk) not in done]
log.info(f"[{MODE}] 남은 {len(todo):,} (완료 {len(done):,}) · 콜간격 {GAP}s · 예상 {len(todo)*(GAP+0.4)/3600:.1f}h")
ph = ",".join("?"*(2+len(CN))); n = tot = zero = 0; t0 = time.time()
for d, mk in todo:
    try:
        r = S["fn"](d, mk)
        if r is not None and len(r):
            r = r.reset_index(); tk = r.columns[0]
            rows = [(d, str(x[tk]), *[float(x.get(src, 0) or 0) for _, src in S["cols"]]) for _, x in r.iterrows()]
            # 2026-12-27: 전 종목이 0뿐인 날은 저장하지 않는다 — 휴장일에도 KRX 는 종목 줄을 0으로 채워 준다
            #    (12-25 밸류에이션 2,728·공매도 거래량 2,775종목이 0으로 들어가 5일·60일 평균을 끌어내렸다). 빈 날로 적어 두면 위 RECHECK 대로 25일 동안 다시 묻는다.
            if not any(v and v == v for x in rows for v in x[2:]):
                c.execute("insert or replace into done values(?,?,?,?)", (MODE, d, mk, 0)); zero += 1
            else:
                c.executemany(f"insert or ignore into {S['table']} values({ph})", rows); tot += len(rows)
                c.execute("insert or replace into done values(?,?,?,?)", (MODE, d, mk, len(rows)))
        else:                                   # 휴장일 등 — 빈 날도 완료로 기록
            c.execute("insert or replace into done values(?,?,?,?)", (MODE, d, mk, 0))
    except Exception as e:
        log.warning(f"  {d} {mk} 실패 {type(e).__name__} {str(e)[:60]}"); time.sleep(5)
    n += 1
    if n % 100 == 0:
        c.commit(); el = time.time()-t0
        log.info(f"  [{MODE}] {n:,}/{len(todo):,} ({tot:,}행, {el/60:.0f}분, 남은 {(el/n*(len(todo)-n))/60:.0f}분)")
    time.sleep(GAP)
c.commit()
r = c.execute(f"select count(*),count(distinct ticker),min(date),max(date) from {S['table']}").fetchone()
log.info(f"[{MODE}] 완료 {r[0]:,}행 · {r[1]}종목 · {r[2]}~{r[3]}" + (f" · 0뿐이라 안 넣음 {zero}건(날짜·시장)" if zero else ""))
