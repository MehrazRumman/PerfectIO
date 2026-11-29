# Phase 2 implementation notes

## Included

- Slotted TCB with guarded public lifecycle states.
- Kernel-owned `send()` / `throw()` coroutine stepping inside the task context.
- Runtime and current-task context entered/reset around every step.
- Exactly one Phase 2 trap: `checkpoint`.
- FIFO scheduler with duplicate-enqueue protection.
- Batch semantics: tasks re-enqueued during a batch execute in the next batch.
- `run_until_idle(max_steps=...)` and `Idle(runnable, next_deadline)`.
- Minimal native `Runtime.run()` loop.
- Actionable `TypeError` for unsupported yielded values.

## Explicitly deferred

Phase 3 owns waits, `wait`/`reschedule`, generations, abort contract, timers, inbox, fake clock/driver, instrumentation, seeded perturbation and scheduler contract testing. Phase 4 owns cancellation delivery. Phase 5 owns TaskGroup/start/startup handshake and synchronization. I/O drivers and hosted modes are later phases.

## Review points

1. Validate the exact Python 3.14/3.15 coroutine protocol and typing behavior.
2. Decide the final representation of the three traps; CEP-003 §25.1 allows tagged tuples or small objects and a singleton checkpoint, with Phase 2 benchmark evidence informing the choice.
3. Extend batch tests when task creation during a batch is exposed through TaskGroup.
4. Add the second scheduler policy in Phase 3, not as a public feature.
5. Replace the smoke benchmark with comparable workloads before drawing conclusions.
