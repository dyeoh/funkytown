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

    # if config.stage_fright and direction != 'up' and utils.bernoulli(0.75):
    #     time.sleep(utils.rand_float(0.1, 0.3))
    d_y = target[1] - config.player_pos[1]
    d_x = target[0] - config.player_pos[0]
    if abs(d_y) > settings.move_tolerance * 1.9:
        if direction == 'down':
            press(Key.JUMP, 3, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        elif direction == 'up':
            press(Key.JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
    if abs(d_x) > 0.1:
        # Two separate presses with gap for more reliable flash jump in VM
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))
        time.sleep(utils.rand_float(0.06, 0.12))  # Small gap between presses
        press(Key.FLASH_JUMP, 1, down_time=utils.rand_float(0.08, 0.12), up_time=utils.rand_float(0.06, 0.10))

class Rope(Command):

    """Uses 'Rope' once."""

    def main(self):
        press(Key.ROPE, 2, down_time=0.7, up_time=0.05)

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
        while config.state_manager.state == config.BotState.ENABLED and counter > 0 and error > settings.adjust_tolerance:
            if toggle:
                d_x = self.target[0] - config.player_pos[0]
                threshold = settings.adjust_tolerance / math.sqrt(2)
                if abs(d_x) > threshold:
                    walk_counter = 0
                    if d_x < 0:
                        key_down('left')
                        while config.state_manager.state == config.BotState.ENABLED and d_x < -1 * threshold and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('left')
                    else:
                        key_down('right')
                        while config.state_manager.state == config.BotState.ENABLED and d_x > threshold and walk_counter < 60:
                            time.sleep(0.02)
                            walk_counter += 1
                            d_x = self.target[0] - config.player_pos[0]
                        key_up('right')
                    counter -= 1
            else:
                d_y = self.target[1] - config.player_pos[1]
                if abs(d_y) > settings.adjust_tolerance / math.sqrt(2):
                    if d_y < 0:
                        press(Key.ROPE, 2, down_time=1)
                        time.sleep(1.2)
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
        self.cd250_buff_time = 0
        self.cd90_buff_time = 0
        self.cd30_buff_time = 0
        self.ready_to_die = 0
        self.wealth = 0
        self.pre_buff_enabled = True

    def main(self):
        if self.pre_buff_enabled:
            press(Key.SUDDEN_RAID, 2, down_time=0.2)
            time.sleep(0.7)
            press(Key.BLOODY_POCKET, 1, down_time=0.5)
            time.sleep(0.5)
            press(Key.STEAL, 1, down_time=0.5)
            time.sleep(0.5)
            press(Key.COIN_FLIP, 1, down_time=0.5)
            time.sleep(4)
            self.pre_buff_enabled = False

        now = time.time()

        if self.wealth == 0 or now - self.wealth \
            > 30.5 * 60:
            potions = [Key.WEALTH_POTION, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=0.25)
                time.sleep(0.5)
            self.wealth = time.time()
        
        if self.cd250_buff_time == 0 or now - self.cd250_buff_time \
            > 250:
            press(Key.ARACHNID, 2, down_time=0.5)
            time.sleep(0.2)
            self.cd250_buff_time = now

        if self.cd90_buff_time == 0 or now - self.cd90_buff_time \
            > 90:
            press(Key.SLASH_SHADOW_FORMATION, 2, down_time=0.5)
            time.sleep(0.8)
            self.cd90_buff_time = now

        

        if self.ready_to_die == 0 or now - self.ready_to_die > 75:
            press(Key.READY_TO_DIE, 1, down_time=0.5)
            time.sleep(0.2)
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
        time.sleep(utils.rand_float(0.08, 0.15))

class DiagShadowAssault(Command):
    """
    ShadowAssault in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        time.sleep(0.1)
        key_down('up')
        if self.jump:
            press(Key.JUMP, 1, down_time=0.35)
        key_down(self.direction)
        time.sleep(0.01)
        press(Key.SHADOW_ASSAULT, 1, down_time=utils.rand_float(0.3, 0.4))
        press(Key.MESO_EXPLOSION, 1, down_time=utils.rand_float(0.24, 0.3))
        # key_down(Key.MESO_EXPLOSION)
        # time.sleep(0.2)
        # key_up(Key.MESO_EXPLOSION)
        key_up(self.direction)
        key_up('up')
        time.sleep(0.3)
        if settings.record_layout:
	        config.layout.add(*config.player_pos)
			
class ShadowAssault(Command):
    """
    ShadowAssault in a given direction, jumping if specified. Adds the player's position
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
        press(Key.SHADOW_ASSAULT, 1, down_time=utils.rand_float(0.3, 0.4))
        key_up(self.direction)
        time.sleep(0.3)
        if settings.record_layout:
	        config.layout.add(*config.player_pos)


class FlashJumpCruelStab(Command):
    """Performs a flash jump in the given direction."""

    def __init__(self, direction, cs_direction=None):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        if(cs_direction != 'None'):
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
        time.sleep(utils.rand_float(0.05, 0.10))

        if(self.cs_direction != None and self.direction != self.cs_direction):
            time.sleep(utils.rand_float(0.04, 0.08))
            key_down(self.cs_direction)
            time.sleep(utils.rand_float(0.04, 0.08))
        
        
        press(Key.CRUEL_STAB, 1, up_time=utils.rand_float(0.18, 0.25))
        #add 70% chance to meso explosion
        if utils.bernoulli(0.7):
            time.sleep(utils.rand_float(0.12, 0.18))
            press(Key.MESO_EXPLOSION, 1)
        time.sleep(utils.rand_float(0.12, 0.18))

        if(self.cs_direction != None):
            key_up(self.cs_direction)
            time.sleep(0.2)
        
        time.sleep(0.2)
        


class CruelStab(Command):
    """Attacks using 'CruelStab' in a given direction."""

    def __init__(self, direction=None, attacks=2, repetitions=1):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)

    def main(self):
        # time.sleep(0.05)
        key_up(Key.CRUEL_STAB)
        if(self.direction != None):
            key_down(self.direction)
            time.sleep(0.05)
        
        press(Key.CRUEL_STAB, 1, down_time=utils.rand_float(0.15, 0.25))
        press(Key.MESO_EXPLOSION, 1, down_time=utils.rand_float(0.15, 0.25))
        # if config.stage_fright and utils.bernoulli(0.7):
        #     time.sleep(utils.rand_float(0.1, 0.3))
        # for _ in range(self.repetitions):
        #     press(Key.CRUEL_STAB, 1, down_time=utils.rand_float(0.2, 0.35))
            # press(Key.MESO_EXPLOSION, 1, down_time=utils.rand_float(0.3, 0.4))

        if(self.direction != None):
            key_up(self.direction)
        # if self.attacks > 2:
        #     time.sleep(0.3)
        # else:
        time.sleep(0.1)


class MesoExplosion(Command):
    """Uses 'MesoExplosion' once."""

    def main(self):
        press(Key.MESO_EXPLOSION, 1, up_time=0.05)
		
class CruelStabRandomDirection(Command):
    """Uses 'CruelStab' once."""

    def main(self):
        press(Key.CRUEL_STAB, 1, up_time=0.05)	
        
class DarkFlare(Command):
    """
    Uses 'DarkFlare' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.dark_flare_cd = 0

    def main(self):
        now = time.time()
        if self.dark_flare_cd == 0 or now - self.dark_flare_cd \
            > 57:
            if self.direction:
                press(self.direction, 1, down_time=utils.rand_float(0.2, 0.3))
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=utils.rand_float(0.2, 0.3))
                else:
                    press('right', 1, down_time=utils.rand_float(0.2, 0.3))
            press(Key.DARK_FLARE, 3)
            time.sleep(0.2)
            self.dark_flare_cd = now

class ShadowVeil(Command):
    """
    Uses 'ShadowVeil' in a given direction, or towards the center of the map if
    no direction is specified.
    """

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
        if self.shadow_veil_cd == 0 or now - self.shadow_veil_cd \
            > 57:
            if self.direction:
                press(self.direction, 1, down_time=utils.rand_float(0.2, 0.3))
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=utils.rand_float(0.2, 0.3))
                else:
                    press('right', 1, down_time=utils.rand_float(0.2, 0.3))
            if self.jump:
                press(Key.JUMP, 1)
            press(Key.SHADOW_VEIL, 3)
            time.sleep(1)
            self.shadow_veil_cd = now    		

class ErdaShower(Command):
    """
    Use ErdaShower in a given direction, Placing ErdaFountain if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)
        self.erda_shower_cd = 0

    def main(self):
        now = time.time()
        if self.erda_shower_cd == 0 or now - self.erda_shower_cd \
            > 57:
            num_presses = 3
            time.sleep(0.05)
            if self.direction in ['up', 'down']:
                num_presses = 2
            if self.direction != 'up':
                key_down(self.direction)
                time.sleep(0.05)
            if self.jump:
                if self.direction == 'down':
                    press(Key.JUMP, 1, down_time=utils.rand_float(0.2, 0.3))
                else:
                    press(Key.JUMP, 1)
            if self.direction == 'up':
                key_down(self.direction)
                time.sleep(0.05)
            press(Key.ERDA_SHOWER, num_presses, down_time=utils.rand_float(0.2, 0.3))
            key_up(self.direction)
            if settings.record_layout:
                config.layout.add(*config.player_pos)
            self.erda_shower_cd = now
            time.sleep(0.5)


class SolJanus(Command):
    """
    Use ErdaShower in a given direction, Placing ErdaFountain if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def __init__(self, jump='False'):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)
        self.sol_janus_cd = 0

    def main(self):
        now = time.time()
        if self.sol_janus_cd == 0 or now - self.sol_janus_cd \
            > 60:
            press(Key.SOL_JANUS, 2, down_time=utils.rand_float(0.2, 0.3))
            self.sol_janus_cd = now
            time.sleep(0.8)


class SuddenRaid(Command):
    """Uses 'SuddenRaid' once."""
    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd30_buff_time = 0

    def main(self):
        now = time.time()
        if self.cd30_buff_time == 0 or now - self.cd30_buff_time \
            > 30:
            press(Key.SUDDEN_RAID, 2, down_time=0.5)
            time.sleep(0.2)
            self.cd30_buff_time = now


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' once."""

    def main(self):
        press(Key.ARACHNID, 3)

class TrickBlade(Command):
    """
    Uses 'TrickBlade' in a given direction, or towards the center of the map if
    no direction is specified.
    """

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.trickblade_cd = 0

    def main(self):
        now = time.time()
        if self.trickblade_cd == 0 or now - self.trickblade_cd \
            > 20:
            if self.direction:
                press(self.direction, 1, down_time=0.2)
            else:
                if config.player_pos[0] > 0.5:
                    press('left', 1, down_time=0.2)
                else:
                    press('right', 1, down_time=0.2)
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

    """
    Impale in a given direction, jumping if specified. Adds the player's position
    to the current Layout if necessary.
    """

    def main(self):
        exp = random.randrange(1, 5)	
        press('f%d' % exp, 2)

class UpJump(Command):

    def main(self):
        time.sleep(0.05)
        key_down('up')
        press(Key.JUMP, 2, down_time=0.3)
        key_up('up')

class PressUp(Command):

    def main(self):
        press('up', 2, down_time=0.3)

class JumpDown(Command):
    """Uses 'Up' once."""

    def main(self):
        key_down('down')
        time.sleep(0.2)
        press(Key.JUMP, 2, down_time = 0.3) 	
        time.sleep(0.3)
        key_up('down')	