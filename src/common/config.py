"""A collection of variables shared across multiple modules."""

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from src.game.ardent import Ardent
    from src.modules.bot import Bot
    from src.modules.capture import Capture
    from src.modules.consumables import ConsumableManager
    from src.modules.gui import GUI
    from src.modules.listener import Listener
    from src.modules.notifier import Notifier
    from src.routine.layout import Layout
    from src.routine.routine import Routine

from src.common.bot_state import BotStateManager

#########################
#       Constants       #
#########################
RESOURCES_DIR: str = 'resources'


#################################
#       Global Variables        #
#################################
# The player's position relative to the minimap
player_pos: tuple[float, float] = (0, 0)

# Describes whether the main bot loop is currently running or not
enabled: bool = False


#################################
#       Debug Flags             #
#################################
# Enable detailed Adjust logging (walk steps, edge detection, etc.)
# Set to True for debugging position issues, False for production
debug_adjust: bool = False


# Represents the current shortest path that the bot is taking
path: list[tuple[float, float]] = []

# Current Preset (persisted to .settings/preset)
current_preset: int | None = None


def save_preset(preset_num: int | None) -> None:
    """Save current preset to disk so it survives restarts."""
    import os
    import pickle
    global current_preset
    current_preset = preset_num
    settings_dir = '.settings'
    os.makedirs(settings_dir, exist_ok=True)
    path = os.path.join(settings_dir, 'preset')
    with open(path, 'wb') as f:
        pickle.dump({'current_preset': preset_num}, f)


def load_saved_preset() -> int | None:
    """Load last active preset from disk. Returns None if not saved."""
    import os
    import pickle
    path = os.path.join('.settings', 'preset')
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as f:
            data = pickle.load(f)
        return data.get('current_preset')
    except (EOFError, pickle.UnpicklingError, KeyError):
        return None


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

# Shares the notifier (set in src/modules/notifier.py Notifier.__init__)
notifier: Optional['Notifier'] = None

# Shares the consumable manager (set in src/modules/bot.py and
# src/modules/consumables.py)
consumables: Optional['ConsumableManager'] = None

# Login credentials (set by Security settings, read by LoginScreen)
login_username: str = ''
login_password: str = ''
login_username_saved: bool = False  # If True, game remembers username; bot skips typing it
enable_auto_login: bool = False     # If True, auto login when in LOGIN state

# 2nd password / PIN (set by Security settings, read by GamePin)
pin: str = ''

# OTP / TOTP secret (set by Security settings, read by LoginOtp)
otp_secret: str = ''

#############################
#       Bot State System    #
#############################
# Global state manager instance
state_manager: BotStateManager = BotStateManager()
