# W4-A — 搜索目标 A/B:raw log-return vs §6.4 alpha

**裁决:优化 alpha 不能破平台。GA 用原始对数收益当搜索目标 ≈ 直接优化 alpha,
两者落同一 ~+1.8%/yr 的样本内 alpha 平台。瓶颈是数据/特征维度,不是搜索目标。**

数字权威 = `out/alpha_objective_results.csv`(valid v3 run)。

---

## 1. 问的是什么

设计文档 `docs/进化计算引擎.md` §6.4「单窗口评分」规定 per-window 分应是**超 DCA
的 alpha**(`ROI_strat − ROI_DCA`),DCA 双基准(§6.2)就是为此存在。但实现
`internal/strategies/sigmoid_v1/evaluate_window.go` 实际给 GA 的是**纯对数收益**
`log(navFinal/navStart)`,DCA 算了却从不减(只在 `verification` 上线闸门用)。

于是 GA 的**搜索目标**(raw return,beta 重)≠ **上线判据**(`oos_alpha_monthly`,
减 DCA)。W1/W2/W3 测出的 ~0.83 / 加权 IS alpha ~+1.7%/yr 平台,是在这个**可能
错的目标**上测的。本实验:把目标切成 alpha,同配置重跑,看 weighted IS alpha 抬不抬。

判决预设:
- alpha 目标显著抬过 raw 的 ~+1.7% → 现役目标把 alpha 留在桌上,§6.4 该补,回去改 fitness。
- 追平或顶不过 → "数据维度是真天花板"被独立第二条路确认,W3"转新数据"坐实。

## 2. 隔离与门控

- meta saas `:8090` + scratch 库 `quantlab_meta`@`:5433`,生产 `:8080`/`:5432` 零接触。
- alpha 目标是 **gated research 开关**:`CreateEvolutionTaskRequest.fitness_objective="alpha"`
  (缺省/`"raw"` = 现役)。新字段全 `json:"-"`(不进 plan_hash)→ 生产 raw 路径逐字节不变。
  alpha 跑盖 `fitness_version=research-alpha-logexcess-v1`,绝不与 v1-raw-std 比分。
- 固定 pop=300 / ratio=0.05 / B=7140 / 25 代 / 1h / fee 10·5bps / 早停默认;raw/alpha 交替
  6 reps(seed 服务端不可控 → reps 只为均摊噪声)。

## 3. 度量纪律(踩了两次坑才对)

**唯一可比量 = `evaluation.alpha_breakdown` 的 weight-matched IS alpha**
(`alpha_monthly_ann`,四窗权重 .10/.20/.30/.40 加权),由 `verification.RunISAlphaBreakdown`
**独立于评分目标**算,raw/alpha 两边都有。**绝不比 `ScoreTotal`**——alpha 跑的 ScoreTotal
是 alpha 单位、与 raw 的 log-return 不可比。口径 = 样本内、未过 OOS/部署摩擦,与上线判据
(绿≥+5%/yr)不同轴。

## 4. 两次报废的迭代(教训)

| 版本 | 目标实现 | 结果 | 根因 |
|---|---|---|---|
| v1 `research-alpha-min-v1` | per-window `ROI_strat − ROI_DCA`(**未年化的累计 ROI**) | alpha −8.8%/yr(假) | 跨 6mo→10yr 异长窗减累计 DCA,10y 累计 DCA 巨大且不可战胜 → 该项非歧视 → GA 过拟合 6m 窗(+56%/yr)、丢长窗 |
| v2 `research-alpha-ann-v1` | per-window **年化** log 超额 `(log strat − log(1+DCA))/years` | alpha −12.1%/yr(假) | **改了 `cr.Score.Value` 的语义**(log-return→alpha),但 `alpha.go:63` 的度量硬编码 `exp(Score.Value/years)` 假设它是 log-return → **度量本身被污染**,10y 假报 −37.7%/yr |
| **v3 `research-alpha-logexcess-v1`** | **聚合层** per-window log 超额 `log(strat) − log(1+DCA)`,`Score.Value` 保持纯 log-return | **alpha +1.75%/yr(有效)** | — |

**架构教训**:`cr.Score.Value = log-return` 是**载重语义**(`RunISAlphaBreakdown`/`RunOOS`/
Sharpe stats 都靠它)。目标改动必须放在**聚合层**(`fitness.AggregateScoreTotal` 减
per-window `log(1+DCA_ROI)`),不能改 per-window 分的意义——否则度量随之失效。
v1/v2 的 `*_INVALID` 数据未入库(数字见上表),v3 是唯一有效结果。

附带验证:`TestBuildEvaluablePlan_AlphaObjectivePerWindowDCA` 证明 per-window DCA 接线
一直正确(`DCAMonthlyROI` 非零、对得上直接 sim)——v2 看到的"DCA≈0"是被污染的度量误导的反推,
非真接线 bug。

## 5. 有效结果(v3)

| objective | weighted IS alpha mean | sd | 5y | 10y |
|---|---|---|---|---|
| raw (`v1-raw-std`) | **+1.81%/yr** | 0.091pp | +0.038 | +0.007 |
| alpha (`research-alpha-logexcess-v1`) | **+1.75%/yr** | 0.110pp | +0.038 | +0.009 |

- **统计上无区别**:Δ = −0.06pp,pooled SE ≈ 0.058pp,t ≈ 1.0,p ≈ 0.34;方向甚至略偏 raw。
- alpha 目标的 `ScoreTotal` ≈ 0.05 vs raw ≈ 0.83 → GA 确实优化了**不同**的函数,却落同一 alpha。
- alpha 目标下 10y 窗健康(+0.009,与 raw 同)→ 不再是 v1/v2 的近现金退化,GA 找到的是
  "骑 beta 且跑赢 DCA"的基因,和 raw 几乎一样。

## 6. 裁决与去留

**§6.4 的目标偏离是真的,但在此 regime 不咬人**:raw return 经验上是 alpha 的忠实代理,
即便直接优化 alpha 也挤不出更多(13 维价格/流空间封顶 ~+1.8%/yr IS alpha)。这**用独立
第二条路确认了 W1/W2/W3 的"0.83/+1.7% 是真容量天花板"**——不只是"调超参没用",而是"换目标也没用"。
瓶颈是数据/特征维度。

**决定:不改生产 fitness。** 补 §6.4 会 bump `fitness_version` + 冠军重测,换零 alpha 收益,
不值。§6.4 偏离记为**已知、缺省有意**的实现选择(本文 + 设计文档 §6.4 实现说明 + 代码注释)。

**保留 gated alpha 目标代码**(门控、零生产影响、全测试绿)作可复用研究工具:
将来可在别的 asset/regime 试 alpha 目标——那里 beta 与 alpha 可能真分开,raw 代理可能失效。

## 7. 局限(诚实)

BTC 1h、单 budget、**样本内** alpha(非 OOS)、6 reps。"无区别"的 null 在此 regime 成立。
§6.4 偏离仍是**潜在**问题:raw 在此追踪 alpha,只因 BTC 的 beta 与可得 alpha 由相近基因够到;
在 beta/alpha 真分开的 asset/regime(震荡市、carry 策略),raw 目标可能真的落后。

## 8. 复跑

```
# meta PG :5433(手动起):
/usr/lib/postgresql/17/bin/pg_ctl -D /home/l9g/quantlab-meta-pg/data -l /home/l9g/quantlab-meta-pg/pg.log start
# meta saas :8090(必须含 fitness_objective 透传的新二进制):
go build -o /tmp/quantlab-saas ./cmd/saas
nohup /tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml > /tmp/quantlab-meta-saas.log 2>&1 & disown
# smoke(验透传+stamp+alpha_breakdown)+ 全 A/B:
../optuna_toy/.venv/bin/python -u alpha_sweep.py --smoke
../optuna_toy/.venv/bin/python -u alpha_sweep.py --reps 6
```
