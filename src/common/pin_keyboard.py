"""
Reusable PIN Keyboard
======================

Shared on-screen keyboard controller for the 2nd password (PIN) entry
dialog. The PIN keyboard appears in multiple contexts (login character
select, in-game character swap, storage access) with identical layouts
except for the CASE toggle button, which has a different visual style
during login vs. in-game.

This module owns:
    - Template loading from ``assets/pin/``
    - Key finding, clicking, and pixel-diff verification
    - CASE toggle with multi-template support
    - Same-key click caching

Callers (``GamePin``, future ``LoginPin``) provide:
    - Detection of the password header (context-specific anchoring)
    - State validation and dialog lifecycle

Usage:
    from src.common.pin_keyboard import pin_keyboard

    # Caller locates the header, then delegates entry:
    pin_keyboard.enter_pin(pin_string, header_pos)
"""

import time

import numpy as np

from src.common import config, utils
from src.common.templates import load_template
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import CursorSafety
from src.common.vkeys import operational_click


def _load_pin_template(filename: str, quiet: bool = False) -> np.ndarray | None:
    """Load a template image from ``assets/pin/``."""
    return load_template(f'pin/{filename}', quiet=quiet)


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------

# Password dialog header (anchor for detection and ROI positioning)
PIN_HEADER = _load_pin_template('header.png')

# CASE toggle variants (login vs in-game look different)
CASE_TEMPLATES: list[np.ndarray] = []
for _case_file in ('key_case_game.png', 'key_case_login.png'):
    _tmpl = _load_pin_template(_case_file, quiet=True)
    if _tmpl is not None:
        CASE_TEMPLATES.append(_tmpl)

if not CASE_TEMPLATES:
    print("[PinKeyboard] Warning: No CASE toggle templates loaded")

# Digit key templates (0-9)
DIGIT_KEYS: dict[str, np.ndarray] = {}
for _d in range(10):
    _tmpl = _load_pin_template(f'key_{_d}.png', quiet=True)
    if _tmpl is not None:
        DIGIT_KEYS[str(_d)] = _tmpl

# Letter key templates (lowercase a-z)
LOWER_KEYS: dict[str, np.ndarray] = {}
for _c in range(ord('a'), ord('z') + 1):
    _ch = chr(_c)
    _tmpl = _load_pin_template(f'key_{_ch}.png', quiet=True)
    if _tmpl is not None:
        LOWER_KEYS[_ch] = _tmpl

# Letter key templates (uppercase A-Z)
UPPER_KEYS: dict[str, np.ndarray] = {}
for _c in range(ord('a'), ord('z') + 1):
    _ch = chr(_c)
    _tmpl = _load_pin_template(f'key_{_ch}_upper.png', quiet=True)
    if _tmpl is not None:
        UPPER_KEYS[_ch.upper()] = _tmpl

# Backspace key template
KEY_BACKSPACE = _load_pin_template('key_backspace.png', quiet=True)

# Summarize loaded templates
_loaded = (len(DIGIT_KEYS) + len(LOWER_KEYS) + len(UPPER_KEYS)
           + (1 if KEY_BACKSPACE else 0))
_expected = 10 + 26 + 26 + 1  # digits + lower + upper + backspace
if _loaded < _expected:
    print(f"[PinKeyboard] Key templates: {_loaded}/{_expected} loaded "
          f"(missing templates won't affect login, only PIN entry)")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_TH_KEY = 0.85

# Input field ROI offset relative to password header center, in reference
# client pixels (1366x768) — the dot area below "ENTER YOUR 2ND PASSWORD".
# (dx, dy, width, height); scaled to the live client in _get_input_roi().
_INPUT_ROI_OFFSET = (-125, 75, 250, 25)

_MAX_KEY_RETRIES = 3
_KEY_FIND_TIMEOUT = 5.0
_POST_CLICK_DELAY = 0.25
_PIXEL_DIFF_THRESHOLD = 50


class PinKeyboard:
    """
    Reusable on-screen keyboard for PIN entry dialogs.

    Handles digit/letter key clicking, CASE toggling (with multiple
    template variants), same-key caching, and pixel-diff verification.

    The keyboard layout is identical across all PIN contexts; only the
    CASE toggle button visual differs between login and in-game.

    Usage:
        from src.common.pin_keyboard import pin_keyboard

        header_pos = (x, y)  # screen coords of the password header
        pin_keyboard.enter_pin("myPin123", header_pos)
    """

    def __init__(self):
        self._is_uppercase = False
        self._last_char: str | None = None
        self._last_click_pos: tuple[int, int] | None = None
        self._header_pos: tuple[int, int] | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enter_pin(self, pin: str,
                   header_pos: tuple[int, int] | None = None) -> bool:
        """
        Enter a PIN string by clicking on-screen keyboard keys.

        Args:
            pin: The PIN string to enter.
            header_pos: Screen coordinates (x, y) of the password header,
                        used to anchor the input-field ROI for pixel-diff
                        verification. If None, verification is skipped
                        (clicks are assumed to succeed).

        Returns:
            True if all characters were entered successfully.
        """
        self._header_pos = header_pos
        self._is_uppercase = False
        self._last_char = None
        self._last_click_pos = None

        CursorSafety.move_cursor_safe()
        adaptive_sleep(0.1)

        print(f"[PinKeyboard] Entering PIN ({len(pin)} chars)...")

        for i, char in enumerate(pin):
            if not self._enter_char(char):
                print(f"[PinKeyboard] Failed to enter char {i + 1}/{len(pin)}")
                return False

        print(f"[PinKeyboard] All {len(pin)} chars entered")
        return True

    # ------------------------------------------------------------------
    # Character Entry
    # ------------------------------------------------------------------

    def _enter_char(self, char: str) -> bool:
        """Enter a single character by finding and clicking the key."""
        if char.isdigit():
            return self._click_digit(char)
        elif char.isalpha():
            return self._click_letter(char)
        else:
            print(f"[PinKeyboard] Unsupported character: '{char}'")
            return False

    def _click_digit(self, digit: str) -> bool:
        """Click a digit key (0-9)."""
        if digit == self._last_char and self._last_click_pos is not None:
            return self._click_cached(digit)

        template = DIGIT_KEYS.get(digit)
        if template is None:
            print(f"[PinKeyboard] No template for digit '{digit}'")
            return False

        return self._find_and_click(digit, template)

    def _click_letter(self, letter: str) -> bool:
        """Click a letter key (a-z or A-Z), toggling CASE if needed."""
        need_upper = letter.isupper()

        if need_upper != self._is_uppercase and not self._toggle_case():
            print(f"[PinKeyboard] Failed to toggle CASE for '{letter}'")
            return False

        # Case-insensitive: same physical key regardless of case
        if (self._last_char is not None
                and letter.lower() == self._last_char.lower()
                and self._last_click_pos is not None):
            return self._click_cached(letter)

        if need_upper:
            template = UPPER_KEYS.get(letter)
            if template is None:
                template = LOWER_KEYS.get(letter.lower())
        else:
            template = LOWER_KEYS.get(letter)

        if template is None:
            print(f"[PinKeyboard] No template for letter '{letter}'")
            return False

        return self._find_and_click(letter, template)

    def _toggle_case(self) -> bool:
        """
        Click the CASE button to toggle uppercase/lowercase.

        Tries all loaded CASE button variants (login and in-game look
        different) until one matches.
        """
        if not CASE_TEMPLATES:
            print("[PinKeyboard] No CASE templates loaded")
            return False

        for attempt in range(_MAX_KEY_RETRIES):
            # Try each CASE button variant
            for case_tmpl in CASE_TEMPLATES:
                pos = self._find_key(case_tmpl)
                if pos is not None:
                    self._click_at(pos)
                    adaptive_sleep(_POST_CLICK_DELAY)
                    self._is_uppercase = not self._is_uppercase
                    # Preserve cached click position — key positions
                    # don't change when toggling case
                    CursorSafety.move_cursor_safe()
                    adaptive_sleep(0.1)
                    return True

            print(f"[PinKeyboard] CASE button not found "
                  f"(attempt {attempt + 1})")
            adaptive_sleep(0.3)

        return False

    # ------------------------------------------------------------------
    # Click Mechanics
    # ------------------------------------------------------------------

    def _find_and_click(self, char: str, template: np.ndarray) -> bool:
        """Find a key template and click it, with pixel-diff verification."""
        before_roi = self._get_input_roi()

        for attempt in range(_MAX_KEY_RETRIES):
            pos = self._find_key(template)
            if pos is None:
                print(f"[PinKeyboard] Key '{char}' not found "
                      f"(attempt {attempt + 1})")
                CursorSafety.move_cursor_safe()
                adaptive_sleep(0.3)
                continue

            self._click_at(pos)
            adaptive_sleep(_POST_CLICK_DELAY)

            if self._verify_input_changed(before_roi):
                self._last_char = char
                self._last_click_pos = pos
                CursorSafety.move_cursor_safe()
                adaptive_sleep(0.1)
                return True

            print(f"[PinKeyboard] Key '{char}' click didn't register "
                  f"(attempt {attempt + 1})")
            # Move cursor away so next template match isn't obstructed
            CursorSafety.move_cursor_safe()
            adaptive_sleep(0.2)

        return False

    def _click_cached(self, char: str) -> bool:
        """Click the cached position for same-key optimization."""
        before_roi = self._get_input_roi()

        for attempt in range(_MAX_KEY_RETRIES):
            self._click_at(self._last_click_pos)
            adaptive_sleep(_POST_CLICK_DELAY)

            if self._verify_input_changed(before_roi):
                self._last_char = char
                CursorSafety.move_cursor_safe()
                adaptive_sleep(0.1)
                return True

            print(f"[PinKeyboard] Cached click for '{char}' failed "
                  f"(attempt {attempt + 1})")
            adaptive_sleep(0.2)

        # All cached attempts failed — clear cache and move cursor
        # away so template matching can find keys unobstructed
        self._last_click_pos = None
        self._last_char = None
        CursorSafety.move_cursor_safe()
        adaptive_sleep(0.1)

        # Fall back to full template matching
        if char.isdigit():
            template = DIGIT_KEYS.get(char)
        elif char.isupper():
            template = UPPER_KEYS.get(char) or LOWER_KEYS.get(char.lower())
        else:
            template = LOWER_KEYS.get(char)

        if template is not None:
            return self._find_and_click(char, template)

        return False

    def _find_key(self, template: np.ndarray) -> tuple[int, int] | None:
        """Find a key template in the current frame, return screen coords."""
        start = time.perf_counter()
        while time.perf_counter() - start < _KEY_FIND_TIMEOUT:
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

    def _click_at(self, pos: tuple[int, int]):
        """Click at a screen position."""
        operational_click(pos, button='left')

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    def _get_input_roi(self) -> np.ndarray | None:
        """Capture the input field ROI for pixel-diff verification."""
        if self._header_pos is None:
            return None

        frame = config.capture.frame
        if frame is None:
            return None

        window = config.capture.window
        if window is None:
            return None

        # Offsets are reference-client pixels; scale them to the live client or
        # the diff samples the wrong rectangle and every keypress reads as
        # "didn't register".
        ref_dx, ref_dy, ref_w, ref_h = _INPUT_ROI_OFFSET
        dx, dy = utils.scale_offset(ref_dx, ref_dy)
        w, h = utils.scale_offset(ref_w, ref_h)

        frame_x = self._header_pos[0] - window['left'] + dx
        frame_y = self._header_pos[1] - window['top'] + dy

        frame_h, frame_w = frame.shape[:2]
        x1 = max(0, int(frame_x))
        y1 = max(0, int(frame_y))
        x2 = min(frame_w, int(frame_x + w))
        y2 = min(frame_h, int(frame_y + h))

        if x2 <= x1 or y2 <= y1:
            return None

        return frame[y1:y2, x1:x2].copy()

    def _verify_input_changed(self, before_roi: np.ndarray | None) -> bool:
        """Check if the input field changed after a key click."""
        if before_roi is None:
            return True

        adaptive_sleep(0.15)
        after_roi = self._get_input_roi()

        if after_roi is None:
            return True

        if before_roi.shape != after_roi.shape:
            return True

        diff = np.sum(np.abs(before_roi.astype(int) - after_roi.astype(int)))
        return diff > _PIXEL_DIFF_THRESHOLD


# Singleton instance
pin_keyboard = PinKeyboard()
