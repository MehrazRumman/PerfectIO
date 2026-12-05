"""Independent, single-threaded, cooperatively scheduled coroutine kernel."""
from __future__ import annotations
from dataclasses import dataclass
from contextvars import copy_context
from inspect import iscoroutine
from typing import Any, Coroutine
from perfectio._core.context import _current_runtime, _current_task
from perfectio._core.task import TaskControlBlock
from perfectio._core.task_state import TaskState
from perfectio._core.traps import is_checkpoint_trap
from perfectio._scheduler.protocol import Scheduler


@dataclass(frozen=True, slots=True)
class Idle:
    runnable: bool
    next_deadline: float | None = None


class Kernel:
    """Owns TCBs, coroutine stepping, trap dispatch and task outcomes.

    This Phase 2 kernel intentionally supports only checkpoint. Waits, timers,
    cancellation delivery, inbox and I/O are later phases.
    """
    __slots__ = ("scheduler", "runtime", "tasks", "_next_id", "_running")
    def __init__(self, runtime: object, scheduler: Scheduler) -> None:
        self.scheduler = scheduler
        self.runtime = runtime
        self.tasks: dict[int, TaskControlBlock] = {}
        self._next_id = 1
        self._running = False

    def _spawn(self, coroutine: Coroutine[Any, Any, Any], *, name: str | None = None,
               parent_id: int | None = None, context=None) -> TaskControlBlock:
        if not iscoroutine(coroutine):
            raise TypeError("PerfectIO tasks must be native coroutine objects")
        task_id = self._next_id
        self._next_id += 1
        task = TaskControlBlock(task_id, name or f"perfectio.task-{task_id}",
                                coroutine, context if context is not None else copy_context(),
                                parent_id=parent_id)
        self.tasks[task.id] = task
        task.transition(TaskState.RUNNABLE)
        self._enqueue(task)
        return task

    def _enqueue(self, task: TaskControlBlock) -> None:
        if task.state.terminal:
            raise RuntimeError("cannot enqueue a terminal task")
        if task.state is not TaskState.RUNNABLE:
            raise RuntimeError("only RUNNABLE tasks may be enqueued")
        if task.queued:
            raise RuntimeError("task is already present in the ready queue")
        task.queued = True
        self.scheduler.enqueue(task)

    def _next_runnable(self) -> TaskControlBlock | None:
        task = self.scheduler.next()
        if task is not None:
            # Clear before stepping so a trap can re-enqueue this task.
            task.queued = False
        return task

    def run_until_idle(self, *, max_steps: int | None = None) -> Idle:
        if self._running:
            raise RuntimeError("Kernel.run_until_idle() is not re-entrant")
        if max_steps is not None and max_steps < 1:
            raise ValueError("max_steps must be >= 1 or None")
        self._running = True
        try:
            # A batch is the set of tasks runnable at its start. A task that
            # checkpoints is re-enqueued for the next batch, never this one.
            batch_size = len(self.scheduler)
            if max_steps is not None:
                batch_size = min(batch_size, max_steps)
            for _ in range(batch_size):
                task = self._next_runnable()
                if task is None:
                    break
                self._step(task)
            return Idle(runnable=bool(len(self.scheduler)), next_deadline=None)
        finally:
            self._running = False

    def _step(self, task: TaskControlBlock) -> None:
        if task.state is not TaskState.RUNNABLE:
            raise RuntimeError("scheduler returned a task that is not RUNNABLE")
        task.transition(TaskState.RUNNING)
        task_token = task.context.run(_current_task.set, task)
        runtime_token = task.context.run(_current_runtime.set, self.runtime)
        try:
            try:
                if task.throw_exception is not None:
                    exc = task.throw_exception
                    task.throw_exception = None
                    yielded = task.context.run(task.coroutine.throw, exc)
                else:
                    value = task.send_value
                    task.send_value = None
                    yielded = task.context.run(task.coroutine.send, value)
            except StopIteration as stop:
                task.finish(result=stop.value)
                return
            except BaseException as exc:
                task.finish(exception=exc)
                return
            if is_checkpoint_trap(yielded):
                task.transition(TaskState.RUNNABLE)
                self._enqueue(task)
                return
            kind = type(yielded).__name__
            error = TypeError(
                f"task {task.name!r} yielded a foreign or invalid awaitable value "
                f"({kind}). PerfectIO tasks may only yield supported kernel traps; "
                "use a future explicit adapter for foreign awaitables."
            )
            task.throw_exception = error
            task.transition(TaskState.RUNNABLE)
            self._enqueue(task)
        finally:
            task.context.run(_current_task.reset, task_token)
            task.context.run(_current_runtime.reset, runtime_token)
