"""
fetch_archives.py — 拉 binance.vision 月度 1d 归档，导出含 taker_buy 的扩展 CSV。

W3 数据线分叉「order-flow」：价格-only 三角度(A/B/B′)收口后转向新数据档。Binance 现货 K 线
本就带 `taker_buy_base/quote`（主动买入量），`internal/data/binance_archive.go` 解析了却因
`store.KLine` 无列而丢弃。为零引擎风险地探一探，直接从 data.binance.vision 月度归档拉，
不动 Go schema、不进 server path。只有过了 Phase 2/3 负控才谈加列 + GA。

归档行 12 列：openTime,open,high,low,close,volume,closeTime,quoteVol,nTrades,
              takerBuyBase,takerBuyQuote,ignore
新归档用**微秒**时间戳（16 位），旧的用毫秒（13 位）——统一归一到 ms。

输出 CSV 列：open_time_ms,close,volume,taker_buy_base（OFI 探针所需的最小集）。
URL 格式对齐 internal/data/binance_archive.go: MonthlyKlineURL（.zip 非 .csv.zip）。
"""

from __future__ import annotations

import argparse
import csv
import io
import urllib.error
import urllib.request
import zipfile

BASE = "https://data.binance.vision"


def _month_url(symbol: str, interval: str, year: int, month: int) -> str:
    return f"{BASE}/data/spot/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{year:04d}-{month:02d}.zip"


def _norm_ms(ts: int) -> int:
    """归档时间戳：>1e15 视为微秒 → /1000 转毫秒。"""
    return ts // 1000 if ts > 1_000_000_000_000_000 else ts


def fetch_symbol(symbol: str, interval="1d", start=(2017, 8), end=(2026, 6)) -> list[tuple[int, float, float, float]]:
    """逐月拉取 → [(open_time_ms, close, volume, taker_buy_base)]，按时间升序。
    404（未上市/未发布）跳过。"""
    rows: list[tuple[int, float, float, float]] = []
    y, m = start
    while (y, m) <= end:
        url = _month_url(symbol, interval, y, m)
        try:
            raw = urllib.request.urlopen(url, timeout=30).read()
            z = zipfile.ZipFile(io.BytesIO(raw))
            for line in z.read(z.namelist()[0]).decode().splitlines():
                c = line.split(",")
                if c[0].lower().startswith("open"):  # 个别归档带表头
                    continue
                rows.append((_norm_ms(int(c[0])), float(c[4]), float(c[5]), float(c[9])))
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        m += 1
        if m > 12:
            y, m = y + 1, 1
    rows.sort()
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="拉 binance.vision 1d 归档（含 taker_buy）")
    ap.add_argument("--symbols", nargs="+", required=True)
    ap.add_argument("--interval", default="1d")
    ap.add_argument("--out-dir", default="/tmp/of")
    ap.add_argument("--start", default="2017-08")
    ap.add_argument("--end", default="2026-06")
    args = ap.parse_args()
    import os

    os.makedirs(args.out_dir, exist_ok=True)
    sy, sm = (int(x) for x in args.start.split("-"))
    ey, em = (int(x) for x in args.end.split("-"))
    for sym in args.symbols:
        rows = fetch_symbol(sym, args.interval, (sy, sm), (ey, em))
        path = os.path.join(args.out_dir, f"{sym}_{args.interval}_of.csv")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["open_time_ms", "close", "volume", "taker_buy_base"])
            w.writerows(rows)
        print(f"{sym}: {len(rows)} rows -> {path}")


if __name__ == "__main__":
    main()
