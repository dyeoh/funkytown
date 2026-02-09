"""
Login Screen Controller
========================

Controller for the game login screen where username and password are entered.

Handles:
    - Credential entry (username + password fields)
    - Password change reminder dismissal (popup for old passwords)
    - MFA/TOTP authentication (if enabled on account)
    - Transition detection to channel select screen

The login screen is the first screen visible when the game client starts.
After successful authentication, the game transitions to the channel
selection screen (LOGIN_CHANNEL_SELECT state).

Flow: Login → Password Reminder (dismiss) → MFA (if enabled) → Channel Select
"""

import os
import time
from typing import Optional

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.templates import load_template
from src.common.vkeys import operational_click, operational_press
from src.common.bot_state import BotState
from src.common.ui_interfaces import ScreenInterface, DetectionResult, CursorSafety


# ---------------------------------------------------------------------------
# Templates – loaded once at import time
# ---------------------------------------------------------------------------
# Login screen detection
LOGIN_HEADER = load_template('login/login_header.png')

# Input fields
USERNAME_FIELD = load_template('login/username_field.png')
PASSWORD_FIELD = load_template('login/password_field.png')

# Login button
LOGIN_BUTTON = load_template('login/login_button.png')

# Password change reminder popup
PASSWORD_CHANGE_REMINDER = load_template('login/password_change_reminder.png')
LATER_BUTTON = load_template('login/later_button.png')

# MFA prompt
MFA_PROMPT = load_template('login/mfa_prompt.png')
MFA_CODE_FIELD = load_template('login/mfa_code_field.png')
MFA_SUBMIT_BUTTON = load_template('login/mfa_submit_button.png')

# ---------------------------------------------------------------------------
# Thresholds & Timing
# ---------------------------------------------------------------------------
_TH_HEADER = 0.80
_TH_BUTTON = 0.80
_TH_FIELD = 0.75
_TH_POPUP = 0.80

# Delays
_FIELD_CLICK_DELAY = 0.3       # Wait after clicking a field before typing
_TYPE_CHAR_DELAY = 0.05        # Delay between typed characters
_POST_LOGIN_DELAY = 2.0        # Wait after clicking login before checking popups
_POPUP_CHECK_DELAY = 1.5       # Wait between popup detection attempts
_MFA_CODE_LENGTH = 6           # TOTP codes are 6 digits
_TRANSITION_TIMEOUT = 15.0     # Max wait for screen transition after login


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

        Looks for the login screen header template.
        """
        if LOGIN_HEADER is None:
            return DetectionResult(found=False)
        return self.detect_template(LOGIN_HEADER, threshold=_TH_HEADER)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def login(self, username: str = None, password: str = None,
              mfa_secret: str = None) -> bool:
        """
        Full login sequence with popup and MFA handling.

        Flow:
            1. Enter credentials → click login
            2. Dismiss password change reminder (if it appears)
            3. Handle MFA prompt (if it appears)
            4. Wait for transition to channel select screen

        Args:
            username: Account username. From config/env if None.
            password: Account password. From config/env if None.
            mfa_secret: TOTP secret key for MFA. From config/env if None.

        Returns:
            True if login succeeded and transitioned to channel select.
        """
        if not self._check_state():
            return False

        # Resolve credentials
        username = username or self._get_username()
        password = password or self._get_password()

        if not username or not password:
            print(f"[{self.name}] Missing credentials. "
                  "Set LOGIN_USERNAME/LOGIN_PASSWORD env vars or configure in GUI.")
            return False

        # Wait for login screen to appear
        if not self.wait_for_screen(timeout=10.0):
            print(f"[{self.name}] Login screen not detected")
            return False

        print(f"[{self.name}] Login screen detected, entering credentials...")

        # Step 1: Enter credentials and click login
        if not self._enter_credentials(username, password):
            print(f"[{self.name}] Failed to enter credentials")
            return False

        if not self._click_login():
            print(f"[{self.name}] Failed to click login button")
            return False

        adaptive_sleep(_POST_LOGIN_DELAY)

        # Step 2: Handle password change reminder (non-blocking)
        self._handle_password_change_reminder()

        # Step 3: Handle MFA (non-blocking if not prompted)
        mfa_secret = mfa_secret or self._get_mfa_secret()
        if not self._handle_mfa(mfa_secret):
            print(f"[{self.name}] MFA failed")
            return False

        # Step 4: Wait for transition to channel select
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
    # MFA / TOTP
    # ------------------------------------------------------------------

    def detect_mfa_prompt(self) -> bool:
        """Detect if the MFA verification prompt is visible."""
        if MFA_PROMPT is None:
            return False
        result = self.detect_template(MFA_PROMPT, threshold=_TH_POPUP)
        return result.found

    def get_mfa_code(self, secret: str) -> Optional[str]:
        """
        Generate a TOTP code from the MFA secret.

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
            return code
        except ImportError:
            print(f"[{self.name}] pyotp not installed. Install with: pip install pyotp")
            return None
        except Exception as e:
            print(f"[{self.name}] Failed to generate TOTP code: {e}")
            return None

    def enter_mfa_code(self, code: str) -> bool:
        """
        Enter the MFA code into the input field.

        Args:
            code: 6-digit TOTP code.

        Returns:
            True if code was entered.
        """
        if MFA_CODE_FIELD is not None:
            self.click_template(MFA_CODE_FIELD, threshold=_TH_FIELD)
            adaptive_sleep(_FIELD_CLICK_DELAY)

        # Type the code
        for char in code:
            operational_press(char, 1, down_time=0.05)
            adaptive_sleep(_TYPE_CHAR_DELAY)

        return True

    def submit_mfa(self) -> bool:
        """
        Submit the MFA code by clicking the submit button or pressing Enter.

        Returns:
            True if submit action was performed.
        """
        if MFA_SUBMIT_BUTTON is not None:
            if self.click_template(MFA_SUBMIT_BUTTON, threshold=_TH_BUTTON):
                adaptive_sleep(1.0)
                return True

        # Fallback: press Enter
        operational_press('enter', 1, down_time=0.3)
        adaptive_sleep(1.0)
        return True

    # ------------------------------------------------------------------
    # Internal — Credential Entry
    # ------------------------------------------------------------------

    def _enter_credentials(self, username: str, password: str) -> bool:
        """
        Enter username and password into the login form fields.

        Clicks on each field before typing to ensure focus.
        """
        # Click username field
        if USERNAME_FIELD is not None:
            if not self.click_template(USERNAME_FIELD, threshold=_TH_FIELD):
                print(f"[{self.name}] Could not find username field")
                return False
        adaptive_sleep(_FIELD_CLICK_DELAY)

        # Clear any existing text and type username
        operational_press('ctrl+a', 1, down_time=0.05)
        adaptive_sleep(0.05)
        for char in username:
            operational_press(char, 1, down_time=0.03)
            adaptive_sleep(_TYPE_CHAR_DELAY)

        # Tab to password field (or click it)
        if PASSWORD_FIELD is not None:
            if not self.click_template(PASSWORD_FIELD, threshold=_TH_FIELD):
                # Fallback: Tab to password field
                operational_press('tab', 1, down_time=0.05)
        else:
            operational_press('tab', 1, down_time=0.05)
        adaptive_sleep(_FIELD_CLICK_DELAY)

        # Clear and type password
        operational_press('ctrl+a', 1, down_time=0.05)
        adaptive_sleep(0.05)
        for char in password:
            operational_press(char, 1, down_time=0.03)
            adaptive_sleep(_TYPE_CHAR_DELAY)

        return True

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

    def _handle_mfa(self, mfa_secret: str = None) -> bool:
        """
        Handle MFA prompt if it appears.

        Returns True if MFA succeeded or wasn't required.
        """
        adaptive_sleep(_POPUP_CHECK_DELAY)

        if not self.detect_mfa_prompt():
            # MFA not prompted — continue
            return True

        print(f"[{self.name}] MFA prompt detected")

        if not mfa_secret:
            print(f"[{self.name}] MFA required but no secret configured. "
                  "Set MFA_SECRET env var or configure in GUI.")
            return False

        # Generate TOTP code
        code = self.get_mfa_code(mfa_secret)
        if not code:
            return False

        print(f"[{self.name}] Entering MFA code...")

        # Enter and submit
        if not self.enter_mfa_code(code):
            return False

        if not self.submit_mfa():
            return False

        print(f"[{self.name}] MFA code submitted")
        return True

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
        """
        Get username from GUI settings or environment variable.

        Priority:
            1. config.login_username (GUI settings)
            2. LOGIN_USERNAME env var
        """
        gui_val = getattr(config, 'login_username', None)
        if gui_val:
            return gui_val
        return os.getenv('LOGIN_USERNAME', '')

    def _get_password(self) -> str:
        """
        Get password from GUI settings or environment variable.

        Priority:
            1. config.login_password (GUI settings)
            2. LOGIN_PASSWORD env var
        """
        gui_val = getattr(config, 'login_password', None)
        if gui_val:
            return gui_val
        return os.getenv('LOGIN_PASSWORD', '')

    def _get_mfa_secret(self) -> str:
        """
        Get MFA TOTP secret from GUI settings or environment variable.

        Priority:
            1. config.mfa_secret (GUI settings)
            2. MFA_SECRET env var
        """
        gui_val = getattr(config, 'mfa_secret', None)
        if gui_val:
            return gui_val
        return os.getenv('MFA_SECRET', '')


# Singleton instance
login_screen = LoginScreen()
