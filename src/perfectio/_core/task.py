"""Private task-control-block model.

The TCB is kernel-owned. Public callers receive TaskInfo snapshots instead.
"""

from __future__ import annotations

from contextvars import Context
from dataclasses import dataclass, field
from types import CoroutineType
from typing import Any, Coroutine

from .task_state import TaskState


@dataclass(slots=True, eq=False)
class TaskControlBlock:
    id: int
    name: str
    coroutine: Coroutine[Any, Any, Any]
    context: Context
    parent_id: int | None = None
    state: TaskState = TaskState.CREATED
    outcome: Any = None
    exception: BaseException | None = None
    group: Any = None
    scope: Any = None
    generation: int = 0
    queued: bool = False
    wait_registration: Any = None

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
        allowed = {
            TaskState.CREATED: {TaskState.RUNNABLE},
            TaskState.RUNNABLE: {TaskState.RUNNING},
            TaskState.RUNNING: {
                TaskState.RUNNABLE, TaskState.WAITING,
                TaskState.SUCCEEDED, TaskState.FAILED, TaskState.CANCELLED,
            },
            TaskState.WAITING: {TaskState.RUNNABLE},
        }
        if new_state not in allowed.get(self.state, set()):
            raise RuntimeError(
                f"invalid task transition: {self.state.value} -> {new_state.value}"
            )
        self.state = new_state

    def finish(self, *, value: Any = None,
               exception: BaseException | None = None) -> None:
        """Record exactly one terminal outcome from a running task."""
        if self.state is not TaskState.RUNNING:
            raise RuntimeError("only a running task can finish")
        self.outcome = value
        self.exception = exception
        from perfectio._cancellation.exceptions import Cancelled
        if exception is None:
            terminal = TaskState.SUCCEEDED
        elif isinstance(exception, Cancelled):
            terminal = TaskState.CANCELLED
        else:
            terminal = TaskState.FAILED
        self.transition(terminal)
