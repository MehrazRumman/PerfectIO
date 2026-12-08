# :copyright: (c) 2026 Asif Saif Uddin, All rights reserved.
# :license:   AGPL-3.0-only, see LICENSE for more details.

"""PerfectIO: an independent structured-concurrency runtime (early draft)."""

from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
import re

from ._cancellation.exceptions import Cancelled
from ._core.task_state import TaskInfo, TaskState
from ._core.timers import sleep
from ._core.traps import checkpoint
from ._runtime import Runtime, run

__author__ = "Asif Saif Uddin"
__contact__ = "auvipy@gmail.com"
__homepage__ = "https://github.com/auvipy/PerfectIO"
__license__ = "AGPL-3.0-only"

try:
    __version__ = version("perfectio")
except PackageNotFoundError:
    __version__ = "0.0.1a1"

_PRE_RANK = {
    "a": 0,
    "alpha": 0,
    "b": 1,
    "beta": 1,
    "rc": 2,
    "c": 2,
    "pre": 2,
    "preview": 2,
}


@dataclass(frozen=True, slots=True)
class VersionInfo:
    major: int
    minor: int
    micro: int
    releaselevel: str = "final"
    serial: int = 0

    def _sort_key(self) -> tuple[int, int, int, int, int]:
        level = self.releaselevel.lower()
        if level == "final":
            return (self.major, self.minor, self.micro, 3, 0)
        rank = _PRE_RANK.get(level, 0)
        return (self.major, self.minor, self.micro, rank, self.serial)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() < other._sort_key()

    def __le__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() <= other._sort_key()

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() > other._sort_key()

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, VersionInfo):
            return NotImplemented
        return self._sort_key() >= other._sort_key()


_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:([a-zA-Z]+)(\d+))?$")
_match = _VERSION_RE.fullmatch(__version__)
if _match is None:
    raise ValueError(f"Invalid version string: {__version__!r}")

_major, _minor, _micro, _rel, _ser = _match.groups()
version_info = VERSION = VersionInfo(
    major=int(_major),
    minor=int(_minor),
    micro=int(_micro),
    releaselevel=_rel or "final",
    serial=int(_ser) if _ser is not None else 0,
)

del (
    PackageNotFoundError,
    dataclass,
    re,
    version,
    _VERSION_RE,
    _match,
    _major,
    _minor,
    _micro,
    _rel,
    _ser,
)

__all__ = (
    "VERSION",
    "VersionInfo",
    "Cancelled",
    "Runtime",
    "TaskInfo",
    "TaskState",
    "checkpoint",
    "run",
    "sleep",
    "version_info",
)
