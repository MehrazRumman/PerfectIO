"""Monotonic clock abstraction used by deadline logic."""

import time
from typing import Protocol


class Clock(Protocol):
    def current_time(self) -> float: ...


class MonotonicClock:
    __slots__ = ()

    def current_time(self) -> float:
        return time.monotonic()
