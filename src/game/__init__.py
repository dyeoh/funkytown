"""
Game Interface System
======================

Provides a unified interface for detecting and managing in-game UI elements.
All game controllers inherit from WindowInterface or ScreenInterface to ensure
consistent behavior.

These are in-game controllers (ESC menu, Cash Shop, Ardent travel, PIN entry,
Storage, Character Swap, Dailies, etc.), NOT application GUI components
(those live in src/gui/).

State Validation:
    Each controller declares a VALID_STATES set of BotState values where it
    can be activated. The base class enforces this check in open() so
    subclasses don't need ad-hoc blocking logic.

Usage:
    from src.game import ardent

    if ardent.is_open():
        ardent.close()

    if ardent.open():
        # Window is now open
        pass

Available Controllers:
    - Ardent: Ardentmill travel menu (in-game only)
    - GameMenu: ESC / hamburger menu (in-game only)
    - CashShop: Cash Shop (from idle/town only)
    - GamePin: 2nd password PIN entry dialog
    - TownMenu: Town sidebar menu (storage, etc.)
"""

from enum import Enum, auto

from src.common import config, utils
from src.common.timing import timing, adaptive_sleep
from src.common.bot_state import BotState

# Import new base interfaces from ui_interfaces
from src.common.ui_interfaces import (
    WindowInterface,
    ScreenInterface,
    DetectionResult as UIDetectionResult,
    CursorSafety as UICursorSafety,
)


class WindowState(Enum):
    """Possible states for a window."""
    UNKNOWN = auto()     # State cannot be determined
    CLOSED = auto()      # Window is definitely closed
    OPENING = auto()     # Window is in transition to open
    OPEN = auto()        # Window is definitely open
    CLOSING = auto()     # Window is in transition to close
    BLOCKED = auto()     # Window cannot be opened (wrong game state, etc.)


# Re-export new interfaces for backward compatibility
# New controllers should import from src.common.ui_interfaces directly
DetectionResult = UIDetectionResult
CursorSafety = UICursorSafety


# Import controller implementations for easy access
from src.game.ardent import Ardent, ardent
from src.game.game_menu import GameMenu, game_menu
from src.game.cash_shop import CashShop, cash_shop
from src.game.game_pin import GamePin, game_pin
from src.game.town_menu import TownMenu, town_menu
from src.game.character_swap import CharacterSwap, character_swap
from src.game.storage import Storage, storage
from src.game.scheduler import Dailies, dailies
from src.game.world_map import WorldMap, world_map
from src.game.game_guide import GameGuide, game_guide

__all__ = [
    # Window states
    'WindowState',
    
    # Base interfaces
    'WindowInterface',
    'ScreenInterface',
    'DetectionResult',
    'CursorSafety',
    
    # Bot state
    'BotState',
    
    # Controllers (instances)
    'Ardent',
    'ardent',
    'GameMenu',
    'game_menu',
    'CashShop',
    'cash_shop',
    'GamePin',
    'game_pin',
    'TownMenu',
    'town_menu',
    'CharacterSwap',
    'character_swap',
    'Storage',
    'storage',
    'Dailies',
    'dailies',
    'WorldMap',
    'world_map',
    'GameGuide',
    'game_guide',
]
