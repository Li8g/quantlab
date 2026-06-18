# W3 因子流水线 · 编码计划（draft v1）

**上游预研**：`docs/learn/LEARN_ga_factor_preresearch_v2.md`
**所属研究线**：W3a（抗过拟合协议，可先行）+ W3b（新策略族/因子）。本计划把两者合一：诊断/gate 基础设施 **就是** W3a 协议；被诊断的因子 **就是** W3b 原料。
**状态**：草案，待用户确认两个决策点（见 §决策点）。

> **核心纪律（贯穿全计划）**：Phase 0–5 全部是 `research/` 离线 Python，**只读、不进 server path、不碰冠军分数、不触发 `fitness_version` 事件**。只有 **Phase 6** 才动 Go 引擎层。先用 **一个因子（`pos_t` 通道位置）走通端到端全流程**（vertical slice），再向其余因子横向铺开——不一次实现预研里全部 ~20 个因子。

---

## 架构落点（为什么这样切）

- CLAUDE.md 两层硬边界 + 「research = 离线分析，绝不进 server path」。
- 因子**诊断**（IC、分层、负控、2×2 消融、CPCV/PBO、DSR）天然属于 `research/` Python：便宜、可丢弃、不影响生产。
- 只有**通过全部诊断**的因子才落成 **Go signal 项**。落点已确认在 `sigmoid_v1.ComputeSignal`：

  ```
  signal = A1*priceDeviation + A2*logReturn + A3*(volRatio-1)   // 现状
  signal = Σ_k A_k * factor_k                                    // 扩展形态
  ```

  新因子 = 多加一项 `A_k * factor_k` + 对应基因（窗口、h、Q/R、c、传递函数参数）。

这同时满足预研的「先归因后演化」：Python 里廉价归因，只把赢家提升到 Go。

---

## 决策点（开工前需用户拍板）

- **D1 — 新因子落 `sigmoid_v1` 还是新建 `factor_v1` 策略？**
  - [INVENTED 推荐] **新建 `internal/strategies/factor_v1`**。理由：往 sigmoid_v1 加基因维会改它的染色体布局 → 触发 `fitness_version` 事件 + `doc_layout_test` 重写 + 现役冠军不可比。新策略物理隔离，老冠军零扰动。代价：要补一套 14 verbs + Adapter（可大量拷 sigmoid_v1）。
- **D2 — vertical slice 选哪个因子？**
  - [INVENTED 推荐] **`pos_t`（ATR 归一化通道位置 + v>0 过滤）**，预研 §15.2 排第一：零外推、跨 regime 可比、对应 BTC 真实盈利结构、look-ahead 风险最低。用它把 Phase 0→7 全流程跑通，再铺开 ER / VWAP 距离 / CDF 位置 / 排列熵。

---

## 分阶段计划

### Phase 0 — Trial ledger + 原始 bar 导出（research/）
- 新建 `research/factor_lab/`。
- **Trial ledger**：append-only JSONL（先别上 SQLite），字段照预研 §6.1（experiment_id / hypothesis / factor_family / search_space / random_seed / splits / cost_model / all_trials / promotion_decision）。最小可用即可。
- **原始 bar 导出**：`cmd/returns-export` 现发的是**冠军收益序列**，不是原始 OHLCV；因子计算需要原始 bar。新增只读 `cmd/bars-export`（canonical、gap-aware、含 OpenTime），喂 `research/factor_lab`。**先确认 returns-export 是否已能覆盖,不能再加。**
- **验收**：ledger 往返无损；bars 导出哈希稳定;gap bar 标记正确。

### Phase 1 — 连续因子库（research/ Python，全因果）
按 §15.1/§15.2 优先级，**先连续 baseline，全部 causal**：
`pos_t`(top) → `d_ma`(ATR-norm) → Kaufman ER(用标准 [0,1] 净位移/弧长，**修正预研 A1**) → VWAP 距离(rolling-anchored) → 滚动分位/经验 CDF 位置 → 排列熵(路由元因子)。
- 共享工具：log price、速度/加速度、Savitzky–Golay(**因果 endpoint 实现**)。
- 每因子 = 纯函数 `bars -> factor_series` + 小 fixture 单测。
- **验收（关键）**：因果性测试——给序列**追加未来 bar**，t 时刻因子值**不变**（shift-invariance），自动拦截 look-ahead。

### Phase 2 — 因子诊断 harness（research/）
- Rank-IC / IC、IR、均值/标准差、5 层分层回测、有效样本数、**Newey–West 调整 t 值**（锚点版稀疏+前向填充有强人为自相关，必须修正）。
- 输出每因子一张诊断卡。
- **验收**：合成已知 IC 的因子 → harness 能还原；随机因子 → IC≈0 且 t 不显著。

### Phase 3 — 负控全家桶（§6.6）
label shuffle / phase randomization / reversed time / doubled fees / one-bar delay / exclude-current-bar / random factor。
- 因子**必须先过负控**才进晋级讨论。
- **验收**：故意造一个泄漏因子（用 `x_{t+1}`）→ 被 one-bar-delay / reversed-time 抓住。

### Phase 4 — 2×2 消融 harness（§13）
- 对泰勒 / 卡尔曼距离：固定度量，连续采样 vs `a≈0` 锚点(前向填充)。
- 程序化输出 §13.5 归因判读表（哪个格胜出）。
- **验收**：在 fixture 上复现 §13.5 逻辑。

### Phase 5 — 稳健性 gate：CPCV/PBO + DSR（§6.2–6.4）
- **复用 `research/cpcv_pbo/cscv.py`** 估 PBO。
- 加 DSR：从 ledger 取 skew/kurt/样本长度/`N_eff`（三层计数 N_raw/N_family/N_eff，§6.2）。
- gate = PBO < 冻结阈 **且** DSR ≥ 阈 **且** 不与 walk-forward 冲突。
- **验收**：合成「过拟合选种」PBO 高、「真信号」PBO 低。

### Phase 6 — 把幸存因子落成 Go 基因（**首次动 Go**）
- 只接收过 Phase 2–5 的因子。
- 按 **D1** 决策落 `factor_v1`（或扩 sigmoid_v1）。加基因维（窗口、h、Q/R、c、传递函数参数）+ bounds，**同步 chromosome.go + 策略 doc + doc_layout_test**（镜像不变量）。
- GA 演化传递函数 → `[0.5,1.5]` 仓位乘子（已是现架构）。
- **验收**：新基因跑过优先测试——`TestEvaluateDeterministic` / `OrderInvariance` / `AdapterResetIsolation` / `ClampValidateContract` / `SegmentsCoverage` / `ReplayWithinTolerance` / `GapHandlingNoFakeTrades` 全绿。

### Phase 7 — Walk-forward + OOS + crucible 整合（§3、§6）
- 过现有四窗 crucible + Anchored OOS Holdout；**`oos_days ≥ 90`**（补上 W2 暴露的 harness 缺口，否则 oos_alpha/decision_color 全 nil）。
- DCA 边际目标按 §6.5 **复用现有 dual baseline**（别重造，见评审 B5）。
- **验收**：候选产出**非 nil** 的 `oos_alpha_monthly` 和 `decision_color`。

---

## 依赖与排序

```
0 → 1 → 2 → 3        (顺序)
        ├─→ 4        (依赖 1,2)
        └─→ 5        (依赖 2,4)
              ↓
              6      (gated on 5；首次动 Go)
              ↓
              7      (gated on 6)
```
- **0–5 纯 research/ Python**：零 Go 引擎风险、零 fitness_version 事件。
- **6 起触 Go**：版本/边界纪律在此生效。

## 范围护栏（CLAUDE.md 简洁律）
- 不一次实现 6 母题 ~20 因子。先 `pos_t` 走通 0→7，再横向铺开。
- NSGA-II **不在本计划内**（评审 B4：大工程、单列 track；§6.3 标量目标已够）。
- 母题五多尺度**收窄**（评审 B3：排除 1m、对账 W3c ρ=0.90）。

---

*本计划为草案；Phase 0 开工前需确认 D1/D2。所有进实盘因子进 Phase 6 前必须通过 look-ahead 检查与负控。*
