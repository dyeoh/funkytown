"""A collection of all commands that Shadower can use to interact with the game. 	"""

from src.common import config, settings, utils
import time
import math
import random
from src.routine.components import Command
from src.common.vkeys import press, key_down, key_up


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space' 

    # Buffs
    MAPLE_WARRIOR = '8' 
    ROPE = 'alt'
    DICE = 'home'

    # Skills
    CANNON_BAZOOKA = 'x' 
    GIANT_CANNONBALL = 's' 
    SPECIAL_MONKEY_ESCORT = 'delete'
    MONKEY_MILITIA = 'w' 
    ANCHOR = 'q' 
    NAUTILUS = 'e'
    CRATER = 'a'

    #Potions
    WEALTH_POTION = 'y'
    UNION_MESO = '7'
    POWER_ELIXIR = 'd'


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
    press(Key.FLASH_JUMP, num_presses)

class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 3, up_time=0.45)

class LongRope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 2, down_time=1)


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
                        FlashJump('up').main()
                    else:
                        key_down('down')
                        time.sleep(0.05)
                        press(Key.JUMP, 3, down_time=0.1)
                        key_up('down')
                        time.sleep(0.05)
                    counter -= 1
            error = utils.distance(config.player_pos, self.target)
            toggle = not toggle


class Buff(Command):

    """Uses each of Adele's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.cd250_buff_time = 0
        self.cd30_buff_time = 0
        self.cd180_buff_time = 0
        self.cd90_buff_time = 0
        self.cd60_buff_time = 0
        self.union_meso = 0
        self.wealth = 0

    def main(self):
        now = time.time()
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.MAPLE_WARRIOR, 2, down_time=0.5)
            self.cd250_buff_time = now
        if self.cd30_buff_time == 0 or now - self.cd30_buff_time \
            > 30:
            press(Key.NAUTILUS, 2, down_time=0.3)
            self.cd30_buff_time = now
        if self.cd180_buff_time == 0 or now - self.cd180_buff_time \
            > 180:
            press(Key.DICE, 2, down_time=0.3)
            press(Key.POWER_ELIXIR, 2, down_time=0.3)
            self.cd180_buff_time = now
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.SPECIAL_MONKEY_ESCORT, 2, down_time=0.3)
            self.cd90_buff_time = now
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 60:
            press(Key.CRATER, 2, down_time=0.3)
            self.cd60_buff_time = now
        

        # if self.union_meso == 0 or now - self.union_meso \
        #     > 31 * 60:
        #     press(Key.UNION_MESO, 1, down_time=0.5)
        #     self.union_meso = now

        # if self.wealth == 0 or now - self.wealth \
        #     > 7230:
        #     press(Key.WEALTH, 1, down_time=0.5)
        #     self.wealth = now

			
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
			
class BigCannonball(Command):
    """
    BigCannonball in a given direction, jumping if specified. Adds the player's position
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
        press(Key.GIANT_CANNONBALL, num_presses)
        key_up(self.direction)
        if settings.record_layout:
	        config.layout.add(*config.player_pos)


class CannonBazooka(Command):
    """Attacks using 'CannonBazooka' in a given direction."""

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
            press(Key.CANNON_BAZOOKA, self.attacks, down_time=0.05)
        key_up(self.direction)
        if self.attacks > 2:
            time.sleep(0.3)
        else:
            time.sleep(0.2)
        
class MonkeyMilitia(Command):
    """
    Uses 'MonkeyMilitia' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.monkey_cd = 0

    def main(self):
        now = time.time()
        if self.monkey_cd == 0 or now - self.monkey_cd \
            > 60:
            if self.direction:
                press(self.direction, 1, down_time=0.1, up_time=0.05)
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=0.1, up_time=0.05)
                else:
                    press('right', 1, down_time=0.1, up_time=0.05)
            press(Key.MONKEY_MILITIA, 3)
            self.monkey_cd = now

class Anchor(Command):
    """
    Uses 'Anchor' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.anchor_cd = 0

    def main(self):
        now = time.time()
        if self.anchor_cd == 0 or now - self.anchor_cd \
            > 60:
            if self.direction:
                press(self.direction, 1, down_time=0.1, up_time=0.05)
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=0.1, up_time=0.05)
                else:
                    press('right', 1, down_time=0.1, up_time=0.05)
            press(Key.ANCHOR, 3)
            self.anchor_cd = now

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3) 		

# class ErdaShower(Command):
#     """
#     Use ErdaShower in a given direction, Placing ErdaFountain if specified. Adds the player's position
#     to the current Layout if necessary.
#     """

#     def __init__(self, direction, jump='False'):
#         super().__init__(locals())
#         self.direction = settings.validate_arrows(direction)
#         self.jump = settings.validate_boolean(jump)
#         self.erda_shower_cd = 0

#     def main(self):
#         now = time.time()
#         if self.erda_shower_cd == 0 or now - self.erda_shower_cd \
#             > 60:
#             num_presses = 3
#             time.sleep(0.05)
#             if self.direction in ['up', 'down']:
#                 num_presses = 2
#             if self.direction != 'up':
#                 key_down(self.direction)
#                 time.sleep(0.05)
#             if self.jump:
#                 if self.direction == 'down':
#                     press(Key.JUMP, 3, down_time=0.1)
#                 else:
#                     press(Key.JUMP, 1)
#             if self.direction == 'up':
#                 key_down(self.direction)
#                 time.sleep(0.05)
#             press(Key.ERDA_SHOWER, num_presses)
#             key_up(self.direction)
#             if settings.record_layout:
#                 config.layout.add(*config.player_pos)
#             self.erda_shower_cd = now