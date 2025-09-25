"""A collection of all commands that a Kanna can use to interact with the game."""

from src.common import config, settings, utils
import time
import math
from src.routine.components import Command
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
def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Should not press any arrow keys, as those are handled by Auto Maple.
    """

    num_presses = 2
    if direction == 'up' or direction == 'down':
        num_presses = 1
    if config.stage_fright and direction != 'up' and utils.bernoulli(0.75):
        time.sleep(utils.rand_float(0.1, 0.3))
    d_y = target[1] - config.player_pos[1]
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.JUMP, 1)
    press(Key.TELEPORT, num_presses)


class Adjust(Command):
    """Fine-tunes player position using small movements."""

    def __init__(self, x, y, max_steps=5):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)

    def main(self):
        counter = self.max_steps
        toggle = True
        error = utils.distance(config.player_pos, self.target)
        while config.enabled and counter > 0 and error > settings.adjust_tolerance:
            if toggle:
                d_x = self.target[0] - config.player_pos[0]
                threshold = settings.adjust_tolerance / math.sqrt(2)
                if abs(d_x) > threshold:
                    walk_counter = 0
                    if d_x < 0:
                        key_down('left')
                        while config.enabled and d_x < -1 * threshold and walk_counter < 60:
                            time.sleep(0.05)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('left')
                    else:
                        key_down('right')
                        while config.enabled and d_x > threshold and walk_counter < 60:
                            time.sleep(0.05)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('right')
                    counter -= 1
            else:
                d_y = self.target[1] - config.player_pos[1]
                if abs(d_y) > settings.adjust_tolerance / math.sqrt(2):
                    if d_y < 0:
                        Teleport('up').main()
                        time.sleep(0.3)
                    else:
                        key_down('down')
                        time.sleep(0.05)
                        press(Key.JUMP, 3, down_time=0.1)
                        key_up('down')
                        time.sleep(0.5)
                    counter -= 1
            error = utils.distance(config.player_pos, self.target)
            toggle = not toggle


class Buff(Command):
    """Uses each of Kanna's buffs once. Uses 'Haku Reborn' whenever it is available."""

    def __init__(self):
        super().__init__(locals())
        self.buff_time = 0
        self.wealth = 0
        self.union_meso = 0
        self.cd60_buff_time = 0
        self.cd45_buff_time = 0
        self.cd120_buff_time = 0
        self.cd180_buff_time = 0
        self.infinity_1 = 0
        self.infinity_2 = 0
        self.cd360_buff_time = 0
        self.door = 0
        self.cd10min = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [ Key.BAHAMUT, Key.SPEED_INFUSION ]
        if self.pre_buff_enabled:
            press(Key.GENESIS, 1, down_time=0.3)
            self.cd45_buff_time = time.time()
            time.sleep(0.4)
            press('8', 1, down_time=0.3)
            time.sleep(0.4)
            press('9', 1, down_time=0.3)
            time.sleep(0.4)
            press('0', 1, down_time=0.3)
            time.sleep(0.4)
            time.sleep(4)
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            time.sleep(0.5)
            press(Key.WEALTH, 2, down_time=0.1)
            self.wealth = now
        if self.union_meso == 0 or now - self.union_meso \
            > 30.7 * 60:
            press(Key.UNION_MESO, 2, down_time=0.1)
            # press(Key.EXP_BUFF, 1, down_time=0.5)
            # press(Key.MUSH_BUFF, 1, down_time=0.5)
            # press(Key.DOUBLE_EXP, 1, down_time=0.5)
            self.union_meso = now
        if self.buff_time == 0 or now - self.buff_time > 243:
            # press(Key.MAPLE_WARRIOR, 2, down_time=0.1)
            # press(Key.MEDITATION, 2, down_time=0.2)
            # press(Key.ELQUINES, 2, down_time=0.2)
            for key in buffs:
                press(key, 2, down_time=0.3)
            self.buff_time = now
        # if self.cd120_buff_time == 0 or now - self.cd120_buff_time > 122:
        #     press(Key.ANGEL_LIBRA, 3, down_time=0.2)
        #     self.cd120_buff_time = now
        # if self.cd180_buff_time == 0 or now - self.cd180_buff_time > 182:
        #     press(Key.PRAYER, 2, down_time=0.3)
        #     self.cd180_buff_time = now
        if self.infinity_2 == 0 or now - self.infinity_2 > 250:
            press(Key.INFINITY_TWO, 3, down_time=0.2)
            self.infinity_2 = now
        if now - self.infinity_2 > 80 and now - self.infinity_2 < 100:
            if self.infinity_1 == 0 or now - self.infinity_1 > 182:
                press(Key.INFINITY, 3, down_time=0.2)
                self.infinity_1 = now
        if now - self.infinity_2 > 160 and now - self.infinity_2 < 240:
            if self.cd180_buff_time == 0 or now - self.cd180_buff_time > 182:
                press(Key.PRAYER, 2, down_time=0.15)
                self.cd180_buff_time = now
        if self.cd360_buff_time == 0 or now - self.cd360_buff_time > 360:
            press(Key.HOLY_ADVENT, 3, down_time=0.2)
            self.cd360_buff_time = now

        if self.cd45_buff_time == 0 or now - self.cd45_buff_time > 30:
            press(Key.GENESIS, 2, down_time=0.3)
            self.cd45_buff_time = now
        
        if self.cd10min == 0 or now - self.cd10min > 10 * 60:
            press('d', 2, down_time=0.1)
            self.cd10min = now

        if self.door == 0 or now - self.door > 600:
            press(Key.HEAVENS_DOOR, 2, down_time=0.1)
            self.door = now
        

        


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
        num_presses = 3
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


class BigBang(Command):
    """Attacks using 'Chain Lightning' in a given direction."""

    def __init__(self, jump=False):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)

    def main(self):
        if self.jump:
            time.sleep(0.05)
            press(Key.JUMP, 1, down_time=0.3)
        press(Key.BIG_BANG, 1, down_time=utils.rand_float(0.2, 0.3))
        time.sleep(0.1)

class PeaceMaker(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        press(Key.PEACE_MAKER, 2, down_time=utils.rand_float(0.35, 0.4))
        time.sleep(0.1)

class Genesis(Command):
    """Uses 'Tengu Strike' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 30:
            press(Key.GENESIS, 2, down_time=0.2)
            time.sleep(0.3)
            self.cd = now

class UpJump(Command):
    """Uses 'Tengu Strike' once."""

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
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            # time.sleep(0.1)
            # key_down('down')
            # time.sleep(0.2)
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            # key_up('down')
            self.cd = now

class SolJanus(Command):
    """Uses 'Thunder Spear' once in turret mode"""

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            # time.sleep(0.1)
            # key_down('down')
            # time.sleep(0.2)
            press(Key.SOL_JANUS, 2, down_time=0.2)
            # key_up('down')
            self.cd = now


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

class PressUp(Command):

    def main(self):
        time.sleep(0.15)
        press('up', 2, down_time=0.2)