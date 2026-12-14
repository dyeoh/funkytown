#!/usr/bin/python
# -*- coding: utf-8 -*-

"""
Aran Command Book
===================
A collection of all commands that Aran can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common import settings
from src.common.action_types import ActionType
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, CooldownBuff, BuffEntry,
    JumpAttack, DirectionalAttack,
    CooldownSkill, JumpDown as BaseJumpDown, PressUp as BasePressUp,
)
from src.common.vkeys import press

# List of key mappings
class Key:

    # Movement

    JUMP = 'space'
    FLASH_JUMP = 'space'
    TELEPORT = 'alt'
    ROPE = 'alt'

    # Buffs
    SEQUENCE = 'r'
    SNOW_CHARGE = '8'
    DRAIN = '9'

    # Skills
    BEYOND_BLADE = 'x'

    # Summon
    ERDA_SHOWER = 'h'
    SOL_JANUS = 'j'
    SOL_HEKATE = '0'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'


#########################
#       Commands        #
######################### 

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
step = flash_jump_step_factory(Key.FLASH_JUMP)

class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""
    ROPE_KEY = Key.ROPE

class Buff(CooldownBuff):
    """Uses each of Aran's buffs on its own cooldown."""
    BUFFS = [
        BuffEntry(name='sequence', key=Key.SEQUENCE, cooldown=120, presses=1),
    ]

    def pre_buff(self):
        PRE_BUFF_KEYS = [Key.SOL_HEKATE, Key.SNOW_CHARGE, Key.DRAIN]
        for key in PRE_BUFF_KEYS:
            press(key, 1, down_time=t.buff_delay())


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class JumpBeyondBlade(JumpAttack):
    """Performs a flash jump followed by Beyond Blade attack."""
    ATTACK_KEY = Key.BEYOND_BLADE
    FJ_KEY = Key.FLASH_JUMP
    ATTACK_COUNT = 3

    def __init__(self, direction, attacks=3):
        Command.__init__(self, locals())
        self.direction = settings.validate_arrows(direction)
        self.ATTACK_COUNT = int(attacks)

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