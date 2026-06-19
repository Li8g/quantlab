"""
fetch_funding.py — pull Binance USDⓂ perpetual funding-rate history → CSV,
then characterize it (the W3 funding-carry probe, step 1).

Why funding-carry, why a separate line: every price/flow-only factor (pos_t,
TSM, cross-sectional, residual, order-flow) died on the persistence-preserving
null. Funding is a CASH FLOW, not a transform of price — a different failure
surface. This script gets the raw material and answers the first gating
questions before any factor/strategy is built:
  - how big is the funding stream (annualized) and how often is it positive?
  - the 2025 cold-water: did funding flip persistently negative?
  - naive always-short-perp carry: cumulative + annualized + Sharpe + max DD.

Zero Go path: funding is a FUTURES field (fapi.binance.com), absent from
store.KLine / spot klines. Pulled straight via REST (history is small — 8h
intervals × ~6yr ≈ 7k points — so no binance.vision archive needed).

Sign convention: fundingRate > 0 ⇒ longs pay shorts. A delta-neutral
long-spot / SHORT-perp position RECEIVES fundingRate each 8h (≈ carry return,
price P&L ~0 when hedged). So always-short-perp carry per interval = +rate.

Usage:
  ../optuna_toy/.venv/bin/python fetch_funding.py            # fetch + characterize
  ../optuna_toy/.venv/bin/python fetch_funding.py --no-fetch # re-characterize cached CSV
"""
import argparse
import csv
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://fapi.binance.com/fapi/v1/fundingRate"
INTERVALS_PER_DAY = 3  # 8h funding
DAYS_PER_YEAR = 365.0


def fetch_all(symbol: str, start_ms: int, end_ms: int) -> list[dict]:
    out, cur = [], start_ms
    while cur < end_ms:
        url = f"{BASE}?symbol={symbol}&startTime={cur}&endTime={end_ms}&limit=1000"
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.loads(r.read() or b"[]")
        if not batch:
            break
        out.extend(batch)
        nxt = int(batch[-1]["fundingTime"]) + 1
        if nxt <= cur:
            break
        cur = nxt
        print(f"  ... {len(out)} rows, through {_dt(batch[-1]['fundingTime'])}")
        if len(batch) < 1000:
            break
        time.sleep(0.15)
    # dedup by fundingTime, ascending
    seen = {int(r["fundingTime"]): r for r in out}
    return [seen[k] for k in sorted(seen)]


def _dt(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def _year(ms) -> int:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).year


def characterize(rows: list[dict]):
    import numpy as np

    t = np.array([int(r["funding_time_ms"]) for r in rows])
    rate = np.array([float(r["funding_rate"]) for r in rows])
    n = len(rate)
    ann = lambda mean_rate: mean_rate * INTERVALS_PER_DAY * DAYS_PER_YEAR

    print(f"\n=== BTCUSDT perp funding — {n} intervals, {_dt(t[0])} → {_dt(t[-1])} ===")
    print(f"per-8h rate: mean={rate.mean():+.6f} median={np.median(rate):+.6f} "
          f"std={rate.std():.6f}")
    print(f"annualized (×3×365): mean={ann(rate.mean())*100:+.2f}%/yr  "
          f"median={ann(np.median(rate))*100:+.2f}%/yr")
    print(f"positive intervals: {(rate > 0).mean()*100:.1f}%   "
          f"negative: {(rate < 0).mean()*100:.1f}%")

    # naive always-short-perp carry: receive rate each interval (cost-free).
    nav = np.cumprod(1.0 + rate)
    total = nav[-1] - 1.0
    years = (t[-1] - t[0]) / 1000 / 86400 / DAYS_PER_YEAR
    cagr = nav[-1] ** (1.0 / years) - 1.0 if years > 0 else float("nan")
    # Sharpe on the per-interval carry return (annualized by sqrt(intervals/yr)).
    per_yr = INTERVALS_PER_DAY * DAYS_PER_YEAR
    sharpe = (rate.mean() / rate.std()) * (per_yr ** 0.5) if rate.std() > 0 else float("nan")
    peak = np.maximum.accumulate(nav)
    maxdd = ((peak - nav) / peak).max()
    print(f"\nnaive always-short-perp carry (cost-free, hedged price P&L≈0):")
    print(f"  cumulative={total*100:+.1f}%  CAGR={cagr*100:+.2f}%/yr  "
          f"Sharpe≈{sharpe:.2f}  maxDD={maxdd*100:.1f}%")

    print(f"\nby year (annualized mean funding, %/yr — watch the 2025 cold-water):")
    yrs = np.array([_year(x) for x in t])
    for y in sorted(set(yrs.tolist())):
        m = yrs == y
        print(f"  {y}: ann={ann(rate[m].mean())*100:+6.2f}%/yr  "
              f"pos={ (rate[m] > 0).mean()*100:4.0f}%  n={m.sum()}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--start", default="2019-01-01")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--no-fetch", action="store_true", help="re-characterize cached CSV")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    csv_path = args.out / f"funding_{args.symbol}_8h.csv"

    if not args.no_fetch:
        start_ms = int(datetime.strptime(args.start, "%Y-%m-%d")
                       .replace(tzinfo=timezone.utc).timestamp() * 1000)
        end_ms = int(time.time() * 1000)
        print(f"fetching {args.symbol} funding {args.start} → now ...")
        raw = fetch_all(args.symbol, start_ms, end_ms)
        with csv_path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["funding_time_ms", "funding_rate", "mark_price"])
            for r in raw:
                w.writerow([r["fundingTime"], r["fundingRate"], r.get("markPrice", "")])
        print(f"wrote {len(raw)} rows → {csv_path}")

    with csv_path.open() as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise SystemExit("no rows; run without --no-fetch first")
    characterize(rows)


if __name__ == "__main__":
    main()
