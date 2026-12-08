"""Kernel-owned min-heap timers and cooperative sleep (CEP-003 §12)."""

from __future__ import annotations

from collections.abc import Callable
import heapq
import math
from typing import Any, Protocol

from perfectio._cancellation.exceptions import Abort
from perfectio._core.context import _current_kernel, _current_task
from perfectio._core.outcomes import Outcome
from perfectio._core.task import TaskControlBlock
from perfectio._core.traps import checkpoint, wait
from perfectio._core.waker import Waker

# Zero-arg wakeup/expiry callback; return value (e.g. Waker.wake bool) is ignored.
type TimerCallback = Callable[[], Any]


class _TimerKernel(Protocol):
    """Minimal Kernel interface used by sleep(), keeping _core imports acyclic."""

    clock: Any
    timers: TimerHeap

    def reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
    ) -> bool: ...


def _parse_real(value: float, name: str) -> float:
    """Validate that ``value`` is a non-bool, non-NaN real fitting in float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a real number")
    try:
        parsed = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} overflows float range") from exc
    if math.isnan(parsed):
        raise ValueError(f"{name} cannot be NaN")
    return parsed


class TimerHandle:
    """Cancellable handle for one scheduled timer entry."""

    __slots__ = ("deadline", "callback", "cancelled", "_heap")

    def __init__(
        self,
        deadline: float,
        callback: TimerCallback,
        heap: TimerHeap,
    ) -> None:
        self.deadline = deadline
        self.callback: TimerCallback | None = callback
        self.cancelled = False
        self._heap: TimerHeap | None = heap

    def cancel(self) -> None:
        """Cancel this timer lazily in O(1) and release its callback."""
        if self.cancelled:
            return
        self.cancelled = True
        self.callback = None
        heap = self._heap
        if heap is not None:
            self._heap = None
            heap._on_cancel()


class TimerHeap:
    """Min-heap deadline queue with lazy deletion and FIFO tie-breaking."""

    __slots__ = ("_heap", "_seq", "_live_count")

    def __init__(self) -> None:
        self._heap: list[tuple[float, int, TimerHandle]] = []
        self._seq = 0
        self._live_count = 0

    def __len__(self) -> int:
        return self._live_count

    def schedule(self, deadline: float, callback: TimerCallback) -> TimerHandle:
        """Schedule a callback to run once ``now >= deadline``."""
        deadline_f = _parse_real(deadline, "timer deadline")
        if not callable(callback):
            raise TypeError("timer callback must be callable")

        handle = TimerHandle(deadline_f, callback, self)
        seq = self._seq
        self._seq = seq + 1
        self._live_count += 1
        heapq.heappush(self._heap, (deadline_f, seq, handle))
        return handle

    def _on_cancel(self) -> None:
        """Track live timer count and compact dead entries when empty or sparse."""
        self._live_count -= 1
        if self._live_count == 0:
            self._heap.clear()
        elif len(self._heap) > 64 and self._live_count * 4 <= len(self._heap):
            # Reclaim cancelled handles buried behind an active earlier timer.
            self._heap = [item for item in self._heap if not item[2].cancelled]
            heapq.heapify(self._heap)

    def _prune_top(self) -> None:
        """Discard cancelled entries at the top of the heap."""
        heap = self._heap
        while heap and heap[0][2].cancelled:
            heapq.heappop(heap)

    def next_deadline(self) -> float | None:
        """Return the earliest live timer deadline, or None if no timers remain."""
        self._prune_top()
        if not self._heap:
            return None
        return self._heap[0][0]

    def fire_due(self, now: float) -> int:
        """Pop and invoke all live timers with ``deadline <= now``."""
        fired = 0
        while self._heap:
            deadline, _, handle = self._heap[0]
            if handle.cancelled:
                heapq.heappop(self._heap)
                continue
            if deadline > now:
                break
            heapq.heappop(self._heap)
            self._live_count -= 1
            callback = handle.callback
            handle.callback = None
            handle._heap = None
            if callback is not None:
                callback()
            fired += 1
        if self._live_count == 0 and self._heap:
            self._heap.clear()
        return fired


def _forever_abort(_raise_cancel: Callable[[], BaseException]) -> Abort:
    return Abort.SUCCEEDED


async def sleep(seconds: float) -> None:
    """Pause the current task for at least ``seconds``."""
    duration = _parse_real(seconds, "sleep() duration")
    if duration < 0:
        raise ValueError("sleep() duration must be non-negative")

    task = _current_task.get()
    kernel: _TimerKernel | None = _current_kernel.get()
    if task is None or kernel is None:
        raise RuntimeError("sleep() must be called inside a running PerfectIO task")

    if duration == 0:
        await checkpoint()
        return
    if math.isinf(duration):
        await wait(_forever_abort)
        return

    deadline = kernel.clock.current_time() + duration
    # _suspend_task() increments task.generation by 1 right after wait() yields.
    waker = Waker(kernel, task, task.generation + 1)
    handle = kernel.timers.schedule(deadline, waker.wake)

    def _abort(_raise_cancel: Callable[[], BaseException]) -> Abort:
        handle.cancel()
        return Abort.SUCCEEDED

    try:
        await wait(_abort)
    finally:
        # Ensure cancellation or early unwind drops the timer and waker promptly.
        handle.cancel()
