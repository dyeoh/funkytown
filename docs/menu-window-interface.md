# Menu/Window Interface System

This document describes the architecture for a unified menu and window management system that adapts to different game states.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Cursor Safety](#cursor-safety)
4. [Window Interface](#window-interface)
5. [Controllers](#controllers)
   - [Ardent](#ardent)
   - [GameMenu](#gamemenu)
   - [CashShop](#cashshop)
   - [GamePin](#gamepin)
   - [TownMenu](#townmenu)
6. [Security GUI Settings](#security-gui-settings)
7. [Usage Examples](#usage-examples)

---

## Overview

### Problem

Previously, menu/window detection and interaction was scattered across multiple modules:
- `src/modules/storage.py` - Storage window handling
- `src/modules/dailies.py` - Daily gift handling
- Various template matching calls throughout the codebase

This led to:
- Duplicated detection logic
- Inconsistent error handling
- No centralized state tracking
- Cursor covering UI elements causing false negatives
- Difficult to extend for new windows

### Solution

Created a **Window Interface System** in `src/game/windows/` that:
1. **Manages window lifecycle** (open, close, detect)
2. **Handles cursor safety** (move cursor before detection)
3. **Provides consistent API** for all window interactions
4. **Enforces state rules** via `VALID_STATES` per window

---

## Architecture

### File Structure

```
src/game/windows/
├── __init__.py         # WindowInterface ABC, CursorSafety, base classes
├── ardent.py           # Ardent — Ardentmill travel
├── game_menu.py        # GameMenu — ESC menu
├── cash_shop.py        # CashShop — pet storage via Cash Shop
├── game_pin.py         # GamePin — 2nd password PIN entry
└── town_menu.py        # TownMenu — town sidebar (storage, shop, etc.)
```

### Component Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    CursorSafety                              │
│  - move_cursor_safe(corner)                                 │
│  - get_safe_position(corner) → (x, y)                       │
│  - Prevents cursor from covering UI during detection        │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    WindowInterface (ABC)                     │
│  - is_open() → bool                                         │
│  - open(timeout, max_attempts) → bool                       │
│  - close(timeout, max_attempts) → bool                      │
│  - wait_until_open(timeout) → bool                          │
│  - wait_until_closed(timeout) → bool                        │
│  - detect_template(template) → DetectionResult              │
│  - click_template(template) → bool                          │
└─────────────────────────────────────────────────────────────┘
          │              │              │             │
          ▼              ▼              ▼             ▼
     ┌────────┐   ┌──────────┐   ┌─────────┐   ┌──────────┐
     │ Ardent │   │ GameMenu │   │CashShop │   │ GamePin  │
     └────────┘   └──────────┘   └─────────┘   └──────────┘
                                                     │
                                                ┌──────────┐
                                                │ TownMenu │
                                                └──────────┘
```

### Enums and Data Classes

```python
class WindowState(Enum):
    UNKNOWN = auto()     # State cannot be determined
    CLOSED = auto()      # Window is definitely closed
    OPENING = auto()     # Window is in transition to open
    OPEN = auto()        # Window is definitely open
    CLOSING = auto()     # Window is in transition to close
    BLOCKED = auto()     # Window cannot be opened (wrong bot state)

# GameContext has been removed — replaced by VALID_STATES on each window.
# BotState (in src/common/bot_state.py) is the single source of truth.

@dataclass
class DetectionResult:
    found: bool
    position: Optional[Tuple[int, int]] = None
    confidence: float = 0.0
    template_name: str = ""
```

---

## Cursor Safety

The cursor can cover UI elements during template detection, causing false negatives. The `CursorSafety` class handles this automatically.

### How It Works

1. Before any template detection, move cursor to a "safe" corner of the screen
2. Wait brief moment for position to register
3. Perform detection
4. Cursor can be moved back if needed

### Safe Positions

```python
SAFE_CORNERS = {
    'top_left': (50, 50),           # 50px from top-left
    'top_right': (-50, 50),         # 50px from top-right
    'bottom_left': (50, -50),       # 50px from bottom-left
    'bottom_right': (-50, -50),     # 50px from bottom-right
    'center': (0.5, 0.5),           # Center of window (fractions)
}
```

### Usage

```python
from src.game.windows import CursorSafety

# Move cursor to safe position
CursorSafety.move_cursor_safe('top_left')

# Get position without moving
pos = CursorSafety.get_safe_position('top_right')

# WindowInterface uses this automatically in detect_template()
result = window.detect_template(template, move_cursor_safe=True)
```

---

## Window Interface

All windows inherit from `WindowInterface` ABC and must implement:

### Required Methods

```python
@abstractmethod
def _detect_open(self) -> DetectionResult:
    """Detect if window is currently open."""
    pass

@abstractmethod
def _do_open(self) -> bool:
    """Perform actions to open this window."""
    pass

@abstractmethod
def _do_close(self) -> bool:
    """Perform actions to close this window."""
    pass
```

Each window also declares a class variable:

```python
# Which bot states allow this window to operate
VALID_STATES: FrozenSet[BotState] = frozenset()  # empty = no restriction
```

The base class `_check_state()` method enforces this before `open()` proceeds.

### Provided Methods

The base class provides these ready-to-use methods:

- `is_open(use_cache=True)` - Check if window is open
- `open(timeout, max_attempts)` - Open with verification and retries
- `close(timeout, max_attempts)` - Close with verification and retries
- `wait_until_open(timeout)` - Block until window opens
- `wait_until_closed(timeout)` - Block until window closes
- `detect_template(template)` - Helper for template matching with cursor safety
- `click_template(template)` - Find and click a template

---

## Controllers

### Ardent

**File:** `src/game/windows/ardent.py`  
**Singleton:** `ardent`  
**Valid States:** `{BotState.ENABLED, BotState.ARDENT}`

The `Ardent` controller manages travel to/from Ardentmill for crafting visits.

#### Templates

Located in `assets/ui/game/window/ardent/`:
- `ardent.png` — travel button
- `ardent-okay.png` — confirmation OK button

#### Methods

```python
from src.game.windows import ardent

ardent.is_open()              # Is menu visible?
ardent.should_visit()         # Time for a visit?
ardent.visit_ardent()         # Full round-trip visit
ardent.travel_to_ardent()     # One-way trip to Ardentmill
ardent.return_from_ardent()   # Return to previous map
ardent.ensure_closed()        # Close if open (safe to call anytime)
ardent.reset_timer()          # Reset visit timer
```

---

### GameMenu

**File:** `src/game/windows/game_menu.py`  
**Singleton:** `game_menu`  
**Valid States:** `{BotState.IDLE, BotState.ENABLED}`

The `GameMenu` controller manages the in-game ESC menu (adventure, settings, etc.).

#### Methods

```python
from src.game.windows import game_menu

game_menu.is_open()
game_menu.open()
game_menu.close()
```

---

### CashShop

**File:** `src/game/windows/cash_shop.py`  
**Singleton:** `cash_shop`  
**Valid States:** `{BotState.IDLE, BotState.ENABLED}`

The `CashShop` controller manages Cash Shop interactions (pet storage, retrieve).

#### Methods

```python
from src.game.windows import cash_shop

cash_shop.store_pets()        # Store pets in Cash Shop
cash_shop.retrieve_pets()     # Retrieve pets from Cash Shop
```

---

### GamePin

**File:** `src/game/windows/game_pin.py`  
**Singleton:** `game_pin`  
**Valid States:** `{BotState.IDLE}`

The `GamePin` controller handles 2nd password (PIN) entry dialogs. It replaces the old `src/modules/enter_pin.py` module with a full WindowInterface implementation.

#### Features

- **Full keyboard support** — digits (0-9), lowercase (a-z), uppercase (A-Z) via template matching
- **Same-key click optimization** — caches `_last_char` and `_last_click_pos` to skip re-detection when entering repeated characters
- **Pixel-diff verification** — captures the input field ROI before and after each click to confirm the keystroke registered
- **Case state tracking** — tracks `_is_uppercase` and only toggles the case key when switching between lower/upper
- **Timeout/retry logic** — bounded retries per key (`_MAX_KEY_RETRIES=3`), dialog timeout (`_DIALOG_TIMEOUT=10s`)
- **PIN source** — reads from `config.pin` (GUI Security settings), falls back to `2ND_PASSWORD` env var

#### Templates

Located in `assets/ui/game/window/pin/`:
- `password_header.png` — dialog header for detection
- `ok_button.png` — submit button
- `key_case.png` — case toggle key
- `key_backspace.png` — backspace key
- `key_0.png` … `key_9.png` — digit keys
- `key_a.png` … `key_z.png` — lowercase letter keys
- `key_A.png` … `key_Z.png` — uppercase letter keys

#### Methods

```python
from src.game.windows import game_pin

# Enter PIN (reads from config.pin or env var)
game_pin.enter_pin()

# Enter a specific PIN
game_pin.enter_pin(pin='mypin123')

# Wait for the PIN dialog to appear
game_pin.wait_for_dialog(timeout=10.0)
```

#### Consumers

- `src/modules/character_swap.py` — calls `game_pin.enter_pin()` after character selection
- `src/modules/storage.py` — calls `game_pin.enter_pin()` after opening storage

---

### TownMenu

**File:** `src/game/windows/town_menu.py`  
**Singleton:** `town_menu`  
**Valid States:** `{BotState.IDLE}`

The `TownMenu` controller manages the town sidebar menu (the expandable panel with Storage, Shop, etc.). It replaces manual expand-arrow + icon clicking in `storage.py`.

#### Features

- **Sidebar detection** — detects whether the sidebar is open by looking for `STORAGE_ICON`
- **Toggle open/close** — clicks `EXPAND_ARROW` to toggle the sidebar
- **`click_storage()`** — convenience method that opens sidebar and clicks Storage icon
- **`is_in_town()`** — checks if the expand arrow is visible (indicates the player is in a town map)

#### Templates

Located in `assets/ui/game/`:
- `town_menu_expand.png` — expand arrow
- `storage_icon.png` — storage icon in sidebar

#### Methods

```python
from src.game.windows import town_menu

# Check if in a town map
if town_menu.is_in_town():
    # Open storage via town sidebar
    town_menu.click_storage()

# Manual sidebar control
town_menu.open()
town_menu.close()
town_menu.is_open()
```

#### Consumers

- `src/modules/storage.py` — uses `town_menu.click_storage()` instead of manual template matching

---

## Security GUI Settings

**File:** `src/gui/settings/security.py`

A `Security` LabelFrame widget added to the Settings tab for configuring the 2nd password (PIN) used by `GamePin`.

### Features

- **Masked PIN entry** — displays `•` characters by default
- **Show/Hide toggle** — button to reveal/hide the PIN
- **Persistent storage** — saves to config file via `SecuritySettings(Configurable)`
- **Env var migration** — falls back to `2ND_PASSWORD` env var if no saved config exists
- **Auto-publish** — sets `config.pin` on init and on save

### Location in GUI

Settings tab → left column: KeyBindings → Pets → **Security** → Automation → Devices

---

## Usage Examples

### Basic Window Detection

```python
from src.game.windows import ardent

if ardent.is_open():
    print("Ardent menu is showing")
    ardent.close()
```

### Opening a Window

```python
if ardent.open():
    print("Menu opened successfully")
else:
    print("Failed to open menu")

# Custom timeout
if ardent.open(timeout=5.0, max_attempts=5):
    pass
```

### Full Ardent Visit

```python
from src.game.windows import ardent

if ardent.should_visit():
    if ardent.visit_ardent():
        print("Visit complete!")
```

### PIN Entry

```python
from src.game.windows import game_pin

# Waits for dialog, enters PIN, clicks OK
if game_pin.enter_pin():
    print("PIN entered successfully")
```

### Town Storage

```python
from src.game.windows import town_menu

if town_menu.is_in_town():
    if town_menu.click_storage():
        print("Storage opened")
```

### Using Cursor Safety Directly

```python
from src.game.windows import CursorSafety

CursorSafety.move_cursor_safe('top_left')
time.sleep(0.05)
matches = utils.multi_match(frame, template)
```

---

## Implementation Template

```python
from src.game.windows import WindowInterface, WindowState, DetectionResult
from src.common.bot_state import BotState

class MyWindow(WindowInterface):
    VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED})

    def __init__(self):
        super().__init__(name="MyWindow")
        self.template = load_template('ui/game/window/mywindow/header.png')
    
    def _detect_open(self) -> DetectionResult:
        return self.detect_template(self.template, threshold=0.8)
    
    def _do_open(self) -> bool:
        operational_press('m', 1)
        return True
    
    def _do_close(self) -> bool:
        press('esc', 1)
        return True

# Singleton
my_window = MyWindow()
```

---

## Migration Guide

### Renamed Controllers (from previous release)

| Old File | Old Class | Old Singleton | New File | New Class | New Singleton |
|----------|-----------|---------------|----------|-----------|---------------|
| `ardent_window.py` | `ArdentWindow` | `ardent_window` | `ardent.py` | `Ardent` | `ardent` |
| `game_menu_window.py` | `GameMenuWindow` | `game_menu_window` | `game_menu.py` | `GameMenu` | `game_menu` |
| `cash_shop_window.py` | `CashShopWindow` | `cash_shop_window` | `cash_shop.py` | `CashShop` | `cash_shop` |

### PIN Entry Migration

The old `src/modules/enter_pin.py` module has been removed. Use `GamePin` instead:

```python
# Old
from src.modules.enter_pin import enter_pin
enter_pin()

# New
from src.game.windows import game_pin
game_pin.enter_pin()
```

### Storage Interaction Migration

Manual town menu interaction has been replaced by `TownMenu`:

```python
# Old (in storage.py) — manual expand arrow + storage icon clicking
expand = utils.multi_match(frame, EXPAND_ARROW)
if expand:
    operational_click(expand[0])
    time.sleep(1)
    storage = utils.multi_match(frame, STORAGE_ICON)
    if storage:
        operational_click(storage[0])

# New
from src.game.windows import town_menu
town_menu.click_storage()
```

### Key Differences from Old Patterns

1. **Cursor safety is automatic** — no more false negatives from cursor position
2. **State tracking** — windows know if they're OPEN, CLOSED, OPENING, etc.
3. **Retries built-in** — `open()` and `close()` handle retries automatically
4. **Verification** — actions are verified (e.g., open waits until window appears)
5. **Revival safety** — Ardent is automatically closed during revival
6. **State awareness** — `should_visit()` checks bot state (won't trigger during revival)

---

## Changelog

- **2026-02-09**: Renamed controllers, added GamePin and TownMenu
  - Renamed: `ArdentWindow → Ardent`, `GameMenuWindow → GameMenu`, `CashShopWindow → CashShop`
  - Renamed files: `ardent_window.py → ardent.py`, etc.
  - Added `GamePin` controller for 2nd password entry (replaces `enter_pin.py`)
  - Added `TownMenu` controller for town sidebar interaction
  - Added `Security` GUI settings panel for PIN configuration
  - Simplified `storage.py` to use `TownMenu.click_storage()`
  - Deleted `src/modules/enter_pin.py`

- **2026-02-07**: Removed deprecated `src/modules/ardent.py`
  - All ardent functionality now in `ArdentWindow`
  - Replaced hardcoded sleeps with adaptive timing
  - Uses `wait_with_timeout()` for polling loops

- **2026-02-05**: Added revival safety and ensure_closed()
  - Added `ensure_closed()` method to safely close stray windows
  - `should_visit()` now checks bot state (won't trigger during REVIVING)
  - Updated `notifier.py` to use `ardent_window.ensure_closed()` during revival

- **2026-02-05**: Initial implementation  
  - Created `WindowInterface` ABC with cursor safety
  - Created `ArdentWindow` implementation
  - Added `CursorSafety` utility class
  - Assets moved to `assets/ui/game/window/ardent/`
