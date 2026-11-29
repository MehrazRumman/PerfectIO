"""Stable public task-state vocabulary and immutable task snapshots."""

from dataclasses import dataclass
from enum import Enum


class TaskState(Enum):
    CREATED = "created"
    RUNNABLE = "runnable"
    RUNNING = "running"
    WAITING = "waiting"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def terminal(self) -> bool:
        return self in {self.SUCCEEDED, self.FAILED, self.CANCELLED}


@dataclass(frozen=True, slots=True)
class TaskInfo:
    """Immutable point-in-time task metadata; not a task handle."""

    id: int
    name: str
    parent_id: int | None
    state: TaskState
