# 分叉 A「换原料」· TSM 时序动量族 · 负控结果

**日期** 2026-06-18 ｜ **数据** meta PG `:5433` `quantlab_meta`，BTCUSDT，`cmd/bars-export`
导出（1d=3179 根 w3c-resample 2017-08→2026-04，gaps=0；1h=76165 根 binance.vision，gaps=29）。
**原始输出** `out/phase2_tsm_{1d,1h}.txt`（诊断）/ `out/phase3_tsm_{1d,1h}.txt`（负控）；本文件是
判读，数字权威=那四个 txt。**口径** 在 §13 的 `v>0` 采样上跑；`n_perm=1000`，`α=0.01`，
往返成本 30bps（翻倍门槛 60bps）。

## 背景：为什么换原料

价格通道族（`pos_t / d_high / d_low`）在 Phase 3 负控里 **0/27 SURVIVES**——机制干净但
`phase_random` 0/27、`random_factor` 1/27 系统性否决：让随机序列拥有与因子相同的持续性
（φ≈0.77–0.89）即可复现同等 Rank-IC。按分叉 A，换 `LEARN-strategy-directions-survey.md`
§1.1 **最优先方向 TSM 时序动量族**，同一 harness 重跑 Phase 1–3（零基建改动，只加三个因子 +
`--family tsm` 旗标）。

新因子（`factors.py`，全因果、受 shift-invariance 守卫）：
- `tsm_return(x, L)` = x_t − x_{t−L}（L 期累计对数收益，动量直接度量）。
- `realized_vol(x, n)` = 1-bar 对数收益滚动样本标准差（vol targeting 的 σ̂）。
- `tsm_volnorm(x, L, vw)` = TSM /(σ̂·√L)（Moskowitz-Ooi-Pedersen 风险调整动量；第三种归一化，
  分母用已实现波动，对照 pos_t 的通道宽 / d_high·d_low 的 ATR）。

## 头条：换了原料，结论没变 —— 0/18 SURVIVES（1d/1h 均）

`tsm_ret / tsm_vol × L∈{20,50,100} × h∈{1,5,20}` 共 18 格，**1d 0/18、1h 0/18 全 FLAGGED**。
逐项 1d PASS/18：

| 负控 | 1d PASS/18 | 读法 |
|---|---|---|
| label_shuffle   | 14 | 打乱标签 null（不保留自相关，偏松）下多数显著 |
| **phase_random** | **0** | **保留因子自相关后，IC 全部不再显著** |
| **random_factor**| **0** | 同 φ 的 AR(1) 随机因子即可复现该 IC（**比 pos_t 更狠：0/18 vs 1/27**）|
| one_bar_delay   | 17 | 多数延迟一根仍保住 IC（个别强格保留率跌破 50%）|
| reversed_time   | 15 | 多数有时间之矢 |
| exclude_current | 18 | TSM 无极值窗 / 无当前-bar 边界 → 平凡全过（如实反映无 look-ahead）|
| doubled_fees    | 17 | |分位价差| 多数清得掉 2× 成本 |

典型格（最强的 `tsm_ret[L=20] h=1 |v>0`，base Rank-IC=+0.067）：

```
[PASS] label_shuffle    base=+0.0671 ctrl=-0.0005  p=0.0090  实测 IC 在打乱标签 null 之外
[FAIL] phase_random     base=+0.0671 ctrl=-0.0002  p=0.0390  保留自相关后 IC 不再显著
[FAIL] random_factor    base=+0.0671 ctrl=-0.0010  p=0.0160  AR(1,φ=+0.91) 随机因子即可复现
[FAIL] one_bar_delay    base=+0.0671 ctrl=+0.0298            延迟后仅保住 45%（强格反成软肋）
[PASS] reversed_time    base=+0.0671 ctrl=+0.0220            反向 |IC| 仅正向的 33%
[PASS] exclude_current  base=+0.0671 ctrl=+0.0671           排除当前 bar 仍保住 100% IC
[PASS] doubled_fees     base=+115.6bps ctrl=+55.6bps        |价差| 115.6 − 翻倍成本 60 = 净 +55.6
VERDICT: FLAGGED (4/7 pass)
```

## 三条结论

1. **败因与 pos_t 同一根，且更硬。** TSM 是比通道位置**更持续**的因子（random_factor 匹配的
   AR(1) φ≈0.91，pos_t 约 0.77）。持续性越高，「同持续性随机序列」越容易复现同等 Rank-IC ——
   于是 `phase_random` 0/18、`random_factor` 0/18（比 pos_t 的 0/27、1/27 还彻底）。换一种价格
   信号形态（区间位置 → 趋势量级）**没有改变**核心问题：单资产价格-only 因子在日频 BTC 上的
   IC 与一条同样持续的随机线不可区分。

2. **机制层 TSM 甚至更干净，但不解决统计问题。** `exclude_current` 18/18 平凡全过（TSM 无极值
   窗、无当前-bar 边界 look-ahead）；`reversed_time` 15/18、`doubled_fees` 17/18 多数过。机制
   再干净，也救不了「信号本身就是自相关 artifact」这一判决——这正是负控全家桶要分离的两件事
   （机制因果 vs 统计真伪）。

3. **证据三方向一致收口。** TSM 否决与 ① pos_t 价格通道族 Phase 3 否决、② W1/W2 的 ~0.83 平台、
   ③ MRA 线偏 H0 同向。**单资产、价格-only、日频 BTC** 这三个约束的交集里，可提取的稳健 edge
   很可能落在噪声区间——不是因子形态选错，是原料维度不够。

## 1h 复核：信号层根本不在 1h

1h 诊断（`out/phase2_tsm_1h.txt`）显示 TSM 在 1h 上 Rank-IC≈0 / 多数为负、Newey-West t≈0
（如 `tsm_ret[L=24] h=1 |v>0` Rank-IC=−0.018 t=−0.03）——**1h 上连 IC 都不在**，与 W3c
（ρ(1d,1h)=0.90、日频才是信号层、1h 是执行择时层）完全一致。负控 1h 同样 **0/18 SURVIVES**：

| 负控 | 1d PASS/18 | 1h PASS/18 |
|---|---|---|
| label_shuffle   | 14 | 8  |
| phase_random    | 0  | 2  |
| random_factor   | 0  | 2  |
| one_bar_delay   | 17 | 15 |
| reversed_time   | 15 | 14 |
| exclude_current | 18 | 18 |
| **doubled_fees**| 17 | **5**  |

1h 最塌的是 `doubled_fees` 5/18——日级摊到小时级的边际价差普遍清不掉 60bps 翻倍成本（与
pos_t 1h 的 doubled_fees 8/27 同向，小时级 edge 被成本吃光）。

## 裁决

TSM 时序动量族（`tsm_ret / tsm_vol`，含 v>0 门控）的样本内 Rank-IC **未通过 Phase 3 负控**
（1d/1h 均 0/18）：机制比 pos_t 更干净，但**与同持续性随机因子不可区分**（phase_random /
random_factor 0/18）。按纪律「因子必须先过负控才进晋级讨论」——**TSM 价格-only vertical slice
不落 Go `factor_v1`**。

**换原料（pos_t → TSM）未改结论**，反而把「单资产价格-only 日频 BTC 无稳健 edge」这一判断
从一个因子族加固到两个。下一步分叉（择一，待用户拍板）：
- **B. 放宽口径**：多资产横截面 IC（本流水线是单资产时序）或 regime 条件化——换的是**维度**
  （截面 / 状态）而非又一个价格变换，但须先确认不是 p-hacking。
- **C. 收线**：接受「价格-only 因子在日频 BTC 无稳健 edge」，把 W3 扩容押注从因子转向别处
  （新数据档 / carry / 配对，见 survey §6 矩阵）。

> A 已证伪「换价格信号形态」这条便宜路；真正没试过的扩容轴是**新原料维度**（截面 / 新数据），
> 不是又一个 close 的函数。
