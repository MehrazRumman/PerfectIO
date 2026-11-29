# Implementation notes and conformance gaps

## CEP-001 coverage in this draft

| CEP-001 area | Draft status |
|---|---|
| Public task states and immutable `TaskInfo` | Implemented |
| TCB lifecycle and terminal outcome classification | Initial model implemented |
| Parent/group ownership | Reserved on TCB; runtime integration pending |
| TaskGroup states and `start_soon()` | Deferred until kernel/task-group phase |
| `start()` startup handshake | Deferred until task-group phase |
| Task naming rules | To be implemented in task-spawn path |
| Context copy/binding checks | Context storage present; kernel step integration pending |
| Root ownership and shutdown | Kernel/runtime phase pending |

## CEP-002 coverage in this draft

| CEP-002 area | Draft status |
|---|---|
| Dedicated `Cancelled(BaseException)` | Implemented |
| `Abort` result vocabulary | Implemented |
| Scope nesting and LIFO/task ownership | Initial implementation |
| `cancel_called`, `cancelled_caught`, `cancel()` | Initial implementation |
| Scope attribution | Initial implementation |
| Shield visibility | Initial implementation |
| Deadline representation and effective deadline | Initial implementation; no timer registration yet |
| Level-triggered delivery | Requires kernel checkpoint/wait integration |
| Wait abort contract | Requires CEP-003 wait-registration implementation |
| `fail_after()` / `move_on_after()` | Not yet implemented |
| Exception-group splitting | Not yet implemented |
| TaskGroup fail-fast and aggregation | Deferred until task groups |
| Primitive cancellation safety | Deferred until synchronization primitives |

## Important integration work

1. `CancelScope` currently discovers its task through the private current-task ContextVar. The kernel must set and reset that variable around **every** task step.
2. The kernel must invoke cancellation recomputation whenever a scope is entered/exited, cancelled, shielded/unshielded, or has its deadline changed.
3. Deadline expiry currently becomes visible when scope state is observed. The timer service must later register deadlines and wake the kernel at expiry; polling alone is not sufficient.
4. `Abort.SUCCEEDED` and `Abort.FAILED` are only vocabulary here. The kernel's wait registration must enforce their lifecycle and stale-waker rules.
5. A caught `Cancelled` is suppressed only when this scope is the attributed scope, as specified by CEP-002 §5.4.
6. The exact timeout-vs-application-exception precedence and recursive exception-group splitting must be added before claiming CEP-002 conformance.
