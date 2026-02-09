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
        Execute the login flow from the current state.

        Inspects the current bot state and runs the appropriate steps.
        Can be called repeatedly — it picks up from wherever the flow
        left off.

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

        # Step 1: Login screen → credentials + OTP → channel select
        if state == BotState.LOGIN:
            if not self._step_login_screen(username, password, otp_secret):
                return False
            state = config.state_manager.state

        # Step 2: Channel select (not yet implemented)
        if state == BotState.LOGIN_CHANNEL_SELECT:
            if not self._step_channel_select():
                return False
            state = config.state_manager.state

        # Step 3: Character select + PIN (not yet implemented)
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

                if self.run(username, password, otp_secret):
                    adaptive_sleep(_POST_LOGIN_SETTLE)
                    return True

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

        Not yet implemented — logs a message and returns True to allow
        manual completion or future automation.
        """
        print(f"[{self.name}] Step 2: Channel select (not yet implemented)")
        print(f"[{self.name}] Please select world/channel manually, "
              "then the bot will continue when it reaches IDLE state")

        # Future: from src.login.channel_selector import channel_selector
        #         return channel_selector.select(world, channel)

        return self._wait_for_state_advance(
            BotState.LOGIN_CHANNEL_SELECT,
            timeout=_STEP_TIMEOUT * 10  # Give user time for manual action
        )

    def _step_character_select(self) -> bool:
        """
        Step 3: Handle character selection and optional PIN.

        Not yet implemented — logs a message and returns True to allow
        manual completion or future automation.
        """
        print(f"[{self.name}] Step 3: Character select (not yet implemented)")
        print(f"[{self.name}] Please select character manually, "
              "then the bot will continue when it reaches IDLE state")

        # Future: from src.login.character_select import character_select
        #         if not character_select.select(slot):
        #             return False
        #         from src.login.login_pin import login_pin
        #         return login_pin.handle_pin(pin)

        return self._wait_for_state_advance(
            BotState.LOGIN_CHARACTER_SELECT,
            timeout=_STEP_TIMEOUT * 10
        )

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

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
