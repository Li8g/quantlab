# 实验规划:收敛判定 × 种群多样性 × 容量扩展(2026-06-12)

> 状态:**W2 + W1 均已完成(2026-06-15)。W2 判决=Niching 降级;W1 判决=关闭
> 此线(~0.83 平台是真实上限,不改 EarlyStop 默认;IS alpha 直观读数 ≈ +1.7%/yr,
> 长窗仅 +0.8%)。合起来:平台非早停/塌缩
> 伪影 → 下一步只剩 W3(扩容×抗过拟合),W3b gated on mainnet,W3a 可先行。
> **W3c 多分辨率相关性探针已完成(2026-06-16):ρ(1d vs 1h 冠军日频收益)=+0.8984
> [90% CI 0.87–0.93] ≫ 0.5 阈值 → 判决=关闭多分辨率线(Path A 不立项);换采样率
> 不是有效扩容。数字权威=`research/w3c_resolution/README.md` + out/w3c_summary.json。
> 杠杆确认在 W3 真扩容(新策略族,见 LEARN-strategy-directions-survey)。**
> (注:探针非"零新代码"——per-bar 收益序列不出 HTTP[json:"-"],新增只读
> `cmd/returns-export` 复用 RunStress 的 CaptureReturns 路径导出,不碰 hash/version。)
> 来源:optuna_ga_meta 首轮结论(README §7:
> "真约束是 EarlyStop 收敛检测而非 (pop, ratio)")+ MRA 终局判决
> (mra_ab README §12:容量扩展须配更强抗过拟合)+ 用户 2026-06-12 定向。
> 挂靠:LEARN-ga-rl-bayesian §12.4 排序(本计划 = item ③ 的后续 + §12.3-③
> 的落地 + item ④/⑤ 框架的消费)。判决阈值标 [INVENTED v1] 待校准,
> 跑前冻结、事后不改(mra_ab 实践证明这条纪律值钱)。

三条工作流,**执行顺序 W2 → W1 → W3**(依赖与代价递增;W2 的产出是
W1 的机制解释、W3 的风险标尺)。

---

## W2(先做):量化"种群多快变得千人一面"——多样性塌缩测量

> **✅ 已完成 2026-06-15** — 落地 `research/diversity_collapse/`(只读 :5433,
> 零 Go 改动)。**判决 = 判决表第二行:多样性塌缩不是当前瓶颈 → Niching 降级
> (非弃案),W1 成为唯一杠杆。** 关键:u_g 51/51 全程不跌破半值;d_g 中位
> T½=8 代、仅 10% 早于第 5 代(预注册"普遍<5 代"不满足);ρ(T½_d,分)=+0.427
> 名义过线但被 pop 混淆(ρ(pop,T½_d)=+0.865);最关键的 feature_periods 段塌得
> 最慢(21/51 从不减半)。数字权威 = `research/diversity_collapse/README.md`
> §结果 + `out/*.csv`。

**问题**:EarlyStop 提前收工的机制猜想是"种群趋同→无进展"。趋同有多快?
塌缩速度与最终分数什么关系?这决定 Niching/fitness-sharing 值不值得做
(§12.3-③ 预设的观察闸:"先观察,不直接开工")。

**为什么现在做最便宜**:**零 Go 改动,数据已经躺在那里**——
`quantlab_meta`(:5433)里 ga_meta 首轮 50 个 task 的 `evaluation_traces`
(已验字段:TaskID / Generation / IndividualIdx / GeneJSON / ScoreTotal /
Fatal / Fingerprint),50 种 (pop, ratio) 配置 × 逐代全种群基因,正好是
一张现成的"塌缩速度 vs 配置 vs 最终分"观测网。

**设计**:`research/diversity_collapse/`(只读 :5433,纯分析脚本)。
每 (task, generation) 计算:
- **指纹多样性** `u_g` = unique(Fingerprint)/pop(量化去重后的表型多样性);
- **基因空间散布** `d_g` = 各维按 bounds 归一后的平均成对欧氏距离
  (13 维 chromosome,镜像 §4.1 bounds);分 segment 也算(block crossover
  的语义单元,看哪个 segment 先塌);
- **塌缩时刻** T½ = u_g 跌破 0.5·u_0 的代数;
- 与该 task 最终 best ScoreTotal、实耗 evals 的相关。

**预注册判决 [INVENTED v1]**:
| 观测 | 行动 |
|---|---|
| T½ 普遍 < 5 代,且 T½ 与最终分正相关(Spearman ρ > 0.4) | 塌缩是真瓶颈 → Niching/fitness-sharing 立项进引擎 backlog |
| 塌缩慢或与分数无关 | 多样性不是瓶颈 → Niching 降级,W1 的收工规则成为唯一杠杆 |

量级:半天(脚本 + 读数)。

## W1(第二):收工规则(EarlyStop)扫描

> **✅ 已完成 2026-06-15** — Go 改动(`early_stop_patience`/`early_stop_min_delta`
> 加进 `CreateEvolutionTaskRequest` + `epoch.engineConfigFromRequest` 透传,
> additive、无 fitness_version 事件)+ 网格扫描落地 `research/earlystop_sweep/`
> (45 trials,meta saas :8090)。**判决 = 关闭此线:patience 20 vs 5 分差
> Δmean=+0.0025/Δmax=+0.0014 均 ≤ 2σ=0.0066 → ~0.83 平台是 B=7140 真实上限,
> 现役默认(patience=5/min_delta=0.001)已在 Pareto 拐点,不改默认。** 唯一明确坏
> 旋钮 = min_delta=1e-2(过粗、早收)。数字权威 = `research/earlystop_sweep/README.md`
> §结果 + `out/earlystop_summary.csv`。

**问题**:`EarlyStopPatience=5 / MinDelta=0.001`(engine DefaultConfig)
是不是过早判定"无进展"?多给耐心能否突破 0.83 平台,还是平台就是该预算
下的真实上限?

**前置(本系列第一个 Go 改动,小且 additive)**:`early_stop_patience` /
`early_stop_min_delta` 目前**不在** `CreateEvolutionTaskRequest` 暴露面
(已核对 types.go)。加两个可选指针字段(omitempty,nil→默认,模式同
`warmup_days`),epoch service 透传进 EngineConfig。不改评分语义,
**无 fitness_version 事件**;schema additive。

**设计**:复用 optuna_ga_meta harness(改动只是 body 多两个字段)。
- 固定 pop=300 / ratio=0.05(生产默认,首轮已证平台区);
- 预算抬到 **B=7140**(= 生产默认 300+24×285,补首轮 Caveat 的预算盲区);
- 扫 patience ∈ {3, 5, 10, 20, 40} × min_delta ∈ {1e-4, 1e-3, 1e-2}
  [INVENTED v1],每格 ≥3 重复(首轮噪声 Δ≈0.008~0.026,无重复读不出
  0.0x 级效应);15 格 ×3 ≈ 45 task,每 task ~3-4 min(B=7140)≈ 3h;
- **读数是 Pareto 面不是单分**:best score × 实耗 evals(耐心翻倍若只买
  +0.002 分 ×2 倍算力,结论是"现役规则已最优")。

**预注册判决 [INVENTED v1]**:patience 20 vs 5 的分差 > 2×噪声 σ(重复
trial 实测)→ 收工规则确实过严,改默认值(纯 config,无版本事件);
否则关闭此线,0.83 平台即该预算真实上限。

依赖:W2 先行(若 W2 显示 5 代内已塌缩,patience 再大也只是在重复评估
同质种群——W1 的扫描设计要据此加"塌缩后停"的解读栏)。

## W3(设计先行,执行 gated):容量扩展 × 强抗过拟合

**问题**:给染色体加维度(表达力)在 MRA 实验里被证明"容量被 IS 过拟合
吸收"(mra_ab §12/§13:三臂选拔均落噪声区间)。**结论不是"永不加维",
而是"加维必须配更强的过拟合防线 + 选对频率"。** 本工作流把"防线"产品化,
再谈加维。

**两阶段:**

**W3a — 防线产品化(现在可做,research/ 零 Go 改动)**:
把 mra_ab 实践沉淀成任何新维度实验的**标准判决协议**(写成可复用模板):
1. 预注册判决表,跑前冻结(含 PBO 行:**CSCV PBO < 25% 且 degradation
   slope > 0 才有立项资格** [INVENTED v1,mra §13.3 候选阈值正式化])。
   阈值理由(锚点全部有实测):PBO 刻度上抛硬币=50%(cscv.py 自检纯噪声
   0.58)、真优势→0(自检 0.000)、MRA 已知挑噪声=39~47%;**25% = 至少
   3/4 的换卷路径下冠军守住 OOS 中位以上**,既容忍"弱但真"的信号(不会
   压到 0),又与噪声带拉开清晰距离。slope 是全体候选 OOS~IS Sharpe 的
   回归斜率(1=优势全迁移,0=IS 无信息,<0=选拔奖励噪声;MRA 实测全负),
   **>0 是最低方向性要求**。AND 的原因:PBO 审计"被选中的那一个"的名次
   鲁棒性,slope 审计"整套选拔机制"的信号质量——一个抓状元是幸运儿,
   一个抓机制系统性反向,缺一漏一类失败。资格 ≠ 立项:过线才进判决表
   正式比试(alpha/DSR 行)。
2. 嵌套对照臂(C-arm 模式,容量差与表示差分解;修 mra 的教训:对照臂
   与基线臂的非测试项必须严格同构,否则 C−A≠0 污染分解);
3. anchored 折 + purge/embargo + 谱形跨折交叉验证(两法谱形矛盾=警报);
4. DSR 用诚实 N(全部 trial 计入);
5. 换手/摩擦维进搜索空间(净摩擦 alpha 为准)。

**W3b — 第一个过防线的加维候选(执行 gated)**:
- 候选方向按 mra §12.3 教训选**降频不增密**:日线级 filter bank
  (1h 失败主因=摩擦吃光弱信号;h=72 信号比 h=24 更顺更稳是已有证据;
  §13 铁律"基因不跨粒度"→ 新 strategy 新 interval,engine 零改动);
  次选:MAV/波动率通道 bank 化(mra README §8-4 留的 v2,同手法隔离变量);
- **完整候选池(2026-06-12 公开文献/社区调研)**:
  `docs/learn/LEARN-strategy-directions-survey.md`——日/周线 TSM+vol
  targeting(首选,与上行重合)> funding carry > BTC-ETH 配对 >
  链上 regime 维 > 日内季节性;做市 A-S/Grid 不立项(回测诚实性墙);
- **gate**:①W3a 协议就绪;②mainnet 实盘偏差数据(校准模拟器摩擦假设,
  mra row-4 预注册的复议扳机)。两个 gate 都开才动工;
- 量级:设计 1 天 + 跑数天(mra_ab 同量级)。

**W3c — 多分辨率融合(2026-06-16 立项;先跑廉价相关性探针)**:

> **决议(2026-06-16,用户拍板,不再是待辩选项)**:**1m 移出 ensemble alpha 腿,
> 定为独立的"执行择时层"**——alpha 层(慢 GA,1d/1h)定**目标仓位**,1m 只在方向
> 已定后挑**当天买卖时刻**。理由:换手帽虽能治 1m 的摩擦,但"降摩擦↔保去相关"在
> 换手帽上反向拉扯(帽越紧→收益流越朝 1h 收敛→越不配当独立一腿),顺着走到底 1m
> 的正确落点就是执行层;且数据税(数百万根连续 1m)与"更细观察对慢信号≈无新统计
> 信息"两条反对换手帽碰不到。**于是 W3c 本体收窄为纯 1d+1h 探针**(下方),1m 执行
> 层是另一条晚一步、gated on mainnet 的事(见落地排序 §4)。

**问题**:把多个时间尺度(日/小时)拼起来能不能提升泛化/风险调整后收益?
**关键澄清**:窗口是 IS **训练目标**不是 OOS 验证 → 多加 IS 窗只是改"在追什么",
不买泛化;真正的收益是**组合层去相关**(低相关收益流拼起来 Sharpe 优于任一条)。
所以融合的数学不进基因,进组合层。两条路:

- **Path A — ensemble@分配层(融合仓位,务实正解)**:每 interval 一个独立
  策略各出冠军,allocator 把各自的**目标敞口**按权重 netting 成一笔组合单。
  天然合规两层边界(allocator 只见"目标仓位"一个数,不碰策略内部)= RL/bandit
  原定的"冠军分配"槽。复用现有多冠军/instance/deploy plumbing,**缺一个同跑多
  冠军 + netting 的 allocator**。新过拟合面=**权重**(同段历史学权重=又叠一层
  拟合)→ 先 vol-parity/等风险(零自由度先验),RL 在线学权重留到有 live 数据。
  坑:①换手对齐(快策略主导换手→摩擦,allocator 需换手预算);②定权重要离线
  meta-harness(N 策略对齐 bar 同跑 netting,先 research/ Python 原型)。
- **Path B — resolution-agnostic 重写(融合信号,park)**:周期基因从 **bar 单位**
  改 **挂钟时间单位**(`EMAShortPeriod=20bars`→`HalfLife=6h`),Adapter 按 interval
  换算 → 同一基因任何分辨率都良定义,**溶解"基因不跨粒度"墙**,多尺度一致性才
  成合法判据。catch:①离散化不免费(同基因 1h vs 1d 行为不同=真信号+伪影纠缠);
  ②摩擦随分辨率变(净 edge 纠缠换手×摩擦);③赌"scale-invariant edge 存在"——
  但证据偏负(edge 偏慢/集中长窗,大概率不跨尺度存活)。是从零新策略族(新
  chromosome/fingerprint_version/全套测试),代价大。**park,gate 在"标量证据
  表明 scale-invariant edge 存在"**。

**决定性的一步 = 廉价相关性探针(零新代码,可立即跑)**:Path A/B 都卡在同一个
未知数——**多分辨率收益流相不相关**。这个数极便宜:`sigmoid_v1` 的 interval 是
请求参数,**直接 evolve `sigmoid_v1@1d` 与 `@1h`**(同 BTCUSDT 同 meta harness,
不写任何新策略),把两个冠军的收益流**重采样到日频**算 Pearson ρ(最长公共 IS
跨度,**排除 OOS**)。唯一 setup=DB 需 1d bar(从 1h 重采样,8.7y→~3175 根)。

**预注册判决 [INVENTED v1](跑前冻结,事后不改)**:
> **ρ ≤ 0.5 → Path A 有腿**:进 allocator 设计(先 vol-parity 权重)。
> **ρ > 0.5 → 关闭多分辨率线**:融合买不到东西,省下 allocator + 重写。

阈值锚点:等波动两流相关 ρ 的组合波动缩放=√((1+ρ)/2) → ρ=0.5 仍有 ~13% 波动
下降(对"弱但真"的去相关 edge 是有意义的 Sharpe 提升),ρ>0.5 缩放 <8%,太薄不
值 allocator + 第二冠军维护成本。**辅助读数(不进判决,只防 v1 误判)**:① ρ 的
滚动稳定性(单点 ρ 噪声大);② 回撤期尾部相关(分散最需要的是危机里别一起跌);
③ 两尺度冠军各自的 IS/OOS 表现(顺带窥 Path B 的"scale-invariant edge"证据)。
判决落点=最长公共窗的点估计 ρ。

- **gate**:**无**(探针零新代码、零 mainnet 依赖)→ 可与 W3a 并行、明天即跑;
  探针结论才 gate 后续(Path A allocator / Path B 重写 / 关闭)。
- 量级:setup(1d 重采样)+ 两轮 evolve + 算 ρ ≈ 半天。

**"三套 GA(日/时/分)→ ensemble"的评估(2026-06-16):方案可行但"错序+偏配",
应改为"先 2 后(也许)3,分钟腿砍或降级"。** 评估要点(沉淀为 W3c 执行纪律):

- **三腿成本极不对称**:1d(从 1h 重采样,~3175 根)+ 1h(现成)= **白送**;
  **1m = 最贵一腿**(meta DB 仅 ~16 天真实分钟/22765 根大量缺口;crucible 5y/10y
  窗要数百万根连续 1m,须 Binance archive 全量导入 + 踩 klines root-heap/restore
  坑)。GA 本身零新代码,贵的是 1m 数据税。
- **1m 同时是最贵 × 最弱 × 最拖累**:1h 已太快(摩擦吃光弱信号),1m 更深入微
  结构噪声 + 摩擦,price-sigmoid 大半交易噪声、净费率后大概率平到负;且**高换手
  blend 进组合给整个 book 注摩擦**,即便单独勉强为正也拖慢腿 edge。**首发删 1m。**
- **去相关大概率不成立(make-or-break)**:三腿是同一 sigmoid_v1 族、同资产、都
  "趋势对了做多 BTC"→ 很可能高度相关,ensemble 高相关流近乎白拼。**整个方案押在
  没测的 ρ 上** → 在测 ρ 前跑满三套(还先付 1m 税)= 把 $50 的活儿干在 $0.5 测试
  前。**同族=弱分散**(分散最有效是跨机制趋势/均值回归/carry,非同机制换时间框)。
- **allocator 是真新基建 + 新过拟合面**:netting/换手预算/权重选择全要新写;**权重
  在同段历史学=组合层重犯样本内拟合** → 必须 vol-parity(零自由度)或**把权重验证
  挂 W3a 的 OOS 协议**。实盘账务也变(三冠军争同一 BTCUSDT book,而 delta_report/
  idempotency/kill_switch 都假设一策略一 book)。
- **优点(公道)**:GA 三腿便宜并行;若真去相关 Sharpe 真升;多冠军=运维韧性(独立
  于 alpha);分配层=RL/bandit 正槽且合规两层边界;可增量验证。

**精化后的 W3c 落地排序(覆盖"三套一起上"的原案)**:
1. **先 1d + 1h**(白送数据、都在够慢区):各跑 GA → 算日频 ρ + 组合 Sharpe。
   **ρ>0.5 直接关线**,省 allocator + 1m 导入。
2. **ρ≤0.5 才谈 allocator**(先 vol-parity;权重验证挂 W3a OOS,别在组合层重蹈样本内)。
3. ~~1m 单独 gate 当第三 alpha 腿~~ **已否(见决议)**:换手帽治不了数据税 + 帽紧
   则收益流朝 1h 收敛(降摩擦↔保去相关反向拉扯)→ 1m 不当 alpha 腿。
4. **1m = 执行择时层(决议落点,另一条线)**:慢策略(1d/1h)定**目标仓位**,1m 只
   优化当天进出时机(alpha@慢 / 执行@快 层次分解)。**铁律=与 alpha GA 物理隔离,
   绝不反流进 fitness**:GA 回测是 `close×(1±slippage)`、每窗冷启动、close 基准
   (有意),喂日内 bar 学择时 = look-ahead + 必 bump `fitness_version` 冠军重测。
   正确形态:**alpha GA 一字不改**,执行层是纯实盘加件,好坏在自己那根轴上量
   = 已有 `exec_deviation`(fill VWAP vs 派发 decision-close 的 `adverse_bps`),
   同 B2 价格护栏套路(回测数值中性→不 bump version)。价值=省几十 bps 有效滑点
   (BTC 日内振幅 1–3% vs 15bps 摩擦),但只能拿实盘 fill 诚实评判,backtest 里做
   是自欺。**gate on mainnet 数据;挂 exec_deviation/B2,不进 W3c 探针。**

## 排序与依赖总览

| 序 | 工作流 | Go 改动 | 量级 | gate |
|---|---|---|---|---|
| 1 | W2 多样性塌缩测量 ✅(2026-06-15,判决=Niching 降级) | 无 | ~半天 | 无(数据已就位) |
| 2 | W1 EarlyStop 扫描 ✅(2026-06-15,判决=关闭此线,平台为真上限) | 小(2 个 additive 请求字段) | ~1 天(含 3h 跑) | W2 读数先出 |
| 3 | W3a 抗过拟合协议模板 | 无 | ~1 天 | 无,可与 W1 并行 |
| 4 | W3b 降频加维实验 | 无(新 strategy 另算) | 数天 | W3a + mainnet 摩擦数据 |
| 5 | **W3c 多分辨率相关性探针** ✅(2026-06-16,判决=关线,ρ=+0.90≫0.5) | 小(只读 `cmd/returns-export`,非"零新代码") | ~半天 | 无;ρ>0.5 → Path A 不立项 |

与 §12.4 旧表的关系:item ③ 完结后的自然延伸;item ④ 工具(cscv.py)被
W3a 消费;item ⑤(GT-Score 离线证据)并入 W3a 协议考虑。
基础设施沿用:meta PG(:5433)+ meta saas(:8090)+ optuna_ga_meta harness。
