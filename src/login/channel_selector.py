"""
Channel Selector Controller
=============================

Controller for the world/channel selection screen that appears after
successful login credentials + OTP.

Handles:
    - Detecting the world/channel selection screen
    - Clicking the Bootes world button to show available channels
    - Selecting a random non-VIP channel from the channel grid
    - Waiting for confirmation that channel was selected

The channel grid displays CH.1–CH.27 (regular) and CH.VIP 1–3.
Only regular channels are selected; VIP channels are excluded.

Flow: Login → OTP → Channel Select (this) → Character Select

Channel grid layout (v255, 8 columns × 4 rows):
    Row 0: CH.1   CH.2   CH.3   CH.4   CH.5   CH.6   CH.7   CH.8
    Row 1: CH.9   CH.10  CH.11  CH.12  CH.13  CH.14  CH.15  CH.16
    Row 2: CH.17  CH.18  CH.19  CH.20  CH.21  CH.22  CH.23  CH.24
    Row 3: CH.25  CH.26  CH.27  VIP1   VIP2   VIP3   (empty) (empty)
"""

import os
import random
import time

import numpy as np

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.templates import load_template
from src.common.timing import adaptive_sleep, timing
from src.common.ui_interfaces import CursorSafety, DetectionResult, ScreenInterface
from src.common.vkeys import operational_click

# Login-specific assets live in src/login/assets/, not the shared assets tree
_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> np.ndarray | None:
    """Load a template from src/login/assets/."""
    return load_template(filename, grayscale=grayscale, base_dir=_LOGIN_ASSETS_DIR)


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
BOOTES_WORLD_SELECTOR = _load_login_template('bootes_world_selector.png')
# v255 draws the world button blue once Bootes is the selected world
BOOTES_WORLD_SELECTED = _load_login_template('bootes_world_selected.png')
BOOTES_CHANNEL_HEADER = _load_login_template('bootes_channel_header.png')

# v255 "Welcome, Warrior!" character creation guide covers the world list. ESC only
# cancels it once a guide is in progress, so it is declined through its dialogs:
#   Welcome -> [Next] -> "view the guide?" -> [I'm fine.] -> "skip for good?" -> [OK]
# Confirming hides the guide for the account permanently.
SKIP_GUIDE_BUTTON = _load_login_template('skip_guide_button.png')  # "Esc Skip Guide", shown throughout
GUIDE_NEXT_BUTTON = _load_login_template('guide_next_button.png')
GUIDE_DECLINE_BUTTON = _load_login_template('guide_decline_button.png')
GUIDE_SKIP_CONFIRM_OK = _load_login_template('guide_skip_confirm_ok.png')  # = UI/Basic.img/sysPop/button/BtOK
_GUIDE_STEPS = (GUIDE_NEXT_BUTTON, GUIDE_DECLINE_BUTTON, GUIDE_SKIP_CONFIRM_OK)

# ---------------------------------------------------------------------------
# Channel Grid Layout
# ---------------------------------------------------------------------------
_GRID_COLS = 8
_TOTAL_REGULAR_CHANNELS = 27

# Channel cell positions as fractions of frame width/height — same pattern
# as character_select.py's grid (_FIRST_CHAR_REL_X etc). Grid position is
# deterministic (not draggable/anchor-relative). Measured from a live v255
# 1366x768 client-area screenshot (capture.REFERENCE_WIDTH/HEIGHT): CH.1
# center (396, 318), column spacing 82px, row spacing 34px; all 27 predicted
# points rendered back onto the screenshot land inside their buttons.
_FIRST_CH_REL_X = 396 / 1366
_FIRST_CH_REL_Y = 318 / 768
_COL_STEP_REL = 82 / 1366
_ROW_STEP_REL = 34 / 768

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
_TH_WORLD = 0.80
_TH_HEADER = 0.80
_TH_SKIP_GUIDE = 0.80
_TH_GUIDE_STEP = 0.80
_GUIDE_MAX_STEPS = 5           # Next, I'm fine., OK, plus slack for a slow redraw
_GUIDE_STEP_DELAY = 1.5        # Dialog transition between guide steps
# The world list sits on the right; the character card on the left also reads "Bootes"
_WORLD_LIST_MIN_REL_X = 0.5

# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
_WORLD_CLICK_SETTLE = 1.5      # Wait after clicking world for channels to load
_CHANNEL_GRID_TIMEOUT = 10.0   # Max wait for channel grid to appear
_CHANNEL_CLICK_SETTLE = 1.0    # Wait after clicking a channel


class ChannelSelector(ScreenInterface):
    """
    Controller for the world/channel selection screen.

    Detects the Bootes world selector and channel grid, then selects
    a random non-VIP channel. Uses template matching on the Bootes
    world button and channel header as detection anchors.

    Usage:
        from src.login.channel_selector import channel_selector

        if channel_selector.is_active():
            channel_selector.select_channel()
    """

    VALID_STATES = frozenset({BotState.LOGIN_CHANNEL_SELECT})

    def __init__(self):
        super().__init__(name="ChannelSelect")

    # ------------------------------------------------------------------
    # ScreenInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the channel selection screen is visible.

        Checks for either the Bootes channel header (channels shown)
        or the Bootes world selector button (world list shown).
        """
        # Prefer channel header (more specific — channels are visible)
        if BOOTES_CHANNEL_HEADER is not None:
            result = self.detect_template(
                BOOTES_CHANNEL_HEADER, threshold=_TH_HEADER
            )
            if result.found:
                return result

        # Fall back to the world selector button (normal or selected)
        for template in (BOOTES_WORLD_SELECTOR, BOOTES_WORLD_SELECTED):
            if template is None:
                continue
            result = self.detect_template(template, threshold=_TH_WORLD)
            if result.found:
                return result

        return DetectionResult(found=False)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def select_channel(self) -> bool:
        """
        Select Bootes world and a random non-VIP channel.

        Flow:
            1. Click Bootes world button (if channel grid not visible)
            2. Wait for channel grid to appear
            3. Click a random channel (CH.1–CH.27, excluding VIP)

        Returns:
            True if a channel was clicked successfully.
        """
        if not self._check_state():
            return False

        # Step 1: Ensure channel grid is showing
        if not self._ensure_channel_grid():
            return False

        # Step 2: Click a random non-VIP channel
        return self._click_random_channel()

    # ------------------------------------------------------------------
    # Internal — World Selection
    # ------------------------------------------------------------------

    def _ensure_channel_grid(self) -> bool:
        """
        Ensure the Bootes channel grid is visible.

        If the grid is already showing (header detected), returns True.
        Otherwise clicks the Bootes world button (with retries) and
        waits for the channel grid to appear.

        Returns:
            True if channel grid is visible.
        """
        # Already showing?
        if self._detect_channel_header() is not None:
            print(f"[{self.name}] Channel grid already visible")
            return True

        # Try clicking Bootes world up to 3 times
        for attempt in range(1, 4):
            self._skip_guide_if_shown()
            if not self._click_bootes_world():
                return False

            adaptive_sleep(_WORLD_CLICK_SETTLE)

            # Check if channel grid appeared
            if self._wait_for_channel_grid(timeout=5.0):
                return True

            print(f"[{self.name}] Click attempt {attempt}/3 "
                  "did not open channel grid, retrying...")

        return False

    def _guide_shown(self) -> bool:
        if SKIP_GUIDE_BUTTON is None:
            return False
        return self.detect_template(SKIP_GUIDE_BUTTON, threshold=_TH_SKIP_GUIDE).found

    def _skip_guide_if_shown(self) -> bool:
        """Decline the character creation guide if it covers the world list.

        Clicks whichever guide button is showing (Next, I'm fine., OK) until the
        guide is gone. Returns True if the guide was shown and is now dismissed.
        """
        if not self._guide_shown():
            return False
        print(f"[{self.name}] Character creation guide shown, declining it...")
        for _ in range(_GUIDE_MAX_STEPS):
            if not self._click_guide_step():
                break
            adaptive_sleep(_GUIDE_STEP_DELAY)
            if not self._guide_shown():
                print(f"[{self.name}] Character creation guide skipped")
                return True
        print(f"[{self.name}] Could not dismiss the character creation guide")
        return False

    def _click_guide_step(self) -> bool:
        """Click the first guide dialog button found. False if none is showing."""
        for template in _GUIDE_STEPS:
            if template is not None and self.click_template(template, threshold=_TH_GUIDE_STEP):
                return True
        return False

    def _click_bootes_world(self) -> bool:
        """Click the Bootes world selector button in the world list.

        The "Bootes" text appears in two places: the character info card
        (bottom-left) and the world selector list (top-right). We pick
        the rightmost match to target the world selector button.
        """
        if BOOTES_WORLD_SELECTOR is None:
            print(f"[{self.name}] Bootes world selector template not loaded")
            return False

        print(f"[{self.name}] Clicking Bootes world...")

        # Move cursor out of the way before detection
        from src.common.ui_interfaces import CursorSafety
        CursorSafety.move_cursor_safe()
        adaptive_sleep(0.3)

        frame = config.capture.frame
        if frame is None:
            print(f"[{self.name}] No frame available")
            return False

        matches = self._world_button_matches(frame)
        if not matches:
            print(f"[{self.name}] Could not find Bootes world selector")
            return False

        best = max(matches, key=lambda p: p[0])
        print(f"[{self.name}] All matches: {[(round(m[0]),round(m[1])) for m in matches]}")

        window = config.capture.window
        target = (
            round(best[0] + window['left']),
            round(best[1] + window['top'])
        )
        print(f"[{self.name}] Using rightmost match at frame="
              f"({round(best[0])},{round(best[1])}), "
              f"click target={target}")

        operational_click(target, button='left')
        return True

    @staticmethod
    def _world_button_matches(frame: np.ndarray) -> list:
        """Bootes world-list button centers (normal or selected) in the right half.

        The character card on the left also shows "Bootes" in a similar button,
        so only matches inside the world list's half of the frame count.
        """
        min_x = frame.shape[1] * _WORLD_LIST_MIN_REL_X
        matches = []
        for template in (BOOTES_WORLD_SELECTOR, BOOTES_WORLD_SELECTED):
            if template is None:
                continue
            found = utils.multi_match_scaled(frame, template, threshold=_TH_WORLD)
            matches.extend(m for m in found if m[0] >= min_x)
        return matches

    def _wait_for_channel_grid(self,
                               timeout: float = _CHANNEL_GRID_TIMEOUT) -> bool:
        """Wait for the Bootes channel grid header to appear."""
        start = time.time()
        poll = 0.5

        while time.time() - start < timeout:
            if self._detect_channel_header() is not None:
                print(f"[{self.name}] Channel grid appeared")
                return True
            time.sleep(poll)

        print(f"[{self.name}] Channel grid did not appear "
              f"within {timeout:.0f}s")
        return False

    # ------------------------------------------------------------------
    # Internal — Channel Selection
    # ------------------------------------------------------------------

    def _click_random_channel(self) -> bool:
        """
        Click a random regular channel (CH.1–CH.27).

        Grid position is deterministic (not draggable, doesn't shift
        relative to the game window), so cell centers are computed as
        fractions of the frame's own dimensions — same pattern as
        character_select.py's character grid — rather than as pixel
        offsets from a detected header anchor.

        Returns:
            True if a channel was clicked.
        """
        frame = config.capture.frame
        if frame is None:
            print(f"[{self.name}] No frame available")
            return False
        frame_h, frame_w = frame.shape[:2]

        # Pick a random regular channel (exclude VIP)
        channel_num = random.randint(1, _TOTAL_REGULAR_CHANNELS)

        # Grid position (0-indexed)
        idx = channel_num - 1
        col = idx % _GRID_COLS
        row = idx // _GRID_COLS

        cell_x = round(frame_w * (_FIRST_CH_REL_X + col * _COL_STEP_REL))
        cell_y = round(frame_h * (_FIRST_CH_REL_Y + row * _ROW_STEP_REL))

        # Convert to screen coordinates
        window = config.capture.window
        target = (
            cell_x + window['left'],
            cell_y + window['top']
        )

        print(f"[{self.name}] Selecting CH.{channel_num} "
              f"(row={row}, col={col}), frame=({cell_x},{cell_y}), "
              f"click target={target}")
        operational_click(target, button='left', clicks=2)
        adaptive_sleep(_CHANNEL_CLICK_SETTLE)

        print(f"[{self.name}] ✓ Selected CH.{channel_num}")
        return True

    # ------------------------------------------------------------------
    # Internal — Detection Helpers
    # ------------------------------------------------------------------

    def _detect_channel_header(self) -> tuple | None:
        """
        Detect the Bootes channel header and return its center position.

        Uses multi_match directly instead of detect_template to avoid
        the leftmost-match default — the character info card on the left
        also contains "Bootes" text and could be picked erroneously.
        Selects the match closest to the horizontal center of the frame
        (where the channel grid panel appears).

        Returns:
            (x, y) center in frame coordinates, or None if not found.
        """
        if BOOTES_CHANNEL_HEADER is None:
            return None

        CursorSafety.move_cursor_safe()
        adaptive_sleep(timing.get('frame_stabilize'))

        frame = config.capture.frame
        if frame is None:
            return None

        matches = utils.multi_match_scaled(
            frame, BOOTES_CHANNEL_HEADER, threshold=_TH_HEADER
        )
        if not matches:
            return None

        if len(matches) > 1:
            # Pick the match closest to the horizontal center of the frame.
            # The channel grid is centered on screen; the character info
            # card (also showing "Bootes") is on the far left.
            frame_center_x = frame.shape[1] / 2
            best = min(matches, key=lambda p: abs(p[0] - frame_center_x))
            print(f"[{self.name}] Header matches: "
                  f"{[(round(m[0]),round(m[1])) for m in matches]}, "
                  f"picked center-most: ({round(best[0])},{round(best[1])})")
        else:
            best = matches[0]

        return best


# Singleton instance
channel_selector = ChannelSelector()
