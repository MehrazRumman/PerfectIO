import logging

import pytest

from perfectio._core.instruments import HOOKS, Instruments


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def task_spawned(self, task) -> None:
        self.calls.append(("task_spawned", (task,)))

    def task_exited(self, task) -> None:
        self.calls.append(("task_exited", (task,)))


class _Broken:
    def task_spawned(self, task) -> None:
        raise ValueError("boom")


def test_empty_instruments_is_falsy_and_call_is_a_no_op():
    instruments = Instruments()
    assert not instruments
    assert len(instruments) == 0
    instruments.call("task_spawned", object())


def test_only_defined_hooks_are_called():
    recorder = _Recorder()
    instruments = Instruments([recorder])
    assert instruments
    assert recorder in instruments

    instruments.call("task_spawned", "t1")
    instruments.call("before_task_step", "t1")  # not defined: ignored
    instruments.call("task_exited", "t1")

    assert recorder.calls == [("task_spawned", ("t1",)), ("task_exited", ("t1",))]


def test_add_is_idempotent_and_remove_uninstalls():
    recorder = _Recorder()
    instruments = Instruments()
    instruments.add(recorder)
    instruments.add(recorder)
    assert len(instruments) == 1

    instruments.call("task_spawned", "t")
    assert len(recorder.calls) == 1

    instruments.remove(recorder)
    assert not instruments
    instruments.call("task_spawned", "t")
    assert len(recorder.calls) == 1

    with pytest.raises(KeyError):
        instruments.remove(recorder)


def test_raising_instrument_is_logged_and_removed_without_affecting_others(caplog):
    broken, recorder = _Broken(), _Recorder()
    instruments = Instruments([broken, recorder])

    with caplog.at_level(logging.ERROR, logger="perfectio.instruments"):
        instruments.call("task_spawned", "t")

    assert broken not in instruments
    assert recorder in instruments
    assert recorder.calls == [("task_spawned", ("t",))]
    assert "removing it" in caplog.text

    instruments.call("task_spawned", "t2")
    assert len(recorder.calls) == 2


def test_hook_names_match_cep_003():
    assert {
        "before_run",
        "after_run",
        "task_spawned",
        "task_scheduled",
        "before_task_step",
        "after_task_step",
        "task_exited",
        "wait_registered",
        "wait_aborted",
        "cancel_requested",
        "before_io_wait",
        "after_io_wait",
    } == HOOKS


class _EventLog:
    """Records every kernel hook as (hook, task name, task state)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, str]] = []

    def _record(self, hook: str, task) -> None:
        self.events.append((hook, task.name, task.state.value))

    def task_spawned(self, task) -> None:
        self._record("task_spawned", task)

    def task_scheduled(self, task) -> None:
        self._record("task_scheduled", task)

    def before_task_step(self, task) -> None:
        self._record("before_task_step", task)

    def after_task_step(self, task) -> None:
        self._record("after_task_step", task)

    def wait_registered(self, task) -> None:
        self._record("wait_registered", task)

    def task_exited(self, task) -> None:
        self._record("task_exited", task)


def _kernel(*instruments):
    from perfectio._cancellation.clock import MonotonicClock
    from perfectio._core.kernel import Kernel
    from perfectio._scheduler import FIFOReadyQueue

    return Kernel(
        runtime=object(),
        scheduler=FIFOReadyQueue(),
        clock=MonotonicClock(),
        instruments=Instruments(instruments),
    )


def test_kernel_calls_task_lifecycle_hooks_in_order():
    from perfectio import checkpoint

    log = _EventLog()
    kernel = _kernel(log)

    async def body() -> None:
        await checkpoint()

    kernel._spawn(body(), name="t")
    while kernel.run_until_idle().runnable:
        pass

    assert log.events == [
        ("task_spawned", "t", "created"),
        ("task_scheduled", "t", "runnable"),
        ("before_task_step", "t", "running"),
        ("after_task_step", "t", "running"),
        ("task_scheduled", "t", "runnable"),
        ("before_task_step", "t", "running"),
        ("after_task_step", "t", "running"),
        ("task_exited", "t", "succeeded"),
    ]


def test_kernel_calls_wait_registered_and_exit_on_failure():
    from perfectio._cancellation.exceptions import Abort
    from perfectio._core.traps import wait

    log = _EventLog()
    kernel = _kernel(log)

    async def waiter() -> None:
        await wait(lambda _raise_cancel: Abort.SUCCEEDED)
        raise ValueError("after wake")

    task = kernel._spawn(waiter(), name="w")
    kernel.run_until_idle()
    assert log.events[-1] == ("wait_registered", "w", "waiting")

    kernel.reschedule(task)
    kernel.run_until_idle()
    assert log.events[-1] == ("task_exited", "w", "failed")


def test_faulty_instrument_does_not_break_the_kernel(caplog):
    class _Exploding:
        def before_task_step(self, task) -> None:
            raise RuntimeError("instrument bug")

    exploding = _Exploding()
    kernel = _kernel(exploding)

    async def body() -> int:
        return 7

    task = kernel._spawn(body())
    with caplog.at_level(logging.ERROR, logger="perfectio.instruments"):
        kernel.run_until_idle()

    assert task.result == 7
    assert exploding not in kernel.instruments


def test_kernel_without_instruments_has_empty_registry():
    from perfectio._cancellation.clock import MonotonicClock
    from perfectio._core.kernel import Kernel
    from perfectio._scheduler import FIFOReadyQueue

    kernel = Kernel(object(), FIFOReadyQueue(), MonotonicClock())
    assert not kernel.instruments


def test_run_calls_before_and_after_run_even_on_failure():
    from perfectio import Runtime, run

    class _RunHooks:
        def __init__(self) -> None:
            self.events: list[str] = []

        def before_run(self) -> None:
            self.events.append("before_run")

        def task_spawned(self, task) -> None:
            self.events.append(f"spawned:{task.name}")

        def after_run(self) -> None:
            self.events.append("after_run")

    async def ok() -> str:
        return "done"

    hooks = _RunHooks()
    assert run(ok(), instruments=[hooks]) == "done"
    assert hooks.events == ["before_run", "spawned:perfectio.root", "after_run"]

    async def fails() -> None:
        raise ValueError("root failed")

    hooks = _RunHooks()
    with pytest.raises(ValueError, match="root failed"):
        Runtime(instruments=[hooks]).run(fails())
    assert hooks.events[0] == "before_run"
    assert hooks.events[-1] == "after_run"
