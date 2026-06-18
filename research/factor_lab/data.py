"""
data.py — 读 cmd/bars-export 导出的 OHLCV CSV，供 factor lab 因子计算。

只用 numpy + stdlib（research venv 无 pandas / scipy）。读路径与引擎一致：
列 = open_time_ms,open,high,low,close,volume，按 open_time 严格升序。

gap 政策：cmd/bars-export 不发 gap 标记（data.LoadKLines 在 loader 层 IsGap
统一 false），因此这里按 open_time 间隔**离线自检**：相邻 bar 的 open_time 差
≠ 标称 interval_ms 即视为该 bar 前存在缺口。因子计算遇 gap 应断开窗口、不跨缺口
求导（§8.2 的因果求导约束 + §6.6 one-bar-delay / no-fake-trades 纪律）。
"""

from __future__ import annotations

import csv
from dataclasses import dataclass

import numpy as np

_COLS = ("open_time_ms", "open", "high", "low", "close", "volume")


@dataclass(frozen=True)
class Bars:
    open_time_ms: np.ndarray  # int64, 严格升序
    open: np.ndarray  # float64
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    def __len__(self) -> int:
        return len(self.open_time_ms)


def load_bars(path: str) -> Bars:
    """读 bars-export CSV → Bars。校验表头与 open_time 严格升序。"""
    times: list[int] = []
    cols: list[list[float]] = [[], [], [], [], []]  # open/high/low/close/volume
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        if tuple(header) != _COLS:
            raise ValueError(f"unexpected header {header!r}, want {list(_COLS)!r}")
        for row in reader:
            times.append(int(row[0]))
            for j in range(5):
                cols[j].append(float(row[1 + j]))
    t = np.asarray(times, dtype=np.int64)
    if len(t) > 1 and np.any(np.diff(t) <= 0):
        raise ValueError("open_time not strictly ascending")
    o, h, lo, c, v = (np.asarray(cols[j], dtype=np.float64) for j in range(5))
    return Bars(t, o, h, lo, c, v)


def detect_gaps(open_time_ms: np.ndarray, interval_ms: int) -> np.ndarray:
    """返回布尔数组 is_gap：is_gap[i]=True 表示 bar i 紧跟一个缺口
    （open_time[i] - open_time[i-1] != interval_ms）。第 0 根恒为 False。"""
    is_gap = np.zeros(len(open_time_ms), dtype=bool)
    if len(open_time_ms) > 1:
        is_gap[1:] = np.diff(open_time_ms) != interval_ms
    return is_gap


def log_price(close: np.ndarray) -> np.ndarray:
    """对数价格 x_t = ln(p_t)（§7.1：消除价格水平漂移的标准变换）。"""
    return np.log(close)


def reverse_gap_mask(is_gap: np.ndarray) -> np.ndarray:
    """把 is_gap 映射到**时间反向**后的序列（reversed_time 负控用）。

    语义 is_gap[i] = bar i **前**有缺口。时间反转后，原来"i 前"的缺口落到相邻 bar 的
    **另一侧** → 不是简单的 is_gap[::-1]（那样会错位一格、把恒 False 的首根 gap 丢到尾部）。
    正确映射：rev[0]=False，rev[j]=is_gap[N−j]（j≥1）。

    例：is_gap=[F,F,T,F]（bar2 前有缺口）→ 反向序列 bar 顺序 [3,2,1,0]，缺口落在反向
    位置 1 与 2 之间 → rev=[F,F,T,F]（rev[2]=True）；而 is_gap[::-1]=[F,T,F,F] 是错的。
    """
    n = len(is_gap)
    rev = np.zeros(n, dtype=bool)
    if n > 1:
        rev[1:] = is_gap[:0:-1]
    return rev
