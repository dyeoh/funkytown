# ADR-0007: Ways of running, and one control surface

- **Status:** accepted, amended 2026-12-23, 2026-12-24 and 2026-12-25 (see the end)
- **Date:** 2026-12-14

## Context
- **November's plan** put an always-on orchestrator on the host: fleet dashboard, health, rotation, deploys and secrets.
- **What happened:** the orchestrator has not run since June 2026. Its deploy-on-commit hooks were disabled on 2026-12-12. Rotation (max meso swap, pet storage), health and recovery are done inside the bot. Deploys go through the offline VM tool. The fleet is two VMs.
- **Requirement (2026-12-14):** the bot must run standalone, with the orchestrator optional, and under an orchestrator on the local network. Remote orchestration is not needed now: a remote machine runs standalone.
- **The legacy status server is read-only by design**, so today there is no way to command a bot except at its own window.

## Decision
- **The agent is autonomous.** Capture, input, rotation, health watchdogs, login recovery, solving and stopping never depend on another process.
- **One control surface.** Everything outside the bot thread acts on the agent through the same three things:
  - *commands in* (`CommandEnvelope`: an id, an idempotency key, a typed action) queued to the bot thread and acknowledged;
  - *snapshots out* (immutable state: FSM state, map, position, capture and input info, build stamp);
  - *events out* (the classes in `maple_contracts.api.v1.events`).
- **Users of the control surface:** the agent's local API, and through it `maple-ui` (ADR-0002) and the orchestrator. None of them touches bot state directly.
- **Local API:** token protected. Where it listens is its own setting, `api.bind_host`: the loopback address by default, the local network address when an orchestrator or a UI on another machine must reach it.
- **Orchestrator (optional, local network only):** it calls each agent's API and listens to its event stream. It owns the fleet page, start/stop/preset commands, log and recording collection, alerts and bundle rollout (ADR-0011). If it is down, nothing on a game machine changes.
- **Never accepted over the API:** shell commands, arbitrary file writes, unsigned or unverified code. Only typed contract commands, and bundles checked against their SHA-256.
- **Secrets stay on the machine** (ADR-0006). There is no secrets push.

## Consequences
- Standalone and orchestrated machines run the same agent with one setting different.
- The control contract has to be fixed before the agent core is written (roadmap R5), because the UI and the orchestrator both depend on it.
- With no orchestrator, collecting logs and recordings stays a manual pull from each agent's API.

## Future: remote orchestration
Not built. When a machine outside the orchestrator's network must be managed, the agent will open an outgoing websocket to the orchestrator over a private VPN (WireGuard or Tailscale), carrying the same commands, snapshots and events. Nothing is exposed to the internet. That change gets its own ADR.

## Alternatives considered
- **Orchestrator on the critical path** (November's plan): one more thing that must be up for the fleet to farm, for two VMs.
- **Agents dialling out to the orchestrator now:** needed only for remote agents; on a local network a direct call is simpler and is what the status server tooling already does.
- **No orchestrator at all:** loses one-place rollout and collection once there are more instances.

## Amendment, 2026-12-23: the shape of a command and its life
**Context.** The decision names a `CommandEnvelope` (an id, an idempotency key, a typed action), but `maple_contracts.api.v1` had five unrelated write routes, no idempotency key, a result lookup for actions only and no event for an outcome. The input self-test and the recorder answered inside the request, although the self-test sends input, which only the bot thread may do (ADR-0003).

**Decision.**
- **One way in:** `POST /v1/commands` takes a `CommandEnvelope`: `command_id`, `idempotency_key`, `command` and `expires_in_s`. It replaces the five write routes, and `GET /v1/commands/{command_id}` replaces the lookup. `command` is one of five typed kinds: `bot`, `action`, `config`, `input_selftest`, `record`. A new kind is a decision about what a machine may be told to do.
- **The sender makes both names.** The id names this command, so its events and its lookup work even when the acknowledgement was lost. The key names what is wanted: a retry repeats it, and nothing is queued twice. The answer to a retry is an acknowledgement with `duplicate` set and the first command's id, its state now and its expiry. Two commands are the same when they are equal after validation, with types and defaults: `true` is not `1`, and a default spelled out is no difference. A known key with a different command, and a known id with a different key, are refused.
- **Acknowledged at once:** accepted and queued, or rejected with a reason: `queue_full`, `unsupported_kind`, `unknown_action`, `invalid_arguments`, `setting_not_changeable`, `refused` (by the handler's own check), `id_in_use`, `key_reused`, `agent_stopping`. A rejection is forgotten, so the same envelope may be sent again. Over HTTP both are a 200 with a `CommandAck`; an `ErrorResponse` means there was no valid envelope to acknowledge.
- **Life:** `queued`, then `running`, then `finished` or `failed`. A command not started within `expires_in_s` becomes `expired` and never runs, so a stuck bot does not act on old orders when it comes back; it ended when it was due, whenever that is noticed. Failures: `failed` (the handler gave up), `timed_out`, `preempted`, `agent_stopping` (the process ended while it ran, as a `restart` does), `error` (unexpected: the caller sees the error's type, the log has its message and traceback).
- **Outcome:** the lookup, and one `command_ended` event for each accepted command. Outcomes and their keys are kept for 10 minutes, in memory: an agent that restarts has forgotten them, which a client sees by the new `stream_id`. At most 289 commands are kept: 32 waiting, one running and 256 ended. If more than 256 ends wait for a stuck bot thread to announce them, the oldest are dropped and counted in the log.
- **Only the bot thread publishes** what the surface has to say. A lookup shows an overdue command as expired and changes nothing. A submit may clear overdue commands to make room; their events wait for the bot thread's next turn.
- **Commands never preempt.** The bot thread takes them at its loop boundary, one a turn, oldest first. Dropping the overdue ones, looking at the thread's `AbortToken` and taking the next command are one step, so nothing starts late or after the token has fired. A CRITICAL intent ends a running command as `preempted` (ADR-0003). It is not started again by itself.
- **"Never accepted" is structural.** An action's arguments and a changeable setting may only be booleans, numbers with both bounds, fixed choices and `Identifier` names, which hold no dot, slash or space. The agent refuses to register anything else, and reads the values strictly: `"false"` is not a boolean and `"7"` is not a number. Settings can be changed only if the agent lists them, each with its type. A setting that names a file, a program or an address does not belong on that list.
- **A recording outlives its command.** The recorder takes it over, the command finishes with the folder it will have, and the recorder publishes `recording_ended` with the command's id when the folder is complete or could not be written.
- **Events are numbered per agent run:** `seq` grows by one with every event, whoever listens, and `stream_id` is new at each start. A snapshot carries both, with `published_at`: everything up to its `event_seq` is in it. `snapshot_changed` names the changed status fields that no other event reports; the first snapshot names them all. After a gap a client reads `/v1/status`, looks up the commands it waits for, and reads `/v1/logs` for alerts, lie detectors and recordings.
- **Requests are strict, answers are open.** See the amendment of the same date in ADR-0011.

**Consequences.**
- A UI or an orchestrator needs one request, one lookup and one event for everything it can ask.
- A handler must return quickly or honour its deadline and abort token: it holds the bot thread.
- Whoever publishes an `Alert`, a `LieDetectorDetected` or a `RecordingEnded` logs it too, because the log is where a client finds it after a gap.
- An action that needs free text or a list cannot be registered until this decision is amended.

**Alternatives considered.**
- **Keeping the write routes and sending the key in an `Idempotency-Key` header:** a smaller change to the table, but the websocket of a later remote orchestration has no headers, and the unrelated shapes would stay.
- **An id made by the agent:** the sender could not match events to a command whose acknowledgement it never got.
- **Letting `stop` and `pause` preempt a gameplay step:** ADR-0003 gives that to the CRITICAL lane only. To be decided with the lanes in R6.
- **Leaving a recording's end to the file listing:** the listing shows a finished folder, but a recording that failed would look like one that is still being written.

## Amendment, 2026-12-24: the local API is the standard library's, and events are server-sent
**Context.** The surface of the last amendment needed a server. The contract planned a websocket for the events, which the standard library does not have. Measured in a fresh Python 3.11 process on the development PC, on top of pydantic, serving one route and answering one request, three runs each:

| Server | Private memory added | Time to the first answer | Packages to ship |
|---|---|---|---|
| standard library `http.server` | 0.6 to 0.8 MB | 35 ms | 0 |
| standard library + `websockets` | 3.4 to 4.9 MB | 0.2 s | 1 |
| Starlette + uvicorn | 9 to 12 MB | 0.9 s | 7 |
| aiohttp | 11 to 13 MB | 0.5 s | 9 |
| FastAPI + uvicorn | 21 to 23 MB | 1.5 s | 10 |

**Decision** (the owner's, 2026-12-24).
- **The standard library only:** `http.server` and `socketserver`, a thread a connection, one request a connection. No web framework and no new package; import-linter holds it.
- **Events are server-sent events:** `GET /v1/events` answers `text/event-stream`, so one HTTP port serves everything. `id` is the event's `seq`, `event` its type, `data` the `EventEnvelope`. There is no replay and `Last-Event-ID` is ignored: a client that lost events reads the snapshot, as after any gap.

**Why.** A game VM has 6.1 GB with about 3 GB free, so memory did not decide. What did:
- the control surface is made for threads: a listener waits in a blocking `get`, which a connection's own thread calls directly;
- there is no package to deliver offline, and to keep patched, for the one part that listens on the network;
- the project has its own route table, OpenAPI document and pydantic validation, which is most of what a framework would bring.

**What follows from it.**
- **Exactly the route table is served.** The server cannot be built with a handler too few or too many.
- **The token comes before everything about the API.** Without it a request gets the same 401, whether its route exists or not; only `/v1/health` is open. Only what is wrong with the request as such is said earlier: unreadable HTTP, a head that is too large, another `Host`, an `Origin` or a `Sec-Fetch-Site`. The setting `api.token` holds a reference (ADR-0006). A token has at least 32 characters, letters, digits and `-._~+/`; the padding `=` is not taken, because it would only make a short one look long.
- **No web page is a client.** A request with an `Origin` or a `Sec-Fetch-Site` is refused (a browser sends the second also without the first, but only to `https` and loopback addresses), and `Host` must be the address and port the agent listens on (or `localhost` for the loopback address), so a page cannot reach the API through its reader's browser, nor under a name of its own that points here. A machine's own name is accepted only when the owner lists it in `api.allowed_hosts` (none by default; with the agent's port or without one, never with another). The 421 does not say which names are.
- **The agent never waits for its API.** With no token, or an address that is taken, it logs that once and tries again every 30 s.
- **The default port is 7777** (the owner's choice, 2026-12-24). It is clear of the legacy status server (8377) and the VM tool's page (8378), which may run on the same machine.
- **A path from a client is never used as a path.** A debug file's three segments are compared with the names in the folders; nothing is joined or decoded, and no link, junction or mount point is followed.
- **Idle connections cannot keep a client out.** An address has at most 8 connections that have not shown the token yet; with one more the oldest is let go. What remains possible: a program that opens connections faster than they are let go (12 of one address within 0.1 s) gets that address refused for as long as it goes on, on the loopback address together with every other program there; enough addresses together can take all the places. The API is then out of reach, and the bot goes on.
- **Heavy pages are made two at a time:** the pictures, the logs, the memory and the debug files. Others wait up to 2 s and then get a 503.

**Price.**
- The routing, the token check, the size limits, the timeouts and the connection cap are ours to write, test and keep right.
- A thread for each open connection, so their number is capped: 32, of which 16 at most are event streams, beside the one that listens.
- No TLS: on a local network everything travels in the clear, the token as well as the screenshots, the logs, the files and the commands. `api.bind_host` is the loopback address unless somebody changes it, the agent logs a warning when it is not, and remote orchestration still gets its own ADR.
- The API shares the interpreter with the bot thread, which the next paragraph measures.

**What it costs the bot thread.** Measured on the development PC (Ryzen 7 9800X3D, Windows 11, Python 3.11.2, two game VMs running), 1.6 to 2 s a scene. A turn is `run_next` with nothing to do and one published snapshot. The clients were in a second process: four polling `/v1/status`, one reading the events, and in some scenes a fifth polling one more page twice a second.

| | Turn, median | Turn, p95 | Wakes late, worst |
|---|---|---|---|
| Without the API (8 runs) | 0.07 to 0.10 ms | 0.11 to 0.18 ms | 1.2 ms |
| Four status clients, pauses of 1 s, 50 ms or none | 0.08 to 0.11 ms | 0.13 to 0.22 ms | 2.0 ms |
| with 2000 log lines, made in one go (5 runs) | 0.09 to 0.11 ms | 0.13 to 0.19 ms | 9 ms |
| with 2000 log lines, made in blocks of 100 (3 runs) | 0.09 to 0.10 ms | 0.13 to 0.16 ms | 1.3 to 5.7 ms |
| with the memory page (5 runs) | 0.09 to 0.10 ms | 0.14 to 0.17 ms | 1.0 ms |
| with a screenshot (5 runs) | 0.09 to 0.11 ms | 0.16 to 0.21 ms | 4.5 ms |

- **These figures are from before the review of 2026-12-24.** Since then log lines are made in blocks of 250, heavy pages two at a time, events in batches and the memory reading is kept for a second. Nothing has been measured again.
- **Not measured:** the file listing, large commands, several heavy pages at once, and any of it on a game VM, which has fewer and slower processors.
- `packages/agent/benchmarks/measure_api_load.py` repeats it. It was rewritten from the script that gave these figures, with the file listing added, and has not been run in this form. No budget rests on it: it is too noisy for a shared CI runner.

**Alternatives considered.** The four others in the table. `websockets` was the closest: one small package, but a second protocol and a second port or a hand-written upgrade, for a stream that only ever goes one way.

## Amendment, 2026-12-24: the life of the API's token
**Context.** The API of the amendment above read its token once, when it began to listen, and served nothing until somebody had put a token into the store. Nothing said who makes it, or how it is replaced.

**Decision** (the owner's, 2026-12-24; the look on behalf of the current token came from the review of the same day and the owner confirmed it that evening).
- **The agent makes the first token,** at its start, when its store has none: 256 random bits, 43 characters (`maple_agent.api.tokens`). The look into the store, the writing and the reading back happen under one lock, and both of two agents that start together use what the store then holds. The lock is a file in the store's own folder that the operating system locks, and frees when its holder dies (ADR-0006), so no other store shares it and only who may write in that folder can hold it. An agent that has a token makes none, also when its store has lost it: it keeps the one it has and logs `api.token_missing`.
- **A token that is there is never replaced by the agent.** One that cannot be read (a damaged file, a DPAPI failure, another Windows user's file) or that is too weak keeps the API off, with one `api.not_listening` line that gives the reason, and the agent tries again every 30 s. A new token made in silence would lock out every other client.
- **A person replaces it, on the machine:** with the UI's button or `python -m maple_agent.api.token_cli new`, which are the same function. There is no replacement by schedule.
- **A running agent takes the new token without a restart.** While there is traffic it looks into its store again, at most once in 3 s, on one thread, and nobody else waits for that. A request with the current token, and an event stream each time it wakes, makes it take whatever other usable token is stored; a request with another token only the very one it sent. If the store cannot be read or holds nothing usable, the token stays what it was, and the log says so. When a look has found a new token, the holder of the new one or of the old one may cause one more look at once, so that somebody who sends wrong tokens without a pause can neither keep the new one out nor the old one in. The price is one small read every 3 s while there is traffic, and none without; the one request or stream that makes a slow read waits for it.
- **No grace period.** The old token ends with the first look after the change: at most 3 s of use, whether or not anybody has shown the new one, which matters when it was replaced because it leaked. From then on it is a 401, and the event streams that were opened with it end within about a second, without another event (one whose client has stopped reading: within the 10 s a client has to take a block). A request that was already admitted finishes. The new token may get a 401 for the same 3 s, when somebody else has caused a look just before the change.
- **There is always a token,** on the loopback address too. That address is reached by other Windows accounts on the machine, by requests that a web page makes in a browser, and by whatever a port forward lets in.
- **Nothing about the token travels over the API,** in either direction: no route returns it or its fingerprint, and no command sets it. The logs page leaves the fingerprints out. One way is still to be closed before the API goes live: the agent's own JSON log file holds them, and must not be among the debug files the API serves (a row of `docs/port-backlog.md`, R6).
- **Its fingerprint,** the first 8 hex characters of its SHA-256, is the only form that is logged, and what the UI shows by default.
- **Plain HTTP is accepted for now:** the machines talk over a private network and NordVPN Meshnet. A secure transport is wanted later (`docs/port-backlog.md`). **When a machine outside the VM network must be reached, listen on the machine's Meshnet address, not on a LAN address:** that traffic then travels inside Meshnet's encrypted tunnel. A client that uses the Meshnet name needs it in `api.allowed_hosts`.

**What the UI does** (built in R6).
- **An agent on the same machine:** it reads the token from the store itself, as the same Windows user. After a 401 it reads the store once more and tries again. A second 401 can mean that the agent has looked into its store less than 3 s ago, that the agent cannot read its store and keeps the token it had, or that the two do not use the same store (another data folder, another Windows user). So the UI goes on reconnecting with a pause of at least 3 s, and when that has not helped after a few tries it says so and points to the agent's log.
- **A settings page "API access":** the fingerprint; **Copy token**, which clears the clipboard after a minute if it still holds the token; **New token**, behind a confirmation, which calls `new_token` and then reconnects. The token is masked by default. This page is the only place where a person sees, copies or replaces it.
- **An agent on another machine:** a token field for each agent, kept in the UI machine's own secret store, never in a settings file.

**What this does not protect.**
- A program that already runs as the agent's Windows user can read the store, and so the token.
- Whoever can read the network where it is not encrypted reads the token with the first request.

**Alternatives considered.**
- **A grace period for the old token:** a token is replaced because somebody should no longer have it.
- **Watching the file, or a "reload" command:** the first does not work for every store, the second would let a client make the agent change its token; the traffic itself says when to look.
- **No token on the loopback address:** the three reasons above.

## Amendment, 2026-12-25: `stop` and `pause` end a running step
Decided in the review of the agent's first part; the owner confirmed it on 2026-12-26. This settles what the amendment of 2026-12-23 left to the lanes, and changes "commands never preempt" and "oldest first" there.
- **During a step** (ADR-0003) the bot thread serves `stop`, and unless the step is CRITICAL also `pause` and `resume`, ahead of every other waiting command and among themselves oldest first. A `stop` ends any step, a `pause` one that is not CRITICAL. Everything else waits for the end of the step.
- **Between steps** nothing has changed: one command a turn, oldest first.
- **Why:** a movement step takes seconds and a solve up to 25 s. A person who presses stop does not wait that long.
