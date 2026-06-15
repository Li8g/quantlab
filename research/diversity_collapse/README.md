# diversity_collapse — W2 多样性塌缩测量

权威设计源:`docs/experiment-plan-convergence-diversity-capacity.md` §W2。
本目录是该工作流的落地:**只读** meta PG(:5433),纯分析,**零 Go 改动**。
挂靠 `docs/learn/LEARN-ga-rl-bayesian-preliminary-research.md` §12.3-③(多样性
塌缩观察闸)与 §12.4 排序。

## 问题

EarlyStop 提前收工的机制猜想是"种群趋同 → 无进展"。趋同有多快?塌缩速度与
最终分数什么关系?这决定 Niching / fitness-sharing 值不值得做。

## 数据(已就位,无需重跑 GA)

`quantlab_meta`(:5433)的 `evaluation_traces`:optuna_ga_meta 首轮 51 个 task ×
逐代**完整种群**快照(实测每代行数 = pop,full population logged each gen,
非仅新个体)。每行:`task_id / generation / individual_idx / gene_json`(13 维)
`/ score_total / fatal / fingerprint`。(pop, elite_ratio, 最终最优分)从同实例
`optuna_ga_meta` 库的 trial params / value 关联(trial user_attr `task_id`)。

## 度量(每 (task, generation))

- **指纹多样性** `u_g` = unique(fingerprint) / pop —— 量化去重后的**表型**多样性。
- **基因空间散布** `d_g` = 13 维按 §4.1 bounds 归一到 [0,1] 后的**平均成对欧氏
  距离** —— **连续**散布。同时分 5 个 segment(block-crossover 语义单元,看哪个
  segment 先塌)各算一份。
- **塌缩时刻** `T½` = 该度量首次跌破 `0.5 × 第0代值` 的代数。u_g 与 d_g 各算一个。
  若全程不跌破半值 → 右删失(记为 `>gmax`,相关性分析中以 `gmax+1` 哨兵入秩)。
- 与该 task 的**最终最优 ScoreTotal**、**实耗 evals**(= 行数)的相关
  (Spearman ρ,秩相关,免分布假设)。

> ⚠️ u_g 的局限(写在度量定义里,非事后辩解):fingerprint 经量化吸附,基因在连续
> 空间聚拢但量化网格仍可区分时,u_g 会维持高位而 d_g 已塌。两个度量都报,以
> 实际定义出 T½ 的那个为准解读。

## 预注册判决 [INVENTED v1] —— 跑前冻结,事后不改

(逐字镜像 experiment-plan §W2 判决表;mra_ab 实践已证这条纪律值钱)

| 观测 | 行动 |
|---|---|
| `T½` 普遍 < 5 代,**且** `T½` 与最终分正相关(Spearman ρ > 0.4) | 塌缩是真瓶颈 → Niching / fitness-sharing 立项进引擎 backlog |
| 塌缩慢,**或**与分数无关 | 多样性不是瓶颈 → Niching 降级,W1(EarlyStop 扫描)成为唯一杠杆 |

判据用"实际定义出 T½ 的那个度量"。两个度量都右删失(普遍不跌破半值)本身即
"塌缩慢" → 落第二行。

## 用法

```bash
# 需要 meta PG(:5433)在跑;若没起:
#   /usr/lib/postgresql/17/bin/pg_ctl -D /home/l9g/quantlab-meta-pg/data \
#     -l /home/l9g/quantlab-meta-pg/pg.log start
cd research/diversity_collapse
../optuna_toy/.venv/bin/python diversity_collapse.py \
    --config ../optuna_ga_meta/config.metaopt.yaml \
    --out-dir out
```

依赖 = psycopg + PyYAML + numpy(optuna_toy 的 .venv 已满足)。只读,无写库。

## 产出

- `out/per_gen.csv` — 每 (task, gen) 的 u_g / d_g / 5 个 segment d_g。
- `out/per_task.csv` — 每 task 的配置(pop/ratio/gens)+ 最终分 + evals + 各 T½。
- 控制台:T½ 分布、Spearman ρ(T½, 最终分)、segment 塌缩先后、对照判决表的结论。

## 结果(2026-06-15,51 tasks / 1145 task-gen / pop 16–244 / gens 12–43)

**判决 = 判决表第二行:多样性塌缩不是当前瓶颈 → Niching / fitness-sharing 降级,
W1(EarlyStop 扫描)成为唯一杠杆。** 预注册阈值未动。

证据:

1. **指纹多样性 `u_g` 全程不塌**:51/51 task 的 `u_g` 从未跌破半值(每代 pop 个
   基因里量化后仍有 ≈99% 唯一指纹)。⇒ 计划里"T½ on u_g"的字面定义在本数据上
   处处未定义;这本身就落"塌缩慢"。

2. **基因空间 `d_g` 渐进收敛,非速塌**:48/51 task 的归一化平均成对欧氏距离会
   跌破半值,但**中位 T½ = 8 代**,仅 **10%** 的 task 早于第 5 代。预注册的
   "T½ 普遍 < 5 代"**不满足**(AND 的速度支落空,无论相关性如何 → 第二行)。

3. **相关性满足但被 pop 混淆**:`ρ(T_half_d, 最终分) = +0.427`(名义过 0.4),
   但 `ρ(pop, T_half_d) = +0.865`、`ρ(pop, 最终分) = +0.545` —— **T½_d 几乎是
   pop 的代理**(大种群既塌得慢又分数高,pop 是共因)。该正相关**不能**读成
   "保持多样性→高分"的因果,只是复述首轮已知的"pop≥64 平台、pop<32 差"
   (小 pop<32 均值 0.802 vs pop≥64 均值 0.824)。

4. **塌缩先后(segment T½ 中位)**:`macro_release` 5 = `micro_dynamics` 5 <
   `state_thresholds` 6 = `signal_weights` 6 < `feature_periods` 7(且 21/51
   从不跌破半值)。⇒ GA 早早钉死宏观/动态旋钮,却在**最关键的 EMA/MAV 周期段
   (IsCritical + short<long 硬约束 + 宽整数域)持续保持多样性**——多样性恰恰
   保留在最该探索的地方,进一步佐证"塌缩没有扼杀搜索"。

**对下一步的影响**:Niching/fitness-sharing 不进引擎 backlog(降级,非弃案——
若 W1 发现 EarlyStop 在塌缩前就收工,可回看本结论)。直接做 **W1:EarlyStop
patience/min_delta 扫描**(需 2 个 additive 请求字段,无 fitness_version 事件)。
数字权威 = 本节 + `out/*.csv`;判决表(上)冻结不改。

**通俗版解读**(度量为何用两把尺子 / pop 共因陷阱 / 比喻):
`docs/learn/LEARN-diversity-collapse.md`。
