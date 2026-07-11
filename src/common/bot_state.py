"""Bot state management system."""

import time
from enum import Enum


class BotState(Enum):
    """
    Unified bot state machine.

    Represents both what the bot is doing AND where the game client is.
    Used by WindowInterface.VALID_STATES to enforce which windows can
    open in which states.

    State transitions::

        CLIENT_CLOSED ──► CLIENT_PATCHING ──► LAUNCHING ──► CLIENT_LAUNCHED
              ▲                                                    │
              │                              ┌─────────────────────┼─────────────────────┐
              │                              ▼                     ▼                     ▼
              │                           LOGIN ──► LOGIN_CHANNEL_SELECT ──► LOGIN_CHARACTER_SELECT
              │                              │                                            │
              │                              └──────────────────┬─────────────────────────┘
              │                                                  ▼
              │                                                 IDLE
              └──────────────────────────────────────────────────┘ (window closes from any state)

        IDLE ──► ENABLED                                               │
          ▲          │                                                 │
          │   ┌──────┼──────────────┐                                  │
          │   ▼      ▼              ▼                                  │
        IDLE◄─ IN_CASH_SHOP   ARDENT                                   │
          ▲         │           │                                      │
          │         ▼           ▼                                      │
          └─────────┴───────────┘                                      │
                REVIVING ──► ENABLED                                   │
             CHANGING_CHANNELS ──► ENABLED

    CLIENT_CLOSED can skip straight to LAUNCHING when no patch is pending, or
    directly to CLIENT_LAUNCHED if the client was already running before the
    bot started. From CLIENT_LAUNCHED, the exact login-flow screen (or
    already-in-game IDLE) is determined by template matching.
    """
    # --- Pre-login (no client window yet) ---
    CLIENT_CLOSED = "Client Closed"      # No MapleStory.exe process detected
    CLIENT_PATCHING = "Patching"         # Wizet patcher running, client not up yet
    LAUNCHING = "Launching"              # Client process spawned, waiting for the window
    CLIENT_LAUNCHED = "Client Launched"  # Window is open, exact screen not yet identified

    # --- Startup / Login Flow ---
    LOGIN = "Login"                                    # At login screen
    LOGIN_CHANNEL_SELECT = "ChannelSelect"             # Selecting world/channel
    LOGIN_CHARACTER_SELECT = "CharacterSelect"         # Selecting character (PIN popup may appear)

    # --- In-game / inactive ---
    IDLE = "Idle"                        # In-game, bot not running

    # --- Active ---
    ENABLED = "Enabled"                  # Bot running routine
    ARDENT = "Ardent"                    # Visiting Ardentmill

    # --- Transitions (cannot interact with game menus) ---
    IN_CASH_SHOP = "In Cash Shop"        # Inside the Cash Shop UI
    REVIVING = "Reviving"                # Death detected, reviving
    CHANGING_CHANNELS = "Changing Channels"  # Channel swap in progress


# Convenience set for login state checks (module-level to avoid Enum member issues)
LOGIN_STATES = frozenset({
    BotState.LOGIN,
    BotState.LOGIN_CHANNEL_SELECT,
    BotState.LOGIN_CHARACTER_SELECT,
})

# Client is not up yet (no window), so no game menu or login screen can be valid
PRE_LOGIN_STATES = frozenset({
    BotState.CLIENT_CLOSED,
    BotState.CLIENT_PATCHING,
    BotState.LAUNCHING,
    BotState.CLIENT_LAUNCHED,
})


class BotStateManager:
    """Centralizes bot state management and provides semantic checks.

    Uses the observer pattern to notify listeners of state changes,
    avoiding circular imports and tight coupling to specific modules.

    Usage::

        # Subscribe to state changes (e.g., in GUI init):
        config.state_manager.add_listener(self.on_state_changed)

        # Unsubscribe when no longer needed:
        config.state_manager.remove_listener(self.on_state_changed)
    """

    BLACK_SCREEN_GRACE_PERIOD = 3  # Seconds to wait after certain states before checking black screen

    def __init__(self):
        self._state = BotState.CLIENT_CLOSED
        self._previous_state = BotState.CLIENT_CLOSED
        self._state_change_time = 0
        self._listeners = []

    @property
    def state(self):
        """Get current bot state."""
        return self._state

    def add_listener(self, callback):
        """Register a callback to be notified on state changes.

        Callback signature: callback(new_state: BotState)
        """
        self._listeners.append(callback)

    def remove_listener(self, callback):
        """Unregister a previously registered callback."""
        try:
            self._listeners.remove(callback)
        except ValueError:
            pass

    def set_state(self, new_state: BotState):
        """Set bot state and notify all registered listeners."""
        if self._state != new_state:
            old_state = self._state
            self._previous_state = old_state
            self._state = new_state
            self._state_change_time = time.time()

            for listener in self._listeners:
                listener(new_state)

            print(f"Bot state changed: {old_state.value} -> {new_state.value}")

    def can_run_routine(self) -> bool:
        """Check if bot should execute routine commands."""
        return self._state == BotState.ENABLED

    def can_visit_ardent(self) -> bool:
        """Check if ardent visit can proceed or continue."""
        return self._state in (BotState.ENABLED, BotState.ARDENT)

    def should_check_black_screen(self) -> bool:
        """Check if black screen detection should run."""
        # Never check during login flow or transitional states
        if self._state in (BotState.ARDENT, BotState.IN_CASH_SHOP,
                           BotState.REVIVING, BotState.CHANGING_CHANNELS):
            return False
        if self._state in LOGIN_STATES:
            return False
        if self._state in PRE_LOGIN_STATES:
            return False
        # Grace period after leaving certain states to avoid false triggers
        # (e.g., lingering dark frames after ardent teleport, cash shop exit, or revival)
        in_grace_states = self._previous_state in (
            BotState.REVIVING, BotState.ARDENT, BotState.IN_CASH_SHOP, BotState.CHANGING_CHANNELS
        )
        return not (
            in_grace_states
            and time.time() - self._state_change_time < self.BLACK_SCREEN_GRACE_PERIOD
        )

    def is_active(self) -> bool:
        """Check if bot is in any active state (not idle or login)."""
        return self._state in (BotState.ENABLED, BotState.ARDENT, BotState.IN_CASH_SHOP)

    def is_in_login_flow(self) -> bool:
        """Check if bot is in any login flow state."""
        return self._state in LOGIN_STATES

    def is_pre_login(self) -> bool:
        """Check if the client window doesn't exist yet (closed/patching/launching)."""
        return self._state in PRE_LOGIN_STATES
