"""
Ice Lightning Command Book
==========================
A collection of all commands that Ice Lightning can use to interact with the game.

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
    MEDITATION = 'page up'
    ELQUINES = 'page down'
    MAPLE_WARRIOR = 'u'
    HOLY_SYMBOL = 'home'
    INFINITY = 'shift'
    INFINITY_TWO = 'delete'
    SPEED_INFUSION = '4'

    # Skills
    CHAIN_LIGHTNING = 'c'
    THUNDER_BREAK = 'v'
    ICE_AGE = 'q'
    BLIZZARD = 'f'
    COLD_EMBRACE = 'r'
    THUNDER_SPEAR = 'e'
    ICE_AURA = '2'
    ERDA_SHOWER = 'h'
    FROZEN_ORB = 'a'
    SOL_JANUS = 'j'
    FROZEN_LIGHTNING = 't'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
#########################

# Ice/Lightning teleport distance (approximate, in normalized screen units)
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
        self.buff_time = 0
        self.wealth = 0
        self.cd60_buff_time = 0
        self.cd45_buff_time = 0
        self.cd180_buff_time = 0
        self.cd360_buff_time = 0
        self.infinity_2 = 0
        self.infinity_1 = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [ Key.ELQUINES ]
        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            time.sleep(0.2)
            press(Key.FROZEN_LIGHTNING, 3, down_time=0.2)
            time.sleep(5.5)
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.5)
            self.wealth = time.time()
        
        if self.pre_buff_enabled:
            now = time.time()
            toggle_buffs = ['3', '8', '9', '0']
            for buff in toggle_buffs:
                press(buff, 1, down_time=0.3)
                time.sleep(0.4)
            self.pre_buff_enabled = False
        
        if self.buff_time == 0 or now - self.buff_time > 243:
            for key in buffs:
                press(key, 2, down_time=0.3)
            self.buff_time = now
        if self.infinity_2 == 0 or now - self.infinity_2 > 250:
            press(Key.INFINITY_TWO, 3, down_time=0.2)
            self.infinity_2 = now
        if now - self.infinity_2 > 80 and now - self.infinity_2 < 100:
            if self.infinity_1 == 0 or now - self.infinity_1 > 182:
                press(Key.INFINITY, 3, down_time=0.2)
                self.infinity_1 = now
        if self.cd45_buff_time == 0 or now - self.cd45_buff_time > 48:
            press(Key.BLIZZARD, 2, down_time=0.3)
            self.cd45_buff_time = now
        # if self.cd360_buff_time == 0 or now - self.cd360_buff_time > 360:
        #     press(Key.FROZEN_LIGHTNING, 3, down_time=0.2)
        #     time.sleep(3)
        #     self.cd360_buff_time = now

        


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
        time.sleep(0.05)
        if self.direction in ['up', 'down']:
            num_presses = 2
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


class ChainLightning(Command):
    """Attacks using 'Chain Lightning' in a given direction."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction

    def main(self):
        valid_direction = self.direction == 'right' or self.direction == 'left'
        if valid_direction:
            time.sleep(0.05)
            key_down(self.direction)
            time.sleep(0.05)
        press(Key.CHAIN_LIGHTNING, 1, down_time=0.2)
        time.sleep(0.1)
        if valid_direction:
            key_up(self.direction)
        time.sleep(0.1)

class FrozenOrb(Command):
    """Attacks using 'Chain Lightning' in a given direction."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction

    def main(self):
        valid_direction = self.direction == 'right' or self.direction == 'left'
        if valid_direction:
            time.sleep(0.05)
            key_down(self.direction)
            time.sleep(0.05)
        press(Key.FROZEN_ORB, 2, down_time=0.3)
        time.sleep(0.35)
        if valid_direction:
            key_up(self.direction)


class ThunderBreak(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.direction = direction
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 40:
            valid_direction = self.direction == 'right' or self.direction == 'left'
            if valid_direction:
                time.sleep(0.05)
                key_down(self.direction)
                time.sleep(0.05)
            press(Key.THUNDER_BREAK, 2, down_time=0.3)
            if valid_direction:
                key_up(self.direction)
            self.cd = now


class ColdEmbrace(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 120:
            press(Key.COLD_EMBRACE, 2, down_time=0.3)
            time.sleep(0.3)
            self.cd = now

class IceAge(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ICE_AGE, 2, down_time=0.2)
            time.sleep(0.3)
            self.cd = now

class Blizzard(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 45:
            press(Key.BLIZZARD, 2, down_time=0.2)
            time.sleep(0.3)
            self.cd = now

class UpJump(Command):
    """Uses 'Tengu Strike' once."""

    def main(self):
        time.sleep(0.05)
        key_down('up')
        press(Key.JUMP, 2, down_time=0.3)
        key_up('up')    

class ThunderSpearTurret(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 30:
            press(Key.THUNDER_SPEAR, 2, down_time=0.2)
            time.sleep(0.35)
            self.cd = now  

class ErdaShower(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            time.sleep(0.1)
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            time.sleep(0.25)
            self.cd = now  

class SolJanus(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            time.sleep(0.1)
            press(Key.SOL_JANUS, 2, down_time=0.2)
            time.sleep(0.25)
            self.cd = now  


class IceAuraTurret(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            time.sleep(0.1)
            key_down('down')
            time.sleep(0.2)
            press(Key.ICE_AURA, 2, down_time=0.2)
            key_up('down')  
            self.cd = now  

class PressUp(Command):

    def main(self):
        time.sleep(0.15)
        press('up', 2, down_time=0.2)
        time.sleep(0.15)
