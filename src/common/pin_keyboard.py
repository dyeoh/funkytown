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

import cv2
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

# In-game (Character Switch) keypad caps, cut from the live v255 dialog
# (assets/pin/game). Kept apart from the login crops above: the login keypad is
# drawn slightly differently. Uppercase sits on the same caps once CASE toggles.
CAP_KEYS: dict[str, np.ndarray] = {}
for _key in [str(_d) for _d in range(10)] + [chr(_c) for _c in range(ord('a'), ord('z') + 1)]:
    _tmpl = _load_pin_template(f'game/key_{_key}.png', quiet=True)
    if _tmpl is not None:
        CAP_KEYS[_key] = _tmpl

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
# Measured on the v255 in-game dialog (Character Switch): the "PASSWORD" title
# matches at (431, 214) and the white input field spans x 590-775, y 294-312.
# (The old (-125, 75, 250, 25) sat left of the field, over the animated
# character behind the dialog, so clicks "registered" at random.)
_INPUT_ROI_OFFSET = (159, 80, 186, 19)

_MAX_KEY_RETRIES = 3
_KEY_FIND_TIMEOUT = 5.0
# A click that hasn't shown up in the input field yet gets this much longer
# before it counts as missed. A missed click is never re-clicked: a "missed"
# click that did register types an extra character, and a wrong 2nd password
# counts toward the account lockout, while abandoning the dialog costs nothing.
_SLOW_REGISTER_WAIT = 0.8
_POST_CLICK_DELAY = 0.25
_PIXEL_DIFF_THRESHOLD = 50
# Each typed character shows as a small grey '*' (~4x4 px); the text cursor is
# a 1 px wide, 12 px tall bar that blinks, so the check counts star-shaped dark
# blobs instead of diffing pixels (which the blinking cursor trips).
# Keypad grid of the v255 2nd-password dialog, relative to the "PASSWORD" title
# centre (reference px). The decoy (blank) keys move each time the dialog opens,
# so caps are labelled per entry by comparing each cap with every key image:
# searching the frame for one key's image also hits other caps (they differ
# only by a small glyph), and the old leftmost-match rule picked wrong keys.
_GRID_X0 = -16
_GRID_PITCH = 45
_GRID_ROW_DY = (131, 176, 219, 262)
_GRID_COLS = 12
_CAP_SIZE = (41, 37)      # cap w, h; templates are the cap minus a 2 px border
_CAP_INSET = 2
_CAP_SLACK = 3            # px of search room around each cap
_TH_CAP = 0.85            # a cap's best key image must score this ...
_CAP_MARGIN = 0.03        # ... and beat the next-best key image by this
_STAR_DARK_MAX = 200     # grey level below which a field pixel is ink
_STAR_MIN_WIDTH = 2      # narrower ink is the text cursor
_STAR_MAX_HEIGHT = 9     # taller ink is the text cursor
_FIELD_INSET = (5, 3)    # skip the field's rounded border (x, y)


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
        # Log lines name the character's position ("2/4"), never the character
        self._position = ""
        self._keymap: dict[str, tuple[int, int]] = {}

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

        self._keymap = self._read_keypad()
        if self._keymap:
            print(f"[PinKeyboard] Keypad: {len(self._keymap)}/{len(CAP_KEYS)} keys located")

        print(f"[PinKeyboard] Entering PIN ({len(pin)} chars)...")

        for i, char in enumerate(pin):
            self._position = f"{i + 1}/{len(pin)}"
            if not self._enter_char(char):
                print(f"[PinKeyboard] Failed to enter char {self._position}")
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
            print(f"[PinKeyboard] Unsupported character at {self._position}")
            return False

    def _click_digit(self, digit: str) -> bool:
        """Click a digit key (0-9)."""
        if digit == self._last_char and self._last_click_pos is not None:
            return self._click_cached(digit)

        template = DIGIT_KEYS.get(digit)
        if template is None:
            print(f"[PinKeyboard] No key template for char {self._position}")
            return False

        return self._find_and_click(digit, template)

    def _click_letter(self, letter: str) -> bool:
        """Click a letter key (a-z or A-Z), toggling CASE if needed."""
        need_upper = letter.isupper()

        if need_upper != self._is_uppercase and not self._toggle_case():
            print(f"[PinKeyboard] Failed to toggle CASE for char {self._position}")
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
            print(f"[PinKeyboard] No key template for char {self._position}")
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
        """Find a key and click it once; verify it registered.

        Retries only while the key can't be found (nothing clicked yet). Once
        clicked, a click that doesn't verify is never repeated (see
        _SLOW_REGISTER_WAIT): the caller abandons the dialog instead.
        """
        before_roi = self._get_input_roi()

        mapped = self._keymap.get(char.lower())
        if mapped is not None:
            return self._click_and_verify(char, mapped, before_roi)

        for attempt in range(_MAX_KEY_RETRIES):
            pos = self._find_key(template)
            if pos is not None:
                return self._click_and_verify(char, pos, before_roi)
            print(f"[PinKeyboard] Key for char {self._position} not found "
                  f"(attempt {attempt + 1})")
            CursorSafety.move_cursor_safe()
            adaptive_sleep(0.3)

        return False

    def _click_cached(self, char: str) -> bool:
        """Click the cached position again (same key as the previous char)."""
        return self._click_and_verify(char, self._last_click_pos, self._get_input_roi())

    def _click_and_verify(self, char: str, pos: tuple[int, int], before_roi) -> bool:
        """One click at POS; True once the input field shows it."""
        self._click_at(pos)
        adaptive_sleep(_POST_CLICK_DELAY)

        registered = self._verify_input_changed(before_roi)
        if not registered:
            adaptive_sleep(_SLOW_REGISTER_WAIT)
            registered = self._verify_input_changed(before_roi)

        CursorSafety.move_cursor_safe()
        adaptive_sleep(0.1)
        if not registered:
            print(f"[PinKeyboard] Char {self._position} not confirmed in the input "
                  "field; abandoning entry (no re-click)")
            return False

        self._last_char = char
        self._last_click_pos = pos
        return True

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
                best = matches[0]  # highest score (the leftmost was often another key)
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

    def _read_keypad(self) -> dict[str, tuple[int, int]]:
        """Screen centre of every key cap that can be labelled (empty if no title)."""
        if config.capture is None:
            return {}
        frame = config.capture.frame
        window = config.capture.window
        if self._header_pos is None or frame is None or window is None:
            return {}
        title = (self._header_pos[0] - window['left'], self._header_pos[1] - window['top'])
        caps = read_keypad(frame, title)
        return {key: (round(x + window['left']), round(y + window['top']))
                for key, (x, y) in caps.items()}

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
        """True once the field shows exactly one more '*' than BEFORE_ROI did.

        More than one extra (a doubled click) also returns False, so entry is
        abandoned rather than submitted with a wrong length.
        """
        if before_roi is None:
            return True

        adaptive_sleep(0.15)
        after_roi = self._get_input_roi()

        if after_roi is None:
            return True

        if before_roi.shape != after_roi.shape:
            return True

        return count_stars(after_roi) == count_stars(before_roi) + 1


def count_stars(field: np.ndarray) -> int:
    """Number of typed characters ('*') shown in an input-field crop (BGR or gray)."""
    gray = field if field.ndim == 2 else cv2.cvtColor(field, cv2.COLOR_BGR2GRAY)
    inset_x, inset_y = _FIELD_INSET
    inner = gray[inset_y:gray.shape[0] - inset_y, inset_x:gray.shape[1] - inset_x]
    ink = (inner < _STAR_DARK_MAX).astype(np.uint8)
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(ink)
    stars = 0
    for _x, _y, w, h, _area in stats[1:]:
        if w >= _STAR_MIN_WIDTH and h <= _STAR_MAX_HEIGHT:
            stars += 1
    return stars


def read_keypad(frame: np.ndarray, title_center: tuple[float, float]) -> dict[str, tuple[float, float]]:
    """Label the keypad's caps: {key: frame centre} for caps that clearly match one key.

    A cap is labelled with the key image it matches best, only when that score
    clears _TH_CAP and beats the next-best key by _CAP_MARGIN; decoys and the
    CASE/backspace bar stay unlabelled. A key seen on two caps keeps the better one.
    """
    gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    templates = {key: utils.scale_template(t) for key, t in CAP_KEYS.items()}
    found: dict[str, tuple[float, tuple[float, float]]] = {}
    for row_dy in _GRID_ROW_DY:
        for col in range(_GRID_COLS):
            label = _label_cap(gray, title_center, col, row_dy, templates)
            if label is None:
                continue
            key, score, centre = label
            if key not in found or score > found[key][0]:
                found[key] = (score, centre)
    return {key: centre for key, (_score, centre) in found.items()}


def _label_cap(gray, title_center, col, row_dy, templates):
    dx, dy = utils.scale_offset(_GRID_X0 + _GRID_PITCH * col, row_dy)
    cap_w, cap_h = utils.scale_offset(*_CAP_SIZE)
    inset, slack = utils.scale_offset(_CAP_INSET, _CAP_SLACK)
    x, y = round(title_center[0] + dx), round(title_center[1] + dy)
    region = gray[max(0, y + inset - slack):y + cap_h - inset + slack,
                  max(0, x + inset - slack):x + cap_w - inset + slack]
    scores = []
    for key, tmpl in templates.items():
        if region.shape[0] < tmpl.shape[0] or region.shape[1] < tmpl.shape[1]:
            continue
        scores.append((float(cv2.matchTemplate(region, tmpl, cv2.TM_CCOEFF_NORMED).max()), key))
    if len(scores) < 2:
        return None
    scores.sort(reverse=True)
    (best, key), (second, _other) = scores[0], scores[1]
    if best < _TH_CAP or best - second < _CAP_MARGIN:
        return None
    return key, best, (x + cap_w / 2, y + cap_h / 2)


# Singleton instance
pin_keyboard = PinKeyboard()
