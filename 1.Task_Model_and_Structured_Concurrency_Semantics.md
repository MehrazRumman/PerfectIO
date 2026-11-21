# CEP-001: Task Model and Structured Concurrency Semantics

**Status:** Draft  
**Version:** 0.2  
**Author:** PerfectIO Contributors  
**Target:** PerfectIO Core  
**Category:** Architecture / Concurrency Model

---

## Abstract

This proposal defines the task model and structured concurrency semantics of PerfectIO.

PerfectIO will use a structured concurrency model in which concurrent tasks have explicit ownership, bounded lifetimes, and observable outcomes. Task groups will be the primary mechanism for creating and managing concurrent work.

The public API will follow familiar conventions from Trio and AnyIO, while the internal architecture will remain independent of any particular execution engine. The first implementation will use asyncio for coroutine execution and interoperability, while preserving a path toward an independent PerfectIO scheduler.

This proposal defines:

- Task lifecycle and state transitions.
- Task ownership and parent-child relationships.
- Task-group behavior and lexical lifetimes.
- `start_soon()` scheduling semantics.
- `start()` startup handshakes.
- Context propagation.
- Task naming and introspection.
- Task-group failure and shutdown responsibilities.

Cancellation details and exception aggregation are specified in CEP-002. Runtime context and backend contracts are specified in CEP-003.

## 1. Motivation

Python provides several ways to schedule concurrent work, including `asyncio.create_task()`, task groups, and framework-specific task management APIs.

However, a general-purpose concurrency library needs a consistent model for:

- Who owns a task.
- How long that task is allowed to exist.
- What happens when its parent exits.
- How task failures affect sibling tasks.
- How initialization and readiness are communicated.
- How task-local context is inherited.
- How task state can be inspected without exposing implementation details.

PerfectIO should make these properties explicit.

The goal is not to reproduce asyncio, Trio, Curio, or Tokio internally. The goal is to establish a coherent Python concurrency model informed by their strongest design principles.

## 2. Design Principles

The task model MUST follow these principles:

1. **Explicit ownership:** Every ordinary concurrent task belongs to a task group or an explicitly defined runtime-level owner.
2. **Lexical lifetime:** A task group cannot outlive its owning task's scope.
3. **Structured shutdown:** Exiting a task group waits for its child tasks to finish.
4. **Observable outcomes:** Every task reaches a terminal state and its outcome is accounted for by its owner.
5. **Fail-fast groups:** An unhandled child failure initiates cancellation of the remaining children.
6. **Backend independence:** Public task semantics MUST NOT depend on the underlying scheduler.
7. **Cooperative execution:** Tasks execute cooperatively and yield through defined suspension or checkpoint operations.
8. **No implicit detachment:** Ordinary task-group operations MUST NOT create unowned background tasks.

## 3. Task Model

A task represents one concurrently executing asynchronous operation.

A task has:

- A unique runtime-local identifier.
- An optional human-readable name.
- A parent task or runtime-level owner.
- A task group when created through structured concurrency.
- An execution state.
- An execution context.
- A cancellation context.
- A result or exception after completion.

### 3.1 Task lifecycle

The conceptual task states are:

| State | Meaning |
|---|---|
| `CREATED` | Task has been constructed but not scheduled. |
| `RUNNABLE` | Task is ready to execute. |
| `RUNNING` | Task is currently executing. |
| `WAITING` | Task is suspended awaiting an event, resource, timer, or other operation. |
| `CANCELLING` | Cancellation has been delivered and cleanup is in progress. |
| `SUCCEEDED` | Task completed successfully. |
| `FAILED` | Task terminated with an unhandled exception. |
| `CANCELLED` | Task completed after cancellation. |

The runtime scheduler owns task-state transitions. Other components MAY request transitions but MUST NOT independently mutate scheduler-owned task state.

A task's terminal state MUST be immutable.

### 3.2 Task state transitions

The expected transitions are:

- `CREATED` → `RUNNABLE`
- `RUNNABLE` → `RUNNING`
- `RUNNING` → `WAITING`
- `WAITING` → `RUNNABLE`
- `RUNNING` → `RUNNABLE` at a cooperative yield or checkpoint
- `RUNNING` or `WAITING` → `CANCELLING` when cancellation is delivered
- `CANCELLING` → `RUNNING` while cleanup executes
- `RUNNING` → `SUCCEEDED`
- `RUNNING` → `FAILED`
- `CANCELLING` → `CANCELLED`

The implementation MAY use additional internal states, but public introspection MUST expose a stable, documented state model.

## 4. Task Groups

A task group is the primary public abstraction for managing concurrent tasks.

Example:

```python
import perfectio


async def main():
    async with perfectio.create_task_group() as tg:
        tg.start_soon(fetch_users)
        tg.start_soon(fetch_products)


perfectio.run(main)
```

A task group:

- Owns tasks created through its public task-creation methods.
- Tracks child-task completion and failure.
- Coordinates cancellation after an unhandled child failure.
- Waits for all children before exiting.
- Preserves relevant child failures for propagation.
- Cannot be transferred to an unrelated parent task.
- Cannot be reused after it has exited.

### 4.1 Task ownership

Every task created through `start_soon()` or `start()` MUST belong to exactly one task group.

The task group is responsible for the child's lifetime, completion and failure.

A child task MUST NOT silently become detached when its parent exits.

A nested task group belongs to the task that entered it. Its child tasks are owned by that nested group, while the nested group itself remains part of its parent's structured lifetime.

### 4.2 Nested task groups

Example:

```python
async with perfectio.create_task_group() as outer:
    outer.start_soon(worker_a)

    async with perfectio.create_task_group() as inner:
        inner.start_soon(worker_b)
        inner.start_soon(worker_c)
```

The ownership relationship is:

```text
Root task
└── Outer task group
    ├── Worker A
    └── Nested task-group owner
        └── Inner task group
            ├── Worker B
            └── Worker C
```

The outer group MUST NOT finish before the nested group and all its owned children have completed.

## 5. Starting Tasks: `start_soon()`

The proposed API is:

```python
task_group.start_soon(
    async_fn,
    *args,
    name=None,
    context=None,
)
```

`start_soon()` schedules a child task and returns `None`.

### 5.1 Scheduling contract

The following rules are normative:

1. `start_soon()` MUST be a synchronous method.
2. It MUST NOT execute the child coroutine inline before returning.
3. It MUST register the child with the owning task group before making it runnable.
4. It MUST NOT return a task handle.
5. It MUST NOT promise that the child executes before another sibling.
6. It MUST NOT promise eager execution or a particular scheduling order.
7. It MUST reject attempts to add tasks after the group has begun closing.
8. The child MUST inherit the task group's ownership and cancellation lifetime.
9. The child MUST receive an appropriate copy of the caller's `contextvars` context unless an explicit context is supplied.

Example:

```python
async with perfectio.create_task_group() as tg:
    tg.start_soon(worker, "A")
    tg.start_soon(worker, "B")

    # Neither worker is guaranteed to have executed yet.
```

A backend MAY use different internal scheduling mechanisms, but it MUST preserve the observable contract.

### 5.2 Task handles

`start_soon()` will not return a public task handle.

This is intentional. Returning task handles encourages unmanaged task lifetimes and makes it easier to bypass task-group ownership.

Task inspection SHOULD be provided through separate runtime introspection APIs.

## 6. Starting Tasks with a Handshake: `start()`

Some tasks must initialize a resource or service before their caller proceeds.

PerfectIO will provide a startup handshake inspired by Trio and AnyIO.

Example:

```python
async with perfectio.create_task_group() as tg:
    service = await tg.start(start_service)
    await service.serve()
```

Child implementation:

```python
async def start_service(
    *,
    task_status=perfectio.TASK_STATUS_IGNORED,
):
    service = Service()
    await service.initialize()

    task_status.started(service)

    await service.run()
```

### 6.1 Startup lifecycle

The task has two conceptual phases:

1. **Starting:** The child is scheduled and performs initialization.
2. **Running:** The child has signalled successful startup and continues as an ordinary child task.

Calling `task_status.started(value)` completes the startup handshake and returns `value` to the caller.

### 6.2 Startup rules

- The caller MUST wait until the child signals successful startup.
- The startup value MUST be returned by `tg.start()`.
- A child that exits before signalling startup MUST cause startup failure.
- A child that raises before signalling startup MUST propagate the failure to the caller.
- A child that fails after signalling startup MUST be handled as an ordinary task-group failure.
- Calling `started()` more than once MUST raise a programming error.
- Cancelling the caller while it waits for startup MUST cancel and account for the starting child.
- Startup signalling MUST NOT be interpreted as a guarantee that the service will remain healthy indefinitely.

`TASK_STATUS_IGNORED` SHOULD be provided as a default task-status object for functions that can also be called outside `tg.start()`.

The implementation SHOULD use a typed task-status protocol or generic class rather than relying on an untyped placeholder.

## 7. Task Context Propagation

PerfectIO MUST support Python's `contextvars` model.

By default:

- A child task receives a copy of the context active when it is started.
- Changes made by a child MUST NOT mutate the parent's context.
- Sibling tasks MUST NOT share a mutable context object by default.
- An explicit context MAY be supplied when creating a task.
- Context propagation across threads MUST be defined by the relevant thread-integration API.

The runtime context and backend identity mechanisms are specified in CEP-003.

## 8. Task Naming and Introspection

PerfectIO SHOULD support task names for diagnostics and debugging.

Proposed API:

```python
perfectio.current_task()
perfectio.get_running_tasks()
```

The public task representation SHOULD be an immutable snapshot.

Conceptual model:

```python
@dataclass(frozen=True, slots=True)
class TaskInfo:
    id: int
    name: str | None
    parent_id: int | None
    state: TaskState
```

The public `TaskInfo` object MUST NOT expose mutable scheduler internals, coroutine frames, backend handles or implementation-specific task objects as stable API guarantees.

Further diagnostic information MAY be exposed through explicitly experimental debugging APIs.

## 9. Root Runtime Entry Point

PerfectIO will provide a synchronous root entry point:

```python
perfectio.run(main)
```

The root runtime:

- Establishes runtime context.
- Selects and initializes an execution backend.
- Creates the root task.
- Runs the root task to completion.
- Ensures runtime-owned tasks are accounted for.
- Performs runtime shutdown.
- Restores the previous context.

The detailed lifecycle and backend responsibilities are specified in CEP-003.

Nested independent calls to `perfectio.run()` within an already-running PerfectIO runtime SHOULD be rejected unless a later proposal defines a safe and useful model.

## 10. Failure Semantics

A task group is fail-fast.

When a child terminates with an unhandled failure:

1. The task group records the failure.
2. The group requests cancellation of its remaining children.
3. The group waits for children to complete cleanup.
4. The group propagates the relevant failures.

If the parent body raises an exception, the group requests cancellation of its children and waits for their completion.

Multiple failures MUST be preserved rather than silently discarded.

The exact cancellation and exception-group rules are defined in CEP-002.

## 11. Detached Tasks

Detached tasks are excluded from the initial public API.

If future use cases require long-lived background work, PerfectIO SHOULD introduce an explicit runtime-level supervisor or service container with defined ownership and shutdown behavior.

A task MUST NOT escape its task group simply because the caller wants it to continue running.

## 12. Implementation Architecture

The public task model MUST be independent of the execution backend.

The initial implementation MAY use asyncio tasks internally, but:

- Public task groups MUST NOT expose asyncio task objects.
- Task-group membership MUST be tracked by PerfectIO.
- Public task states MUST be defined by PerfectIO.
- Task creation and cancellation MUST go through an internal backend boundary.
- Backend-specific scheduling behavior MUST NOT leak into the public task contract.

The internal task representation SHOULD evolve toward a task control block containing task identity, ownership, context, state, cancellation metadata, waiting information and outcome.

A later implementation MAY optimize this representation using Cython or other native techniques without changing the public API.

The initial scheduler SHOULD prioritize correctness, traceability and simple state transitions over throughput.

## 13. Testing Requirements

The implementation MUST include tests for:

- Child task ownership.
- Nested task-group lifetime.
- `start_soon()` return and scheduling semantics.
- No inline execution of children from `start_soon()`.
- Startup success and failure through `start()`.
- Duplicate startup signalling.
- Parent-body failure.
- Child failure.
- Multiple concurrent child failures.
- Context propagation and isolation.
- Task naming and introspection.
- Rejection of task creation after group closure.
- Runtime shutdown with unfinished tasks.

Tests SHOULD be run against Trio and AnyIO reference behavior
