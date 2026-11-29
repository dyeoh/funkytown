"""
Game PIN Controller
====================

Controller for the 2nd password (PIN) entry dialog.

Detects the PIN dialog via the password header template and delegates
all keyboard interaction to the shared ``PinKeyboard``.  This controller
is used during login character select, in-game character swap, and
storage access.

The keyboard logic (key finding, clicking, CASE toggling, verification)
lives in ``src/common/pin_keyboard.py`` so it can be reused across
any context where the PIN dialog appears.
"""



import time

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.pin_keyboard import CASE_TEMPLATES, PIN_HEADER, pin_keyboard
from src.common.templates import load_template, thresholds
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import DetectionResult, WindowInterface
from src.common.vkeys import operational_press

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
_TH_HEADER = thresholds.DEFAULT
_TH_CASE = thresholds.GAME_PIN_CASE

# ---------------------------------------------------------------------------
# Timing
# ---------------------------------------------------------------------------
_DIALOG_TIMEOUT = 10.0
_RESULT_TIMEOUT = 4.0   # submit -> PIN dialog gone or the rejection shown

# "Please verify your 2nd password and try again." (v255, after a wrong PIN)
PIN_REJECTED = load_template('ui/dialog/pin_rejected.png')
_TH_REJECTED = 0.8


class GamePin(WindowInterface):
    """
    Controller for the 2nd password (PIN) entry dialog.

    Detects the password header and delegates entry to PinKeyboard.

    Usage:
        from src.game import game_pin

        if game_pin.enter_pin():
            print("PIN entered successfully")
    """

    VALID_STATES = frozenset({BotState.IDLE, BotState.LOGIN_CHARACTER_SELECT})

    def __init__(self):
        super().__init__(name="GamePin")
        # True after the game said the submitted 2nd password was wrong; callers
        # must not retry then (cancelled entries leave it False and may retry)
        self.last_rejected = False

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect PIN dialog via header or CASE button templates.

        The header differs between login and in-game contexts, but the
        CASE button is always present. Tries header first (preferred for
        ROI anchoring), then falls back to any CASE button variant.

        Skips the redundant cursor-safe move since ``is_open()`` already
        performs it before calling ``_detect()``.
        """
        # Try header first (available in-game)
        if PIN_HEADER is not None:
            result = self.detect_template(
                PIN_HEADER, threshold=_TH_HEADER, move_cursor_safe=False
            )
            if result.found:
                return result

        # Fall back to CASE button templates (works in all contexts)
        for case_tmpl in CASE_TEMPLATES:
            result = self.detect_template(
                case_tmpl, threshold=_TH_CASE, move_cursor_safe=False
            )
            if result.found:
                return result

        return DetectionResult(found=False)

    def _do_open(self) -> bool:
        """PIN dialog is opened by the game, not by user action."""
        return False

    def _do_close(self) -> bool:
        """Close PIN dialog by pressing ESC."""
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
        self.last_rejected = False
        if pin is None:
            pin = self._get_pin()

        if not pin:
            print(f"[{self.name}] No PIN configured. "
                  "Set 2ND_PASSWORD env var or configure in GUI.")
            return False

        # Wait for dialog to appear
        if not self.wait_until_open(timeout=_DIALOG_TIMEOUT):
            print(f"[{self.name}] PIN dialog did not appear "
                  f"within {_DIALOG_TIMEOUT}s")
            return False

        # Locate the header for ROI anchoring (optional — graceful
        # degradation if login header differs from in-game)
        header_pos = self._find_header_position()
        if header_pos is None:
            print(f"[{self.name}] Header not found, skipping input "
                  "verification (login context)")

        # Delegate keyboard entry to the shared PinKeyboard. If any key is in
        # doubt, cancel instead of submitting: a cancelled dialog costs
        # nothing, a wrong 2nd password counts toward the account lockout.
        if not pin_keyboard.enter_pin(pin, header_pos):
            print(f"[{self.name}] Keyboard entry failed; cancelling without submitting")
            self._do_close()
            return False

        # Submit by pressing Enter (OK button)
        adaptive_sleep(0.3)
        operational_press('enter', 1, down_time=0.5)

        if self._wait_rejected(_RESULT_TIMEOUT):
            print(f"[{self.name}] PIN REJECTED by the game; not retrying "
                  "(wrong 2nd passwords count toward lockout)")
            operational_press('enter', 1, down_time=0.3)  # dismiss the notice
            self.last_rejected = True
            return False

        print(f"[{self.name}] PIN submitted (no rejection shown)")
        return True

    def _wait_rejected(self, timeout: float) -> bool:
        """True if the wrong-2nd-password notice appears within TIMEOUT."""
        if PIN_REJECTED is None:
            return False
        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            frame = config.capture.frame
            if frame is not None and utils.multi_match_scaled(frame, PIN_REJECTED,
                                                              threshold=_TH_REJECTED):
                return True
            adaptive_sleep(0.2)
        return False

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
    # Internal
    # ------------------------------------------------------------------

    def _find_header_position(self) -> tuple[int, int] | None:
        """Find the password header position in screen coordinates."""
        if PIN_HEADER is None:
            return None

        frame = config.capture.frame
        if frame is None:
            return None

        matches = utils.multi_match_scaled(frame, PIN_HEADER, threshold=_TH_HEADER)
        if not matches:
            return None

        best = min(matches, key=lambda p: p[0])
        window = config.capture.window
        return (
            round(best[0] + window['left']),
            round(best[1] + window['top'])
        )

    def _get_pin(self) -> str:
        """Get the PIN from GUI settings.

        Returns:
            The configured PIN string, or empty string if not set.
        """
        return getattr(config, 'pin', '') or ''


# Singleton instance
game_pin = GamePin()
