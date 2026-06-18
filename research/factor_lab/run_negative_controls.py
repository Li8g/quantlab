"""
run_negative_controls.py — Phase 3 驱动：bars CSV → 因子 → 负控全家桶（§6.6）。

对每个 (因子, L, h) 跑 7 项负控并打一张卡 + SURVIVES/FLAGGED 裁决。复用 Phase 2 的
数据/因子层；reversed_time 与 exclude_current 需**重算因子**（不是改数组），故在本驱动
里用真因子函数重建：reversed_time 把 OHLC 整段反向后因果重算，exclude_current 重算
含当前 bar 的版本——两者的 IC 喂给 negative_controls 的比较器。

跑法（从 research/factor_lab 目录；先有 bars-export 的 CSV）：
    ../optuna_toy/.venv/bin/python run_negative_controls.py --bars /tmp/btc_1d.csv \
        --interval-ms 86400000 --windows 20 50 100 --horizons 1 5 20 --n-perm 1000

§13 纪律：默认在 v>0 采样上跑（Phase 2 首跑显示 v>0 门控系统性加信息，是真正进晋级
讨论的形态）；--no-vfilter 可切回连续全样本。采样施加在诊断层、不烘焙进因子本体。
"""

from __future__ import annotations

import argparse

import numpy as np

from data import detect_gaps, load_bars, log_price, reverse_gap_mask
from diagnostics import _finite_pair, _spearman, forward_log_return
from factors import (
    channel_position,
    d_high,
    d_low,
    tsm_return,
    tsm_volnorm,
    velocity,
)
from negative_controls import (
    BatteryResult,
    control_doubled_fees,
    control_exclude_current,
    control_label_shuffle,
    control_one_bar_delay,
    control_phase_randomization,
    control_random_factor,
    control_reversed_time,
)


def _builders(family: str, L: int, atr_period: int, vol_window: int):
    """名字 → (x, hi, lo, is_gap, exclude_current) -> 因子序列。用于正向 / 反向 / 含当前 bar 重算。

    TSM 族无"当前 bar 落进极值窗"概念，故 builder 忽略 exc——exclude_current 负控因此
    退化为平凡通过（real_ic == ic_incl），如实反映 TSM 本就无边界 look-ahead。
    """
    if family == "channel":
        return {
            f"pos_t[L={L}]": lambda x, hi, lo, g, exc: channel_position(
                x, L, exclude_current=exc, is_gap=g
            ),
            f"d_high[L={L},atr={atr_period}]": lambda x, hi, lo, g, exc: d_high(
                x, hi, lo, L, atr_period, exclude_current=exc, is_gap=g
            ),
            f"d_low[L={L},atr={atr_period}]": lambda x, hi, lo, g, exc: d_low(
                x, hi, lo, L, atr_period, exclude_current=exc, is_gap=g
            ),
        }
    return {
        f"tsm_ret[L={L}]": lambda x, hi, lo, g, exc: tsm_return(x, L, is_gap=g),
        f"tsm_vol[L={L},vw={vol_window}]": lambda x, hi, lo, g, exc: tsm_volnorm(
            x, L, vol_window, is_gap=g
        ),
    }


def _vfilter(factor: np.ndarray, v: np.ndarray, on: bool) -> np.ndarray:
    if not on:
        return factor
    out = factor.copy()
    out[~(v > 0)] = np.nan
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Phase 3 负控全家桶驱动")
    ap.add_argument("--bars", required=True)
    ap.add_argument("--interval-ms", type=int, required=True)
    ap.add_argument("--windows", type=int, nargs="+", default=[20, 50, 100])
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    ap.add_argument("--atr-period", type=int, default=14)
    ap.add_argument(
        "--family",
        choices=["channel", "tsm"],
        default="channel",
        help="channel=pos_t/d_high/d_low；tsm=时序动量族（W3 分叉 A）",
    )
    ap.add_argument("--vol-window", type=int, default=100, help="tsm_volnorm 的 σ̂ 窗口")
    ap.add_argument("--n-perm", type=int, default=1000, help="null 重抽样次数")
    ap.add_argument("--round-trip-bps", type=float, default=30.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-vfilter", action="store_true", help="关掉 v>0 采样，跑连续全样本")
    args = ap.parse_args()

    bars = load_bars(args.bars)
    is_gap = detect_gaps(bars.open_time_ms, args.interval_ms)
    x = log_price(bars.close)
    hi, lo = log_price(bars.high), log_price(bars.low)
    v = velocity(x, 1)
    vf = not args.no_vfilter

    # 反向时间：OHLC + gap 整段反向（连续内存副本），因果因子在其上重算。
    xr = np.ascontiguousarray(x[::-1])
    hir, lor = np.ascontiguousarray(hi[::-1]), np.ascontiguousarray(lo[::-1])
    gr = np.ascontiguousarray(reverse_gap_mask(is_gap))
    vr = velocity(xr, 1)

    print(
        f"# bars={len(bars)}  gaps={int(is_gap.sum())}  vfilter={vf}  "
        f"n_perm={args.n_perm}  round_trip={args.round_trip_bps}bps  file={args.bars}\n"
    )

    for L in args.windows:
        builders = _builders(args.family, L, args.atr_period, args.vol_window)
        rbuilders = _builders(args.family, L, args.atr_period, args.vol_window)  # 同构，作用于反向序列
        for name, build in builders.items():
            f_excl = _vfilter(build(x, hi, lo, is_gap, True), v, vf)
            f_incl = _vfilter(build(x, hi, lo, is_gap, False), v, vf)
            # 反向序列上的同名因子（含当前 bar 默认 True）+ 反向 v>0 采样。
            f_rev = _vfilter(rbuilders[name](xr, hir, lor, gr, True), vr, vf)
            for h in args.horizons:
                fwd = forward_log_return(x, h, is_gap=is_gap)
                fwd_r = forward_log_return(xr, h, is_gap=gr)
                real_ic = _spearman(*_finite_pair(f_excl, fwd))
                rev_ic = _spearman(*_finite_pair(f_rev, fwd_r))
                ic_incl = _spearman(*_finite_pair(f_incl, fwd))
                results = [
                    control_label_shuffle(
                        f_excl, fwd, n_perm=args.n_perm, seed=args.seed
                    ),
                    control_phase_randomization(
                        f_excl, fwd, n_perm=args.n_perm, seed=args.seed
                    ),
                    control_random_factor(
                        f_excl, fwd, n_perm=args.n_perm, seed=args.seed
                    ),
                    control_one_bar_delay(f_excl, fwd),
                    control_reversed_time(real_ic, rev_ic),
                    control_exclude_current(real_ic, ic_incl),
                    control_doubled_fees(
                        f_excl, fwd, round_trip_bps=args.round_trip_bps
                    ),
                ]
                label = f"{name} h={h}" + (" |v>0" if vf else "")
                print(BatteryResult(label, results).format())
                print()


if __name__ == "__main__":
    main()
