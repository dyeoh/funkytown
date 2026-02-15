# Rune Solver Module

## Problem Statement

The rune solver code (`runesolver3()` API solver and `find_arrow_directions()` local CV solver) was embedded directly in `bot.py` alongside 200+ lines of unrelated bot logic. The local CV solver was dead code (never called in production), and the user wanted it preserved as a configurable alternative rather than deleted.

## Solution

### Approach

Extracted both solvers into a dedicated `src/modules/rune_solver.py` module with a unified dispatcher that reads the solver mode from GUI settings.

### Architecture

```
src/modules/rune_solver.py
├── solve_rune()                    # Dispatcher — reads config, delegates
├── _get_solver_mode()              # Reads 'Rune Solver Mode' from Automation settings
├── _capture_rune_region()          # Shared screenshot capture (both solvers)
├── _solve_api()                    # External API solver (base64 PNG → HTTP POST)
└── _solve_local()                  # Local CV solver (color-agnostic gradient analysis)
    └── _find_arrow_directions()    # Multi-strategy arrow detection
        ├── _trace_hue_gradients()      # Strategy 1: generalized HSV gradient tracing
        └── _detect_arrows_by_contour() # Strategy 2: contour moment analysis fallback
```

### GUI Config

Added to `src/gui/settings/automation.py`:
- `'Rune Solver Mode': 'api'` in `AutoChangeSettings.DEFAULT_CONFIG`
- `tk.StringVar` with radio buttons: **API** (default) / **Local CV**
- Persisted via `Configurable` (pickle to `.settings/auto`)

### Usage

Access the setting programmatically:
```python
config.gui.settings.auto.auto_change_settings.get('Rune Solver Mode')
# Returns 'api' or 'local'
```

Or import the dispatcher directly:
```python
from src.modules.rune_solver import solve_rune
directions = solve_rune()  # Returns ['up', 'down', 'left', 'right'] or []
```

### Changes Summary

| File | Change |
|------|--------|
| `src/modules/rune_solver.py` | New — unified rune solver module |
| `src/modules/bot.py` | Removed `runesolver3()`, `find_arrow_directions()`, `__main__` block, commented-out `load_commands`; imports `solve_rune` |
| `src/gui/settings/automation.py` | Added rune solver mode radio buttons + handler + config key |

## Related

- `docs/refactoring-research.md` — C2 (repurposed), M1 (deleted)
- `docs/performance-optimizations.md` — C1 base64 encoding fix

---

## §2 Color-Agnostic Local Solver

### Problem Statement

The local CV solver (`_find_arrow_directions`) only detected arrows with a red→green HSV gradient (hue 5–12 start, hue 50–70 end, saturation ≥ 150, value ≥ 150 along path). MapleStory rune arrows can appear in almost any color with varied gradient tinting, causing the solver to fail on non-reddish arrows. The scan region also started at row 150 in a ~228-row cropped image, missing most arrow positions.

### Root Cause

Three hardcoded constraints limited detection to one color:
1. `hue_is_red()` — only accepted starting pixels with hue 5–12
2. `hue_is_valid()` — required `h[r2][c2] <= 70` along the entire gradient path, rejecting any cool-hued arrows
3. Endpoint check `50 <= h[r2][c2] <= 70` — only accepted green endpoints

### Solution

Replaced with a two-strategy approach based on research from `qlvbrknp/maple-bot` and `tanjeffreyz/auto-maple`:

#### Strategy 1: Generalized Gradient Tracing (Primary)

Extends the proven gradient-tracing algorithm to work with any color:

| Parameter | Old (red→green only) | New (any color) |
|-----------|---------------------|-----------------|
| Start pixel | Hue 5–12, sat ≥ 65, val ≥ 128 | Sat ≥ 60, val ≥ 100 (any hue) |
| Along gradient | Hue diff ≤ 10, sat ≥ 150, val ≥ 150, hue ≤ 70 | Hue diff ≤ 12, sat ≥ 40, val ≥ 70 |
| Endpoint | Hue 50–70 (green) | Cumulative hue change ≥ 15 over ≥ 18 steps |
| Scan region | Rows 150–575, cols 150–950 | Full image with 10px margins |
| Scan step | Every pixel | Every 2nd pixel (arrows are ~30px) |
| Hue wraparound | Not handled | Circular distance via `signed_hue_diff()` |

**Direction inference**: Uses signed hue change along the trace instead of assuming red=tip. If hue increases along the trace direction, the starting pixel is at the warm (tip) end and the arrow points opposite to the trace. If hue decreases, the starting pixel is at the cool (tail) end and the arrow points with the trace.

#### Strategy 2: Contour-Based Fallback

If gradient tracing finds fewer than 4 arrows, falls back to contour analysis:
1. Creates binary mask via `cv2.inRange(hsv, (0, 70, 100), (180, 255, 255))` — any saturated, bright pixel
2. Morphological cleanup: close (fills dithering gaps) → open (removes noise)
3. `cv2.findContours()` with area filter (200–10000 px²)
4. Direction from centroid offset: arrow centroid is pulled toward the heavier tail side, so the tip is opposite the centroid-to-bounding-box-center offset

### Performance

- Step=2 scanning reduces candidate pixels by ~75%
- Early exit after finding 4 arrows
- `near_gradient()` 15px exclusion zone prevents redundant traces near found arrows
- Contour fallback only runs if gradient tracing fails (not always)

---

## §3 Rune Solve Timing (Slow-Machine Reliability)

### Problem

On slower machines the rune arrow UI takes longer to render after pressing interact. The bot was capturing screenshots before arrows appeared, causing the API solver to receive blank frames and return empty results. The early-abort threshold (2 empty results) meant the bot gave up before the arrows ever rendered.

### Root Cause

1. Post-interact delay too short (0.15–0.25 s) — arrows not yet on screen
2. First-attempt wait too short (0.5 s)
3. Only 3 retry attempts with an aggressive 2-empty abort
4. No `release_all_keys()` after interact — stale held keys could dismiss the rune UI

### Solution

Increased delays, retries, and abort threshold in `bot.py _solve_rune()`:

| Parameter | Before | After |
|-----------|--------|-------|
| Post-interact delay | 0.15–0.25 s | 0.6–0.85 s |
| First-attempt wait | 0.5 s | 1.0 s |
| Retry wait | 0.2 s | 0.4 s |
| Max attempts | 3 | 6 |
| Empty-result abort | 2 | 4 |

Added `release_all_keys()` after the post-interact delay to ensure no held keys interfere with the rune UI.

Total time budget before giving up: ~3.7 s (was ~0.9 s).

### References

- [qlvbrknp/maple-bot](https://github.com/qlvbrknp/maple-bot) — original gradient tracing algorithm (red→green only, 13/15 accuracy)
- [tanjeffreyz/auto-maple](https://github.com/tanjeffreyz/auto-maple) — HSV color filter + Canny + TensorFlow model (hue 1–75 only)
- [omgimanerd/auto-maple](https://omgimanerd.medium.com/beating-maplestorys-captchas-with-opencv-3784519117fe) — OpenCV captcha analysis article
