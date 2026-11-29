"""The Phase 2 kernel trap vocabulary: checkpoint only."""
from __future__ import annotations


class _CheckpointTrap:
    __slots__ = ()
    def __repr__(self) -> str:
        return "<PerfectIO checkpoint trap>"

_CHECKPOINT = _CheckpointTrap()

class _Checkpoint:
    __slots__ = ()
    def __await__(self):
        yield _CHECKPOINT
        return None

def checkpoint() -> _Checkpoint:
    """Cooperatively yield execution to the PerfectIO scheduler."""
    return _Checkpoint()

def is_checkpoint_trap(value: object) -> bool:
    return value is _CHECKPOINT
