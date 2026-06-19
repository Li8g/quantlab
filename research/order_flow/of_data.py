"""of_data.py — 读 fetch_archives.py 导出的 order-flow 扩展 CSV。"""

from __future__ import annotations

import csv
from dataclasses import dataclass

import numpy as np

_COLS = ("open_time_ms", "close", "volume", "taker_buy_base")


@dataclass(frozen=True)
class OFBars:
    open_time_ms: np.ndarray  # int64, 升序
    close: np.ndarray
    volume: np.ndarray
    taker_buy_base: np.ndarray

    def __len__(self) -> int:
        return len(self.open_time_ms)


def load_of(path: str) -> OFBars:
    times: list[int] = []
    cols: list[list[float]] = [[], [], []]  # close/volume/taker_buy_base
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        if tuple(header) != _COLS:
            raise ValueError(f"unexpected header {header!r}, want {list(_COLS)!r}")
        for row in reader:
            times.append(int(row[0]))
            for j in range(3):
                cols[j].append(float(row[1 + j]))
    t = np.asarray(times, dtype=np.int64)
    if len(t) > 1 and np.any(np.diff(t) <= 0):
        raise ValueError("open_time not strictly ascending")
    c, v, tb = (np.asarray(cols[j], dtype=np.float64) for j in range(3))
    return OFBars(t, c, v, tb)
