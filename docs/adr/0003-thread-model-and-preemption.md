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
The points marked * were decided in the review of the agent's first part; the owner has still to confirm them.
- **Commands and intents are two queues.** Commands from outside wait in the control surface (ADR-0007). The three lanes (`maple_agent.runtime.lanes`) hold intents, which the agent's own watchers and solvers hand in. The bot thread serves CRITICAL first, then one command, then RECOVERY and GAMEPLAY. After four CRITICAL intents in a row one command has its turn, which the next CRITICAL intent ends.*
- **A lane keeps one intent for each name, the newest.*** A watcher sees the same thing on every frame. Copies of one alert can neither crowd out another nor be answered one after the other when they are old.
- **A CRITICAL intent ends a running GAMEPLAY or RECOVERY step, not a CRITICAL one.*** This narrows "fires the running step's `AbortToken`" above. Others wait for the end of a CRITICAL step; only a stop of the agent ends it. Otherwise a detection that is repeated on the next frame would abort its own answer. The price: a disconnect during a solve is answered after the solve, which has a deadline of its own.
- **Who does what when a CRITICAL intent comes in.** The thread that hands it in fires the token and flushes the GAMEPLAY lane, also when the CRITICAL lane is full. The bot thread lets go of the keys before it answers: it is the only sender, and the token has woken it.
- **No token is used twice.** Each step has its own. The token that ends steps and waits is made new when the bot thread takes the last waiting CRITICAL intent; the old one stays fired for whoever still holds it.
- **A long step keeps the agent alive.*** The loop does not turn while a step runs, which can be 25 s. So a step calls `StepContext.tick` at least every 0.1 s: it publishes the snapshot when that is due, takes in the world, lets `stop` end the step at once, and `pause` when the step is not CRITICAL.
- **The state says which lanes are served:** all of them while farming (`enabled`), only CRITICAL while paused or in error, CRITICAL and RECOVERY otherwise. Entering `paused`, `error` or `client_closed` flushes RECOVERY and GAMEPLAY, and so does leaving the first two.*
- **Input is bound to the bot thread,** which claims it once. A press, a move or a click from another thread is refused. A key or a button may be let up from any thread. The stop disarms the input first and then lets the keys go, so a bot thread that hangs and wakes later presses nothing more.
- **Watch-only is a backend, not a condition.** While the setting is on, the backend refuses every event and the driver's module is not loaded. Only the settings file on the machine turns it off, at the next start; an environment variable and a command cannot.
- **Other threads read frozen values.** The capture worker gets the phase of the game as one value that the bot thread replaces, and the metrics read the last look at the world the same way.
- **When the bot thread dies** without having been stopped, the agent stops and its process ends with an error code.
