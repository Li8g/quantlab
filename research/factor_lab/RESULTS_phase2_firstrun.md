# Phase 2 因子诊断 · 真实 BTC 首跑结果

**日期** 2026-06-17 ｜ **数据** meta PG `:5433` `quantlab_meta`，BTCUSDT，`cmd/bars-export` 导出
（1d=3179 根 w3c-resample，2017-08→2026-04，gaps=0；1h=76165 根 binance.vision）。
**原始输出** `out/phase2_firstrun_1d.txt` / `out/phase2_firstrun_1h.txt`（本文件是其判读，数字权威=两个 txt）。
**口径** 纯样本内（IS）、单资产时间序列 Rank-IC vs 前向对数收益 h 期；**未过 OOS/PBO/负控**（Phase 3–5）。

## 1d 头条（Newey-West t，|t|≥3 加粗）

| 因子 | L | h | Rank-IC | NW t | 单调性 | n_eff/n |
|---|---|---|---|---|---|---|
| pos_t        | 20 | 1  | +0.011 | +1.88 | +0.40 | 0.17 |
| pos_t \|v>0  | 20 | 1  | +0.070 | **+3.64** | +1.00 | 0.21 |
| d_low \|v>0  | 20 | 1  | +0.065 | **+3.47** | +1.00 | 0.17 |
| d_high \|v>0 | 20 | 1  | −0.069 | **−3.06** | −1.00 | 0.20 |
| pos_t \|v>0  | 20 | 5  | +0.087 | +3.29 | +0.90 | 0.21 |
| pos_t \|v>0  | 50 | 1  | +0.057 | +3.19 | +0.90 | 0.15 |
| d_low \|v>0  | 100| 5  | +0.105 | +3.03 | +0.90 | 0.14 |

## 三条结论

1. **信号是真的、且经济上自洽（动量/突破型）。** pos_t 与 d_low 正预测、d_high 负预测（姊妹因子镜像
   一致）：价格贴近近端高点（pos_t↑ / d_high↓）+ 正速度 → 未来收益更高。这是 BTC 顺势延续结构，
   与现役 sigmoid_v1 冠军的盈利方向同源。多个格子 Newey-West t≥3（短窗最强）。

2. **`v>0` 门控系统性加信息（§13 消融：B 列 > A 列）。** 几乎每个 (因子,L,h) 上，加 v>0 采样都同时抬高
   |Rank-IC|、|NW t|、单调性（如 pos_t[L=20,h=1] t 从 1.88→3.64）。按 §13.5 判读，门控捕捉到连续度量
   稀释掉的结构 → 保留门控，但须 walk-forward 多段验证非稀疏过拟合（留 Phase 3/4 做完整 2×2）。

3. **短窗 L=20 最强，L=100 衰减；1h 同向但更弱。** L↑ 信号单调变弱（d_high L=100 多数格子 |t|<1.2 不显著）。
   1h 复现同方向（pos_t↑/d_high↓、v>0 抬 t），但每 bar t 普遍更低（pos_t[L=24,h=1] 0.69→2.40）——印证
   W3c：1h 抓同一段日级 edge 但每 bar 更噪声，**日频是真信号层**。

## 两面黄旗（进 Phase 3 要追的）

- **分块 IR 普遍弱/为负**：全样本 t 显著，但 12 块逐块 Rank-IC 的 mean/std 很不稳（常负），说明 IC
  **跨时间不稳定**（regime 依赖，crypto 典型）。全样本显著 ≠ 时间稳健 → walk-forward/CPCV 是真考验。
- **有效样本独立度仅 0.06–0.21**：阶梯型因子自相关极强，n≈3000 根的"真实统计功效"只有 ~100–500 独立观测
  （正是 §13.4 警示 + 为何必须 Newey-West）。别被 3000 个样本的表面置信度骗。

## 裁决

pos_t / d_low / d_high 在真实 BTC 1d 上有**经 Newey-West 显著、经济自洽**的预测结构，清过 Phase 2 门槛 →
**进 Phase 3 负控全家桶**（label shuffle / phase rand / reversed time / doubled fees / one-bar delay /
exclude-current / random factor；分块 IR 不稳是首要待证伪项）。
