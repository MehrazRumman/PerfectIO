"""Runtime context established around each PerfectIO kernel task step."""

from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .kernel import Kernel
    from .task import TaskControlBlock

_current_task: ContextVar["TaskControlBlock | None"] = ContextVar(
    "perfectio_current_task", default=None
)
_current_runtime: ContextVar[object | None] = ContextVar(
    "perfectio_current_runtime", default=None
)
_current_kernel: ContextVar["Kernel | None"] = ContextVar(
    "perfectio_current_kernel", default=None
)


def current_task_tcb():
    """Private current-task accessor for kernel and cancellation internals."""
    return _current_task.get()


def current_runtime():
    """Return the current runtime identity, or None outside PerfectIO."""
    return _current_runtime.get()
