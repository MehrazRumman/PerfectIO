from dataclasses import FrozenInstanceError
import pytest

from perfectio import TaskInfo, TaskState


def test_terminal_states():
    assert TaskState.SUCCEEDED.terminal
    assert TaskState.FAILED.terminal
    assert TaskState.CANCELLED.terminal
    assert not TaskState.WAITING.terminal


def test_task_info_is_frozen_snapshot():
    info = TaskInfo(1, "worker", None, TaskState.RUNNING)
    assert info.name == "worker"
    # Use setattr to avoid static read-only attribute warnings in IDEs.
    with pytest.raises(FrozenInstanceError):
        setattr(info, "name", "changed")
