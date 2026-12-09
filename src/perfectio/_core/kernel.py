"""Independent, single-threaded, cooperatively scheduled coroutine kernel."""

from __future__ import annotations

from contextvars import Context, copy_context
from dataclasses import dataclass
from inspect import iscoroutine
from typing import Any, Coroutine

from perfectio._cancellation.clock import Clock
from perfectio._core.context import _current_kernel, _current_runtime, _current_task
from perfectio._core.outcomes import Outcome
from perfectio._core.task import TaskControlBlock
from perfectio._core.task_state import TaskState
from perfectio._core.timers import TimerHeap
from perfectio._core.traps import (
    is_checkpoint_trap,
    is_reschedule_trap,
    is_wait_trap,
)
from perfectio._core.waits import AbortFn, WaitRegistration
from perfectio._core.waker import Waker
from perfectio._scheduler.protocol import Scheduler


class _BlockedWaiter:
    """One pending wait_all_tasks_blocked() call (CEP-003 §23.1)."""

    __slots__ = ("cushion", "seq", "waker")

    def __init__(self, cushion: float, seq: int, waker: Waker) -> None:
        self.cushion = cushion
        self.seq = seq
        self.waker = waker


@dataclass(frozen=True, slots=True)
class Idle:
    """Summary returned by run_until_idle() for the outer runtime or host."""

    runnable: bool
    next_deadline: float | None = None


def _invalid_yield_error(task: TaskControlBlock, yielded: object) -> TypeError:
    """Build an actionable TypeError when a task yields an unsupported awaitable."""
    kind = type(yielded).__name__
    return TypeError(
        f"task {task.name!r} yielded a foreign or invalid awaitable value "
        f"({kind}). PerfectIO tasks may only yield supported kernel traps; "
        "use a future explicit adapter for foreign awaitables."
    )


class Kernel:
    """Owns TCBs, coroutine stepping, trap dispatch, and task outcomes."""

    __slots__ = (
        "scheduler",
        "runtime",
        "clock",
        "timers",
        "tasks",
        "_blocked_waiters",
        "_blocked_seq",
        "_idle_since",
        "_next_id",
        "_running",
    )

    def __init__(
        self,
        runtime: object,
        scheduler: Scheduler,
        clock: Clock,
    ) -> None:
        self.scheduler = scheduler
        self.runtime = runtime
        self.clock = clock
        self.timers = TimerHeap()
        self.tasks: dict[int, TaskControlBlock] = {}
        self._blocked_waiters: list[_BlockedWaiter] = []
        self._blocked_seq = 0
        # Clock time at which every task became blocked, or None while busy.
        self._idle_since: float | None = None
        self._next_id = 1
        self._running = False

    def _spawn(
        self,
        coroutine: Coroutine[Any, Any, Any],
        *,
        name: str | None = None,
        parent_id: int | None = None,
        context: Context | None = None,
    ) -> TaskControlBlock:
        """Register a new coroutine as a RUNNABLE task and enqueue it."""
        if not iscoroutine(coroutine):
            raise TypeError("PerfectIO tasks must be native coroutine objects")
        task_id = self._next_id
        self._next_id += 1
        # Isolate each task's ContextVars unless an explicit Context is provided.
        task_context = copy_context() if context is None else context
        task = TaskControlBlock(
            id=task_id,
            name=name or f"perfectio.task-{task_id}",
            coroutine=coroutine,
            context=task_context,
            parent_id=parent_id,
        )
        self.tasks[task.id] = task
        task.transition(TaskState.RUNNABLE)
        self._enqueue(task)
        return task

    def _enqueue(self, task: TaskControlBlock) -> None:
        """Validate RUNNABLE/queued invariants and hand the task to the scheduler."""
        # Kernel enforces queue invariants so custom Schedulers stay pure policy.
        if task.state.terminal:
            raise RuntimeError("cannot enqueue a terminal task")
        if task.state is not TaskState.RUNNABLE:
            raise RuntimeError("only RUNNABLE tasks may be enqueued")
        if task.queued:
            raise RuntimeError("task is already present in the ready queue")

        task.queued = True
        self.scheduler.enqueue(task)

    def reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
    ) -> bool:
        """Idempotently wake a WAITING task with an Outcome.

        Returns True if the active wait registration was consumed and the task
        became RUNNABLE, or False for non-waiting tasks or stale generations.
        """
        if task.state is not TaskState.WAITING:
            return False
        reg = task.wait_registration
        if reg is None:
            return False
        # Reject wakers bound to an earlier wait epoch (ABA protection).
        if generation is not None and reg.generation != generation:
            return False
        if reg.generation != task.generation:
            return False

        resolved = Outcome() if outcome is None else outcome
        if not reg.consume(resolved):
            return False

        task.wait_registration = None
        if resolved.exception is not None:
            task.throw_exception = resolved.exception
        else:
            task.send_value = resolved.value
        task.transition(TaskState.RUNNABLE)
        self._enqueue(task)
        return True

    def create_waker(self, task: TaskControlBlock) -> Waker:
        """Create a generation-pinned Waker for a currently WAITING task."""
        if task.state is not TaskState.WAITING or task.wait_registration is None:
            raise RuntimeError("create_waker() requires a task that is currently WAITING")
        return Waker(self, task, task.generation)

    def _next_runnable(self) -> TaskControlBlock | None:
        """Pop the next task from the scheduler and clear its queued flag."""
        task = self.scheduler.next()
        if task is not None:
            # Clear before stepping so a trap can re-enqueue this task.
            task.queued = False
        return task

    def run_until_idle(self, *, max_steps: int | None = None) -> Idle:
        """Run at most one ready-queue batch and return an Idle summary.

        Args:
            max_steps: Maximum task steps to run in this call, or None for the
                full batch. If capped early, ``Idle.runnable`` stays True so
                the caller can schedule the next turn.
        """
        if self._running:
            raise RuntimeError("Kernel.run_until_idle() is not re-entrant")
        if max_steps is not None and max_steps < 1:
            raise ValueError("max_steps must be >= 1 or None")

        self._running = True
        try:
            # Fire timers already due at entry so newly woken tasks enter this batch.
            self.timers.fire_due(self.clock.current_time())

            # A batch is the set of tasks runnable at entry; re-enqueued tasks
            # wait for the next batch so tight checkpoint loops cannot starve I/O.
            batch_size = len(self.scheduler)
            if max_steps is not None:
                batch_size = min(batch_size, max_steps)

            for _ in range(batch_size):
                task = self._next_runnable()
                if task is None:
                    break
                self._step(task)
                self._idle_since = None

            next_deadline = self.timers.next_deadline()
            if self._blocked_waiters and not len(self.scheduler):
                next_deadline = self._wake_blocked_waiter(next_deadline)

            return Idle(
                runnable=bool(len(self.scheduler)),
                next_deadline=next_deadline,
            )
        finally:
            self._running = False

    def _add_blocked_waiter(self, cushion: float, waker: Waker) -> _BlockedWaiter:
        """Register a wait_all_tasks_blocked() waiter woken once all tasks block."""
        waiter = _BlockedWaiter(cushion, self._blocked_seq, waker)
        self._blocked_seq += 1
        self._blocked_waiters.append(waiter)
        return waiter

    def _remove_blocked_waiter(self, waiter: _BlockedWaiter) -> None:
        """Forget ``waiter``; a no-op if it was already woken or removed."""
        try:
            self._blocked_waiters.remove(waiter)
        except ValueError:
            pass

    def _wake_blocked_waiter(self, next_deadline: float | None) -> float | None:
        """Wake the lowest-cushion waiter once every task has been blocked long enough.

        Called only when the ready queue is empty, which means every live task
        is WAITING. Returns the deadline the caller should wait for next.
        """
        now = self.clock.current_time()
        if self._idle_since is None:
            self._idle_since = now
        waiter = min(self._blocked_waiters, key=lambda w: (w.cushion, w.seq))
        due = self._idle_since + waiter.cushion
        if now >= due:
            self._blocked_waiters.remove(waiter)
            waiter.waker.wake()
            return next_deadline
        return due if next_deadline is None else min(next_deadline, due)

    def _step(self, task: TaskControlBlock) -> None:
        """Advance one RUNNABLE task by one trap/return/exception step."""
        # Guard against a buggy custom Scheduler returning a stale/non-runnable TCB.
        if task.state is not TaskState.RUNNABLE:
            raise RuntimeError("scheduler returned a task that is not RUNNABLE")
        task.transition(TaskState.RUNNING)
        task.started = True

        # Exit handling runs outside task.context so _current_task/_current_runtime
        # are already reset before recording outcomes or removing the task.
        try:
            yielded = task.context.run(self._resume_coroutine, task)
        except StopIteration as stop:
            self._finish_task(task, result=stop.value)
        except BaseException as exc:
            # Record task failure on the TCB rather than crashing the kernel loop.
            self._finish_task(task, exception=exc)
        else:
            self._dispatch_trap(task, yielded)

    def _dispatch_trap(self, task: TaskControlBlock, yielded: Any) -> None:
        """Route a yielded kernel trap or queue an invalid-yield TypeError."""
        if is_checkpoint_trap(yielded):
            task.transition(TaskState.RUNNABLE)
            self._enqueue(task)
            return
        if is_wait_trap(yielded):
            self._suspend_task(task, yielded.abort_fn)
            return
        if is_reschedule_trap(yielded):
            task.send_value = self.reschedule(
                yielded.task,
                yielded.outcome,
                generation=yielded.generation,
            )
            task.transition(TaskState.RUNNABLE)
            self._enqueue(task)
            return
        # Re-enqueue with throw_exception so TypeError raises at the await site.
        task.throw_exception = _invalid_yield_error(task, yielded)
        task.transition(TaskState.RUNNABLE)
        self._enqueue(task)

    def _suspend_task(self, task: TaskControlBlock, abort_fn: AbortFn) -> None:
        """Transition a running task to WAITING under a fresh wait registration."""
        task.generation += 1
        task.wait_registration = WaitRegistration(
            generation=task.generation,
            abort_fn=abort_fn,
        )
        task.transition(TaskState.WAITING)

    def _resume_coroutine(self, task: TaskControlBlock) -> Any:
        """Enter task.context, deliver pending input/error, and reset kernel context."""
        # Enter task.context once per step and reset tokens in finally so
        # kernel context never leaks out (critical in hosted event-loop modes).
        task_token = _current_task.set(task)
        runtime_token = _current_runtime.set(self.runtime)
        kernel_token = _current_kernel.set(self)
        try:
            if task.throw_exception is not None:
                # Clear before throw/send so pending inputs are never delivered twice.
                exc = task.throw_exception
                task.throw_exception = None
                return task.coroutine.throw(exc)
            value = task.send_value
            task.send_value = None
            return task.coroutine.send(value)
        finally:
            _current_kernel.reset(kernel_token)
            _current_runtime.reset(runtime_token)
            _current_task.reset(task_token)

    def _finish_task(
        self,
        task: TaskControlBlock,
        *,
        result: Any = None,
        exception: BaseException | None = None,
    ) -> None:
        """Record a task's terminal outcome and remove it from live tasks."""
        task.finish(result=result, exception=exception)
        # Keep Kernel.tasks bounded to live tasks only.
        self.tasks.pop(task.id, None)
