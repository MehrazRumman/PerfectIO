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
