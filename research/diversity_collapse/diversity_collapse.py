"""
diversity_collapse.py — W2 多样性塌缩测量
(docs/experiment-plan-convergence-diversity-capacity.md §W2;
 LEARN-ga-rl-bayesian §12.3-③ / §12.4).

What it measures
----------------
Reads the optuna_ga_meta first-round traces (51 tasks × full-population
snapshots per generation) from the meta PG (:5433, read-only) and quantifies
how fast each GA run's population converges ("collapses to look-alikes"):

  u_g   fingerprint diversity  = unique(fingerprint) / pop  (quantized phenotype)
  d_g   gene-space dispersion  = mean pairwise Euclidean distance over the
        13-dim chromosome, each dim normalized to [0,1] by its §4.1 bounds;
        also computed per crossover segment (which block collapses first).
  T½    collapse time          = first generation where the metric drops below
        0.5 × its generation-0 value (computed for both u_g and d_g). If it
        never halves, the run is right-censored (T½ = ">gmax").

Then it correlates T½ with each task's final best ScoreTotal and realized
evaluation count (Spearman, rank-based) and checks the result against the
pre-registered judgment table in the README (frozen, do not edit post-hoc).

Bounds and segments are MIRRORED from internal/strategies/sigmoid_v1/
chromosome.go (§4.1 / §4.2). Any drift there is a bug to reconcile.

Usage
-----
  python diversity_collapse.py --config ../optuna_ga_meta/config.metaopt.yaml \
                               [--out-dir out]

Read-only; no writes to either database.
"""
import argparse
import csv
import math
import sys
from pathlib import Path

import numpy as np
import psycopg
import yaml
from psycopg.rows import dict_row

# --- §4.1 bounds, mirrored from chromosome.go (13 dims, in gene order) -------
BOUNDS = [
    (-1.0, 1.0),    # 0  A1
    (-1.0, 1.0),    # 1  A2
    (-1.0, 1.0),    # 2  A3
    (0.5, 5.0),     # 3  Beta
    (0.0, 3.0),     # 4  Gamma
    (5.0, 100.0),   # 5  EMAShortPeriod
    (50.0, 300.0),  # 6  EMALongPeriod
    (5.0, 50.0),    # 7  MAVShortPeriod
    (30.0, 250.0),  # 8  MAVLongPeriod
    (0.3, 1.2),     # 9  QuietThreshold
    (0.05, 0.5),    # 10 MicroReservePct
    (10.0, 1000.0), # 11 MacroInjectUSD
    (0.1, 0.5),     # 12 ReleaseDrawdownThreshold
]
GENE_DIM = 13

# --- §4.2 segments (block-crossover units), mirrored from chromosome.go ------
SEGMENTS = {
    "signal_weights":   [0, 1, 2],
    "micro_dynamics":   [3, 4],
    "feature_periods":  [5, 6, 7, 8],
    "state_thresholds": [9, 10],
    "macro_release":    [11, 12],
}

LO = np.array([b[0] for b in BOUNDS])
SPAN = np.array([b[1] - b[0] for b in BOUNDS])


def db_components(config_path: Path) -> dict:
    with config_path.open() as f:
        cfg = yaml.safe_load(f)
    return cfg["database"]


def dsn_for(db: dict, dbname: str) -> str:
    return (
        f"host={db['host']} port={db['port']} "
        f"user={db['user']} password={db['password']} "
        f"dbname={dbname} sslmode={db.get('ssl_mode', 'disable')}"
    )


def mean_pairwise_euclidean(x: np.ndarray) -> float:
    """Mean Euclidean distance over all unordered pairs of rows in x (n×d).

    n is pop (<= 256 here), so forming the full n×n matrix is cheap. Returns
    0.0 for n < 2.
    """
    n = x.shape[0]
    if n < 2:
        return 0.0
    # pairwise squared distances via the Gram trick, clamp tiny negatives.
    sq = np.sum(x * x, axis=1)
    d2 = sq[:, None] + sq[None, :] - 2.0 * (x @ x.T)
    d2 = np.maximum(d2, 0.0)
    iu = np.triu_indices(n, k=1)
    return float(np.sqrt(d2[iu]).mean())


def spearman(a, b):
    """Spearman rank correlation. a, b are 1-D sequences of equal length."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 3:
        return float("nan")
    ra = _rankdata(a)
    rb = _rankdata(b)
    ra -= ra.mean()
    rb -= rb.mean()
    denom = math.sqrt((ra * ra).sum() * (rb * rb).sum())
    if denom == 0:
        return float("nan")
    return float((ra * rb).sum() / denom)


def _rankdata(x):
    """Average ranks (1-based), ties shared — enough for Spearman here."""
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    ranks[order] = np.arange(1, len(x) + 1, dtype=float)
    # average tied groups
    _, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
    sums = np.zeros(len(counts))
    np.add.at(sums, inv, ranks)
    avg = sums / counts
    return avg[inv]


def t_half(values_by_gen):
    """First generation index where value < 0.5*value[gen0].

    values_by_gen: list of (generation, value) sorted by generation, gen0 first.
    Returns (t_half_or_None, gmax). None = never halved (right-censored).
    """
    if not values_by_gen:
        return None, 0
    gens = [g for g, _ in values_by_gen]
    v0 = values_by_gen[0][1]
    gmax = gens[-1]
    if v0 <= 0:
        return None, gmax
    thr = 0.5 * v0
    for g, v in values_by_gen:
        if v < thr:
            return g, gmax
    return None, gmax


def load_task_config(db) -> dict:
    """task_id -> {pop, ratio, value} from the optuna_ga_meta study DB."""
    out = {}
    with psycopg.connect(dsn_for(db, "optuna_ga_meta")) as c, \
            c.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            select
              (select value_json from trial_user_attributes u
                 where u.trial_id=t.trial_id and u.key='task_id') task_id,
              (select value from trial_values v where v.trial_id=t.trial_id) value,
              (select param_value from trial_params p
                 where p.trial_id=t.trial_id and p.param_name='pop_size') pop,
              (select param_value from trial_params p
                 where p.trial_id=t.trial_id and p.param_name='elite_ratio') ratio
            from trials t
        """)
        for r in cur.fetchall():
            tid = r["task_id"]
            if tid is None:
                continue
            tid = tid.strip('"')  # value_json is JSON-quoted
            out[tid] = {
                "value": float(r["value"]) if r["value"] is not None else float("nan"),
                "pop": int(round(r["pop"])) if r["pop"] is not None else None,
                "ratio": float(r["ratio"]) if r["ratio"] is not None else None,
            }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path,
                    default=Path("../optuna_ga_meta/config.metaopt.yaml"))
    ap.add_argument("--out-dir", type=Path, default=Path("out"))
    args = ap.parse_args()

    db = db_components(args.config)
    try:
        task_cfg = load_task_config(db)
    except Exception as e:
        print(f"WARN: could not read optuna_ga_meta study ({e}); "
              f"pop/ratio/value will be derived from traces only", file=sys.stderr)
        task_cfg = {}

    args.out_dir.mkdir(parents=True, exist_ok=True)
    seg_names = list(SEGMENTS.keys())

    per_gen_rows = []
    per_task_rows = []

    with psycopg.connect(dsn_for(db, "quantlab_meta")) as c, \
            c.cursor(row_factory=dict_row) as cur:
        cur.execute("select distinct task_id from evaluation_traces order by task_id")
        task_ids = [r["task_id"] for r in cur.fetchall()]
        print(f"tasks: {len(task_ids)}")

        for tid in task_ids:
            cur.execute("""
                select generation, gene_json, score_total, fatal, fingerprint
                from evaluation_traces where task_id=%s order by generation
            """, (tid,))
            rows = cur.fetchall()

            by_gen = {}
            for r in rows:
                by_gen.setdefault(r["generation"], []).append(r)

            u_series = []           # (gen, u_g)
            d_series = []           # (gen, d_g overall)
            seg_series = {s: [] for s in seg_names}  # seg -> (gen, d_g_seg)

            for g in sorted(by_gen):
                members = by_gen[g]
                pop = len(members)
                fps = {m["fingerprint"] for m in members}
                u_g = len(fps) / pop if pop else 0.0
                genes = np.array([m["gene_json"] for m in members], dtype=float)
                norm = (genes - LO) / SPAN          # each dim -> [0,1]
                d_g = mean_pairwise_euclidean(norm)
                u_series.append((g, u_g))
                d_series.append((g, d_g))
                seg_d = {}
                for s, dims in SEGMENTS.items():
                    sd = mean_pairwise_euclidean(norm[:, dims])
                    seg_d[s] = sd
                    seg_series[s].append((g, sd))
                per_gen_rows.append({
                    "task_id": tid, "generation": g, "pop": pop,
                    "u_g": round(u_g, 5), "d_g": round(d_g, 5),
                    **{f"d_{s}": round(seg_d[s], 5) for s in seg_names},
                })

            th_u, gmax = t_half(u_series)
            th_d, _ = t_half(d_series)
            seg_th = {s: t_half(seg_series[s])[0] for s in seg_names}

            cfg = task_cfg.get(tid, {})
            nonfatal = [float(r["score_total"]) for r in rows
                        if not r["fatal"] and r["score_total"] is not None]
            best_trace = max(nonfatal) if nonfatal else float("nan")
            final_score = cfg.get("value", best_trace)
            pop0 = len(by_gen[min(by_gen)]) if by_gen else 0

            per_task_rows.append({
                "task_id": tid,
                "pop": cfg.get("pop", pop0),
                "elite_ratio": round(cfg["ratio"], 4) if cfg.get("ratio") is not None else None,
                "n_generations": len(by_gen),
                "gmax": gmax,
                "total_evals": len(rows),
                "final_score": round(final_score, 5) if not math.isnan(final_score) else None,
                "best_trace_score": round(best_trace, 5) if not math.isnan(best_trace) else None,
                "u0": round(u_series[0][1], 5) if u_series else None,
                "d0": round(d_series[0][1], 5) if d_series else None,
                "T_half_u": th_u,
                "T_half_d": th_d,
                **{f"T_half_{s}": seg_th[s] for s in seg_names},
            })

    # --- write CSVs ----------------------------------------------------------
    pg_path = args.out_dir / "per_gen.csv"
    with pg_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per_gen_rows[0].keys()))
        w.writeheader()
        w.writerows(per_gen_rows)
    pt_path = args.out_dir / "per_task.csv"
    with pt_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per_task_rows[0].keys()))
        w.writeheader()
        w.writerows(per_task_rows)

    report(per_task_rows, seg_names)
    print(f"\nwrote {pg_path}  ({len(per_gen_rows)} rows)")
    print(f"wrote {pt_path}  ({len(per_task_rows)} rows)")


def _summ(label, vals, gmax_for_censored):
    """Print distribution of a T½ column; censored (None) -> gmax+1 sentinel."""
    observed = [v for v in vals if v is not None]
    censored = sum(1 for v in vals if v is None)
    n = len(vals)
    if observed:
        arr = np.array(observed, dtype=float)
        q = np.percentile(arr, [50, 90])
        frac_lt5 = np.mean(arr < 5)
        print(f"  {label:16s} observed={len(observed)}/{n} censored={censored} "
              f"| median={q[0]:.0f} p90={q[1]:.0f} | frac(T½<5 among observed)={frac_lt5:.2f}")
    else:
        print(f"  {label:16s} observed=0/{n} censored={censored} "
              f"(never halved in ANY task — collapse is slow)")


def report(rows, seg_names):
    print("\n" + "=" * 72)
    print("W2 verdict — against frozen judgment (README / experiment-plan §W2)")
    print("=" * 72)

    # T½ distributions
    print("\nT½ distributions (generation at which metric drops below half of gen-0):")
    _summ("T_half_u (fp)", [r["T_half_u"] for r in rows], None)
    _summ("T_half_d (gene)", [r["T_half_d"] for r in rows], None)
    for s in seg_names:
        _summ(f"T_half[{s}]", [r[f"T_half_{s}"] for r in rows], None)

    # Spearman ρ(T½, final score) — censored -> gmax+1 sentinel (slower than all)
    def sentinel(rs, col):
        return [r[col] if r[col] is not None else (r["gmax"] + 1) for r in rs]

    scored = [r for r in rows if r["final_score"] is not None]
    fs = [r["final_score"] for r in scored]
    ev = [r["total_evals"] for r in scored]
    print("\nSpearman ρ over %d tasks (censored T½ -> gmax+1 sentinel):" % len(scored))
    for col in ["T_half_u", "T_half_d"]:
        rho_score = spearman(sentinel(scored, col), fs)
        rho_ev = spearman(sentinel(scored, col), ev)
        print(f"  ρ({col}, final_score) = {rho_score:+.3f}    "
              f"ρ({col}, total_evals) = {rho_ev:+.3f}")

    # operative metric = the one that actually defines T½ for most tasks
    obs_u = sum(1 for r in rows if r["T_half_u"] is not None)
    obs_d = sum(1 for r in rows if r["T_half_d"] is not None)
    n = len(rows)
    print("\nDecision:")
    print(f"  u_g defines T½ for {obs_u}/{n} tasks; d_g for {obs_d}/{n}.")

    def verdict(col):
        obs = [r[col] for r in rows if r[col] is not None]
        if not obs:
            return ("never halves", "塌缩慢 → 落判决表第二行")
        frac_lt5 = np.mean(np.array(obs) < 5)
        rho = spearman(sentinel(scored, col), fs)
        fast = frac_lt5 > 0.5
        corr = (not math.isnan(rho)) and rho > 0.4
        if fast and corr:
            return (f"frac<5={frac_lt5:.2f}, ρ={rho:+.3f}",
                    "BOTH met → 塌缩是真瓶颈 → Niching 立项")
        return (f"frac<5={frac_lt5:.2f}, ρ={rho:+.3f}",
                "未同时满足 → 多样性非瓶颈 → Niching 降级,W1 成唯一杠杆")

    for col in ["T_half_u", "T_half_d"]:
        ev_str, conc = verdict(col)
        print(f"  [{col}] {ev_str}  →  {conc}")


if __name__ == "__main__":
    main()
