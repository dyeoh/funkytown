# Ardent Visit & Revival State Race Condition Fix

## Problem Statement

Two related bugs caused by a race condition between the ardent visit system and the revival system:

1. **Ardent window stays open after revival** — When the character dies during or before an ardent visit, the ardent window remains on screen after reviving.
2. **Routine runs during revival** — The bot resumes executing routine steps while the character is still in the revival process.

## Context

- Affected files: `src/gui/windows/ardent_window.py`, `src/modules/bot.py`, `src/modules/notifier.py`
- Related classes: `ArdentWindow`, `Bot._main()`, `Notifier._main()`
- Severity: High — causes uncontrolled movement during revival and stale UI state

## Root Cause

### Race condition between bot thread and notifier thread

The bot and notifier run in separate daemon threads sharing `BotState` via `config.state_manager`:

```
Timeline (from session.log):
─────────────────────────────────────────────────────────
[04:58:34.283] Bot state: Enabled → Ardent         (bot thread starts ardent visit)
[04:58:36.274] Character dies                       (notifier detects revive template)
[04:58:36.289] Bot state: Ardent → Reviving         (notifier thread)
[04:58:37-41]  ensure_closed() fails                (death dialog covers ardent window)
[04:58:41.680] travel_to_ardent() fails             (bot thread)
[04:58:42.088] _abort_visit() → Reviving → Enabled  (bot thread OVERWRITES reviving!)
[04:58:42.109] Bot loop resumes routine             (state is ENABLED, routine runs)
[04:58:43.175] Notifier finishes revival            (too late, routine already running)
```

Three root causes:

1. **`_abort_visit()` blindly sets state to ENABLED** — overwrites REVIVING state set by the notifier thread, allowing the bot loop to resume routine during revival.
2. **No `continue` after ardent visit in bot loop** — after `visit_ardent()` returns, the same loop iteration continues to execute a routine step without re-checking state.
3. **`ensure_closed()` only called before revival** — called while death dialog covers the screen (detection fails), not called again after map loads.

## Solution

### Approach

Three independent fixes targeting each root cause:

### Fix 1: State-aware `_abort_visit()` (ardent_window.py)

`_abort_visit()` now only resets state to ENABLED if still in ARDENT. This prevents overwriting critical states like REVIVING:

```python
def _abort_visit(self):
    release_all_keys()
    self.close()
    if config.state_manager.state == BotState.ARDENT:
        config.state_manager.set_state(BotState.ENABLED)
```

Same guard applied to `visit_ardent()` success path and `return_from_ardent()` failure path (now calls `_abort_visit()` instead of bare return).

### Fix 2: Loop continuation after ardent (bot.py)

Added `continue` after `visit_ardent()` so the bot loop re-checks `can_run_routine()` before executing any routine step:

```python
if auto_ardent and config.ardent and config.ardent.should_visit():
    config.ardent.visit_ardent()
    continue  # Re-check state before running routine
```

### Fix 3: Post-revival ardent cleanup (notifier.py)

Added `ardent_win.ensure_closed()` after revival completes (after map loads), when the screen is clear and detection works reliably:

```python
print("Map loaded. Resuming bot.")
time.sleep(1)
config.bot.rune_active = False
ardent_win.ensure_closed()  # Close any stray ardent window after revival
config.state_manager.set_state(BotState.ENABLED)
```

## Testing

### Verify state protection
1. Start bot with ardent auto-visit enabled
2. Die during ardent travel
3. Check logs: state should stay REVIVING until notifier completes revival
4. Routine should NOT execute any steps during revival

### Verify ardent window cleanup
1. Open ardent window, then die
2. After revival, verify ardent window is closed
3. Check logs for `[Ardent] Found stray window open, closing...` after `Map loaded`

### Verify loop continuation
1. Enable ardent auto-visit, let it trigger
2. Check logs: no `[Adjust]` or routine step between `Pausing routine` and next loop iteration
3. State should be re-checked before any routine execution

## Related Issues

- Session log at `logs/session.log` shows exact race condition timeline
- Related: `docs/movement-improvements.md` — movement system context
- Related: `docs/startup-optimizations.md` — state management patterns

---

## Fix 4: Two-Phase Black Screen Detection (2026-02-08)

### Problem

`wait_for_map_load()` had a race condition: it called `wait_black_screen()` (which waits for a black screen to *clear*) immediately after clicking OK. If the game hadn't started the teleport yet, the function would see 3 consecutive non-black frames (the normal game screen still showing) and return True immediately (~0.21s). The subsequent `_wait_for_menu_icon()` would also pass since the menu icon was still visible.

This caused the bot to think the teleport completed before it even started, then `return_from_ardent()` would fire in the original map. The real teleport's black screen would be caught by the return's `wait_for_map_load()`, leaving the character stuck in Ardentmill.

### Solution

Rewrote `wait_for_map_load()` with three phases matching `UIInteraction.wait_for_map_load()`:

1. **Phase 1: Wait for black screen to APPEAR** (up to 5s, threshold=0.5) — confirms teleport actually started
2. **Phase 2: Wait for black screen to CLEAR** — existing `wait_black_screen()` logic
3. **Phase 3: Wait for menu icon** — confirms map fully loaded and interactive

If Phase 1 times out without seeing a black screen, returns False immediately (teleport didn't trigger).

Additional changes:
- `return_from_ardent()` now retries up to 3 times with `ensure_closed()` before each attempt
- `visit_ardent()` calls `ensure_closed()` after arriving in Ardentmill before attempting return
- Increased timeout range from `[8,20]` to `[10,25]` seconds
- Used `wait_with_timeout()` utility for Phase 1 polling (consistent with `_wait_for_menu_icon`)
