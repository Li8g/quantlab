# factor_lab — W3 因子流水线（离线 research 侧）

权威计划：`docs/research-w3-factor-pipeline-coding-plan.md`
预研：`docs/learn/LEARN_ga_factor_preresearch_v2.md`

> **边界**：本目录是 `research/` 离线分析，**绝不进 server path**、不碰冠军分数、
> 不触发 `fitness_version`。Phase 0–5 全在这里跑；只有 Phase 6（幸存因子落
> `internal/strategies/factor_v1`）才动 Go 引擎。

## 决策（已定）

- **D1 = 新建 `factor_v1` 策略**（不扩 sigmoid_v1）——避免改其染色体布局触发
  `fitness_version` 事件 / `doc_layout_test` 重写 / 现役冠军不可比。
- **D2 = vertical slice 用 `pos_t`**（ATR 归一化通道位置 + v>0 过滤）先把
  Phase 0→7 全流程走通，再横向铺开（ER / VWAP 距离 / CDF 位置 / 排列熵）。

## Phase 0（本次）— substrate：trial ledger + 原始 bar 导出

| 件 | 路径 | 作用 |
|---|---|---|
| OHLCV 导出 | `cmd/bars-export`（Go，只读） | 把引擎读到的同一份 K 线导成 CSV |
| trial ledger | `ledger.py` | §6.1 九字段 append-only JSONL，晋级轨迹可审计 |
| 数据读取 + gap | `data.py` | numpy 读 CSV；按 open_time 间隔离线检测缺口 |
| 因子（Phase 1） | `factors.py` | `pos_t`（通道位置）+ `velocity`；全因果 |
| 自检 | `test_factor_lab.py` | Phase 0 substrate + Phase 1 因子 + shift-invariance |

### 跑数据导出

`cmd/bars-export` 只导 OHLCV（不发 gap 标记——loader 层 `IsGap` 统一 false，
gap 由 `data.py:detect_gaps` 离线按 open_time 间隔自检）。浮点用最短精确往返
格式，两次导出**字节一致**（hash-stable）。

```bash
go build -o /tmp/bars-export ./cmd/bars-export
/tmp/bars-export --config research/optuna_ga_meta/config.metaopt.yaml \
    --pair BTCUSDT --interval 1d --out research/factor_lab/out/bars_1d.csv
```

friction / 时间范围不影响导出（纯读 K 线，无回测）；列 =
`open_time_ms,open,high,low,close,volume`，按 open_time 升序。

### 跑自检

```bash
cd research/factor_lab
../optuna_toy/.venv/bin/python test_factor_lab.py   # 期望末行 PASS
```

venv = `research/optuna_toy/.venv`（numpy 2.4.6；无 pandas / scipy）。

## Phase 1（done）— pos_t + velocity + 因果性测试

`factors.py`：
- `channel_position(x, L, exclude_current=, is_gap=)` —— pos_t =
  (x−LL)/(HH−LL)（§12.2，对数价上算）。`exclude_current=True`（默认，研究推荐）
  取前 L 根、突破可 >1；`is_gap` 可选屏蔽跨缺口窗口。
- `velocity(x, n)` —— v_t=(x_t−x_{t−n})/n，后向差分（§8.1）。

pos_t = 通道宽度归一化的 [0,1] 量，**不用 ATR**（文档 §12.2/§15.2 已确认 pos_t
与极值距离 d_high/d_low 是姊妹因子、不同归一化；ATR 归一化对应 d_high/d_low，
后续可加）。

**§13 纪律**：`v>0 过滤`不烘焙进 pos_t（pos_t 是纯连续度量），v>0 条件留到
Phase 2 诊断层施加——否则无法归因是度量有效还是采样有效。

因果性由 `test_shift_invariance` 守卫：追加未来 bar、原区间内每个值不变；
`test_leaky_factor_caught` 用一个故意前视的因子证明该测试有牙。

## Phase 2（done）— 因子诊断 harness

`diagnostics.py` + `run_diagnostics.py`：Rank-IC / IC / IR、5 层分层回测、有效样本数、
Newey–West 调整 t 值；在 pos_t / d_high / d_low（含 v>0 §13 消融格）上首跑。判读 =
`RESULTS_phase2_firstrun.md`（数字权威 `out/phase2_firstrun_{1d,1h}.txt`）。

## Phase 3（done）— 负控全家桶（§6.6）

`negative_controls.py` + `run_negative_controls.py`：七项负控——label shuffle /
phase randomization / random factor（自相关类 null）+ one-bar delay / reversed time /
exclude-current（机制/方向类）+ doubled fees（成本）。`test_factor_lab.py` 含验收：
故意用 x_{t+1} 的泄漏因子被 one_bar_delay 抓住。

**裁决（RESULTS_phase3.md）**：pos_t/d_high/d_low 的样本内 IC **机制干净但统计撑不住**——
phase_random 1d 0/27、1h 3/27 全否决：让随机序列拥有相同持续性（φ≈0.77–0.89）即可复现
同等 Rank-IC。**0/27 SURVIVES → vertical slice 不进 Phase 4–6**。下一步分叉见 RESULTS §裁决。

> 运行（先 bars-export 出 CSV，见上）：
> ```bash
> cd research/factor_lab
> ../optuna_toy/.venv/bin/python run_negative_controls.py --bars /tmp/btc_1d.csv \
>     --interval-ms 86400000 --windows 20 50 100 --horizons 1 5 20 --n-perm 1000
> ```

## 分叉 A「换原料」（2026-06-18）— TSM 时序动量族

价格通道族（pos_t/d_high/d_low）未过 Phase 3 后取分叉 A：换 `LEARN-strategy-directions-survey.md`
§1.1 最优先方向 **TSM 时序动量族**，同一 harness 重跑 Phase 1–3（基础设施零改，只加因子 +
`--family tsm` 旗标）。`factors.py` 新增：
- `tsm_return(x, L)` —— L 期累计对数收益 x_t−x_{t−L}（动量直接度量；tsm_return(·,1)≡velocity）。
- `realized_vol(x, n)` —— 1-bar 对数收益滚动样本标准差（vol targeting 的 σ̂）。
- `tsm_volnorm(x, L, vw)` —— 风险调整动量 = TSM/(σ̂·√L)（Moskowitz-Ooi-Pedersen；第三种
  归一化，分母用已实现波动，对照 pos_t 通道宽 / d_high·d_low 的 ATR）。

> 运行：
> ```bash
> ../optuna_toy/.venv/bin/python run_diagnostics.py --bars /tmp/btc_1d.csv \
>     --interval-ms 86400000 --family tsm --windows 20 50 100 --horizons 1 5 20 --vol-window 100
> ../optuna_toy/.venv/bin/python run_negative_controls.py --bars /tmp/btc_1d.csv \
>     --interval-ms 86400000 --family tsm --windows 20 50 100 --horizons 1 5 20 --vol-window 100 --n-perm 1000
> ```

**裁决（RESULTS_phaseA_tsm.md）**：TSM 族同样 **0/18 SURVIVES**（1d/1h 均），且败因与 pos_t 同一根——
phase_random 0/18、random_factor 0/18：TSM 自相关更高（φ≈0.91 vs pos_t 0.77），同持续性随机序列复现
同等 Rank-IC。换原料未改结论 → 证据进一步偏向「单资产价格-only 因子日频 BTC 无稳健 edge」。
