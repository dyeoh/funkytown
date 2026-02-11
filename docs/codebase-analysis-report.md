# Codebase Analysis Report

Comprehensive deep-dive into refactoring, simplification, and performance improvement opportunities across 18 key files.

---

## Table of Contents

- [Executive Summary](#executive-summary)
- [CRITICAL Findings](#critical-findings)
- [MEDIUM Findings](#medium-findings)
- [LOW Findings](#low-findings)
- [Per-File Assessments](#per-file-assessments)
- [Cross-Cutting Pattern Analysis](#cross-cutting-pattern-analysis)
- [Recommended Action Order](#recommended-action-order)

---

## Executive Summary

| Metric | Value |
|--------|-------|
| Files analyzed | 18 |
| Total LOC across files | ~8,500 |
| CRITICAL findings | 5 |
| MEDIUM findings | 8 |
| LOW findings | 7 |
| Estimated removable/refactorable LOC | ~1,000–1,300 |

The codebase is architecturally sound — the unified base command system, factory-based movement, and adaptive timing are well-designed. The main issues are: **dead code accumulation**, **duplicated patterns across command books**, **one oversized method** (Adjust.main), and **an extremely inefficient API call** (runesolver3).

---

## CRITICAL Findings

### C1. `runesolver3()` sends raw numpy array as JSON (~150 LOC impact)

**File:** `src/modules/bot.py` lines 566–643  
**Problem:** `img.tolist()` converts a numpy array (e.g., 228×576×3 = ~394K floats) into nested Python lists, then serializes as JSON. This produces a ~5–10 MB JSON payload for what could be a ~50–100 KB base64-encoded PNG.

**Impact:**
- Serialization takes **500ms–2s** (vs. <10ms for base64)
- Network transfer is **50–100× larger** than necessary
- Memory spike: the nested Python list alone consumes **3–5× the numpy array's memory**

**Fix:** Encode as base64 PNG/JPEG:
```python
import base64, io
from PIL import Image

buf = io.BytesIO()
Image.fromarray(img).save(buf, format='PNG')
payload = {'image': base64.b64encode(buf.getvalue()).decode()}
```

**Bonus:** `runesolver3()` is `async` but uses synchronous `requests.post()` — it provides zero async benefit. Either use `aiohttp` or drop the `async`/`asyncio.run()` wrapper.

**Estimated savings:** ~2s latency per rune solve, ~50× bandwidth reduction.

---

### C2. `find_arrow_directions()` is dead code (~135 LOC)

**File:** `src/modules/bot.py` lines 645–780  
**Problem:** This legacy CV-based rune solver is never called by the bot — `_solve_rune()` calls `runesolver3()` exclusively. It's only invoked in an `if __name__ == "__main__":` test block. It contains nested function definitions, pixel-level iteration in Python (extremely slow), and references a non-existent `docs/rune_screenshots` directory.

**Impact:** 135 lines of dead production code.

**Fix:** Extract to a standalone test/debug script if historical value is desired, otherwise delete entirely.

---

### C3. `Adjust.main()` is ~340 lines — needs decomposition

**File:** `src/routine/components.py` lines ~1100–1500  
**Problem:** This single method handles 3 priority levels (horizontal, vertical movement, rope climbing), each with edge detection, oscillation tracking, rope failure recovery, and dismount logic. It has 5+ levels of nesting, multiple `break`/`continue` across nested loops, and inline state tracking variables.

**Impact:** Extremely difficult to debug, test, or modify. Any change risks breaking edge cases in other priority paths.

**Fix:** Extract into focused methods:
- `_do_horizontal_move()` — Priority 1 logic (~80 lines)
- `_do_vertical_move()` — Priority 2 logic (~60 lines, already partially exists)
- `_do_rope_climb()` — Priority 3 logic (~100 lines)
- `_handle_edge_detection()` — edge hit tracking and recovery
- Keep `main()` as an orchestrator (~40 lines)

**Estimated savings:** No LOC reduction, but transforms one 340-line method into 5 methods of 40–100 lines each.

---

### C4. `_wait_for_y_stable()` is duplicated between files

**Files:**
- `src/common/movement.py` line 172 — standalone function
- `src/routine/components.py` line 837 — instance method on Adjust

**Problem:** Two independent implementations of the same waiting logic with slightly different signatures. The `movement.py` version is a module-level function; the `components.py` version is a bound method with different parameter defaults.

**Impact:** Bug fixes must be applied in both places. Divergence risk is high.

**Fix:** Consolidate into a single function in `movement.py` and have `Adjust` call it (adapting parameters as needed). ~25 LOC savings.

---

### C5. Manual cooldown tracking across command books (~200+ LOC)

**Files:** All 16 command books  
**Problem:** Skills with cooldowns use a manual `now = time.time(); if now - self.cd_time > X` pattern instead of extending `CooldownSkill` (which provides this automatically). The grep found **50+ instances** of `time.time()` in command books.

Examples of manual tracking that could use `CooldownSkill`:
- `shadower.py`: `DarkFlare`, `TrickBlade`, `SonicBlow`, `MesoExplosion` — all have manual `cd_time` checks
- `kanna.py`: `YakshaFineTuned`, `KishinFineTuned`, `Shikigami`, `Vanquisher`, `Domain`, `Yaksha` — 6 skills with manual tracking
- `mech.py`: `RockAndShopTopAdjust`, `RockAndShopDoubleTopAdjust` — manual `cd_time`

**Impact:** Duplicated boilerplate. `CooldownSkill` already handles timing, early-return, and the `time.time()` check. Each manual instance is ~5 lines that could be 0 lines.

**Fix:** Migrate to `CooldownSkill` base class where applicable. Some skills have complex `main()` logic that goes beyond simple key presses, so not all 50 instances can be trivially converted — but at least 20–30 can.

**Estimated savings:** ~100–150 LOC across all command books.

---

## MEDIUM Findings

### M1. `bot.py` commented-out `load_commands()` code (~80 LOC)

**File:** `src/modules/bot.py` lines 296–380  
**Problem:** ~80 lines of commented-out code from the old command loading system. The active `load_commands()` is only 5 lines (delegates to `CommandBook`).

**Fix:** Delete. It's in git history if ever needed.

---

### M2. `theme.py` dead DPI scaling infrastructure (~50 LOC)

**File:** `src/gui/theme.py` lines 104–200  
**Problem:** `SCALE = 1.0`, `BASE_DPI = 96`, `_enable_dpi_awareness()` (intentionally empty), `_calculate_scale()` (always returns 1.0). The docstrings explicitly say "we intentionally do NOT enable DPI awareness" and "keep scale at 1.0". The `SCALE` variable is defined and referenced but never changes from 1.0.

**Fix:** Remove the dead scaling constants, methods, and documentation. Keep a single comment explaining why DPI awareness is not used. ~40 LOC savings.

---

### M3. `mech.py` near-identical `RockAndShopTopAdjust` / `RockAndShopDoubleTopAdjust` (~30 LOC)

**File:** `resources/command_books/mech.py` lines 189–255  
**Problem:** These two classes are ~90% identical. The only difference is `DoubleTop` calls `_move_down()` twice (with different sleep ranges) and has slightly different timing between Dash sequences.

**Fix:** Parameterize into a single class with a `drop_count` parameter:
```python
class RockAndShopAdjust(Command):
    def __init__(self, x, y, drops=1):
        ...
```
~30 LOC savings.

---

### M4. "Auto-face center" pattern duplicated across command books

**Files:** `shadower.py` (3 instances), `kanna.py` (3 instances)  
**Pattern:**
```python
if self.direction:
    press(self.direction, 1, ...)
else:
    auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
    press(auto_dir, 1, ...)
```

**Problem:** 6 identical blocks of 4–5 lines each. This is a common enough pattern to warrant a utility function.

**Fix:** Add to base `Command` or to a utility:
```python
def face_direction_or_center(direction, down_time=0.1):
    d = direction or ('left' if config.player_pos[0] > 0.5 else 'right')
    press(d, 1, down_time=down_time)
```
~20 LOC savings, plus consistency.

---

### M5. `runesolver3()` unnecessary async wrapper

**File:** `src/modules/bot.py` lines 566, 219  
**Problem:** `runesolver3()` is declared `async def` and called with `asyncio.run()`, but internally uses synchronous `requests.post()`. The `async` provides no concurrency benefit and adds overhead (event loop creation/teardown per call).

**Fix:** Remove `async` keyword and `asyncio.run()` wrapper, call directly. Or switch to `aiohttp` if true async is desired. ~5 LOC simplification.

---

### M6. `smooth_cursor.py` redundant import try/except chains

**File:** `src/common/smooth_cursor.py` lines 500–530  
**Problem:** `_get_interception()` has nested try/except ImportError blocks trying multiple import paths (`from src.common.vkeys`, `from common.vkeys`, fallback). This exists twice in the file.

**Fix:** The import structure is stable — use a single canonical import path. ~15 LOC savings.

---

### M7. `Buff` class in every command book reimplements the same pattern

**Files:** All 16 command books define `class Buff(Command)` with the identical structure:
```python
class Buff(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd_time = 0
        self.buff_time = ...
    def main(self):
        now = time.time()
        if now - self.cd_time > self.buff_time:
            # press each buff key
            self.cd_time = now
```

**Problem:** The structure is identical — only the key list and cooldown differ. This is exactly what the base `Buff` class in `components.py` was designed to handle via `buff_keys` class variable.

**Impact:** 16 copies of ~20 lines = ~320 LOC of near-identical boilerplate.

**Fix:** Many of these could likely use the base `Buff` with class-variable configuration. Audit which command books already use the base correctly vs. which reimplement it.

---

### M8. `notifier.py` dense `_main()` loop with repeated template matching

**File:** `src/modules/notifier.py`  
**Problem:** The `_main()` method performs 6–8 template matches per frame in a single monolithic loop body. Some checks use ROI optimization, others match against the full frame. The "auto-face center" logic appears here too.

**Fix:** 
1. Group related checks by screen region to share ROI extraction
2. Extract individual detection methods (e.g., `_check_death()`, `_check_rune()`, `_check_other_player()`)
3. Use early-return pattern: if `is_black_screen()`, skip all other checks

No LOC savings — structural improvement for maintainability.

---

## LOW Findings

### L1. `theme.py` has 12 nearly identical `apply_to_*` methods

**File:** `src/gui/theme.py` lines 407–570  
**Problem:** Methods like `apply_to_frame`, `apply_to_label`, `apply_to_button`, `apply_to_entry`, etc. each do `widget.configure(bg=..., fg=..., font=...)` with slightly different parameter sets.

**Opportunity:** Could be consolidated into a generic `apply_theme(widget, **overrides)` with widget-type-specific defaults. However, the current approach is explicit and easy to understand — this is low priority.

---

### L2. `gui.py` window resize handlers are repetitive (~30 LOC)

**File:** `src/modules/gui.py`  
**Problem:** Six resize edge handlers (`_start_resize_left`, `_start_resize_right`, `_start_resize_top`, etc.) contain near-identical logic differentiated only by which coordinate is modified.

**Fix:** Parameterize with edge enum/flags. ~20 LOC savings.

---

### L3. `detection.py` TensorFlow model — consider ONNX

**File:** `src/detection/detection.py`  
**Problem:** Uses `tf.saved_model.load()` which imports the full TensorFlow runtime (~500 MB, 3–5s startup). The model is only used for rune arrow detection (a simple classification task).

**Opportunity:** Convert to ONNX Runtime (~50 MB, <1s startup) for significantly faster cold start and lower memory footprint. This is a larger migration effort but would halve startup time.

---

### L4. `capture.py` `self.sct` lifecycle

**File:** `src/modules/capture.py`  
**Problem:** `mss.mss()` context manager is created/destroyed on each calibration cycle (outer while loop), and separately for the inner frame loop. This means one `mss.mss()` for calibration and another for the capture loop.

**Opportunity:** Minor — could reuse a single `mss.mss()` context across both phases.

---

### L5. `cash_shop.py` hardcoded pixel offsets

**File:** `src/game/cash_shop.py`  
**Problem:** UI element positions are hardcoded as pixel coordinates (e.g., inventory slots, tabs, buttons). If game resolution changes, all coordinates break.

**Opportunity:** Extract coordinate sets into a resolution-indexed config. This is a significant refactor with limited near-term value since the bot targets 1366×768.

---

### L6. `vkeys.py` lazy import inside `smooth_click()`

**File:** `src/common/vkeys.py`  
**Problem:** `smooth_click()` imports `smooth_cursor` inside the function body every time it's called to avoid circular imports.

**Fix:** Use deferred module-level import or restructure to avoid the cycle. Minor performance impact (~microseconds per call).

---

### L7. `timing.py` `_detect_vm()` runs PowerShell subprocess at startup

**File:** `src/common/timing.py`  
**Problem:** `_detect_vm()` spawns `powershell.exe -Command "Get-WmiObject ..."` synchronously during initialization. This adds ~200–500ms to startup.

**Opportunity:** Cache the result, or detect VM via registry/CPUID checks which are instant (~1ms).

---

## Per-File Assessments

### `src/routine/components.py` (1,638 lines) — **NEEDS REFACTORING**

| Aspect | Assessment |
|--------|------------|
| Size | Too large — split Adjust into its own module or decompose main() |
| Complexity | Adjust.main() is cyclomatic complexity ~40+ |
| Duplication | _wait_for_y_stable duplicated with movement.py |
| Dead code | None |
| Performance | Tight polling loops use appropriate sleep intervals |

### `src/modules/bot.py` (781 lines) — **NEEDS CLEANUP**

| Aspect | Assessment |
|--------|------------|
| Size | Acceptable if dead code is removed |
| Dead code | ~215 LOC (find_arrow_directions: 135, commented load_commands: 80) |
| Performance | runesolver3() is extremely inefficient (C1) |
| Async misuse | async def with sync requests (M5) |

### `src/game/cash_shop.py` (803 lines) — **ACCEPTABLE**

| Aspect | Assessment |
|--------|------------|
| Size | Large but reasonable for the complexity of cash shop navigation |
| Duplication | Minor transition logic overlap |
| Performance | Appropriate sleep-based sequencing for UI interaction |

### `src/common/movement.py` (681 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Architecture | Well-designed factory pattern, MovementConfig dataclass |
| Duplication | _wait_for_y_stable shared concern with components.py (C4) |
| Performance | Good — adaptive parameters, rope monitoring |

### `src/gui/settings/devices.py` (674 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Size | Reasonable for calibration popup + settings panel |
| Quality | Well-structured, good UX flow |
| Issues | None significant |

### `src/modules/gui.py` (599 lines) — **ACCEPTABLE**

| Aspect | Assessment |
|--------|------------|
| Size | Appropriate |
| Duplication | Resize handlers slightly repetitive (L2) |
| Threading | Display/layout threads are appropriate |

### `src/gui/theme.py` (599 lines) — **NEEDS CLEANUP**

| Aspect | Assessment |
|--------|------------|
| Dead code | ~50 LOC of DPI infrastructure that does nothing (M2) |
| Duplication | 12 apply_to_* methods are formulaic (L1) |
| Quality | Clean design, Gruvbox palette is well-implemented |

### `src/common/smooth_cursor.py` (642 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Quality | Well-structured, good math, clean Bézier implementation |
| Issues | Redundant import try/except (M6) |

### `src/common/utils.py` (446 lines) — **EXCELLENT**

| Aspect | Assessment |
|--------|------------|
| Quality | Optimized template matching with NMS + sub-pixel refinement |
| Performance | Grayscale cache, zero-copy operations |
| Issues | None |

### `src/common/timing.py` (353 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Architecture | Singleton with thread safety, profile system |
| Issues | VM detection subprocess at startup (L7) |

### `src/common/vkeys.py` (404 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Quality | Solid key management, mobbing key safety |
| Issues | Lazy import in smooth_click (L6) |

### `src/modules/notifier.py` (413 lines) — **ACCEPTABLE**

| Aspect | Assessment |
|--------|------------|
| Complexity | _main() is dense but functional |
| Performance | Multiple template matches per frame — could be optimized with ROI grouping |

### `src/modules/capture.py` (303 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Quality | Clean capture loop, adaptive FPS, map cache system |
| Performance | perf_counter for frame pacing, asarray for zero-copy |

### `src/detection/detection.py` (189 lines) — **ACCEPTABLE**

| Aspect | Assessment |
|--------|------------|
| Quality | Clean TF inference pipeline |
| Issues | Full TF runtime for simple classification (L3) |

### `resources/command_books/_template.py` (250 lines) — **GOOD**

| Aspect | Assessment |
|--------|------------|
| Quality | Clear template showing base class patterns |

### `resources/command_books/shadower.py` (468 lines) — **NEEDS CLEANUP**

| Aspect | Assessment |
|--------|------------|
| Duplication | 3× auto-face-center pattern (M4), manual cooldown tracking (C5) |
| Issues | FlashJumpCruelStab bypasses JumpAttack.__init__ |

### `resources/command_books/kanna.py` (440 lines) — **NEEDS CLEANUP**

| Aspect | Assessment |
|--------|------------|
| Duplication | 3× auto-face-center (M4), 6+ manual cooldown skills (C5) |

### `resources/command_books/mech.py` (311 lines) — **NEEDS CLEANUP**

| Aspect | Assessment |
|--------|------------|
| Duplication | Near-identical RockAndShop variants (M3), manual cooldown (C5) |

---

## Cross-Cutting Pattern Analysis

### `time.sleep()` Usage (50+ instances in src/)

Most `time.sleep()` calls fall into these categories:
1. **UI sequencing** (cash_shop, scheduler, storage, character_swap) — appropriate; these are waiting for game animations
2. **Movement polling** (components.py) — very short sleeps (8–35ms) for position polling; appropriate
3. **Listener delays** (listener.py) — 1.5–5s waits for state transitions; could benefit from event-based waiting but low priority

**Verdict:** No systemic `time.sleep()` misuse. The action type timing system already handles most bot timing.

### `cv2.matchTemplate` Usage (2 call sites)

All template matching is properly centralized in `utils.py` (`single_match` and `multi_match`). No direct `cv2.matchTemplate` calls exist outside utils. **This is well-architected.**

### Threading Model (10 threads)

Thread inventory:
1. `Capture._main` — frame capture
2. `Bot._main` — routine execution 
3. `Notifier._main` — event detection
4. `Listener._main` — keyboard/key listening
5. `GUI._display_minimap` — minimap rendering
6. `GUI._save_layout` — periodic layout save
7. `GUI tray_thread` — system tray icon
8. `Listener login_flow` — login sequence (ephemeral)
9. `DeviceCalibration` — device detection (ephemeral)
10. `Async` utility class — generic background tasks

**Verdict:** Reasonable thread count. All daemon threads. No obvious thread safety issues — `config` module serves as shared state with GIL protection.

### Manual `time.time()` in Command Books (50+ instances)

This is the most pervasive duplication pattern in the codebase. Every command book has a `Buff` class and multiple skill classes that manually track cooldowns with `time.time()` instead of using `CooldownSkill`. See finding C5.

---

## Recommended Action Order

Priority ordering by effort-to-impact ratio:

| # | Finding | Est. Effort | LOC Impact | Priority |
|---|---------|-------------|------------|----------|
| 1 | C1: Fix runesolver3 payload | 30 min | ~10 changed, massive perf gain | **Do first** |
| 2 | C2: Remove find_arrow_directions | 5 min | −135 LOC | **Do first** |
| 3 | M1: Remove commented load_commands | 5 min | −80 LOC | **Do first** |
| 4 | M2: Remove dead DPI code | 15 min | −40 LOC | Quick win |
| 5 | M5: Remove async wrapper | 10 min | −5 LOC, cleaner | Quick win |
| 6 | M3: Merge RockAndShop variants | 20 min | −30 LOC | Quick win |
| 7 | M4: Extract auto-face-center utility | 15 min | −20 LOC | Quick win |
| 8 | C4: Consolidate _wait_for_y_stable | 30 min | −25 LOC, reduced bug risk | Medium effort |
| 9 | C5: Migrate manual CDs to CooldownSkill | 2–3 hrs | −100–150 LOC | Larger effort |
| 10 | C3: Decompose Adjust.main() | 1–2 hrs | 0 LOC but major readability | Larger effort |
| 11 | M7: Audit Buff class duplication | 1–2 hrs | −100+ LOC potential | Larger effort |
| 12 | L3: TF → ONNX migration | 4+ hrs | Startup time improvement | Future |

**Quick wins (items 1–7) total: ~2 hours, ~310 LOC removed, major perf fix.**
