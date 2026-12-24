# ADR-0003: Thread model, preemption and timing

- **Status:** accepted, amended 2026-12-14, 2026-12-24 and 2026-12-25 (see the end)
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
- **Multiprocessing for the bot:** IPC on every frame costs latency for no gain.

## Amendment, 2026-12-14
- **Capture is two stages.** The capture library's callback only crops, copies and rejects unwritten images. A `CaptureWorker` thread converts, publishes to the `FrameBuffer`, runs the trackers and feeds burst taps (ADR-0004).
- **Solvers run in the agent** (ADR-0008) and **never send input.** A solver or watchdog returns an intent; the BotThread acts on it. Legacy clicks from its notifier thread; that ends with each solver's port.
- **Heavy models load on a background thread** at start, never on the BotThread.
- **The UI has no thread in the agent**: it is its own process (ADR-0002).

## Amendment, 2026-12-24
- **There is no asyncio loop.** The local API runs on threads of its own: one that listens, and one for each open connection, of which there are at most 32 (ADR-0007). They reach the agent through the `ControlClient` and read-only sources only. Where the watchdogs run is decided with them in R6.

## Amendment, 2026-12-25: the lanes as built
- **Commands and intents are two queues.** Commands from outside wait in the control surface (ADR-0007) and never preempt. The three lanes (`maple_agent.runtime.lanes`) hold intents, which the agent's own watchers and solvers hand in. The bot thread serves CRITICAL first, then one command, then RECOVERY and GAMEPLAY.
- **Who does what when a CRITICAL intent comes in.** The thread that hands it in fires the abort token and flushes the GAMEPLAY lane. The bot thread lets go of the keys: it is the only sender, and the token has woken it. Measured from the intent to the key-up: 0.06 ms on the development PC.
- **The token is made new** when the bot thread takes the CRITICAL intent, so that the step that answers it can wait.
- **The state says which lanes are served:** all of them while farming (`enabled`), only CRITICAL while paused or in error, CRITICAL and RECOVERY otherwise.
- **Input is bound to the bot thread.** A press, a move or a click from another thread is refused. A key or a button may be let up from any thread, so that an agent whose bot thread hangs can still be stopped with nothing held.
- **Watch-only is a backend, not a condition.** While the setting is on, the backend refuses every event and the driver's module is not loaded. Only the settings file on the machine turns it off, at the next start; an environment variable and a command cannot.
