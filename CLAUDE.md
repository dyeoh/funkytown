# Funkytown

MapleStory automation bot. Python 3.11, OpenCV, numpy, tkinter, Interception driver.
No game API — all state from screen captures (template matching, pixel analysis).

## Monorepo rewrite (in progress)

This repo is becoming a uv-workspace monorepo. Read `CONTRIBUTING.md`, `docs/architecture/overview.md`,
`docs/roadmap.md` and `docs/adr/` before working.
- **Shape (refreshed 2026-12-14):**
  - one autonomous agent per game machine; it runs standalone, and an orchestrator on the local network is optional (ADR-0007);
  - solvers are a library inside the agent, with an optional central mode for rune and captcha (ADR-0008);
  - the UI is its own process (PySide6), a client of the agent's local API (ADR-0002);
  - deploys are self-contained bundles with a build stamp; one version, `2.0.0` at the cutover (ADR-0011).
- **Where code goes:** new code goes in `packages/*`, under strict rules (`packages/ruff.toml`, `packages/pyrightconfig.json`, `.importlinter`, `python -m maple_devtools.checks`). The legacy bot below (`src/`, `main.py`) still runs the fleet until the cutover.
- **Legacy (ADR-0009):** bug fixes only, each with a fixture and a row in `docs/port-backlog.md`. Legacy adopts each finished leaf package (`vision`, `input`, `solver`) through a thin adapter, and the legacy copy is then deleted.
- **How to work:** each port runs on its own `port/<subsystem>` branch and git worktree, branched from **`develop`** (the integration branch). It merges back into `develop` by PR when every gate in `CONTRIBUTING.md` passes, including parity and its in-game live check.
- **`main`:** only takes milestone merges from `develop` after a soak, plus legacy hotfixes (`fix/*` from `main`, then merged back into `develop`). It is what the fleet runs, so never merge unsoaked work there.
- **Hard rules (each enforced by a tool, ADR-0010):**
  - no globals, module state, prints or raw `time.sleep`;
  - every wait takes a `Deadline`, every sleep is abortable, and time comes from an injected `Clock`;
  - only the bot thread sends input; solvers return intents;
  - all coordinates are client-area pixels;
  - log events are fixed dotted names with keyword fields (`docs/standards/logging.md`);
  - hot paths have budgets and benchmarks (`docs/standards/performance.md`);
  - assets are extracted from WZ game data, never screenshot crops;
  - generated references and package READMEs are regenerated with `python -m maple_devtools.checks --write`, never edited by hand.
- **Parity references:** tag `legacy-baseline` (newest legacy: `main` @ `1d3b7a9b`, 2026-12-15, the code the fleet runs; see `docs/port-backlog.md`) and `ref/matching-pre-2026` (template matching before the 2026 changes). The July baseline is kept as `legacy-baseline-2026-07`.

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

Optional, under `"lie_detector"`: `"name_list": false` makes the Lie Detector type the networks' own
reading instead of the one weighed by NPC/monster names; `"paths_tracker": false` plays the figure
minigame with the older filter tracker instead of the path tracker. Both are on by default.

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
- **Input** — every key and mouse event goes through `maple_input` (the Interception backend and its `KeyGuard`); `src/common/vkeys.py` is the legacy adapter and keeps the function names. New code calls `vkeys`, never the `interception` package
- **Mobbing Keys** — `vkeys.hold_mobbing_key` / `release_mobbing_key`; lifted around buffs and runes with `release_all_mobbing_keys` / `restore_all_mobbing_keys`
- **Capture** — done by `maple_vision` (WGC window capture, client area, capture-time stamps, read-only frames in a `FrameBuffer`); `src/modules/capture.py` is the legacy adapter over it. Wait on `config.capture.frames` for a new frame, never poll; copy a frame before drawing on it
- **Minimap and player position** — also `maple_vision` (`maple_vision.minimap`: border finder, calibration rules, per-map cache in `resources/maps`, marker match), run on the capture worker for every frame. The adapter copies the result into `config.player_pos`, `config.player_sample` and `config.capture.minimap`. Ask for a new calibration with `config.capture.calibrated = False` (set `force_recalibrate = True` first to measure instead of reading the cache) and wait until it reads True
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
