"""Synchronization helpers for deterministic race tests (CEP-003 §23.1)."""

from __future__ import annotations

from collections.abc import Callable

from perfectio._cancellation.exceptions import Abort
from perfectio._core.context import _current_kernel, _current_task
from perfectio._core.timers import _parse_real
from perfectio._core.traps import wait
from perfectio._core.waker import Waker


async def wait_all_tasks_blocked(cushion: float = 0.0) -> None:
    """Return once every other task is blocked, and has been for ``cushion``.

    "Blocked" means no task is runnable: every other live task is waiting on
    a timer, an event, I/O or another wait. ``cushion`` is measured on the
    kernel clock. With several callers, the one with the smallest cushion
    wakes first; ties go to the earliest caller.
    """
    cushion_f = _parse_real(cushion, "cushion")
    if cushion_f < 0:
        raise ValueError("cushion must be non-negative")

    task = _current_task.get()
    kernel = _current_kernel.get()
    if task is None or kernel is None:
        raise RuntimeError(
            "wait_all_tasks_blocked() must be called inside a running PerfectIO task"
        )

    # _suspend_task() increments task.generation by 1 right after wait() yields.
    waker = Waker(kernel, task, task.generation + 1)
    waiter = kernel._add_blocked_waiter(cushion_f, waker)

    def _abort(_raise_cancel: Callable[[], BaseException]) -> Abort:
        kernel._remove_blocked_waiter(waiter)
        return Abort.SUCCEEDED

    try:
        await wait(_abort)
    finally:
        kernel._remove_blocked_waiter(waiter)
