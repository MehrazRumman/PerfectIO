from contextvars import copy_context
import pytest

from perfectio import Cancelled, TaskState
from perfectio._core.context import _current_task
from perfectio._core.task import TaskControlBlock
from perfectio._cancellation.scopes import (
    CancelScope, cancel_pending_from, current_effective_deadline,
    task_cancel_pending,
)


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now
    def current_time(self):
        return self.now


async def _noop():
    return None


def task_context():
    coro = _noop()
    coro.close()  # Real coroutine, closed immediately to avoid "never awaited" warning.
    task = TaskControlBlock(1, "test", coro, copy_context())
    task.state = TaskState.RUNNING
    token = _current_task.set(task)
    return task, token


def test_scope_ownership_and_catch_own_cancellation():
    task, token = task_context()
    try:
        scope = CancelScope(clock=FakeClock())
        with scope:
            scope.cancel()
            assert task_cancel_pending(task)
            raise Cancelled()
        assert scope.cancelled_caught
        assert task.scope is None
    finally:
        _current_task.reset(token)


def test_inner_scope_does_not_swallow_outer_cancellation():
    task, token = task_context()
    try:
        outer = CancelScope(clock=FakeClock())
        inner = CancelScope(clock=FakeClock())
        with outer:
            with inner:
                outer.cancel()
                raise Cancelled()
        assert not inner.cancelled_caught
        assert outer.cancelled_caught
    finally:
        _current_task.reset(token)


def test_inner_own_cancellation_is_caught():
    task, token = task_context()
    try:
        outer = CancelScope(clock=FakeClock())
        inner = CancelScope(clock=FakeClock())
        with outer:
            with inner:
                inner.cancel()
                raise Cancelled()
        assert inner.cancelled_caught
        assert not outer.cancelled_caught
    finally:
        _current_task.reset(token)


def test_shield_hides_outer_cancellation_and_effective_deadline():
    task, token = task_context()
    try:
        clock = FakeClock()
        outer = CancelScope(deadline=10, clock=clock)
        shield = CancelScope(shield=True, clock=clock)
        with outer:
            outer.cancel()
            with shield:
                assert not task_cancel_pending(task)
                assert current_effective_deadline() == float("inf")
            assert task_cancel_pending(task)
    finally:
        _current_task.reset(token)


def test_deadline_is_monotonic_and_expires_on_observation():
    task, token = task_context()
    try:
        clock = FakeClock(2)
        scope = CancelScope(deadline=3, clock=clock)
        with scope:
            assert not scope.cancel_called
            clock.now = 3
            assert scope.cancel_called
            assert task_cancel_pending(task)
            raise Cancelled()
        assert scope.cancelled_caught
    finally:
        _current_task.reset(token)


def test_scope_must_exit_lifo_and_in_entering_task():
    task, token = task_context()
    try:
        outer = CancelScope()
        inner = CancelScope()
        outer.__enter__()
        inner.__enter__()
        with pytest.raises(RuntimeError):
            outer.__exit__(None, None, None)
        inner.__exit__(None, None, None)
        outer.__exit__(None, None, None)
    finally:
        _current_task.reset(token)
