import pytest
from perfectio import TaskState
from perfectio._core.kernel import Kernel
from perfectio._core.task import TaskControlBlock
from perfectio._scheduler import FIFOReadyQueue, Scheduler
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


def test_fifo_implements_scheduler_protocol():
    assert isinstance(FIFOReadyQueue(), Scheduler)


def test_kernel_accepts_custom_scheduler_without_inheritance():
    class LIFOScheduler:
        def __init__(self) -> None:
            self._items: list[TaskControlBlock] = []

        def enqueue(self, task: TaskControlBlock) -> None:
            self._items.append(task)

        def next(self) -> TaskControlBlock | None:
            return self._items.pop() if self._items else None

        def __len__(self) -> int:
            return len(self._items)

    scheduler = LIFOScheduler()
    assert isinstance(scheduler, Scheduler)

    kernel = Kernel(runtime=object(), scheduler=scheduler)
    assert kernel.scheduler is scheduler  # must not fall back to FIFO when len == 0

    order: list[str] = []

    async def record(label: str) -> None:
        order.append(label)

    kernel._spawn(record("first"))
    kernel._spawn(record("second"))
    kernel.run_until_idle()

    assert order == ["second", "first"]
