"""Bot state management system."""

import time
from enum import Enum


class BotState(Enum):
    """
    Unified bot state machine.

    Represents both what the bot is doing AND where the game client is.
    Used by GameInterface.VALID_STATES to enforce which windows can
    open in which states.

    State transitions::

        LOGIN ──► LOGIN_CHANNEL_SELECT ──► LOGIN_CHARACTER_SELECT ──► IDLE
                                                                       │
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
    """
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

    # Convenience sets for state checks
    _LOGIN_STATES = None  # Populated after class creation


# Populate convenience sets (can't reference Enum members inside the class body)
BotState._LOGIN_STATES = frozenset({
    BotState.LOGIN,
    BotState.LOGIN_CHANNEL_SELECT,
    BotState.LOGIN_CHARACTER_SELECT,
})


class BotStateManager:
    """Centralizes bot state management and provides semantic checks."""
    
    BLACK_SCREEN_GRACE_PERIOD = 3  # Seconds to wait after certain states before checking black screen
    
    def __init__(self):
        self._state = BotState.IDLE
        self._previous_state = BotState.IDLE
        self._state_change_time = 0
    
    @property
    def state(self):
        """Get current bot state."""
        return self._state
    
    def set_state(self, new_state: BotState):
        """Set bot state and notify GUI."""
        if self._state != new_state:
            old_state = self._state
            self._previous_state = old_state
            self._state = new_state
            self._state_change_time = time.time()
            
            # Late import to avoid circular dependency
            from src.common import config
            
            # Update GUI if it exists
            if config.gui is not None and hasattr(config.gui, 'view') and hasattr(config.gui.view, 'status'):
                config.gui.view.status.set_bot_state(new_state)
            
            # Add logging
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
        if self._state in BotState._LOGIN_STATES:
            return False
        # Grace period after leaving certain states to avoid false triggers
        # (e.g., lingering dark frames after ardent teleport, cash shop exit, or revival)
        if self._previous_state in (BotState.REVIVING, BotState.ARDENT, BotState.IN_CASH_SHOP, BotState.CHANGING_CHANNELS):
            if time.time() - self._state_change_time < self.BLACK_SCREEN_GRACE_PERIOD:
                return False
        return True
    
    def is_active(self) -> bool:
        """Check if bot is in any active state (not idle or login)."""
        return self._state in (BotState.ENABLED, BotState.ARDENT, BotState.IN_CASH_SHOP)

    def is_in_login_flow(self) -> bool:
        """Check if bot is in any login flow state."""
        return self._state in BotState._LOGIN_STATES
