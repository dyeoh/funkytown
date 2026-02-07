"""
Template Command Book
=====================

This is a template for creating new command books. Copy this file and customize
it for your class.

UNIFIED BASE COMMANDS:
The framework provides pre-built base classes for common patterns. Instead of
writing 15+ lines of flash-jump-attack logic, just set class variables:

    class JumpMySkill(JumpAttack):
        ATTACK_KEY = Key.MY_SKILL
        FJ_KEY = Key.FLASH_JUMP

Available base classes:
    FlashJump         - Flash jump in a direction (set FJ_KEY)
    JumpAttack        - Flash jump + attack mid-air (set ATTACK_KEY, FJ_KEY)
    DirectionalAttack - Stationary attack facing direction (set ATTACK_KEY)
    Teleport          - Mage teleport using step() (set JUMP_KEY)
    CooldownSkill     - Any skill with cooldown timer (set SKILL_KEY, COOLDOWN)
    JumpDown          - Drop through platform (set JUMP_KEY)
    PressUp           - Press up key
    UpJump            - Up + jump (teleport classes)
    KeyDownMob        - Hold mobbing key (set MOB_KEY)
    KeyUpMob          - Release mobbing key (set MOB_KEY)

ACTION TYPE SYSTEM:
Each command declares an ACTION_TYPE for automatic pre/post timing:
    ActionType.SKILL        - Generic skill (default, 0.15s post-delay)
    ActionType.ATTACK       - Stationary attack (0.12s post-delay)
    ActionType.BUFF         - Buff activation (0.40s post-delay)
    ActionType.JUMP_ATTACK  - Flash jump + attack (grounded check + 0.35s)
    ActionType.FLASH_JUMP   - Flash jump only (grounded check + 0.12s)
    ActionType.SUMMON       - Placement skill (0.30s post-delay)
    ActionType.COMBO        - Multi-step sequence (0.20s post-delay)
    ActionType.DROP         - Platform drop (0.10s post-delay)
    ActionType.UTILITY      - Non-combat (0.10s post-delay)
    ActionType.RAW          - No framework timing (manual control)

Override POST_DELAY to customize post-delay for specific commands:
    class SlowSkill(Command):
        ACTION_TYPE = ActionType.ATTACK
        POST_DELAY = 0.50  # Longer than default 0.12s

QUICK START:
1. Copy this file to resources/command_books/yourclass.py
2. Update the Key class with your keybindings
3. Choose step factory (teleport or flash jump)
4. Customize Adjust, Buff
5. Define attack commands using base classes + class variables
"""

import time
from src.common import config, settings, utils
from src.common.action_types import ActionType
from src.common.vkeys import press, key_down, key_up
from src.common.command_timing import t
from src.common.movement import teleport_step_factory, flash_jump_step_factory, rope_with_monitoring
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, JumpAttack, DirectionalAttack,
    Teleport as BaseTeleport, CooldownSkill,
    JumpDown as BaseJumpDown, PressUp as BasePressUp, UpJump as BaseUpJump,
    KeyDownMob as BaseKeyDownMob, KeyUpMob as BaseKeyUpMob,
)


#########################
#       Key Bindings    #
#########################
class Key:
    """
    Define your skill keybindings here.
    These can be overridden in the keybindings config file.
    """
    # Movement
    JUMP = 'space'
    FLASH_JUMP = 'space'   # For flash jump classes
    TELEPORT = 'x'         # For teleport classes
    ROPE = 'c'

    # Skills
    MAIN_ATTACK = 'a'
    SECONDARY_ATTACK = 's'
    ERDA_SHOWER = 'w'
    SOL_JANUS = '9'

    # Buffs
    BUFF_1 = 'f1'
    BUFF_2 = 'f2'


# =============================================================================
# MOVEMENT - Choose ONE of the following options
# =============================================================================

# ========== FLASH JUMP CLASSES (Most classes) ==========
step = flash_jump_step_factory(Key.FLASH_JUMP)
# step = flash_jump_step_factory(Key.FLASH_JUMP, stage_fright_enabled=False)
# step = flash_jump_step_factory(Key.FLASH_JUMP, flash_jump_gap=0.09)  # VM

# ========== TELEPORT CLASSES (Kanna, Bishop, Luminous, Ice/Lightning) ==========
# step = teleport_step_factory(Key.TELEPORT)
# step = teleport_step_factory(Key.TELEPORT, teleport_presses=2)  # Kanna

# ========== CUSTOM VERTICAL MOVEMENT ==========
# def _shadow_leap_up():
#     time.sleep(0.5)
#     press(Key.SHADOW_LEAP, 1)
#     time.sleep(0.5)
# step = flash_jump_step_factory(Key.FLASH_JUMP, custom_vertical_up=_shadow_leap_up)


#########################
#       Commands        #
#########################

class Adjust(BaseAdjust):
    """Fine-tunes player position."""

    def _move_up(self, target_y=None):
        rope_with_monitoring(Key.ROPE, target_y, cancel_key=Key.ROPE)

    def _move_down(self):
        key_down('down')
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Buff management with cooldown tracking."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self):
        super().__init__(locals())
        self.buff_time = 0

    def main(self):
        now = time.time()
        if self.buff_time == 0 or now - self.buff_time > settings.buff_cooldown:
            press(Key.BUFF_1, 2, down_time=t.buff_delay())
            press(Key.BUFF_2, 2, down_time=t.buff_delay())
            self.buff_time = now


# =============================================================================
# MOVEMENT COMMANDS - Using unified base classes
# =============================================================================

class FlashJump(BaseFlashJump):
    """Flash jump in a direction."""
    FJ_KEY = Key.FLASH_JUMP

# --- For teleport classes, use this instead: ---
# class Teleport(BaseTeleport):
#     """Teleport in a direction."""
#     JUMP_KEY = Key.JUMP


# =============================================================================
# ATTACK COMMANDS - Using unified base classes
# =============================================================================

class JumpMainAttack(JumpAttack):
    """Flash jump + main attack mid-air."""
    ATTACK_KEY = Key.MAIN_ATTACK
    FJ_KEY = Key.FLASH_JUMP

class MainAttack(DirectionalAttack):
    """Main attack facing a direction."""
    ATTACK_KEY = Key.MAIN_ATTACK


# =============================================================================
# COOLDOWN SKILLS - Using unified base classes
# =============================================================================

class ErdaShower(CooldownSkill):
    """Erda Shower (56s cooldown)."""
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

class SolJanus(CooldownSkill):
    """Sol Janus (60s cooldown)."""
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60


# =============================================================================
# UTILITY COMMANDS - Using unified base classes
# =============================================================================

class PressUp(BasePressUp):
    pass

class JumpDown(BaseJumpDown):
    JUMP_KEY = Key.JUMP

# class UpJump(BaseUpJump):    # For teleport classes
#     JUMP_KEY = Key.JUMP


# =============================================================================
# ADVANCED EXAMPLES (uncomment and adapt as needed)
# =============================================================================
#
# --- JumpAttack with follow-up skill (e.g. Mech's JumpSplashF) ---
# class JumpSplashF(JumpAttack):
#     ATTACK_KEY = Key.SPLASH_F
#     FJ_KEY = Key.FLASH_JUMP
#     FOLLOW_UP_KEY = Key.HOMING_MISSILE
#     FJ_GAP = 0.02
#
# --- JumpAttack with triple flash jump (e.g. Xbow) ---
# class JumpPiercing(JumpAttack):
#     ATTACK_KEY = Key.PIERCING
#     FJ_KEY = Key.FLASH_JUMP
#     FJ_PRESSES = 3
#     POST_DELAY = 0.60
#
# --- JumpAttack with configurable attack count (e.g. Hayato) ---
# class JumpRaiSanrenzan(JumpAttack):
#     ATTACK_KEY = Key.RAI_SANRENZAN
#     FJ_KEY = Key.FLASH_JUMP
#     ATTACK_COUNT = 3
#     def __init__(self, direction, attacks=3):
#         Command.__init__(self, locals())
#         self.direction = settings.validate_arrows(direction)
#         self.ATTACK_COUNT = int(attacks)
#
# --- JumpAttack with custom flash jump timing (e.g. NL) ---
# class JumpShowdown(JumpAttack):
#     ATTACK_KEY = Key.SHOWDOWN
#     FJ_KEY = Key.FLASH_JUMP
#     def _pre_flash_jump(self):
#         t.sleep_normal()
#     def _do_flash_jump(self):
#         press(Key.FLASH_JUMP, 1, down_time=0.22)
#         t.sleep_fast()
#         press(Key.FLASH_JUMP, 1, down_time=0.22)
#
# --- Keydown mobbing (e.g. Wild Hunter, Lynn) ---
# MOBBING_KEYS = [Key.MAIN_ATTACK]  # Auto-release before buffs/adjust
# class KeyDownAttack(BaseKeyDownMob):
#     MOB_KEY = Key.MAIN_ATTACK
# class KeyUpAttack(BaseKeyUpMob):
#     MOB_KEY = Key.MAIN_ATTACK
