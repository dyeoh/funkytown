# Game Interfaces

## Overview

The game interface system (`src/game/`) provides controllers for in-game UI elements: menus, popups, dialogs, and full-screen interfaces. All controllers inherit from `WindowInterface` or `ScreenInterface` and enforce state validation, cursor safety, and consistent open/close patterns.

## Architecture

### Interface Hierarchy

```
UIInterface (ABC)
├── WindowInterface     — Popup/overlay windows (ESC menu, storage, PIN, etc.)
└── ScreenInterface     — Full-screen interfaces (Cash Shop)
```

**Base class** (`src/common/ui_interfaces.py`):
- `UIInterface` — Abstract base defining `open()`, `close()`, `is_open()`, detection, state validation
- `WindowInterface` — For in-game popup windows. Opens via hotkey or click, closes via click/ESC
- `ScreenInterface` — For full-screen transitions. Handles loading screens and state changes

### State Validation

Each controller declares `VALID_STATES` — a set of `BotState` values where it can be activated. The base class enforces this in `open()`:

```python
class Ardent(WindowInterface):
    VALID_STATES = {BotState.ENABLED}

class CashShop(ScreenInterface):
    VALID_STATES = {BotState.IDLE, BotState.ENABLED}

class GamePin(WindowInterface):
    VALID_STATES = {BotState.LOGIN_CHARACTER_SELECT, BotState.IDLE, BotState.ENABLED}
```

If the current `BotState` is not in `VALID_STATES`, `open()` returns `False` immediately.

### CursorSafety

Before template-matching detection, `CursorSafety` moves the cursor out of the detection ROI to prevent the cursor from occluding UI elements:

```python
class CursorSafety:
    @staticmethod
    def move_cursor_away(roi):
        # Move cursor to a safe position outside the ROI
        # Uses smooth_cursor for human-like movement
```

### WindowState

```python
class WindowState(Enum):
    UNKNOWN = auto()    # State cannot be determined
    CLOSED = auto()     # Window is definitely closed
    OPENING = auto()    # Transition to open
    OPEN = auto()       # Window is open
    CLOSING = auto()    # Transition to close
    BLOCKED = auto()    # Cannot open (wrong game state)
```

## Controllers

### Game Controllers (src/game/)

| Controller | Type | VALID_STATES | Purpose |
|------------|------|-------------|---------|
| `Ardent` | Window | ENABLED | Ardentmill crafting town travel |
| `GameMenu` | Window | IDLE, ENABLED | ESC / hamburger menu |
| `CashShop` | Screen | IDLE, ENABLED | Cash Shop (full-screen transition) |
| `GamePin` | Window | LOGIN_CHARACTER_SELECT, IDLE, ENABLED | 2nd password PIN entry |
| `Storage` | Window | IDLE, ENABLED | Storage UI access |
| `TownMenu` | Window | IDLE, ENABLED | Town sidebar (storage, etc.) |
| `WorldMap` | Window | IDLE, ENABLED | World map bookmark travel (two templates: icon for open/close detection, header for click positioning) |
| `GameGuide` | Window | IDLE, ENABLED | Game guide / helper UI |
| `CharacterSwap` | Window | IDLE, ENABLED | Character swap menu |
| `Scheduler` | Window | IDLE, ENABLED | Dailies / scheduler |

### Login Controllers (src/login/)

| Controller | Purpose |
|------------|---------|
| `LoginScreen` | Username/password entry, "Login" button |
| `LoginOtp` | OTP code entry (TOTP via `pyotp`) |
| `ChannelSelector` | World/channel selection grid |
| `CharacterSelect` | Character selection screen |
| `LoginFlow` | Orchestrator: LOGIN → OTP → CHANNEL → CHARACTER → IDLE |

### Login State Flow

```
LOGIN ──► LOGIN_CHANNEL_SELECT ──► LOGIN_CHARACTER_SELECT ──► IDLE
  │              │                        │
  │         (select channel)         (select char + PIN)
  │              │                        │
  └──── LoginScreen ────► ChannelSelector ────► CharacterSelect ────► In-Game
              │
         LoginOtp (if OTP enabled)
```

### PIN Entry

`GamePin` (`src/game/game_pin.py`) delegates key entry to the shared `PinKeyboard` (`src/common/pin_keyboard.py`):
- Detects each key position via template matching against `assets/pin/` templates
- Clicks keys in sequence with pixel-diff verification on the input field ROI
- **Same-key caching**: Consecutive identical characters (case-insensitive) reuse the cached click position, skipping template matching
- **Cursor safety**: Cursor is moved away after every click (success or failure) so it doesn't obstruct subsequent template matches
- **Case toggle preservation**: Toggling CASE preserves the cached position since key locations don't change
- Shared between login flow (character select) and in-game (storage, trade)

## How It Works

### Open/Close Pattern

```python
# All controllers follow this pattern:
controller.open()
  ├── Check VALID_STATES (abort if wrong state)
  ├── CursorSafety.move_cursor_away(detection_roi)
  ├── Detect current state (template match)
  ├── If closed: press hotkey or click to open
  ├── Wait for open confirmation (template match with timeout)
  └── Return True/False

controller.close()
  ├── If not open: return
  ├── Press ESC or click close button
  ├── Wait for close confirmation
  └── Return True/False
```

### Click Verification

Critical UI clicks use `verified_interception_click()` from `src/common/click_verify.py` — captures ROI before and after click, computes pixel-change MAD (Mean Absolute Difference), retries if change is below threshold. This ensures clicks on PIN buttons, menu items, and dialog buttons actually register.

Verified clicks are used for all server-sided interactions where a dropped click causes silent failure:
- **Cash storage**: Filter/category tab clicks and Move to Inventory/Cash Storage buttons
- **Character swap**: Preset slot double-click
- **Pet equip/unequip**: Pet tab clicks and pet slot double-clicks
- **Cash storage items**: Individual item selection in the grid

### Ardent/Revival Race Condition Protection

State changes to ARDENT and REVIVING are protected against race conditions:
- REVIVING state is set atomically before revival actions begin
- ARDENT state is only set if current state hasn't changed during transition
- Server disconnect during ardent/revival is detected and triggers re-login

## Bot State Machine

```python
class BotState(Enum):
    LOGIN = "Login"
    LOGIN_CHANNEL_SELECT = "ChannelSelect"
    LOGIN_CHARACTER_SELECT = "CharacterSelect"
    IDLE = "Idle"
    ENABLED = "Enabled"
    ARDENT = "Ardent"
    IN_CASH_SHOP = "In Cash Shop"
    REVIVING = "Reviving"
    CHANGING_CHANNELS = "Changing Channels"
```

`BotStateManager` (`src/common/bot_state.py`) centralizes state transitions with:
- Previous state tracking for grace periods
- `should_check_black_screen()` — suppresses false positives during/after transitions
- GUI notification on every state change
- Semantic helpers: `can_run_routine()`, `is_in_login_flow()`, `is_active()`

## Configuration

State validation is declarative per controller (VALID_STATES). No external configuration needed.

## Key Files

| File | Purpose |
|------|---------|
| [src/common/ui_interfaces.py](../src/common/ui_interfaces.py) | `WindowInterface`, `ScreenInterface`, `CursorSafety` base classes |
| [src/game/__init__.py](../src/game/__init__.py) | `WindowState` enum, module imports |
| [src/game/ardent.py](../src/game/ardent.py) | Ardentmill travel controller |
| [src/game/cash_shop.py](../src/game/cash_shop.py) | Cash Shop (screen interface) |
| [src/game/game_pin.py](../src/game/game_pin.py) | PIN pad entry (shared login/in-game) |
| [src/game/game_menu.py](../src/game/game_menu.py) | ESC menu controller |
| [src/game/storage.py](../src/game/storage.py) | Storage UI controller |
| [src/game/character_swap.py](../src/game/character_swap.py) | Character swap controller |
| [src/game/scheduler.py](../src/game/scheduler.py) | Dailies scheduling |
| [src/game/world_map.py](../src/game/world_map.py) | World map navigation |
| [src/login/login_flow.py](../src/login/login_flow.py) | Login orchestrator |
| [src/common/bot_state.py](../src/common/bot_state.py) | `BotState` enum, `BotStateManager` |
