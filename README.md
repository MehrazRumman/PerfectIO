# PerfectIO

**PerfectIO** is an independent structured-concurrency runtime and asynchronous execution engine for modern Python (**Python 3.14+**).

It pairs a familiar **Trio / AnyIO-style structured-concurrency API** with an independently designed **kernel, scheduler, and I/O-driver architecture** inspired by Curio and Tokio. Rather than wrapping `asyncio`, PerfectIO owns its task lifecycle, coroutine stepping, scheduling, cancellation delivery, and I/O integration—while offering explicit compatibility with `asyncio` and `uvloop` as integration options.

> **Status:** Early Pre-Alpha (**Phase 2 complete; Phase 3 in progress**). Not yet a full structured-concurrency release.

---

## Why PerfectIO?

- **Structured concurrency by default:** Tasks live inside explicit scopes and task groups with clear ownership—no fire-and-forget task leaks.
- **Independent kernel & scheduler:** Native Python coroutines are stepped directly by PerfectIO's kernel via explicit traps, decoupled from `asyncio.Task`.
- **Clean architectural boundaries:** Strict separation between the public API, kernel, scheduler, cancellation, and OS I/O drivers.
- **Compatibility without lock-in:** `asyncio` and `uvloop` are supported as optional integration layers, not architectural foundations.

---

## Architecture Overview

```text
  Public API          TaskGroups, CancelScopes, Streams, Sync Primitives
      │
  Runtime             Lifecycle, Runtime Context, Diagnostics, Configuration
      │
  Kernel              TCBs, Coroutine Stepping, Trap Dispatch, Waits & Wakeups
      │
  Scheduler           Runnable Queues & Scheduling Policies
      │
  I/O Drivers         Native OS I/O Drivers  |  Optional asyncio / uvloop Adapters
```

See [High-level-architectural-design.md](High-level-architectural-design.md) for the full specification.

---

## Quick Start (Current Prototype)

Requires **Python 3.14+**.

```python
from perfectio import checkpoint, run


async def main() -> int:
    print("before")
    await checkpoint()
    print("after")
    return 42


assert run(main()) == 42
```

### What works today vs. what's next

- **Implemented (Phase 2 & early Phase 3):** `Runtime` & `run()`, `Kernel` with `TaskControlBlock` lifecycle states, `Scheduler` protocol + `FIFOReadyQueue`, per-task `contextvars.Context`, `checkpoint()` / `wait()` / `reschedule()` traps, `WaitRegistration` + weakref `Waker`, and `CancelScope` state model.
- **Upcoming (Phase 3+):** timers & deadlines, cross-thread inbox, deterministic clock & testing helpers, kernel-integrated cancellation delivery, native I/O drivers, `TaskGroup`, synchronization primitives, streams, and `asyncio` compatibility.

---

## Development & Testing

```bash
# Create and activate a Python 3.14+ virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install in editable mode with test dependencies
pip install -e ".[test]"

# Run the test suite
pytest
```

Or run lint and target-version matrices via `tox` ([tox.toml](tox.toml)):

```bash
python -m pip install --upgrade "tox>=4.20" tox-uv
tox run -e lint,py314,py315
```

---

## Design Documents & CEPs

| Document | Focus |
|---|---|
| [High-level-architectural-design.md](High-level-architectural-design.md) | Full architecture specification, invariants, and 10-phase roadmap |
| [0.Semantic_Reference_Matrix.md](0.Semantic_Reference_Matrix.md) | Observable semantic & conformance requirements |
| [1.Task_Model_and_Structured_Concurrency_Semantics.md](1.Task_Model_and_Structured_Concurrency_Semantics.md) | CEP-001: Task lifecycle, ownership, and `TaskGroup` |
| [2.Cancellation_Scopes_and_Exception_Propagation.md](2.Cancellation_Scopes_and_Exception_Propagation.md) | CEP-002: `CancelScope`, deadlines, shielding, and `ExceptionGroup` |
| [3.Runtime_Context_and_Kernel_Architecture.md](3.Runtime_Context_and_Kernel_Architecture.md) | CEP-003: Runtime context, kernel, scheduler, and I/O architecture |
| [4.PerfectIO_Public_API_and_Package_Architecture.md](4.PerfectIO_Public_API_and_Package_Architecture.md) | CEP-004: Public API and package layout |
| [docs/phase-2-scope.md](docs/phase-2-scope.md) | Phase 2 scope and deferred items |
| [docs/implementation-notes.md](docs/implementation-notes.md) | Draft coverage and integration notes |

---

## License

[AGPL-3.0-only](LICENSE)
