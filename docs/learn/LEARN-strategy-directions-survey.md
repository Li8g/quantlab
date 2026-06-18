# LEARN — 策略方向调研:未来可进 QuantLab 小额实盘的候选线(2026-06)

> 类型:研究评估 + 跟进文档(非规范规格)。
> 来源:2026-06-12 公开文献/社区/开源生态检索,回答"还有哪些不同的策略
> 方向可引入 QuantLab 做实盘小额交易实验"。
> 关系:本文是 `docs/experiment-plan-convergence-diversity-capacity.md`
> **W3b 的候选池**;任何一条立项都必须先过 W3a 预注册判决协议
> (PBO < 25% 资格线 + 净摩擦 alpha)。
> 状态:调研完成;未立项任何一条。

## 0. 筛选标准(四个筛子)

1. **能塞进 `EvolvableStrategy`/GA 基因框架**:信号可参数化、回测确定性;
2. **摩擦面前活得下来**:MRA 实验已证 1h 弱信号被 15bps 单边摩擦吃光
   (mra_ab README §10/§12);
3. **基建现状**:Agent 只有 Binance **现货**客户端,引擎单 pair,
   回测 close-only bar 级;
4. **必须过 W3a 抗过拟合协议**(预注册判决表,跑前冻结)。

## 1. 推荐方向(按优先级)

### 1.1 低频时序动量 + 波动率目标(TSM,日/周线)— 最优先

**证据**:BTC 收益存在 1~8 周持续性、之后部分反转(欠反应→延迟过度反应,
[Springer TSM for Cryptocurrencies](https://link.springer.com/chapter/10.1007/978-981-99-6441-3_17));
日频短回看动量**扣 0.1% 成本后仍显著**,而高频技术规则 OOS Sharpe
0.66→0.06、扣费即死([Momentum & trend following for currencies and
bitcoin](https://assets.super.so/e46b77e7-ee08-445e-b43f-4ffd88ae0a0e/files/9c27aa78-9b14-4419-a53d-bc56fa9d43b2.pdf))
——与 MRA "降频不增密" 教训互为印证。叠加 vol targeting(仓位 ∝ 1/σ̂,
target ~20% 年化)是机构标准件([Grayscale](https://research.grayscale.com/reports/the-trend-is-your-friend-managing-bitcoins-volatility-with-momentum-signals))。

**适配**:零新基建(klines 已有;日线 = 新 strategy 新 interval,
"基因不跨粒度"铁律自然满足);基因维天然(lookback / 入场阈值 /
vol target / 止损)。**= W3b 首选候选的具体化。**

### 1.2 资金费率 carry(现货多 + 永续空,delta 中性)— 新收益源,带冷水

**机制**:永续每 8h 结算 funding,牛市常态 0.01%~0.05%/8h ≈ 10~30% APR,
$5k 起步可行([guide](https://coincryptorank.com/blog/funding-rate-arbitrage))。
收益源与方向性策略**正交**,组合层面真分散。
**冷水**:2025 年综述实测 crypto carry Sharpe 2020-2025=6.45 →
2024 起 4.06 → **2025 转负**([arXiv 2510.14435](https://arxiv.org/pdf/2510.14435))
——拥挤交易在消失。

**适配**:中等代价——Agent 需加永续客户端(保证金/强平 = 新危险面),
需采 funding rate 历史;基因维少(阈值/仓位上限),GA 用武之地有限。
定位:第二实例的稳健腿,非研究主线。

### 1.3 BTC-ETH 配对交易(协整统计套利)— 中期,顺手逼出多资产

**证据**:BTC-ETH 协整对文献 Sharpe 至 2.45,严格 OOS(2022-2024)
1.4~1.5,动态选对后掉至 0.8~1.0([IJSRA](https://ijsra.net/sites/default/files/fulltext_pdf/IJSRA-2026-0283.pdf)、
[Erasmus thesis](https://thesis.eur.nl/pub/67552/Thesis-Pairs-trading-.pdf))
——论文漂亮、落地折半的典型。

**适配**:信号结构完美契合 GA(z-score 入/出阈值、对冲比窗口、半衰期);
**但引擎单 pair**——schema Appendix B 的 deferred `pair` 类型会被这条线
逼出来。双腿低换手,摩擦画像好于 1h 单边。

### 1.4 链上数据作 regime 维度 — 当特征,不当策略

**证据**:MVRV Z-Score 历史定位周期顶至两周内;SOPR>1/<1 度量获利/亏损
抛售;交易所大额净流入偏空([Gate Learn 综述](https://www.gate.com/learn/articles/overview-of-popular-btc-on-chain-indicators/5888)、
[checkonchain 免费图表](https://charts.checkonchain.com/));机构用法 =
多信号合成做 macro 仓位,非独立策略([Neutralis](https://neutralis.finance/zh/insights/on-chain-metrics-hedge-funds))。

**适配**:落点 = 给现有策略加 1~2 个 regime 基因维(模式同 `market_state`
quiet/active)——**W3a 协议的标准客户**。代价:新数据依赖(免费层粒度粗,
长历史回测要花钱或自建);周期级信号样本天然少 → DSR/PBO 会很严格
(这是 feature 不是 bug)。

### 1.5 日内季节性(时区效应)— 便宜的试刀案例

**证据**:"周一亚洲开盘效应" + 21:00-23:00 UTC 收益集中;vol-targeted
日内趋势基准 2018-2025 **毛** Sharpe ~1.6([Concretum](https://concretumgroup.com/seasonality-in-bitcoin-intraday-trend-trading/)、
[QuantPedia](https://quantpedia.com/the-seasonality-of-bitcoin/))。

**适配**:现有 1h klines 当天可离线验证,基因 = 时段 mask;但全是
gross-of-fees 口径,日历效应 = 过拟合重灾区——**只配作 W3a 协议的
第二个试刀案例**,不单独立项。

## 2. 不推荐(近期):做市(Avellaneda-Stoikov)与 Grid

### 2.1 A-S 模型在解什么

做市 = 同时挂双边赚价差,两个天敌:**库存风险**(被动接货后行情反向)
与**逆向选择**(知情流恰在最坏时刻打你的单——成交本身携带坏消息)。
[Avellaneda & Stoikov 2008](https://arxiv.org/pdf/1105.3115) 给出闭式解:

- **保留价**(报价中心被库存推歪,用报价位置代替止损):
  `r = s − q·γ·σ²·(T−t)`(q=库存,γ=风险厌恶)——多头压仓 ⇒ 整套报价
  下移,库存自动均值回归;
- **最优总价差**:`δ_a+δ_b = γσ²(T−t) + (2/γ)·ln(1+γ/κ)`,
  κ 来自成交强度 `λ(δ)=A·e^(−κδ)`——波动大/更怕风险 ⇒ 价差拉宽。

两个旋钮(γ, κ)的闭式解使它成为开源标准件
([Hummingbot 官方实现](https://hummingbot.org/blog/guide-to-the-avellaneda--stoikov-strategy/))。

### 2.2 三道墙(为什么 QuantLab 近期不立项)

1. **回测诚实性(最硬)**:被动挂单的成交取决于订单簿队列位置;QuantLab
   引擎是 close-only bar 级(`simulator.go` 收盘价±slippage 成交),
   从 OHLCV **物理上推不出**"我的限价单成交了吗"。四窗 crucible /
   `bars_hash` / replay 闸门全部站在 bar 级确定性回测上——做市策略会让
   整套审计体系失效。
2. **散户经济学**:利润 = 价差捕获 − 逆向选择 − 手续费。BTCUSDT 现货
   盘口 ~1bp,散户 maker 费 ~10bp 无返佣 ⇒ **费用 ≈ 毛利 ×10**,结构性
   亏损。专业 MM 靠 VIP 返佣/延迟/队列头部活着,小资金一项没有。
   (Hummingbot 社区年成交 $34B 是**量**不是利润,大头在有返佣激励的
   场所与 DEX 做市挖矿。)
3. **运维形态**:秒级订单簿 WS + 持续撤改单 vs Agent 的 1m bar tick
   循环——改造量 ≈ 再写一个系统。

**重启条件**(所以是"近期不推荐"非"永不"):maker 返佣层级 + 逐笔/订单簿
数据采集 + 事件驱动回测引擎——那是新产品线,不是现框架里的新策略。

### 2.3 Grid 的位置

网格 = **不动库存、不看波动率的退化做市**(A-S 取 γ→0、忽略 σ 的特例,
固定间距挂单)——趋势市被库存碾过的死法一模一样,只是更朴素。社区流行
([DCA vs Grid](https://wundertrading.com/journal/en/learn/article/dca-bot-vs-grid-bot))
但信息量低;QuantLab 已有 DCA 基线,这类策略当**对照臂**有价值。

## 3. 排序总表

| 序 | 方向 | 新基建 | GA 契合 | 主要风险 | gate |
|---|---|---|---|---|---|
| 1 | 日/周线 TSM + vol targeting | 无 | 高 | 动量拥挤、单一收益源 | W3a |
| 2 | funding carry(delta 中性) | 永续客户端+funding 数据 | 低 | 2025 carry 压缩、强平 | W3a + 基建 |
| 3 | BTC-ETH 配对 | 多 pair 支持(Appendix B deferred) | 高 | 动态选对衰减 | W3a + 基建 |
| 4 | 链上 regime 维 | 链上数据源 | 中(加维) | 数据费用、样本少 | **W3a 严格适用** |
| 5 | 日内季节性 mask | 无 | 高 | 日历效应=过拟合重灾区 | W3a(试刀) |
| — | 做市 A-S / Grid | 事件驱动回测+订单簿 | 不适配 | 回测不诚实、费率结构 | 不立项 |

## 4. 补充观点:把候选池收敛成研究纪律(2026-06-13)

本文的主排序仍成立,但下一步不应理解为"马上多开几条策略线"。更稳妥的
路线是先把 W3a 变成可重复的研究闸门,再用一两个便宜候选校准这道闸。
在当前约束下,近期最有价值的不是增加策略品种,而是建立**低频、少维、
净摩擦、可复验**的研究纪律。

### 4.1 TSM 先做固定规则基准,再开放 GA 搜索

日/周线 TSM + vol targeting 仍是首选,但第一步不该马上开放很多基因维。
先做一个极简固定规则:1~2 个 lookback、固定 vol target、固定 rebalance
频率,和 DCA / buy-and-hold / 当前 champion 做净摩擦对比。固定规则都没有
净 alpha,GA 搜索只会放大过拟合;固定规则有边际,再让 GA 优化少量参数。

### 4.2 日内季节性用来校准 W3a,不是单独立项

日内季节性 gross-of-fees 口径漂亮,但正因为它是日历效应和过拟合重灾区,
更适合当 W3a 的"反例靶"。如果时段 mask 很容易过 PBO < 25% + slope > 0,
说明 W3a 太松;如果它被挡住,闸门可信度上升。它的价值首先是校准研究纪律,
不是成为实盘候选。

### 4.3 补一条低频突破/通道趋势线

建议把 Donchian / ATR breakout / 波动率通道趋势跟随作为 TSM 的兄弟方向,
而不是新大线。它仍只吃 kline,仍然低频,仍可 GA 参数化,但信号形态和纯
return momentum 不完全一样。研究问题是:QuantLab 能活下来的到底是"收益
延续",还是"波动扩张后的趋势跟随"。

### 4.4 把风险 overlay 单独列为研究方向

vol spike 降仓、趋势破坏退出、最大回撤后冷却、波动率目标动态收缩,都不是
独立 alpha,但对小额实盘更重要。评价指标也应从单一 Sharpe 扩展到 Calmar、
max drawdown、tail loss、实盘存活率。这个方向和现有安全工程贴合,且不需要
永续、多资产或链上数据。

### 4.5 需要新交易面或数据面的方向先降级

- **funding carry**:收益源正交,但需要永续客户端、保证金/强平处理和 funding
  rate 历史;GA 契合度低。除非现货主线已经跑出稳定观察数据,否则不该抢工程
  注意力。
- **BTC-ETH 配对**:先只做固定 BTC/ETH、固定或慢更新 hedge ratio、低频
  z-score 的离线验证,不要先做动态选对。只有固定对证明足够稳,才值得引入
  多资产账本和双腿执行。
- **链上 regime**:只能做少数、慢变量、预注册阈值。不要把 MVRV/SOPR/
  交易所流入堆成特征海;每次只加一个 regime 维度,先验证它是否改善 TSM 的
  风险暴露,而不是追求独立 alpha。

### 4.6 建议执行顺序

| 顺序 | 事项 | 目的 | 进入下一步的条件 |
|---|---|---|---|
| 1 | W3a 模板产品化 + mainnet 执行偏差样本 | 建研究闸门,校准摩擦假设 | 协议可复用,mainnet 样本可读 |
| 2 | 固定规则日/周线 TSM + vol target | 建低频正经候选 baseline | 净摩擦 alpha 为正且折间不过拟合 |
| 3 | 日内季节性 mask | 校准/反证 W3a | 被合理拦住或暴露闸门过松 |
| 4 | 低频 breakout / ATR channel | 检验趋势形态是否独立于 TSM | 过 W3a 且不是 TSM 的同义重复 |
| 5 | 风险 overlay | 改善实盘存活率和尾部风险 | 降低 drawdown/tail loss,不吃掉 alpha |
| 6 | 链上 regime 小维度增量 | 给低频策略加慢变量 | 单变量增量过 W3a |
| 7 | BTC-ETH 配对 / funding carry | 中期架构决策 | 现货主线稳定后再评估基建投入 |

## 5. W3a 模板科普:先证明"不是挑噪声"

W3a 不是一个新策略,而是一张**跑实验前必须填好的判卷表**。它要回答的
问题很朴素:这条新方向看起来赚钱,到底是因为它真的有信号,还是因为我们在
很多参数里挑中了历史噪声?

一句话版本:

> 先冻结规则,再让候选在很多种"换卷子"方式下考试;如果冠军一换卷子就掉队,
> 或者 IS 越好 OOS 越差,就不允许进入 W3b。

这里的术语:

- **IS**(in-sample):优化器看过的训练段,相当于"模拟考"。
- **OOS**(out-of-sample):优化器没看过的检验段,相当于"正式考"。
- **PBO**(Probability of Backtest Overfitting):回测过拟合概率,衡量"按 IS
  挑冠军"这件事有多大概率是在挑运气。
- **DSR**(Deflated Sharpe Ratio):折减夏普,把"试了很多次总会撞上高分"这件事
  扣掉一部分。
- **purge / embargo**:切训练集和检验集时,把边界附近一段样本删掉或隔离,避免
  相邻时间段互相泄漏信息。

### 5.1 W3a 的输入和输出

输入不是"一个好看的回测结果",而是一整批候选:

```text
候选 i = 1..N
每个候选都有同口径收益序列 r_i(t)
时间被切成 S 个块,例如 S=16
```

输出也不是"Sharpe 最大的是谁",而是一张预注册判决:

| 闸门 | 要回答的问题 | 当前资格线 |
|---|---|---|
| PBO | IS 冠军换卷后还能守住名次吗 | `PBO < 25%` |
| degradation slope | IS 排名和 OOS 排名是否同向 | `slope > 0` |
| net friction alpha | 扣费、滑点、基准后是否还有收益 | `alpha_net > 0` |
| DSR / trial count | 高分是否只是试太多次撞出来的 | 全部 trial 计入 |
| 对照臂 | 收益来自新表示,还是只是容量变大 | A/B/C 同构 |

只有过线才有资格进入 W3b。资格不是立项,只是说明"值得正式比试"。

### 5.2 PBO:反复换卷子看冠军会不会摔

CSCV(组合对称交叉验证)的做法是把 S 个时间块反复拆成 IS/OOS。若 `S=16`,
每次取 8 块当 IS、8 块当 OOS,共有:

```text
K = C(16, 8) = 12870
```

第 `k` 种拆法里,先按 IS 选冠军:

```text
i*_k = argmax_i IS_score(i, k)
```

再看这个冠军在 OOS 里的名次。如果 OOS 名次掉到候选后半区,记一次失败:

```text
PBO = (1 / K) * sum_k 1[rank_OOS(i*_k) > N / 2]
```

注释:

- `rank_OOS` 越小越好;`> N/2` 表示冠军掉到后半区。
- `1[条件]` 是指示函数:条件成立记 1,否则记 0。
- `PBO ≈ 50%` 接近抛硬币,说明冠军大概率只是历史噪声里的幸运儿。
- `PBO < 25%` 表示至少约 3/4 的换卷路径下,冠军还能守住 OOS 中位以上。

### 5.3 degradation slope:看整套选拔机制是不是反向

PBO 盯的是"被挑中的冠军"。degradation slope 盯的是"所有候选的整体关系"。
把每个候选的 IS 分数和 OOS 分数放进一条回归线:

```text
OOS_i = a + beta * IS_i + eps_i
```

这里:

- `beta` 就是 degradation slope。
- `beta > 0`:IS 好的候选,OOS 大体也更好,选拔有方向感。
- `beta = 0`:IS 分数对 OOS 没信息,排行榜基本没用。
- `beta < 0`:IS 越好,OOS 越差,优化器正在奖励过拟合。

所以 W3a 要求 `slope > 0`。这不是高要求,只是最低方向性要求。

### 5.4 净摩擦 alpha:不要让毛收益骗自己

实盘小资金最容易被手续费和滑点吃掉。W3a 的收益必须用净口径:

```text
alpha_net = return_strategy - return_baseline - fee - slippage
```

其中:

- `return_baseline` 至少应包含 DCA / buy-and-hold 等同口径基准。
- `fee` 是 taker/maker 手续费。
- `slippage` 是回测填充假设和实盘执行偏差的成本。

如果 `alpha_net <= 0`,即使毛 Sharpe 漂亮,也不进入 W3b。MRA 的教训正是:
小时级弱信号在净摩擦下会被吃光。

### 5.5 A/B/C 对照臂:分清"新东西有用"还是"容量变大"

W3a 不只比较 A vs B。它需要一个 C-arm 来拆分原因:

```text
A = 旧表示 + 旧容量
B = 新表示 + 新容量
C = 旧表示 + 新容量

表示收益   ~= B - C
容量收益   ~= C - A
总表面收益 ~= B - A
```

如果只看 `B - A`,很容易把"参数更多导致更会背历史"误判成"新特征有效"。
C-arm 的作用就是把容量膨胀和真实表示改进分开。

### 5.6 跑前冻结:模板真正保护的是纪律

W3a 最重要的不是某个公式,而是**跑前冻结**:

1. 冻结候选集合、参数范围、fold 切法、purge/embargo、费用和滑点假设。
2. 冻结判决表:哪些指标过线才算"有资格"。
3. 跑完后只填结果,不因为结果难看而改阈值。

一份最小 W3a 模板应长这样:

| 字段 | 需要写清楚 |
|---|---|
| 假设 | 这条方向为什么应该有信号 |
| 候选 | 参数范围、固定规则 baseline、GA 搜索空间 |
| 数据 | pair、interval、时间范围、缺口处理 |
| 切分 | anchored fold、CSCV 块数、purge/embargo |
| 摩擦 | fee、slippage、实盘偏差校准来源 |
| 对照 | A/B/C 臂如何同构 |
| 判决 | PBO、slope、DSR、净 alpha、风险指标 |
| 失败处理 | 不过线时是否归档、是否允许复议 |

这张表的价值在于让研究者少问"这次能不能破例",多问"这次是否真的过闸"。
对 QuantLab 当前阶段,这比再多开几个策略方向更重要。

## 6. 数据 × 策略族矩阵 + W3c 收尾(2026-06-16)

本节是 §1–§4 主排序的**数据视角补充**:把"做哪个策略族"和"需要喂什么数据"
对上,顺带收尾多分辨率探针。

### 6.0 为什么现在谈数据 —— 调参空间已见底

W1+W2+W3c 三个实验联合证明:现役 `sigmoid_v1` 的 **13 维参数空间已被搜尽**。
量化:ScoreTotal 平台 ≈ 0.83,W1 把搜索耐心 5→20 只动 +0.0025(≤2σ 噪声),
多个独立 seed 收敛到同一得分(W2:基因散布各异但分数收敛)。一条平台冠军
逐维对照 bounds,约 5/13 维**顶在盒子边上**(A1≈−1、MAVShort=50=max、
MicroReservePct=0.05=min、EMAShort=92、MacroInject=862)——最优点想出盒子但被
box 拦住。

> **含义:平台冠军的 IS alpha ≈ +1.7%/yr,离上线绿灯 +5%/yr 差 ~3 个点;
> 这缺口不可能靠重调这 13 维填上(已证),只能扩容。而扩容要燃料 = 新数据。**
> 唯一一条没测过的便宜调参杠杆 = 放宽几个顶边界的 bound 再跑(MAVShort>50 等),
> 但部分边界是语义边界(MicroReservePct<0 无意义),且 W 系列指向数据/容量约束,
> **大概率只挤出零点几个点,值得半天否掉、别指望翻盘**。

### 6.1 Binance 数据盘点(按"离我们多近"分档,越前越便宜)

| 档 | 数据 | 当前状态 | 恢复成本 | 出处 |
|---|---|---|---|---|
| **0** | High / Low / Volume / quote_volume / num_trades | **已入库,但策略无视**(`sigmoid_v1` 只吃 Close+少量 Open) | 无(已在 `klines` 表) | `internal/strategies/sigmoid_v1/*` |
| **1** | taker_buy_base / taker_buy_quote(主动买盘占比 = order-flow imbalance) | **导入时解析了却被丢弃**(`store.KLine` 无此列) | 加 2 列 + 持久化(parse 现成) | `internal/data/binance_archive.go:277-280` |
| **2** | 永续:funding rate / open interest / 多空比 / liquidations / basis;盘口 L2 depth;aggTrades tick;期权 DVOL | **完全没抓**(datafeeder 只抓 spot kline) | 新客户端 + 新表(中~高) | — |
| **3** | 其他交易对的 kline(横截面) | **没抓,但现成 datafeeder 管线能抓** | 多 pair ingest(Appendix B `pair` 类型 deferred) | `cmd/datafeeder` |

### 6.2 数据 × 策略族矩阵

| 策略族(survey §) | 吃什么数据 | 档 | 已有? | ingest 成本 | 边界影响 | 优先级 / gate |
|---|---|---|---|---|---|---|
| 日/周线 TSM + vol target(§1.1) | Close(+High/Low/Vol 可选) | 0 | ✅全 | 无 | **新策略族**(独立 fitness_version,不碰 sigmoid) | **首选**,W3a |
| 低频 breakout / ATR channel(§4.3) | High/Low/Close | 0 | ✅全(High/Low 已存未用) | 无 | 新策略族 | TSM 兄弟,W3a |
| 风险 overlay(§4.4) | Close/High/Low/Vol | 0 | ✅全 | 无 | overlay 层(非独立 alpha) | 实盘存活,贴现有安全工程 |
| **order-flow 探针**(新) | taker_buy_base/quote | 1 | ⚠️解析了丢了 | 加 2 列(便宜) | 新特征 → 新策略族或新维 | **最便宜的新数据探针** |
| 日内季节性 mask(§1.5) | kline 时间戳 | 0 | ✅全 | 无 | mask | W3a 试刀 / 反例靶 |
| funding carry(§1.2) | funding rate(+mark/basis) | 2 | ❌没抓 | 永续客户端+funding 史(中) | 新交易面 + 新策略族 | 现货主线稳后 |
| 横截面 TSM(§1.1 升级) | 多 pair kline | 3 | ❌(管线可抓) | 多 pair ingest | 新策略族 | 与配对共享基建 |
| BTC-ETH 配对(§1.3) | 多 pair kline | 3 | ❌(管线可抓) | 多 pair + 双腿执行 | 新策略族 + 多资产账本 | 基建 gate |
| 链上 regime(§1.4) | MVRV/SOPR/流入(**非 Binance**) | 档外 | ❌无源 | 外部数据源 + 费用 | regime 维(加 TSM) | 严格 W3a,单变量增量 |
| ~~多分辨率 ensemble~~(W3c) | 1d/1h kline | 0 | ✅全 | 无 | — | **已关:ρ=0.90,非扩容** |

读法:**档 0/1 是几乎免费的存量数据**(适合扩容前的便宜探针),**档 2/3 才是新策略族
真正缺的燃料**——而 §1 主排序里靠后的方向(carry / 配对 / 横截面)之所以靠后,
正是因为它们卡在档 2/3 的基建上。survey 主排序与本矩阵一致,不改。

### 6.3 边界铁律(复述,避免误用矩阵)

任何把新数据**接进 `sigmoid_v1` 的 fitness** 的改动都会 **bump fitness_version +
触发冠军重测**(CLAUDE.md 不变量)。所以正解是:**让新策略族去消费新数据,老基因
一字不动**。档 0/档 1 虽是免费存量,塞进老 fitness 同样会触发 version 事件——它们的
正确用法是喂给一条**新策略**(如 order-flow / breakout),而非给 sigmoid 硬加维。

### 6.4 W3c 收尾:多分辨率不在候选池

W3c 探针判决:1d 与 1h 冠军日频收益 **ρ=+0.8984**[CI 0.87–0.93]≫0.5 → **关闭
多分辨率线**(数字权威 `research/w3c_resolution/README.md`)。换采样率不是新策略族、
也不是新数据,本就不在本 survey 候选池;它的否决只是再次确认**杠杆在"换一个东西看"
(新策略族 × 新数据),不在"换个颗粒度看同一个东西"**。1m 执行择时层是另一条独立线
(gated on mainnet,不进 alpha fitness),与本矩阵正交。

## 7. 参考来源

- [Cryptocurrency as an Investable Asset Class (arXiv 2025)](https://arxiv.org/pdf/2510.14435)
- [Cryptocurrency Trading: A Comprehensive Survey (Financial Innovation)](https://link.springer.com/article/10.1186/s40854-021-00321-6)
- [Time Series Momentum Trading Strategy for Cryptocurrencies (Springer)](https://link.springer.com/chapter/10.1007/978-981-99-6441-3_17)
- [Momentum and trend following for currencies and bitcoin](https://assets.super.so/e46b77e7-ee08-445e-b43f-4ffd88ae0a0e/files/9c27aa78-9b14-4419-a53d-bc56fa9d43b2.pdf)
- [Grayscale: The Trend is Your Friend](https://research.grayscale.com/reports/the-trend-is-your-friend-managing-bitcoins-volatility-with-momentum-signals)
- [Funding Rate Arbitrage Complete Guide](https://coincryptorank.com/blog/funding-rate-arbitrage)
- [Statistical Arbitrage Using Cointegration (IJSRA)](https://ijsra.net/sites/default/files/fulltext_pdf/IJSRA-2026-0283.pdf)
- [Pairs Trading in the Cryptocurrency Market (Erasmus thesis)](https://thesis.eur.nl/pub/67552/Thesis-Pairs-trading-.pdf)
- [Gate Learn: BTC 链上指标综述](https://www.gate.com/learn/articles/overview-of-popular-btc-on-chain-indicators/5888)
- [checkonchain](https://charts.checkonchain.com/) / [Neutralis: 链上指标与对冲基金](https://neutralis.finance/zh/insights/on-chain-metrics-hedge-funds)
- [Concretum: Seasonality in Bitcoin Intraday Trend Trading](https://concretumgroup.com/seasonality-in-bitcoin-intraday-trend-trading/)
- [QuantPedia: The Seasonality of Bitcoin](https://quantpedia.com/the-seasonality-of-bitcoin/)
- [Avellaneda & Stoikov 2008 / Guéant-Lehalle-Tapia](https://arxiv.org/pdf/1105.3115)
- [Hummingbot: A&S 策略指南](https://hummingbot.org/blog/guide-to-the-avellaneda--stoikov-strategy/)
- [WunderTrading: DCA vs Grid](https://wundertrading.com/journal/en/learn/article/dca-bot-vs-grid-bot)
