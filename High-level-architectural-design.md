# PerfectIO
# Architecture and Design Specification

**Status:** Draft  
**Version:** 0.3  
**Aligned with:** CEP-003 0.6.1  
**Project:** PerfectIO  
**Package:** `perfectio`  
**Language:** Python  
**Minimum Python version:** 3.14  
**Initial CI versions:** Python 3.14 and 3.15  
**Reference implementation:** Pure Python  
**Native optimization:** Optional Cython, with other native approaches evaluated when justified  
**Architecture:** Independent structured-concurrency runtime, kernel, scheduler, and I/O-driver system

---

## Changes from 0.2

This revision reconciles the architecture overview with CEP-003 0.6.1, as section 22 requires when a detailed CEP changes. Section numbering is unchanged.

| Area | Change |
|---|---|
| Layer diagram and ownership (section 4) | Waits, wakers and timers move from the scheduler layer into the kernel. The scheduler is narrowed to ready queue plus policy. The inbox and the three driver forms are shown. |
| Execution modes (section 5.2) | Native, hosted-owned and hosted-embedded modes are named, with a pointer to CEP-003 section 7.1. |
| Kernel operations (section 6.3) | Replaced the open-ended operation list with the three traps defined in CEP-003 section 8.3. |
| Scheduler (section 9) | Eligibility checks are kernel-owned. Batching and step budget are described. |
| Waits and wakeups (section 10) | Registration lifecycle matches CEP-003 section 11.2 (`ABORTED`; timeouts are not a registration outcome). Added the abort contract, generations, the lost-wakeup rule and the single-owner-thread rule. |
| Timers (section 10.5) | Timers are kernel-owned, use a heap with lazy deletion, and read time through an injectable clock. |
| Testing (section 18) | New section 18.8 lists the determinism facilities from CEP-003 section 23.1. |
| Roadmap (section 20) | Phase order now matches CEP-003 section 24, which the implementation notes already follow. |
| Decisions and open questions (sections 23 and 24) | Questions resolved in CEP-003 0.6 are recorded as decisions. |

---

# 1. Executive Summary

PerfectIO is a general-purpose structured-concurrency library and independent asynchronous runtime for Python.

Its objective is to provide a consistent, safe, extensible, and high-performance programming model for asynchronous applications, infrastructure software, and concurrent systems.

PerfectIO combines familiar structured-concurrency semantics with an independently designed execution architecture.

Its public programming model takes inspiration primarily from Trio and AnyIO. Its internal kernel and scheduler architecture draws from Curio and Tokio. It also studies established Python and native runtime technologies, including asyncio, uvloop, and sniffio.

PerfectIO is not intended to be a wrapper around an existing asynchronous runtime, nor a direct fork of another concurrency library.

It will own its:

1. Runtime lifecycle and context.
2. Concurrency kernel.
3. Coroutine execution mechanism.
4. Task control blocks and task ownership.
5. Independent scheduler.
6. Runnable queues and wait queues.
7. Wakeup and waker coordination.
8. Timers and deadlines.
9. Cancellation delivery.
10. Synchronization and communication primitives.
11. I/O-driver architecture.
12. Runtime diagnostics and instrumentation.

The kernel will execute PerfectIO coroutines directly and interpret its own internal kernel operations. The scheduler will independently select runnable tasks. I/O drivers will integrate operating-system facilities and external events without owning PerfectIO task execution.

**asyncio is an optional compatibility integration**, primarily for existing asyncio-based libraries, Futures, drivers, and applications. It will not own PerfectIO task execution or scheduling.

**uvloop is an optional event-loop implementation available through asyncio compatibility.** It is not a separate PerfectIO concurrency engine or scheduler.

The initial implementation will be single-threaded and cooperative, with a pure-Python reference implementation. Native extensions and advanced scheduling techniques will be considered only after correctness and performance baselines have been established.

The central architectural principle is:

> PerfectIO owns its concurrency model, kernel, scheduler, and task execution. External runtimes and event loops are integration options, not architectural foundations.

---

# 2. Vision and Objectives

## 2.1 Vision

Build a modern Python concurrency runtime that makes structured concurrency straightforward for application developers while allowing runtime developers to optimize execution internals independently.

PerfectIO should provide a familiar programming experience without inheriting unnecessary architectural constraints from existing runtimes.

The long-term vision includes:

1. Structured concurrency and task ownership.
2. Independent cooperative task scheduling.
3. Cancellation scopes and deadlines.
4. Synchronization and communication primitives.
5. Asynchronous streams and networking.
6. Thread and subprocess integration.
7. Native I/O-driver implementations.
8. Optional compatibility with existing asynchronous ecosystems.
9. Runtime instrumentation and diagnostics.
10. Native execution optimizations.
11. Future advanced scheduling and parallel execution research.
12. A future actor abstraction built above the concurrency foundation.

These capabilities will be introduced incrementally. The first releases will focus on a correct and understandable concurrency foundation rather than attempting to replace every existing asynchronous facility.

## 2.2 Design Principles

PerfectIO follows these principles:

- Structured concurrency by default.
- Familiar API semantics over unnecessary API innovation.
- Explicit task ownership and lifecycle management.
- Predictable cancellation and resource cleanup.
- An independent concurrency kernel.
- An independent scheduler.
- Clear separation between kernel, scheduler, and I/O drivers.
- A small and understandable runtime core.
- Public semantics independent of internal scheduling policies.
- Pure Python as the reference implementation.
- Native optimization based on measurable performance requirements.
- Explicit compatibility boundaries with external runtimes.
- No unnecessary dependency on application frameworks.
- No mandatory dependency on asyncio or uvloop in the core architecture.

---

# 3. Inspiration and Architectural References

PerfectIO will study established concurrency systems and reuse proven concepts where appropriate. It will not mechanically reproduce their internal implementations.

| Project | Architectural lessons |
|---|---|
| AnyIO | Familiar API conventions, synchronization, streams, compatibility patterns |
| Trio | Structured concurrency, task groups, cancellation scopes, checkpoints, fairness and resource safety |
| Curio | Small kernel, explicit kernel operations, coroutine execution and I/O-driver separation |
| Tokio | Task control blocks, scheduling, wakeups, wait coordination, timers and cooperative scheduling |
| sniffio | Runtime identification and interoperability conventions |
| asyncio | Python ecosystem compatibility, Futures, event-loop integration and existing drivers |
| uvloop | Optimized asyncio-compatible event-loop implementation and native implementation techniques |

These references serve different purposes.

### 3.1 Public API inspiration

Trio and AnyIO are the primary references for the public concurrency programming model.

PerfectIO should offer recognizable abstractions such as:

- Task groups.
- `start_soon()` and `start()`.
- Cancellation scopes.
- Deadlines and timeouts.
- Cooperative checkpoints.
- Synchronization primitives.
- Memory object streams.

Familiarity must extend to behavioral contracts, not just method names.

Task ownership, exception propagation, cancellation behavior, and resource cleanup must be explicitly specified.

### 3.2 Internal architecture inspiration

Curio and Tokio are the primary references for the internal runtime architecture.

Curio informs the separation between coroutine-facing operations, kernel responsibilities, and I/O drivers.

Tokio informs the design of task control blocks, runnable queues, wait coordination, wakers, timers, and cooperative scheduling.

PerfectIO will define its own Python-specific implementation and contracts.

### 3.3 Compatibility inspiration

asyncio provides a substantial existing Python ecosystem. PerfectIO should support interoperability without surrendering ownership of its tasks or scheduler.

uvloop may improve asyncio compatibility operations, but it does not replace the PerfectIO kernel or scheduler.

---

# 4. High-Level Architecture

PerfectIO is organized into distinct architectural layers with explicit ownership and dependency boundaries.

```text
                         APPLICATIONS
                              |
               +--------------+--------------+
               |              |              |
            Web Apps     Infrastructure    Workers
               |              |              |
               +--------------+--------------+
                              |
                      PERFECTIO PUBLIC API
                              |
       +----------------------+----------------------+
       |                      |                      |
  Structured Tasks       Cancellation          Synchronization
  and Task Groups         and Deadlines          and Streams
       |                      |                      |
       +----------------------+----------------------+
                              |
                      PERFECTIO RUNTIME
                              |
              +---------------+---------------+
              |               |               |
           Runtime         Diagnostics      Configuration
           Context        and Instruments  (options, clock, mode)
              |               |               |
              +---------------+---------------+
                              |
                  INDEPENDENT PERFECTIO KERNEL
                              |
     +------------+-----------+-----------+--------------+
     |            |           |           |              |
  Task/TCB      Trap       Wait regs    Timers      Cancellation
  manager    dispatcher    + wakers     (heap)        delivery
     |            |           |           |              |
     +------------+-----------+-----------+--------------+
                              |
                    KERNEL / SCHEDULER CONTRACT
                              |
                    INDEPENDENT SCHEDULER
                  (ready queue + policy only)
                              |
                      INBOX + DRIVER WAKEUP
                              |
                       I/O DRIVER INTERFACE
                              |
        +---------------------+----------------------+
        |                     |                      |
   Native driver       Host-driven driver      Test (fake) driver
  (selectors, ...)    (asyncio / uvloop loop)   (no real I/O)
        |                     |
        +----------+----------+
                   |
            OPERATING SYSTEM
```

This diagram represents logical responsibilities. It does not require every component to be implemented as a separate package or object in the first release. It matches the diagram in CEP-003 section 6.

Waits, wakers and timers belong to the kernel, not the scheduler. The scheduler only holds runnable tasks and decides their order. The inbox is the only way other threads and host loops reach the kernel (section 10.3).

## 4.1 Architectural boundaries

PerfectIO must maintain three fundamental boundaries.

**Concurrency boundary**

The kernel owns task execution, task lifecycle, task ownership, and the interpretation of kernel operations.

**Scheduling boundary**

The scheduler determines which eligible task receives the next execution opportunity.

**I/O boundary**

I/O drivers integrate operating-system readiness and external event sources and notify the runtime.

These boundaries must remain independent even if their initial implementations share a thread or internal data structures.

## 4.2 Architectural ownership

| Component | Owns | Must not own |
|---|---|---|
| Public API | User-facing semantics and abstractions | Scheduler implementation |
| Runtime | Runtime lifecycle, composition and configuration | External task execution |
| Kernel | Task execution, traps, TCBs, task lifecycle, cancellation delivery, shutdown | OS-specific polling policy |
| Wait/wakeup subsystem (in kernel) | Wait registrations, wakers, generations, abort calls | Coroutine execution outside kernel steps |
| Timer subsystem (in kernel) | Deadline registration, expiry and cleanup | Public timeout policy |
| Scheduler | Ready queue, selection policy, step batching | Waits, timers, cancellation semantics, task outcomes, `queued` flags |
| Cancellation subsystem | Scope ownership and cancellation state | Scheduler policy |
| I/O drivers | Readiness registration, polling or host integration, driver wakeup | PerfectIO task scheduling or execution |
| Host loop (hosted modes) | Calling into the kernel, supplying readiness and timer wakeups | PerfectIO tasks |
| Compatibility adapters | Translation between external interfaces | PerfectIO task ownership |

CEP-003 section 6.2 is the normative version of this table.

---

# 5. Runtime Architecture

The runtime is the logical execution environment for PerfectIO.

It composes the kernel, scheduler, I/O drivers, runtime context, configuration, and diagnostics.

## 5.1 Runtime responsibilities

The runtime is responsible for:

- Establishing runtime identity.
- Initializing the kernel and scheduler.
- Selecting and initializing I/O drivers.
- Establishing the root task context.
- Managing task ownership.
- Providing runtime configuration.
- Coordinating runtime lifecycle.
- Managing diagnostics and instrumentation.
- Coordinating orderly shutdown.

The runtime must not delegate ownership of PerfectIO tasks to an external event loop or task scheduler.

## 5.2 Runtime entry points

The primary standalone entry point is:

```python
import perfectio


async def main():
    ...


perfectio.run(main)
```

The embedded entry point is:

```python
async def main():
    ...


await perfectio.run_async(main)
```

The standalone entry point creates and owns the runtime lifecycle it starts.

The embedded entry point allows PerfectIO to operate within an existing asynchronous host application while retaining ownership of its own tasks and scheduler.

These entry points map to the execution modes defined in CEP-003 section 7.1:

| Mode | Entry point | Who drives the kernel |
|---|---|---|
| Native | `perfectio.run(main)` | PerfectIO's own loop on the calling thread |
| Hosted, owned loop | `perfectio.run(main, host="asyncio", loop_factory=...)` | A host loop that PerfectIO creates and closes |
| Hosted, embedded | `await perfectio.run_async(main)` | The caller's running loop, never created or closed by PerfectIO |
| Helper-thread bridge (deferred) | Used internally by a native runtime | Native loop, plus an asyncio loop in a helper thread |

Public semantics and kernel invariants are identical in every mode. The mode only decides who calls the kernel's `run_until_idle()` step and who supplies I/O and timer wakeups. uvloop is a `loop_factory` choice for a hosted mode, not a mode of its own.

The exact public signatures and configuration options are specified in CEP-004.

## 5.3 Runtime context

Runtime context identifies the active PerfectIO runtime and provides access to runtime-scoped information.

It should use Python `contextvars.ContextVar` for task-local context propagation.

Conceptual internal implementation:

```python
from contextvars import ContextVar

_current_runtime = ContextVar(
    "perfectio_current_runtime",
    default=None,
)
```

Runtime context must provide:

- Runtime identity.
- Runtime-scoped configuration.
- Access to the active runtime.
- Correct context restoration.
- Task-local isolation.
- Defined thread-boundary propagation.
- Independent initialization in processes and subinterpreters.

Runtime identity must remain separate from task identity and I/O-driver identity.

The public runtime access APIs are defined in CEP-004.

---

# 6. Independent Concurrency Kernel

The PerfectIO kernel is the central authority responsible for executing PerfectIO tasks.

It is an independent component from the first implementation, not a future replacement for asyncio task scheduling.

## 6.1 Kernel responsibilities

The kernel owns:

- Task registration and lifecycle.
- Coroutine execution.
- Kernel operation interpretation.
- Task state transitions.
- Task ownership coordination.
- Wait registration and removal.
- Wakeup coordination.
- Cancellation delivery coordination.
- Checkpoint processing.
- Timer integration.
- I/O notification integration.
- Task completion and failure.
- Runtime shutdown coordination.

The kernel should remain small and explicit. High-level application abstractions should be implemented above it.

## 6.2 Coroutine execution

PerfectIO will execute its own Python coroutines.

The kernel advances a coroutine using the Python coroutine protocol, including `send()` and `throw()` where appropriate.

Conceptually:

```python
result = coroutine.send(value)
```

and:

```python
result = coroutine.throw(exception)
```

The kernel interprets the internal operation yielded by a PerfectIO coroutine and determines the next action.

It may:

- Yield to the scheduler (`checkpoint`).
- Register a wait and suspend the task (`wait`).
- Wake a waiting task with an outcome (`reschedule`).
- Reject an unsupported yield with a `TypeError`.
- Complete or fail the task.

Timers and I/O interest are not kernel actions on yield. They are library code built on `wait` and `reschedule` (section 6.3).

PerfectIO must not use `asyncio.Task` as the execution mechanism for its own tasks.

The exact coroutine-stepping and kernel-operation contract belongs to CEP-003.

## 6.3 Kernel operations

PerfectIO defines a private internal operation protocol made of exactly three traps (CEP-003 section 8.3):

| Trap | Purpose |
|---|---|
| `checkpoint` | Yield to the scheduler, and deliver cancellation if deliverable. A preallocated singleton, so a bare checkpoint allocates nothing. |
| `wait(abort_fn)` | Suspend the current task until it is rescheduled. Every wait supplies an abort function (section 10.3). |
| `reschedule(task, outcome)` | Make a `WAITING` task runnable with a value or an exception. Idempotent, and a no-op for stale registrations. |

Everything else is library code built on these three. For example, `sleep()` registers a timer whose callback calls `reschedule`, then calls `wait` with an abort function that removes the timer. Lock waits and I/O readiness waits follow the same pattern.

Adding a trap requires a CEP-003 amendment and a demonstrated need that library code cannot meet.

A coroutine that yields anything other than a kernel trap (for example an asyncio Future) is rejected with an actionable `TypeError` raised at its await site (CEP-003 section 8.4). Foreign awaitables go through explicit adapters (section 14.3).

## 6.4 Kernel invariants

The kernel must preserve these invariants:

1. Every task has one authoritative lifecycle state.
2. Every structured child has one owning task group.
3. A task cannot execute while registered as waiting.
4. Terminal tasks cannot become runnable again.
5. A completed task cannot receive a valid wakeup.
6. A wait registration cannot be consumed more than once.
7. Cancellation cannot leave stale registrations that corrupt scheduler state.
8. PerfectIO tasks are advanced by their owning kernel.
9. Kernel operations cannot cause duplicate task execution.
10. Runtime shutdown cannot silently abandon owned tasks.

---

# 7. Task Model and Structured Concurrency

Task semantics are defined by CEP-001.

PerfectIO uses structured concurrency as its primary task-management model.

Every concurrent task must have an owner, a defined lifetime, and an observable outcome.

## 7.1 Task control blocks

Each task has an internal Task Control Block (TCB).

The TCB contains the mutable execution state needed by the kernel and scheduler.

Conceptual information includes:

- Task identifier.
- Task name.
- Task state.
- Parent task identifier.
- Task-group ownership.
- Coroutine reference.
- Execution context.
- Cancellation state.
- Wait registration.
- Result.
- Exception.
- Diagnostic metadata.

The TCB is an internal implementation detail.

Public introspection exposes immutable `TaskInfo` snapshots rather than mutable TCB objects.

## 7.2 Task states

The initial task lifecycle includes:

| State | Meaning |
|---|---|
| `CREATED` | Task has been created but is not yet scheduled |
| `RUNNABLE` | Task is eligible to execute |
| `RUNNING` | Task is currently executing |
| `WAITING` | Task is suspended awaiting an event or condition |
| `SUCCEEDED` | Task completed successfully |
| `FAILED` | Task terminated with an exception |
| `CANCELLED` | Task completed through cancellation |

Terminal states are `SUCCEEDED`, `FAILED`, and `CANCELLED`.

Internal implementation states may be added when required for cleanup or cancellation processing, provided they preserve the public lifecycle contract.

## 7.3 Task groups

Task groups are the primary structured-concurrency abstraction.

They provide:

- Child task creation.
- Parent-child ownership.
- Defined task lifetimes.
- Waiting for child completion.
- Failure propagation.
- Sibling cancellation when required.
- Exception aggregation.
- Cleanup before scope exit.

Example:

```python
async with perfectio.create_task_group() as group:
    group.start_soon(fetch_users)
    group.start_soon(fetch_products)
    group.start_soon(update_inventory)
```

`start_soon()` returns `None` and follows the documented deferred scheduling contract.

The startup handshake is provided by `start()` and `TaskStatus`, where a child explicitly signals that it has started.

Task results are not implicitly collected by task groups. Applications retain results through their own data structures or communication primitives.

A task group cannot exit normally while an owned child remains active.

## 7.4 Task introspection

Task introspection must not expose mutable scheduler or kernel internals.

The public API provides immutable snapshots through the concepts defined in CEP-001 and CEP-004.

---

# 8. Cancellation and Exception Architecture

Cancellation semantics are defined by CEP-002.

PerfectIO adopts cooperative, scope-based cancellation inspired by Trio.

Cancellation is a request with defined ownership, delivery points, cleanup guarantees, and observable outcomes.

## 8.1 Cancellation responsibilities

The cancellation subsystem is responsible for:

- Cancellation-scope ownership.
- Nested cancellation scopes.
- Cancellation requests.
- Cancellation state.
- Deadline propagation.
- Shielding.
- Cancellation suppression rules.
- Cleanup coordination.
- Interaction with task groups.

The kernel integrates cancellation delivery with task execution and checkpoints.

The scheduler does not independently decide cancellation policy.

## 8.2 Cancellation scopes

Cancellation scopes use synchronous context managers.

Example:

```python
with perfectio.CancelScope():
    await perform_operation()
```

Timeout:

```python
with perfectio.fail_after(10):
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

The precise semantics of these operations, including nested scope behavior and cancellation exception handling, belong to CEP-002.

## 8.3 Deadlines

Deadlines use a monotonic clock.

Nested deadlines must preserve the effective outer deadline. An inner scope must not extend the time limit imposed by an outer scope.

The timer subsystem delivers expiration notifications. The cancellation subsystem decides how those notifications affect cancellation scopes.

## 8.4 Exception propagation

Task-group failure and cancellation must follow the CEP-001 and CEP-002 contracts.

Concurrent failures must be preserved through appropriate `ExceptionGroup` or `BaseExceptionGroup` behavior.

Cancellation must remain distinguishable from ordinary application failures.

Cleanup must run according to the documented shielding and checkpoint rules.

---

# 9. Independent Scheduler Architecture

The PerfectIO scheduler is independent from the kernel and exists from the first implementation.

It is responsible for selecting runnable tasks and implementing scheduling policy.

## 9.1 Scheduler responsibilities

The scheduler manages:

- Ready queues.
- Task selection.
- Scheduling policy.
- Step batching.
- Scheduler lifecycle.

The kernel remains the authoritative owner of task execution and lifecycle transitions. The kernel also enforces runnable-task eligibility: only `RUNNABLE`, non-terminal, not-already-queued tasks are handed to the scheduler, and the kernel owns the `queued` flag. This keeps custom scheduler policies free of lifecycle logic (CEP-003 section 10.2).

The scheduler never executes tasks, and never touches waits, timers, cancellation state or task outcomes.

## 9.2 Initial scheduler model

The initial scheduler will be:

- Single-threaded.
- Cooperative.
- FIFO-based for its initial runnable queue.
- Independent of asyncio task scheduling.
- Integrated with explicit wait registrations.
- Integrated with idempotent wakeups.
- Integrated with an independent timer abstraction.

FIFO is an initial implementation policy, not a public guarantee that every task receives equal execution time.

Execution proceeds in **batches** (CEP-003 section 10.3). Each kernel iteration runs the tasks that were runnable when the iteration started. Tasks made runnable during a batch run in the next batch. This bounds the delay before I/O and timers are polled, even when tasks reschedule themselves in a tight loop. It also gives seeded schedule perturbation (section 18.8) a well-defined unit to shuffle.

An optional **step budget** caps how many steps one `run_until_idle()` call performs. Hosted modes require it, so the kernel cannot monopolize the host loop.

A second, throwaway scheduler policy is used only to test the kernel/scheduler contract. It is not a public feature.

## 9.3 Scheduling fairness

PerfectIO must distinguish between:

- Task eligibility.
- Task selection.
- Execution opportunity.
- Task progress.
- Cooperative yielding.
- Preemption.

PerfectIO will not promise arbitrary preemption of synchronous Python code.

Fairness guarantees must be documented and tested rather than inferred from the queue implementation.

## 9.4 Future scheduling research

The architecture should permit future investigation of:

- Cooperative scheduling budgets.
- Multiple runnable queues.
- Priority scheduling.
- Multiple scheduler workers.
- Work stealing.
- Cross-thread wakeups.
- Free-threaded Python execution.

These are future research areas and not initial release requirements.

---

# 10. Wait, Wakeup and Timer Architecture

Wait and wakeup coordination is a shared foundation for task suspension, synchronization, streams, cancellation, timers, and I/O.

## 10.1 Wait registrations

A wait registration represents a task waiting for a condition, resource, timer, I/O event, or external completion.

Potential wait sources include:

- Lock acquisition.
- Semaphore permits.
- Event notification.
- Condition notification.
- Stream data.
- Stream capacity.
- Timers.
- I/O readiness.
- External completion.

A task has at most one active primary wait registration. Wait-any and wait-all are composed above the kernel (for example through task groups) rather than built into it.

## 10.2 Wait lifecycle

A wait registration follows a controlled lifecycle (CEP-003 section 11.2):

```text
CREATED -> REGISTERED -+-> NOTIFIED   (reschedule with a value)
                       +-> ABORTED    (abort function returned SUCCEEDED)
                       +-> FAILED     (reschedule with an exception)
                       |
                       v
                    CONSUMED
```

Only one terminal outcome may consume a registration.

Each registration records the task's **generation** when it is created. A waker holding an older generation is stale, and calling it does nothing. This makes duplicate and late wakeups safe by construction.

Timeouts are not a registration outcome. A timer expiry notifies the owning cancellation scope, which requests cancellation (CEP-002). The resulting abort then follows the normal path.

## 10.3 Wakeups and wakers

A waker notifies the runtime that a suspended task may become runnable.

It does not execute the coroutine.

Wakeup behavior must be:

- Idempotent.
- Safe against duplicate notifications.
- Safe against task completion.
- Safe against cancellation.
- Safe against stale registrations.
- Safe under the documented external notification model.

The kernel processes wakeup notifications and makes eligible tasks runnable. The scheduler selects when they execute.

**Abort contract.** Every `wait()` supplies an abort function, which the kernel calls at most once when cancellation must interrupt the wait (CEP-003 section 11.3):

- `Abort.SUCCEEDED`: the operation has removed its own registration and released its resources (dequeued a waiter, cancelled a timer, removed an I/O interest). The task resumes with the cancellation exception.
- `Abort.FAILED`: the operation cannot be interrupted right now. The task stays `WAITING`, and the operation remains responsible for eventually calling `reschedule`. Cancellation stays pending and is delivered at the next deliverable point.

Abort functions run inside kernel code. They must be short, and must not block, yield or raise.

**Single-owner-thread rule.** Each kernel instance is owned by exactly one thread (CEP-003 section 11.7):

1. Only the owner thread touches kernel, scheduler, timer and TCB state.
2. Other threads and host loops only append to the kernel's thread-safe **inbox**, then call the driver's thread-safe `wakeup()`.
3. The kernel drains the inbox at the start of every `run_until_idle()`.

Calling other kernel APIs from a non-owner thread raises `RuntimeError`. This one rule covers thread offload, external completions and asyncio interop. It also keeps subinterpreter and free-threaded execution possible, with parallelism coming from multiple kernels rather than a shared one.

## 10.4 Lost-wakeup prevention

The implementation must prevent races between checking a condition, registering a waiter, and receiving a notification.

In a single-threaded cooperative kernel, that race can only happen if a checkpoint falls between the condition check and the registration. The rule for primitives is therefore: **check the condition and register the waiter with no intervening yield.**

Cross-thread and host-loop notifications arrive through the inbox, which is drained between steps, so they cannot interleave inside a step.

## 10.5 Timers

The timer subsystem is owned by the kernel and is independent of asyncio's timer APIs in every execution mode. In hosted modes, the kernel reports its `next_deadline` and the host arranges a wakeup.

Timers read time through an injectable clock (CEP-003 section 12.5). Production uses a monotonic clock. Tests use a mock clock with manual advance, and auto-jump to the next deadline when all tasks are blocked (section 18.8).

It must support:

- Monotonic deadline measurement.
- Timer registration.
- Timer expiration.
- Timer cancellation.
- Wait-registration resolution.
- Cleanup on task completion.
- Runtime shutdown cleanup.

The initial implementation is a heap-based deadline queue with lazy deletion. More complex structures, such as timer wheels, should be evaluated only if benchmarks justify them.

The timer subsystem provides notifications; cancellation policy remains the responsibility of the cancellation subsystem.

---

# 11. Checkpoints and Cooperative Execution

Checkpoints are the explicit boundaries through which tasks cooperate with the scheduler and cancellation system.

PerfectIO should distinguish:

1. Scheduling checkpoints.
2. Cancellation checkpoints.
3. Combined checkpoints.

The public low-level API is defined in CEP-004.

Conceptually:

```python
await perfectio.lowlevel.checkpoint()
```

and:

```python
await perfectio.lowlevel.cancel_shielded_checkpoint()
```

The kernel interprets checkpoint operations and returns control to the scheduler where appropriate.

Cancellation is delivered only at the permitted points specified by CEP-002.

The initial runtime is cooperative. CPU-bound synchronous code that does not yield can prevent other tasks from progressing.

Thread offloading and other blocking-operation integrations will be designed as separate runtime services.

---

# 12. Synchronization and Communication

Synchronization primitives are implemented above the kernel's wait-registration and wakeup mechanisms.

Their public contracts are defined by CEP-004, while cancellation safety and internal behavior are governed by CEP-002 and CEP-003.

Initial API inventory:

| Primitive | Purpose |
|---|---|
| `Lock` | Mutual exclusion |
| `Event` | Task notification |
| `Semaphore` | Concurrent access control |
| `Condition` | Condition-based synchronization |
| `CapacityLimiter` | Resource concurrency limits |
| `ResourceGuard` | Detect conflicting resource access |
| Memory object streams | In-memory asynchronous communication |

## 12.1 Primitive requirements

Each primitive must define:

- Its ownership and state invariants.
- Waiter registration.
- Wakeup behavior.
- Cancellation safety.
- Resource accounting.
- Closure and failure behavior where applicable.
- Fairness guarantees, if any.

The implementation may share internal wait and wakeup mechanisms, but should not force every primitive into an overly generic abstraction.

## 12.2 Memory object streams

Memory object streams should support:

- Bounded buffering.
- Zero-buffer rendezvous.
- Producer backpressure.
- Consumer waiting.
- Sender and receiver separation.
- End-of-stream behavior.
- Send-side and receive-side closure.
- Cancellation-safe communication.

Unbounded buffering, cloning semantics, and detailed closure behavior require explicit API decisions before stable release.

## 12.3 Actor model

Actors are outside the initial concurrency core.

The architecture should permit a future actor layer built on:

- Task groups.
- Memory streams.
- Cancellation scopes.
- Runtime context.
- Kernel-managed tasks.

Actor supervision and distributed actor systems are separate future concerns.

---

# 13. I/O and Runtime Services

I/O is a first-class architectural concern, but it does not own task execution.

PerfectIO will define an independent I/O-driver interface.

## 13.1 I/O-driver responsibilities

An I/O driver integrates external event sources with the PerfectIO runtime.

Depending on the implementation, it may provide:

- Socket readiness registration.
- File-descriptor readiness.
- External completion notifications.
- Event polling or waiting.
- Driver wakeups.
- Timer integration with event waiting.
- Registration removal.
- Driver shutdown and resource cleanup.

The driver reports readiness and completion to the kernel. It does not advance PerfectIO coroutines or select runnable tasks.

## 13.2 Native I/O direction

The primary architectural direction is an independent I/O-driver system.

The initial implementation should select a driver based on portability, supported operating systems, correctness, maintainability, and performance.

A portable selector-based implementation may be evaluated as an initial reference. Platform-specific facilities may be introduced where justified.

The driver contract must not be coupled to one polling mechanism.

This does not require the first release to replace every asyncio networking or file API.

## 13.3 I/O event flow

```text
Operating System
      |
      v
I/O Driver receives event
      |
      v
Driver notifies kernel or resolves wait
      |
      v
Kernel processes wakeup
      |
      v
Task becomes RUNNABLE
      |
      v
Scheduler selects task
      |
      v
Kernel resumes coroutine
```

This preserves the separation between external event processing and PerfectIO task scheduling.

## 13.4 Runtime services

Additional runtime services will be introduced incrementally:

- Clocks and timers.
- Thread execution.
- Cross-thread communication.
- Subprocess management.
- Asynchronous networking.
- TCP and UDP streams.
- File integration.
- DNS integration.
- Resource lifecycle management.

These services must use the runtime's documented integration boundaries.

---

# 14. Asyncio Compatibility and uvloop

asyncio is an optional compatibility integration for the existing Python asynchronous ecosystem.

It is not the foundation of PerfectIO's concurrency architecture.

## 14.1 Compatibility objectives

The compatibility layer should support existing asyncio-based components where practical:

- asyncio Futures.
- Existing asyncio-based drivers.
- Libraries exposing asyncio-specific awaitables.
- Applications already running an asyncio event loop.
- External callbacks and completion notifications.

Compatibility must be explicit and testable.

PerfectIO should not promise transparent support for every asyncio library.

## 14.2 Ownership boundary

The following rules are mandatory:

1. PerfectIO owns its task objects and task lifecycle.
2. PerfectIO advances its own coroutines.
3. asyncio does not schedule PerfectIO coroutines as asyncio Tasks.
4. asyncio callbacks may notify the PerfectIO runtime.
5. asyncio Futures require explicit adapters or bridges.
6. Cancellation must be translated according to documented ownership rules.
7. An embedded PerfectIO runtime must not close its host event loop.
8. Compatibility must not weaken structured-concurrency guarantees.

## 14.3 External awaitables

Arbitrary external awaitables cannot be assumed to work transparently inside the independent kernel.

An explicit adapter must define:

- How the external operation is started or attached.
- How completion is observed.
- How the PerfectIO task suspends.
- How results and exceptions are delivered.
- How cancellation is translated.
- How callbacks and registrations are cleaned up.

The adapter must never transfer ownership of a PerfectIO task to asyncio.

## 14.4 Embedded asyncio applications

PerfectIO should support embedded execution through `run_async()`.

When used inside an asyncio host application, the host loop may provide compatibility operations and event notifications.

PerfectIO continues to own its task execution and scheduling.

The host loop remains owned by the host application.

## 14.5 uvloop

uvloop is an optional asyncio-compatible event-loop implementation.

It may be used for compatibility integrations where its interface is appropriate.

It is not:

- A PerfectIO scheduler.
- A PerfectIO kernel.
- A separate PerfectIO concurrency backend.
- A requirement for native PerfectIO execution.

The native PerfectIO kernel and scheduler must remain independent of whether the compatibility integration uses standard asyncio or uvloop.

---

# 15. Public API Architecture

The public API is specified by CEP-004.

It should remain stable independently of internal kernel, scheduler, and I/O-driver implementation choices.

## 15.1 Primary runtime API

```python
perfectio.run(main)
```

```python
await perfectio.run_async(main)
```

## 15.2 Structured concurrency

```python
async with perfectio.create_task_group() as group:
    group.start_soon(fetch_users)
    group.start_soon(fetch_products)
```

Task startup handshakes are provided through `start()` and `TaskStatus`.

## 15.3 Cancellation

```python
with perfectio.fail_after(10):
    await perform_operation()
```

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    ...
```

## 15.4 Synchronization and streams

The public API should provide the synchronization and communication abstractions established by CEP-004.

## 15.5 Introspection

The API should provide task and runtime introspection without exposing mutable kernel or scheduler state.

Conceptual interfaces include:

```python
perfectio.current_task()
perfectio.current_runtime()
```

The exact exports and signatures are owned by CEP-004.

## 15.6 Configuration

Public configuration must distinguish runtime architecture from compatibility integration.

The API must not represent uvloop as a separate concurrency backend.

Configuration naming and options must be reconciled with CEP-004. In particular, `engine_options` and `loop_factory` must not imply that asyncio owns PerfectIO task execution.

The public API should not expose unstable scheduler internals.

---

# 16. Python and Native Implementation Strategy

PerfectIO will maintain a pure-Python reference implementation.

The Python implementation defines expected behavior and remains usable independently of optional native extensions.

## 16.1 Python reference implementation

The reference implementation should be:

- Readable.
- Portable.
- Testable.
- Debuggable.
- Suitable for correctness testing.
- Representative of the documented concurrency semantics.

The independent kernel and scheduler are part of this reference implementation.

## 16.2 Cython

Cython may be used to optimize measured hot paths.

Potential targets include:

- Task control blocks.
- Runnable queues.
- Wait queues.
- Timer structures.
- Wakeup bookkeeping.
- Kernel operation dispatch.
- Synchronization internals.

The public API remains Python-first.

Native extensions should remain optional initially.

## 16.3 Other native approaches

Rust, C, or other native implementation techniques may be evaluated later.

No implementation language should be selected solely for theoretical performance.

Each optimization must demonstrate:

- Measurable improvement.
- Behavioral equivalence.
- Maintainability.
- Acceptable packaging complexity.
- Cross-platform viability.

Cython does not automatically remove GIL limitations. Free-threaded CPython support requires separate design and testing.

---

# 17. Runtime Instrumentation and Diagnostics

Instrumentation should be designed into the architecture from the beginning.

Potential capabilities include:

- Task lifecycle events.
- Task-tree inspection.
- Current-task identification.
- Scheduler statistics.
- Cancellation diagnostics.
- Runtime health information.
- Slow-task detection.
- Task execution timing.
- Queue metrics.
- Timer metrics.
- Resource leak detection.

Conceptual API:

```python
for task in perfectio.get_running_tasks():
    print(task.name, task.state)
```

Instrumentation must not impose significant overhead when disabled.

Public diagnostic data should use immutable snapshots and documented interfaces.

---

# 18. Testing and Conformance

Correctness is more important than early performance claims.

The project should maintain a common semantic test suite derived from CEP-001, CEP-002, CEP-003, CEP-004, and the Semantic Reference Matrix.

## 18.1 Task lifecycle

Test:

- Task creation.
- Task scheduling.
- Task completion.
- Task failure.
- Parent-child ownership.
- Task-group startup.
- Startup handshakes.
- Exception propagation.
- Group shutdown.

## 18.2 Cancellation

Test:

- Cancellation at checkpoints.
- Nested cancellation scopes.
- Shielding.
- Timeout behavior.
- Deadline precedence.
- Cancellation during cleanup.
- Repeated cancellation.
- Cancellation suppression.
- Parent-child cancellation.

## 18.3 Kernel and scheduler

Test:

- Coroutine stepping.
- Kernel operation dispatch.
- Valid task state transitions.
- Runnable queue correctness.
- Duplicate scheduling prevention.
- Wait registration lifecycle.
- Idempotent wakeups.
- Lost-wakeup prevention.
- Scheduler shutdown.

## 18.4 Timers and wait registrations

Test:

- Timer expiration.
- Timer cancellation.
- Timer cleanup.
- Cancellation during waiter registration.
- Cancellation after notification but before resumption.
- Timer expiration races.
- Task completion with outstanding registrations.
- Stale waker behavior.

## 18.5 Synchronization and streams

Test:

- Lock ownership and fairness policy.
- Event notification.
- Semaphore accounting.
- Condition wakeups.
- Capacity limits.
- Stream backpressure.
- Zero-buffer rendezvous.
- Stream closure.
- Cancellation-safe communication.
- Concurrent access stress tests.

## 18.6 I/O and compatibility

Test:

- Native I/O readiness.
- Registration and removal.
- Driver shutdown.
- External completion notification.
- asyncio Future integration.
- External awaitable bridging.
- Standard asyncio compatibility.
- uvloop compatibility.
- Host-loop ownership.
- Cancellation translation.

## 18.7 Runtime reliability

Test:

- Task leaks.
- Memory leaks.
- Deadlocks.
- Starvation.
- Race conditions.
- Unexpected scheduler shutdown.
- Context propagation.
- Thread-boundary behavior.
- Resource cleanup.

A compatibility integration must not be considered supported simply because basic examples execute successfully.

## 18.8 Determinism facilities

Race and timeout tests must not rely on wall-clock sleeps (CEP-002 section 14, CEP-003 section 23.1). These facilities ship with the kernel rather than being added later:

| Facility | Purpose |
|---|---|
| Mock clock | Manual advance, plus auto-jump to the next deadline when every task is blocked, so timeout tests run instantly and deterministically. |
| `wait_all_tasks_blocked(cushion=0)` | Returns when every other task is waiting. This is the standard synchronization point for race tests. |
| Seeded schedule perturbation | With a seed set, batch order is shuffled reproducibly. This enforces that FIFO order is not a public guarantee. |
| Fake I/O driver | Scripted readiness events with no real sockets. |
| Instrument hooks | Optional kernel callbacks with zero overhead when none are installed (CEP-003 section 23.2). |
| Pure-Python vs Cython parity | The same suite runs against both implementations, if a Cython build exists. |

The conformance suite is parameterized by execution mode (native, hosted on asyncio, hosted on uvloop), not by engine.

---

# 19. Benchmarking and Performance Strategy

Performance decisions must be based on reproducible measurements.

Initial benchmarks should measure:

| Benchmark | Measurement |
|---|---|
| Task creation | Tasks per second and allocation cost |
| Task completion | Completion throughput |
| Coroutine stepping | Execution overhead |
| Scheduling | Throughput and latency distribution |
| Task groups | Creation and shutdown cost |
| Cancellation | Cancellation delivery latency |
| Synchronization | Lock and semaphore throughput |
| Streams | Message throughput and backpressure |
| Timers | Registration and wakeup latency |
| Networking | Throughput and concurrent connections |
| Memory | Memory per task |
| Fairness | Scheduling latency distribution |
| Runtime lifecycle | Startup and shutdown overhead |

Test at multiple task counts, including 10K, 100K, and 1M where practical.

Comparisons should include:

- Standard asyncio.
- asyncio with uvloop.
- PerfectIO with its independent kernel and scheduler.
- PerfectIO native I/O integration.
- PerfectIO with asyncio compatibility.
- PerfectIO with uvloop compatibility.
- Selected Trio and AnyIO operations where semantics and workloads are comparable.

Comparisons must distinguish runtime overhead from I/O and application overhead.

No performance superiority should be claimed until independently reproducible measurements support it.

---

# 20. Development Roadmap

The roadmap follows the architecture and CEP ownership model. The phase order is normative in CEP-003 section 24 and reflects dependencies: everything except real sockets can be tested before a real driver exists. Phase numbers used in the implementation notes and in issue titles refer to this list.

## Phase 1 — Semantic and architecture foundations

- Finalize CEP-001, CEP-002, CEP-003, CEP-004 and the Semantic Reference Matrix.
- Fix the trap protocol, abort contract, scheduler contract, driver contract and execution-mode taxonomy.
- Identify Python coroutine-protocol constraints for 3.14 and 3.15.

**Deliverable:** Consistent architecture specifications and executable behavioral tests.

## Phase 2 — Kernel core and walking-skeleton benchmark

- TCBs, kernel-owned coroutine stepping, the `checkpoint` trap, a FIFO scheduler with batching, task state transitions, `run_until_idle()`, and a minimal native runtime loop.
- Foreign-yield rejection.
- Walking-skeleton benchmark against asyncio and uvloop, followed by a Cython go/no-go decision.

**Deliverable:** Minimal independent PerfectIO runtime capable of executing and scheduling its own tasks.

## Phase 3 — Waits, timers, determinism and instrumentation

- `wait` and `reschedule` traps, registration lifecycle, abort contract, wakers and generations.
- Timer heap, injectable clock, mock clock with auto-jump, `sleep`.
- Inbox and thread-safe wakeup mechanism.
- Instrument hooks, `wait_all_tasks_blocked`, seeded perturbation, fake driver.
- Throwaway second scheduler policy and contract tests.

**Deliverable:** Reliable suspension, wakeup and deadline foundations that can be tested deterministically.

## Phase 4 — Cancellation

- `CancelScope` with deadlines and shielding, level-triggered delivery, cancellation-pending recomputation, abort on cancel, and shutdown cancellation.
- This comes before task groups so cancellation can be tested before groups exist.

**Deliverable:** Kernel-integrated cancellation delivery.

## Phase 5 — Structured concurrency and synchronization

- `TaskGroup`, `start()` and `TaskStatus`, exception-group aggregation.
- `Event`, `Lock`, `Semaphore`, and bounded and rendezvous memory streams.
- Then `Condition`, `CapacityLimiter` and `ResourceGuard`.
- Introspection and `TaskInfo`.

**Deliverable:** First complete structured-concurrency API.

## Phase 6 — Native I/O driver

- Driver protocol with self-driven and host-driven forms.
- Selector-based native driver, readiness waits, driver wakeup and cleanup.
- Minimal socket streams, plus DNS or file integration only as needed.

**Deliverable:** Independent I/O integration without requiring asyncio to own task execution.

## Phase 7 — Hosted modes and asyncio compatibility

- Hosted stepping from a host loop, `run(host="asyncio")` and `run_async()`.
- Host-driven driver.
- `await_future` adapter, cancellation translation and host-ownership guarantees.
- Conformance suite parameterized by execution mode.

**Deliverable:** Optional interoperability with existing asyncio applications and libraries.

## Phase 8 — uvloop and performance baselines

- Hosted on uvloop, native-versus-hosted benchmarks, adapter overhead, and reproducible baselines labeled by mode.

**Deliverable:** Documented compatibility and performance characteristics.

## Phase 9 — Threads and the helper-thread bridge

- Thread offload (`to_thread`, `from_thread`) built on the inbox and the abort contract.
- Helper-thread bridge for native mode, if still warranted.

**Deliverable:** Blocking-work integration that preserves the single-owner-thread rule.

## Phase 10 — Native optimization

- Cython for measured hot paths, parity testing against the pure-Python reference, and packaging evaluation.

**Deliverable:** Optional optimized implementation where benchmarks justify it.

## Phase 11 — Advanced runtime research

- Step budgets and priority policies, multiple kernel workers, interpreter workers, free-threaded builds, cross-worker cancellation design, and platform-specific I/O.

**Deliverable:** Separate proposals and experimental implementations.

## Phase 12 — Ecosystem integrations

- AnyIO backend adapter as a conformance target.
- Integrations with Celery and other infrastructure libraries and web frameworks.

Celery is the first major planned integration, not a core dependency or architectural driver. It is an execution-pool or task-library integration, not a kernel concern.

**Deliverable:** Integration examples and separately maintained compatibility components where appropriate.

---

# 21. Non-Goals for the Initial Release

The following are not initial release requirements:

1. Distributed actor systems.
2. Actor supervision trees.
3. Distributed task queues.
4. A replacement for multiprocessing.
5. A replacement for every asyncio API.
6. Multithreaded work-stealing scheduling.
7. Mandatory Cython compilation.
8. Mandatory native networking for every service.
9. Free-threaded Python support guarantees.
10. Automatic compatibility with every asynchronous framework.
11. Transparent execution of arbitrary Trio and asyncio awaitables.
12. Preemption of arbitrary synchronous Python code.

These areas may become future extensions, but they must not delay a correct structured-concurrency foundation.

---

# 22. Relationship Between Architecture Documents and CEPs

The Architecture and Design Specification describes the complete system at a high level.

The CEPs define the normative contracts for individual architectural responsibilities.

The Semantic Reference Matrix tracks cross-document consistency and implementation conformance.

| Document | Responsibility |
|---|---|
| Architecture and Design Specification | Overall system vision, layers, boundaries, dependencies and roadmap |
| CEP-001 | Task model, ownership, task groups, startup and task lifecycle |
| CEP-002 | Cancellation scopes, deadlines, checkpoints, cleanup and exception propagation |
| CEP-003 | Runtime, kernel, coroutine execution, scheduler, waits, wakeups, timers, synchronization and I/O architecture |
| CEP-004 | Public API, package architecture, signatures, exports and configuration |
| Semantic Reference Matrix | Cross-cutting requirements, decisions, consistency and conformance |

Additional implementation proposals may define specialized areas such as asyncio compatibility, native I/O, threads, and subprocess integration.

Responsibilities previously considered for CEP-005, CEP-007, and CEP-009 are incorporated into CEP-003 rather than maintained as competing architecture proposals.

The document ownership principle is:

> The high-level architecture explains the system. The CEPs specify its contracts. The Semantic Reference Matrix verifies consistency across them.

When a detailed CEP changes, the high-level architecture and matrix should be reviewed for consistency.

The architecture document must not independently redefine behavior already governed by an accepted CEP.

---

# 23. Initial Architectural Decisions

| Area | Decision |
|---|---|
| Project identity | General-purpose Python concurrency runtime |
| Project name | PerfectIO |
| Package | `perfectio` |
| Public programming model | Trio/AnyIO-inspired structured concurrency |
| Internal kernel | Independent PerfectIO kernel |
| Coroutine execution | Owned by PerfectIO |
| Scheduler | Independent PerfectIO scheduler |
| Kernel architecture | Curio-inspired separation of coroutine operations, kernel, and drivers |
| Scheduler architecture | Tokio-inspired task, queue, wakeup and timer concepts |
| Initial scheduler | Single-threaded cooperative scheduler; FIFO reference policy with batching |
| Kernel operation protocol | Three traps: `checkpoint`, `wait(abort_fn)`, `reschedule(task, outcome)` |
| Task representation | Kernel-managed TCBs |
| Task ownership | Structured and lexical |
| Cancellation | Scope-based, cooperative, level-triggered delivery |
| Deadlines | Monotonic, injectable clock, scope-aware |
| Wait coordination | One primary wait registration per task, with an abort contract |
| Wakeups | Idempotent, generation-checked notification |
| Timers | Kernel-owned heap with lazy deletion |
| Thread model | One owner thread per kernel; other threads use the inbox |
| First native driver | `selectors.DefaultSelector` |
| Synchronization | Kernel-level wait and wakeup mechanisms |
| Native I/O | Primary architectural direction |
| asyncio | Optional compatibility integration |
| uvloop | Optional asyncio-compatible event-loop implementation |
| Runtime context | ContextVar-based |
| Reference implementation | Pure Python |
| Native optimization | Optional Cython or other measured native approaches |
| Multithreaded scheduling | Deferred research; parallelism via multiple kernels, not a shared multithreaded kernel |
| Actors | Future higher-level abstraction |
| Celery | First major external integration, not a core dependency |
| Python support | Python 3.14+ initially |

---

# 24. Open Design Questions

CEP-003 0.6 resolved several questions listed in earlier revisions of this document:

| Question | Resolution |
|---|---|
| Smallest kernel-operation protocol | Three traps (section 6.3, CEP-003 section 8.3) |
| Representation of kernel operations | Small objects or tagged tuples; `checkpoint` is a singleton |
| First native I/O driver | `selectors.DefaultSelector` (CEP-003 section 16.5) |
| One primary wait registration per task | Yes; wait-any is composed above the kernel (section 10.1) |
| Initial timer structure | Heap with lazy deletion (section 10.5) |
| Cross-thread waker contract | Single-owner-thread rule with inbox (section 10.3) |
| Zero-buffer streams in the first release | Yes, as the default (CEP-003 section 15.7) |
| When Cython work begins | After the Phase 2 benchmark (section 20) |
| Multiple scheduler workers | Parallelism via multiple kernels, not a multithreaded kernel; a separate proposal when Phase 11 begins |

The following questions remain subject to focused design and implementation evidence:

1. What fairness guarantees should the scheduler expose publicly?
2. What level of asyncio compatibility should be included in the first stable release?
3. Which public runtime configuration options should be exposed?
4. What is the final compatibility boundary for external awaitables?
5. Which stream semantics, beyond the zero-buffer default, should be mandatory for the first stable release?
6. Which synchronization primitives should be included in the first stable release?
7. What is the minimum thread-safety contract for free-threaded CPython?

CEP-003 section 25.2 holds the full list of open kernel-level questions.

These questions should not weaken the fundamental decision that PerfectIO owns its kernel and scheduler from the beginning.

---

# 25. Conclusion

PerfectIO aims to combine the programming ergonomics and structured-concurrency guarantees of Trio and AnyIO with an independent runtime architecture informed by Curio and Tokio.

Its foundation is an independent concurrency kernel, coroutine execution mechanism, scheduler, and I/O-driver system.

The runtime will own task lifecycle and execution. The scheduler will select runnable tasks. I/O drivers will integrate external events. Cancellation, synchronization, and streams will be implemented on top of these foundations.

asyncio will remain an optional compatibility integration for existing Python libraries and drivers. uvloop will remain an optional event-loop implementation available through that compatibility boundary.

The project will begin with a pure-Python implementation, establish correctness and performance baselines, and selectively optimize measured hot paths.

The goal is not simply to make asynchronous Python faster. It is to create a reliable, understandable, extensible concurrency foundation that Python developers can use without being required to adopt another runtime's internal execution model.

**PerfectIO: Structured concurrency for modern Python.**
