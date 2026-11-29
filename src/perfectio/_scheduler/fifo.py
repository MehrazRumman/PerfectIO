"""FIFO ready queue. The scheduler selects tasks; it never executes them."""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING

from perfectio._core.task_state import TaskState

if TYPE_CHECKING:
    from perfectio._core.task import TaskControlBlock


class FIFOReadyQueue:
    """Ready-queue mechanics only; it does not execute or own tasks."""

    __slots__ = ("_items",)

    def __init__(self) -> None:
        self._items: deque[TaskControlBlock] = deque()

    def enqueue(self, task: TaskControlBlock) -> None:
        if task.state.terminal:
            raise RuntimeError("cannot enqueue a terminal task")
        if task.state is not TaskState.RUNNABLE:
            raise RuntimeError("only RUNNABLE tasks may be enqueued")
        if task.queued:
            raise RuntimeError("task is already present in the ready queue")
        task.queued = True
        self._items.append(task)

    def next(self) -> TaskControlBlock | None:
        if not self._items:
            return None
        task = self._items.popleft()
        task.queued = False
        return task

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)