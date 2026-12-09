"""Seeded schedule perturbation policy (CEP-003 §23.1).

Shuffles each batch with a seeded RNG so tests cannot rely on FIFO order,
while keeping every failure reproducible from its seed. It is a testing
policy, not a public scheduling guarantee.
"""

from __future__ import annotations

import random
from collections import deque
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from perfectio._core.task import TaskControlBlock


class SeededReadyQueue:
    """Ready queue whose batch order is shuffled by a seeded RNG."""

    __slots__ = ("_items", "_rng", "seed")

    def __init__(self, seed: int) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise TypeError("schedule seed must be an int")
        self.seed = seed
        self._rng = random.Random(seed)
        self._items: deque[TaskControlBlock] = deque()

    def enqueue(self, task: TaskControlBlock) -> None:
        self._items.append(task)

    def next(self) -> TaskControlBlock | None:
        if not self._items:
            return None
        return self._items.popleft()

    def begin_batch(self) -> None:
        """Shuffle the tasks that make up the batch about to run."""
        if len(self._items) > 1:
            items = list(self._items)
            self._rng.shuffle(items)
            self._items = deque(items)

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)
