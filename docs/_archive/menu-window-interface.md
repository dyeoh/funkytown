# Game Interface System

This document describes the architecture for a unified game controller system that provides consistent lifecycle management, state validation, and template detection for all in-game UI interactions.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Cursor Safety](#cursor-safety)
4. [GameInterface](#gameinterface)
5. [Controllers](#controllers)
   - [Ardent](#ardent)
   - [GameMenu](#gamemenu)
   - [CashShop](#cashshop)
   - [GamePin](#gamepin)
   - [TownMenu](#townmenu)
   - [CharacterSwap](#characterswap)
   - [Storage](#storage)
   - [Dailies](#dailies)
6. [Security GUI Settings](#security-gui-settings)
7. [Usage Examples](#usage-examples)

---

## Overview

### Problem

Previously, game UI interaction was scattered across multiple modules:
- `src/modules/storage.py` — manual template matching for town menu + storage
- `src/modules/dailies.py` — raw `cv2.imread` + `interception.move_to` calls
- `src/modules/character_swap.py` — manual dialog handling
- `src/modules/enter_pin.py` — infinite loops, only 3 key templates

This led to:
- Duplicated detection and retry logic
- Inconsistent error handling and template loading
- No centralized state tracking
- Cursor covering UI elements causing false negatives
- No state validation (could open dialogs in wrong bot state)

### Solution

Created a **Game Interface System** in `src/game/` that:
1. **Manages controller lifecycle** (open, close, detect) via `GameInterface` ABC
2. **Handles cursor safety** (move cursor before detection)
3. **Provides consistent API** for all game interactions
4. **Enforces state rules** via `VALID_STATES` per controller
5. **Uses `load_template()`** consistently for all template loading

---

## Architecture

### File Structure

```
src/game/
├── __init__.py           # GameInterface ABC, CursorSafety, WindowState, exports
├── ardent.py             # Ardent — Ardentmill travel
├── game_menu.py          # GameMenu — ESC menu
├── cash_shop.py          # CashShop — pet storage via Cash Shop
├── game_pin.py           # GamePin — 2nd password PIN entry
├── town_menu.py          # TownMenu — town sidebar (storage, shop, etc.)
├── character_swap.py     # CharacterSwap — preset switching
├── storage.py            # Storage — meso storage
└── dailies.py            # Dailies — scheduler, daily gift, union coins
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
│                    GameInterface (ABC)                       │
│  - is_open() → bool                                         │
│  - open(timeout, max_attempts) → bool                       │
│  - close(timeout, max_attempts) → bool                      │
│  - wait_until_open(timeout) → bool                          │
│  - wait_until_closed(timeout) → bool                        │
│  - detect_template(template) → DetectionResult              │
│  - click_template(template) → bool                          │
└─────────────────────────────────────────────────────────────┘
     │         │         │         │         │         │
     ▼         ▼         ▼         ▼         ▼         ▼
 Ardent   GameMenu  CashShop   GamePin  TownMenu  CharacterSwap
                                                   Storage
                                                   Dailies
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

@dataclass
class DetectionResult:
    found: bool
    position: Optional[Tuple[int, int]] = None
    confidence: float = 0.0
    template_name: str = ""
```

---

## Cursor Safety

The cursor can cover UI elements during template detection, causing false negatives. `CursorSafety` handles this automatically.

### How It Works

1. Before any template detection, move cursor to a "safe" corner of the screen
2. Wait brief moment for position to register
3. Perform detection

### Safe Positions

```python
SAFE_CORNERS = {
    'top_left': (50, 50),
    'top_right': (-50, 50),
    'bottom_left': (50, -50),
    'bottom_right': (-50, -50),
    'center': (0.5, 0.5),
}
```

### Usage

```python
from src.game import CursorSafety

CursorSafety.move_cursor_safe('top_left')

# GameInterface uses this automatically in detect_template()
result = controller.detect_template(template, move_cursor_safe=True)
```

---

## GameInterface

All controllers inherit from `GameInterface` ABC and must implement:

### Required Methods

```python
@abstractmethod
def _detect_open(self) -> DetectionResult:
    """Detect if window/UI is currently visible."""

@abstractmethod
def _do_open(self) -> bool:
    """Perform actions to open/activate this controller."""

@abstractmethod
def _do_close(self) -> bool:
    """Perform actions to close/deactivate this controller."""
```

### Required Class Variable

```python
VALID_STATES: FrozenSet[BotState] = frozenset()  # empty = no restriction
```

### Provided Methods

- `is_open(use_cache=True)` — Check if window is open
- `open(timeout, max_attempts)` — Open with verification and retries
- `close(timeout, max_attempts)` — Close with verification and retries
- `wait_until_open(timeout)` — Block until window opens
- `wait_until_closed(timeout)` — Block until window closes
- `detect_template(template)` — Template matching with cursor safety
- `click_template(template)` — Find and click a template

---

## Controllers

### Ardent

**File:** `src/game/ardent.py`  
**Singleton:** `ardent`  
**Valid States:** `{BotState.ENABLED, BotState.ARDENT}`

Manages travel to/from Ardentmill for crafting visits.

```python
from src.game import ardent

ardent.should_visit()         # Time for a visit?
ardent.visit_ardent()         # Full round-trip visit
ardent.ensure_closed()        # Close if open (safe to call anytime)
ardent.reset_timer()          # Reset visit timer
```

---

### GameMenu

**File:** `src/game/game_menu.py`  
**Singleton:** `game_menu`  
**Valid States:** `{BotState.IDLE, BotState.ENABLED}`

Manages the in-game ESC menu.

```python
from src.game import game_menu

game_menu.open()
game_menu.click_change_character()
game_menu.click_daily_gift()
game_menu.click_maple_union()
```

---

### CashShop

**File:** `src/game/cash_shop.py`  
**Singleton:** `cash_shop`  
**Valid States:** `{BotState.IDLE}`

Manages Cash Shop interactions (pet storage/retrieve).

All grid interactions (selecting items, equipping/unequipping pets) use
`_SERVER_DELAY` (1.2s) after each click because the Cash Shop UI is fully
server-sided. Navigation clicks also use server delays unless the result
is confirmed by template detection. The `_MOVE_DELAY` (0.6s) is applied
before every click to ensure the cursor position registers server-side.

```python
from src.game import cash_shop

cash_shop.store_pets()
cash_shop.retrieve_pets()
```

---

### GamePin

**File:** `src/game/game_pin.py`  
**Keyboard:** `src/common/pin_keyboard.py`  
**Assets:** `assets/pin/`  
**Singleton:** `game_pin`  
**Valid States:** `{BotState.IDLE, BotState.LOGIN_CHARACTER_SELECT}`

Handles 2nd password (PIN) entry dialogs. The keyboard logic (key finding,
clicking, CASE toggling, verification) lives in the shared `PinKeyboard`
class so it works across both login and in-game contexts. The only
difference between contexts is the CASE toggle button visual — both
variants are loaded and tried automatically.

**Features:**
- Full keyboard support (digits 0-9, letters a-z/A-Z)
- Multi-variant CASE toggle (login vs in-game buttons)
- Same-key click optimization (caches last click position)
- Pixel-diff verification (confirms keystroke registered)
- Bounded retries and timeouts

```python
from src.game import game_pin

game_pin.enter_pin()                # Uses config.pin or env var
game_pin.enter_pin(pin='mypin')     # Explicit PIN
game_pin.wait_for_dialog(timeout=10)
```

**Consumers:** LoginFlow, CharacterSwap, Storage

---

### TownMenu

**File:** `src/game/town_menu.py`  
**Singleton:** `town_menu`  
**Valid States:** `{BotState.IDLE}`

Manages the town sidebar menu (expandable panel with Storage, Shop, etc.).

```python
from src.game import town_menu

town_menu.is_in_town()      # Check if in a town map
town_menu.click_storage()   # Open sidebar + click Storage icon
```

**Consumers:** Storage, Notifier (town detection after black screen)

---

### CharacterSwap

**File:** `src/game/character_swap.py`  
**Singleton:** `character_swap`  
**Valid States:** `{BotState.IDLE}`

Handles character preset switching via the Change Character dialog. Replaces old `src/modules/character_swap.py`.

```python
from src.game import character_swap

character_swap.swap_character()   # Next available preset (round-robin)
character_swap.swap_to_first()    # Swap back to preset 1
```

**Uses:** GameMenu (to open Change Character), GamePin (to enter PIN after swap)

---

### Storage

**File:** `src/game/storage.py`  
**Singleton:** `storage`  
**Valid States:** `{BotState.IDLE}`

Manages meso storage interaction. Replaces old `src/modules/storage.py`.

```python
from src.game import storage

storage.store_meso()  # Open storage + store mesos
```

**Uses:** TownMenu (to open Storage sidebar), GamePin (to enter PIN)

---

### Scheduler

**File:** `src/game/scheduler.py`  
**Singleton:** `dailies`  
**Valid States:** `{BotState.IDLE}`

Automates daily tasks: scheduler, daily gift, union coins. Replaces old `src/modules/dailies.py`.

```python
from src.game import dailies

dailies.start_dailies()         # Open scheduler + start daily tasks
dailies.complete_dailies()      # Complete scheduler + claim daily gift
dailies.collect_union_coins()   # Open union + collect coins
```

**Uses:** GameMenu (to open Daily Gift and Maple Union)

---

## Security GUI Settings

**File:** `src/gui/settings/security.py`

A `Security` LabelFrame widget in the Settings tab for configuring the 2nd password (PIN).

- **Masked PIN entry** — displays `•` characters by default
- **Show/Hide toggle** — button to reveal/hide the PIN
- **Persistent storage** — saves to config file via `SecuritySettings(Configurable)`
- **Env var fallback** — reads `2ND_PASSWORD` env var if no saved config

**Location:** Settings tab → left column: KeyBindings → Pets → **Security** → Automation → Devices

---

## Usage Examples

### Basic Detection

```python
from src.game import ardent

if ardent.is_open():
    ardent.close()
```

### Opening with Retry

```python
if ardent.open(timeout=5.0, max_attempts=5):
    print("Menu opened")
```

### PIN Entry

```python
from src.game import game_pin

if game_pin.enter_pin():
    print("PIN entered")
```

### Town Storage

```python
from src.game import town_menu

if town_menu.is_in_town():
    town_menu.click_storage()
```

### Cursor Safety

```python
from src.game import CursorSafety

CursorSafety.move_cursor_safe('top_left')
matches = utils.multi_match(frame, template)
```

---

## Implementation Template

```python
from src.game import GameInterface, WindowState, DetectionResult
from src.common.bot_state import BotState
from src.common.templates import load_template

class MyController(GameInterface):
    VALID_STATES = frozenset({BotState.IDLE, BotState.ENABLED})

    def __init__(self):
        super().__init__(name="MyController")
        self.template = load_template('my_header.png')
    
    def _detect_open(self) -> DetectionResult:
        return self.detect_template(self.template, threshold=0.8)
    
    def _do_open(self) -> bool:
        operational_press('m', 1)
        return True
    
    def _do_close(self) -> bool:
        press('esc', 1)
        return True

# Singleton
my_controller = MyController()
```

---

## Migration Guide

### Directory Restructure

Controllers moved from `src/game/windows/` to `src/game/`:
- `src/game/windows/__init__.py` → `src/game/__init__.py`
- `src/game/windows/ardent.py` → `src/game/ardent.py`
- etc.

### Renamed Base Class

`WindowInterface` → `GameInterface`

### Module-to-Controller Conversions

| Old Module Path | Old Function | New Controller | New Call |
|-----------------|-------------|----------------|---------|
| `src.modules.character_swap` | `swap_character()` | `character_swap` | `character_swap.swap_character()` |
| `src.modules.character_swap` | `swap_to_first()` | `character_swap` | `character_swap.swap_to_first()` |
| `src.modules.storage` | `store_meso()` | `storage` | `storage.store_meso()` |
| `src.game.scheduler` | `start_dailies()` | `dailies` | `dailies.start_dailies()` |
| `src.game.scheduler` | `complete_dailies()` | `dailies` | `dailies.complete_dailies()` |
| `src.game.scheduler` | `collect_union_coins()` | `dailies` | `dailies.collect_union_coins()` |
| `src.modules.enter_pin` | `enter_pin()` | `game_pin` | `game_pin.enter_pin()` |

### Import Changes

```python
# Old
from src.game.windows import ardent, game_pin, town_menu
from src.game.windows import WindowInterface

# New
from src.game import ardent, game_pin, town_menu
from src.game import GameInterface
```

### Town Detection

```python
# Old (manual template matching)
town_menu_expand = utils.multi_match(frame, TOWN_MENU_EXPAND, threshold=0.8)
if town_menu_expand:
    print("In town")

# New
from src.game import town_menu
if town_menu.is_in_town():
    print("In town")
```

---

## Changelog

- **2026-02-10**: Restructured to `src/game/`, renamed to `GameInterface`, added 3 more controllers
  - Renamed `WindowInterface` → `GameInterface`
  - Moved all files from `src/game/windows/` to `src/game/`
  - Converted `character_swap`, `storage`, `dailies` from modules to `GameInterface` controllers
  - Deleted old `src/modules/character_swap.py`, `src/modules/storage.py`, `src/modules/dailies.py`
  - Replaced manual town check in `notifier.py` with `town_menu.is_in_town()`
  - Fixed PIN input ROI offset (`_INPUT_ROI_OFFSET` was pointing right of header instead of centered below)
  - Standardized template loading to use `load_template()` instead of raw `cv2.imread()`
  - Applied code-simplifier: removed unused imports, added named constants, inlined redundant wrappers

- **2026-02-09**: Renamed controllers, added GamePin and TownMenu
  - Renamed: `ArdentWindow → Ardent`, `GameMenuWindow → GameMenu`, `CashShopWindow → CashShop`
  - Added `GamePin` controller (replaces `enter_pin.py`)
  - Added `TownMenu` controller for town sidebar
  - Added `Security` GUI settings panel for PIN
  - Deleted `src/modules/enter_pin.py`

- **2026-02-07**: Removed deprecated `src/modules/ardent.py`

- **2026-02-05**: Initial implementation
  - Created `WindowInterface` ABC with cursor safety
  - Created `ArdentWindow` implementation
