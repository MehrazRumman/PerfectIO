import pytest

from perfectio import checkpoint, run
from perfectio._cancellation.exceptions import Abort
from perfectio._core.context import _current_kernel
from perfectio._core.timers import sleep
from perfectio._core.traps import wait
from perfectio._testing import wait_all_tasks_blocked


def _spawn(coro):
    return _current_kernel.get()._spawn(coro)


def test_returns_after_other_tasks_block():
    events: list[str] = []

    async def worker() -> None:
        for step in range(3):
            events.append(f"worker:{step}")
            await checkpoint()
        events.append("worker:blocked")
        await wait(lambda _raise_cancel: Abort.SUCCEEDED)

    async def main() -> list[str]:
        _spawn(worker())
        await wait_all_tasks_blocked()
        events.append("main:resumed")
        return events

    assert run(main()) == [
        "worker:0",
        "worker:1",
        "worker:2",
        "worker:blocked",
        "main:resumed",
    ]


def test_returns_immediately_when_there_are_no_other_tasks():
    async def main() -> str:
        await wait_all_tasks_blocked()
        return "ok"

    assert run(main()) == "ok"


def test_sleeping_tasks_count_as_blocked():
    async def sleeper() -> None:
        await sleep(3600)

    async def main() -> str:
        _spawn(sleeper())
        await wait_all_tasks_blocked()
        return "ok"

    assert run(main()) == "ok"


def test_waiters_wake_in_cushion_order_then_call_order():
    order: list[str] = []

    async def waiter(label: str, cushion: float) -> None:
        await wait_all_tasks_blocked(cushion)
        order.append(label)

    async def main() -> list[str]:
        _spawn(waiter("b-0.0", 0.0))
        _spawn(waiter("c-0.01", 0.01))
        _spawn(waiter("a-0.0", 0.0))
        await wait_all_tasks_blocked(0.02)
        return order

    assert run(main()) == ["b-0.0", "a-0.0", "c-0.01"]


def test_cushion_delays_until_the_kernel_has_been_idle_long_enough():
    import time

    async def main() -> float:
        start = time.monotonic()
        await wait_all_tasks_blocked(0.05)
        return time.monotonic() - start

    assert run(main()) >= 0.05


def test_cushion_deadline_is_reported_to_the_runtime():
    from perfectio._cancellation.clock import MonotonicClock
    from perfectio._core.kernel import Kernel
    from perfectio._scheduler import FIFOReadyQueue

    kernel = Kernel(object(), FIFOReadyQueue(), MonotonicClock())

    async def main() -> None:
        await wait_all_tasks_blocked(100)

    task = kernel._spawn(main())
    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert idle.next_deadline is not None
    assert idle.next_deadline > kernel.clock.current_time() + 50
    assert task.state.value == "waiting"


@pytest.mark.parametrize(
    ("cushion", "error"),
    [(-1, ValueError), (float("nan"), ValueError), ("1", TypeError), (True, TypeError)],
)
def test_invalid_cushion_is_rejected(cushion, error):
    async def main() -> None:
        await wait_all_tasks_blocked(cushion)

    with pytest.raises(error):
        run(main())


def test_requires_a_running_task():
    coro = wait_all_tasks_blocked()
    with pytest.raises(RuntimeError, match="running PerfectIO task"):
        coro.send(None)


def test_aborted_waiter_is_removed_from_the_kernel():
    from perfectio._cancellation.clock import MonotonicClock
    from perfectio._core.kernel import Kernel
    from perfectio._scheduler import FIFOReadyQueue

    kernel = Kernel(object(), FIFOReadyQueue(), MonotonicClock())

    async def main() -> None:
        await wait_all_tasks_blocked(100)

    task = kernel._spawn(main())
    kernel.run_until_idle()
    assert len(kernel._blocked_waiters) == 1

    assert task.wait_registration.try_abort(lambda: RuntimeError()) is Abort.SUCCEEDED
    assert kernel._blocked_waiters == []
