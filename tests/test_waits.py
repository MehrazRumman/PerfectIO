"""Unit tests for WaitRegistration, Waker, and wait/reschedule traps."""

import gc
import weakref

import pytest

from perfectio import Cancelled, TaskState, checkpoint
from perfectio._cancellation.clock import MonotonicClock
from perfectio._cancellation.exceptions import Abort
from perfectio._core.kernel import Kernel
from perfectio._core.outcomes import Outcome
from perfectio._core.task import TaskControlBlock
from perfectio._core.traps import reschedule, wait
from perfectio._core.waits import WaitRegistration, WaitState
from perfectio._scheduler import FIFOReadyQueue


def _noop_abort(_raise_cancel) -> Abort:
    return Abort.SUCCEEDED


def _kernel() -> Kernel:
    return Kernel(
        runtime=object(), scheduler=FIFOReadyQueue(), clock=MonotonicClock()
    )


def test_wait_and_reschedule_trap_delivers_value_end_to_end():
    """Suspend a task with wait(), wake it via reschedule(), and check FIFO order."""
    kernel = _kernel()
    events: list[str] = []

    async def waiter() -> str:
        events.append("waiter:before")
        value = await wait(_noop_abort)
        events.append(f"waiter:after:{value}")
        return value

    async def waker_task(target: TaskControlBlock) -> bool:
        events.append("waker:before")
        await checkpoint()
        woke = await reschedule(target, Outcome(value="pong"))
        events.append(f"waker:after:{woke}")
        return woke

    t_waiter = kernel._spawn(waiter())
    t_waker = kernel._spawn(waker_task(t_waiter))

    idle = kernel.run_until_idle()
    assert idle.runnable is True  # t_waker hit checkpoint
    assert t_waiter.state is TaskState.WAITING
    assert t_waiter.generation == 1
    assert t_waiter.wait_registration is not None

    idle = kernel.run_until_idle()
    assert idle.runnable is True  # both t_waker and rescheduled t_waiter are runnable
    assert t_waiter.state is TaskState.RUNNABLE
    assert t_waiter.wait_registration is None

    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert t_waker.state is TaskState.SUCCEEDED
    assert t_waker.result is True
    assert t_waiter.state is TaskState.SUCCEEDED
    assert t_waiter.result == "pong"
    # FIFO order: reschedule() enqueues t_waiter before t_waker re-enqueues itself.
    assert events == [
        "waiter:before",
        "waker:before",
        "waiter:after:pong",
        "waker:after:True",
    ]


def test_reschedule_delivers_exception_at_await_wait_site():
    """Outcome(exception=...) throws at the await wait() site (catchable or fatal)."""
    kernel = _kernel()

    async def catches() -> str:
        try:
            await wait(_noop_abort)
        except ValueError as exc:
            return f"caught:{exc}"
        return "unreachable"

    async def propagates() -> None:
        await wait(_noop_abort)

    t1 = kernel._spawn(catches())
    t2 = kernel._spawn(propagates())

    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert t1.state is t2.state is TaskState.WAITING

    assert kernel.reschedule(t1, Outcome(exception=ValueError("boom"))) is True
    assert kernel.reschedule(t2, Outcome(exception=RuntimeError("fatal"))) is True

    kernel.run_until_idle()
    assert t1.state is TaskState.SUCCEEDED
    assert t1.result == "caught:boom"
    assert t2.state is TaskState.FAILED
    assert isinstance(t2.exception, RuntimeError)


def test_duplicate_wakeup_is_idempotent_and_preserves_first_outcome():
    """Second wakeups on the same wait are no-ops and never overwrite send_value."""
    kernel = _kernel()

    async def waiter() -> str:
        return await wait(_noop_abort)

    task = kernel._spawn(waiter())
    kernel.run_until_idle()
    assert task.state is TaskState.WAITING

    waker = kernel.create_waker(task)
    assert waker(Outcome(value="first")) is True
    assert waker(Outcome(value="second")) is False
    assert kernel.reschedule(task, Outcome(value="third")) is False
    assert len(kernel.scheduler) == 1

    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert task.result == "first"


def test_stale_generation_waker_is_noop_across_multiple_waits():
    """A waker pinned to wait #1 must not wake wait #2 (ABA protection)."""
    kernel = _kernel()

    async def two_waits() -> tuple[str, str]:
        first = await wait(_noop_abort)
        second = await wait(_noop_abort)
        return first, second

    task = kernel._spawn(two_waits())
    kernel.run_until_idle()
    assert task.generation == 1
    stale_waker = kernel.create_waker(task)

    assert kernel.reschedule(task, Outcome(value="one")) is True
    kernel.run_until_idle()
    assert task.state is TaskState.WAITING
    assert task.generation == 2

    # Waker from wait #1 must not wake wait #2.
    assert stale_waker(Outcome(value="stale")) is False
    assert task.state is TaskState.WAITING
    assert task.wait_registration is not None

    fresh_waker = kernel.create_waker(task)
    assert fresh_waker(Outcome(value="two")) is True
    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert task.result == ("one", "two")


def test_reschedule_and_waker_for_reject_non_waiting_and_invalid_inputs():
    """Guards reject rescheduling/wakers on non-WAITING tasks and non-callable abort_fn."""
    kernel = _kernel()

    async def simple() -> int:
        return 1

    task = kernel._spawn(simple())
    assert kernel.reschedule(task, Outcome(value=1)) is False
    with pytest.raises(RuntimeError, match="WAITING"):
        kernel.create_waker(task)

    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert kernel.reschedule(task, Outcome(value=1)) is False

    with pytest.raises(TypeError, match="callable"):
        wait("not-callable")  # type: ignore[arg-type]


def test_waker_does_not_retain_finished_task():
    """Holding a Waker must not keep a completed TCB alive after GC."""
    kernel = _kernel()

    async def waiter() -> str:
        return await wait(_noop_abort)

    task = kernel._spawn(waiter())
    task_weak = weakref.ref(task)
    kernel.run_until_idle()

    waker = kernel.create_waker(task)
    assert waker(Outcome(value="done")) is True
    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED

    del task
    gc.collect()
    assert task_weak() is None
    assert waker(Outcome(value="late")) is False


def test_wait_registration_abort_contract_and_once_only_guarantee():
    """try_abort() runs abort_fn at most once and respects SUCCEEDED vs FAILED."""
    calls = 0

    def succeed_abort(raise_cancel) -> Abort:
        nonlocal calls
        calls += 1
        assert isinstance(raise_cancel(), Cancelled)
        return Abort.SUCCEEDED

    reg = WaitRegistration(1, succeed_abort)
    assert reg.try_abort(Cancelled) is Abort.SUCCEEDED
    assert reg.state is WaitState.ABORTED
    assert reg.consumed is True
    assert calls == 1
    # Second abort and late consume are no-ops.
    assert reg.try_abort(Cancelled) is Abort.FAILED
    assert calls == 1
    assert reg.consume(Outcome(value=None)) is False

    fail_calls = 0

    def fail_abort(_raise_cancel) -> Abort:
        nonlocal fail_calls
        fail_calls += 1
        return Abort.FAILED

    reg2 = WaitRegistration(2, fail_abort)
    assert reg2.try_abort(Cancelled) is Abort.FAILED
    assert reg2.state is WaitState.REGISTERED
    assert reg2.try_abort(Cancelled) is Abort.FAILED
    assert fail_calls == 1
    # Still active after Abort.FAILED, so consume succeeds.
    assert reg2.consume(Outcome(value="ok")) is True
    assert reg2.state is WaitState.NOTIFIED

    reg3 = WaitRegistration(3, lambda _rc: "bad")  # type: ignore[arg-type,return-value]
    with pytest.raises(TypeError, match="Abort"):
        reg3.try_abort(Cancelled)
