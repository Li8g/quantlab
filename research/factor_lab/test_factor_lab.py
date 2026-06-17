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

from data import detect_gaps, load_bars, log_price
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
    rolling_extremes,
    true_range,
    velocity,
)
from ledger import TrialRecord, append_record, read_records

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


def main() -> None:
    # Phase 0
    test_ledger_roundtrip()
    test_load_and_gaps()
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
    # Phase 2
    test_forward_return()
    test_known_ic_recovered()
    test_random_factor_null()
    test_quantile_monotonic()
    test_effective_sample_autocorr()
    test_diagnose_endtoend()
    print(
        "PASS: factor_lab Phase 0+1+1.5+2 "
        "(substrate + factors + diagnostics: IC/IR/quantile/n_eff/Newey-West)"
    )


if __name__ == "__main__":
    main()
