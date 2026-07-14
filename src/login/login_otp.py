"""
Login OTP Controller
=====================

Controller for the OTP (One-Time Password) popup dialog that appears
during the login flow after credentials are accepted.

The OTP dialog is a popup window (WindowInterface) that overlays the
login screen with the prompt "Please enter OTP Number." and an input
field. It appears only when the account has OTP/2FA enabled.

The controller:
    - Detects the OTP popup via template matching on the header
    - Generates a TOTP code using pyotp (compatible with Microsoft
      Authenticator, Google Authenticator, Authy, etc.)
    - Clicks the input field, types the 6-digit code, and clicks OK
    - Detects "Incorrect OTP Number" error dialog and dismisses it
    - Sends a Twilio SMS alert when incorrect OTP is detected
    - Handles retry logic if code entry fails

The OTP secret is configured via the GUI Security panel.

Flow: Login credentials accepted → OTP popup appears → Enter code → OK
       → If incorrect: dismiss error, alert via SMS, retry
"""

import os

import numpy as np

from src.common import config
from src.common.bot_state import BotState
from src.common.templates import load_template
from src.common.timing import adaptive_sleep
from src.common.ui_interfaces import DetectionResult, WindowInterface
from src.common.vkeys import operational_click, operational_press, select_all

# Login-specific assets live in src/login/assets/, not the shared assets tree
_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> np.ndarray | None:
    """Load a template from src/login/assets/."""
    return load_template(filename, grayscale=grayscale, base_dir=_LOGIN_ASSETS_DIR)


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
# OTP popup header — "Please enter OTP Number." text area
ENTER_OTP_HEADER = _load_login_template('enter_otp_header.png')

# "Incorrect OTP Number. Please try again." error dialog header
INCORRECT_OTP_HEADER = _load_login_template('incorrect_otp_header.png')

# ---------------------------------------------------------------------------
# Field offsets relative to OTP header center (pixels)
# ---------------------------------------------------------------------------
# The input field is centered below the header text.
# OK button is below the input field on the left side.
_INPUT_FIELD_OFFSET_Y = 72       # Input field center below header center
_OK_BUTTON_OFFSET_X = -80        # OK button left of center
_OK_BUTTON_OFFSET_Y = 157        # OK button below header center
_CANCEL_BUTTON_OFFSET_X = 80     # Cancel button right of center
_CANCEL_BUTTON_OFFSET_Y = 157    # Cancel button below header center

# Offsets for the "Incorrect OTP Number" error dialog OK button.
# Relative to the error dialog header center.
_ERROR_OK_OFFSET_Y = 60          # OK button below error header center

# ---------------------------------------------------------------------------
# Thresholds & Timing
# ---------------------------------------------------------------------------
_TH_HEADER = 0.80
_TH_ERROR = 0.80                 # Threshold for incorrect OTP dialog

_FIELD_CLICK_DELAY = 0.3
_TYPE_CHAR_DELAY = 0.05
_POST_SUBMIT_DELAY = 2.0
_OTP_CODE_LENGTH = 6
_MAX_ATTEMPTS = 3
_DIALOG_TIMEOUT = 10.0


class LoginOtp(WindowInterface):
    """
    Controller for the OTP entry popup dialog during login.

    Detects the "Please enter OTP Number." popup, generates a TOTP code
    from the configured secret, enters it, and submits.

    The OTP secret must be the Base32-encoded secret key from your
    authenticator app setup (the key shown when you scan the QR code).

    Usage:
        from src.login import login_otp

        # Auto-detect and handle OTP (reads secret from config)
        login_otp.handle_otp()

        # Or with explicit secret
        login_otp.handle_otp(otp_secret='JBSWY3DPEHPK3PXP')
    """

    VALID_STATES = frozenset({BotState.LOGIN})

    def __init__(self):
        super().__init__(name="LoginOtp")
        self._header_pos: tuple[int, int] | None = None

    # ------------------------------------------------------------------
    # WindowInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """Detect if the OTP popup is visible via the header template."""
        if ENTER_OTP_HEADER is None:
            return DetectionResult(found=False)
        return self.detect_template(ENTER_OTP_HEADER, threshold=_TH_HEADER)

    def _do_open(self) -> bool:
        """OTP dialog is opened by the game, not by user action."""
        return False

    def _do_close(self) -> bool:
        """Close OTP dialog by clicking Cancel or pressing ESC."""
        if self._header_pos is not None:
            self._click_cancel()
            return True
        operational_press('escape', 1, down_time=0.3)
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def handle_otp(self, otp_secret: str = None) -> bool:
        """
        Handle the OTP popup if it appears.

        Checks for the OTP dialog, generates a TOTP code from the
        configured secret, enters it, and submits. Returns True if
        OTP was handled successfully or wasn't required.

        Args:
            otp_secret: Base32-encoded TOTP secret. If None, reads from
                        GUI settings (config.otp_secret).

        Returns:
            True if OTP succeeded or wasn't required.
        """
        print(f"[{self.name}] Waiting up to {_DIALOG_TIMEOUT}s for OTP popup...")
        if not self.wait_until_open(timeout=_DIALOG_TIMEOUT):
            print(f"[{self.name}] OTP popup not detected — not required, continuing")
            return True

        print(f"[{self.name}] ✓ OTP popup detected on screen")

        # Resolve OTP secret
        otp_secret = otp_secret or self._get_otp_secret()
        secret_status = f"yes ({len(otp_secret)} chars)" if otp_secret else 'NONE'
        print(f"[{self.name}] OTP secret resolved: {secret_status}")
        if not otp_secret:
            print(f"[{self.name}] OTP required but no secret configured. "
                  "Configure in Settings → Security.")
            return False

        # Locate header for positioning
        print(f"[{self.name}] Locating OTP header position for field offsets...")
        self._header_pos = self._find_header_position()
        if self._header_pos is None:
            print(f"[{self.name}] ✗ Could not locate OTP header for positioning")
            return False
        print(f"[{self.name}] ✓ Header found at screen pos {self._header_pos}")

        # Generate and enter TOTP code
        for attempt in range(_MAX_ATTEMPTS):
            code = self.generate_otp_code(otp_secret)
            if not code:
                return False

            print(f"[{self.name}] Entering OTP code (attempt {attempt + 1}/{_MAX_ATTEMPTS})...")

            if not self._enter_code(code):
                print(f"[{self.name}] ✗ Failed to enter OTP code")
                continue

            print(f"[{self.name}] Clicking OK to submit...")
            if not self._click_ok():
                print(f"[{self.name}] ✗ Failed to click OK")
                continue

            print(f"[{self.name}] Waiting {_POST_SUBMIT_DELAY}s for response...")
            adaptive_sleep(_POST_SUBMIT_DELAY)

            # Check for "Incorrect OTP Number" error dialog
            print(f"[{self.name}] Checking for 'Incorrect OTP Number' error dialog...")
            if self._detect_incorrect_otp():
                print(f"[{self.name}] ✗ Incorrect OTP error dialog detected!")
                print(f"[{self.name}] Dismissing error dialog...")
                self._dismiss_incorrect_otp()
                print(f"[{self.name}] Sending SMS alert...")
                self._send_otp_alert(attempt + 1)

                if attempt < _MAX_ATTEMPTS - 1:
                    print(f"[{self.name}] Waiting up to {_DIALOG_TIMEOUT}s for OTP entry dialog to reappear...")
                    self.wait_until_open(timeout=_DIALOG_TIMEOUT)
                    self._header_pos = self._find_header_position()
                    if self._header_pos is None:
                        print(f"[{self.name}] ✗ OTP dialog did not reappear after error dismissal")
                        return False
                    print(f"[{self.name}] ✓ OTP dialog reappeared, clearing input for retry")
                    self._clear_input_field()
                continue

            # Check if dialog dismissed (code accepted)
            print(f"[{self.name}] No error dialog found, checking if OTP was accepted...")
            if not self.is_open(use_cache=False):
                print(f"[{self.name}] ✓ OTP accepted! Dialog dismissed.")
                return True

            print(f"[{self.name}] ✗ OTP dialog still open (unknown reason), retrying...")
            self._clear_input_field()
            adaptive_sleep(1.0)

        print(f"[{self.name}] OTP failed after {_MAX_ATTEMPTS} attempts")
        return False

    def generate_otp_code(self, secret: str) -> str | None:
        """
        Generate a 6-digit TOTP code from the secret.

        Uses pyotp library (compatible with Microsoft Authenticator,
        Google Authenticator, Authy, and other TOTP-based apps).

        Args:
            secret: Base32-encoded TOTP secret key.

        Returns:
            6-digit TOTP code string, or None if generation failed.
        """
        if not secret:
            return None

        try:
            import pyotp
            totp = pyotp.TOTP(secret)
            code = totp.now()
            print(f"[{self.name}] Generated TOTP code ({len(code)} digits)")
            return code
        except ImportError:
            print(f"[{self.name}] pyotp not installed. Install with: pip install pyotp")
            return None
        except Exception as e:
            print(f"[{self.name}] Failed to generate TOTP code: {e}")
            return None

    # ------------------------------------------------------------------
    # Internal — Error Detection & Alerting
    # ------------------------------------------------------------------

    def _detect_incorrect_otp(self) -> bool:
        """Detect the 'Incorrect OTP Number. Please try again.' error dialog."""
        if INCORRECT_OTP_HEADER is None:
            print(f"[{self.name}] incorrect_otp_header.png not loaded, skipping error check")
            return False
        result = self.detect_template(INCORRECT_OTP_HEADER, threshold=_TH_ERROR)
        print(f"[{self.name}] Error dialog detection: found={result.found}, "
              f"confidence={result.confidence:.3f}")
        return result.found

    def _dismiss_incorrect_otp(self):
        """Dismiss the incorrect OTP error dialog by clicking its OK button."""
        if INCORRECT_OTP_HEADER is None:
            print(f"[{self.name}] No error template loaded, pressing Enter as fallback")
            operational_press('enter', 1, down_time=0.3)
            adaptive_sleep(0.5)
            return

        # detect_template (not a raw match) so the template is scaled to the
        # client's actual size; _ERROR_OK_OFFSET_Y is likewise authored at the
        # reference size and scaled here.
        result = self.detect_template(INCORRECT_OTP_HEADER, threshold=_TH_ERROR)
        if result.found and result.position is not None:
            window = config.capture.window
            ok_target = (
                round(result.position[0] + window['left']),
                round(result.position[1] + window['top']
                      + _ERROR_OK_OFFSET_Y * window.get('scale_y', 1.0))
            )
            print(f"[{self.name}] Clicking error dialog OK at {ok_target}")
            operational_click(ok_target, button='left')
        else:
            print(f"[{self.name}] Error template not matched on frame, pressing Enter as fallback")
            operational_press('enter', 1, down_time=0.3)

        adaptive_sleep(1.0)
        print(f"[{self.name}] ✓ Dismissed incorrect OTP error dialog")

    def _send_otp_alert(self, attempt: int):
        """Send a Twilio SMS alert for incorrect OTP."""
        try:
            from src.modules.twilio import notify_number
            notify_number(f"Incorrect OTP number (attempt {attempt}/{_MAX_ATTEMPTS})")
            print(f"[{self.name}] SMS alert sent for incorrect OTP")
        except ImportError:
            print(f"[{self.name}] Twilio module not available, skipping SMS alert")
        except Exception as e:
            print(f"[{self.name}] Failed to send OTP alert: {e}")

    # ------------------------------------------------------------------
    # Internal — Input & Submission
    # ------------------------------------------------------------------

    def _enter_code(self, code: str) -> bool:
        """Click the input field and type the OTP code."""
        if self._header_pos is None:
            return False

        # Click the input field (centered below header)
        input_target = self._target_from_header(0, _INPUT_FIELD_OFFSET_Y)
        print(f"[{self.name}] Clicking input field at {input_target}")
        operational_click(input_target, button='left')
        adaptive_sleep(_FIELD_CLICK_DELAY)

        # Select all existing text and clear
        select_all()

        # Type the OTP code digit by digit
        print(f"[{self.name}] Typing OTP code: {code}")
        for char in code:
            operational_press(char, 1, down_time=0.05)
            adaptive_sleep(_TYPE_CHAR_DELAY)

        print(f"[{self.name}] ✓ Code entered")
        return True

    def _click_ok(self) -> bool:
        """Click the OK button to submit the OTP code."""
        if self._header_pos is None:
            print(f"[{self.name}] No header pos, pressing Enter as fallback")
            operational_press('enter', 1, down_time=0.3)
            adaptive_sleep(0.5)
            return True

        ok_target = self._target_from_header(_OK_BUTTON_OFFSET_X, _OK_BUTTON_OFFSET_Y)
        print(f"[{self.name}] Clicking OK at {ok_target}")
        operational_click(ok_target, button='left')
        adaptive_sleep(0.5)
        return True

    def _click_cancel(self) -> bool:
        """Click the Cancel button to dismiss the OTP dialog."""
        if self._header_pos is None:
            operational_press('escape', 1, down_time=0.3)
            return True

        cancel_target = self._target_from_header(_CANCEL_BUTTON_OFFSET_X, _CANCEL_BUTTON_OFFSET_Y)
        operational_click(cancel_target, button='left')
        adaptive_sleep(0.5)
        return True

    def _clear_input_field(self):
        """Clear the OTP input field for retry."""
        if self._header_pos is None:
            return

        input_target = self._target_from_header(0, _INPUT_FIELD_OFFSET_Y)
        operational_click(input_target, button='left')
        adaptive_sleep(_FIELD_CLICK_DELAY)
        select_all()
        operational_press('delete', 1, down_time=0.05)
        adaptive_sleep(0.1)

    # ------------------------------------------------------------------
    # Internal — Detection & Positioning
    # ------------------------------------------------------------------

    def _find_header_position(self) -> tuple[int, int] | None:
        """
        Find the OTP header position in screen coordinates.

        Goes through detect_template() rather than matching the raw template
        directly: detect_template resizes the template to the client's actual
        size (Capture.window scale_x/scale_y, relative to the 1366x768
        reference). A raw match only works on a client that happens to be at
        the reference size — on a VM at any other size it finds nothing, which
        is how this failed while _detect() still saw the popup.

        Returns:
            (x, y) screen coordinates of the header center, or None.
        """
        if ENTER_OTP_HEADER is None:
            print(f"[{self.name}] _find_header: template not loaded")
            return None

        result = self.detect_template(ENTER_OTP_HEADER, threshold=_TH_HEADER)
        if not result.found or result.position is None:
            print(f"[{self.name}] _find_header: no match found")
            return None

        window = config.capture.window
        screen_pos = (
            round(result.position[0] + window['left']),
            round(result.position[1] + window['top'])
        )
        print(f"[{self.name}] _find_header: conf={result.confidence:.3f} "
              f"frame pos {result.position} → screen pos {screen_pos}")
        return screen_pos

    def _target_from_header(self, offset_x: int, offset_y: int) -> tuple[int, int]:
        """
        Resolve a click target from a pixel offset relative to the header.

        The offsets above are authored against the 1366x768 reference client,
        so they must be scaled to the client's actual size or every click
        lands short/long on a differently-sized (e.g. VM) client.
        """
        window = config.capture.window
        return (
            round(self._header_pos[0] + offset_x * window.get('scale_x', 1.0)),
            round(self._header_pos[1] + offset_y * window.get('scale_y', 1.0))
        )

    def _get_otp_secret(self) -> str:
        """Get OTP secret from GUI settings."""
        return getattr(config, 'otp_secret', '')


# Singleton instance
login_otp = LoginOtp()
