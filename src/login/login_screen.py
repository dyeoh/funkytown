"""
Login Screen Controller
========================

Controller for the game login screen where username and password are entered.

Handles:
    - Credential entry (username + password fields)
    - Wrong password / weak security dialog dismissal
    - OTP authentication delegation (via LoginOtp controller)
    - Transition detection to channel select screen

The login screen is the first screen visible when the game client starts.
After successful authentication, the game transitions to the channel
selection screen (LOGIN_CHANNEL_SELECT state).

Flow: Login → Wrong Password (check) → OTP (if enabled) → Weak Security (check) → Channel Select
"""

import os
import time

import numpy as np

from src.common import config
from src.common.bot_state import BotState
from src.common.templates import load_template
from src.common.step_timer import timed
from src.common.timing import adaptive_sleep, timing, wait_with_timeout
from src.common.ui_interfaces import DetectionResult, ScreenInterface
from src.common.vkeys import key_down, key_up, operational_click, operational_press
from src.login.login_otp import login_otp

# Login-specific assets live in src/login/assets/, not the shared assets tree
_LOGIN_ASSETS_DIR = os.path.join(os.path.dirname(__file__), 'assets')


def _load_login_template(filename: str, grayscale: bool = True) -> np.ndarray | None:
    """Load a template from src/login/assets/."""
    return load_template(filename, grayscale=grayscale, base_dir=_LOGIN_ASSETS_DIR)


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

# ---------------------------------------------------------------------------
# Field offsets relative to LOGIN_BUTTON center (pixels)
# ---------------------------------------------------------------------------
# Derived from login screen layout — the login button is used as the anchor
# because it has distinctive visual features, unlike the near-blank input fields.
# Measured directly from a live screenshot at capture.REFERENCE_WIDTH x
# capture.REFERENCE_HEIGHT (1392x839) — button center (693, 470), username
# field center (~692, 369), password field center (~692, 419). Scaled by
# config.capture.window['scale_y'] at use (see _enter_credentials) to
# match whatever size the window actually is at runtime.
#   Username field center: ~101px above login button center
#   Password field center: ~51px above login button center
_USERNAME_OFFSET_Y = -101
_PASSWORD_OFFSET_Y = -51

# ---------------------------------------------------------------------------
# Thresholds & Timing
# ---------------------------------------------------------------------------
_TH_BUTTON = 0.80
_TH_POPUP = 0.80

# Delays
_FIELD_CLICK_DELAY = 0.3       # Wait after clicking a field before typing
_TYPE_CHAR_DELAY = 0.05        # Delay between typed characters
_TRANSITION_TIMEOUT = 15.0     # Max wait for screen transition after login
_ROUTE_TIMEOUT = 30.0          # Login click -> past every post-login dialog (OTP entry included)
_ROUTE_POLL_S = 0.1
_GONE_CONFIRM_S = 0.3          # the login screen must stay gone this long, no dialog seen
_WEAK_SECURITY_DISMISS_DELAY = 1.0  # Max wait for the dismissed nag to go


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
            2. Until the login screen is gone, handle what shows, in any
               order: wrong password (abort), the weak security first
               password nag (dismiss), the OTP prompt (via LoginOtp)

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
        with timed('Login: credentials'):
            if not self._enter_credentials(username, password, skip_username=skip_username):
                print(f"[{self.name}] Failed to enter credentials")
                return False

            if not self._click_login():
                print(f"[{self.name}] Failed to click login button")
                return False

        # Steps 2-5: whichever comes first, in any order — wrong password
        # (fatal), the first-password nag (MapleSEA shows it before or after
        # the OTP prompt), the OTP prompt, or the login screen gone.
        with timed('Login: after the Login click'):
            if not self._route_after_login(otp_secret):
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
        wait_with_timeout(lambda: not self.detect_weak_security_first_password(),
                          _WEAK_SECURITY_DISMISS_DELAY, _ROUTE_POLL_S)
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
        scale_y = window.get('scale_y', 1.0)

        # Click and type username (unless the game has it saved)
        if not skip_username and username:
            username_target = (
                round(btn_pos[0] + window['left']),
                round(btn_pos[1] + window['top'] + _USERNAME_OFFSET_Y * scale_y)
            )
            operational_click(username_target, button='left')
            adaptive_sleep(_FIELD_CLICK_DELAY)
            self._clear_field()

            for char in username:
                self._type_character(char)
        else:
            print(f"[{self.name}] Skipping username (saved in game)")

        # Click password field (offset from login button center)
        password_target = (
            round(btn_pos[0] + window['left']),
            round(btn_pos[1] + window['top'] + _PASSWORD_OFFSET_Y * scale_y)
        )
        operational_click(password_target, button='left')
        adaptive_sleep(_FIELD_CLICK_DELAY)
        self._clear_field()

        for char in password:
            self._type_character(char)

        return True

    def _clear_field(self) -> None:
        """Clear an already-focused, already-clicked text field.

        Credential entry can run more than once against the same login
        screen (a retry after a transition-detection failure elsewhere in
        the flow, or a stray duplicate trigger) — clicking a field only
        places the cursor, it doesn't select existing text, so typing
        without clearing first would append onto whatever's already
        there instead of replacing it.
        """
        key_down('ctrl')
        operational_press('a', 1, down_time=0.03)
        key_up('ctrl')
        adaptive_sleep(0.05)
        operational_press('backspace', 1, down_time=0.03)
        adaptive_sleep(0.05)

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
        if LOGIN_BUTTON is not None and self.click_template(LOGIN_BUTTON, threshold=_TH_BUTTON):
            return True

        # Fallback: press Enter
        operational_press('enter', 1, down_time=0.3)
        return True

    # ------------------------------------------------------------------
    # Internal — Popup & MFA Handling
    # ------------------------------------------------------------------

    def _route_after_login(self, otp_secret: str = None) -> bool:
        """Handle the post-Login dialogs as they show; True once the login screen is gone.

        One poll over every outcome instead of a fixed order: waiting out the
        OTP timeout while the first-password nag hid the OTP prompt cost
        ~13 s per login on the VMs. The login screen only counts as gone on
        a pass that saw no dialog (the OTP prompt hides it too), and only
        once it has stayed gone for _GONE_CONFIRM_S: a fade or black frame
        between the click and a dialog must not end the routing early.
        """
        deadline = time.perf_counter() + _ROUTE_TIMEOUT
        gone_since = None
        while time.perf_counter() < deadline:
            if self.detect_wrong_password():
                self.dismiss_wrong_password()
                self._send_wrong_password_alert()
                from src.login.login_flow import LoginFatalError
                raise LoginFatalError("Wrong password")
            if self.detect_weak_security_first_password():
                self.dismiss_weak_security_first_password()
                gone_since = None
                continue
            if login_otp.is_open(use_cache=False):
                if not login_otp.handle_otp(otp_secret):
                    print(f"[{self.name}] OTP failed")
                    return False
                gone_since = None
                continue
            if self.is_active(use_cache=False):
                gone_since = None
            elif gone_since is None:
                gone_since = time.perf_counter()
            elif time.perf_counter() - gone_since >= _GONE_CONFIRM_S:
                return True
            time.sleep(_ROUTE_POLL_S)
        return False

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
