"""Unit tests for TimerHeap, Kernel timer integration, and sleep()."""

import gc
import math
import weakref

import pytest

from perfectio import Cancelled, Runtime, TaskState, run, sleep
from perfectio._cancellation.exceptions import Abort
from perfectio._core.kernel import Kernel
from perfectio._core.timers import TimerHeap
from perfectio._scheduler import FIFOReadyQueue


class _ManualClock:
    """Minimal deterministic Clock for unit-testing TimerHeap and Kernel."""

    __slots__ = ("_now",)

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def current_time(self) -> float:
        return self._now

    def advance(self, delta: float) -> float:
        self._now += delta
        return self._now


def _kernel(clock: _ManualClock | None = None) -> Kernel:
    return Kernel(
        runtime=object(),
        scheduler=FIFOReadyQueue(),
        clock=_ManualClock() if clock is None else clock,
    )


def test_timer_heap_orders_by_deadline_and_fifo_tie_breaks():
    """Earlier deadlines fire first, and equal deadlines fire in insertion order."""
    heap = TimerHeap()
    fired: list[str] = []

    heap.schedule(10.0, lambda: fired.append("t10"))
    heap.schedule(5.0, lambda: fired.append("t5-first"))
    heap.schedule(5.0, lambda: fired.append("t5-second"))
    heap.schedule(2.0, lambda: fired.append("t2"))

    assert len(heap) == 4
    assert heap.next_deadline() == 2.0

    assert heap.fire_due(5.0) == 3
    assert fired == ["t2", "t5-first", "t5-second"]
    assert len(heap) == 1
    assert heap.next_deadline() == 10.0

    assert heap.fire_due(10.0) == 1
    assert fired == ["t2", "t5-first", "t5-second", "t10"]
    assert len(heap) == 0
    assert heap.next_deadline() is None


def test_timer_heap_lazy_cancel_releases_callback_and_compacts():
    """Cancelling is idempotent, clears callbacks immediately, and compacts."""
    heap = TimerHeap()

    class _Target:
        pass

    target = _Target()
    ref = weakref.ref(target)
    handle = heap.schedule(5.0, lambda obj=target: None)
    del target

    assert ref() is not None
    handle.cancel()
    handle.cancel()  # idempotent; must not double-decrement live count
    gc.collect()
    assert ref() is None
    assert len(heap) == 0
    assert heap.next_deadline() is None

    # Keep one early timer alive while cancelling >64 later timers to trigger
    # compaction without leaking dead entries.
    fired: list[str] = []
    heap.schedule(1.0, lambda: fired.append("early"))
    later = [heap.schedule(100.0 + i, lambda: None) for i in range(80)]
    for item in later:
        item.cancel()

    assert len(heap) == 1
    assert len(heap._heap) <= 64
    assert heap.fire_due(1.0) == 1
    assert len(heap._heap) == 0
    assert fired == ["early"]


def test_timer_heap_rejects_invalid_inputs():
    """TimerHeap rejects NaN, overflowing ints, bools, and bad callbacks."""
    heap = TimerHeap()

    with pytest.raises(ValueError, match="NaN"):
        heap.schedule(float("nan"), lambda: None)
    with pytest.raises(ValueError, match="overflows float"):
        heap.schedule(10**400, lambda: None)
    with pytest.raises(TypeError, match="real number"):
        heap.schedule(True, lambda: None)
    with pytest.raises(TypeError, match="callable"):
        heap.schedule(1.0, "not-callable")  # type: ignore[arg-type]


def test_kernel_fires_due_timers_and_reports_next_deadline():
    """Kernel.run_until_idle() runs due timers and reports Idle.next_deadline."""
    clock = _ManualClock(start=10.0)
    kernel = _kernel(clock)
    events: list[str] = []

    async def sleeper() -> str:
        events.append("start")
        await sleep(2.5)
        events.append("woke")
        return "done"

    task = kernel._spawn(sleeper())

    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert idle.next_deadline == 12.5
    assert task.state is TaskState.WAITING
    assert events == ["start"]

    clock.advance(2.0)  # t = 12.0, before 12.5
    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert idle.next_deadline == 12.5
    assert task.state is TaskState.WAITING

    clock.advance(0.5)  # t = 12.5, deadline reached
    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert idle.next_deadline is None
    assert task.state is TaskState.SUCCEEDED
    assert task.result == "done"
    assert events == ["start", "woke"]


def test_sleep_zero_and_infinity_avoid_timer_entries():
    """sleep(0) yields via checkpoint and sleep(inf) suspends without a timer."""
    clock = _ManualClock()
    kernel = _kernel(clock)

    async def zero_sleep() -> int:
        await sleep(0)
        return 7

    async def forever_sleep() -> None:
        await sleep(math.inf)

    t_zero = kernel._spawn(zero_sleep())
    t_inf = kernel._spawn(forever_sleep())

    idle = kernel.run_until_idle()
    assert idle.runnable is True  # t_zero hit checkpoint; no timer pushed
    assert idle.next_deadline is None
    assert len(kernel.timers) == 0
    assert t_inf.state is TaskState.WAITING

    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert idle.next_deadline is None
    assert t_zero.state is TaskState.SUCCEEDED
    assert t_zero.result == 7

    # Abort the infinite sleep via wait registration cleanup.
    assert t_inf.wait_registration is not None
    assert t_inf.wait_registration.try_abort(Cancelled) is Abort.SUCCEEDED
    t_inf.coroutine.close()


def test_sleep_abort_cancels_scheduled_timer():
    """Aborting a sleeping task cancels its timer handle immediately."""
    clock = _ManualClock()
    kernel = _kernel(clock)

    async def sleeper() -> None:
        await sleep(5.0)

    task = kernel._spawn(sleeper())
    idle = kernel.run_until_idle()
    assert idle.next_deadline == 5.0
    assert len(kernel.timers) == 1

    reg = task.wait_registration
    assert reg is not None
    assert reg.try_abort(Cancelled) is Abort.SUCCEEDED
    assert len(kernel.timers) == 0
    assert kernel.run_until_idle().next_deadline is None

    task.coroutine.close()


def test_sleep_validation_and_outside_task_error():
    """sleep() validates duration inputs and rejects calls outside a kernel task."""
    with pytest.raises(ValueError, match="non-negative"):
        run(sleep(-0.1))
    with pytest.raises(ValueError, match="NaN"):
        run(sleep(float("nan")))
    with pytest.raises(ValueError, match="overflows float"):
        run(sleep(10**400))
    with pytest.raises(TypeError, match="real number"):
        run(sleep(False))

    for duration in (0, 1.0, math.inf):
        with pytest.raises(RuntimeError, match="running PerfectIO task"):
            coro = sleep(duration)
            try:
                coro.send(None)
            finally:
                coro.close()


def test_runtime_caps_large_finite_sleep_delay(monkeypatch):
    """Huge finite sleeps cap each idle wait instead of overflowing time_t."""
    runtime = Runtime()
    recorded: list[float | None] = []

    class _FakeWakeup:
        def wait(self, timeout: float | None = None) -> bool:
            recorded.append(timeout)
            # Wake the sleeping root task once we observe the capped wait.
            for task in list(runtime.kernel.tasks.values()):
                runtime.kernel.reschedule(task)
            return False

        def clear(self) -> None:
            pass

    monkeypatch.setattr(runtime, "_wakeup", _FakeWakeup())
    runtime.run(sleep(1e10))
    assert recorded == [86400.0]


def test_runtime_run_with_monotonic_sleep_and_custom_clock_guard():
    """Runtime.run() sleeps through real delays and rejects stalled custom clocks."""

    async def short_sleep() -> str:
        await sleep(0.01)
        return "ok"

    assert run(short_sleep()) == "ok"

    clock = _ManualClock()
    with pytest.raises(RuntimeError, match="custom clock"):
        run(short_sleep(), clock=clock)


def test_fire_due_handles_callback_cancelling_many_timers():
    """Compacting _heap inside a timer callback must not confuse fire_due()."""
    heap = TimerHeap()
    events: list[str] = []
    handles = []

    def cancel_others() -> None:
        events.append("first")
        for item in handles:
            item.cancel()

    heap.schedule(1.0, cancel_others)
    handles.extend(
        heap.schedule(10.0 + i, lambda: events.append("late")) for i in range(80)
    )
    heap.schedule(2.0, lambda: events.append("second"))

    assert heap.fire_due(2.0) == 2
    assert events == ["first", "second"]
    assert len(heap) == 0
    assert len(heap._heap) == 0
