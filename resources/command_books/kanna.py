"""
Kanna Command Book
==================
A collection of all commands that a Kanna can use to interact with the game.

This command book uses adaptive timing that automatically scales based on
system performance (high-end PC, VM, low-end hardware).

Timing helper usage:
    from src.common.command_timing import t
    
    t.sleep_after_skill()     # After using a skill
    t.sleep_after_teleport()  # After teleporting
    t.direction_delay()       # Get delay for direction key
"""

from src.common import config, settings, utils
from src.common.command_timing import t  # Adaptive timing helper
import time
from src.routine.components import Command, Adjust as BaseAdjust
from src.common.vkeys import press, key_down, key_up

# List of key mappings
class Key:
    # Movement
    JUMP = 'space'
    TELEPORT = 'x'
    CHARM = 'alt'

    # Buffs
    HAKU = 'page up'
    SENGOKU_WARRIOR = '8'
    HOLY_SYMBOL = '9'
    SPEED_INFUSION = 'l'
    SENGOKU_ALLY = '2'

    # Skills
    SHIKIGAMI = 'c'
    TENGU = 'v'
    LUCID_SOUL = '1'
    YAKSHA = 'e'
    VANQUISHER = 'shift'
    KISHIN = 'j'
    NINE_TAILS = 'end'
    ARACHNID = 'r'
    YIN_YANG = 'a'
    DOMAIN = 'q'
    PHANTOM_YAKSHA = 'w'
    BLOSSOM_BARRIER = 'd'
    YUKIONA = '`'
    OVERLOAD_MANA = '-'
    BALANCE = '1'
    ERDA_SHOWER = 'u'
    SOL_JANUS = '8'

    #Potions
    UNION_MESO = '7'
    WEALTH = 'y'
    ARDENT = 'n'


#########################
#       Commands        #
#########################

# Kanna teleport distance (approximate, in normalized screen units)
# Horizontal teleport moves ~0.12-0.15 units
TELEPORT_DISTANCE = 0.12

def step(direction, target):
    """
    Performs one movement step in the given DIRECTION towards TARGET.
    Uses teleport for longer distances, walks for short distances to avoid overshooting.
    """
    d_x = target[0] - config.player_pos[0]
    d_y = target[1] - config.player_pos[1]
    
    # HORIZONTAL MOVEMENT
    if direction in ['left', 'right']:
        horizontal_dist = abs(d_x)
        
        # Short distance: WALK instead of teleport to avoid overshooting
        # If distance is less than teleport distance, walking is more precise
        if horizontal_dist < TELEPORT_DISTANCE * 0.7:  # ~0.084 threshold
            # Just walk - the main loop handles direction keys
            # Small delay to allow some walking before next step check
            time.sleep(0.15)
        else:
            # Long distance: Use teleport
            num_presses = 2
            key_down(direction)
            time.sleep(0.035)
            press(Key.TELEPORT, num_presses, down_time=0.03, up_time=0.01)
            key_up(direction)
            time.sleep(0.1)
    
    # VERTICAL MOVEMENT
    elif direction == 'up':
        if abs(d_y) > settings.move_tolerance * 1.5:
            press(Key.JUMP, 1)
        key_down('up')
        time.sleep(0.035)
        press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
        key_up('up')
        time.sleep(0.1)
    
    elif direction == 'down':
        if abs(d_y) > settings.move_tolerance * 1.5:
            press(Key.JUMP, 3)
        key_down('down')
        time.sleep(0.035)
        press(Key.TELEPORT, 1, down_time=0.03, up_time=0.01)
        key_up('down')
        time.sleep(0.1)


class Adjust(BaseAdjust):
    """Fine-tunes player position using Teleport for vertical movement."""

    def _move_up(self):
        """Use Teleport to move upward."""
        Teleport('up').main()

    def _move_down(self):
        """Drop down through platform."""
        key_down('down')
        t.sleep_fast()  # Wait for direction to register
        press(Key.JUMP, 3, down_time=t.key_hold(0.1))
        key_up('down')


class Buff(Command):
    """Uses each of Kanna's buffs once. Uses 'Haku Reborn' whenever it is available."""

    def __init__(self):
        super().__init__(locals())
        self.haku_time = 0
        self.buff_time = 0
        self.yuki_time = 0
        self.nine_time = 0
        self.wealth = 0
        self.sengoku_ally_time = 0
        self.ardent = 0
        self.pre_buff_enabled = True

    def main(self):
        buffs = [Key.NINE_TAILS]

        # One-time pre-buff setup
        if self.pre_buff_enabled:
            press('4', 1, down_time=t.buff_delay())
            time.sleep(2)  # Long animation wait
            self.pre_buff_enabled = False
        
        now = time.time()

        # Wealth potion (~30 min cooldown)
        if self.wealth == 0 or now - self.wealth > 30.5 * 60:
            t.sleep_normal()
            press(Key.YIN_YANG, 1, down_time=t.buff_delay())
            time.sleep(5.5)  # Yin Yang animation
            potions = [Key.WEALTH, Key.UNION_MESO]
            for potion in potions:
                press(potion, 1, down_time=t.key_hold(0.2))
                t.sleep_after_buff()
            self.wealth = time.time()
        
        # Yukimusume (77s cooldown)
        if self.yuki_time == 0 or now - self.yuki_time > 77:
            press(Key.YUKIONA, 2)
            self.yuki_time = now
        
        # Haku Reborn (300s cooldown)
        if self.haku_time == 0 or now - self.haku_time > 300:
            press(Key.HAKU, 2)
            self.haku_time = now
        
        # Sengoku Ally (122s cooldown)
        if self.sengoku_ally_time == 0 or now - self.sengoku_ally_time > 122:
            press(Key.SENGOKU_ALLY, 2)
            self.sengoku_ally_time = now
        
        # Regular buffs
        if self.buff_time == 0 or now - self.buff_time > settings.buff_cooldown:
            press(Key.BALANCE, 2)
            for key in buffs:
                press(key, 3, down_time=t.buff_delay())
            press(Key.PHANTOM_YAKSHA, 2, down_time=t.key_delay())
            self.buff_time = now


class ErdaShower(Command):
    """Uses 'Erda Shower' with 60s cooldown tracking."""
    
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.ERDA_SHOWER, 2, down_time=t.skill_delay())
            self.cd = now


class SolJanus(Command):
    """Uses 'Sol Janus' with 60s cooldown tracking."""
    
    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.SOL_JANUS, 2, down_time=t.skill_delay())
            self.cd = now

class Teleport(Command):
    """
    Teleports in a given direction with optimized timing.
    
    Accounts for:
    - Input lag: Direction must register before teleport executes
    - Frame drops: Longer waits on slower systems (adaptive)
    - Directional drift: Character moves slightly while holding direction
    - Post-teleport momentum: Brief slide after teleport lands
    
    Teleport distance is fixed by the game, but landing position can vary
    based on how direction keys are handled.
    """
    
    # Learned teleport characteristics - calibrated over time
    _horizontal_drift = 0.01  # How much character drifts while direction held
    
    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        num_presses = 3
        start_pos = config.player_pos
        
        # Minimal initial delay - just enough for state to settle
        time.sleep(0.02)
        
        if self.direction in ['up', 'down']:
            num_presses = 2
        
        # === HORIZONTAL TELEPORT (left/right) ===
        if self.direction in ['left', 'right']:
            # Brief direction tap to set facing - minimal hold to reduce drift
            # The game registers direction almost instantly, long holds just add drift
            key_down(self.direction)
            time.sleep(0.035)  # ~2 frames at 60fps - enough to register direction
            
            # Optional jump (for platforms)
            if self.jump:
                press(Key.JUMP, 1, down_time=0.03)
                time.sleep(0.02)
            
            # Execute teleport while direction held
            press(Key.TELEPORT, num_presses, down_time=0.03, up_time=0.01)
            
            # Release direction IMMEDIATELY after teleport input
            # This minimizes post-teleport drift
            key_up(self.direction)
            
            # Wait for teleport animation to complete
            time.sleep(0.12)
        
        # === VERTICAL TELEPORT (up) ===
        elif self.direction == 'up':
            # For up teleport, jump first then hold up
            if self.jump:
                press(Key.JUMP, 1, down_time=0.03)
                time.sleep(0.03)
            
            # Hold up and teleport
            key_down('up')
            time.sleep(0.035)
            press(Key.TELEPORT, num_presses, down_time=0.03, up_time=0.01)
            key_up('up')
            
            time.sleep(0.12)
        
        # === DOWN TELEPORT (drop) ===
        elif self.direction == 'down':
            key_down('down')
            time.sleep(0.035)
            
            if self.jump:
                # Down-jump to drop through platform
                press(Key.JUMP, 3, down_time=0.05)
            
            press(Key.TELEPORT, num_presses, down_time=0.03, up_time=0.01)
            key_up('down')
            
            time.sleep(0.12)
        
        # Brief settle time for position to update
        time.sleep(0.03)
        
        # Track teleport for layout recording
        if settings.record_layout:
            config.layout.add(*config.player_pos)


class Shikigami(Command):
    """Attacks using 'Shikigami Haunting' in a given direction."""

    def __init__(self, direction, attacks=2, repetitions=1, jump=False):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.attacks = int(attacks)
        self.repetitions = int(repetitions)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        t.sleep_fast()
        key_down(self.direction)
        t.sleep_fast()
        
        # Optional jump attack
        if self.jump:
            t.sleep_fast()
            press(Key.JUMP, 1, down_time=t.key_hold(0.2))
        
        # Stage fright randomization (anti-detection)
        if config.stage_fright and utils.bernoulli(0.7):
            time.sleep(utils.rand_float(0.1, 0.3))
        
        # Execute attack combo
        for _ in range(self.repetitions):
            press(Key.TENGU, 1, up_time=t.key_delay())
            press(Key.SHIKIGAMI, self.attacks, up_time=t.key_delay())
        
        key_up(self.direction)
        
        # Recovery time based on attack count
        if self.attacks > 2:
            t.sleep(0.3)
        else:
            t.sleep(0.2)


class Tengu(Command):
    """Uses 'Tengu Strike' once."""

    def main(self):
        press(Key.TENGU, 1, up_time=t.key_delay())


class CharacterJump(Command):
    """Simple jump action."""

    def main(self):
        t.sleep_fast()
        press(Key.JUMP, 1, down_time=t.key_hold(0.2))

class LucidSoul(Command):
    """Places 'Lucid Soul Summon', facing direction or towards center of map."""

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)

    def main(self):
        # Face direction or auto-face center
        if self.direction:
            press(self.direction, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
        else:
            auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
            press(auto_dir, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
        press(Key.LUCID_SOUL, 3)


class Yaksha(Command):
    """Places 'Ghost Yaksha Boss' summon (40s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 40:
            press(Key.BALANCE, 2)
            # Face direction
            if self.direction:
                press(self.direction, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
            else:
                auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
                press(auto_dir, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
            press(Key.YAKSHA, 3)
            self.cd = now
        
class YakshaFineTuned(Command):
    """Places 'Ghost Yaksha Boss' at a specific position."""

    def __init__(self, x, y, direction=None):
        super().__init__(locals())
        if direction is None:
            self.direction = direction
        else:
            self.direction = settings.validate_horizontal_arrows(direction)
        self.cd = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 31:
            # Move to position first
            Adjust(self.x, self.y).main()
            press(Key.BALANCE, 2)
            # Face direction
            if self.direction:
                press(self.direction, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
            else:
                auto_dir = 'left' if config.player_pos[0] > 0.5 else 'right'
                press(auto_dir, 1, down_time=t.key_hold(0.1), up_time=t.key_delay())
            press(Key.YAKSHA, 3)
            self.cd = now


class Vanquisher(Command):
    """Toggles 'Vanquisher's Charm' hold state."""

    def main(self):
        key_up(Key.VANQUISHER)
        t.sleep_fast()
        key_down(Key.VANQUISHER)
        t.sleep_normal()


class Kishin(Command):
    """Uses 'Kishin Shoukan' (60s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            press(Key.BALANCE, 2)
            press(Key.KISHIN, 2, down_time=t.skill_delay())
            self.cd = now


class KishinFineTuned(Command):
    """Places 'Kishin Shoukan' at a specific position."""

    def __init__(self, x, y, direction=None):
        super().__init__(locals())
        self.cd = 0
        self.x = x
        self.y = y

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 60:
            Adjust(self.x, self.y).main()
            press(Key.BALANCE, 2)
            press(Key.KISHIN, 2, down_time=t.skill_delay())
            self.cd = now


class NineTails(Command):
    """Uses 'Nine-Tailed Fury' once."""

    def main(self):
        press(Key.NINE_TAILS, 3)


class Arachnid(Command):
    """Uses 'True Arachnid Reflection' (180s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 180:
            press(Key.ARACHNID, 2, down_time=t.skill_delay())
            self.cd = now


class Exorcist(Command):
    """Uses 'Exorcist's Charm', optionally with a jump."""

    def __init__(self, jump='False'):
        super().__init__(locals())
        self.jump = settings.validate_boolean(jump)

    def main(self):
        if self.jump:
            press(Key.JUMP, 1, down_time=t.key_hold(0.1), up_time=t.key_hold(0.15))
        press(Key.YIN_YANG, 2, up_time=t.key_delay())


class Domain(Command):
    """Uses 'Spirit's Domain' (196s cooldown)."""

    def __init__(self, direction=None):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > 196:
            press(Key.BALANCE, 2)
            press(Key.DOMAIN, 3)
            self.cd = now


class Legion(Command):
    """Uses 'Ghost Yaksha: Great Oni Lord's Legion'."""

    def main(self):
        press(Key.PHANTOM_YAKSHA, 2, down_time=t.key_delay())


class BlossomBarrier(Command):
    """Places a 'Blossom Barrier' on the ground once."""

    def main(self):
        press(Key.BLOSSOM_BARRIER, 2)


class Yukimusume(Command):
    """Uses 'Yuki-musume Shoukan' once."""

    def main(self):
        press(Key.YUKIONA, 2)


class Balance(Command):
    """Restores mana using 'Mana Balance' once."""

    def main(self):
        press(Key.BALANCE, 2)


class Charm(Command):
    """Jumps up using 'Shikigami Charm'."""

    def main(self):
        press(Key.CHARM, 2)