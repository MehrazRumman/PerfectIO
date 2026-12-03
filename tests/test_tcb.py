from contextvars import copy_context
import pytest

from perfectio._core.task import TaskControlBlock
from perfectio import Cancelled, TaskState


async def _noop():
    return 42


def make_task():
    coro = _noop()
    coro.close()  # Real coroutine, closed immediately to avoid "never awaited" warning.
    return TaskControlBlock(1, "test", coro, copy_context())


def test_lifecycle_and_success_outcome():
    task = make_task()
    task.transition(TaskState.RUNNABLE)
    task.transition(TaskState.RUNNING)
    task.finish(result=42)
    assert task.state is TaskState.SUCCEEDED
    assert task.result == 42


def test_failure_and_cancelled_classification():
    failed = make_task()
    failed.transition(TaskState.RUNNABLE)
    failed.transition(TaskState.RUNNING)
    failed.finish(exception=ValueError("bad"))
    assert failed.state is TaskState.FAILED

    cancelled = make_task()
    cancelled.transition(TaskState.RUNNABLE)
    cancelled.transition(TaskState.RUNNING)
    cancelled.finish(exception=Cancelled())
    assert cancelled.state is TaskState.CANCELLED


def test_invalid_transition_rejected():
    task = make_task()
    with pytest.raises(RuntimeError):
        task.transition(TaskState.RUNNING)
