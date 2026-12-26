# maple-agent

The bot process, which will replace the legacy bot (ADR-0009, `docs/plans/agent.md`).

**What it does today:** it starts, captures the game window, follows the minimap and the player, sees runes, Lie Detectors, a dead character and a few other things ([Watchers](#watchers)), publishes status snapshots and events, and serves the local API. **It only watches: it can send no input.** It does nothing about what it sees, and does not move, solve, log in or farm.

## Run it
```bash
maple-agent                                  # or: python -m maple_agent
maple-agent --data-dir D:\agent-test         # another data folder
maple-agent --settings other.toml            # another settings file
maple-agent --legacy-settings C:\funkytown   # reads that legacy bot's settings, and writes nothing there
maple-agent --replay D:\round               # plays a recording, over and over, in place of the game
```
It runs until Ctrl+C, Ctrl+Break, SIGTERM or the `stop` command, and then ends everything within 15 s; another signal meanwhile changes nothing. **Closing its console window is no clean stop:** Windows ends the process at once, or after 5 s at most. Stop it in one of the other ways.

| Exit code | Meaning |
|---|---|
| 0 | It was stopped, and nothing was left behind |
| 1 | It could not start: wrong settings, a file or folder it cannot use, an incomplete installation, no input driver when it is needed |
| 2 | The command line is wrong |
| 3 | It ended badly: the bot thread died, or the stop left something behind (`agent.stopped_badly` in the log says what) |

A missing game window, a taken port or an unreadable token is no failure: it goes on, says so in its status or its log, and tries again.

`--replay` is refused unless the agent is watch-only, and the desktop is not looked at then.

It can run beside a legacy bot on the same machine: it has its own port, its own data folder and its own capture of the window, and touches no file of the legacy bot.

**Data folder:** `%LOCALAPPDATA%\maple-agent`, or what `MAPLE_DATA_DIR` or `--data-dir` names (the last wins). It should be private to the Windows user (ADR-0006).

| In it | What |
|---|---|
| `settings.toml` | The settings. Without the file the defaults hold |
| `secrets/` | The secret store, with the API's token |
| `logs/agent.log` | The JSON log, five older files of 10 MB kept. A start adds to it. Not served by the API: it names the token's fingerprint |
| `debug/<folder>/<file>` | What `/v1/debug/files` serves |

**Settings.** A variable `MAPLE_AGENT_<PART>__<NAME>`, such as `MAPLE_AGENT_API__PORT`, overrides the file, with one exception: `MAPLE_AGENT_WATCH_ONLY` can turn watch-only on but not off, and the agent does not start when it tries. An unknown name is an error.

| Setting | Default | Meaning |
|---|---|---|
| `watch_only` | `true` | No input can be sent. Only the settings file turns it off, at the next start |
| `image_threads` | none | How many threads OpenCV may use; without it OpenCV takes every core. Its own variable `OPENCV_FOR_THREADS_NUM` has no effect in its Windows builds |
| `capture.window_title` | `MapleStory` | The title of the game's window |
| `logging.level` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `watchers.<name>` | `true` | Whether that watcher looks: `death`, `max_meso`, `entry_notice`, `text_panel`, `minigames`, `room_of_truth`, `rune`, `lost_game` |
| `api.*` | | See [Local API](#local-api) |

## Modules
| Module | Use it for |
|---|---|
| `program` | `main`: the command line, the log, the wait for a stop, the exit code |
| `bootstrap` | `build_context` makes the `AppContext` and starts nothing; `Agent` starts and stops it; `Outside` is where it meets the machine, for tests to replace |
| `folders`, `settings`, `legacy_settings` | The data folder, the agent's settings, and a legacy bot's, read only |
| `bundle` | The self-contained folder an agent is delivered in: its manifest, its stamp, the assets it needs ([Bundle](#bundle-and-watch-only-check)) |
| `watch_check` | The agent beside a farming legacy bot, guarded and compared with it |
| `sources` | What the API reads of the running agent: pictures and metrics |
| `runtime.bot` | `BotLoop`: the bot thread, one `turn` at a time |
| `runtime.lanes`, `runtime.steps` | `Intent` and `IntentLanes`: what other threads want of the bot thread, in three lanes; `StepContext`: what the step that answers one works with |
| `runtime.states`, `runtime.commands`, `runtime.stop` | The table of states and `StateKeeper`, which moves it; the `bot` commands; the request to stop |
| `runtime.world`, `runtime.status`, `runtime.telling`, `runtime.turns` | What the bot thread sees, one frozen `Seen` a look; the status made of it; its events and snapshots; the loop's times |
| `runtime.inputs` | `WatchOnlyBackend`, and `BotThreadBackend`, which only the bot thread can press through |
| `watch.watchers`, `watch.eye` | `Watchers`: the watcher thread, one `run_pass` at a time; `Eye`: one watcher, when it is due and what its looks cost |
| `watch.plans`, `watch.looks` | Which watchers there are, with their pace and lane; one look of each |
| `watch.views`, `watch.kit`, `watch.sights` | What they look at; the pictures and models they are made of; what they say, and when two looks saw the same thing |
| `watch.answers` | `SightingAnswers`: the bot thread's answer to a sighting, an event and a log line |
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

## Runtime
**One turn of the bot loop,** with a wait of 10 ms after it: answer what is CRITICAL, if something is; else look at the world, move the state on, run one command or, when none waits, answer one intent. Then a snapshot, when anything in it has changed or none was published for a second. After four CRITICAL intents in a row one command has its turn.

**Rules**
- **Only the bot thread owns state and presses keys.** The capture worker gets what it needs of the state as one frozen value (`TrackerFeed`).
- **Another thread hands in an `Intent`** with `IntentLanes.submit`, which never waits for the bot thread. A lane keeps one waiting intent for each name, the newest, so a watcher may hand in the same one on every frame. It is False when the lane is full of 32 other names.
- **A CRITICAL intent** ends a running GAMEPLAY or RECOVERY step, and flushes GAMEPLAY. The bot thread then lets go of the keys and answers it. It does not end a CRITICAL step: it waits for its end. An intent whose name nobody answers is logged as `bot.intent_ignored`, once a minute.
- **What was planned before** a pause, an error or the loss of the window is not done after it: RECOVERY and GAMEPLAY are flushed.
- **An error nobody expected** makes the state `error`. The loop goes on, answers CRITICAL intents and takes commands, and nothing else, until somebody sends `resume`. When the bot thread itself dies the agent stops.

**Writing a step** (an `Act`, which gets the intent and a `StepContext`). While it runs the bot loop does not turn, so:
- **wait with `step.sleep(seconds)`,** and in a loop that computes call `step.tick()` at least every 0.1 s (`TICK_EVERY_S`). Both keep the snapshots coming, let `stop` through, and `pause` when the step is not CRITICAL. A tick costs microseconds;
- **pass `step.abort` to every other wait,** and make that wait no longer than 0.1 s between two ticks;
- **let an `AbortedError` through** and leave within a moment. The loop lets go of every key;
- a *command* gets no `tick`. An action that takes long hands its work in as an intent and returns.

| State | Entered when | Left when |
|---|---|---|
| `client_closed` | at the start; the window has been gone for a second | a window is there |
| `client_launched` | a window is there | the player's marker is on a minimap; the window is gone |
| `idle` | the player's marker is on a minimap | the window is gone |
| `paused` | `pause`, from the three above | `resume` only, also when the game closes |
| `error` | an unexpected error in a turn | `resume` |

`resume` leads straight to the one of the first three that the world shows. An error that came during a pause gives way to the pause, and a second `resume` ends that. The other states of the contract have no way in yet. A stop is no state: the event streams end.

| Command | Answer |
|---|---|
| `stop` | The process ends |
| `pause` | The state above. In `error` it fails: `resume` first |
| `resume` | See above. It succeeds and says so when there was nothing to resume |
| `start`, `reload`, `restart` | Refused with the reason: there is nothing to start or reload, and it cannot start itself again |
| every other kind | `unsupported_kind` or `unknown_action` |

**The status:** `player` is the centre of the marker on the minimap, in client-area pixels like every point of the contract. `window` is the client area in the same pixels, so it starts at 0, 0; it is empty while the window is minimised. `player` is empty once the marker, or any frame at all, has been missing for 2 s. `capture.ready` means that frames arrive and the minimap is calibrated. The figures are those of the capture's last full minute. `watchers_idle_s` is how long ago any watcher last looked. It is about their thread: `lost_game` looks without a frame too, so it stays small while the capture gives none, which `capture.ready` says. `watchers_off` names the watchers that should look and cannot, `models_missing` the models they do without. Not filled yet: `preset`, `routine`, `routine_step`, `routine_length`, `map_name`, `daily_limit_reached`, `server_online`, and in `input` the devices and the self-test.

## Watchers
A watcher looks at the newest frame and says what it sees. **It never acts,** and in this version neither does the bot thread: it publishes an event and logs `watch.seen`. The state does not change either: `lie_detector` and the like mean that the agent is doing something about it.

| Watcher | Sees (`what`) | Looks every | Sure after | Lane | Event |
|---|---|---|---|---|---|
| `death` | the revive dialog (`death`) | 0.1 s | one look | CRITICAL | `Alert`, warning |
| `max_meso` | the red "cannot earn more Meso" message (`max_meso`) | 0.1 s | 3 strong hits in 10 s | RECOVERY | `Alert`, info |
| `entry_notice` | the moving "Click N times" notice (`clicker`); not the game MENU, which looks like it | 0.25 s | one sure look, two, or a second of drifting | CRITICAL | `LieDetectorDetected` |
| `text_panel` | the text captcha (`captcha`) | 0.3 s | two looks | CRITICAL | `LieDetectorDetected` |
| `minigames` | the figure and Violetta windows, by their titles (`figure`, `violetta`) | 0.75 s | one sure look, or two | CRITICAL | `LieDetectorDetected` |
| `room_of_truth` | the jail (`room_of_truth`) | 0.5 s | three looks | CRITICAL | `Alert`, critical |
| `rune` | a rune on the minimap (`rune`) | 0.25 s | one look | RECOVERY | `RuneDetected` |
| `lost_game` | the client's own error box (`client_error`); while no player is on a minimap also the disconnect dialog and the login screen (`disconnected`, `login_screen`) | 2 s | one look; two for the last two | CRITICAL | `Alert`, warning |

A closed game window is no sighting: it is the state `client_closed`. Both minigames share one count of looks in a row, and the first running `MapleStory.exe` is taken for the client: both as legacy. What the legacy notifier does beyond this, and which part takes it, is listed in `docs/port-backlog.md`.

**Rules**
- **One thread for all of them** (ADR-0003). It takes the newest frame, gives the watchers that are due their turn, and queues nothing: frames that come during a slow pass are not looked at. A pass has at most one dear look (`Plan.dear`); the others follow at once in passes of their own.
- **What is seen is decided in the libraries,** `maple_solver` for the Lie Detector's family and `maple_vision` for the rest, where parity tests hold it to the legacy code. `watch.looks` only asks.
- **One appearance is one sighting,** with a number: one event and one `watch.seen` line, and `watch.sighting_ended` when it has been missing for a while (5 s for death, 15 to 30 s for a Lie Detector, a minute for a rune, two for max meso). It also ends when there was nothing to look at for so long. A new game, or 5 s without a frame, makes the detectors begin afresh.
- **Nothing seen goes untold.** A watcher keeps its sightings until the bot thread has answered them, ended ones too, and hands them all in with each pass. A late answer shows in `answered_ms`; `seen_at` and the event's `ts` stay the time of the look. More than 16 waiting: the oldest go, with `watch.sightings_dropped`.
- **Pictures and models are loaded on the watcher thread** before its first pass, through the asset registry and the model manifest. A watcher whose picture is missing or is not the pinned one is off: one `watch.watcher_off` line says why, `watchers_off` in the status names it, and the others look. The entry notice's text model is only recorded, so its watcher looks without it: `watch.model_missing`, and `models_missing` in the status.
- **A look that fails** is logged once a minute and counts neither as seen nor as missed. After three in a row the watcher is off (`watch.watcher_off`, `watchers_off`) and tries every 5 s, until a look succeeds (`watch.watcher_back`).
- **When the watcher thread dies** every watcher is off, and the bot thread publishes one critical `Alert`, `watchers_failed`. The agent goes on; from part 7, in which it acts, it is to end itself then.
- **Only `SightingAnswers` can answer a watcher's intent:** `build_context` refuses another act of that name.
- **What they cost** is in `/v1/metrics`: `maple_watch_pass_*` for a pass, and for each watcher `maple_watcher_on`, `_idle_s`, `_looks_per_s` and `_look_p50_ms`, `_p95_ms`, `_longest_ms`, and the same three of `_gap`, the time from one look to the next. `benchmarks/measure_watchers.py`, run by hand, measures what they cost the capture and the bot loop.

**Beside a legacy bot,** these lines belong together. The times agree to a second or so but for the last two rows; `score` is the same number, on another frame.

| `watch.seen`, `what` | The legacy log |
|---|---|
| `captcha` | `[LieDetector] Captcha detected (score=...)`; after an entry notice instead `[Starburst] the captcha opened` |
| `clicker` | `[Starburst] Lie Detector notice (score=..., tilt=..., text=...)` |
| `figure`, `violetta` | `[LieDetector] <family> minigame window (score=...)` |
| `room_of_truth` | `[RoomOfTruth] Jailed` |
| `death` | `[Revive] Death detected` |
| `max_meso` | `[MaxMeso] Confirmed message (3 strong hits, last=...)` |
| `client_error` | `[ServerMonitor] Client error dialog: "..."`, up to a minute later: it looks once a minute |
| `disconnected`, `login_screen` | `[Notifier] Login screen detected` |
| `rune` | none when it is seen. `[Rune] Target position` when the bot is near it, which can be minutes later |

The legacy bot looks only while it farms, visits Ardentmill or is in the Cash Shop, and not while it solves or alerts. So the agent may see more, and that is no fault.

## Bundle and watch-only check
**The bundle** (ADR-0011) is made by `scripts/vm/Build-AgentBundle.ps1`: a Python of its own, the locked packages, this workspace's packages, the assets a watch-only agent reads, `bundle_manifest.json` and `build_stamp.json`. `needed_assets` finds the assets by loading the watchers, so a new watcher's picture is in the next bundle by itself. The manifest finds a bad or partial copy and a file that was changed or added by accident. It is no protection from somebody who can write to the folder: they can write a new manifest too. An agent from it cannot send input: the driver's package is left out.

**The check** (`python -m maple_agent.watch_check`, or the bundle's `run-watch-check.cmd`) is M1 of `docs/plans/agent.md`, where its criteria are. How to run it on a VM and read it: `docs/runbooks/agent-watch-only.md`.

| In order | What |
|---|---|
| 1 | One check at a time (a lock in the data folder), then the bundle against its manifest. A missing, changed or added file, or a link: nothing starts. The interpreter and our own code are looked at again right before the agent starts |
| 2 | The legacy bot's status page, until two minutes of farming have ended with 20 images a second or more each and with different figures. The lower one is the baseline |
| 3 | The agent as a child: below normal priority, one thread for OpenCV and the maths libraries, `MAPLE_AGENT_WATCH_ONLY=true`, `127.0.0.1` only, and of this window's variables only those it needs (`watch_check.start.PASSED_ON`). It goes on only when the agent that answers is of this bundle, names the backend that cannot send, has the priority and the threads it was given, and its events are listened to |
| 4 | For an hour, every 5 s: first the legacy bot and the machine's memory, then the agent |
| 5 | The agent's end, the same whatever led to it: its `stop` command, then by force after 20 s, or after 5 s when the check was cut short. A second Ctrl+C changes nothing |
| 6 | The comparison, `watch_summary.json`, `watch_run.log`, `watch_agent.log` |

**The guard** (`watch_check.guard.Floors`) ends the agent at once when legacy's capture was under 80% of the baseline for two finished minutes in a row or under 60% for one, when its status has shown the same figures for 3 minutes, when its page has been silent for 60 s, when less than 1000 MB of memory is free for 15 s or less than 500 MB at all, when the agent's API has been silent for 45 s, or when a watcher has been off for 30 s after the first 90. It needs nothing of the agent for that.

**What the guard cannot do:** be quick. The legacy bot reports its rate as the mean of a finished minute, without a word about which minute, so a slowdown shows one to three minutes late. In between, the agent's lower priority protects the legacy bot's processor time. What a second capture session costs on the graphics side nothing protects: that is what the first runs on a VM measure.

**Rules**
- **Only GET requests to the legacy bot.** Its `/logs` reads the whole session log, some 20 MB after a day, in the bot's own process: it is asked before the agent starts, every 10 minutes on a thread of its own, and when the agent is gone.
- **The agent cannot outlive the check.** The check puts itself into a Windows job object first and starts the agent inside it. Windows ends the agent when the check's process is gone, however that went.
- **What is served is an allow-list** (`watch_check.served`): the legacy page asks nobody for a password. Named fields of named events, the check's own words, and no text of an error, no path and no name. The full logs are in the data folder's `logs`: `watch_check.log`, `agent.log`, `console.log`.
- **A rune of the legacy log belongs to one the agent saw** when it was written while the agent still saw that rune, or up to 65 s after. A second rune that the agent missed is so told.
- **`watch_summary.json` is written every minute** with the outcome `RUNNING`. One that stays so and grows old is from a window that was closed.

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
- `run_next(abort)` at its loop boundary: it announces the commands that expired, then runs one command. A step that takes long calls it with `only`, the `bot` commands that may end the step.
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
  python -m maple_agent.api.token_cli new          # makes, stores and prints a new token
  python -m maple_agent.api.token_cli fingerprint  # its short name, as in the log
  python -m maple_agent.api.token_cli show         # prints the token
  ```
  It looks in the agent's default data folder; `--data-dir` names another. `--ref` names the secret when the setting `api.token` is not the default. The command logs nothing, prints only what is a usable token, and repeats nothing of a command line it refuses. `new` also replaces a token that cannot be read or used.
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
| `maple_agent.bootstrap` | `Agent`, `AgentStartedError`, `AgentStoppedError`, `AppContext`, `Given`, `Outside`, `Vision`, `build_context`, `build_vision`, `build_watchers`, `limit_image_threads`, `open_game_capture`, `prepare_process` |
| `maple_agent.bundle.contents` | `NotingKit`, `copy_assets`, `needed_assets` |
| `maple_agent.bundle.manifest` | `BundleError`, `BundleFile`, `BundleManifest`, `files_in`, `problems`, `read_sealed`, `seal`, `sha256_of` |
| `maple_agent.bundle` | `BundleError`, `copy_assets`, `needed_assets`, `problems`, `read_sealed`, `seal` |
| `maple_agent.control.events` | `EventHub`, `EventListener`, `TooManyListenersError` |
| `maple_agent.control.ledger` | `CommandLedger`, `Entry`, `LedgerLimits`, `Outcome`, `Stage`, `rejected`, `shorten` |
| `maple_agent.control.plain` | `is_plain`, `model_problem`, `strict_json` |
| `maple_agent.control.registry` | `Action`, `CommandContext`, `CommandFailedError`, `CommandHandler`, `CommandRefusedError`, `CommandRegistry`, `Done`, `Prepared`, `RegistrationError` |
| `maple_agent.control.snapshots` | `Published`, `SnapshotSlot`, `changed_fields` |
| `maple_agent.control.surface` | `ControlClient`, `ControlOptions`, `ControlSurface`, `WrongThreadError`, `utc_now` |
| `maple_agent.control` | `Action`, `CommandContext`, `CommandFailedError`, `CommandHandler`, `CommandLedger`, `CommandRefusedError`, `CommandRegistry`, `ControlClient`, `ControlOptions`, `ControlSurface`, `Done`, `EventHub`, `EventListener`, `LedgerLimits`, `RegistrationError`, `SnapshotSlot`, `TooManyListenersError`, `WrongThreadError` |
| `maple_agent.folders` | `DataFolder`, `data_folder`, `installation` |
| `maple_agent.legacy_settings` | `LegacyLieDetector`, `LegacyNotifications`, `LegacyPart`, `LegacyPreset`, `LegacySettings`, `read_legacy_settings` |
| `maple_agent.movement.calibrate` | `CalibrationError`, `WalkMeasurement`, `measure_walk` |
| `maple_agent.movement.sim` | `SimPlayer`, `SimProfile` |
| `maple_agent.movement.types` | `KeyActuator`, `PositionSample`, `PositionSource`, `WalkModel`, `direction_key` |
| `maple_agent.movement.walker` | `HorizontalWalker`, `WalkOutcome`, `WalkResult`, `WalkTuning`, `clamp_target` |
| `maple_agent.movement` | `HorizontalWalker`, `KeyActuator`, `PositionSample`, `PositionSource`, `WalkModel`, `WalkOutcome`, `WalkResult`, `WalkTuning`, `clamp_target`, `direction_key` |
| `maple_agent.program` | `StopSignals`, `main` |
| `maple_agent.runtime.bot` | `BotLoop`, `BotParts`, `LoopSettings` |
| `maple_agent.runtime.commands` | `BotCommands` |
| `maple_agent.runtime.inputs` | `AgentInput`, `BotThreadBackend`, `InputRefusedError`, `Refusals`, `WatchOnlyBackend`, `open_agent_input`, `open_interception` |
| `maple_agent.runtime.lanes` | `Intent`, `IntentLanes`, `Lane` |
| `maple_agent.runtime.states` | `StateKeeper`, `TrackerFeed`, `Trigger`, `game_phase`, `new_state_machine`, `transitions` |
| `maple_agent.runtime.status` | `StatusReport`, `WatchersReport`, `capture_info` |
| `maple_agent.runtime.steps` | `StepContext` |
| `maple_agent.runtime.stop` | `StopRequest` |
| `maple_agent.runtime.telling` | `Telling` |
| `maple_agent.runtime.turns` | `TurnFigures`, `TurnTimes` |
| `maple_agent.runtime.world` | `Seen`, `WorldModel`, `WorldSettings`, `is_calibrated` |
| `maple_agent.runtime` | `Act`, `AgentInput`, `BotLoop`, `BotParts`, `InputRefusedError`, `Intent`, `IntentLanes`, `Lane`, `LoopSettings`, `Seen`, `StateKeeper`, `StepContext`, `StopRequest`, `TICK_EVERY_S`, `Telling`, `TrackerFeed`, `Trigger`, `WorldModel`, `new_state_machine`, `open_agent_input` |
| `maple_agent.settings` | `AgentSettings`, `CaptureSection`, `LoggingSection`, `Section`, `WatchersSection`, `load_agent_settings` |
| `maple_agent.sources` | `NewestPictures`, `SessionFrame`, `agent_metrics`, `watcher_metrics` |
| `maple_agent.watch.answers` | `AlertText`, `SightingAnswers`, `event_of` |
| `maple_agent.watch.eye` | `Eye`, `EyeFacts` |
| `maple_agent.watch.kit` | `Kit`, `open_desktop` |
| `maple_agent.watch.looks` | `DeathLook`, `EntryNoticeLook`, `Look`, `LostGameLook`, `MaxMesoLook`, `MinigamesLook`, `RoomOfTruthLook`, `RuneLook`, `TextPanelLook` |
| `maple_agent.watch.plans` | `Plan`, `watcher_plans` |
| `maple_agent.watch.sights` | `Ended`, `Moment`, `Presence`, `Sight`, `Sighting`, `Sightings`, `What`, `client_box` |
| `maple_agent.watch.views` | `View`, `Views` |
| `maple_agent.watch.watchers` | `Watchers`, `WatchersError` |
| `maple_agent.watch_check.agent_page` | `AgentPage`, `EventParser`, `EventReader`, `Metrics`, `parse_metrics`, `sighting_of` |
| `maple_agent.watch_check.child` | `BasicLimits`, `Child`, `ChildError`, `ExtendedLimits`, `Job`, `ProcessIds`, `Use`, `step_back`, `windows_calls` |
| `maple_agent.watch_check.compare` | `Comparison`, `Pair`, `Rule`, `compare`, `rules`, `time_text`, `wanted` |
| `maple_agent.watch_check.criteria` | `Criterion`, `Evidence`, `Result`, `judge`, `verdict` |
| `maple_agent.watch_check.errors` | `CheckAbortedError` |
| `maple_agent.watch_check.guard` | `Floors`, `Guard`, `Lasting`, `Windows`, `said_state` |
| `maple_agent.watch_check.http_page` | `Address`, `PageError`, `Request`, `fetch` |
| `maple_agent.watch_check.interrupts` | `Interrupts` |
| `maple_agent.watch_check.legacy` | `FromPage`, `LegacyCapture`, `LegacyLine`, `LegacyLogs`, `LegacyPage`, `LegacyRestart`, `LegacyStatus`, `LogBook`, `LogReader`, `capture_rates`, `dated` |
| `maple_agent.watch_check.options` | `Options`, `Patience`, `Surroundings` |
| `maple_agent.watch_check.ports` | `free_port`, `somebody_listens` |
| `maple_agent.watch_check.quiet` | `QuietMinutes` |
| `maple_agent.watch_check.record` | `Record`, `Series`, `position_agreement`, `programs_json`, `rates_json` |
| `maple_agent.watch_check.runner` | `Ending`, `WatchCheck` |
| `maple_agent.watch_check.served` | `clean_line`, `plain`, `plain_word`, `served_log`, `served_record` |
| `maple_agent.watch_check.sightings` | `AgentLog`, `AgentSighting`, `together`, `whole_ms` |
| `maple_agent.watch_check.start` | `ChildPlan`, `check_again`, `checked_bundle`, `plan_child`, `start_child` |
| `maple_agent.watch_check.story` | `Story` |
| `maple_agent.watch_check.summary` | `Findings`, `summarize` |
| `maple_agent.watch_check.watch` | `Due`, `LegacySide`, `Watch` |
| `maple_agent.watch_check` | `Comparison`, `Floors`, `Guard`, `Options`, `WatchCheck`, `compare` |
| `maple_agent.watch` | `Kit`, `Plan`, `Sight`, `Sighting`, `SightingAnswers`, `Sightings`, `View`, `Views`, `Watchers`, `What`, `watcher_plans` |
<!-- public-api:end -->

## Dependencies
- **Depends on:** `maple-contracts`, `maple-core`, `maple-vision`, `maple-input`, `maple-solver`, `pydantic`.
- **Imports from maple:** `maple_contracts`, `maple_core`, `maple_vision`, `maple_input`, `maple_solver` (import-linter). No web framework.

## Tests
`uv run pytest packages/agent`: walker convergence against the sim on fast,
slow and laggy-VM profiles, plus edges, walls, stale feeds, aborts and deadlines.
The control surface has unit tests on a fake clock and tests with real threads against a fake bot loop.
The local API is tested over real connections on a free port of the loopback address.
The bot loop is tested a turn at a time on a fake clock, and a whole agent on a made recording (`tests/agent_rig.py`).
The watchers are tested a look at a time on made and recorded frames (`tests/watch_scenes.py`), and in a whole agent on a recording in which a rune and a Lie Detector appear.
The watch-only check is tested on made logs, and whole against a stand-in for the legacy status page (`tests/legacy_standin.py`).
No test opens a real capture or the input driver.

The built bundle is tried by hand, after `scripts/vm/Build-AgentBundle.ps1`: `uv run python -m pytest packages/agent/tests/test_agent_bundle_trial.py -m bundle -s`. It takes four minutes, needs 2 GB of free memory and uses no fixed port.

Budgets: `uv run pytest packages/agent -m bench`.
