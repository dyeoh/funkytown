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

---

## Fix 5: Pre-Visit State Guard & Post-Revival Timer Reset (2026-02-12)

### Problem

The character still attempted to open the ardent window during or immediately after reviving. Two remaining race windows:

1. **`visit_ardent()` overwrites REVIVING with ARDENT** — The `@run_if_enabled` decorator checks state at function entry (ENABLED), then `visit_ardent()` immediately sets ARDENT. If death occurs between the decorator check and the state set, the bot thread overwrites REVIVING with ARDENT.
2. **Post-revival ardent trigger** — After revival resets state to ENABLED, the ardent timer (which was running during death) may have elapsed, causing an immediate ardent visit before the character is ready.
3. **No mid-flight state checks** — `travel_to_ardent()` pressed keys without re-checking whether state changed to REVIVING.

### Solution

Three fixes:

**Fix 5a: Pre-visit ENABLED guard** (`ardent.py`):
`visit_ardent()` now explicitly checks `state == ENABLED` before setting ARDENT, rather than relying solely on the `@run_if_enabled` decorator:

```python
if config.state_manager.state != BotState.ENABLED:
    return False
config.state_manager.set_state(BotState.ARDENT)
```

**Fix 5b: Mid-flight state checks** (`ardent.py`):
`travel_to_ardent()` checks `can_visit_ardent()` before pressing the ardent key and again after `open()` returns, aborting if state changed to REVIVING.

**Fix 5c: Post-revival timer reset** (`notifier.py`):
After revival completes, the ardent timer is reset so the bot doesn't immediately trigger a visit:

```python
if config.ardent:
    config.ardent.reset_timer()
```

---

## Fix 6: Notifier Cleanup & Server Disconnect Detection (2026-02-12)

### Problem — Notifier readability

The notifier's `_main()` was a 200+ line monolithic loop making it hard to understand the detection flow or add new checks.

### Problem — No server disconnect detection

After a black screen cleared, the notifier only checked for in-town/world-map. If the game server disconnected (sending the client back to the login screen), the notifier would just sound a generic siren without identifying the actual problem.

### Solution — Notifier restructuring

Broke `_main()` into clearly named handler methods:

| Method | Purpose |
|--------|---------|
| `_handle_revive()` | Death detection & revival sequence |
| `_handle_black_screen()` | Unexpected black screen recovery |
| `_check_in_game()` | Verify still in game (world map icon) |
| `_handle_in_game_recovery()` | Town warp / exposed / return to map |
| `_handle_possible_disconnect()` | Login screen detection after disconnect |
| `_detect_login_screen()` | Template match for login button |
| `_handle_midnight_swap()` | Midnight character swap |
| `_handle_max_meso()` | Max meso detection & swap |
| `_handle_unable_cc()` | Dismiss unable-CC dialog |
| `_handle_end_chat()` | Dismiss end-chat dialog |
| `_handle_other_players()` | Player detection & auto CC |
| `_handle_rune()` | Rune detection & alerting |

### Solution — Server disconnect detection

After black screen clears, the notifier now follows this flow:

```
Black screen ends
      │
      ▼
World map icon visible? ──YES──► _handle_in_game_recovery()
      │                           (town check, exposed, travel back)
      NO
      │
      ▼
Login screen visible? ──YES──► Set LOGIN state, alert "Server disconnected"
      │
      NO (retry after 2s)
      │
      ▼
Login screen visible? ──YES──► Set LOGIN state, alert
      │
      NO
      │
      ▼
Unknown state ──► Generic siren alert
```

Uses `LOGIN_BUTTON` template from `src/login/login_screen.py` to detect the login page.
