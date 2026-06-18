"""
cross_sectional.py — 分叉 B「放宽口径」：多资产横截面 IC harness。

A（换原料 TSM）证伪后取分叉 B：把 IC 从**单资产跨时间**换成**每个时点跨资产**。
这换的是维度，不是又一个价格变换——而且结构上**绕开 A 的败因**：A 死在 phase_random
（单序列的时间自相关即可伪造时序 IC）；横截面 IC 在一个时点上跨资产比较，单个序列的
时间持续性不再直接制造 IC。横截面动量是否真有 edge，是这条线要回答的新问题。

流程：每个时点 t，跨资产按因子值排序，与跨资产前向收益算 Spearman → 得一条 IC 时间序列
{ic_t} → 看 mean IC / IR / 对 IC 序列做 Newey-West t（IC 序列因重叠前向收益仍自相关）。

横截面负控（§6.6 的横截面改写）：
  1. cs_label_shuffle  —— 每个 t 独立打乱**资产标签**，破坏因子↔收益的横截面对齐（首要 null）。
  2. cs_random_factor  —— 用逐资产 AR(1)（φ 匹配真因子每列）的随机面板替换因子。这是 A 杀手
                          的横截面对应物：检验横截面 IC 是不是仅靠**逐资产时间持续性**伪造。
  3. one_bar_delay     —— 因子整体延迟一根（逐资产）→ mean IC 保留率。
  4. reversed_time     —— 反向时间重算因子（驱动层重建）→ 反向 mean IC 不应同等。
  5. doubled_fees      —— 多空组合（顶 frac − 底 frac）单期价差须清掉 2× 成本。

（phase_random / exclude_current 不直接迁移：前者的单序列自相关 artifact 在横截面下的对应物
就是 cs_random_factor；后者是因子的边界 look-ahead 属性，已在 Phase 3 逐资产层验过。）

只用 numpy + stdlib（research venv 无 scipy/pandas）。纯只读、离线、不进 server path。
复用 diagnostics.py 的统计原语 + negative_controls.py 的 ControlResult/BatteryResult。
阈值沿用 negative_controls.py 顶部的 [INVENTED v1] 研究判断值。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from diagnostics import _auto_nw_lag, _pearson, _rankdata, _spearman
from negative_controls import (
    ALPHA,
    DEFAULT_N_PERM,
    DEFAULT_ROUND_TRIP_BPS,
    DELAY_MIN_RETENTION,
    REVERSE_MAX_RATIO,
    ControlResult,
    ar1_coef,
    ar1_surrogate,
)

NAN = np.nan

# 横截面 [INVENTED v1] 阈值
DEFAULT_MIN_ASSETS = 5     # 一个时点至少多少个有效资产才算横截面 IC（否则秩相关无意义）
DEFAULT_LS_FRAC = 0.3      # 多空组合的顶/底分位比例（terciles，对小 N 稳健）


# ----------------------------------------------------------- 面板对齐

def build_panel(
    per_asset: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]],
) -> tuple[np.ndarray, list[str], np.ndarray, np.ndarray]:
    """把 {symbol: (open_time_ms, factor, fwd)} 对齐成面板。

    返回 (times, symbols, F, R)：times = 所有资产 open_time 的并集（升序）；F/R = [T, A]
    矩阵，F[t,a] / R[t,a] = 资产 a 在时点 times[t] 的因子值 / 前向收益，缺失（无该 bar /
    暖机 / 缺口）= NaN。日线 UTC bar 跨资产 open_time 天然对齐，按 open_time 键归位即可。
    """
    symbols = sorted(per_asset)
    all_times = np.unique(
        np.concatenate([per_asset[s][0] for s in symbols])
    )
    pos = {int(t): i for i, t in enumerate(all_times)}
    T, A = len(all_times), len(symbols)
    F = np.full((T, A), NAN)
    R = np.full((T, A), NAN)
    for a, s in enumerate(symbols):
        ot, fac, fwd = per_asset[s]
        rows = np.fromiter((pos[int(t)] for t in ot), dtype=np.int64, count=len(ot))
        F[rows, a] = fac
        R[rows, a] = fwd
    return all_times, symbols, F, R


# ----------------------------------------------------------- 横截面 IC

def cross_sectional_ic(
    F: np.ndarray, R: np.ndarray, min_assets: int = DEFAULT_MIN_ASSETS
) -> np.ndarray:
    """逐时点跨资产 Spearman Rank-IC → ic[T]。某行有效资产 < min_assets → NaN。"""
    T = F.shape[0]
    ic = np.full(T, NAN)
    for t in range(T):
        f, r = F[t], R[t]
        m = np.isfinite(f) & np.isfinite(r)
        if int(m.sum()) >= min_assets:
            ic[t] = _spearman(f[m], r[m])
    return ic


def nw_mean_t(series: np.ndarray, nw_lag: int) -> tuple[float, float, int]:
    """IC 序列均值的 Newey-West (HAC) t 值：v_t = μ + e_t，HAC 修正 μ̂ 的方差。
    返回 (mean, t, n_valid)。重叠前向收益令 IC 序列自相关 → 朴素 t 虚高，必须 HAC。"""
    v = series[np.isfinite(series)]
    n = len(v)
    if n < 3:
        return NAN, NAN, n
    mean = float(v.mean())
    e = v - mean
    s = float(np.sum(e * e))  # γ0·n
    for lag in range(1, min(nw_lag, n - 1) + 1):
        w = 1.0 - lag / (nw_lag + 1)
        s += 2.0 * w * float(np.sum(e[lag:] * e[:-lag]))
    var_mean = s / (n * n)  # Var(μ̂) = LRV/n = s/n²
    if var_mean <= 0:
        return mean, NAN, n
    return mean, mean / float(np.sqrt(var_mean)), n


def long_short_spread(
    F: np.ndarray, R: np.ndarray, *,
    frac: float = DEFAULT_LS_FRAC, min_assets: int = DEFAULT_MIN_ASSETS,
) -> np.ndarray:
    """每个时点按因子排序，做多顶 frac、做空底 frac，spread_t = mean(R_top) − mean(R_bot)。
    单期（h 视界）对数收益单位。有效资产 < min_assets → NaN。"""
    T = F.shape[0]
    sp = np.full(T, NAN)
    for t in range(T):
        f, r = F[t], R[t]
        m = np.isfinite(f) & np.isfinite(r)
        n = int(m.sum())
        if n < min_assets:
            continue
        fr, rr = f[m], r[m]
        k = max(1, int(np.floor(frac * n)))
        order = np.argsort(fr, kind="stable")
        bot = rr[order[:k]].mean()
        top = rr[order[-k:]].mean()
        sp[t] = float(top - bot)
    return sp


# ----------------------------------------------------------- 诊断卡

@dataclass(frozen=True)
class CSCard:
    name: str
    horizon: int
    nw_lag: int
    n_periods: int       # 有效横截面 IC 的时点数
    avg_assets: float    # 每个有效时点的平均资产数
    mean_ic: float       # 横截面 Rank-IC 的时间均值
    ir: float            # mean_ic / std(ic)
    nw_t: float          # IC 序列均值的 NW t
    hit_rate: float      # ic_t > 0 的比例
    ls_spread_bps: float # 多空组合平均单期价差（bps）

    def format(self) -> str:
        return (
            f"=== {self.name}  (h={self.horizon}, NW lag={self.nw_lag}) ===\n"
            f"  n_periods={self.n_periods}  avg_assets={self.avg_assets:.1f}\n"
            f"  mean cross-sec Rank-IC={self.mean_ic:+.4f}  IR={self.ir:+.3f}  "
            f"Newey-West t={self.nw_t:+.2f}\n"
            f"  hit-rate(ic>0)={self.hit_rate:.1%}  "
            f"long-short spread={self.ls_spread_bps:+.1f}bps/period"
        )


def diagnose_cs(
    name: str, F: np.ndarray, R: np.ndarray, h: int, *,
    min_assets: int = DEFAULT_MIN_ASSETS, ls_frac: float = DEFAULT_LS_FRAC,
    nw_lag: int | None = None,
) -> CSCard:
    ic = cross_sectional_ic(F, R, min_assets)
    valid = np.isfinite(ic)
    n_periods = int(valid.sum())
    if nw_lag is None:
        nw_lag = _auto_nw_lag(n_periods, h)
    mean_ic, nw_t, _ = nw_mean_t(ic, nw_lag)
    v = ic[valid]
    std = float(v.std(ddof=1)) if n_periods > 1 else NAN
    ir = mean_ic / std if std and std > 0 else NAN
    hit = float((v > 0).mean()) if n_periods else NAN
    # 每个有效时点的资产数
    counts = np.sum(np.isfinite(F) & np.isfinite(R), axis=1)[valid]
    avg_assets = float(counts.mean()) if n_periods else NAN
    sp = long_short_spread(F, R, frac=ls_frac, min_assets=min_assets)
    ls_bps = float(np.nanmean(sp)) * 1e4 if np.any(np.isfinite(sp)) else NAN
    return CSCard(
        name=name, horizon=h, nw_lag=nw_lag, n_periods=n_periods,
        avg_assets=avg_assets, mean_ic=mean_ic, ir=ir, nw_t=nw_t,
        hit_rate=hit, ls_spread_bps=ls_bps,
    )


# ----------------------------------------------------------- 横截面负控

def _mean_ic(F: np.ndarray, R: np.ndarray, min_assets: int) -> float:
    ic = cross_sectional_ic(F, R, min_assets)
    v = ic[np.isfinite(ic)]
    return float(v.mean()) if len(v) else NAN


def _empirical_p(real: float, null: np.ndarray) -> float:
    count = int(np.sum(np.abs(null) >= abs(real)))
    return (count + 1) / (len(null) + 1)


def cs_control_label_shuffle(
    F: np.ndarray, R: np.ndarray, *,
    min_assets: int = DEFAULT_MIN_ASSETS, n_perm: int = DEFAULT_N_PERM,
    seed: int = 0, alpha: float = ALPHA,
) -> ControlResult:
    """每个时点独立打乱资产标签的 null（破坏横截面对齐）。真横截面信号的实测 mean IC
    须落在该 null 之外。"""
    real = _mean_ic(F, R, min_assets)
    rng = np.random.default_rng(seed)
    T = F.shape[0]
    null = np.empty(n_perm)
    for p in range(n_perm):
        Fs = F.copy()
        for t in range(T):
            row = Fs[t]
            fin = np.isfinite(row)
            if int(fin.sum()) >= min_assets:
                idx = np.where(fin)[0]
                row[idx] = row[rng.permutation(idx)]
        null[p] = _mean_ic(Fs, R, min_assets)
    pval = _empirical_p(real, null)
    return ControlResult(
        "cs_label_shuffle", real, float(np.nanmean(null)), pval, pval < alpha,
        "实测 mean IC 在打乱资产标签 null 之外" if pval < alpha
        else "打乱资产标签后仍无法区分 → 横截面排序无信息",
    )


def cs_control_random_factor(
    F: np.ndarray, R: np.ndarray, *,
    min_assets: int = DEFAULT_MIN_ASSETS, n_perm: int = DEFAULT_N_PERM,
    seed: int = 0, alpha: float = ALPHA,
) -> ControlResult:
    """逐资产 AR(1)（φ 匹配真因子每列）随机面板 null —— A 杀手的横截面对应物：
    检验横截面 mean IC 是不是仅靠逐资产时间持续性伪造（而非真横截面信息）。"""
    real = _mean_ic(F, R, min_assets)
    A = F.shape[1]
    phis = np.array([ar1_coef(F[:, a]) for a in range(A)])
    finite_mask = np.isfinite(F)
    rng = np.random.default_rng(seed)
    T = F.shape[0]
    null = np.empty(n_perm)
    for p in range(n_perm):
        Fn = np.full((T, A), NAN)
        for a in range(A):
            phi = phis[a] if np.isfinite(phis[a]) else 0.0
            col = ar1_surrogate(T, phi, rng)
            Fn[finite_mask[:, a], a] = col[finite_mask[:, a]]
        null[p] = _mean_ic(Fn, R, min_assets)
    pval = _empirical_p(real, null)
    return ControlResult(
        "cs_random_factor", real, float(np.nanmean(null)), pval, pval < alpha,
        "实测 mean IC 在逐资产 AR(1) 随机面板 null 之外（非持续性artifact）" if pval < alpha
        else "逐资产 AR(1) 随机面板即可复现 → 仅持续性artifact，非真横截面信息",
    )


def cs_control_one_bar_delay(
    F: np.ndarray, R: np.ndarray, *,
    min_assets: int = DEFAULT_MIN_ASSETS, min_retention: float = DELAY_MIN_RETENTION,
) -> ControlResult:
    """因子整体延迟一根 bar（逐资产，行下移一格）→ mean IC 保留率。"""
    real = _mean_ic(F, R, min_assets)
    Fd = np.full_like(F, NAN)
    Fd[1:] = F[:-1]
    delayed = _mean_ic(Fd, R, min_assets)
    ret = delayed / real if real != 0 and np.isfinite(real) else NAN
    passed = bool(np.isfinite(ret) and ret >= min_retention)
    return ControlResult(
        "one_bar_delay", real, delayed, NAN, passed,
        f"延迟后保住 {ret:.0%} mean IC（≥{min_retention:.0%}）" if passed
        else f"延迟后 mean IC 崩塌（保住 {ret:.0%}）→ 吃确认时点/泄漏嫌疑",
    )


def cs_control_reversed_time(
    real_mean_ic: float, reversed_mean_ic: float, *, max_ratio: float = REVERSE_MAX_RATIO,
) -> ControlResult:
    """反向时间比较器（反向面板由驱动层重建后传入）。反向 |mean IC| 须 < 正向。"""
    ratio = (
        abs(reversed_mean_ic) / abs(real_mean_ic)
        if real_mean_ic != 0 and np.isfinite(real_mean_ic) else NAN
    )
    passed = bool(np.isfinite(ratio) and ratio < max_ratio)
    return ControlResult(
        "reversed_time", real_mean_ic, reversed_mean_ic, NAN, passed,
        f"反向 |mean IC| 仅正向的 {ratio:.0%}（<{max_ratio:.0%}）→ 有时间之矢" if passed
        else f"反向 |mean IC| 达正向的 {ratio:.0%} → 倒放也成立=伪影",
    )


def cs_control_doubled_fees(
    F: np.ndarray, R: np.ndarray, *,
    frac: float = DEFAULT_LS_FRAC, min_assets: int = DEFAULT_MIN_ASSETS,
    round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS,
) -> ControlResult:
    """多空组合平均单期价差须清掉 2× 往返成本（粗粒度成本余量筛，非回测）。"""
    sp = long_short_spread(F, R, frac=frac, min_assets=min_assets)
    spread_bps = float(np.nanmean(sp)) * 1e4 if np.any(np.isfinite(sp)) else NAN
    hurdle = 2.0 * round_trip_bps
    net = abs(spread_bps) - hurdle
    passed = bool(np.isfinite(net) and net > 0)
    return ControlResult(
        "doubled_fees", spread_bps, net, NAN, passed,
        f"|多空价差| {abs(spread_bps):.1f}bps − 翻倍成本 {hurdle:.0f}bps = 净 {net:+.1f}bps"
        + ("" if passed else " ≤0 → 清不掉 2× 成本"),
    )
