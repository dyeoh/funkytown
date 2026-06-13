"""
Login Screen Controller
========================

Controller for the game login screen where username and password are entered.

Handles:
    - Credential entry (username + password fields)
    - Password change reminder dismissal (popup for old passwords)
    - OTP authentication delegation (via LoginOtp controller)
    - Transition detection to channel select screen

The login screen is the first screen visible when the game client starts.
After successful authentication, the game transitions to the channel
selection screen (LOGIN_CHANNEL_SELECT state).

Flow: Login → Password Reminder (dismiss) → OTP (if enabled) → Channel Select
"""

import os
import time
from typing import Optional

import cv2
import numpy as np

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press, key_down, key_up
from src.common.bot_state import BotState
from src.common.ui_interfaces import ScreenInterface, DetectionResult, CursorSafety
from src.login.login_otp import login_otp


# ---------------------------------------------------------------------------
# Login-specific asset loader (src/login/assets/)
# ---------------------------------------------------------------------------
_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> Optional[np.ndarray]:
    """Load a template from src/login/assets/."""
    path = os.path.join(_LOGIN_ASSETS_DIR, filename)
    flag = 0 if grayscale else cv2.IMREAD_COLOR
    template = cv2.imread(path, flag)
    if template is None:
        print(f"[!] Warning: Failed to load login template: {filename}")
    return template


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# Login button (screen detection anchor + input field positioning)
LOGIN_BUTTON = _load_login_template('login_button.png')

# Disconnected dialog (appears on login screen after server disconnect)
DISCONNECTED_DIALOG = _load_login_template('disconnected_dialog.png')

# Wrong password dialog
WRONG_PASSWORD_DIALOG = _load_login_template('wrong_password_dialog.png')

# Weak security first password dialog (appears when password hasn't been changed)
WEAK_SECURITY_FIRST_PASSWORD = _load_login_template('weak_security_first_password.png')

# Password change reminder popup (templates may not exist yet)
PASSWORD_CHANGE_REMINDER = load_template('login/password_change_reminder.png', quiet=True)
LATER_BUTTON = load_template('login/later_button.png', quiet=True)

# ---------------------------------------------------------------------------
# Field offsets relative to LOGIN_BUTTON center (pixels)
# ---------------------------------------------------------------------------
# Derived from login screen layout — the login button is used as the anchor
# because it has distinctive visual features, unlike the near-blank input fields.
#   Username field center: ~147px above login button center
#   Password field center: ~77px above login button center
# (Measured at the current 1946x1151 capture resolution; the login UI layout
#  does not scale uniformly from the old template resolution, so these are
#  measured directly rather than scaled from the templates.)
_USERNAME_OFFSET_Y = -147
_PASSWORD_OFFSET_Y = -77

# ---------------------------------------------------------------------------
# Thresholds & Timing
# ---------------------------------------------------------------------------
_TH_BUTTON = 0.80
_TH_POPUP = 0.80

# Delays
_FIELD_CLICK_DELAY = 0.3       # Wait after clicking a field before typing
_TYPE_CHAR_DELAY = 0.05        # Delay between typed characters
_POST_LOGIN_DELAY = 2.0        # Wait after clicking login before checking popups
_POPUP_CHECK_DELAY = 1.5       # Wait between popup detection attempts
_TRANSITION_TIMEOUT = 15.0     # Max wait for screen transition after login
_WEAK_SECURITY_DISMISS_DELAY = 1.0  # Wait after dismissing weak security dialog


class LoginScreen(ScreenInterface):
    """
    Controller for the game login screen.

    Handles credential entry, password change reminder popup dismissal,
    and MFA (TOTP) authentication. After successful login, the game
    transitions to the channel selection screen.

    Usage:
        from src.login import login_screen

        # Full login with MFA
        login_screen.login(username, password, mfa_secret='BASE32SECRET')

        # Simple login (credentials from config/env)
        login_screen.login()
    """

    VALID_STATES = frozenset({BotState.LOGIN})

    def __init__(self):
        super().__init__(name="LoginScreen")

    # ------------------------------------------------------------------
    # ScreenInterface implementation
    # ------------------------------------------------------------------

    def _detect(self) -> DetectionResult:
        """
        Detect if the login screen is visible.

        Uses the login button as the anchor template. The button has
        distinctive visuals that match reliably. Cursor is moved out
        of the way automatically by detect_template (move_cursor_safe).
        """
        if LOGIN_BUTTON is None:
            return DetectionResult(found=False)
        return self.detect_template(LOGIN_BUTTON, threshold=_TH_BUTTON)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def login(self, username: str = None, password: str = None,
              otp_secret: str = None) -> bool:
        """
        Full login sequence with popup and OTP handling.

        Flow:
            1. Enter credentials → click login
            2. Dismiss password change reminder (if it appears)
            3. Handle OTP prompt (if it appears, via LoginOtp)
            4. Wait for transition to channel select screen

        Args:
            username: Account username. From config/env if None.
            password: Account password. From config/env if None.
            otp_secret: TOTP secret key for OTP. From config/env if None.

        Returns:
            True if login succeeded and transitioned to channel select.
        """
        if not self._check_state():
            return False

        # Resolve credentials
        username = username or self._get_username()
        password = password or self._get_password()

        if not password:
            print(f"[{self.name}] Missing password. "
                  "Set LOGIN_PASSWORD env var or configure in GUI Settings > Security.")
            return False

        # Wait for login screen to appear
        if not self.wait_for_screen(timeout=10.0):
            print(f"[{self.name}] Login screen not detected")
            return False

        print(f"[{self.name}] Login screen detected, entering credentials...")

        # Step 1: Enter credentials and click login
        skip_username = not username or getattr(config, 'login_username_saved', False)
        if not self._enter_credentials(username, password, skip_username=skip_username):
            print(f"[{self.name}] Failed to enter credentials")
            return False

        if not self._click_login():
            print(f"[{self.name}] Failed to click login button")
            return False

        adaptive_sleep(_POST_LOGIN_DELAY)

        # Step 2: Check for wrong password error
        if self.detect_wrong_password():
            self.dismiss_wrong_password()
            self._send_wrong_password_alert()
            from src.login.login_flow import LoginFatalError
            raise LoginFatalError("Wrong password")

        # Step 2b: Check for weak security first password dialog
        if self.detect_weak_security_first_password():
            self.dismiss_weak_security_first_password()
            adaptive_sleep(_WEAK_SECURITY_DISMISS_DELAY)

        # Step 3: Handle password change reminder (non-blocking)
        self._handle_password_change_reminder()

        # Step 4: Handle OTP (non-blocking if not prompted)
        if not login_otp.handle_otp(otp_secret):
            print(f"[{self.name}] OTP failed")
            return False

        # Step 5: Wait for transition to channel select
        print(f"[{self.name}] Waiting for channel select screen...")
        if not self._wait_for_login_transition(timeout=_TRANSITION_TIMEOUT):
            print(f"[{self.name}] Did not transition to channel select")
            return False

        config.state_manager.set_state(BotState.LOGIN_CHANNEL_SELECT)
        print(f"[{self.name}] Login successful, transitioned to channel select")
        return True

    def enter_credentials(self, username: str, password: str) -> bool:
        """
        Enter username and password into the login fields.

        Public wrapper for credential entry without clicking login.

        Args:
            username: Account username.
            password: Account password.

        Returns:
            True if credentials were entered successfully.
        """
        return self._enter_credentials(username, password)

    def click_login(self) -> bool:
        """Click the login button."""
        return self._click_login()

    # ------------------------------------------------------------------
    # Disconnected Dialog
    # ------------------------------------------------------------------

    def detect_disconnected_dialog(self) -> bool:
        """Detect if the disconnected dialog is visible on the login screen."""
        if DISCONNECTED_DIALOG is None:
            return False
        result = self.detect_template(DISCONNECTED_DIALOG, threshold=_TH_POPUP)
        return result.found

    def dismiss_disconnected_dialog(self) -> bool:
        """
        Dismiss the disconnected dialog by pressing ESC.

        Returns:
            True if dismissed.
        """
        print(f"[{self.name}] Disconnected dialog detected, dismissing...")
        operational_press('esc', 1, down_time=0.3)
        adaptive_sleep(1.0)
        return True

    # ------------------------------------------------------------------
    # Wrong Password Dialog
    # ------------------------------------------------------------------

    def detect_wrong_password(self) -> bool:
        """Detect if the wrong password error dialog is visible."""
        if WRONG_PASSWORD_DIALOG is None:
            return False
        result = self.detect_template(WRONG_PASSWORD_DIALOG, threshold=_TH_POPUP)
        return result.found

    def dismiss_wrong_password(self) -> bool:
        """
        Dismiss the wrong password dialog by pressing Enter/ESC.

        Returns:
            True if dismissed.
        """
        print(f"[{self.name}] ✗ Wrong password detected!")
        operational_press('enter', 1, down_time=0.3)
        adaptive_sleep(1.0)
        return True

    def _send_wrong_password_alert(self):
        """Send a Twilio SMS alert for wrong password."""
        try:
            from src.modules.twilio import notify_number
            notify_number("Wrong password detected during login. Login flow stopped.")
            print(f"[{self.name}] SMS alert sent for wrong password")
        except ImportError:
            print(f"[{self.name}] Twilio module not available, skipping SMS alert")
        except Exception as e:
            print(f"[{self.name}] Failed to send wrong password alert: {e}")

    # ------------------------------------------------------------------
    # Weak Security First Password Dialog
    # ------------------------------------------------------------------

    def detect_weak_security_first_password(self) -> bool:
        """Detect if the weak security first password dialog is visible.
        
        This dialog appears when the account's password hasn't been
        changed from the initial password set during account creation.
        """
        if WEAK_SECURITY_FIRST_PASSWORD is None:
            return False
        result = self.detect_template(WEAK_SECURITY_FIRST_PASSWORD, threshold=_TH_POPUP)
        return result.found

    def dismiss_weak_security_first_password(self) -> bool:
        """
        Dismiss the weak security first password dialog by pressing ESC.
        
        Returns:
            True if dismissed.
        """
        print(f"[{self.name}] ⚠ Weak security first password dialog detected, dismissing...")
        operational_press('esc', 1, down_time=0.3)
        adaptive_sleep(1.0)
        return True

    # ------------------------------------------------------------------
    # Password Change Reminder
    # ------------------------------------------------------------------

    def detect_password_change_reminder(self) -> bool:
        """Detect if the password change reminder popup is visible."""
        if PASSWORD_CHANGE_REMINDER is None:
            return False
        result = self.detect_template(PASSWORD_CHANGE_REMINDER, threshold=_TH_POPUP)
        return result.found

    def dismiss_password_change_reminder(self) -> bool:
        """
        Dismiss the password change reminder by clicking 'Later'.

        Returns:
            True if dismissed or not present.
        """
        if LATER_BUTTON is None:
            # No template — try pressing ESC as fallback
            operational_press('esc', 1, down_time=0.3)
            adaptive_sleep(0.5)
            return True

        if self.click_template(LATER_BUTTON, threshold=_TH_BUTTON):
            print(f"[{self.name}] Dismissed password change reminder")
            adaptive_sleep(1.0)
            return True

        # Fallback: try ESC
        operational_press('esc', 1, down_time=0.3)
        adaptive_sleep(0.5)
        return True

    # ------------------------------------------------------------------
    # Internal — Credential Entry
    # ------------------------------------------------------------------

    def _enter_credentials(self, username: str, password: str,
                            skip_username: bool = False) -> bool:
        """
        Enter username and password into the login form fields.

        Uses the login button as an anchor and clicks at known offsets
        to reach the username and password fields. Input fields are
        near-blank and unreliable for template matching; the login
        button's distinctive visuals make it the best anchor point.

        Args:
            username: Account username (may be empty if game remembers it).
            password: Account password.
            skip_username: If True, skip the username field (game has it saved).
        """
        # Locate login button as anchor for field positions
        btn_pos = self._find_login_button()
        if btn_pos is None:
            print(f"[{self.name}] Could not find login button as anchor")
            return False

        window = config.capture.window

        # Click and type username (unless the game has it saved)
        if not skip_username and username:
            username_target = (
                round(btn_pos[0] + window['left']),
                round(btn_pos[1] + window['top'] + _USERNAME_OFFSET_Y)
            )
            operational_click(username_target, button='left')
            adaptive_sleep(_FIELD_CLICK_DELAY)

            for char in username:
                self._type_character(char)
        else:
            print(f"[{self.name}] Skipping username (saved in game)")

        # Click password field (offset from login button center)
        password_target = (
            round(btn_pos[0] + window['left']),
            round(btn_pos[1] + window['top'] + _PASSWORD_OFFSET_Y)
        )
        operational_click(password_target, button='left')
        adaptive_sleep(_FIELD_CLICK_DELAY)

        for char in password:
            self._type_character(char)

        return True

    def _type_character(self, char: str) -> None:
        """
        Type a single character, handling uppercase with Shift.
        
        Args:
            char: Single character to type.
        """
        if char.isupper():
            # Uppercase letter: hold Shift while pressing the lowercase key
            key_down('shift')
            operational_press(char.lower(), 1, down_time=0.03)
            key_up('shift')
        else:
            # Regular character (lowercase, digit, symbol)
            operational_press(char, 1, down_time=0.03)
        adaptive_sleep(_TYPE_CHAR_DELAY)

    def _find_login_button(self):
        """
        Detect the login button and return its center position (frame coords).

        Returns:
            (x, y) center of login button in frame coordinates, or None.
        """
        if LOGIN_BUTTON is None:
            return None
        result = self.detect_template(LOGIN_BUTTON, threshold=_TH_BUTTON)
        if result.found and result.position:
            return result.position
        return None

    def _click_login(self) -> bool:
        """Click the login button to submit credentials."""
        if LOGIN_BUTTON is not None:
            if self.click_template(LOGIN_BUTTON, threshold=_TH_BUTTON):
                return True

        # Fallback: press Enter
        operational_press('enter', 1, down_time=0.3)
        return True

    # ------------------------------------------------------------------
    # Internal — Popup & MFA Handling
    # ------------------------------------------------------------------

    def _handle_password_change_reminder(self):
        """Check for and dismiss password change reminder if present."""
        adaptive_sleep(_POPUP_CHECK_DELAY)
        if self.detect_password_change_reminder():
            self.dismiss_password_change_reminder()

    def _wait_for_login_transition(self, timeout: float = _TRANSITION_TIMEOUT) -> bool:
        """
        Wait for the login screen to disappear (transition to channel select).

        Detects transition by checking that the login screen is no longer visible.
        """
        start = time.time()
        poll = timing.get('frame_stabilize') * 3

        while time.time() - start < timeout:
            if not self.is_active(use_cache=False):
                return True
            time.sleep(poll)

        return False

    # ------------------------------------------------------------------
    # Internal — Credential Retrieval
    # ------------------------------------------------------------------

    def _get_username(self) -> str:
        """Get login username from Security settings (GUI)."""
        return getattr(config, 'login_username', '') or ''

    def _get_password(self) -> str:
        """Get login password from Security settings (GUI)."""
        return getattr(config, 'login_password', '') or ''


# Singleton instance
login_screen = LoginScreen()
