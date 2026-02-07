"""
Lynn Command Book
=================
A collection of all commands that Lynn can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()       # After using a skill
    t.sleep_after_flash_jump()  # After flash jumping
    t.direction_delay()         # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
from src.common.movement import flash_jump_step_factory, rope_with_monitoring
import time
from src.routine.components import (
    Command, Adjust as BaseAdjust,
    FlashJump as BaseFlashJump, CooldownSkill,
    JumpDown as BaseJumpDown,
    KeyDownMob as BaseKeyDownMob, KeyUpMob as BaseKeyUpMob,
)
from src.common.vkeys import press, key_down, key_up, hold_mobbing_key, release_mobbing_key, release_all_mobbing_keys, restore_all_mobbing_keys
from src.common.action_types import ActionType


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space'

    # Buffs
    SEQUENCE = 'e'

    # Skills
    PLUM_BLOSSOM = 'x' 
    ARTFUL_BLADE = 'a'
    LOST_SOUL = "s"
    ROPE = 'alt'

    #Summons
    ARACHNID = 'r'
    ERDA_SHOWER = 'j'
    SOL_JANUS = 'h'

    #Potions
    WEALTH_POTION = 'y'
    UNION_MESO = '7'


# Keys held continuously during mobbing (auto-released before Buff/Adjust/Rune)
MOBBING_KEYS = [Key.PLUM_BLOSSOM]


#########################
#       Commands        #
#########################

# =============================================================================
# MOVEMENT - Using centralized movement system
# =============================================================================
# Lynn uses standard flash jump with stage fright.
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

    """Uses each of Adele's buffs once."""

    ACTION_TYPE = ActionType.RAW

    def __init__(self):
        super().__init__(locals())
        self.cd_lost_soul = 0
        self.cd120_buff_time = 0
        self.cd250_buff_time = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            self.pre_buff_enabled = False

        now = time.time()
        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            press(Key.LOST_SOUL, 2, down_time=t.buff_delay())
            press(Key.LOST_SOUL, 2, down_time=t.buff_delay())
            self.cd_lost_soul = time.time()
            time.sleep(utils.rand_float(4.8, 5.2))
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.buff_delay())
                time.sleep(utils.rand_float(0.5, 0.7))
            self.wealth = time.time()
        if self.cd120_buff_time == 0 or now - self.cd120_buff_time \
            > 120:
            press(Key.SEQUENCE, 1, down_time=t.buff_delay())
            t.sleep_normal()
            self.cd120_buff_time = now
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=t.key_hold(0.5))
            t.sleep_normal()
            self.cd250_buff_time = now


class FlashJump(BaseFlashJump):
    """Performs a flash jump in the given direction."""
    FJ_KEY = Key.FLASH_JUMP


class KeyDownPB(BaseKeyDownMob):
    """Starts holding the Plum Blossom mobbing key."""
    MOB_KEY = Key.PLUM_BLOSSOM

class KeyUpPB(BaseKeyUpMob):
    """Stops holding the Plum Blossom mobbing key."""
    MOB_KEY = Key.PLUM_BLOSSOM

class ArtfulBlade(CooldownSkill):
    """Uses 'Artful Blade' (10s cooldown). Releases mobbing keys during cast."""
    SKILL_KEY = Key.ARTFUL_BLADE
    COOLDOWN = 10
    ACTION_TYPE = ActionType.SKILL

    def main(self):
        release_all_mobbing_keys()
        super().main()
        restore_all_mobbing_keys()

class ErdaShower(CooldownSkill):
    """Uses 'Erda Shower' (56s cooldown). Releases mobbing keys during cast."""
    SKILL_KEY = Key.ERDA_SHOWER
    COOLDOWN = 56

    def main(self):
        release_all_mobbing_keys()
        super().main()
        restore_all_mobbing_keys()

class SolJanus(CooldownSkill):
    """Uses 'Sol Janus' (60s cooldown). Releases mobbing keys during cast."""
    SKILL_KEY = Key.SOL_JANUS
    COOLDOWN = 60

    def main(self):
        release_all_mobbing_keys()
        super().main()
        restore_all_mobbing_keys()


class JumpDown(BaseJumpDown):
    """Drops down through a platform."""
    pass