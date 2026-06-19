"""
alpha_sweep.py — W4-A:搜索目标 A/B(raw log-return vs §6.4 minimal-alpha)

What it asks
------------
GA 现役搜索目标是**原始对数收益**(beta 重),但设计文档 §6.4 本意是 per-window
**超 DCA 的 alpha**;上线判据也是 alpha(oos_alpha_monthly≥+5%/yr)。W1/W2/W3 测出
的 ~0.83 / weighted IS alpha ~+1.7%/yr 平台,是在**错目标**上测的。本实验:把目标
切成 minimal-alpha(ROI_strat−ROI_DCA_monthly,gated fitness_version=
research-alpha-min-v1),同一配置重跑,看 **weight-matched IS alpha** 抬不抬过 raw
基线的 ~+1.7%/yr。

判决
----
- alpha 目标的 weighted IS alpha 显著高于 raw → "0.83 是数据天花板"有一部分是
  beta-loaded 目标制造的,该回去改 fitness。
- 不显著 → "数据是瓶颈"被加固成真结论,转 funding/新数据维度。

度量纪律
--------
**不能比 score_total**:alpha 跑的 score_total 是 alpha 单位、与 raw 的 log-return
不可比(fitness_version 不同)。唯一可比量 = `evaluation.alpha_breakdown`
的 weight-matched IS alpha(由 RunISAlphaBreakdown 独立于评分目标算,两边都有)。
口径 = 样本内、未过 OOS/部署摩擦,与上线判据(绿≥+5%/yr)不同轴(同 collect_is_alpha)。

隔离同 §3:meta saas :8090 + scratch 库 :5433,生产 :8080/:5432 零接触。该 saas
二进制**必须**含 fitness_objective 透传(internal/api + epoch + sigmoid_v1 评分分支)。

Usage
-----
  # 起 meta saas(含 fitness_objective 透传的新二进制):
  #   go build -o /tmp/quantlab-saas ./cmd/saas
  #   /tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml
  ../optuna_toy/.venv/bin/python alpha_sweep.py --smoke   # 2 个微预算任务,验透传+stamp+alpha_breakdown
  ../optuna_toy/.venv/bin/python alpha_sweep.py           # 全 A/B:reps×{raw,alpha} @ B=7140
"""
import argparse
import csv
import sys
import time
from pathlib import Path

# 单源复用 optuna_ga_meta 的 HTTP plumbing(import 无副作用,main 被 __main__ 守卫)。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "optuna_ga_meta"))
from optuna_ga_meta import (  # noqa: E402
    derive_generations, http_json, run_task, wait_task,
)

# 四窗 crucible 权重(与 collect_is_alpha / aggregate.go 同口径)。
WEIGHTS = {"6m": 0.10, "2y": 0.20, "5y": 0.30, "10y": 0.40}
OBJECTIVES = ["raw", "alpha"]


def task_body(args, objective: str, pop: int, gens: int) -> dict:
    body = {
        "strategy_id": args.strategy, "pair": args.pair, "interval": args.interval,
        "pop_size": pop, "max_generations": gens, "elite_ratio": args.ratio,
        "fatal_mdd": args.fatal_mdd,
        "taker_fee_bps": args.taker_fee_bps, "slippage_bps": args.slippage_bps,
        "spawn_mode": "random_once", "test_mode": False,
        # 生产 early-stop 默认(不发 → patience=5/min_delta=0.001)。
    }
    if objective == "alpha":
        body["fitness_objective"] = "alpha"   # raw 走默认,不发该字段
    return body


def weighted_is_alpha(pkg: dict):
    """从结果包提 weight-matched IS alpha + per-window。返回 (alpha_w, per_dict)。"""
    ab = (pkg.get("evaluation") or {}).get("alpha_breakdown") or {}
    per = {}
    for w in ab.get("windows") or []:
        if w.get("window") in WEIGHTS and w.get("alpha_monthly_ann") is not None:
            per[w["window"]] = w["alpha_monthly_ann"]
    wsum = sum(WEIGHTS[k] for k in per)
    alpha_w = sum(WEIGHTS[k] * per[k] for k in per) / wsum if wsum else None
    return alpha_w, per


def run_one(args, objective: str, pop: int, gens: int):
    t0 = time.monotonic()
    task_id = run_task(args.server, task_body(args, objective, pop, gens))
    st = wait_task(args.server, task_id)
    dur = time.monotonic() - t0
    if st["status"] != "succeeded":
        raise RuntimeError(f"task {task_id} {st['status']}: {st.get('failure_reason')}")
    ch_id = st["challenger_id"]
    score = http_json("GET", f"{args.server}/api/v1/challengers/{ch_id}").get("score_total")
    pkg = http_json("GET", f"{args.server}/api/v1/challengers/{ch_id}/package")
    fv = ((pkg.get("core") or {}).get("reproducibility_metadata") or {}).get("fitness_version")
    alpha_w, per = weighted_is_alpha(pkg)
    return {
        "objective": objective, "challenger_id": ch_id, "fitness_version": fv,
        "score_total": score, "fatal": score is None,
        "alpha_6m": per.get("6m"), "alpha_2y": per.get("2y"),
        "alpha_5y": per.get("5y"), "alpha_10y": per.get("10y"),
        "alpha_weighted": alpha_w, "duration_s": round(dur, 1), "task_id": task_id,
    }


def smoke(args):
    """微预算(pop=32, gens=3)各跑 raw/alpha 一次,验:①透传不报错 ②alpha 盖章
    research-alpha-min-v1 ③alpha_breakdown 非空(weighted alpha 取得到)。"""
    pop, gens = 32, 3
    print(f"smoke: pop={pop} gens={gens}, raw vs alpha")
    ok = True
    for obj in OBJECTIVES:
        r = run_one(args, obj, pop, gens)
        print(f"  {obj:5s}: fv={r['fitness_version']} score={r['score_total']} "
              f"alpha_w={r['alpha_weighted']} per={{6m:{r['alpha_6m']},5y:{r['alpha_5y']},10y:{r['alpha_10y']}}} "
              f"({r['duration_s']:.0f}s)")
        if obj == "alpha" and r["fitness_version"] != "research-alpha-logexcess-v1":
            print(f"  FAIL: alpha 跑 fitness_version={r['fitness_version']},应为 research-alpha-logexcess-v1"); ok = False
        if obj == "raw" and r["fitness_version"] != "v1-raw-std":
            print(f"  FAIL: raw 跑 fitness_version={r['fitness_version']},应为 v1-raw-std"); ok = False
        if r["alpha_weighted"] is None:
            print(f"  FAIL: {obj} alpha_breakdown 空,取不到 weighted alpha"); ok = False
    print("PASS: 透传 + stamp + alpha_breakdown 全验证" if ok else "FAIL: 见上,排查")


def summarize(rows):
    print("\n=== weight-matched IS alpha (年化, 样本内) by objective ===")
    for obj in OBJECTIVES:
        a = [r["alpha_weighted"] for r in rows if r["objective"] == obj
             and r["alpha_weighted"] is not None]
        if not a:
            print(f"  {obj:5s}: (无有效样本)"); continue
        n = len(a); mean = sum(a) / n
        sd = (sum((x - mean) ** 2 for x in a) / n) ** 0.5 if n > 1 else 0.0
        print(f"  {obj:5s}: n={n} mean={mean*100:+.3f}%/yr sd={sd*100:.3f}pp "
              f"min={min(a)*100:+.3f} max={max(a)*100:+.3f}")
    print("  (raw 历史基线: earlystop 45-trial 加权 IS alpha mean +1.67%/yr)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--pop", type=int, default=300)
    ap.add_argument("--ratio", type=float, default=0.05)
    ap.add_argument("--budget-evals", type=int, default=7140)
    ap.add_argument("--reps", type=int, default=6)
    ap.add_argument("--strategy", default="sigmoid_v1")
    ap.add_argument("--pair", default="BTCUSDT")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--taker-fee-bps", type=float, default=10.0)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--fatal-mdd", type=float, default=0.70)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()

    # 防呆:server 活 + 非生产实例。
    try:
        http_json("GET", f"{args.server}/api/v1/evolution/tasks?limit=1", timeout=5)
    except Exception as e:
        raise SystemExit(f"server {args.server} 不可达(先起 meta 实例): {e}")
    if ":8080" in args.server:
        raise SystemExit("拒绝指向 :8080(生产 lab 实例)— SharpeBank 污染")

    if args.smoke:
        smoke(args)
        return

    gens = derive_generations(args.budget_evals, args.pop, args.ratio)
    print(f"server: {args.server}\nfixed:  pop={args.pop} ratio={args.ratio} "
          f"max_gens={gens} (B={args.budget_evals}) interval={args.interval}\n"
          f"A/B:    {OBJECTIVES} × {args.reps} reps = {len(OBJECTIVES)*args.reps} tasks")

    rows = []
    # 交替 raw/alpha 跑,均摊任何时间漂移(DB/机器状态)。
    for rep in range(args.reps):
        for obj in OBJECTIVES:
            r = run_one(args, obj, args.pop, gens)
            r["rep"] = rep
            rows.append(r)
            tag = " (FATAL)" if r["fatal"] else ""
            aw = r["alpha_weighted"]
            print(f"rep {rep} {obj:5s}: alpha_w={aw*100:+.3f}%/yr score={r['score_total']}{tag} "
                  f"5y={r['alpha_5y']} 10y={r['alpha_10y']} fv={r['fitness_version']} "
                  f"({r['duration_s']:.0f}s)")

    args.out.mkdir(parents=True, exist_ok=True)
    cols = ["rep", "objective", "fitness_version", "score_total", "fatal",
            "alpha_6m", "alpha_2y", "alpha_5y", "alpha_10y", "alpha_weighted",
            "duration_s", "challenger_id", "task_id"]
    with (args.out / "alpha_objective_results.csv").open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if f.tell() == 0:
            w.writeheader()
        w.writerows(rows)
    print(f"\nappended {len(rows)} rows → {args.out}/alpha_objective_results.csv")
    summarize(rows)


if __name__ == "__main__":
    main()
