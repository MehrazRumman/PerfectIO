from contextvars import copy_context

import pytest

from perfectio import checkpoint
from perfectio._cancellation.clock import MonotonicClock
from perfectio._core.kernel import Kernel
from perfectio._core.task import TaskControlBlock
from perfectio._scheduler import Scheduler, SeededReadyQueue


async def _noop():
    return None


def _task(task_id: int) -> TaskControlBlock:
    coro = _noop()
    coro.close()
    return TaskControlBlock(task_id, str(task_id), coro, copy_context())


def _batch_order(seed: int, count: int = 8) -> list[int]:
    queue = SeededReadyQueue(seed)
    for task_id in range(count):
        queue.enqueue(_task(task_id))
    queue.begin_batch()
    order = []
    while (task := queue.next()) is not None:
        order.append(task.id)
    return order


def test_seeded_queue_implements_scheduler_protocol():
    assert isinstance(SeededReadyQueue(0), Scheduler)


def test_same_seed_gives_same_batch_order():
    assert _batch_order(1234) == _batch_order(1234)


def test_batch_is_a_permutation_and_some_seed_reorders_it():
    fifo = list(range(8))
    orders = [_batch_order(seed) for seed in range(20)]
    assert all(sorted(order) == fifo for order in orders)
    assert any(order != fifo for order in orders)


def test_without_begin_batch_queue_is_fifo():
    queue = SeededReadyQueue(7)
    first, second = _task(1), _task(2)
    queue.enqueue(first)
    queue.enqueue(second)
    assert len(queue) == 2
    assert queue
    assert queue.next() is first
    assert queue.next() is second
    assert queue.next() is None
    assert not queue


@pytest.mark.parametrize("seed", [True, 1.5, "1", None])
def test_seed_must_be_an_int(seed):
    with pytest.raises(TypeError, match="int"):
        SeededReadyQueue(seed)


def test_kernel_batches_are_reproducible_under_a_seed():
    def run(seed: int) -> list[str]:
        kernel = Kernel(
            runtime=object(), scheduler=SeededReadyQueue(seed), clock=MonotonicClock()
        )
        order: list[str] = []

        async def worker(label: str) -> None:
            for step in range(3):
                order.append(f"{label}{step}")
                await checkpoint()

        for label in "abcdef":
            kernel._spawn(worker(label))
        while kernel.run_until_idle().runnable:
            pass
        return order

    first = run(42)
    assert first == run(42)
    assert sorted(first) == sorted(
        f"{label}{step}" for label in "abcdef" for step in range(3)
    )
    # Batches never interleave: every task's step N runs before any step N+1.
    for step in range(3):
        batch = first[step * 6 : (step + 1) * 6]
        assert {item[1] for item in batch} == {str(step)}


def test_runtime_uses_fifo_by_default_and_seeded_queue_with_schedule_seed():
    from perfectio import Runtime
    from perfectio._scheduler import FIFOReadyQueue

    assert isinstance(Runtime().kernel.scheduler, FIFOReadyQueue)
    seeded = Runtime(schedule_seed=5).kernel.scheduler
    assert isinstance(seeded, SeededReadyQueue)
    assert seeded.seed == 5


def test_run_with_schedule_seed_is_reproducible():
    from perfectio import run
    from perfectio._core.context import _current_kernel

    def interleaving(seed: int) -> list[str]:
        order: list[str] = []

        async def worker(label: str) -> None:
            for _ in range(2):
                order.append(label)
                await checkpoint()

        async def main() -> list[str]:
            kernel = _current_kernel.get()
            for label in "abcde":
                kernel._spawn(worker(label))
            for _ in range(4):
                await checkpoint()
            return order

        return run(main(), schedule_seed=seed)

    assert interleaving(3) == interleaving(3)
    assert sorted(interleaving(3)) == sorted("abcde" * 2)
