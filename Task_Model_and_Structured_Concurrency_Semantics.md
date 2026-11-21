# CEP-001: Task Model and Structured Concurrency Semantics

**Project:** PerfectIO  
**CEP:** 001  
**Title:** Task Model and Structured Concurrency Semantics  
**Status:** Draft  
**Author:** PerfectIO Contributors  
**Target:** Initial experimental implementation  
**Dependencies:** PerfectIO Runtime Context Architecture  
**Related proposals:** CEP-002 (Cancellation Scopes and Exception Propagation)

---

## 1. Abstract

This proposal defines the fundamental task model and structured concurrency semantics for PerfectIO.

PerfectIO will provide a structured concurrency programming model inspired primarily by Trio and AnyIO.

The objective is to establish predictable task ownership, lifecycle management, task creation, completion, failure propagation, and resource cleanup.

Every concurrently executing task must have a clearly defined owner and lifetime.

The initial implementation will use Python's native coroutine model and an asyncio execution backend. However, the task model and public API must remain independent of asyncio-specific implementation details.

This proposal establishes:

- Task identity and lifecycle.
- Parent-child task relationships.
- Task groups.
- Task creation and startup.
- Task completion and results.
- Task introspection.
- Exception propagation boundaries.
- Context propagation.
- Scheduler-independent execution contracts.
- Testing and implementation requirements.

Cancellation mechanics, cancellation scopes, deadlines, and shielding are specified separately in CEP-002.

## 2. Motivation

Python provides several asynchronous execution mechanisms, but application developers still need to reason carefully about task ownership and lifecycle.

Unstructured task creation can produce:

- Tasks that outlive their intended scope.
- Exceptions that are never retrieved.
- Difficult-to-debug shutdown behavior.
- Incomplete resource cleanup.
- Unexpected cancellation behavior.
- Memory leaks caused by abandoned tasks.
- Difficulties reasoning about concurrent failures.

Structured concurrency addresses these problems by making task relationships explicit.

A parent scope creates and owns child tasks. The parent cannot finish normally until its children have completed.

PerfectIO should make this model the default programming experience.

## 3. Design Principles

### 3.1 Structured ownership

Every task must belong to a defined task group, except for the runtime's explicitly managed root task.

### 3.2 Lexical lifetime

Task groups should have lexical lifetimes.

Exiting a task group must ensure that all tasks owned by that group have terminated.

### 3.3 Explicit task creation

Concurrent work should be started through an explicit task group API.

### 3.4 Predictable failure propagation

A child task failure must be visible to its owning task group and must not be silently discarded.

### 3.5 Backend independence

Task ownership and lifecycle semantics must not depend on the underlying execution backend.

### 3.6 Minimal public abstractions

The public API should remain small and familiar to developers who already use Trio and AnyIO.

### 3.7 Implementation flexibility

The internal task representation must allow both pure-Python and optimized Cython implementations.

## 4. Terminology

| Term | Definition |
|---|---|
| Task | An independently scheduled asynchronous execution unit |
| Parent task | A task that owns a child task group |
| Child task | A task started and owned by a task group |
| Task group | A structured scope managing multiple child tasks |
| Root task | The entry-point task managed by the runtime |
| Task handle | A reference to task information or completion |
| Task status | Startup communication between a child and its parent |
| Scheduler | Internal component responsible for task execution |
| Backend | Execution implementation providing scheduling and runtime services |

A task group is a lifetime-management abstraction, not necessarily a scheduler or operating-system execution boundary.

## 5. Task Model

A PerfectIO task represents one coroutine execution.

Tasks are not equivalent to threads or processes.

A task may suspend while awaiting I/O, synchronization, or another asynchronous operation. The scheduler can then execute other runnable tasks.

### 5.1 Task lifecycle

The initial lifecycle is:

```text
CREATED
   |
   v
RUNNABLE
   |
   v
RUNNING
   |
   +---------> WAITING
   |              |
   |              v
   |           RUNNABLE
   |
   +---------> SUCCEEDED
   |
   +---------> FAILED
   |
   +---------> CANCELLED
```

Proposed task states:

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

- `SUCCEEDED`
- `FAILED`
- `CANCELLED`

The implementation must enforce valid state transitions.

A task must not transition out of a terminal state.

An implementation may internally introduce additional states such as `CANCELLING`, but these must not complicate the initial public API without a demonstrated need.

### 5.2 Task identity

Every task must have a unique identity within its runtime.

The identity should be suitable for:

- Diagnostics.
- Task inspection.
- Instrumentation.
- Parent-child relationship tracking.
- Debugging.
- Runtime monitoring.

Task identity must not be treated as a globally unique distributed identifier.

### 5.3 Task metadata

Public task information should use immutable or snapshot-based metadata.

Proposed model:

```python
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TaskInfo:
    id: int
    name: str | None
    parent_id: int | None
    state: TaskState
```

Additional diagnostic information may be added later.

The public metadata object must not expose mutable scheduler internals.

## 6. Task Groups

Task groups are the primary mechanism for creating and managing concurrent tasks.

The public API should follow the familiar Trio/AnyIO pattern.

### 6.1 Basic API

```python
import perfectio


async def main():
    async with perfectio.create_task_group() as tg:
        tg.start_soon(fetch_users)
        tg.start_soon(fetch_products)
        tg.start_soon(update_inventory)


perfectio.run(main)
```

The task group owns all three child tasks.

The context manager must not exit until every owned child task has terminated.

### 6.2 Task group responsibilities

A task group must:

1. Create child tasks.
2. Track child task lifecycle.
3. Maintain parent-child ownership.
4. Wait for all child tasks.
5. Observe child failures.
6. Propagate failures to the parent.
7. Prevent unobserved child exceptions.
8. Coordinate shutdown.
9. Maintain task names and diagnostic metadata.

### 6.3 Task group lifecycle

A task group has the following conceptual states:

```text
CREATED
   |
   v
OPEN
   |
   +-------> CANCELLING
   |              |
   v              v
WAITING <---------+
   |
   v
CLOSED
```

`CANCELLING` is entered when a failure or cancellation requires stopping remaining children.

The exact cancellation behavior is defined in CEP-002.

A closed task group cannot accept new tasks.

### 6.4 Normal completion

When the task group's body finishes normally:

- The group stops accepting new child tasks.
- Existing children continue executing.
- The parent waits for all children.
- The group exits after all children terminate.

### 6.5 Child failure

When a child task fails:

- Its failure must be recorded.
- The task group must notify its parent.
- Remaining child tasks must be cancelled according to CEP-002.
- The group must wait for child cleanup.
- The failure must be propagated when the group exits.

A child failure must never be silently ignored.

### 6.6 Parent body failure

If the parent raises an exception inside the task group:

- Remaining children must be stopped according to cancellation semantics.
- The group must wait for their termination.
- The parent exception and any relevant child failures must be propagated according to the exception aggregation rules in CEP-002.

## 7. Task Creation API

PerfectIO should initially provide two task creation methods.

### 7.1 `start_soon()`

This method schedules a child task.

```python
async with perfectio.create_task_group() as tg:
    tg.start_soon(fetch_data, customer_id)
```

Proposed signature:

```python
def start_soon(
    self,
    async_fn,
    *args,
    name=None,
    context=None,
):
    ...
```

The method should follow the familiar Trio/AnyIO contract:

- It schedules a new child task.
- It does not wait for the task to complete.
- It returns `None`.
- It rejects task creation after the group has closed.
- It validates that the supplied callable is suitable for asynchronous execution.

The task group retains ownership of the task.

We deliberately avoid returning a task handle from `start_soon()` in the initial API. This preserves familiar semantics and avoids encouraging unstructured task management.

Task inspection should instead use the runtime's introspection facilities.

### 7.2 `start()`

Some tasks must complete initialization before the parent continues.

PerfectIO should provide a startup handshake similar to Trio and AnyIO.

Example:

```python
async def server(*, task_status):
    resource = await initialize_server()

    task_status.started(resource)

    await serve_forever(resource)


async def main():
    async with perfectio.create_task_group() as tg:
        server_resource = await tg.start(server)

        print("Server is ready:", server_resource)
```

Proposed interface:

```python
async def start(
    self,
    async_fn,
    *args,
    name=None,
    context=None,
):
    ...
```

The child receives a `task_status` keyword argument.

The startup protocol should support:

- `task_status.started(value)` to signal successful initialization.
- `task_status.started()` to signal initialization without a value.
- Failure before startup.
- Child completion before startup.
- Prevention of multiple startup notifications.

If the child fails before signaling startup, `start()` must raise the startup failure.

If the child exits before signaling startup, the parent must receive a clear error.

Calling `started()` more than once must raise a programming error.

### 7.3 TaskStatus interface

Proposed typing:

```python
from typing import Generic, Protocol, TypeVar

T = TypeVar("T")


class TaskStatus(Protocol, Generic[T]):

    def started(self, value: T = None) -> None:
        ...
```

The concrete typing and default-value behavior should be refined during API implementation.

## 8. Task Completion and Results

Task results must be available through an explicit and predictable mechanism.

A task group normally waits for its children but does not automatically collect every child's result into a list.

This is intentional and follows established Trio/AnyIO usage patterns.

For result collection, developers should use normal application-owned containers or a future explicit result-collection helper.

Example:

```python
async def main():
    results = {}

    async def fetch(name, fn):
        results[name] = await fn()

    async with perfectio.create_task_group() as tg:
        tg.start_soon(fetch, "users", fetch_users)
        tg.start_soon(fetch, "products", fetch_products)

    print(results)
```

PerfectIO should avoid introducing an implicit result-collection mechanism into the core task group.

### 8.1 Task completion guarantees

When a task terminates:

- Its result or exception is recorded.
- Its terminal state is established.
- Its parent task group is notified.
- Associated scheduler resources are released.
- Instrumentation receives a completion event.

The implementation must avoid retaining completed task objects indefinitely.

Task metadata may remain available temporarily for diagnostics, subject to a defined retention policy.

## 9. Parent-Child Ownership

Every child task must belong to one task group.

The task group itself belongs to the task that created it.

Conceptually:

```text
Root Task
   |
   +-- TaskGroup A
   |      |
   |      +-- Task A1
   |      +-- Task A2
   |
   +-- TaskGroup B
          |
          +-- Task B1
          +-- Task B2
                 |
                 +-- TaskGroup C
                        |
                        +-- Task C1
```

A child may create its own task groups.

This establishes a structured task tree.

### 9.1 Ownership rules

- A task belongs to exactly one task group.
- A task cannot be transferred to another group.
- A task group cannot outlive its owning scope.
- Child tasks cannot escape their owning group.
- Nested task groups establish nested ownership.
- The root task is managed by the runtime.

### 9.2 Detached tasks

Detached tasks are excluded from the initial public API.

If future requirements justify detached execution, it should be introduced through an explicitly managed service or system-level task supervisor.

It must not be implemented as an unrestricted escape hatch from structured ownership.

## 10. Task Context Propagation

Tasks must receive independent asynchronous execution contexts.

PerfectIO should use Python's `contextvars` mechanisms as the initial context propagation foundation.

When a task is created:

- Its context should be copied from the spawning execution context by default.
- Changes made in the child must not unexpectedly modify the parent's context.
- An explicitly supplied context should be supported.
- Context behavior must remain consistent across supported backends.

Proposed API:

```python
async with perfectio.create_task_group() as tg:
    tg.start_soon(
        process_request,
        request,
        name="request-handler",
    )
```

An optional `context` argument may be supported for advanced use.

Thread and process context propagation are separate concerns and must be explicitly defined.

## 11. Task Naming and Introspection

Task names should be supported for diagnostics.

Example:

```python
tg.start_soon(
    fetch_customer,
    customer_id,
    name="fetch-customer",
)
```

Proposed inspection API:

```python
task = perfectio.current_task()

print(task.name)
print(task.state)
print(task.id)
```

Runtime-level inspection:

```python
tasks = perfectio.get_running_tasks()

for task in tasks:
    print(task.id, task.name, task.state)
```

The introspection API should expose stable diagnostic information rather than mutable internal execution objects.

Task inspection should be lightweight and should not impose significant overhead when diagnostics are disabled.

## 12. Scheduling Semantics

Task creation and task execution must be conceptually separate.

`start_soon()` schedules a task but does not promise that it begins executing immediately.

PerfectIO must not guarantee execution ordering between sibling tasks unless a specific API explicitly establishes that ordering.

The scheduler must provide cooperative execution.

Tasks should yield through supported asynchronous operations and checkpoints.

The initial implementation should prioritize:

- Predictable task scheduling.
- Fairness.
- No accidental synchronous execution of child tasks during task creation.
- Consistent context propagation.
- Backend-independent lifecycle behavior.

Eager task execution is deferred to a future proposal.

## 13. Runtime Entry Point

PerfectIO should provide a top-level runtime entry point.

Proposed API:

```python
perfectio.run(main)
```

The initial implementation will integrate with asyncio.

The public API must define:

- Runtime initialization.
- Root task creation.
- Runtime context establishment.
- Runtime shutdown.
- Exception propagation.
- Cleanup of runtime-owned resources.

The implementation should avoid silently creating multiple competing runtime instances within one execution context.

Integration with an already running event loop should be considered separately from the standalone `run()` entry point.

## 14. Exception Handling Boundary

Task failures must be observed by the owning task group.

The task group is responsible for propagating failures to its parent.

Multiple concurrent failures require exception aggregation.

The exact exception grouping, cancellation exception hierarchy, and special handling of system-level exceptions are defined in CEP-002.

PerfectIO should use Python's exception-group facilities where supported by its minimum Python version.

No child exception may be silently discarded.

## 15. Internal Implementation Architecture

The public task model should be independent of the internal task control block.

### 15.1 Python reference implementation

The initial implementation may use Python objects and asyncio task integration.

### 15.2 Native control block

The future Cython implementation may use an internal task control block:

```cython
cdef class TaskControlBlock:
    cdef public long task_id
    cdef public int state

    cdef object coroutine
    cdef object context
    cdef object result
    cdef object exception
    cdef object parent_group
```

Additional fields should be introduced only when justified by runtime requirements and profiling.

### 15.3 Separation of responsibilities

| Component | Responsibility |
|---|---|
| Task | Logical execution unit |
| TaskGroup | Ownership and lifecycle |
| Scheduler | Scheduling and wakeups |
| Backend | Execution integration |
| Runtime Context | Runtime identity |
| TaskControlBlock | Internal execution state |
| Instrumentation | Diagnostics and lifecycle events |

The Cython implementation must preserve the behavior of the Python reference implementation.

## 16. Testing Requirements

The task model must be tested independently of performance optimizations.

### Task lifecycle

- Task creation.
- Task execution.
- Successful completion.
- Failed completion.
- State transition validation.
- Task naming.
- Task identity.

### Task groups

- Empty task group.
- One child task.
- Multiple child tasks.
- Nested task groups.
- Parent waits for children.
- Child failure.
- Parent failure.
- Task creation after group closure.
- Multiple child failures.

### Startup

- Successful `start()`.
- Startup result propagation.
- Startup without a result.
- Startup failure.
- Child exits before startup.
- Repeated `started()` calls.

### Context propagation

- Parent context copied to children.
- Child changes isolated from parent.
- Explicit context handling.
- Nested task groups.
- Backend consistency.

### Resource management

- Completed task cleanup.
- Task group cleanup.
- Runtime shutdown.
- No orphaned tasks.
- No unobserved exceptions.

## 17. Compatibility Strategy

PerfectIO should preserve familiar Trio/AnyIO patterns wherever possible.

Initial compatibility priorities:

1. `create_task_group()`.
2. `TaskGroup.start_soon()`.
3. `TaskGroup.start()`.
4. `TaskStatus`.
5. Task naming.
6. Task introspection.
7. Nested task groups.
8. Structured ownership.
9. Predictable task completion.

This is behavioral inspiration, not a promise of complete AnyIO or Trio API compatibility.

A formal compatibility matrix should be maintained as the implementation develops.

## 18. Non-Goals

This proposal does not define:

- Cancellation scope semantics.
- Timeout behavior.
- Cancellation shielding.
- Actor systems.
- Distributed task execution.
- Process pools.
- Thread pools.
- Work-stealing schedulers.
- Native I/O implementation.
- Cython performance details.

These belong to separate design proposals.

## 19. Implementation Milestones

**M1:** Implement task metadata and lifecycle model.

**M2:** Implement TaskGroup context manager.

**M3:** Implement `start_soon()`.

**M4:** Implement `start()` and TaskStatus.

**M5:** Implement nested ownership and exception notification.

**M6:** Implement task introspection.

**M7:** Establish backend conformance tests.

**M8:** Verify the Python reference implementation before introducing native optimizations.

## 20. Open Questions

1. Should PerfectIO expose an optional task result handle in a future extension?
2. Should task metadata snapshots remain accessible after task completion?
3. Should `get_running_tasks()` return only tasks in the current runtime or support filtered task-tree inspection?
4. Which Python versions should define the minimum compatibility baseline?
5. Should PerfectIO expose an explicit system-level task supervisor for long-lived services?
6. How should `start()` distinguish an absent startup value from an explicit `None`?

These questions should be resolved before finalizing the public API.

## 21. Conclusion

CEP-001 establishes structured task ownership as the foundation of PerfectIO.

The initial task model follows familiar Trio/AnyIO conventions while keeping the execution engine independent of the public API.

Task groups provide predictable lifetimes, startup handshakes support reliable initialization, and task metadata enables diagnostics without exposing scheduler internals.

The resulting task model should be suitable for a pure-Python implementation today and an independently optimized Cython execution engine in the future.

**PerfectIO principle: Every concurrent task has an owner, a defined lifetime, and an observable outcome.**
