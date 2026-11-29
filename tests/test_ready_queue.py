from contextvars import copy_context
import pytest

from perfectio._core.task import TaskControlBlock
from perfectio._core.task_state import TaskState
from perfectio._scheduler.fifo import FIFOReadyQueue


async def _noop():
    return None


def task(task_id):
    item = TaskControlBlock(task_id, str(task_id), object(), copy_context())
    item.transition(TaskState.RUNNABLE)
    return item


def test_fifo_and_duplicate_prevention():
    queue = FIFOReadyQueue()
    first, second = task(1), task(2)
    queue.enqueue(first)
    with pytest.raises(RuntimeError):
        queue.enqueue(first)
    queue.enqueue(second)
    assert queue.dequeue() is first
    assert queue.dequeue() is second
    assert queue.dequeue() is None


def test_only_runnable_tasks_can_be_enqueued():
    queue = FIFOReadyQueue()
    item = TaskControlBlock(1, "new", object(), copy_context())
    with pytest.raises(RuntimeError):
        queue.enqueue(item)
