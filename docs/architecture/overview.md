# Architecture overview

```
                    ┌────────────────────────── host (GPU) ───────────────────────────┐
                    │  maple-orchestrator (FastAPI :8180, plugins, SQLite)            │
  operator ──web──▶ │    fleet dashboard, health/backoff, rotation, deploy, VM jobs   │
                    │  maple-solver (FastAPI, rune + lie detector models, CPU/CUDA)  │
                    └───────────┬───────────────────────────────▲─────────────────────┘
                     v1 API +   │ bearer token                  │ solver v1 (frames)
                     events WS  ▼                               │
   ┌──────────── Hyper-V VM or bare-metal PC (one per game client) ──────────────────┐
   │  maple-agent (one process)                                                      │
   │   asyncio loop ── control API + HTMX web UI + /v1/events + watchdog scheduler   │
   │   CaptureThread ── WGC|DXGI|GDI (probed) ──▶ FrameBuffer                       │
   │   BotThread ── FSM, routine, controllers, priority lanes ──▶ InputBackend       │
   │                                        (Interception auto-detect | SendInput)   │
   │   Recorder (.mrec) · AssetRegistry (WZ manifest) · local solver child (1 PC)    │
   └─────────────────────────────────────────────────────────────────────────────────┘
```

| Package | Role | May import (maple) |
|---|---|---|
| `contracts` | Wire models, route table, OpenAPI | nothing |
| `core` | timing, bus, fsm, settings, secrets, logging | contracts |
| `vision` *(P2)* | capture + prober, matching, assets, recorder, trackers | contracts, core |
| `input` *(P2)* | input backends, device auto-detect, KeyGuard, cursor | contracts, core |
| `agent` *(P5)* | runtime, routines, controllers, watchdogs, API, web UI | contracts, core, vision, input |
| `solver` *(P3)* | model registry, rune + lie detector solvers, service | contracts, core, vision |
| `orchestrator` *(P4)* | fleet, VMs, deploys, rotation | contracts, core |
| `assettools` *(P1)* | WZ extraction, manifest, simulators | contracts, core |

## Deployment modes
- **Fleet:**
  - Hyper-V Gen2 VMs with GPU-PV, one agent each.
  - The orchestrator and solver run on the host.
  - Agents bind their API to the NAT IP with a token.
- **Bare metal:**
  - A single PC running `maple-agent` alone, with a supervised local solver child process.
  - Or `maple-orchestrator --profile single-node` to get the dashboard too.

## Phases
P0 foundation → P1 assets → P2 vision + input → P3 solver → P4 orchestrator
→ P5 agent core → P6 watchdogs/login/game → P7 API + web UI cutover
→ P8 lie detector live → P9 fleet cutover.

Each phase is one or more `port/*` branches with exit gates. The full plan and ADRs are in `docs/adr/`.

## Legacy
Until P9 the fleet runs the legacy bot from `src/` and `main.py` on `main`.

**Parity references:**
- `legacy-baseline`: the newest legacy code, `main` @ `0c0211ab` (2026-11-29, #22 #26 #27): the code both VMs run, consolidated from the fleet deploy branch. Moved whenever a legacy hotfix lands on `main`; the previous one is kept as `legacy-baseline-2026-07` (`c0d3ecdb`).
- `docs/port-backlog.md`: the legacy hotfixes each port must carry over, with their parity tests.
- `ref/matching-pre-2026`: the last commit before the 2026 template-matching changes.
