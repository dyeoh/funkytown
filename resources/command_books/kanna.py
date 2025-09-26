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
    CHARM = 'alt'

    # Buffs
    HAKU = 'page up'
    SENGOKU_WARRIOR = '8'
    HOLY_SYMBOL = '9'
    SPEED_INFUSION = 'l'
    SENGOKU_ALLY = '2'

    # Skills
    SHIKIGAMI = 'c'
    TENGU = 'v'
    LUCID_SOUL = '1'
    YAKSHA = 'e'
    VANQUISHER = 'shift'
    KISHIN = 'j'
    NINE_TAILS = 'end'
    ARACHNID = 'r'
    YIN_YANG = 'a'
    DOMAIN = 'q'
    PHANTOM_YAKSHA = 'w'
    BLOSSOM_BARRIER = 'd'
    YUKIONA = '`'
    OVERLOAD_MANA = '-'
    BALANCE = '1'
    ERDA_SHOWER = 'u'
    SOL_JANUS = '8'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    ARDENT = 'n'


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
                        time.sleep(0.3)
                    counter -= 1
            error = utils.distance(config.player_pos, self.target)
            toggle = not toggle


class Buff(Command):
    """Uses each of Kanna's buffs once. Uses 'Haku Reborn' whenever it is available."""

    def __init__(self):
        super().__init__(locals())
        self.haku_time = 0
        self.buff_time = 0
        self.yuki_time = 0
        self.nine_time = 0
        self.union_meso = 0
        self.wealth = 0
        self.sengoku_ally_time = 0
        self.ardent = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [Key.NINE_TAILS]

        if self.pre_buff_enabled:
            press(Key.YIN_YANG, 1, down_time=0.4)
            time.sleep(0.5)
            press('4', 1, down_time=0.4)
            time.sleep(2)
            press('d', 1, down_time=0.4)
            time.sleep(2)
            self.pre_buff_enabled = False
        
        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.WEALTH, 2, down_time=0.1)
            time.sleep(0.3)
            self.wealth = now
        if self.union_meso == 0 or now - self.union_meso \
            > 31 * 60:
            press(Key.UNION_MESO, 2, down_time=0.1)
            # press(Key.EXP_BUFF, 1, down_time=0.5)
            # press(Key.MUSH_BUFF, 1, down_time=0.5)
            # press(Key.DOUBLE_EXP, 1, down_time=0.5)
            self.union_meso = now
        if self.yuki_time == 0 or now - self.yuki_time > 77:
            press(Key.YUKIONA, 2)
            self.yuki_time = now
        if self.haku_time == 0 or now - self.haku_time > 300:
            press(Key.HAKU, 2)
            # press(Key.SENGOKU_WARRIOR, 2)
            self.haku_time = now
        if self.sengoku_ally_time == 0 or now - self.sengoku_ally_time > 122:
            press(Key.SENGOKU_ALLY, 2)
            self.sengoku_ally_time = now
        if self.buff_time == 0 or now - self.buff_time > settings.buff_cooldown:
            press(Key.BALANCE, 2)
            for key in buffs:
                press(key, 3, down_time=0.5)
            press(Key.PHANTOM_YAKSHA, 2, down_time=0.1)
            self.buff_time = now
        
        


class ErdaShower(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            self.cd = now  

class SolJanus(Command):
    """Uses 'Thunder Spear' once in turret mode"""
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now  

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


class Shikigami(Command):
    """Attacks using 'Shikigami Haunting' in a given direction."""

    def __init__(self, direction, attacks=2, repetitions=1, jump=False):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        time.sleep(0.05)
        key_down(self.direction)
        time.sleep(0.05)
        if self.jump:
            time.sleep(0.05)
            press(Key.JUMP, 1, down_time=0.2)
        if config.stage_fright and utils.bernoulli(0.7):
            time.sleep(utils.rand_float(0.1, 0.3))
        for _ in range(self.repetitions):
            press(Key.TENGU, 1, up_time=0.05)
            press(Key.SHIKIGAMI, self.attacks, up_time=0.05)
        key_up(self.direction)
        if self.attacks > 2:
            time.sleep(0.3)
        else:
            time.sleep(0.2)


class Tengu(Command):
    """Uses 'Tengu Strike' once."""

    def main(self):
        press(Key.TENGU, 1, up_time=0.05)

class CharacterJump(Command):
    """Uses 'Tengu Strike' once."""

    def main(self):
        time.sleep(0.05)
        press(Key.JUMP, 1, down_time=0.2)

class LucidSoul(Command):
    """
    Places 'Lucid Soul Summon' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)

    def main(self):
        if self.direction:
            press(self.direction, 1, down_time=0.1, up_time=0.05)
        else:
            if config.player_pos[0] > 0.5:
                press('left', 1, down_time=0.1, up_time=0.05)
            else:
                press('right', 1, down_time=0.1, up_time=0.05)
        press(Key.LUCID_SOUL, 3)


class Yaksha(Command):
    """
    Places 'Ghost Yaksha Boss' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 40:
            press(Key.BALANCE, 2)
            if self.direction:
                press(self.direction, 1, down_time=0.1, up_time=0.05)
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=0.1, up_time=0.05)
                else:
                    press('right', 1, down_time=0.1, up_time=0.05)
            press(Key.YAKSHA, 3)
            self.cd = now
        
class YakshaFineTuned(Command):
    """
    Places 'Ghost Yaksha Boss' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, x, y, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 31:
            Adjust(self.x, self.y).main()
            press(Key.BALANCE, 2)
            if self.direction:
                press(self.direction, 1, down_time=0.1, up_time=0.05)
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=0.1, up_time=0.05)
                else:
                    press('right', 1, down_time=0.1, up_time=0.05)
            press(Key.YAKSHA, 3)
            self.cd = now


class Vanquisher(Command):
    """Holds down 'Vanquisher's Charm' until this command is called again."""

    def main(self):
        key_up(Key.VANQUISHER)
        time.sleep(0.075)
        key_down(Key.VANQUISHER)
        time.sleep(0.15)


class Kishin(Command):
    """Uses 'Kishin Shoukan' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.BALANCE, 2)
            press(Key.KISHIN, 2, down_time=0.3)
            self.cd = now

class KishinFineTuned(Command):
    """Uses 'Kishin Shoukan' once."""

    def __init__(self, x, y, direction=None):
        super().__init__(locals())
        self.cd = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            Adjust(self.x, self.y).main()
            press(Key.BALANCE, 2)
            press(Key.KISHIN, 2, down_time=0.3)
            self.cd = now


class NineTails(Command):
    """Uses 'Nine-Tailed Fury' once."""

    def main(self):
        press(Key.NINE_TAILS, 3)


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



class Exorcist(Command):
    """Uses 'Exorcist's Charm' once."""

    def __init__(self, jump='False'):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)

    def main(self):
        if self.jump:
            press(Key.JUMP, 1, down_time=0.1, up_time=0.15)
        press(Key.YIN_YANG, 2, up_time=0.05)


class Domain(Command):
    """Uses 'Spirit's Domain' once."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 196:
            press(Key.BALANCE, 2)
            press(Key.DOMAIN, 3)
            self.cd = now
            


class Legion(Command):
    """Uses 'Ghost Yaksha: Great Oni Lord's Legion' once."""

    def main(self):
        press(Key.PHANTOM_YAKSHA, 2, down_time=0.1)


class BlossomBarrier(Command):
    """Places a 'Blossom Barrier' on the ground once."""

    def main(self):
        press(Key.BLOSSOM_BARRIER, 2)


class Yukimusume(Command):
    """Uses 'Yuki-musume Shoukan' once."""

    def main(self):
        press(Key.YUKIONA, 2)


class Balance(Command):
    """Restores mana using 'Mana Balance' once."""

    def main(self):
        press(Key.BALANCE, 2)


class Charm(Command):
    """Jumps up using 'Shikigami Charm'."""

    def main(self):
        press(Key.CHARM, 2)