"""
Game PIN Controller
====================

Controller for the 2nd password (PIN) entry dialog.
Replaces the old enter_pin.py with:
- Full keyboard support (0-9, a-z, A-Z, CASE, backspace)
- Same-key click optimization (skip re-matching consecutive identical chars)
- Pixel-diff verification on the input field ROI
- Timeout and retry logic (no infinite loops)

The PIN dialog appears during character swap and storage access.
"""

import os
import time
from typing import Optional, Tuple

import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press
from src.common.bot_state import BotState
from src.common.ui_interfaces import WindowInterface, DetectionResult, CursorSafety


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# Password dialog header (anchor for detection and ROI positioning)
PASSWORD_HEADER = load_template('password_header.png')

# OK / Cancel buttons
OK_BUTTON = load_template('ok_button.png')

# CASE toggle button
KEY_CASE = load_template('key_case.png')

# Digit key templates (0-9) — loaded quietly, summarized below
DIGIT_KEYS = {}
for _d in range(10):
    _tmpl = load_template(f'key_{_d}.png', quiet=True)
    if _tmpl is not None:
        DIGIT_KEYS[str(_d)] = _tmpl

# Letter key templates (lowercase a-z)
LOWER_KEYS = {}
for _c in range(ord('a'), ord('z') + 1):
    _ch = chr(_c)
    _tmpl = load_template(f'key_{_ch}.png', quiet=True)
    if _tmpl is not None:
        LOWER_KEYS[_ch] = _tmpl

# Letter key templates (uppercase A-Z)
UPPER_KEYS = {}
for _c in range(ord('a'), ord('z') + 1):
    _ch = chr(_c)
    _tmpl = load_template(f'key_{_ch}_upper.png', quiet=True)
    if _tmpl is not None:
        UPPER_KEYS[_ch.upper()] = _tmpl

# Backspace key template
KEY_BACKSPACE = load_template('key_backspace.png', quiet=True)

# Summarize loaded key templates (avoid 59 individual warnings)
_loaded = len(DIGIT_KEYS) + len(LOWER_KEYS) + len(UPPER_KEYS) + (1 if KEY_BACKSPACE is not None else 0)
_expected = 10 + 26 + 26 + 1  # digits + lower + upper + backspace
if _loaded < _expected:
    print(f"[GamePin] Key templates: {_loaded}/{_expected} loaded "
          f"(missing templates won't affect login, only PIN entry)")

# Threshold for key matching
_TH_HEADER = 0.90
_TH_KEY = 0.85

# Input field ROI offset relative to password header center
# (dx, dy, width, height) — the dot area below "ENTER YOUR 2ND PASSWORD"
# dx is negative to start left of center, capturing the full input width
_INPUT_ROI_OFFSET = (-125, 75, 250, 25)

# Retry / timeout constants
_MAX_KEY_RETRIES = 3
_DIALOG_TIMEOUT = 10.0
_KEY_FIND_TIMEOUT = 5.0
_POST_CLICK_DELAY = 0.25
_PIXEL_DIFF_THRESHOLD = 50  # Sum of absolute pixel differences to detect a change


class GamePin(WindowInterface):
    """
    Controller for the 2nd password (PIN) entry dialog.

    Features:
        - Full keyboard support (digits 0-9, letters a-z/A-Z)
        - Same-key optimization: caches last clicked position
        - Pixel-diff verification: confirms each click registered
        - CASE state tracking: toggles only when needed
        - Timeouts: no infinite loops

    Usage:
        from src.game import game_pin

        if game_pin.enter_pin():
            print("PIN entered successfully")
    """

    VALID_STATES = frozenset({BotState.IDLE, BotState.LOGIN_CHARACTER_SELECT})

    def __init__(self):
        super().__init__(name="GamePin")
        self._is_uppercase = False
        self._last_char: Optional[str] = None
        self._last_click_pos: Optional[Tuple[int, int]] = None
        self._header_pos: Optional[Tuple[int, int]] = None

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect if the PIN dialog is visible via the password header."""
        return self.detect_template(PASSWORD_HEADER, threshold=_TH_HEADER)

    def _do_open(self) -> bool:
        """PIN dialog is opened by the game, not by user action."""
        return False

    def _do_close(self) -> bool:
        """Close PIN dialog by pressing ESC or clicking Cancel."""
        operational_press('escape', 1, down_time=0.1)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enter_pin(self, pin: str = None) -> bool:
        """
        Enter the 2nd password into the PIN dialog.

        Args:
            pin: The PIN string to enter. If None, reads from GUI settings
                 or falls back to 2ND_PASSWORD env var.

        Returns:
            True if PIN was entered and submitted successfully.
        """
        if pin is None:
            pin = self._get_pin()

        if not pin:
            print(f"[{self.name}] No PIN configured. Set 2ND_PASSWORD env var or configure in GUI.")
            return False

        # Wait for dialog to appear
        if not self.wait_for_dialog(timeout=_DIALOG_TIMEOUT):
            print(f"[{self.name}] PIN dialog did not appear within {_DIALOG_TIMEOUT}s")
            return False

        # Locate the header for ROI anchoring
        self._header_pos = self._find_header_position()
        if self._header_pos is None:
            print(f"[{self.name}] Could not locate password header for ROI")
            return False

        # Reset state for this entry session
        self._is_uppercase = False
        self._last_char = None
        self._last_click_pos = None

        # Move cursor to header area (safe anchor point)
        self._move_to_header()

        print(f"[{self.name}] Entering PIN ({len(pin)} chars)...")

        # Enter each character
        for i, char in enumerate(pin):
            if not self._enter_char(char):
                print(f"[{self.name}] Failed to enter char {i + 1}/{len(pin)}")
                return False

        # Submit by pressing Enter (OK button)
        adaptive_sleep(0.3)
        operational_press('enter', 1, down_time=0.5)
        adaptive_sleep(1.0)

        print(f"[{self.name}] PIN submitted successfully")
        return True

    def wait_for_dialog(self, timeout: float = _DIALOG_TIMEOUT) -> bool:
        """
        Wait for the PIN dialog to appear.

        Args:
            timeout: Maximum seconds to wait.

        Returns:
            True if dialog appeared within timeout.
        """
        return self.wait_until_open(timeout=timeout)

    # ------------------------------------------------------------------
    # Internal — Character Entry
    # ------------------------------------------------------------------

    def _enter_char(self, char: str) -> bool:
        """
        Enter a single character by finding and clicking the appropriate key.

        Handles CASE toggling for uppercase/lowercase and uses same-key
        optimization when consecutive characters match.

        Args:
            char: Single character to enter (digit, letter, etc.)

        Returns:
            True if the character was entered successfully.
        """
        if char.isdigit():
            return self._click_digit(char)
        elif char.isalpha():
            return self._click_letter(char)
        else:
            print(f"[{self.name}] Unsupported character: '{char}'")
            return False

    def _click_digit(self, digit: str) -> bool:
        """Click a digit key (0-9)."""
        # Same-key optimization
        if digit == self._last_char and self._last_click_pos is not None:
            return self._click_cached(digit)

        template = DIGIT_KEYS.get(digit)
        if template is None:
            print(f"[{self.name}] No template for digit '{digit}'")
            return False

        return self._find_and_click(digit, template)

    def _click_letter(self, letter: str) -> bool:
        """Click a letter key (a-z or A-Z), toggling CASE if needed."""
        need_upper = letter.isupper()

        # Toggle CASE if the current state doesn't match
        if need_upper != self._is_uppercase:
            if not self._toggle_case():
                print(f"[{self.name}] Failed to toggle CASE for '{letter}'")
                return False

        # Same-key optimization (case-sensitive)
        if letter == self._last_char and self._last_click_pos is not None:
            return self._click_cached(letter)

        # Find the key template
        if need_upper:
            template = UPPER_KEYS.get(letter)
            # Fallback: try lowercase template (position is the same, just face differs)
            if template is None:
                template = LOWER_KEYS.get(letter.lower())
        else:
            template = LOWER_KEYS.get(letter)

        if template is None:
            print(f"[{self.name}] No template for letter '{letter}'")
            return False

        return self._find_and_click(letter, template)

    def _toggle_case(self) -> bool:
        """
        Click the CASE button to toggle between uppercase and lowercase.

        Updates internal _is_uppercase state on success.

        Returns:
            True if CASE was toggled successfully.
        """
        if KEY_CASE is None:
            print(f"[{self.name}] No CASE template loaded")
            return False

        for attempt in range(_MAX_KEY_RETRIES):
            pos = self._find_key(KEY_CASE)
            if pos is None:
                print(f"[{self.name}] CASE button not found (attempt {attempt + 1})")
                adaptive_sleep(0.3)
                continue

            self._click_at(pos)
            adaptive_sleep(_POST_CLICK_DELAY)

            # CASE toggle doesn't change the input field, so we just trust the click
            self._is_uppercase = not self._is_uppercase
            # Invalidate cache since key faces changed
            self._last_char = None
            self._last_click_pos = None
            return True

        return False

    # ------------------------------------------------------------------
    # Internal — Click Mechanics
    # ------------------------------------------------------------------

    def _find_and_click(self, char: str, template: np.ndarray) -> bool:
        """
        Find a key template and click it, with pixel-diff verification.

        Args:
            char: The character being entered (for logging and caching).
            template: The template image of the key to find.

        Returns:
            True if the key was found, clicked, and the input field changed.
        """
        before_roi = self._get_input_roi()

        for attempt in range(_MAX_KEY_RETRIES):
            pos = self._find_key(template)
            if pos is None:
                print(f"[{self.name}] Key '{char}' not found (attempt {attempt + 1})")
                adaptive_sleep(0.3)
                continue

            self._click_at(pos)
            adaptive_sleep(_POST_CLICK_DELAY)

            # Verify the input field changed (a dot appeared)
            if self._verify_input_changed(before_roi):
                # Cache for same-key optimization
                self._last_char = char
                self._last_click_pos = pos
                self._move_to_header()
                return True

            print(f"[{self.name}] Key '{char}' click didn't register (attempt {attempt + 1})")
            adaptive_sleep(0.2)

        return False

    def _click_cached(self, char: str) -> bool:
        """
        Click the cached position for same-key optimization.

        Uses pixel-diff to verify the click registered.

        Args:
            char: The character for logging.

        Returns:
            True if the cached click succeeded.
        """
        before_roi = self._get_input_roi()

        for attempt in range(_MAX_KEY_RETRIES):
            self._click_at(self._last_click_pos)
            adaptive_sleep(_POST_CLICK_DELAY)

            if self._verify_input_changed(before_roi):
                self._move_to_header()
                return True

            print(f"[{self.name}] Cached click for '{char}' failed (attempt {attempt + 1})")
            # Cached position may be stale, fall back to full search
            if attempt == 0:
                self._last_click_pos = None
                self._last_char = None

            adaptive_sleep(0.2)

        # Final fallback: try full template matching
        if char.isdigit():
            template = DIGIT_KEYS.get(char)
        elif char.isupper():
            template = UPPER_KEYS.get(char) or LOWER_KEYS.get(char.lower())
        else:
            template = LOWER_KEYS.get(char)

        if template is not None:
            return self._find_and_click(char, template)

        return False

    def _find_key(self, template: np.ndarray) -> Optional[Tuple[int, int]]:
        """
        Find a key template in the current frame.

        Args:
            template: Key template image.

        Returns:
            (x, y) screen coordinates of the key, or None if not found.
        """
        start = time.time()
        while time.time() - start < _KEY_FIND_TIMEOUT:
            frame = config.capture.frame
            if frame is None:
                adaptive_sleep(0.2)
                continue

            matches = utils.multi_match(frame, template, threshold=_TH_KEY)
            if matches:
                best = min(matches, key=lambda p: p[0])
                window = config.capture.window
                return (
                    round(best[0] + window['left']),
                    round(best[1] + window['top'])
                )
            adaptive_sleep(0.3)

        return None

    def _click_at(self, pos: Tuple[int, int]):
        """Click at a screen position."""
        operational_click(pos, button='left')

    def _move_to_header(self):
        """Move cursor to a safe position between clicks so keys remain visible."""
        CursorSafety.move_cursor_safe()
        adaptive_sleep(0.1)

    # ------------------------------------------------------------------
    # Internal — Verification
    # ------------------------------------------------------------------

    def _get_input_roi(self) -> Optional[np.ndarray]:
        """
        Capture the input field ROI for pixel-diff verification.

        The ROI is positioned relative to the password header anchor.

        Returns:
            Cropped numpy array of the input field region, or None.
        """
        if self._header_pos is None:
            return None

        frame = config.capture.frame
        if frame is None:
            return None

        window = config.capture.window
        dx, dy, w, h = _INPUT_ROI_OFFSET

        # Convert header screen pos to frame coordinates
        frame_x = self._header_pos[0] - window['left'] + dx
        frame_y = self._header_pos[1] - window['top'] + dy

        # Clamp to frame bounds
        frame_h, frame_w = frame.shape[:2]
        x1 = max(0, int(frame_x))
        y1 = max(0, int(frame_y))
        x2 = min(frame_w, int(frame_x + w))
        y2 = min(frame_h, int(frame_y + h))

        if x2 <= x1 or y2 <= y1:
            return None

        return frame[y1:y2, x1:x2].copy()

    def _verify_input_changed(self, before_roi: Optional[np.ndarray]) -> bool:
        """
        Check if the input field changed after a key click.

        Compares the before/after ROI pixel values. A change indicates
        a new dot appeared (key was accepted).

        Args:
            before_roi: Input field ROI captured before the click.

        Returns:
            True if a change was detected (key accepted).
        """
        if before_roi is None:
            # No ROI available — assume success (graceful degradation)
            return True

        adaptive_sleep(0.15)  # Brief wait for UI to update
        after_roi = self._get_input_roi()

        if after_roi is None:
            return True  # Can't verify — assume success

        # Handle potential size mismatch (frame shift)
        if before_roi.shape != after_roi.shape:
            return True  # Sizes differ — something changed

        diff = np.sum(np.abs(before_roi.astype(int) - after_roi.astype(int)))
        return diff > _PIXEL_DIFF_THRESHOLD

    # ------------------------------------------------------------------
    # Internal — Helpers
    # ------------------------------------------------------------------

    def _find_header_position(self) -> Optional[Tuple[int, int]]:
        """Find the password header position in screen coordinates."""
        if PASSWORD_HEADER is None:
            return None

        frame = config.capture.frame
        if frame is None:
            return None

        matches = utils.multi_match(frame, PASSWORD_HEADER, threshold=_TH_HEADER)
        if not matches:
            return None

        best = min(matches, key=lambda p: p[0])
        window = config.capture.window
        return (
            round(best[0] + window['left']),
            round(best[1] + window['top'])
        )

    def _get_pin(self) -> str:
        """
        Get the PIN from GUI settings or environment variable.

        Priority:
            1. GUI settings (if available)
            2. 2ND_PASSWORD env var
            3. Empty string (no PIN configured)
        """
        # Try GUI settings first
        gui_pin = getattr(config, 'pin', None)
        if gui_pin:
            return gui_pin

        # Fallback to env var
        return os.getenv('2ND_PASSWORD', '')


# Singleton instance
game_pin = GamePin()
