"""
carry.py — realistic delta-neutral funding-carry evaluation (W3 funding-carry, step B).

Strategy: long $1 spot BTC + short $1 perp BTC (delta-neutral). Per 8h interval
the position earns the funding (short receives when rate>0) and takes the basis
P&L (spot return − perp return). Funding alone (fetch_funding.py) is the
cost-free / perfect-hedge FANTASY (Sharpe≈17); this script adds the real basis
path and trading costs to get the honest number.

per-interval gross carry (on $1 perp notional):
    carry_gross[i] = (spot_open[i]/spot_open[i-1] − 1)        # long spot
                   − (perp_open[i]/perp_open[i-1] − 1)        # short perp
                   + funding_rate[i]                          # short receives funding

Costs: opening/closing the hedge trades 2 legs each; a position flip p∈{0,1}
costs |Δp|·2·taker. Always-on ⇒ one open + one close, amortized to ~0. The perp
never expires, so a static delta-neutral hedge needs no roll; rebalancing to
re-match notional as prices drift is the only recurring cost and is small at 8h
(basis is tiny) — modelled via --rebalance-bps as a per-interval haircut.

Reported: (1) gross with basis vs the funding-only fantasy — how much basis vol
cuts Sharpe; (2) net always-on; (3) net regime-conditioned (funding>threshold,
auto-avoids the 2026 compression); (4) correlation to BTC spot return
(diversification); (5) doubled-fees; (6) by-year.

Usage: ../optuna_toy/.venv/bin/python carry.py
"""
import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

EIGHT_H_MS = 8 * 3600 * 1000
PER_YEAR = 3 * 365.0  # 8h intervals per year


def _load(out: Path):
    fund = {}
    for r in csv.DictReader((out / "funding_BTCUSDT_8h.csv").open()):
        g = (int(r["funding_time_ms"]) // EIGHT_H_MS) * EIGHT_H_MS
        fund[g] = float(r["funding_rate"])
    spot, perp = {}, {}
    for r in csv.DictReader((out / "prices_BTCUSDT_8h.csv").open()):
        t = int(r["open_time_ms"])
        spot[t], perp[t] = float(r["spot_open"]), float(r["perp_open"])
    grid = sorted(set(fund) & set(spot) & set(perp))
    return grid, fund, spot, perp


def _stats(ret: np.ndarray, t: np.ndarray, label: str):
    """ret = per-interval return series (already position-/cost-adjusted)."""
    nav = np.cumprod(1.0 + ret)
    years = (t[-1] - t[0]) / 1000 / 86400 / 365.0
    cagr = nav[-1] ** (1.0 / years) - 1.0 if years > 0 and nav[-1] > 0 else float("nan")
    sharpe = (ret.mean() / ret.std()) * (PER_YEAR ** 0.5) if ret.std() > 0 else float("nan")
    peak = np.maximum.accumulate(nav)
    maxdd = ((peak - nav) / peak).max()
    print(f"  {label:<34} CAGR={cagr*100:+6.2f}%/yr  Sharpe={sharpe:6.2f}  "
          f"maxDD={maxdd*100:5.1f}%  cum={ (nav[-1]-1)*100:+7.1f}%")
    return cagr, sharpe, maxdd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--taker-bps", type=float, default=5.0, help="per-leg taker fee")
    ap.add_argument("--rebalance-bps", type=float, default=0.0,
                    help="per-interval notional-rebalance haircut (bps), always-on legs")
    ap.add_argument("--threshold-ann", type=float, default=5.0,
                    help="regime gate: hold only when annualized funding > this %/yr")
    args = ap.parse_args()

    grid, fund, spot, perp = _load(args.out)
    t = np.array(grid)
    rate = np.array([fund[g] for g in grid])
    s = np.array([spot[g] for g in grid])
    p = np.array([perp[g] for g in grid])

    # per-interval returns (i from 1..n-1); align funding at the interval end.
    spot_ret = s[1:] / s[:-1] - 1.0
    perp_ret = p[1:] / p[:-1] - 1.0
    fund_i = rate[1:]
    t_i = t[1:]
    btc_ret = spot_ret  # market leg, for correlation
    basis_pnl = spot_ret - perp_ret
    carry_gross = basis_pnl + fund_i

    taker = args.taker_bps / 1e4
    d0 = datetime.fromtimestamp(t_i[0] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    d1 = datetime.fromtimestamp(t_i[-1] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    print(f"=== delta-neutral funding carry — {len(t_i)} intervals, {d0} → {d1} ===")
    print(f"taker={args.taker_bps}bps/leg  rebalance={args.rebalance_bps}bps/int  "
          f"regime-gate={args.threshold_ann}%/yr\n")

    print("(1) cost-free, hedge realism:")
    _stats(fund_i, t_i, "funding-only (perfect-hedge fantasy)")
    _stats(carry_gross, t_i, "+ real basis P&L (delta-neutral)")
    print(f"  basis P&L: mean={basis_pnl.mean()*PER_YEAR*100:+.2f}%/yr  "
          f"std(8h)={basis_pnl.std()*100:.3f}%  "
          f"vs funding std(8h)={fund_i.std()*100:.3f}%")
    corr = np.corrcoef(carry_gross, btc_ret)[0, 1]
    print(f"  corr(carry, BTC spot ret) = {corr:+.3f}   (≈0 ⇒ diversifying)\n")

    # (2) net always-on: open once + close once (amortized) + per-interval rebalance.
    reb = args.rebalance_bps / 1e4
    net_on = carry_gross - reb
    net_on[0] -= 2 * taker   # open both legs
    net_on[-1] -= 2 * taker  # close both legs
    print("(2) net, always-on:")
    _stats(net_on, t_i, f"always-on (taker {args.taker_bps}bps, reb {args.rebalance_bps}bps)")

    # (3) regime-conditioned: hold only when funding (annualized) > threshold.
    thr = args.threshold_ann / 100.0 / PER_YEAR
    pos = (fund_i > thr).astype(float)
    flips = np.abs(np.diff(np.concatenate([[0.0], pos, [0.0]])))  # entry+exit edges
    cost = np.zeros_like(pos)
    # each edge trades 2 legs; attribute the open-edge cost to the interval it enters.
    edge_cost = flips * 2 * taker
    cost += edge_cost[:-1]            # entry edges aligned to intervals
    net_cond = pos * (carry_gross - reb) - cost
    n_entries = int(((np.diff(np.concatenate([[0.0], pos])) > 0).sum()))
    print(f"\n(3) net, regime-conditioned (hold when ann.funding > {args.threshold_ann}%/yr):")
    print(f"  time in market = {pos.mean()*100:.1f}%   entries = {n_entries}")
    _stats(net_cond, t_i, f"conditioned (taker {args.taker_bps}bps)")

    # (4) doubled fees control.
    taker2 = 2 * taker
    net_on2 = carry_gross - reb
    net_on2[0] -= 2 * taker2
    net_on2[-1] -= 2 * taker2
    print("\n(4) doubled-fees control (always-on):")
    _stats(net_on2, t_i, f"always-on (taker {2*args.taker_bps}bps)")

    # (5) by-year gross-with-basis.
    print("\n(5) by year (gross + basis, cost-free CAGR):")
    yrs = np.array([datetime.fromtimestamp(x / 1000, tz=timezone.utc).year for x in t_i])
    for y in sorted(set(yrs.tolist())):
        m = yrs == y
        if m.sum() < 2:
            continue
        nav = np.cumprod(1.0 + carry_gross[m])
        yr = (t_i[m][-1] - t_i[m][0]) / 1000 / 86400 / 365.0
        cagr = nav[-1] ** (1.0 / yr) - 1.0 if yr > 0 else float("nan")
        print(f"  {y}: CAGR={cagr*100:+6.2f}%/yr  pos-funding={ (fund_i[m]>0).mean()*100:3.0f}%  "
              f"n={m.sum()}")


if __name__ == "__main__":
    main()
