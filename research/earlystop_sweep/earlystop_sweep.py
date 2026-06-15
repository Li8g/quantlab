"""
earlystop_sweep.py — W1 EarlyStop 收工规则扫描
(docs/experiment-plan-convergence-diversity-capacity.md §W1;
 接 W2 判决:多样性非瓶颈,杠杆回到收工规则本身).

What it asks
------------
生产默认 `EarlyStopPatience=5 / MinDelta=0.001` 是不是收得太早?多给耐心能
突破 ~0.83 的分数平台,还是平台就是该预算下的真实上限?读数是 **Pareto 面**
(best score × 实耗 evals),不是单分——耐心翻倍若只买 +0.00x 分却花 2× 算力,
结论就是"现役规则已最优"。

Design (pre-registered, see README — frozen before the run)
-----------------------------------------------------------
- 固定 pop=300 / ratio=0.05(生产默认,W2 首轮已证平台区);
- 预算 B=7140(=300+24×285)→ max_generations=25 天花板(派生公式见
  optuna_ga_meta README §4);早停可在天花板前收工——这正是被测量;
- 网格 patience ∈ {3,5,10,20,40} × min_delta ∈ {1e-4,1e-3,1e-2}
  [INVENTED v1] × rep ∈ {0,1,2}(rep 维只为让 GridSampler 出 45 个唯一格,
  ≥3 重复读 0.0x 级效应,不进 body);
- test_mode=false(真费率 10/5bps);其余锁定。

复用 optuna_ga_meta 的 HTTP/storage plumbing(单源)。隔离同 §3:meta 专用
saas(:8090)+ scratch 库,生产 :8080/:5432 零接触。该 saas 二进制**必须**
含 early-stop 透传(internal/api + epoch.engineConfigFromRequest)。

Usage
-----
  # 起 meta saas(必须是含 early-stop 透传的新二进制):
  #   go build -o /tmp/quantlab-saas ./cmd/saas
  #   /tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml
  python earlystop_sweep.py --smoke      # 2 个对照任务,验管线 + 透传,~1min
  python earlystop_sweep.py              # 全网格 45 trials,~3h
"""
import argparse
import csv
import sys
import time
from pathlib import Path

# 单源复用 optuna_ga_meta 的 plumbing(import 无副作用,main 被 __main__ 守卫)。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "optuna_ga_meta"))
from optuna_ga_meta import (  # noqa: E402
    derive_generations, http_json, make_pg_storage, run_task, wait_task,
)

FATAL_SCORE = -5.0          # 与 optuna_ga_meta 同口径
PATIENCES = [3, 5, 10, 20, 40]
MIN_DELTAS = [1e-4, 1e-3, 1e-2]


def fixed_body(args, patience: int, min_delta: float, gens: int) -> dict:
    return {
        "strategy_id": args.strategy, "pair": args.pair, "interval": args.interval,
        "pop_size": args.pop, "max_generations": gens, "elite_ratio": args.ratio,
        "fatal_mdd": args.fatal_mdd,
        "taker_fee_bps": args.taker_fee_bps, "slippage_bps": args.slippage_bps,
        "spawn_mode": "random_once", "test_mode": False,
        "early_stop_patience": patience,
        "early_stop_min_delta": min_delta,
    }


def run_one(args, patience, min_delta, gens):
    """POST one task, wait, return (score, fatal, gens_actual, evals, dur)."""
    t0 = time.monotonic()
    task_id = run_task(args.server, fixed_body(args, patience, min_delta, gens))
    st = wait_task(args.server, task_id)
    dur = time.monotonic() - t0
    if st["status"] != "succeeded":
        raise RuntimeError(f"task {task_id} {st['status']}: {st.get('failure_reason')}")
    ch_id = st["challenger_id"]
    score = http_json("GET", f"{args.server}/api/v1/challengers/{ch_id}").get("score_total")
    fatal = score is None
    evals = gens_actual = None
    try:
        pkg = http_json("GET", f"{args.server}/api/v1/challengers/{ch_id}/package")
        ss = (pkg.get("diagnostics") or {}).get("search_stats") or {}
        evals, gens_actual = ss.get("evaluations_total"), ss.get("generations")
    except Exception:
        pass
    return task_id, score, fatal, gens_actual, evals, dur


def smoke(args):
    """2 个对照任务证明 early-stop 真到达引擎:紧(patience=1,min_delta=0.5,
    几乎立刻无改进→早收)vs 松(patience=99,min_delta=0→必跑满天花板)。
    天花板压到 8 代让 smoke 快。gens_actual 不同即透传生效。"""
    gens = 8
    print("smoke: tight(patience=1, min_delta=0.5) vs loose(patience=99, min_delta=0), "
          f"ceiling={gens} gens")
    _, s_t, _, g_t, e_t, d_t = run_one(args, 1, 0.5, gens)
    print(f"  tight : gens_actual={g_t} evals={e_t} score={s_t} ({d_t:.0f}s)")
    _, s_l, _, g_l, e_l, d_l = run_one(args, 99, 0.0, gens)
    print(f"  loose : gens_actual={g_l} evals={e_l} score={s_l} ({d_l:.0f}s)")
    if g_t is None or g_l is None:
        print("INCONCLUSIVE: search_stats 缺失,无法读 gens_actual")
        return
    if g_l > g_t:
        print(f"PASS: loose 跑满 {g_l} > tight 早收 {g_t} 代 — early-stop 透传生效。")
    else:
        print(f"FAIL: gens loose={g_l} 未超过 tight={g_t} — 透传或早停未起效,排查。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8090")
    ap.add_argument("--config", type=Path,
                    default=Path(__file__).resolve().parent.parent
                    / "optuna_ga_meta" / "config.metaopt.yaml")
    ap.add_argument("--pop", type=int, default=300)
    ap.add_argument("--ratio", type=float, default=0.05)
    ap.add_argument("--budget-evals", type=int, default=7140)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--strategy", default="sigmoid_v1")
    ap.add_argument("--pair", default="BTCUSDT")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--taker-fee-bps", type=float, default=10.0)
    ap.add_argument("--slippage-bps", type=float, default=5.0)
    ap.add_argument("--fatal-mdd", type=float, default=0.70)
    ap.add_argument("--storage", default="")
    ap.add_argument("--study", default="earlystop_btcusdt_1h_b7140")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    ap.add_argument("--smoke", action="store_true",
                    help="跑 2 个对照任务验管线 + early-stop 透传,然后退出")
    args = ap.parse_args()

    # 防呆:server 必须活,且不是生产实例
    try:
        http_json("GET", f"{args.server}/api/v1/evolution/tasks?limit=1", timeout=5)
    except Exception as e:
        raise SystemExit(f"server {args.server} 不可达(先起 meta 实例,见 README): {e}")
    if ":8080" in args.server:
        raise SystemExit("拒绝指向 :8080(生产 lab 实例)— SharpeBank 污染")

    if args.smoke:
        smoke(args)
        return

    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    gens = derive_generations(args.budget_evals, args.pop, args.ratio)
    storage = args.storage or make_pg_storage(args.config)
    print(f"storage: {storage}\nserver:  {args.server}\n"
          f"fixed:   pop={args.pop} ratio={args.ratio} max_gens={gens} (B={args.budget_evals})\n"
          f"grid:    patience×min_delta×rep = {len(PATIENCES)}×{len(MIN_DELTAS)}×{args.reps}")

    search_space = {
        "patience": PATIENCES,
        "min_delta": MIN_DELTAS,
        "rep": list(range(args.reps)),
    }
    rows = []

    def objective(trial: "optuna.Trial") -> float:
        patience = trial.suggest_categorical("patience", search_space["patience"])
        min_delta = trial.suggest_categorical("min_delta", search_space["min_delta"])
        trial.suggest_categorical("rep", search_space["rep"])  # 仅占网格,不进 body
        task_id, score, fatal, g_act, evals, dur = run_one(args, patience, min_delta, gens)
        for k, v in [("task_id", task_id), ("fatal", fatal),
                     ("generations_actual", g_act), ("evaluations_total", evals),
                     ("duration_s", round(dur, 1))]:
            trial.set_user_attr(k, v)
        rows.append({"trial": trial.number, "patience": patience,
                     "min_delta": min_delta, "max_generations": gens,
                     "generations_actual": g_act, "evaluations_total": evals,
                     "score_total": score, "fatal": fatal,
                     "duration_s": round(dur, 1), "task_id": task_id})
        val = FATAL_SCORE if fatal else float(score)
        print(f"trial {trial.number:3d}: patience={patience:2d} min_delta={min_delta:<6g} "
              f"→ score={val:+.4f}{' (FATAL)' if fatal else ''} "
              f"gens={g_act} evals={evals} {dur:.0f}s")
        return val

    n_trials = len(PATIENCES) * len(MIN_DELTAS) * args.reps
    study = optuna.create_study(
        study_name=args.study, storage=storage, direction="maximize",
        sampler=optuna.samplers.GridSampler(search_space), load_if_exists=True)
    done = sum(t.state.is_finished() for t in study.trials)
    if done < n_trials:
        study.optimize(objective, n_trials=n_trials - done)

    args.out.mkdir(parents=True, exist_ok=True)
    if rows:
        with (args.out / "earlystop_summary.csv").open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            if f.tell() == 0:
                w.writeheader()
            w.writerows(rows)
        print(f"\nappended {len(rows)} rows → {args.out}/earlystop_summary.csv")
    print(f"dashboard: optuna-dashboard '{storage}' --host 127.0.0.1 --port 8089")


if __name__ == "__main__":
    main()
