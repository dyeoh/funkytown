# Core Modules

## Overview

The bot's runtime is composed of five core modules (`src/modules/`): Bot, Capture, Listener, Notifier, and RuneSolver. These modules run as daemon threads, sharing state through the `config` namespace, and are coordinated by the startup sequence in `main.py`.

## Architecture

### Module Map

| Module | File | Thread | Purpose |
|--------|------|--------|---------|
| **Bot** | `bot.py` | Daemon | Routine execution, rune solving, main loop |
| **Capture** | `capture.py` | Daemon | Screen capture, minimap detection, player tracking |
| **Listener** | `listener.py` | Daemon | Hotkey detection, user input handling |
| **Notifier** | `notifier.py` | Daemon | Event monitoring, death/rune/player detection, alerts |
| **RuneSolver** | `rune_solver.py` | Called by Bot | Rune puzzle solving (API or local CV) |
| **GUI** | `gui.py` | Main | tkinter main loop (must run on main thread) |

### Startup Sequence

`main.py` initializes modules in dependency order:

1. **High-res timer** — `timeBeginPeriod(1)` for 1ms sleep accuracy
2. **Interception driver** — Initialize keyboard/mouse device
3. **Capture** — Start screen capture (auto-selects backend)
4. **Bot** — Load command book and routine
5. **Listener** — Start hotkey listener
6. **Notifier** — Start event monitor
7. **GUI** — Enter tkinter main loop (blocks)

Cleanup on exit (via `atexit`):
- `interception.destroy_context()` — release driver
- `timeEndPeriod(1)` — restore timer resolution
- Keyboard hook cleanup

### State Sharing

All modules share state through `src/common/config.py`:

```python
# Global references set during startup
config.bot = Bot()
config.capture = Capture()
config.listener = Listener()
config.gui = GUI()
config.routine = Routine()

# Shared state
config.player_pos = (0.0, 0.0)      # Current player position (relative)
config.capture.frame = None           # Latest capture frame (numpy array)
config.enabled = False                # Bot running flag
config.layout = Layout()             # Platform graph
```

### State Change Notifications (Observer Pattern)

`BotStateManager` uses the observer pattern to decouple state changes from
specific modules. Any module can subscribe to state change notifications
without creating import dependencies:

```python
# Subscribe (e.g., in GUI init):
config.state_manager.add_listener(self.on_state_changed)

# Unsubscribe when no longer needed:
config.state_manager.remove_listener(self.on_state_changed)

# Callback signature:
def on_state_changed(new_state: BotState):
    ...
```

The GUI status panel subscribes during `Status.__init__()` to update the
displayed bot state. Other modules can subscribe without modifying
`bot_state.py`.

## Bot Module

`src/modules/bot.py` — The main execution engine:

### Main Loop

```
Bot._main()
  └── while True:
      ├── Check BotState (only run if ENABLED)
      ├── Execute current routine point
      │   ├── Move to point (if adjust=True)
      │   ├── Execute point's commands
      │   └── Advance to next point
      ├── Check for rune (solve if found)
      └── Sleep (adaptive)
```

### Rune Solving

When Notifier detects a rune, Bot navigates to it and calls `solve_rune()`:

1. Release all keys and mobbing keys
2. Navigate to rune position via Adjust
3. Interact with rune (`press(Key.INTERACT)`)
4. Call `solve_rune()` (API or local backend)
5. Press detected arrow sequence
6. Resume routine

### Configuration

```python
class Bot(Configurable):
    DEFAULT_CONFIG = {
        'Interact': 'g',
        'Feed pet': '\\',
        'Change Channel': '`'
    }
```

## Listener Module

`src/modules/listener.py` — Hotkey detection and user input handling:

### Default Hotkeys

| Key | Action |
|-----|--------|
| F10 | Start/stop bot |
| F6 | Reload routine |
| F7 | Record position |
| F8 | Store pets |
| F9 | Retrieve pets |
| F5 | Travel and start |
| F4 | Swap next character |
| F3 | Login |

Uses `key_state.is_pressed()` (Win32 `GetAsyncKeyState`) for polling — no background hooks.

### Restricted Key Handling

Some hotkeys have a `BLOCK_DELAY` (1 second) cooldown to prevent accidental double-presses. The `restricted_pressed()` method enforces this.

## Notifier Module

`src/modules/notifier.py` — Continuous game state monitoring:

### Monitored Events

| Event | Detection | Response |
|-------|-----------|----------|
| **Death** | `REVIVE_TEMPLATE` match | Enter REVIVING state, handle revival dialog |
| **Black screen** | Frame darkness analysis | Wait for recovery, re-login if persistent |
| **Login screen** | Login UI detection | Trigger login flow |
| **Other players** | Minimap color filter + template | Auto channel change |
| **Rune appeared** | Minimap color filter + template | Alert bot, set `rune_pos` |
| **Max meso** | `MAX_MESO` template | Handle meso cap |
| **Ardent popup** | `ARDENT_TEMPLATE` match | Handle Ardentmill event |
| **End chat** | `END_CHAT_TEMPLATE` / dHash | Dismiss chat dialog |
| **Unable CC** | `UNABLE_CC_TEMPLATE` / dHash | Handle channel change failure |
| **Server disconnect** | Login screen during active state | Trigger re-login |

### Audio Alerts

`_AudioPlayer` class using `miniaudio` (replaced pygame):

```python
class _AudioPlayer:
    def __init__(self):
        self._device = None
        self._volume = 0.5
    
    def load(self, path):   # Load MP3/WAV/OGG
    def play(self):         # Play loaded audio
    def stop(self):         # Stop playback
    def set_volume(self, v): # 0.0–1.0
```

Alert sounds stored in `assets/alerts/`. Uses miniaudio's background playback thread — no SDL dependency.

### Frame Safety

The main loop copies each frame before processing (`frame.copy()`) to avoid race conditions with the capture thread updating the shared `config.capture.frame` array. The `cv2.cvtColor` call is wrapped in a `try/except cv2.error` guard so a single corrupted frame skips the iteration rather than crashing the thread.

Non-priority handler calls (scheduled tasks, UI cleanup, player detection, rune detection) are wrapped in a `try/except` safety net so a single handler error is logged and skipped rather than killing the notifier thread. Minimap validity is checked before color filtering to guard against empty or wrong-format crops after revive.

### Black Screen Recovery

`wait_black_screen()` detects prolonged dark frames and handles recovery:
- Grace period after state transitions (ARDENT, CASH_SHOP, REVIVING) prevents false positives
- Previous state tracking via `BotStateManager.should_check_black_screen()`
- Persistent black screen triggers re-login flow

When the black screen ends and the game is no longer in-game (no world map icon), `_handle_possible_disconnect()` runs:
1. Cursor safety is handled internally by the `LoginScreen` detection methods (via `ScreenInterface.detect_template` and `is_active`)
2. Checks for the **disconnected dialog** first — if present, dismisses it with ESC before proceeding
3. Checks for the **login screen** (via `login_screen.is_active()`) — if found, sets state to `LOGIN` and alerts
4. Retries both checks after a short delay if neither is detected on the first pass
5. If neither login screen nor in-game state is found, alerts for unknown state

**Exposed Dialog Handling** — After town warp recovery, notifier waits 10 seconds then performs up to 5 retries (3-second intervals) to detect the exposed dialog. If found, dismisses with Enter key. This extends detection time to ~25 seconds total, accommodating slower UI rendering in some scenarios.

### Character Swap Scheduling

Notifier coordinates character swap scheduling via `src/game/scheduler.py` and `src/game/character_swap.py`, enabling automated rotation between characters.

## Timing System

`src/common/timing.py` provides fixed timing constants for input/UI delays. All systems use the same values for consistent, reproducible behavior.

### `adaptive_sleep()`

Sleeps for the specified duration (no scaling):

```python
def adaptive_sleep(base_seconds):
    time.sleep(base_seconds)
```

### Timing Keys

Common timing values retrieved via `timing.get()`:

| Key | Value | Purpose |
|-----|-------|---------|
| `input_registration` | 50ms | Delay for game to register input |
| `position_update` | 30ms | Time for position to update after movement |
| `frame_stabilize` | 100ms | Wait for frame to stabilize |

## Key Files

| File | Purpose |
|------|---------|
| [src/modules/bot.py](../src/modules/bot.py) | Main bot loop, routine execution, rune solving coordination |
| [src/modules/capture.py](../src/modules/capture.py) | Screen capture, minimap detection, player tracking |
| [src/modules/listener.py](../src/modules/listener.py) | Hotkey detection, user input routing |
| [src/modules/notifier.py](../src/modules/notifier.py) | Event monitoring, death/rune/player detection, audio alerts |
| [src/modules/rune_solver.py](../src/modules/rune_solver.py) | Rune solving backends (API + local CV) |
| [src/modules/gui.py](../src/modules/gui.py) | GUI main loop initialization |
| [src/common/timing.py](../src/common/timing.py) | Fixed timing constants, `adaptive_sleep()`, timing keys |
| [src/common/bot_state.py](../src/common/bot_state.py) | `BotState` enum, `BotStateManager` |
| [src/common/config.py](../src/common/config.py) | Shared state namespace |
| [main.py](../main.py) | Startup sequence, timer setup, cleanup |
