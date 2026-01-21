#!/usr/bin/python
# -*- coding: utf-8 -*-

"""A collection of all commands that Adele can use to interact with the game. ...."""

import random
from src.common import config, settings, utils
import time
import math
from src.routine.components import Command
from src.common.vkeys import press, key_down, key_up

auto_tachyon_enabled = True


# List of key mappings

class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs
    AURA_WEAPON = '2'

    # Skills

    RAI_SANRENZAN = 'x'
    HYORU_GETSUKEN = 'c'
    ERDA_SHOWER = 'w'
    FALCONS_HONOR = 'a'
    TACHYON_SLASH = 's'
    SUMMERS_RAIN = '`'
    SUSANOO = 'q'
    SENGOKU_ALLY = 'z'
    GOD_OF_BLADES = '1'
    SOL_JANUS = 'j'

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
    # if config.stage_fright and direction != 'up' \
    #     and utils.bernoulli(0.75):
    #     time.sleep(utils.rand_float(0.075, 0.1))
    d_y = target[1] - config.player_pos[1]
    d_x = target[0] - config.player_pos[0]
    if abs(d_y) > settings.move_tolerance * 1.5:
        if direction == 'down':
            press(Key.JUMP, 3)
        elif direction == 'up':
            press(Key.JUMP, 1)
    if abs(d_x) > 0.05:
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
        while config.state_manager.state == config.BotState.ENABLED and counter > 0 and error \
            > settings.adjust_tolerance:
            if toggle:
                d_x = self.target[0] - config.player_pos[0]
                threshold = settings.adjust_tolerance / math.sqrt(2)
                if abs(d_x) > threshold:
                    walk_counter = 0
                    if d_x < 0:
                        key_down('left')
                        while config.state_manager.state == config.BotState.ENABLED and d_x < -1 * threshold \
                            and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('left')
                    else:
                        key_down('right')
                        while config.state_manager.state == config.BotState.ENABLED and d_x > threshold \
                            and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('right')
                    counter -= 1
            else:
                d_y = self.target[1] - config.player_pos[1]
                if abs(d_y) > settings.adjust_tolerance / math.sqrt(2):
                    if d_y < 0:
                        press(Key.ROPE, 2, down_time=0.7)
                        time.sleep(1)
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
        self.wealth = 0
        self.falcon = 0
        self.cd120_buff_time = 0
        self.cdaura_weapon = 0
        self.cd90_buff_time = 0
        self.cd10min_buff_time = 0
        self.tachyon = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.TACHYON_SLASH, 1, down_time=0.4)
            time.sleep(4.5)
            self.tachyon = time.time()
            self.pre_buff_enabled = False

        now = time.time()
        
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.TACHYON_SLASH, 1, down_time=0.4)
            time.sleep(5.5)
            self.tachyon = time.time()
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.2)
                time.sleep(0.6)
            self.wealth = now

        if self.falcon == 0 or now - self.falcon \
            > 8:
            press(Key.FALCONS_HONOR, 2, down_time=0.2)
            time.sleep(1)
            self.falcon = now

        if self.tachyon == 0 or now - self.tachyon \
            > 10:
            if(auto_tachyon_enabled == True):
                press(Key.TACHYON_SLASH, 2, down_time=0.2)
                time.sleep(0.7)
            self.tachyon = now

        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.SENGOKU_ALLY, 2, down_time=0.3)
            press(Key.SUMMERS_RAIN, 1, down_time=0.3)
            time.sleep(1)
            self.cd120_buff_time = now
        
        if self.cdaura_weapon == 0 or now - self.cdaura_weapon \
            > 140:
            press(Key.AURA_WEAPON, 1, down_time=0.3)
            time.sleep(0.7)
            self.cdaura_weapon = now
        
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.GOD_OF_BLADES, 1, down_time=0.3)
            time.sleep(0.7)
            self.cd90_buff_time = now

        if self.cd10min_buff_time == 0 or now - self.cd10min_buff_time \
            > 10 * 60:
            press('d', 1, down_time=0.3)
            self.cd10min_buff_time = now
        
      
            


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
        press(Key.ROPE, 4, down_time=0.25)
        time.sleep(1)

class LongRope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 1, down_time=1)
        time.sleep(1)

class JumpRaiSanrenzan(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction, attacks=3):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.attacks = int(attacks)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.FLASH_JUMP, 2)
        time.sleep(0.1)
        press(Key.RAI_SANRENZAN, self.attacks)
        key_up(self.direction)
        time.sleep(0.5)

class RaiSanrenzan(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction, attacks=3):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.attacks = int(attacks)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.RAI_SANRENZAN, self.attacks)
        key_up(self.direction)
        time.sleep(0.3)


class HyoruGetsuken(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.1)
        press(Key.HYORU_GETSUKEN, 1, down_time=0.35)
        key_up(self.direction)
        time.sleep(0.1)

class TachyonSlash(Command):

    """Uses 'SplashF' once."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        if(auto_tachyon_enabled == False):
                key_down(self.direction)
                time.sleep(0.1)
                press(Key.TACHYON_SLASH, 1, down_time=0.35)
                key_up(self.direction)
                time.sleep(0.1)
        
        

class Susanoo(Command):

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
            > 120:
            press(Key.SUSANOO, 2, down_time=0.2)
            self.cd = now

class SengokuAlly(Command):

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
            > 120:
            press(Key.SENGOKU_ALLY, 2, down_time=0.2)
            self.cd = now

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
            time.sleep(0.3)
            self.cd = now

class PressUp(Command):
    """Uses 'Up' once."""

    def main(self):
        press('up', 1, down_time = 0.5)

class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 2, down_time = 0.3) 	
        time.sleep(0.3)
        key_up('down')	