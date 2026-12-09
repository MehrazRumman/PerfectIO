from contextvars import copy_context

import pytest

from perfectio import TaskState, checkpoint
from perfectio._cancellation.clock import MonotonicClock
from perfectio._core.kernel import Kernel
from perfectio._core.task import TaskControlBlock
from perfectio._scheduler import FIFOReadyQueue, Scheduler, SeededReadyQueue


async def _noop():
    return None


class _LIFOScheduler:
    def __init__(self) -> None:
        self._items: list[TaskControlBlock] = []

    def enqueue(self, task: TaskControlBlock) -> None:
        self._items.append(task)

    def next(self) -> TaskControlBlock | None:
        return self._items.pop() if self._items else None

    def __len__(self) -> int:
        return len(self._items)


def _closed_task(task_id: int) -> TaskControlBlock:
    coro = _noop()
    coro.close()
    return TaskControlBlock(task_id, str(task_id), coro, copy_context())


def test_fifo_implements_scheduler_protocol():
    assert isinstance(FIFOReadyQueue(), Scheduler)


_SCHEDULER_FACTORIES = [FIFOReadyQueue, _LIFOScheduler, lambda: SeededReadyQueue(0)]


@pytest.mark.parametrize("scheduler_factory", _SCHEDULER_FACTORIES)
def test_kernel_enforces_duplicate_guard_across_schedulers(scheduler_factory):
    kernel = Kernel(
        runtime=object(), scheduler=scheduler_factory(), clock=MonotonicClock()
    )
    task = _closed_task(1)
    task.transition(TaskState.RUNNABLE)

    kernel._enqueue(task)
    assert task.queued is True
    with pytest.raises(RuntimeError, match="already present"):
        kernel._enqueue(task)

    assert kernel._next_runnable() is task
    assert task.queued is False


@pytest.mark.parametrize("scheduler_factory", _SCHEDULER_FACTORIES)
def test_kernel_rejects_non_runnable_and_terminal_enqueue(scheduler_factory):
    kernel = Kernel(
        runtime=object(), scheduler=scheduler_factory(), clock=MonotonicClock()
    )

    created = _closed_task(1)
    with pytest.raises(RuntimeError, match="RUNNABLE"):
        kernel._enqueue(created)
    assert created.queued is False

    terminal = _closed_task(2)
    terminal.transition(TaskState.RUNNABLE)
    terminal.transition(TaskState.RUNNING)
    terminal.finish(result=None)
    with pytest.raises(RuntimeError, match="terminal"):
        kernel._enqueue(terminal)
    assert terminal.queued is False


def test_kernel_accepts_custom_scheduler_and_tracks_queued_across_checkpoints():
    scheduler = _LIFOScheduler()
    assert isinstance(scheduler, Scheduler)

    kernel = Kernel(runtime=object(), scheduler=scheduler, clock=MonotonicClock())
    assert kernel.scheduler is scheduler  # must not fall back to FIFO when len == 0

    order: list[str] = []

    async def record(label: str) -> None:
        order.append(f"{label}:1")
        await checkpoint()
        order.append(f"{label}:2")

    first = kernel._spawn(record("first"))
    second = kernel._spawn(record("second"))
    assert first.queued is True
    assert second.queued is True

    idle = kernel.run_until_idle()
    assert idle.runnable is True
    # LIFO pops the newly re-enqueued `second` before `first` within batch 1.
    assert order == ["second:1", "second:2"]
    assert second.queued is False
    assert first.queued is True

    idle = kernel.run_until_idle()
    assert idle.runnable is True
    assert order == ["second:1", "second:2", "first:1"]
    assert first.queued is True

    idle = kernel.run_until_idle()
    assert idle.runnable is False
    assert order == ["second:1", "second:2", "first:1", "first:2"]
    assert first.queued is False
    assert second.queued is False


def test_kernel_rejects_scheduler_returning_non_runnable_task():
    class _BrokenScheduler:
        def __init__(self, bad_task: TaskControlBlock) -> None:
            self._items = [bad_task]

        def enqueue(self, task: TaskControlBlock) -> None:
            self._items.append(task)

        def next(self) -> TaskControlBlock | None:
            return self._items.pop(0) if self._items else None

        def __len__(self) -> int:
            return len(self._items)

    bad_task = _closed_task(1)
    kernel = Kernel(
        runtime=object(), scheduler=_BrokenScheduler(bad_task), clock=MonotonicClock()
    )
    with pytest.raises(RuntimeError, match="not RUNNABLE"):
        kernel.run_until_idle()


class _BatchRecordingScheduler(FIFOReadyQueue):
    __slots__ = ("batch_sizes",)

    def __init__(self) -> None:
        super().__init__()
        self.batch_sizes: list[int] = []

    def begin_batch(self) -> None:
        self.batch_sizes.append(len(self))


def test_kernel_calls_optional_begin_batch_once_per_run_until_idle():
    scheduler = _BatchRecordingScheduler()
    kernel = Kernel(runtime=object(), scheduler=scheduler, clock=MonotonicClock())

    async def yields_once() -> None:
        await checkpoint()

    kernel._spawn(yields_once())
    kernel._spawn(yields_once())

    assert kernel.run_until_idle().runnable is True
    assert scheduler.batch_sizes == [2]

    assert kernel.run_until_idle().runnable is False
    assert scheduler.batch_sizes == [2, 2]

    # The hook runs even when there is nothing to do.
    kernel.run_until_idle()
    assert scheduler.batch_sizes == [2, 2, 0]


def test_begin_batch_is_optional():
    scheduler = _LIFOScheduler()
    assert not hasattr(scheduler, "begin_batch")
    kernel = Kernel(runtime=object(), scheduler=scheduler, clock=MonotonicClock())
    kernel._spawn(_noop())
    assert kernel.run_until_idle().runnable is False
