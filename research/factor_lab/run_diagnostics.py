"""
run_diagnostics.py — Phase 2 驱动：bars CSV → 因子 → 诊断卡（含 §13 v>0 消融格）。

数据来自 cmd/bars-export（只读 OHLCV CSV）。先起 meta PG :5433 + 导出，例如：
    go build -o /tmp/bars-export ./cmd/bars-export
    /tmp/bars-export --pair BTCUSDT --interval 1d --out /tmp/btc_1d.csv  # 旗标以实现为准

然后（从 research/factor_lab 目录）：
    ../optuna_toy/.venv/bin/python run_diagnostics.py --bars /tmp/btc_1d.csv \
        --interval-ms 86400000 --windows 20 50 100 --horizons 1 5 20

对每个 (因子, L, h) 打印一张诊断卡，并对每个因子加一格 **v>0 消融**（仅在对数价
速度>0 的 bar 上评估）——采样施加在诊断层、不烘焙进因子本体（§13 纪律）。
"""

from __future__ import annotations

import argparse

import numpy as np

from data import detect_gaps, load_bars, log_price
from diagnostics import diagnose
from factors import (
    channel_position,
    d_high,
    d_low,
    tsm_return,
    tsm_volnorm,
    velocity,
)


def _mask_positive_velocity(factor: np.ndarray, v: np.ndarray) -> np.ndarray:
    """§13 消融：只保留 v>0 的 bar，其余置 NaN（诊断层采样，非因子改写）。"""
    out = factor.copy()
    out[~(v > 0)] = np.nan
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Phase 2 因子诊断驱动")
    ap.add_argument("--bars", required=True, help="bars-export CSV 路径")
    ap.add_argument("--interval-ms", type=int, required=True, help="标称 bar 间隔(毫秒)")
    ap.add_argument("--windows", type=int, nargs="+", default=[20, 50, 100])
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    ap.add_argument("--atr-period", type=int, default=14)
    ap.add_argument(
        "--family",
        choices=["channel", "tsm"],
        default="channel",
        help="channel=pos_t/d_high/d_low（价格通道）；tsm=时序动量族（W3 分叉 A）",
    )
    ap.add_argument("--vol-window", type=int, default=100, help="tsm_volnorm 的 σ̂ 窗口")
    args = ap.parse_args()

    bars = load_bars(args.bars)
    is_gap = detect_gaps(bars.open_time_ms, args.interval_ms)
    x = log_price(bars.close)
    hi, lo = log_price(bars.high), log_price(bars.low)
    v = velocity(x, 1)
    n_gap = int(is_gap.sum())
    print(f"# bars={len(bars)}  gaps={n_gap}  pair-file={args.bars}\n")

    for L in args.windows:
        if args.family == "channel":
            factors = {
                f"pos_t[L={L}]": channel_position(x, L, is_gap=is_gap),
                f"d_high[L={L},atr={args.atr_period}]": d_high(
                    x, hi, lo, L, args.atr_period, is_gap=is_gap
                ),
                f"d_low[L={L},atr={args.atr_period}]": d_low(
                    x, hi, lo, L, args.atr_period, is_gap=is_gap
                ),
            }
        else:  # tsm
            factors = {
                f"tsm_ret[L={L}]": tsm_return(x, L, is_gap=is_gap),
                f"tsm_vol[L={L},vw={args.vol_window}]": tsm_volnorm(
                    x, L, args.vol_window, is_gap=is_gap
                ),
            }
        for name, f in factors.items():
            for h in args.horizons:
                print(diagnose(name, f, x, h, is_gap=is_gap).format())
                print(
                    diagnose(
                        name + " |v>0", _mask_positive_velocity(f, v), x, h, is_gap=is_gap
                    ).format()
                )
                print()


if __name__ == "__main__":
    main()
