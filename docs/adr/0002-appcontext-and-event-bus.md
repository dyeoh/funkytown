# ADR-0002: AppContext dependency injection, a typed event bus, and the UI as a client

- **Status:** accepted, amended 2026-12-14 and 2026-12-25 (see the end)
- **Date:** 2026-11-27

## Context
- **Global state:** legacy modules share state through the global `src/common/config.py` (571 references): capture frame, player position, the GUI, routine, credentials and state manager.
- **Unsafe access:** threads read and write it without locks. The bot thread calls tkinter from outside the Tk thread.
- **Singletons at import:** controllers are module singletons that load templates at import time.
- **Consequences:** testing in isolation is impossible, hot reload needs a restart, and every change risks a race.

## Decision
- **AppContext:**
  - Each process builds one frozen `AppContext` in `bootstrap.build_context()`.
  - It holds settings, bus, fsm, frames, input, assets, solver, recorder, clock and log.
  - Components receive only the parts they need through their constructors.
  - There are no module-level singletons, and nothing is loaded at import.
- **WorldModel:**
  - Runtime data (player position, map, minimap) lives in a `WorldModel` owned by the BotThread.
  - Other threads see it through published events or immutable snapshots.
- **Event bus** (`maple_core.bus.EventBus`):
  - It carries the event classes from `maple_contracts.api.v1.events`, the same ones streamed on `/v1/events`.
  - Sync handlers are isolated from each other.
  - Queue subscribers are bounded and drop the oldest event, so a slow consumer can never block the bot.
- **Writes go through commands.** Every runtime settings change becomes a `ControlCommand` on the BotThread queue; settings are never changed in place.
- **Migrating the 571 references, in two steps:**
  1. A read-only `LegacyConfigShim` backed by the typed settings, plus a libcst codemod of the reads, verified as zero drift by parity tests.
  2. Module-by-module refactoring to constructor injection.

## Consequences
- Components can be unit-tested with fakes, and races on shared state go away.
- More wiring code in `bootstrap`; the bus adds one indirection to trace.

## Alternatives considered
- **A DI framework:** unnecessary for a handful of composition roots.
- **Keeping `config` with locks:** fixes races but not testability or coupling.

## Amendment, 2026-12-14: the UI is a client in its own process
- **Context:** the legacy GUI is 6,073 lines of tkinter. It reads bot globals directly, draws the minimap from a worker thread into tkinter widgets (tkinter is not thread-safe), carries about 900 lines of its own window, DPI, tray and theme code, and has no tests.
- **Decision:**
  - The UI is a separate program, `maple-ui` (package `ui`). It reaches the agent only through the local API (ADR-0007): commands in, snapshots and events out.
  - The agent runs with or without it. The bot's interpreter never draws, and a UI crash cannot stop the bot.
  - Toolkit: Qt 6 Widgets styled with QSS, through the PySide6 binding. Qt delivers signals across threads safely, draws only the visible rows of long lists and tables, and has high-DPI handling, frameless windows, the system tray and theming built in. PySide6 is LGPL. PyQt6 has a nearly identical API but is GPL or commercial, which matters only if the program is ever distributed; switching between the two is a change of imports.
  - The tkinter GUI is not ported. It stays with the legacy bot and is retired at the cutover.
- **Later options stay open:** because the UI needs only the API, it can be rewritten in another toolkit or language without touching the agent. A GPUI (Rust) window is under consideration for after the Qt one (`docs/roadmap.md`, future features).
- **Consequences:** the local API must be complete before the UI works (roadmap R5 before R6). The UI can be tested headless in CI. The bundle grows by Qt's size, and the UI process uses more memory than tkinter did, only while a window is open.
- **Alternatives considered:** refactoring tkinter onto the control surface (keeps the hand-built plumbing and the missing tests); a web page served by the agent (needs a browser open inside a memory-tight VM); the UI in the agent's process (shares the interpreter with the bot thread).

## Amendment, 2026-12-25: what the first `AppContext` holds
- **Built and started apart.** `maple_agent.bootstrap.build_context` makes every part and starts nothing. `Agent` owns the context and alone starts and stops its threads: capture, bot thread, API at the start; bot thread, input, control surface, API, capture at the end. A start that fails, or that a stop overtakes, leaves nothing running, and a step of the stop that fails does not keep the next ones from running.
- **It holds what exists:** the settings, those of a legacy bot when it was pointed at one, the data folder, the version, the clock, the bus, the state machine, the frame buffer and the running session's newest frame, the capture, the minimap tracker, the world model and the status made of it, the input, the lanes, the control surface, the bot loop, the API, the secret resolver, the log ring buffer and the request to stop. Assets, solver and recorder join it with the parts that need them. The watchers are part of it since the agent's second part: started after the bot thread, stopped after the control surface.
- **There is no `LegacyConfigShim`** and no migration of the 571 references: the shell is replaced (ADR-0009). What the agent needs of a legacy bot's settings it reads with `maple_agent.legacy_settings`, which never writes.
