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
