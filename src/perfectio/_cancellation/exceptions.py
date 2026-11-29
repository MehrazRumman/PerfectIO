"""PerfectIO cancellation exception and wait-abort outcome."""

from enum import Enum, auto


class Cancelled(BaseException):
    """PerfectIO cancellation; intentionally distinct from asyncio cancellation."""


class Abort(Enum):
    SUCCEEDED = auto()
    FAILED = auto()
