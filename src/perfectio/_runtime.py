"""Minimal native runtime entry point for the Phase 2 walking skeleton."""
from __future__ import annotations
from inspect import iscoroutine
from typing import Any, Coroutine
from perfectio._core.kernel import Kernel
from perfectio._scheduler.fifo import FIFOReadyQueue

class Runtime:
    __slots__ = ("kernel",)
    def __init__(self) -> None:
        self.kernel = Kernel(self, FIFOReadyQueue())
    def run(self, main: Coroutine[Any, Any, Any], *, name: str | None = None) -> Any:
        if not iscoroutine(main):
            raise TypeError("Runtime.run() expects a native coroutine object")
        root = self.kernel._spawn(main, name=name or "perfectio.root")
        while not root.state.terminal or len(self.kernel.scheduler):
            idle = self.kernel.run_until_idle()
            if not idle.runnable and not root.state.terminal:
                raise RuntimeError("runtime became idle while root task was unfinished")
        if root.exception is not None:
            raise root.exception
        return root.result

def run(main: Coroutine[Any, Any, Any], *, name: str | None = None) -> Any:
    """Run one root coroutine using PerfectIO's own kernel and scheduler."""
    return Runtime().run(main, name=name)
