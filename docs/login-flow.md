# Login Flow Controllers

This document describes the architecture for the login flow controller system that handles the game's login sequence: login screen, channel selection, character selection, and PIN entry.

---

## Table of Contents

- [Login Flow Controllers](#login-flow-controllers)
  - [Table of Contents](#table-of-contents)
  - [Overview](#overview)
    - [Problem](#problem)
    - [Solution](#solution)
  - [Architecture](#architecture)
    - [WindowInterface vs ScreenInterface](#windowinterface-vs-screeninterface)
      - [WindowInterface (Popup Windows/Dialogs)](#windowinterface-popup-windowsdialogs)
      - [ScreenInterface (Full-Screen States)](#screeninterface-full-screen-states)
      - [Shared Base: UIInterface](#shared-base-uiinterface)
      - [Current Implementation vs. Planned Refactoring](#current-implementation-vs-planned-refactoring)
    - [File Structure](#file-structure)
    - [Component Overview](#component-overview)
    - [Design Rationale: Why `src/login/` is Separate](#design-rationale-why-srclogin-is-separate)
  - [Bot State Updates](#bot-state-updates)
    - [State Transition Diagram](#state-transition-diagram)
  - [Controllers](#controllers)
    - [LoginScreen](#loginscreen)
    - [ChannelSelector](#channelselector)
    - [CharacterSelect](#characterselect)
    - [LoginPin](#loginpin)
    - [LoginFlow Orchestrator](#loginflow-orchestrator)
  - [Assets \& Templates](#assets--templates)
    - [Required Templates](#required-templates)
    - [Capture Guidelines](#capture-guidelines)
  - [Differences from In-Game Controllers](#differences-from-in-game-controllers)
  - [Implementation Status](#implementation-status)
  - [Open Questions](#open-questions)
  - [Changelog](#changelog)

---

## Overview

### Problem

The current bot assumes the game is already logged in and running. There is no automation for:
- Logging into the game client
- Selecting a channel/world
- Selecting a character from the character select screen
- Entering PIN during login (which may have different UI than in-game PIN)

### Solution

Create a **Login Flow System** in `src/login/` (separate from `src/game/`) that:
1. **Refactors `GameInterface` → `WindowInterface` and `ScreenInterface`** for proper semantics
2. **Adds new `BotState.LOGIN*` states** for login flow substates
3. **Uses similar assets but different templates** (login buttons differ from in-game)
4. **Provides an orchestrator** to chain all login steps together
5. **Separates concerns** — Login is pre-game authentication, distinct from in-game management

---

## Architecture

### WindowInterface vs ScreenInterface

The current `GameInterface` name is misleading and doesn't distinguish between two fundamentally different UI element types:

#### WindowInterface (Popup Windows/Dialogs)

**Semantics:** Windows **open** and **close** over the current screen.

**Examples:**
- Ardent window (popup dialog)
- PIN dialog (password entry)
- Storage window
- TownMenu sidebar
- CharacterSwap dialog
- GameMenu (ESC menu)
- WorldMap overlay
- Scheduler (Dailies) window

**Operations:**
- `open()` — Open the window
- `close()` — Close the window
- `is_open()` — Check if currently visible
- Windows can appear over any screen
- Usually have X button or ESC to close

#### ScreenInterface (Full-Screen States)

**Semantics:** Screens are **states** you transition to. They are **mutually exclusive** (only one active at a time).

**Examples:**
- Login screen
- Channel selection screen
- Character selection screen
- Cash Shop (full-screen mode)
- In-game world view

**Operations:**
- `is_active()` — Check if currently on this screen
- `transition_to()` — Transition from another screen
- `wait_for_transition()` — Wait for screen to appear
- No open/close semantics (you're IN this state)
- Screens replace each other

#### Shared Base: UIInterface

Both inherit common behavior from `UIInterface`:

```python
class UIInterface(ABC):
    """Base for all UI elements (windows and screens)."""
    
    VALID_STATES: FrozenSet[BotState] = frozenset()
    
    @abstractmethod
    def _detect(self) -> DetectionResult:
        """Detect if this UI element is visible."""
    
    def detect_template(self, template, **kwargs) -> DetectionResult:
        """Template matching with cursor safety."""
    
    def click_template(self, template, **kwargs) -> bool:
        """Find and click a template."""

class WindowInterface(UIInterface):
    """For popup windows/dialogs that open and close."""
    
    @abstractmethod
    def _do_open(self) -> bool:
        """Perform actions to open this window."""
    
    @abstractmethod
    def _do_close(self) -> bool:
        """Perform actions to close this window."""
    
    def is_open(self) -> bool: ...
    def open(self, timeout, max_attempts) -> bool: ...
    def close(self, timeout, max_attempts) -> bool: ...

class ScreenInterface(UIInterface):
    """For full-screen states/screens."""
    
    def is_active(self) -> bool:
        """Check if currently on this screen."""
    
    def wait_for_screen(self, timeout) -> bool:
        """Wait for screen to become active."""
```

**Refactoring Impact:**
- `src/game/*.py` — Update existing controllers to use new base classes
  - **WindowInterface**: `Ardent`, `GamePin`, `Storage`, `TownMenu`, `CharacterSwap`, `GameMenu`, `WorldMap`, `Scheduler` (Dailies), `GameGuide` (popup/overlay windows)
  - **ScreenInterface**: `CashShop` (full-screen mode)
- `src/login/*.py` — All login controllers extend `ScreenInterface`
- `src/common/ui_interfaces.py` — Define new base classes: `UIInterface`, `WindowInterface`, `ScreenInterface`
- `src/game/__init__.py` — Update exports: `GameInterface` → `WindowInterface` + `ScreenInterface`

**Current `src/game/` Controllers (10 total):**

| Controller | File | Type | Notes |
|------------|------|------|-------|
| `Ardent` | `ardent.py` | Window | Ardentmill travel dialog |
| `GameMenu` | `game_menu.py` | Window | ESC menu |
| `CashShop` | `cash_shop.py` | Screen | Full-screen Cash Shop |
| `GamePin` | `game_pin.py` | Window | 2nd password PIN dialog |
| `TownMenu` | `town_menu.py` | Window | Town sidebar menu |
| `CharacterSwap` | `character_swap.py` | Window | Preset switching dialog |
| `Storage` | `storage.py` | Window | Meso storage window |
| `Scheduler` (Dailies) | `dailies.py` | Window | Task scheduler window |
| `WorldMap` | `world_map.py` | Window | World map overlay |
| `GameGuide` | `game_guide.py` | Window | Game guide dialog |

#### Current Implementation vs. Planned Refactoring

**Current (in `src/game/__init__.py`):**
```python
class GameInterface(ABC):
    """Base for all in-game controllers (windows, menus, task screens)."""
    
    VALID_STATES: FrozenSet[BotState] = frozenset()
    
    @abstractmethod
    def _detect_open(self) -> DetectionResult:
        """Detect if window/UI is visible."""
    
    @abstractmethod
    def _do_open(self) -> bool:
        """Open this window."""
    
    @abstractmethod
    def _do_close(self) -> bool:
        """Close this window."""
    
    def is_open(self, use_cache=True) -> bool: ...
    def open(self, timeout, max_attempts) -> bool: ...
    def close(self, timeout, max_attempts) -> bool: ...
    def detect_template(self, template, **kwargs) -> DetectionResult: ...
    def click_template(self, template, **kwargs) -> bool: ...
```

**After Refactoring (in `src/common/interfaces.py`):**
```python
class UIInterface(ABC):
    """Base for all UI elements."""
    VALID_STATES: FrozenSet[BotState] = frozenset()
    
    @abstractmethod
    def _detect(self) -> DetectionResult:
        """Detect if UI element is visible."""
    
    def detect_template(...) -> DetectionResult: ...
    def click_template(...) -> bool: ...

class WindowInterface(UIInterface):
    """For popup windows/dialogs."""
    # Adds: open(), close(), is_open()
    # Requires: _do_open(), _do_close()

class ScreenInterface(UIInterface):
    """For full-screen states."""
    # Adds: is_active(), wait_for_screen()
    # No open/close (you transition to screens, not open them)
```

**Migration Path:**
1. Create `src/common/interfaces.py` with new base classes
2. Update `src/game/__init__.py` to import and export new interfaces
3. Update each controller: `class Ardent(GameInterface)` → `class Ardent(WindowInterface)`
4. Rename abstract methods: `_detect_open()` → `_detect()`
5. Keep all existing functionality (state validation, cursor safety, template matching)
6. No breaking changes to usage code (singleton instances remain the same)

---

### File Structure

```
src/
├── common/
│   ├── interfaces.py        # NEW: UIInterface, WindowInterface, ScreenInterface
│   └── ...
│
├── login/                   # NEW: Login flow (pre-game authentication)
│   ├── __init__.py          # Exports: login_screen, channel_selector, etc.
│   ├── login_screen.py      # Login screen detection & interaction
│   ├── channel_selector.py  # Channel/world selection
│   ├── character_select.py  # Character selection at login
│   ├── login_pin.py         # PIN entry at login (if UI differs from in-game)
│   └── login_flow.py        # Orchestrates full login sequence
│
├── game/                    # EXISTING: In-game management (10 controllers)
│   ├── __init__.py          # Exports GameInterface → WindowInterface/ScreenInterface
│   ├── ardent.py            # Ardentmill travel dialog (WindowInterface)
│   ├── game_menu.py         # ESC menu (WindowInterface)
│   ├── cash_shop.py         # Cash Shop full-screen (ScreenInterface)
│   ├── game_pin.py          # 2nd password PIN dialog (WindowInterface)
│   ├── town_menu.py         # Town sidebar menu (WindowInterface)
│   ├── character_swap.py    # Preset switching dialog (WindowInterface)
│   ├── storage.py           # Meso storage window (WindowInterface)
│   ├── dailies.py           # Task scheduler window (WindowInterface, renamed Scheduler)
│   ├── world_map.py         # World map overlay (WindowInterface)
│   └── game_guide.py        # Game guide dialog (WindowInterface)
│
└── ...

assets/
└── login/                   # NEW: All login-related templates
    ├── login_header.png
    ├── login_button.png
    ├── channel_header.png
    ├── channel_slot.png
    ├── character_select_header.png
    ├── char_slot_1.png
    └── ...
```

### Component Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                      LoginFlow Orchestrator                          │
│  - full_login(username, password, world, channel, char_slot, pin)  │
│  - Chains all login steps in sequence                               │
└─────────────────────────────────────────────────────────────────────┘
              ┌──────────────────────────────────────┐
              │   Linear Flow:                        │
              │   1. LoginScreen                      │
              │   2. ChannelSelector                  │
              │      a. World selection (on screen)   │
              │      b. Channel popup (after world)   │
              │   3. CharacterSelect                  │
              │   4. LoginPin (popup if enabled)      │
              └──────────────────────────────────────┘
```

### Design Rationale: Why `src/login/` is Separate

The login flow is architecturally distinct from in-game management:

| Factor | Login (`src/login/`) | Game (`src/game/`) |
|--------|---------------------|-------------------|
| **Execution Phase** | Pre-game authentication | Post-login gameplay |
| **Bot States** | `LOGIN`, `LOGIN_*` | `IDLE`, `ENABLED`, `ARDENT` |
| **User Interaction** | One-time per session | Continuous during gameplay |
| **Dependencies** | Minimal (auth only) | Full game state required |
| **Failure Mode** | Retry login sequence | Bot stops/alerts |
| **Testing** | Isolated auth testing | Requires logged-in state |

**Benefits:**
- **Separation of concerns** — Pre-game vs in-game logic isolated
- **Easier maintenance** — Changes to login don't affect game logic
- **Clearer navigation** — Developers know exactly where to find login code
- **Reduced coupling** — Login can be developed/tested independently
- **Parallel development** — Teams can work on login vs game features without conflicts

---

## Bot State Updates

New states to add to `src/common/bot_state.py`:

```python
class BotState(Enum):
    # --- Startup / Login Flow ---
    LOGIN = "Login"                          # At login screen (entry point)
    LOGIN_CHANNEL_SELECT = "ChannelSelect"   # Selecting world/channel (world → channel popup)
    LOGIN_CHARACTER_SELECT = "CharacterSelect"  # Selecting character (PIN popup may appear here)
    
    # --- Existing states ---
    IDLE = "Idle"                            # In-game, bot not running
    ENABLED = "Enabled"                      # Bot running routine
    # ... etc
```

### State Transition Diagram

```
┌─────────────────┐
│     LOGIN       │  (game client opened, login screen visible)
└────────┬────────┘
         │ LoginScreen: credentials entered, login clicked
         ▼
┌─────────────────────────┐
│  LOGIN_CHANNEL_SELECT   │  (world/channel selection screen)
└────────┬────────────────┘
         │ ChannelSelector: world selected → channel popup → channel selected
         ▼
┌─────────────────────────┐
│ LOGIN_CHARACTER_SELECT  │  (character selection screen)
└────────┬────────────────┘  │
         │                   │ LoginPin popup may appear here
         │                   │ (Window over screen, not state change)
         ▼
┌─────────────────┐
│      IDLE       │  (in-game, ready for bot)
└─────────────────┘
```

---

## Controllers

### LoginScreen

**File:** `src/login/login_screen.py`  
**Singleton:** `login_screen`  
**Base Class:** `ScreenInterface`  
**Valid States:** `{BotState.LOGIN}`

Handles the initial login screen where username and password are entered. Includes popup dismissal and MFA authentication.

**MFA Handling:**
- Detects MFA prompt after successful username/password login
- Extracts TOTP code from authenticator (e.g., pyotp library)
- Automatically enters 6-digit code into MFA field
- Only triggered if MFA is enabled on the account
- Non-blocking: Skips if MFA prompt doesn't appear

**Popup Handling:**
- Detects "change password" reminder popup (appears when password hasn't been updated in a long time)
- Automatically dismisses popup to continue login flow
- Non-blocking: Continues login if popup doesn't appear

**Templates Required:**
- `login_header.png` — Login screen header for detection
- `login_button.png` — Login button to click
- `username_field.png` — Username input field
- `password_field.png` — Password input field
- `mfa_prompt.png` — MFA verification prompt (appears if MFA enabled)
- `mfa_code_field.png` — MFA code input field
- `mfa_submit_button.png` — Submit button for MFA code
- `password_change_reminder.png` — "Please update your password" popup
- `later_button.png` — "Later" or "Skip" button for password change reminder

**Key Methods:**
```python
class LoginScreen(ScreenInterface):
    def _detect(self) -> DetectionResult:
        """Detect if login screen is visible."""
    
    def _do_open(self) -> bool:
        """Login screen opens when game client starts."""
    
    def detect_password_change_reminder(self) -> bool:
        """Detect if password change reminder popup is shown."""
    
    def dismiss_password_change_reminder(self) -> bool:
        """Click 'Later' or 'Skip' to dismiss password change reminder."""
    
    def detect_mfa_prompt(self) -> bool:
        """Detect if MFA verification prompt is shown."""
    
    def get_mfa_code(self, secret: str) -> str:
        """Generate TOTP code from MFA secret using pyotp."""
    
    def enter_mfa_code(self, code: str) -> bool:
        """Enter 6-digit MFA code into the input field."""
    
    def submit_mfa(self) -> bool:
        """Click submit button for MFA verification."""
    
    def handle_mfa(self, mfa_secret: str = None) -> bool:
        """
        Full MFA sequence if prompt appears.
        
        1. Check for MFA prompt
        2. If present: generate TOTP code from secret
        3. Enter code and submit
        4. Return True if MFA succeeds or not required
        """
    
    def enter_credentials(self, username: str, password: str) -> bool:
        """Enter username and password into fields."""
    
    def click_login(self) -> bool:
        """Click the login button."""
    
    def login(self, username: str, password: str, mfa_secret: str = None) -> bool:
        """
        Full login sequence with MFA and popup dismissal.
        
        Handles:
        1. Enter credentials + click login
        2. Check for password change reminder popup → dismiss if present
        3. Check for MFA prompt → generate and enter TOTP code if present
        4. Wait for transition to channel select screen
        5. Return True if reaches channel select, False otherwise
        
        Args:
            username: Account username
            password: Account password
            mfa_secret: TOTP secret key for MFA (from config if None)
        
        Flow: Login → Password Reminder → MFA → Channel Select
        """
```

---

### ChannelSelector

**File:** `src/login/channel_selector.py`  
**Singleton:** `channel_selector`  
**Base Class:** `ScreenInterface`  
**Valid States:** `{BotState.LOGIN_CHANNEL_SELECT}`

Handles world and channel selection after login. This is a two-step process:
1. **World selection** — Click on world on the channel select screen
2. **Channel popup** — After world is selected, channel selector popup appears
3. **Channel selection** — Click on specific channel in popup
4. **Wait for character select** — Transitions to character selection screen

**Future Feature:**
- **Quick Login** — Optional feature to bypass world/channel selection if previously logged in. May be added later if needed.

**Templates Required:**
- `world_select_header.png` — World selection screen header for detection
- `world_slot.png` — World slot template (for offset calculations)
- `channel_popup_header.png` — Channel selector popup header
- `channel_slot.png` — Individual channel slot in popup (for offset calculations)

**Key Methods:**
```python
class ChannelSelector(ScreenInterface):
    def _detect(self) -> DetectionResult:
        """Detect if world/channel selection screen is visible."""
    
    def detect_channel_popup(self) -> bool:
        """Detect if channel selector popup has appeared after world selection."""
    
    def select_world(self, world_num: int) -> bool:
        """Click on a specific world slot."""
    
    def wait_for_channel_popup(self, timeout: float = 5.0) -> bool:
        """Wait for channel selector popup to appear after world selection."""
    
    def select_channel(self, channel_num: int) -> bool:
        """Click on a specific channel slot in the popup."""
    
    def wait_for_character_select(self, timeout: float = 10.0) -> bool:
        """Wait for character selection screen to appear after channel selection."""
    
    def select_world_and_channel(self, world_num: int, channel_num: int) -> bool:
        """Full sequence: select world → wait for popup → select channel → wait for character select."""
```

---

### CharacterSelect

**File:** `src/login/character_select.py`  
**Singleton:** `character_select`  
**Base Class:** `ScreenInterface`  
**Valid States:** `{BotState.LOGIN_CHARACTER_SELECT}`

Handles character selection at login (different from in-game `CharacterSwap` which is a `WindowInterface`).

**Templates Required:**
- `character_select_header.png` — Character select screen header
- `char_slot_*.png` — Character slot templates (or use offset from header)
- `enter_game_button.png` — Enter Game / OK button

**Key Methods:**
```python
class CharacterSelect(ScreenInterface):
    def _detect(self) -> DetectionResult:
        """Detect if character select screen is visible."""
    
    def select_character(self, slot_num: int) -> bool:
        """Click on a specific character slot."""
    
    def enter_game(self) -> bool:
        """Click Enter Game button."""
    
    def select_and_enter(self, slot_num: int) -> bool:
        """Full sequence: select character + enter game."""
```

---

### LoginPin

**File:** `src/login/login_pin.py`  
**Singleton:** `login_pin`  
**Base Class:** `WindowInterface`  
**Valid States:** `{BotState.LOGIN_CHARACTER_SELECT}`

Handles PIN entry popup that appears during character selection. This is a popup window that overlays the character select screen, not a separate screen state.

**Behavior:**
- Appears as a popup over character select screen after selecting a character
- Similar to in-game `GamePin` but may have different UI/templates
- Must be handled before game world loads
- Non-blocking: Only appears if PIN is enabled on account

**Note:** If login PIN UI is **identical** to in-game PIN, can reuse `GamePin` by expanding its `VALID_STATES` to include `LOGIN_CHARACTER_SELECT`.

**Templates Required:**
- `login_pin_header.png` — PIN dialog header (if different from in-game)
- `login_key_*.png` — Key templates (if different from in-game)

**Implementation Strategy:**
- If login PIN UI is **identical** to in-game PIN: Expand `GamePin.VALID_STATES` to include `LOGIN_CHARACTER_SELECT`
- If login PIN UI is **different**: Create separate `LoginPin` controller (extends `WindowInterface`)

**Key Methods:**
```python
class LoginPin(WindowInterface):
    def _detect(self) -> DetectionResult:
        """Detect if login PIN popup is visible over character select."""
    
    def enter_pin(self, pin: str = None) -> bool:
        """Enter PIN into the dialog."""
    
    def wait_for_dialog(self, timeout: float) -> bool:
        """Wait for PIN dialog to appear."""
```

---

### LoginFlow Orchestrator

**File:** `src/login/login_flow.py`  
**Singleton:** `login_flow`

High-level orchestrator that chains all login steps together for robust login automation.

**Key Methods:**
```python
class LoginFlow:
    def full_login(
        self,
        username: str = None,      # From config if None
        password: str = None,      # From config if None
        mfa_secret: str = None,    # TOTP secret for MFA (from config if None)
        world: int = 1,            # Target world number
        channel: int = 1,          # Target channel number
        character_slot: int = 1,   # Which character to select
        pin: str = None            # From config if None
    ) -> bool:
        """
        Execute full login sequence:
        1. LoginScreen: Enter credentials, handle popups, and MFA
           → Transitions to channel select after successful authentication
        2. ChannelSelector: Select world → wait for channel popup → select channel
           → Transitions to character select screen
        3. CharacterSelect: Select character
           → LoginPin popup may appear here (if enabled)
        4. Wait for game world to load (IDLE state)
        
        Returns True if login succeeds, False if any step fails.
        
        Flow: Login → Password Reminder → MFA → World Select → Channel Select → Character Select
        """
    
    def wait_for_game_world(self, timeout: float = 30.0) -> bool:
        """Wait for game world to load after login."""
    
    def is_logged_in(self) -> bool:
        """Check if currently in-game (not at login screens)."""
```

---

## Assets & Templates

### Required Templates

| Category | Template | Description |
|----------|----------|-------------|
| **Login Screen** | `login/login_header.png` | Login screen header for detection |
| | `login/login_button.png` | Login button |
| | `login/username_field.png` | Username input field |
| | `login/password_field.png` | Password input field |
| | `login/mfa_prompt.png` | MFA verification prompt (if enabled) |
| | `login/mfa_code_field.png` | MFA code input field |
| | `login/mfa_submit_button.png` | Submit button for MFA |
| | `login/password_change_reminder.png` | "Please update password" popup |
| | `login/later_button.png` | "Later"/"Skip" for password reminder |
| **World/Channel Select** | `login/world_select_header.png` | World selection screen header |
| | `login/world_slot.png` | World slot for offset calc |
| | `login/channel_popup_header.png` | Channel selector popup header |
| | `login/channel_slot.png` | Channel slot in popup for offset calc |
| **Character Select** | `login/char_select_header.png` | Character select header |
| | `login/char_slot_1.png` | First character slot |
| | `login/enter_game.png` | Enter Game button |
| **Login PIN** | `login/login_pin_header.png` | PIN dialog header (if different) |
| | `login/login_key_*.png` | Key templates (if different) |

### Capture Guidelines

1. **Consistent resolution** — Capture at the same game resolution used during bot operation
2. **Clean state** — No overlapping UI elements or cursor in screenshots
3. **Unique anchors** — Choose elements that are unique to each screen for reliable detection

---

## Differences from In-Game Controllers

| Aspect | In-Game (`src/game/`) | Login Flow (`src/login/`) |
|--------|-------------------|------------------|
| **Folder** | `src/game/` | `src/login/` |
| **Controller Count** | 10 controllers | 5 controllers (planned) |
| **Phase** | Post-login, in-game world | Pre-game authentication |
| **Bot States** | `IDLE`, `ENABLED`, `ARDENT` | `LOGIN`, `LOGIN_CHANNEL_SELECT`, `LOGIN_CHARACTER_SELECT` |
| **Interface Types** | 9 Windows, 1 Screen | 3 Screens + 1 Window (LoginPin popup) |
| **Base Classes** | `WindowInterface` or `ScreenInterface` | Primarily `ScreenInterface` |
| **PIN UI** | `GamePin` (WindowInterface) | `LoginPin` (Window or Screen, TBD) |
| **Character Select** | `CharacterSwap` (Window, preset slots) | `CharacterSelect` (Screen, full selection) |
| **Templates Location** | `assets/ui/` (various) | `assets/login/` (dedicated) |
| **Detection Strategy** | Game world visible (menu icon) | Login UI visible (screen transitions) |
| **Trigger** | User/bot initiated during gameplay | Automatic on game client startup |
| **Error Handling** | Connection errors, disconnects (retry/alert) | Invalid credentials (fail, user intervention) |
| **Testing** | Requires logged-in state | Isolated from game state |

---

## Implementation Status

| Component | Status | Notes |
|-----------|--------|-------|
| **Base Interface Refactoring** | | |
| `src/common/ui_interfaces.py` | ✅ DONE | Define `UIInterface`, `WindowInterface`, `ScreenInterface` |
| Refactor `GameInterface` → base classes | ✅ DONE | Re-export new interfaces from `src/game/__init__.py` for backward compat |
| `Ardent` → `WindowInterface` | ✅ DONE | Popup dialog |
| `GameMenu` → `WindowInterface` | ✅ DONE | ESC menu |
| `GamePin` → `WindowInterface` | ✅ DONE | PIN dialog |
| `TownMenu` → `WindowInterface` | ✅ DONE | Town sidebar |
| `CharacterSwap` → `WindowInterface` | ✅ DONE | Preset switching |
| `Storage` → `WindowInterface` | ✅ DONE | Storage window |
| `GameGuide` → `WindowInterface` | ✅ DONE | Game guide |
| `WorldMap` → `WindowInterface` | ✅ DONE | World map overlay |
| `Scheduler` (Dailies) → `WindowInterface` | ✅ DONE | Task scheduler window |
| `CashShop` → `ScreenInterface` | ✅ DONE | Full-screen mode |
| **Login Flow** | | |
| `src/login/` folder | ✅ DONE | Created new directory |
| `BotState` updates | ✅ DONE | Added LOGIN_CHANNEL_SELECT, LOGIN_CHARACTER_SELECT |
| `src/login/login_screen.py` | ✅ DONE | Extends `ScreenInterface` |
| `src/login/channel_selector.py` | ⬜ TODO | Extends `ScreenInterface` |
| `src/login/character_select.py` | ⬜ TODO | Extends `ScreenInterface` |
| `src/login/login_pin.py` | ⬜ TODO | Extends `WindowInterface`, popup over character select |
| `src/login/login_flow.py` | ⬜ TODO | Orchestrator |
| Login templates (`assets/login/`) | ⬜ TODO | Capture all required assets |
| `src/login/__init__.py` | ✅ DONE | Exports login_screen singleton |
| Documentation | ✅ DONE | This document |

---

## Open Questions

1. **Is login PIN UI identical to in-game PIN?**
   - If identical → Expand `GamePin.VALID_STATES` to include `LOGIN_CHARACTER_SELECT`
   - If different → Create separate `LoginPin` controller (extends `WindowInterface`)
   - PIN popup appears over character select screen, not as separate state

2. **What other error dialogs can appear during login?**
   - Password change reminder popup (already handled)
   - Invalid credentials (causes login to fail, user intervention needed)
   - Server maintenance (prevents login entirely)
   - Account banned/suspended (prevents login entirely)
   - Note: Connection errors (black screen) are in-game only, not part of login flow
   - May need generic error detection + specific message parsing for other failures

3. **Quick Login feature implementation?**
   - Quick Login allows bypassing world/channel selection if previously logged in
   - May be added later depending on need
   - Would require detecting quick login button and handling alternate flow
   - Note: World → Channel flow is confirmed (two-step process handled by ChannelSelector)

4. **How should MFA secret be stored?**
   - Environment variable (like `MFA_SECRET`)
   - GUI settings (encrypted storage)
   - Config file (with encryption)
   - Security consideration: TOTP secrets are sensitive

5. **How should other credentials be stored?**
   - Environment variables (like current `2ND_PASSWORD`)
   - GUI settings (like current Security settings for PIN)
   - Config file

6. **Should the login flow support auto-reconnection?**
   - After disconnect, automatically re-login
   - Would require detecting disconnect state

---

## Changelog

- **2026-02-10**: Updated architecture decisions
  - Separate `src/login/` folder (distinct from `src/game/`) for pre-game authentication
  - Clarified linear flow: LoginScreen → ChannelSelect → CharacterSelect → LoginPin (popup) → IDLE
  - Added `WindowInterface` vs `ScreenInterface` architectural distinction
    - **WindowInterface**: Popup windows/dialogs that open/close (Ardent, PIN, Storage, TownMenu, CharacterSwap, GameMenu, GameGuide)
    - **ScreenInterface**: Full-screen states that are mutually exclusive (Login, Channel select, Character select, CashShop, WorldMap)
    - Refactors misleading `GameInterface` name into proper semantics
  - Updated file structure to reflect current `src/game/` implementation (10 controllers)
  - Added detailed refactoring impact analysis for all existing controllers
  - Documented current `GameInterface` vs. planned split with migration path
  - Enhanced comparison table between in-game and login controllers
  - Added password change reminder handling to LoginScreen
    - Detects "please update your password" popup (appears for old passwords)
    - Automatically dismisses popup with "Later"/"Skip" button
    - Non-blocking: Continues login flow after dismissal
    - Templates: `password_change_reminder.png`, `later_button.png`
  - Added MFA (Multi-Factor Authentication) handling to LoginScreen
    - Detects MFA prompt after successful username/password login
    - Generates TOTP code from MFA secret using pyotp
    - Automatically enters 6-digit code and submits
    - Non-blocking: Skips if MFA not enabled on account
    - Templates: `mfa_prompt.png`, `mfa_code_field.png`, `mfa_submit_button.png`
    - Security: MFA secret stored in config (encrypted recommended)
    - Flow: Login → Password Reminder → MFA → Channel Select
  - Removed connection error/black screen handling from login flow
    - Connection errors are in-game features, not part of pre-game login
    - Black screen detection only relevant after already logged into game world
    - Login flow focuses on authentication, not in-game connection stability
  - Clarified LoginPin as popup window during character select
    - LoginPin is a `WindowInterface` popup over character select screen
    - Removed `LOGIN_PIN_ENTRY` as separate state
    - PIN appears during `LOGIN_CHARACTER_SELECT` state
    - Can potentially reuse `GamePin` if UI is identical
  - Clarified world/channel selection as two-step process
    - ChannelSelector handles both world selection and channel popup
    - Flow: Select world on screen → channel popup appears → select channel → character select screen
    - Templates: `world_select_header.png`, `world_slot.png`, `channel_popup_header.png`, `channel_slot.png`
    - Quick Login feature noted as potential future addition
  - Implemented base UI interfaces in `src/common/ui_interfaces.py`
  - Refactored `Ardent` controller to use `WindowInterface`
    - Changed inheritance: `GameInterface` → `WindowInterface`
    - Renamed `_detect_open()` → `_detect()` per new convention
    - Updated imports to use `src.common.ui_interfaces`
    - First controller migrated to new architecture
    - `GameInterface` kept for backward compatibility until all controllers migrated
  - Corrected controller classifications
    - `WorldMap` is `WindowInterface` (overlay window), not `ScreenInterface`
    - `Dailies` renamed to `Scheduler` as `WindowInterface` (task scheduler window)
    - Final count: 9 WindowInterface controllers, 1 ScreenInterface controller (CashShop)
  - Refactored all 9 remaining game controllers to new interfaces
    - **WindowInterface** (8 controllers): `GameMenu`, `GamePin`, `TownMenu`, `CharacterSwap`, `Storage`, `GameGuide`, `WorldMap`, `Scheduler` (Dailies)
    - **ScreenInterface** (1 controller): `CashShop`
    - All controllers now use `WindowInterface` or `ScreenInterface` base classes
    - Renamed `_detect_open()` → `_detect()` in all controllers per new convention
    - Updated imports to use `src.common.ui_interfaces`
    - All 10 game controllers successfully migrated to new architecture
    - `GameInterface` can now be deprecated once backward compatibility is no longer needed
  - Completed base interface refactoring in `src/game/__init__.py`
    - Re-exported `WindowInterface` and `ScreenInterface` for backward compatibility
    - Re-exported `DetectionResult` and `CursorSafety` from ui_interfaces
    - Marked `GameInterface` as DEPRECATED with clear migration guidance
    - Updated module docstring with new architecture and all 10 controller types
    - Updated `__all__` exports with organized sections and deprecation notes
    - Base interface migration complete: All controllers use new architecture
    - Created `UIInterface` (base class for all UI elements)
    - Created `WindowInterface` (for popup windows/dialogs)
    - Created `ScreenInterface` (for full-screen states)
    - Refactored from `GameInterface` with proper semantics
    - Note: File named `ui_interfaces.py` to avoid conflict with existing `interfaces.py` (Configurable class)
  - Fixed migration bugs from base interface refactoring
    - `game_pin.py`: `_detect_open` → `_detect` (was missed during migration)
    - `storage.py`: `self._detect_open()` call → `self._detect()` (stale reference)
    - `cash_shop.py`: utility `_detect(template, threshold)` renamed to `_match()` to stop shadowing ABC `_detect()`
  - Added `BotState.LOGIN_CHANNEL_SELECT` and `BotState.LOGIN_CHARACTER_SELECT`
    - Updated state transition diagram in BotState docstring
    - Added `BotState._LOGIN_STATES` convenience frozenset
    - `BotStateManager.should_check_black_screen()` now skips login states
    - Added `BotStateManager.is_in_login_flow()` helper method
  - Created `src/login/` package with `__init__.py`
  - Implemented `LoginScreen` controller (`src/login/login_screen.py`)
    - Extends `ScreenInterface`, VALID_STATES = {BotState.LOGIN}
    - Credential entry: clicks username/password fields, types characters
    - Password change reminder: detects popup, clicks "Later" to dismiss
    - MFA/TOTP: detects prompt, generates code via pyotp, enters and submits
    - Transition detection: waits for login screen to disappear
    - Credential sources: config attrs → env vars (LOGIN_USERNAME, LOGIN_PASSWORD, MFA_SECRET)
    - Templates: login/login_header.png, login_button.png, username_field.png, etc.
- **2026-02-08**: Initial document created with architecture plan