"""
Lynn Command Book
=================
A collection of all commands that Lynn can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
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
    FLASH_JUMP = 'space'

    # Buffs
    SEQUENCE = 'e'

    # Skills
    PLUM_BLOSSOM = 'x' 
    ARTFUL_BLADE = 'a'
    LOST_SOUL = "s"
    ROPE = 'alt'

    #Summons
    ARACHNID = 'r'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    WEALTH_POTION = 'y'
    UNION_MESO = '7'


#########################
#       Commands        #
#########################

# Flash jump distance (approximate, in normalized screen units)
FLASH_JUMP_DISTANCE = 0.15

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Uses flash jump for longer distances, walks for short distances to avoid overshooting.
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # Handle vertical movement
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.JUMP, 1)
    
    # Handle horizontal movement - only flash jump if distance is large enough
    if direction in ['left', 'right']:
        if abs(d_x) > FLASH_JUMP_DISTANCE * 0.6:
            # Stage fright randomization
            if config.stage_fright and utils.bernoulli(0.75):
                time.sleep(utils.rand_float(0.1, 0.3))
            press(Key.FLASH_JUMP, 2)
        else:
            # Short distance - just walk
            time.sleep(0.15)

class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def main(self):
        key_up(Key.PLUM_BLOSSOM)
        super().main()

    def _move_up(self):
        """Use Rope to move upward."""
        press(Key.ROPE, 2, down_time=t.key_hold(1.0))
        t.sleep_after_rope()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):

    """Uses each of Adele's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.cd_lost_soul = 0
        self.cd120_buff_time = 0
        self.cd250_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            self.pre_buff_enabled = False

        now = time.time()
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.LOST_SOUL, 2, down_time=0.3)
            press(Key.LOST_SOUL, 2, down_time=0.3)
            self.cd_lost_soul = time.time()
            time.sleep(5)
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.3)
                time.sleep(0.6)
            self.wealth = time.time()
        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            key_up(Key.PLUM_BLOSSOM)
            press(Key.SEQUENCE, 1, down_time=0.3)
            time.sleep(0.3)
            self.cd120_buff_time = now
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=0.5)
            time.sleep(0.3)
            self.cd250_buff_time = now


class FlashJump(Command):
    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.FLASH_JUMP, 1)
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1)
        else:
            press(Key.FLASH_JUMP, 1)
        key_up(self.direction)
        time.sleep(0.5)


class KeyDownPB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_down(Key.PLUM_BLOSSOM)

class KeyUpPB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.PLUM_BLOSSOM)

class ArtfulBlade(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd10_summon_time = 0

    def main(self):
        now = time.time()
        if self.cd10_summon_time == 0 or now - self.cd10_summon_time \
            > 10:
            press(Key.ARTFUL_BLADE, 2, down_time=0.2)
            time.sleep(0.3)
            self.cd10_summon_time = now

class ErdaShower(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            time.sleep(0.3)
            self.cd60_buff_time = now

class SolJanus(Command):
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 0:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now


class LongRope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=1)
        time.sleep(1.5)

class ShortRope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 4, down_time=0.2)
        time.sleep(1.2)

class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 2, down_time = 0.3) 	
        time.sleep(0.3)
        key_up('down')	