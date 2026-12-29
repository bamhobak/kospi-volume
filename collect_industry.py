# -*- coding: utf-8 -*-
"""표준산업분류(Industry) 매핑 → data/industry.csv
   코스닥 업종 조건(4번 필터)용. 코스피는 sector.csv 의 업종을 쓰고, 코스닥은 이 파일을 쓴다.
   분류는 거의 바뀌지 않으므로 가끔만 갱신하면 된다(collect_sector 와 같은 주기).
"""
import csv, sys
from pathlib import Path
import FinanceDataReader as fdr
import collect

log = collect.log
OUT = Path(__file__).parent / "data" / "industry.csv"
d = fdr.StockListing("KRX-DESC")
rows = [(r.Code, r.Market, r.Industry) for r in d.itertuples()
        if isinstance(r.Code, str) and len(r.Code) == 6 and isinstance(r.Industry, str) and r.Industry.strip()]
# 목록이 비거나 크게 줄어 오면 지난 파일을 둔다 — 12-14 에 0종목으로 덮어써 한 주 동안 업종이 비었다
old = sum(1 for _ in csv.DictReader(open(OUT, encoding="utf-8"))) if OUT.exists() else 0
if len(rows) < old * 0.9:
    log.warning(f"industry.csv 안 바꿈: 받은 것 {len(rows):,}종목 < 지난 {old:,}종목의 90%")
    sys.exit(0)
with open(OUT, "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh); w.writerow(["ticker", "market", "industry"]); w.writerows(rows)
from collections import Counter
c = Counter(m for _, m, _ in rows)
log.info(f"industry.csv 저장: {len(rows):,}종목 · {dict(c)} · 고유 업종 {len({i for _,_,i in rows})}개")
