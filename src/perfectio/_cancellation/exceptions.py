"""PerfectIO cancellation exception and wait-abort outcome."""

from enum import Enum, auto

from perfectio._core.exceptions import Cancelled


class Abort(Enum):
    SUCCEEDED = auto()
    FAILED = auto()


__all__ = ["Abort", "Cancelled"]
