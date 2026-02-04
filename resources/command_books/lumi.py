"""
Luminous Command Book
=====================
A collection of all commands that Luminous can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()     # After using a skill
    t.sleep_after_teleport()  # After teleporting
    t.direction_delay()       # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up


# List of key mappings
class Key:
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'

    # Buffs
    TELEPORT_MASTERY = '8'
    OVERLOAD_MANA = '9'
    SHADOW_SHELL = '0'
    SEQUENCE = 'r'

    # Skills
    REFLECTION = 'c'
    APOCALYPSE = 'a'
    DEATH_SCYTHE = 'f'
    TWILIGHT_NOVA = 'a'

    #Summons
    GATE_OF_TRUTH = 's'
    PUNISHING_RESONATOR = 'w'
    ARACHNID = '3'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
#########################

# Luminous teleport distance (approximate, in normalized screen units)
TELEPORT_DISTANCE = 0.12

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Uses teleport for longer distances, walks for short distances to avoid overshooting.
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # HORIZONTAL MOVEMENT
    if direction in ['left', 'right']:
        horizontal_dist = abs(d_x)
        
        # Short distance: WALK instead of teleport to avoid overshooting
        if horizontal_dist < TELEPORT_DISTANCE * 0.7:
            time.sleep(0.15)
        else:
            # Long distance: Use teleport
            key_down(direction)
            time.sleep(0.035)
            press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
            key_up(direction)
            time.sleep(0.1)
    
    # VERTICAL MOVEMENT
    elif direction == 'up':
        if abs(d_y) > settings.move_tolerance * 1.5:
            press(Key.JUMP, 1)
        key_down('up')
        time.sleep(0.035)
        press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
        key_up('up')
        time.sleep(0.1)
    
    elif direction == 'down':
        if abs(d_y) > settings.move_tolerance * 1.5:
            press(Key.JUMP, 3)
        key_down('down')
        time.sleep(0.035)
        press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
        key_up('down')
        time.sleep(0.1)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Teleport for vertical movement."""

    def _move_up(self):
        """Use Teleport to move upward."""
        Teleport('up').main()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Uses each of Kanna's buffs once. Uses 'Haku Reborn' whenever it is available."""

    def __init__(self):
        super().__init__(locals())
        self.wealth = 0
        self.sequence = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            toggle_buffs = [Key.TELEPORT_MASTERY, Key.OVERLOAD_MANA, Key.SHADOW_SHELL]
            for buff in toggle_buffs:
                press(buff, 1, down_time=0.3)
                time.sleep(0.4)
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.DEATH_SCYTHE, 1, down_time=0.3)
            time.sleep(0.4)
            press(Key.TWILIGHT_NOVA, 1, down_time=0.3)
            time.sleep(0.4)
            time.sleep(4.5)
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.7)
            self.wealth = time.time()

        if self.sequence == 0 or now - self.sequence \
            > 120:
            press(Key.SEQUENCE, 1)
            time.sleep(0.3)
            press(Key.GATE_OF_TRUTH, 1)
            time.sleep(0.3)
        


class Teleport(Command):
    """
    Teleports in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 1
        if self.direction in ['up', 'down']:
            num_presses = 1
        if self.direction != 'up':
            key_down(self.direction)
            time.sleep(0.05)
        if self.jump:
            if self.direction == 'down':
                press(Key.JUMP, 3, down_time=0.1)
            else:
                press(Key.JUMP, 1)
        if self.direction == 'up':
            key_down(self.direction)
            time.sleep(0.05)
        press(Key.TELEPORT, num_presses)
        key_up(self.direction)
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class Reflection(Command):
    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction) if direction is not None else None

    def main(self):
        if(self.direction is not None):
            key_down(self.direction)
            time.sleep(0.05)
        press(Key.REFLECTION, 1)
        if(self.direction is not None):
            key_up(self.direction)

class UpJump(Command):
    def main(self):
        time.sleep(0.05)
        key_down('up')
        press(Key.JUMP, 2, down_time=0.3)
        key_up('up')    

class Fountain(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 50:
            press(Key.FOUNTAIN, 2, down_time=0.3) 
            self.cd = now  

class ErdaShower(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            self.cd = now
            time.sleep(0.3)

class SolJanus(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now
            time.sleep(0.3)


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 180:
            press(Key.ARACHNID, 2, down_time=0.3)
            self.cd = now
            time.sleep(0.3)

class PressUp(Command):

    def main(self):
        time.sleep(0.15)
        press('up', 2, down_time=0.2)