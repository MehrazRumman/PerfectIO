from contextvars import ContextVar

import pytest
from perfectio import Runtime, TaskState, checkpoint, run
from perfectio._cancellation.clock import MonotonicClock
from perfectio._core.context import current_task_tcb, current_runtime
from perfectio._core.kernel import Kernel
from perfectio._scheduler import FIFOReadyQueue

@pytest.mark.parametrize("count", [0, 1, 3, 20])
def test_run_returns_root_result_after_checkpoints(count):
    async def main():
        for _ in range(count):
            await checkpoint()
        return "finished"
    assert run(main()) == "finished"

def test_kernel_owns_execution_and_context_per_step():
    runtime = Runtime()
    observed = []
    async def worker():
        observed.append((current_task_tcb().id, current_runtime() is runtime))
        await checkpoint()
        observed.append((current_task_tcb().id, current_runtime() is runtime))
    task = runtime.kernel._spawn(worker())
    idle = runtime.kernel.run_until_idle()
    assert idle.runnable
    assert task.state is TaskState.RUNNABLE
    runtime.kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert observed == [(task.id, True), (task.id, True)]
    assert current_task_tcb() is None
    assert current_runtime() is None

def test_batch_defers_requeued_task_to_next_batch():
    runtime = Runtime()
    events = []
    async def worker(label):
        events.append((label, 1))
        await checkpoint()
        events.append((label, 2))
    a = runtime.kernel._spawn(worker("a"))
    b = runtime.kernel._spawn(worker("b"))
    idle = runtime.kernel.run_until_idle()
    assert events == [("a", 1), ("b", 1)]
    assert idle.runnable
    runtime.kernel.run_until_idle()
    assert events == [("a", 1), ("b", 1), ("a", 2), ("b", 2)]
    assert a.state is b.state is TaskState.SUCCEEDED

def test_task_failure_is_recorded_and_root_failure_propagates():
    async def bad():
        raise ValueError("boom")
    with pytest.raises(ValueError, match="boom"):
        run(bad())

def test_foreign_yield_is_rejected_at_await_site():
    class Foreign:
        def __await__(self):
            yield object()
    async def bad():
        await Foreign()
    with pytest.raises(TypeError, match="foreign or invalid"):
        run(bad())

def test_non_coroutine_rejected():
    with pytest.raises(TypeError):
        run(None)

def test_kernel_run_is_not_reentrant():
    runtime = Runtime()
    async def main():
        return 1
    pending = main()
    runtime.kernel._spawn(pending)
    runtime.kernel._running = True
    with pytest.raises(RuntimeError, match="not re-entrant"):
        runtime.kernel.run_until_idle()
    pending.close()


def test_finished_and_failed_tasks_removed_from_kernel_tasks():
    kernel = Kernel(
        runtime=object(), scheduler=FIFOReadyQueue(), clock=MonotonicClock()
    )

    async def succeed():
        return 42

    async def fail():
        raise ValueError("boom")

    ok = kernel._spawn(succeed())
    bad = kernel._spawn(fail())
    assert set(kernel.tasks) == {ok.id, bad.id}

    kernel.run_until_idle()
    assert ok.state is TaskState.SUCCEEDED
    assert bad.state is TaskState.FAILED
    assert kernel.tasks == {}
    assert current_task_tcb() is None
    assert current_runtime() is None


def test_task_can_catch_thrown_exception_and_continue():
    kernel = Kernel(
        runtime=object(), scheduler=FIFOReadyQueue(), clock=MonotonicClock()
    )
    caught = []

    async def recover():
        try:
            await checkpoint()
        except RuntimeError as exc:
            caught.append(str(exc))
            await checkpoint()
            return "recovered"

    task = kernel._spawn(recover())
    kernel.run_until_idle()  # runs to first checkpoint
    task.throw_exception = RuntimeError("injected")
    kernel.run_until_idle()  # throws into coroutine, catches, hits second checkpoint
    assert task.throw_exception is None
    assert task.state is TaskState.RUNNABLE

    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert task.result == "recovered"
    assert caught == ["injected"]


def test_task_started_and_context_persists_across_steps():
    local_var: ContextVar[str] = ContextVar("local_var", default="unset")
    kernel = Kernel(
        runtime=object(), scheduler=FIFOReadyQueue(), clock=MonotonicClock()
    )
    seen = []

    async def worker():
        local_var.set("step-1")
        await checkpoint()
        seen.append(local_var.get())

    task = kernel._spawn(worker())
    assert task.started is False

    kernel.run_until_idle()
    assert task.started is True
    assert task.state is TaskState.RUNNABLE

    kernel.run_until_idle()
    assert task.state is TaskState.SUCCEEDED
    assert seen == ["step-1"]
    assert local_var.get() == "unset"
