# Performance standard

Applies to everything in `packages/`. Decided in ADR-0010.

**Priority when trading off:** input lag > frame drops > CPU > reliability > simplicity.

## How it is enforced
1. **Budgets** live in `docs/standards/performance.toml`: one entry per hot path, with a limit and a unit. `docs/reference/performance-budgets.md` is generated from it.
2. **Benchmarks** hold the budgets. A benchmark lives in `packages/<name>/benchmarks/test_bench_<name>.py`, is marked `bench`, and asserts a measurement against `budget_limit("<budget>")` (`maple_devtools.bench`). CI runs `pytest -m bench` on the Windows job.
3. **The check** (`maple_devtools.checks.budgets`) fails when an `enforced` budget has no benchmark, or a benchmark cites a budget that is not enforced.
4. **Live numbers.** Every port's live check records the same quantities on a VM, next to the legacy bot's, in its pull request. CI runners are shared and noisy; the VM is the real measure.

## Budgets
- A budget is set from what the bot needs, not from what the code happens to achieve. It carries margin for a slow CI runner.
- `planned` budgets belong to code that is not ported yet. They turn `enforced` in the pull request that ports it.
- A change that needs a larger budget says why in the pull request and changes the budget file in the same commit.

## Rules for hot paths
A hot path is anything that runs per captured image or per input event.
| Rule | Why | Enforced by |
|---|---|---|
| No allocation of a full frame except the one copy out of the capture callback. Share frames read-only. | A 1366x768 BGRA copy is 4.2 MB | review, `capture.*` budgets |
| No lock held across image work. | A waiter must never be stalled by a consumer | review |
| No log call above `debug`, and no formatting. | Volume and cost | `docs/standards/logging.md` |
| Cheap checks before expensive ones: a timestamp or a state before a template match. | CPU | review |
| Match in a region of interest, never the full frame. | CPU | review, `vision.*` budgets |
| Waits are on a condition or an event with a `Deadline`, never a polling loop with a fixed sleep. | Input lag | ruff `TID251` (no raw sleep), review |
| Only the BotThread sends input, and no step of it blocks longer than the preemption budget. | A CRITICAL event must interrupt within one step | `agent.preemption` budget |
| Heavy loads (models, large assets) happen on a background thread at start. | The bot thread must stay responsive | review, ADR-0008 |

## Measuring
- Use `micros_per_call` from `maple_devtools.bench`: it takes the fastest of several rounds, which is the round least disturbed by other work. A benchmark is there to catch a regression in the code. Tail latency (p95, pauses) is not visible in it: that is measured in the live check on a VM.
- Measure the operation, not its setup: build inputs outside the measured function.
- For anything with a clock inside, inject a `FakeClock` so the benchmark measures the code, not a sleep.
