# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [v0.0.1a1] - 2026-12-07

### Added
- **Core & Kernel:**
  - Initial proof-of-concept implementation for PerfectIO ([#17](https://github.com/auvipy/PerfectIO/pull/17)) and core Kernel execution engine ([#18](https://github.com/auvipy/PerfectIO/pull/18)).
  - `Scheduler` protocol decoupling scheduling strategy from the Kernel ([#34](https://github.com/auvipy/PerfectIO/pull/34)).
  - `WaitRegistration`, `wait`, and `reschedule` primitives in the Kernel ([#41](https://github.com/auvipy/PerfectIO/pull/41)).
  - `Cancelled` exception defined in `_core` and re-exported from `_cancellation` ([#23](https://github.com/auvipy/PerfectIO/pull/23)).
- **Architecture & Design Specifications (CEPs):**
  - Architectural design document and semantic reference matrix ([#1](https://github.com/auvipy/PerfectIO/pull/1), [#8](https://github.com/auvipy/PerfectIO/pull/8)).
  - CEP-001: Task Model and Structured Concurrency Semantics ([#2](https://github.com/auvipy/PerfectIO/pull/2), [#4](https://github.com/auvipy/PerfectIO/pull/4), [#12](https://github.com/auvipy/PerfectIO/pull/12)).
  - CEP-002: Cancellation Scopes, Deadlines, and Exception Propagation ([#3](https://github.com/auvipy/PerfectIO/pull/3), [#5](https://github.com/auvipy/PerfectIO/pull/5), [#11](https://github.com/auvipy/PerfectIO/pull/11)).
  - CEP-003: Runtime Context, Kernel, Scheduler, and I/O Architecture ([#6](https://github.com/auvipy/PerfectIO/pull/6), [#7](https://github.com/auvipy/PerfectIO/pull/7), [#13](https://github.com/auvipy/PerfectIO/pull/13), [#16](https://github.com/auvipy/PerfectIO/pull/16)).
  - CEP-004: Public API and Architecture ([#9](https://github.com/auvipy/PerfectIO/pull/9)).
  - Runtime execution context and immediate operations documentation ([#37](https://github.com/auvipy/PerfectIO/pull/37)).
- **CI & Tooling:**
  - Per-PR Memray memory profiling report and visual flamegraph artifacts ([#32](https://github.com/auvipy/PerfectIO/pull/32)).

### Changed
- **Kernel Refactoring:**
  - Moved TCB allowed state transitions to a module-level constant ([#27](https://github.com/auvipy/PerfectIO/pull/27)).
  - Moved `task.queued` and `RUNNABLE` guards into the Kernel ([#36](https://github.com/auvipy/PerfectIO/pull/36)).
  - Simplified `_step` context entry and pruned finished tasks in the Kernel ([#38](https://github.com/auvipy/PerfectIO/pull/38)).
- **Documentation & CI:**
  - Rewrote `README.md` with project overview, architecture summary, quick start, and documentation links ([#14](https://github.com/auvipy/PerfectIO/pull/14), [#15](https://github.com/auvipy/PerfectIO/pull/15), [#26](https://github.com/auvipy/PerfectIO/pull/26)).
  - Updated supported Python versions in CI workflow configuration ([#19](https://github.com/auvipy/PerfectIO/pull/19)).
  - Configured memory CI checks to skip documentation-only changes ([#40](https://github.com/auvipy/PerfectIO/pull/40)).
- **Tests:**
  - Updated unit tests to use `pytest.raises(FrozenInstanceError)`, closed `_noop` coroutines, and public imports ([#29](https://github.com/auvipy/PerfectIO/pull/29), [#31](https://github.com/auvipy/PerfectIO/pull/31)).

### Fixed
- Fixed stale method and attribute names in ready-queue and TCB tests ([#20](https://github.com/auvipy/PerfectIO/pull/20)).
- Cleaned up leftover merge conflict markers in `README.md` ([#21](https://github.com/auvipy/PerfectIO/pull/21)).

### Removed
- Removed tracked `.DS_Store` files and added `.DS_Store` to `.gitignore` ([#24](https://github.com/auvipy/PerfectIO/pull/24)).

### Contributors
- [@auvipy](https://github.com/auvipy)
- [@kernelshard](https://github.com/kernelshard)

[0.0.1a1]: https://github.com/auvipy/PerfectIO/commits/0.0.1a1
