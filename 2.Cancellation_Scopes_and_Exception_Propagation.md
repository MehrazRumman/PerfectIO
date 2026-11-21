# CEP-002: Cancellation, Deadlines and Exception Propagation

**Status:** Draft  
**Version:** 0.2  
**Author:** PerfectIO Contributors  
**Target:** PerfectIO Core  
**Category:** Architecture / Cancellation Model

---

## Abstract

This proposal defines cancellation, timeout, deadline, shielding and exception-propagation semantics for PerfectIO.

Cancellation is a cooperative request to stop work. It is not an instruction to forcibly terminate a coroutine.

PerfectIO will use a cancellation-scope model inspired primarily by Trio and AnyIO. Cancellation scopes provide lexical ownership, nested cancellation behavior, deadlines and shielding.

Task groups will use cancellation to implement fail-fast failure handling and structured shutdown.

This proposal defines:

- Cancellation requests and delivery.
- Cancellation checkpoints.
- Cancellation scopes.
- Timeout and deadline semantics.
- Nested scopes and shielding.
- Cleanup behavior.
- Task-group cancellation.
- Exception aggregation.
- Runtime shutdown behavior.

The runtime context, kernel operations and backend mechanisms that implement these semantics are specified in CEP-003.

## 1. Motivation

A structured concurrency library needs predictable cancellation semantics.

Cancellation must answer:

- Who requested cancellation?
- Which tasks are affected?
- When can cancellation be delivered?
- Can cleanup code finish?
- Does a timeout cancel only its own operation?
- What happens when nested scopes have different deadlines?
- What happens when a child fails while siblings are still running?
- How are simultaneous failures preserved?

PerfectIO should avoid ambiguous cancellation behavior and should not expose backend-specific cancellation quirks as its public contract.

## 2. Design Principles

1. **Cooperative cancellation:** Cancellation is delivered at defined checkpoints or suspension boundaries.
2. **Explicit ownership:** Every cancellation request has a defined scope or owner.
3. **Lexical structure:** Cancellation scopes are nested and have bounded lifetimes.
4. **Cancellation safety:** Cancellation-aware operations must clean up their internal registrations and resources.
5. **Shielded cleanup:** Critical cleanup MAY be protected from cancellation originating outside the shield.
6. **Deadline consistency:** Deadlines use a monotonic clock.
7. **Failure preservation:** Relevant concurrent failures MUST NOT be silently discarded.
8. **Backend independence:** Public cancellation semantics MUST be consistent across conforming backends.
9. **No forced termination guarantee:** PerfectIO MUST NOT promise to forcibly stop arbitrary Python code.

## 3. Cancellation Model

Cancellation is a request to stop a task.

A cancellation request becomes pending for the affected task. The task receives cancellation when it reaches a cancellation checkpoint or a suspension operation that delivers cancellation.

A cancellation request MUST NOT directly terminate arbitrary running Python code.

### 3.1 Cancellation exception

PerfectIO SHOULD define a dedicated cancellation exception compatible with Python's cancellation conventions.

The exact inheritance relationship MUST be selected deliberately:

- It must not be accidentally handled as an ordinary application exception.
- It must interact correctly with `ExceptionGroup` and `BaseExceptionGroup`.
- It must preserve compatibility expectations for asynchronous Python code.
- It must allow cancellation to propagate through `finally` blocks.

The initial implementation SHOULD use a `BaseException`-derived cancellation exception, following Trio's cancellation model, unless reference testing demonstrates a compelling compatibility reason to choose otherwise.

The public cancellation exception MUST be documented and stable.

### 3.2 Cancellation delivery

Cancellation MAY be requested while a task is:

- Running.
- Waiting on a PerfectIO synchronization primitive.
- Waiting on a timer.
- Waiting on I/O.
- Waiting for another task.
- Waiting for a startup handshake.

A backend MUST ensure that a waiting task can be made runnable when cancellation needs to be delivered.

A cancellation request MUST NOT leave the task permanently registered in a wait queue after its wait has been cancelled.

## 4. Checkpoints

PerfectIO will define explicit cancellation checkpoints.

A checkpoint is an operation at which the runtime may deliver pending cancellation and provide an opportunity for other runnable tasks to execute.

Proposed low-level API:

```python
await perfectio.lowlevel.checkpoint()
```

A second operation MAY be provided for a cancellation-shielded scheduling checkpoint:

```python
await perfectio.lowlevel.cancel_shielded_checkpoint()
```

The exact semantics of the second operation must be documented carefully. It permits scheduling progress without delivering cancellation that is currently shielded by the applicable scope.

### 4.1 Checkpoint requirements

- PerfectIO's own blocking and suspension primitives MUST provide appropriate cancellation checkpoints.
- A task MUST be able to observe pending cancellation at a defined checkpoint unless it is shielded from that request.
- A checkpoint SHOULD permit other runnable tasks to progress.
- The runtime MUST NOT promise that every arbitrary third-party `await` is a fairness checkpoint.
- A coroutine performing synchronous CPU-bound work without yielding cannot be cooperatively preempted.

### 4.2 Cancellation safety of operations

Every PerfectIO operation that suspends a task MUST define its cancellation behavior.

For example, a cancelled waiter on a semaphore MUST be removed from the wait queue without consuming a permit.

A cancelled stream receive operation MUST NOT silently discard an item unless the stream contract explicitly permits it.

Cancellation safety is a property of each operation, not merely of the cancellation exception.

## 5. Cancellation Scopes

PerfectIO will provide a `CancelScope` abstraction.

Example:

```python
with perfectio.CancelScope() as scope:
    await perform_operation()
```

Cancellation scopes are synchronous context managers.

Entering and leaving a cancellation scope updates task-local cancellation state. It does not itself require asynchronous I/O.

A cancellation scope:

- Defines a region of work affected by its cancellation request.
- May have an optional deadline.
- May shield work from cancellation originating outside the scope.
- Tracks whether its own cancellation was delivered and caught.
- Suppresses only cancellation attributable to itself when configured to do so.

### 5.1 Scope ownership

Cancellation scopes are task-local and lexically nested.

A task group has a defined cancellation lifetime. Children inherit the task group's cancellation context, rather than arbitrarily inheriting cancellation from whichever scope happens to surround an individual `start_soon()` call.

This distinction is important.

Example:

```python
async with perfectio.create_task_group() as tg:
    with perfectio.move_on_after(1):
        tg.start_soon(worker)
```

The task group was created outside the timeout scope. The timeout does not automatically become the child's lifetime owner.

To make the timeout cover the group and its children:

```python
with perfectio.move_on_after(1):
    async with perfectio.create_task_group() as tg:
        tg.start_soon(worker)
```

The precise scope-inheritance rules MUST be tested against Trio and AnyIO reference behavior.

### 5.2 Nested scopes

Example:

```python
with perfectio.move_on_after(10) as outer:
    with perfectio.fail_after(3):
        await perform_operation()
```

Rules:

- Cancelling an outer scope affects unshielded nested work.
- Cancelling an inner scope does not cancel its parent.
- An inner scope catches only cancellation attributable to itself.
- An outer cancellation MUST NOT be accidentally suppressed by an inner scope.
- Exiting a scope MUST restore the previous cancellation context.
- Scope state MUST NOT leak into unrelated tasks.

## 6. Deadlines and Timeouts

PerfectIO will use absolute monotonic deadlines internally.

The public API SHOULD provide familiar helpers:

```python
with perfectio.fail_after(5):
    await perform_operation()
```

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    ...
```

The exact public signatures and whether these helpers are implemented as context-manager factories or dedicated scope objects will be finalized with the API design.

### 6.1 `fail_after()`

`fail_after()` requests cancellation when its deadline expires and raises a timeout-specific exception if its own cancellation is caught by the scope.

An outer cancellation MUST continue propagating rather than being misreported as this timeout.

### 6.2 `move_on_after()`

`move_on_after()` requests cancellation when its deadline expires and suppresses its own timeout cancellation when leaving the scope.

It SHOULD expose whether its own cancellation was caught.

It MUST NOT suppress unrelated exceptions or outer cancellation.

### 6.3 Monotonic clock

All deadlines MUST use a monotonic clock.

Wall-clock changes, time-zone changes and system-clock corrections MUST NOT move an already-established timeout deadline.

### 6.4 Deadline inheritance

Nested scopes MUST respect the earliest applicable deadline.

Conceptually:

```text
outer deadline: 10 seconds
inner deadline: 30 seconds
effective deadline: 10 seconds
```

An inner scope cannot extend an earlier applicable outer deadline.

The effective deadline is the earliest applicable, unshielded deadline:

```python
effective_deadline = min(applicable_deadlines)
```

A shield changes which cancellation scopes apply to delivery; it does not reset elapsed time or alter the underlying deadline.

### 6.5 Simultaneous events

Deadline expiration is a cancellation request, not an immediate task termination.

If a task failure and deadline expiration occur close together, the runtime MUST preserve the actual failure outcome and MUST NOT arbitrarily replace an observed application failure with a timeout.

The implementation SHOULD define deterministic outcome precedence and test it under race conditions.

## 7. Shielding

PerfectIO will support shielding through cancellation scopes.

Example:

```python
async def worker():
    resource = await acquire_resource()

    try:
        await process(resource)
    finally:
        with perfectio.CancelScope(shield=True):
            await release_resource(resource)
```

Shielding blocks cancellation originating outside the shield.

It does not:

- Disable cancellation from a scope created inside the shield.
- Disable task-group ownership.
- Prevent ordinary exceptions.
- Guarantee that cleanup will finish if cleanup itself fails or blocks indefinitely.
- Provide an unlimited runtime-shutdown guarantee.

### 7.1 Shielding rules

- A shielded region MUST NOT receive cancellation from an outer scope while the shield is active.
- Cancellation originating within the shield MUST remain effective.
- Pending outer cancellation MUST become deliverable after the shield exits, at the next applicable checkpoint.
- Shielding MUST NOT silently extend a deadline.
- Shielded cleanup SHOULD be bounded when used for potentially slow I/O.

The runtime MAY expose a bounded cleanup pattern using an additional timeout scope, but the interaction between a timeout inside a shield and an outer cancellation MUST be specified explicitly.

## 8. Cleanup Guarantees

PerfectIO MUST preserve normal Python cleanup semantics.

When cancellation is delivered, `finally` blocks and context-manager exit methods MUST execute according to normal Python exception rules.

Example:

```python
async def worker():
    resource = await acquire_resource()

    try:
        await process(resource)
    finally:
        with perfectio.CancelScope(shield=True):
            await release_resource(resource)
```

PerfectIO SHOULD document that:

- Cleanup code may itself fail.
- Cleanup code may block indefinitely.
- Shielding does not make a faulty cleanup operation reliable.
- Unbounded shielding can prevent structured shutdown.
- Applications SHOULD use bounded cleanup for operations that may hang.

The runtime MUST NOT silently claim successful cleanup when a cleanup exception or shutdown failure occurs.

## 9. Task-Group Cancellation

Task groups implement structured cancellation.

### 9.1 Child failure

When a child task raises an unhandled exception:

1. The task group records the failure.
2. The group initiates cancellation of its remaining children.
3. Children receive cancellation at applicable checkpoints.
4. Children perform their cleanup.
5. The group waits for all children to reach terminal states.
6. The group propagates the relevant failures.

### 9.2 Parent-body failure

If the parent task raises an exception while inside a task group:

1. The group requests cancellation of its children.
2. The group waits for child cleanup.
3. The parent exception is preserved.
4. Relevant child failures are preserved.
5. The group exits by propagating the appropriate exception or exception group.

### 9.3 Normal group exit

On normal exit, the group waits for all children.

It MUST NOT return while an owned child remains running.

## 10. Multiple Failures and Exception Groups

PerfectIO will use Python's native exception-group facilities on Python 3.11+.

The implementation SHOULD use:

- `ExceptionGroup` for groups containing ordinary exceptions.
- `BaseExceptionGroup` when base exceptions require preservation.

The task group MUST preserve meaningful concurrent failures.

The first observed unhandled child failure initiates fail-fast cancellation. Other child failures that occur before cancellation takes effect MUST also be collected.

Cancellation exceptions MUST be distinguished from ordinary application failures and MUST NOT be indiscriminately included as application errors.

The implementation MUST define how parent-body exceptions and child failures are represented together.

Exception ordering SHOULD follow a documented deterministic collection policy. It MUST NOT be presented as a guarantee of which task failed first in real time when the scheduler cannot establish such ordering.

PerfectIO SHOULD support standard exception-group handling, including `except*`.

## 11. Synchronization Primitive Requirements

Every cancellation-aware primitive MUST define its cancellation safety.

Initial primitives include:

- `Lock`
- `Event`
- `Semaphore`
- `Condition`
- `CapacityLimiter`
- Memory object streams

Examples of required behavior:

| Primitive | Cancellation requirement |
|---|---|
| Lock | A cancelled waiter does not acquire or retain the lock. |
| Semaphore | A cancelled waiter does not consume a permit. |
| Event | A cancelled waiter is removed from the waiter set. |
| Condition | Cancellation does not leave the lock in an invalid ownership state. |
| Memory stream | Cancellation does not cause undocumented loss or duplication of messages. |
| Capacity limiter | A cancelled waiter does not retain a capacity reservation. |

These guarantees MUST be validated through race and cancellation tests.

## 12. Runtime Shutdown

Runtime shutdown is structured.

When the runtime is asked to shut down:

- Runtime-owned task groups MUST be closed or cancelled according to their documented lifecycle.
- Pending tasks MUST be accounted for.
- Cancellation MUST be delivered cooperatively.
- Cleanup SHOULD be allowed to finish within a defined shutdown policy.
- The runtime MUST report tasks that prevent shutdown from completing.
- The runtime MUST NOT silently abandon owned tasks while claiming clean shutdown.

The exact shutdown policy and backend interaction are defined in CEP-003.

## 13. Implementation Architecture

The cancellation model MUST be independent of asyncio's cancellation implementation.

The initial asyncio backend MAY translate PerfectIO cancellation requests into asyncio cancellation operations, but the public behavior MUST be defined by PerfectIO.

The internal cancellation manager SHOULD own:

- Pending cancellation state.
- Scope nesting.
- Scope ownership.
- Shielding state.
- Deadline tracking.
- Cancellation delivery decisions.
- Cancellation attribution.
- Scope exit and restoration.

The backend SHOULD provide the mechanisms required to wake waiting tasks and deliver cancellation safely.

The cancellation manager MUST NOT depend directly on a specific event-loop implementation.

## 14. Testing Requirements

The implementation MUST include tests for:

- Cancellation at a checkpoint.
- Cancellation while waiting.
- Cancellation during cleanup.
- Shielded cleanup.
- Cancellation after leaving a shield.
- Nested cancellation scopes.
- Inner cancellation not cancelling outer scopes.
- Outer cancellation reaching unshielded inner work.
- Inner timeout not extending an outer deadline.
- Timeout exception attribution.
- Outer cancellation not being suppressed by an inner timeout.
- Multiple simultaneous child failures.
- Parent-body exception combined with child failure.
- Cancellation-safe wait-queue removal.
- Runtime shutdown with pending cancellation.
- Repeated cancellation requests.
- Cancellation during task startup.

Tests SHOULD compare observable behavior with Trio and AnyIO wherever the semantics are intended to match.

Race tests SHOULD use controlled scheduling and deterministic synchronization rather than relying only on wall-clock sleeps.

## 15. Open Questions

1. What exact cancellation exception inheritance should be used for the first stable release?
2. Should repeated cancellation requests be counted, coalesced or exposed diagnostically?
3. What should the default maximum cleanup duration be during runtime shutdown?
4. Should cancellation scopes expose their absolute deadline publicly?
5. Should a cancellation scope support explicit manual cancellation through `scope.cancel()`?
6. What diagnostics should be provided for tasks that repeatedly suppress cancellation?
7. Should cancellation attribution be exposed in a public diagnostic API?

These questions SHOULD be resolved through reference tests and implementation experiments before the API is stabilized.

## 16. Summary

CEP-002 establishes cancellation as an owned, cooperative and predictable operation.

The core principle is:

**Cancellation is a request with defined ownership, delivery points, cleanup behavior and observable outcomes.**

PerfectIO will use Trio/AnyIO-inspired cancellation scopes, monotonic deadlines and structured exception propagation while maintaining an independent internal cancellation manager and backend contract.
