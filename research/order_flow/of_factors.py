"""
of_factors.py — order-flow 因子（W3 数据线分叉，零引擎风险）。

核心量 = **主动买卖不平衡**（taker-buy/sell imbalance）：
    OFI_t = (taker_buy − taker_sell) / volume = (2·taker_buy − volume) / volume  ∈ [−1, 1]
>0 = 主动买盘占优（吃单方向偏多）。这是 bar t 收盘即知的量，预测 r_{t→t+h} → 因果。

**为什么换它**：A/B/B′ 的价格-only 因子都死在"保自相关 null"——因子自身 φ≈0.8–0.9 的
持续性即可伪造 IC。**单根 OFI 的自相关远低于价格动量**（吃单方向 day-to-day 更接近白噪声
+ 信号），所以若它有 IC，匹配其低 φ 的随机面板**未必**复现 → 有机会过 random_factor/phase_random
这道之前过不了的关。smoothed 版（滚动均值）会更持续，作对照——持续性越高越像价格动量的覆辙。
"""

from __future__ import annotations

import numpy as np

NAN = np.nan


def order_flow_imbalance(taker_buy: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """单根主动买卖不平衡 OFI_t ∈ [−1,1]，因果（bar t 收盘即知）。volume<=0 → NaN。"""
    out = np.full(len(volume), NAN)
    v = volume > 0
    out[v] = (2.0 * taker_buy[v] - volume[v]) / volume[v]
    return out


def smoothed_ofi(
    taker_buy: np.ndarray, volume: np.ndarray, L: int, *, is_gap: np.ndarray | None = None
) -> np.ndarray:
    """OFI 的 L 期滚动均值（持续买卖压力），因果。暖机/跨缺口 = NaN。

    对照因子：比单根 OFI 更持续，用来看"持续性是否又把它推回价格动量的覆辙"。
    """
    if L < 1:
        raise ValueError("smoothed_ofi: L must be >= 1")
    ofi = order_flow_imbalance(taker_buy, volume)
    n = len(ofi)
    out = np.full(n, NAN)
    for t in range(L - 1, n):
        if is_gap is not None and np.any(is_gap[t - L + 1 : t + 1]):
            continue
        w = ofi[t - L + 1 : t + 1]
        if np.all(np.isfinite(w)):
            out[t] = w.mean()
    return out
