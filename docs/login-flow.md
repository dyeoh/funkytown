# Login Flow Controllers

This document describes the architecture for the login flow controller system that handles the game's login sequence: login screen, channel selection, character selection, and PIN entry.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Bot State Updates](#bot-state-updates)
4. [Controllers](#controllers)
   - [LoginScreen](#loginscreen)
   - [ChannelSelector](#channelselector)
   - [CharacterSelect](#characterselect)
   - [LoginPin](#loginpin)
   - [LoginFlow Orchestrator](#loginflow-orchestrator)
5. [Assets & Templates](#assets--templates)
6. [Differences from In-Game Controllers](#differences-from-in-game-controllers)
7. [Implementation Status](#implementation-status)

---

## Overview

### Problem

The current bot assumes the game is already logged in and running. There is no automation for:
- Logging into the game client
- Selecting a channel/world
- Selecting a character from the character select screen
- Entering PIN during login (which may have different UI than in-game PIN)

### Solution

Create a **Login Flow System** in `src/game/` that:
1. **Extends the existing `GameInterface` pattern** for consistency
2. **Adds new `BotState.LOGIN*` states** for login flow substates
3. **Uses similar assets but different templates** (login buttons differ from in-game)
4. **Provides an orchestrator** to chain all login steps together

---

## Architecture

### File Structure

```
src/game/
├── __init__.py              # Add exports for new controllers
├── login_screen.py          # NEW: Login screen detection & interaction
├── channel_selector.py      # NEW: Channel/world selection
├── character_select.py      # NEW: Character selection at login
├── login_pin.py             # NEW: PIN entry at login (if different from in-game)
├── login_flow.py            # NEW: Orchestrates full login sequence
├── game_pin.py              # EXISTING: In-game PIN (may share logic)
├── character_swap.py        # EXISTING: In-game character switching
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
┌─────────────────────────────────────────────────────────────┐
│                    LoginFlow Orchestrator                    │
│  - full_login(username, password, channel, char_slot, pin) │
│  - Chains all login steps in sequence                       │
└─────────────────────────────────────────────────────────────┘
     │         │              │              │
     ▼         ▼              ▼              ▼
LoginScreen  ChannelSelector  CharacterSelect  LoginPin
```

---

## Bot State Updates

New states to add to `src/common/bot_state.py`:

```python
class BotState(Enum):
    # --- Startup / Login Flow ---
    LOGIN = "Login"                          # At login screen (entry point)
    LOGIN_CHANNEL_SELECT = "ChannelSelect"   # Selecting channel/world
    LOGIN_CHARACTER_SELECT = "CharacterSelect"  # Selecting character
    LOGIN_PIN_ENTRY = "LoginPinEntry"        # Entering PIN at login
    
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
         │ credentials entered, login clicked
         ▼
┌─────────────────────────┐
│  LOGIN_CHANNEL_SELECT   │  (channel/world selection screen)
└────────┬────────────────┘
         │ channel selected
         ▼
┌─────────────────────────┐
│ LOGIN_CHARACTER_SELECT  │  (character selection screen)
└────────┬────────────────┘
         │ character selected
         ▼
┌─────────────────────────┐
│    LOGIN_PIN_ENTRY      │  (PIN entry dialog, if required)
└────────┬────────────────┘
         │ PIN entered
         ▼
┌─────────────────┐
│      IDLE       │  (in-game, ready for bot)
└─────────────────┘
```

---

## Controllers

### LoginScreen

**File:** `src/game/login_screen.py`  
**Singleton:** `login_screen`  
**Valid States:** `{BotState.LOGIN}`

Handles the initial login screen where username and password are entered.

**Templates Required:**
- `login_header.png` — Login screen header for detection
- `login_button.png` — Login button to click
- `username_field.png` — Username input field
- `password_field.png` — Password input field

**Key Methods:**
```python
class LoginScreen(GameInterface):
    def _detect_open(self) -> DetectionResult:
        """Detect if login screen is visible."""
    
    def _do_open(self) -> bool:
        """Login screen opens when game client starts."""
    
    def enter_credentials(self, username: str, password: str) -> bool:
        """Enter username and password into fields."""
    
    def click_login(self) -> bool:
        """Click the login button."""
    
    def login(self, username: str, password: str) -> bool:
        """Full login sequence: enter credentials + click login."""
```

---

### ChannelSelector

**File:** `src/game/channel_selector.py`  
**Singleton:** `channel_selector`  
**Valid States:** `{BotState.LOGIN, BotState.LOGIN_CHANNEL_SELECT}`

Handles channel/world selection after login.

**Templates Required:**
- `channel_header.png` — Channel selection screen header
- `channel_slot.png` — Individual channel slot (for offset calculations)
- `channel_ok_button.png` — OK/Confirm button

**Key Methods:**
```python
class ChannelSelector(GameInterface):
    def _detect_open(self) -> DetectionResult:
        """Detect if channel selector is visible."""
    
    def select_channel(self, channel_num: int) -> bool:
        """Click on a specific channel slot."""
    
    def confirm_selection(self) -> bool:
        """Click OK to confirm channel selection."""
    
    def select_and_confirm(self, channel_num: int) -> bool:
        """Full sequence: select channel + confirm."""
```

---

### CharacterSelect

**File:** `src/game/character_select.py`  
**Singleton:** `character_select`  
**Valid States:** `{BotState.LOGIN_CHARACTER_SELECT}`

Handles character selection at login (different from in-game `CharacterSwap`).

**Templates Required:**
- `character_select_header.png` — Character select screen header
- `char_slot_*.png` — Character slot templates (or use offset from header)
- `enter_game_button.png` — Enter Game / OK button

**Key Methods:**
```python
class CharacterSelect(GameInterface):
    def _detect_open(self) -> DetectionResult:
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

**File:** `src/game/login_pin.py`  
**Singleton:** `login_pin`  
**Valid States:** `{BotState.LOGIN_PIN_ENTRY}`

Handles PIN entry during login flow. May share logic with `GamePin` but uses different templates if the UI differs.

**Templates Required:**
- `login_pin_header.png` — PIN dialog header (if different from in-game)
- `login_key_*.png` — Key templates (if different from in-game)

**Implementation Strategy:**
- If login PIN UI is **identical** to in-game PIN: Expand `GamePin.VALID_STATES` to include login states
- If login PIN UI is **different**: Create separate `LoginPin` controller with shared base logic

**Key Methods:**
```python
class LoginPin(GameInterface):
    def _detect_open(self) -> DetectionResult:
        """Detect if login PIN dialog is visible."""
    
    def enter_pin(self, pin: str = None) -> bool:
        """Enter PIN into the dialog."""
    
    def wait_for_dialog(self, timeout: float) -> bool:
        """Wait for PIN dialog to appear."""
```

---

### LoginFlow Orchestrator

**File:** `src/game/login_flow.py`  
**Singleton:** `login_flow`

High-level orchestrator that chains all login steps together.

**Key Methods:**
```python
class LoginFlow:
    def full_login(
        self,
        username: str = None,      # From config if None
        password: str = None,      # From config if None
        channel: int = 1,          # Target channel number
        character_slot: int = 1,   # Which character to select
        pin: str = None            # From config if None
    ) -> bool:
        """
        Execute full login sequence:
        1. Enter credentials on login screen
        2. Select channel
        3. Select character
        4. Enter PIN (if required)
        5. Wait for game world to load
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
| **Channel Select** | `login/channel_header.png` | Channel selection header |
| | `login/channel_slot.png` | Channel slot for offset calc |
| | `login/channel_ok.png` | OK/Confirm button |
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

| Aspect | In-Game (existing) | Login Flow (new) |
|--------|-------------------|------------------|
| **State** | `IDLE`, `ENABLED`, `ARDENT` | `LOGIN`, `LOGIN_*` |
| **PIN UI** | `GamePin` with `password_header.png` | Potentially different templates |
| **Character Select** | `CharacterSwap` (preset slots, in-game) | Full character slot selection at login |
| **Buttons** | In-game button templates | Login-specific button templates |
| **Detection** | Game world visible (menu icon) | Login UI visible |
| **Trigger** | User/bot initiated | Game client startup |

---

## Implementation Status

| Component | Status | Notes |
|-----------|--------|-------|
| `BotState` updates | ⬜ TODO | Add LOGIN_* states |
| `login_screen.py` | ⬜ TODO | |
| `channel_selector.py` | ⬜ TODO | |
| `character_select.py` | ⬜ TODO | |
| `login_pin.py` | ⬜ TODO | Determine if shared with GamePin |
| `login_flow.py` | ⬜ TODO | |
| Login templates | ⬜ TODO | Capture all required assets |
| `__init__.py` exports | ⬜ TODO | |
| Documentation | ✅ DONE | This document |

---

## Open Questions

1. **Are login PIN buttons visually different from in-game PIN buttons?**
   - If yes → Create separate `LoginPin` controller with new templates
   - If no → Expand `GamePin.VALID_STATES` to include login states

2. **Is there a world/server selector before channel selection?**
   - Some games have World → Channel flow
   - May need additional `WorldSelector` controller

3. **How should credentials be stored?**
   - Environment variables (like current `2ND_PASSWORD`)
   - GUI settings (like current Security settings for PIN)
   - Config file

4. **Should the login flow support auto-reconnection?**
   - After disconnect, automatically re-login
   - Would require detecting disconnect state

---

## Changelog

- **2026-02-08**: Initial document created with architecture plan