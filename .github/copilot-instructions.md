# Funkytown — AI Coding Instructions

This file is automatically loaded by GitHub Copilot. For Claude Code, see `CLAUDE.md` (which imports this file).

---

## Project Overview

Funkytown is a **2D game automation bot** for MapleStory. It uses computer vision (template matching, pixel analysis) to read game state from screen captures, and a virtual input driver (Interception) to simulate keyboard/mouse actions. All game state is inferred — there is no game API access.

**Tech stack:** Python 3.11, OpenCV, numpy, tkinter GUI, bettercam/windows-capture/mss screen capture, Interception driver for input.

---

## Architecture

```
src/
├── command_book/     # Command book loader (loads per-class skill definitions)
├── common/           # Shared utilities, config, timing, movement, key state, CV helpers
├── detection/        # CV pipeline: template matching, rune arrow detection (TF model)
├── game/             # In-game UI controllers (GameInterface ABC + 10 implementations)
├── gui/              # tkinter GUI: theme, views, settings, edit panels
├── login/            # Login flow: 5 controllers (login screen, OTP, channel, character, PIN)
├── modules/          # Core bot modules: Bot, Capture, Listener, Notifier, RuneSolver
└── routine/          # Routine engine: components (commands), layout (platforms), routine (loader)

resources/
├── command_books/    # Per-class skill definitions (16 classes: mech.py, bishop.py, etc.)
├── keybindings/      # Per-class keybinding configs
├── layouts/          # Map layout definitions (platforms, edges)
└── routines/         # Per-class routine CSVs per map
```

---

## Coding Standards

### Python Style
- **No nested ternaries** — use if/else or early returns
- **Max 3 indentation levels** — use early returns and guard clauses
- **Named constants** — no magic numbers; `CAST_TIME = 0.6` not `sleep(0.6)`
- **Single responsibility** — each function does one thing
- **Docstrings** for public methods; comments only for non-obvious logic
- **Explicit over compact** — a 5-line if/else beats a dense one-liner

### Key Patterns
- **Action Type System** — Skills declare `ACTION_TYPE` for centralized timing (see `src/common/action_types.py`)
- **GameInterface ABC** — All in-game UI interactions go through controllers in `src/game/` with `CursorSafety` and state gating
- **Base Command Classes** — 11 configurable base classes in `src/routine/components.py` eliminate duplication across command books
- **Mobbing Key Registry** — Direction/attack hold keys registered in `vkeys.MOBBING_KEYS`, auto-released during buffs/rune
- **3-Tier Capture** — bettercam (DXGI) → windows-capture (WGC) → mss (GDI BitBlt) fallback chain
- **Smooth Cursor** — Bézier-interpolated cursor movement with easing and jitter (`src/common/smooth_cursor.py`)
- **Click Verification** — ROI pixel-difference verification for critical UI clicks (`src/common/click_verify.py`)

### Performance Rules
- **Short-circuit evaluations** — check cheap conditions (cooldown timestamp) before expensive ones (template match)
- **ROI template matching** — never search the full frame when you know where to look
- **One capture per loop** — share a single frame across all checks
- **Adaptive FPS** — 60 FPS when active, 15 FPS when idle
- **`time.perf_counter()`** — use for all precision timing (not `time.time()`)

### Error Handling
- **Timeouts on all waits** — no unbounded loops
- **Keys always released** — use `finally` blocks for held keys
- **Silent failures are bugs** — log when skills fail and why
- **Retry with backoff** — max 2-3 retries, then escalate

---

## Commit Conventions

Use [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <subject>
```

| Type | Use When |
|------|----------|
| `feat` | New functionality |
| `fix` | Bug fix |
| `docs` | Documentation only |
| `refactor` | Code restructure (no behavior change) |
| `perf` | Performance improvement |
| `style` | Formatting (no logic change) |

**Scopes:** `capture`, `movement`, `adjust`, `gui`, `timing`, `detection`, `login`, `mech`, `bishop`, etc.

**Subject:** Imperative mood, 50 chars max. `"add teleport skip"` not `"added teleport skip"`.

---

## Agent Workflow

Every non-trivial task follows this process:

1. **Identify** — Problem statement + context + check `docs/` for prior art
2. **Research** — Use research-analyst subagent for complex/unfamiliar problems
3. **Evaluate** — List 2-4 solutions, compare (input lag, FPS, CPU, reliability, simplicity), pick best
4. **Implement** — Use skill-architect for command book changes, then implement
5. **Simplify** — Run code-simplifier on all modified files
6. **Document** — Update relevant doc in `docs/` (organized by module)
7. **Commit** — Conventional commit with type, scope, and descriptive subject

### Subagent Prompts

Reusable prompts for subagents live in `.github/prompts/`:

| Prompt | Purpose | When to Use |
|--------|---------|-------------|
| `code-simplifier.prompt.md` | Simplify code for clarity and consistency | After every implementation |
| `research-analyst.prompt.md` | Deep research on unfamiliar domains | Complex algorithms, control theory, cross-platform |
| `skill-architect.prompt.md` | State machine & timing review for skills | Command book changes |

---

## Documentation

Docs are organized by module in `docs/`:

| Doc | Covers |
|-----|--------|
| `capture.md` | 3-tier capture backends, frame timing, adaptive FPS |
| `command-books.md` | Base classes, action type timing, hook methods |
| `detection.md` | Template matching, NMS, ROI, dHash, rune solver |
| `game-interfaces.md` | GameInterface ABC, 10 controllers, login flow, UI interaction |
| `gui.md` | Gruvbox theme, scaling, system tray, logs tab, device settings |
| `input.md` | Key state, smooth cursor, click verification, mobbing keys, device detection |
| `movement.md` | Adjust, micro-walk, teleport, edge detection, velocity prediction, dead-band |
| `modules.md` | Startup sequence, timing profiles, audio, state management |

---

## Live Testing

Bot output goes to `logs/session.log` (line-buffered, overwritten per session):

```powershell
# Tail logs
Get-Content logs/session.log -Wait -Tail 20

# Search for specific module
Select-String -Path logs/session.log -Pattern "\[Adjust\]"
```

| Log Pattern | Indicates |
|-------------|-----------|
| `[Adjust]` repeated | Oscillation or stuck |
| `Error:` not decreasing | Overshoot |
| `Steps: 15/15` | Hit max steps |
| Large timestamp gap | Freeze / blocking call |
