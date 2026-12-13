# ADR-0009: Legacy adopts leaf packages as they land; the rest of legacy is frozen

- **Status:** accepted
- **Date:** 2026-12-14

## Context
- **November's plan** ran nothing from `packages/` on the fleet until a final cutover.
- **What that cost:** in three weeks the legacy bot gained all the Lie Detector solvers, a local rune model and many fixes. Every one is owed a second time in the rewrite: `docs/port-backlog.md` reached 24 rows.
- **Size:** legacy is about 35,600 lines; the rewrite about 4,000.

## Decision
- **Leaf packages go live when they are ready.** `vision`, `input` and `solver` replace their legacy copies as soon as they pass parity and a live soak on one VM. The legacy bot uses them through a thin adapter, and the legacy copy is deleted in the same pull request.
- **The shell waits for the cutover.** The bot loop, routines, login, game controllers and GUI are not adapted; they are replaced together (roadmap R6, R7). Wrapping code that mutates globals costs more than replacing it.
- **Legacy shell freeze.** From this ADR on, the legacy shell takes bug fixes only. Every fix commits the failing frame or state as a fixture and adds a row to `docs/port-backlog.md`. This is a process rule held in review: no tool checks it.
- **Phase order** follows from this: the packages legacy can adopt come first, in dependency order (roadmap R1 to R4), then the control surface, then the agent.
- **Strict typing and lint** apply to everything in `packages/`; legacy keeps its basic configuration, and an adapter lives on the legacy side.

## Consequences
- The fleet tests each port in production soon after it is written, one package at a time.
- The backlog stops growing for capture, input and the solvers, which is where most fixes land.
- The VMs need the new packages' dependencies: deploys move to bundles (ADR-0011).
- For a while the legacy bot depends on `packages/`; the adapter is the only place that knows both worlds.

## Alternatives considered
- **One cutover at the end:** the backlog keeps growing and nothing new is proven in game until the end.
- **Adapting the whole legacy bot package by package:** the shell's globals make each adapter a rewrite in itself.
- **A full legacy freeze:** not realistic while the game keeps changing and the fleet runs legacy.
