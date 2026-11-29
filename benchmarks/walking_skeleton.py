"""Comparable cooperative checkpoint smoke benchmark (not a performance claim)."""
from __future__ import annotations
import argparse
import asyncio
import platform
import statistics
import time
from perfectio import Runtime, checkpoint

async def worker(checkpoints: int) -> None:
    for _ in range(checkpoints):
        await checkpoint()

def perfectio_workload(tasks: int, checkpoints: int) -> None:
    runtime = Runtime()
    for index in range(tasks):
        runtime.kernel._spawn(worker(checkpoints), name=f"bench-{index}")
    while len(runtime.kernel.scheduler):
        runtime.kernel.run_until_idle()

async def asyncio_workload(tasks: int, checkpoints: int) -> None:
    await asyncio.gather(*(worker_asyncio(checkpoints) for _ in range(tasks)))

async def worker_asyncio(checkpoints: int) -> None:
    for _ in range(checkpoints):
        await asyncio.sleep(0)

def measure(fn, repeats: int) -> list[float]:
    values = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        values.append(time.perf_counter() - start)
    return values

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", type=int, default=100)
    parser.add_argument("--checkpoints", type=int, default=100)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if min(args.tasks, args.checkpoints, args.repeats) < 1:
        parser.error("tasks, checkpoints and repeats must all be positive")
    perfectio = measure(lambda: perfectio_workload(args.tasks, args.checkpoints), args.repeats)
    asyncio_times = measure(lambda: asyncio.run(asyncio_workload(args.tasks, args.checkpoints)), args.repeats)
    print(f"Python: {platform.python_version()} | tasks={args.tasks} checkpoints={args.checkpoints}")
    print(f"PerfectIO native kernel median: {statistics.median(perfectio):.6f}s")
    print(f"asyncio median:                {statistics.median(asyncio_times):.6f}s")
    try:
        import uvloop
    except ImportError:
        print("uvloop: not installed (optional comparison skipped)")
    else:
        uvloop_times = measure(lambda: asyncio.run(asyncio_workload(args.tasks, args.checkpoints), loop_factory=uvloop.new_event_loop), args.repeats)
        print(f"uvloop median:                 {statistics.median(uvloop_times):.6f}s")
    print("Use as an initial smoke baseline only; no performance conclusion is implied.")

if __name__ == "__main__":
    main()
