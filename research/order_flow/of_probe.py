"""
of_probe.py — order-flow 因子 Phase 2/3 探针（复用 factor_lab harness）。

对 OFI（单根主动买卖不平衡）+ smoothed_ofi（滚动均值对照）跑：
  - 诊断：Rank-IC / Newey-West t / 分块 IR / 分层（factor_lab.diagnostics.diagnose）；
  - 负控关键项：label_shuffle / phase_random / random_factor（杀死 A/B 的三关）+
    one_bar_delay + doubled_fees。

核心问题：单根 OFI 的自相关远低于价格动量——它的 IC 能否过 phase_random/random_factor？

跑（从 research/order_flow 目录，先 fetch_archives 出 CSV）：
    ../optuna_toy/.venv/bin/python of_probe.py --bars /tmp/of/BTCUSDT_1d_of.csv \
        --windows 1 5 10 20 --horizons 1 5 20 --n-perm 1000
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "factor_lab"))

from data import detect_gaps, log_price  # noqa: E402  (factor_lab)
from diagnostics import _finite_pair, _spearman, diagnose, forward_log_return  # noqa: E402
from negative_controls import (  # noqa: E402
    BatteryResult,
    control_doubled_fees,
    control_label_shuffle,
    control_one_bar_delay,
    control_phase_randomization,
    control_random_factor,
)
from of_data import load_of  # noqa: E402
from of_factors import order_flow_imbalance, smoothed_ofi  # noqa: E402

DAY_MS = 86_400_000


def main() -> None:
    ap = argparse.ArgumentParser(description="order-flow Phase 2/3 探针")
    ap.add_argument("--bars", required=True)
    ap.add_argument("--interval-ms", type=int, default=DAY_MS, help="bar 间隔(ms)；1h=3600000")
    ap.add_argument("--windows", type=int, nargs="+", default=[1, 5, 10, 20],
                    help="smoothed_ofi 窗口；1 = 单根 OFI（原始）")
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    ap.add_argument("--n-perm", type=int, default=1000)
    ap.add_argument("--round-trip-bps", type=float, default=30.0)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    b = load_of(args.bars)
    is_gap = detect_gaps(b.open_time_ms, args.interval_ms)
    x = log_price(b.close)
    raw_ofi = order_flow_imbalance(b.taker_buy_base, b.volume)
    print(f"# bars={len(b)}  gaps={int(is_gap.sum())}  mean OFI={np.nanmean(raw_ofi):+.4f}  file={args.bars}\n")

    for L in args.windows:
        fac = raw_ofi if L == 1 else smoothed_ofi(b.taker_buy_base, b.volume, L, is_gap=is_gap)
        name = "ofi[raw]" if L == 1 else f"ofi[L={L}]"
        for h in args.horizons:
            print(diagnose(name, fac, x, h, is_gap=is_gap).format())
            fwd = forward_log_return(x, h, is_gap=is_gap)
            results = [
                control_label_shuffle(fac, fwd, n_perm=args.n_perm, seed=args.seed),
                control_phase_randomization(fac, fwd, n_perm=args.n_perm, seed=args.seed),
                control_random_factor(fac, fwd, n_perm=args.n_perm, seed=args.seed),
                control_one_bar_delay(fac, fwd),
                control_doubled_fees(fac, fwd, round_trip_bps=args.round_trip_bps),
            ]
            print(BatteryResult(f"{name} h={h}", results).format())
            print()


if __name__ == "__main__":
    main()
