"""
run_cross_sectional.py — 分叉 B 驱动：多资产 1d CSV → 横截面 IC 诊断 + 负控。

数据 = 一篮子 symbol 的 bars-export CSV（每个文件名形如 `BTCUSDT_1d.csv`，symbol 取
下划线前缀）。先把篮子 1d ingest 进 meta DB（datafeeder --config metaopt）再逐个导出：
    for s in BTCUSDT ETHUSDT ...; do
        /tmp/bars-export --config research/optuna_ga_meta/config.metaopt.yaml \
            --pair $s --interval 1d --out /tmp/cs/${s}_1d.csv
    done

然后（从 research/factor_lab 目录）：
    ../optuna_toy/.venv/bin/python run_cross_sectional.py --bars-glob '/tmp/cs/*_1d.csv' \
        --interval-ms 86400000 --family tsm --windows 20 50 100 --horizons 1 5 20 \
        --min-assets 5 --n-perm 1000

对每个 (因子, L, h) 打印横截面诊断卡 + 5 项横截面负控裁决。reversed_time 由本驱动在
反向序列上**重算**因子（保实时间戳对齐，build_panel 按 open_time 归位）。
"""

from __future__ import annotations

import argparse
import glob
import os

import numpy as np

from cross_sectional import (
    build_panel,
    cs_control_doubled_fees,
    cs_control_label_shuffle,
    cs_control_one_bar_delay,
    cs_control_random_factor,
    cs_control_reversed_time,
    diagnose_cs,
    _mean_ic,
)
from data import detect_gaps, load_bars, log_price, reverse_gap_mask
from diagnostics import forward_log_return
from factors import channel_position, d_high, d_low, tsm_return, tsm_volnorm
from negative_controls import BatteryResult


def _builders(family: str, L: int, atr_period: int, vol_window: int):
    """名字 → (x, hi, lo, is_gap) -> 因子序列（exclude_current 用 Phase 2/3 默认 True）。"""
    if family == "channel":
        return {
            f"pos_t[L={L}]": lambda x, hi, lo, g: channel_position(x, L, is_gap=g),
            f"d_high[L={L},atr={atr_period}]": lambda x, hi, lo, g: d_high(
                x, hi, lo, L, atr_period, is_gap=g
            ),
            f"d_low[L={L},atr={atr_period}]": lambda x, hi, lo, g: d_low(
                x, hi, lo, L, atr_period, is_gap=g
            ),
        }
    return {
        f"tsm_ret[L={L}]": lambda x, hi, lo, g: tsm_return(x, L, is_gap=g),
        f"tsm_vol[L={L},vw={vol_window}]": lambda x, hi, lo, g: tsm_volnorm(
            x, L, vol_window, is_gap=g
        ),
    }


def _per_asset(bars_by_sym, build, h, interval_ms, *, reverse: bool):
    """{sym: (open_time_key, factor, fwd)}；reverse=True 时在反向 OHLC 上因果重算，
    键仍用真实 open_time（build_panel 按 open_time 对齐，反转由键映射处理）。"""
    out = {}
    for sym, bars in bars_by_sym.items():
        ot = bars.open_time_ms
        g = detect_gaps(ot, interval_ms)
        x = log_price(bars.close)
        hi, lo = log_price(bars.high), log_price(bars.low)
        if reverse:
            x = np.ascontiguousarray(x[::-1])
            hi = np.ascontiguousarray(hi[::-1])
            lo = np.ascontiguousarray(lo[::-1])
            g = np.ascontiguousarray(reverse_gap_mask(g))
            fac = build(x, hi, lo, g)
            fwd = forward_log_return(x, h, is_gap=g)
            key = np.ascontiguousarray(ot[::-1])
        else:
            fac = build(x, hi, lo, g)
            fwd = forward_log_return(x, h, is_gap=g)
            key = ot
        out[sym] = (key, fac, fwd)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="分叉 B 横截面 IC 驱动")
    ap.add_argument("--bars-glob", required=True, help="如 '/tmp/cs/*_1d.csv'")
    ap.add_argument("--interval-ms", type=int, required=True)
    ap.add_argument("--family", choices=["channel", "tsm"], default="tsm")
    ap.add_argument("--windows", type=int, nargs="+", default=[20, 50, 100])
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    ap.add_argument("--atr-period", type=int, default=14)
    ap.add_argument("--vol-window", type=int, default=100)
    ap.add_argument("--min-assets", type=int, default=5)
    ap.add_argument("--ls-frac", type=float, default=0.3)
    ap.add_argument("--n-perm", type=int, default=1000)
    ap.add_argument("--round-trip-bps", type=float, default=30.0)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    paths = sorted(glob.glob(args.bars_glob))
    if not paths:
        raise SystemExit(f"no files match {args.bars_glob!r}")
    bars_by_sym = {}
    for p in paths:
        sym = os.path.basename(p).split("_")[0]
        bars_by_sym[sym] = load_bars(p)

    starts = {
        s: __import__("datetime").datetime.utcfromtimestamp(
            int(b.open_time_ms[0]) / 1000
        ).strftime("%Y-%m-%d")
        for s, b in bars_by_sym.items()
    }
    print(
        f"# assets={len(bars_by_sym)}  family={args.family}  min_assets={args.min_assets}  "
        f"n_perm={args.n_perm}  ls_frac={args.ls_frac}  round_trip={args.round_trip_bps}bps"
    )
    print("# " + "  ".join(f"{s}:{starts[s]}" for s in sorted(starts)) + "\n")

    for L in args.windows:
        builders = _builders(args.family, L, args.atr_period, args.vol_window)
        for name, build in builders.items():
            for h in args.horizons:
                pa = _per_asset(bars_by_sym, build, h, args.interval_ms, reverse=False)
                _, _, F, R = build_panel(pa)
                card = diagnose_cs(
                    f"{name} h={h}", F, R, h,
                    min_assets=args.min_assets, ls_frac=args.ls_frac,
                )
                par = _per_asset(bars_by_sym, build, h, args.interval_ms, reverse=True)
                _, _, Fr, Rr = build_panel(par)
                rev_mean = _mean_ic(Fr, Rr, args.min_assets)
                results = [
                    cs_control_label_shuffle(
                        F, R, min_assets=args.min_assets,
                        n_perm=args.n_perm, seed=args.seed,
                    ),
                    cs_control_random_factor(
                        F, R, min_assets=args.min_assets,
                        n_perm=args.n_perm, seed=args.seed,
                    ),
                    cs_control_one_bar_delay(F, R, min_assets=args.min_assets),
                    cs_control_reversed_time(card.mean_ic, rev_mean),
                    cs_control_doubled_fees(
                        F, R, frac=args.ls_frac, min_assets=args.min_assets,
                        round_trip_bps=args.round_trip_bps,
                    ),
                ]
                print(card.format())
                print(BatteryResult(f"{name} h={h}", results).format())
                print()


if __name__ == "__main__":
    main()
