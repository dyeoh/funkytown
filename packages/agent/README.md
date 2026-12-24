# maple-agent

The bot runtime, ported from legacy funkytown one subsystem at a time (ADR-0009).

| Module | Use it for |
|---|---|
| `movement.walker` | `HorizontalWalker.walk(x, bounds=, deadline=, abort=)`: closed-loop walk to a minimap x. Moves are HOLD (far) or PULSE (near), each followed by a SETTLE; frames are gated by `seq` and age, keys are always released |
| `movement.types` | The ports: `PositionSample(x, y, seq, captured_at)`, `PositionSource.latest()`, `KeyActuator.press/release` |
| `movement.sim` | `SimPlayer`: 1-D physics fake (latency, accel/coast, frame rate, drops, whole-pixel minimap, edges, walls) on a `FakeClock` |
| `movement.calibrate` | `measure_walk()`: a class's walking speed and `stop_s` (latency + coast), for `WalkTuning` |
| `api.server` | `LocalApi`: the control surface over HTTP, with the standard library only (ADR-0007) |
| `api.settings` | `ApiSettings` (`bind_host`, `port`, `token`) and `ApiLimits` |
| `api.sources` | `ApiSources`: everything the API can reach, as small read-only interfaces |
| `api.handlers`, `api.router` | One handler for each route of the contract's table, and the way from a request line to it |
| `api.places` | `ConnectionThreads`: who may take a thread |
| `api.connection`, `api.head`, `api.client`, `api.stream` | One connection: its request, taken strictly, its answer or its event stream, and the bounds on each |
| `api.auth` | `TokenGate`: whether a request carries the token, and the change to a new one |
| `api.tokens` | The token in the machine's store: `ensure_token` for an agent's start, `new_token` for a person who replaces it, `read_token`, `fingerprint` |
| `api.token_cli` | `new_token`, `read_token` and `fingerprint` on the command line. It never makes a first token unasked |
| `api.files`, `api.machine`, `api.version`, `api.metrics` | The debug files, the machine's memory, the build stamp, Prometheus text |
| `control.surface` | `ControlSurface`: commands in, snapshots and events out (ADR-0007). `ControlClient` is the side for everybody outside the bot thread |
| `control.registry` | `CommandRegistry`: the typed handlers, named `Action`s and changeable settings an agent takes, fixed when it is built |
| `control.plain` | Which types a value sent with a command may have |
| `control.ledger` | `CommandLedger`: the bounded queue, the outcomes and the idempotency keys |
| `control.snapshots` | `SnapshotSlot`: the newest status snapshot, written and read without a lock |
| `control.events` | `EventHub` and `EventListener`: numbered bus events on bounded queues |

## Control surface
Nothing in `control` opens a socket or starts a thread.

**What the local API calls** (`ControlClient`, from any thread):

| Call | Answer |
|---|---|
| `submit(envelope)` | a `CommandAck` at once: queued; for a repeated key, `duplicate` with the first command's id, state and expiry; or a reason |
| `command(command_id)` | its `CommandStatus`, or None when unknown or forgotten. An overdue command shows as expired |
| `snapshot()` | the newest `StatusResponse`, or None before the first |
| `listen(maxsize)` | an `EventListener`: `get(timeout_s)`, `drain()`, `close()` |

`get` is the only call that waits for something to happen, and `close` wakes it. `submit`, `command`, `listen`, `close` and `drain` take a lock for a moment; `snapshot` takes none.

**Close every listener,** in a `with` block or in `finally`, when its client has gone. One left open keeps its queue and one of the 16 places, and costs every event a little, until the surface is closed.

**What the bot loop calls** (one thread, the bot thread; a second one gets `WrongThreadError`):
- `run_next(abort)` at its loop boundary: it announces the commands that expired, then runs one command.
- `publish_snapshot(build)`: `build` returns the `AgentStatus`. The surface reads the event number before it calls `build`, so change the state first and publish the event after, and the snapshot can say which events it contains.

`close()` comes last, when the loop has ended: new commands are refused as `agent_stopping`, and every listener is closed.

**Rules**
- **Only the bot thread publishes.** Submitting and looking up publish nothing, so no bus handler runs on an API thread because of them.
- **A command holds the bot thread while it runs.** A handler honours `context.deadline` and `context.abort`, passes both to every wait, and hands long work to somebody else. A timeout is cooperative: nothing stops a handler that ignores its deadline.
- **A handler says how it went** by returning (`Done` or None), or raising `CommandFailedError` with a reason. An `AbortedError` ends the command as preempted and a `WaitTimeoutError` as timed out. `SystemExit` ends it as `agent_stopping` and goes on. After any other error, or a wrong return, the caller sees the error's type and the log has its message and traceback: keep private values out of error messages.
- **Action arguments and settings** are booleans, numbers with both bounds, fixed choices and `Identifier` names (`control.plain`), read strictly. Anything that could hold a path, a command line or code is refused at registration.
- **A `check`** runs on the sender's thread before a command is queued. It must be quick and must not touch bot state.
- **Memory is bounded** by `LedgerLimits`: 32 waiting commands, one running and 256 ended, for 10 minutes after their end. A retry later than that is a new command.
- **To try an expired command again,** send a new key: the old one still gives the expired command back.
- **Log what you publish** when it is an `Alert`, a `LieDetectorDetected` or a `RecordingEnded`: after a gap a client finds it only in `/v1/logs`.

## Local API
```python
api = LocalApi(settings.api, default_resolver(data_dir), ApiSources(control=surface, ...))
api.start()      # returns at once; a thread of its own reads the token, or makes the first one, and listens
...
surface.close()  # first: the streams still carry its last events
api.close()      # stops listening, ends the streams, waits up to 5 s; True when nothing is left
```
`start` never fails because of the network or the token. While the token cannot be read, or the address is taken, the agent runs without its API: one `api.not_listening` line says why, and it tries again every 30 s.

**The token** (ADR-0007)
- **The first one** is made by the agent at its start, when the store has none (`api.token_created`). An agent that already has one makes none when the store has lost it (`api.token_missing`).
- **One that is there is never replaced by the agent.** `api.not_listening` gives the reason: `token_unreadable` (a damaged file, a DPAPI failure, another Windows user's file), `token_unusable` (too short, or with characters a header cannot carry), `token_not_stored` (the first one could not be written). The first two need a person: put the store right, or make a new token.
- **To replace it with a UI:** its "API access" page (R6), which calls `new_token(resolver, settings.api.token)`.
- **To replace it without one,** on the machine itself and **as the Windows user the agent runs as** (nobody else can read the agent's secrets, and what another user writes the agent cannot read):
  ```bash
  python -m maple_agent.api.token_cli new --data-dir <the agent's data folder>          # makes, stores and prints a new token
  python -m maple_agent.api.token_cli fingerprint --data-dir <the agent's data folder>  # its short name, as in the log
  python -m maple_agent.api.token_cli show --data-dir <the agent's data folder>         # prints the token
  ```
  `--ref` names the secret when the setting `api.token` is not the default. The command logs nothing, prints only what is a usable token, and repeats nothing of a command line it refuses. `new` also replaces a token that cannot be read or used.
- **A running agent takes the new token** within 3 s of traffic (`api.token_changed`): it looks into its store at most that often, when a request comes or an open event stream wakes. Nobody has to show the new token. From then on the old one is a 401, and the event streams opened with it end within about a second. While the store cannot be read or holds nothing usable the agent keeps the token it has (`api.token_not_reread`).
- **After a 401** a client on the same machine reads the token from the store again and retries once. Another client needs the new token from a person. The new token can get a 401 for up to 3 s after the change, when the agent had looked just before it, so a retry that fails is worth repeating after that time, and no sooner. A 401 that stays means another store or a store the agent cannot read: see its log.
- **Its fingerprint,** 8 hex characters of its SHA-256, is all that is ever logged, and `/v1/logs` leaves even that out.

**Settings**

| Setting | Default | Meaning |
|---|---|---|
| `api.bind_host` | `127.0.0.1` | The IPv4 address to listen on. Another machine can connect only when this is the address of a network interface. Then the token and everything served travel unencrypted, and the agent logs `api.unencrypted` |
| `api.port` | 7777 | Clear of the legacy status server (8377) and the VM tool's page (8378) |
| `api.allowed_hosts` | none | Names a client may use for this machine besides its address, such as `["my-pc.nord"]`: at most 16 host names, without a port or a wildcard, in any case |
| `api.token` | `dpapi:agent_api_token` | The reference to the token (ADR-0006): at least 32 characters, each a letter, a digit or one of `-._~+/`, and no `=` |

**Limits** (`ApiLimits`, constants)

| What | Limit | Past it |
|---|---|---|
| Open connections, a thread each (and one that listens) | 32 | 503, or a reset when the client is already sending |
| Connections of one address that have not shown the token | 8 | the oldest is let go; with 4 of those still ending, 503 |
| Event streams | 16 (`MAX_LISTENERS`) | 503 |
| Pictures, logs, memory, debug files, at a time | 2 | wait up to 2 s, then 503 |
| Request line and headers | 16 KB, 64 headers | 431 |
| Body | 128 KB | 413 |
| The whole request to arrive | 5 s | closed |
| A client to take one block of an answer | 10 s | closed |
| One file to be sent | 10 minutes | cut off |
| Folders and files in the listing | 5000 | left out, and `truncated` is set |
| Looks into the store while there is traffic | one in 3 s, one thread (one more after a change) | the token stays what it was |
| Events waiting for a slow client | 1024 | the oldest are dropped, and the numbers jump |

**What a client must do**
- Send `Authorization: Bearer <token>` with everything but `/v1/health`: that word as it is written here, a space, the token. A wrong token and none get the same 401.
- Use the address the agent listens on with its port, or a name from `api.allowed_hosts` with that port or none in `Host`. Any other `Host` is a 421, which does not say what is accepted. HTTP libraries take `Host` from the URL, so this is about the URL. Send no `Origin` and no `Sec-Fetch-Site` (a 403), and `Content-Type: application/json` with a command (else a 415).
- Open a connection for each request: the agent closes it after its answer.
- Send only what the contract declares: an unknown query parameter or field is a 422.
- For events: open `/v1/events` first, then read `/v1/status`, and leave out events up to its `event_seq`. Keep the sending side of the connection open while reading: the agent takes a half-closed one for a client that has left. Reconnect when the stream ends or has said nothing for well over 15 s, the time after which the agent sends a comment. After a gap in `id` or a new `stream_id`, read the snapshot again (`packages/contracts/README.md`).

```bash
curl -N -H "Authorization: Bearer $TOKEN" http://127.0.0.1:7777/v1/events
```

**Rules**
- **It cannot hold up the bot thread:** it reaches the agent only through `ControlClient` and the sources, on its own threads. A source is called on several threads at once, takes nothing the bot thread waits for, and hands out what no longer changes.
- **Whatever keeps the interpreter busy for milliseconds** is made two at a time (`Handlers`), and in blocks with a pause between them where it can be, as `/v1/logs` is: the bot thread shares the interpreter. 2000 log lines take about 0.12 s that way, nearly all of it pauses.
- **Nothing a client sends is a path.** The three segments of a debug file are compared with the names the folders hold, and no link or junction is followed.
- **A client cannot fill the log:** refusals and failures are logged once a minute of each kind, with their number.
- **The token is in no log and no answer.** The API keeps a digest of it, and an answer repeats no name or value it was sent.
- **What a loop turn costs under load:** `benchmarks/measure_api_load.py`, run by hand; the figures are in ADR-0007.

## Tuning
`WalkTuning.stop_s` is the only class-specific number. It is the distance the
player keeps going after the release decision, as seconds of walking, so it
does not depend on the map's minimap scale. Measure it per class with
`measure_walk` (median of several runs each way).

## Public API
<!-- public-api:start -->
Generated by `python -m maple_devtools.checks --write`. Do not edit between the markers.

| Module | Public names |
|---|---|
| `maple_agent.api.auth` | `Accepted`, `TokenGate` |
| `maple_agent.api.client` | `Client`, `Incoming`, `turn_away` |
| `maple_agent.api.connection` | `Connection`, `Service` |
| `maple_agent.api.errors` | `ApiError`, `invalid`, `known_names` |
| `maple_agent.api.files` | `DebugFiles`, `OpenFile` |
| `maple_agent.api.handlers` | `Call`, `Handlers`, `log_line`, `logs_page`, `part_of` |
| `maple_agent.api.head` | `HeadLines`, `body_length`, `check_address`, `check_body` |
| `maple_agent.api.machine` | `MemoryCounters`, `MemoryReader`, `MemoryStatus`, `Usage`, `by_program`, `system_look` |
| `maple_agent.api.metrics` | `Metric`, `render` |
| `maple_agent.api.places` | `ConnectionThreads`, `Visitor` |
| `maple_agent.api.router` | `Match`, `NoQuery`, `Pattern`, `Router`, `read_body`, `read_query` |
| `maple_agent.api.server` | `Listening`, `LocalApi` |
| `maple_agent.api.settings` | `ApiLimits`, `ApiSettings` |
| `maple_agent.api.sources` | `ApiSources`, `FileSource`, `FrameSource`, `LogSource` |
| `maple_agent.api.stream` | `EventStream`, `framed`, `next_batch` |
| `maple_agent.api.text` | `sendable`, `sendable_value` |
| `maple_agent.api.throttle` | `Throttle` |
| `maple_agent.api.token_cli` | `Parser`, `main`, `run` |
| `maple_agent.api.tokens` | `TokenError`, `digest_of`, `ensure_token`, `fingerprint`, `new_token`, `read_token`, `short_name`, `usable` |
| `maple_agent.api.version` | `git_revision`, `read_build_stamp`, `read_version` |
| `maple_agent.api` | `ApiError`, `ApiLimits`, `ApiSettings`, `ApiSources`, `DebugFiles`, `FileSource`, `FrameSource`, `LocalApi`, `LogSource`, `MemoryReader`, `Metric`, `OpenFile`, `read_version` |
| `maple_agent.control.events` | `EventHub`, `EventListener`, `TooManyListenersError` |
| `maple_agent.control.ledger` | `CommandLedger`, `Entry`, `LedgerLimits`, `Outcome`, `Stage`, `rejected`, `shorten` |
| `maple_agent.control.plain` | `is_plain`, `model_problem`, `strict_json` |
| `maple_agent.control.registry` | `Action`, `CommandContext`, `CommandFailedError`, `CommandHandler`, `CommandRefusedError`, `CommandRegistry`, `Done`, `Prepared`, `RegistrationError` |
| `maple_agent.control.snapshots` | `Published`, `SnapshotSlot`, `changed_fields` |
| `maple_agent.control.surface` | `ControlClient`, `ControlOptions`, `ControlSurface`, `WrongThreadError`, `utc_now` |
| `maple_agent.control` | `Action`, `CommandContext`, `CommandFailedError`, `CommandHandler`, `CommandLedger`, `CommandRefusedError`, `CommandRegistry`, `ControlClient`, `ControlOptions`, `ControlSurface`, `Done`, `EventHub`, `EventListener`, `LedgerLimits`, `RegistrationError`, `SnapshotSlot`, `TooManyListenersError`, `WrongThreadError` |
| `maple_agent.movement.calibrate` | `CalibrationError`, `WalkMeasurement`, `measure_walk` |
| `maple_agent.movement.sim` | `SimPlayer`, `SimProfile` |
| `maple_agent.movement.types` | `KeyActuator`, `PositionSample`, `PositionSource`, `WalkModel`, `direction_key` |
| `maple_agent.movement.walker` | `HorizontalWalker`, `WalkOutcome`, `WalkResult`, `WalkTuning`, `clamp_target` |
| `maple_agent.movement` | `HorizontalWalker`, `KeyActuator`, `PositionSample`, `PositionSource`, `WalkModel`, `WalkOutcome`, `WalkResult`, `WalkTuning`, `clamp_target`, `direction_key` |
<!-- public-api:end -->

## Dependencies
- **Depends on:** `maple-contracts`, `maple-core`, `maple-vision` (frames and their encoding, for the API), `pydantic`.
- **Imports from maple:** `maple_contracts`, `maple_core`, `maple_vision` (import-linter). No web framework.

## Tests
`uv run pytest packages/agent`: walker convergence against the sim on fast,
slow and laggy-VM profiles, plus edges, walls, stale feeds, aborts and deadlines.
The control surface has unit tests on a fake clock and tests with real threads against a fake bot loop.
The local API is tested over real connections on a free port of the loopback address.

Budgets: `uv run pytest packages/agent -m bench`.
