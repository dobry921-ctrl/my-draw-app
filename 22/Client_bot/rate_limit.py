"""Простые rate-limit'ы в памяти процесса."""
from __future__ import annotations

import time
from collections import defaultdict

_last: dict[str, float] = {}
_counters: dict[str, list[float]] = defaultdict(list)


def allow(key: str, min_interval_sec: float) -> bool:
    now = time.time()
    prev = _last.get(key, 0.0)
    if now - prev < min_interval_sec:
        return False
    _last[key] = now
    return True


def seconds_left(key: str, min_interval_sec: float) -> float:
    now = time.time()
    prev = _last.get(key, 0.0)
    left = min_interval_sec - (now - prev)
    return max(0.0, left)


def allow_burst(key: str, max_count: int, window_sec: float) -> bool:
    now = time.time()
    arr = _counters[key]
    cutoff = now - window_sec
    arr[:] = [t for t in arr if t >= cutoff]
    if len(arr) >= max_count:
        return False
    arr.append(now)
    return True
