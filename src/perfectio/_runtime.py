"""Minimal native runtime entry point for the Phase 2/3 kernel loop."""

from __future__ import annotations

from inspect import iscoroutine
import time
from typing import Any, Coroutine

from perfectio._cancellation.clock import Clock, MonotonicClock
from perfectio._core.kernel import Kernel
from perfectio._scheduler.fifo import FIFOReadyQueue
from perfectio._scheduler.seeded import SeededReadyQueue

# Cap per-wait OS sleep (1 day) so huge finite deadlines do not overflow C time_t.
_MAX_IDLE_SLEEP_SECONDS = 86400.0


class Runtime:
    """Owns a Kernel, Scheduler, and native idle-wait loop."""

    __slots__ = ("kernel",)

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        schedule_seed: int | None = None,
    ) -> None:
        # schedule_seed enables seeded batch perturbation (CEP-003 §23.1).
        scheduler = (
            FIFOReadyQueue()
            if schedule_seed is None
            else SeededReadyQueue(schedule_seed)
        )
        self.kernel = Kernel(
            self,
            scheduler,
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
    schedule_seed: int | None = None,
) -> Any:
    """Run one root coroutine using PerfectIO's own kernel and scheduler.

    Pass ``schedule_seed`` to shuffle each scheduling batch with a seeded RNG,
    so tests can check that they do not depend on FIFO order.
    """
    return Runtime(clock=clock, schedule_seed=schedule_seed).run(main, name=name)
