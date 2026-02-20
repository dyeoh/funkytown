"""A collection of variables shared across multiple modules."""

from typing import Optional, Tuple, List, Any, TYPE_CHECKING

if TYPE_CHECKING:
    from src.routine.routine import Routine
    from src.routine.layout import Layout
    from src.modules.bot import Bot
    from src.game.ardent import Ardent
    from src.modules.capture import Capture
    from src.modules.listener import Listener
    from src.modules.gui import GUI

from src.common.bot_state import BotState, BotStateManager

#########################
#       Constants       #
#########################
RESOURCES_DIR: str = 'resources'


#################################
#       Global Variables        #
#################################
# The player's position relative to the minimap
player_pos: Tuple[float, float] = (0, 0)

# Describes whether the main bot loop is currently running or not
enabled: bool = False

# If there is another player in the map, Auto Maple will purposely make random human-like mistakes
stage_fright: bool = False


#################################
#       Debug Flags             #
#################################
# Enable detailed Adjust logging (walk steps, edge detection, etc.)
# Set to True for debugging position issues, False for production
debug_adjust: bool = False


# Represents the current shortest path that the bot is taking
path: List[Tuple[float, float]] = []

# Current Preset
current_preset: Optional[int] = None


#############################
#       Shared Modules      #
#############################
# A Routine object that manages the 'machine code' of the current routine
routine: Optional['Routine'] = None

# Stores the Layout object associated with the current routine
layout: Optional['Layout'] = None

# Shares the main bot loop
bot: Optional['Bot'] = None

# Shares the ardent manager
ardent: Optional['Ardent'] = None

# Shares the video capture loop
capture: Optional['Capture'] = None

# Shares the keyboard listener
listener: Optional['Listener'] = None

# Shares the gui to all modules
gui: Optional['GUI'] = None

# Shares the API server for event broadcasting
api_server: Optional[Any] = None

# Login credentials (set by Security settings, read by LoginScreen)
login_username: str = ''
login_password: str = ''
login_username_saved: bool = False  # If True, game remembers username; bot skips typing it

# 2nd password / PIN (set by Security settings, read by GamePin)
pin: str = ''

# OTP / TOTP secret (set by Security settings, read by LoginOtp)
otp_secret: str = ''

#############################
#       Bot State System    #
#############################
# Global state manager instance
state_manager: BotStateManager = BotStateManager()