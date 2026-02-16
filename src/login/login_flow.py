"""
Login Flow Orchestrator
========================

High-level orchestrator that detects whether the game client is on the
login screen and, if so, chains all implemented login steps together.

Currently implemented steps:
    1. LoginScreen — credential entry, password reminder dismissal, OTP
    2. (Future) ChannelSelector — world + channel selection
    3. (Future) CharacterSelect — character slot selection
    4. (Future) LoginPin — PIN popup over character select

The orchestrator is designed to be called from the main bot loop or
startup sequence. It checks the current bot state and login screen
visibility to decide whether to run the login flow.

Usage:
    from src.login.login_flow import login_flow

    # In the main loop or startup:
    if login_flow.should_login():
        login_flow.run()

    # Or one-shot with explicit credentials:
    login_flow.full_login(username='user', password='pass')
"""

import time
from typing import Optional

from src.common import config
from src.common.bot_state import BotState, LOGIN_STATES
from src.common.timing import adaptive_sleep


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------
class LoginFatalError(Exception):
    """Raised for non-retryable login failures (e.g. wrong password)."""
    pass


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_MAX_LOGIN_ATTEMPTS = 3
_RETRY_DELAY = 5.0          # Seconds between login retries
_STEP_TIMEOUT = 30.0        # Max seconds to wait for each step transition
_POST_LOGIN_SETTLE = 3.0    # Seconds to wait after full login completes


class LoginFlow:
    """
    Orchestrates the full login sequence.

    Checks if the game client is on the login screen and drives each
    login step in order.  Steps that haven't been implemented yet are
    skipped gracefully, allowing the orchestrator to grow as new
    controllers are added.

    Usage:
        from src.login.login_flow import login_flow

        # Check and run
        if login_flow.should_login():
            success = login_flow.run()

        # Explicit credentials
        login_flow.full_login(username='u', password='p', otp_secret='KEY')
    """

    def __init__(self):
        self.name = "LoginFlow"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def should_login(self) -> bool:
        """
        Check if the login flow should run.

        Returns True when:
            - Bot state is LOGIN (explicitly set to login state), OR
            - The login screen is detected on-screen while in a login state

        Returns:
            True if the login flow should be executed.
        """
        state = config.state_manager.state

        # Already past login — nothing to do
        if state not in LOGIN_STATES:
            return False

        # In LOGIN state — check if login screen is actually visible
        if state == BotState.LOGIN:
            from src.login.login_screen import login_screen
            return login_screen.is_active(use_cache=False)

        # In a later login sub-state (channel select, character select)
        # — the flow is already in progress
        return True

    def run(self, username: str = None, password: str = None,
            otp_secret: str = None) -> bool:
        """
        Execute the login flow from the current screen state.

        Detects what's currently on screen (login screen, OTP popup,
        password reminder, etc.) and resumes from that point. This
        allows pressing F3 at any stage to pick up right where the
        flow left off — no need to restart from scratch.

        Args:
            username:   Account username (from config if None).
            password:   Account password (from config if None).
            otp_secret: TOTP secret key (from config if None).

        Returns:
            True if all remaining steps completed successfully.
        """
        state = config.state_manager.state

        if state not in LOGIN_STATES:
            print(f"[{self.name}] Not in login state ({state.value}), skipping")
            return False

        print(f"[{self.name}] Starting login flow from {state.value} state")

        # Detect what's actually on screen to support resuming from
        # any popup or state (OTP dialog, password reminder, etc.)
        phase = self._detect_current_phase()
        print(f"[{self.name}] Detected screen phase: {phase}")

        if phase == 'wrong_password':
            # Wrong password — dismiss, alert, and abort (no retry)
            from src.login.login_screen import login_screen
            print(f"[{self.name}] Wrong password detected!")
            login_screen.dismiss_wrong_password()
            login_screen._send_wrong_password_alert()
            raise LoginFatalError("Wrong password")

        if phase == 'incorrect_otp':
            # Dismiss the error dialog, then handle OTP entry
            from src.login.login_otp import login_otp
            print(f"[{self.name}] Dismissing incorrect OTP error...")
            login_otp._dismiss_incorrect_otp()
            phase = 'otp'  # Fall through to OTP handling

        if phase == 'otp':
            # OTP popup is visible — enter code without re-doing credentials
            from src.login.login_otp import login_otp
            from src.login.login_screen import login_screen
            print(f"[{self.name}] Resuming from OTP popup...")
            if not login_otp.handle_otp(otp_secret):
                return False
            print(f"[{self.name}] Waiting for transition past login screen...")
            if not login_screen._wait_for_login_transition():
                return False
            config.state_manager.set_state(BotState.LOGIN_CHANNEL_SELECT)
            state = config.state_manager.state

        elif phase == 'password_reminder':
            # Password change reminder is showing — dismiss and continue
            from src.login.login_screen import login_screen
            from src.login.login_otp import login_otp
            print(f"[{self.name}] Resuming from password change reminder...")
            login_screen.dismiss_password_change_reminder()
            if not login_otp.handle_otp(otp_secret):
                return False
            print(f"[{self.name}] Waiting for transition past login screen...")
            if not login_screen._wait_for_login_transition():
                return False
            config.state_manager.set_state(BotState.LOGIN_CHANNEL_SELECT)
            state = config.state_manager.state

        elif phase == 'login_screen':
            # Full login from credential entry
            if not self._step_login_screen(username, password, otp_secret):
                return False
            state = config.state_manager.state

        elif phase == 'post_login':
            # Already past the login screen — advance state
            print(f"[{self.name}] Already past login screen")
            if state == BotState.LOGIN:
                config.state_manager.set_state(BotState.LOGIN_CHANNEL_SELECT)
                state = config.state_manager.state

        elif phase == 'character_select':
            # Already at character select — skip channel selection
            print(f"[{self.name}] Already at character select screen")
            if state in (BotState.LOGIN, BotState.LOGIN_CHANNEL_SELECT):
                config.state_manager.set_state(BotState.LOGIN_CHARACTER_SELECT)
                state = config.state_manager.state

        elif phase == 'unknown':
            # Detection race or transitioning — cannot determine screen
            print(f"[{self.name}] Screen state unknown (not login, "
                  "not channel select). Possible detection race.")
            return False

        # Step 2: Channel select
        if state == BotState.LOGIN_CHANNEL_SELECT:
            if not self._step_channel_select():
                return False
            state = config.state_manager.state

        # Step 3: Character select + PIN
        if state == BotState.LOGIN_CHARACTER_SELECT:
            if not self._step_character_select():
                return False

        print(f"[{self.name}] Login flow completed, state: "
              f"{config.state_manager.state.value}")
        return True

    def full_login(self, username: str = None, password: str = None,
                   otp_secret: str = None,
                   max_attempts: int = _MAX_LOGIN_ATTEMPTS) -> bool:
        """
        Full login with retry logic.

        Attempts the entire login flow up to ``max_attempts`` times.
        Useful for unattended startup where transient failures (wrong
        OTP timing, slow transitions) should be retried automatically.

        Args:
            username:     Account username (from config if None).
            password:     Account password (from config if None).
            otp_secret:   TOTP secret key (from config if None).
            max_attempts: Maximum retry attempts for the full sequence.

        Returns:
            True if login succeeded.
        """
        try:
            for attempt in range(1, max_attempts + 1):
                print(f"[{self.name}] Login attempt {attempt}/{max_attempts}")

                try:
                    if self.run(username, password, otp_secret):
                        adaptive_sleep(_POST_LOGIN_SETTLE)
                        return True
                except LoginFatalError as e:
                    print(f"[{self.name}] Fatal login error: {e} — aborting")
                    return False

                if attempt < max_attempts:
                    print(f"[{self.name}] Retrying in {_RETRY_DELAY}s...")
                    adaptive_sleep(_RETRY_DELAY)

                    # Reset to LOGIN state for a clean retry if we're still
                    # in a login sub-state
                    if config.state_manager.is_in_login_flow():
                        config.state_manager.set_state(BotState.LOGIN)

            print(f"[{self.name}] Login failed after {max_attempts} attempts")
            return False
        finally:
            # Always transition to IDLE when login flow ends,
            # whether it succeeded or failed
            if config.state_manager.is_in_login_flow():
                config.state_manager.set_state(BotState.IDLE)

    # ------------------------------------------------------------------
    # Screen Detection (for resumable login)
    # ------------------------------------------------------------------

    def _detect_current_phase(self) -> str:
        """
        Scan the screen to determine the current login phase.

        Checks for popups and screens from most specific (innermost
        popup) to most general to determine where in the login flow
        the game currently is. This enables pressing F3 at any point
        to resume without restarting.

        Returns:
            'incorrect_otp'     — Incorrect OTP error dialog visible
            'otp'               — OTP entry popup visible
            'wrong_password'    — Wrong password error dialog visible
            'password_reminder' — Password change reminder visible
            'login_screen'      — Login screen visible (need credentials)
            'post_login'        — Past login screen (channel/char select)
            'unknown'           — No known screen detected (race/transition)
        """
        from src.login.login_otp import login_otp
        from src.login.login_screen import login_screen

        # Check from innermost popup outward (most specific first)

        # 1. "Incorrect OTP Number" error dialog?
        if login_otp._detect_incorrect_otp():
            return 'incorrect_otp'

        # 2. OTP entry dialog?
        if login_otp.is_open(use_cache=False):
            return 'otp'

        # 3. Wrong password error dialog?
        if login_screen.detect_wrong_password():
            return 'wrong_password'

        # 4. Password change reminder popup?
        if login_screen.detect_password_change_reminder():
            return 'password_reminder'

        # 5. Login screen (login button visible)?
        if login_screen.is_active(use_cache=False):
            return 'login_screen'

        # 6. Check if we're actually at channel select (world/channel visible)
        from src.login.channel_selector import channel_selector
        if channel_selector.is_active(use_cache=False):
            return 'post_login'

        # 7. Character select screen?
        from src.login.character_select import character_select
        if character_select.is_active(use_cache=False):
            return 'character_select'

        # 8. Nothing matched — detection race or transitioning screen
        #    Return 'unknown' to avoid incorrectly advancing state
        return 'unknown'

    # ------------------------------------------------------------------
    # Individual Steps
    # ------------------------------------------------------------------

    def _step_login_screen(self, username: str = None,
                           password: str = None,
                           otp_secret: str = None) -> bool:
        """
        Step 1: Handle the login screen.

        Enters credentials, dismisses popups, handles OTP, and waits
        for transition to the channel select screen.  State is set to
        LOGIN_CHANNEL_SELECT on success (handled by LoginScreen.login).
        """
        from src.login.login_screen import login_screen

        print(f"[{self.name}] Step 1: Login screen")

        if not login_screen.is_active(use_cache=False):
            print(f"[{self.name}] Login screen not visible, skipping step 1")
            # If we're in LOGIN state but screen isn't visible, we can't proceed
            if config.state_manager.state == BotState.LOGIN:
                return False
            return True

        return login_screen.login(username, password, otp_secret)

    def _step_channel_select(self) -> bool:
        """
        Step 2: Handle world/channel selection.

        Clicks the Bootes world button, waits for the channel grid,
        and selects a random non-VIP channel (CH.1–CH.27).
        """
        from src.login.channel_selector import channel_selector

        print(f"[{self.name}] Step 2: Channel select")

        if not channel_selector.is_active(use_cache=False):
            print(f"[{self.name}] Channel select screen not visible, "
                  "waiting...")
            if not channel_selector.wait_for_screen(timeout=_STEP_TIMEOUT):
                print(f"[{self.name}] Channel select screen did not appear")
                return False

        if not channel_selector.select_channel():
            print(f"[{self.name}] Channel selection failed")
            return False

        print(f"[{self.name}] Channel selected, advancing state")
        config.state_manager.set_state(BotState.LOGIN_CHARACTER_SELECT)
        return True

    def _step_character_select(self) -> bool:
        """
        Step 3: Handle character selection and optional PIN.

        Double-clicks the character slot for the active preset, then
        waits for the PIN dialog. If PIN appears, enters it via
        GamePin. If the game loads directly (no PIN), proceeds.
        """
        from src.login.character_select import character_select
        from src.game.game_pin import game_pin

        print(f"[{self.name}] Step 3: Character select")

        if not character_select.is_active(use_cache=False):
            print(f"[{self.name}] Character select screen not visible, "
                  "waiting...")
            if not character_select.wait_for_screen(timeout=_STEP_TIMEOUT):
                print(f"[{self.name}] Character select screen did not appear")
                return False

        if not character_select.select_and_enter():
            print(f"[{self.name}] Character selection failed")
            return False

        # Wait for PIN dialog or game load
        result = character_select.wait_for_pin_or_game(timeout=_STEP_TIMEOUT)

        if result == 'pin':
            print(f"[{self.name}] Entering PIN...")
            if not game_pin.enter_pin():
                print(f"[{self.name}] PIN entry failed")
                return False
            # Dismiss weak security dialog if it appears after PIN
            self._dismiss_weak_security()
            print(f"[{self.name}] PIN entered, waiting for game to load...")
            adaptive_sleep(_POST_LOGIN_SETTLE)

        elif result == 'game':
            print(f"[{self.name}] Game loading directly (no PIN required)")
            # Dismiss weak security dialog if it appears (e.g. no OTP set)
            self._dismiss_weak_security()
            adaptive_sleep(_POST_LOGIN_SETTLE)

        elif result == 'timeout':
            print(f"[{self.name}] Character select did not advance")
            return False

        return True

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _dismiss_weak_security(self, timeout: float = 3.0):
        """Dismiss weak-security dialogs that may appear after PIN entry.

        Checks for both the standard 'weak security' dialog and the
        'weak security first password' variant (shown when no OTP is
        configured).  Polls for up to ``timeout`` seconds and presses
        ESC to dismiss whichever is found.
        """
        from src.login.character_select import (
            WEAK_SECURITY_DIALOG, _TH_WEAK_SECURITY,
            WEAK_SECURITY_FIRST_PASSWORD, _TH_WEAK_SECURITY_FIRST_PASSWORD,
        )
        from src.common.vkeys import operational_press

        # Build list of (template, threshold, label) to check
        dialogs = []
        if WEAK_SECURITY_DIALOG is not None:
            dialogs.append((WEAK_SECURITY_DIALOG, _TH_WEAK_SECURITY,
                            'Weak security'))
        if WEAK_SECURITY_FIRST_PASSWORD is not None:
            dialogs.append((WEAK_SECURITY_FIRST_PASSWORD,
                            _TH_WEAK_SECURITY_FIRST_PASSWORD,
                            'Weak security (first password)'))
        if not dialogs:
            return

        start = time.time()
        poll = 0.5

        while time.time() - start < timeout:
            frame = config.capture.frame
            if frame is not None:
                from src.common import utils
                for template, threshold, label in dialogs:
                    matches = utils.multi_match(
                        frame, template, threshold=threshold
                    )
                    if matches:
                        print(f"[{self.name}] {label} dialog detected, "
                              "dismissing...")
                        operational_press('esc', 1, down_time=0.1)
                        adaptive_sleep(0.5)
                        return
            time.sleep(poll)

    def _wait_for_state_advance(self, current_state: BotState,
                                timeout: float = _STEP_TIMEOUT) -> bool:
        """
        Wait for the bot state to advance beyond ``current_state``.

        Used for unimplemented steps where the user or a future
        controller will manually advance the state.

        Args:
            current_state: The state we're waiting to leave.
            timeout: Maximum wait time.

        Returns:
            True if the state changed before timeout.
        """
        start = time.time()
        poll = 1.0

        while time.time() - start < timeout:
            if config.state_manager.state != current_state:
                return True
            time.sleep(poll)

        print(f"[{self.name}] Timed out waiting for state to advance "
              f"past {current_state.value}")
        return False


# Singleton instance
login_flow = LoginFlow()
