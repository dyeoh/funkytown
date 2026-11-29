#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Hayato Command Book
===================
A collection of all commands that Hayato can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory
import time
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, CooldownBuff, BuffEntry,
    JumpAttack, DirectionalAttack,
    CooldownSkill, JumpDown as BaseJumpDown, PressUp as BasePressUp,
)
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
    SEQUENCE = 'r'

    # Skills
    MIST_SLASH = 'x'
    GRAZING_SLASH = 'c'
    FLASH_DASH = 'q'
    STORM_CLEAVE = 't'
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'
    SOL_HEKATE = '9'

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
step = flash_jump_step_factory(Key.FLASH_JUMP)
    


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    ROPE_KEY = Key.ROPE


class Buff(CooldownBuff):
    """Uses each of Wild Hunter's buffs on its own cooldown."""

    BUFFS = [
        BuffEntry(name='sequence', key=Key.SEQUENCE, cooldown=120, presses=1),
    ]

    def pre_buff(self):
        press(Key.SOL_HEKATE, 1, down_time=t.buff_delay())


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class JumpMistSlash(JumpAttack):
    """Performs a flash jump followed by Mist Slash attack."""
    ATTACK_KEY = Key.MIST_SLASH
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)

class MistSlash(DirectionalAttack):
    """Uses 'Mist Slash' once."""
    ATTACK_KEY = Key.MIST_SLASH
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)


class FlashDash(DirectionalAttack):
    """Uses 'Flash Dash' once."""
    ATTACK_KEY = Key.FLASH_DASH

class GrazingSlash(DirectionalAttack):
    """Uses 'Grazing Slash' once."""
    ATTACK_KEY = Key.GRAZING_SLASH


class StormCleave(CooldownSkill):

    """
    Slashes upwards with Storm Cleave (3s cooldown).
    """
    SKILL_KEY = Key.STORM_CLEAVE
    COOLDOWN = 3

class ErdaShower(CooldownSkill):
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class SolJanus(CooldownSkill):
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60
    SKILL_PRESSES = 1
    ACTION_TYPE = ActionType.SKILL

class PressUp(BasePressUp):
    """Uses 'Up' once."""
    pass

class JumpDown(BaseJumpDown):
    """Drops down through a platform."""
    pass