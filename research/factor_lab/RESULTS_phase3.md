# Phase 3 负控全家桶 · 真实 BTC 结果

**日期** 2026-06-17 ｜ **数据** meta PG `:5433` `quantlab_meta`，BTCUSDT，`cmd/bars-export`
导出（1d=3179 根 w3c-resample 2017-08→2026-04，gaps=0；1h=76165 根 binance.vision）。
**原始输出** `out/phase3_negcontrols_1d.txt` / `out/phase3_negcontrols_1h.txt`（本文件是判读，
数字权威=两个 txt）。**口径** 在 §13 的 `v>0` 采样上跑（Phase 2 首跑确认 v>0 门控系统性
加信息，是真正进晋级讨论的形态）；`n_perm=1000`，`α=0.01`，往返成本 30bps（翻倍门槛 60bps）。

七项负控（§6.6）= 故意破坏某条因果/可交易假设，看 Phase 2 的 Rank-IC 是否如预期崩塌。
因子**必须七项全过才进晋级讨论**。

## 头条：没有一个格子 SURVIVES（全部 FLAGGED）

`pos_t / d_high / d_low × L∈{20,50,100} × h∈{1,5,20}` 共 27 格，**0/27 全过**。逐项 PASS/FAIL：

| 负控 | 1d PASS/27 | 读法 |
|---|---|---|
| label_shuffle   | 20 | 打乱标签 null（**不保留自相关，偏松**）下多数显著 |
| **phase_random** | **0** | **保留因子自相关后，IC 全部不再显著**（p∈[0.03, 0.46]） |
| **random_factor**| **1** | 同 φ 的 AR(1) 随机因子即可复现该 IC（参数式同证） |
| one_bar_delay   | 27 | 延迟一根仍保住 73–92% IC → **不吃确认时点、不泄漏** |
| reversed_time   | 25 | 反向 |IC| 远小于正向 → **有时间之矢**（非倒放伪影） |
| exclude_current | 27 | 排除当前 bar 仍保住 ~100% IC → **无边界 look-ahead** |
| doubled_fees    | 26 | |分位价差| 普遍清得掉 2× 成本（成本不是杀手） |

典型格（最强的 `pos_t[L=20] h=1 |v>0`，base Rank-IC=+0.070）：

```
[PASS] label_shuffle    base=+0.0704 ctrl=-0.0006  p=0.0030  实测 IC 在打乱标签 null 之外
[FAIL] phase_random     base=+0.0704 ctrl=-0.0006  p=0.0290  保留自相关后 IC 不再显著 → 疑似自相关artifact
[PASS] random_factor    base=+0.0704 ctrl=-0.0010  p=0.0090  实测 IC 在 AR(1,φ=+0.77) 随机因子 null 之外
[PASS] one_bar_delay    base=+0.0704 ctrl=+0.0511            延迟后保住 73% IC
[PASS] reversed_time    base=+0.0704 ctrl=+0.0273            反向 |IC| 仅正向的 39%
[PASS] exclude_current  base=+0.0648 ctrl=+0.0704            排除当前 bar 仍保住 109% IC
[PASS] doubled_fees     base=+98.2bps ctrl=+38.2bps          |价差| 98.2 − 翻倍成本 60 = 净 +38.2bps
VERDICT: FLAGGED (6/7 pass)
```

## 三条结论

1. **因子结构上是干净的，但统计上撑不住。** 六项"机制类"负控几乎全过：信号不吃确认时点
   （one_bar_delay）、不泄漏未来（与 Phase 1 shift-invariance 互证）、有时间之矢（reversed_time）、
   不靠当前 bar 边界（exclude_current）、边际能清成本（doubled_fees）。**唯独两项"自相关类"
   null（phase_random / random_factor）系统性否决**——只要让随机序列拥有与因子相同的持续性
   （φ≈0.77–0.89），它就能复现同等量级的 Rank-IC。即 Phase 2 的"Newey-West t≥3"被**因子自身
   的持续性**夸大了。

2. **这正是 Phase 2 黄旗的硬化判决。** Phase 2 已警示"分块 IR 不稳 + 有效样本独立度仅
   0.06–0.21"。Newey-West 修正的是回归**残差**的自相关，却没扣掉**因子自身**持续性带来的
   信息折损；phase randomization 才是把它定价进 null 的正确做法。3179 根 1d 的"表面置信度"
   缩水到 ~100–500 个独立观测后，pos_t/d_low/d_high 的 IC 与"一条同样持续的随机线"无法区分。

3. **label_shuffle vs phase_random 是一堂现成的 null 选择课。** 同一批因子：朴素打乱标签
   (label 20/27 过) 说"显著"，保自相关的相位随机化 (0/27) 说"不显著"。差别全在 null 是否
   保留自相关——**对阶梯/持续型时序因子，label shuffle 系统性给假阳性**，phase randomization
   是必须项。

## 1h 复核：更差，且连成本关都过不了

同口径在 1h（76165 根、gaps=29、L∈{24,120,480}、h∈{1,24,120}）复跑，**同样 0/27 SURVIVES**，
且每一项都更弱：

| 负控 | 1d PASS/27 | 1h PASS/27 |
|---|---|---|
| label_shuffle   | 20 | 10 |
| phase_random    | 0  | 3  |
| random_factor   | 1  | 4  |
| one_bar_delay   | 27 | 22 |
| reversed_time   | 25 | **10** |
| exclude_current | 27 | 27 |
| doubled_fees    | 26 | **8**  |

两处塌方最说明问题：①`doubled_fees` 1h 仅 8/27 过——每 bar |分位价差| 普遍清不掉 60bps
翻倍成本（日级的 edge 摊到小时级后被成本吃光）；②`reversed_time` 跌到 10/27——小时级因子
倒着跑也常常一样好，更像无方向的统计伪影。这与 W3c（ρ(1d,1h)=0.90、1h 更噪、**日频才是
信号层、1h 是执行择时层**）完全一致。

## 裁决

pos_t / d_high / d_low（含 v>0 门控）的样本内 Rank-IC **未通过 Phase 3 负控**（1d/1h 均 0/27）：
机制干净，
但**与同持续性随机因子不可区分**（phase_random 0/27、random_factor 1/27）。按计划纪律
"因子必须先过负控才进晋级讨论"——**当前 vertical slice 不进 Phase 4/5/6**（不落 Go `factor_v1`）。

证据方向与 W1/W2 平台结论、MRA 线"偏 H0"一致：单资产价格通道/动量因子在 BTC 上的可提取
edge 很可能落在噪声区间。下一步分叉（择一，待用户拍板）：
- **A. 换原料**：按 `LEARN-strategy-directions-survey.md` 上 TSM/carry/配对等**新因子族**重跑
  Phase 1–3（基础设施已就位，只换 factors.py）。
- **B. 放宽口径再榨**：多资产横截面 IC（本流水线是单资产时序）、或 regime 条件化——但需先
  确认不是在 p-hacking。
- **C. 收线**：接受"价格 only 因子在日频 BTC 无稳健 edge"，把 W3 扩容押注从因子转向别处。
