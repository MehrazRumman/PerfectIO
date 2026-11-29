"""Task outcome classification helpers."""

from dataclasses import dataclass
from typing import Any

from perfectio._cancellation.exceptions import Cancelled


@dataclass(frozen=True, slots=True)
class Outcome:
    value: Any = None
    exception: BaseException | None = None

    @property
    def state_name(self) -> str:
        if self.exception is None:
            return "succeeded"
        if isinstance(self.exception, Cancelled):
            return "cancelled"
        return "failed"
