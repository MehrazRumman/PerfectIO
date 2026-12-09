"""Independent, single-threaded, cooperatively scheduled coroutine kernel."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import Context, copy_context
from dataclasses import dataclass
from inspect import iscoroutine
import threading
from typing import Any, Coroutine

from perfectio._cancellation.clock import Clock
from perfectio._core.context import _current_kernel, _current_runtime, _current_task
from perfectio._core.inbox import Inbox, _RescheduleItem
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
from perfectio._core.waker import ThreadsafeWaker, Waker
from perfectio._scheduler.protocol import Scheduler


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
        "inbox",
        "wakeup",
        "owner_thread",
        "_external_waiters",
        "tasks",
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
        self.inbox = Inbox()
        # Thread-safe hook the driver or runtime installs to interrupt an idle wait.
        self.wakeup: Callable[[], None] | None = None
        # Single-owner-thread rule (CEP-003 §11.7): the constructing thread owns us.
        self.owner_thread = threading.get_ident()
        # Outstanding ThreadsafeWakers; an idle runtime waits for these.
        self._external_waiters = 0
        self.tasks: dict[int, TaskControlBlock] = {}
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

    def reschedule_threadsafe(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None = None,
        *,
        generation: int | None = None,
    ) -> None:
        """Ask the owner thread to reschedule ``task``; safe from any thread.

        The request is applied when the kernel next drains its inbox, with
        the same idempotent, generation-checked rules as ``reschedule()``.
        """
        self._post_reschedule(task, outcome, generation, None)

    def _post_reschedule(
        self,
        task: TaskControlBlock,
        outcome: Outcome | None,
        generation: int | None,
        on_drain: Callable[[], None] | None,
    ) -> None:
        """Queue a reschedule in the inbox and wake an idle owner thread."""
        self.inbox.put_reschedule(
            task, outcome, generation=generation, on_drain=on_drain
        )
        self._notify()

    def submit_callback(self, fn: Callable[[], Any]) -> None:
        """Run ``fn()`` on the owner thread at the next inbox drain."""
        self.inbox.put_callback(fn)
        self._notify()

    def _notify(self) -> None:
        wakeup = self.wakeup
        if wakeup is not None:
            wakeup()

    def _drain_inbox(self) -> None:
        """Apply every queued cross-thread item in FIFO order.

        Items added while draining are applied in the same drain. A callback
        that raises propagates out of run_until_idle(); it has already been
        removed, so it never runs twice.
        """
        inbox = self.inbox
        while (item := inbox.pop()) is not None:
            if isinstance(item, _RescheduleItem):
                if item.on_drain is not None:
                    item.on_drain()
                self.reschedule(item.task, item.outcome, generation=item.generation)
            else:
                item()

    @property
    def has_external_waiters(self) -> bool:
        """Whether a ThreadsafeWaker is still expected to post a wakeup."""
        return self._external_waiters > 0

    def create_threadsafe_waker(self, task: TaskControlBlock) -> ThreadsafeWaker:
        """Create a one-shot waker for ``task`` that other threads may call.

        Call it on the owner thread just before the task waits; the waker is
        pinned to that upcoming wait's generation.
        """
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError(
                "create_threadsafe_waker() must be called on the kernel's owner thread"
            )
        self._external_waiters += 1
        if task.state is TaskState.WAITING:
            generation = task.generation
        else:
            # The task is about to wait(): _suspend_task() increments generation.
            generation = task.generation + 1
        return ThreadsafeWaker(self, task, generation, self._external_waiter_done)

    def _external_waiter_done(self) -> None:
        self._external_waiters -= 1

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
        if threading.get_ident() != self.owner_thread:
            raise RuntimeError(
                "Kernel.run_until_idle() called from a thread that does not own "
                "this kernel; use reschedule_threadsafe() or submit_callback()"
            )
        if self._running:
            raise RuntimeError("Kernel.run_until_idle() is not re-entrant")
        if max_steps is not None and max_steps < 1:
            raise ValueError("max_steps must be >= 1 or None")

        self._running = True
        try:
            # Drain cross-thread work first so it joins this batch (CEP-003 §7.5).
            self._drain_inbox()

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

            return Idle(
                runnable=bool(len(self.scheduler)),
                next_deadline=self.timers.next_deadline(),
            )
        finally:
            self._running = False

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
