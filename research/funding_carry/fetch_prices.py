"""
fetch_prices.py — pull Binance spot + USDⓂ-perp 8h klines (OPEN price at each
8h boundary) over the funding-history range → out/prices_BTCUSDT_8h.csv.

Needed by carry.py to compute the REAL delta-neutral carry P&L (funding alone
is the cost-free fantasy; the basis = spot−perp price path is the realism
haircut). The funding response's markPrice is empty for ~61% of history, so we
fetch perp prices from fapi klines instead. OPEN price = price exactly at the
8h boundary, so consecutive-open returns are clean per-interval returns aligned
to funding settlement times.

Usage: ../optuna_toy/.venv/bin/python fetch_prices.py
"""
import argparse
import csv
import json
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SPOT = "https://api.binance.com/api/v3/klines"
PERP = "https://fapi.binance.com/fapi/v1/klines"
EIGHT_H_MS = 8 * 3600 * 1000


def fetch_opens(base: str, symbol: str, start_ms: int, end_ms: int) -> dict[int, float]:
    """Return {openTime_ms: open_price} for 8h klines in [start, end)."""
    # limit=1000 works for both spot (max 1000) and futures klines; paginate
    # by advancing startTime until an empty batch or no forward progress —
    # never break on len(batch)<limit (spot caps at 1000, which would stop early).
    seen, cur = {}, start_ms
    while cur < end_ms:
        url = f"{base}?symbol={symbol}&interval=8h&startTime={cur}&endTime={end_ms}&limit=1000"
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.loads(r.read() or b"[]")
        if not batch:
            break
        for b in batch:
            seen[int(b[0])] = float(b[1])  # index 1 = open
        nxt = int(batch[-1][0]) + 1
        if nxt <= cur:
            break
        cur = nxt
        time.sleep(0.15)
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--start", default="2019-09-01")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    start_ms = int(datetime.strptime(args.start, "%Y-%m-%d")
                   .replace(tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(time.time() * 1000)

    print(f"fetching spot 8h opens {args.start} → now ...")
    spot = fetch_opens(SPOT, args.symbol, start_ms, end_ms)
    print(f"  spot: {len(spot)} bars")
    print(f"fetching perp 8h opens ...")
    perp = fetch_opens(PERP, args.symbol, start_ms, end_ms)
    print(f"  perp: {len(perp)} bars")

    common = sorted(set(spot) & set(perp))
    path = args.out / f"prices_{args.symbol}_8h.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["open_time_ms", "spot_open", "perp_open"])
        for t in common:
            w.writerow([t, spot[t], perp[t]])
    d0 = datetime.fromtimestamp(common[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    d1 = datetime.fromtimestamp(common[-1] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    print(f"wrote {len(common)} aligned 8h rows ({d0} → {d1}) → {path}")


if __name__ == "__main__":
    main()
