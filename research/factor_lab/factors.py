"""
factors.py — 价格因子实现（W3 因子流水线 Phase 1 + 1.5）。

全部**因果**（causal）：因子在 t 时刻的值只依赖 t 及之前的 bar，绝不看未来。
shift-invariance 测试（test_factor_lab.py）对每个因子断言"追加未来 bar 后 t 时刻
值不变"，自动拦截 look-ahead（§8.2 correctness 约束 + §6.6 负控纪律）。

§13 纪律：度量与采样正交。本模块只产出**连续度量**（每 bar 有值）；v>0 之类的
条件 / 采样在诊断层（Phase 2）施加，不烘焙进因子本体——否则无法归因是度量有效
还是采样有效。

vertical slice = pos_t（通道位置，§12.2）。pos_t 按 §12.2 权威公式实现为**通道
宽度归一化**的 [0,1] 量（(x−LL)/(HH−LL)），本身已无量纲、跨 regime 可比，**不用
ATR**——文档 §12.2/§15.2 已明确 pos_t 与极值距离 d_high/d_low 是**姊妹因子、不同
归一化**：ATR 归一化对应 d_high/d_low，pos_t 用通道宽度自归一化。

Phase 1.5 补齐姊妹因子 d_high/d_low（§12.2 ATR 归一化极值距离）+ 公共依赖 atr /
true_range，并把滚动极值抽成共享 rolling_extremes（pos_t 与 d_high/d_low 复用同一
组 HH/LL，pos_t 行为不变）。

**ATR 在对数价上算（log-TR / log-ATR）**：d_high/d_low 的分子是 HH−x_t（对数单位），
ATR 必须同量纲，否则量纲错配；log-ATR ≈ 分数幅度、对 BTC 3k→100k 量级 scale-free，
是后续 d_ma 等 ATR 归一化因子的公共分母。（决策记录见 ga-rl-bayesian-research 记忆；
若需常规原始价 ATR 改 true_range 的入参即可。）

W3 分叉 A「换原料」（2026-06-18）：pos_t/d_high/d_low 价格通道族未过 Phase 3 负控
（phase_random 0/27——与同持续性随机序列不可区分）。换 TSM 时序动量族
（`docs/learn/LEARN-strategy-directions-survey.md` §1.1，最优先方向）重跑 Phase 1–3：
- `tsm_return`     = L 期对数收益（动量直接度量）。
- `realized_vol`   = 1-bar 对数收益滚动样本标准差（vol targeting 的 σ̂）。
- `tsm_volnorm`    = 风险调整动量（Moskowitz-Ooi-Pedersen），= TSM /(σ̂·√L)；与
  pos_t（通道宽自归一）、d_high/d_low（ATR 归一）同源不同分母的第三种归一化。
全部因果，同样受 shift-invariance 守卫。
"""

from __future__ import annotations

import numpy as np

NAN = np.nan


def velocity(log_close: np.ndarray, n: int = 1) -> np.ndarray:
    """对数价速度 v_t = (x_t - x_{t-n}) / n（§8.1）。后向差分，因果。
    前 n 根无定义 = NaN。"""
    if n < 1:
        raise ValueError("velocity: n must be >= 1")
    v = np.full(len(log_close), NAN)
    if len(log_close) > n:
        v[n:] = (log_close[n:] - log_close[:-n]) / n
    return v


def rolling_extremes(
    log_close: np.ndarray,
    L: int,
    *,
    exclude_current: bool = True,
    is_gap: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """滚动窗口极值 (HH_L, LL_L)（§12.2），因果。pos_t 与 d_high/d_low 共享。

    exclude_current（默认 True，§12.2 坑1"踩到自己"的研究推荐版）：
      True  → 极值取**前 L 根**（[t-L, t-1]）；当前 bar 创新高时落在历史区间外，
              突破成为可被穿越的事件，信息不退化。
      False → 极值含当前 bar（[t-L+1, t]）；创新高瞬间贴边（信息退化）。
      两版都应在 §13 消融里对比；默认给研究推荐版。

    is_gap（可选，来自 data.detect_gaps）：若 t 用到的 bar 跨度内含缺口，HH/LL 置
      NaN——不跨缺口算极值（§6.6）。暖机不足（前 L / L-1 根）= NaN。

    注：O(n·L) 朴素实现，对几千根 1d bar 可忽略；优先可读 / 显然正确。
    """
    if L < 1:
        raise ValueError("rolling_extremes: L must be >= 1")
    n = len(log_close)
    HH = np.full(n, NAN)
    LL = np.full(n, NAN)
    for t in range(n):
        # 窗口右端：exclude_current 用 [t-L, t]（切片不含 t），否则 [t-L+1, t+1]（含 t）。
        lo_idx = t - L if exclude_current else t - L + 1
        hi_idx = t if exclude_current else t + 1
        if lo_idx < 0:
            continue  # 暖机不足
        # 缺口：t 用到的 bar 跨度 = (lo_idx, t]，内部任一 is_gap=True 即不算。
        if is_gap is not None and np.any(is_gap[lo_idx + 1 : t + 1]):
            continue
        win = log_close[lo_idx:hi_idx]
        HH[t] = win.max()
        LL[t] = win.min()
    return HH, LL


def channel_position(
    log_close: np.ndarray,
    L: int,
    *,
    exclude_current: bool = True,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """通道位置 pos_t = (x_t - LL_L) / (HH_L - LL_L)（§12.2，在对数价上算）。

    HH/LL 来自共享的 rolling_extremes（因果）。exclude_current / is_gap 语义见该函数。

    暖机不足 / 跨缺口 / 通道退化（HH==LL，窗内价格全等）= NaN。返回值**不**裁剪到
    [0,1]：exclude_current=True 时当前 bar 可能落在历史区间外（这正是突破信息），
    交由下游传递函数处理。
    """
    HH, LL = rolling_extremes(
        log_close, L, exclude_current=exclude_current, is_gap=is_gap
    )
    width = HH - LL
    pos = np.full(len(log_close), NAN)
    valid = width > 0  # NaN > 0 == False → 暖机/缺口/退化自动排除
    pos[valid] = (log_close[valid] - LL[valid]) / width[valid]
    return pos


def true_range(
    log_high: np.ndarray,
    log_low: np.ndarray,
    log_close: np.ndarray,
    *,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """真实波幅 TR_t = max(H−L, |H−C_{t-1}|, |L−C_{t-1}|)，在对数价上算（log-TR）。因果。

    首根无前收 → TR_0 = H_0 − L_0。

    is_gap（可选）：若 bar t 紧跟数据缺口，C_{t-1} 来自缺口之前、不是真正的相邻前收，
      跨缺口的两项跳变不是一根 bar 的真实位移 → 退回 TR_t = H_t − L_t（只取本根日内
      幅度，§6.6 no-fake-trades）。
    """
    n = len(log_close)
    hl = log_high - log_low
    tr = hl.copy()
    if n > 1:
        prev_c = log_close[:-1]
        hc = np.abs(log_high[1:] - prev_c)
        lc = np.abs(log_low[1:] - prev_c)
        tr[1:] = np.maximum(hl[1:], np.maximum(hc, lc))
    if is_gap is not None:
        tr[is_gap] = hl[is_gap]
    return tr


def atr(
    log_high: np.ndarray,
    log_low: np.ndarray,
    log_close: np.ndarray,
    n: int,
    *,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """ATR = TR 的 n 期简单滚动均值（log-ATR），因果。暖机不足（前 n-1 根）= NaN。

    用 SMA 而非 Wilder EMA：研究阶段优先透明 / 显然正确，无递归状态。TR 已按 is_gap
    退回日内幅度，故单根缺口不会污染窗内均值；ATR 本身不再额外 NaN-mask（暖机除外）。
    """
    if n < 1:
        raise ValueError("atr: n must be >= 1")
    tr = true_range(log_high, log_low, log_close, is_gap=is_gap)
    m = len(tr)
    a = np.full(m, NAN)
    for t in range(n - 1, m):
        a[t] = tr[t - n + 1 : t + 1].mean()
    return a


def d_high(
    log_close: np.ndarray,
    log_high: np.ndarray,
    log_low: np.ndarray,
    L: int,
    atr_period: int,
    *,
    exclude_current: bool = True,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """上沿距离 d_high = (HH_L − x_t) / ATR（§12.2，"离区间顶还有几个波动单位"）。

    pos_t 的姊妹因子：同一组 rolling_extremes（HH，L 窗）+ log-ATR（atr_period 窗）归一化。
    exclude_current=True 时突破令 HH<x → d_high 可为负（与 pos_t>1 同源的突破信息，不裁剪）。
    HH 暖机/跨缺口、ATR 暖机、ATR<=0 任一 → NaN。
    """
    HH, _ = rolling_extremes(
        log_close, L, exclude_current=exclude_current, is_gap=is_gap
    )
    a = atr(log_high, log_low, log_close, atr_period, is_gap=is_gap)
    d = np.full(len(log_close), NAN)
    valid = (a > 0) & ~np.isnan(HH)
    d[valid] = (HH[valid] - log_close[valid]) / a[valid]
    return d


def d_low(
    log_close: np.ndarray,
    log_high: np.ndarray,
    log_low: np.ndarray,
    L: int,
    atr_period: int,
    *,
    exclude_current: bool = True,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """下沿距离 d_low = (x_t − LL_L) / ATR（§12.2，"离区间底有几个波动单位"）。

    d_high 的镜像，共享同一组 rolling_extremes（LL）+ log-ATR。下破令 LL>x → d_low 可为负。
    LL 暖机/跨缺口、ATR 暖机、ATR<=0 任一 → NaN。
    """
    _, LL = rolling_extremes(
        log_close, L, exclude_current=exclude_current, is_gap=is_gap
    )
    a = atr(log_high, log_low, log_close, atr_period, is_gap=is_gap)
    d = np.full(len(log_close), NAN)
    valid = (a > 0) & ~np.isnan(LL)
    d[valid] = (log_close[valid] - LL[valid]) / a[valid]
    return d


# ---------------------------------------------------------------- W3 分叉 A：TSM 族


def tsm_return(log_close: np.ndarray, L: int, *, is_gap: np.ndarray | None = None) -> np.ndarray:
    """时序动量 TSM_t = x_t − x_{t−L}（§1.1，对数价 = L 期累计对数收益）。因果。

    动量直接度量：过去 L 根的累计趋势预测未来收益（与 pos_t 不同——pos_t 是区间内
    相对位置，本因子是带方向带量级的趋势本身）。注意 tsm_return(·,1) ≡ velocity(·,1)。

    前 L 根（暖机不足）= NaN；回看窗 (t−L, t] 含缺口 → 累计收益跨缺口、非真实位移，
    置 NaN（§6.6，与 rolling_extremes 同一缺口语义）。
    """
    if L < 1:
        raise ValueError("tsm_return: L must be >= 1")
    n = len(log_close)
    out = np.full(n, NAN)
    for t in range(L, n):
        if is_gap is not None and np.any(is_gap[t - L + 1 : t + 1]):
            continue
        out[t] = log_close[t] - log_close[t - L]
    return out


def realized_vol(log_close: np.ndarray, n: int, *, is_gap: np.ndarray | None = None) -> np.ndarray:
    """已实现波动 σ̂_t = 过去 n 根 1-bar 对数收益的样本标准差（ddof=1，§1.1 vol
    targeting 的 σ̂）。因果。

    1-bar 收益 r_t = x_t − x_{t−1}；is_gap[t]=True → r_t 跨缺口，置 NaN 并排除出窗口
    （不把跨缺口跳变当作一根 bar 的波动）。窗内有效收益 < 2 个（暖机/缺口太多）= NaN。
    """
    if n < 2:
        raise ValueError("realized_vol: n must be >= 2")
    m = len(log_close)
    r = np.full(m, NAN)
    if m > 1:
        r[1:] = log_close[1:] - log_close[:-1]
    if is_gap is not None:
        r[is_gap] = NAN
    out = np.full(m, NAN)
    for t in range(n - 1, m):
        win = r[t - n + 1 : t + 1]
        win = win[~np.isnan(win)]
        if len(win) >= 2:
            out[t] = win.std(ddof=1)
    return out


def tsm_volnorm(
    log_close: np.ndarray,
    L: int,
    vol_window: int,
    *,
    is_gap: np.ndarray | None = None,
) -> np.ndarray:
    """波动率归一化时序动量 = (x_t − x_{t−L}) / (σ̂_t · √L)（§1.1 风险调整动量，
    Moskowitz-Ooi-Pedersen），因果。

    σ̂ = realized_vol(vol_window)；√L 把 1-bar σ 放大到 L 期尺度 → 无量纲、跨 regime
    可比。这是 pos_t（通道宽自归一）/ d_high·d_low（ATR 归一）之外的**第三种归一化**：
    用已实现波动做分母。TSM 或 σ̂ 暖机/缺口、σ̂<=0 任一 → NaN。
    """
    tsm = tsm_return(log_close, L, is_gap=is_gap)
    sig = realized_vol(log_close, vol_window, is_gap=is_gap)
    out = np.full(len(log_close), NAN)
    valid = (sig > 0) & ~np.isnan(tsm)
    out[valid] = tsm[valid] / (sig[valid] * np.sqrt(L))
    return out
