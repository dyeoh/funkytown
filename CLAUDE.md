# Funkytown

MapleStory automation bot. Python 3.11, OpenCV, numpy, tkinter, Interception driver.
No game API — all state from screen captures (template matching, pixel analysis).

## Architecture

```
src/
├── command_book/     # Dynamic per-class skill loader
├── common/           # Config, timing, input, movement, CV helpers (18 files)
├── detection/        # TF rune model, template matching pipeline
├── game/             # GameInterface controllers (10 files)
├── gui/              # tkinter GUI, Gruvbox theme (16 files)
├── login/            # Login flow (5 controllers)
├── modules/          # Bot, Capture, Listener, Notifier, RuneSolver
└── routine/          # Components, Layout (A* pathfinding), Routine loader

resources/
├── command_books/    # Per-class skill definitions (16 classes)
├── keybindings/      # Per-class key configs
├── layouts/          # Map platforms and edges
└── routines/         # Per-class routine CSVs
```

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
- **3-Tier Capture** — bettercam (DXGI) → windows-capture (WGC) → mss (GDI)
- **Smooth Cursor** — Bezier interpolation (`smooth_cursor.py`)
- **Click Verification** — ROI pixel-diff (`click_verify.py`)

## Performance

- Cheap checks first — cooldown timestamp before template match
- ROI template matching — never full-frame search
- One capture per loop — share frame across all checks
- Adaptive FPS — 60 active, 15 idle

## Commits

Conventional: `<type>(<scope>): <subject>` — imperative mood, 50 char max
Types: feat, fix, docs, refactor, perf, style
Scopes: capture, movement, adjust, gui, timing, detection, login, etc.

## Workflow

Every non-trivial task:

1. **Identify** — Problem + context
2. **Evaluate** — 2-4 options ranked by: input lag > frame drops > CPU > reliability > simplicity
3. **Implement** — Follow patterns and standards above
4. **Commit** — Conventional commit
