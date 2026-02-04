"""
Bishop Command Book
===================
A collection of all commands that a Bishop can use to interact with the game.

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
    BLESSING = 'page up'
    BAHAMUT = 'page down'
    MAPLE_WARRIOR = '7'
    INFINITY = 'shift'
    INFINITY_TWO = 'delete'
    SPEED_INFUSION = '4'
    TRIUMPH_FEATHER = 'w'
    DSE = '3'
    ARACHNID = 'ctrl'
    HEAVENS_DOOR = 'home'

    # Skills
    BIG_BANG = 'c'
    THUNDER_BREAK = 'v'
    ANGEL_LIBRA = 'q'
    GENESIS = 'f'
    PRAYER = 'r'
    FOUNTAIN = 'e'
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'
    PEACE_MAKER = 's'
    HOLY_ADVENT = 't'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
#########################

# Bishop teleport distance (approximate, in normalized screen units)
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
        t.sleep_fast()  # Wait for direction to register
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
        self.cd120_buff_time = 0
        self.cd180_buff_time = 0
        self.infinity_1 = 0
        self.infinity_2 = 0
        self.cd360_buff_time = 0
        self.door = 0
        # self.cd10min = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [Key.BAHAMUT, Key.SPEED_INFUSION]
        
        # One-time pre-buff setup
        if self.pre_buff_enabled:
            toggle_buffs = ['1', '8', '9', '0']
            for buff in toggle_buffs:
                press(buff, 1, down_time=t.skill_delay())
                t.sleep_after_buff()
            self.pre_buff_enabled = False

        now = time.time()
        
        # Wealth potion (~30 min cooldown)
        if self.wealth == 0 or now - self.wealth > 30.5 * 60:
            press(Key.GENESIS, 1, down_time=t.skill_delay())
            self.cd45_buff_time = time.time()
            t.sleep_after_buff()
            press(Key.HEAVENS_DOOR, 1, down_time=t.skill_delay())
            t.sleep_after_buff()
            self.door = time.time()
            time.sleep(4.5)  # Long animation wait
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.key_hold(0.2))
                t.sleep_after_buff()
            self.wealth = time.time()
        
        # Regular buffs (243s cooldown)
        if self.buff_time == 0 or now - self.buff_time > 243:
            for key in buffs:
                press(key, 2, down_time=t.skill_delay())
            self.buff_time = now
        
        # Infinity 2 (250s cooldown)
        if self.infinity_2 == 0 or now - self.infinity_2 > 250:
            press(Key.INFINITY_TWO, 3, down_time=t.key_hold(0.2))
            self.infinity_2 = now
        
        # Infinity 1 (182s cooldown, 80-100s after infinity_2)
        if now - self.infinity_2 > 80 and now - self.infinity_2 < 100:
            if self.infinity_1 == 0 or now - self.infinity_1 > 182:
                press(Key.INFINITY, 3, down_time=t.key_hold(0.2))
                self.infinity_1 = now
        
        # Prayer (182s cooldown, 160-240s after infinity_2)
        if now - self.infinity_2 > 160 and now - self.infinity_2 < 240:
            if self.cd180_buff_time == 0 or now - self.cd180_buff_time > 182:
                press(Key.PRAYER, 2, down_time=t.skill_delay())
                self.cd180_buff_time = now

        # Holy Advent (360s cooldown)
        if self.cd360_buff_time == 0 or now - self.cd360_buff_time > 360:
            press(Key.HOLY_ADVENT, 3, down_time=t.key_hold(0.2))
            time.sleep(3)  # Long animation wait
            self.cd360_buff_time = now


class Teleport(Command):
    """
    Teleports in a given direction, jumping if specified.
    Uses adaptive timing for reliable input registration.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 1
        dir_delay = t.direction_delay()  # Adaptive delay
        
        t.sleep_fast()  # Initial stabilization
        
        if self.direction in ['up', 'down']:
            num_presses = 2
        
        # Hold direction before teleport (except 'up')
        if self.direction != 'up':
            key_down(self.direction)
            time.sleep(dir_delay)
        
        # Optional jump for platform interaction
        if self.jump:
            if self.direction == 'down':
                press(Key.JUMP, 3, down_time=t.key_hold(0.1))
            else:
                press(Key.JUMP, 1)
        
        # 'Up' direction is held after jump
        if self.direction == 'up':
            key_down(self.direction)
            time.sleep(dir_delay)
        
        # Execute teleport
        press(Key.TELEPORT, num_presses)
        key_up(self.direction)
        
        # Wait for teleport to complete
        t.sleep_after_teleport()
        
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class BigBang(Command):
    """Attacks using 'Big Bang', optionally with a jump."""

    def __init__(self, jump=False):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)

    def main(self):
        if self.jump:
            t.sleep_fast()
            press(Key.JUMP, 1, down_time=t.skill_delay())
        press(Key.BIG_BANG, 1, down_time=t.key_hold(0.25))
        t.sleep(0.3)


class PeaceMaker(Command):
    """Uses 'Peace Maker' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        press(Key.PEACE_MAKER, 2, down_time=utils.rand_float(0.35, 0.4))
        t.sleep_fast()


class Genesis(Command):
    """Uses 'Genesis' (30s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 30:
            press(Key.GENESIS, 2, down_time=t.key_hold(0.2))
            t.sleep(0.3)
            self.cd = now


class UpJump(Command):
    """Performs an upward jump."""

    def main(self):
        t.sleep_fast()
        key_down('up')
        press(Key.JUMP, 2, down_time=t.skill_delay())
        key_up('up')


class Fountain(Command):
    """Uses 'Holy Fountain' (50s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 50:
            press(Key.FOUNTAIN, 2, down_time=t.skill_delay())
            self.cd = now


class ErdaShower(Command):
    """Uses 'Erda Shower' (60s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ERDA_SHOWER, 2, down_time=t.key_hold(0.2))
            self.cd = now
            t.sleep(0.3)


class SolJanus(Command):
    """Uses 'Sol Janus' (60s cooldown)."""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.SOL_JANUS, 2, down_time=t.key_hold(0.2))
            self.cd = now
            t.sleep(0.25)


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' (180s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 180:
            press(Key.ARACHNID, 2, down_time=t.skill_delay())
            self.cd = now


class PressUp(Command):
    """Presses the up key briefly."""

    def main(self):
        t.sleep_normal()
        press('up', 2, down_time=t.key_hold(0.2))