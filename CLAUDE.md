# Funkytown

MapleStory automation bot. Python 3.11, OpenCV, numpy, tkinter, Interception driver.
No game API — all state from screen captures (template matching, pixel analysis).

## Monorepo rewrite (in progress)

This repo is becoming a uv-workspace monorepo that merges funkytown, bubut (solver)
and mushroom-world (orchestrator). Read `CONTRIBUTING.md`, `docs/architecture/overview.md`
and `docs/adr/` before working.
- **Where code goes:** new code goes in `packages/*`, under strict rules (`packages/ruff.toml`, `packages/pyrightconfig.json`, `.importlinter`). The legacy bot below (`src/`, `main.py`) still runs the fleet until cutover. Don't move it; only make hotfixes to it.
- **How to work:** each port runs on its own `port/<subsystem>` branch and git worktree, branched from **`develop`** (the integration branch). It merges back into `develop` by PR when CI, parity and its in-game live scenario pass.
- **`main`:** only takes milestone merges from `develop` after a soak, plus legacy hotfixes (`fix/*` from `main`, then merged back into `develop`). The fleet pulls `main`, so never merge unsoaked work there.
- **Hard rules:**
  - no globals, prints or raw `time.sleep`;
  - every wait takes a `Deadline`, and every sleep is abortable;
  - all coordinates are client-area pixels;
  - assets are extracted from WZ game data, never screenshot crops.
- **Parity references:** tag `legacy-baseline` (newest legacy: `main` @ `3c97c34a`, 2026-12-13, the code the fleet runs; see `docs/port-backlog.md`) and `ref/matching-pre-2026` (template matching before the 2026 changes). The July baseline is kept as `legacy-baseline-2026-07`.

The sections below describe the **legacy** bot.

## Architecture

```
src/
├── command_book/     # Dynamic per-class skill loader
├── common/           # Config, timing, input, movement, CV helpers
│   ├── config.py         # Global shared state
│   ├── local_settings.py # JSON settings (.settings/config.json)
│   ├── movement_state.py # In-memory movement telemetry + session stats
│   └── interfaces.py     # Configurable base (pickle persistence)
├── detection/        # TF rune model, template matching pipeline
├── game/             # GameInterface controllers (10 files)
├── gui/              # tkinter GUI, Gruvbox theme
│   ├── window_manager.py  # Geometry, resize, drag, DPI scaling
│   ├── title_bar.py       # Custom dark title bar with controls
│   ├── system_tray.py     # pystray icon + menu
│   └── settings/
│       ├── presets.py     # Preset management (command book/routine)
│       ├── devices.py     # Interception device calibration
│       ├── security.py    # Login credentials
│       └── automation.py  # Automation toggles
├── login/            # Login flow (5 controllers)
├── modules/          # Bot, Capture, Listener, Notifier, RuneSolver, GUI,
│                     # StatusServer (read-only), Updater (git pull)
└── routine/          # Components, Layout (A* pathfinding), Routine loader

resources/
├── command_books/    # Per-class skill definitions (16 classes)
├── keybindings/      # Per-class key configs
├── layouts/          # Map platforms and edges
└── routines/         # Per-class routine CSVs
```

## Configuration

Settings stored in `.settings/config.json` (auto-migrated from .env on first run):

```json
{
  "presets": {
    "1": {"command_book": "kanna", "routine": "lowerlevel3loot", "auto_ardent": true},
    "2": null
  },
  "notifications": {"sms_enabled": false, "char_name": ""},
  "rune_solver": {"base_url": "http://127.0.0.1:8001"},
  "api_server": {"enabled": true, "host": "0.0.0.0", "port": 8377},
  "updater": {"enabled": false, "interval_sec": 300, "auto_restart": false}
}
```

Env var overrides for VM deployment: `FUNKYTOWN_API_HOST`, `FUNKYTOWN_API_PORT`,
`FUNKYTOWN_UPDATER=1`.

## Status Server (read-only)

Stdlib HTTP server (`src/modules/status_server.py`), GET only — it cannot
mutate bot state. Disable with `api_server.enabled: false`.

| Path | Description |
|------|-------------|
| `/status` | Bot state, player position, routine info |
| `/screenshot` | Current frame as JPEG (`?region=x,y,w,h&quality=N&format=json`) |
| `/minimap` | Current minimap as PNG |
| `/logs` | Session log lines (`?lines=N`) |
| `/movement` | Real-time movement state |
| `/movement/stats` | Session movement statistics |
| `/movement/history` | Last N completed movements |
| `/movement/analysis` | Per-type accuracy analysis |
| `/version` | App version + git revision |
| `/memory` | Machine memory (free, commit) + top programs by memory (`?top=N`) |

## Updates (deterministic, no LLM)

Content flows to VMs via **git pull** (`src/modules/updater.py`, enabled on
VMs only). `resources/`-only changes hot-reload mid-farm through
`Bot.request_reload()` — consumed at the bot loop boundary, same path as F6.
Code changes write `.update_pending` and wait for a manual restart
(`updater.auto_restart` opts into self-restart at IDLE/LOGIN).

## Standards

- No nested ternaries — if/else or early returns
- Max 3 indent levels — guard clauses, early returns
- Named constants — `CAST_TIME = 0.6` not `sleep(0.6)`
- Single responsibility — one function, one job
- Docstrings for public methods; comments for non-obvious logic only
- Explicit over compact — 5-line if/else > dense one-liner
- `time.perf_counter()` for all precision timing
- Timeouts on all waits — no unbounded loops
- Keys always released — `finally` blocks for held keys

## Patterns

- **Action Types** — `ACTION_TYPE` per skill, centralized timing (`action_types.py`)
- **GameInterface ABC** — UI via controllers in `src/game/`, never raw pixel clicks
- **11 Base Commands** — inherit from `src/routine/components.py`
- **Mobbing Keys** — `vkeys.MOBBING_KEYS`, auto-released during buffs/rune
- **Capture** — WGC window capture only (`windows-capture`, client area, capture-time stamps); GDI/DXGI/monitor capture removed after measurement (`src/modules/capture_bench.py`)
- **Smooth Cursor** — Bezier interpolation (`smooth_cursor.py`)
- **Click Verification** — ROI pixel-diff (`click_verify.py`)
- **Local Settings** — `local_settings.get('presets.1.command_book')` for all config
- **Bot-thread reloads** — never call `routine.load()` from another thread; use `config.bot.request_reload()`

## Performance

- Cheap checks first — cooldown timestamp before template match
- ROI template matching — never full-frame search
- One capture per loop — share frame across all checks
- Adaptive FPS — 60 active, 15 idle

## Commits

Conventional: `<type>(<scope>): <subject>` — imperative mood, 50 char max
Types: feat, fix, docs, refactor, perf, style
Scopes: capture, movement, adjust, gui, timing, detection, login, settings, api

## Workflow

Every non-trivial task:

1. **Identify** — Problem + context
2. **Evaluate** — 2-4 options ranked by: input lag > frame drops > CPU > reliability > simplicity
3. **Implement** — Follow patterns and standards above
4. **Commit** — Conventional commit
