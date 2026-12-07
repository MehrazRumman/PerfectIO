"""Internal kernel trap protocol: checkpoint, wait, and reschedule (CEP-003 §8.3)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from perfectio._core.outcomes import Outcome
    from perfectio._core.task import TaskControlBlock
    from perfectio._core.waits import AbortFn


class _CheckpointTrap:
    __slots__ = ()

    def __repr__(self) -> str:
        return "<PerfectIO checkpoint trap>"


_CHECKPOINT = _CheckpointTrap()


class _Checkpoint:
    __slots__ = ()

    def __await__(self):
        yield _CHECKPOINT
        return None


def checkpoint() -> _Checkpoint:
    """Cooperatively yield execution to the PerfectIO scheduler."""
    return _Checkpoint()


def is_checkpoint_trap(value: object) -> bool:
    return value is _CHECKPOINT


class _WaitTrap:
    """Awaitable trap that suspends the calling task until rescheduled."""

    __slots__ = ("abort_fn",)

    def __init__(self, abort_fn: AbortFn) -> None:
        if not callable(abort_fn):
            raise TypeError("wait() expects a callable abort_fn")
        self.abort_fn = abort_fn

    def __await__(self):
        return (yield self)

    def __repr__(self) -> str:
        return f"<PerfectIO wait trap abort_fn={self.abort_fn!r}>"


def wait(abort_fn: AbortFn) -> _WaitTrap:
    """Suspend the current task until rescheduled.

    If cancelled while waiting, the kernel calls ``abort_fn(raise_cancel)``,
    which must return ``Abort.SUCCEEDED`` (cleaned up) or ``Abort.FAILED``.
    """
    return _WaitTrap(abort_fn)


def is_wait_trap(value: object) -> bool:
    return isinstance(value, _WaitTrap)


class _RescheduleTrap:
    """Awaitable trap that idempotently wakes a WAITING task with an outcome."""

    __slots__ = ("task", "outcome", "generation")

    def __init__(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
    ) -> None:
        self.task = task
        self.outcome = outcome
        self.generation = generation

    def __await__(self) -> Any:
        return (yield self)

    def __repr__(self) -> str:
        return f"<PerfectIO reschedule trap task={self.task.id!r}>"


def reschedule(
    task: TaskControlBlock,
    outcome: Outcome | None = None,
    *,
    generation: int | None = None,
) -> _RescheduleTrap:
    """Make a WAITING task runnable with an optional Outcome."""
    return _RescheduleTrap(task, outcome, generation=generation)


def is_reschedule_trap(value: object) -> bool:
    return isinstance(value, _RescheduleTrap)
