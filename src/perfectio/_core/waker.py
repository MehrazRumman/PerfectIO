"""Generation-pinned, weakref-backed waker handles (CEP-003 §11.4)."""

from __future__ import annotations

import threading
import weakref
from collections.abc import Callable
from typing import Protocol

from perfectio._core.outcomes import Outcome
from perfectio._core.task import TaskControlBlock


class _Rescheduler(Protocol):
    """Minimal Kernel subset needed by Waker, keeping _core imports acyclic."""

    def reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
    ) -> bool: ...


class Waker:
    """Idempotent, generation-pinned handle to reschedule a WAITING task."""

    __slots__ = ("_rescheduler", "_task_ref", "_generation")

    def __init__(
        self,
        rescheduler: _Rescheduler,
        task: TaskControlBlock,
        generation: int,
    ) -> None:
        self._rescheduler = rescheduler
        # Weakref prevents stale wakers from pinning finished TCBs in memory.
        self._task_ref = weakref.ref(task)
        self._generation = generation

    def wake(self, outcome: Outcome | None = None) -> bool:
        """Reschedule the target task if still waiting on this generation."""
        task = self._task_ref()
        if task is None:
            return False
        return self._rescheduler.reschedule(
            task, outcome, generation=self._generation
        )

    def __call__(self, outcome: Outcome | None = None) -> bool:
        return self.wake(outcome)


class _ThreadsafeRescheduler(Protocol):
    """Minimal Kernel subset needed by ThreadsafeWaker."""

    def _post_reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None,
        generation: int | None,
        on_drain: Callable[[], None] | None,
    ) -> None: ...


class ThreadsafeWaker:
    """One-shot waker that any thread may call (CEP-003 §11.4, §11.7).

    Create it on the kernel's owner thread with
    ``Kernel.create_threadsafe_waker()``. While it is outstanding the kernel
    counts it as pending external work, so an idle runtime waits for it
    instead of reporting a deadlock. Only the first ``wake()`` posts a
    request; later calls return False.
    """

    __slots__ = ("_generation", "_kernel", "_lock", "_on_drain", "_task", "_used")

    def __init__(
        self,
        kernel: _ThreadsafeRescheduler,
        task: TaskControlBlock,
        generation: int,
        on_drain: Callable[[], None],
    ) -> None:
        self._kernel = kernel
        # Strong ref: the TCB must survive until the owner thread drains the wake.
        self._task: TaskControlBlock | None = task
        self._generation = generation
        self._on_drain = on_drain
        self._lock = threading.Lock()
        self._used = False

    def wake(self, outcome: Outcome | None = None) -> bool:
        """Post a reschedule for the target task; return False if already used."""
        with self._lock:
            if self._used:
                return False
            self._used = True
            task = self._task
            self._task = None
        self._kernel._post_reschedule(task, outcome, self._generation, self._on_drain)
        return True

    def __call__(self, outcome: Outcome | None = None) -> bool:
        return self.wake(outcome)
