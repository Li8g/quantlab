"""
test_factor_lab.py — Phase 0+1 smoke 自检。

运行（从 research/factor_lab 目录）：
    ../optuna_toy/.venv/bin/python test_factor_lab.py

全部 assert 通过则打印 PASS。
- Phase 0：substrate（ledger 往返 + bars 读 + gap 检测 + 表头守卫）。
- Phase 1：因子（pos_t / velocity）+ **shift-invariance 因果性**（追加未来 bar、
  t 时刻值不变）+ 一个故意前视的因子被该测试抓住（证明测试有牙）。
"""

import os
import tempfile

import numpy as np

from data import detect_gaps, load_bars, log_price, reverse_gap_mask
from diagnostics import (
    _auto_nw_lag,
    diagnose,
    effective_sample,
    forward_log_return,
    information_coefficient,
    newey_west_t,
    quantile_backtest,
)
from factors import (
    atr,
    channel_position,
    d_high,
    d_low,
    realized_vol,
    rolling_extremes,
    true_range,
    tsm_return,
    tsm_volnorm,
    velocity,
)
from ledger import TrialRecord, append_record, read_records
from negative_controls import (
    BatteryResult,
    ar1_surrogate,
    control_doubled_fees,
    control_exclude_current,
    control_label_shuffle,
    control_one_bar_delay,
    control_phase_randomization,
    control_random_factor,
    control_reversed_time,
)
from cross_sectional import (
    build_panel,
    cross_sectional_ic,
    cs_control_label_shuffle,
    diagnose_cs,
    nw_mean_t,
)

DAY_MS = 24 * 60 * 60 * 1000


# ---------------------------------------------------------------- Phase 0

def test_ledger_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ledger.jsonl")
        rec = TrialRecord(
            experiment_id="exp-pos_t-0001",
            hypothesis="pos_t 在 1d 上有可信 Rank-IC",
            factor_family="channel_position",
            search_space={"L": [20, 200], "exclude_current": [True, False]},
            random_seed={"sampling": 42},
            splits={"is": "2018..2024", "freeze_ms": 0},
            cost_model={"taker_fee_bps": 10, "slippage_bps": 5},
            all_trials={"ok": 0, "failed": 0},
            promotion_decision="pending",
        )
        append_record(path, rec)
        append_record(path, rec)  # append-only：第二次追加不覆盖第一条
        recs = list(read_records(path))
        assert len(recs) == 2, recs
        assert recs[0]["factor_family"] == "channel_position"
        assert recs[0]["schema"] == "factor-ledger-v1"
        assert recs[0]["promotion_decision"] == "pending"


def test_load_and_gaps() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "bars.csv")
        rows = [
            (0 * DAY_MS, 100, 110, 90, 105, 1.0),
            (1 * DAY_MS, 105, 115, 100, 112, 2.0),
            (2 * DAY_MS, 112, 120, 108, 118, 3.0),
            (4 * DAY_MS, 118, 125, 115, 121, 4.0),  # gap：缺 3*DAY_MS 这一根
            (5 * DAY_MS, 121, 130, 119, 128, 5.0),
        ]
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("open_time_ms,open,high,low,close,volume\n")
            for r in rows:
                fh.write(",".join(str(x) for x in r) + "\n")

        bars = load_bars(path)
        assert len(bars) == 5
        assert bars.close[-1] == 128.0
        assert bars.high[3] == 125.0

        is_gap = detect_gaps(bars.open_time_ms, DAY_MS)
        assert list(is_gap) == [False, False, False, True, False], list(is_gap)

        lp = log_price(bars.close)
        assert np.isclose(lp[0], np.log(105.0))


def test_reverse_gap_mask() -> None:
    # is_gap[2]=True（bar2 前有缺口）；时间反向后缺口应落在反向位置 2，而非 is_gap[::-1] 的位置 1。
    g = np.array([False, False, True, False])
    r = reverse_gap_mask(g)
    assert list(r) == [False, False, True, False], list(r)
    assert list(r) != list(g[::-1])  # 与朴素反转不同（后者错位一格）
    # 全 False（无缺口，1d 主场景）→ 反转仍全 False（与 [::-1] 一致，1d 结论不受影响）
    g0 = np.zeros(5, dtype=bool)
    assert not reverse_gap_mask(g0).any()


def test_bad_header_rejected() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "bad.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("t,o,h,l,c,v\n0,1,1,1,1,1\n")
        try:
            load_bars(path)
        except ValueError:
            pass
        else:
            raise AssertionError("load_bars should reject a wrong header")


# ---------------------------------------------------------------- Phase 1

def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """逐位相等：NaN 模式一致 且 非 NaN 值 allclose。"""
    return bool(
        np.array_equal(np.isnan(a), np.isnan(b))
        and np.allclose(np.nan_to_num(a), np.nan_to_num(b))
    )


def test_velocity() -> None:
    x = np.array([0.0, 1.0, 2.0, 4.0, 8.0])
    v1 = velocity(x, 1)
    assert np.isnan(v1[0])
    assert np.allclose(v1[1:], [1.0, 1.0, 2.0, 4.0])
    v2 = velocity(x, 2)
    assert np.isnan(v2[0]) and np.isnan(v2[1])
    assert np.allclose(v2[2:], [(2 - 0) / 2, (4 - 1) / 2, (8 - 2) / 2])


def test_channel_position_values() -> None:
    # 用简单递增序列当作 "log_close"（函数只把它当 x_t）。
    x = np.array([0.0, 1, 2, 3, 4])
    inc = channel_position(x, 3, exclude_current=False)
    assert np.isclose(inc[2], 1.0)  # window[0:3]=[0,1,2] → (2-0)/2
    assert np.isclose(inc[4], 1.0)  # 含当前 bar，创新高恒为 1（信息退化，§12.2 坑1）
    exc = channel_position(x, 3, exclude_current=True)
    assert np.isnan(exc[2])         # t=2: lo_idx=-1 暖机不足
    assert np.isclose(exc[3], 1.5)  # window[0:3]=[0,1,2] → (3-0)/2，当前价突破前区间 → >1
    assert np.isclose(exc[4], 1.5)  # window[1:4]=[1,2,3] → (4-1)/2


def test_shift_invariance() -> None:
    """追加未来 bar 后，原区间内每个因子值必须不变（因果性 / 无 look-ahead）。

    先造全长 OHLC，再切片 [:n] 当 base、整段当 ext，保证前 n 根逐位相同。"""
    rng = np.random.default_rng(0)
    N = 350
    c_full = log_price(100 * np.exp(np.cumsum(rng.normal(0, 0.02, N))))
    spread = 0.01 * np.abs(rng.normal(size=N))
    h_full, l_full = c_full + spread, c_full - spread
    n = 300
    c, h, l = c_full[:n], h_full[:n], l_full[:n]

    for excl in (True, False):
        assert _same(
            channel_position(c, 20, exclude_current=excl),
            channel_position(c_full, 20, exclude_current=excl)[:n],
        ), f"pos_t 非因果 (exclude_current={excl})"
        hh, ll = rolling_extremes(c, 20, exclude_current=excl)
        hh_e, ll_e = rolling_extremes(c_full, 20, exclude_current=excl)
        assert _same(hh, hh_e[:n]) and _same(ll, ll_e[:n]), "rolling_extremes 非因果"
    assert _same(velocity(c, 3), velocity(c_full, 3)[:n]), "velocity 非因果"
    assert _same(
        true_range(h, l, c), true_range(h_full, l_full, c_full)[:n]
    ), "true_range 非因果"
    assert _same(atr(h, l, c, 14), atr(h_full, l_full, c_full, 14)[:n]), "atr 非因果"
    assert _same(
        d_high(c, h, l, 20, 14), d_high(c_full, h_full, l_full, 20, 14)[:n]
    ), "d_high 非因果"
    assert _same(
        d_low(c, h, l, 20, 14), d_low(c_full, h_full, l_full, 20, 14)[:n]
    ), "d_low 非因果"
    assert _same(
        tsm_return(c, 20), tsm_return(c_full, 20)[:n]
    ), "tsm_return 非因果"
    assert _same(
        realized_vol(c, 30), realized_vol(c_full, 30)[:n]
    ), "realized_vol 非因果"
    assert _same(
        tsm_volnorm(c, 20, 30), tsm_volnorm(c_full, 20, 30)[:n]
    ), "tsm_volnorm 非因果"


def _leaky_pos(x: np.ndarray, L: int) -> np.ndarray:
    """故意前视：极值窗含 t+1（未来）。shift-invariance 必须抓住它。"""
    out = np.full(len(x), np.nan)
    for t in range(L, len(x) - 1):
        win = x[t - L : t + 2]  # 含 t+1
        w = win.max() - win.min()
        if w > 0:
            out[t] = (x[t] - win.min()) / w
    return out


def test_leaky_factor_caught() -> None:
    rng = np.random.default_rng(1)
    x = log_price(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 200))))
    x_ext = np.concatenate([x, x[-1] + np.cumsum(rng.normal(0, 0.02, 30))])
    base = _leaky_pos(x, 20)
    ext = _leaky_pos(x_ext, 20)
    assert not _same(base, ext[: len(x)]), "前视因子本应被 shift-invariance 判为非因果"


def test_channel_position_gap_masking() -> None:
    x = log_price(np.linspace(100.0, 130.0, 12))  # 严格递增
    is_gap = np.zeros(12, dtype=bool)
    is_gap[6] = True  # bar 6 前有缺口
    pos = channel_position(x, 4, exclude_current=True, is_gap=is_gap)
    assert np.isnan(pos[7]), "回看窗跨缺口的 bar 应置 NaN"
    assert not np.isnan(pos[11]), "远离缺口的 bar 应正常计算"


def test_true_range_values() -> None:
    # 把数列直接当作 log 价（函数只做算术）。
    h = np.array([1.5, 2.5, 3.5, 2.5, 4.5])
    l = np.array([0.5, 1.5, 2.5, 1.5, 3.5])
    c = np.array([1.0, 2.0, 3.0, 2.0, 4.0])
    tr = true_range(h, l, c)
    # TR0=H-L=1; TR1=max(1,|2.5-1|,|1.5-1|)=1.5; TR2=max(1,|3.5-2|,|2.5-2|)=1.5;
    # TR3=max(1,|2.5-3|,|1.5-3|)=1.5; TR4=max(1,|4.5-2|,|3.5-2|)=2.5
    assert np.allclose(tr, [1.0, 1.5, 1.5, 1.5, 2.5]), tr
    # gap@2：前收来自缺口前 → 退回日内幅度 H2-L2=1.0
    is_gap = np.array([False, False, True, False, False])
    tr_g = true_range(h, l, c, is_gap=is_gap)
    assert np.isclose(tr_g[2], 1.0) and np.allclose(np.delete(tr_g, 2), np.delete(tr, 2))


def test_atr_values() -> None:
    h = np.array([1.5, 2.5, 3.5, 2.5, 4.5])
    l = np.array([0.5, 1.5, 2.5, 1.5, 3.5])
    c = np.array([1.0, 2.0, 3.0, 2.0, 4.0])
    a = atr(h, l, c, 2)  # TR=[1,1.5,1.5,1.5,2.5]
    assert np.isnan(a[0])  # 暖机不足
    assert np.allclose(a[1:], [1.25, 1.5, 1.5, 2.0]), a


def test_d_high_d_low_values() -> None:
    c = np.array([1.0, 2.0, 3.0, 2.0, 4.0])
    h = np.array([1.5, 2.5, 3.5, 2.5, 4.5])
    l = np.array([0.5, 1.5, 2.5, 1.5, 3.5])
    # L=2 exclude_current → HH/LL=前2根; atr_period=2 → ATR=[nan,1.25,1.5,1.5,2.0]
    dh = d_high(c, h, l, 2, 2, exclude_current=True)
    dl = d_low(c, h, l, 2, 2, exclude_current=True)
    assert np.isnan(dh[0]) and np.isnan(dh[1])  # HH 或 ATR 暖机
    # t=2: HH=max(1,2)=2 → (2-3)/1.5=-0.6667（突破，负）; LL=1 → (3-1)/1.5=1.333
    assert np.isclose(dh[2], (2 - 3) / 1.5) and np.isclose(dl[2], (3 - 1) / 1.5)
    # t=3: HH=max(2,3)=3 → (3-2)/1.5; LL=2 → (2-2)/1.5=0
    assert np.isclose(dh[3], (3 - 2) / 1.5) and np.isclose(dl[3], 0.0)
    # t=4: HH=max(3,2)=3 → (3-4)/2=-0.5; LL=2 → (4-2)/2=1.0
    assert np.isclose(dh[4], -0.5) and np.isclose(dl[4], 1.0)


def test_d_high_inherits_gap_mask() -> None:
    # rolling_extremes 跨缺口置 NaN → d_high 继承（与 pos_t 同一缺口语义）。
    x = log_price(np.linspace(100.0, 130.0, 12))
    h, l = x + 0.01, x - 0.01
    is_gap = np.zeros(12, dtype=bool)
    is_gap[6] = True
    dh = d_high(x, h, l, 4, 3, exclude_current=True, is_gap=is_gap)
    assert np.isnan(dh[7]), "回看窗跨缺口的 bar 应置 NaN"
    assert not np.isnan(dh[11]), "远离缺口的 bar 应正常计算"


# ---------------------------------------------------------------- 分叉 A：TSM 族


def test_tsm_return_values() -> None:
    x = np.array([0.0, 1.0, 2.0, 4.0, 8.0])
    t1 = tsm_return(x, 1)  # ≡ velocity(x,1)：x_t − x_{t−1}
    assert np.isnan(t1[0]) and np.allclose(t1[1:], [1.0, 1.0, 2.0, 4.0])
    t2 = tsm_return(x, 2)  # x_t − x_{t−2}
    assert np.isnan(t2[0]) and np.isnan(t2[1])
    assert np.allclose(t2[2:], [2 - 0, 4 - 1, 8 - 2])
    # gap@3：回看窗 (t−2, t] 含缺口的 bar 置 NaN（t=3 窗[2,3]、t=4 窗[3,4] 命中）
    is_gap = np.zeros(5, dtype=bool)
    is_gap[3] = True
    tg = tsm_return(x, 2, is_gap=is_gap)
    assert np.isclose(tg[2], 2.0)  # 窗[1,2] 无缺口
    assert np.isnan(tg[3]) and np.isnan(tg[4])


def test_realized_vol_values() -> None:
    # 恒定收益 → 样本标准差 0；暖机：窗 n=3 需 3 个 1-bar 收益。
    x = np.array([0.0, 1.0, 2.0, 3.0, 4.0])  # r = 1 each
    rv = realized_vol(x, 3)
    assert np.isnan(rv[0]) and np.isnan(rv[1])  # 暖机不足
    assert np.isclose(rv[2], 0.0)
    x2 = np.array([0.0, 1.0, 0.0, 1.0, 0.0])  # r = [_, 1, -1, 1, -1]
    rv2 = realized_vol(x2, 3)
    assert np.isclose(rv2[2], np.sqrt(2.0))  # std([1,-1], ddof=1) = √2
    # gap@2 → r[2] 排除出窗：t=2 窗仅剩 1 个有效收益 → NaN
    is_gap = np.zeros(5, dtype=bool)
    is_gap[2] = True
    rv3 = realized_vol(x2, 3, is_gap=is_gap)
    assert np.isnan(rv3[2])


def test_tsm_volnorm_values() -> None:
    # σ̂=0（恒定收益）处 → 无量纲量未定义 = NaN。
    x = np.array([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    assert np.all(np.isnan(tsm_volnorm(x, 2, 3)))
    # 变动收益：手算一格。tsm_ret[4]=x[4]−x[2]=1；σ̂(vw=3)[4]=std([-1,2,-1],ddof1)=√3
    x2 = np.array([0.0, 1.0, 0.0, 2.0, 1.0, 3.0])
    tv = tsm_volnorm(x2, 2, 3)
    assert np.isclose(tv[4], 1.0 / (np.sqrt(3.0) * np.sqrt(2.0)))  # = 1/√6


# ---------------------------------------------------------------- Phase 2

def test_forward_return() -> None:
    x = np.array([0.0, 1.0, 3.0, 6.0])
    r = forward_log_return(x, 1)
    assert np.allclose(r[:3], [1.0, 2.0, 3.0]) and np.isnan(r[3])
    r2 = forward_log_return(x, 2)
    assert np.allclose(r2[:2], [3.0, 5.0]) and np.isnan(r2[2]) and np.isnan(r2[3])
    # gap@2 落在 t=0 的前向窗 (0,2] 与 t=1 的 (1,3] → 这两段置 NaN
    is_gap = np.array([False, False, True, False])
    rg = forward_log_return(x, 2, is_gap=is_gap)
    assert np.isnan(rg[0]) and np.isnan(rg[1])


def test_known_ic_recovered() -> None:
    """合成已知相关的因子/收益 → harness 还原该 IC 且 t 显著（验收）。"""
    rng = np.random.default_rng(7)
    n, rho = 4000, 0.30
    y = rng.normal(size=n)
    x = rho * y + np.sqrt(1 - rho**2) * rng.normal(size=n)
    ic_p, ic_s = information_coefficient(x, y)
    assert abs(ic_p - rho) < 0.05, ic_p
    assert abs(ic_s - rho) < 0.06, ic_s
    _, t = newey_west_t(x, y, _auto_nw_lag(n, 1))
    assert t > 5.0, t  # 强显著


def test_random_factor_null() -> None:
    """随机因子 → IC≈0 且 Newey-West t 不显著（验收）。"""
    rng = np.random.default_rng(11)
    n = 4000
    x, y = rng.normal(size=n), rng.normal(size=n)
    ic_p, ic_s = information_coefficient(x, y)
    assert abs(ic_p) < 0.05 and abs(ic_s) < 0.05, (ic_p, ic_s)
    _, t = newey_west_t(x, y, _auto_nw_lag(n, 1))
    assert abs(t) < 2.58, t  # 99% 下不显著


def test_quantile_monotonic() -> None:
    rng = np.random.default_rng(3)
    n = 2000
    y = rng.normal(size=n)
    x = y + 0.1 * rng.normal(size=n)  # 强正预测
    means, spread, mono = quantile_backtest(x, y, 5)
    assert np.all(np.diff(means) > 0), means  # 严格递增
    assert spread > 0 and mono > 0.9, (spread, mono)


def test_effective_sample_autocorr() -> None:
    rng = np.random.default_rng(5)
    n = 3000
    iid = rng.normal(size=n)
    ni, ne = effective_sample(iid, 20)
    assert ni == n and ne > 0.7 * n, ne  # iid → n_eff≈n
    ar = np.empty(n)
    ar[0] = 0.0
    for i in range(1, n):
        ar[i] = 0.9 * ar[i - 1] + rng.normal()
    _, ne2 = effective_sample(ar, 20)
    assert ne2 < 0.5 * n, ne2  # 强自相关 → n_eff≪n


def test_diagnose_endtoend() -> None:
    """诊断卡在真实 pos_t 上跑通：字段有限、n_eff≤n_valid、分层 5 桶。"""
    rng = np.random.default_rng(0)
    c = log_price(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 1500))))
    pos = channel_position(c, 50)
    card = diagnose("pos_t", pos, c, h=5)
    assert card.n_valid > 1000
    assert np.isfinite(card.rank_ic) and np.isfinite(card.nw_t)
    assert card.n_eff <= card.n_valid  # 阶梯型因子独立度 < 1
    assert card.quantile_means.shape == (5,)
    assert isinstance(card.format(), str)


# ---------------------------------------------------------------- Phase 3（负控）

_NP = 400  # 测试用较小的 null 重抽样数（够分辨 alpha=0.01）


def test_label_shuffle_null() -> None:
    """真信号 → 实测 IC 在打乱标签 null 之外（pass）；纯噪声 → 不显著（fail）。"""
    rng = np.random.default_rng(7)
    n = 3000
    y = rng.normal(size=n)
    x = 0.3 * y + np.sqrt(1 - 0.09) * rng.normal(size=n)
    assert control_label_shuffle(x, y, n_perm=_NP, seed=1).passed
    xn, yn = rng.normal(size=n), rng.normal(size=n)
    assert not control_label_shuffle(xn, yn, n_perm=_NP, seed=1).passed


def test_phase_randomization_controls_autocorr() -> None:
    """phase_random 的牙：两条**独立**强自相关序列会有伪 IC，但保留自相关的 null 应判
    其不显著（pass=False）；真相关对则 pass=True。"""
    rng = np.random.default_rng(0)
    n = 4000
    x_ar = ar1_surrogate(n, 0.95, rng)
    y_ar = ar1_surrogate(n, 0.95, rng)  # 与 x 独立
    assert not control_phase_randomization(x_ar, y_ar, n_perm=_NP, seed=2).passed
    y_true = x_ar + 0.5 * rng.normal(size=n)  # 真相关（同自相关结构）
    assert control_phase_randomization(x_ar, y_true, n_perm=_NP, seed=2).passed


def test_random_factor_null() -> None:
    """AR(1) 匹配的随机因子 null：独立两序列不过关，真相关过关。"""
    rng = np.random.default_rng(3)
    n = 4000
    x = ar1_surrogate(n, 0.9, rng)
    y_indep = ar1_surrogate(n, 0.9, rng)
    assert not control_random_factor(x, y_indep, n_perm=_NP, seed=4).passed
    y_true = x + 0.5 * rng.normal(size=n)
    assert control_random_factor(x, y_true, n_perm=_NP, seed=4).passed


def test_one_bar_delay_catches_leak() -> None:
    """验收：用 x_{t+1}（这里直接 = 标签）的泄漏因子，延迟一根后崩塌 → 被捕（fail）；
    真·持续型因子延迟后只温和衰减 → pass。"""
    rng = np.random.default_rng(20)
    n = 2500
    fwd = rng.normal(size=n)
    leaky = fwd + 0.01 * rng.normal(size=n)  # 偷看了标签本身
    assert not control_one_bar_delay(leaky, fwd).passed  # 延迟去掉偷看 → 崩塌=被捕
    z = ar1_surrogate(n, 0.9, rng)            # 持续型真因子
    fwd2 = z + 0.5 * rng.normal(size=n)
    assert control_one_bar_delay(z, fwd2).passed


def test_reversed_and_exclude_comparators() -> None:
    assert control_reversed_time(0.10, 0.02).passed       # 反向远弱 → 有时间之矢
    assert not control_reversed_time(0.10, 0.15).passed   # 倒放更强 → 伪影
    assert control_exclude_current(0.08, 0.10).passed     # 排除当前 bar 仍保住
    assert not control_exclude_current(0.01, 0.10).passed  # 只靠当前 bar → 边界 look-ahead


def test_doubled_fees_margin() -> None:
    rng = np.random.default_rng(9)
    n = 3000
    f = rng.normal(size=n)
    fwd_big = 0.05 * f + 0.01 * rng.normal(size=n)     # 价差远超 2× 成本
    assert control_doubled_fees(f, fwd_big, round_trip_bps=30.0).passed
    fwd_small = 1e-4 * f + 0.05 * rng.normal(size=n)   # 价差清不掉成本
    assert not control_doubled_fees(f, fwd_small, round_trip_bps=30.0).passed


def test_battery_survives_on_true_signal() -> None:
    """强真信号七项全过；BatteryResult 汇总/裁决可格式化。"""
    rng = np.random.default_rng(1)
    n = 4000
    x = ar1_surrogate(n, 0.9, rng)
    fwd = 0.03 * x + 0.01 * rng.normal(size=n)
    real_ic = float(np.corrcoef(x, fwd)[0, 1])
    results = [
        control_label_shuffle(x, fwd, n_perm=_NP, seed=1),
        control_phase_randomization(x, fwd, n_perm=_NP, seed=1),
        control_random_factor(x, fwd, n_perm=_NP, seed=1),
        control_one_bar_delay(x, fwd),
        control_reversed_time(real_ic, 0.0),       # 合成对无时间结构，反向≈0
        control_exclude_current(real_ic, real_ic),  # 合成对无当前 bar 边界依赖
        control_doubled_fees(x, fwd, round_trip_bps=30.0),
    ]
    bat = BatteryResult("synthetic true signal", results)
    assert bat.survives, [r.format() for r in results if not r.passed]
    assert "SURVIVES" in bat.format()


# ---------------------------------------------------------------- 分叉 B（横截面）


def test_build_panel_alignment() -> None:
    pa = {
        "AAA": (np.array([0, 1, 2, 3]) * DAY_MS, np.array([1.0, 2, 3, 4]),
                np.array([0.1, 0.2, 0.3, 0.4])),
        "BBB": (np.array([2, 3, 4, 5]) * DAY_MS, np.array([5.0, 6, 7, 8]),
                np.array([0.5, 0.6, 0.7, 0.8])),
    }
    times, syms, F, R = build_panel(pa)
    assert list((times / DAY_MS).astype(int)) == [0, 1, 2, 3, 4, 5]
    assert syms == ["AAA", "BBB"]
    assert F[0, 0] == 1.0 and np.isnan(F[0, 1])      # 仅 AAA 有 t=0
    assert F[2, 0] == 3.0 and F[2, 1] == 5.0          # t=2 两者都有
    assert np.isnan(F[5, 0]) and R[5, 1] == 0.8       # 仅 BBB 有 t=5


def test_cross_sectional_ic_recovers() -> None:
    """横截面上因子预测收益 → mean IC 还原且 NW-t 显著、label-shuffle 过（验收）。"""
    rng = np.random.default_rng(0)
    T, A = 400, 10
    F = rng.normal(size=(T, A))
    R = 0.5 * F + rng.normal(size=(T, A))  # 每个时点跨资产 F 预测 R
    card = diagnose_cs("syn", F, R, h=1, min_assets=5)
    assert card.mean_ic > 0.2, card.mean_ic
    assert card.nw_t > 5.0, card.nw_t
    assert cs_control_label_shuffle(F, R, n_perm=200, seed=1).passed


def test_cross_sectional_null() -> None:
    """因子与收益横截面无关 → mean IC≈0、label-shuffle 判不显著（验收有牙）。"""
    rng = np.random.default_rng(1)
    T, A = 400, 10
    F, R = rng.normal(size=(T, A)), rng.normal(size=(T, A))
    card = diagnose_cs("null", F, R, h=1, min_assets=5)
    assert abs(card.mean_ic) < 0.1, card.mean_ic
    assert not cs_control_label_shuffle(F, R, n_perm=200, seed=1).passed


def test_nw_mean_t_basic() -> None:
    # 常数序列 → 均值精确、方差 0 → t=NaN（不炸）；含 NaN 行被丢弃。
    v = np.array([0.05, 0.05, 0.05, np.nan, 0.05])
    mean, t, n = nw_mean_t(v, nw_lag=1)
    assert np.isclose(mean, 0.05) and n == 4 and np.isnan(t)


def main() -> None:
    # Phase 0
    test_ledger_roundtrip()
    test_load_and_gaps()
    test_reverse_gap_mask()
    test_bad_header_rejected()
    # Phase 1
    test_velocity()
    test_channel_position_values()
    test_shift_invariance()
    test_leaky_factor_caught()
    test_channel_position_gap_masking()
    # Phase 1.5
    test_true_range_values()
    test_atr_values()
    test_d_high_d_low_values()
    test_d_high_inherits_gap_mask()
    # 分叉 A：TSM 族
    test_tsm_return_values()
    test_realized_vol_values()
    test_tsm_volnorm_values()
    # Phase 2
    test_forward_return()
    test_known_ic_recovered()
    test_random_factor_null()
    test_quantile_monotonic()
    test_effective_sample_autocorr()
    test_diagnose_endtoend()
    # Phase 3（负控）
    test_label_shuffle_null()
    test_phase_randomization_controls_autocorr()
    test_random_factor_null()
    test_one_bar_delay_catches_leak()
    test_reversed_and_exclude_comparators()
    test_doubled_fees_margin()
    test_battery_survives_on_true_signal()
    # 分叉 B（横截面）
    test_build_panel_alignment()
    test_cross_sectional_ic_recovers()
    test_cross_sectional_null()
    test_nw_mean_t_basic()
    print(
        "PASS: factor_lab Phase 0+1+1.5+2+3 + 分叉A(TSM) + 分叉B(横截面) "
        "(substrate + factors + diagnostics + negative-control battery + cross-sectional)"
    )


if __name__ == "__main__":
    main()
