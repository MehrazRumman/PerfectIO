import threading

import pytest

from perfectio._cancellation.clock import MonotonicClock
from perfectio._cancellation.exceptions import Abort
from perfectio._core.inbox import Inbox
from perfectio._core.kernel import Kernel
from perfectio._core.outcomes import Outcome
from perfectio._core.traps import wait
from perfectio._scheduler import FIFOReadyQueue


def _kernel() -> Kernel:
    return Kernel(object(), FIFOReadyQueue(), MonotonicClock())


def _never_abort(_raise_cancel):
    return Abort.SUCCEEDED


async def _wait_for_value() -> object:
    return await wait(_never_abort)


def test_inbox_is_fifo_and_rejects_non_callables():
    inbox = Inbox()
    assert inbox.pop() is None

    calls: list[int] = []
    inbox.put_callback(lambda: calls.append(1))
    inbox.put_callback(lambda: calls.append(2))
    assert len(inbox) == 2
    inbox.pop()()
    inbox.pop()()
    assert calls == [1, 2]
    assert inbox.pop() is None

    with pytest.raises(TypeError, match="callable"):
        inbox.put_callback(42)


def test_reschedule_threadsafe_is_applied_at_next_drain():
    kernel = _kernel()
    task = kernel._spawn(_wait_for_value())
    kernel.run_until_idle()
    assert task.state.value == "waiting"

    kernel.reschedule_threadsafe(task, Outcome(value="from-thread"))
    # Not applied until the owner thread drains the inbox.
    assert task.state.value == "waiting"

    kernel.run_until_idle()
    assert task.result == "from-thread"


def test_reschedule_threadsafe_from_another_thread_and_wakeup_hook():
    kernel = _kernel()
    woken = threading.Event()
    kernel.wakeup = woken.set
    task = kernel._spawn(_wait_for_value())
    kernel.run_until_idle()

    thread = threading.Thread(
        target=kernel.reschedule_threadsafe, args=(task, Outcome(value=7))
    )
    thread.start()
    thread.join()

    assert woken.is_set()
    kernel.run_until_idle()
    assert task.result == 7


def test_stale_and_duplicate_threadsafe_reschedules_are_no_ops():
    kernel = _kernel()
    task = kernel._spawn(_wait_for_value())
    kernel.run_until_idle()

    stale_generation = task.generation - 1
    kernel.reschedule_threadsafe(
        task, Outcome(value="stale"), generation=stale_generation
    )
    kernel.reschedule_threadsafe(task, Outcome(value="first"))
    kernel.reschedule_threadsafe(task, Outcome(value="second"))
    kernel.run_until_idle()
    assert task.result == "first"


def test_submit_callback_runs_on_owner_thread_in_order():
    kernel = _kernel()
    seen: list[tuple[str, int]] = []

    def record(label: str):
        return lambda: seen.append((label, threading.get_ident()))

    thread = threading.Thread(target=kernel.submit_callback, args=(record("a"),))
    thread.start()
    thread.join()
    kernel.submit_callback(record("b"))

    kernel.run_until_idle()
    assert seen == [("a", kernel.owner_thread), ("b", kernel.owner_thread)]


def test_callback_submitted_during_drain_runs_in_same_drain():
    kernel = _kernel()
    seen: list[str] = []

    def outer() -> None:
        seen.append("outer")
        kernel.submit_callback(lambda: seen.append("inner"))

    kernel.submit_callback(outer)
    kernel.run_until_idle()
    assert seen == ["outer", "inner"]


def test_failing_callback_propagates_and_is_not_rerun():
    kernel = _kernel()
    calls: list[str] = []

    def boom() -> None:
        calls.append("boom")
        raise ValueError("callback failed")

    kernel.submit_callback(boom)
    with pytest.raises(ValueError, match="callback failed"):
        kernel.run_until_idle()
    kernel.run_until_idle()
    assert calls == ["boom"]


def test_run_until_idle_rejects_non_owner_thread():
    kernel = _kernel()
    errors: list[BaseException] = []

    def drive() -> None:
        try:
            kernel.run_until_idle()
        except RuntimeError as exc:
            errors.append(exc)

    thread = threading.Thread(target=drive)
    thread.start()
    thread.join()
    assert len(errors) == 1
    assert "does not own" in str(errors[0])


def test_threadsafe_waker_is_one_shot_and_tracks_external_waiters():
    from perfectio._core.context import _current_kernel, _current_task

    kernel = _kernel()
    holder: dict[str, object] = {}

    async def waits_for_thread() -> object:
        k = _current_kernel.get()
        holder["waker"] = k.create_threadsafe_waker(_current_task.get())
        return await wait(_never_abort)

    task = kernel._spawn(waits_for_thread())
    kernel.run_until_idle()
    assert kernel.has_external_waiters

    waker = holder["waker"]
    results: list[bool] = []
    threads = [
        threading.Thread(
            target=lambda value=i: results.append(waker.wake(Outcome(value=value)))
        )
        for i in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [False, False, False, True]

    kernel.run_until_idle()
    assert not kernel.has_external_waiters
    assert task.state.value == "succeeded"
    assert task.result in {0, 1, 2, 3}


def test_threadsafe_waker_created_while_waiting_uses_current_generation():
    kernel = _kernel()
    task = kernel._spawn(_wait_for_value())
    kernel.run_until_idle()

    waker = kernel.create_threadsafe_waker(task)
    assert waker(Outcome(value="late")) is True
    kernel.run_until_idle()
    assert task.result == "late"


def test_create_threadsafe_waker_requires_owner_thread():
    kernel = _kernel()
    task = kernel._spawn(_wait_for_value())
    kernel.run_until_idle()
    errors: list[BaseException] = []

    def create() -> None:
        try:
            kernel.create_threadsafe_waker(task)
        except RuntimeError as exc:
            errors.append(exc)

    thread = threading.Thread(target=create)
    thread.start()
    thread.join()
    assert len(errors) == 1
    assert not kernel.has_external_waiters


def test_runtime_waits_for_a_wakeup_from_another_thread():
    from perfectio import run
    from perfectio._core.context import _current_kernel, _current_task

    async def main() -> object:
        kernel = _current_kernel.get()
        waker = kernel.create_threadsafe_waker(_current_task.get())
        timer = threading.Timer(0.02, waker.wake, args=(Outcome(value="done"),))
        timer.start()
        try:
            return await wait(_never_abort)
        finally:
            timer.join()

    assert run(main()) == "done"


def test_runtime_still_reports_deadlock_without_external_waiters():
    from perfectio import run

    async def main() -> None:
        await wait(_never_abort)

    with pytest.raises(RuntimeError, match="became idle"):
        run(main())


def test_runtime_does_not_report_deadlock_while_inbox_has_work():
    from perfectio import Runtime

    runtime = Runtime()
    runtime.kernel.submit_callback(lambda: None)
    # A pending inbox item means the next turn can make progress.
    runtime._wait_until(None)
