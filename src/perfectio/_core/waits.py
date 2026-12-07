"""Single-use wait registrations and abort-contract state (CEP-003 §11)."""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum

from perfectio._cancellation.exceptions import Abort
from perfectio._core.outcomes import Outcome

# abort_fn(raise_cancel) -> Abort
type AbortFn = Callable[[Callable[[], BaseException]], Abort]


class WaitState(Enum):
    """Single-use lifecycle states of a WaitRegistration."""

    REGISTERED = "registered"
    NOTIFIED = "notified"
    FAILED = "failed"
    ABORTED = "aborted"


class WaitRegistration:
    """Single-use ticket tracking one wait generation and its abort hook."""

    __slots__ = ("generation", "abort_fn", "state", "abort_called")

    def __init__(self, generation: int, abort_fn: AbortFn) -> None:
        if not callable(abort_fn):
            raise TypeError("wait() expects a callable abort_fn")
        self.generation = generation
        self.abort_fn: AbortFn | None = abort_fn
        self.state = WaitState.REGISTERED
        self.abort_called = False

    @property
    def consumed(self) -> bool:
        """Whether this registration has already resolved or aborted."""
        return self.state is not WaitState.REGISTERED

    def consume(self, outcome: Outcome) -> bool:
        """Consume this registration once with an outcome; return False if stale."""
        if self.state is not WaitState.REGISTERED:
            return False
        self.state = (
            WaitState.FAILED if outcome.exception is not None else WaitState.NOTIFIED
        )
        # Drop closure references immediately so waiting state is not retained.
        self.abort_fn = None
        return True

    def try_abort(self, raise_cancel: Callable[[], BaseException]) -> Abort:
        """Call abort_fn at most once; mark ABORTED if it returns Abort.SUCCEEDED.

        ``raise_cancel()`` returns the ``Cancelled`` exception to deliver if
        ``abort_fn`` cannot abort right away (``Abort.FAILED``) and cancels later.
        """
        abort_fn = self.abort_fn
        if self.abort_called or abort_fn is None:
            return Abort.FAILED

        self.abort_called = True
        result: object = abort_fn(raise_cancel)
        if not isinstance(result, Abort):
            raise TypeError(f"abort_fn must return Abort, got {type(result).__name__}")
        if result is Abort.SUCCEEDED:
            self.state = WaitState.ABORTED
            self.abort_fn = None
        return result
