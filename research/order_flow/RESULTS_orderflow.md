# W3 数据线分叉 · order-flow（主动买卖不平衡）· 结果

**日期** 2026-06-18 ｜ **数据** binance.vision 月度归档（含 `taker_buy_base`，零 Go 改动拉取）：
BTCUSDT 1d=3210 根 / 1h=76909 根（gaps=29）。**数字权威** `out/of_btc_{1d,1h}_probe.txt`。
**因子** `OFI_t=(2·taker_buy−volume)/volume ∈[−1,1]`（单根主动买卖不平衡）+ smoothed_ofi（滚动均值）。
复用 factor_lab 的 `diagnose` + 负控（label_shuffle / phase_random / random_factor / one_bar_delay /
doubled_fees）。

## 头条：1d 是噪声，1h 出现**第一个过持续性 null 的真信号**——但被成本杀死

| | 最强格 Rank-IC | NW-t | 分块 IR | phase_random | doubled_fees |
|---|---|---|---|---|---|
| **1d** | ≈0（−0.06…+0.015） | 全 [−2.0,+1.5] | — | **0/12 PASS** | — |
| **1h** | **−0.0372**（ofi[raw] h=1） | **−2.14** | **−1.91**（稳定） | **3/12 PASS** | **0/12 PASS** |

### 1h `ofi[raw] h=1` 全 battery（最强格）

```
Rank-IC=-0.0372  NW-t=-2.14  blocked IR=-1.914 (k=12)  独立度 0.24 (n_eff=18377)
[PASS] label_shuffle    base=-0.0372 p=0.0010   实测 IC 在打乱标签 null 之外
[PASS] phase_random     base=-0.0372 p=0.0010   实测 IC 在保自相关 null 之外（非 artifact）
[PASS] random_factor    base=-0.0372 p=0.0010   AR(1,φ=+0.30) 随机因子不能复现
[PASS] one_bar_delay    base=-0.0372 ctrl=-0.0198   延迟一根仍保住 53% IC
[FAIL] doubled_fees     |分位价差| 1.4bps − 翻倍成本 60bps = 净 -58.6bps
VERDICT: FLAGGED (4/5 pass)
```

## 三条结论

1. **这是整个 W3 因子搜索里第一个"真信号"。** 与 pos_t/TSM(A)/横截面(B)/残差(B′) **本质不同**：
   那些都栽在 `phase_random`（保自相关 null）上 = 自相关 artifact；**1h OFI 同时过了 label_shuffle、
   phase_random、random_factor（φ=0.30 低自相关）、one_bar_delay**，且分块 IR=−1.91 跨 12 块稳定
   → 这是一个**真实、有时间之矢、非自相关伪造、regime-稳定**的信号。符号为**负=逆向**：单根
   主动买盘越强 → 下一小时收益越低，正是经典微结构均值回复（激进吃单付出临时冲击、随后回补）。

2. **harness 被反向验证了。** A/B/B′ 全否后，最该担心的是"是不是 null 太严、把真东西也杀了"。
   这里 phase_random **PASS**（p=0.001）证明：**当真有信号时该 null 会放行**——A/B/B′ 的否决是
   信号确实是 artifact，不是 null 误杀。这是对前面所有否决结论的重要背书。

3. **但它被成本干净杀死，而且是"做市味"的 edge。** `doubled_fees` **0/12 全 FAIL**：可交易分位
   价差仅 1–18bps，远低于 60bps（2×往返）。即**信号真，但比你要付的价差还小**——典型"alpha 存在
   但不经济"。更关键：逆向于激进流 = **提供流动性（maker）才能赚**，这是**做市 edge**，而本系统
   是 taker 进化器，且 survey §1 明确"**做市/Grid 不立项**"。所以它**既过不了成本门、也不在打法范围内**。

## 裁决

**order-flow 作为 taker alpha 源：关闭。** 1d 无信号；1h 有真信号但 (a) 1–18bps 远不抵 60bps 成本，
(b) 经济上是流动性提供/做市 edge，明确出 scope。**但收获有二**：① harness 验证（能区分真信号 vs
artifact）；② 把"价格/流-only 在 BTC 上能找到的，只有做市味的微结构回复，且不经济"这一判断坐实。

下一步：转 **funding-carry**（现金流而非价格/流派生信号，失败面与前面所有线都不同），或收线。

> 复现：`fetch_archives.py --symbols BTCUSDT --interval {1d,1h}` → `of_probe.py --bars … --interval-ms …`。
> 纯 research 离线，零 Go 改动、不进 server path、不碰 fitness_version。
