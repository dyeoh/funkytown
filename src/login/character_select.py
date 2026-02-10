"""
Character Select Controller
=============================

Controller for the character selection screen that appears after
choosing a world/channel. Detects the screen by matching the
"START GAME" button, then double-clicks the currently selected
character slot to enter the game.

Flow: Login → OTP → Channel Select → Character Select (this) → PIN → Game

The character select screen shows characters in a grid layout
(6 per row, 2 rows per page). The first character is always the
one in the current preset's first slot and is pre-selected when
the screen loads.

Strategy:
    - Detect the "START GAME" button as the screen anchor
    - Find the character slot template (the wooden house frame)
      to locate the first character's clickable position
    - Double-click the first character slot to enter game
    - Wait for PIN dialog to appear (handled by GamePin)
"""

import time
from typing import Optional

import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.vkeys import operational_click
from src.common.bot_state import BotState
from src.common.ui_interfaces import ScreenInterface, DetectionResult, CursorSafety


# ---------------------------------------------------------------------------
# Asset loader (src/login/assets/)
# ---------------------------------------------------------------------------
import os

_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> Optional[np.ndarray]:
    """Load a template from src/login/assets/."""
    import cv2
    path = os.path.join(_LOGIN_ASSETS_DIR, filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    template = cv2.imread(path, flag)
    if template is None:
        print(f"[!] Warning: Failed to load login template: {filename}")
    return template


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
START_GAME_BUTTON = _load_login_template('channel_select_start_game.png')
CHARACTER_SLOT = _load_login_template('channel_select_character_slot.png')

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
_TH_START_GAME = 0.80
_TH_SLOT = 0.75

# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
_DOUBLE_CLICK_SETTLE = 2.0     # Wait after double-clicking character
_PIN_WAIT_TIMEOUT = 10.0       # Max wait for PIN dialog to appear
_SCREEN_DETECT_TIMEOUT = 15.0  # Max wait for character select to appear


class CharacterSelect(ScreenInterface):
    """
    Controller for the character selection screen.

    Detects the "START GAME" button as a screen anchor. Finds the
    first character slot (top-left) and double-clicks it to enter
    the game. The PIN dialog appears automatically after selection.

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
        Double-click the first character slot to enter the game.

        The character select screen always pre-selects the first
        character in the current preset. Double-clicking that slot
        is equivalent to selecting it and clicking "START GAME".

        Returns:
            True if character was double-clicked successfully.
        """
        if not self._check_state():
            return False

        return self._click_first_character()

    # ------------------------------------------------------------------
    # Internal — Character Click
    # ------------------------------------------------------------------

    def _click_first_character(self) -> bool:
        """
        Find and double-click the first character slot.

        Uses template matching to find the character slot frame
        (wooden house), then picks the topmost-leftmost match
        (first slot on page 1).

        Returns:
            True if character was double-clicked.
        """
        if CHARACTER_SLOT is None:
            print(f"[{self.name}] Character slot template not loaded")
            return False

        CursorSafety.move_cursor_safe()
        adaptive_sleep(timing.get('frame_stabilize'))

        frame = config.capture.frame
        if frame is None:
            print(f"[{self.name}] No frame available")
            return False

        matches = utils.multi_match(
            frame, CHARACTER_SLOT, threshold=_TH_SLOT
        )
        if not matches:
            print(f"[{self.name}] Could not find character slot")
            return False

        # Filter out false positives from the right info panel.
        # The character grid occupies the left ~82% of the frame;
        # the right panel (char info + START GAME) starts after that.
        frame_w = frame.shape[1]
        grid_matches = [m for m in matches if m[0] < frame_w * 0.82]

        print(f"[{self.name}] Found {len(matches)} raw match(es), "
              f"{len(grid_matches)} in character grid area")
        print(f"[{self.name}] All matches: "
              f"{[(round(m[0]),round(m[1])) for m in matches]}")

        if not grid_matches:
            print(f"[{self.name}] No matches in character grid area")
            return False

        # Pick the topmost match (smallest y), then leftmost if tied.
        # The first character is always on the top row, leftmost position.
        best = min(grid_matches, key=lambda p: (p[1], p[0]))
        print(f"[{self.name}] Targeting first slot at frame="
              f"({round(best[0])},{round(best[1])})")

        # Convert to screen coordinates
        window = config.capture.window
        target = (
            round(best[0] + window['left']),
            round(best[1] + window['top'])
        )

        print(f"[{self.name}] Double-clicking character at {target}")
        operational_click(target, button='left', clicks=2)
        adaptive_sleep(_DOUBLE_CLICK_SETTLE)

        print(f"[{self.name}] ✓ Character double-clicked")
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
        poll = 0.5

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

            time.sleep(poll)

        print(f"[{self.name}] No PIN dialog or game load detected "
              f"within {timeout:.0f}s")
        return 'timeout'


# Singleton instance
character_select = CharacterSelect()
