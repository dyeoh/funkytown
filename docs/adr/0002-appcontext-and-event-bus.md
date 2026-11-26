# ADR-0002: AppContext dependency injection and a typed event bus

- **Status:** accepted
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
