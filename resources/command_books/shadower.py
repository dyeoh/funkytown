"""
Shadower Command Book
=====================
A collection of all commands that Shadower can use to interact with the game.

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
import time
import random
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up


# List of key mappings
class Key:
    # Movement
    JUMP = 'space' 
    FLASH_JUMP = 'space' 
    SHADOW_ASSAULT = 'a' 

    # Buffs 
    EPIC_ADVENTURE = 't'
    ROPE = 'alt'
    READY_TO_DIE = 'u'
    BLOODY_POCKET = '8'
    STEAL = '9'
    COIN_FLIP = '0'

    # Skills
    CRUEL_STAB = 'x' 
    MESO_EXPLOSION = 'v' 
    SUDDEN_RAID = 'e'
    DARK_FLARE = 'end' 
    SHADOW_VEIL = 'q' 
    ARACHNID = 'r' 
    ERDA_SHOWER = 'w' 
    TRICKBLADE = 's'
    SLASH_SHADOW_FORMATION = 'shift'
    SONIC_BLOW = 'f'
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
    d_y = target[1] - config.player_pos[1]
    d_x = target[0] - config.player_pos[0]
    
    # Handle vertical movement
    if abs(d_y) > settings.move_tolerance * 1.9:
        if direction == 'down':
            press(Key.JUMP, 3, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        elif direction == 'up':
            press(Key.JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
    
    # Handle horizontal movement with flash jump
    if abs(d_x) > 0.1:
        # Two separate presses with gap for more reliable flash jump in VM
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        time.sleep(utils.rand_float(0.06, 0.12))  # Small gap between presses
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))

class Rope(Command):
    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 2, down_time=t.key_hold(0.7), up_time=t.key_delay())


class LongRope(Command):
    """Uses 'Rope' with longer hold for higher climb."""

    def main(self):
        press(Key.ROPE, 2, down_time=t.key_hold(1.0))


class Adjust(BaseAdjust):
    """Fine-tunes player position using Rope for vertical movement."""

    def _move_up(self):
        """Use Rope to move upward."""
        press(Key.ROPE, 2, down_time=t.key_hold(1.0))

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()  # Wait for direction to register
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Uses each of Shadower's buffs once."""

    def __init__(self):
        super().__init__(locals())
        self.cd250_buff_time = 0
        self.cd90_buff_time = 0
        self.cd30_buff_time = 0
        self.ready_to_die = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        # One-time pre-buff setup
        if self.pre_buff_enabled:
            press(Key.SUDDEN_RAID, 2, down_time=t.key_hold(0.2))
            t.sleep_after_buff()
            press(Key.BLOODY_POCKET, 1, down_time=t.buff_delay())
            t.sleep_after_buff()
            press(Key.STEAL, 1, down_time=t.buff_delay())
            t.sleep_after_buff()
            press(Key.COIN_FLIP, 1, down_time=t.buff_delay())
            time.sleep(4)  # Long animation wait
            self.pre_buff_enabled = False

        now = time.time()

        # Wealth potion (~30 min cooldown)
        if self.wealth == 0 or now - self.wealth > 30.5 * 60:
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.key_hold(0.25))
                t.sleep_after_buff()
            self.wealth = time.time()
        
        # Arachnid (250s cooldown)
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time > 250:
            press(Key.ARACHNID, 2, down_time=t.buff_delay())
            t.sleep_normal()
            self.cd250_buff_time = now

        # Slash Shadow Formation (90s cooldown)
        if self.cd90_buff_time == 0 or now - self.cd90_buff_time > 90:
            press(Key.SLASH_SHADOW_FORMATION, 2, down_time=t.buff_delay())
            t.sleep_after_buff()
            self.cd90_buff_time = now

        # Ready to Die (75s cooldown)
        if self.ready_to_die == 0 or now - self.ready_to_die > 75:
            press(Key.READY_TO_DIE, 1, down_time=t.buff_delay())
            t.sleep_normal()
            self.ready_to_die = now
			
class FlashJump(Command):
    """Performs a flash jump in the given direction."""

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(utils.rand_float(0.12, 0.18))  # Longer hold before jump for VM
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        time.sleep(utils.rand_float(0.08, 0.14))  # Gap between jumps
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        key_up(self.direction)
        t.sleep_after_flash_jump()

class DiagShadowAssault(Command):
    """
    ShadowAssault diagonally, jumping if specified.
    Adds the player's position to the current Layout if necessary.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        t.sleep_fast()
        key_down('up')
        if self.jump:
            press(Key.JUMP, 1, down_time=t.skill_delay())
        key_down(self.direction)
        t.sleep_instant()
        press(Key.SHADOW_ASSAULT, 1, down_time=utils.rand_float(0.3, 0.4))
        press(Key.MESO_EXPLOSION, 1, down_time=utils.rand_float(0.24, 0.3))
        key_up(self.direction)
        key_up('up')
        t.sleep(0.3)
        if settings.record_layout:
            config.layout.add(*config.player_pos)
			
class ShadowAssault(Command):
    """
    ShadowAssault in a given direction, jumping if specified.
    Adds the player's position to the current Layout if necessary.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 3
        dir_delay = t.direction_delay()
        
        t.sleep_fast()
        
        if self.direction in ['up', 'down']:
            num_presses = 2
        
        if self.direction != 'up':
            key_down(self.direction)
            time.sleep(dir_delay)
        
        if self.jump:
            if self.direction == 'down':
                press(Key.JUMP, 3, down_time=t.key_hold(0.1))
            else:
                press(Key.JUMP, 1)
        
        if self.direction == 'up':
            key_down(self.direction)
            time.sleep(dir_delay)
        
        press(Key.SHADOW_ASSAULT, 1, down_time=utils.rand_float(0.3, 0.4))
        key_up(self.direction)
        t.sleep(0.3)
        
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class FlashJumpCruelStab(Command):
    """Performs a flash jump followed by Cruel Stab attack."""

    def __init__(self, direction, cs_direction=None):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        if cs_direction != 'None':
            self.cs_direction = settings.validate_arrows(cs_direction)
        else:
            self.cs_direction = None

    def main(self):
        key_down(self.direction)
        time.sleep(utils.rand_float(0.10, 0.15))
        
        # Split flash jump into two separate presses for VM reliability
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        time.sleep(utils.rand_float(0.08, 0.14))
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.20, 0.28))
        key_up(self.direction)
        t.sleep_fast()

        # Change direction for Cruel Stab if needed
        if self.cs_direction is not None and self.direction != self.cs_direction:
            time.sleep(utils.rand_float(0.04, 0.08))
            key_down(self.cs_direction)
            time.sleep(utils.rand_float(0.04, 0.08))
        
        press(Key.CRUEL_STAB, 1, up_time=utils.rand_float(0.18, 0.25))
        
        # 70% chance to meso explosion
        if utils.bernoulli(0.7):
            t.sleep_after_attack()
            press(Key.MESO_EXPLOSION, 1)
        t.sleep_after_attack()

        if self.cs_direction is not None:
            key_up(self.cs_direction)
            t.sleep_normal()
        
        t.sleep_normal()
        


class CruelStab(Command):
    """Attacks using 'CruelStab' in a given direction."""

    def __init__(self, direction=None, attacks=2, repetitions=1):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)

    def main(self):
        key_up(Key.CRUEL_STAB)
        if self.direction is not None:
            key_down(self.direction)
            t.sleep_fast()
        
        press(Key.CRUEL_STAB, 1, down_time=utils.rand_float(0.15, 0.25))
        press(Key.MESO_EXPLOSION, 1, down_time=utils.rand_float(0.15, 0.25))

        if self.direction is not None:
            key_up(self.direction)
        
        t.sleep_fast()
        # else:
        time.sleep(0.1)


class MesoExplosion(Command):
    """Uses 'MesoExplosion' once."""

    def main(self):
        press(Key.MESO_EXPLOSION, 1, up_time=t.key_delay())


class CruelStabRandomDirection(Command):
    """Uses 'CruelStab' once."""

    def main(self):
        press(Key.CRUEL_STAB, 1, up_time=t.key_delay())
        
class DarkFlare(Command):
    """Uses 'DarkFlare' in a given direction (57s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.dark_flare_cd = 0

    def main(self):
        now = time.time()
        if self.dark_flare_cd == 0 or now - self.dark_flare_cd > 57:
            # Face direction or auto-face center
            if self.direction:
                press(self.direction, 1, down_time=utils.rand_float(0.2, 0.3))
            else:
                auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
                press(auto_dir, 1, down_time=utils.rand_float(0.2, 0.3))
            press(Key.DARK_FLARE, 3)
            t.sleep_normal()
            self.dark_flare_cd = now


class ShadowVeil(Command):
    """Uses 'ShadowVeil' in a given direction (57s cooldown)."""

    def __init__(self, direction=None, jump=False):
        super().__init__(locals())
        if direction == 'None':
            self.direction = None
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.shadow_veil_cd = 0
        self.jump = settings.validate_boolean(jump)

    def main(self):
        now = time.time()
        if self.shadow_veil_cd == 0 or now - self.shadow_veil_cd > 57:
            # Face direction or auto-face center
            if self.direction:
                press(self.direction, 1, down_time=utils.rand_float(0.2, 0.3))
            else:
                auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
                press(auto_dir, 1, down_time=utils.rand_float(0.2, 0.3))
            if self.jump:
                press(Key.JUMP, 1)
            press(Key.SHADOW_VEIL, 3)
            time.sleep(1)  # Long animation
            self.shadow_veil_cd = now

class ErdaShower(Command):
    """Uses 'Erda Shower' in a given direction (57s cooldown)."""

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)
        self.erda_shower_cd = 0

    def main(self):
        now = time.time()
        if self.erda_shower_cd == 0 or now - self.erda_shower_cd > 57:
            num_presses = 3
            dir_delay = t.direction_delay()
            
            t.sleep_fast()
            
            if self.direction in ['up', 'down']:
                num_presses = 2
            
            if self.direction != 'up':
                key_down(self.direction)
                time.sleep(dir_delay)
            
            if self.jump:
                if self.direction == 'down':
                    press(Key.JUMP, 1, down_time=utils.rand_float(0.2, 0.3))
                else:
                    press(Key.JUMP, 1)
            
            if self.direction == 'up':
                key_down(self.direction)
                time.sleep(dir_delay)
            
            press(Key.ERDA_SHOWER, num_presses, down_time=utils.rand_float(0.2, 0.3))
            key_up(self.direction)
            
            if settings.record_layout:
                config.layout.add(*config.player_pos)
            self.erda_shower_cd = now
            t.sleep_after_buff()


class SolJanus(Command):
    """Uses 'Sol Janus' (60s cooldown)."""

    def __init__(self, jump='False'):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)
        self.sol_janus_cd = 0

    def main(self):
        now = time.time()
        if self.sol_janus_cd == 0 or now - self.sol_janus_cd > 60:
            press(Key.SOL_JANUS, 2, down_time=utils.rand_float(0.2, 0.3))
            self.sol_janus_cd = now
            t.sleep_after_buff()


class SuddenRaid(Command):
    """Uses 'SuddenRaid' (30s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd30_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd30_buff_time == 0 or now - self.cd30_buff_time > 30:
            press(Key.SUDDEN_RAID, 2, down_time=t.buff_delay())
            t.sleep_normal()
            self.cd30_buff_time = now


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' once."""

    def main(self):
        press(Key.ARACHNID, 3)


class TrickBlade(Command):
    """Uses 'TrickBlade' in a given direction (20s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.trickblade_cd = 0

    def main(self):
        now = time.time()
        if self.trickblade_cd == 0 or now - self.trickblade_cd > 20:
            # Face direction or auto-face center
            if self.direction:
                press(self.direction, 1, down_time=t.key_hold(0.2))
            else:
                auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
                press(auto_dir, 1, down_time=t.key_hold(0.2))
            press(Key.TRICKBLADE, 3)
            self.trickblade_cd = now


class SlashShadowFormation(Command):
    """Uses 'SlashShadowFormation' once."""

    def main(self):
        press(Key.SLASH_SHADOW_FORMATION, 3)


class SonicBlow(Command):
    """Uses 'SonicBlow' once."""

    def main(self):
        press(Key.SONIC_BLOW, 3)


class RAND_EXPRESSION(Command):
    """Presses a random expression key (F1-F5)."""

    def main(self):
        exp = random.randrange(1, 5)
        press('f%d' % exp, 2)


class UpJump(Command):
    """Performs an upward jump."""

    def main(self):
        t.sleep_fast()
        key_down('up')
        press(Key.JUMP, 2, down_time=t.skill_delay())
        key_up('up')


class PressUp(Command):
    """Presses the up key briefly."""

    def main(self):
        press('up', 2, down_time=t.skill_delay())


class JumpDown(Command):
    """Drops down through a platform."""

    def main(self):
        key_down('down')
        t.sleep_normal()
        press(Key.JUMP, 2, down_time=t.skill_delay())
        t.sleep(0.3)
        key_up('down')