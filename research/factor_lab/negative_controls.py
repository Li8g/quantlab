"""
negative_controls.py — 负控全家桶（W3 因子流水线 Phase 3，§6.6）。

Phase 2 给出"因子在样本内有经 Newey-West 显著的 Rank-IC"。**全样本显著 ≠ 真信号**：
自相关、时间不对齐、吃确认时点、边界 look-ahead、费用都能伪造出显著 IC。本模块对
每个候选因子施加一组**负控**——故意破坏某一条因果/可交易假设，看信号是否如预期崩塌。
因子**必须先过负控才进晋级讨论**（计划 §Phase 3）。

七项负控（§6.6），按"破坏什么"分类：

  破坏因子↔标签的对齐（应令 IC→0；真因子的实测 IC 须落在该 null 之外）：
    1. label_shuffle      —— 打乱前向收益标签（最朴素的 null；不保留自相关，偏松）。
    2. phase_randomization —— 频域相位随机化：**保留因子功率谱（自相关）**、破坏时间对齐。
                              这是阶梯/持续型因子的**严格** null——专治自相关伪造的 IC。
    3. random_factor      —— 同长度、AR(1) 系数匹配的随机因子不应过关（参数式 null）。

  破坏可交易性 / 方向性 / 边界：
    4. one_bar_delay      —— 信号延迟一根 bar。真因子（持续型）只温和衰减；吃确认时点 /
                              用了 x_{t+1} 的泄漏因子会**崩塌**（本项是泄漏的主捕手）。
    5. reversed_time      —— 反向时间重算因子（驱动层重建），反向不应保持同等表现。
    6. exclude_current    —— 极值/通道排除当前 bar 的版本（默认就排）vs 含当前 bar；
                              边界 look-ahead 因子只在"含当前 bar"时有效。

  破坏盈利前提：
    7. doubled_fees       —— 费用翻倍后分位价差仍要为正（粗粒度成本余量筛，非回测）。

判据：null 类（1/2/3）经验 p 值 < ALPHA ⇒ 实测 IC 显著区别于 null ⇒ 过；
方向/可交易类（4/5/6）实测统计须保住基线的足够份额且不变号；成本类（7）净价差>0。

只用 numpy + stdlib（research venv 无 scipy/pandas）。纯只读、离线、不进 server path。
复用 diagnostics.py 的统计原语（Spearman / Pearson / 前向收益 / 分位回测）。

阈值均为 [INVENTED v1] 研究判断值，集中在文件顶部，便于 §13 消融与后续校准。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from diagnostics import (
    _finite_pair,
    _pearson,
    _rankdata,
    _spearman,
    quantile_backtest,
)

NAN = np.nan

# ----------------------------------------------------------- 阈值（[INVENTED v1]）
ALPHA = 0.01          # null 类经验 p 值显著阈（对齐 Phase 2 的 99% / |t|<2.58）
DELAY_MIN_RETENTION = 0.5   # one_bar_delay：延迟后须保住 ≥50% 的（带符号）Rank-IC
REVERSE_MAX_RATIO = 1.0     # reversed_time：反向 |IC| 必须 < 正向 |IC|（否则倒着也一样好=伪影）
EXCLUDE_MIN_RETENTION = 0.5  # exclude_current：排除当前 bar 版须保住 ≥50% 含当前 bar 版的 IC
DEFAULT_ROUND_TRIP_BPS = 30.0  # 单次往返成本：2×(taker 10 + slippage 5)bps（ledger cost_model）
DEFAULT_N_PERM = 1000  # null 重抽样次数（p 值分辨率 ~1/(N+1)）


# ----------------------------------------------------------- 变换 / 代理序列

def shift(factor: np.ndarray, k: int) -> np.ndarray:
    """把因子整体右移 k 根（用 x_{t-k} 在 t 决策）。前 k 根 = NaN。k≥1。"""
    if k < 1:
        raise ValueError("shift: k must be >= 1")
    out = np.full(len(factor), NAN)
    if len(factor) > k:
        out[k:] = factor[:-k]
    return out


def phase_randomize(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """相位随机化代理（amplitude-adjusted 的简化版）：保留 |FFT|（功率谱⇒自相关），
    把非 DC/非 Nyquist 频点的相位换成均匀随机。x 须为有限 1D。

    专治"自相关伪造 IC"：代理序列与原因子有**相同的自相关结构**，但与收益的特定
    时间对齐被打散——若实测 IC 落在该 null 之外，才说明 IC 不是单纯自相关artifact。
    """
    n = len(x)
    mu = float(x.mean())
    Xf = np.fft.rfft(x - mu)
    amp = np.abs(Xf)
    ph = rng.uniform(0.0, 2.0 * np.pi, size=len(Xf))
    ph[0] = 0.0                      # DC 保持实
    if n % 2 == 0:
        ph[-1] = 0.0                 # 偶数长度的 Nyquist 频点保持实
    surr = np.fft.irfft(amp * np.exp(1j * ph), n=n) + mu
    return surr


def ar1_coef(x: np.ndarray) -> float:
    """有限子集的滞后一阶自相关系数 φ̂（AR(1) 拟合）。"""
    x = x[np.isfinite(x)]
    if len(x) < 3:
        return NAN
    xc = x - x.mean()
    den = float(np.sum(xc * xc))
    if den <= 0:
        return NAN
    return float(np.sum(xc[1:] * xc[:-1]) / den)


def ar1_surrogate(n: int, phi: float, rng: np.random.Generator) -> np.ndarray:
    """长度 n、系数 φ 的 AR(1) 随机序列 z_t = Σ_{k≥0} φ^k·ε_{t−k}（ε~N(0,1)，零初值）。
    Rank-IC 对尺度不变 → 用单位创新方差即可。

    用**截断核卷积**实现（φ^K 衰减到可忽略后截断），把 O(n) 的 Python 递推换成 C 级
    np.convolve——大序列（76k 根 1h）× 千次重抽样下递推循环不可行。|φ|≥1 退化时夹到
    0.999（本流水线因子 φ≈0.77–0.89，从不触发）。"""
    e = rng.standard_normal(n)
    if not np.isfinite(phi) or abs(phi) < 1e-12:
        return e
    phi = float(np.clip(phi, -0.999, 0.999))
    K = min(n, int(np.ceil(np.log(1e-6) / np.log(abs(phi)))) + 1)
    kernel = phi ** np.arange(K)
    return np.convolve(e, kernel)[:n]


# ----------------------------------------------------------- 控制结果

@dataclass(frozen=True)
class ControlResult:
    name: str
    baseline: float   # 基线统计（多为正向 Rank-IC；doubled_fees 为价差 bps）
    control: float    # 受控统计（null 均值 / 延迟 IC / 反向 IC / 净价差 …）
    pvalue: float     # null 类的经验 p；非 null 类 = NaN
    passed: bool
    detail: str

    def format(self) -> str:
        tag = "PASS" if self.passed else "FAIL"
        p = "" if np.isnan(self.pvalue) else f"  p={self.pvalue:.4f}"
        return (
            f"  [{tag}] {self.name:<18} "
            f"base={self.baseline:+.4f} ctrl={self.control:+.4f}{p}  :: {self.detail}"
        )


# ----------------------------------------------------------- null 类（1/2/3）

def _fast_rank(a: np.ndarray) -> np.ndarray:
    """无并列时的 0 基秩（argsort∘argsort），等价 _rankdata 但无 Python 平秩循环。
    仅用于连续代理序列（相位随机化 / AR(1)，几乎必然无并列）→ null 热路径提速。"""
    return a.argsort(kind="stable").argsort(kind="stable")


def _empirical_p(real_ic: float, null_ics: np.ndarray) -> float:
    """双侧经验 p = (#{|null| ≥ |real|} + 1) / (N + 1)。"""
    count = int(np.sum(np.abs(null_ics) >= abs(real_ic)))
    return (count + 1) / (len(null_ics) + 1)


def control_label_shuffle(
    factor: np.ndarray, fwd: np.ndarray, *,
    n_perm: int = DEFAULT_N_PERM, seed: int = 0, alpha: float = ALPHA,
) -> ControlResult:
    """打乱前向收益标签的 null。秩相关下，打乱值=打乱其秩 → 复用固定 rank(x)/rank(y)
    向量化，极快。**不保留 y 的自相关，对自相关序列偏松**（故再上 phase_randomization）。"""
    x, y = _finite_pair(factor, fwd)
    if len(x) < 10:
        return ControlResult("label_shuffle", NAN, NAN, NAN, False, "样本不足")
    real_ic = _spearman(x, y)
    rx, ry = _rankdata(x), _rankdata(y)
    rng = np.random.default_rng(seed)
    null = np.array([_pearson(rx, rng.permutation(ry)) for _ in range(n_perm)])
    p = _empirical_p(real_ic, null)
    return ControlResult(
        "label_shuffle", real_ic, float(np.nanmean(null)), p, p < alpha,
        "实测 IC 在打乱标签 null 之外" if p < alpha else "打乱后仍无法区分 → 疑似偶然",
    )


def control_phase_randomization(
    factor: np.ndarray, fwd: np.ndarray, *,
    n_perm: int = DEFAULT_N_PERM, seed: int = 0, alpha: float = ALPHA,
) -> ControlResult:
    """保留因子自相关的严格 null（§6.6 phase randomization）。代理序列每次重排相位后
    需重算秩 → 比 label_shuffle 慢，但能否决"全靠自相关撑起来"的伪 IC。"""
    x, y = _finite_pair(factor, fwd)
    if len(x) < 16:
        return ControlResult("phase_random", NAN, NAN, NAN, False, "样本不足")
    real_ic = _spearman(x, y)
    ry = _rankdata(y)
    rng = np.random.default_rng(seed)
    null = np.array(
        [_pearson(_fast_rank(phase_randomize(x, rng)), ry) for _ in range(n_perm)]
    )
    p = _empirical_p(real_ic, null)
    return ControlResult(
        "phase_random", real_ic, float(np.nanmean(null)), p, p < alpha,
        "实测 IC 在保自相关 null 之外（非自相关artifact）" if p < alpha
        else "保留自相关后 IC 不再显著 → 疑似自相关artifact",
    )


def control_random_factor(
    factor: np.ndarray, fwd: np.ndarray, *,
    n_perm: int = DEFAULT_N_PERM, seed: int = 0, alpha: float = ALPHA,
) -> ControlResult:
    """同长度、AR(1) 系数匹配的随机因子 null（参数式，与频域 phase_random 互补）。
    『同维度随机因子不应过关』（§6.6）。"""
    x, y = _finite_pair(factor, fwd)
    if len(x) < 16:
        return ControlResult("random_factor", NAN, NAN, NAN, False, "样本不足")
    real_ic = _spearman(x, y)
    ry = _rankdata(y)
    phi = ar1_coef(x)
    n = len(x)
    rng = np.random.default_rng(seed)
    null = np.array(
        [_pearson(_fast_rank(ar1_surrogate(n, phi, rng)), ry) for _ in range(n_perm)]
    )
    p = _empirical_p(real_ic, null)
    return ControlResult(
        "random_factor", real_ic, float(np.nanmean(null)), p, p < alpha,
        f"实测 IC 在 AR(1, φ={phi:+.2f}) 随机因子 null 之外" if p < alpha
        else f"匹配 AR(1, φ={phi:+.2f}) 的随机因子即可复现 → 不过关",
    )


# ----------------------------------------------------------- 可交易 / 方向（4/5/6）

def control_one_bar_delay(
    factor: np.ndarray, fwd: np.ndarray, *,
    min_retention: float = DELAY_MIN_RETENTION,
) -> ControlResult:
    """延迟一根 bar（用 x_{t-1} 决策）。retention = 延迟 IC / 正向 IC（带符号）：
    真·持续型因子 ~1（温和衰减）；吃确认时点 / 用 x_{t+1} 的泄漏因子崩塌（→ FAIL，被捕）。"""
    real_ic = _spearman(*_finite_pair(factor, fwd))
    del_ic = _spearman(*_finite_pair(shift(factor, 1), fwd))
    ret = del_ic / real_ic if real_ic != 0 and np.isfinite(real_ic) else NAN
    passed = bool(np.isfinite(ret) and ret >= min_retention)
    return ControlResult(
        "one_bar_delay", real_ic, del_ic, NAN, passed,
        f"延迟后保住 {ret:.0%} IC（≥{min_retention:.0%}）" if passed
        else f"延迟后 IC 崩塌（保住 {ret:.0%}）→ 吃确认时点/泄漏嫌疑",
    )


def control_reversed_time(
    real_ic: float, reversed_ic: float, *, max_ratio: float = REVERSE_MAX_RATIO,
) -> ControlResult:
    """反向时间比较器（反向因子/收益由驱动层重建后传入）。反向 |IC| 须 < 正向 |IC|，
    否则"倒着跑也一样好"= 与时间之矢无关的统计伪影（§6.6 reversed time）。"""
    ratio = abs(reversed_ic) / abs(real_ic) if real_ic != 0 and np.isfinite(real_ic) else NAN
    passed = bool(np.isfinite(ratio) and ratio < max_ratio)
    return ControlResult(
        "reversed_time", real_ic, reversed_ic, NAN, passed,
        f"反向 |IC| 仅正向的 {ratio:.0%}（<{max_ratio:.0%}）→ 有时间之矢" if passed
        else f"反向 |IC| 达正向的 {ratio:.0%} → 倒放也成立=伪影",
    )


def control_exclude_current(
    ic_exclude: float, ic_include: float, *, min_retention: float = EXCLUDE_MIN_RETENTION,
) -> ControlResult:
    """排除当前 bar 比较器（两版因子由驱动层重建后传入）。排除当前 bar 版（默认安全版）须
    保住含当前 bar 版的足够份额；只在"含当前 bar"才有效 ⇒ 边界 look-ahead（§6.6）。"""
    ret = ic_exclude / ic_include if ic_include != 0 and np.isfinite(ic_include) else NAN
    passed = bool(np.isfinite(ret) and ret >= min_retention)
    return ControlResult(
        "exclude_current", ic_include, ic_exclude, NAN, passed,
        f"排除当前 bar 仍保住 {ret:.0%} IC（≥{min_retention:.0%}）" if passed
        else f"排除当前 bar 后塌到 {ret:.0%} → 边界 look-ahead 嫌疑",
    )


# ----------------------------------------------------------- 成本（7）

def control_doubled_fees(
    factor: np.ndarray, fwd: np.ndarray, *,
    round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS, n_bins: int = 5,
) -> ControlResult:
    """费用翻倍后分位价差（top−bottom，去漂移因子边际）须仍 > 0。

    粗粒度**成本余量筛**，不是回测（真净 alpha 走 Phase 7 DCA dual baseline）。价差为
    单持有期对数收益；门槛 = 2×单次往返成本（费用翻倍）。比较用 **|价差|**——负预测因子
    （如 d_high）的边际在底桶，按方向交易后可捕捉的是价差**幅度**。long-short 不代表实盘
    （GA 仅 long-only），此处只问"因子边际能否清掉 2× 成本"。"""
    _, spread, _ = quantile_backtest(factor, fwd, n_bins)
    spread_bps = spread * 1e4
    hurdle = 2.0 * round_trip_bps
    net = abs(spread_bps) - hurdle
    passed = bool(np.isfinite(net) and net > 0)
    return ControlResult(
        "doubled_fees", spread_bps, net, NAN, passed,
        f"|分位价差| {abs(spread_bps):.1f}bps − 翻倍成本 {hurdle:.0f}bps = 净 {net:+.1f}bps"
        + ("" if passed else " ≤0 → 清不掉 2× 成本"),
    )


# ----------------------------------------------------------- 汇总

@dataclass(frozen=True)
class BatteryResult:
    label: str
    results: list[ControlResult]

    @property
    def survives(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def n_pass(self) -> int:
        return sum(r.passed for r in self.results)

    def format(self) -> str:
        head = f"=== negative controls :: {self.label} ==="
        body = "\n".join(r.format() for r in self.results)
        verdict = (
            f"  VERDICT: {'SURVIVES' if self.survives else 'FLAGGED'} "
            f"({self.n_pass}/{len(self.results)} pass)"
        )
        return f"{head}\n{body}\n{verdict}"
