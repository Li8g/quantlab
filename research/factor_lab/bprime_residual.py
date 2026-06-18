"""
bprime_residual.py — 分叉 B′「市场中性化后的横截面动量」收尾实验。

审阅点 3：原始 B 的 cs_random_factor 只匹配逐资产 AR(1) 持续性，没显式做 BTC-β / market-β
中性化，所以"被共同市场因子主导"是推断不是已证。B′ 把它变成实验：

  1. 市场收益  r_mkt(t) = 横截面等权平均 1-bar 对数收益（available 资产）。
  2. 逐资产滚动 β_a(t) = cov(Δx_a, r_mkt)/var(r_mkt) over 过去 W 根（因果）。
  3. 残差收益  ε_a(t) = Δx_a(t) − β_a(t)·r_mkt(t)；残差对数价 x̃_a = cumsum(ε_a)。
  4. 在**残差路径**上算 TSM 因子与前向残差收益，做横截面 IC + 负控。

**预注册停止规则（防 p-hacking）**：只在 h=20（原 B 最强视界）跑；若 residual NW-t < 1.5
**或** cs_random_factor 失败 → 关闭"横截面价格-only"这条线，不再深挖。

只读、离线、不进 server path。复用 cross_sectional / diagnostics / factors。
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import os
import subprocess

import numpy as np

from cross_sectional import (
    build_panel,
    cs_control_label_shuffle,
    cs_control_random_factor,
    diagnose_cs,
)
from data import load_bars, log_price
from diagnostics import forward_log_return
from factors import tsm_return

IMS = 86400000
W_BETA = 100      # 滚动 β 窗口（天）
MIN_ASSETS = 5


def rolling_beta(dx: np.ndarray, rmkt: np.ndarray, W: int) -> np.ndarray:
    """因果滚动 β = cov(dx, rmkt)/var(rmkt) over 过去 W 根（全有限才算）。"""
    n = len(dx)
    b = np.full(n, np.nan)
    for t in range(W, n):
        wy, wx = dx[t - W + 1 : t + 1], rmkt[t - W + 1 : t + 1]
        if not (np.all(np.isfinite(wy)) and np.all(np.isfinite(wx))):
            continue
        vx = wx.var()
        if vx <= 0:
            continue
        b[t] = float(((wy - wy.mean()) * (wx - wx.mean())).mean() / vx)
    return b


def _provenance(paths: list[str]) -> tuple[str, str]:
    """最小可复现戳：git short hash + 所有输入 CSV 拼接的 sha256（前 16 位）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        gh = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=here, text=True
        ).strip()
    except Exception:
        gh = "unknown"
    h = hashlib.sha256()
    for p in sorted(paths):
        with open(p, "rb") as f:
            h.update(f.read())
    return gh, h.hexdigest()[:16]


def main() -> None:
    ap = argparse.ArgumentParser(description="分叉 B′ 残差横截面动量（研究诊断）")
    ap.add_argument("--bars-glob", default="/tmp/cs/*_1d.csv")
    ap.add_argument("--n-perm", type=int, default=500)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--w-beta", type=int, default=W_BETA)
    args = ap.parse_args()

    paths = sorted(glob.glob(args.bars_glob))
    if not paths:
        raise SystemExit(f"no files match {args.bars_glob!r}")
    bars = {os.path.basename(p).split("_")[0]: load_bars(p) for p in paths}
    gh, dh = _provenance(paths)
    w_beta = args.w_beta

    # 1) 1-bar 对数收益面板（按 open_time 对齐），市场收益 = 横截面等权均值。
    dx_pa = {}
    for s, b in bars.items():
        x = log_price(b.close)
        dx = np.full(len(x), np.nan)
        dx[1:] = np.diff(x)
        dx_pa[s] = (b.open_time_ms, dx, dx)
    times, syms, DX, _ = build_panel(dx_pa)
    # 市场收益 = 横截面等权 1-bar 对数收益均值；全 NaN 行（最早只有个别资产、无收益）显式置 NaN，
    # 避免 np.nanmean 对空切片告警（权威产物保持干净）。
    finite = np.isfinite(DX)
    cnt = finite.sum(axis=1)
    rmkt = np.full(len(times), np.nan)
    nz = cnt > 0
    rmkt[nz] = np.nansum(np.where(finite, DX, 0.0), axis=1)[nz] / cnt[nz]
    tpos = {int(t): i for i, t in enumerate(times)}

    print(f"# B' residual cross-sec momentum  assets={len(bars)}  w_beta={w_beta}")
    print(f"# git={gh}  inputs_sha256={dh}  n_perm={args.n_perm}  seed={args.seed}  glob={args.bars_glob}")
    print("# market return = 横截面等权 1-bar 对数收益均值；预注册停止: NW-t<1.5 或 cs_random_factor 失败 → 关线")
    print("# ⚠️ 残差路径 x̃=cumsum(Δx−β·r_mkt) 是**研究诊断序列**，非可交易净收益：实做需做空市场篮子")
    print("#    + β 估计误差 + 两腿成本；下表 IC / 多空价差均为该合成路径上的 gross 量。\n")

    h = 20
    for L in (20, 50, 100):
        per_asset = {}
        for s, b in bars.items():
            ot = b.open_time_ms
            x = log_price(b.close)
            dx = np.full(len(x), np.nan)
            dx[1:] = np.diff(x)
            rows = np.fromiter((tpos[int(t)] for t in ot), dtype=np.int64, count=len(ot))
            rmk = rmkt[rows]                      # 市场收益对齐到该资产时间轴
            beta = rolling_beta(dx, rmk, w_beta)
            eps = dx - beta * rmk                 # 残差收益
            xtil = np.full(len(x), np.nan)
            fin = np.where(np.isfinite(eps))[0]
            if len(fin):
                f0 = fin[0]
                xtil[f0:] = np.cumsum(eps[f0:])   # 残差对数价路径（连续段无内部 NaN）
            fac = tsm_return(xtil, L)
            fwd = forward_log_return(xtil, h)
            per_asset[s] = (ot, fac, fwd)
        _, _, F, R = build_panel(per_asset)
        card = diagnose_cs(f"resid_tsm[L={L}]", F, R, h, min_assets=MIN_ASSETS)
        lab = cs_control_label_shuffle(F, R, min_assets=MIN_ASSETS, n_perm=args.n_perm, seed=args.seed)
        rnd = cs_control_random_factor(F, R, min_assets=MIN_ASSETS, n_perm=args.n_perm, seed=args.seed)
        print(card.format())
        print("  " + lab.format().strip())
        print("  " + rnd.format().strip())
        verdict = "PASS-gate" if (card.nw_t >= 1.5 and rnd.passed) else "CLOSE-line"
        print(f"  >>> 预注册判据: NW-t={card.nw_t:+.2f} (≥1.5?) & cs_random_factor={'PASS' if rnd.passed else 'FAIL'} → {verdict}\n")


if __name__ == "__main__":
    main()
