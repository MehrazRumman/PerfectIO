import pytest
from perfectio._core.task import TaskControlBlock
from perfectio._core.task_state import TaskState
from perfectio._scheduler.fifo import FIFOReadyQueue
from contextvars import copy_context

async def noop(): pass

def test_fifo_and_duplicate_guard():
    q = FIFOReadyQueue()
    coroutines = [noop(), noop()]
    tasks = [TaskControlBlock(i, str(i), coroutines[i - 1], copy_context()) for i in (1, 2)]
    for task in tasks:
        task.transition(TaskState.RUNNABLE)
        q.enqueue(task)
    with pytest.raises(RuntimeError):
        q.enqueue(tasks[0])
    assert q.next() is tasks[0]
    assert q.next() is tasks[1]
    assert q.next() is None
    for coro in coroutines:
        coro.close()

def test_only_runnable_can_be_enqueued():
    q = FIFOReadyQueue()
    coro = noop()
    with pytest.raises(RuntimeError):
        q.enqueue(TaskControlBlock(1, "x", coro, copy_context()))
    coro.close()
