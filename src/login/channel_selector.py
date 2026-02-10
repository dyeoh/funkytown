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

Channel grid layout (5 columns × 6 rows):
    Row 0: CH.1   CH.2   CH.3   CH.4   CH.5
    Row 1: CH.6   CH.7   CH.8   CH.9   CH.10
    Row 2: CH.11  CH.12  CH.13  CH.14  CH.15
    Row 3: CH.16  CH.17  CH.18  CH.19  CH.20
    Row 4: CH.21  CH.22  CH.23  CH.24  CH.25
    Row 5: CH.26  CH.27  VIP1   VIP2   VIP3
"""

import os
import random
import time
from typing import Optional

import cv2
import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.vkeys import operational_click
from src.common.bot_state import BotState
from src.common.ui_interfaces import ScreenInterface, DetectionResult, CursorSafety


# ---------------------------------------------------------------------------
# Asset loader (src/login/assets/)
# ---------------------------------------------------------------------------
_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> Optional[np.ndarray]:
    """Load a template from src/login/assets/."""
    path = os.path.join(_LOGIN_ASSETS_DIR, filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    template = cv2.imread(path, flag)
    if template is None:
        print(f"[!] Warning: Failed to load channel template: {filename}")
    return template


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
BOOTES_WORLD_SELECTOR = _load_login_template('bootes_world_selector.png')
BOOTES_CHANNEL_HEADER = _load_login_template('bootes_channel_header.png')

# ---------------------------------------------------------------------------
# Channel Grid Layout
# ---------------------------------------------------------------------------
_GRID_COLS = 5
_TOTAL_REGULAR_CHANNELS = 27

# Offsets from bootes_channel_header center to CH.1 center (pixels).
# These define the anchor point for the entire channel grid.
# Tune these if the grid clicks are off-target.
_CH1_OFFSET_X = -25
_CH1_OFFSET_Y = 40

# Spacing between channel cell centers
_COL_STEP = 78
_ROW_STEP = 32

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
_TH_WORLD = 0.80
_TH_HEADER = 0.80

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

        # Fall back to world selector button
        if BOOTES_WORLD_SELECTOR is not None:
            result = self.detect_template(
                BOOTES_WORLD_SELECTOR, threshold=_TH_WORLD
            )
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
            if not self._click_bootes_world():
                return False

            adaptive_sleep(_WORLD_CLICK_SETTLE)

            # Check if channel grid appeared
            if self._wait_for_channel_grid(timeout=5.0):
                return True

            print(f"[{self.name}] Click attempt {attempt}/3 "
                  "did not open channel grid, retrying...")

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

        matches = utils.multi_match(
            frame, BOOTES_WORLD_SELECTOR, threshold=_TH_WORLD
        )
        if not matches:
            print(f"[{self.name}] Could not find Bootes world selector")
            return False

        # Pick the RIGHTMOST match — the world selector list is on the
        # right side of the screen, not the character card on the left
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

        Uses the Bootes channel header as an anchor point and computes
        the pixel position of the target channel cell from grid offsets.

        Returns:
            True if a channel was clicked.
        """
        header_pos = self._detect_channel_header()
        if header_pos is None:
            print(f"[{self.name}] Cannot find channel header for positioning")
            return False

        # Pick a random regular channel (exclude VIP)
        channel_num = random.randint(1, _TOTAL_REGULAR_CHANNELS)

        # Grid position (0-indexed)
        idx = channel_num - 1
        col = idx % _GRID_COLS
        row = idx // _GRID_COLS

        # Cell center relative to header center
        cell_x = _CH1_OFFSET_X + col * _COL_STEP
        cell_y = _CH1_OFFSET_Y + row * _ROW_STEP

        # Convert to screen coordinates
        window = config.capture.window
        target = (
            round(header_pos[0] + window['left'] + cell_x),
            round(header_pos[1] + window['top'] + cell_y)
        )

        print(f"[{self.name}] Selecting CH.{channel_num} "
              f"(row={row}, col={col})")
        print(f"[{self.name}] Header at frame=({round(header_pos[0])},"
              f"{round(header_pos[1])}), "
              f"cell_offset=({cell_x},{cell_y}), "
              f"click target={target}")
        operational_click(target, button='left', clicks=2)
        adaptive_sleep(_CHANNEL_CLICK_SETTLE)

        print(f"[{self.name}] ✓ Selected CH.{channel_num}")
        return True

    # ------------------------------------------------------------------
    # Internal — Detection Helpers
    # ------------------------------------------------------------------

    def _detect_channel_header(self) -> Optional[tuple]:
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

        matches = utils.multi_match(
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
