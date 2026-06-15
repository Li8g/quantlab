# earlystop_sweep — W1 EarlyStop 收工规则扫描

权威设计源:`docs/experiment-plan-convergence-diversity-capacity.md` §W1。
接 **W2 判决**(`research/diversity_collapse/`:多样性塌缩不是瓶颈)——杠杆回到
收工规则本身。挂靠 LEARN-ga-rl-bayesian §12.4。

## 问题

生产默认 `EarlyStopPatience=5 / MinDelta=0.001`(`engine.DefaultConfig`)是不是
过早判"无进展"?多给耐心能突破 ~0.83 的分数平台,还是平台就是该预算下的真实
上限?**读数是 Pareto 面,不是单分**:best score × 实耗 evals——耐心翻倍若只买
+0.00x 分却花 2× 算力,结论就是"现役规则已最优"。

## 前置:本系列第一个 Go 改动(已落地)

`early_stop_patience` / `early_stop_min_delta` 此前**不在** `CreateEvolutionTaskRequest`
暴露面。已加两个可选指针字段(omitempty,nil→`DefaultConfig`),
`epoch.engineConfigFromRequest` 透传进 `EngineConfig`。**只 gate 收工时机,不碰
任何 gene 的分数 → 无 `fitness_version` 事件**;schema additive。校验:patience≥0
(0 禁用早停)、min_delta≥0。`--smoke` 已端到端证明透传生效(tight 第 2 代收工
vs loose 跑满天花板)。

## 设计(预注册 [INVENTED v1] —— 跑前冻结,事后不改)

- 固定 **pop=300 / ratio=0.05**(生产默认,W2 首轮已证平台区);
- 预算 **B=7140**(=300+24×285,补 W2 首轮的预算盲区)→ max_generations=**25**
  天花板(派生公式见 optuna_ga_meta README §4);早停可在天花板前收工——这正是
  被测量的量;
- 网格 **patience ∈ {3,5,10,20,40} × min_delta ∈ {1e-4,1e-3,1e-2}** × rep∈{0,1,2}
  (rep 维只为让 GridSampler 出 15×3=45 个唯一格;首轮噪声 Δ≈0.008~0.026,无重复
  读不出 0.0x 级效应);
- test_mode=false(真费率 10/5bps),fatal_mdd=0.7,spawn=random_once,其余锁定;
- 隔离同 optuna_ga_meta §3:meta 专用 saas(:8090)+ scratch 库 `quantlab_meta`,
  生产 :8080/:5432 零接触。**该 saas 二进制必须含 early-stop 透传**。

## 预注册判决 [INVENTED v1]

> **patience 20 vs 5 的 best-score 分差 > 2×噪声 σ**(σ = 同格 rep 实测标准差)
> → 收工规则确实过严,**改默认值**(纯 config,无版本事件);
> 否则**关闭此线**,~0.83 平台即该预算下的真实上限。

辅以 Pareto 读法:即便分差过线,若多花的 evals 不成比例(分/evals 边际递减到
噪声内),仍判"现役规则实务最优"。

## 用法

```bash
# 1) 起 meta saas(必须是含 early-stop 透传的新二进制):
go build -o /tmp/quantlab-saas ./cmd/saas
/tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml
#   meta PG(:5433)需在跑;若没起:
#   /usr/lib/postgresql/17/bin/pg_ctl -D /home/l9g/quantlab-meta-pg/data -l .../pg.log start

# 2) 验管线 + 透传(~1min):
cd research/earlystop_sweep
../optuna_toy/.venv/bin/python earlystop_sweep.py --smoke --pop 40

# 3) 全网格(45 trials,~3h):
../optuna_toy/.venv/bin/python earlystop_sweep.py
```

依赖 = optuna + psycopg + PyYAML(optuna_toy 的 .venv 已满足);import 复用
`../optuna_ga_meta/optuna_ga_meta.py` 的 HTTP/storage plumbing(单源)。

## 产出

- `out/earlystop_summary.csv` — 每 trial 的 (patience, min_delta) + 实耗
  generations/evals + score + 时长。
- optuna study `earlystop_btcusdt_1h_b7140`(:5433 库 optuna_ga_meta),可
  optuna-dashboard 查看,可断点续跑(load_if_exists)。
- `analyze.py` — 读 CSV,按冻结判决表算池化 σ / patience 20 vs 5 分差 / Pareto。

## 结果(2026-06-15,45 trials 全完成,无 Fatal)

**判决 = 关闭此线:patience 20 vs 5 的分差在噪声内,~0.83 平台是 B=7140 下的
真实上限;现役默认(patience=5, min_delta=0.001)已在 Pareto 拐点,不改默认。**
预注册阈值未动。

证据(`analyze.py`,数字权威):
- **池化同格噪声 σ = 0.0033**(2σ = 0.0066,3 重复实测)。
- **判决比较**(默认 min_delta=0.001):patience=5 mean 0.8278 / max 0.8296;
  patience=20 mean 0.8302 / max 0.8310 → **Δmean=+0.0025、Δmax=+0.0014,均 ≤ 2σ**
  ⇒ 不满足"过严"条款 → 关闭此线。
- **Pareto**(md≤1e-3):patience=5 best 0.8316 @ ~6428 evals;patience≥10 才
  跑满 7140 evals,best 仅 0.833~0.834——多花 10–25% 算力只换 +0.001~0.002
  (落在噪声内)。patience=5 是拐点。
- **min_delta 边际**:1e-4(mean 0.8301)≈ 1e-3(0.8278),差异 <2σ;**1e-2
  明显偏差(0.8215,平均 18.5 代就早收)= 唯一明确坏旋钮**。默认 1e-3 无需动;
  1e-4 均值略高但跑满预算(24 代),不划算。
- **低 patience=3 高方差**:reps {0.8217(14代), 0.8240(21代), 0.8354(25代)},
  σ≈0.007。全场最高分 0.8354 出在 patience=3——是高方差幸运抽样(有时早收 12–14
  代得 0.82),**不构成"patience=3 更好"的证据**(其均值更低)。

**与 W2 合起来的含义**:W2 排除"多样性塌缩是瓶颈",W1 排除"收工过早是瓶颈"——
**~0.83 平台不是早停/塌缩的伪影,是该预算/数据/13 维容量下的真实天花板**。要
突破只能走 W3(扩容 × 更强抗过拟合),而 W3b gated on mainnet 摩擦数据;W3a
(抗过拟合协议模板)可先行。RL/Bandit 维持不动。

### "0.83" 是多大?—— IS alpha 直观读数(`collect_is_alpha.py`)

ScoreTotal 是 GA 的**搜索目标**(log-return blend + 一致性惩罚),没有满分刻度,
"0.83" 不可解释。把每个 trial 的 **IS alpha**(策略 vs DCA 的年化超额收益,与
RunOOS 同口径,源 `EvaluationLayer.AlphaBreakdown`)按四窗 crucible 权重
(.10/.20/.30/.40)加权成 weight-matched 标量,给平台配人话数:

- **~0.83 平台 ≈ +1.7%/yr 加权 IS alpha**(全 45 trial:mean +1.67%、min +1.12%、
  max +1.94%/yr)。alpha 与 ScoreTotal **单调同向**(最高分 trial13 0.8354 = 最高
  alpha +1.94%/yr;最低 trial9 0.8052 = +1.12%)——印证 ScoreTotal 是 alpha 的忠实
  代理。
- **edge 集中在 5y 窗**(各 trial 稳定 ~+4%/yr);6m 正但噪声大,2y 微负,10y
  近零~微正。
- **口径警示**:这是**样本内、扣 10/5bps 费率前后但未过 OOS、未过部署摩擦护栏**
  的数。上线判据仍是 `oos_alpha_monthly + decision_color`(绿 ≥ +5%/yr),与本数
  不同轴。+1.7%/yr 让"平台天花板很矮"这件事变直观——更说明杠杆在 W3 容量,不在
  旋钮。

数字权威 = 本节 + `out/earlystop_summary.csv` + `out/earlystop_is_alpha.csv` +
`analyze.py` + `collect_is_alpha.py`;判决表(上)冻结不改。
