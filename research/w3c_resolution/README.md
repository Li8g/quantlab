# W3c — 多分辨率相关性探针(1d vs 1h)

权威排序文档:`docs/experiment-plan-convergence-diversity-capacity.md` §W3c。
本目录是该子条目的**数字权威源**。承接 W1+W2 结论(`docs/research-w1-w2-plateau-conclusion.md`):
~0.83 平台是预算/数据/13 维容量的真实天花板,杠杆只剩 W3 扩容 × 抗过拟合。
W3c 问的是:**换采样率(分辨率)算不算一种扩容?**

## 问题与预注册判决(跑前冻结)

sigmoid_v1 在 **1d** 和 **1h** 两个分辨率上各自演化出冠军,它们的**日频收益相关性 ρ**
有多高?

- ρ **低** = 两分辨率抓不同的 edge,组合到分配层能去相关降波动 → **Path A 有腿**;
- ρ **高** = 同一信号换采样率,融合无新增分散 → **关闭多分辨率线**。

**判决 [INVENTED v1](阈值在 `w3c_probe.py:RHO_THRESHOLD` 与本文件,跑前冻结):**

| 条件 | 判决 |
|---|---|
| ρ ≤ 0.5 | Path A 有腿:进 allocator(先 vol-parity / 权重验证挂 W3a OOS) |
| ρ > 0.5 | 关闭多分辨率线 |

阈值锚:等权两腿的组合波动缩放 = √((1+ρ)/2);ρ=0.5 时仍约 −13% 波动(值得做),
ρ→1 时趋于 0(无收益)。

## 边界(讨论沉淀,跑前已定)

- **加分钟/短窗进 crucible 已否**(撞三墙:①基因不跨粒度=同 gene 在 1m 是别的策略;
  ②窗=IS 训练目标非 OOS 验证,加窗不买泛化;③1h 已太快、1m 多微结构噪声+摩擦,
  且 meta DB 1m 仅 ~16 天真实数据)。融合的真收益是**组合层去相关**,数学进组合层不进基因。
- **1m 已被移出 ensemble alpha 腿**(2026-06-16 用户拍板),定为独立"执行择时层"
  (慢 GA 定目标仓位,1m 只挑当天买卖时刻),与 alpha GA 物理隔离、绝不反流进 fitness,
  gated on mainnet,挂 exec_deviation/B2。**故本探针本体收窄为纯 1d+1h**。

## 口径

- 两冠军各取**最长非 Fatal 窗**的 per-bar log-return,由 `cmd/returns-export`
  导出(复用 `verification.RunStress` 的 CaptureReturns 路径,只读、不碰 hash/version);
- 1h 序列按 **UTC 日**聚合(日内 log-return 求和),1d 已是日频;
- 按**共同 UTC 日**取交集后算 Pearson ρ;90% CI 用循环分块自助(block≈√n,
  尊重日收益自相关);
- 演化与导出用**同一组** friction/fatal_mdd(taker=10/slip=5/fatal_mdd=0.70,
  test_mode=false),否则恢复的权益路径不一致。

**Caveat:** 重采样 1d bar **不带 gap 元数据**(IsGap/kline_gaps 是 import 期产物;
meta DB 有 30 个 UTC 日 <24 根 1h)。BTC 24/7、日级缺口罕见,对相关性探针可接受。
单 (pair, seed, budget) 抽样;冠军有服务端 UnixNano seed 噪声,但探针问的是
两分辨率的**结构相关性**,非单次最优。

## 隔离

全程 meta :8090(saas)/ :5433(PG),生产 :8080/:5432 零接触(同 optuna_ga_meta §3)。

## 复跑

```bash
# 1) 1d bar 重采样进 meta klines(只读 1h,写 1d,幂等):
../optuna_toy/.venv/bin/python w3c_setup.py
# 2) 导出件 + meta saas:
go build -o /tmp/returns-export ./cmd/returns-export
go build -o /tmp/quantlab-saas ./cmd/saas
/tmp/quantlab-saas --config research/optuna_ga_meta/config.metaopt.yaml   # :8090
# (meta PG 干净关闭后需手动起:
#  /usr/lib/postgresql/17/bin/pg_ctl -D /home/l9g/quantlab-meta-pg/data \
#    -l /home/l9g/quantlab-meta-pg/pg.log start)
# 3) 探针:
../optuna_toy/.venv/bin/python w3c_probe.py --smoke   # 管线自检:自相关==1
../optuna_toy/.venv/bin/python w3c_probe.py           # 本体:ρ + 判决
```

## 结果(2026-06-16,数字权威 = `out/w3c_summary.json`)

| 量 | 值 |
|---|---|
| 共同 UTC 日 N | 2813(2018-08-18 → 2026-04-30) |
| **Pearson ρ(1d vs 1h 冠军日频收益)** | **+0.8984** |
| 90% 分块自助 CI | [+0.8695, +0.9307] |
| 等权组合波动缩放 √((1+ρ)/2) | 0.974(仅 −2.6% 波动) |
| evolve@1d / @1h | gens=25,9s / 241s |
| smoke 自相关自检 | self-ρ=1.000000,lag1-ρ=−0.069 → PASS |

**判决 = 关闭多分辨率线。** ρ≈0.90 远在 0.5 阈值之上(CI 整体 ≥0.87,单 seed
噪声翻不了案),融合到分配层几乎不买分散(−2.6% 波动)。换采样率**不是**一种有效扩容:
1h 冠军和 1d 冠军在日频上抓的基本是同一段 edge。

**与 W1+W2 合论:** 平台天花板的杠杆确认在 **W3 真扩容**(新策略族/抗过拟合协议,
见 `docs/learn/LEARN-strategy-directions-survey.md`:TSM 首选 > carry > 配对 >
链上 regime > 季节性),不在旋钮、不在塌缩、不在采样率。Path A(多分辨率 ensemble)
不立项。1m 执行择时层是另一条独立线(gated on mainnet),不受本判决影响。
