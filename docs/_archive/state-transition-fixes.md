# State Transition Fixes: Unintended ENABLED → IDLE

## Problem Statement

The bot unintentionally transitions from ENABLED to IDLE during normal operation, causing the routine to stop without user input.

## Context

- Affected files: `src/modules/notifier.py`
- Related systems: Auto CC, black screen recovery
- Severity: High — bot stops running routine without user awareness

## Root Cause

### Bug A: Auto CC never re-enables (primary cause)

When auto CC detected another player, the notifier set `BotState.IDLE`, pressed the channel-change keys, and then **never restored the state to ENABLED**. The `CHANGING_CHANNELS` state existed in the enum but was never used. After every auto CC, the bot permanently stopped.

```python
# BEFORE (broken):
config.state_manager.set_state(BotState.IDLE)
press(config.bot.config["Change Channel"], 1, down_time=0.4)
press('right', 1, down_time=0.2)
press('enter', 1, down_time=0.4)
# No wait, no re-enable — bot stays IDLE forever
```

### Bug B: Black screen recovery toggles wrong direction

After a black screen + return to town, when the world map icon was detected, the code called `Listener.toggle_enabled()`. Since the state was still `ENABLED` (never set to IDLE), the toggle went ENABLED → IDLE instead of IDLE → ENABLED.

```python
# BEFORE (broken):
# State is still ENABLED here
world_map.travel_to_bookmark()
Listener.toggle_enabled()  # Toggles ENABLED → IDLE (wrong!)
```

## Solution

### Bug A Fix

Use the existing `CHANGING_CHANNELS` state, release all keys before channel change, wait for the black screen transition to complete, then restore `ENABLED`:

```python
config.state_manager.set_state(BotState.CHANGING_CHANNELS)
release_all_keys()
time.sleep(1)
press(config.bot.config["Change Channel"], 1, down_time=0.4)
press('right', 1, down_time=0.2)
press('enter', 1, down_time=0.4)
if not wait_black_screen(timeout=15):
    self._alert('siren', message='Auto CC failed')
    continue
config.state_manager.set_state(BotState.ENABLED)
```

### Bug B Fix

Replace the ambiguous `toggle_enabled()` call with explicit state transitions:

```python
config.state_manager.set_state(BotState.IDLE)  # Explicit IDLE before travel
world_map.travel_to_bookmark()
config.state_manager.set_state(BotState.ENABLED)  # Explicit ENABLED after
```

## Complete ENABLED → IDLE Transition Map

| Trigger | File | Intentional | Notes |
|---------|------|-------------|-------|
| User presses Start/stop | listener.py | Yes | Toggle by design |
| Midnight character swap | notifier.py | Yes | Re-enables via `toggle_enabled()` |
| Max meso reached | notifier.py | Yes | Re-enables via `toggle_enabled()` |
| `_alert()` (rune timeout, stuck) | notifier.py | Yes | Requires user intervention |
| `step()` not implemented | components.py | Yes | Safety abort |
| `Buff` not implemented | components.py | Yes | Safety abort |
| Cash shop `_restore_state()` | cash_shop.py | Yes | Only from IN_CASH_SHOP |
| **Auto CC** (fixed) | notifier.py | **Was broken** | Now uses CHANGING_CHANNELS → ENABLED |
| **Black screen recovery** (fixed) | notifier.py | **Was broken** | Now uses explicit set_state |

## Testing

1. Enable auto CC and verify bot resumes after channel change
2. Wait for a black screen → town return and verify bot resumes
3. Verify manual Start/stop toggle still works
4. Check `logs/session.log` for state transition messages:
   - `Bot state changed: Enabled -> Changing Channels`
   - `Bot state changed: Changing Channels -> Enabled`

## Related

- `docs/ardent-revival-state-fix.md` — related state race condition fix
- `src/common/bot_state.py` — state machine definition
