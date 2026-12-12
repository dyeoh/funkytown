"""
Character Select Controller
=============================

Controller for the character selection screen that appears after
choosing a world/channel. Detects the screen by matching the
"START GAME" button, then double-clicks the correct character
slot based on the active preset to enter the game.

Flow: Login → OTP → Channel Select → Character Select (this) → PIN → Game

The character select screen shows characters in a grid layout
(6 per row, 2 rows per page). The slot to click is derived from
``config.current_preset``: preset N selects slot N-1 (0-indexed).
Falls back to slot 0 (top-left) when no preset is set.

Strategy:
    - Detect the "START GAME" button as the screen anchor
    - Derive the target slot from the active preset number
    - Calculate grid row/column from the slot index
    - Double-click the target character slot to enter game
    - Wait for PIN dialog to appear (handled by GamePin)
"""

# Login-specific assets live in src/login/assets/, not the shared assets tree
import os
import time

import numpy as np

from src.common import config
from src.common.bot_state import BotState
from src.common.templates import load_template
from src.common.timing import adaptive_sleep, wait_with_timeout
from src.common.ui_interfaces import CursorSafety, DetectionResult, ScreenInterface
from src.common.vkeys import operational_click, operational_press

_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> np.ndarray | None:
    """Load a template from src/login/assets/."""
    return load_template(filename, grayscale=grayscale, base_dir=_LOGIN_ASSETS_DIR)


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
START_GAME_BUTTON = _load_login_template('channel_select_start_game.png')

# "Your current secondary password has weak security..." dialog — shown
# after selecting a character (PIN entry or direct load) when the account's
# 2nd password/PIN hasn't been changed from its default. Has Yes/No
# buttons, but ESC dismisses it the same as clicking No.
WEAK_SECURITY_DIALOG = _load_login_template('weak_security_dialog.png')

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
_TH_START_GAME = 0.80
_TH_WEAK_SECURITY = 0.80

# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
_DOUBLE_CLICK_SETTLE = 0.5     # Let the double-click land before reading the screen
_PIN_OR_GAME_POLL_S = 0.2
_WEAK_SECURITY_GONE_S = 1.0    # Max wait for the dismissed nag to go
_PIN_WAIT_TIMEOUT = 10.0       # Max wait for PIN dialog to appear


class CharacterSelect(ScreenInterface):
    """
    Controller for the character selection screen.

    Detects the "START GAME" button as a screen anchor. Clicks the
    character slot matching the active preset (preset N → slot N-1)
    and double-clicks it to enter the game.

    Usage:
        from src.login.character_select import character_select

        if character_select.is_active():
            character_select.select_and_enter()
    """

    VALID_STATES = frozenset({BotState.LOGIN_CHARACTER_SELECT})

    def __init__(self):
        super().__init__(name="CharacterSelect")

    # ------------------------------------------------------------------
    # ScreenInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the character selection screen is visible.

        Checks for the "START GAME" button on the right side.
        """
        if START_GAME_BUTTON is not None:
            result = self.detect_template(
                START_GAME_BUTTON, threshold=_TH_START_GAME
            )
            if result.found:
                return result

        return DetectionResult(found=False)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def select_and_enter(self) -> bool:
        """
        Double-click the character slot for the active preset.

        Preset N maps to slot N-1 (0-indexed). Falls back to slot 0
        when no preset is active.

        Returns:
            True if character was double-clicked successfully.
        """
        if not self._check_state():
            return False

        slot = 0
        if config.current_preset is not None:
            slot = config.current_preset - 1
        return self._click_character_slot(slot)

    # ------------------------------------------------------------------
    # Internal — Character Click
    # ------------------------------------------------------------------

    # Character select grid layout (frame-relative positions).
    # The grid is a fixed MapleStory UI: 6 columns × 2 rows per page.
    # Values derived from the 1366×768 character select screen.
    _FIRST_CHAR_REL_X = 0.124   # First slot X (top-left)
    _FIRST_CHAR_REL_Y = 0.43    # First slot Y (top-left)
    _COL_STEP_REL = 0.121       # Horizontal spacing between columns
    _ROW_STEP_REL = 0.260       # Vertical spacing between rows
    _COLS_PER_ROW = 6

    def _click_character_slot(self, slot: int) -> bool:
        """
        Double-click a character slot by its 0-indexed position.

        Grid layout (page 1):
            Slot 0  Slot 1  Slot 2  Slot 3  Slot 4  Slot 5   ← Row 0
            Slot 6  Slot 7  Slot 8  Slot 9  Slot 10 Slot 11  ← Row 1

        Returns:
            True if character was double-clicked.
        """
        CursorSafety.move_cursor_safe()   # waits for a fresh frame if it moved

        frame = config.capture.frame
        if frame is None:
            print(f"[{self.name}] No frame available")
            return False

        frame_h, frame_w = frame.shape[:2]

        col = slot % self._COLS_PER_ROW
        row = slot // self._COLS_PER_ROW

        char_x = round(frame_w * (self._FIRST_CHAR_REL_X + col * self._COL_STEP_REL))
        char_y = round(frame_h * (self._FIRST_CHAR_REL_Y + row * self._ROW_STEP_REL))

        # Convert to screen coordinates
        window = config.capture.window
        target = (
            char_x + window['left'],
            char_y + window['top']
        )

        print(f"[{self.name}] Slot {slot} (row={row}, col={col}) at "
              f"frame=({char_x},{char_y}), click target={target}")
        operational_click(target, button='left', clicks=2)
        adaptive_sleep(_DOUBLE_CLICK_SETTLE)

        print(f"[{self.name}] ✓ Character slot {slot} double-clicked")
        return True

    def wait_for_pin_or_game(self, timeout: float = _PIN_WAIT_TIMEOUT) -> str:
        """
        Wait for either the PIN dialog or the game to load after
        double-clicking a character.

        Returns:
            'pin'     — PIN dialog appeared (need to enter PIN)
            'game'    — Game loaded directly (no PIN required)
            'timeout' — Neither appeared within timeout
        """
        from src.game.game_pin import game_pin

        start = time.time()

        while time.time() - start < timeout:
            # Check for PIN dialog
            if game_pin.is_open(use_cache=False):
                print(f"[{self.name}] PIN dialog detected")
                return 'pin'

            # Check if character select screen disappeared (game is loading)
            if not self.is_active(use_cache=False):
                print(f"[{self.name}] Character select screen dismissed, "
                      "game loading")
                return 'game'

            time.sleep(_PIN_OR_GAME_POLL_S)

        print(f"[{self.name}] No PIN dialog or game load detected "
              f"within {timeout:.0f}s")
        return 'timeout'

    # ------------------------------------------------------------------
    # Weak Security (Secondary Password) Dialog
    # ------------------------------------------------------------------

    def detect_weak_security_dialog(self) -> bool:
        """Detect the "secondary password has weak security" dialog.

        Shown after selecting a character (post-PIN or direct load) when
        the account's 2nd password hasn't been changed from its default.
        """
        if WEAK_SECURITY_DIALOG is None:
            return False
        result = self.detect_template(WEAK_SECURITY_DIALOG, threshold=_TH_WEAK_SECURITY)
        return result.found

    def dismiss_weak_security_dialog(self) -> bool:
        """Dismiss the weak-security dialog via ESC (equivalent to clicking No).

        Returns:
            True if dismissed.
        """
        print(f"[{self.name}] ⚠ Secondary password weak security dialog "
              "detected, dismissing...")
        operational_press('esc', 1, down_time=0.3)
        wait_with_timeout(lambda: not self.detect_weak_security_dialog(),
                          _WEAK_SECURITY_GONE_S, _PIN_OR_GAME_POLL_S)
        return True


# Singleton instance
character_select = CharacterSelect()
