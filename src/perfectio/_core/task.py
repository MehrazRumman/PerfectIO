"""Private task-control-block model.

The TCB is kernel-owned. Public callers receive TaskInfo snapshots instead.
"""

from __future__ import annotations

from contextvars import Context
from dataclasses import dataclass
from typing import Any, Coroutine

from .exceptions import Cancelled
from .task_state import TaskState
from .waits import WaitRegistration

# Prebuilt at import time to avoid allocating 1 dict + 4 sets on every transition() call.
_EMPTY_TRANSITIONS: frozenset[TaskState] = frozenset()
_ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.CREATED: frozenset({TaskState.RUNNABLE}),
    TaskState.RUNNABLE: frozenset({TaskState.RUNNING}),
    TaskState.RUNNING: frozenset({
        TaskState.RUNNABLE,
        TaskState.WAITING,
        TaskState.SUCCEEDED,
        TaskState.FAILED,
        TaskState.CANCELLED,
    }),
    TaskState.WAITING: frozenset({TaskState.RUNNABLE}),
}


@dataclass(slots=True, eq=False, weakref_slot=True)
class TaskControlBlock:
    id: int
    name: str
    coroutine: Coroutine[Any, Any, Any]
    context: Context
    parent_id: int | None = None
    state: TaskState = TaskState.CREATED

    # Scheduling and coroutine stepping
    queued: bool = False
    started: bool = False
    send_value: Any = None
    throw_exception: BaseException | None = None

    # Ownership, cancellation and waits
    group: Any = None
    scope: Any = None
    generation: int = 0
    wait_registration: WaitRegistration | None = None

    # Terminal outcome
    result: Any = None
    exception: BaseException | None = None

    def transition(self, new_state: TaskState) -> None:
        """Apply a guarded lifecycle transition.

        The kernel remains the sole authority that should call this method.
        """
        if self.state.terminal:
            raise RuntimeError(
                f"terminal task {self.id} cannot transition from {self.state.value}"
            )
        if new_state is self.state:
            return
        if new_state not in _ALLOWED_TRANSITIONS.get(self.state, _EMPTY_TRANSITIONS):
            raise RuntimeError(
                f"invalid task transition: {self.state.value} -> {new_state.value}"
            )
        self.state = new_state

    def finish(self, *, result: Any = None,
               exception: BaseException | None = None) -> None:
        """Record exactly one terminal outcome from a running task."""
        if self.state is not TaskState.RUNNING:
            raise RuntimeError("only a running task can finish")
        self.result = result
        self.exception = exception
        if exception is None:
            terminal = TaskState.SUCCEEDED
        elif isinstance(exception, Cancelled):
            terminal = TaskState.CANCELLED
        else:
            terminal = TaskState.FAILED
        self.transition(terminal)