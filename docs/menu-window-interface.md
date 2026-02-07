# Menu/Window Interface System

This document describes the architecture for a unified menu and window management system that adapts to different game states.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Cursor Safety](#cursor-safety)
4. [Window Interface](#window-interface)
5. [ArdentWindow Implementation](#ardentwindow-implementation)
6. [Usage Examples](#usage-examples)
7. [Future Windows](#future-windows)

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
├── __init__.py              # WindowInterface ABC, CursorSafety, base classes
├── ardent_window.py         # ArdentWindow implementation
├── game_menu_window.py      # GameMenuWindow (ESC menu)
└── cash_shop_window.py      # CashShopWindow (pet storage)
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
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    ArdentWindow                              │
│  - click_ardent_button() → bool                             │
│  - click_ok_button() → bool                                 │
│  - travel_to_ardent() → bool                                │
│  - return_from_ardent() → bool                              │
│  - visit_ardent() → bool (full sequence)                    │
│  - should_visit() → bool                                    │
└─────────────────────────────────────────────────────────────┘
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

## ArdentWindow Implementation

The `ArdentWindow` class implements the interface for the Ardentmill travel menu.

### Valid States

- `BotState.ENABLED` - Can open while routine is running
- `BotState.ARDENT` - Can open during Ardent visits

### Templates

Located in `assets/ui/game/window/ardent/`:
- `ardent.png` - The travel button
- `ardent-okay.png` - The confirmation OK button

### Features

1. **Detection**: Detects both main menu and confirmation dialog
2. **Travel**: Complete sequence to travel to Ardentmill
3. **Return**: Navigate and teleport back  
4. **Scheduling**: Track visit times with `should_visit()` and `ARDENT_INTERVAL`
5. **State Management**: Integrates with `BotState.ARDENT`

### Methods

```python
# Check state
ardent.is_open()              # Is menu visible?
ardent.is_confirmation_open() # Is OK dialog visible?
ardent.should_visit()         # Time for a visit? (also checks bot state)

# Actions
ardent.open()                 # Open the menu
ardent.close()                # Close the menu
ardent.ensure_closed()        # Close if open (safe to call anytime)
ardent.click_ardent_button()  # Click travel button
ardent.click_ok_button()      # Confirm teleport

# Travel sequences
ardent.travel_to_ardent()     # One-way trip to Ardentmill
ardent.return_from_ardent()   # Return to previous map
ardent.visit_ardent()         # Full round-trip visit

# Timer
ardent.reset_timer()          # Reset visit timer
```

---

## Usage Examples

### Basic Window Detection

```python
from src.game.windows import ArdentWindow

ardent = ArdentWindow()

# Check if open
if ardent.is_open():
    print("Ardent menu is showing")
    ardent.close()  # Close it
```

### Opening a Window

```python
# Open with default timeout and retries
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
from src.game.windows import ardent_window  # Singleton instance

# Check if it's time
if ardent_window.should_visit():
    if ardent_window.visit_ardent():
        print("Visit complete!")
    else:
        print("Visit failed")
```

### Using Cursor Safety Directly

```python
from src.game.windows import CursorSafety

# Before any manual template detection
CursorSafety.move_cursor_safe('top_left')
time.sleep(0.05)

# Now do detection without cursor interference
matches = utils.multi_match(frame, template)
```

---

## Future Windows

Planned window implementations following the same pattern:

### High Priority

| Window | Templates | Context | Notes |
|--------|-----------|---------|-------|
| Storage | `storage_header.png` | IN_GAME_TOWN | Access storage chest |
| Guild | `guild_header.png` | IN_GAME | Guild menu |
| Settings | `settings_icon.png` | IN_GAME | Game settings |

### Lower Priority

| Window | Templates | Context | Notes |
|--------|-----------|---------|-------|
| Cash Shop | `cs_header.png` | CASH_SHOP | Purchase nx |
| Maple Guide | `guide_icon.png` | IN_GAME | Teleport destinations |
| World Map | `worldmap_icon.png` | IN_GAME | Navigation |

### Implementation Template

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
        operational_press('m', 1)  # Hotkey to open
        return True
    
    def _do_close(self) -> bool:
        press('esc', 1)
        return True
```

---

## Migration Guide

### Ardent Window Usage

The old `ArdentManager` in `src/modules/ardent.py` has been removed. Use `ArdentWindow` instead:

```python
from src.game.windows import ardent_window

ardent_window.visit_ardent()
```

### Key Differences

1. **Cursor safety is automatic** - No more false negatives from cursor position
2. **State tracking** - Window knows if it's OPEN, CLOSED, OPENING, etc.
3. **Retries built-in** - `open()` and `close()` handle retries automatically
4. **Verification** - Actions are verified (e.g., open waits until window appears)
5. **Revival safety** - Ardent window is automatically closed during revival
6. **State awareness** - `should_visit()` checks bot state (won't trigger during revival)

---

## Changelog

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
