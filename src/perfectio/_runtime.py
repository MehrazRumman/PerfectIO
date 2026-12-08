"""Minimal native runtime entry point for the Phase 2/3 kernel loop."""

from __future__ import annotations

from inspect import iscoroutine
import time
from typing import Any, Coroutine

from perfectio._cancellation.clock import Clock, MonotonicClock
from perfectio._core.kernel import Kernel
from perfectio._scheduler.fifo import FIFOReadyQueue

# Cap per-wait OS sleep (1 day) so huge finite deadlines do not overflow C time_t.
_MAX_IDLE_SLEEP_SECONDS = 86400.0


class Runtime:
    """Owns a Kernel, Scheduler, and native idle-wait loop."""

    __slots__ = ("kernel",)

    def __init__(self, *, clock: Clock | None = None) -> None:
        self.kernel = Kernel(
            self,
            FIFOReadyQueue(),
            MonotonicClock() if clock is None else clock,
        )

    def _wait_until(self, next_deadline: float | None) -> None:
        """Sleep until ``next_deadline`` or fail when no deadline can wake the root."""
        if next_deadline is None:
            raise RuntimeError("runtime became idle while root task was unfinished")
        delay = next_deadline - self.kernel.clock.current_time()
        if delay <= 0:
            return
        if not isinstance(self.kernel.clock, MonotonicClock):
            raise RuntimeError(
                "runtime cannot sleep on a custom clock without auto-jump"
            )
        time.sleep(min(delay, _MAX_IDLE_SLEEP_SECONDS))

    def run(self, main: Coroutine[Any, Any, Any], *, name: str | None = None) -> Any:
        if not iscoroutine(main):
            raise TypeError("Runtime.run() expects a native coroutine object")
        root = self.kernel._spawn(main, name=name or "perfectio.root")
        while not root.state.terminal or len(self.kernel.scheduler):
            idle = self.kernel.run_until_idle()
            if not idle.runnable and not root.state.terminal:
                self._wait_until(idle.next_deadline)
        if root.exception is not None:
            raise root.exception
        return root.result


def run(
    main: Coroutine[Any, Any, Any],
    *,
    name: str | None = None,
    clock: Clock | None = None,
) -> Any:
    """Run one root coroutine using PerfectIO's own kernel and scheduler."""
    return Runtime(clock=clock).run(main, name=name)
