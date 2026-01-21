"""A collection of all commands that Shadower can use to interact with the game. 	"""

from src.common import config, settings, utils
import time
import math
from src.routine.components import Command
from src.common.vkeys import press, key_down, key_up


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space'

    # Buffs
    BLESSED_HAMMER = 'a'
    UPPER_CHARGE = 'z'
    HOLY_UNITY = 'q'
    HEAL = 'u'
    AURA_WEAPON = '2'

    # Skills
    DIVINE_CHARGE = 'x' 
    MIGHTY_MJOLNIR = 's'
    SANCTUARY = "v"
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
    d_x = target[0] - config.player_pos[0]
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.UPPER_CHARGE, 1)
    if abs(d_x) > 0.1:
        press(Key.FLASH_JUMP, num_presses)

class UpperCharge(Command):

    def main(self):
        time.sleep(0.15)
        press(Key.UPPER_CHARGE, 1, down_time=0.5)
        time.sleep(1.5)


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
        while config.state_manager.state == config.BotState.ENABLED and counter > 0 and error > settings.adjust_tolerance:
            if toggle:
                d_x = self.target[0] - config.player_pos[0]
                threshold = settings.adjust_tolerance / math.sqrt(2)
                if abs(d_x) > threshold:
                    walk_counter = 0
                    if d_x < 0:
                        key_down('left')
                        while config.state_manager.state == config.BotState.ENABLED and d_x < -1 * threshold and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('left')
                    else:
                        key_down('right')
                        while config.state_manager.state == config.BotState.ENABLED and d_x > threshold and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('right')
                    counter -= 1
            else:
                d_y = self.target[1] - config.player_pos[1]
                if abs(d_y) > settings.adjust_tolerance / math.sqrt(2):
                    if d_y < 0:
                        press(Key.ROPE, 2, down_time=1)
                        if abs(d_y) < 0.12:
                            time.sleep(1.2)
                        else:
                            time.sleep(0.7)
                    else:
                        key_down('down')
                        time.sleep(0.05)
                        press(Key.JUMP, 3, down_time=0.1)
                        key_up('down')
                        time.sleep(0.7)
                    counter -= 1
            error = utils.distance(config.player_pos, self.target)
            toggle = not toggle


class Buff(Command):

    """Uses each of Adele's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0
        self.cd12_buff_time = 0
        self.cd250_buff_time = 0
        self.cdaura_weapon = 0
        self.cd90_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.SANCTUARY, 2, down_time=0.4)
            press(Key.MIGHTY_MJOLNIR, 2, down_time=0.4)
            press('8', 1, down_time=0.3)
            time.sleep(2)
            press(Key.HEAL, 1, down_time=0.4)
            time.sleep(2)
            self.cd12_buff_time = time.time()
            self.pre_buff_enabled = False

        now = time.time()
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.5)
            self.wealth = now
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.HOLY_UNITY, 3, down_time=0.3)
            time.sleep(0.3)
            self.cd90_buff_time = now
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 60:
            press(Key.BLESSED_HAMMER, 3, down_time=0.3)
            press(Key.HEAL, 3, down_time=0.3)
            time.sleep(0.3)
            self.cd60_buff_time = now
        if self.cd12_buff_time == 0 or now - self.cd12_buff_time \
            > 10:
            press(Key.MIGHTY_MJOLNIR, 2, down_time=0.4)
            press(Key.SANCTUARY, 2, down_time=0.4)
            time.sleep(0.45)
            self.cd12_buff_time = now
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=0.5)
            time.sleep(0.35)
            self.cd250_buff_time = now
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=0.3)
            time.sleep(0.3)
            self.cdaura_weapon = now
			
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


class DivineCharge(Command):
    """Attacks using 'CruelStab' in a given direction."""

    def __init__(self, direction, attacks=2, repetitions=1):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)

    def main(self):
        time.sleep(0.05)
        key_down(self.direction)
        time.sleep(0.05)
        if config.stage_fright and utils.bernoulli(0.7):
            time.sleep(utils.rand_float(0.1, 0.3))
        for _ in range(self.repetitions):
            press(Key.DIVINE_CHARGE, self.attacks, down_time=0.6)
        key_up(self.direction)

class JumpDivineCharge(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.15)
        press(Key.FLASH_JUMP, 2, down_time=0.09)
        time.sleep(0.1)
        press(Key.DIVINE_CHARGE, 1)
        key_up(self.direction)
        time.sleep(0.85)


class BlessedHammer(Command):
    """Uses 'MesoExplosion' once."""

    def main(self):
        press(Key.BLESSED_HAMMER, 1, up_time=0.05)

class MightyMjolnir(Command):
    """Uses 'MightyMjolnir' once."""

    def main(self):
        press(Key.MIGHTY_MJOLNIR, 3)
		
class Sanctuary(Command):
    """Uses 'Sanctuary' once."""

    def main(self):
        press(Key.SANCTUARY, 3)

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
        time.sleep(0.45)
        key_up('down')

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3)