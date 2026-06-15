"""
collect_is_alpha.py — 给 ~0.83 ScoreTotal 平台配一个直观读数(W1 后处理)

ScoreTotal(log-return blend,一致性惩罚后)是 GA 的**搜索目标**,没有满分刻度,
"0.83" 本身不可解释。本脚本把每个 trial 的 **IS alpha**(策略相对 DCA 的年化
超额收益,与 RunOOS 同口径)从结果包里捞出来,按四窗 crucible 权重
(6m/2y/5y/10y = .10/.20/.30/.40)加权成一个 weight-matched 标量,让平台旁边
立刻有个 "+x%/yr" 的人话数。

数据源:`EvaluationLayer.AlphaBreakdown`(resultpkg/types.go,alpha-v1,
forward-only 诊断字段)。weekly==monthly(本数据 DCA 双基线退化为同值),
取 monthly(= OOS decision_color 判据口径)。

读 out/earlystop_summary.csv 的 task_id,逐个回查 :8090 的结果包 → 写
out/earlystop_is_alpha.csv,并打印按 (patience, min_delta) 的平台读数。
saas(:8090)+ meta PG(:5433)须在跑(同 earlystop_sweep README)。
"""
import csv
import sys
from pathlib import Path

# 单源复用 optuna_ga_meta 的 HTTP plumbing。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "optuna_ga_meta"))
from optuna_ga_meta import http_json  # noqa: E402

SERVER = "http://127.0.0.1:8090"
WINDOWS = ["6m", "2y", "5y", "10y"]
WEIGHTS = {"6m": 0.10, "2y": 0.20, "5y": 0.30, "10y": 0.40}  # crucible 权重(不归一)


def alpha_for_task(task_id: str):
    """回查一个 task 的结果包,返回 (per-window alpha_monthly dict, 加权聚合)。
    缺窗(Fatal/cascade-skip)按其权重缺席,聚合只在出现的窗上加权。"""
    st = http_json("GET", f"{SERVER}/api/v1/evolution/tasks/{task_id}")
    ch = st.get("challenger_id")
    if not ch:
        return {}, None, None
    pkg = http_json("GET", f"{SERVER}/api/v1/challengers/{ch}/package")
    ab = ((pkg.get("evaluation") or {}).get("alpha_breakdown") or {})
    per, strat = {}, {}
    for w in ab.get("windows") or []:
        per[w["window"]] = w["alpha_monthly_ann"]
        strat[w["window"]] = w["strat_ann"]
    if not per:
        return {}, None, None
    wsum = sum(WEIGHTS[w] for w in per)
    alpha_w = sum(WEIGHTS[w] * per[w] for w in per) / wsum
    strat_w = sum(WEIGHTS[w] * strat[w] for w in strat) / wsum
    return per, alpha_w, strat_w


def main():
    here = Path(__file__).resolve().parent
    src = here / "out" / "earlystop_summary.csv"
    dst = here / "out" / "earlystop_is_alpha.csv"
    with src.open() as f:
        rows = list(csv.DictReader(f))

    out_rows = []
    for r in rows:
        per, alpha_w, strat_w = alpha_for_task(r["task_id"])
        out_rows.append({
            "trial": r["trial"], "patience": r["patience"],
            "min_delta": r["min_delta"], "score_total": r["score_total"],
            **{f"alpha_{w}": per.get(w) for w in WINDOWS},
            "strat_ann_w": strat_w, "alpha_ann_w": alpha_w,
        })
        a = f"{alpha_w:+.4f}" if alpha_w is not None else "  n/a "
        print(f"trial {r['trial']:>2}: score={float(r['score_total']):.4f}  "
              f"IS_alpha_w={a}/yr  "
              f"(6m={per.get('6m'):+.3f} 2y={per.get('2y'):+.3f} "
              f"5y={per.get('5y'):+.3f} 10y={per.get('10y'):+.3f})"
              if per else f"trial {r['trial']:>2}: score={r['score_total']} (no alpha)")

    with dst.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)
    print(f"\nwrote {len(out_rows)} rows → {dst}")

    # 平台读数:全场 + 判决格(默认 min_delta=1e-3)的 patience 5 vs 20。
    al = [r["alpha_ann_w"] for r in out_rows if r["alpha_ann_w"] is not None]
    sc = [float(r["score_total"]) for r in out_rows]
    print(f"\n平台读数(全 {len(al)} trial):")
    print(f"  ScoreTotal   mean={sum(sc)/len(sc):.4f}  "
          f"min={min(sc):.4f}  max={max(sc):.4f}")
    print(f"  IS_alpha_w   mean={sum(al)/len(al):+.4f}/yr  "
          f"min={min(al):+.4f}  max={max(al):+.4f}")


if __name__ == "__main__":
    main()
