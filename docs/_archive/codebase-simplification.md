# Codebase Simplification

## Problem Statement

The codebase had accumulated dead code, duplicated logic, magic numbers, unused imports, and redundant comments across all major source directories. This reduced readability, increased maintenance burden, and made it harder for agents and humans to understand the code's intent.

## Scope

Full codebase simplification pass covering:
- `src/routine/` — Core Adjust class
- `src/common/` — Movement, settings, utilities, smooth cursor, UI interaction, vkeys
- `src/modules/` — Bot, character swap, travel
- `src/gui/` — Theme, view, settings/devices
- `src/detection/` — Detection pipeline
- `resources/command_books/` — All character command books

## Changes by Category

### 1. Duplicated Code Extraction

| File | Change | Lines Saved |
|------|--------|-------------|
| `src/routine/components.py` | Extracted `_do_vertical_move()` helper — deduplicates Priority 1 and Priority 3 vertical movement | ~22 |
| `src/common/movement.py` | Extracted `_walk()` helper — deduplicates 3 identical walk-by-holding blocks | ~9 |
| `src/common/movement.py` | Merged `up`/`down` teleport blocks into single `direction in ('up', 'down')` branch | ~9 |
| `src/common/smooth_cursor.py` | Extracted `_get_interception()` — deduplicates 3 identical try/except import chains | ~15 |
| `src/modules/character_swap.py` | Extracted `_perform_swap()` — deduplicates ~60 lines between `swap_character()` and `swap_to_first()` | ~60 |
| `src/gui/theme.py` | Extracted `_apply_toggle_style()` — deduplicates checkbutton/radiobutton styling | ~9 |
| `src/gui/theme.py` | Consolidated `apply_to_button()` — factored out `bg`/`active_bg` from two identical config blocks | ~8 |
| `src/gui/settings/devices.py` | Extracted `_detect_device()` — deduplicates keyboard/mouse detection | ~15 |
| `src/detection/detection.py` | `get_boxes()` now calls `sort_by_confidence()` instead of duplicating the pipeline | ~10 |

### 2. Dead Code Removal

| File | Change |
|------|--------|
| `src/modules/bot.py` | Removed ~65 lines of commented-out `load_commands` implementation |
| `src/modules/bot.py` | Replaced 20-line direction if-chain in `runesolver3()` with 2-line dict comprehension |
| `src/common/utils.py` | Removed unused `_template_cache` and `_roi_cache` declarations |
| `src/common/vkeys.py` | Removed commented-out `SendInput` code in `key_down()`/`key_up()` |
| `src/common/settings.py` | Removed redundant module-level variable declarations (overwritten by `reset()`) |
| `resources/command_books/icelight.py` | Removed 4-line commented-out `cd360_buff_time` block |
| `resources/command_books/wh.py` | Removed ~23 lines of commented-out code across 3 blocks |

### 3. Unused Import Removal

| File | Removed |
|------|---------|
| `src/common/movement.py` | `field` from dataclasses, `Any` from typing |
| `src/common/templates.py` | `Any` from typing |
| `resources/command_books/hayato.py` | `import random` |
| `resources/command_books/mech.py` | `import random` |
| `resources/command_books/nl.py` | `import random` |
| `resources/command_books/xbow.py` | `import random` |

### 4. Magic Numbers → Named Constants

| File | Constants Added |
|------|-----------------|
| `src/routine/components.py` | `_MAX_WALK_POLLS`, `_POLL_INTERVAL`, `_CAUTIOUS_MIN_WALK` |
| `src/common/movement.py` | `_TELEPORT_DOWN_TIME`, `_TELEPORT_UP_TIME` |
| `src/common/ui_interaction.py` | `_DARK_PIXEL_THRESHOLD`, `_BLACK_SCREEN_RATIO`, `_CLEAR_SCREEN_RATIO`, `_BLACK_DETECT_TIMEOUT` |
| `src/detection/detection.py` | `MIN_CONFIDENCE`, `MAX_DETECTIONS` |

### 5. Idiomatic Python Improvements

| File | Change |
|------|--------|
| `src/common/movement.py` | `dataclasses.replace()` instead of `__dict__` copying for config cloning |
| `src/common/movement.py` | Tuples for `in` membership checks (`('left', 'right')` instead of `['left', 'right']`) |
| `src/common/movement.py` | Cleaned up redundant field comments in `MovementConfig` dataclass |
| `src/routine/components.py` | Consolidated `_edge_hit_count` decrement (hoisted before conditional) |
| `src/routine/components.py` | Simplified timeout clamping to single expression |

### 6. Bug Fixes

| File | Fix |
|------|-----|
| `src/gui/view/main.py` | Removed duplicate `Routine` widget creation (was creating orphaned widget, leaking memory) |

## Files Audited But No Changes Needed

These files were reviewed and found to be clean:
- `src/common/bot_state.py`, `command_timing.py`, `config.py`, `interfaces.py`, `timing.py`
- `src/modules/capture.py`, `dailies.py`, `enter_pin.py`, `gui.py`, `listener.py`, `notifier.py`, `storage.py`, `twilio.py`
- `src/gui/interfaces.py`, `windows/ardent_window.py`, all `edit/` files, `menu/` files
- `resources/command_books/` — `_template.py`, `bishop.py`, `da.py`, `db.py`, `kanna.py`, `len.py`, `lumi.py`, `pala.py`, `shadower.py`, `viper.py`

## Impact Summary

- **~170+ lines of dead/duplicate code removed**
- **~30 magic numbers named**
- **6 unused imports removed**
- **1 memory leak bug fixed** (orphaned Routine widget)
- **0 functionality changes**

## Future Considerations

- **Cross-file command book duplication**: `FlashJump`, `Teleport`, and `_move_down` are byte-for-byte identical across 10+ command books. Extracting shared commands into a base module would eliminate significant duplication but requires a larger architectural refactor.
- **Quarterly review**: Run code-simplifier periodically to prevent accumulation of new dead code and duplication.
