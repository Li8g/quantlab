# W1 + W2 + W3c 结论:~0.83 ScoreTotal 平台是真实天花板(2026-06-15;W3c 2026-06-16 补)

> **一句话**:W2 排除"种群多样性塌缩"、W1 排除"早停收工过严"——两者合论,
> ~0.83 的 IS `ScoreTotal` 平台**不是搜索流程的伪影**,是 `B=7140` 预算 ×
> 单 pair(BTCUSDT 1h)数据 × 13 维染色体容量下的**真实上限**。要突破这个数
> 只剩 W3(扩容 × 更强抗过拟合),不能靠继续调 GA 的搜索旋钮。

- **权威设计源**:`docs/experiment-plan-convergence-diversity-capacity.md`(W2→W1→W3 排序与预注册判决表)。
- **数字权威**:`research/diversity_collapse/README.md`(W2)、`research/earlystop_sweep/README.md` + `out/earlystop_summary.csv` + `analyze.py`(W1)。本文件是两者的**综合解读**,不重述全部读数。
- **来源链**:optuna_ga_meta 首轮判决(README §7:"真约束是 EarlyStop 收敛检测而非 (pop, ratio)")→ 本计划把"收敛检测"拆成 W2(多样性)+ W1(收工规则)两个可证伪假设逐个排除。
- 所有预注册判决阈值标 `[INVENTED v1]`,**跑前冻结、事后不改**(mra_ab 实践已证这条纪律值钱)。

---

## W2:多样性塌缩不是瓶颈 → Niching 降级(非弃案)

**假设**:EarlyStop 提前收工的机制猜想是"种群趋同 → 无进展"。若趋同极快(5 代内),则 Niching / fitness-sharing 值得立项进引擎。

**方法**:`research/diversity_collapse/`,**只读** meta PG(:5433),**零 Go 改动**。数据已就位——optuna_ga_meta 首轮 51 个 task × 逐代**完整种群**快照(`evaluation_traces`,每代行数 = pop)。每 (task, generation) 算:
- 指纹多样性 `u_g` = unique(fingerprint)/pop(表型);
- 基因空间散布 `d_g` = 13 维按 bounds 归一后的平均成对欧氏距离(连续,分 5 个 block-crossover segment 各算);
- 塌缩时刻 `T½` = 首次跌破 0.5×第 0 代值的代数;
- 与最终最优 ScoreTotal、实耗 evals 的 Spearman 秩相关。

**判决 = 判决表第二行:多样性塌缩不是当前瓶颈 → Niching/fitness-sharing 降级,W1 成为唯一杠杆。** 四条证据:
1. `u_g` 51/51 task 全程**不跌破半值**(量化去重后表型多样性始终保留);
2. `d_g` 48/51 跌破半值,但**中位 T½=8 代、仅 10% 早于第 5 代** ⇒ 预注册"T½ 普遍 < 5 代"不满足(速度支落空);
3. `ρ(T½_d, 最终分)=+0.427` 名义过 0.4,但被 pop **混淆**(`ρ(pop, T½_d)=+0.865`:大种群既塌得慢又分高,pop 是共因,不是"保多样性→高分"的因果);
4. segment 塌缩先后:`macro_release` / `micro_dynamics`(中位 5 代)最快、`feature_periods` 最慢(21/51 从不减半)——GA 早早钉死宏观旋钮,却在最关键的 EMA/MAV 周期段持续探索。

---

## W1:早停收工不过严 → 关闭此线

**假设**:引擎默认 `EarlyStopPatience=5 / MinDelta=0.001` 是否过早判"无进展",多给耐心能否突破 0.83 平台?

**前置 Go 改动**(本系列第一个,小且 additive):`CreateEvolutionTaskRequest` 加 `early_stop_patience *int` / `early_stop_min_delta *float64`(omitempty,nil→`DefaultConfig`),`epoch.engineConfigFromRequest` 透传进 `EngineConfig`;validate(patience≥0,0 禁用早停;min_delta≥0)。**只 gate 收工时机,不碰任何 gene 的分数 → 无 `fitness_version` 事件**;schema additive。

**方法**:`research/earlystop_sweep/`,复用 optuna_ga_meta harness。固定 pop=300/ratio=0.05(生产默认,已证平台区),预算抬到 **B=7140**(=300+24×285,补首轮预算盲区),网格 `patience ∈ {3,5,10,20,40} × min_delta ∈ {1e-4,1e-3,1e-2} × rep ∈ {0,1,2}` = 45 trials,`test_mode=false`(真费率 10/5bps)。**读数是 Pareto 面,不是单分**:best score × 实耗 evals。

**判决 = 关闭此线:patience 20 vs 5 的分差在噪声内,~0.83 是 B=7140 真实上限,不改默认。** 证据:
- **池化同格噪声 σ = 0.0033**(2σ = 0.0066,3 重复实测);
- patience=5 mean 0.8278 / max 0.8296,patience=20 mean 0.8302 / max 0.8310 → **Δmean=+0.0025、Δmax=+0.0014,均 ≤ 2σ** ⇒ 不满足"过严"条款;
- **Pareto**:patience=5 best 0.8316 @ ~6428 evals;patience≥10 才跑满 7140 evals,best 仅 0.833~0.834——多花 10–25% 算力只换 +0.001~0.002(落噪声内)。**patience=5 是拐点**;
- **min_delta**:1e-4(0.8301)≈ 1e-3(0.8278),差异 <2σ;**1e-2 明显偏差(0.8215,平均 18.5 代就早收)= 唯一明确坏旋钮**;默认 1e-3 无需动;
- **patience=3 高方差**:reps {0.8217(14代), 0.8240(21代), 0.8354(25代)},σ≈0.007。全场最高 0.8354 出在 patience=3,是**高方差幸运抽样**(其均值反而更低),**不构成"patience=3 更好"的证据**。

---

## 合论:0.83 是真实天花板,不是伪影

这是一个**排除法**结论,不是直接测出来的:

> 搜索没偷懒(W1:早停不急)+ 种群没退化(W2:多样性够)+ 换分辨率不扩容
> (W3c:1d 与 1h 冠军日频收益 ρ=0.90)⇒ 流程/观测这边查不出毛病
> ⇒ 0.83 只能是问题本身给的客观上界。

天花板由三件被钉死的事**共同**决定,少一个都不成立:

| 约束 | 含义 | 想破它要做什么 |
|---|---|---|
| **预算 B=7140** | 总评估次数封顶 | 加算力——但 W1 已证再多评估边际收益落进噪声,基本封死 |
| **数据** | 单 pair(BTCUSDT 1h)的信息量 | 换/加数据源 |
| **13 维容量** | 染色体只有 13 个基因,策略表达力硬上限 | 给染色体加维度 |

**W3c 已替"数据"这一行排掉一个便宜假设**:换更细分辨率(1h)算不算一种扩容?
答案是不算——1d/1h 冠军日频 ρ=0.90,换采样率看的是同一段 edge(`research/w3c_resolution/`)。
所以"数据"约束指的是**真·新数据/新信息**,不是同一数据的不同颗粒度。

→ **下一步只剩 W3(扩容 × 强抗过拟合)**。但 MRA 实验已警告:盲目加维,多出的容量会被 IS 过拟合吃掉(三臂选拔全落噪声区间)。故 **W3a(抗过拟合协议模板)可先行;W3b(降频加维实验)gated on mainnet 摩擦数据**。RL/Bandit 维持不动。

> **这对现役冠军意味着什么(Q1,2026-06-16)**:13 维调参空间已见底,逐维有约
> 5/13 顶在 bound 边上(详见 `LEARN-strategy-directions-survey.md` §6.0)。平台冠军
> IS alpha ≈ +1.7%/yr,离上线绿 +5%/yr 差 ~3 个点——**这缺口是"换工具"问题,不是
> "调参"问题**。扩容要的燃料(未用的 Binance 数据 × 对应策略族)整理为
> `LEARN-strategy-directions-survey.md` §6 数据×策略族矩阵。

---

## 一个易混点:ScoreTotal 不是上线判据(系统是双轴的)

`ScoreTotal`(0.83)**不是给人读的、也不是上线及格线**——它是 GA 的内部搜索目标:

```
ScoreTotal = 0.10·s₆ₘ + 0.20·s₂ᵧ + 0.30·s₅ᵧ + 0.40·s₁₀ᵧ − 0.3·σ(窗间)
其中每个 sᵥ = log(NAV末 / NAV初)   ← 原始对数收益,向上无界,无"满分"
```

它的唯一职责是给引擎一个**单一可比标量**,让 `CompareFitness` 能把几百个 challenger 排成一列做选择。它不直观是**设计使然**,不是缺陷。

"能不能上线"是**另一根坐标轴**,系统里早就是一等公民(`internal/resultpkg/types.go` `OOSResult`),且有绝对刻度 + 红绿灯:

| | 字段 | 给谁 | 性质 |
|---|---|---|---|
| 机器搜索目标 | `ScoreTotal` | GA 选择/排序 | 单可比标量、log-return blend、无满分 |
| 人的上线判据 | `oos_result.oos_alpha_monthly` + `decision_color` | 人 Promote 时看 | 绝对刻度(年化超 DCA alpha)、green/yellow/red、直观 |

DecisionColor 阈值(`verification/oos.go`):绿 = 年化月度 alpha ≥ **+5%/yr** 且周度 ≥ 0;红 = ≤ −3%/yr 或 Fatal;余黄。**判"够不够格上线"看这一侧,不看 0.83**——IS 的 ScoreTotal 没减 DCA(DCA 只在 verification/diagnostics 层介入)。W1/W2 报 0.83 是因为它们调的是**搜索过程本身**,那件事的正确镜头就是这个单一标量。

---

## 后续 / 已知缺口

- **W3c 多分辨率探针已完成(2026-06-16)**:判决=关闭多分辨率线(ρ=0.90≫0.5,Path A 不立项)。新增只读 `cmd/returns-export` + `research/w3c_resolution/`(setup/probe/README)。详见该目录 README 与 `LEARN-strategy-directions-survey.md` §6.4。
- **W3a 可先行**(research/ 零 Go 改动);**W3b** 两个 gate(W3a 协议就绪 + mainnet 摩擦数据)都开才动工。候选池 + **数据×策略族矩阵**见 `docs/learn/LEARN-strategy-directions-survey.md`(§6;日/周线 TSM 首选)。
- **研究 harness 缺口(已核实 2026-06-15)**:`earlystop_summary.csv` 每 trial 只记 `score_total`,未捞超 DCA alpha。核实链路后的实情:
  - **OOS 跑了,但是空的**。`verification.RunOOS` 在 `epoch/service.go:424` **无条件**调用、结果 marshal 进 `full_package_json`——所以"跑没跑"答案是跑了。**但**两个 meta harness(`optuna_ga_meta.py` / `earlystop_sweep.py`)的请求体都**不发 `oos_days`** → `req.OosDays=nil` → plan 不建 OOS 窗 → `RunOOS` 立即 `status=insufficient_data`,`oos_alpha_monthly` / `oos_alpha_weekly` / `decision_color` **全 nil**。(即便发了 config `oos_days:60`,也 < `MinOOSDays=90` → 同样 insufficient_data。)所以**真·OOS 上线判据在现有 meta 数据里取不到**,要它必须 `oos_days≥90` 重跑(且需足够的 OOS 后段历史 + warmup 余量)。
  - **但 IS alpha 现成可捞**。`verification.RunISAlphaBreakdown` 在 `service.go:474` 也**无条件**算,把每个 IS 窗的年化 strat-vs-DCA alpha(`alpha_monthly_ann` / `alpha_weekly_ann`)marshal 进 `full_package_json`。这是 **in-sample(带乐观偏差,不是 OOS 上线判据)**,但它就是那个"超 DCA alpha"的直观数,**无需重跑即可捞**。
  - 落地选择:① 想要 in-sample 直观参照 → 从 `full_package_json` 拉 `alpha_breakdown.windows[].alpha_monthly_ann` 进汇总(便宜,但 caveat = IS 乐观);② 想要真·OOS 上线判据 → meta harness 加 `oos_days≥90` 重跑一轮(贵,且单 pair OOS 后段历史是否够要先验)。
