"""Kernel instrumentation hooks (CEP-003 §23.2).

An instrument is any object that defines some of the hook methods below.
The kernel only calls the hooks an instrument actually defines. When no
instrument is installed, each call site costs a single truthiness check.

A hook that raises is logged and its instrument is removed, so a faulty
instrument can never break kernel invariants.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

logger = logging.getLogger("perfectio.instruments")

#: Every hook name defined by CEP-003 §23.2. Hooks for subsystems that do not
#: exist yet (cancellation delivery, I/O drivers) are accepted on instruments
#: now and will be called once those subsystems land.
HOOKS: frozenset[str] = frozenset(
    {
        "before_run",
        "after_run",
        "task_spawned",
        "task_scheduled",
        "before_task_step",
        "after_task_step",
        "task_exited",
        "wait_registered",
        "wait_aborted",
        "cancel_requested",
        "before_io_wait",
        "after_io_wait",
    }
)


class Instruments:
    """The set of installed instruments, indexed by hook name."""

    __slots__ = ("_hooks", "_instruments")

    def __init__(self, instruments: Iterable[object] = ()) -> None:
        self._instruments: list[object] = []
        self._hooks: dict[str, list[tuple[object, Callable[..., Any]]]] = {}
        for instrument in instruments:
            self.add(instrument)

    def __bool__(self) -> bool:
        return bool(self._instruments)

    def __len__(self) -> int:
        return len(self._instruments)

    def __contains__(self, instrument: object) -> bool:
        return any(existing is instrument for existing in self._instruments)

    def add(self, instrument: object) -> None:
        """Install ``instrument``; adding the same object twice is a no-op."""
        if instrument in self:
            return
        self._instruments.append(instrument)
        for name in HOOKS:
            method = getattr(instrument, name, None)
            if method is not None:
                self._hooks.setdefault(name, []).append((instrument, method))

    def remove(self, instrument: object) -> None:
        """Uninstall ``instrument``; raise KeyError if it is not installed."""
        if instrument not in self:
            raise KeyError(instrument)
        self._instruments = [i for i in self._instruments if i is not instrument]
        for name in list(self._hooks):
            remaining = [
                pair for pair in self._hooks[name] if pair[0] is not instrument
            ]
            if remaining:
                self._hooks[name] = remaining
            else:
                del self._hooks[name]

    def call(self, hook: str, *args: Any) -> None:
        """Call ``hook`` on every instrument that defines it."""
        pairs = self._hooks.get(hook)
        if not pairs:
            return
        # Iterate over a copy: a failing instrument is removed mid-loop.
        for instrument, method in tuple(pairs):
            try:
                method(*args)
            except Exception:
                logger.exception(
                    "instrument %r raised in %s(); removing it", instrument, hook
                )
                if instrument in self:
                    self.remove(instrument)
