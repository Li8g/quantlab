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

## 下一步（Phase 2）— 因子诊断 harness

Rank-IC / IC / IR、5 层分层回测、有效样本数、Newey–West 调整 t 值；在 pos_t 上
首跑（含 v>0 条件采样作为 §13 消融的一格）。详见计划 §Phase 2。
