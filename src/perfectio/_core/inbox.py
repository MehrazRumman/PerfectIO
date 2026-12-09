"""Thread-safe kernel inbox (CEP-003 §11.7).

Each kernel is owned by exactly one thread. Every other thread, and every
host-loop callback, reaches the kernel only by appending to its inbox and
then calling the wakeup hook. The kernel drains the inbox on its owner
thread at the start of each ``run_until_idle()``, so external notifications
can never interleave inside a task step.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from perfectio._core.outcomes import Outcome
    from perfectio._core.task import TaskControlBlock


class _RescheduleItem:
    """A cross-thread request to reschedule a waiting task."""

    __slots__ = ("generation", "on_drain", "outcome", "task")

    def __init__(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None,
        generation: int | None,
        on_drain: Callable[[], None] | None,
    ) -> None:
        self.task = task
        self.outcome = outcome
        self.generation = generation
        self.on_drain = on_drain


class Inbox:
    """FIFO of cross-thread items; ``put`` is safe to call from any thread."""

    __slots__ = ("_items",)

    def __init__(self) -> None:
        # deque.append/popleft are atomic, so no extra lock is needed.
        self._items: deque[_RescheduleItem | Callable[[], Any]] = deque()

    def __len__(self) -> int:
        return len(self._items)

    def put_reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
        on_drain: Callable[[], None] | None = None,
    ) -> None:
        self._items.append(_RescheduleItem(task, outcome, generation, on_drain))

    def put_callback(self, fn: Callable[[], Any]) -> None:
        if not callable(fn):
            raise TypeError("submit_callback() expects a callable")
        self._items.append(fn)

    def pop(self) -> _RescheduleItem | Callable[[], Any] | None:
        """Remove and return the oldest item, or None when empty."""
        try:
            return self._items.popleft()
        except IndexError:
            return None
