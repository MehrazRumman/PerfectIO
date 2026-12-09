"""Minimal kernel/scheduler contract per CEP-003 §10.2."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from perfectio._core.task import TaskControlBlock


@runtime_checkable
class Scheduler(Protocol):
    """Scheduling policy contract for selecting runnable tasks.

    Implementations select tasks and never execute them or mutate task state,
    ``queued`` flags, ownership, cancellation state, or outcomes.

    A scheduler may also define an optional ``begin_batch()`` method. The
    kernel calls it once at the start of each ``run_until_idle()`` batch,
    after due timers fire and before the batch size is fixed. It is not part
    of this Protocol so that minimal schedulers stay valid without it.
    """

    def enqueue(self, task: TaskControlBlock) -> None:
        """Add a RUNNABLE, non-queued task (validated by Kernel) to the ready set."""
        ...

    def next(self) -> TaskControlBlock | None:
        """Pop and return the next task to run, or None when empty."""
        ...

    def __len__(self) -> int:
        """Return the number of currently queued tasks."""
        ...
