# CEP-002: Cancellation Scopes and Exception Propagation

**Project:** PerfectIO  
**CEP:** 002  
**Title:** Cancellation Scopes and Exception Propagation  
**Status:** Draft  
**Author:** PerfectIO Contributors  
**Target:** Initial experimental implementation  
**Depends on:** CEP-001 — Task Model and Structured Concurrency Semantics

---

## 1. Abstract

This proposal defines cancellation and exception propagation semantics for PerfectIO.

Cancellation is a fundamental part of structured concurrency. It must be predictable, cooperative, composable, and independent of the underlying execution backend.

PerfectIO will adopt a Trio-inspired cancellation model, retaining familiar AnyIO-style APIs.

The proposal defines:

- Cancellation scopes.
- Cancellation propagation.
- Cancellation checkpoints.
- Deadlines and timeouts.
- Shielding.
- Nested cancellation scopes.
- Cancellation cleanup.
- Cancellation suppression.
- Task group failure behavior.
- Exception aggregation.
- Runtime-level exception handling.

The central objective is to ensure that cancellation never becomes an unpredictable side effect of backend implementation.

## 2. Motivation

Asynchronous applications frequently need to stop operations because of:

- Timeouts.
- User requests.
- Parent task failure.
- Application shutdown.
- Resource exhaustion.
- Service lifecycle transitions.
- Failed dependencies.
- Explicit cancellation requests.

Without consistent cancellation semantics, applications become difficult to reason about.

A cancellation request must not imply immediate termination of arbitrary Python execution.

Python coroutines execute cooperatively. They must reach appropriate suspension or cancellation points before the runtime can deliver cancellation.

PerfectIO should make this behavior explicit.

## 3. Design Principles

### 3.1 Cooperative cancellation

Cancellation is delivered at defined checkpoints.

The runtime must not claim to forcibly interrupt arbitrary Python code.

### 3.2 Structured propagation

Cancellation propagates through task ownership and cancellation scope relationships.

### 3.3 Composable scopes

Cancellation scopes can be nested and may establish deadlines or shielding boundaries.

### 3.4 Predictable cleanup

Tasks must be given an opportunity to execute cleanup code during cancellation.

### 3.5 Cancellation is not ordinary failure

Cancellation must have distinct semantics from application exceptions.

### 3.6 Backend independence

The public cancellation contract must remain consistent across supported execution backends.

### 3.7 No silent cancellation loss

Cancellation must not disappear merely because a coroutine catches an exception unintentionally.

## 4. Cancellation Model

PerfectIO uses cooperative cancellation.

A cancellation request marks a task or scope as cancelled.

The task observes that request at a cancellation checkpoint.

Conceptually:

```text
Cancellation Request
        |
        v
Cancellation State Updated
        |
        v
Task Reaches Checkpoint
        |
        v
Cancellation Delivered
        |
        v
Cleanup Executes
        |
        v
Task Terminates
```

Cancellation is not an instruction to terminate a Python thread or process.

It is a structured request to stop asynchronous execution.

## 5. Cancellation Exception

PerfectIO should define a dedicated cancellation exception.

Proposed conceptual API:

```python
class Cancelled(BaseException):
    ...
```

The final inheritance and compatibility strategy must be checked against Trio and AnyIO behavior.

Cancellation should not normally be caught by broad application handlers such as:

```python
except Exception:
    ...
```

This reduces the chance of accidentally swallowing cancellation.

Cancellation is a control-flow mechanism rather than an ordinary application failure.

The implementation must define how cancellation interacts with Python's `BaseException` and exception-group semantics.

## 6. CancellationScope

Cancellation scopes define cancellation boundaries.

Proposed API:

```python
with perfectio.CancelScope() as scope:
    await perform_operation()
```

A scope may be cancelled explicitly:

```python
with perfectio.CancelScope() as scope:
    scope.cancel()
    await perform_operation()
```

Cancellation should be delivered at the next appropriate checkpoint.

A cancellation scope must maintain:

- Cancellation state.
- Parent scope relationship.
- Deadline information.
- Shielding configuration.
- Scope identity.
- Diagnostic metadata.

## 7. Timeout APIs

PerfectIO should provide familiar timeout helpers.

### 7.1 `fail_after()`

Raises a timeout exception if the operation does not complete within the specified duration.

```python
async with perfectio.fail_after(10):
    await perform_operation()
```

Expected behavior:

- Establish a deadline.
- Allow normal completion before the deadline.
- Request cancellation when the deadline expires.
- Perform cleanup.
- Raise the appropriate timeout exception if the timeout caused cancellation.

### 7.2 `move_on_after()`

Cancels the operation after the specified duration without propagating the timeout as an ordinary exception.

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    handle_timeout()
```

Expected behavior:

- Establish a deadline.
- Request cancellation at expiration.
- Allow cancellation cleanup.
- Suppress only cancellation belonging to that scope.
- Expose whether the scope caught its own cancellation.

### 7.3 Deadline representation

The internal deadline should use a monotonic clock.

Wall-clock changes must not unexpectedly alter timeout behavior.

Proposed conceptual interface:

```python
class CancelScope:
    deadline: float
```

The exact representation should remain compatible with backend clocks.

## 8. Nested Cancellation Scopes

PerfectIO must support nested cancellation scopes.

Example:

```python
async with perfectio.CancelScope() as outer:
    async with perfectio.fail_after(10):
        await perform_operation()
```

The effective cancellation state must account for:

- Parent cancellation.
- Local cancellation.
- Deadline expiration.
- Shielding.
- Scope exit.

The implementation must distinguish which scope is responsible for cancellation.

A nested scope must not silently suppress cancellation originating from an unrelated outer scope.

## 9. Shielding

Shielding temporarily protects an operation from cancellation originating outside its protected scope.

Example:

```python
with perfectio.CancelScope(shield=True):
    await flush_important_data()
```

Shielding is useful for:

- Committing important state.
- Releasing resources.
- Flushing buffered data.
- Completing protocol shutdown.
- Executing bounded cleanup operations.

Shielding must not create an unlimited escape from cancellation.

The runtime should support an outer deadline or explicit timeout around cleanup.

Example:

```python
with perfectio.CancelScope(shield=True):
    with perfectio.fail_after(5):
        await flush_data()
```

A shielded scope may still be cancelled by its own cancellation request or its own deadline.

The exact precedence rules must be defined and tested.

## 10. Checkpoints

Checkpoints are the primary cancellation delivery mechanism.

PerfectIO should expose:

```python
await perfectio.lowlevel.checkpoint()
```

A checkpoint must provide an opportunity for:

- Cancellation delivery.
- Cooperative task scheduling.
- Scheduler fairness.

A separate operation may provide a cancellation checkpoint without necessarily forcing an ordinary scheduling yield:

```python
await perfectio.lowlevel.cancel_shielded_checkpoint()
```

Its precise behavior should be documented and aligned with the chosen Trio/AnyIO compatibility target.

### 10.1 Checkpoint requirements

- Cancellation must be observed at documented checkpoints.
- Blocking synchronous code cannot be interrupted by asynchronous cancellation.
- Long-running CPU loops must cooperate explicitly or run in an appropriate execution facility.
- Backend operations must provide compatible checkpoint behavior.
- Synchronization primitives must document their cancellation safety.

## 11. Cancellation Cleanup

When cancellation is delivered, the coroutine must be allowed to execute its cleanup code.

Example:

```python
async def worker():
    resource = await acquire_resource()

    try:
        await process_resource(resource)
    finally:
        await release_resource(resource)
```

Cancellation must not bypass the `finally` block.

However, cleanup operations themselves may encounter cancellation.

PerfectIO must provide a documented way to shield bounded cleanup work.

Cleanup must not be assumed to complete if the process is forcibly terminated.

This distinction is especially important for future thread, process, and subinterpreter integrations.

## 12. Cancellation Suppression

Cancellation may sometimes be intentionally suppressed.

However, suppression must be explicit and limited to the scope responsible for the cancellation.

The runtime must not automatically suppress unrelated parent cancellation.

Example:

```python
with perfectio.move_on_after(5) as scope:
    await optional_operation()

if scope.cancelled_caught:
    continue_with_fallback()
```

A broad exception handler must not accidentally turn cancellation into successful task completion.

The implementation should follow Trio/AnyIO-inspired cancellation suppression rules.

## 13. Task Group Cancellation

Cancellation interacts directly with task groups.

When one child fails:

1. The failure is recorded.
2. The task group initiates cancellation of remaining children.
3. Children observe cancellation at checkpoints.
4. Children execute cleanup.
5. The task group waits for termination.
6. The group propagates relevant exceptions.

When the parent scope is cancelled, its child tasks must also be cancelled according to structured ownership.

A task group must not report completion while an owned child is still executing.

## 14. Exception Propagation

PerfectIO must define deterministic exception propagation.

There are three principal cases.

### 14.1 Single child failure

If one child fails:

- The task group records the exception.
- Remaining children are cancelled.
- The group waits for cleanup.
- The exception is propagated to the parent.

### 14.2 Multiple child failures

Multiple children may fail before cancellation reaches all of them.

PerfectIO should use Python exception groups to preserve multiple failures.

Conceptual example:

```python
async with perfectio.create_task_group() as tg:
    tg.start_soon(failing_task_a)
    tg.start_soon(failing_task_b)
```

Both exceptions should remain observable if both tasks genuinely fail.

The implementation must avoid losing secondary failures during shutdown.

### 14.3 Parent body failure

If the parent body raises an exception while children are running:

- Child tasks are cancelled.
- The group waits for cleanup.
- Child cleanup failures are preserved.
- The original parent exception remains observable.

The exact aggregation rules must be specified for combinations of parent failures, child failures, and cancellation.

## 15. Exception Group Strategy

PerfectIO should use Python's native `ExceptionGroup` and `BaseExceptionGroup` facilities where available.

The minimum supported Python version must be selected accordingly.

The library should avoid introducing a completely separate exception aggregation system.

The proposed design should distinguish:

- Ordinary application exceptions.
- Cancellation exceptions.
- System-level exceptions.
- Exceptions raised during cleanup.
- Multiple concurrent failures.

Cancellation should not be treated as an ordinary application failure merely because it is represented by an exception.

The implementation must define how cancellation exceptions are filtered or preserved in grouped failures.

## 16. Deadline and Timeout Propagation

Deadlines should propagate through structured scopes.

An outer deadline may constrain the effective duration of nested operations.

A child operation must not extend its parent's deadline unintentionally.

The runtime should support inspection of:

- Current deadline.
- Effective deadline.
- Whether a scope has expired.
- Whether cancellation was requested.
- Whether cancellation was caught.

The effective deadline should be computed using monotonic time.

Deadline inheritance must remain consistent across backends.

## 17. Cancellation Safety of Synchronization Primitives

Synchronization primitives must define their cancellation behavior.

Examples:

### Lock

If a task is cancelled while waiting for a lock, it must not acquire the lock unexpectedly afterward.

### Semaphore

Cancelled waiters must be removed safely from the waiting queue.

### Event

Cancellation while waiting must not corrupt event notification state.

### Condition

Cancellation must preserve lock ownership and notification invariants.

### Memory streams

Cancellation during send or receive must not produce ambiguous message ownership or silently corrupt stream state.

Each primitive should have dedicated cancellation-safety tests.

## 18. Shutdown Semantics

Runtime shutdown is a structured cancellation event.

The runtime should:

1. Stop accepting new root-level work.
2. Request cancellation of runtime-owned tasks.
3. Allow cleanup to execute.
4. Wait within configured shutdown deadlines.
5. Report tasks that fail to terminate.
6. Release backend resources.

PerfectIO must not claim that cooperative cancellation can forcibly stop arbitrary Python code.

Forced termination belongs to process-level execution backends and is outside the guarantees of this proposal.

## 19. Internal Architecture

The cancellation implementation should be separated into independent responsibilities.

```text
CancellationManager
       |
       +-- CancellationScope
       |
       +-- DeadlineManager
       |
       +-- CancellationPropagation
       |
       +-- ShieldingManager
       |
       +-- CheckpointIntegration
       |
       +-- ExceptionPropagation
```

The initial implementation should favor clear Python semantics.

Future Cython optimization may target:

- Cancellation bookkeeping.
- Deadline tracking.
- Scope lookup.
- Task cancellation flags.
- Wakeup notification.

No native optimization should change observable cancellation behavior.

## 20. Testing Requirements

### Cancellation delivery

- Cancellation before first execution.
- Cancellation while waiting.
- Cancellation at checkpoints.
- Repeated cancellation requests.
- Cancellation after normal completion.
- Cancellation during nested task groups.

### Timeouts

- Operation completes before deadline.
- Deadline expires.
- Nested deadlines.
- Outer deadline expires during inner operation.
- `fail_after()` behavior.
- `move_on_after()` behavior.

### Shielding

- Shield protects against outer cancellation.
- Shield does not ignore its own cancellation.
- Bounded cleanup.
- Nested shields.
- Shielding during task-group shutdown.

### Cleanup

- `finally` execution.
- Asynchronous cleanup.
- Cleanup failure.
- Cancellation during cleanup.
- Resource release.
- Shutdown deadline expiration.

### Exception propagation

- Single child failure.
- Multiple child failures.
- Parent body failure.
- Parent and child failures together.
- Cleanup exceptions.
- System-level exceptions.
- Exception-group filtering.

### Synchronization

- Cancelled lock waiters.
- Cancelled semaphore waiters.
- Condition cancellation.
- Stream send and receive cancellation.
- No leaked waiters.

## 21. Compatibility Strategy

PerfectIO should use Trio and AnyIO as the primary behavioral references.

The initial compatibility target should include:

- `CancelScope`.
- `fail_after()`.
- `move_on_after()`.
- Shielding.
- Cooperative checkpoints.
- Task group cancellation.
- Cancellation propagation.
- Predictable cleanup.
- Exception aggregation.

Exact behavior must be compared against the reference libraries before claiming compatibility.

## 22. Non-Goals

This proposal does not define:

- Distributed cancellation.
- Remote task cancellation protocols.
- Forced thread termination.
- Process termination guarantees.
- Actor supervision.
- Scheduler work stealing.
- Native cancellation implementation.
- Application-specific shutdown policy.

These are separate architectural concerns.

## 23. Implementation Milestones

**M1:** Define cancellation exception hierarchy.

**M2:** Implement cancellation scopes.

**M3:** Implement checkpoint-based cancellation delivery.

**M4:** Implement `fail_after()` and `move_on_after()`.

**M5:** Implement nested scopes and shielding.

**M6:** Integrate cancellation with TaskGroup.

**M7:** Implement exception aggregation.

**M8:** Test cancellation safety across synchronization primitives.

**M9:** Verify consistent behavior across execution backends.

## 24. Open Questions

1. Should the cancellation exception hierarchy closely mirror Trio or AnyIO?
2. Should PerfectIO use a cancellation scope object as the central cancellation state for every task?
3. How should multiple cancellation requests be represented and diagnosed?
4. What exact rules should apply when an outer cancellation arrives during shielded cleanup?
5. Should the initial API support absolute deadlines in addition to relative timeouts?
6. How should cancellation interact with Python's `ExceptionGroup` and `BaseExceptionGroup`?
7. What should happen when a child task suppresses cancellation and continues executing?
8. How should runtime shutdown handle tasks that ignore cooperative cancellation?

These questions should be settled through behavioral tests and reference-library comparisons.

## 25. Conclusion

CEP-002 establishes cancellation as a first-class structured concurrency mechanism in PerfectIO.

The design adopts cooperative cancellation, nested scopes, deadlines, shielding, and predictable cleanup.

Exception propagation is treated as part of the task ownership model rather than an independent error-handling feature.

The resulting design should provide familiar Trio/AnyIO-style programming semantics while allowing PerfectIO to develop an independent scheduler and optimized execution engine.

**PerfectIO principle: Cancellation is a request with defined ownership, delivery points, cleanup guarantees, and observable outcomes.**
