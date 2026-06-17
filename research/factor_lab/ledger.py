"""
ledger.py — append-only trial ledger（§6.1 of
docs/learn/LEARN_ga_factor_preresearch_v2.md）。

纪律：没有 ledger 记录的 GA / 因子结果只可作探索性笔记，不可进入候选晋级讨论
（§6.1）。每次 GA run、每个因子族、每次参数空间扩展都追加一条 JSONL 记录。

字段对应 §6.1 的九项最低字段（experiment_id / hypothesis / factor_family /
search_space / random_seed / splits / cost_model / all_trials /
promotion_decision），再加 ts_ms 与 schema 版本。

只用 stdlib（json / dataclasses）。**append-only**：只追加、不改写，历史可审计。
晋级状态变化应**追加新记录**（同 experiment_id、新 promotion_decision），而不是
回头改旧行——这样 ledger 本身就是一条不可篡改的决策轨迹。
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Iterator

LEDGER_SCHEMA = "factor-ledger-v1"


@dataclass
class TrialRecord:
    experiment_id: str  # 稳定 ID + 代码版本 + 数据版本 + 配置 hash
    hypothesis: str  # 这次只检验哪一个边际假设
    factor_family: str  # 因子族 / 参照系 / 归一化 / 采样时钟
    search_space: dict[str, Any]  # 染色体维度 / 参数边界 / 离散连续类型
    random_seed: dict[str, Any]  # init / crossover / mutation / sampling seed
    splits: dict[str, Any]  # IS/OOS/stress/CPCV/CSCV 切分 + freeze 时间
    cost_model: dict[str, Any]  # fee / slippage / turnover / 延迟 / 资金约束
    all_trials: dict[str, Any]  # 成功 / 失败 / 超时 / 被负控打掉的 trial 计数
    promotion_decision: str  # 晋级 / 搁置 / 淘汰 及原因
    ts_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    schema: str = LEDGER_SCHEMA


def append_record(path: str, rec: TrialRecord) -> None:
    """把一条记录以 JSON Lines 追加到 path（不存在则创建）。"""
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(asdict(rec), ensure_ascii=False, sort_keys=True))
        fh.write("\n")


def read_records(path: str) -> Iterator[dict[str, Any]]:
    """按写入顺序逐条读出（跳过空行）。"""
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)
