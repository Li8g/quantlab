# W3 funding-carry 探针 — 第一条不死的线(但不是免费午餐,且是另一种动物)

**裁决:funding-carry 是整个 W3 唯一有真 edge 的线 —— +12.2%/yr、Sharpe≈2.4、对 BTC
≈零相关、成本不敏感(过 doubled-fees)。但 Sharpe 不是幻觉的 17,真实风险来自 basis;
edge 随 regime 衰减(2026 几乎归零);且它是 delta-neutral 套利,不是可进化的方向策略
—— 推进 = 一套全新执行基建的战略决定,不是把因子塞进 GA。**

数字权威 = `out/funding_carry_results.txt`(carry.py 输出)+ `out/funding_BTCUSDT_8h.csv`
+ `out/prices_BTCUSDT_8h.csv`。

## 为什么这条线不同

前面五条价格/流因子(pos_t / TSM / 横截面 / 残差 / order-flow)全死在**保自相关 null**
(phase_random/random_factor)——它们都是价格的函数,自相关凑出假 IC。funding 是
**现金流**(永续多头付空头),不是价格预测器,**从不进 IC battery、也不面对持续性 null**;
它的失败面是**成本**和**regime**,完全不同。

## 数据(7424 个 8h 区间,2019-09 → 2026-06)

funding 结构性为正:均值 +11.76%/yr,85.3% 区间为正(`fetch_funding.py`)。
零成本 always-short-perp carry = +12.47%/yr,**Sharpe 16.94**,maxDD 1.5% —— 这是
**完美对冲 + 零成本的幻觉**。真实评估见下。

## 真实 delta-neutral carry(long $1 spot + short $1 perp)

`carry[i] = (spot_ret − perp_ret) + funding_rate`,perp/spot 8h open 价(`fetch_prices.py`)。

| 情形 | CAGR | Sharpe | maxDD | 说明 |
|---|---|---|---|---|
| funding-only(幻觉) | +12.47% | **16.94** | 1.5% | 零成本+完美对冲 |
| **+ 真实 basis P&L** | +12.26% | **2.37** | 8.7% | **basis 几乎不动收益,却把 Sharpe 17→2.4** |
| net always-on(taker 5bps) | +12.22% | 2.36 | 8.7% | 成本几乎无感(低换手) |
| **doubled-fees(10bps)** | +12.19% | 2.35 | 8.7% | **过成本闸,与价格因子相反** |
| 朴素 regime-gate(funding>5%/yr) | **−8.30%** | −1.67 | 59% | **whipsaw**:8h 频繁穿阈值,690 次进出,成本+择时把它打爆 |

- **关键机制**:basis P&L 均值 ≈ −0.07%/yr(均值回复、不贡献收益),但 std(8h)=0.148%
  **是 funding std(0.021%)的 ~7 倍** → basis 波动主导风险,把 Sharpe 从 17 砍到 2.4。
  这就是经典 carry "压路机前捡钢镚":收益是 funding,风险是 basis。
- **corr(carry, BTC spot ret) = +0.021 ≈ 0** → 真分散。一条 +12%/yr、Sharpe 2.4、与 BTC
  几乎无关的回报流,本身有配置价值。
- **成本不敏感**:taker 翻倍几乎无变化(低换手、entry/exit 摊薄)—— 与 order-flow 死在
  doubled-fees 正相反,坐实"不同失败面"。
- **朴素 regime 择时是陷阱**:8h 粒度上 funding 频繁穿阈值 → 690 次进出 → 反复在 basis 上
  realize 亏损 + 成本 → −8.3%。要 regime 条件化必须低换手(trailing 平滑 + 滞回 + 最短持有),
  朴素门是 strawman。

## 逐年(carry + basis,cost-free CAGR)—— regime 衰减

2021 +35.8% → 2022 +4.2% → 2024 +12.8% → 2025 +5.3% → **2026 +0.93%**(正 funding 占比掉到 60%)。
**冷水坐实在 2026**(非记忆说的 2025):当前 regime carry 几乎归零,扣 basis 风险后边际不吸引。

## 诚实的局限(别 oversell)

1. **Sharpe 2.37 是上界,大概率被高估**:8h open 快照**漏掉日内 basis 尖峰**(爆仓踩踏时
   perp 脱离 spot),真实 basis 风险/maxDD 更高 → 真 Sharpe < 2.4。需 1m/tick basis 复核。
2. **样本内**:2019–2026 单一资产单一交易所;maxDD 8.7% 是样本内,尾部(2020-03 类、FTX 类
   脱钩)可能更狠。
3. **假设可无摩擦做空 perp**:保证金、perp 上的 funding、强平风险、借券/额度均未建模。
4. **regime 衰减**:2026 edge 几乎没了;这是择时/配置问题,但朴素择时会 whipsaw。
5. **不是可进化的方向策略**:这是 market-neutral 两腿套利,与 sigmoid_v1/GA(进化方向仓位)
   是**不同动物**。"落 Go/进 GA"不适用 —— 推进 = 建 perp 账户 + delta 对冲 + basis 监控的
   全新执行层,是战略决定。

## 裁决与下一步

funding-carry 是 W3 第一条、也是唯一一条**有真 edge** 的线:真实、分散、成本稳健。但
(a)真 Sharpe ~2.4(非 17)且被 8h 数据高估,(b)2026 regime 几乎归零,(c)是套利不是
进化策略 → 推进它是**要不要给 QuantLab 加一套 carry/arb 执行能力**的战略问题,偏离"进化
方向策略"的核心。**建议:记为 W3 唯一存活线 + 战略待决,不立即立项**;若推进,下一步是
①1m/tick basis 复核真 Sharpe ②低换手 regime 滤波(trailing+滞回)③多交易所/多币 carry 分散。

## 复跑
```
../optuna_toy/.venv/bin/python fetch_funding.py     # funding 史 + 刻画
../optuna_toy/.venv/bin/python fetch_prices.py      # spot+perp 8h open 价
../optuna_toy/.venv/bin/python carry.py             # 真实 delta-neutral 评估
```
