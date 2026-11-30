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

import threading
import time
from functools import wraps

from src.common import config
from src.common.bot_state import LOGIN_STATES, BotState
from src.common.step_timer import timed
from src.common.timing import adaptive_sleep, ui_speed


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------
class LoginFatalError(Exception):
    """Raised for non-retryable login failures (e.g. wrong password)."""
    pass


def require_client_focus(step_fn):
    """Decorator: focus the client window before running a login step.

    Every click/keypress in the login flow implicitly assumes the game
    window has focus — if it doesn't, the input is either silently
    dropped or lands on whatever window IS focused. focus_client_window()
    previously had exactly one call site (login_screen's credential
    entry); every other step could click/type into the void with no
    guarantee the window was even in front. One focus call per step
    (not per click) is enough — it's cheap and the window doesn't
    typically lose focus mid-step.
    """
    @wraps(step_fn)
    def wrapper(self, *args, **kwargs):
        from src.login.launcher_screen import launcher_screen
        launcher_screen.focus_client_window()
        return step_fn(self, *args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_MAX_LOGIN_ATTEMPTS = 3
_RETRY_DELAY = 5.0          # Seconds between login retries
_STEP_TIMEOUT = 30.0        # Max seconds to wait for each step transition
_GAME_LOAD_POLL_S = 0.2
_GAME_LOAD_TIMEOUT = 10.0  # PIN/char select -> in the game world, dialogs cleared on the way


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
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def is_running(self) -> bool:
        """Whether a login flow started via start() is currently in progress."""
        return self._thread is not None and self._thread.is_alive()

    def start(self, on_complete=None) -> bool:
        """Run full_login() in a background thread, guarding against overlap.

        This is the single entrypoint every trigger (auto-login on state
        change, the F3 hotkey, disconnect-triggered relogin) should use to
        start a login flow. Multiple callers can race to request a login
        at the same moment (e.g. a disconnect handler explicitly requesting
        a relogin right as the state-change listener it just triggered
        fires its own auto-login) — without a shared, atomically-checked
        guard, both would call full_login() concurrently and end up
        clicking/typing into the same credential fields at once.

        Args:
            on_complete: Optional callback invoked with the login's bool
                result once it finishes (success or failure).

        Returns:
            True if a new login flow was started, False if one was
            already running (treated as a no-op, not an error).
        """
        with self._lock:
            if self.is_running():
                return False

            def _run():
                success = False
                try:
                    success = self.full_login()
                finally:
                    if on_complete:
                        on_complete(success)

            self._thread = threading.Thread(target=_run, daemon=True)
            self._thread.start()
            return True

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

        # Clear any known interruption dialog before observing the phase —
        # a wrong-password/incorrect-OTP popup sitting on top of a screen
        # would otherwise mask what's actually underneath it.
        self._check_for_interruptions()

        # Detect what's actually on screen to support resuming from
        # any popup or state (OTP dialog, password reminder, etc.)
        # wrong-password/incorrect-OTP are not phases here — they're
        # handled generically by _check_for_interruptions() above, before
        # detection ever runs.
        with timed('Login: phase detection'):
            phase = self._detect_current_phase()
        print(f"[{self.name}] Detected screen phase: {phase}")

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

        elif phase == 'login_screen':
            # Full login from credential entry
            with timed('Login: step 1 (login screen)'):
                ok = self._step_login_screen(username, password, otp_secret)
            if not ok:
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
            with timed('Login: step 2 (channel select)'):
                ok = self._step_channel_select()
            if not ok:
                return False
            state = config.state_manager.state

        # Step 3: Character select + PIN
        if state == BotState.LOGIN_CHARACTER_SELECT:
            with timed('Login: step 3 (character select + PIN)'):
                ok = self._step_character_select()
            if not ok:
                return False

        print(f"[{self.name}] Login flow completed, state: "
              f"{config.state_manager.state.value}")
        return True

    def full_login(self, username: str = None, password: str = None,
                   otp_secret: str = None,
                   max_attempts: int = _MAX_LOGIN_ATTEMPTS) -> bool:
        """Full login with retry logic, its input waits at the UI multiplier (see ui_speed)."""
        with ui_speed():
            return self._full_login(username, password, otp_secret, max_attempts)

    def _full_login(self, username: str = None, password: str = None,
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
        started = time.perf_counter()
        try:
            for attempt in range(1, max_attempts + 1):
                print(f"[{self.name}] Login attempt {attempt}/{max_attempts}")

                try:
                    if self.run(username, password, otp_secret):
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
            print(f"[Timing] Login: total: {time.perf_counter() - started:.2f} s")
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

        Checks from most specific (innermost popup) to most general to
        determine where in the login flow the game currently is. This
        enables pressing F3 at any point to resume without restarting.
        Interruption dialogs (wrong password, incorrect OTP, weak
        security, etc.) are not phases here — _check_for_interruptions()
        clears those generically before this runs, so whatever's
        detected below is always the real underlying screen.

        Returns:
            'otp'          — OTP entry popup visible
            'login_screen' — Login screen visible (need credentials)
            'post_login'   — Past login screen (channel/char select)
            'unknown'      — No known screen detected (race/transition)
        """
        from src.login.login_otp import login_otp
        from src.login.login_screen import login_screen

        if login_otp.is_open(use_cache=False):
            return 'otp'

        if login_screen.is_active(use_cache=False):
            return 'login_screen'

        from src.login.channel_selector import channel_selector
        if channel_selector.is_active(use_cache=False):
            return 'post_login'

        from src.login.character_select import character_select
        if character_select.is_active(use_cache=False):
            return 'character_select'

        return 'unknown'

    # ------------------------------------------------------------------
    # Individual Steps
    # ------------------------------------------------------------------

    @require_client_focus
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
            return config.state_manager.state != BotState.LOGIN

        return login_screen.login(username, password, otp_secret)

    @require_client_focus
    def _step_channel_select(self) -> bool:
        """
        Step 2: Handle world/channel selection.

        Clicks the Bootes world button, waits for the channel grid,
        and selects a random non-VIP channel (CH.1–CH.27).
        """
        from src.login.channel_selector import channel_selector

        print(f"[{self.name}] Step 2: Channel select")

        self._check_for_interruptions()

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

    @require_client_focus
    def _step_character_select(self) -> bool:
        """
        Step 3: Handle character selection and optional PIN.

        Double-clicks the character slot for the active preset, then
        waits for the PIN dialog. If PIN appears, enters it via
        GamePin. If the game loads directly (no PIN), proceeds.
        """
        from src.game.game_pin import game_pin
        from src.login.character_select import character_select

        print(f"[{self.name}] Step 3: Character select")

        self._check_for_interruptions()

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
                if game_pin.last_rejected:
                    # Retrying would submit the same wrong 2nd password again
                    raise LoginFatalError("2nd password rejected")
                print(f"[{self.name}] PIN entry failed")
                return False
            print(f"[{self.name}] PIN entered, waiting for game to load...")
            with timed('Login: game load'):
                self._await_game_load()

        elif result == 'game':
            print(f"[{self.name}] Game loading directly (no PIN required)")
            with timed('Login: game load'):
                self._await_game_load()

        elif result == 'timeout':
            print(f"[{self.name}] Character select did not advance")
            return False

        return True

    # ------------------------------------------------------------------
    # Interruptions — dialogs that can appear unexpectedly at any point
    # ------------------------------------------------------------------

    def _interruption_handlers(self):
        """(recognizer, handler) pairs, checked in priority order.

        This is the single place a new unexpected dialog gets registered.
        Previously each new popup (e.g. the secondary-password weak
        security dialog) needed a bespoke check wedged into whichever
        step function happened to run when it could appear — this list
        is checked both at the top of every step (via _check_for_interruptions)
        and after actions known to sometimes trigger a popup, so a new
        entry here is a one-line change instead of a new code path.
        """
        from src.login.character_select import character_select
        from src.login.login_otp import login_otp
        from src.login.login_screen import login_screen

        return [
            (login_otp._detect_incorrect_otp, login_otp._dismiss_incorrect_otp),
            (login_screen.detect_wrong_password, self._handle_wrong_password),
            (character_select.detect_weak_security_dialog,
             character_select.dismiss_weak_security_dialog),
            (login_screen.detect_weak_security_first_password,
             login_screen.dismiss_weak_security_first_password),
        ]

    def _check_for_interruptions(self) -> bool:
        """Check known interruption dialogs once; handle the first match.

        Returns:
            True if an interruption was found and handled.
        """
        for recognizer, handler in self._interruption_handlers():
            if recognizer():
                print(f"[{self.name}] Interruption: {recognizer.__qualname__} "
                      f"-> {handler.__qualname__}")
                handler()
                return True
        return False

    def _await_game_load(self, timeout: float = _GAME_LOAD_TIMEOUT):
        """Clear interruption dialogs until the game world shows (menu icon), or timeout.

        Replaces a fixed 3 s dialog window plus two 3 s settles: returns as
        soon as the world is up, and keeps watching for dialogs (the
        secondary-password nag shows ~4 s after the PIN) for as long as it
        is not.
        """
        from src.game.game_menu import game_menu

        deadline = time.perf_counter() + timeout
        while time.perf_counter() < deadline:
            if self._check_for_interruptions():
                continue
            if game_menu.is_in_game_world():
                return True
            time.sleep(_GAME_LOAD_POLL_S)
        print(f"[{self.name}] Game world not seen within {timeout:.0f} s; continuing")
        return False

    def _handle_wrong_password(self):
        """Interruption handler for the wrong-password dialog — fatal, no retry."""
        from src.login.login_screen import login_screen

        login_screen.dismiss_wrong_password()
        login_screen._send_wrong_password_alert()
        raise LoginFatalError("Wrong password")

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
