# PerfectIO
## Architecture and Design Specification

**Status:** Draft 0.1  
**Project:** PerfectIO  
**Package:** `perfectio`  
**Language:** Python  
**Initial implementation:** Pure Python  
**Native optimization:** Cython  
**Architecture:** Backend-independent structured concurrency runtime

---

# 1. Executive Summary

PerfectIO is a modern structured concurrency library and asynchronous runtime for Python.

Its objective is to provide a consistent, safe, extensible, and high-performance programming model for asynchronous applications, infrastructure software, and concurrent systems.

PerfectIO takes inspiration from:

- **AnyIO:** familiar API design, backend abstraction, synchronization primitives, and interoperability.
- **Trio:** structured concurrency, nurseries, cancellation scopes, checkpoints, and predictable task lifetimes.
- **Curio:** small runtime kernel, explicit scheduling boundaries, and separation between coroutine operations and execution machinery.
- **Tokio:** scheduler architecture, cooperative scheduling, task wakeups, timers, and performance engineering.
- **sniffio:** lightweight runtime identification and context-aware runtime discovery.
- **asyncio:** mature Python asynchronous interfaces, ecosystem compatibility, task execution, event loops, and context propagation.
- **uvloop:** selective native optimization and Cython-based implementation techniques.

PerfectIO will not be a direct fork of any of these projects.

Instead, it will establish its own architecture and implementation while retaining familiar programming patterns wherever possible.

## 1.1 Vision

Build a general-purpose Python concurrency library that makes structured concurrency straightforward for application developers while allowing runtime developers to optimize execution internals independently.

PerfectIO should eventually support:

1. Structured concurrency.
2. Cooperative task scheduling.
3. Cancellation scopes and deadlines.
4. Synchronization and communication primitives.
5. Asynchronous streams and networking.
6. Thread and subprocess integration.
7. Multiple execution backends.
8. Runtime instrumentation and diagnostics.
9. Native execution optimizations.
10. Future actor-based concurrency as a separate higher-level abstraction.

## 1.2 Design Principles

The project follows these principles:

- Familiar API semantics over unnecessary API innovation.
- Structured concurrency by default.
- Explicit task ownership and lifecycle management.
- Predictable cancellation and resource cleanup.
- Backend independence.
- A small, understandable runtime core.
- Pure Python as the reference implementation.
- Cython as an optional implementation optimization.
- Performance decisions based on benchmarks.
- Compatibility with the existing Python asynchronous ecosystem.
- No unnecessary dependency on application frameworks.

---

# 2. Inspiration and Architectural References

PerfectIO should learn from existing systems without inheriting their architectural limitations.

| Project | Concepts to adopt |
|---|---|
| AnyIO | API conventions, backend abstraction, streams, synchronization |
| Trio | Task groups, cancellation scopes, checkpoints, fairness |
| Curio | Kernel boundaries, scheduling operations, minimal runtime |
| Tokio | Scheduler design, wakeups, cooperative budgeting, timers |
| sniffio | Runtime detection and context propagation |
| asyncio | Ecosystem interoperability, Futures, event-loop integration |
| uvloop | Cython implementation and native performance optimization |

## 2.1 API Familiarity

The initial public API should be recognizable to developers familiar with Trio and AnyIO.

For example:

```python
import perfectio


async def main():
    async with perfectio.create_task_group() as group:
        group.start_soon(fetch_users)
        group.start_soon(fetch_products)


perfectio.run(main)
```

Cancellation:

```python
async with perfectio.fail_after(10):
    await perform_operation()
```

And:

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    print("Operation timed out")
```

PerfectIO should study the exact behavioral contracts of Trio and AnyIO rather than merely copying method names.

Familiarity should include exception propagation, cancellation behavior, task ownership, and resource cleanup.

---

# 3. High-Level Architecture

PerfectIO is divided into distinct architectural layers.

```text
                         APPLICATIONS
                              |
              +---------------+---------------+
              |               |               |
           Web Apps       Infrastructure    Workers
              |               |               |
              +---------------+---------------+
                              |
                     PERFECTIO PUBLIC API
                              |
       +----------------------+----------------------+
       |                      |                      |
  Task Management       Cancellation             Primitives
       |                      |                      |
       +----------------------+----------------------+
                              |
                     CONCURRENCY CORE
                              |
       +----------------------+----------------------+
       |                      |                      |
  Task Lifecycle          Scheduler              Runtime Context
       |                      |                      |
       +----------------------+----------------------+
                              |
                     BACKEND INTERFACE
                              |
              +---------------+---------------+
              |               |               |
           Asyncio       Native Runtime    Other Adapters
              |               |               |
              +---------------+---------------+
                              |
                     EXECUTION ENGINE
                              |
                 +------------+------------+
                 |                         |
            Python Engine             Cython Engine
                 |                         |
                 +------------+------------+
                              |
                       I/O INTEGRATION
                              |
                Sockets / Timers / Threads /
                Subprocesses / Networking
```

The architecture must keep public API semantics separate from backend-specific implementation details.

A backend should not determine the meaning of task ownership or cancellation.

---

# 4. Runtime Context

Runtime Context provides the mechanism for identifying and accessing the active PerfectIO runtime.

It is inspired by sniffio.

## 4.1 Responsibilities

- Identify the active runtime.
- Track runtime identity within asynchronous execution contexts.
- Provide runtime capability information.
- Support context propagation.
- Provide a stable boundary between public APIs and backend implementations.

## 4.2 Proposed API

```python
from perfectio.runtime import (
    get_runtime,
    current_runtime,
    require_runtime,
)
```

Example:

```python
runtime = get_runtime()

print(runtime.name)
print(runtime.backend)
```

## 4.3 Context Management

Use Python `ContextVar` for asynchronous execution context propagation.

```python
from contextvars import ContextVar

_current_runtime = ContextVar(
    "perfectio_current_runtime",
    default=None,
)
```

Runtime context must be explicitly established when entering a runtime and restored when leaving it.

Important requirements:

- Correct context restoration.
- Task-local context isolation.
- Explicit thread-boundary propagation.
- Independent initialization in processes and subinterpreters.
- Separation of runtime identity from application task identity.

Runtime context should remain a lightweight pure-Python component.

---

# 5. Concurrency Core

The concurrency core is the central architectural component.

It owns task lifecycle, task relationships, cancellation, scheduling contracts, and synchronization semantics.

## 5.1 Task Management

PerfectIO tasks represent independently scheduled asynchronous operations.

Each task must have:

- Unique task identity.
- Parent ownership information.
- Execution state.
- Coroutine reference.
- Result or exception.
- Cancellation state.
- Execution context.
- Instrumentation metadata.

### Task State Model

```python
from enum import IntEnum


class TaskState(IntEnum):
    CREATED = 0
    RUNNABLE = 1
    RUNNING = 2
    WAITING = 3
    SUCCEEDED = 4
    FAILED = 5
    CANCELLED = 6
```

Terminal states:

- SUCCEEDED
- FAILED
- CANCELLED

The implementation must enforce valid state transitions.

## 5.2 Task Metadata

Public diagnostic metadata can use dataclasses.

```python
from dataclasses import dataclass
from enum import IntEnum


@dataclass(slots=True)
class TaskMetadata:
    task_id: int
    parent_id: int | None = None
    name: str | None = None
    state: TaskState = TaskState.CREATED
```

Public metadata should remain separate from the internal execution control block.

## 5.3 Task Groups

Task groups are the primary structured concurrency mechanism.

Responsibilities:

- Create child tasks.
- Maintain parent-child ownership.
- Wait for all child tasks.
- Propagate child failures.
- Cancel remaining children when required.
- Aggregate concurrent exceptions.
- Guarantee completion before scope exit.

Example:

```python
async with perfectio.create_task_group() as group:
    group.start_soon(fetch_customer)
    group.start_soon(fetch_orders)
    group.start_soon(update_inventory)
```

Task groups must have well-defined failure and cancellation semantics.

A task group cannot exit normally while an owned child task is still executing.

---

# 6. Cancellation Architecture

Cancellation is a fundamental runtime capability, not an optional task-management feature.

PerfectIO will initially adopt Trio-inspired cancellation semantics.

## 6.1 Cancellation Requirements

- Cooperative cancellation.
- Cancellation propagation through task ownership.
- Nested cancellation scopes.
- Deadlines and timeouts.
- Cancellation shielding.
- Predictable cleanup.
- Defined cancellation checkpoints.
- No silent loss of cancellation requests.

## 6.2 Proposed API

```python
async with perfectio.CancelScope():
    await perform_operation()
```

Timeout:

```python
async with perfectio.fail_after(10):
    await perform_operation()
```

Timeout without propagating the timeout exception:

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    handle_timeout()
```

Shielding:

```python
with perfectio.CancelScope(shield=True):
    await flush_data()
```

## 6.3 Cancellation Design Requirements

The specification must define:

- Nested scope behavior.
- Cancellation precedence.
- Repeated cancellation.
- Deadline propagation.
- Shielding rules.
- Cancellation suppression.
- Cleanup execution.
- Parent-child cancellation.
- Interaction with task-group failures.

Cancellation semantics should be consistent regardless of execution backend.

---

# 7. Checkpoints and Cooperative Scheduling

PerfectIO must provide explicit cooperative scheduling boundaries.

A task should not monopolize the execution runtime indefinitely.

## 7.1 Checkpoint API

```python
await perfectio.lowlevel.checkpoint()
```

A checkpoint should provide the appropriate opportunity for:

- Cancellation delivery.
- Scheduler fairness.
- Other runnable tasks to execute.

Additional low-level operations may include:

```python
await perfectio.lowlevel.cancel_shielded_checkpoint()
```

## 7.2 Cooperative Scheduling

The scheduler should eventually support configurable cooperative execution budgets.

The design should consider:

- Maximum execution between checkpoints.
- Ready queue fairness.
- Wakeup ordering.
- Starvation prevention.
- Task scheduling priorities.
- Optional eager execution policies.

Eager task execution should be investigated as an optimization, not made the default until its ordering and fairness implications are understood.

---

# 8. Scheduler Architecture

The scheduler should be independently designed and tested.

The initial implementation may use asyncio as its execution backend, but the architecture must not make asyncio-specific behavior part of the public concurrency contract.

## 8.1 Scheduler Responsibilities

- Task scheduling.
- Ready queue management.
- Waiting-task registration.
- Task wakeups.
- Timer management.
- Cancellation delivery.
- Checkpoint handling.
- Exception propagation.
- Runtime shutdown.

## 8.2 Initial Scheduler Model

Start with a single-threaded cooperative scheduler per runtime.

Initial components:

```text
Scheduler
    |
    +-- ReadyQueue
    |
    +-- WaitingRegistry
    |
    +-- TimerHeap
    |
    +-- WakeupManager
    |
    +-- TaskRegistry
    |
    +-- CancellationManager
```

Do not introduce work-stealing or multithreaded scheduling into the first implementation.

Those features should be considered only after the basic scheduler is correct and benchmarked.

## 8.3 Future Scheduler Research

Tokio and Go runtime architectures should be studied for:

- Work stealing.
- Scheduling fairness.
- Task wakeups.
- Cooperative budgeting.
- Queue contention.
- Timer efficiency.
- Runtime scalability.

These are future engineering directions, not first-release requirements.

---

# 9. Backend Architecture

Backend independence is a foundational requirement.

The public API must not be tightly coupled to asyncio.

## 9.1 Initial Backend

The first execution backend will be asyncio.

This gives PerfectIO access to the mature Python asynchronous ecosystem while we establish our own API and semantics.

## 9.2 Native Backend

A future independent scheduler will implement the same public contracts.

This backend should be developed only after the reference implementation and benchmarks establish the required behavior.

## 9.3 Trio Interoperability

Trio interoperability should be investigated as a separate integration concern.

PerfectIO should not claim that it can transparently execute arbitrary Trio and asyncio code under one scheduler.

Backend-specific cancellation, task ownership, and context behavior must be handled explicitly.

## 9.4 Backend Contract

The backend interface should provide operations for:

- Running asynchronous execution.
- Scheduling tasks.
- Suspending and waking tasks.
- Managing timers.
- Accessing clocks.
- Thread interaction.
- Subprocess integration.
- Runtime shutdown.

The contract must remain small and should not expose implementation-specific objects unnecessarily.

---

# 10. Synchronization and Communication Primitives

PerfectIO should provide familiar synchronization primitives.

Initial API inventory:

| Primitive | Purpose |
|---|---|
| Lock | Mutual exclusion |
| Event | Task notification |
| Semaphore | Concurrent access control |
| CapacityLimiter | Resource concurrency limits |
| Condition | Condition-based synchronization |
| ResourceGuard | Prevent conflicting resource access |
| MemoryObjectStream | In-memory asynchronous communication |

Example:

```python
lock = perfectio.Lock()

async with lock:
    await update_shared_resource()
```

## 10.1 Streams

Memory streams should support:

- Bounded buffering.
- Optional unbounded buffering.
- Sender and receiver separation.
- End-of-stream semantics.
- Resource closure.
- Backpressure.
- Cancellation-safe communication.

Channels and streams are useful lower-level primitives.

They should not replace structured task ownership as the primary programming model.

## 10.2 Actor Model

Actors are explicitly outside the initial concurrency core.

However, the concurrency architecture should not prevent a future actor layer.

An actor system can later build on:

- Task groups.
- Memory streams.
- Cancellation scopes.
- Task scheduling.
- Runtime context.

---

# 11. Runtime Services

The library should progressively provide common asynchronous runtime services.

Proposed areas:

- Clocks and timers.
- Thread execution.
- Cross-thread communication.
- Subprocess management.
- Asynchronous networking.
- TCP and UDP streams.
- File integration.
- DNS integration.
- Resource lifecycle management.

These components should be introduced incrementally.

The first release should not attempt to replace the entire asyncio networking ecosystem.

---

# 12. Python and Cython Implementation Strategy

PerfectIO will have a Python reference implementation and an optional native optimization layer.

## 12.1 Pure Python Reference

The Python implementation defines the expected behavior.

It should be:

- Readable.
- Testable.
- Portable.
- Easy to debug.
- Suitable for correctness testing.

## 12.2 Cython Native Components

Cython may be used for performance-sensitive internals.

Potential targets:

- Task control blocks.
- Scheduler queues.
- Timer structures.
- Wakeup bookkeeping.
- Cancellation bookkeeping.
- Synchronization internals.
- Memory-management optimizations.

Example conceptual control block:

```cython
cdef class TaskControlBlock:
    cdef public long task_id
    cdef public int state
    cdef public bint cancel_requested

    cdef object coroutine
    cdef object context
    cdef object result
    cdef object exception
```

The public API should not expose these implementation details.

## 12.3 Optimization Rules

- Benchmark before optimization.
- Maintain behavioral equivalence.
- Avoid premature Cythonization.
- Preserve a usable Python implementation.
- Keep native extensions optional where practical.
- Measure memory consumption as well as execution speed.

Cython does not automatically remove GIL limitations. Free-threading support should be a separate research and engineering effort.

---

# 13. Runtime Instrumentation and Diagnostics

Instrumentation should be designed into the architecture rather than added after the runtime becomes difficult to inspect.

Potential capabilities:

- Task lifecycle events.
- Task tree inspection.
- Current task identification.
- Scheduler statistics.
- Cancellation diagnostics.
- Runtime health information.
- Slow-task detection.
- Task execution timing.
- Queue and timer metrics.
- Resource leak detection.

An initial conceptual API:

```python
for task in perfectio.get_running_tasks():
    print(task.name, task.state)
```

Instrumentation must not impose significant overhead when disabled.

---

# 14. Testing Strategy

Correctness is more important than early performance claims.

The test suite should include:

## 14.1 Task Lifecycle

- Task creation.
- Task completion.
- Task failure.
- Child task ownership.
- Task group shutdown.
- Exception propagation.

## 14.2 Cancellation

- Cancellation at checkpoints.
- Nested cancellation scopes.
- Shielding.
- Timeout behavior.
- Cancellation during cleanup.
- Repeated cancellation.
- Cancellation suppression.

## 14.3 Synchronization

- Lock fairness.
- Event notification.
- Semaphore limits.
- Condition wakeups.
- Stream backpressure.
- Concurrent access stress tests.

## 14.4 Runtime Reliability

- Task leaks.
- Memory leaks.
- Deadlocks.
- Starvation.
- Race conditions.
- Unexpected scheduler shutdown.
- Context propagation.
- Thread-boundary behavior.

## 14.5 Backend Conformance

All supported backends should pass a common behavioral test suite.

A backend must not be considered supported simply because basic examples execute successfully.

---

# 15. Benchmarking Strategy

Performance optimization should use a reproducible benchmark suite.

Initial benchmarks:

| Benchmark | Measurement |
|---|---|
| Task creation | Tasks per second |
| Task completion | Completion throughput |
| Context switching | Scheduling overhead |
| Task groups | Creation and shutdown cost |
| Cancellation | Cancellation propagation latency |
| Synchronization | Lock and semaphore throughput |
| Streams | Message throughput |
| Timers | Timer scheduling and wakeup latency |
| Networking | TCP throughput and concurrency |
| Memory | Memory per task |
| Fairness | Scheduling latency distribution |

Test at multiple task counts, including 10K, 100K, and 1M where practical.

Compare against:

- asyncio.
- uvloop.
- AnyIO.
- Trio.

Benchmarks should distinguish runtime overhead from I/O and application overhead.

No performance superiority should be claimed until independently reproducible measurements support it.

---



---

# 17. Development Roadmap

## Phase 1 — Architectural Foundation

Define:

- Public API contracts.
- Task lifecycle.
- Task group semantics.
- Cancellation behavior.
- Checkpoint behavior.
- Backend interface.
- Runtime context.
- Exception propagation.

Deliverable: Architecture specification and executable behavioral tests.

## Phase 2 — Pure Python Implementation

Implement:

- `run()`.
- `create_task_group()`.
- Task lifecycle.
- Cancellation scopes.
- Checkpoints.
- Basic synchronization.
- Asyncio backend.

Deliverable: First usable experimental release.

## Phase 3 — Complete Core

Implement:

- Streams.
- Thread interaction.
- Timers.
- Instrumentation.
- Testing utilities.
- Backend conformance tests.

Deliverable: General-purpose concurrency library suitable for real applications.

## Phase 4 — Independent Scheduler

Develop:

- Ready queue.
- Waiting-task registry.
- Timer heap.
- Wakeup manager.
- Independent scheduling contracts.

Deliverable: Experimental native runtime.

## Phase 5 — Native Optimization

Introduce Cython for measured hot paths.

Deliverable: Optional optimized execution implementation.

## Phase 6 — Ecosystem Integrations

Investigate:

- Trio interoperability.
- Celery.
- Kombu.
- Web frameworks.
- Other Python infrastructure libraries.

Deliverable: Broader adoption and integration ecosystem.

---

# 18. Non-Goals for the Initial Release

The following should not be part of the first implementation:

1. Distributed actor systems.
2. Actor supervision trees.
3. Distributed task queues.
4. A replacement for multiprocessing.
5. A replacement for every asyncio API.
6. Work-stealing schedulers.
7. Mandatory Cython compilation.
8. Mandatory native networking.
9. Free-threaded Python support guarantees.
10. Automatic compatibility with every asynchronous framework.

These areas may become future extensions, but they should not delay a correct structured concurrency foundation.

---

# 19. Initial Architectural Decisions

| Decision | Initial direction |
|---|---|
| Project identity | General-purpose Python concurrency library |
| Project name | PerfectIO |
| Public API | Familiar Trio/AnyIO-inspired semantics |
| Reference semantics | Structured concurrency with strong task ownership |
| Initial backend | asyncio |
| Future backend | Independent PerfectIO scheduler |
| Runtime identification | sniffio-inspired |
| Task model | Explicit lifecycle and ownership |
| Cancellation | Trio-inspired cancellation scopes |
| Synchronization | AnyIO/Trio-inspired |
| Native optimization | Optional Cython |
| Actors | Future higher-level extension |
| Celery | First major external integration, not a core dependency |

---

# 20. Open Design Questions

The following questions require further specification before implementation:

1. How closely should PerfectIO reproduce AnyIO's public API?
2. Should task groups expose Trio-like `start()` in addition to `start_soon()`?
3. What should the exact cancellation exception hierarchy look like?
4. Should the runtime initially delegate all scheduling to asyncio or own a task scheduler over asyncio's lower-level primitives?
5. What is the minimum backend contract needed for an independent scheduler?
6. How should context propagation behave across threads and subprocesses?
7. Should eager execution be an optional scheduling policy?
8. Which stream and synchronization APIs should be included in the first release?
9. What Python versions should be supported?
10. What performance and reliability thresholds should gate the first stable release?

These questions should be resolved through focused design documents and executable tests.

---

# 21. Conclusion

PerfectIO aims to combine the programming ergonomics and structured concurrency guarantees of Trio and AnyIO with an independently designed execution architecture inspired by Curio and Tokio.

Its implementation will begin with pure Python and asyncio interoperability.

Once the public semantics are stable, PerfectIO can develop its own scheduler and selectively introduce Cython optimizations.

The primary goal is not merely to make asynchronous Python faster.

It is to create a reliable, understandable, extensible concurrency foundation for Python that developers can use without needing to understand the internals of its execution engine.

**PerfectIO: Structured concurrency for modern Python.**
