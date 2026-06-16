"""
w3c_probe.py — W3c 多分辨率相关性探针(本体:纯 1d vs 1h)
(docs/experiment-plan-convergence-diversity-capacity.md §W3c).

What it asks (pre-registered, README — frozen before the run)
------------------------------------------------------------
sigmoid_v1 在 1d 和 1h 两个分辨率上各自演化出的冠军,日频收益相关性 ρ 有多高?
ρ 低 = 两个分辨率抓的是不同的 edge,组合到分配层能去相关降波动(Path A 有腿);
ρ 高 = 同一信号换了采样率,融合无新增分散,关闭多分辨率线。

判决 [INVENTED v1]:
  ρ ≤ 0.5  → Path A 有腿:进 allocator(先 vol-parity / 权重验证挂 W3a OOS)
  ρ > 0.5  → 关闭多分辨率线
锚:等权两腿的组合波动缩放 = √((1+ρ)/2)(ρ=0.5 仍约 −13% 波动)。

口径
----
- 两冠军各取**最长非 Fatal 窗**的 per-bar log-return(returns-export 导出),
  1h 序列按 UTC 日聚合(日内 log-return 求和),1d 已是日频;
- 按**共同 UTC 日**取交集后算 Pearson ρ;CI 用循环分块自助(block≈√n,
  尊重日收益自相关)。报告交集 N 与跨度。
- 演化与导出用**同一组** friction/fatal_mdd(否则恢复的权益路径不一致)。

隔离:全程 meta :8090 / :5433,生产零接触(spawn 不可控 seed ⇒ 冠军有噪声,
但探针问的是两分辨率的结构相关性,非单次最优,见 README 噪声纪律)。

Prereqs
-------
  python w3c_setup.py                                  # 1d bar 已重采样进 meta
  go build -o /tmp/returns-export ./cmd/returns-export  # 导出件
  go build -o /tmp/quantlab-saas ./cmd/saas
  /tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml  # :8090

Usage
-----
  python w3c_probe.py --smoke    # 一次 1d 演化→导出→自相关==1,验管线
  python w3c_probe.py            # 本体:evolve@1d + @1h → ρ + 判决
"""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

# 单源复用 optuna_ga_meta 的 HTTP plumbing。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "optuna_ga_meta"))
from optuna_ga_meta import (  # noqa: E402
    derive_generations, http_json, run_task, wait_task,
)

DAY_MS = 86_400_000
RHO_THRESHOLD = 0.5  # [INVENTED v1] 判决阈值


def evolve(args, interval: str):
    """POST 一次演化任务,等完,返回 (task_id, challenger_id, champion_gene obj)。"""
    gens = derive_generations(args.budget_evals, args.pop, args.ratio)
    body = {
        "strategy_id": args.strategy, "pair": args.pair, "interval": interval,
        "pop_size": args.pop, "max_generations": gens, "elite_ratio": args.ratio,
        "fatal_mdd": args.fatal_mdd,
        "taker_fee_bps": args.taker_fee_bps, "slippage_bps": args.slippage_bps,
        "spawn_mode": "random_once", "test_mode": False,
    }
    t0 = time.monotonic()
    task_id = run_task(args.server, body)
    st = wait_task(args.server, task_id)
    dur = time.monotonic() - t0
    if st["status"] != "succeeded":
        raise RuntimeError(f"evolve@{interval} task {task_id} {st['status']}: "
                           f"{st.get('failure_reason')}")
    ch = st["challenger_id"]
    pkg = http_json("GET", f"{args.server}/api/v1/challengers/{ch}/package")
    gene = (pkg.get("core") or {}).get("champion_gene")
    if not gene:
        raise RuntimeError(f"evolve@{interval}: no core.champion_gene in package")
    print(f"evolve@{interval}: gens={gens} → challenger={ch[:12]} ({dur:.0f}s)")
    return task_id, ch, gene


def export_daily(args, interval: str, gene: dict) -> dict:
    """调 returns-export 导出冠军最长窗 per-bar 收益,聚合成 {utc_day: sum_logret}。"""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as gf:
        json.dump(gene, gf)
        gene_path = gf.name
    csv_path = args.out / f"returns_{interval}.csv"
    cmd = [
        args.export_bin, "--config", str(args.config),
        "--strategy", args.strategy, "--pair", args.pair, "--interval", interval,
        "--gene-file", gene_path,
        "--taker-fee-bps", str(args.taker_fee_bps),
        "--slippage-bps", str(args.slippage_bps),
        "--fatal-mdd", str(args.fatal_mdd),
        "--out", str(csv_path),
    ]
    # stderr(window/span)透传到屏幕,便于人工核对。
    subprocess.run(cmd, check=True)
    return load_daily(csv_path)


def load_daily(path: Path) -> dict:
    """读 (open_time_ms, log_return) CSV → {open_time//DAY_MS: 当日 log-return 之和}。"""
    daily: dict[int, float] = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            day = int(row["open_time_ms"]) // DAY_MS
            daily[day] = daily.get(day, 0.0) + float(row["log_return"])
    return daily


def align(a: dict, b: dict):
    """共同 UTC 日交集 → (days, x, y) 三个等长数组。"""
    days = sorted(set(a) & set(b))
    x = np.array([a[d] for d in days])
    y = np.array([b[d] for d in days])
    return days, x, y


def block_bootstrap_ci(x, y, n_boot=2000, seed=0):
    """循环分块自助的 Pearson ρ 90% CI(block≈√n,尊重日收益自相关)。"""
    n = len(x)
    block = max(1, int(round(np.sqrt(n))))
    rng = np.random.default_rng(seed)
    rhos = np.empty(n_boot)
    for b in range(n_boot):
        idx = []
        while len(idx) < n:
            start = rng.integers(0, n)
            idx.extend((start + np.arange(block)) % n)
        idx = np.array(idx[:n])
        xi, yi = x[idx], y[idx]
        if xi.std() == 0 or yi.std() == 0:
            rhos[b] = np.nan
            continue
        rhos[b] = np.corrcoef(xi, yi)[0, 1]
    rhos = rhos[~np.isnan(rhos)]
    return float(np.percentile(rhos, 5)), float(np.percentile(rhos, 95))


def pearson(x, y) -> float:
    return float(np.corrcoef(x, y)[0, 1])


def smoke(args):
    """管线自检:一次演化(默认 1d,快)→ 导出 → 日频自相关必为 1.0,
    且 lag-1 自相关 < 1(证 corr/align/聚合数学没把一切都算成 1)。"""
    print(f"smoke: evolve@{args.smoke_interval} → export → self-ρ 应为 1.0")
    _, _, gene = evolve(args, args.smoke_interval)
    d = export_daily(args, args.smoke_interval, gene)
    _, x, _ = align(d, d)
    self_rho = pearson(x, x)
    lag1 = pearson(x[1:], x[:-1]) if len(x) > 2 else float("nan")
    print(f"  n={len(x)}  self-ρ={self_rho:.6f}  lag1-ρ={lag1:+.4f}")
    if abs(self_rho - 1.0) < 1e-9 and abs(lag1) < 0.999:
        print("PASS: 自相关=1、lag1≠1 — export+resample+corr 管线正确。")
    else:
        print("FAIL: 自相关数学异常,排查 load_daily/align/pearson。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--config", type=Path,
                    default=Path(__file__).resolve().parent.parent
                    / "optuna_ga_meta" / "config.metaopt.yaml")
    ap.add_argument("--export-bin", default="/tmp/returns-export",
                    help="returns-export 二进制(go build -o … ./cmd/returns-export)")
    ap.add_argument("--strategy", default="sigmoid_v1")
    ap.add_argument("--pair", default="BTCUSDT")
    ap.add_argument("--pop", type=int, default=300)
    ap.add_argument("--ratio", type=float, default=0.05)
    ap.add_argument("--budget-evals", type=int, default=7140)
    ap.add_argument("--taker-fee-bps", type=float, default=10.0)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--fatal-mdd", type=float, default=0.70)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--smoke-interval", default="1d")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    # 防呆:server 活 + 不是生产 + 导出件存在。
    try:
        http_json("GET", f"{args.server}/api/v1/evolution/tasks?limit=1", timeout=5)
    except Exception as e:
        raise SystemExit(f"server {args.server} 不可达(先起 meta saas,见模块头): {e}")
    if ":8080" in args.server:
        raise SystemExit("拒绝指向 :8080(生产 lab)— SharpeBank 污染")
    if not Path(args.export_bin).exists():
        raise SystemExit(f"找不到 {args.export_bin}:go build -o {args.export_bin} ./cmd/returns-export")

    if args.smoke:
        smoke(args)
        return

    # 本体:两分辨率各演化一冠军 → 导出 → 对齐 → ρ。
    rows = {}
    daily = {}
    for interval in ("1d", "1h"):
        task_id, ch, gene = evolve(args, interval)
        rows[interval] = {"task_id": task_id, "challenger_id": ch, "gene": gene}
        daily[interval] = export_daily(args, interval, gene)

    days, x, y = align(daily["1d"], daily["1h"])
    rho = pearson(x, y)
    lo, hi = block_bootstrap_ci(x, y)
    vol_scale = float(np.sqrt((1 + rho) / 2))
    span = f"[{days[0] * DAY_MS}..{days[-1] * DAY_MS}]"

    verdict = ("ρ ≤ 0.5 → Path A 有腿(进 allocator,先 vol-parity / 权重验证挂 W3a OOS)"
               if rho <= RHO_THRESHOLD else
               "ρ > 0.5 → 关闭多分辨率线")
    print("\n" + "=" * 60)
    print(f"W3c 探针结果(sigmoid_v1 {args.pair}, 1d vs 1h)")
    print(f"  共同 UTC 日 N={len(days)}  span={span}")
    print(f"  Pearson ρ = {rho:+.4f}   90% CI [{lo:+.4f}, {hi:+.4f}]")
    print(f"  等权组合波动缩放 √((1+ρ)/2) = {vol_scale:.4f}")
    print(f"  判决 [INVENTED v1]: {verdict}")
    print("=" * 60)

    summary = {
        "pair": args.pair, "strategy": args.strategy,
        "pop": args.pop, "ratio": args.ratio, "budget_evals": args.budget_evals,
        "taker_fee_bps": args.taker_fee_bps, "slippage_bps": args.slippage_bps,
        "fatal_mdd": args.fatal_mdd,
        "n_common_days": len(days), "span_ms": [days[0] * DAY_MS, days[-1] * DAY_MS],
        "pearson_rho": rho, "ci90": [lo, hi], "vol_scale": vol_scale,
        "rho_threshold": RHO_THRESHOLD,
        "path_a_has_legs": rho <= RHO_THRESHOLD,
        "challengers": {iv: rows[iv]["challenger_id"] for iv in rows},
        "task_ids": {iv: rows[iv]["task_id"] for iv in rows},
        "champion_genes": {iv: rows[iv]["gene"] for iv in rows},
    }
    (args.out / "w3c_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"wrote {args.out}/w3c_summary.json (+ returns_1d.csv / returns_1h.csv)")


if __name__ == "__main__":
    main()
