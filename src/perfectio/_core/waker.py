"""Generation-pinned, weakref-backed waker handles (CEP-003 §11.4)."""

from __future__ import annotations

from typing import Protocol
import weakref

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
