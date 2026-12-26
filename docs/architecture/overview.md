# Architecture overview

Refreshed 2026-12-14 (ADR-0007 to ADR-0011). The phase plan is in `docs/roadmap.md`.

```
   ┌──────────── game machine: a Hyper-V VM or a bare-metal PC (one per game client) ───────────┐
   │  maple-agent (one process, autonomous, runs with or without a UI)                          │
   │   capture callback ──▶ CaptureWorker ──▶ FrameBuffer ──▶ trackers (minimap, player)        │
   │   BotThread ── FSM, routine, controllers, priority lanes ──▶ InputBackend (the only sender)│
   │   solver library (local mode): rune, captcha, entry notice, figure, Violetta               │
   │   watchers: lie detector, room of truth, death, rune, max meso, lost game ──▶ intents      │
   │   control surface: commands in, snapshots and events out                                   │
   │        └── local API, token protected ◀──┬───────────── optional ───────────┐              │
   │   Recorder (frame folders) · AssetRegistry (WZ manifest) · model manifest   │              │
   │                                          │                                  │              │
   │  maple-ui (own process, PySide6, optional): the operator's window on this machine          │
   └─────────────────────────────────────────────────────────────────────────────┼──────────────┘
                                                                                 │ local network
                    ┌──────────────── host, optional ────────────────────────────┴──────────────┐
   operator ──web──▶│  maple-orchestrator: fleet page, typed commands, logs and recordings,     │
                    │  bundle rollout                                                           │
                    ├───────────────────────────────────────────────────────────────────────────┤
                    │  maple-solver (its own program, optional): the solver library behind      │
                    │  HTTP for agents in central mode; the orchestrator does not import it     │
                    └───────────────────────────────────────────────────────────────────────────┘
```

## Ways of running (ADR-0007)
| Mode | What runs | Status |
|---|---|---|
| Standalone | One agent, with `maple-ui` when someone is at the machine. It farms, rotates characters, recovers and solves on its own. | built first |
| Orchestrated, local network | The same agents plus one orchestrator on the host. If it is down, agents carry on. | after the agent (R8) |
| Orchestrated remotely, or mixed | Not built. A remote machine runs standalone. | future feature |

The agent never depends on the orchestrator or on the UI for capture, input, rotation, health, login recovery or stopping.

## Packages
| Package | Role | May import (maple) |
|---|---|---|
| `contracts` | Wire models, route table, OpenAPI | nothing |
| `core` | timing, bus, fsm, settings, secrets, logging | contracts |
| `vision` *(R1 to R3)* | capture, frame buffer, minimap and player tracker, matching, asset registry, recorder | contracts, core |
| `input` *(R2)* | key table, driver backend, KeyGuard, key state, device self-test | contracts, core |
| `solver` *(R4)* | model manifest, rune and lie detector solvers as a library; optional service wrapper | contracts, core, vision |
| `agent` *(R5 to R7)* | runtime, routines, controllers, watchdogs, control surface, local API | contracts, core, vision, input, solver |
| `ui` *(R6)* | the desktop window (PySide6), a client of the agent's local API | contracts, core |
| `orchestrator` *(R8)* | fleet page, commands, collection, bundle rollout | contracts, core |
| `assettools` *(done)* | WZ extraction, manifest, simulators (offline) | contracts, core |

The order is enforced by import-linter (`.importlinter`). Third-party imports are restricted per package there too.

## Threads in the agent (ADR-0003)
- **Capture callback** (the capture library's thread): crop, copy, reject unwritten images, hand over.
- **CaptureWorker**: convert, publish to the single-slot `FrameBuffer`, run the trackers, feed burst taps.
- **BotThread**: the only thread that sends input. Solvers and watchdogs give it intents in three lanes; a CRITICAL intent preempts gameplay. While the agent is watch-only (the default) there is no input backend that could send anything.
- **Watcher thread**: gives each watcher (Lie Detector, Room of Truth, death, rune, max meso, a lost game) its turn at the newest frame, and hands what they see to the bot thread as intents. It loads their pictures and models itself.
- **API threads**: one that listens, and at most 32 more, one for each open connection. They serve snapshots and events and hand over commands, and never touch bot state.

## The UI (ADR-0002, amended)
- `maple-ui` is a separate program. It sees the agent only through the local API: it sends commands and shows snapshots and events.
- The bot's interpreter therefore never draws anything, a UI crash cannot stop the bot, and a VM can run with no UI at all.
- The same window can connect to another agent on the local network, when that agent's API is set to listen there (`api.bind_host`, ADR-0007).
- Toolkit: PySide6 (Qt, LGPL). The legacy tkinter GUI is not ported; it is retired at the cutover.

## Solvers: local and central mode (ADR-0008)
- **Local** (default): models run inside the agent.
- **Central** (optional, per solver): the same library run as its own program on the host (`maple-solver`), with fallback to local. Only ask-and-answer solvers qualify (rune, captcha). The entry notice, figure tracker and Violetta follow live frames and always run locally.
- Solvers return answers or click targets. They never send input.

## Deployment (ADR-0011)
- A **bundle** is a self-contained folder: the code, its own Python environment with every dependency, and a build stamp (version and commit) that the agent reports. The UI and its Qt libraries are an optional part: a headless VM's bundle leaves them out.
- Bundles are copied to a machine with the offline VM tool today and rolled out by the orchestrator later. A game machine needs neither git nor internet.
- The first bundle is watch-only: `scripts/vm/Build-AgentBundle.ps1` makes it, and `docs/runbooks/agent-watch-only.md` says how it runs beside the legacy bot.
- One version for the whole workspace. `2.0.0` is the cutover.
- The agent keeps its settings, secrets, logs and debug files in a data folder outside the bundle: `%LOCALAPPDATA%\maple-agent` (ADR-0006).

## Legacy
The legacy bot (`src/`, `main.py`) runs the fleet until the cutover (R7). It adopts each finished leaf package (`vision`, `input`, `solver`) through a thin adapter as soon as the package passes parity and a live soak, and the legacy copy is deleted (ADR-0009). The rest of legacy is frozen to bug fixes.

**Parity references:**
- `legacy-baseline`: the newest legacy code, `main` @ `1d3b7a9b` (2026-12-15, #40 and the Aran command book): the code both VMs run. Moved whenever a legacy hotfix lands on `main`; the previous one is kept as `legacy-baseline-2026-07` (`c0d3ecdb`).
- `docs/port-backlog.md`: the legacy hotfixes each port must carry over, with their parity tests.
- `ref/matching-pre-2026`: the last commit before the 2026 template-matching changes.

## Standards
`README.md` holds the coding standards and naming conventions, `CONTRIBUTING.md` the merge gates. `docs/standards/logging.md` and `docs/standards/performance.md` hold the logging rules and the performance budgets. Each standard names what enforces it (ADR-0010).
