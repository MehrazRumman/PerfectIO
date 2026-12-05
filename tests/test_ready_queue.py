from contextvars import copy_context

from perfectio._core.task import TaskControlBlock
from perfectio._scheduler.fifo import FIFOReadyQueue


async def _noop():
    return None


def _task(task_id: int) -> TaskControlBlock:
    coro = _noop()
    coro.close()  # Real coroutine, closed immediately to avoid "never awaited" warning.
    return TaskControlBlock(task_id, str(task_id), coro, copy_context())


def test_fifo_ordering_and_empty_behavior():
    queue = FIFOReadyQueue()
    assert not queue
    assert len(queue) == 0
    assert queue.next() is None

    first, second = _task(1), _task(2)
    queue.enqueue(first)
    queue.enqueue(second)
    assert queue
    assert len(queue) == 2

    # FIFOReadyQueue is pure queue mechanics and does not mutate TCB flags.
    assert first.queued is False
    assert second.queued is False

    assert queue.next() is first
    assert queue.next() is second
    assert queue.next() is None
    assert not queue
    assert len(queue) == 0
