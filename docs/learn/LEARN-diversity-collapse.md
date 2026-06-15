# LEARN — 种群多样性塌缩:GA 是不是太早"近亲繁殖"了?(通俗版)

> 类型:教学解释(非规范规格)。
> 权威源分工:度量与脚本 = `research/diversity_collapse/diversity_collapse.py` docstring;
> 实验数字与判决 = `research/diversity_collapse/README.md` §结果 + `out/*.csv`;
> 在整条研究线中的位置与下一步 = `docs/experiment-plan-convergence-diversity-capacity.md` §W2。
> 本文只负责讲懂。来源:2026-06-15 W2 实验落地后的解释整理。

---

## 1. 问题:GA 会不会"太快变得千人一面"?

遗传算法(GA)靠一群"个体"(每个个体 = 一组策略参数,在本项目里是 13 维
基因 `domain.Gene`)互相交叉、变异,一代代逼近好解。它有个经典毛病叫**早熟
收敛(premature convergence)**:种群太快趋同,大家长得几乎一样,交叉两个
近亲生不出新东西,搜索就原地打转了。

这正是我们怀疑 GA 提前收工(EarlyStop)的机制:`EarlyStopPatience=5` 代没进展
就停——但"没进展"到底是因为**真的找到头了**,还是因为**种群塌缩成近亲、失去了
继续进步的原料**?

> **比喻**:一屋子人投票选方案。如果第 3 轮大家就都改投同一个,后面再投 20 轮
> 也只是重复——不是方案最优,是人群失去了分歧。"多样性塌缩"量的就是"分歧
> 多快消失"。

如果塌缩又快又伤分数 → 该上 **Niching / fitness-sharing**(主动维持多样性的机制)。
如果塌缩慢、或塌了也不伤分数 → 多样性不是瓶颈,别浪费工程量。**W2 就是来
量这件事的**,而且**零 Go 改动**:首轮 meta 实验的逐代种群快照早躺在
`quantlab_meta`(:5433)的 `evaluation_traces` 表里(51 个 GA 跑 × 每代完整种群)。

---

## 2. 怎么量"分歧":两把不同的尺子

"多样性"有两种含义,我们都量,因为它们会给出**不同**的答案——这本身是个发现。

### 2.1 表型多样性 `u_g`:还有多少个"不同的个体"

最直接的问法:第 `g` 代的 `pop` 个个体里,有多少个是**真不一样**的?

GA 里判"同不同"用的是**指纹(fingerprint)**:基因先吸附到量化网格(避免
0.5000001 和 0.5 被当成两个解),再哈希。同一格 → 同指纹 → 算重复。于是:

$$ u_g = \frac{\#\,\text{unique}(\text{fingerprint})}{\text{pop}} $$

`u_g = 1` 表示全员互不相同,`u_g → 0` 表示挤成几个克隆。代码里就一行:

```python
fps = {m["fingerprint"] for m in members}   # diversity_collapse.py
u_g = len(fps) / pop
```

### 2.2 基因空间散布 `d_g`:大家在参数空间里"挤"得多紧

`u_g` 有个盲区:两个基因可以**离得很近但量化后仍落在不同格**,指纹不同、`u_g`
照样高,可它们其实快重合了。所以再来一把连续尺子——**平均成对欧氏距离**。

但 13 个维度量纲天差地别:`A1 ∈ [-1, 1]`,而 `MacroInjectUSD ∈ [10, 1000]`。
直接算距离会被大量纲维度吞掉小维度。所以**先按每维的边界归一到 [0,1]**
(边界镜像自 `internal/strategies/sigmoid_v1/chromosome.go` 的 `bounds` 表,§4.1):

$$ \tilde{x}_{i,k} = \frac{x_{i,k} - \text{lo}_k}{\text{hi}_k - \text{lo}_k} $$

然后对这一代 `pop` 个归一化基因,取所有**两两**之间欧氏距离的平均:

$$ d_g = \frac{2}{\text{pop}\,(\text{pop}-1)} \sum_{i<j} \lVert \tilde{x}_i - \tilde{x}_j \rVert_2 $$

`d_g` 大 = 大家散布在参数空间各处;`d_g` 变小 = 种群往一个点收拢。代码用 Gram
技巧一次算完整个距离矩阵(`pop ≤ 256`,很便宜):

```python
# mean_pairwise_euclidean(x): ‖xi−xj‖ 的上三角均值
sq = np.sum(x * x, axis=1)
d2 = sq[:, None] + sq[None, :] - 2.0 * (x @ x.T)   # 成对平方距离
return float(np.sqrt(np.maximum(d2, 0.0))[np.triu_indices(n, 1)].mean())
```

### 2.3 分 segment 看:哪一块先塌

13 维不是平等的。`chromosome.go` 的 §4.2 把它们分成 5 个 **segment**(交叉时
整段拼接的语义单元):

| segment | 维 | 含义 | critical? |
|---|---|---|---|
| `signal_weights` | A1,A2,A3 | 信号合成权重 | ✓ |
| `micro_dynamics` | β,γ | sigmoid 陡度与库存偏置 | ✓ |
| `feature_periods` | EMA短/长, MAV短/长 | 均线周期(整数, short<long 硬约束) | ✓ |
| `state_thresholds` | quiet阈值, 现金保留% | | |
| `macro_release` | 月注入额, 释放回撤阈值 | | |

对每个 segment 单独算 `d_g`(只取那几维),就能看出**哪一块先变得千人一面**——
这比一个笼统的全局散布信息量大得多。

### 2.4 "塌缩时刻" `T½`:多少代散没了一半

把"快不快"压成一个数:**该度量首次跌到第 0 代一半**的代数。

$$ T_{\frac12} = \min\{\, g : m_g < \tfrac12\, m_0 \,\} $$

(`m` = `u_g` 或 `d_g`。)`T½` 小 = 速塌;若全程都没跌破半值,就是**右删失**
(censored,记为 `>gmax`)——这种情况本身就说明"塌得慢"。

---

## 3. 结果:塌,但是慢;而且塌得最对的地方

跑完 51 个 GA(pop 16–244,代数 12–43):

**① 指纹多样性 `u_g` 从不塌**——51/51 个跑,`u_g` 全程没跌破过半值。每代
`pop` 个基因里量化后仍有 ≈99% 是唯一指纹。

> 这不是说 GA 没收敛,而是**量化网格太细**:基因在连续空间已经往一起挤,但还
> 没挤进同一个格子。所以光看 `u_g`(计划里 `T½` 的字面定义)会**误判成"完全
> 没收敛"**。这正是 §2.2 那把连续尺子存在的理由。

**② 基因散布 `d_g` 是温水收敛,不是速塌**——48/51 会跌破半值,但**中位
`T½ = 8` 代,只有 10% 的跑在第 5 代前就减半**。

**③ 哪一块先塌(各 segment 的 `T½` 中位)**:

```
macro_release    5  ┐ 最先钉死(非 critical 旋钮)
micro_dynamics   5  ┘
state_thresholds 6
signal_weights   6
feature_periods  7  ← 且 21/51 个跑【从不】跌破半值,塌得最慢
```

**GA 早早锁定了宏观/状态那些"调一下就定"的旋钮,却在最关键、约束最硬的
EMA/MAV 周期段(`feature_periods`)持续保持分歧。** 也就是说,多样性恰恰
保留在最该继续探索的地方——塌缩没有扼杀搜索。

---

## 4. 一个必须戳破的陷阱:相关 ≠ 因果(pop 是共因)

预注册判据里还有一条:`T½` 与最终分数正相关(Spearman `ρ > 0.4`)吗?
表面上**过线了**:

$$ \rho(T_{\frac12,d},\ \text{最终分}) = +0.427 $$

诱人的解读是"塌得越慢、分越高 → 维持多样性有用"。**但这是个陷阱。** 再看一眼:

$$ \rho(\text{pop},\ T_{\frac12,d}) = +0.865, \qquad \rho(\text{pop},\ \text{最终分}) = +0.545 $$

`T½_d` 几乎就是 **pop 的代理**——大种群里基因多,平均距离天然缩得慢;而大种群
本来分数就高(首轮已知:pop≥64 进平台、pop<32 拉胯,实测均值 0.824 vs 0.802)。

> **比喻**:发现"鞋码大的人收入高",真因是"成年人鞋码大也挣得多",不是"穿大鞋
> 能加薪"。**pop 就是这里的"成年"**:它同时撑高了 `T½` 和分数,两者的相关是
> 共因伪相关,不是"保多样性 → 高分"的因果链。

所以这条 `+0.427` 不能当立项理由。

---

## 5. 判决:Niching 降级,下一步是收工规则(W1)

判决表是**跑前冻结**的(预注册纪律,MRA 线已证它值钱——事后挪阈值就是自欺):

| 观测 | 行动 |
|---|---|
| `T½` 普遍 < 5 代 **且** 与最终分正相关 ρ>0.4 | Niching/fitness-sharing 立项 |
| 塌缩慢 **或** 与分数无关 | Niching 降级,W1 成为唯一杠杆 |

对照结果:速度支(`T½` 普遍 < 5 代)**明确不满足**(中位 8 代、仅 10% 早于第
5 代,关键段甚至从不减半);相关支虽名义过线但被 pop 共因解释掉。AND 不成立,
第二行的"塌缩慢"触发。

**→ Niching / fitness-sharing 降级(不进引擎 backlog,但非弃案);多样性塌缩
不是当前瓶颈。真正的杠杆回到"收工规则"本身:`EarlyStop` 是不是收得太早了?
这就是 W1。**

> 留的回头路:若 W1 发现 EarlyStop 在种群还没塌缩时(< 中位 8 代)就判"无进展"
> 收工,那"早熟收敛"的嫌疑要重新拿回来看——届时回读本结论。

W1 需要本系列**第一个 Go 改动**(小且 additive):把 `early_stop_patience` /
`early_stop_min_delta` 加进 `CreateEvolutionTaskRequest`(可选指针,omitempty,
nil→默认),透传进 `EngineConfig`。**不碰评分语义,无 `fitness_version` 事件**,
schema 向后兼容。然后复用 optuna_ga_meta harness 扫这两个旋钮的网格,看多给
耐心能不能突破 0.83 的分数平台,还是平台就是该预算下的真实上限。

---

## 6. 复跑

```bash
# meta PG(:5433)上次干净关闭后需手动起:
/usr/lib/postgresql/17/bin/pg_ctl -D /home/l9g/quantlab-meta-pg/data \
    -l /home/l9g/quantlab-meta-pg/pg.log start

cd research/diversity_collapse
../optuna_toy/.venv/bin/python diversity_collapse.py \
    --config ../optuna_ga_meta/config.metaopt.yaml --out-dir out
```

只读,不写任何库。产出 `out/per_gen.csv`(每代每度量)+ `out/per_task.csv`
(每个 GA 的配置/最终分/各 `T½`)+ 控制台对照判决表的结论。
