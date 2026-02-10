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
    - [LoginOtp](#loginotp)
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

Handles the initial login screen where username and password are entered. Includes popup dismissal and delegates OTP authentication to the `LoginOtp` controller.

**Credential Entry:**
- Uses the login button as an anchor point (distinctive visuals for reliable template matching)
- Clicks at known pixel offsets to reach username field (~94px above button) and password field (~54px above button)
- Selects all existing text before typing (Ctrl+A) to handle pre-filled fields
- Types characters one at a time with configurable delay

**OTP Handling:**
- After login button click, delegates OTP detection and entry to `LoginOtp` controller
- `LoginOtp` is a `WindowInterface` (popup dialog) — separate from `LoginScreen` (screen)
- Non-blocking: If OTP popup doesn't appear, login continues normally

**Popup Handling:**
- Detects "change password" reminder popup (appears when password hasn't been updated in a long time)
- Automatically dismisses popup to continue login flow
- Non-blocking: Continues login if popup doesn't appear

**Templates Required:**
- `login_button.png` — Login button (anchor for field positioning + detection)
- `wrong_password_dialog.png` — Wrong password error detection
- `password_change_reminder.png` — "Please update your password" popup
- `later_button.png` — "Later" or "Skip" button for password change reminder

**Key Methods:**
```python
class LoginScreen(ScreenInterface):
    def _detect(self) -> DetectionResult:
        """Detect if login screen is visible via login button."""
    
    def enter_credentials(self, username: str, password: str) -> bool:
        """Enter username and password into fields."""
    
    def click_login(self) -> bool:
        """Click the login button."""
    
    def detect_password_change_reminder(self) -> bool:
        """Detect if password change reminder popup is shown."""
    
    def dismiss_password_change_reminder(self) -> bool:
        """Click 'Later' or 'Skip' to dismiss password change reminder."""
    
    def login(self, username: str, password: str, otp_secret: str = None) -> bool:
        """
        Full login sequence with popup dismissal and OTP.
        
        Handles:
        1. Enter credentials + click login
        2. Check for password change reminder popup → dismiss if present
        3. Delegate OTP to LoginOtp controller (handles if popup appears)
        4. Wait for transition to channel select screen
        
        Args:
            username: Account username
            password: Account password
            otp_secret: TOTP secret key for OTP (from config if None)
        
        Flow: Login → Password Reminder → OTP → Channel Select
        """
```

---

### LoginOtp

**File:** `src/login/login_otp.py`  
**Singleton:** `login_otp`  
**Base Class:** `WindowInterface`  
**Valid States:** `{BotState.LOGIN}`

Handles the OTP (One-Time Password) popup dialog that appears after successful credential entry when the account has two-factor authentication enabled. The popup shows "Please enter OTP Number." with an input field, OK and CANCEL buttons.

**OTP Generation:**
- Uses `pyotp` library to generate TOTP codes (RFC 6238)
- Compatible with Microsoft Authenticator, Google Authenticator, Authy, and all TOTP-based apps
- Requires Base32-encoded secret key (the key shown/scanned during authenticator setup)
- Generates standard 6-digit time-based codes with 30-second rotation

**Configuration:**
- OTP secret is configured in **Settings → Security → OTP Secret** field
- Masked by default with Show/Hide toggle and Clear button
- Also available via `OTP_SECRET` environment variable (fallback)
- Persisted to `.settings/security` via pickle (same as other credentials)
- Runtime access via `config.otp_secret`

**Behavior:**
- Appears as a popup window over the login screen after credentials are accepted
- Detects popup via `enter_otp_header.png` template (header text area)
- Uses header position as anchor for input field and button offsets
- Clicks input field, types 6-digit code, clicks OK
- Detects "Incorrect OTP Number. Please try again." error dialog via `incorrect_otp_header.png`
- Dismisses error dialog by clicking OK, sends Twilio SMS alert, then retries
- Retry logic: up to 3 attempts with code regeneration
- Returns True if OTP popup doesn't appear (non-blocking)

**Templates Required:**
- `enter_otp_header.png` — OTP popup header ("Please enter OTP Number." text area)
- `incorrect_otp_header.png` — Error dialog header ("Incorrect OTP Number. Please try again.")

**Key Methods:**
```python
class LoginOtp(WindowInterface):
    def _detect(self) -> DetectionResult:
        """Detect if OTP popup is visible via header template."""
    
    def _do_open(self) -> bool:
        """OTP dialog opened by game (not user action)."""
    
    def _do_close(self) -> bool:
        """Close by clicking Cancel or pressing ESC."""
    
    def handle_otp(self, otp_secret: str = None) -> bool:
        """
        Handle OTP popup if it appears.
        
        1. Check if OTP popup is visible
        2. If not visible: return True (OTP not required)
        3. Generate TOTP code from secret
        4. Enter code and click OK
        5. Check for "Incorrect OTP Number" error → dismiss + SMS alert
        6. Verify popup dismissed (code accepted)
        7. Retry up to 3 times if needed
        """
    
    def generate_otp_code(self, secret: str) -> Optional[str]:
        """Generate 6-digit TOTP code from Base32 secret using pyotp."""
```

---

### ChannelSelector

**File:** `src/login/channel_selector.py`  
**Singleton:** `channel_selector`  
**Base Class:** `ScreenInterface`  
**Valid States:** `{BotState.LOGIN_CHANNEL_SELECT}`

Handles world and channel selection after login. This is a two-step process:
1. **World selection** — Click the Bootes world button (rightmost match in world list)
2. **Channel grid** — Wait for channel grid popup to appear
3. **Channel selection** — Click a random non-VIP channel (CH.1–CH.27) using grid offsets from the channel header anchor

**Detection Notes:**
- "Bootes" text appears in multiple places on screen (character info card on the bottom-left AND world selector list / channel grid header)
- `_click_bootes_world` uses `multi_match` and picks the **rightmost** match to target the world selector list
- `_detect_channel_header` uses `multi_match` and picks the match **closest to frame center** to target the channel grid header (not the character card)
- Both avoid `detect_template`'s default leftmost-match behavior which would select the character card

**Templates:**
- `bootes_world_selector.png` (24×67) — "Bootes" text in the world selector list
- `bootes_channel_header.png` (118×44) — Scroll icon + "Bootes" text at channel grid header

**Grid Offset Calibration:**
- `_CH1_OFFSET_X = -25` / `_CH1_OFFSET_Y = 35` — Pixel offset from channel header center to CH.1 center
- `_COL_STEP = 78` / `_ROW_STEP = 32` — Pixel spacing between channel cell centers
- Grid layout: 5 columns × 6 rows (CH.1–CH.27 regular + 3 VIP)

**Key Methods:**
```python
class ChannelSelector(ScreenInterface):
    def _detect(self) -> DetectionResult:
        """Detect channel header or world selector button."""

    def select_channel(self) -> bool:
        """Full flow: ensure grid visible → click random channel."""

    def _ensure_channel_grid(self) -> bool:
        """Click Bootes world (up to 3 retries) and wait for channel grid."""

    def _click_bootes_world(self) -> bool:
        """Click rightmost Bootes match (world selector, not character card)."""

    def _click_random_channel(self) -> bool:
        """Click random CH.1–CH.27 using header anchor + grid offsets."""

    def _detect_channel_header(self) -> Optional[tuple]:
        """Detect channel header, picking center-most match to avoid character card."""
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
    def should_login(self) -> bool:
        """
        Check if login flow should run.
        Returns True when bot state is LOGIN and login screen is visible,
        or when in a later login sub-state (flow already in progress).
        """

    def run(self, username=None, password=None, otp_secret=None) -> bool:
        """
        Execute login flow from current state.
        Inspects bot state and runs appropriate steps.
        Can be called repeatedly — picks up from wherever the flow left off.
        """

    def full_login(self, username=None, password=None,
                   otp_secret=None, max_attempts=3) -> bool:
        """
        Full login with retry logic (up to max_attempts).
        Resets to LOGIN state between retries.
        """
```

---

## Assets & Templates

### Required Templates

| Category | Template | Description |
|----------|----------|-------------|
| **Login Screen** | `login/login_button.png` | Login button (anchor for field positioning + detection) |
| | `login/wrong_password_dialog.png` | Wrong password error detection |
| | `login/password_change_reminder.png` | "Please update password" popup |
| | `login/later_button.png` | "Later"/"Skip" for password reminder |
| **OTP** | `login/enter_otp_header.png` | OTP popup header ("Please enter OTP Number.") |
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
| **Controller Count** | 10 controllers | 6 controllers (planned) |
| **Phase** | Post-login, in-game world | Pre-game authentication |
| **Bot States** | `IDLE`, `ENABLED`, `ARDENT` | `LOGIN`, `LOGIN_CHANNEL_SELECT`, `LOGIN_CHARACTER_SELECT` |
| **Interface Types** | 9 Windows, 1 Screen | 3 Screens + 2 Windows (LoginOtp + LoginPin popups) |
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
| `src/login/login_otp.py` | ✅ DONE | Extends `WindowInterface`, OTP popup handler |
| `src/login/channel_selector.py` | ⬜ TODO | Extends `ScreenInterface` |
| `src/login/character_select.py` | ⬜ TODO | Extends `ScreenInterface` |
| `src/login/login_pin.py` | ⬜ TODO | Extends `WindowInterface`, popup over character select |
| `src/login/login_flow.py` | ✅ DONE | Orchestrator — runs implemented steps, skips unimplemented |
| Login templates (`assets/login/`) | ⬜ TODO | Capture all required assets |
| `src/login/__init__.py` | ✅ DONE | Exports login_screen, login_otp, login_flow singletons |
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
   - ~~Environment variable (like `MFA_SECRET`)~~ → **RESOLVED**: Stored in GUI Security panel
   - ~~GUI settings (encrypted storage)~~ → **RESOLVED**: Stored via `SecuritySettings(Configurable)` in `.settings/security`
   - ~~Config file (with encryption)~~
   - Security consideration: TOTP secrets are sensitive
   - **Implementation**: `OTP_SECRET` env var as fallback, GUI Security panel as primary
   - GUI provides Show/Hide toggle + Clear button for the OTP secret field
   - Runtime access via `config.otp_secret`
   - `pyotp` library added to `requirements.txt` for TOTP code generation

5. **How should other credentials be stored?**
   - Environment variables (like current `2ND_PASSWORD`)
   - GUI settings (like current Security settings for PIN)
   - Config file

6. **Should the login flow support auto-reconnection?**
   - After disconnect, automatically re-login
   - Would require detecting disconnect state

---

## Changelog

- **2026-02-10**: Implemented LoginFlow orchestrator (`src/login/login_flow.py`)
  - Created `LoginFlow` class with `should_login()`, `run()`, and `full_login()` methods
  - `should_login()`: checks bot state + login screen visibility to decide if flow should run
  - `run()`: executes login steps from current state (picks up mid-flow if interrupted)
  - `full_login()`: retry wrapper — attempts full sequence up to N times with state reset
  - Step 1 (LoginScreen): fully implemented — credentials, password reminder, OTP
  - Step 2 (ChannelSelector): placeholder — logs message, waits for manual state advance
  - Step 3 (CharacterSelect): placeholder — logs message, waits for manual state advance
  - Singleton: `login_flow` exported from `src/login/__init__.py`
  - Usage: `from src.login import login_flow; login_flow.run()`
- **2026-02-10**: Added F3 hotkey to trigger login flow from listener
  - Added `'Login': 'f3'` to `Listener.DEFAULT_CONFIG` in `src/modules/listener.py`
  - F3 sets bot state to `LOGIN` and runs `login_flow.full_login()` on a background thread
  - Restricted when bot is enabled (same pattern as Store/Retrieve pets)
  - Audio feedback: ascending beep on start, ascending chord on success, low tone on failure
  - Import: `from src.login.login_flow import login_flow`
- **2026-02-10**: Added incorrect OTP detection and Twilio alerting
  - Loads `incorrect_otp_header.png` template for "Incorrect OTP Number. Please try again." dialog
  - After clicking OK on OTP entry, checks for error dialog before checking acceptance
  - Dismisses error dialog by clicking its OK button (with Enter fallback)
  - Sends Twilio SMS alert via `notify_number()` on each incorrect OTP attempt
  - Alert message: "Incorrect OTP number (attempt N/3)"
  - After dismissal, waits for OTP entry dialog to reappear, then retries
  - Twilio import is lazy (try/except) — no crash if Twilio module unavailable
- **2026-02-10**: Implemented OTP handler and refactored MFA out of LoginScreen
  - Created `LoginOtp` controller (`src/login/login_otp.py`)
    - Extends `WindowInterface` (popup dialog over login screen)
    - Detects "Please enter OTP Number." popup via `enter_otp_header.png` template
    - Generates TOTP codes using `pyotp` library (RFC 6238)
    - Compatible with Microsoft Authenticator, Google Authenticator, Authy
    - Clicks input field, types 6-digit code, clicks OK button
    - Retry logic: up to 3 attempts with code regeneration
    - Uses header as anchor for input field and button position offsets
    - Singleton: `login_otp`
  - Refactored `LoginScreen` to delegate OTP to `LoginOtp`
    - Removed inline MFA methods (detect_mfa_prompt, get_mfa_code, enter_mfa_code, submit_mfa)
    - Removed MFA templates (mfa_prompt.png, mfa_code_field.png, mfa_submit_button.png)
    - `login()` now calls `login_otp.handle_otp()` after password change reminder
    - Cleaner separation: LoginScreen handles credentials, LoginOtp handles OTP popup
  - Added OTP secret to GUI Security panel (`src/gui/settings/security.py`)
    - New "OTP Secret" field with masked input (●●●)
    - Show/Hide toggle button for visibility
    - Clear button to remove OTP secret
    - Persisted via `SecuritySettings(Configurable)` in `.settings/security`
    - Published to `config.otp_secret` on save and at startup
    - Falls back to `OTP_SECRET` environment variable
  - Added `otp_secret` to `config.py` for runtime access
  - Added `pyotp` to `requirements.txt`
  - Updated `src/login/__init__.py` to export `login_otp` singleton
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