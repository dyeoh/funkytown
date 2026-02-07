#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Mechanic Command Book
=====================
A collection of all commands that Mechanic can use to interact with the game.

This command book uses the centralized action type system for timing.
Each command declares an ACTION_TYPE to get automatic, profile-scaled
pre-conditions and post-delays.

Action types:
    ActionType.JUMP_ATTACK  - Waits for grounded state, then executes
    ActionType.ATTACK       - Stationary attack with standard post-delay
    ActionType.BUFF         - Buff with long animation post-delay
    ActionType.SKILL        - Generic skill (default)
    ActionType.SUMMON       - Placement skill with position stability
    ActionType.COMBO        - Multi-step sequence
    ActionType.DROP         - Platform drop
    ActionType.UTILITY      - Non-combat actions
    ActionType.RAW          - No framework timing
"""

from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory, rope_with_monitoring, do_flash_jump
import time
from src.routine.components import Command, Adjust as BaseAdjust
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

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Mechanic uses standard flash jump with stage fright.
step = flash_jump_step_factory(Key.FLASH_JUMP)
    


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    

    def _move_up(self, target_y=None):
        """Use Rope Connect with active position monitoring."""
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.ROPE)

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Uses each of Mechanic's buffs once."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self):
        super().__init__(locals())
        self.cd80_buff_time = 0
        self.cd250_buff_time = 0
        self.cd180_buff_time = 0
        self.cd360_buff_time = 0
        self.cd10_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press('h', 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.4, 0.6))
            press(Key.GROUND_ZERO, 2, down_time=t.buff_delay())
            self.cd360_buff_time = time.time()
            time.sleep(utils.rand_float(5.5, 6.5))
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            t.sleep_normal()
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.key_hold(0.2))
                time.sleep(utils.rand_float(0.5, 0.8))
            self.wealth = time.time()

        if self.cd80_buff_time == 0 or now - self.cd80_buff_time \
            > 80:
            press(Key.HEX, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.6, 1.0))
            self.cd80_buff_time = now

        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ROLL_DICE, 2, down_time=t.buff_delay())
            # press(Key.SPIDER_EYE, 2, down_time=t.buff_delay())
            # press(Key.CREST_OF_SOLAR, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.8, 1.2))
            self.cd250_buff_time = now

        if self.cd180_buff_time == 0 or now - self.cd180_buff_time \
            > 180:
            press(Key.MECHA_CARRIER, 2, down_time=t.buff_delay())
            press(Key.MFL, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(0.6, 1.0))
            self.cd180_buff_time = now

        if self.cd360_buff_time == 0 or now - self.cd360_buff_time \
            > 360:
            press(Key.GROUND_ZERO, 2, down_time=t.buff_delay())
            time.sleep(utils.rand_float(5.5, 6.5))
            self.cd360_buff_time = now
        
      
            


class FlashJump(Command):
    """Performs a flash jump in the given direction."""
    ACTION_TYPE = ActionType.FLASH_JUMP

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.035)
        do_flash_jump(Key.FLASH_JUMP, gap=0.02)
        key_up(self.direction)


class Dash(Command):
    """Uses 'Dash' once."""
    ACTION_TYPE = ActionType.COMBO

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        press(self.direction, 1, down_time=t.key_delay())
        press(self.direction, 1, down_time=t.key_delay())
        time.sleep(utils.rand_float(0.08, 0.14))

class RockAndShopTopAdjust(Command):
    """Adjust to position, place Rock'n'Shock, drop down, dash left/right placing more."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y
        self._adjust = Adjust(0, 0)  # Reusable for _move_down

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time > 70:
            t.sleep_normal()
            Adjust(self.x, self.y).main()
            t.sleep_normal()
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.5, 0.7))
            self._adjust._move_down()
            time.sleep(utils.rand_float(0.5, 0.7))
            Dash('left').main()
            time.sleep(utils.rand_float(0.3, 0.5))
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.3, 0.5))
            Dash('right').main()
            time.sleep(utils.rand_float(0.6, 0.8))
            Dash('right').main()
            time.sleep(utils.rand_float(0.3, 0.5))
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            self.cd_time = now


class RockAndShopDoubleTopAdjust(Command):
    """Adjust to position, place Rock'n'Shock, drop down 2 platforms, dash left/right placing more."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self, x, y):
        super().__init__(locals())
        self.cd_time = 0
        self.x = x
        self.y = y
        self._adjust = Adjust(0, 0)  # Reusable for _move_down

    def main(self):
        now = time.time()
        if self.cd_time == 0 or now - self.cd_time > 70:
            t.sleep_normal()
            Adjust(self.x, self.y).main()
            t.sleep_normal()
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.5, 0.7))
            self._adjust._move_down()
            time.sleep(utils.rand_float(0.7, 1.0))
            self._adjust._move_down()
            time.sleep(utils.rand_float(0.7, 1.0))
            Dash('left').main()
            time.sleep(utils.rand_float(0.3, 0.5))
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            time.sleep(utils.rand_float(0.4, 0.6))
            Dash('right').main()
            time.sleep(utils.rand_float(0.6, 0.8))
            Dash('right').main()
            time.sleep(utils.rand_float(0.3, 0.5))
            press(Key.ROCK_N_SHOCK, 2, down_time=t.skill_delay())
            self.cd_time = now

class RM7(Command):
    """Places RM7 summon (70s cooldown)."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 70:
            press(Key.RM7, 2, down_time=t.skill_delay())
            self.cd = now

class BotsNTots(Command):
    """Places Bots'n'Tots summon (70s cooldown)."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 70:
            press(Key.BOTS_N_TOTS, 2, down_time=t.skill_delay())
            self.cd = now

class JumpSplashF(Command):
    """Performs a flash jump followed by Splash F attack."""
    ACTION_TYPE = ActionType.JUMP_ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_between_inputs()
        do_flash_jump(Key.FLASH_JUMP, gap=0.02)
        press(Key.SPLASH_F, 1, down_time=t.skill_delay())
        t.sleep_between_inputs()
        press(Key.HOMING_MISSILE, 1, down_time=t.skill_delay())
        key_up(self.direction)

class SplashF(Command):
    """Uses Splash F attack in a direction."""
    ACTION_TYPE = ActionType.ATTACK

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_between_inputs()
        press(Key.SPLASH_F, 1, down_time=t.key_hold(0.35))
        press(Key.HOMING_MISSILE, 1, down_time=t.key_hold(0.25))
        key_up(self.direction)

class ErdaShower(Command):
    """Places Erda Shower (56s cooldown)."""
    ACTION_TYPE = ActionType.SUMMON

    def __init__(self):
        super().__init__(locals())
        self.cd60_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd60_buff_time == 0 or now - self.cd60_buff_time > 56:
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            self.cd60_buff_time = now

class SolJanus(Command):
    """Uses Sol Janus (25s cooldown)."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 25:
            press(Key.SOL_JANUS, 2, down_time=t.skill_delay())
            self.cd = now

class MicroMissiles(Command):
    """Uses Micro Missiles (25s cooldown)."""
    ACTION_TYPE = ActionType.SKILL

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 25:
            press(Key.MICRO_MISSILES, 2, down_time=t.skill_delay())
            self.cd = now

class Infantry(Command):
    """Uses Line Infantry."""
    ACTION_TYPE = ActionType.ATTACK
    POST_DELAY = 0.50  # Long cast animation

    def main(self):
        press(Key.LINE_INFANTRY, 2, down_time=t.skill_delay())

class PressUp(Command):
    """Uses 'Up' once."""
    ACTION_TYPE = ActionType.UTILITY

    def main(self):
        press('up', 2, down_time=t.key_hold(0.3))


class JumpDown(Command):
    """Drops through the current platform."""
    ACTION_TYPE = ActionType.DROP

    def main(self):
        key_down('down')
        t.sleep_between_inputs()
        press(Key.JUMP, 1, down_time=t.key_hold(0.4))
        key_up('down')