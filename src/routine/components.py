"""A collection of classes used to execute a Routine."""

import math
import time
from random import uniform
from src.common import config, settings, utils
from src.common.bot_state import BotState
from src.common.vkeys import (
    key_down, key_up, press,
    hold_mobbing_key, release_mobbing_key,
    release_all_mobbing_keys, restore_all_mobbing_keys,
)
from src.common.timing import timing, adaptive_sleep
from src.common.action_types import ActionType, ACTION_TIMING
from src.common.movement import do_flash_jump
from src.common.command_timing import t


#################################
#       Routine Components      #
#################################
class Component:
    id = 'Routine Component'
    PRIMITIVES = {int, str, bool, float}

    def __init__(self, *args, **kwargs):
        if len(args) > 1:
            raise TypeError('Component superclass __init__ only accepts 1 (optional) argument: LOCALS')
        if len(kwargs) != 0:
            raise TypeError('Component superclass __init__ does not accept any keyword arguments')
        if len(args) == 0:
            self.kwargs = {}
        elif type(args[0]) != dict:
            raise TypeError("Component superclass __init__ only accepts arguments of type 'dict'.")
        else:
            self.kwargs = args[0].copy()
            self.kwargs.pop('__class__', None)
            self.kwargs.pop('self')

    @utils.run_if_enabled
    def execute(self):
        self.main()

    def main(self):
        pass

    def update(self, *args, **kwargs):
        """Updates this Component's constructor arguments with new arguments."""

        self.__class__(*args, **kwargs)     # Validate arguments before actually updating values
        self.__init__(*args, **kwargs)

    def info(self):
        """Returns a dictionary of useful information about this Component."""

        return {
            'name': self.__class__.__name__,
            'vars': self.kwargs.copy()
        }

    def encode(self):
        """Encodes an object using its ID and its __init__ arguments."""

        arr = [self.id]
        for key, value in self.kwargs.items():
            if key != 'id' and type(self.kwargs[key]) in Component.PRIMITIVES:
                arr.append(f'{key}={value}')
        return ', '.join(arr)


class Point(Component):
    """Represents a location in a user-defined routine."""

    id = '*'

    def __init__(self, x, y, frequency=1, skip='False', adjust='False'):
        super().__init__(locals())
        self.x = float(x)
        self.y = float(y)
        self.location = (self.x, self.y)
        self.frequency = settings.validate_nonnegative_int(frequency)
        self.counter = int(settings.validate_boolean(skip))
        self.adjust = settings.validate_boolean(adjust)
        if not hasattr(self, 'commands'):       # Updating Point should not clear commands
            self.commands = []

    def main(self):
        """Executes the set of actions associated with this Point."""

        if self.counter == 0:
            if config.debug_adjust:
                print(f"[Point] → ({self.x:.3f}, {self.y:.3f}) adj={self.adjust} cmds={[c.id for c in self.commands]}")
            move = config.bot.command_book['move']
            move(*self.location).execute()
            if self.adjust:
                adjust = config.bot.command_book['adjust']      # TODO: adjust using step('up')?
                adjust(*self.location).execute()
            for command in self.commands:
                command.execute()
        self._increment_counter()

    @utils.run_if_enabled
    def _increment_counter(self):
        """Increments this Point's counter, wrapping back to 0 at the upper bound."""

        self.counter = (self.counter + 1) % self.frequency

    def info(self):
        curr = super().info()
        curr['vars'].pop('location', None)
        curr['vars']['commands'] = ', '.join([c.id for c in self.commands])
        return curr

    def __str__(self):
        return f'  * {self.location}'


class Label(Component):
    id = '@'

    def __init__(self, label):
        super().__init__(locals())
        self.label = str(label)
        if self.label in config.routine.labels:
            raise ValueError
        self.links = set()
        self.index = None

    def set_index(self, i):
        self.index = i

    def encode(self):
        return '\n' + super().encode()

    def info(self):
        curr = super().info()
        curr['vars']['index'] = self.index
        return curr

    def __delete__(self, instance):
        del self.links
        config.routine.labels.pop(self.label)

    def __str__(self):
        return f'{self.label}:'


class Jump(Component):
    """Jumps to the given Label."""

    id = '>'

    def __init__(self, label, frequency=1, skip='False'):
        super().__init__(locals())
        self.label = str(label)
        self.frequency = settings.validate_nonnegative_int(frequency)
        self.counter = int(settings.validate_boolean(skip))
        self.link = None

    def main(self):
        if self.link is None:
            print(f"\n[!] Label '{self.label}' does not exist.")
        else:
            if self.counter == 0:
                config.routine.index = self.link.index
            self._increment_counter()

    @utils.run_if_enabled
    def _increment_counter(self):
        self.counter = (self.counter + 1) % self.frequency

    def bind(self):
        """
        Binds this Goto to its corresponding Label. If the Label's index changes, this Goto
        instance will automatically be able to access the updated value.
        :return:    Whether the binding was successful
        """

        if self.label in config.routine.labels:
            self.link = config.routine.labels[self.label]
            self.link.links.add(self)
            return True
        return False

    def __delete__(self, instance):
        if self.link is not None:
            self.link.links.remove(self)

    def __str__(self):
        return f'  > {self.label}'


class Setting(Component):
    """Changes the value of the given setting variable."""

    id = '$'

    def __init__(self, target, value):
        super().__init__(locals())
        self.key = str(target)
        if self.key not in settings.SETTING_VALIDATORS:
            raise ValueError(f"Setting '{target}' does not exist")
        self.value = settings.SETTING_VALIDATORS[self.key](value)

    def main(self):
        setattr(settings, self.key, self.value)

    def __str__(self):
        return f'  $ {self.key} = {self.value}'


SYMBOLS = {
    '*': Point,
    '@': Label,
    '>': Jump,
    '$': Setting
}


#############################
#       Shared Commands     #
#############################
class Command(Component):
    id = 'Command Superclass'

    # Default action type — override in subclasses for category-specific timing.
    # See src/common/action_types.py for available types and their timing profiles.
    ACTION_TYPE = ActionType.SKILL

    # Override to customize post-delay for a specific command (in seconds, base).
    # Set to None to use the category default from ACTION_TIMING table.
    POST_DELAY = None

    def __init__(self, *args):
        super().__init__(*args)
        self.id = self.__class__.__name__

    @utils.run_if_enabled
    def execute(self):
        """Execute command with category-appropriate pre-conditions and post-delays.
        
        Timing behavior is determined by ACTION_TYPE:
          - JUMP_ATTACK/FLASH_JUMP: waits for grounded state before executing
          - BUFF: applies scaled post-delay for animation completion
          - SKILL/ATTACK: applies standard scaled post-delay
          - RAW: no framework timing (manual control in main())
        
        Mobbing keys (e.g., WAB, Plum Blossom) are automatically released
        before executing and restored after for all action types except
        RAW, FLASH_JUMP, and DROP (which work fine during keydown holds).
        
        All post-delays include ±15% jitter for anti-detection and are scaled
        by the system performance profile (1.0× high-end to 3.5× VM).
        """
        timing_cfg = ACTION_TIMING[self.ACTION_TYPE]

        if config.debug_adjust:
            pos = config.player_pos
            print(f"[Cmd] {self.id} ({self.ACTION_TYPE.name}) at ({pos[0]:.3f}, {pos[1]:.3f})")

        # --- Pre-condition ---
        if timing_cfg.needs_grounded:
            if config.debug_adjust:
                t0 = time.time()
            self._wait_grounded()
            if config.debug_adjust:
                print(f"  [exec] wait_grounded: {(time.time()-t0)*1000:.0f}ms")
        elif timing_cfg.pre_settle > 0:
            settle = timing_cfg.pre_settle * timing.multiplier
            if config.debug_adjust:
                print(f"  [exec] pre_settle: {settle*1000:.0f}ms")
            time.sleep(settle)

        # --- Release mobbing keys for non-flash-jump, non-raw, non-drop actions ---
        needs_release = self.ACTION_TYPE not in (ActionType.RAW, ActionType.FLASH_JUMP, ActionType.DROP)
        if needs_release:
            if config.debug_adjust:
                print(f"  [exec] releasing mobbing keys")
            release_all_mobbing_keys()

        # --- Execute the command ---
        if config.debug_adjust:
            t0 = time.time()
        self.main()
        if config.debug_adjust:
            print(f"  [exec] main(): {(time.time()-t0)*1000:.0f}ms")

        # --- Restore mobbing keys ---
        if needs_release:
            if config.debug_adjust:
                print(f"  [exec] restoring mobbing keys")
            restore_all_mobbing_keys()

        # --- Post-delay (jittered + scaled) ---
        base_delay = self.POST_DELAY if self.POST_DELAY is not None else timing_cfg.post_delay
        if base_delay > 0 and timing_cfg.jitter > 0:
            jittered = base_delay * uniform(1.0 - timing_cfg.jitter, 1.0 + timing_cfg.jitter)
            actual = jittered * timing.multiplier
            if config.debug_adjust:
                print(f"  [exec] post_delay: {actual*1000:.0f}ms (base={base_delay:.3f} jitter={timing_cfg.jitter})")
            time.sleep(actual)
        elif base_delay > 0:
            actual = base_delay * timing.multiplier
            if config.debug_adjust:
                print(f"  [exec] post_delay: {actual*1000:.0f}ms (base={base_delay:.3f})")
            time.sleep(actual)

    @staticmethod
    def _wait_grounded(timeout: float = 0.5):
        """Wait until Y-position is stable (character has landed).
        
        Polls player Y-position at ~40Hz. Returns when Y hasn't changed
        by more than 0.002 for 2 consecutive polls (~50ms stable).
        Times out after timeout × profile multiplier to prevent hangs.
        """
        start = time.time()
        stable_count = 0
        last_y = config.player_pos[1]
        max_wait = timeout * timing.multiplier

        while time.time() - start < max_wait:
            time.sleep(0.025)
            current_y = config.player_pos[1]
            if abs(current_y - last_y) < 0.002:
                stable_count += 1
                if stable_count >= 2:
                    return
            else:
                stable_count = 0
            last_y = current_y

    def __str__(self):
        variables = self.__dict__
        result = '    ' + self.id
        if len(variables) - 1 > 0:
            result += ':'
        for key, value in variables.items():
            if key != 'id':
                result += f'\n        {key}={value}'
        return result


#####################################
#       Unified Base Commands       #
#####################################
# These base classes eliminate code duplication across command books.
# Override class variables to configure behavior — no need to rewrite main().
#
# Usage in command books:
#     from src.routine.components import (
#         FlashJump as BaseFlashJump,
#         JumpAttack, DirectionalAttack, Teleport as BaseTeleport,
#         CooldownSkill, JumpDown as BaseJumpDown,
#         PressUp as BasePressUp, UpJump as BaseUpJump,
#         KeyDownMob as BaseKeyDownMob, KeyUpMob as BaseKeyUpMob,
#     )
#
#     class FlashJump(BaseFlashJump):
#         FJ_KEY = Key.FLASH_JUMP
#
#     class JumpSplashF(JumpAttack):
#         ATTACK_KEY = Key.SPLASH_F
#         FJ_KEY = Key.FLASH_JUMP
#         FOLLOW_UP_KEY = Key.HOMING_MISSILE


class FlashJump(Command):
    """Flash jump in a given direction.

    Class variables (override per command book):
        FJ_KEY:     Flash jump key (default 'space')
        FJ_PRESSES: Number of jump presses, 2=standard, 3=triple (default 2)
        FJ_GAP:     Gap between presses in seconds (default 0.0)
    """
    ACTION_TYPE = ActionType.FLASH_JUMP
    FJ_KEY = 'space'
    FJ_PRESSES = 2
    FJ_GAP = 0.0

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        time.sleep(0.035)
        do_flash_jump(self.FJ_KEY, presses=self.FJ_PRESSES, gap=self.FJ_GAP)
        key_up(self.direction)


class JumpAttack(Command):
    """Flash jump + attack mid-air.

    Handles the universal pattern: hold direction → flash jump → attack → release.
    Supports chained follow-up skills, configurable attack counts, and custom
    flash jump behavior via hooks.

    Class variables (override per command book):
        ATTACK_KEY:         Key for the attack skill (required)
        FJ_KEY:             Flash jump key (default 'space')
        FJ_PRESSES:         Flash jump presses, 2=standard, 3=triple (default 2)
        FJ_GAP:             Gap between FJ presses in seconds (default 0.0)
        ATTACK_COUNT:       Number of attack presses (default 1)
        ATTACK_DOWN_TIME:   Attack key hold time, None=auto (default None)
        FOLLOW_UP_KEY:      Optional second skill after attack (default None)
        FOLLOW_UP_CHANCE:   Probability of follow-up, 0.0-1.0 (default 1.0)
        FOLLOW_UP_DOWN_TIME: Follow-up key hold time, None=auto (default None)
        POST_DELAY:         Override post-delay if needed (default None)

    Hooks (override for class-specific behavior):
        _pre_flash_jump():  After direction key held, before FJ
        _after_flash_jump(): After FJ, before attack (e.g., Shadower dir change)
        _do_flash_jump():   Complete FJ override (e.g., NL manual presses)
    """
    ACTION_TYPE = ActionType.JUMP_ATTACK

    # --- Required ---
    ATTACK_KEY = None

    # --- Flash jump config ---
    FJ_KEY = 'space'
    FJ_PRESSES = 2
    FJ_GAP = 0.0

    # --- Attack config ---
    ATTACK_COUNT = 1
    ATTACK_DOWN_TIME = None   # None = use t.skill_delay()

    # --- Follow-up config ---
    FOLLOW_UP_KEY = None
    FOLLOW_UP_CHANCE = 1.0
    FOLLOW_UP_DOWN_TIME = None

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def _pre_flash_jump(self):
        """Hook: called after direction key is held, before flash jump."""
        t.sleep_fast()

    def _after_flash_jump(self):
        """Hook: called after flash jump, before attack. Override for mid-air direction changes."""
        pass

    def _do_flash_jump(self):
        """Perform the flash jump. Override for completely custom FJ behavior (e.g., NL)."""
        do_flash_jump(self.FJ_KEY, presses=self.FJ_PRESSES, gap=self.FJ_GAP)

    def main(self):
        key_down(self.direction)
        self._pre_flash_jump()
        self._do_flash_jump()
        self._after_flash_jump()

        down = self.ATTACK_DOWN_TIME or t.skill_delay()
        press(self.ATTACK_KEY, self.ATTACK_COUNT, down_time=down)

        if self.FOLLOW_UP_KEY and utils.bernoulli(self.FOLLOW_UP_CHANCE):
            follow_down = self.FOLLOW_UP_DOWN_TIME or t.skill_delay()
            press(self.FOLLOW_UP_KEY, 1, down_time=follow_down)

        key_up(self.direction)


class DirectionalAttack(Command):
    """Stationary attack facing a direction.

    Class variables (override per command book):
        ATTACK_KEY:         Key for the attack skill (required)
        ATTACK_COUNT:       Number of presses (default 1)
        ATTACK_DOWN_TIME:   Key hold time, None=auto (default None)
        FOLLOW_UP_KEY:      Optional second skill after attack (default None)
        FOLLOW_UP_CHANCE:   Probability of follow-up (default 1.0)
    """
    ACTION_TYPE = ActionType.ATTACK
    ATTACK_KEY = None
    ATTACK_COUNT = 1
    ATTACK_DOWN_TIME = None
    FOLLOW_UP_KEY = None
    FOLLOW_UP_CHANCE = 1.0

    def __init__(self, direction):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)

    def main(self):
        key_down(self.direction)
        t.sleep_fast()
        down = self.ATTACK_DOWN_TIME or t.skill_delay()
        press(self.ATTACK_KEY, self.ATTACK_COUNT, down_time=down)
        if self.FOLLOW_UP_KEY and utils.bernoulli(self.FOLLOW_UP_CHANCE):
            press(self.FOLLOW_UP_KEY, 1, down_time=t.skill_delay())
        key_up(self.direction)


class Teleport(Command):
    """Mage teleport in a given direction using step().

    Used by Bishop, Kanna, Luminous, Ice/Lightning.
    Override JUMP_KEY if the jump key isn't 'space'.
    """
    ACTION_TYPE = ActionType.RAW
    JUMP_KEY = 'space'

    def __init__(self, direction, jump='False'):
        super().__init__(locals())
        self.direction = settings.validate_arrows(direction)
        self.jump = settings.validate_boolean(jump)

    def main(self):
        x, y = config.player_pos
        if self.jump and self.direction == 'down':
            press(self.JUMP_KEY, 1, down_time=0.1)
        elif self.jump:
            press(self.JUMP_KEY, 1)
        if self.direction == 'left':
            step('left', (x - 0.5, y))
        elif self.direction == 'right':
            step('right', (x + 0.5, y))
        elif self.direction == 'up':
            step('up', (x, y - 0.5))
        else:
            step('down', (x, y + 0.5))
        # Wait for character to land and stabilize after teleport
        self._wait_grounded(timeout=0.6)
        config.layout.add(*config.player_pos)


class CooldownSkill(Command):
    """Skill with a cooldown timer.

    Class variables (override per command book):
        SKILL_KEY:      Key for the skill (required)
        COOLDOWN:       Cooldown in seconds (default 60)
        SKILL_PRESSES:  Number of key presses (default 2)
        SKILL_DOWN_TIME: Key hold time, None=auto (default None)
    """
    ACTION_TYPE = ActionType.SUMMON
    SKILL_KEY = None
    COOLDOWN = 60
    SKILL_PRESSES = 2
    SKILL_DOWN_TIME = None

    def __init__(self):
        super().__init__(locals())
        self.cd = 0

    def main(self):
        now = time.time()
        if self.cd == 0 or now - self.cd > self.COOLDOWN:
            down = self.SKILL_DOWN_TIME or t.skill_delay()
            press(self.SKILL_KEY, self.SKILL_PRESSES, down_time=down)
            self.cd = now


class JumpDown(Command):
    """Drop down through a platform."""
    ACTION_TYPE = ActionType.DROP
    JUMP_KEY = 'space'

    def main(self):
        key_down('down')
        t.sleep_normal()
        press(self.JUMP_KEY, 2, down_time=t.key_hold(0.1))
        t.sleep_normal()
        key_up('down')


class PressUp(Command):
    """Press up key briefly (for ladders/portals)."""
    ACTION_TYPE = ActionType.RAW

    def main(self):
        press('up', 2, down_time=t.skill_delay())


class UpJump(Command):
    """Up-jump (teleport classes)."""
    ACTION_TYPE = ActionType.RAW
    JUMP_KEY = 'space'

    def main(self):
        t.sleep_fast()
        key_down('up')
        press(self.JUMP_KEY, 2, down_time=t.skill_delay())
        key_up('up')


class KeyDownMob(Command):
    """Hold a mobbing key (for keydown attack classes like WH, Len)."""
    ACTION_TYPE = ActionType.RAW
    MOB_KEY = None

    def main(self):
        hold_mobbing_key(self.MOB_KEY)


class KeyUpMob(Command):
    """Release a mobbing key."""
    ACTION_TYPE = ActionType.RAW
    MOB_KEY = None

    def main(self):
        release_mobbing_key(self.MOB_KEY)


class Move(Command):
    """Moves to a given position using the shortest path based on the current Layout.
    
    Uses continuous walking for short distances (smooth key hold with position
    polling) and step() for long distances (flash jump / teleport).
    This eliminates the stuttering caused by repeated press-release walk cycles.
    """

    # step() manages all movement timing internally (post_skill_delay, brake, etc.)
    ACTION_TYPE = ActionType.RAW

    # Default walk threshold: use smooth continuous walk for distances below this.
    # Overridden at runtime by step function's walk_threshold attribute if available,
    # so Move uses continuous walk exactly when step() would walk internally,
    # and calls step() exactly when it would flash jump / teleport.
    WALK_THRESHOLD = 0.12

    def __init__(self, x, y, max_steps=15):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)
        self.prev_direction = ''

    def _new_direction(self, new):
        """
        Update direction key state. Only presses new key if direction changed.
        Prevents double-tap dash triggers for classes like Mechanic.
        """
        if self.prev_direction != new:
            if self.prev_direction:
                key_up(self.prev_direction)
            key_down(new)
            self.prev_direction = new

    def _release_direction(self):
        """Release any held direction key and reset state."""
        if self.prev_direction:
            key_up(self.prev_direction)
            self.prev_direction = ''

    def _continuous_walk_to(self, direction, target_x):
        """Walk smoothly to target X by holding direction key continuously.
        
        Holds direction key and polls position at ~10ms intervals for smooth
        uninterrupted movement. Releases key when target is reached, character
        gets stuck, or timeout expires.
        
        This replaces step()'s _walk() which does key_down → 150ms hold →
        key_up → 50ms settle per call, causing visible stutter when called
        repeatedly in Move's loop.
        """
        self._new_direction(direction)
        start = time.time()
        last_x = config.player_pos[0]
        stuck_time = start
        max_time = 2.0 * timing.multiplier

        while time.time() - start < max_time:
            time.sleep(0.010)

            if config.state_manager.state != BotState.ENABLED:
                break

            current_x = config.player_pos[0]

            # Reached or overshot target
            if (direction == 'left' and current_x <= target_x) or \
               (direction == 'right' and current_x >= target_x):
                break

            # Stuck detection every 250ms
            now = time.time()
            if now - stuck_time > 0.25:
                if abs(current_x - last_x) < 0.002:
                    if config.debug_adjust:
                        print(f"    [Move] walk stuck at {current_x:.3f}")
                    break
                last_x = current_x
                stuck_time = now

        # Release key to stop momentum
        self._release_direction()

    def main(self):
        counter = self.max_steps
        # Read walk threshold from step function if available (set by movement factories).
        # This ensures Move uses continuous walk only when step() would walk internally,
        # and calls step() when it would flash jump / teleport.
        walk_threshold = getattr(step, 'walk_threshold', self.WALK_THRESHOLD)
        path = config.layout.shortest_path(config.player_pos, self.target)
        if config.debug_adjust:
            print(f"[Move] target=({self.target[0]:.3f}, {self.target[1]:.3f}) pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f}) path={len(path)} nodes")
        for i, point in enumerate(path):
            toggle = True
            self.prev_direction = ''
            local_error = utils.distance(config.player_pos, point)
            global_error = utils.distance(config.player_pos, self.target)
            if config.debug_adjust:
                print(f"  [Move] node {i}: ({point[0]:.3f}, {point[1]:.3f}) local_err={local_error:.4f} global_err={global_error:.4f}")
            while config.state_manager.state == BotState.ENABLED and counter > 0 and \
                    local_error > settings.move_tolerance and \
                    global_error > settings.move_tolerance:
                if toggle:
                    d_x = point[0] - config.player_pos[0]
                    if abs(d_x) > settings.move_tolerance / math.sqrt(2):
                        if d_x < 0:
                            key = 'left'
                        else:
                            key = 'right'
                        if config.debug_adjust:
                            t0 = time.time()
                        if abs(d_x) < walk_threshold:
                            # Smooth continuous walk for short distances
                            self._continuous_walk_to(key, point[0])
                            if config.debug_adjust:
                                print(f"    [Move] walk({key}) {(time.time()-t0)*1000:.0f}ms pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                        else:
                            # Flash jump / teleport for long distances
                            self._new_direction(key)
                            step(key, point)
                            if config.debug_adjust:
                                print(f"    [Move] step({key}) {(time.time()-t0)*1000:.0f}ms pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                            if i < len(path) - 1:
                                # Brief pause after flash jump for position to settle
                                adaptive_sleep(0.1, min_time=0.05, max_time=0.3)
                        config.layout.add(*config.player_pos)
                        counter -= 1
                else:
                    d_y = point[1] - config.player_pos[1]
                    if abs(d_y) > settings.move_tolerance / math.sqrt(2):
                        if d_y < 0:
                            key = 'up'
                        else:
                            key = 'down'
                        self._new_direction(key)
                        pre_step_pos = config.player_pos
                        if config.debug_adjust:
                            t0 = time.time()
                        step(key, point)
                        if config.debug_adjust:
                            print(f"    [Move] step({key}) {(time.time()-t0)*1000:.0f}ms pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})")
                        # Check if vertical step actually moved the character
                        if utils.distance(config.player_pos, pre_step_pos) > 0.001:
                            config.layout.add(*config.player_pos)
                            counter -= 1
                            if i < len(path) - 1:
                                # Shorter pause for vertical movement
                                adaptive_sleep(0.03, min_time=0.02, max_time=0.1)
                        else:
                            # Vertical step was no-op (e.g., flash jump can't go up)
                            # Release direction key to prevent rope attachment
                            self._release_direction()
                            if config.debug_adjust:
                                print(f"    [Move] step({key}) no-op, skipping vertical node")
                            break
                local_error = utils.distance(config.player_pos, point)
                global_error = utils.distance(config.player_pos, self.target)
                toggle = not toggle
            if self.prev_direction:
                key_up(self.prev_direction)


class Adjust(Command):
    """
    Fine-tunes player position using small movements.
    
    Features:
    - Edge detection: Stops immediately if Y position changes (fell off platform)
    - Smooth continuous walk with real-time position monitoring
    - No stuttering - single continuous key hold with polling
    
    Command books can override:
    - _move_up(): How to move upward (rope, teleport, etc.)
    - _move_down(): How to move downward (drop, teleport, etc.)
    
    Debug: Set config.debug_adjust = True for detailed logging.
    """

    # Micro-walk manages all timing internally (continuous key hold with polling)
    ACTION_TYPE = ActionType.RAW
    
    # ===========================================
    # Class-level constants (calculated once)
    # ===========================================
    _SQRT2 = math.sqrt(2)           # Cached for threshold calculation
    _LONG_DISTANCE = 0.06           # Skip probes, walk fast
    _SHORT_DISTANCE = 0.03          # Fine-tune with small steps
    _EDGE_Y_THRESHOLD = 0.020       # Y change threshold for edge detection
    _EDGE_Y_THRESHOLD_STRICT = 0.010  # Stricter check for safety probe (half of normal)
    _PLATFORM_Y_TOLERANCE = 0.025   # Accept Y within this range after rope (platforms have fixed heights)
    _MIN_Y_MOVEMENT = 0.015           # Minimum Y error before triggering vertical movement (avoids rope for rune marker offsets)
    _MAX_CONSECUTIVE_STUCK = 2        # Break out of X walk deadlocks after N stuck walks
    
    # Return values for _micro_walk
    _WALK_OK = 0
    _WALK_EDGE = 1
    _WALK_STUCK = 2
    
    _edge_hit_count = 0               # Track edge hits for smarter recovery (class-level)

    def __init__(self, x, y, max_steps=8):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)
        self._held_direction = None  # Track currently held direction key
    
    @staticmethod
    def _log(message: str) -> None:
        """Print debug message if debug_adjust is enabled."""
        if config.debug_adjust:
            print(message)

    def _wait_for_position_update(self, last_pos, timeout=None):
        """
        Wait until position changes or timeout.
        Uses adaptive timeout based on system performance.
        Returns True if position changed, False if timed out.
        """
        if timeout is None:
            timeout = max(0.3, min(1.0, timing.get('position_update') * 20))
        
        poll_interval = timing.get('position_update')
        start = time.time()
        while time.time() - start < timeout:
            if config.player_pos != last_pos:
                return True
            time.sleep(poll_interval)
        return False

    def _wait_for_y_stable(self, max_checks: int = 10, poll_interval: float = None, 
                           threshold: float = 0.002, required_stable: int = 2) -> bool:
        """
        Wait for Y position to stabilize (character has landed).
        
        Args:
            max_checks: Maximum number of position checks
            poll_interval: Time between checks (seconds), defaults to adaptive timing
            threshold: Y movement threshold to consider "stable"
            required_stable: Number of consecutive stable checks required
        
        Returns:
            True if stable, False if timed out still moving
        """
        # Scale poll interval with timing multiplier for VMs
        if poll_interval is None:
            poll_interval = timing.get('position_update') * 1.5  # ~0.05 at 1x, ~0.125 at 2.5x
        
        stable_count = 0
        for _ in range(max_checks):
            prev_y = config.player_pos[1]
            time.sleep(poll_interval)
            curr_y = config.player_pos[1]
            if abs(curr_y - prev_y) < threshold:
                stable_count += 1
                if stable_count >= required_stable:
                    # Settled - add brief settle time scaled to timing
                    adaptive_sleep(timing.get('input_registration') * 2, min_time=0.15, max_time=0.5)
                    return True
            else:
                stable_count = 0
        return False

    def _wait_for_x_stable(self, max_checks: int = 8, threshold: float = 0.002,
                           required_stable: int = 2) -> bool:
        """
        Wait for X position to stabilize after releasing direction key.
        
        Prevents post-walk momentum drift from displacing the character
        between Adjust completion and the next command. Polls at ~5ms
        intervals and returns once X hasn't changed for required_stable
        consecutive checks.
        
        Returns:
            True if stable, False if timed out still moving
        """
        # Floor at 5ms to avoid busy-spinning on fast-timing profiles
        poll_interval = max(0.005, timing.get('position_update') * 0.5)
        stable_count = 0
        for _ in range(max_checks):
            prev_x = config.player_pos[0]
            time.sleep(poll_interval)
            curr_x = config.player_pos[0]
            if abs(curr_x - prev_x) < threshold:
                stable_count += 1
                if stable_count >= required_stable:
                    return True
            else:
                stable_count = 0
        return False

    def _update_direction(self, new_direction):
        """
        Update held direction key. Only changes key state if direction changed.
        Prevents double-tap dash triggers by keeping key held continuously.
        
        Args:
            new_direction: 'left', 'right', or None to release
        """
        if self._held_direction != new_direction:
            if self._held_direction:
                key_up(self._held_direction)
            if new_direction:
                key_down(new_direction)
            self._held_direction = new_direction
    
    def _release_direction(self):
        """Release any held direction key."""
        if self._held_direction:
            key_up(self._held_direction)
            self._held_direction = None

    # Post-vertical stabilisation: outlast rope-disconnect float phase
    _POST_VERTICAL_MAX_CHECKS = 15
    _POST_VERTICAL_THRESHOLD = 0.002
    _MAX_ROPE_SEARCH_WALKS = 1  # Max layout-guided walks to find valid rope position
    _ROPE_SEARCH_Y_TOLERANCE = 0.03  # Y range for layout node search at target platform
    _ROPE_SEARCH_MIN_DISPLACEMENT = 0.05  # Min X distance to escape dead zone

    def _find_rope_search_x(self):
        """
        Find an X position where rope is likely to work, outside the current
        failed region. Uses layout graph data when available, falls back to
        walking toward map center.
        
        Strategy:
        1. Search layout for nodes at target Y (±0.03) — these are positions
           the player has successfully been at on the target platform.
        2. Pick the closest node that's at least 0.05 away from current X
           (to escape the dead zone where rope doesn't work).
        3. Fallback: walk 0.12 toward map center (X=0.5).
        
        Returns:
            Target X for the search walk, or None if search isn't possible.
        """
        target_y = self.target[1]
        current_x = config.player_pos[0]
        
        # Search layout for nodes near target Y level
        try:
            nodes = config.layout.search(0.0, 1.0,
                                         target_y - self._ROPE_SEARCH_Y_TOLERANCE,
                                         target_y + self._ROPE_SEARCH_Y_TOLERANCE)
            if nodes:
                # Find nodes at a meaningfully different X (>=0.05 away)
                candidates = [(abs(n.x - current_x), n.x) for n in nodes
                              if abs(n.x - current_x) >= self._ROPE_SEARCH_MIN_DISPLACEMENT]
                if candidates:
                    best_x = min(candidates)[1]
                    self._log(f"  → Layout search found {len(candidates)} candidate(s) "
                              f"at target Y≈{target_y:.3f}, closest: X={best_x:.3f}")
                    return best_x
        except Exception:
            self._log("  → Layout search unavailable")
        
        # Fallback: walk 0.12 toward map center
        if current_x < 0.5:
            fallback_x = min(current_x + 0.12, 0.85)
        else:
            fallback_x = max(current_x - 0.12, 0.15)
        self._log(f"  → No layout nodes found, fallback walk toward center: X={fallback_x:.3f}")
        return fallback_x

    def _do_vertical_move(self, d_y):
        """
        Execute vertical movement (up/down) and wait for stabilization.
        
        Uses required_stable (4, or 5 on VMs) to outlast rope-disconnect
        float phases where Y appears stable mid-air for 2-4 frames.
        Includes a post-settle verification step to catch false-stable at
        intermediate positions during longer float phases.
        
        Returns:
            (moved_correct_direction, new_d_y): Whether movement was in the
            intended direction, and remaining absolute Y distance to target.
        """
        self._release_direction()
        
        last_pos = config.player_pos
        last_y = last_pos[1]
        self._log(f"  Move {'↑' if d_y < 0 else '↓'}: {last_pos[1]:.4f}")
        
        if d_y < 0:
            # Release mobbing keys only for rope (move up)
            release_all_mobbing_keys()
            self._move_up(target_y=self.target[1])
            self._wait_for_position_update(last_pos)
        else:
            self._move_down()
            self._wait_for_position_update(last_pos, timeout=timing.get('position_update') * 50)
        
        post_vertical_stable = 4 if timing.multiplier < 2.5 else 5
        post_vertical_poll = max(0.05, timing.get('position_update') * 1.5)
        self._wait_for_y_stable(
            max_checks=self._POST_VERTICAL_MAX_CHECKS,
            poll_interval=post_vertical_poll,
            threshold=self._POST_VERTICAL_THRESHOLD,
            required_stable=post_vertical_stable,
        )
        
        # Post-settle verification: rope-disconnect float can produce 200ms+ of
        # apparent Y stability at an intermediate position before the character
        # finishes settling to the actual platform. One extra check catches this.
        pre_verify_y = config.player_pos[1]
        time.sleep(post_vertical_poll * 2)
        post_verify_y = config.player_pos[1]
        if abs(post_verify_y - pre_verify_y) > self._POST_VERTICAL_THRESHOLD:
            self._wait_for_y_stable(
                max_checks=10,
                poll_interval=post_vertical_poll,
                threshold=self._POST_VERTICAL_THRESHOLD,
                required_stable=3,
            )
        
        # Restore mobbing keys after rope movement
        if d_y < 0:
            restore_all_mobbing_keys()
        
        new_y = config.player_pos[1]
        self._log(f"    → {new_y:.4f}")
        
        intended_up = d_y < 0
        moved_correct = (intended_up and new_y < last_y) or \
                        (not intended_up and new_y > last_y)
        new_d_y = abs(self.target[1] - new_y)
        
        return moved_correct, new_d_y

    def _micro_walk(self, direction, target_x):
        """
        Smooth walking with real-time edge detection and momentum compensation.
        
        Uses distance-based behavior:
        - Long distance (>0.06): Fast continuous walk, skip probes for speed
        - Medium distance (0.03-0.06): Probe with opposite-direction braking, then walk
        - Short distance (<0.03): Fine-tuning with small cautious steps
        
        Probes use a continuous direction hold with opposite-direction braking
        to prevent triggering double-tap dash on classes like Mechanic.
        
        Returns:
            _WALK_OK (0): Reached target normally
            _WALK_EDGE (1): Edge was hit (fell off)
            _WALK_STUCK (2): Character didn't move (stuck at wall/boundary)
        """
        start_x = config.player_pos[0]
        start_y = config.player_pos[1]
        distance = abs(target_x - start_x)
        
        # Skip probes for long distances (speed) and short distances (micro-adjustments)
        skip_probes = distance > self._LONG_DISTANCE or distance < self._SHORT_DISTANCE
        
        if skip_probes:
            walk_start_x = start_x
            walk_start_y = start_y
            # For short distances, fresh key press to avoid held-key stuck state
            if distance < self._SHORT_DISTANCE and self._held_direction == direction:
                key_up(direction)
                time.sleep(0.008)
                key_down(direction)
            else:
                self._update_direction(direction)
        else:
            # Probe: continuous hold + opposite-direction brake (prevents double-tap dash)
            opposite = 'right' if direction == 'left' else 'left'
            
            key_down(direction)
            time.sleep(0.010)  # Safety checkpoint
            
            # Early edge detection while still holding direction key
            safety_y = config.player_pos[1]
            if safety_y - start_y > self._EDGE_Y_THRESHOLD_STRICT:
                key_up(direction)
                Adjust._edge_hit_count += 1
                self._log(f"  ⚠ Platform edge detected! Safety check Y fell from {start_y:.4f} to {safety_y:.4f}")
                return self._WALK_EDGE
            
            # Continue holding for probe (total hold: ~35ms)
            time.sleep(0.025)
            key_up(direction)
            
            # Opposite-direction brake: decelerate before main walk
            key_down(opposite)
            time.sleep(0.008)
            key_up(opposite)
            time.sleep(0.015)  # Settle for position update
            
            probe_x = config.player_pos[0]
            probe_y = config.player_pos[1]
            
            # Check if we fell during probe
            if probe_y - start_y > self._EDGE_Y_THRESHOLD:
                Adjust._edge_hit_count += 1
                self._log(f"  ⚠ Edge detected in probe! Y fell from {start_y:.4f} to {probe_y:.4f} (hit #{Adjust._edge_hit_count})")
                return self._WALK_EDGE
            
            # Check if probe already reached target
            reached = (direction == 'left' and probe_x <= target_x) or \
                      (direction == 'right' and probe_x >= target_x)
            if reached:
                self._log(f"  Walk {direction}: {start_x:.4f} → {probe_x:.4f} (probe reached target)")
                return self._WALK_OK
            
            walk_start_x = probe_x
            walk_start_y = probe_y
        
        # MAIN WALK: Continue toward target
        remaining = abs(target_x - walk_start_x)
        
        # Cautious mode if we've hit edges before
        _CAUTIOUS_MIN_WALK = 0.025
        if Adjust._edge_hit_count > 0:
            max_distance = min(self._LONG_DISTANCE, max(_CAUTIOUS_MIN_WALK, remaining * 0.5))
            if remaining > max_distance:
                target_x = walk_start_x + (-max_distance if direction == 'left' else max_distance)
                self._log(f"  (Cautious mode: limiting walk to {max_distance:.3f})")
        
        self._update_direction(direction)
        
        # Poll while walking with velocity-based predictive stopping
        # Scale stuck check for VM/slow systems using timing multiplier
        _VELOCITY_WINDOW = max(8, int(8 * timing.multiplier))
        _DECEL_TIME = 0.018 * timing.multiplier
        _STOP_MARGIN = 0.005 * timing.multiplier
        _STUCK_CHECK_INTERVAL = int(50 * max(1.0, timing.multiplier))
        _STUCK_THRESHOLD = 0.002
        _MAX_RETAPS = 2 if timing.multiplier >= 2.0 else 1
        _MAX_WALK_POLLS = 200
        _POLL_INTERVAL = 0.005
        
        velocity_samples = []
        poll_start_x = config.player_pos[0]
        retap_count = 0
        
        for i in range(_MAX_WALK_POLLS):
            time.sleep(_POLL_INTERVAL)
            
            now = time.time()
            current_x = config.player_pos[0]
            current_y = config.player_pos[1]
            
            # Track position samples for velocity estimation
            velocity_samples.append((now, current_x))
            if len(velocity_samples) > _VELOCITY_WINDOW:
                velocity_samples.pop(0)
            
            # Edge detection
            if current_y - walk_start_y > self._EDGE_Y_THRESHOLD:
                self._release_direction()
                Adjust._edge_hit_count += 1
                self._log(f"  ⚠ Edge detected! Y fell from {walk_start_y:.4f} to {current_y:.4f} (hit #{Adjust._edge_hit_count})")
                time.sleep(0.15)
                return self._WALK_EDGE
            
            # Velocity-based predictive stop: estimate where character will
            # end up after key release using measured velocity and decel time
            # Add safety margin to stop slightly before target (fine correction can adjust)
            should_stop = False
            if len(velocity_samples) >= 3:
                dt = velocity_samples[-1][0] - velocity_samples[0][0]
                dx = velocity_samples[-1][1] - velocity_samples[0][1]
                if dt > 0.001:
                    velocity = dx / dt  # units/sec (signed: negative=left, positive=right)
                    predicted_stop = current_x + velocity * _DECEL_TIME
                    # Apply margin: stop before target to allow correction walk if needed
                    if direction == 'left':
                        should_stop = predicted_stop <= target_x + _STOP_MARGIN
                    else:
                        should_stop = predicted_stop >= target_x - _STOP_MARGIN
            else:
                # Not enough velocity data yet - use simple position check
                should_stop = (direction == 'left' and current_x <= target_x) or \
                              (direction == 'right' and current_x >= target_x)
            if should_stop:
                # Release key immediately to stop momentum
                self._release_direction()
                break
            
            # Zero-movement detection: if character hasn't moved, try re-tap
            if i > 0 and i % _STUCK_CHECK_INTERVAL == 0:
                moved_since_start = abs(current_x - poll_start_x)
                if moved_since_start < _STUCK_THRESHOLD:
                    if retap_count < _MAX_RETAPS:
                        # Try releasing and re-pressing key (game may need fresh input)
                        self._log(f"  ⚠ No movement detected, re-tapping {direction} key")
                        key_up(direction)
                        time.sleep(timing.get('input_registration'))  # Scale with profile
                        key_down(direction)
                        self._held_direction = direction
                        retap_count += 1
                        poll_start_x = current_x  # Reset for next check
                    else:
                        # Exhausted retaps and still stuck - give up on this walk
                        self._log(f"  ✗ Still stuck after {_MAX_RETAPS} re-tap(s), aborting walk")
                        break
        
        # Brief pause for position to update (key already released on should_stop)
        time.sleep(0.015)
        
        end_x = config.player_pos[0]
        actual_distance = abs(end_x - start_x)
        final_error = abs(end_x - target_x)
        self._log(f"  Walk {direction}: {start_x:.4f} → {end_x:.4f} (moved {actual_distance:.4f}, error {final_error:.4f})")
        
        Adjust._edge_hit_count = max(0, Adjust._edge_hit_count - 1)
        
        if actual_distance < _STUCK_THRESHOLD:
            self._log(f"  ⚠ Walk produced zero movement (stuck)")
            return self._WALK_STUCK
        
        return self._WALK_OK

    def _move_up(self, target_y=None):
        """
        Move upward. Override in command book for class-specific movement.
        
        Args:
            target_y: Target Y position (normalized 0-1). Use this to cancel
                     rope/teleport early when target is reached.
        
        Default implementation just jumps (should be overridden).
        """
        press('space', 1)
        adaptive_sleep(0.3, min_time=0.2, max_time=1.0)

    def _move_down(self):
        """
        Move downward. Override in command book for class-specific movement.
        Default: down-jump off platform
        
        Important: Includes sufficient wait time for the character to land
        on the platform below before the next movement action.
        """
        key_down('down')
        time.sleep(timing.get('input_registration'))
        press('space', 1, down_time=0.1)
        key_up('down')
        # Wait for landing — too short causes double-jump
        adaptive_sleep(0.5, min_time=0.35, max_time=1.5)

    def main(self):
        counter = self.max_steps
        error = utils.distance(config.player_pos, self.target)
        threshold = settings.adjust_tolerance / self._SQRT2
        edge_hits = 0  # Track consecutive edge hits
        y_settled = False  # Track if Y has been accepted (prevents oscillation)
        y_recovery_attempts = 0  # Track Y recovery attempts to prevent infinite oscillation
        _MAX_Y_RECOVERY_ATTEMPTS = 3 if timing.multiplier >= 2.0 else 2  # More attempts for slow systems
        y_sign_flips = 0  # Track vertical oscillation (d_y sign changes between platforms)
        
        # Log start (always shown - useful summary)
        target_str = f"({self.target[0]:.3f}, {self.target[1]:.3f})"
        current_str = f"({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})"
        print(f"[Adjust] Target: {target_str}, Current: {current_str}, Error: {error:.4f}")
        
        # Reset edge hit counter at start of adjust
        Adjust._edge_hit_count = 0
        
        # Reset held direction
        self._held_direction = None
        
        # Wait for character to land/stabilize before reading position
        entry_stable = 3 if timing.multiplier < 2.5 else 4
        entry_poll = max(0.04, timing.get('position_update') * 1.2)
        self._wait_for_y_stable(max_checks=15, poll_interval=entry_poll, threshold=0.003, required_stable=entry_stable)
        
        # Track which direction caused edge falls (to avoid repeating same mistake)
        edge_fall_direction = None
        
        # Track previous walk direction to detect oscillation
        last_walk_direction = None
        direction_reversals = 0  # Count consecutive reversals at low error
        
        # Track consecutive stuck walks to break out of deadlocks
        consecutive_stuck = 0
        _MAX_CONSECUTIVE_STUCK = 2
        _MAX_VERTICAL_DISMOUNTS = 2  # Max rope/ladder dismount attempts when stuck
        vertical_dismount_attempts = 0
        
        # Track consecutive rope failures where Y doesn't change.
        # When rope fails, the animation can displace X to a nearby position
        # where rope DOES work. Suppressing X-correction for one iteration
        # gives Priority 3 a retry from the displaced position.
        consecutive_rope_failures = 0
        _MAX_ROPE_RETRIES = 3  # Max retries from displaced positions before X-correction resumes
        
        # Rope search: after exhausting local retries, walk to a wider position
        # where the layout shows valid platform nodes at target Y.
        rope_search_walks = 0
        rope_search_pending = False  # Suppress P2 after search walk until rope succeeds or retries exhaust
        
        try:
            while config.state_manager.state == BotState.ENABLED and counter > 0 and error > settings.adjust_tolerance:
                d_x = self.target[0] - config.player_pos[0]
                d_y = self.target[1] - config.player_pos[1]
                
                # Check if Y needs adjustment (used to determine X strictness)
                y_needs_adjust = abs(d_y) > max(threshold, self._MIN_Y_MOVEMENT) and not y_settled
                
                # X adjustment threshold with quantization-aware dead-band.
                # The minimap has discrete pixel positions (~0.0042 apart). At sub-pixel
                # distances, walking will overshoot because the velocity predictor cannot
                # control movement below the position quantum. If error is within 1.5 pixels
                # (0.0063), the character is already on the nearest achievable pixel —
                # further correction will only oscillate.
                PIXEL_QUANTUM = 0.0042  # ~1/238 minimap pixels
                x_threshold = settings.adjust_tolerance
                if abs(d_x) < PIXEL_QUANTUM * 1.5:
                    # Dead-band: within 1.5 pixels of target — best achievable position
                    x_needs_adjust = False
                else:
                    x_needs_adjust = abs(d_x) > x_threshold
                x_direction = 'left' if d_x < 0 else 'right'
                
                # After falling off an edge, we need to recover Y before trying same direction again
                # This prevents the pattern: walk→fall→walk→fall→walk→fall→abort
                y_recovery_needed = edge_hits > 0 and abs(d_y) > threshold and x_direction == edge_fall_direction
                
                # Detailed decision logging
                self._log(f"  Step {self.max_steps - counter + 1}: pos=({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f}), "
                          f"d_x={d_x:.4f}, d_y={d_y:.4f}, x_needs={x_needs_adjust}, y_settled={y_settled}, "
                          f"edge_hits={edge_hits}, y_recovery={y_recovery_needed}")
                
                # PRIORITY 1: Recover Y position after falling off an edge in current direction
                # This takes precedence over X adjustment to break the fall loop
                if y_recovery_needed and not y_settled:
                    y_recovery_attempts += 1
                    
                    # If we've tried Y recovery too many times, accept current position and continue
                    if y_recovery_attempts > _MAX_Y_RECOVERY_ATTEMPTS:
                        self._log(f"  ⚠ Y recovery limit reached ({y_recovery_attempts} attempts), accepting current Y")
                        remaining_y_error = abs(self.target[1] - config.player_pos[1])
                        if remaining_y_error <= self._PLATFORM_Y_TOLERANCE:
                            # Y is close enough to target — truly settled
                            y_settled = True
                        else:
                            # Y is still far from target — recovery failed because we're at wrong X
                            # Don't permanently mark settled; allow Priority 3 to retry rope
                            # after X is corrected on the current platform
                            self._log(f"  → Y error still large ({remaining_y_error:.4f}), will retry rope after X correction")
                            y_settled = False
                        edge_fall_direction = None
                        edge_hits = 0
                        y_recovery_attempts = 0  # Reset so future recovery attempts are possible
                        continue
                    
                    # If we need to go UP (rope) but we're far from target X,
                    # skip the rope — it will likely fail because there's no
                    # platform above at the current X position.
                    # Instead, let Priority 2 walk to target X first, then rope.
                    if d_y < 0 and abs(d_x) > settings.adjust_tolerance * 4:
                        self._log(f"  ⊘ Too far from target X ({abs(d_x):.4f}) to rope, walking to target X first")
                        edge_fall_direction = None  # Clear so X walk isn't blocked
                        edge_hits = 0
                        y_recovery_attempts = 0
                        continue
                    
                    self._log(f"  ↻ Y recovery needed (fell {edge_fall_direction}, d_y={d_y:.4f})")
                    moved_correct, new_d_y = self._do_vertical_move(d_y)
                    counter -= 1
                    
                    if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                        self._log(f"  ✓ Y recovered (within {self._PLATFORM_Y_TOLERANCE:.3f} tolerance)")
                        y_settled = True
                        edge_fall_direction = None  # Clear fall direction after successful recovery
                        edge_hits = max(0, edge_hits - 1)  # Reduce edge hit count after recovery
                        y_recovery_attempts = 0  # Reset counter on successful recovery
                    
                    # Reset oscillation tracking after vertical movement — pre-rope and
                    # post-rope X corrections are independent contexts
                    direction_reversals = 0
                    last_walk_direction = None
                
                # PRIORITY 2: Adjust X (horizontal) when not recovering from a fall
                # X is adjusted MORE strictly before allowing Y movement
                #
                # Exception: when rope just failed (Y unchanged), the rope animation
                # may have displaced X to a nearby position where rope works. Suppress
                # X-correction for up to _MAX_ROPE_RETRIES iterations so Priority 3
                # can retry rope from the displaced position instead of walking back
                # to where rope already failed.
                elif x_needs_adjust and not rope_search_pending and not (
                    0 < consecutive_rope_failures < _MAX_ROPE_RETRIES
                    and not y_settled
                    and abs(d_y) > self._MIN_Y_MOVEMENT
                    and abs(d_x) < self._SHORT_DISTANCE
                ):
                    direction = x_direction
                    
                    # Oscillation detection: allow one correction walk after overshoot
                    # Direction reversal doesn't trigger dash, so correction is safe
                    # Only abort after 2+ reversals at low error (true oscillation)
                    if last_walk_direction is not None and direction != last_walk_direction:
                        if abs(d_x) < settings.adjust_tolerance * 2:
                            direction_reversals += 1
                            if direction_reversals >= 2:
                                self._log(f"  ⊘ Oscillation detected ({direction_reversals} reversals), accepting X position (error {abs(d_x):.4f})")
                                # If Y still needs adjustment, proceed to rope instead of breaking
                                if y_needs_adjust:
                                    self._log(f"  → Proceeding to Y adjustment despite X oscillation")
                                    x_needs_adjust = False  # Force Y adjustment on next iteration
                                    direction_reversals = 0
                                    last_walk_direction = None
                                    continue
                                else:
                                    break
                            else:
                                self._log(f"  → Correction walk allowed (reversal {direction_reversals}/2, error {abs(d_x):.4f})")
                    else:
                        direction_reversals = 0  # Reset if not a reversal
                    
                    walk_result = self._micro_walk(direction, self.target[0])
                    counter -= 1
                    last_walk_direction = direction  # Track this walk direction
                    consecutive_rope_failures = 0  # Reset rope retry: X position changed intentionally
                    
                    if walk_result == self._WALK_EDGE:
                        edge_hits += 1
                        y_settled = False  # We fell off - need to re-settle Y position
                        edge_fall_direction = direction  # Remember which direction caused the fall
                        consecutive_stuck = 0  # Reset stuck counter
                        if edge_hits >= 3:
                            self._log(f"  ✗ Too many edge hits ({edge_hits}), aborting adjust")
                            break
                    elif walk_result == self._WALK_STUCK:
                        consecutive_stuck += 1
                        if consecutive_stuck >= _MAX_CONSECUTIVE_STUCK:
                            # Check if stuck on rope/ladder — try vertical movement to dismount
                            d_y_current = self.target[1] - config.player_pos[1]
                            can_try_vertical = (
                                not y_settled
                                and abs(d_y_current) > max(threshold, self._MIN_Y_MOVEMENT)
                                and vertical_dismount_attempts < _MAX_VERTICAL_DISMOUNTS
                            )
                            if can_try_vertical:
                                vertical_dismount_attempts += 1
                                self._log(f"  ⚠ Stuck horizontally {consecutive_stuck}×, on ladder/rope? "
                                          f"Trying vertical dismount {vertical_dismount_attempts}/{_MAX_VERTICAL_DISMOUNTS} "
                                          f"(d_y={d_y_current:.4f})")
                                moved_correct, new_d_y = self._do_vertical_move(d_y_current)
                                counter -= 1
                                consecutive_stuck = 0
                                if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                                    y_settled = True
                                # Reset walk tracking — context changed after vertical move
                                direction_reversals = 0
                                last_walk_direction = None
                            else:
                                self._log(f"  ✗ Stuck {consecutive_stuck}× in a row, cannot reach target from this position")
                                break
                    else:
                        edge_hits = 0  # Reset on successful walk
                        edge_fall_direction = None  # Clear fall direction
                        consecutive_stuck = 0  # Reset stuck counter
                        y_recovery_attempts = 0  # Reset Y recovery counter on success
                        # Wait for post-walk momentum to settle before re-evaluating
                        self._wait_for_x_stable(max_checks=4, required_stable=2)
                        
                # PRIORITY 3: Normal Y adjustment (X is within tolerance)
                elif abs(d_y) > max(threshold, self._MIN_Y_MOVEMENT) and not y_settled:
                    pre_rope_y = config.player_pos[1]
                    moved_correct, new_d_y = self._do_vertical_move(d_y)
                    counter -= 1
                    
                    # Track rope failures: if Y didn't change, rope failed at this position
                    post_rope_y = config.player_pos[1]
                    if abs(post_rope_y - pre_rope_y) < 0.003:
                        consecutive_rope_failures += 1
                        self._log(f"  ⚠ Rope failed at X={config.player_pos[0]:.3f} (Y unchanged), "
                                  f"will retry from displaced position ({consecutive_rope_failures}/{_MAX_ROPE_RETRIES})")
                        
                        # Search wider for a valid rope position using layout data
                        if consecutive_rope_failures >= _MAX_ROPE_RETRIES and rope_search_walks < self._MAX_ROPE_SEARCH_WALKS:
                            search_x = self._find_rope_search_x()
                            if search_x is not None and abs(search_x - config.player_pos[0]) > settings.adjust_tolerance:
                                walk_dir = 'left' if search_x < config.player_pos[0] else 'right'
                                self._log(f"  ⊘ Rope failed {_MAX_ROPE_RETRIES}× in region X≈{config.player_pos[0]:.3f}, "
                                          f"searching wider → walk {walk_dir} to X={search_x:.3f}")
                                self._micro_walk(walk_dir, search_x)
                                counter -= 1
                                rope_search_walks += 1
                                rope_search_pending = True
                            consecutive_rope_failures = 0
                            continue
                    else:
                        consecutive_rope_failures = 0  # Reset on any Y movement
                        rope_search_pending = False  # Rope worked from this position
                    
                    if moved_correct and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                        self._log(f"  ✓ Platform Y accepted (within {self._PLATFORM_Y_TOLERANCE:.3f} tolerance)")
                        y_settled = True
                    elif moved_correct:
                        # Detect vertical oscillation: rope overshoots up, jump-down overshoots down
                        # (d_y sign flips = landed on opposite side of target)
                        new_d_y_signed = self.target[1] - config.player_pos[1]
                        if d_y * new_d_y_signed < 0:
                            y_sign_flips += 1
                            if y_sign_flips == 1 and new_d_y <= self._PLATFORM_Y_TOLERANCE:
                                # First overshoot within normal tolerance — likely same platform
                                self._log(f"  ✓ Y overshoot accepted (error {new_d_y:.4f} < {self._PLATFORM_Y_TOLERANCE:.3f})")
                                y_settled = True
                            elif y_sign_flips >= 2:
                                # Proven oscillation — accept with relaxed tolerance or unconditionally
                                relaxed_tol = self._PLATFORM_Y_TOLERANCE * 1.5
                                if new_d_y <= relaxed_tol:
                                    self._log(f"  ✓ Y overshoot accepted (error {new_d_y:.4f} < relaxed {relaxed_tol:.4f})")
                                    y_settled = True
                                elif y_sign_flips >= 3:
                                    self._log(f"  ⊘ Y oscillation ({y_sign_flips} overshoots), accepting position (error {new_d_y:.4f})")
                                    y_settled = True
                    
                    # Reset oscillation tracking — rope/drop displaces X
                    direction_reversals = 0
                    last_walk_direction = None
                    
                    # After vertical movement, re-check X position
                    # Skip X re-adjustment if within 2× tolerance to prevent falls on narrow platforms
                    # Also skip if Y is still far from target (rope overshot to wrong platform)
                    d_x = self.target[0] - config.player_pos[0]
                    d_y_after_rope = abs(self.target[1] - config.player_pos[1])
                    post_rope_x_threshold = settings.adjust_tolerance * 2
                    if abs(d_x) > post_rope_x_threshold and counter > 0 and d_y_after_rope < self._PLATFORM_Y_TOLERANCE:
                        direction = 'left' if d_x < 0 else 'right'
                        walk_result = self._micro_walk(direction, self.target[0])
                        counter -= 1
                        if walk_result == self._WALK_EDGE:
                            edge_hits += 1
                            y_settled = False  # We fell off - need to re-settle Y position
                            edge_fall_direction = direction  # Remember which direction caused the fall
                        else:
                            edge_fall_direction = None  # Clear on success
                    elif abs(d_x) > threshold:
                        # Small X error but within 2× tolerance - accept to avoid edge falls
                        self._log(f"  ⊘ Skipping post-rope X adjust (error {abs(d_x):.4f} < 2×tolerance)")
                else:
                    # X is within tolerance and either:
                    # - Y is within tolerance, or
                    # - Y was already accepted (y_settled) after a successful rope
                    break
                
                # Brief pause to let position update - adaptive
                time.sleep(timing.get('position_update'))
                error = utils.distance(config.player_pos, self.target)
        finally:
            # ALWAYS release direction key when adjust completes (success or error)
            self._release_direction()
            # Wait for character to fully decelerate after last walk.
            # Without this, residual game momentum causes ~0.01 drift
            # during the first command after Adjust.
            self._wait_for_x_stable(max_checks=10, required_stable=3)
        
        final_error = utils.distance(config.player_pos, self.target)
        status = '✓' if final_error <= settings.adjust_tolerance else '✗'
        final_str = f"({config.player_pos[0]:.3f}, {config.player_pos[1]:.3f})"
        print(f"[Adjust] {status} Final: {final_str}, Error: {final_error:.4f}, Steps: {self.max_steps - counter}/{self.max_steps}")


def step(direction, target):
    """
    The default 'step' function. If not overridden, immediately stops the bot.
    :param direction:   The direction in which to move.
    :param target:      The target location to step towards.
    :return:            None
    """

    print("\n[!] Function 'step' not implemented in current command book, aborting process.")
    config.state_manager.set_state(BotState.IDLE)


class Wait(Command):
    """Waits for a set amount of time."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self, duration):
        super().__init__(locals())
        self.duration = float(duration)

    def main(self):
        time.sleep(self.duration)


class Walk(Command):
    """Walks in the given direction for a set amount of time."""
    ACTION_TYPE = ActionType.RAW

    def __init__(self, direction, duration):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.duration = float(duration)

    def main(self):
        key_down(self.direction)
        time.sleep(self.duration)
        key_up(self.direction)
        time.sleep(timing.get('input_registration'))


class Fall(Command):
    """
    Performs a down-jump and then free-falls until the player exceeds a given distance
    from their starting position.
    """
    ACTION_TYPE = ActionType.RAW

    def __init__(self, distance=settings.move_tolerance / 2):
        super().__init__(locals())
        self.distance = float(distance)

    def main(self):
        start = config.player_pos
        key_down('down')
        time.sleep(timing.get('input_registration'))
        if config.stage_fright and utils.bernoulli(0.5):
            adaptive_sleep(0.3, min_time=0.2, max_time=0.5)
        counter = 6
        while config.state_manager.state == BotState.ENABLED and \
                counter > 0 and \
                utils.distance(start, config.player_pos) < self.distance:
            press('space', 1, down_time=0.1)
            counter -= 1
        key_up('down')
        time.sleep(timing.get('input_registration'))


class Buff(Command):
    """Undefined 'buff' command for the default command book."""
    ACTION_TYPE = ActionType.RAW

    def main(self):
        print("\n[!] 'Buff' command not implemented in current command book, aborting process.")
        config.state_manager.set_state(BotState.IDLE)
