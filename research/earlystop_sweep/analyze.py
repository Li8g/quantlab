"""W1 analysis — read out/earlystop_summary.csv, judge against the frozen
README table. Pure stdlib + numpy (optuna_toy .venv). Read-only."""
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

CSV = Path(__file__).resolve().parent / "out" / "earlystop_summary.csv"
PATIENCES = [3, 5, 10, 20, 40]
MIN_DELTAS = [1e-4, 1e-3, 1e-2]
DEFAULT_PAT, DEFAULT_MD = 5, 1e-3  # engine.DefaultConfig


def load():
    rows = []
    with CSV.open() as f:
        for r in csv.DictReader(f):
            if r["fatal"].lower() == "true":
                continue
            rows.append({
                "patience": int(r["patience"]),
                "min_delta": float(r["min_delta"]),
                "score": float(r["score_total"]),
                "gens": int(r["generations_actual"]),
                "evals": int(r["evaluations_total"]),
            })
    return rows


def main():
    rows = load()
    print(f"loaded {len(rows)} non-fatal trials\n")

    # per-cell (patience, min_delta) stats
    cells = defaultdict(list)
    for r in rows:
        cells[(r["patience"], round(r["min_delta"], 6))].append(r)

    print("per-cell: patience × min_delta → score mean±std (max) | mean gens | mean evals | n")
    within_vars = []
    for md in MIN_DELTAS:
        for pat in PATIENCES:
            c = cells.get((pat, round(md, 6)), [])
            if not c:
                continue
            s = np.array([x["score"] for x in c])
            g = np.mean([x["gens"] for x in c])
            e = np.mean([x["evals"] for x in c])
            if len(s) >= 2:
                within_vars.append(s.var(ddof=1))
            print(f"  pat={pat:2d} md={md:<6g} → {s.mean():.4f}±{s.std(ddof=1) if len(s)>1 else 0:.4f} "
                  f"(max {s.max():.4f}) | gens {g:4.1f} | evals {e:5.0f} | n={len(s)}")
        print()

    # pooled within-cell noise sigma (the README's "噪声 σ = 同格 rep 实测标准差")
    sigma = float(np.sqrt(np.mean(within_vars)))
    print(f"pooled within-cell noise σ = {sigma:.4f}  (2σ = {2*sigma:.4f})\n")

    # marginal over patience at the DEFAULT min_delta (the operative comparison)
    def cell(pat, md):
        return np.array([x["score"] for x in cells.get((pat, round(md, 6)), [])])

    print(f"frozen judgment — patience 20 vs 5 at min_delta={DEFAULT_MD:g} (default):")
    s5, s20 = cell(DEFAULT_PAT, DEFAULT_MD), cell(20, DEFAULT_MD)
    dmean = s20.mean() - s5.mean()
    dmax = s20.max() - s5.max()
    print(f"  patience=5 : mean {s5.mean():.4f} max {s5.max():.4f}  evals~{np.mean([x['evals'] for x in cells[(5,round(DEFAULT_MD,6))]]):.0f}")
    print(f"  patience=20: mean {s20.mean():.4f} max {s20.max():.4f}  evals~{np.mean([x['evals'] for x in cells[(20,round(DEFAULT_MD,6))]]):.0f}")
    print(f"  Δmean = {dmean:+.4f}   Δmax = {dmax:+.4f}   vs 2σ = {2*sigma:.4f}")
    verdict_pass = abs(dmean) > 2 * sigma
    print(f"  → |Δmean| {'>' if verdict_pass else '≤'} 2σ "
          f"⇒ {'收工规则过严,改默认' if verdict_pass else '差异在噪声内,关闭此线(平台为真上限)'}\n")

    # Pareto: best score per patience (over md≤1e-3, the non-degenerate region) × evals cost
    print("Pareto (over md ≤ 1e-3, excluding the coarse 1e-2): best score × mean evals per patience")
    for pat in PATIENCES:
        pool = [x for x in rows if x["patience"] == pat and x["min_delta"] <= 1e-3 + 1e-9]
        if not pool:
            continue
        best = max(x["score"] for x in pool)
        me = np.mean([x["evals"] for x in pool])
        print(f"  pat={pat:2d}: best {best:.4f} | mean evals {me:5.0f}")

    # min_delta effect (is 1e-2 the only clearly-bad knob?)
    print("\nmin_delta marginal (mean score over all patiences):")
    for md in MIN_DELTAS:
        s = np.array([x["score"] for x in rows if abs(x["min_delta"] - md) < 1e-9])
        ge = np.mean([x["gens"] for x in rows if abs(x["min_delta"] - md) < 1e-9])
        print(f"  md={md:<6g}: mean {s.mean():.4f} (max {s.max():.4f}) | mean gens {ge:4.1f}")

    print(f"\noverall best trial score = {max(x['score'] for x in rows):.4f}")


if __name__ == "__main__":
    main()
