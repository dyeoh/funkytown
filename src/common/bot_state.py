"""Bot state management system."""

from enum import Enum


class BotState(Enum):
    """Enumeration of possible bot states."""
    IDLE = "Idle"
    ENABLED = "Enabled"
    ARDENT = "Ardent"
    BLACK_SCREEN = "Black Screen"
    REVIVING = "Reviving"
    CHANGING_CHANNELS = "Changing Channels"


class BotStateManager:
    """Centralizes bot state management and provides semantic checks."""
    
    def __init__(self):
        self._state = BotState.IDLE
    
    @property
    def state(self):
        """Get current bot state."""
        return self._state
    
    def set_state(self, new_state: BotState):
        """Set bot state and notify GUI."""
        if self._state != new_state:
            old_state = self._state
            self._state = new_state
            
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
        return self._state not in (BotState.ARDENT, BotState.REVIVING)
    
    def is_active(self) -> bool:
        """Check if bot is in any active state (not idle)."""
        return self._state in (BotState.ENABLED, BotState.ARDENT)
