#!/usr/bin/python
# -*- coding: utf-8 -*-

"""A collection of all commands that Adele can use to interact with the game. ...."""

import random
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
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs

    END = 'end'
    HOME = 'home'
    PG_DWN = 'pagedown'
    PG_UP = 'pageup'

    # Skills

    WAB = 'x'
    GRENADE = 'c'
    ERDA_SHOWER = 'w'
    DRILL_CONTAINER = '`'
    DASH = 'v'
    POTION = 'd'
    LINE_INFANTRY = 'z'
    CALL_HUNTER = 'q'
    ASSISTANT_HUNTING_UNIT = 'delete'
    SPIDER_EYE = 'r'
    JAGUAR_RUSH = '4'
    CREST_OF_SOLAR = 'l'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = '9'
    DOUBLE_EXP = '0'


#########################
#       Commands        #
######################## # d

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Should not press any arrow keys, as those are handled by Auto Maple.
    """

    num_presses = 2
    # key_down(Key.WAB)
    if direction == 'up' or direction == 'down':
        num_presses = 1
    if config.stage_fright and direction != 'up' \
        and utils.bernoulli(0.75):
        time.sleep(utils.rand_float(0.075, 0.1))
    d_y = target[1] - config.player_pos[1]
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.JUMP, 1)
    press(Key.FLASH_JUMP, num_presses)
    # key_up(Key.WAB)


class Adjust(Command):

    """Fine-tunes player position using small movements."""

    def __init__(
        self,
        x,
        y,
        max_steps=5,
        ):

        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)

    def main(self):
        key_up(Key.WAB)
        counter = self.max_steps
        toggle = True
        error = utils.distance(config.player_pos, self.target)
        while config.enabled and counter > 0 and error \
            > settings.adjust_tolerance:
            if toggle:
                d_x = self.target[0] - config.player_pos[0]
                threshold = settings.adjust_tolerance / math.sqrt(2)
                if abs(d_x) > threshold:
                    walk_counter = 0
                    if d_x < 0:
                        key_down('left')
                        while config.enabled and d_x < -1 * threshold \
                            and walk_counter < 60:
                            time.sleep(0.05)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('left')
                    else:
                        key_down('right')
                        while config.enabled and d_x > threshold \
                            and walk_counter < 60:
                            time.sleep(0.05)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('right')
                    counter -= 1
            else:
                d_y = self.target[1] - config.player_pos[1]
                if abs(d_y) > settings.adjust_tolerance / math.sqrt(2):
                    if d_y < 0:
                        press(Key.ROPE, 2, down_time=0.6)
                        time.sleep(0.3)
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
        self.cd120_buff_time = 0
        self.cd250_buff_time = 0
        self.cd150_buff_time = 0
        # self.cd240_buff_time = 0
        # self.cd900_buff_time = 0
        # self.decent_buff_time = 0
        self.cd10_buff_time = 0
        self.union_meso = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            key_up(Key.WAB)
            press('j', 1, down_time=0.4)
            time.sleep(2)
            press('a', 1, down_time=0.2)
            time.sleep(0.5)
            press('8', 1, down_time=0.4)
            time.sleep(0.5)
            self.cd10_buff_time = time.time()
            time.sleep(4)
            self.pre_buff_enabled = False

        now = time.time()

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            key_up(Key.WAB)
            press(Key.PG_UP, 1, down_time=0.4)
            press(Key.HOME, 1, down_time=0.4)
            press(Key.END, 1, down_time=0.4)
            press('t', 1, down_time=0.4)
            press(Key.PG_DWN, 2, down_time=0.2)
            self.cd120_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            key_up(Key.WAB)
            press(Key.SPIDER_EYE, 2, down_time=0.4)
            press(Key.CREST_OF_SOLAR, 2, down_time=0.4)
            self.cd250_buff_time = now

        if self.cd150_buff_time == 0 or now - self.cd150_buff_time \
            > 150:
            key_up(Key.WAB)
            press('q', 2, down_time=0.4)
            self.cd150_buff_time = now
        
        if self.union_meso == 0 or now - self.union_meso \
            > 31 * 60:
            key_up(Key.WAB)
            press(Key.UNION_MESO, 1, down_time=0.5)
            press(Key.EXP_BUFF, 1, down_time=0.5)
            # press(Key.MUSH_BUFF, 1, down_time=0.5)
            press(Key.DOUBLE_EXP, 1, down_time=0.5)
            self.union_meso = now

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            # > 7215:
            key_up(Key.WAB)
            press(Key.WEALTH, 2, down_time=0.1)
            self.wealth = now

        if self.cd10_buff_time == 0 or now - self.cd10_buff_time \
            > 12:
            key_up(Key.WAB)
            press('a', 1, down_time=0.1)
            self.cd10_buff_time = now

            


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        # key_up(Key.WAB)
        # key_down(Key.WAB)
        key_down(self.direction)
        time.sleep(0.2)
        press(Key.FLASH_JUMP, 1)
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1)
        else:
            press(Key.FLASH_JUMP, 1)
        key_up(self.direction)
        # key_up(Key.WAB)


class Teleport(Command):

    """
    Teleports in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(
        self,
        direction,
        orientation,
        jump='False',
        ):

        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.orientation = settings.validate_arrows(orientation)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 3
        time.sleep(0.05)
        if self.direction in ['up', 'down']:
            num_presses = 2
        if self.direction != 'up':
            key_down(self.direction)
            key_down(self.orientation)
            time.sleep(0.05)
        if self.jump:
            if self.direction == 'down':
                press(Key.JUMP, 3, down_time=0.1)
            else:
                press(Key.JUMP, 1)
        if self.direction == 'up':
            key_down(self.direction)
            key_down(self.orientation)
            time.sleep(0.05)
        time.sleep(0.3)
        press(Key.TELEPORT, num_presses)
        time.sleep(1)
        key_up(self.direction)
        key_up(self.orientation)
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class Rope(Command):

    """Uses 'Storm' once."""

    def main(self):
        press(Key.ROPE, 2, down_time=0.8)
        # time.sleep(0.5)

class AHU(Command):

    """Uses 'Storm' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=0.4)
        time.sleep(0.1)
        press(Key.ASSISTANT_HUNTING_UNIT, 1, down_time=0.35)

class ErdaShower(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd120_buff_time = 0
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            key_down('down')
            time.sleep(0.1)
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            key_up('down')
            self.cd60_buff_time = now
        press(Key.GRENADE, 1, down_time=0.5)
        # press('right', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('left', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('right', 1, up_time=1)
        # time.sleep(0.2)
        # press(Key.GRENADE, 1, up_time=0.45)
        # time.sleep(0.2)
        # press('left', 1, up_time=1)
        # time.sleep(0.2)
        press(Key.GRENADE, 1, down_time=0.5)
        # if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
        #     > 120:
        #     press(Key.PG_DWN, 1, down_time=0.55)
        #     self.cd120_buff_time = now
        # press('b', 1, down_time=0.35)


class DrillContainer(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=0.25)
        press(Key.DRILL_CONTAINER, 2, down_time=0.1)

class Infantry(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def main(self):
        press(Key.LINE_INFANTRY, 2, down_time=0.1)

class CALL_HUNTER(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """
    def __init__(self):
        super().__init__(locals())
        self.cd_time = 0

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 60:
            press(Key.CALL_HUNTER, 2, down_time=0.3)
            self.cd_time = now
        
class Dash(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.DASH)
        press(Key.DASH, 1, down_time=0.4)
         


class WAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.WAB)
        key_down(Key.WAB)
        time.sleep(0.25)
        key_up(Key.WAB)

class KeyDownWAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_down(Key.WAB)

class KeyUpWAB(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        key_up(Key.WAB)

class Grenade(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        press(Key.GRENADE, 2, down_time=0.1)

class RAND_EXPRESSION(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        exp = random.randrange(1, 5)	
        key_down('f%d' % exp)
        
class JaguarRush(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_up(Key.WAB)
        press(self.direction, 1, down_time=0.4)
        press(Key.JAGUAR_RUSH, 1, down_time=0.4)