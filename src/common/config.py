"""A collection of variables shared across multiple modules."""

from enum import Enum

#########################
#       Constants       #
#########################
RESOURCES_DIR = 'resources'


#################################
#       Global Variables        #
#################################
# The player's position relative to the minimap
player_pos = (0, 0)

# Describes whether the main bot loop is currently running or not
enabled = False

# If there is another player in the map, Auto Maple will purposely make random human-like mistakes
stage_fright = False

# Represents the current shortest path that the bot is taking
path = []

#Pause routine
bot_paused = False

# Disable black screen alert
black_screen_disabled = False

#Changing channel
changing_channel = False

#Current Preset
current_preset = None


#############################
#       Shared Modules      #
#############################
# A Routine object that manages the 'machine code' of the current routine
routine = None

# Stores the Layout object associated with the current routine
layout = None

# Shares the main bot loop
bot = None

# Shares the auto ardent loop
auto_ardent = None

# Shares the video capture loop
capture = None

# Shares the keyboard listener
listener = None

# Shares the gui to all modules
gui = None

#############################
#       Shared Modules      #
#############################
#Bot state enums
class BotState(Enum):
    IDLE = "Idle"
    ENABLED = "Enabled"
    ARDENT = "Ardent"
    BLACK_SCREEN = "Black Screen"
    REVIVING = "Reviving"
    CHANGING_CHANNELS = "Changing Channels"

#Bot state
bot_state = BotState.IDLE

def set_bot_state(new_state: BotState):
    global bot_state
    if bot_state != new_state:
        old_state = bot_state
        bot_state = new_state
        # Update GUI if it exists
        if gui is not None and hasattr(gui, 'view') and hasattr(gui.view, 'status'):
            gui.view.status.set_bot_state(new_state)
        # Add logging
        print(f"Bot state changed: {old_state.value} -> {new_state.value}")