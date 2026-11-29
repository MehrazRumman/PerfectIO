<<<<<<< HEAD
# PerfectIO — Phase 2 kernel walking skeleton

This is an intentionally small, pure-Python Phase 2 draft based on Architecture Specification v0.2, CEP-001 v0.3, CEP-002 v0.3 and CEP-003 v0.6.1.

It demonstrates an independent kernel advancing native Python coroutines, an independent FIFO scheduler, task lifecycle transitions, per-task `contextvars.Context`, a single `checkpoint` trap, batched `run_until_idle()`, a minimal native `run()` loop, and loud rejection of unsupported yields. It does not use `asyncio.Task` to execute PerfectIO tasks.

## Quick start

```python
from perfectio import checkpoint, run

async def main():
    print("before")
    await checkpoint()
    print("after")
    return 42

assert run(main()) == 42
```

## Status and deliberate exclusions

This is a Phase 2 walking skeleton, not a usable structured-concurrency release. It intentionally does not implement task groups, waits/reschedule, abort registrations, timers, cancellation delivery, sleep, I/O, inbox/thread wakeups, hosted modes, uvloop integration, instruments, or shutdown cancellation. Those belong to later phases in CEP-003 §24. The internal `_spawn` exists to test kernel scheduling; it is not a public task-spawning API and does not yet provide CEP-001 ownership guarantees.

The benchmark is a smoke baseline only. Its workloads are not semantically equivalent and must not be used to claim a performance advantage. Run it on Python 3.14/3.15 after installing the project; this environment's test run may use an older interpreter and is not a target-version certification.
=======
# PerfectIO CI foundation draft

This directory contains a standalone CI configuration proposal intended for a
separate CI PR. It does not change the existing Phase 1 or Phase 2 draft PRs.

## Files

- `tox.toml`: tox environments using the tox-uv runner.
- `.github/workflows/ci.yml`: fast PR checks (Ruff + Python 3.14/3.15 tests).
- `.github/workflows/memory.yml`: pytest-memray checks, path-filtered on PRs and
  also scheduled/manual.
- `.github/workflows/profiling.yml`: scheduled/manual Scalene profiling.

## Local usage

Install the tox plugins into the same environment as tox:

```console
python -m pip install --upgrade "tox>=4.20" tox-uv tox-docker
```

Then run:

```console
tox run -e lint,py314,py315
tox run -e memray
SCALENE_TARGET=benchmarks/run.py tox run -e scalene
```

## Important integration notes

1. The project is assumed to use a `src/perfectio` package layout and a `tests/`
   directory. Adjust the coverage source or test path if the repository differs.
2. `tox-docker` is installed in the tox host environment, but no Docker service
   is started by these fast jobs. Add tox-docker service declarations only when
   a test environment actually needs a broker, database, or other container.
3. The Scalene workflow expects a real benchmark entry point. The initial
   `benchmarks/run.py` path is a deliberate placeholder until the benchmark
   harness exists; the workflow accepts another target via manual dispatch.
4. `pytest-memray` instruments the test run. As the project grows, mark focused
   allocation-sensitive tests and narrow the Memray job to those tests if a full
   instrumented suite becomes too slow. Add measured `limit_memory` and
   `limit_leaks` budgets only after establishing stable baselines.
5. `type` is provided as an opt-in tox environment, not a required CI check,
   until PerfectIO's typing configuration and baseline are agreed.
6. The test matrix is Linux-only for fast feedback. Add macOS/Windows jobs when
   native I/O driver coverage makes cross-platform behavior testable.

## Scope

This is a CI scaffold, not a claim that every command has been validated against
PerfectIO's current repository tree. It intentionally avoids inventing Docker
services, benchmark modules, type-checking policy, or memory budgets that have
not yet been established.
>>>>>>> cc4e20d88ce8bb845a21f482e3c42b5a068d2a2a
