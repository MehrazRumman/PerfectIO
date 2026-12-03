from contextvars import copy_context
import pytest

from perfectio import TaskState
from perfectio._core.task import TaskControlBlock
from perfectio._scheduler.fifo import FIFOReadyQueue


async def _noop():
    return None


def task(task_id):
    coro = _noop()
    coro.close()  # Real coroutine, closed immediately to avoid "never awaited" warning.
    item = TaskControlBlock(task_id, str(task_id), coro, copy_context())
    item.transition(TaskState.RUNNABLE)
    return item


def test_fifo_and_duplicate_prevention():
    queue = FIFOReadyQueue()
    first, second = task(1), task(2)
    queue.enqueue(first)
    with pytest.raises(RuntimeError):
        queue.enqueue(first)
    queue.enqueue(second)
    assert queue.next() is first
    assert queue.next() is second
    assert queue.next() is None


def test_only_runnable_tasks_can_be_enqueued():
    queue = FIFOReadyQueue()
    coro = _noop()
    coro.close()
    item = TaskControlBlock(1, "new", coro, copy_context())
    with pytest.raises(RuntimeError):
        queue.enqueue(item)
