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
# (x_px, y_px, frame_seq, captured_at, minimap_width) per new frame with a player
# match; read by the closed-loop walker trial (src/common/closed_loop).
player_sample: tuple[float, float, int, float, int] | None = None

# Describes whether the main bot loop is currently running or not
enabled: bool = False


#################################
#       Debug Flags             #
#################################
# Enable detailed Adjust logging (walk steps, edge detection, etc.)
# Set to True for debugging position issues, False for production
debug_adjust: bool = False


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


MAX_PRESETS = 4


def preset_is_usable(preset_num: int | None) -> bool:
    """True if preset N exists with both a command book and a routine."""
    if preset_num is None:
        return False
    from src.common.local_settings import local_settings
    preset = local_settings.get_preset(preset_num)
    return bool(preset and preset.get('command_book') and preset.get('routine'))


def preset_paths(preset_num: int | None) -> tuple[str, str] | None:
    """(command book path, routine path) of preset N, or None if either is missing."""
    import os
    if not preset_is_usable(preset_num):
        return None
    from src.common.local_settings import local_settings
    preset = local_settings.get_preset(preset_num)
    command_book = os.path.join(RESOURCES_DIR, 'command_books', f"{preset['command_book']}.py")
    routine = os.path.join(RESOURCES_DIR, 'routines', preset['command_book'], f"{preset['routine']}.csv")
    if not os.path.exists(command_book) or not os.path.exists(routine):
        return None
    return command_book, routine


def first_available_preset() -> int | None:
    """Lowest-numbered usable preset (1..MAX_PRESETS), or None if none is set up."""
    for preset_num in range(1, MAX_PRESETS + 1):
        if preset_is_usable(preset_num):
            return preset_num
    return None


def startup_preset() -> int | None:
    """Preset to load at startup: the restored one if still usable, else the first usable.

    Keeping a still-valid restored preset means a restart mid-rotation (max-meso
    swap) logs back in to the character it was on (preset N -> slot N-1).
    """
    if preset_is_usable(current_preset):
        return current_preset
    return first_available_preset()


def ensure_current_preset() -> bool:
    """Guarantee `current_preset` is set before a start path relies on it.

    If a preset is already active, this is a no-op. Otherwise falls back to
    the first usable preset. Returns False (and prints a warning) if there is
    nothing usable — callers must not proceed with the start sequence then.
    """
    if current_preset is not None:
        return True

    preset_num = first_available_preset()
    if preset_num is not None:
        save_preset(preset_num)
        print(f"[~] No active preset — defaulting to preset {preset_num}")
        return True

    print("[!] No preset configured — load/configure a preset before starting")
    return False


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

# Thread ident that alone may move or click the mouse while set (the Lie
# Detector starburst clicker); every other mouse call is dropped meanwhile.
cursor_owner: Optional[int] = None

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
