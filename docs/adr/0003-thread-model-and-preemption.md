# ADR-0003: Thread model, preemption and timing

- **Status:** accepted
- **Date:** 2026-11-27

## Context
- **Latency matters most.** Input lag is the top priority, then frame drops, then CPU.
- **Preemption is missing.** A lie detector must interrupt a running combo or walk within about one step. Its 60 s timer leaves a 45 s budget for detect, classify, solve and escalate. In legacy, a blocking `time.sleep` in a skill sequence can delay the response by seconds, and queued gameplay input can fire into the lie detector window (misclicks reset the 5-click counter).

## Decision
- **Threads:**
  - **asyncio loop:** the API, web UI, event fan-out and watchdog scheduling.
  - **CaptureThread:** writes into a locked single-slot `FrameBuffer` with a sequence number.
  - **BotThread:** the only thread that sends input. The hot path never awaits.
- **Priority lanes** on the BotThread command queue:
  - `CRITICAL`: lie detector, death, disconnect.
  - `RECOVERY`.
  - `GAMEPLAY`.
  - A CRITICAL command fires the running step's `AbortToken`. `KeyGuard` releases all held keys immediately, and queued GAMEPLAY input is flushed.
- **Timing rules** (`maple_core.timing`):
  - Every sleep is `sleep(seconds, abort)` and every wait takes a `Deadline`. Raw `time.sleep` is banned by lint.
  - Child tokens let nested steps share one cancellation.
  - The clock is injectable (`perf_counter` in production, `FakeClock` in tests).
- **Lie detector budget (45 s):**
  - detect and enter the state in ≤ 1.5 s;
  - release keys immediately;
  - solve in ≤ 25 s;
  - keep ≥ 15 s spare, then escalate with siren and SMS.

## Consequences
- Preemption latency is bounded by the longest uninterruptible primitive (one key event, or one poll interval of 10 ms).
- Every legacy `time.sleep` must be converted during its port; the lint rule makes the remaining ones visible.

## Alternatives considered
- **Everything asyncio:** awaits on the hot input path add jitter, and the legacy code is synchronous.
- **Multiprocessing for the bot:** IPC on every frame costs latency for no gain. The solver *does* run out of process (ADR-0008).
