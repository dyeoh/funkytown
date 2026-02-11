# Refactoring & Performance Research

Comprehensive research into simplification, modularity improvements, and performance optimizations across the entire Funkytown codebase.

**Research scope:** 65+ Python files across `src/`, `resources/command_books/`, login, game, and GUI modules.  
**Related docs:** [codebase-simplification.md](codebase-simplification.md), [performance-optimizations.md](performance-optimizations.md), [unified-base-commands.md](unified-base-commands.md)

---

## Table of Contents

- [Problem Statement](#problem-statement)
- [Codebase Metrics](#codebase-metrics)
- [CRITICAL Findings (10)](#critical-findings)
- [MEDIUM Findings (16)](#medium-findings)
- [LOW Findings (12)](#low-findings)
- [Implementation Plan](#implementation-plan)

---

## Problem Statement

The codebase has accumulated cross-module duplication, oversized methods, dead code, and performance hotspots despite prior cleanup passes. A full audit is needed to identify refactoring opportunities that maintain accuracy and functionality while reducing complexity, memory, and CPU usage.

**Prior art reviewed:**
- `codebase-simplification.md` — removed ~170 LOC of dead/duplicate code, 30 magic numbers named
- `unified-base-commands.md` — extracted 11 base command classes, eliminated ~1,089 LOC
- `performance-optimizations.md` — adaptive timing, ROI matching, zero-copy capture, idle FPS

---

## Codebase Metrics

| Metric | Value |
|--------|-------|
| Total source files (src/) | 65 |
| Total LOC (src/) | ~15,800 |
| Command book files | 16 |
| Command book LOC | ~3,600 |
| Largest file | `components.py` (1,472 lines) |
| Files > 500 lines | 8 |
| Files > 300 lines | 17 |
| Estimated removable LOC | **~1,500–1,800** |

### Largest Files (refactoring candidates)

| File | Lines | Assessment |
|------|-------|------------|
| `src/routine/components.py` | 1,472 | NEEDS REFACTORING — Adjust.main() is 340 lines |
| `src/modules/bot.py` | 733 | NEEDS CLEANUP — 215 LOC dead code |
| `src/game/cash_shop.py` | 649 | NEEDS SPLIT — 5 responsibilities |
| `src/common/movement.py` | 641 | GOOD — minor duplication |
| `src/gui/settings/devices.py` | 569 | GOOD |
| `src/modules/gui.py` | 567 | ACCEPTABLE — resize handler duplication |
| `src/gui/theme.py` | 592 | NEEDS CLEANUP — 50 LOC dead DPI code |
| `src/common/smooth_cursor.py` | 582 | GOOD — redundant import chains |

---

## CRITICAL Findings

### C1. ~~`runesolver3()` sends raw numpy as JSON — 50-100× larger payload~~ DONE

**File:** `src/modules/bot.py:566-643`  
**Impact:** ~2s latency per rune solve, ~5-10 MB per request vs 50-100 KB

**Status:** Fixed — payload now uses base64-encoded PNG via `PIL.Image.save()`. Also removed unnecessary `async`/`asyncio.run()` wrapper (M5) and dead `numpy` conversion.

---

### C2. ~~`find_arrow_directions()` is 135 lines of dead code~~ DONE

**File:** `src/modules/bot.py` → `src/modules/rune_solver.py`  
**Impact:** Repurposed as configurable alternative to API solver

Extracted both `runesolver3()` and `find_arrow_directions()` into `src/modules/rune_solver.py` with a unified `solve_rune()` dispatcher. Local CV solver preserved as `_find_arrow_directions()` (debug mode removed — production only). GUI radio toggle added to Automation panel (API / Local CV). `bot.py` reduced by ~210 LOC.

---

### C3. ~~`Adjust.main()` is ~340 lines — needs decomposition~~ DONE

**File:** `src/routine/components.py:~1100-1500`  
**Impact:** Cyclomatic complexity ~40+, 5+ nesting levels, impossible to test individual paths

**Status:** Decomposed into 10 focused methods: `_init_adjust_state()`, `_evaluate_x_needs_adjust()`, `_should_defer_x_for_rope()`, `_handle_y_recovery()`, `_handle_x_adjustment()`, `_handle_y_adjustment()`, `_check_y_oscillation()`, `_post_rope_x_correction()`, `_finalize_adjust()`, and a 40-line orchestrator `main()`. Each priority is now an independent method returning flow control signals.

---

### C4. ~~`_wait_for_y_stable()` duplicated between files~~ DONE

**Files:** `movement.py:172` (module function) + `components.py:837` (instance method)  
**Impact:** Bug fixes must be applied in both places

**Status:** Consolidated into single `wait_for_y_stable()` in `movement.py` with unified API supporting both count-based (`max_checks`) and time-based (`max_time`) termination. Removed duplicate instance method from Adjust. All callers updated.

---

### C5. Manual cooldown tracking across command books — ~200+ LOC

**Files:** All 16 command books  
**Impact:** 50+ instances of `time.time()` manual cooldown patterns

`CooldownSkill` base class already handles timing, early-return, and cooldown checks automatically. Yet 20-30 skills still manually implement `now = time.time(); if now - self.cd_time > X`.

**Fix:** Migrate applicable skills to `CooldownSkill`. ~100-150 LOC saved across all command books.

---

### C6. `UIInteraction` class is entirely redundant (280 LOC)

**File:** `src/common/ui_interaction.py` (270 lines)  
**Impact:** 280 lines of dead weight — **zero imports from any source file**

Every method duplicates functionality in `UIInterface` or `click_verify`:
- `click_and_verify()` → `UIInterface.click_template()` + `click_verify.verified_interception_click()`
- `wait_for_template()` → `WindowInterface.wait_until_open()`
- `find_and_click()` → `UIInterface.click_template()`
- `close_all_windows()` → each controller's `close()`
- `wait_for_map_load()` → duplicated in ardent + cash_shop already

**Fix:** Delete `ui_interaction.py`. Move any unique functionality to `UIInterface`.

---

### C7. `_load_login_template()` copy-pasted 4 times across login modules

**Files:** `login_screen.py:42`, `login_otp.py:48`, `channel_selector.py:49`, `character_select.py:45`  
**Impact:** Identical 8-line function in 4 files

**Fix:** Extract to `src/login/templates.py`. ~40 LOC saved.

---

### C8. Three independent `wait_for_map_load` / `wait_for_transition` implementations

**Files:** `ardent.py:186` (50 lines), `cash_shop.py:624` (90 lines), `ui_interaction.py:179` (40 lines), `world_map.py:208` (20 lines)  
**Impact:** ~120 LOC of duplicated 3-phase screen transition logic

All follow: (1) wait for black screen → (2) wait for clear → (3) wait for confirmation template.

**Fix:** Extract `wait_for_screen_transition(confirmation_template, timeout)` to `UIInterface`. ~120 LOC saved.

---

### C9. `_to_screen()` frame→screen coordinate conversion duplicated 20+ times

**Files:** `cash_shop.py` (5×), `scheduler.py` (4×), `game_menu.py` (3×), `world_map.py` (2×), `channel_selector.py` (2×), `login_otp.py` (2×), and 5 more controllers  
**Impact:** ~60-80 LOC of identical 3-line blocks

```python
window = config.capture.window
target = (round(pos[0] + window['left']), round(pos[1] + window['top']))
```

**Fix:** Promote `CashShop._to_screen()` to `UIInterface.to_screen()`. ~60-80 LOC saved.

---

### C10. `_wait_for_menu_icon()` duplicated across 3 controllers

**Files:** `ardent.py:236`, `cash_shop.py:710`, `world_map.py:208`  
**Impact:** ~35 LOC of identical "game world loaded" polling

**Fix:** Add `wait_for_game_world(timeout)` to `UIInterface`. ~35 LOC saved.

---

## MEDIUM Findings

### M1. ~~`bot.py` commented-out `load_commands()` — 80 LOC dead code~~ DONE
**File:** `bot.py`. Deleted — it's in git history.

### M2. `theme.py` dead DPI scaling infrastructure — 50 LOC
**File:** `theme.py:104-200`. `SCALE = 1.0` never changes, `_calculate_scale()` always returns 1.0. Remove.

### M3. `mech.py` near-identical `RockAndShopTopAdjust` / `RockAndShopDoubleTopAdjust` — 30 LOC
**File:** `mech.py:189-255`. Parameterize into single class with `drop_count`.

### M4. Auto-face-center pattern duplicated 6 times
**Files:** `shadower.py` (3×), `kanna.py` (3×). Extract `face_direction_or_center()` utility. ~20 LOC saved.

### M5. ~~`runesolver3()` unnecessary async wrapper~~ DONE
**File:** `bot.py:566,219`. Fixed alongside C1 — removed `async def`, `asyncio.run()`, and `asyncio` import.

### M6. `smooth_cursor.py` redundant import try/except chains — 15 LOC
**File:** `smooth_cursor.py:500-530`. Use single canonical import path.

### M7. `Buff` class reimplemented in all 16 command books — ~320 LOC
All share identical `__init__` + `time.time()` + buff key loop. Many could use base `Buff` from `components.py` with class-variable config.

### M8. `notifier.py` dense `_main()` loop — structural improvement
Extract `_check_death()`, `_check_rune()`, `_check_other_player()`. Group by ROI region. No LOC savings.

### M9. CashShop is 649 lines with 5 responsibilities
Split pet equipping (`_unequip_pets`, `_equip_pets`) into `PetEquipment(WindowInterface)`. ~150 lines moved.

### M10. CashShop uses raw `interception.move_to/left_click` (6 instances)
Bypasses `operational_click()`. Replace for consistency and error handling. ~12 LOC.

### M11. Twilio alert pattern duplicated in login modules
`login_screen.py:258`, `login_otp.py:317`. Extract `send_alert(message)` utility. ~15 LOC.

### M12. `_find_and_click()` / `_find_with_retries()` / `_wait_for_element()` should be UIInterface methods
Private helpers in individual controllers belong in base class. ~20 LOC + prevents future duplication.

### M13. ESC key press inconsistencies (20+ locations)
Mixed `'esc'`/`'escape'` strings and 0.1/0.3/0.5 down_times. Standardize with `press_esc()` utility.

### M14. `gui/interfaces.py` naming confusion with `ui_interfaces.py`
Different purposes, similar names. Rename `gui/interfaces.py` → `gui/widgets.py`.

### M15. `KeyBindings._create_scrollable_container()` duplicates `ScrollableFrame`
**File:** `gui/interfaces.py:307-330`. Reuse `ScrollableFrame`. ~25 LOC saved.

### M16. `game/__init__.py` unused `WindowState` + unnecessary re-exports
~15 LOC of backward-compat aliases likely unused.

---

## LOW Findings

### L1. `character_swap.py` unbounded busy-wait loop (no timeout)
**File:** `character_swap.py:162-167`. Use `wait_with_timeout()`.

### L2. `pin_keyboard.py` loads 65 templates at import time
**Impact:** ~200ms startup + ~200KB RAM even if PIN never used. Lazy-load on first call.

### L3. `config.capture.window` never null-checked before use
Guard in `UIInterface._check_state()` or `to_screen()` prevents crash.

### L4. `theme.py` has 12 nearly identical `apply_to_*` methods
Could consolidate but current approach is explicit and readable. Low priority.

### L5. `gui.py` window resize handlers repetitive (~30 LOC)
Parameterize with edge enum/flags. ~20 LOC savings.

### L6. `detection.py` TensorFlow → ONNX Runtime
Full TF runtime (~500 MB, 3-5s startup) for simple classification. ONNX would be ~50 MB, <1s. Larger migration.

### L7. `capture.py` `mss.mss()` lifecycle — minor
Could reuse single context across calibration + capture phases.

### L8. `vkeys.py` lazy import inside `smooth_click()`
Minor perf impact from per-call import.

### L9. `timing.py` `_detect_vm()` runs PowerShell subprocess at startup
Adds ~200-500ms. Could use registry/CPUID checks (~1ms).

### L10. `cash_shop.py` hardcoded pixel offsets
Resolution-dependent coordinates. Low priority since bot targets 1366×768.

### L11. Scheduler uses different retry pattern than other controllers
`_find_with_retries()` vs standard `_wait_for_element()`. Inconsistent.

### L12. `LoginScreen._type_character()` not shared — future duplication risk
Only used in one place currently.

---

## Implementation Plan

### Phase 1: Quick Wins (~2-3 hours, ~600 LOC impact)

These are safe, mechanical changes with high return:

| # | Task | LOC Impact | Perf Impact | Effort |
|---|------|-----------|-------------|--------|
| 1 | C1: Fix runesolver3 payload (base64 PNG) | ~10 changed | **MASSIVE** — 50-100× smaller, 2s faster | 30 min |
| 2 | ~~C2: Extract rune solvers to module~~ | −210 LOC (bot.py) +230 LOC (rune_solver.py) | GUI config | DONE |
| 3 | ~~M1: Delete commented `load_commands`~~ | −80 LOC | None | DONE |
| 4 | C6: Delete `ui_interaction.py` | −280 LOC | None | 10 min |
| 5 | M2: Remove dead DPI scaling code | −50 LOC | None | 15 min |
| 6 | M5: Remove async wrapper from runesolver3 | −5 LOC | Cleaner | 10 min |
| 7 | M3: Merge RockAndShop variants | −30 LOC | None | 20 min |
| 8 | M4: Extract auto-face-center utility | −20 LOC | None | 15 min |

**Phase 1 total: ~600 LOC removed, major runesolver perf fix**

### Phase 2: Shared Utilities (~3-4 hours, ~350 LOC impact)

Extract duplicated patterns into base classes:

| # | Task | LOC Impact | Effort |
|---|------|-----------|--------|
| 9 | C9: Add `to_screen()` to UIInterface | −60-80 LOC | 1 hr |
| 10 | C7: Extract `src/login/templates.py` | −40 LOC | 30 min |
| 11 | C8+C10: Shared screen transition + game world wait | −155 LOC | 1.5 hr |
| 12 | M12: Promote find_and_click/wait_for_element to base | −20 LOC | 30 min |
| 13 | M11: Extract alert utility | −15 LOC | 15 min |
| 14 | M13: Standardize ESC key pressing | −30 LOC | 30 min |

**Phase 2 total: ~350 LOC reduced, much better modularity**

### Phase 3: Structural Improvements (~4-6 hours, ~250 LOC + readability)

Larger refactors for long-term maintainability:

| # | Task | LOC Impact | Effort |
|---|------|-----------|--------|
| 15 | ~~C3: Decompose Adjust.main()~~ DONE | 0 (restructure) | 2 hr |
| 16 | ~~C4: Consolidate _wait_for_y_stable~~ DONE | −25 LOC | 30 min |
| 17 | C5: Migrate manual CDs to CooldownSkill | −100-150 LOC | 2-3 hr |
| 18 | M7: Audit/migrate Buff classes | −100+ LOC | 1-2 hr |
| 19 | M9: Split CashShop into focused controllers | ~150 moved | 1 hr |

**Phase 3 total: ~275-325 LOC reduced, major readability gains**

### Phase 4: Future Optimizations (opportunistic)

| # | Task | Impact |
|---|------|--------|
| 20 | L6: TF → ONNX Runtime | 500MB → 50MB, startup halved |
| 21 | L9: Replace PowerShell VM detection | −200-500ms startup |
| 22 | L2: Lazy-load PIN templates | −200ms startup, −200KB RAM |
| 23 | M14: Rename gui/interfaces.py | Clarity |
| 24 | M8: Decompose notifier._main() | Readability |

---

## Summary

| Phase | LOC Impact | Performance | Effort |
|-------|-----------|-------------|--------|
| Phase 1: Quick Wins | −600 LOC | **2s/rune solve + 50× bandwidth** | 2-3 hrs |
| Phase 2: Shared Utilities | −350 LOC | Consistency | 3-4 hrs |
| Phase 3: Structural | −275-325 LOC | Maintainability | 4-6 hrs |
| Phase 4: Future | ~0 LOC | Startup time, memory | Opportunistic |
| **TOTAL** | **−1,225-1,275 LOC** | **Significant** | **~12 hrs** |

All changes maintain identical functionality and accuracy. No behavioral changes to skill execution, timing, movement, or detection systems.
