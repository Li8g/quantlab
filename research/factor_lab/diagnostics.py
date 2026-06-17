"""
diagnostics.py — 因子诊断 harness（W3 因子流水线 Phase 2）。

对**单资产时间序列**因子做 GA 介入前的纯因子层评估（§13.4 / §15.3）：
  - IC / Rank-IC：因子 x_t 对未来 h 期对数收益 r_{t→t+h} 的（秩）相关；
  - IR：把序列分块、逐块算 Rank-IC，取均值/标准差之比，看**稳定性**而非仅均值；
  - 5 层分层回测：按因子分位分 5 桶，看未来收益单调性（§13.4）；
  - 有效样本量：非 NaN 对数 + 自相关调整后的独立观测数（§13.4，暴露稀疏/阶梯版弱势）；
  - **Newey–West 调整 t 值**：重叠的 h 期前向收益 + 阶梯型极值因子都有强人为自相关，
    朴素 t 虚高；HAC 修正后才可信（§12.2 坑2 / §13.4）。

只用 numpy + stdlib（research venv 无 scipy/pandas）。纯只读、离线、不进 server path。

因果对齐：因子 x_t 只用 ≤t 的 bar（由 factors.py 保证），前向收益 r_{t→t+h} 用未来
bar——这正是"预测力"的定义，不是 look-ahead。评估时丢弃任一端为 NaN 的对。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

NAN = np.nan


# ----------------------------------------------------------- 基础统计（无 scipy）

def _rankdata(a: np.ndarray) -> np.ndarray:
    """平均秩（并列取平均），等价 scipy.stats.rankdata(method='average')。"""
    n = len(a)
    order = np.argsort(a, kind="stable")
    ranks = np.empty(n, dtype=np.float64)
    ranks[order] = np.arange(n, dtype=np.float64)
    sorted_a = a[order]
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sorted_a[j + 1] == sorted_a[i]:
            j += 1
        if j > i:
            ranks[order[i : j + 1]] = (i + j) / 2.0
        i = j + 1
    return ranks


def _pearson(x: np.ndarray, y: np.ndarray) -> float:
    xc, yc = x - x.mean(), y - y.mean()
    denom = np.sqrt(np.sum(xc * xc) * np.sum(yc * yc))
    if denom <= 0:
        return NAN
    return float(np.sum(xc * yc) / denom)


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    if len(x) < 3:
        return NAN
    return _pearson(_rankdata(x), _rankdata(y))


def _finite_pair(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """同时有限的子集，保持时间顺序。"""
    m = np.isfinite(x) & np.isfinite(y)
    return x[m], y[m]


# ----------------------------------------------------------- 前向收益 / IC

def forward_log_return(
    log_close: np.ndarray, h: int, *, is_gap: np.ndarray | None = None
) -> np.ndarray:
    """前向对数收益 r_{t→t+h} = x_{t+h} − x_t。末 h 根无定义 = NaN。

    is_gap（可选）：若 (t, t+h] 区间内含缺口，该段收益跨越缺失 bar，不是真实持有
      收益 → 置 NaN（§6.6 no-fake-trades）。"""
    if h < 1:
        raise ValueError("forward_log_return: h must be >= 1")
    n = len(log_close)
    r = np.full(n, NAN)
    if n > h:
        r[:-h] = log_close[h:] - log_close[:-h]
        if is_gap is not None:
            # bar t 的前向窗用到 (t, t+h]；其中任一 is_gap=True → 该段跨缺口。
            for t in range(n - h):
                if np.any(is_gap[t + 1 : t + h + 1]):
                    r[t] = NAN
    return r


def information_coefficient(
    factor: np.ndarray, fwd_ret: np.ndarray
) -> tuple[float, float]:
    """(Pearson IC, Spearman Rank-IC) over 同时有限的对。"""
    x, y = _finite_pair(factor, fwd_ret)
    if len(x) < 3:
        return NAN, NAN
    return _pearson(x, y), _spearman(x, y)


def blocked_rank_ic(
    factor: np.ndarray, fwd_ret: np.ndarray, n_blocks: int = 12
) -> tuple[float, float, float, int]:
    """把（时间序）有限对切成 n_blocks 等长块，逐块算 Rank-IC。
    返回 (mean, std, IR=mean/std, 用到的块数)。IR 衡量预测力稳定性（§13.4）。"""
    x, y = _finite_pair(factor, fwd_ret)
    if len(x) < 3 * 2:
        return NAN, NAN, NAN, 0
    ics = []
    for idx in np.array_split(np.arange(len(x)), n_blocks):
        if len(idx) >= 3:
            ic = _spearman(x[idx], y[idx])
            if np.isfinite(ic):
                ics.append(ic)
    if len(ics) < 2:
        return NAN, NAN, NAN, len(ics)
    arr = np.array(ics)
    mean = float(arr.mean())
    std = float(arr.std(ddof=1))
    ir = mean / std if std > 0 else NAN
    return mean, std, ir, len(arr)


# ----------------------------------------------------------- Newey–West t

def _auto_nw_lag(n: int, h: int) -> int:
    """带宽：至少覆盖 h 期重叠（h−1），并取 Newey–West 经验规则 ⌊4·(n/100)^(2/9)⌋。"""
    rule = int(4.0 * (n / 100.0) ** (2.0 / 9.0)) if n > 0 else 0
    return max(h - 1, rule, 0)


def newey_west_t(
    factor: np.ndarray, fwd_ret: np.ndarray, nw_lag: int
) -> tuple[float, float]:
    """OLS 斜率 β（fwd ~ factor）及其 Newey–West (HAC, Bartlett 核) t 值。

    重叠前向收益 + 阶梯型因子的自相关使朴素 t 虚高；HAC 修正动差序列 g_t = x̃_t·e_t
    的长程协方差。返回 (beta, t)。"""
    x, y = _finite_pair(factor, fwd_ret)
    n = len(x)
    if n < 3:
        return NAN, NAN
    xc, yc = x - x.mean(), y - y.mean()
    sxx = float(np.sum(xc * xc))
    if sxx <= 0:
        return NAN, NAN
    beta = float(np.sum(xc * yc) / sxx)
    e = yc - beta * xc
    g = xc * e
    s = float(np.sum(g * g))  # γ0
    for lag in range(1, min(nw_lag, n - 1) + 1):
        w = 1.0 - lag / (nw_lag + 1)
        s += 2.0 * w * float(np.sum(g[lag:] * g[:-lag]))
    var_beta = s / (sxx * sxx)
    if var_beta <= 0:
        return beta, NAN
    return beta, beta / float(np.sqrt(var_beta))


# ----------------------------------------------------------- 分层 / 有效样本

def quantile_backtest(
    factor: np.ndarray, fwd_ret: np.ndarray, n_bins: int = 5
) -> tuple[np.ndarray, float, float]:
    """按因子分位分 n_bins 桶，返回 (每桶前向收益均值, 顶−底 spread, 单调性 Spearman)。

    单调性 = bin 序号 vs bin 均值的 Spearman（+1=完美递增）。"""
    x, y = _finite_pair(factor, fwd_ret)
    means = np.full(n_bins, NAN)
    if len(x) < n_bins:
        return means, NAN, NAN
    ranks = _rankdata(x)
    bins = np.clip((ranks * n_bins / len(x)).astype(int), 0, n_bins - 1)
    for b in range(n_bins):
        sel = bins == b
        if np.any(sel):
            means[b] = float(y[sel].mean())
    spread = float(means[-1] - means[0])
    mono = _spearman(np.arange(n_bins, dtype=np.float64), means)
    return means, spread, mono


def effective_sample(factor: np.ndarray, nw_lag: int) -> tuple[int, float]:
    """返回 (非 NaN 观测数 n, 自相关调整后的有效样本数 n_eff)。

    n_eff = n / (1 + 2·Σ_l w_l·ρ_l)（Bartlett 加权因子自相关，下限 1 → n_eff ≤ n）。
    阶梯型因子 ρ 高 → n_eff ≪ n，量化其统计弱势（§13.4）。"""
    x = factor[np.isfinite(factor)]
    n = len(x)
    if n < 2:
        return n, float(n)
    xc = x - x.mean()
    g0 = float(np.sum(xc * xc))
    if g0 <= 0:
        return n, float(n)
    denom = 1.0
    for lag in range(1, min(nw_lag, n - 1) + 1):
        w = 1.0 - lag / (nw_lag + 1)
        denom += 2.0 * w * float(np.sum(xc[lag:] * xc[:-lag]) / g0)
    denom = max(denom, 1.0)
    return n, n / denom


# ----------------------------------------------------------- 诊断卡

@dataclass(frozen=True)
class DiagnosticCard:
    name: str
    horizon: int
    nw_lag: int
    n_valid: int
    n_eff: float
    ic_pearson: float
    rank_ic: float
    ic_mean: float       # 分块 Rank-IC 均值
    ic_std: float
    ir: float            # ic_mean / ic_std
    n_blocks: int
    beta: float
    nw_t: float
    quantile_means: np.ndarray
    quantile_spread: float
    monotonicity: float

    def format(self) -> str:
        q = " ".join(f"{m:+.4f}" for m in self.quantile_means)
        return (
            f"=== {self.name}  (h={self.horizon}, NW lag={self.nw_lag}) ===\n"
            f"  n_valid={self.n_valid}  n_eff={self.n_eff:.1f}  "
            f"(独立度 {self.n_eff / self.n_valid:.2f})\n"
            f"  IC(pearson)={self.ic_pearson:+.4f}  Rank-IC={self.rank_ic:+.4f}\n"
            f"  blocked Rank-IC: mean={self.ic_mean:+.4f} std={self.ic_std:.4f} "
            f"IR={self.ir:+.3f} (k={self.n_blocks})\n"
            f"  beta={self.beta:+.4g}  Newey-West t={self.nw_t:+.2f}\n"
            f"  quintiles[{q}]  spread={self.quantile_spread:+.4f}  "
            f"monotonicity={self.monotonicity:+.3f}"
        )


def diagnose(
    name: str,
    factor: np.ndarray,
    log_close: np.ndarray,
    h: int,
    *,
    nw_lag: int | None = None,
    is_gap: np.ndarray | None = None,
    n_bins: int = 5,
    n_blocks: int = 12,
) -> DiagnosticCard:
    """对一个因子序列产出一张诊断卡（§13.4 全套指标）。"""
    fwd = forward_log_return(log_close, h, is_gap=is_gap)
    x, y = _finite_pair(factor, fwd)
    n_valid = len(x)
    if nw_lag is None:
        nw_lag = _auto_nw_lag(n_valid, h)
    ic_p, rank_ic = information_coefficient(factor, fwd)
    ic_mean, ic_std, ir, n_blk = blocked_rank_ic(factor, fwd, n_blocks)
    beta, nw_t = newey_west_t(factor, fwd, nw_lag)
    q_means, spread, mono = quantile_backtest(factor, fwd, n_bins)
    _, n_eff = effective_sample(x, nw_lag)
    return DiagnosticCard(
        name=name,
        horizon=h,
        nw_lag=nw_lag,
        n_valid=n_valid,
        n_eff=n_eff,
        ic_pearson=ic_p,
        rank_ic=rank_ic,
        ic_mean=ic_mean,
        ic_std=ic_std,
        ir=ir,
        n_blocks=n_blk,
        beta=beta,
        nw_t=nw_t,
        quantile_means=q_means,
        quantile_spread=spread,
        monotonicity=mono,
    )
