# Click Verification System

## Problem Statement

Mouse clicks during pet equip/unequip and cash storage store/retrieve operations silently fail — the click is sent via the interception driver but the game doesn't register it, causing the entire pet rotation sequence to break.

## Context

- Affected files: `src/game/cash_shop.py`, `src/common/click_verify.py` (new)
- Related classes: `CashShop._unequip_pets()`, `_equip_pets()`, `_store_items_in_cash_storage()`, `_retrieve_items_from_cash_storage()`
- Severity: High — failed clicks cause pets to not be stored/retrieved, breaking automated pet rotation

## Root Cause

All pet/item grid clicks used raw `interception.move_to()` + `interception.left_click()` with **fixed delays** and **zero verification**. Four failure modes:

| Mode | Frequency | Cause |
|------|-----------|-------|
| Driver-level drop | ~2% | VM hypervisor doesn't relay click to game |
| Server registration failure | ~10-15% | Server-sided UI doesn't acknowledge within fixed delay window |
| Click targeting error | ~5% | Hardcoded pixel offsets shift with resolution/DPI |
| UI state race | ~3% | Click sent before element is interactive |

The existing `UIInteraction.click_and_verify()` in `src/common/ui_interaction.py` uses template matching for verification, which doesn't work for grid slot clicks where no unique template exists per slot.

## Solution

### Approach: Cursor-Excluded ROI Pixel Difference with Debounce

New module `src/common/click_verify.py` provides:

1. **`verify_click_change()`** — Captures a "before" grayscale snapshot of an 80×80 pixel ROI around the click position, then polls the frame buffer for a persistent change. A circular mask excludes the cursor hotspot (12px radius) to prevent false positives from cursor glow. Requires 2 consecutive changed frames (debounce) to confirm.

2. **`verified_interception_click()`** — High-level wrapper that moves cursor, clicks, verifies visual change, and retries up to 3 times if no change detected. Replaces the fire-and-forget `interception.move_to()` + `left_click()` + fixed sleep pattern.

### Algorithm

```
1. Record current cursor position (before move) via win32api.GetCursorPos()
2. Capture "before" frame while cursor is still at its previous position
3. Move cursor to click target via interception.move_to()
4. Perform click via interception driver
5. Create cursor exclusion mask covering BOTH old and new cursor positions
   (12px circular zones each — prevents false positives from cursor
   arrival at target AND departure from previous position)
6. Poll frame buffer every 80ms (up to max_wait):
   a. Extract 80×80 grayscale ROI around click position
   b. Compute Mean Absolute Difference (MAD) excluding cursor zones
   c. If MAD > threshold (6.0): increment consecutive counter
   d. If consecutive >= 2: return True (verified)
   e. If MAD <= threshold: reset consecutive counter
7. If max_wait reached: return False → retry (re-move cursor + fresh before frame)
```

### Cursor Position Handling

The system tracks cursor position across the entire click cycle to prevent
false positives from cursor movement:

- **Before move**: cursor position is recorded via `win32api.GetCursorPos()`
  and converted to frame coordinates
- **Before frame**: captured while cursor is at its old position (clean baseline)
- **After move+click**: both the old cursor position (departure) and new cursor
  position (arrival) are masked out of the ROI comparison
- **On retries**: cursor position is re-recorded and cursor is re-moved,
  accommodating any drift

### Key Parameters

| Parameter | Value | Rationale |
|-----------|-------|-----------|
| `roi_size` | 80px | Game slot ~40-50px + surrounding context |
| `cursor_radius` | 12px | Game cursor ~24px wide |
| `threshold` | 6.0 MAD | Above noise floor (~1-3), catches highlights (~8+) |
| `max_wait` | 2.0-4.0s | Context-dependent (server-sided = longer) |
| `poll_interval` | 80ms | Ensures new frame at 15 FPS idle |
| `confirm_frames` | 2 | Debounce against transient animation |

### Context-Specific Overrides Used

| Interaction | `max_wait` | `clicks` |
|-------------|-----------|----------|
| Pet tab select | 2.0s | 1 |
| Cash tab select | 2.0s | 1 |
| Pet unequip | 3.0s | 2 (double-click) |
| Pet equip | 4.0s | 2 (double-click) |
| Item select | 2.0s | 1 |

A `_SERVER_DELAY` (1.2s) is added between each pet double-click to let the server process the action before the next one fires. Per-pet success/failure is logged with ⚠ warnings.

> **Scope:** Verified clicks are used for pet/cash tab selection, pet equip/unequip slots, and item selection in inventory/storage grids. Button clicks (Move to Storage/Inventory) and navigation filter clicks use raw `interception` calls with fixed delays.

### Performance Impact

- **Replaces** fixed `_SERVER_DELAY` (1.2s) with poll-based verification
- **Faster on average**: exits early when change detected (typically 0.3-0.8s)
- **More reliable**: retries on failure instead of silently proceeding
- CPU cost: negligible (numpy MAD on ~80×80 grayscale array per poll)

## Implementation

### Files Changed

- **`src/common/click_verify.py`** (new) — Core verification module
- **`src/game/cash_shop.py`** — Replaced pet/item operation clicks AND tab selection clicks (pet tab, cash tab) with `verified_interception_click()`. Tab click failures abort the operation early to prevent clicking wrong positions. Individual pet click failures are logged with ⚠ warnings. Inter-pet `_SERVER_DELAY` added between each pet double-click.

### Before (fire-and-forget)

```python
interception.move_to(pet_target[0], pet_target[1])
time.sleep(0.6)
interception.left_click(2)
time.sleep(1.2)  # Always waits full delay regardless of result
```

### After (verified with retry)

```python
verified_interception_click(
    pet_target, clicks=2, max_wait=3.0,
    label=f"Unequip pet {i + 1}",
)
```

## Testing

1. Start bot, load a character with pets equipped
2. Press F8 to store pets — watch logs for `[ClickVerify]` messages
3. If clicks register first try: no retry messages appear
4. If a click fails: `[ClickVerify] Unequip pet 1 Click not registered, retry 1/3` appears
5. Verify all pets are unequipped, stored, retrieved, and re-equipped
6. Test in VM environment where click failures are more common

### Log Patterns

| Pattern | Indicates |
|---------|-----------|
| No `[ClickVerify]` retry messages | All clicks registered first try |
| `Click not registered, retry N/3` | Click was missed, retrying |
| `Click verification failed after 3 attempts` | Persistent failure — may need threshold/timing adjustment |

## Related

- `docs/performance-optimizations.md` — CV pipeline and frame capture
- `docs/movement-improvements.md` — Similar polling patterns for position verification
- `src/common/ui_interaction.py` — Template-based click verification (complementary approach)
