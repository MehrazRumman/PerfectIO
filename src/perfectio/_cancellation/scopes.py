"""Cancellation-scope state and lexical ownership rules.

Kernel delivery and timer registration are intentionally injected through
small private callbacks. This module defines scope semantics, not scheduling.
"""

from __future__ import annotations

from typing import Callable

from perfectio._core.context import current_task_tcb
from .clock import Clock, MonotonicClock
from .exceptions import Cancelled


class CancelScope:
    """Lexically nested, task-owned cancellation scope.

    The runtime/kernel supplies ``clock`` and ``on_change``. ``on_change`` is
    called when cancellation visibility may have changed so the kernel can
    recompute affected tasks' ``cancel_pending`` flags and abort waits.
    """

    __slots__ = (
        "_deadline", "_shield", "_cancel_called", "cancelled_caught",
        "parent", "_task", "_clock", "_on_change", "_entered",
    )

    def __init__(
        self,
        *,
        deadline: float = float("inf"),
        shield: bool = False,
        clock: Clock | None = None,
        on_change: Callable[["CancelScope"], None] | None = None,
    ) -> None:
        self.deadline = float(deadline)
        self.shield = bool(shield)
        self._cancel_called = False
        self.cancelled_caught = False
        self.parent: CancelScope | None = None
        self._task = None
        self._clock = clock or MonotonicClock()
        self._on_change = on_change
        self._entered = False

    def _expire_if_due(self) -> None:
        if (
            not self._cancel_called
            and self._deadline != float("inf")
            and self._clock.current_time() >= self._deadline
        ):
            self._cancel_called = True
            self._notify_change()

    def _notify_change(self) -> None:
        if self._on_change is not None:
            self._on_change(self)

    @property
    def cancel_called(self) -> bool:
        self._expire_if_due()
        return self._cancel_called

    def cancel(self) -> None:
        """Idempotently request cancellation of this scope."""
        if not self.cancel_called:
            self._cancel_called = True
            self._notify_change()

    @property
    def deadline(self) -> float:
        self._expire_if_due()
        return self._deadline

    @deadline.setter
    def deadline(self, value: float) -> None:
        self._deadline = float(value)
        if hasattr(self, "_entered") and self._entered:
            self._expire_if_due()
            self._notify_change()

    @property
    def shield(self) -> bool:
        return self._shield

    @shield.setter
    def shield(self, value: bool) -> None:
        self._shield = bool(value)
        if hasattr(self, "_entered") and self._entered:
            self._notify_change()

    def __enter__(self) -> "CancelScope":
        task = current_task_tcb()
        if task is None:
            raise RuntimeError("CancelScope must be entered from a PerfectIO task")
        if self._entered:
            raise RuntimeError("CancelScope instances cannot be re-entered")
        self._expire_if_due()
        self._task = task
        self.parent = task.scope
        task.scope = self
        self._entered = True
        self._notify_change()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        task = current_task_tcb()
        if task is not self._task:
            raise RuntimeError("CancelScope must be exited by the task that entered it")
        if not self._entered or task.scope is not self:
            raise RuntimeError("CancelScope instances must exit in LIFO order")

        self._expire_if_due()
        suppress = False
        if isinstance(exc, Cancelled) and self._catches_cancelled():
            self.cancelled_caught = True
            suppress = True

        task.scope = self.parent
        self._entered = False
        self._notify_change()
        return suppress

    def _catches_cancelled(self) -> bool:
        """CEP-002 §5.4 attribution rule, evaluated at scope exit."""
        self._expire_if_due()
        if not self.cancel_called:
            return False
        if self.shield:
            return True
        return not cancel_pending_from(self.parent)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(deadline={self.deadline!r}, "
            f"shield={self.shield!r}, cancel_called={self.cancel_called!r})"
        )


def cancel_pending_from(scope: CancelScope | None) -> bool:
    """Whether a cancelled scope is visible walking outward from ``scope``."""
    current = scope
    while current is not None:
        current._expire_if_due()
        if current.cancel_called:
            return True
        if current.shield:
            return False
        current = current.parent
    return False


def task_cancel_pending(task=None) -> bool:
    """Compute whether cancellation is deliverable for a task right now."""
    if task is None:
        task = current_task_tcb()
    if task is None:
        return False
    scope = task.scope
    if scope is None:
        return False
    scope._expire_if_due()
    if scope.cancel_called:
        return True
    if scope.shield:
        return False
    return cancel_pending_from(scope.parent)


def current_effective_deadline() -> float:
    """Return the earliest applicable deadline, respecting shields."""
    task = current_task_tcb()
    if task is None:
        return float("inf")
    scope = task.scope
    result = float("inf")
    while scope is not None:
        scope._expire_if_due()
        result = min(result, scope.deadline)
        if scope.shield:
            break
        scope = scope.parent
    return result
