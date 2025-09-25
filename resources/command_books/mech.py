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

    HEX = 'a'
    MECHA_CARRIER = 't'
    MFL = 'e'
    ROLL_DICE = '0'

    # Skills

    SPLASH_F = 'x'
    HOMING_MISSILE = 'c'
    LINE_INFANTRY = 'z'
    ERDA_SHOWER = 'w'
    ROCK_N_SHOCK = 'f'
    RM7 = 's'
    BOTS_N_TOTS = 'q'
    SOL_JANUS = '9'
    MICRO_MISSILES = 'r'
    GROUND_ZERO = 'v'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    EXP_BUFF = 'n'
    MUSH_BUFF = 'm'
    DOUBLE_EXP = 'u'


#########################
#       Commands        #
######################## # d

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Should not press any arrow keys, as those are handled by Auto Maple.
    """

    num_presses = 2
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
                        press(Key.ROPE, 2, down_time=1)
                        if d_y < -0.12:
                            time.sleep(1.2)
                        else:
                            time.sleep(0.9)
                        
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
        self.cd80_buff_time = 0
        self.cd250_buff_time = 0
        self.cd180_buff_time = 0
        self.cd360_buff_time = 0
        # self.cd240_buff_time = 0
        # self.cd900_buff_time = 0
        # self.decent_buff_time = 0
        self.cd10_buff_time = 0
        self.union_meso = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.GROUND_ZERO, 2, down_time=0.2)
            self.cd360_buff_time = time.time()
            time.sleep(6)
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.WEALTH, 2, down_time=0.1)
            self.wealth = now

        if self.union_meso == 0 or now - self.union_meso \
            > 31 * 60:
            press(Key.UNION_MESO, 2, down_time=0.1)
            # press(Key.EXP_BUFF, 1, down_time=0.5)
            # press(Key.MUSH_BUFF, 1, down_time=0.5)
            # press(Key.DOUBLE_EXP, 1, down_time=0.5)
            self.union_meso = now

        if self.cd80_buff_time == 0 or now - self.cd80_buff_time \
            > 80:
            press(Key.HEX, 2, down_time=0.4)
            time.sleep(0.8)
            self.cd80_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ROLL_DICE, 2, down_time=0.4)
            # press(Key.SPIDER_EYE, 2, down_time=0.4)
            # press(Key.CREST_OF_SOLAR, 2, down_time=0.4)
            time.sleep(1)
            self.cd250_buff_time = now

        if self.cd180_buff_time == 0 or now - self.cd180_buff_time \
            > 180:
            press(Key.MECHA_CARRIER, 2, down_time=0.4)
            press(Key.MFL, 2, down_time=0.4)
            time.sleep(0.8)
            self.cd180_buff_time = now

        if self.cd360_buff_time == 0 or now - self.cd360_buff_time \
            > 360:
            press(Key.GROUND_ZERO, 2, down_time=0.4)
            time.sleep(6)
            self.cd360_buff_time = now
        
      
            


class FlashJump(Command):

    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.2)
        press(Key.FLASH_JUMP, 1)
        if self.direction == 'up':
            press(Key.FLASH_JUMP, 1)
        else:
            press(Key.FLASH_JUMP, 1)
        key_up(self.direction)


class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=0.4)
        time.sleep(1)

class Dash(Command):

    """Uses 'Dash' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1)
        press(self.direction, 1)
        time.sleep(0.1)

class RockAndShopTopAdjust(Command):
    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 70:
            time.sleep(0.2)
            Adjust(self.x, self.y).main()
            time.sleep(0.2)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            key_down('down')
            time.sleep(0.1)
            press(Key.JUMP, 1, down_time=0.3)
            key_up('down')
            time.sleep(0.4)
            press('left', 1)
            press('left', 1)
            time.sleep(0.3)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            self.cd_time = now


class RockAndShopDoubleTopAdjust(Command):
    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time \
            > 70:
            time.sleep(0.2)
            Adjust(self.x, self.y).main()
            time.sleep(0.2)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            key_down('down')
            time.sleep(0.2)
            press(Key.JUMP, 1, down_time=0.5)
            time.sleep(0.8)
            press(Key.JUMP, 1, down_time=0.5)
            time.sleep(0.8)
            key_up('down')
            time.sleep(0.4)
            press('left', 1)
            press('left', 1)
            time.sleep(0.3)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            time.sleep(0.5)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press('right', 1)
            press('right', 1)
            time.sleep(0.4)
            press(Key.ROCK_N_SHOCK, 2, down_time=0.2)
            self.cd_time = now

class RM7(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 70:
            press(Key.RM7, 2, down_time=0.2)
            self.cd = now

class BotsNTots(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 70:
            press(Key.BOTS_N_TOTS, 2, down_time=0.2)
            self.cd = now

class JumpSplashF(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.FLASH_JUMP, 2)
        press(Key.SPLASH_F, 1, down_time=0.35)
        press(Key.HOMING_MISSILE, 1, down_time=0.25)
        key_up(self.direction)
        time.sleep(0.4)

class SplashF(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.SPLASH_F, 1, down_time=0.35)
        press(Key.HOMING_MISSILE, 1, down_time=0.25)
        key_up(self.direction)

class ErdaShower(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time \
            > 56:
            press(Key.ERDA_SHOWER, 2, down_time=0.2)
            self.cd60_buff_time = now

class SolJanus(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 25:
            press(Key.SOL_JANUS, 2, down_time=0.2)
            self.cd = now

class MicroMissiles(Command):

    """x 
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd \
            > 25:
            press(Key.MICRO_MISSILES, 2, down_time=0.2)
            self.cd = now

class Infantry(Command):

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
             """

    def main(self):
        press(Key.LINE_INFANTRY, 2, down_time=0.1)
        time.sleep(0.7)

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 2, down_time = 0.3)


class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 1, down_time=0.4)
        key_up('down')
        time.sleep(0.4)